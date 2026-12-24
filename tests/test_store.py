import tempfile
import unittest
from pathlib import Path

from PySide6.QtGui import QImage

from archchat.store import ChatStore


class ChatStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database = Path(self.temp_dir.name) / "chat.sqlite3"
        self.store = ChatStore(self.database)

    def tearDown(self):
        self.store.close()
        self.temp_dir.cleanup()

    def test_new_database_starts_without_demo_conversations(self):
        self.assertEqual(self.store.list_conversations(), [])

    def test_old_demo_conversations_are_removed(self):
        with self.store.connection:
            self.store.connection.execute(
                "INSERT INTO conversations VALUES ('mara', 'Mara Voss', '@maravoss', 'MV', '#bd5d3a', '2026-01-01T00:00:00+00:00', 0)"
            )
            self.store.connection.execute(
                "INSERT INTO messages VALUES ('demo-message', 'mara', 'demo text', '2026-01-01T00:00:00+00:00', 0)"
            )
        self.store.close()
        self.store = ChatStore(self.database)
        self.assertEqual(self.store.list_conversations(), [])

    def test_send_persists_message_and_updates_conversation(self):
        friend_id = self.store.add_friend("river")
        self.store.send_message(friend_id, "  See you soon  ")
        river = next(item for item in self.store.list_conversations() if item.id == friend_id)
        self.assertEqual(river.messages[-1].text, "See you soon")
        self.assertTrue(river.messages[-1].mine)
        self.assertEqual(river.unread, 0)

    def test_png_sticker_is_copied_and_persists_with_message(self):
        friend_id = self.store.add_friend("river")
        source = Path(self.temp_dir.name) / "sticker.png"
        image = QImage(12, 8, QImage.Format.Format_RGBA8888)
        image.fill(0xFF42A5F5)
        self.assertTrue(image.save(str(source), "PNG"))

        self.store.send_message(friend_id, "", source, "sticker")
        message = next(item for item in self.store.list_conversations() if item.id == friend_id).messages[-1]
        self.assertEqual(message.media_kind, "sticker")
        self.assertTrue(message.media_path.is_file())
        self.assertNotEqual(message.media_path, source)

        self.store.close()
        self.store = ChatStore(self.database)
        loaded = next(item for item in self.store.list_conversations() if item.id == friend_id).messages[-1]
        self.assertEqual(loaded.media_kind, "sticker")
        self.assertTrue(loaded.media_path.is_file())

    def test_invalid_sticker_is_rejected(self):
        friend_id = self.store.add_friend("river")
        source = Path(self.temp_dir.name) / "invalid.png"
        source.write_bytes(b"not a PNG")
        with self.assertRaises(ValueError):
            self.store.send_message(friend_id, "", source, "sticker")

    def test_add_friend_and_mark_read(self):
        conversation_id = self.store.add_friend("  @Rowan_Lee ")
        conversation = next(item for item in self.store.list_conversations() if item.id == conversation_id)
        self.assertEqual(conversation.name, "Rowan_Lee")
        self.assertEqual(conversation.handle, "@Rowan_Lee")
        self.assertEqual(conversation.messages, [])
        self.assertEqual(self.store.list_friends(), ["Rowan_Lee"])
        self.store.close()
        self.store = ChatStore(self.database)
        self.assertEqual(self.store.list_friends(), ["Rowan_Lee"])
        self.store.mark_read(conversation_id)

    def test_duplicate_friend_is_rejected_case_insensitively(self):
        self.store.add_friend("river")
        with self.assertRaises(ValueError):
            self.store.add_friend("RIVER")

    def test_blank_message_and_name_are_ignored(self):
        friend_id = self.store.add_friend("river")
        self.store.send_message(friend_id, "  ")
        river = next(item for item in self.store.list_conversations() if item.id == friend_id)
        self.assertEqual(river.messages, [])

    def test_create_group_and_remove_friend(self):
        self.store.add_friend("river")
        self.store.add_friend("mara")
        group_id = self.store.create_group("Road trip", ["river", "mara"])
        self.assertEqual(set(self.store.list_group_members(group_id)), {"river", "mara"})
        self.store.remove_friend("river")
        self.assertEqual(self.store.list_friends(), ["mara"])
        self.assertEqual(self.store.list_group_members(group_id), [])

    def test_remove_conversation(self):
        conversation_id = self.store.add_friend("river")
        self.store.remove_conversation(conversation_id)
        self.assertNotIn(conversation_id, [item.id for item in self.store.list_conversations()])


if __name__ == "__main__":
    unittest.main()
