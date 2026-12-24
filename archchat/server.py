import argparse
import hashlib
import json
import secrets
import sqlite3
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from archchat.profile import normalize_username


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class ArchChatServer:
    def __init__(self, database: str | Path, host: str = "127.0.0.1", port: int = 8765):
        self.database = Path(database)
        self.database.parent.mkdir(parents=True, exist_ok=True)
        self.host = host
        self.port = port
        self._lock = threading.RLock()
        self._tokens = {}
        self._create_schema()

    def _connect(self):
        connection = sqlite3.connect(self.database, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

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
            """)

    @staticmethod
    def _hash_password(password: str, salt: str) -> str:
        if len(password) < 8:
            raise ValueError("Password must be at least 8 characters.")
        return hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 200_000).hex()

    def register(self, username: str, password: str):
        clean = normalize_username(username)
        key = clean.casefold()
        salt = secrets.token_hex(16)
        password_hash = self._hash_password(password, salt)
        with self._lock, self._connect() as connection:
            if connection.execute("SELECT 1 FROM users WHERE username_key = ?", (key,)).fetchone():
                raise ValueError("That username is already registered.")
            connection.execute(
                "INSERT INTO users VALUES (?, ?, ?, ?, ?, ?)",
                (clean, key, password_hash, salt, utc_now(), utc_now()),
            )
        return self._create_session(key)

    def login(self, username: str, password: str):
        clean = normalize_username(username)
        key = clean.casefold()
        with self._lock, self._connect() as connection:
            user = connection.execute("SELECT * FROM users WHERE username_key = ?", (key,)).fetchone()
        if not user:
            raise ValueError("Unknown username or incorrect password.")
        actual = hashlib.compare_digest(self._hash_password(password, user["salt"]), user["password_hash"])
        if not actual:
            raise ValueError("Unknown username or incorrect password.")
        return self._create_session(key)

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

    def authenticate(self, authorization: str | None):
        if not authorization or not authorization.startswith("Bearer "):
            raise PermissionError("Sign in required.")
        token = authorization[7:].strip()
        with self._lock:
            username_key = self._tokens.get(token)
        if not username_key:
            raise PermissionError("Sign in required.")
        return username_key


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
            if path == "/register":
                result = self.server.chat.register(data.get("username", ""), data.get("password", ""))
            elif path == "/login":
                result = self.server.chat.login(data.get("username", ""), data.get("password", ""))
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
    args = parser.parse_args()
    chat = ArchChatServer(args.database, args.host, args.port)
    server = HTTPArchChatServer((args.host, args.port), chat)
    print(f"Arch Chat server listening on http://{args.host}:{args.port}")
    server.serve_forever()


if __name__ == "__main__":
    main()
