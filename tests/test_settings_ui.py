import unittest
from pathlib import Path
import tempfile
from unittest.mock import call, patch

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QImage, QPalette
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QMessageBox, QPushButton
from PySide6.QtGui import QKeyEvent

from archchat.profile import ProfileStore
from archchat.store import ChatStore
from archchat.network import NetworkError
from archchat.ui import (
    AccountDialog,
    EmojiPicker,
    GamesDialog,
    MainWindow,
    MinesweeperDialog,
    SettingsDialog,
    SnakeBoard,
    TenorGifDialog,
    WallpaperViewport,
    _display_name,
    _is_owner,
    _style_message_box,
)
from archchat.updater import ReleaseUpdate


class SettingsUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_games_picker_selects_a_game_and_main_window_launches_it(self):
        picker = GamesDialog()
        snake_button = picker.findChild(QPushButton, "snakeButton")
        self.assertIsNotNone(snake_button)
        snake_button.click()
        self.assertEqual(picker.selected_game, "Snake")
        self.assertEqual(picker.result(), QDialog.DialogCode.Accepted)

        with tempfile.TemporaryDirectory() as directory:
            profile = ProfileStore(Path(directory) / "profile.json")
            profile.save_username("north_star")
            store = ChatStore(Path(directory) / "chat.sqlite3")
            window = MainWindow(store, profile)
            try:
                with patch("archchat.ui.GamesDialog") as picker_type, patch("archchat.ui.SnakeDialog") as snake_type:
                    picker_type.return_value.exec.return_value = QDialog.DialogCode.Accepted
                    picker_type.return_value.selected_game = "Snake"
                    window.open_games()
                snake_type.assert_called_once_with(window)
                snake_type.return_value.exec.assert_called_once_with()
            finally:
                window.close()
                store.close()

    def test_minesweeper_reveals_numbers_and_toggles_flags(self):
        dialog = MinesweeperDialog()
        try:
            dialog.mines = {(0, 1)}
            dialog._reveal(0, 0)
            self.assertEqual(dialog.cells[(0, 0)].text(), "1")
            self.assertIn((0, 0), dialog.revealed)

            dialog._toggle_flag(1, 1)
            self.assertIn((1, 1), dialog.flags)
            self.assertEqual(dialog.mine_counter.text(), "Mines: 9")
        finally:
            dialog.close()

    def test_snake_moves_eats_food_and_stops_at_wall(self):
        board = SnakeBoard()
        try:
            board.snake = [(2, 2), (1, 2), (0, 2)]
            board.direction = (1, 0)
            board.food = (3, 2)
            board._advance()
            self.assertEqual(board.snake[0], (3, 2))
            self.assertEqual(board.score, 1)
            self.assertEqual(len(board.snake), 4)

            board.snake = [(19, 5), (18, 5)]
            board.direction = (1, 0)
            board.food = (4, 4)
            board._advance()
            self.assertTrue(board.game_over)
            self.assertFalse(board.timer.isActive())
        finally:
            board.close()

    def test_snake_rejects_reverse_direction(self):
        board = SnakeBoard()
        try:
            board.direction = (1, 0)
            reverse = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Left, Qt.KeyboardModifier.NoModifier)
            board.keyPressEvent(reverse)
            self.assertEqual(board.direction, (1, 0))

            turn = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Up, Qt.KeyboardModifier.NoModifier)
            board.keyPressEvent(turn)
            self.assertEqual(board.direction, (0, -1))
        finally:
            board.close()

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
            with patch("archchat.ui.ArchChatClient") as client_type, patch(
                "archchat.ui._show_message"
            ) as show_message:
                client_type.return_value.register.return_value = {
                    "username": "north_star",
                    "token": "session-token",
                }
                dialog._authenticate(True)
            client_type.return_value.register.assert_called_once_with("north_star", "password123")
            self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
            self.assertEqual(profile.server_url, "http://127.0.0.1:8765")
            self.assertEqual(profile.account_token, "session-token")
            self.assertIn("You have signed in successfully", show_message.call_args.args[2])

    def test_account_dialog_explains_incorrect_credentials(self):
        with tempfile.TemporaryDirectory() as directory:
            profile = ProfileStore(Path(directory) / "profile.json")
            dialog = AccountDialog(profile)
            dialog.account_server_input.setText("http://127.0.0.1:8765")
            dialog.username_input.setText("north_star")
            dialog.password_input.setText("wrong-password")
            with patch("archchat.ui.ArchChatClient") as client_type, patch(
                "archchat.ui._show_message"
            ) as show_message:
                client_type.return_value.login.side_effect = NetworkError("Unknown username or incorrect password.")
                dialog._authenticate(False)
            self.assertIn("Unknown username or incorrect password", show_message.call_args.args[2])
            self.assertIn("Passwords are case-sensitive", show_message.call_args.args[4])
            self.assertNotEqual(dialog.result(), QDialog.DialogCode.Accepted)

    def test_settings_account_sign_in_shows_success_confirmation(self):
        with tempfile.TemporaryDirectory() as directory:
            profile = ProfileStore(Path(directory) / "profile.json")
            dialog = SettingsDialog("dark", None, profile_store=profile)
            dialog.account_server_input.setText("http://127.0.0.1:8765")
            dialog.account_username_input.setText("north_star")
            dialog.account_password_input.setText("password123")
            with patch("archchat.ui.ArchChatClient") as client_type, patch(
                "archchat.ui._show_message"
            ) as show_message:
                client_type.return_value.login.return_value = {
                    "username": "north_star",
                    "token": "session-token",
                }
                dialog._authenticate_account(False)
            self.assertIn("You have signed in successfully", show_message.call_args.args[2])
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

    def test_profile_picture_controls_require_sign_in(self):
        with tempfile.TemporaryDirectory() as directory:
            profile = ProfileStore(Path(directory) / "profile.json")
            signed_out = SettingsDialog("dark", None, profile_store=profile)
            choose = next(button for button in signed_out.findChildren(QPushButton) if button.text() == "Choose PNG…")
            remove = next(button for button in signed_out.findChildren(QPushButton) if button.text() == "Remove picture")
            self.assertFalse(choose.isEnabled())
            self.assertFalse(remove.isEnabled())

            with patch("archchat.ui._show_message") as show_message:
                signed_out.choose_avatar()
                signed_out.remove_avatar()
            self.assertEqual(show_message.call_count, 2)
            self.assertIsNone(signed_out.avatar_source)

            profile.save_account_token("active-session")
            signed_in = SettingsDialog("dark", None, profile_store=profile)
            choose = next(button for button in signed_in.findChildren(QPushButton) if button.text() == "Choose PNG…")
            remove = next(button for button in signed_in.findChildren(QPushButton) if button.text() == "Remove picture")
            self.assertTrue(choose.isEnabled())
            self.assertTrue(remove.isEnabled())
            self.assertTrue(any(button.text() == "Change username" for button in signed_in.findChildren(QPushButton)))
            signed_out.close()
            signed_in.close()

    def test_username_change_saves_to_authenticated_account(self):
        with tempfile.TemporaryDirectory() as directory:
            profile = ProfileStore(Path(directory) / "profile.json")
            profile.save_username("old_name")
            profile.save_server_url("http://127.0.0.1:8765")
            profile.save_account_token("active-session")
            dialog = SettingsDialog("dark", None, profile_store=profile)
            dialog.account_username_input.setText("new_name")
            with patch("archchat.ui.ArchChatClient") as client_type, patch(
                "archchat.ui._show_message"
            ):
                client_type.return_value.change_username.return_value = {"username": "new_name"}
                dialog._change_account_username()
            client_type.assert_called_once_with("http://127.0.0.1:8765", "active-session")
            client_type.return_value.change_username.assert_called_once_with("new_name")
            self.assertEqual(profile.username, "new_name")
            self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
            dialog.close()

    def test_message_box_text_colors_follow_theme(self):
        for theme, expected in (("dark", "#ffffff"), ("light", "#000000")):
            with self.subTest(theme=theme):
                box = QMessageBox()
                box.setText("Update status")
                _style_message_box(box, theme)
                label = box.findChild(QLabel, "qt_msgbox_label")
                self.assertIsNotNone(label)
                self.assertEqual(label.palette().color(label.foregroundRole()).name(), expected)

    def test_main_window_applies_saved_theme_on_startup(self):
        for theme, expected_base in (("dark", "#111820"), ("light", "#ffffff")):
            with self.subTest(theme=theme), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                profile = ProfileStore(root / "profile.json")
                profile.save_theme(theme)
                store = ChatStore(root / "chat.sqlite3")
                window = MainWindow(store, profile)
                try:
                    self.assertIn("QListWidget", window.styleSheet())
                    self.assertEqual(
                        self.app.palette().color(QPalette.ColorRole.Base).name(),
                        expected_base,
                    )
                finally:
                    window.close()
                    store.close()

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
