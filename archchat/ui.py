from datetime import datetime
import json
import os
from pathlib import Path
import random
import tempfile
import webbrowser

from PySide6.QtCore import QRect, QSize, Qt, QTimer, QUrl, QUrlQuery, Signal
from PySide6.QtGui import QColor, QIcon, QImageReader, QKeyEvent, QMovie, QPainter, QPainterPath, QPalette, QPixmap
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PySide6.QtSvgWidgets import QSvgWidget
from PySide6.QtWidgets import (
    QButtonGroup,
    QApplication,
    QDialog,
    QFileDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QProgressDialog,
    QRadioButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
    QMenu,
)

from archchat.network import ArchChatClient, NetworkError
from archchat.profile import ProfileStore, normalize_username
from archchat.store import ChatStore, Conversation, Message
from archchat.updater import ReleaseChecker, ReleaseInstaller, ReleaseUpdate
from archchat import __version__


APP_STYLE_DARK = """
* { color: #f1f4f6; }
QMainWindow, QDialog, QMessageBox { background: #0e1117; color: #f1f4f6; }
QWidget#chatPanel { background: #0e1117; color: #f1f4f6; }
QWidget#rail { background: #090c11; }
QWidget#inbox { background: #141920; }
QWidget#chatHeader { background: #11161d; }
QLabel#chatName, QLabel#chatHandle { color: #f1f4f6; }
QLineEdit, QListWidget, QAbstractItemView {
    background: #111820;
    color: #f1f4f6;
    border: 1px solid #303c49;
    selection-background-color: #185b53;
    selection-color: #ffffff;
}
QLineEdit { padding: 6px 8px; border-radius: 4px; }
QLineEdit:focus { border-color: #35a997; }
QListWidget { outline: none; }
QListWidget::item { padding: 5px; }
QListWidget::item:selected, QAbstractItemView::item:selected { background: #185b53; color: #ffffff; }
QScrollArea { background: transparent; border: none; }
QPushButton {
    background: #1d252e;
    color: #f1f4f6;
    border: 1px solid #303c49;
    border-radius: 4px;
    padding: 5px 9px;
}
QPushButton:hover { background: #293640; border-color: #50616d; }
QPushButton:pressed { background: #34434e; }
QPushButton:disabled { background: #171d23; color: #78838d; border-color: #252e36; }
QPushButton#primaryButton { background: #176f65; color: #ffffff; border-color: #238a7d; }
QPushButton#primaryButton:hover { background: #1d8276; }
QPushButton#secondaryButton { background: #1d252e; color: #f1f4f6; }
QPushButton#conversationRow { background: transparent; border: none; text-align: left; }
QPushButton#activeFilter { background: #185b53; border-color: #287c70; }
QPushButton#filterButton, QPushButton#toolButton { background: transparent; border-color: transparent; }
QPushButton#newButton, QPushButton#sendButton { background: #176f65; color: #ffffff; border-color: #238a7d; }
QMenu { background: #171f27; color: #f1f4f6; border: 1px solid #34424d; }
QMenu::item { padding: 6px 24px; }
QMenu::item:selected { background: #185b53; color: #ffffff; }
QRadioButton { background: transparent; spacing: 8px; }
QRadioButton::indicator { width: 14px; height: 14px; border: 1px solid #65727d; border-radius: 7px; background: #111820; }
QRadioButton::indicator:checked { background: #35a997; border-color: #35a997; }
QProgressBar { background: #111820; color: #f1f4f6; border: 1px solid #34424d; border-radius: 4px; }
QProgressBar::chunk { background: #35a997; }
QScrollBar:vertical { width: 12px; background: #111820; }
QScrollBar::handle:vertical { min-height: 24px; background: #34424d; border-radius: 5px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QToolTip { background: #202a33; color: #f1f4f6; border: 1px solid #50616d; padding: 4px; }
"""

APP_STYLE_LIGHT = """
* { color: #000000; }
QMainWindow, QDialog, QMessageBox { background: #f3f6fb; color: #000000; }
QWidget#chatPanel { background: #f3f6fb; color: #000000; }
QWidget#rail { background: #e8eef5; }
QWidget#inbox { background: #eaf0f6; }
QWidget#chatHeader { background: #ffffff; }
QLabel#chatName { color: #000000; }
QLabel#chatHandle { color: #000000; }
QLineEdit, QListWidget, QAbstractItemView { background: #ffffff; color: #000000; border: 1px solid #c7d1dc; selection-background-color: #b8e3d8; selection-color: #000000; }
QLineEdit { padding: 6px 8px; border-radius: 4px; }
QScrollArea { background: transparent; border: none; }
QPushButton { background: #e8eef5; color: #000000; border: 1px solid #c7d1dc; border-radius: 4px; padding: 5px 9px; }
QPushButton:hover { background: #dce5ee; }
QPushButton:disabled { background: #f0f2f4; color: #828b93; }
QPushButton#primaryButton { background: #1793d1; color: #000000; }
QPushButton#secondaryButton { background: #e8eef5; color: #000000; }
QPushButton#conversationRow { background: transparent; border: none; text-align: left; }
QMenu { background: #ffffff; color: #000000; border: 1px solid #c7d1dc; }
QMenu::item { padding: 6px 24px; }
QMenu::item:selected { background: #b8e3d8; color: #000000; }
QRadioButton { background: transparent; spacing: 8px; }
QProgressBar { background: #ffffff; color: #000000; border: 1px solid #c7d1dc; border-radius: 4px; }
QProgressBar::chunk { background: #1793d1; }
"""


OWNER_USERNAME = "That1George"


def _is_owner(username: str) -> bool:
    return username.lstrip("@") == OWNER_USERNAME


def _display_name(username: str) -> str:
    return f"{username} [OWNER]" if _is_owner(username) else username


def _local_time(value: str) -> str:
    return datetime.fromisoformat(value).astimezone().strftime("%-I:%M %p")


def _list_time(value: str) -> str:
    date = datetime.fromisoformat(value).astimezone()
    now = datetime.now().astimezone()
    if date.date() == now.date():
        return _local_time(value)
    if (now - date).days < 7:
        return date.strftime("%a")
    return date.strftime("%b %-d")


def _add_glow(widget: QWidget, color: str, radius: float = 18) -> None:
    glow = QGraphicsDropShadowEffect(widget)
    glow.setBlurRadius(radius)
    glow.setColor(QColor(color))
    glow.setOffset(0, 0)
    widget.setGraphicsEffect(glow)


def _circle_pixmap(path: Path, size: int) -> QPixmap:
    source = QPixmap(str(path))
    if source.isNull():
        return QPixmap()
    scaled = source.scaled(
        size,
        size,
        Qt.AspectRatioMode.KeepAspectRatioByExpanding,
        Qt.TransformationMode.SmoothTransformation,
    )
    result = QPixmap(size, size)
    result.fill(Qt.GlobalColor.transparent)
    painter = QPainter(result)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    clip = QPainterPath()
    clip.addEllipse(0, 0, size, size)
    painter.setClipPath(clip)
    painter.drawPixmap((size - scaled.width()) // 2, (size - scaled.height()) // 2, scaled)
    painter.end()
    return result


def _app_mark_path(theme: str) -> Path:
    filename = "arch-chat-light.svg" if theme == "light" else "arch-chat-dark.svg"
    return Path(__file__).parent / "assets" / filename


def _style_message_box(box: QMessageBox, theme: str) -> None:
    dark = theme != "light"
    foreground = QColor("#ffffff" if dark else "#000000")
    background = "#232428" if dark else "#f3f6fb"
    button_background = "#383a40" if dark else "#e8eef5"
    button_border = "#4a4c53" if dark else "#c6d1dc"
    box.setStyleSheet(
        f"QMessageBox {{ background: {background}; }} "
        f"QMessageBox QPushButton {{ background: {button_background}; color: {foreground.name()}; "
        f"border: 1px solid {button_border}; border-radius: 5px; min-width: 76px; min-height: 30px; padding: 0 10px; }} "
    )
    for label in box.findChildren(QLabel):
        palette = label.palette()
        palette.setColor(QPalette.ColorRole.WindowText, foreground)
        palette.setColor(QPalette.ColorRole.Text, foreground)
        label.setPalette(palette)
        label.setStyleSheet(f"background: transparent; color: {foreground.name()};")


def _show_message(
    parent: QWidget,
    title: str,
    text: str,
    icon: QMessageBox.Icon = QMessageBox.Icon.Information,
    informative_text: str = "",
) -> int:
    theme = getattr(parent, "current_theme", "dark")
    box = QMessageBox(parent)
    box.setIcon(icon)
    box.setWindowTitle(title)
    box.setText(text)
    if informative_text:
        box.setInformativeText(informative_text)
    _style_message_box(box, theme)
    box.setStandardButtons(QMessageBox.StandardButton.Ok)
    return box.exec()


class WallpaperViewport(QWidget):
    def __init__(self, background_path: Path | None, theme: str):
        super().__init__()
        self.setObjectName("wallpaperViewport")
        self.setStyleSheet("background: transparent;")
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.background_path = background_path
        self.theme = theme
        self.background = QPixmap(str(background_path)) if background_path else QPixmap()

    def set_wallpaper(self, background_path: Path | None, theme: str) -> None:
        self.background_path = background_path
        self.theme = theme
        self.background = QPixmap(str(background_path)) if background_path else QPixmap()
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        dark = self.theme != "light"
        base_color = QColor("#313338" if dark else "#ffffff")
        painter.fillRect(self.rect(), base_color)
        if not self.background.isNull():
            scaled = self.background.scaled(
                self.size(),
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation,
            )
            x = (self.width() - scaled.width()) // 2
            y = (self.height() - scaled.height()) // 2
            painter.drawPixmap(x, y, scaled)
            overlay = QColor(26, 29, 34, 190) if dark else QColor(248, 249, 251, 205)
            painter.fillRect(self.rect(), overlay)
        painter.end()


class ConversationRow(QPushButton):
    def __init__(self, conversation: Conversation, selected: bool):
        super().__init__()
        self.setObjectName("conversationRow")
        self.setProperty("selected", selected)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(68)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(11)

        avatar = QLabel(conversation.avatar)
        avatar.setObjectName("avatar")
        avatar.setFixedSize(41, 41)
        avatar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        avatar.setStyleSheet(f"background: {conversation.color};")
        layout.addWidget(avatar)

        copy = QVBoxLayout()
        copy.setSpacing(4)
        top = QHBoxLayout()
        name = QLabel(_display_name(conversation.name))
        name.setObjectName("conversationName")
        time = QLabel(_list_time(conversation.updated_at))
        time.setObjectName("conversationTime")
        top.addWidget(name, 1)
        top.addWidget(time)
        copy.addLayout(top)

        bottom = QHBoxLayout()
        last = conversation.messages[-1] if conversation.messages else None
        preview_text = last.text if last and last.text else (
            "GIF" if last and last.media_kind == "gif" else
            "Sticker" if last and last.media_kind == "sticker" else
            "Start a conversation"
        )
        preview = QLabel(("You: " if last and last.mine else "") + preview_text)
        preview.setObjectName("conversationPreview")
        preview.setMinimumWidth(0)
        preview.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        bottom.addWidget(preview, 1)
        if conversation.unread:
            unread = QLabel(str(conversation.unread))
            unread.setObjectName("unreadBadge")
            unread.setAlignment(Qt.AlignmentFlag.AlignCenter)
            bottom.addWidget(unread)
        copy.addLayout(bottom)
        layout.addLayout(copy, 1)


class UsernameDialog(QDialog):
    def __init__(self, title: str, explanation: str, initial_username: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setFixedWidth(390)
        self._username = ""

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 21, 24, 22)
        layout.setSpacing(12)
        eyebrow = QLabel("ARCHCHAT / PROFILE")
        eyebrow.setObjectName("eyebrow")
        layout.addWidget(eyebrow)
        title_label = QLabel(title + ".")
        title_label.setObjectName("dialogTitle")
        layout.addWidget(title_label)
        note = QLabel(explanation)
        note.setObjectName("dialogNote")
        note.setWordWrap(True)
        layout.addWidget(note)
        label = QLabel("Username")
        label.setObjectName("fieldLabel")
        layout.addWidget(label)
        self.username_input = QLineEdit(initial_username)
        self.username_input.setPlaceholderText("letters, numbers, underscores")
        self.username_input.setClearButtonEnabled(True)
        self.username_input.setMaxLength(25)
        layout.addWidget(self.username_input)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.setObjectName("secondaryButton")
        cancel.clicked.connect(self.reject)
        create = QPushButton("Save username" if initial_username else "Continue  →")
        create.setObjectName("primaryButton")
        create.clicked.connect(self._accept_username)
        self.username_input.returnPressed.connect(self._accept_username)
        buttons.addWidget(cancel)
        buttons.addWidget(create)
        layout.addLayout(buttons)

    @property
    def username(self) -> str:
        return self._username

    def _accept_username(self) -> None:
        try:
            self._username = normalize_username(self.username_input.text())
        except ValueError as error:
            _show_message(self, "Invalid username", str(error), QMessageBox.Icon.Warning)
            return
        self.accept()


def _show_account_success(parent: QWidget, username: str, registered: bool) -> None:
    title = "Registration successful" if registered else "Signed in successfully"
    message = f"You have signed in successfully as @{username}."
    if registered:
        message = f"Your account was created. {message}"
    _show_message(parent, title, message, QMessageBox.Icon.Information)


def _show_account_error(parent: QWidget, error: Exception) -> None:
    detail = str(error)
    normalized = detail.casefold()
    if "unknown username" in normalized or "incorrect password" in normalized:
        guidance = "Check the username and password. Passwords are case-sensitive."
    elif "cannot reach" in normalized:
        guidance = "Check the server URL, your network connection, and whether the server is running."
    elif "incomplete account response" in normalized or "invalid account response" in normalized:
        guidance = "The server response is incompatible or incomplete. Update or reconfigure the Arch Chat server."
    else:
        guidance = "Correct the issue described above and try again. Server setup errors may need the server administrator."
    _show_message(
        parent,
        "Account unavailable",
        detail,
        QMessageBox.Icon.Warning,
        guidance,
    )


class AccountDialog(QDialog):
    def __init__(self, profile_store: ProfileStore, parent: QWidget | None = None):
        super().__init__(parent)
        self.profile_store = profile_store
        self.account_username = ""
        self.account_token = ""
        self.setWindowTitle("Settings")
        self.setModal(True)
        self.setFixedWidth(430)
        self.result_username = ""
        self.result_token = ""

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 21, 24, 22)
        layout.setSpacing(10)
        layout.addWidget(QLabel("ARCHCHAT / ACCOUNT"))
        title = QLabel("Register or sign in")
        title.setObjectName("dialogTitle")
        layout.addWidget(title)

        layout.addWidget(QLabel("Server URL"))
        default_server = os.environ.get("ARCHCHAT_SERVER_URL", "")
        self.account_server_input = QLineEdit(profile_store.server_url or default_server)
        layout.addWidget(self.account_server_input)
        layout.addWidget(QLabel("Username"))
        self.username_input = QLineEdit(profile_store.username or "")
        self.username_input.setMaxLength(24)
        layout.addWidget(self.username_input)
        layout.addWidget(QLabel("Password"))
        self.password_input = QLineEdit()
        self.password_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.password_input.setPlaceholderText("At least 8 characters")
        layout.addWidget(self.password_input)

        buttons = QHBoxLayout()
        cancel = QPushButton("Cancel")
        cancel.setObjectName("secondaryButton")
        cancel.clicked.connect(self.reject)
        login = QPushButton("Sign in")
        login.setObjectName("secondaryButton")
        login.clicked.connect(lambda: self._authenticate(False))
        register = QPushButton("Register")
        register.setObjectName("primaryButton")
        register.clicked.connect(lambda: self._authenticate(True))
        buttons.addWidget(cancel)
        buttons.addWidget(login)
        buttons.addWidget(register)
        layout.addLayout(buttons)

    def _authenticate(self, register: bool) -> None:
        try:
            username = normalize_username(self.username_input.text())
            password = self.password_input.text()
            server_url = self.account_server_input.text().strip().rstrip("/")
            if not server_url:
                raise ValueError("Enter the server URL.")
            client = ArchChatClient(server_url)
            result = client.register(username, password) if register else client.login(username, password)
        except (ValueError, NetworkError) as error:
            _show_account_error(self, error)
            return
        self.profile_store.save_username(username)
        self.profile_store.save_server_url(server_url)
        self.profile_store.save_account_token(result["token"])
        self.result_username = username
        self.result_token = result["token"]
        _show_account_success(self, username, register)
        self.accept()


class SettingsDialog(QDialog):
    CHECK_UPDATES = 2
    SIGN_OUT = 3

    def __init__(
        self,
        theme: str,
        avatar_path: Path | None,
        background_path: Path | None = None,
        parent: QWidget | None = None,
        profile_store: ProfileStore | None = None,
    ):
        super().__init__(parent)
        self.profile_store = profile_store
        self.is_authenticated = bool(profile_store and profile_store.account_token)
        self.account_username = profile_store.username or "" if profile_store else ""
        self.account_token = profile_store.account_token or "" if profile_store else ""
        self.setWindowTitle("Settings")
        self.setModal(True)
        self.setFixedWidth(430)
        self.avatar_source: Path | None = None
        self.remove_avatar_requested = False
        self.background_source: Path | None = None
        self.remove_background_requested = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 21, 24, 22)
        layout.setSpacing(12)
        eyebrow = QLabel("ARCHCHAT / PREFERENCES")
        eyebrow.setObjectName("eyebrow")
        layout.addWidget(eyebrow)
        heading = QLabel("Profile & Settings.")
        heading.setObjectName("dialogTitle")
        layout.addWidget(heading)

        account_label = QLabel("Account")
        account_label.setObjectName("fieldLabel")
        layout.addWidget(account_label)
        if profile_store:
            self.account_status = QLabel(
                f"Signed in as @{profile_store.username}" if profile_store.account_token else "Not signed in"
            )
            self.account_status.setObjectName("dialogNote")
            layout.addWidget(self.account_status)
            self.account_server_input = QLineEdit(profile_store.server_url or "http://127.0.0.1:8765")
            self.account_username_input = QLineEdit(profile_store.username or "")
            self.account_username_input.setPlaceholderText("Choose a username when registering")
            self.account_password_input = QLineEdit()
            self.account_password_input.setEchoMode(QLineEdit.EchoMode.Password)
            self.account_password_input.setPlaceholderText("At least 8 characters")
            layout.addWidget(QLabel("Server URL"))
            layout.addWidget(self.account_server_input)
            layout.addWidget(QLabel("Username"))
            layout.addWidget(self.account_username_input)
            layout.addWidget(QLabel("Password"))
            layout.addWidget(self.account_password_input)
            account_buttons = QHBoxLayout()
            sign_in = QPushButton("Sign in")
            sign_in.clicked.connect(lambda: self._authenticate_account(False))
            register = QPushButton("Register")
            register.clicked.connect(lambda: self._authenticate_account(True))
            sign_out = QPushButton("Sign out")
            sign_out.clicked.connect(lambda: self.done(self.SIGN_OUT))
            account_buttons.addWidget(sign_in)
            account_buttons.addWidget(register)
            if self.is_authenticated:
                change_username = QPushButton("Change username")
                change_username.setObjectName("secondaryButton")
                change_username.clicked.connect(self._change_account_username)
                account_buttons.addWidget(change_username)
            account_buttons.addWidget(sign_out)
            layout.addLayout(account_buttons)

        layout.addWidget(QLabel("Appearance"))
        theme_label = QLabel("Theme")
        theme_label.setObjectName("fieldLabel")
        layout.addWidget(theme_label)
        theme_row = QHBoxLayout()
        theme_row.setSpacing(9)
        self.theme_group = QButtonGroup(self)
        self.dark_option = QRadioButton("Dark")
        self.light_option = QRadioButton("Light")
        for value, option in (("dark", self.dark_option), ("light", self.light_option)):
            option.setObjectName("themeChoice")
            option.setProperty("themeValue", value)
            self.theme_group.addButton(option)
            theme_row.addWidget(option, 1)
        (self.light_option if theme == "light" else self.dark_option).setChecked(True)
        layout.addLayout(theme_row)

        picture_label = QLabel("Profile picture")
        picture_label.setObjectName("fieldLabel")
        layout.addWidget(picture_label)
        picture_row = QHBoxLayout()
        picture_row.setSpacing(12)
        self.avatar_preview = QLabel()
        self.avatar_preview.setObjectName("photoPreview")
        self.avatar_preview.setFixedSize(64, 64)
        self.avatar_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.photo_status = QLabel("No profile picture" if avatar_path is None else avatar_path.name)
        self.photo_status.setObjectName("photoStatus")
        picture_actions = QVBoxLayout()
        choose_button = QPushButton("Choose PNG…")
        choose_button.setObjectName("uploadButton")
        choose_button.clicked.connect(self.choose_avatar)
        remove_button = QPushButton("Remove picture")
        remove_button.setObjectName("secondaryButton")
        remove_button.clicked.connect(self.remove_avatar)
        choose_button.setEnabled(self.is_authenticated)
        remove_button.setEnabled(self.is_authenticated)
        if not self.is_authenticated:
            choose_button.setToolTip("Register or sign in to choose a profile picture")
            remove_button.setToolTip("Register or sign in to manage your profile picture")
        picture_actions.addWidget(choose_button)
        picture_actions.addWidget(remove_button)
        picture_row.addWidget(self.avatar_preview)
        picture_row.addLayout(picture_actions)
        picture_row.addWidget(self.photo_status, 1)
        layout.addLayout(picture_row)
        self._set_preview(avatar_path)

        background_label = QLabel("Chat background")
        background_label.setObjectName("fieldLabel")
        layout.addWidget(background_label)
        background_row = QHBoxLayout()
        self.background_status = QLabel("Default" if background_path is None else background_path.name)
        self.background_status.setObjectName("photoStatus")
        background_actions = QVBoxLayout()
        choose_background = QPushButton("Choose image…")
        choose_background.setObjectName("uploadButton")
        choose_background.setObjectName("chooseBackgroundButton")
        choose_background.clicked.connect(self.choose_background)
        remove_background = QPushButton("Remove background")
        remove_background.setObjectName("secondaryButton")
        remove_background.setObjectName("removeBackgroundButton")
        remove_background.clicked.connect(self.remove_background)
        background_actions.addWidget(choose_background)
        background_actions.addWidget(remove_background)
        background_row.addLayout(background_actions)
        background_row.addWidget(self.background_status, 1)
        layout.addLayout(background_row)

        update_row = QHBoxLayout()
        update_label = QVBoxLayout()
        update_title = QLabel("App updates")
        update_title.setObjectName("fieldLabel")
        update_note = QLabel("Check GitHub for a newer release")
        update_note.setObjectName("dialogNote")
        update_label.addWidget(update_title)
        update_label.addWidget(update_note)
        check_updates = QPushButton("Check now")
        check_updates.setObjectName("checkUpdatesButton")
        check_updates.clicked.connect(lambda: self.done(self.CHECK_UPDATES))
        update_row.addLayout(update_label, 1)
        update_row.addWidget(check_updates)
        layout.addLayout(update_row)

        note = QLabel("Theme, profile picture, and chat wallpaper stay on this computer.")
        note.setObjectName("dialogNote")
        layout.addWidget(note)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.setObjectName("secondaryButton")
        cancel.clicked.connect(self.reject)
        save = QPushButton("Save settings")
        save.setObjectName("primaryButton")
        save.clicked.connect(self.accept)
        buttons.addWidget(cancel)
        buttons.addWidget(save)
        layout.addLayout(buttons)

    def _authenticate_account(self, register: bool) -> None:
        if not self.profile_store:
            return
        try:
            username = normalize_username(self.account_username_input.text())
            password = self.account_password_input.text()
            server_url = self.account_server_input.text().strip().rstrip("/")
            if not server_url:
                raise ValueError("Enter the server URL.")
            client = ArchChatClient(server_url)
            result = client.register(username, password) if register else client.login(username, password)
        except (ValueError, NetworkError) as error:
            _show_account_error(self, error)
            return
        self.profile_store.save_username(result["username"])
        self.profile_store.save_server_url(server_url)
        self.profile_store.save_account_token(result["token"])
        self.account_username = result["username"]
        self.account_token = result["token"]
        self.account_status.setText(f"Signed in as @{result['username']}")
        self.last_message_id = 0
        self.last_call_id = 0
        _show_account_success(self, result["username"], register)
        self.accept()

    def _change_account_username(self) -> None:
        if not self.profile_store or not self.profile_store.account_token:
            _show_account_error(self, NetworkError("Sign in before changing your username."))
            return
        try:
            username = normalize_username(self.account_username_input.text())
            server_url = self.account_server_input.text().strip().rstrip("/")
            if not server_url:
                raise ValueError("Enter the server URL.")
            client = ArchChatClient(server_url, self.profile_store.account_token)
            result = client.change_username(username)
        except (ValueError, NetworkError) as error:
            _show_account_error(self, error)
            return
        self.profile_store.save_username(result["username"])
        self.profile_store.save_server_url(server_url)
        self.account_username = result["username"]
        self.account_token = self.profile_store.account_token
        self.account_status.setText(f"Signed in as @{result['username']}")
        _show_message(
            self,
            "Username changed",
            f"Your username is now @{result['username']}. Your previous username will remain unavailable.",
            QMessageBox.Icon.Information,
        )
        self.accept()

    @property
    def selected_theme(self) -> str:
        return "light" if self.light_option.isChecked() else "dark"

    def _set_preview(self, path: Path | None) -> None:
        pixmap = _circle_pixmap(path, 58) if path else QPixmap()
        if pixmap.isNull():
            self.avatar_preview.setPixmap(QPixmap())
            self.avatar_preview.setText("+")
        else:
            self.avatar_preview.setText("")
            self.avatar_preview.setPixmap(pixmap)

    def choose_avatar(self) -> None:
        if not self.profile_store or not self.profile_store.account_token:
            _show_message(
                self,
                "Sign in required",
                "Register or sign in before choosing a profile picture.",
                QMessageBox.Icon.Warning,
            )
            return
        filename, _ = QFileDialog.getOpenFileName(
            self,
            "Choose profile picture",
            str(Path.home()),
            "PNG images (*.png)",
        )
        if not filename:
            return
        source = Path(filename)
        if source.stat().st_size > 8 * 1024 * 1024 or QPixmap(str(source)).isNull():
            _show_message(self, "Invalid image", "Choose a valid PNG image no larger than 8 MB.", QMessageBox.Icon.Warning)
            return
        self.avatar_source = source
        self.remove_avatar_requested = False
        self.photo_status.setText(source.name)
        self._set_preview(source)

    def remove_avatar(self) -> None:
        if not self.profile_store or not self.profile_store.account_token:
            _show_message(
                self,
                "Sign in required",
                "Register or sign in before changing your profile picture.",
                QMessageBox.Icon.Warning,
            )
            return
        self.avatar_source = None
        self.remove_avatar_requested = True
        self.photo_status.setText("No profile picture")
        self._set_preview(None)

    def choose_background(self) -> None:
        filename, _ = QFileDialog.getOpenFileName(
            self,
            "Choose chat background",
            str(Path.home()),
            "Images (*.png *.jpg *.jpeg *.webp *.bmp)",
        )
        if not filename:
            return
        source = Path(filename)
        reader = QImageReader(str(source))
        reader.setAutoTransform(True)
        dimensions = reader.size()
        if (
            source.stat().st_size > 20 * 1024 * 1024
            or not reader.canRead()
            or dimensions.width() > 8192
            or dimensions.height() > 8192
        ):
            _show_message(
                self,
                "Invalid image",
                "Choose a readable PNG, JPG, WEBP, or BMP up to 20 MB and 8192 × 8192 pixels.",
                QMessageBox.Icon.Warning,
            )
            return
        self.background_source = source
        self.remove_background_requested = False
        self.background_status.setText(source.name)

    def remove_background(self) -> None:
        self.background_source = None
        self.remove_background_requested = True
        self.background_status.setText("Default")


class EmojiPicker(QDialog):
    EMOJIS = ("😀", "😂", "🥹", "😍", "😎", "😭", "🤔", "🙌", "👏", "👍", "👎", "❤️", "🔥", "✨", "🎉", "💯", "👀", "🙏", "💀", "🤝", "😴", "🤩", "😅", "💜")

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("Choose emoji")
        self.setModal(True)
        self.emoji = ""
        layout = QGridLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(4)
        for index, value in enumerate(self.EMOJIS):
            button = QPushButton(value)
            button.setObjectName("emojiOption")
            button.setFixedSize(40, 40)
            button.setToolTip(value)
            button.clicked.connect(lambda _checked=False, emoji=value: self._choose(emoji))
            layout.addWidget(button, index // 6, index % 6)

    def _choose(self, emoji: str) -> None:
        self.emoji = emoji
        self.accept()


class GamesDialog(QDialog):
    """Chooser for built-in games available from the main rail."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("Games")
        self.setModal(True)
        self.setFixedSize(360, 220)
        self.selected_game = ""

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(12)

        title = QLabel("Play a game")
        title.setObjectName("dialogTitle")
        layout.addWidget(title)

        subtitle = QLabel("Choose a local game")
        subtitle.setObjectName("dialogNote")
        layout.addWidget(subtitle)

        games = QGridLayout()
        games.setSpacing(12)

        minesweeper = QPushButton("💣\nMinesweeper")
        minesweeper.setObjectName("minesweeperButton")
        minesweeper.setAccessibleName("Minesweeper")
        minesweeper.setToolTip("Play Minesweeper")
        minesweeper.setFixedHeight(74)
        minesweeper.clicked.connect(lambda _checked=False: self._choose("Minesweeper"))
        games.addWidget(minesweeper, 0, 0)

        snake = QPushButton("🐍\nSnake")
        snake.setObjectName("snakeButton")
        snake.setAccessibleName("Snake")
        snake.setToolTip("Play Snake")
        snake.setFixedHeight(74)
        snake.clicked.connect(lambda _checked=False: self._choose("Snake"))
        games.addWidget(snake, 0, 1)

        layout.addLayout(games, 1)

        close = QPushButton("Close")
        close.setObjectName("secondaryButton")
        close.clicked.connect(self.reject)
        actions = QHBoxLayout()
        actions.addStretch(1)
        actions.addWidget(close)
        layout.addLayout(actions)

    def _choose(self, game: str) -> None:
        self.selected_game = game
        self.accept()


# A short alias keeps the picker easy to discover for extensions and tests.
GamePicker = GamesDialog


class MineCellButton(QPushButton):
    flag_requested = Signal()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.RightButton:
            self.flag_requested.emit()
            event.accept()
            return
        super().mousePressEvent(event)


class MinesweeperDialog(QDialog):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("Minesweeper")
        self.setModal(True)
        self.setFixedSize(370, 450)
        self.rows = 9
        self.columns = 9
        self.mine_count = 10
        self.cells: dict[tuple[int, int], MineCellButton] = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(10)
        header = QHBoxLayout()
        self.status_label = QLabel("Clear every safe square")
        self.status_label.setObjectName("dialogTitle")
        self.mine_counter = QLabel()
        self.mine_counter.setObjectName("dialogNote")
        header.addWidget(self.status_label, 1)
        header.addWidget(self.mine_counter)
        layout.addLayout(header)

        self.board_layout = QGridLayout()
        self.board_layout.setSpacing(2)
        for row in range(self.rows):
            for column in range(self.columns):
                cell = MineCellButton()
                cell.setFixedSize(34, 34)
                cell.setObjectName("mineCell")
                cell.clicked.connect(lambda _checked=False, r=row, c=column: self._reveal(r, c))
                cell.flag_requested.connect(lambda r=row, c=column: self._toggle_flag(r, c))
                self.cells[(row, column)] = cell
                self.board_layout.addWidget(cell, row, column)
        layout.addLayout(self.board_layout)

        actions = QHBoxLayout()
        self.reset_button = QPushButton("New game")
        self.reset_button.setObjectName("primaryButton")
        self.reset_button.clicked.connect(self.reset_game)
        actions.addStretch(1)
        actions.addWidget(self.reset_button)
        layout.addLayout(actions)
        self.reset_game()

    def reset_game(self) -> None:
        positions = [(row, column) for row in range(self.rows) for column in range(self.columns)]
        self.mines = set(random.sample(positions, self.mine_count))
        self.revealed: set[tuple[int, int]] = set()
        self.flags: set[tuple[int, int]] = set()
        self.game_over = False
        for cell in self.cells.values():
            cell.setEnabled(True)
            cell.setText("")
            cell.setStyleSheet("")
        self.status_label.setText("Clear every safe square")
        self._update_mine_counter()

    def _neighbors(self, row: int, column: int) -> list[tuple[int, int]]:
        return [
            (neighbor_row, neighbor_column)
            for neighbor_row in range(max(0, row - 1), min(self.rows, row + 2))
            for neighbor_column in range(max(0, column - 1), min(self.columns, column + 2))
            if (neighbor_row, neighbor_column) != (row, column)
        ]

    def _update_mine_counter(self) -> None:
        self.mine_counter.setText(f"Mines: {self.mine_count - len(self.flags)}")

    def _toggle_flag(self, row: int, column: int) -> None:
        position = (row, column)
        if self.game_over or position in self.revealed:
            return
        if position in self.flags:
            self.flags.remove(position)
            self.cells[position].setText("")
        else:
            self.flags.add(position)
            self.cells[position].setText("⚑")
        self._update_mine_counter()

    def _reveal(self, row: int, column: int) -> None:
        position = (row, column)
        if self.game_over or position in self.revealed or position in self.flags:
            return
        if not self.revealed and position in self.mines:
            replacement = next(
                candidate for candidate in self.cells if candidate not in self.mines and candidate != position
            )
            self.mines.remove(position)
            self.mines.add(replacement)
        if position in self.mines:
            self.game_over = True
            for mine in self.mines:
                self.cells[mine].setText("✹")
                self.cells[mine].setStyleSheet("background: #9c3d3d; color: white;")
            self.status_label.setText("Mine hit. Start a new game to try again.")
            for cell in self.cells.values():
                cell.setEnabled(False)
            return

        self.revealed.add(position)
        adjacent_mines = sum(neighbor in self.mines for neighbor in self._neighbors(row, column))
        cell = self.cells[position]
        cell.setEnabled(False)
        cell.setText(str(adjacent_mines) if adjacent_mines else "")
        cell.setStyleSheet("background: #26343b; color: #43b8a2; font-weight: bold;")
        if adjacent_mines == 0:
            for neighbor in self._neighbors(row, column):
                self._reveal(*neighbor)
        if len(self.revealed) == self.rows * self.columns - self.mine_count:
            self.game_over = True
            self.status_label.setText("Board cleared. You win!")
            for button in self.cells.values():
                button.setEnabled(False)


class SnakeBoard(QWidget):
    score_changed = Signal(int)
    game_ended = Signal()
    CELL_SIZE = 20
    GRID_SIZE = 20

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setFixedSize(self.CELL_SIZE * self.GRID_SIZE, self.CELL_SIZE * self.GRID_SIZE)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.timer = QTimer(self)
        self.timer.setInterval(125)
        self.timer.timeout.connect(self._advance)
        self.reset_game()

    def reset_game(self) -> None:
        self.timer.stop()
        middle = self.GRID_SIZE // 2
        self.snake = [(middle, middle), (middle - 1, middle), (middle - 2, middle)]
        self.direction = (1, 0)
        self.score = 0
        self.game_over = False
        self.food = self._new_food()
        self.score_changed.emit(self.score)
        self.update()

    def start_game(self) -> None:
        if not self.game_over:
            self.timer.start()
            self.setFocus()

    def pause_game(self) -> None:
        self.timer.stop()

    def _new_food(self) -> tuple[int, int]:
        available = [
            (column, row)
            for row in range(self.GRID_SIZE)
            for column in range(self.GRID_SIZE)
            if (column, row) not in self.snake
        ]
        if not available:
            self.game_over = True
            self.timer.stop()
            self.game_ended.emit()
            return (-1, -1)
        return random.choice(available)

    def _advance(self) -> None:
        if self.game_over:
            return
        head_column, head_row = self.snake[0]
        next_head = (head_column + self.direction[0], head_row + self.direction[1])
        eating = next_head == self.food
        body = self.snake if eating else self.snake[:-1]
        if (
            not 0 <= next_head[0] < self.GRID_SIZE
            or not 0 <= next_head[1] < self.GRID_SIZE
            or next_head in body
        ):
            self.game_over = True
            self.timer.stop()
            self.game_ended.emit()
            return
        self.snake.insert(0, next_head)
        if eating:
            self.score += 1
            self.score_changed.emit(self.score)
            self.food = self._new_food()
        else:
            self.snake.pop()
        self.update()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        directions = {
            Qt.Key.Key_Up: (0, -1),
            Qt.Key.Key_W: (0, -1),
            Qt.Key.Key_Down: (0, 1),
            Qt.Key.Key_S: (0, 1),
            Qt.Key.Key_Left: (-1, 0),
            Qt.Key.Key_A: (-1, 0),
            Qt.Key.Key_Right: (1, 0),
            Qt.Key.Key_D: (1, 0),
        }
        next_direction = directions.get(event.key())
        if next_direction and next_direction != (-self.direction[0], -self.direction[1]):
            self.direction = next_direction
            event.accept()
            return
        super().keyPressEvent(event)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#101820"))
        painter.setPen(QColor("#23313a"))
        for grid_line in range(self.GRID_SIZE + 1):
            offset = grid_line * self.CELL_SIZE
            painter.drawLine(offset, 0, offset, self.height())
            painter.drawLine(0, offset, self.width(), offset)
        food_rect = self._cell_rect(self.food)
        if not food_rect.isNull():
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#f06b58"))
            painter.drawEllipse(food_rect.adjusted(3, 3, -3, -3))
        for index, position in enumerate(self.snake):
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#8dd45b" if index == 0 else "#36a885"))
            painter.drawRoundedRect(self._cell_rect(position).adjusted(1, 1, -1, -1), 4, 4)

    def _cell_rect(self, position: tuple[int, int]):
        return QRect(position[0] * self.CELL_SIZE, position[1] * self.CELL_SIZE, self.CELL_SIZE, self.CELL_SIZE)


class SnakeDialog(QDialog):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("Snake")
        self.setModal(True)
        self.setFixedSize(450, 550)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(10)
        header = QHBoxLayout()
        title = QLabel("Snake")
        title.setObjectName("dialogTitle")
        self.score_label = QLabel("Score: 0")
        self.score_label.setObjectName("dialogNote")
        header.addWidget(title)
        header.addStretch(1)
        header.addWidget(self.score_label)
        layout.addLayout(header)
        self.status_label = QLabel("Use arrow keys or WASD to steer")
        self.status_label.setObjectName("dialogNote")
        layout.addWidget(self.status_label)

        self.board = SnakeBoard(self)
        self.board.score_changed.connect(lambda score: self.score_label.setText(f"Score: {score}"))
        self.board.game_ended.connect(lambda: self.status_label.setText("Game over. Start a new game to play again."))
        layout.addWidget(self.board, 0, Qt.AlignmentFlag.AlignHCenter)

        actions = QHBoxLayout()
        self.start_button = QPushButton("Start")
        self.start_button.setObjectName("primaryButton")
        self.start_button.clicked.connect(self._start_or_resume)
        pause_button = QPushButton("Pause")
        pause_button.setObjectName("secondaryButton")
        pause_button.clicked.connect(self._pause)
        reset_button = QPushButton("New game")
        reset_button.setObjectName("secondaryButton")
        reset_button.clicked.connect(self._new_game)
        actions.addStretch(1)
        actions.addWidget(self.start_button)
        actions.addWidget(pause_button)
        actions.addWidget(reset_button)
        layout.addLayout(actions)

    def _start_or_resume(self) -> None:
        if self.board.game_over:
            self._new_game()
            return
        self.board.start_game()
        self.status_label.setText("Use arrow keys or WASD to steer")

    def _pause(self) -> None:
        self.board.pause_game()
        if not self.board.game_over:
            self.status_label.setText("Paused")

    def _new_game(self) -> None:
        self.board.reset_game()
        self.status_label.setText("Use arrow keys or WASD to steer")
        self.board.start_game()


class TenorGifDialog(QDialog):
    def __init__(self, profile_store: ProfileStore, parent: QWidget | None = None):
        super().__init__(parent)
        self.profile_store = profile_store
        self.gif_path: Path | None = None
        self.temporary_directory: tempfile.TemporaryDirectory | None = None
        self.network = QNetworkAccessManager(self)
        self.setWindowTitle("Search Tenor GIFs")
        self.setMinimumSize(420, 470)

        layout = QVBoxLayout(self)
        title = QLabel("Find a GIF")
        title.setObjectName("dialogTitle")
        layout.addWidget(title)
        self.api_key_input = QLineEdit(profile_store.tenor_api_key or os.environ.get("TENOR_API_KEY", ""))
        self.api_key_input.setPlaceholderText("Tenor API key")
        self.api_key_input.setObjectName("tenorApiKeyInput")
        layout.addWidget(self.api_key_input)
        search_row = QHBoxLayout()
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search GIFs")
        self.search_input.returnPressed.connect(self.search_gifs)
        search_row.addWidget(self.search_input, 1)
        search_button = QPushButton("Search")
        search_button.setObjectName("primaryButton")
        search_button.clicked.connect(self.search_gifs)
        search_row.addWidget(search_button)
        layout.addLayout(search_row)
        self.results = QListWidget()
        self.results.setObjectName("tenorResults")
        self.results.itemDoubleClicked.connect(lambda _item: self.download_selected())
        layout.addWidget(self.results, 1)
        self.status = QLabel("Enter a Tenor API key and search for a GIF.")
        self.status.setObjectName("dialogNote")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        actions = QHBoxLayout()
        actions.addStretch(1)
        close_button = QPushButton("Close")
        close_button.setObjectName("secondaryButton")
        close_button.clicked.connect(self.reject)
        self.use_button = QPushButton("Use GIF")
        self.use_button.setObjectName("primaryButton")
        self.use_button.setEnabled(False)
        self.use_button.clicked.connect(self.download_selected)
        actions.addWidget(close_button)
        actions.addWidget(self.use_button)
        layout.addLayout(actions)

    def _get(self, url: QUrl) -> QNetworkReply:
        request = QNetworkRequest(url)
        request.setAttribute(
            QNetworkRequest.Attribute.RedirectPolicyAttribute,
            QNetworkRequest.RedirectPolicy.NoLessSafeRedirectPolicy,
        )
        return self.network.get(request)

    def search_gifs(self) -> None:
        api_key = self.api_key_input.text().strip()
        query_text = self.search_input.text().strip()
        if not api_key or not query_text:
            self.status.setText("Enter a Tenor API key and a search term.")
            return
        self.profile_store.save_tenor_api_key(api_key)
        query = QUrlQuery()
        query.addQueryItem("key", api_key)
        query.addQueryItem("client_key", "archchat")
        query.addQueryItem("q", query_text)
        query.addQueryItem("limit", "24")
        query.addQueryItem("media_filter", "gif,tinygif")
        url = QUrl("https://tenor.googleapis.com/v2/search")
        url.setQuery(query)
        self.results.clear()
        self.use_button.setEnabled(False)
        self.status.setText("Searching Tenor…")
        reply = self._get(url)
        reply.finished.connect(lambda request=reply: self._search_finished(request))

    def _search_finished(self, reply: QNetworkReply) -> None:
        try:
            if reply.error() != QNetworkReply.NetworkError.NoError:
                self.status.setText(f"Tenor search failed: {reply.errorString()}")
                return
            data = json.loads(bytes(reply.readAll()).decode("utf-8"))
            for result in data.get("results", []):
                formats = result.get("media_formats", {})
                gif = formats.get("gif", {}).get("url")
                if not gif:
                    continue
                title = result.get("content_description") or result.get("title") or "GIF"
                item = QListWidgetItem(title)
                item.setData(Qt.ItemDataRole.UserRole, gif)
                self.results.addItem(item)
            self.use_button.setEnabled(self.results.count() > 0)
            self.status.setText(f"{self.results.count()} GIFs found. Double-click one to use it.")
        except (UnicodeDecodeError, json.JSONDecodeError, TypeError, AttributeError) as error:
            self.status.setText(f"Could not read Tenor results: {error}")
        finally:
            reply.deleteLater()

    def download_selected(self) -> None:
        item = self.results.currentItem()
        if not item:
            self.status.setText("Choose a GIF first.")
            return
        self.use_button.setEnabled(False)
        self.status.setText("Downloading GIF…")
        reply = self._get(QUrl(item.data(Qt.ItemDataRole.UserRole)))
        reply.finished.connect(lambda request=reply: self._download_finished(request))

    def _download_finished(self, reply: QNetworkReply) -> None:
        try:
            if reply.error() != QNetworkReply.NetworkError.NoError:
                self.status.setText(f"GIF download failed: {reply.errorString()}")
                return
            payload = bytes(reply.readAll())
            if len(payload) > 20 * 1024 * 1024 or not payload.startswith((b"GIF87a", b"GIF89a")):
                self.status.setText("Tenor returned an invalid or oversized GIF.")
                return
            if self.temporary_directory:
                self.temporary_directory.cleanup()
            self.temporary_directory = tempfile.TemporaryDirectory(prefix="archchat-gif-")
            self.gif_path = Path(self.temporary_directory.name) / "selected.gif"
            self.gif_path.write_bytes(payload)
            self.accept()
        except OSError as error:
            self.status.setText(f"Could not save GIF: {error}")
        finally:
            reply.deleteLater()


class FriendSelectionDialog(QDialog):
    def __init__(self, title: str, friends: list[str], group_mode: bool = False, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setFixedWidth(390)
        self.group_mode = group_mode
        self.selected_friends: list[str] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 21, 24, 22)
        layout.setSpacing(12)

        heading = QLabel(title)
        heading.setObjectName("dialogTitle")
        layout.addWidget(heading)

        if group_mode:
            name_label = QLabel("Group name")
            name_label.setObjectName("fieldLabel")
            layout.addWidget(name_label)
            self.group_name = QLineEdit()
            self.group_name.setPlaceholderText("Friends group")
            self.group_name.setMaxLength(40)
            layout.addWidget(self.group_name)
        else:
            self.group_name = None

        layout.addWidget(QLabel("Select friends"))
        self.friend_list = QListWidget()
        self.friend_list.setSelectionMode(QListWidget.SelectionMode.MultiSelection)
        for friend in friends:
            item = QListWidgetItem(friend)
            item.setCheckState(Qt.CheckState.Unchecked)
            self.friend_list.addItem(item)
        layout.addWidget(self.friend_list, 1)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.setObjectName("secondaryButton")
        cancel.clicked.connect(self.reject)
        confirm = QPushButton("Create group" if group_mode else "Remove selected")
        confirm.setObjectName("primaryButton")
        confirm.clicked.connect(self._accept_selection)
        buttons.addWidget(cancel)
        buttons.addWidget(confirm)
        layout.addLayout(buttons)

    def _accept_selection(self) -> None:
        self.selected_friends = [
            self.friend_list.item(index).text()
            for index in range(self.friend_list.count())
            if self.friend_list.item(index).checkState() == Qt.CheckState.Checked
        ]
        if self.group_mode and len(self.selected_friends) < 2:
            _show_message(self, "Not enough friends", "Select at least two friends.", QMessageBox.Icon.Warning)
            return
        if not self.group_mode and not self.selected_friends:
            _show_message(self, "No friends selected", "Select at least one friend to remove.", QMessageBox.Icon.Warning)
            return
        self.accept()


class MainWindow(QMainWindow):
    def __init__(self, store: ChatStore, profile_store: ProfileStore, update_repository: str | None = None):
        super().__init__()
        self.store = store
        self.profile_store = profile_store
        self.update_repository = update_repository
        self.active_filter = "all"
        self.selected_id = None

        self.update_checker: ReleaseChecker | None = None
        self.update_installer: ReleaseInstaller | None = None
        self.update_progress: QProgressDialog | None = None
        self.manual_update_check = False
        self.restart_requested = False
        self.update_reminder = QTimer(self)
        self.update_reminder.setSingleShot(True)
        self.update_reminder.setInterval(60 * 60 * 1000)
        self.update_reminder.timeout.connect(self.check_for_updates)
        self.username = profile_store.username or "user"
        self.current_theme = profile_store.theme
        server_url = profile_store.server_url or os.environ.get("ARCHCHAT_SERVER_URL", "")
        self.network = ArchChatClient(server_url, profile_store.account_token) if server_url else None
        self.last_message_id = 0
        self.last_call_id = 0
        self.active_call_rooms: dict[str, str] = {}
        self.presence_by_username = {}
        self.seen_friend_requests = set()
        self.network_timer = QTimer(self)
        self.network_timer.setInterval(3000)
        self.network_timer.timeout.connect(self.poll_network)
        if self.network:
            self.network_timer.start()

        root = QWidget()
        root_layout = QHBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)
        root_layout.addWidget(self._build_rail())
        root_layout.addWidget(self._build_inbox())
        root_layout.addWidget(self._build_chat(), 1)
        self.setCentralWidget(root)
        self.apply_theme(self.current_theme)
        self.refresh()
        if self.conversations:
            self.select_conversation(self.conversations[0].id)
        if self.update_repository:
            QTimer.singleShot(1200, self.check_for_updates)

    def _build_rail(self) -> QWidget:
        rail = QWidget()
        rail.setObjectName("rail")
        rail.setFixedWidth(72)
        layout = QVBoxLayout(rail)
        layout.setContentsMargins(0, 12, 0, 12)
        layout.setSpacing(8)

        self.logo_widget = QSvgWidget(str(_app_mark_path(self.current_theme)))
        self.logo_widget.setObjectName("appMark")
        self.logo_widget.setFixedSize(42, 42)
        self.logo_widget.setToolTip("Arch Chat")
        layout.addWidget(self.logo_widget, 0, Qt.AlignmentFlag.AlignHCenter)
        brand_name = QLabel("Arch Chat")
        brand_name.setObjectName("brandChat")
        brand_name.setAlignment(Qt.AlignmentFlag.AlignCenter)
        brand_note = QLabel("UNOFFICIAL CHAT")
        brand_note.setObjectName("brandNotice")
        brand_note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(brand_name)
        layout.addWidget(brand_note)
        layout.addWidget(self._rail_divider())
        layout.addSpacing(5)
        messages = QPushButton("◉")
        messages.setObjectName("activeNav")
        messages.setToolTip("Messages")
        messages.setAccessibleName("Messages")
        messages.setFixedSize(46, 46)
        layout.addWidget(messages, 0, Qt.AlignmentFlag.AlignHCenter)
        games = QPushButton("🎮")
        games.setObjectName("gamesButton")
        games.setToolTip("Games: Minesweeper and Snake")
        games.setAccessibleName("Games")
        games.setFixedSize(46, 46)
        games.clicked.connect(self.open_games)
        layout.addWidget(games, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addStretch(1)
        profile = QPushButton(self.username[0].upper())
        profile.setObjectName("profileAvatar")
        profile.setFixedSize(38, 38)
        profile.setToolTip(f"@{self.username} · Profile and settings" + (" · OWNER" if _is_owner(self.username) else ""))
        profile.clicked.connect(self.open_settings)
        layout.addWidget(profile, 0, Qt.AlignmentFlag.AlignHCenter)
        self.profile_button = profile
        self.refresh_profile_button()
        return rail

    @staticmethod
    def _rail_divider() -> QFrame:
        divider = QFrame()
        divider.setObjectName("railDivider")
        divider.setFixedSize(34, 2)
        return divider

    def _build_inbox(self) -> QWidget:
        panel = QWidget()
        panel.setObjectName("inbox")
        panel.setFixedWidth(280)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(12, 14, 12, 0)
        layout.setSpacing(0)

        title_row = QHBoxLayout()
        heading = QVBoxLayout()
        self.inbox_eyebrow = QLabel("DIRECT MESSAGES")
        eyebrow = self.inbox_eyebrow
        eyebrow.setObjectName("eyebrow")
        eyebrow.setStyleSheet("font-weight: 700; font-size: 11px;")
        heading.addWidget(eyebrow)
        title_row.addLayout(heading)
        title_row.addStretch(1)
        new_button = QPushButton("+")
        new_button.setObjectName("newButton")
        new_button.setToolTip("Add friend by username")
        new_button.setAccessibleName("Add friend")
        new_button.clicked.connect(self.add_friend)
        title_row.addWidget(new_button, 0, Qt.AlignmentFlag.AlignVCenter)

        group_button = QPushButton("Group")
        group_button.setObjectName("secondaryButton")
        group_button.setToolTip("Create a group chat from selected friends")
        group_button.clicked.connect(self.create_group)
        title_row.addWidget(group_button, 0, Qt.AlignmentFlag.AlignVCenter)

        remove_button = QPushButton("Remove")
        remove_button.setObjectName("secondaryButton")
        remove_button.setToolTip("Remove selected friends")
        remove_button.clicked.connect(self.remove_friends)
        title_row.addWidget(remove_button, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addLayout(title_row)
        layout.addSpacing(12)

        self.search_input = QLineEdit()
        self.search_input.setObjectName("searchInput")
        self.search_input.setPlaceholderText("⌕   Search messages")
        self.search_input.textChanged.connect(self.populate_conversations)
        layout.addWidget(self.search_input)
        layout.addSpacing(10)

        filters = QHBoxLayout()
        filters.setSpacing(12)
        self.all_filter = QPushButton("All")
        self.unread_filter = QPushButton("Unread")
        self.all_filter.setObjectName("activeFilter")
        self.unread_filter.setObjectName("filterButton")
        self.all_filter.clicked.connect(lambda: self.set_filter("all"))
        self.unread_filter.clicked.connect(lambda: self.set_filter("unread"))
        filters.addWidget(self.all_filter)
        filters.addWidget(self.unread_filter)
        filters.addStretch(1)
        layout.addLayout(filters)
        layout.addWidget(self._separator())

        self.conversation_list = QListWidget()
        self.conversation_list.setObjectName("conversationList")
        self.conversation_list.setSpacing(2)
        self.conversation_list.setFrameShape(QFrame.Shape.NoFrame)
        self.conversation_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.conversation_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.conversation_list.customContextMenuRequested.connect(self.show_conversation_menu)
        layout.addWidget(self.conversation_list, 1)

        footer = QLabel(f"●  GLOBAL CHAT   ·   v{__version__}")
        footer.setObjectName("inboxFooter")
        layout.addWidget(self._separator())
        layout.addWidget(footer)
        return panel

    def _build_chat(self) -> QWidget:
        panel = QWidget()
        panel.setObjectName("chatPanel")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        header = QWidget()
        header.setObjectName("chatHeader")
        header.setFixedHeight(62)
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(18, 0, 18, 0)
        header_layout.setSpacing(10)
        self.header_avatar = QLabel()
        self.header_avatar.setObjectName("headerAvatar")
        self.header_avatar.setFixedSize(32, 32)
        self.header_avatar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        header_layout.addWidget(self.header_avatar)
        person = QVBoxLayout()
        self.chat_name = QLabel()
        self.chat_name.setObjectName("chatName")
        self.chat_handle = QLabel()
        self.chat_handle.setObjectName("chatHandle")
        person.addWidget(self.chat_name)
        person.addWidget(self.chat_handle)
        header_layout.addLayout(person)
        header_layout.addStretch(1)
        voice_call = QPushButton("☎")
        voice_call.setObjectName("toolButton")
        voice_call.setToolTip("Start voice call")
        voice_call.setAccessibleName("Start voice call")
        voice_call.clicked.connect(lambda: self.start_call("voice"))
        header_layout.addWidget(voice_call)
        video_call = QPushButton("▣")
        video_call.setObjectName("toolButton")
        video_call.setToolTip("Start video call")
        video_call.setAccessibleName("Start video call")
        video_call.clicked.connect(lambda: self.start_call("video"))
        header_layout.addWidget(video_call)
        layout.addWidget(header)
        layout.addWidget(self._separator())

        self.message_area = QScrollArea()
        self.message_area.setObjectName("messageArea")
        self.message_area.setWidgetResizable(True)
        self.message_area.setFrameShape(QFrame.Shape.NoFrame)
        self.message_body = WallpaperViewport(self.profile_store.background_path, self.current_theme)
        self.wallpaper_viewport = self.message_body
        self.message_layout = QVBoxLayout(self.message_body)
        self.message_layout.setContentsMargins(8, 12, 8, 16)
        self.message_layout.setSpacing(1)
        self.message_area.setWidget(self.message_body)
        layout.addWidget(self.message_area, 1)

        composer_panel = QWidget()
        composer_layout = QVBoxLayout(composer_panel)
        composer_layout.setContentsMargins(16, 8, 16, 10)
        composer_layout.setSpacing(5)
        compose_row = QHBoxLayout()
        compose_row.setContentsMargins(7, 6, 8, 6)
        compose_row.setSpacing(8)
        compose_frame = QFrame()
        compose_frame.setObjectName("composer")
        compose_frame.setLayout(compose_row)
        self.message_input = QLineEdit()
        self.message_input.setObjectName("messageInput")
        self.message_input.setPlaceholderText("Message")
        self.message_input.returnPressed.connect(self.send_message)
        compose_row.addWidget(self.message_input, 1)
        emoji_button = QPushButton("☺")
        emoji_button.setObjectName("toolButton")
        emoji_button.setToolTip("Choose emoji")
        emoji_button.setAccessibleName("Choose emoji")
        emoji_button.clicked.connect(self.open_emoji_picker)
        compose_row.addWidget(emoji_button)
        gif_button = QPushButton("GIF")
        gif_button.setObjectName("toolButton")
        gif_button.setFixedSize(38, 30)
        gif_button.setToolTip("Search Tenor GIFs")
        gif_button.clicked.connect(self.open_gif_picker)
        compose_row.addWidget(gif_button)
        sticker_button = QPushButton("▧")
        sticker_button.setObjectName("toolButton")
        sticker_button.setToolTip("Upload a PNG sticker")
        sticker_button.clicked.connect(self.upload_sticker)
        compose_row.addWidget(sticker_button)
        send = QPushButton("➜")
        send.setObjectName("sendButton")
        send.setToolTip("Send message")
        send.clicked.connect(self.send_message)
        compose_row.addWidget(send)
        composer_layout.addWidget(compose_frame)
        hint = QHBoxLayout()
        enter_hint = QLabel("ENTER TO SEND")
        enter_hint.setObjectName("composerHint")
        local_hint = QLabel("GLOBAL CHAT")
        local_hint.setObjectName("composerHint")
        hint.addWidget(enter_hint)
        hint.addStretch(1)
        hint.addWidget(local_hint)
        composer_layout.addLayout(hint)
        layout.addWidget(composer_panel)
        return panel

    @staticmethod
    def _separator() -> QFrame:
        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        line.setObjectName("separator")
        return line

    def refresh(self) -> None:
        self.conversations = self.store.list_conversations()
        self.populate_conversations()
        unread = sum(conversation.unread for conversation in self.conversations)
        footer = self.findChild(QLabel, "inboxFooter")
        if footer:
            footer.setText(f"●  @{self.username}   ·   {len(self.store.list_friends())} FRIENDS   ·   v{__version__}" + ("   ·   OWNER" if _is_owner(self.username) else ""))
        self.unread_filter.setText(f"Unread  {unread}")
        self.render_messages()

    def populate_conversations(self) -> None:
        self.conversation_list.clear()
        query = self.search_input.text().strip().casefold()
        visible = []
        for conversation in self.conversations:
            last_message = conversation.messages[-1] if conversation.messages else None
            last_text = last_message.text if last_message else ""
            if last_message and last_message.media_kind:
                last_text += " " + last_message.media_kind
            matches = not query or query in conversation.name.casefold() or query in conversation.handle.casefold() or query in last_text.casefold()
            if matches and (self.active_filter == "all" or conversation.unread > 0):
                visible.append(conversation)

        for conversation in visible:
            item = QListWidgetItem(self.conversation_list)
            item.setSizeHint(ConversationRow(conversation, self.selected_id == conversation.id).sizeHint())
            row = ConversationRow(conversation, self.selected_id == conversation.id)
            row.clicked.connect(lambda _checked=False, identity=conversation.id: self.select_conversation(identity))
            item.setData(Qt.ItemDataRole.UserRole, conversation.id)
            self.conversation_list.setItemWidget(item, row)

        if not visible:
            empty_text = "No friends yet · add one by username" if not self.conversations else "No matches"
            empty = QListWidgetItem(empty_text)
            empty.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.conversation_list.addItem(empty)

    def set_filter(self, value: str) -> None:
        self.active_filter = value
        self.all_filter.setObjectName("activeFilter" if value == "all" else "filterButton")
        self.unread_filter.setObjectName("activeFilter" if value == "unread" else "filterButton")
        self.all_filter.style().unpolish(self.all_filter)
        self.all_filter.style().polish(self.all_filter)
        self.unread_filter.style().unpolish(self.unread_filter)
        self.unread_filter.style().polish(self.unread_filter)
        self.populate_conversations()

    def select_conversation(self, conversation_id: str) -> None:
        self.selected_id = conversation_id
        self.store.mark_read(conversation_id)
        self.refresh()

    def selected_conversation(self) -> Conversation | None:
        return next((conversation for conversation in self.conversations if conversation.id == self.selected_id), None)

    def render_messages(self) -> None:
        while self.message_layout.count():
            item = self.message_layout.takeAt(0)
            widget = item.widget()
            if widget:
                widget.deleteLater()

        conversation = self.selected_conversation()
        if not conversation:
            self.header_avatar.clear()
            self.header_avatar.setStyleSheet("background: transparent; border: 0;")
            self.chat_name.setText("Select a conversation")
            self.chat_handle.setText("Your direct messages")
            welcome = QLabel("Choose a friend or add someone with +")
            welcome.setObjectName("emptyThread")
            welcome.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.message_layout.addWidget(welcome, 1)
            return
        self.header_avatar.setText(conversation.avatar)
        self.header_avatar.setStyleSheet(f"background: {conversation.color};")
        self.chat_name.setText(_display_name(conversation.name))
        online = self.presence_by_username.get(conversation.name, False)
        marker = "●" if online else "○"
        state = "Online" if online else "Offline"
        self.chat_handle.setText(f"{marker}  {conversation.handle}  ·  {state}" if self.network else "●  " + conversation.handle)

        previous: Message | None = None
        for message in conversation.messages:
            message_date = datetime.fromisoformat(message.sent_at).astimezone().date()
            previous_date = (
                datetime.fromisoformat(previous.sent_at).astimezone().date()
                if previous else None
            )
            if message_date != previous_date:
                divider = QLabel("Today" if message_date == datetime.now().astimezone().date() else message_date.strftime("%B %-d, %Y"))
                divider.setObjectName("dateDivider")
                self.message_layout.addWidget(divider)
            self.message_layout.addWidget(self._message_widget(conversation, message, previous))
            previous = message
        if not conversation.messages:
            empty = QLabel(f"This is the beginning of your conversation with @{conversation.handle.lstrip('@')}.")
            empty.setObjectName("emptyThread")
            empty.setWordWrap(True)
            self.message_layout.addWidget(empty)
        self.message_layout.addStretch(1)
        QTimer.singleShot(0, lambda: self.message_area.verticalScrollBar().setValue(
            self.message_area.verticalScrollBar().maximum()
        ))

    def _message_widget(self, conversation: Conversation, message: Message, previous: Message | None) -> QWidget:
        row = QWidget()
        row.setObjectName("messageRow")
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(8, 3, 10, 3)
        row_layout.setSpacing(9)
        content = QVBoxLayout()
        content.setSpacing(2)
        new_sender = previous is None or previous.mine != message.mine

        if new_sender:
            if message.mine:
                avatar_text = self.username[:2].upper()
                avatar_color = "#5865f2"
                avatar_path = self.profile_store.avatar_path
            else:
                avatar_text = conversation.avatar
                avatar_color = conversation.color
                avatar_path = None
            avatar = QLabel()
            avatar.setObjectName("messageAvatar")
            avatar.setFixedSize(34, 34)
            avatar.setAlignment(Qt.AlignmentFlag.AlignCenter)
            avatar.setStyleSheet(f"background: {avatar_color};")
            if message.mine and avatar_path:
                avatar.setPixmap(_circle_pixmap(avatar_path, 34))
            else:
                avatar.setText(avatar_text)
            row_layout.addWidget(avatar, 0, Qt.AlignmentFlag.AlignTop)

            author = QHBoxLayout()
            author_name = QLabel(_display_name(self.username if message.mine else conversation.name))
            author_name.setObjectName("messageAuthor")
            author_time = QLabel(_local_time(message.sent_at))
            author_time.setObjectName("messageTime")
            author.addWidget(author_name)
            author.addWidget(author_time)
            content.addLayout(author)
        else:
            row_layout.addSpacing(43)

        body = QLabel(message.text)
        if message.text:
            body.setObjectName("messageText")
            body.setWordWrap(True)
            body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            content.addWidget(body)
        if message.media_path and message.media_path.is_file():
            media = QLabel()
            media.setObjectName("messageMedia")
            media.setAlignment(Qt.AlignmentFlag.AlignLeft)
            media.setMaximumSize(360, 300)
            if message.media_kind == "gif":
                movie = QMovie(str(message.media_path))
                if movie.isValid():
                    movie.setScaledSize(QImageReader(str(message.media_path)).size().scaled(
                        QSize(360, 300), Qt.AspectRatioMode.KeepAspectRatio
                    ))
                    media.setMovie(movie)
                    media.movie = movie
                    movie.start()
                else:
                    media.setText("GIF unavailable")
            else:
                pixmap = QPixmap(str(message.media_path))
                if not pixmap.isNull():
                    media.setPixmap(pixmap.scaled(
                        QSize(300, 260), Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    ))
                else:
                    media.setText("Sticker unavailable")
            content.addWidget(media)
        row_layout.addLayout(content, 1)
        return row

    def open_emoji_picker(self) -> None:
        dialog = EmojiPicker(self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.message_input.insert(dialog.emoji)

    def open_games(self) -> None:
        dialog = GamesDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        game_dialog = {
            "Minesweeper": MinesweeperDialog,
            "Snake": SnakeDialog,
        }.get(dialog.selected_game)
        if game_dialog:
            game_dialog(self).exec()

    def open_gif_picker(self) -> None:
        conversation = self.selected_conversation()
        if not conversation:
            return
        dialog = TenorGifDialog(self.profile_store, self)
        if dialog.exec() != QDialog.DialogCode.Accepted or not dialog.gif_path:
            return
        try:
            self.store.send_message(conversation.id, "", dialog.gif_path, "gif")
            self.refresh()
        except (OSError, ValueError) as error:
            _show_message(self, "Could not send GIF", str(error), QMessageBox.Icon.Warning)

    def upload_sticker(self) -> None:
        conversation = self.selected_conversation()
        if not conversation:
            return
        filename, _selected_filter = QFileDialog.getOpenFileName(
            self, "Choose PNG sticker", "", "PNG images (*.png)"
        )
        if not filename:
            return
        source = Path(filename)
        reader = QImageReader(str(source))
        if source.suffix.lower() != ".png" or not reader.canRead() or reader.format().lower() != b"png":
            _show_message(self, "Invalid sticker", "Choose a valid PNG image.", QMessageBox.Icon.Warning)
            return
        try:
            self.store.send_message(conversation.id, "", source, "sticker")
            self.refresh()
        except (OSError, ValueError) as error:
            _show_message(self, "Could not send sticker", str(error), QMessageBox.Icon.Warning)

    def send_message(self) -> None:
        conversation = self.selected_conversation()
        text = self.message_input.text()
        if not conversation or not text.strip():
            return
        self.store.send_message(conversation.id, text)
        if self.network:
            members = self.store.list_group_members(conversation.id)
            recipients = members or [conversation.handle.lstrip("@")]
            try:
                for recipient in recipients:
                    self.network.send(recipient, text)
            except NetworkError as error:
                _show_message(self, "Message not delivered online", str(error), QMessageBox.Icon.Warning)
        self.message_input.clear()
        self.refresh()

    def create_group(self) -> None:
        friends = self.store.list_friends()
        if len(friends) < 2:
            _show_message(self, "Need more friends", "Add at least two friends before creating a group.", QMessageBox.Icon.Warning)
            return
        dialog = FriendSelectionDialog("Create group chat", friends, group_mode=True, parent=self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        group_name = dialog.group_name.text().strip() if dialog.group_name else ""
        try:
            conversation_id = self.store.create_group(group_name, dialog.selected_friends)
        except ValueError as error:
            _show_message(self, "Could not create group", str(error), QMessageBox.Icon.Warning)
            return
        self.selected_id = conversation_id
        self.active_filter = "all"
        self.refresh()

    def remove_friends(self) -> None:
        friends = self.store.list_friends()
        if not friends:
            _show_message(self, "No friends", "There are no friends to remove.", QMessageBox.Icon.Information)
            return
        dialog = FriendSelectionDialog("Remove friends", friends, group_mode=False, parent=self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        for friend in dialog.selected_friends:
            self.store.remove_friend(friend)
        self.selected_id = None
        self.refresh()

    def show_conversation_menu(self, position) -> None:
        item = self.conversation_list.itemAt(position)
        if item is None:
            return
        conversation_id = item.data(Qt.ItemDataRole.UserRole)
        conversation = next((value for value in self.conversations if value.id == conversation_id), None)
        if not conversation:
            return
        menu = QMenu(self)
        remove_conversation = menu.addAction("Remove conversation")
        action = menu.exec(self.conversation_list.mapToGlobal(position))
        if action == remove_conversation:
            box = QMessageBox.question(
                self,
                "Remove conversation",
                f"Remove the conversation with {conversation.name}?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if box == QMessageBox.StandardButton.Yes:
                self.store.remove_conversation(conversation_id)
                if self.selected_id == conversation_id:
                    self.selected_id = None
                self.refresh()

    def add_friend(self) -> None:
        dialog = UsernameDialog(
            "Add friend",
            "Search the registered account server and send a friend request.",
            parent=self,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        if dialog.username.casefold() == self.username.casefold():
            _show_message(self, "That is your username", "Add another username from your friends list.")
            return
        try:
            if not self.network:
                self.open_account()
                if not self.network:
                    return
            try:
                self.network.friend_request(dialog.username)
                conversation_id = self.store.ensure_friend(dialog.username)
            except (NetworkError, ValueError) as error:
                _show_message(self, "Could not add friend", str(error), QMessageBox.Icon.Warning)
                return
        except (NetworkError, ValueError) as error:
            _show_message(self, "Could not add friend", str(error))
            return
        self.selected_id = conversation_id
        self.active_filter = "all"
        self.set_filter("all")
        self.refresh()

    def edit_username(self) -> None:
        self.open_settings()

    def refresh_profile_button(self) -> None:
        avatar_path = self.profile_store.avatar_path
        pixmap = _circle_pixmap(avatar_path, 30) if avatar_path else QPixmap()
        if pixmap.isNull():
            self.profile_button.setIcon(QIcon())
            self.profile_button.setText(self.username[0].upper())
        else:
            self.profile_button.setText("")
            self.profile_button.setIcon(QIcon(pixmap))
            self.profile_button.setIconSize(QSize(30, 30))
        self.profile_button.setToolTip(f"@{self.username} · Profile and settings")

    def open_settings(self) -> None:
        dialog = SettingsDialog(
            self.profile_store.theme,
            self.profile_store.avatar_path,
            self.profile_store.background_path,
            self,
            self.profile_store,
        )
        result = dialog.exec()
        if result == SettingsDialog.SIGN_OUT:
            if self.network:
                try:
                    self.network.logout()
                except NetworkError:
                    pass
            self.profile_store.sign_out()
            self.network = None
            self.network_timer.stop()
            self.presence_by_username = {}
            self.refresh_profile_button()
            self.refresh()
            return
        if result == SettingsDialog.CHECK_UPDATES:
            self.check_for_updates(manual=True)
            return
        if result != QDialog.DialogCode.Accepted:
            return
        try:
            if dialog.avatar_source:
                self.profile_store.save_avatar(dialog.avatar_source)
            elif dialog.remove_avatar_requested:
                self.profile_store.clear_avatar()
            if dialog.background_source:
                self.profile_store.save_background(dialog.background_source)
            elif dialog.remove_background_requested:
                self.profile_store.clear_background()
            self.profile_store.save_theme(dialog.selected_theme)
        except (OSError, ValueError) as error:
            _show_message(self, "Could not save settings", str(error), QMessageBox.Icon.Warning)
            return
        self.apply_theme(dialog.selected_theme)
        self.refresh_profile_button()
        self.apply_wallpaper()
        if result == QDialog.DialogCode.Accepted:
            if dialog.account_token:
                self.username = dialog.account_username
                self.network = ArchChatClient(self.profile_store.server_url, dialog.account_token)
                self.last_message_id = 0
                self.last_call_id = 0
                self.network_timer.start()

    def apply_theme(self, theme: str) -> None:
        self.current_theme = theme
        dark = theme != "light"
        text_color = QColor("#f1f4f6" if dark else "#000000")
        window_color = QColor("#0e1117" if dark else "#f3f6fb")
        base_color = QColor("#111820" if dark else "#ffffff")
        alternate_color = QColor("#141920" if dark else "#eaf0f6")
        button_color = QColor("#1d252e" if dark else "#e8eef5")
        highlight_color = QColor("#185b53" if dark else "#b8e3d8")
        app = QApplication.instance()
        if app:
            palette = app.palette()
            for role, color in (
                (QPalette.ColorRole.Window, window_color),
                (QPalette.ColorRole.WindowText, text_color),
                (QPalette.ColorRole.Base, base_color),
                (QPalette.ColorRole.AlternateBase, alternate_color),
                (QPalette.ColorRole.Text, text_color),
                (QPalette.ColorRole.Button, button_color),
                (QPalette.ColorRole.ButtonText, text_color),
                (QPalette.ColorRole.BrightText, text_color),
                (QPalette.ColorRole.PlaceholderText, QColor("#8b98a4" if dark else "#68737d")),
                (QPalette.ColorRole.Highlight, highlight_color),
                (QPalette.ColorRole.HighlightedText, QColor("#ffffff" if dark else "#000000")),
                (QPalette.ColorRole.ToolTipBase, QColor("#202a33" if dark else "#ffffff")),
                (QPalette.ColorRole.ToolTipText, text_color),
            ):
                palette.setColor(role, color)
            app.setPalette(palette)
            app.setWindowIcon(QIcon(str(_app_mark_path(theme))))
        self.setStyleSheet(APP_STYLE_LIGHT if theme == "light" else APP_STYLE_DARK)
        self.logo_widget.load(str(_app_mark_path(theme)))
        self.wallpaper_viewport.set_wallpaper(self.profile_store.background_path, theme)

    def apply_wallpaper(self) -> None:
        self.wallpaper_viewport.set_wallpaper(self.profile_store.background_path, self.current_theme)

    def check_for_updates(self, manual: bool = False) -> None:
        if not self.update_repository:
            if manual:
                _show_message(
                    self,
                    "Update checks unavailable",
                    "No GitHub update repository is configured.",
                    QMessageBox.Icon.Warning,
                )
            return
        if self.update_checker and self.update_checker.isRunning():
            self.manual_update_check = self.manual_update_check or manual
            if manual:
                _show_message(self, "Update check running", "Arch Chat is already checking for updates.")
            return
        if self.update_installer and self.update_installer.isRunning():
            if manual:
                _show_message(self, "Update in progress", "Arch Chat is already installing an update.")
            return
        self.manual_update_check = manual
        self.update_checker = ReleaseChecker(self.update_repository, __version__, self)
        self.update_checker.checked.connect(self._on_update_checked)
        self.update_checker.failed.connect(self._on_update_check_failed)
        self.update_checker.finished.connect(self.update_checker.deleteLater)
        self.update_checker.start()

    def _schedule_update_reminder(self) -> None:
        if self.update_repository:
            self.update_reminder.start()

    def _on_update_checked(self, update: ReleaseUpdate | None) -> None:
        self.update_checker = None
        if update is None:
            self._schedule_update_reminder()
            if self.manual_update_check:
                self.manual_update_check = False
                _show_message(self, "No update found", f"No newer stable release was found in {self.update_repository}.")
            return
        self.manual_update_check = False

        prompt = QMessageBox(self)
        prompt.setIcon(QMessageBox.Icon.Information)
        prompt.setWindowTitle("Arch Chat update available")
        prompt.setText(f"Arch Chat {update.version} is available.")
        prompt.setInformativeText("Would you like to update now? Your local profile, friends, and chat history will be kept.")
        _style_message_box(prompt, self.current_theme)
        update_button = prompt.addButton(QMessageBox.StandardButton.Yes)
        prompt.addButton(QMessageBox.StandardButton.No)
        prompt.setDefaultButton(QMessageBox.StandardButton.No)
        prompt.exec()
        if prompt.clickedButton() is update_button:
            self._install_update(update)

    def _on_update_check_failed(self, error: str) -> None:
        self.update_checker = None
        self._schedule_update_reminder()
        if self.manual_update_check:
            self.manual_update_check = False
            _show_message(self, "Could not check for updates", error, QMessageBox.Icon.Warning)

    def _install_update(self, update: ReleaseUpdate) -> None:
        self.update_progress = QProgressDialog(
            f"Downloading and verifying Arch Chat {update.version}…",
            "",
            0,
            0,
            self,
        )
        self.update_progress.setWindowTitle("Updating Arch Chat")
        self.update_progress.setWindowModality(Qt.WindowModality.WindowModal)
        self.update_progress.setCancelButton(None)
        self.update_progress.setMinimumDuration(0)
        self.update_progress.show()
        self.update_installer = ReleaseInstaller(update, parent=self)
        self.update_installer.installed.connect(self._on_update_installed)
        self.update_installer.failed.connect(self._on_update_install_failed)
        self.update_installer.finished.connect(self.update_installer.deleteLater)
        self.update_installer.start()

    def _on_update_installed(self) -> None:
        self.update_installer = None
        if self.update_progress:
            self.update_progress.close()
            self.update_progress = None
        self.restart_requested = True
        app = QApplication.instance()
        if app:
            app.quit()

    def _on_update_install_failed(self, error: str) -> None:
        self.update_installer = None
        if self.update_progress:
            self.update_progress.close()
            self.update_progress = None
        _show_message(self, "Update failed", error, QMessageBox.Icon.Warning)
        self._schedule_update_reminder()

    def wait_for_update_workers(self) -> None:
        for worker_type in (ReleaseChecker, ReleaseInstaller):
            for worker in self.findChildren(worker_type):
                if worker.isRunning():
                    worker.wait()

    def open_account(self) -> None:
        dialog = AccountDialog(self.profile_store, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        self.username = dialog.result_username
        self.network = ArchChatClient(self.profile_store.server_url, dialog.result_token)
        self.last_message_id = 0
        self.last_call_id = 0
        self.network_timer.start()
        self.refresh_profile_button()
        self.refresh()

    def poll_network(self) -> None:
        if not self.network:
            return
        try:
            self.network.heartbeat()
            self.handle_call_events()
            result = self.network.poll(self.last_message_id)
            changed = False
            for message in result.get("messages", []):
                sender = message["sender_name"]
                if sender.casefold() != self.username.casefold():
                    self.store.receive_message(sender, message["text"], message["sent_at"])
                    changed = True
                self.last_message_id = max(self.last_message_id, int(message["id"]))
            for friend in result.get("friends", []):
                if friend["status"] == "accepted":
                    self.store.ensure_friend(friend["username"])
                    changed = True
                elif friend.get("incoming") and friend["username"] not in self.seen_friend_requests:
                    self.seen_friend_requests.add(friend["username"])
                    answer = QMessageBox.question(
                        self,
                        "Friend request",
                        f"@{friend['username']} wants to add you as a friend.",
                        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    )
                    try:
                        self.network.friend_decision(friend["username"], answer == QMessageBox.StandardButton.Yes)
                    except NetworkError as error:
                        _show_message(self, "Friend request failed", str(error), QMessageBox.Icon.Warning)
                    changed = True
            self.presence_by_username = result.get("presence", {})
            if changed:
                self.refresh()
            else:
                self.refresh_presence()
        except NetworkError:
            self.refresh_presence()

    def refresh_presence(self) -> None:
        conversation = self.selected_conversation()
        if conversation:
            online = self.presence_by_username.get(conversation.name, False)
            marker = "●" if online else "○"
            state = "Online" if online else "Offline"
            self.chat_handle.setText(f"{marker}  {conversation.handle}  ·  {state}" if self.network else "●  " + conversation.handle)

    def start_call(self, kind: str) -> None:
        conversation = self.selected_conversation()
        if not conversation:
            _show_message(self, "Select a conversation", "Choose a direct or group conversation first.", QMessageBox.Icon.Warning)
            return
        if not self.network:
            _show_message(self, "Sign in required", "Sign in to a global Arch Chat server before starting a call.", QMessageBox.Icon.Warning)
            return
        members = self.store.list_group_members(conversation.id)
        participants = members or [conversation.handle.lstrip("@")] 
        try:
            result = self.network.create_call(participants, kind)
            room = str(result["room"])
            call_id = str(result["call_id"])
            self.active_call_rooms[call_id] = room
            webbrowser.open(f"https://meet.jit.si/{room}", new=2, autoraise=True)
        except (NetworkError, ValueError) as error:
            _show_message(self, "Could not start call", str(error), QMessageBox.Icon.Warning)

    def handle_call_events(self) -> None:
        if not self.network:
            return
        try:
            result = self.network.poll_calls(self.last_call_id)
            for event in result.get("calls", []):
                self.last_call_id = max(self.last_call_id, int(event["id"]))
                action = event["action"]
                call_id = str(event["call_id"])
                if action == "invite" and event["recipient_name"].casefold() == self.username.casefold():
                    answer = QMessageBox.question(
                        self,
                        f"Incoming {event['kind']} call",
                        f"@{event['sender_name']} is calling you.",
                        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                        QMessageBox.StandardButton.Yes,
                    )
                    accepted = answer == QMessageBox.StandardButton.Yes
                    self.network.respond_to_call(call_id, "accepted" if accepted else "declined")
                    if accepted:
                        room = str(event["room"])
                        self.active_call_rooms[call_id] = room
                        webbrowser.open(f"https://meet.jit.si/{room}", new=2, autoraise=True)
        except NetworkError:
            pass
