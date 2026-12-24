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

    def test_login_accepts_correct_password_and_rejects_incorrect_password(self):
        self.chat.register("login_user", "password123")
        session = self.chat.login("login_user", "password123")
        self.assertEqual(self.chat.authenticate(f"Bearer {session['token']}"), "login_user")
        with self.assertRaisesRegex(ValueError, "incorrect password"):
            self.chat.login("login_user", "wrong-password")

    def test_change_username_updates_relationships_and_reserves_old_name(self):
        alice = self.chat.register("alice", "password123")
        self.chat.register("bob", "password456")
        self.chat.friend_request("alice", "bob")
        self.chat.friend_decision("bob", "alice", True)
        self.chat.send_message("alice", "bob", "before rename")

        changed = self.chat.change_username("alice", "alice_new")

        self.assertEqual(changed["username"], "alice_new")
        self.assertEqual(self.chat.authenticate(f"Bearer {alice['token']}"), "alice_new")
        self.assertEqual(self.chat.friends("alice_new")["friends"][0]["username"], "bob")
        self.assertEqual(self.chat.poll("bob", 0)["messages"][0]["sender_name"], "alice_new")
        with self.assertRaisesRegex(ValueError, "already been used"):
            self.chat.register("alice", "anotherpassword")

    def test_verified_registration_accepts_email_code(self):
        sent_codes = []
        verified_server = ArchChatServer(
            Path(self.temp_dir.name) / "verified.sqlite3",
            mail_sender=lambda recipient, code: sent_codes.append((recipient, code)),
        )
        verified_server.request_verification("verified_user", "user@example.com")
        session = verified_server.register(
            "verified_user",
            "password123",
            "user@example.com",
            sent_codes[0][1],
        )
        self.assertEqual(sent_codes[0][0], "user@example.com")
        self.assertEqual(verified_server.authenticate(f"Bearer {session['token']}"), "verified_user")

    def test_logout_invalidates_session(self):
        session = self.chat.register("logout_user", "password123")
        authorization = f"Bearer {session['token']}"
        self.assertTrue(self.chat.logout(authorization)["signed_out"])
        with self.assertRaises(PermissionError):
            self.chat.authenticate(authorization)


if __name__ == "__main__":
    unittest.main()
