import unittest
from pathlib import Path
import tempfile

from PySide6.QtGui import QImage
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QMessageBox, QPushButton

from archchat.profile import ProfileStore
from archchat.store import ChatStore
from archchat.ui import EmojiPicker, SettingsDialog, TenorGifDialog, _display_name, _is_owner
from archchat.ui import MainWindow, WallpaperViewport, _style_message_box


class SettingsUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_check_updates_button_returns_update_action(self):
        dialog = SettingsDialog("dark", None)
        button = dialog.findChild(QPushButton, "checkUpdatesButton")
        self.assertIsNotNone(button)
        button.click()
        self.assertEqual(dialog.result(), SettingsDialog.CHECK_UPDATES)
        self.assertNotEqual(dialog.result(), QDialog.DialogCode.Accepted)

    def test_emoji_picker_offers_multiple_emojis(self):
        picker = EmojiPicker()
        choices = picker.findChildren(QPushButton, "emojiOption")
        self.assertGreaterEqual(len(choices), 20)
        self.assertTrue(all(button.toolTip() for button in choices))

    def test_tenor_picker_loads_saved_api_key(self):
        with tempfile.TemporaryDirectory() as directory:
            profile = ProfileStore(Path(directory) / "profile.json")
            profile.save_tenor_api_key("tenor-test-key")
            dialog = TenorGifDialog(profile)
            self.assertEqual(dialog.api_key_input.text(), "tenor-test-key")
            self.assertIsNotNone(dialog.findChild(QPushButton, "primaryButton"))

    def test_settings_offer_background_upload_and_removal(self):
        dialog = SettingsDialog("dark", None)
        self.assertIsNotNone(dialog.findChild(QPushButton, "chooseBackgroundButton"))
        self.assertIsNotNone(dialog.findChild(QPushButton, "removeBackgroundButton"))
        self.assertEqual(dialog.background_status.text(), "Default")

    def test_message_box_text_colors_follow_theme(self):
        for theme, expected in (("dark", "#ffffff"), ("light", "#000000")):
            with self.subTest(theme=theme):
                box = QMessageBox()
                box.setText("Update status")
                _style_message_box(box, theme)
                label = box.findChild(QLabel, "qt_msgbox_label")
                self.assertIsNotNone(label)
                self.assertEqual(label.palette().color(label.foregroundRole()).name(), expected)

    def test_theme_marks_are_transparent_and_valid(self):
        assets = Path(__file__).parents[1] / "archchat" / "assets"
        for filename, line_color in (("arch-chat-dark.svg", "#1793d1"), ("arch-chat-light.svg", "#1793d1")):
            with self.subTest(filename=filename):
                source = (assets / filename).read_text(encoding="utf-8")
                renderer = QSvgRenderer(str(assets / filename))
                self.assertTrue(renderer.isValid())
                self.assertFalse(renderer.defaultSize().isEmpty())
                self.assertNotIn("<rect", source)
                self.assertIn(line_color, source)

    def test_saved_wallpaper_is_used_by_chat_viewport(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            image_path = root / "wallpaper.png"
            image = QImage(20, 20, QImage.Format.Format_RGBA8888)
            image.fill(0xFF336699)
            self.assertTrue(image.save(str(image_path), "PNG"))

            profile = ProfileStore(root / "profile.json")
            profile.save_username("local_user")
            profile.save_background(image_path)
            store = ChatStore(root / "chat.sqlite3")
            window = MainWindow(store, profile)
            try:
                footer = window.findChild(QLabel, "inboxFooter")
                self.assertIsNotNone(footer)
                self.assertIn("v", footer.text())
                self.assertIsInstance(window.message_body, WallpaperViewport)
                self.assertEqual(window.wallpaper_viewport.background_path, profile.background_path)
                wallpaper_pixels = window.message_body.grab().toImage()
                self.assertNotEqual(wallpaper_pixels.pixelColor(20, 20).name(), "#313338")
                window.apply_theme("light")
                self.assertEqual(window.wallpaper_viewport.theme, "light")
                window.apply_theme("dark")
                self.assertTrue(window.logo_widget.renderer().isValid())
            finally:
                window.close()
                store.close()

    def test_owner_tag_requires_exact_username(self):
        self.assertTrue(_is_owner("That1George"))
        self.assertTrue(_is_owner("@That1George"))
        self.assertFalse(_is_owner("that1george"))
        self.assertFalse(_is_owner("That1George1"))
        self.assertEqual(_display_name("That1George"), "That1George [OWNER]")


if __name__ == "__main__":
    unittest.main()
