import unittest
from pathlib import Path
import tempfile
from unittest.mock import call, patch

from PySide6.QtGui import QImage
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QMessageBox, QPushButton

from archchat.profile import ProfileStore
from archchat.store import ChatStore
from archchat.ui import AccountDialog, EmojiPicker, SettingsDialog, TenorGifDialog, _display_name, _is_owner
from archchat.ui import MainWindow, WallpaperViewport, _style_message_box
from archchat.updater import ReleaseUpdate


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

    def test_check_updates_action_starts_manual_check(self):
        with tempfile.TemporaryDirectory() as directory:
            profile = ProfileStore(Path(directory) / "profile.json")
            profile.save_username("north_star")
            store = ChatStore(Path(directory) / "chat.sqlite3")
            window = MainWindow(store, profile)
            try:
                check_result = SettingsDialog.CHECK_UPDATES
                with patch("archchat.ui.SettingsDialog") as dialog_type:
                    dialog_type.SIGN_OUT = SettingsDialog.SIGN_OUT
                    dialog_type.CHECK_UPDATES = check_result
                    dialog_type.return_value.exec.return_value = check_result
                    with patch.object(window, "check_for_updates") as check_updates:
                        window.open_settings()
                check_updates.assert_called_once_with(manual=True)
            finally:
                window.close()
                store.close()

    def test_available_update_prompts_yes_or_no_and_installs_only_on_yes(self):
        with tempfile.TemporaryDirectory() as directory:
            profile = ProfileStore(Path(directory) / "profile.json")
            profile.save_username("north_star")
            store = ChatStore(Path(directory) / "chat.sqlite3")
            window = MainWindow(store, profile)
            update = ReleaseUpdate("1.2.0", "https://github.com/example/update.whl", "a" * 64, "update.whl")
            yes_value = QMessageBox.StandardButton.Yes
            no_value = QMessageBox.StandardButton.No
            try:
                with patch("archchat.ui.QMessageBox") as message_box, patch(
                    "archchat.ui._style_message_box"
                ), patch.object(window, "_install_update") as install_update:
                    message_box.StandardButton = QMessageBox.StandardButton
                    message_box.Icon = QMessageBox.Icon
                    yes_button, no_button = object(), object()
                    message_box.return_value.addButton.side_effect = [yes_button, no_button]
                    message_box.return_value.clickedButton.return_value = yes_button
                    window._on_update_checked(update)
                    self.assertEqual(
                        message_box.return_value.addButton.call_args_list,
                        [
                            call(yes_value),
                            call(no_value),
                        ],
                    )
                    install_update.assert_called_once_with(update)

                    message_box.return_value.reset_mock()
                    message_box.return_value.addButton.side_effect = [yes_button, no_button]
                    message_box.return_value.clickedButton.return_value = no_button
                    window._on_update_checked(update)
                    install_update.assert_called_once_with(update)
            finally:
                window.close()
                store.close()

    def test_manual_check_reports_when_no_update_is_available(self):
        with tempfile.TemporaryDirectory() as directory:
            profile = ProfileStore(Path(directory) / "profile.json")
            profile.save_username("north_star")
            store = ChatStore(Path(directory) / "chat.sqlite3")
            window = MainWindow(store, profile, "BluePrismm/Arch-Chat")
            window.manual_update_check = True
            try:
                with patch("archchat.ui._show_message") as show_message:
                    window._on_update_checked(None)
                self.assertFalse(window.manual_update_check)
                self.assertIn("No newer stable release", show_message.call_args.args[2])
            finally:
                window.close()
                store.close()

    def test_account_dialog_registers_using_its_server_field(self):
        with tempfile.TemporaryDirectory() as directory:
            profile = ProfileStore(Path(directory) / "profile.json")
            dialog = AccountDialog(profile)
            dialog.account_server_input.setText("http://127.0.0.1:8765")
            dialog.username_input.setText("north_star")
            dialog.password_input.setText("password123")
            with patch("archchat.ui.ArchChatClient") as client_type:
                client_type.return_value.register.return_value = {
                    "username": "north_star",
                    "token": "session-token",
                }
                dialog._authenticate(True)
            client_type.return_value.register.assert_called_once_with("north_star", "password123")
            self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
            self.assertEqual(profile.server_url, "http://127.0.0.1:8765")
            self.assertEqual(profile.account_token, "session-token")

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
