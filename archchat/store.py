from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
import shutil
import sqlite3
from uuid import uuid4

from archchat.profile import normalize_username


@dataclass(frozen=True)
class Message:
    id: str
    text: str
    sent_at: str
    mine: bool
    media_path: Path | None = None
    media_kind: str | None = None


@dataclass(frozen=True)
class Conversation:
    id: str
    name: str
    handle: str
    avatar: str
    color: str
    updated_at: str
    unread: int
    messages: list[Message]


def _timestamp(minutes_ago: int = 0) -> str:
    value = datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)
    return value.isoformat(timespec="seconds")


class ChatStore:
    def __init__(self, path: Path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(path)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA foreign_keys = ON")
        self.data_dir = path.parent
        self._create_schema()
        self._remove_demo_data()

    def _create_schema(self) -> None:
        with self.connection:
            self.connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS conversations (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    handle TEXT NOT NULL,
                    avatar TEXT NOT NULL,
                    color TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    unread INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS messages (
                    id TEXT PRIMARY KEY,
                    conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
                    text TEXT NOT NULL,
                    sent_at TEXT NOT NULL,
                    mine INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS message_attachments (
                    message_id TEXT PRIMARY KEY REFERENCES messages(id) ON DELETE CASCADE,
                    relative_path TEXT NOT NULL,
                    media_kind TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS messages_by_conversation
                    ON messages(conversation_id, sent_at);
                CREATE TABLE IF NOT EXISTS friends (
                    username TEXT NOT NULL,
                    username_key TEXT PRIMARY KEY,
                    added_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS group_members (
                    conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
                    username TEXT NOT NULL,
                    username_key TEXT NOT NULL,
                    PRIMARY KEY (conversation_id, username_key)
                );
                """
            )

    def _remove_demo_data(self) -> None:
        with self.connection:
            self.connection.execute(
                "DELETE FROM conversations WHERE id IN ('mara', 'devon', 'studio', 'eli')"
            )

    def list_conversations(self) -> list[Conversation]:
        rows = self.connection.execute(
            "SELECT * FROM conversations ORDER BY updated_at DESC"
        ).fetchall()
        conversations = []
        for row in rows:
            message_rows = self.connection.execute(
                "SELECT messages.*, message_attachments.relative_path, message_attachments.media_kind "
                "FROM messages LEFT JOIN message_attachments ON messages.id = message_attachments.message_id "
                "WHERE conversation_id = ? ORDER BY messages.sent_at, messages.rowid",
                (row["id"],),
            ).fetchall()
            messages = [
                Message(
                    item["id"], item["text"], item["sent_at"], bool(item["mine"]),
                    self.data_dir / item["relative_path"] if item["relative_path"] else None,
                    item["media_kind"],
                )
                for item in message_rows
            ]
            conversations.append(Conversation(
                row["id"], row["name"], row["handle"], row["avatar"], row["color"],
                row["updated_at"], row["unread"], messages,
            ))
        return conversations

    def send_message(
        self,
        conversation_id: str,
        text: str,
        attachment_path: Path | None = None,
        media_kind: str | None = None,
    ) -> None:
        clean_text = text.strip()
        if attachment_path is None and not clean_text:
            return
        source = Path(attachment_path) if attachment_path else None
        if source is not None:
            expected = {"sticker": (".png", b"\x89PNG\r\n\x1a\n"), "gif": (".gif", (b"GIF87a", b"GIF89a"))}
            if media_kind not in expected or source.suffix.lower() != expected[media_kind][0] or not source.is_file():
                raise ValueError("Choose a valid PNG sticker or GIF file.")
            if source.stat().st_size > 20 * 1024 * 1024:
                raise ValueError("Media files must be 20 MB or smaller.")
            with source.open("rb") as media_file:
                header = media_file.read(8)
            signature = expected[media_kind][1]
            if not any(header.startswith(value) for value in (signature if isinstance(signature, tuple) else (signature,))):
                raise ValueError(f"The selected file is not a valid {media_kind.upper()}.")
        sent_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        message_id = str(uuid4())
        relative_path = None
        destination = None
        if source is not None:
            relative_path = Path("attachments") / f"{message_id}{source.suffix.lower()}"
            destination = self.data_dir / relative_path
            destination.parent.mkdir(parents=True, exist_ok=True)
            temporary_path = destination.with_suffix(destination.suffix + ".tmp")
            shutil.copyfile(source, temporary_path)
            temporary_path.replace(destination)
        with self.connection:
            exists = self.connection.execute(
                "SELECT 1 FROM conversations WHERE id = ?", (conversation_id,)
            ).fetchone()
            if not exists:
                if destination:
                    destination.unlink(missing_ok=True)
                return
            self.connection.execute(
                "INSERT INTO messages VALUES (?, ?, ?, ?, 1)",
                (message_id, conversation_id, clean_text, sent_at),
            )
            if relative_path is not None:
                self.connection.execute(
                    "INSERT INTO message_attachments VALUES (?, ?, ?)",
                    (message_id, relative_path.as_posix(), media_kind),
                )
            self.connection.execute(
                "UPDATE conversations SET updated_at = ?, unread = 0 WHERE id = ?",
                (sent_at, conversation_id),
            )

    def add_friend(self, username: str) -> str:
        clean_username = normalize_username(username)
        username_key = clean_username.casefold()
        if self.connection.execute(
            "SELECT 1 FROM friends WHERE username_key = ?", (username_key,)
        ).fetchone():
            raise ValueError("That username is already in your friends list.")

        conversation_id = str(uuid4())
        colors = ("#36c8d8", "#9b7bff", "#d88751", "#62b982", "#e06cae")
        color = colors[sum(ord(character) for character in username_key) % len(colors)]
        existing = self.connection.execute(
            "SELECT id FROM conversations WHERE lower(handle) = ?",
            (f"@{username_key}",),
        ).fetchone()
        if existing:
            conversation_id = existing["id"]

        with self.connection:
            self.connection.execute(
                "INSERT INTO friends VALUES (?, ?, ?)",
                (clean_username, username_key, _timestamp()),
            )
            if not existing:
                self.connection.execute(
                    "INSERT INTO conversations VALUES (?, ?, ?, ?, ?, ?, 0)",
                    (conversation_id, clean_username, f"@{clean_username}", clean_username[:2].upper(), color, _timestamp()),
                )
        return conversation_id

    def ensure_friend(self, username: str) -> str:
        clean_username = normalize_username(username)
        username_key = clean_username.casefold()
        existing_friend = self.connection.execute(
            "SELECT 1 FROM friends WHERE username_key = ?", (username_key,)
        ).fetchone()
        if existing_friend:
            existing = self.connection.execute(
                "SELECT id FROM conversations WHERE lower(handle) = ?",
                (f"@{username_key}",),
            ).fetchone()
            return existing["id"] if existing else self.add_friend(clean_username)
        return self.add_friend(clean_username)

    def list_friends(self) -> list[str]:
        rows = self.connection.execute(
            "SELECT username FROM friends ORDER BY username_key"
        ).fetchall()
        return [row["username"] for row in rows]

    def mark_read(self, conversation_id: str) -> None:
        with self.connection:
            self.connection.execute(
                "UPDATE conversations SET unread = 0 WHERE id = ?", (conversation_id,)
            )

    def receive_message(self, sender: str, text: str, sent_at: str | None = None) -> str:
        conversation_id = self.ensure_friend(sender)
        clean_text = text.strip()
        if not clean_text:
            return conversation_id
        actual_time = sent_at or datetime.now(timezone.utc).isoformat(timespec="seconds")
        message_id = str(uuid4())
        with self.connection:
            self.connection.execute(
                "INSERT OR IGNORE INTO messages VALUES (?, ?, ?, ?, 0)",
                (message_id, conversation_id, clean_text, actual_time),
            )
            self.connection.execute(
                "UPDATE conversations SET updated_at = ?, unread = unread + 1 WHERE id = ?",
                (actual_time, conversation_id),
            )
        return conversation_id

    def create_group(self, name: str, usernames: list[str]) -> str:
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Enter a group name.")
        clean_members = []
        seen = set()
        for username in usernames:
            clean_username = normalize_username(username)
            username_key = clean_username.casefold()
            if username_key not in seen:
                clean_members.append((clean_username, username_key))
                seen.add(username_key)
        if len(clean_members) < 2:
            raise ValueError("Select at least two friends for a group.")

        conversation_id = str(uuid4())
        handle = ", ".join(f"@{username}" for username, _ in clean_members)
        initials = "".join(part[0] for part in clean_name.split()[:2]).upper() or "G"
        with self.connection:
            self.connection.execute(
                "INSERT INTO conversations VALUES (?, ?, ?, ?, ?, ?, 0)",
                (conversation_id, clean_name, handle, initials, "#5865f2", _timestamp()),
            )
            self.connection.executemany(
                "INSERT INTO group_members VALUES (?, ?, ?)",
                [(conversation_id, username, username_key) for username, username_key in clean_members],
            )
        return conversation_id

    def list_group_members(self, conversation_id: str) -> list[str]:
        rows = self.connection.execute(
            "SELECT username FROM group_members WHERE conversation_id = ? ORDER BY username_key",
            (conversation_id,),
        ).fetchall()
        return [row["username"] for row in rows]

    def remove_friend(self, username: str) -> None:
        clean_username = normalize_username(username)
        username_key = clean_username.casefold()
        handle = f"@{clean_username}".casefold()
        with self.connection:
            self.connection.execute("DELETE FROM friends WHERE username_key = ?", (username_key,))
            direct = self.connection.execute(
                "SELECT id FROM conversations WHERE lower(handle) = ?", (handle,)
            ).fetchall()
            for row in direct:
                self.connection.execute("DELETE FROM conversations WHERE id = ?", (row["id"],))
            affected_groups = self.connection.execute(
                "SELECT DISTINCT conversation_id FROM group_members WHERE username_key = ?",
                (username_key,),
            ).fetchall()
            self.connection.execute(
                "DELETE FROM group_members WHERE username_key = ?", (username_key,)
            )
            for row in affected_groups:
                remaining = self.connection.execute(
                    "SELECT COUNT(*) AS count FROM group_members WHERE conversation_id = ?",
                    (row["conversation_id"],),
                ).fetchone()["count"]
                if remaining < 2:
                    self.connection.execute(
                        "DELETE FROM conversations WHERE id = ?", (row["conversation_id"],)
                    )
            empty_groups = self.connection.execute(
                "SELECT conversations.id FROM conversations "
                "LEFT JOIN group_members ON group_members.conversation_id = conversations.id "
                "WHERE group_members.conversation_id IS NULL"
            ).fetchall()
            for row in empty_groups:
                self.connection.execute("DELETE FROM conversations WHERE id = ?", (row["id"],))

    def remove_conversation(self, conversation_id: str) -> None:
        with self.connection:
            self.connection.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,))

    def close(self) -> None:
        self.connection.close()
