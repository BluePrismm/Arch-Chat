import tempfile
import unittest
from pathlib import Path

from PySide6.QtGui import QImage

from archchat.profile import ProfileStore, normalize_username


class ProfileStoreTests(unittest.TestCase):
    def test_username_is_saved_in_custom_json_file(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            profile_path = Path(temp_dir) / "profile.json"
            profile = ProfileStore(profile_path)
            self.assertIsNone(profile.username)
            self.assertEqual(profile.save_username("@north_star"), "north_star")
            self.assertEqual(profile.username, "north_star")
            self.assertIn('"username": "north_star"', profile_path.read_text(encoding="utf-8"))

    def test_invalid_usernames_are_rejected(self):
        for username in ("ab", "has spaces", "bad/name", "x" * 25):
            with self.subTest(username=username), self.assertRaises(ValueError):
                normalize_username(username)

    def test_theme_is_preserved_when_username_changes(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            profile = ProfileStore(Path(temp_dir) / "profile.json")
            profile.save_username("north_star")
            profile.save_theme("light")
            profile.save_username("new_name")
            self.assertEqual(profile.username, "new_name")
            self.assertEqual(profile.theme, "light")

    def test_tenor_api_key_is_saved_with_profile(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            profile_path = Path(temp_dir) / "profile.json"
            profile = ProfileStore(profile_path)
            profile.save_username("north_star")
            profile.save_tenor_api_key("  test-key  ")
            self.assertEqual(ProfileStore(profile_path).tenor_api_key, "test-key")
            profile.save_tenor_api_key("")
            self.assertIsNone(ProfileStore(profile_path).tenor_api_key)
            self.assertEqual(ProfileStore(profile_path).username, "north_star")

    def test_avatar_is_copied_and_survives_reload(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            source = root / "picked.png"
            image = QImage(4, 4, QImage.Format.Format_RGBA8888)
            image.fill(0xFF42A5F5)
            self.assertTrue(image.save(str(source), "PNG"))

            profile_path = root / "app-data" / "profile.json"
            profile = ProfileStore(profile_path)
            saved_path = profile.save_avatar(source)
            self.assertEqual(saved_path, root / "app-data" / "profile-picture.png")
            self.assertTrue(saved_path.is_file())
            self.assertEqual(ProfileStore(profile_path).avatar_path, saved_path)

            profile.clear_avatar()
            self.assertIsNone(ProfileStore(profile_path).avatar_path)
            self.assertFalse(saved_path.exists())

    def test_non_png_avatar_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            source = root / "not-really.png"
            source.write_bytes(b"not a PNG")
            profile = ProfileStore(root / "profile.json")
            with self.assertRaises(ValueError):
                profile.save_avatar(source)

    def test_chat_background_is_copied_persisted_and_removed(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            source = root / "wallpaper.png"
            image = QImage(12, 8, QImage.Format.Format_RGBA8888)
            image.fill(0xFF2A5577)
            self.assertTrue(image.save(str(source), "PNG"))

            profile_path = root / "app-data" / "profile.json"
            profile = ProfileStore(profile_path)
            background = profile.save_background(source)
            self.assertEqual(background.name, "chat-background.png")
            self.assertTrue(background.is_file())
            self.assertEqual(ProfileStore(profile_path).background_path, background)

            profile.clear_background()
            self.assertIsNone(ProfileStore(profile_path).background_path)
            self.assertFalse(background.exists())

    def test_background_with_mismatched_format_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            source = root / "fake.png"
            source.write_bytes(b"not an image")
            profile = ProfileStore(root / "profile.json")
            with self.assertRaises(ValueError):
                profile.save_background(source)

    def test_account_session_is_saved_together(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            profile_path = Path(temp_dir) / "profile.json"
            profile = ProfileStore(profile_path)
            self.assertEqual(
                profile.save_account_session("north_star", "http://127.0.0.1:8765/", "session-token"),
                "north_star",
            )
            reloaded = ProfileStore(profile_path)
            self.assertEqual(reloaded.username, "north_star")
            self.assertEqual(reloaded.server_url, "http://127.0.0.1:8765")
            self.assertEqual(reloaded.account_token, "session-token")


if __name__ == "__main__":
    unittest.main()
