import tempfile
import threading
import unittest
from pathlib import Path

from archchat.network import ArchChatClient, NetworkError
from archchat.server import ArchChatServer, HTTPArchChatServer


class ArchChatAuthHttpTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        chat = ArchChatServer(Path(self.temp_dir.name) / "server.sqlite3")
        self.server = HTTPArchChatServer(("127.0.0.1", 0), chat)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        host, port = self.server.server_address
        self.client = ArchChatClient(f"http://{host}:{port}")

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.temp_dir.cleanup()

    def test_register_sign_in_and_sign_out(self):
        registered = self.client.register("auth_user", "password123")
        self.assertEqual(registered["username"], "auth_user")
        self.assertTrue(self.client.token)

        self.assertTrue(self.client.logout()["signed_out"])
        self.assertIsNone(self.client.token)
        with self.assertRaises(NetworkError):
            self.client.heartbeat()

        signed_in = self.client.login("auth_user", "password123")
        self.assertEqual(signed_in["username"], "auth_user")
        self.assertTrue(self.client.token)

        with self.assertRaises(NetworkError):
            self.client.login("auth_user", "incorrect-password")

    def test_missing_session_fields_report_a_server_response_error(self):
        with unittest.mock.patch.object(self.client, "_request", return_value={"username": "auth_user"}):
            with self.assertRaisesRegex(NetworkError, "incomplete account response"):
                self.client.login("auth_user", "password123")
        self.assertIsNone(self.client.token)

    def test_username_change_updates_the_authenticated_session(self):
        self.client.register("rename_user", "password123")
        result = self.client.change_username("renamed_user")
        self.assertEqual(result["username"], "renamed_user")
        self.assertTrue(self.client.heartbeat()["online"])
        with self.assertRaises(NetworkError):
            self.client.login("rename_user", "password123")
        self.assertEqual(self.client.login("renamed_user", "password123")["username"], "renamed_user")


if __name__ == "__main__":
    unittest.main()