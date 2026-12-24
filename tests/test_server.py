import tempfile
import unittest
from pathlib import Path

from archchat.server import ArchChatServer


class ArchChatServerTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.chat = ArchChatServer(Path(self.temp_dir.name) / "server.sqlite3")

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_register_login_friend_request_and_message(self):
        alice = self.chat.register("alice", "password123")
        bob = self.chat.register("bob", "password456")
        self.chat.friend_request("alice", "bob")
        bob_requests = self.chat.friends("bob")["friends"]
        self.assertTrue(any(item["incoming"] for item in bob_requests))
        self.chat.friend_decision("bob", "alice", True)
        sent = self.chat.send_message("alice", "bob", "hello bob")
        polled = self.chat.poll("bob", 0)
        self.assertTrue(sent["sent"])
        self.assertEqual(polled["messages"][-1]["text"], "hello bob")

    def test_duplicate_user_is_rejected(self):
        self.chat.register("river", "password123")
        with self.assertRaises(ValueError):
            self.chat.register("RIVER", "anotherpassword")

    def test_logout_invalidates_session(self):
        session = self.chat.register("logout_user", "password123")
        authorization = f"Bearer {session['token']}"
        self.assertTrue(self.chat.logout(authorization)["signed_out"])
        with self.assertRaises(PermissionError):
            self.chat.authenticate(authorization)


if __name__ == "__main__":
    unittest.main()
