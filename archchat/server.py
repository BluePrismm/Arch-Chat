import argparse
from contextlib import contextmanager
import hashlib
import json
import os
import re
import secrets
import smtplib
import ssl
import sqlite3
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from email.message import EmailMessage

from archchat.profile import normalize_username


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class ArchChatServer:
    def __init__(
        self,
        database: str | Path,
        host: str = "0.0.0.0",
        port: int = 8765,
        smtp_host: str = "",
        smtp_port: int = 587,
        smtp_username: str = "",
        smtp_password: str = "",
        smtp_from: str = "",
        mail_sender=None,
    ):
        self.database = Path(database)
        self.database.parent.mkdir(parents=True, exist_ok=True)
        self.host = host
        self.port = port
        self.smtp_host = smtp_host
        self.smtp_port = smtp_port
        self.smtp_username = smtp_username
        self.smtp_password = smtp_password
        self.smtp_from = smtp_from
        self.mail_sender = mail_sender
        self._lock = threading.RLock()
        self._tokens = {}
        self._create_schema()

    @contextmanager
    def _connect(self):
        connection = sqlite3.connect(self.database, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def _create_schema(self):
        with self._connect() as connection:
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS users (
                    username TEXT NOT NULL,
                    username_key TEXT PRIMARY KEY,
                    password_hash TEXT NOT NULL,
                    salt TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    last_seen TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS friendships (
                    requester_key TEXT NOT NULL,
                    recipient_key TEXT NOT NULL,
                    status TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (requester_key, recipient_key)
                );
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    sender_key TEXT NOT NULL,
                    recipient_key TEXT NOT NULL,
                    text TEXT NOT NULL,
                    sent_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS pending_verifications (
                    username_key TEXT PRIMARY KEY,
                    email TEXT NOT NULL,
                    email_key TEXT NOT NULL,
                    code_hash TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    attempts INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS reserved_usernames (
                    username_key TEXT PRIMARY KEY,
                    username TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS call_signals (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    call_id TEXT NOT NULL,
                    sender_key TEXT NOT NULL,
                    recipient_key TEXT NOT NULL,
                    room TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    action TEXT NOT NULL,
                    sent_at TEXT NOT NULL
                );
            """)
            columns = {row[1] for row in connection.execute("PRAGMA table_info(users)").fetchall()}
            for name, definition in (
                ("email", "TEXT NOT NULL DEFAULT ''"),
                ("email_key", "TEXT NOT NULL DEFAULT ''"),
                ("verified_at", "TEXT NOT NULL DEFAULT ''"),
            ):
                if name not in columns:
                    connection.execute(f"ALTER TABLE users ADD COLUMN {name} {definition}")
            connection.execute(
                "INSERT OR IGNORE INTO reserved_usernames (username_key, username) SELECT username_key, username FROM users"
            )

    @staticmethod
    def _hash_password(password: str, salt: str) -> str:
        if len(password) < 8:
            raise ValueError("Password must be at least 8 characters.")
        return hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 200_000).hex()

    @staticmethod
    def normalize_email(email: str) -> str:
        clean = email.strip().lower()
        pattern = r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+"
        if len(clean) > 254 or not re.fullmatch(pattern, clean):
            raise ValueError("Enter a valid email address.")
        return clean

    def _send_email(self, recipient: str, code: str):
        if self.mail_sender:
            self.mail_sender(recipient, code)
            return
        if not self.smtp_host or not self.smtp_from:
            raise ValueError("Email verification is not configured on this server.")
        message = EmailMessage()
        message["Subject"] = "Your Arch Chat verification code"
        message["From"] = self.smtp_from
        message["To"] = recipient
        message.set_content(f"Your Arch Chat verification code is: {code}\n\nIt expires in 15 minutes.")
        context = ssl.create_default_context()
        with smtplib.SMTP(self.smtp_host, self.smtp_port, timeout=15) as smtp:
            smtp.ehlo()
            smtp.starttls(context=context)
            smtp.ehlo()
            if self.smtp_username:
                smtp.login(self.smtp_username, self.smtp_password)
            smtp.send_message(message)

    def request_verification(self, username: str, email: str):
        clean = normalize_username(username)
        key = clean.casefold()
        clean_email = self.normalize_email(email)
        email_key = clean_email
        with self._lock, self._connect() as connection:
            if connection.execute("SELECT 1 FROM reserved_usernames WHERE username_key = ?", (key,)).fetchone():
                raise ValueError("That username has already been used.")
            if connection.execute("SELECT 1 FROM users WHERE email_key = ?", (email_key,)).fetchone():
                raise ValueError("That email is already registered.")
        code = f"{secrets.randbelow(1_000_000):06d}"
        code_hash = hashlib.sha256(code.encode()).hexdigest()
        expires = (datetime.now(timezone.utc) + timedelta(minutes=15)).isoformat(timespec="seconds")
        with self._lock, self._connect() as connection:
            connection.execute(
                "INSERT OR REPLACE INTO pending_verifications VALUES (?, ?, ?, ?, ?, 0)",
                (key, clean_email, email_key, code_hash, expires),
            )
        try:
            self._send_email(clean_email, code)
        except (OSError, smtplib.SMTPException) as error:
            raise ValueError("Could not send the verification email. Try again later.") from error
        return {"verification_sent": True}

    def register(self, username: str, password: str, email: str = "", code: str = ""):
        clean = normalize_username(username)
        key = clean.casefold()
        if not email.strip() and not code.strip():
            with self._lock, self._connect() as connection:
                if connection.execute("SELECT 1 FROM reserved_usernames WHERE username_key = ?", (key,)).fetchone():
                    raise ValueError("That username has already been used.")
                salt = secrets.token_hex(16)
                password_hash = self._hash_password(password, salt)
                now = utc_now()
                connection.execute(
                    "INSERT INTO users VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (clean, key, password_hash, salt, now, now, "", "", now),
                )
                connection.execute("INSERT INTO reserved_usernames VALUES (?, ?)", (key, clean))
            return self._create_session(key)
        clean_email = self.normalize_email(email)
        email_key = clean_email
        clean_code = re.sub(r"[^0-9]", "", code)
        if len(clean_code) != 6:
            raise ValueError("Enter the 6-digit verification code from your email.")
        with self._lock, self._connect() as connection:
            pending = connection.execute(
                "SELECT * FROM pending_verifications WHERE username_key = ?",
                (key,),
            ).fetchone()
            if not pending:
                raise ValueError("Request a verification code first.")
            if pending["email_key"] != email_key:
                raise ValueError("The email address does not match the verification request.")
            if datetime.now(timezone.utc).isoformat(timespec="seconds") > pending["expires_at"]:
                raise ValueError("The verification code has expired. Request a new one.")
            if pending["attempts"] >= 5:
                raise ValueError("Too many verification attempts. Request a new code.")
            code_hash = hashlib.sha256(clean_code.encode()).hexdigest()
            if not secrets.compare_digest(code_hash, pending["code_hash"]):
                connection.execute(
                    "UPDATE pending_verifications SET attempts = attempts + 1 WHERE username_key = ?",
                    (key,),
                )
                raise ValueError("Invalid verification code.")
            if connection.execute("SELECT 1 FROM reserved_usernames WHERE username_key = ?", (key,)).fetchone():
                raise ValueError("That username has already been used.")
            if connection.execute("SELECT 1 FROM users WHERE email_key = ?", (email_key,)).fetchone():
                raise ValueError("That email is already registered.")
            salt = secrets.token_hex(16)
            password_hash = self._hash_password(password, salt)
            now = utc_now()
            connection.execute(
                "INSERT INTO users VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (clean, key, password_hash, salt, now, now, clean_email, email_key, now),
            )
            connection.execute("INSERT INTO reserved_usernames VALUES (?, ?)", (key, clean))
            connection.execute("DELETE FROM pending_verifications WHERE username_key = ?", (key,))
        return self._create_session(key)

    def login(self, username: str, password: str):
        clean = normalize_username(username)
        key = clean.casefold()
        with self._lock, self._connect() as connection:
            user = connection.execute("SELECT * FROM users WHERE username_key = ?", (key,)).fetchone()
        if not user:
            raise ValueError("Unknown username or incorrect password.")
        actual = secrets.compare_digest(self._hash_password(password, user["salt"]), user["password_hash"])
        if not actual:
            raise ValueError("Unknown username or incorrect password.")
        return self._create_session(key)

    def change_username(self, username_key: str, new_username: str):
        clean = normalize_username(new_username)
        new_key = clean.casefold()
        with self._lock:
            with self._connect() as connection:
                current = connection.execute(
                    "SELECT 1 FROM users WHERE username_key = ?",
                    (username_key,),
                ).fetchone()
                if not current:
                    raise PermissionError("Sign in required.")
                if new_key != username_key:
                    if connection.execute(
                        "SELECT 1 FROM reserved_usernames WHERE username_key = ?",
                        (new_key,),
                    ).fetchone():
                        raise ValueError("That username has already been used.")
                    connection.execute("INSERT INTO reserved_usernames VALUES (?, ?)", (new_key, clean))
                    connection.execute(
                        "UPDATE users SET username = ?, username_key = ? WHERE username_key = ?",
                        (clean, new_key, username_key),
                    )
                    for table, columns in (
                        ("friendships", ("requester_key", "recipient_key")),
                        ("messages", ("sender_key", "recipient_key")),
                        ("call_signals", ("sender_key", "recipient_key")),
                    ):
                        for column in columns:
                            connection.execute(
                                f"UPDATE {table} SET {column} = ? WHERE {column} = ?",
                                (new_key, username_key),
                            )
                else:
                    connection.execute(
                        "UPDATE users SET username = ? WHERE username_key = ?",
                        (clean, username_key),
                    )
            if new_key != username_key:
                self._tokens = {
                    token: new_key if token_username == username_key else token_username
                    for token, token_username in self._tokens.items()
                }
        return {"username": clean}

    def _create_session(self, username_key: str):
        token = secrets.token_urlsafe(32)
        with self._lock:
            self._tokens[token] = username_key
            with self._connect() as connection:
                connection.execute("UPDATE users SET last_seen = ? WHERE username_key = ?", (utc_now(), username_key))
                user = connection.execute("SELECT username FROM users WHERE username_key = ?", (username_key,)).fetchone()
        return {"token": token, "username": user["username"] if user else username_key}

    def logout(self, authorization: str | None):
        if not authorization or not authorization.startswith("Bearer "):
            raise PermissionError("Sign in required.")
        token = authorization[7:].strip()
        with self._lock:
            username_key = self._tokens.pop(token, None)
        if not username_key:
            raise PermissionError("Sign in required.")
        with self._lock, self._connect() as connection:
            connection.execute("UPDATE users SET last_seen = ? WHERE username_key = ?", (utc_now(), username_key))
        return {"signed_out": True}

    def heartbeat(self, username_key: str):
        with self._lock, self._connect() as connection:
            connection.execute("UPDATE users SET last_seen = ? WHERE username_key = ?", (utc_now(), username_key))
        return {"online": True}

    def friend_request(self, requester: str, username: str):
        target = normalize_username(username).casefold()
        if target == requester:
            raise ValueError("You cannot add yourself.")
        with self._lock, self._connect() as connection:
            if not connection.execute("SELECT 1 FROM users WHERE username_key = ?", (target,)).fetchone():
                raise ValueError("That username is not registered.")
            reverse = connection.execute(
                "SELECT status FROM friendships WHERE requester_key = ? AND recipient_key = ?",
                (target, requester),
            ).fetchone()
            current = connection.execute(
                "SELECT status FROM friendships WHERE requester_key = ? AND recipient_key = ?",
                (requester, target),
            ).fetchone()
            if current or (reverse and reverse["status"] == "accepted"):
                raise ValueError("A friend request or friendship already exists.")
            connection.execute(
                "INSERT OR REPLACE INTO friendships VALUES (?, ?, 'pending', ?)",
                (requester, target, utc_now()),
            )
        return {"requested": username}

    def friend_decision(self, recipient: str, username: str, accept: bool):
        requester = normalize_username(username).casefold()
        with self._lock, self._connect() as connection:
            request = connection.execute(
                "SELECT 1 FROM friendships WHERE requester_key = ? AND recipient_key = ? AND status = 'pending'",
                (requester, recipient),
            ).fetchone()
            if not request:
                raise ValueError("No pending friend request from that username.")
            if accept:
                connection.execute(
                    "UPDATE friendships SET status = 'accepted', updated_at = ? WHERE requester_key = ? AND recipient_key = ?",
                    (utc_now(), requester, recipient),
                )
            else:
                connection.execute(
                    "DELETE FROM friendships WHERE requester_key = ? AND recipient_key = ?",
                    (requester, recipient),
                )
        return {"accepted": accept}

    def friends(self, username_key: str):
        with self._lock, self._connect() as connection:
            rows = connection.execute("""
                SELECT u.username, u.username_key, u.last_seen,
                       f.status, f.requester_key
                FROM friendships f
                JOIN users u ON u.username_key = CASE
                    WHEN f.requester_key = ? THEN f.recipient_key ELSE f.requester_key
                END
                WHERE f.requester_key = ? OR f.recipient_key = ?
            """, (username_key, username_key, username_key)).fetchall()
            result = []
            cutoff = time.time() - 90
            for row in rows:
                last_seen = datetime.fromisoformat(row["last_seen"])
                online = last_seen.timestamp() > cutoff
                result.append({
                    "username": row["username"],
                    "status": row["status"],
                    "incoming": row["status"] == "pending" and row["requester_key"] != username_key,
                    "online": online,
                })
        return {"friends": result}

    def send_message(self, sender: str, recipient: str, text: str):
        clean_text = text.strip()
        if not clean_text:
            return {"sent": False}
        recipient_key = normalize_username(recipient).casefold()
        with self._lock, self._connect() as connection:
            accepted = connection.execute("""
                SELECT 1 FROM friendships
                WHERE status = 'accepted' AND
                ((requester_key = ? AND recipient_key = ?) OR (requester_key = ? AND recipient_key = ?))
            """, (sender, recipient_key, recipient_key, sender)).fetchone()
            if not accepted:
                raise ValueError("You can only message accepted friends.")
            cursor = connection.execute(
                "INSERT INTO messages (sender_key, recipient_key, text, sent_at) VALUES (?, ?, ?, ?)",
                (sender, recipient_key, clean_text, utc_now()),
            )
        return {"sent": True, "id": cursor.lastrowid}

    def poll(self, username_key: str, after_id: int):
        with self._lock, self._connect() as connection:
            rows = connection.execute("""
                SELECT m.id, m.sender_key, m.recipient_key, m.text, m.sent_at,
                       u.username AS sender_name
                FROM messages m
                JOIN users u ON u.username_key = m.sender_key
                WHERE m.id > ? AND (m.sender_key = ? OR m.recipient_key = ?)
                ORDER BY m.id
            """, (after_id, username_key, username_key)).fetchall()
            accepted = connection.execute("""
                SELECT u.username, u.username_key, u.last_seen
                FROM friendships f JOIN users u ON u.username_key = CASE
                    WHEN f.requester_key = ? THEN f.recipient_key ELSE f.requester_key
                END
                WHERE f.status = 'accepted' AND (f.requester_key = ? OR f.recipient_key = ?)
            """, (username_key, username_key, username_key)).fetchall()
        cutoff = time.time() - 90
        presence = {}
        for row in accepted:
            last_seen = datetime.fromisoformat(row["last_seen"])
            presence[row["username"]] = last_seen.timestamp() > cutoff
        return {
            "messages": [dict(row) for row in rows],
            "presence": presence,
            "friends": self.friends(username_key)["friends"],
        }

    def create_call(self, sender: str, participants: list, kind: str, room: str = ""):
        clean_kind = kind if kind in {"voice", "video"} else "voice"
        call_id = uuid.uuid4().hex
        clean_room = room.strip() or f"ArchChat-{call_id}"
        target_keys = []
        with self._lock, self._connect() as connection:
            for participant in participants:
                target = normalize_username(str(participant)).casefold()
                if target == sender:
                    continue
                accepted = connection.execute("""
                    SELECT 1 FROM friendships
                    WHERE status = 'accepted' AND
                    ((requester_key = ? AND recipient_key = ?) OR (requester_key = ? AND recipient_key = ?))
                """, (sender, target, target, sender)).fetchone()
                if not accepted:
                    raise ValueError(f"@{participant} is not an accepted friend.")
                target_keys.append(target)
            if not target_keys:
                raise ValueError("Choose at least one friend for the call.")
            now = utc_now()
            for target in target_keys:
                connection.execute(
                    "INSERT INTO call_signals (call_id, sender_key, recipient_key, room, kind, action, sent_at) VALUES (?, ?, ?, ?, ?, 'invite', ?)",
                    (call_id, sender, target, clean_room, clean_kind, now),
                )
        return {"call_id": call_id, "room": clean_room, "kind": clean_kind}

    def respond_to_call(self, username_key: str, call_id: str, action: str):
        clean_action = action if action in {"accepted", "declined", "ended"} else "ended"
        clean_call_id = str(call_id).strip()
        if not clean_call_id:
            raise ValueError("Missing call identifier.")
        with self._lock, self._connect() as connection:
            call = connection.execute("""
                SELECT sender_key, recipient_key, room, kind
                FROM call_signals
                WHERE call_id = ? AND (sender_key = ? OR recipient_key = ?)
                ORDER BY id DESC LIMIT 1
            """, (clean_call_id, username_key, username_key)).fetchone()
            if not call:
                raise ValueError("Call not found.")
            connection.execute(
                "INSERT INTO call_signals (call_id, sender_key, recipient_key, room, kind, action, sent_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (clean_call_id, call["sender_key"], call["recipient_key"], call["room"], call["kind"], clean_action, utc_now()),
            )
        return {"responded": True, "action": clean_action}

    def poll_calls(self, username_key: str, after_id: int):
        with self._lock, self._connect() as connection:
            rows = connection.execute("""
                SELECT c.id, c.call_id, c.sender_key, c.recipient_key, c.room, c.kind, c.action, c.sent_at,
                       sender.username AS sender_name,
                       recipient.username AS recipient_name
                FROM call_signals c
                JOIN users sender ON sender.username_key = c.sender_key
                JOIN users recipient ON recipient.username_key = c.recipient_key
                WHERE c.id > ? AND (c.sender_key = ? OR c.recipient_key = ?)
                ORDER BY c.id
            """, (after_id, username_key, username_key)).fetchall()
        return {"calls": [dict(row) for row in rows]}

    def authenticate(self, authorization: str | None):
        if not authorization or not authorization.startswith("Bearer "):
            raise PermissionError("Sign in required.")
        token = authorization[7:].strip()
        with self._lock:
            username_key = self._tokens.get(token)
        if not username_key:
            raise PermissionError("Sign in required.")
        return username_key

    def send_test_email(self, recipient: str):
        if not self.smtp_host or not self.smtp_username or not self.smtp_password:
            raise ValueError("SMTP configuration is not set.")
        msg = EmailMessage()
        msg.set_content("This is a test email from Arch Chat server.")
        msg["Subject"] = "Test Email"
        msg["From"] = self.smtp_from
        msg["To"] = recipient
        context = ssl.create_default_context()
        with smtplib.SMTP(self.smtp_host, self.smtp_port) as server:
            server.ehlo()
            server.starttls(context=context)
            server.ehlo()
            server.login(self.smtp_username, self.smtp_password)
            server.send_message(msg)
        return {"email_sent": True}


class ArchChatHandler(BaseHTTPRequestHandler):
    server: "HTTPArchChatServer"

    def log_message(self, format, *args):
        return

    def _json(self, status: int, payload: dict):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self):
        length = int(self.headers.get("Content-Length", "0"))
        if not length:
            return {}
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise ValueError("Request body must be valid JSON.")

    def _actor(self):
        return self.server.chat.authenticate(self.headers.get("Authorization"))

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.end_headers()

    def do_POST(self):
        try:
            path = urlparse(self.path).path
            data = self._read_json()
            if path == "/verification/send":
                result = self.server.chat.request_verification(data.get("username", ""), data.get("email", ""))
            elif path == "/register":
                result = self.server.chat.register(
                    data.get("username", ""),
                    data.get("password", ""),
                    data.get("email", ""),
                    data.get("code", ""),
                )
            elif path == "/login":
                result = self.server.chat.login(data.get("username", ""), data.get("password", ""))
            elif path == "/account/username":
                result = self.server.chat.change_username(self._actor(), data.get("username", ""))
            elif path == "/logout":
                result = self.server.chat.logout(self.headers.get("Authorization"))
            elif path == "/heartbeat":
                result = self.server.chat.heartbeat(self._actor())
            elif path == "/friends/request":
                result = self.server.chat.friend_request(self._actor(), data.get("username", ""))
            elif path == "/friends/decision":
                result = self.server.chat.friend_decision(self._actor(), data.get("username", ""), bool(data.get("accept")))
            elif path == "/messages":
                result = self.server.chat.send_message(self._actor(), data.get("recipient", ""), data.get("text", ""))
            elif path == "/calls/create":
                result = self.server.chat.create_call(
                    self._actor(),
                    data.get("participants", []),
                    data.get("kind", "voice"),
                    data.get("room", ""),
                )
            elif path == "/calls/respond":
                result = self.server.chat.respond_to_call(
                    self._actor(), data.get("call_id", ""), data.get("action", "ended")
                )
            else:
                self._json(404, {"error": "Unknown endpoint."})
                return
            self._json(200, result)
        except (ValueError, TypeError) as error:
            self._json(400, {"error": str(error)})
        except PermissionError as error:
            self._json(401, {"error": str(error)})

    def do_GET(self):
        try:
            parsed = urlparse(self.path)
            if parsed.path == "/poll":
                after = int(parse_qs(parsed.query).get("after", ["0"])[0])
                result = self.server.chat.poll(self._actor(), after)
            elif parsed.path == "/calls/poll":
                after = int(parse_qs(parsed.query).get("after", ["0"])[0])
                result = self.server.chat.poll_calls(self._actor(), after)
            elif parsed.path == "/presence":
                result = self.server.chat.friends(self._actor())
            elif parsed.path == "/health":
                result = {"ok": True}
            else:
                self._json(404, {"error": "Unknown endpoint."})
                return
            self._json(200, result)
        except PermissionError as error:
            self._json(401, {"error": str(error)})
        except (ValueError, TypeError) as error:
            self._json(400, {"error": str(error)})


class HTTPArchChatServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, chat: ArchChatServer):
        super().__init__(address, ArchChatHandler)
        self.chat = chat


def main():
    parser = argparse.ArgumentParser(description="Run the Arch Chat account and messaging server")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--database", default="archchat-server.sqlite3")
    parser.add_argument("--smtp-host", default="")
    parser.add_argument("--smtp-port", type=int, default=587)
    parser.add_argument("--smtp-username", default="")
    parser.add_argument("--smtp-password", default="")
    parser.add_argument("--smtp-from", default="")
    args = parser.parse_args()
    chat = ArchChatServer(args.database, args.host, args.port, args.smtp_host, args.smtp_port, args.smtp_username, args.smtp_password, args.smtp_from)
    server = HTTPArchChatServer((args.host, args.port), chat)
    print(f"Arch Chat server listening on http://{args.host}:{args.port}")
    server.serve_forever()


if __name__ == "__main__":
    main()
