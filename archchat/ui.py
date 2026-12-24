from datetime import datetime
import json
import os
from pathlib import Path
import tempfile

from PySide6.QtCore import QSize, Qt, QTimer, QUrl, QUrlQuery
from PySide6.QtGui import QColor, QIcon, QImageReader, QMovie, QPainter, QPainterPath, QPalette, QPixmap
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
)

from archchat.profile import ProfileStore, normalize_username
from archchat.store import ChatStore, Conversation, Message
from archchat.updater import ReleaseChecker, ReleaseInstaller, ReleaseUpdate
from archchat import __version__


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
    foreground = QColor("#f2f3f5" if dark else "#202a35")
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
        name = QLabel(conversation.name)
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


class SettingsDialog(QDialog):
    CHECK_UPDATES = 2

    def __init__(
        self,
        theme: str,
        avatar_path: Path | None,
        background_path: Path | None = None,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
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
        heading = QLabel("Settings.")
        heading.setObjectName("dialogTitle")
        layout.addWidget(heading)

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

        theme_label = QLabel("Appearance")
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


class MainWindow(QMainWindow):
    def __init__(self, store: ChatStore, profile_store: ProfileStore, update_repository: str | None = None):
        super().__init__()
        self.store = store
        self.profile_store = profile_store
        self.update_repository = update_repository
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
        self.conversations: list[Conversation] = []
        self.selected_id: str | None = None
        self.active_filter = "all"
        self.setWindowTitle("Arch Chat")
        self.setMinimumSize(820, 580)
        self.resize(1180, 780)
        self.setStyleSheet(APP_STYLE_LIGHT if self.current_theme == "light" else APP_STYLE_DARK)

        root = QWidget()
        root_layout = QHBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)
        root_layout.addWidget(self._build_rail())
        root_layout.addWidget(self._build_inbox())
        root_layout.addWidget(self._build_chat(), 1)
        self.setCentralWidget(root)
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
        settings = QPushButton("⚙")
        settings.setObjectName("settingsNav")
        settings.setToolTip("Settings")
        settings.setAccessibleName("Settings")
        settings.setFixedSize(46, 46)
        settings.clicked.connect(self.open_settings)
        layout.addWidget(settings, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addStretch(1)
        profile = QPushButton(self.username[0].upper())
        profile.setObjectName("profileAvatar")
        profile.setFixedSize(38, 38)
        profile.setToolTip(f"@{self.username} · Edit username")
        profile.setAccessibleName("Edit username")
        profile.clicked.connect(self.edit_username)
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
        layout.addWidget(self.conversation_list, 1)

        footer = QLabel("●  LOCAL ARCHIVE   ·   0 THREADS")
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
        local_hint = QLabel("LOCAL CHAT")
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
            footer.setText(f"●  @{self.username}   ·   {len(self.store.list_friends())} FRIENDS")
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
        self.chat_name.setText(conversation.name)
        self.chat_handle.setText("●  " + conversation.handle)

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
            author_name = QLabel(self.username if message.mine else conversation.name)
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
        self.message_input.clear()
        self.refresh()

    def add_friend(self) -> None:
        dialog = UsernameDialog(
            "Add friend",
            "Add a username to your local friends list. This does not search online accounts.",
            parent=self,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        if dialog.username.casefold() == self.username.casefold():
            _show_message(self, "That is your username", "Add another username from your friends list.")
            return
        try:
            conversation_id = self.store.add_friend(dialog.username)
        except ValueError as error:
            _show_message(self, "Friend already added", str(error))
            return
        self.selected_id = conversation_id
        self.active_filter = "all"
        self.set_filter("all")
        self.refresh()

    def edit_username(self) -> None:
        dialog = UsernameDialog("Your username", "This username is saved in profile.json on this computer.", self.username, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        self.username = self.profile_store.save_username(dialog.username)
        self.profile_button.setToolTip(f"@{self.username} · Edit username")
        self.refresh_profile_button()
        self.refresh()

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
        self.profile_button.setToolTip(f"@{self.username} · Edit username")

    def open_settings(self) -> None:
        dialog = SettingsDialog(
            self.profile_store.theme,
            self.profile_store.avatar_path,
            self.profile_store.background_path,
            self,
        )
        result = dialog.exec()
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

    def apply_theme(self, theme: str) -> None:
        self.current_theme = theme
        self.setStyleSheet(APP_STYLE_LIGHT if theme == "light" else APP_STYLE_DARK)
        self.logo_widget.load(str(_app_mark_path(theme)))
        app = QApplication.instance()
        if app:
            app.setWindowIcon(QIcon(str(_app_mark_path(theme))))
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
        prompt.setInformativeText("Install it now? Your local profile, friends, and chat history will be kept.")
        _style_message_box(prompt, self.current_theme)
        update_button = prompt.addButton("Update now", QMessageBox.ButtonRole.AcceptRole)
        remind_button = prompt.addButton("Remind me in an hour", QMessageBox.ButtonRole.RejectRole)
        prompt.setDefaultButton(remind_button)
        prompt.exec()
        if prompt.clickedButton() is update_button:
            self._install_update(update)
        else:
            self._schedule_update_reminder()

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


APP_STYLE_DARK = """
QMainWindow, QWidget#chatPanel { background: #0e1117; color: #e8eef5; }
QWidget#rail { background: #090c11; border-right: 1px solid #242d38; }
QLabel#brandChat { color: #f4f7fb; font-family: "Noto Sans"; font-size: 18px; font-weight: 700; letter-spacing: 1px; }
QLabel#brandNotice { color: #82909d; font-family: monospace; font-size: 7px; letter-spacing: 1px; }
QPushButton#activeNav { width: 40px; height: 40px; border: 1px solid #28525b; border-radius: 9px; background: #10242b; color: #68efff; font-size: 19px; }
QPushButton#activeNav:hover { background: #17323a; }
QPushButton#settingsNav { width: 40px; height: 40px; border: 1px solid transparent; border-radius: 9px; background: transparent; color: #82909d; font-size: 18px; }
QPushButton#settingsNav:hover { border-color: #394755; background: #1b242e; color: #7deaf1; }
QPushButton#profileAvatar { border: 1px solid #52685a; border-radius: 16px; background: #283a32; color: #d7ff9a; font-weight: 700; }
QPushButton#profileAvatar:hover { border-color: #c6ff62; background: #33483c; }
QWidget#inbox { background: #141920; border-right: 1px solid #28333f; }
QLabel#eyebrow { color: #62dce9; font-family: monospace; font-size: 9px; font-weight: 600; }
QLabel#inboxTitle { color: #f4f7fb; font-size: 30px; font-weight: 600; padding-top: 3px; }
QPushButton#newButton { width: 34px; height: 34px; border: 1px solid #d5ff8b; border-radius: 8px; background: #c6ff62; color: #11170b; font-size: 21px; font-weight: 700; }
QPushButton#newButton:hover { background: #ddff9b; }
QLineEdit#searchInput, QLineEdit#messageInput { min-height: 37px; border: 1px solid #303c49; border-radius: 7px; background: #0f141b; color: #e8eef5; padding: 0 10px; selection-background-color: #25616b; }
QLineEdit#searchInput:focus, QLineEdit#messageInput:focus { border-color: #4ad7e7; }
QLineEdit#searchInput::placeholder, QLineEdit#messageInput::placeholder { color: #758290; }
QPushButton#activeFilter, QPushButton#filterButton { border: 0; border-bottom: 2px solid transparent; background: transparent; padding: 0 0 9px; color: #8d99a7; font-size: 12px; }
QPushButton#activeFilter { border-bottom-color: #59e4ef; color: #75f0f7; font-weight: 700; }
QPushButton#filterButton:hover { color: #d5e0e9; }
QFrame#separator { max-height: 1px; border: 0; background: #28333f; }
QListWidget#conversationList { background: transparent; outline: 0; padding: 7px 0; }
QListWidget#conversationList::item { border: 0; }
QPushButton#conversationRow { border: 1px solid transparent; border-radius: 8px; background: transparent; text-align: left; }
QPushButton#conversationRow:hover { background: #1c252e; border-color: #303d49; }
QPushButton#conversationRow[selected="true"] { background: #19262e; border: 1px solid #31545c; border-left: 3px solid #5de4ef; }
QLabel#avatar, QLabel#headerAvatar, QLabel#introAvatar { border: 1px solid rgba(255,255,255,55); border-radius: 9px; color: #fff; font-size: 12px; font-weight: 700; }
QLabel#conversationName { color: #eaf0f6; font-size: 12px; font-weight: 600; }
QLabel#conversationTime, QLabel#messageTime { color: #8593a1; font-family: monospace; font-size: 9px; }
QLabel#conversationPreview { color: #98a5b1; font-size: 11px; }
QLabel#unreadBadge { min-width: 17px; max-width: 17px; min-height: 17px; max-height: 17px; border-radius: 8px; background: #c6ff62; color: #1a220f; font-family: monospace; font-size: 10px; font-weight: 700; }
QLabel#inboxFooter { padding: 12px 0 15px; color: #91d97a; font-family: monospace; font-size: 9px; }
QWidget#chatHeader { background: #11161d; }
QLabel#chatName { color: #f1f5f9; font-size: 13px; font-weight: 700; }
QLabel#chatHandle { color: #64dfe9; font-family: monospace; font-size: 10px; }
QScrollArea#messageArea, QWidget#messageBody { background: #0e1117; }
QLabel#introAvatar { font-size: 13px; }
QLabel#introTitle { color: #f2f6fa; font-size: 15px; font-weight: 600; padding-top: 7px; }
QLabel#introNote { color: #91a0ad; font-size: 11px; padding-top: 2px; }
QLabel#dayDivider { color: #56dce8; font-family: monospace; font-size: 9px; font-weight: 600; padding-top: 17px; }
QLabel#messageAuthor { color: #aebac5; font-size: 10px; }
QLabel#theirBubble, QLabel#mineBubble { padding: 9px 12px; border: 1px solid #2b3742; border-radius: 9px; font-size: 12px; }
QLabel#theirBubble { background: #1b222a; color: #e0e8ef; border-top-left-radius: 2px; }
QLabel#mineBubble { background: #123036; border-color: #28616a; color: #d6fbff; border-top-right-radius: 2px; }
QLabel#miniAvatar { border: 1px solid rgba(255,255,255,55); border-radius: 12px; color: #fff; font-size: 8px; font-weight: 700; }
QLabel#emptyThread { color: #91a0ad; font-size: 11px; padding: 12px; }
QFrame#composer { border: 1px solid #354450; border-radius: 9px; background: #131a22; }
QLineEdit#messageInput { border: 0; background: transparent; }
QPushButton#toolButton { min-width: 30px; min-height: 30px; border: 1px solid transparent; border-radius: 6px; background: transparent; color: #8c9aa8; font-size: 17px; }
QPushButton#toolButton:hover { border-color: #31525a; background: #15252b; color: #6ce8f0; }
QPushButton#sendButton, QPushButton#primaryButton { min-width: 34px; min-height: 34px; border: 1px solid #4ccbd8; border-radius: 7px; background: #153a40; color: #9af8ff; font-size: 17px; font-weight: 700; }
QPushButton#sendButton:hover, QPushButton#primaryButton:hover { background: #20535a; border-color: #7af3fa; }
QLabel#composerHint { color: #71818f; font-family: monospace; font-size: 8px; }
QDialog { background: #151b23; color: #e8eef5; }
QLabel#dialogTitle { color: #f2f6fa; font-size: 21px; padding: 5px 0 9px; }
QLabel#dialogNote { color: #91a0ad; font-size: 11px; }
QRadioButton#themeChoice { min-height: 36px; border: 1px solid #354450; border-radius: 7px; background: #131a22; color: #c8d3dd; padding: 0 11px; }
QRadioButton#themeChoice:checked { border-color: #4ccbd8; background: #153a40; color: #9af8ff; }
QRadioButton#themeChoice::indicator { width: 0; height: 0; }
QLabel#photoPreview { border: 1px dashed #465562; border-radius: 32px; background: #1b242d; color: #83dfe7; font-size: 24px; }
QLabel#photoStatus { color: #a4b0ba; font-size: 11px; }
QPushButton#uploadButton, QPushButton#chooseBackgroundButton { min-height: 34px; border: 1px solid #4ccbd8; border-radius: 6px; background: #153a40; color: #9af8ff; padding: 0 12px; font-size: 11px; }
QPushButton#uploadButton:hover, QPushButton#chooseBackgroundButton:hover { background: #20535a; }
QLabel#fieldLabel { color: #a4b0ba; font-size: 11px; }
QPushButton#secondaryButton, QPushButton#primaryButton { min-height: 34px; padding: 0 12px; font-size: 11px; }
QPushButton#secondaryButton { border: 1px solid #394550; border-radius: 6px; background: #1d252e; color: #c2ccd5; }
QPushButton#secondaryButton:hover { border-color: #536574; background: #26313b; }
QPushButton#primaryButton { min-width: 110px; }
QPushButton#checkUpdatesButton { min-height: 32px; border: 0; border-radius: 5px; background: #5865f2; color: #fff; padding: 0 12px; font-size: 11px; font-weight: 600; }
QPushButton#checkUpdatesButton:hover { background: #4752c4; }
QScrollBar:vertical { width: 9px; margin: 3px 1px; border: 0; background: transparent; }
QScrollBar::handle:vertical { min-height: 28px; border-radius: 4px; background: #35414c; }
QScrollBar::handle:vertical:hover { background: #53cbd7; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QMessageBox { background: #151b23; color: #e8eef5; }
QMessageBox QLabel { background: transparent; color: #e8eef5; }
QMessageBox QPushButton { min-width: 76px; min-height: 30px; border: 1px solid #394550; border-radius: 5px; background: #26313b; color: #f2f6fa; padding: 0 10px; }
QMessageBox QPushButton:hover { background: #35414c; }
"""

APP_STYLE_LIGHT = APP_STYLE_DARK + """
QMainWindow, QWidget#chatPanel { background: #f3f6fb; color: #202a35; }
QWidget#rail { background: #e8eef5; border-right: 1px solid #cbd6e1; }
QLabel#brandChat { color: #202a35; }
QLabel#brandNotice { color: #627181; }
QPushButton#activeNav { border-color: #9edce1; background: #d7f0f2; color: #146c75; }
QPushButton#activeNav:hover { background: #c7e9ec; }
QPushButton#settingsNav { color: #586777; }
QPushButton#settingsNav:hover { border-color: #a5cdd1; background: #dcecef; color: #146c75; }
QPushButton#profileAvatar { border-color: #a8c18c; background: #e2efd4; color: #374c26; }
QPushButton#profileAvatar:hover { border-color: #88a965; background: #d5e9c2; }
QWidget#inbox { background: #eaf0f6; border-right-color: #cbd6e1; }
QLabel#eyebrow { color: #177d88; }
QLabel#inboxTitle { color: #202a35; }
QLineEdit#searchInput, QLineEdit#messageInput { border-color: #c7d1dc; background: #fbfcfe; color: #202a35; selection-background-color: #a9e3e7; }
QLineEdit#searchInput:focus, QLineEdit#messageInput:focus { border-color: #2698a4; }
QLineEdit#searchInput::placeholder, QLineEdit#messageInput::placeholder { color: #7a8794; }
QPushButton#activeFilter, QPushButton#filterButton { color: #667482; }
QPushButton#activeFilter { border-bottom-color: #168a96; color: #126d77; }
QPushButton#filterButton:hover { background: #e3e5e8; color: #313338; }
QFrame#separator { background: #e3e5e8; }
QPushButton#conversationRow:hover { background: #e8e9ed; }
QPushButton#conversationRow[selected="true"] { background: #dfe1e5; }
QLabel#conversationName, QLabel#messageAuthor, QLabel#chatName { color: #313338; }
QLabel#conversationPreview, QLabel#chatHandle, QLabel#conversationTime, QLabel#messageTime { color: #555555; }
QLabel#theirBubble { background: #f1f1f1; border: 1px solid #777777; border-radius: 0; color: #222222; }
QLabel#mineBubble { background: #d2e9f4; border: 1px solid #1793d1; border-radius: 0; color: #16313f; }
QFrame#composer { border: 1px solid #777777; border-radius: 0; background: #eeeeee; }
QLineEdit#messageInput { border: 0; background: transparent; color: #222222; }
QPushButton#toolButton { border: 1px solid #777777; border-radius: 0; background: #eeeeee; color: #222222; }
QPushButton#sendButton, QPushButton#primaryButton { border: 2px outset #999999; border-radius: 0; background: #1793d1; color: #ffffff; }
QPushButton#secondaryButton { border: 2px outset #999999; border-radius: 0; background: #eeeeee; color: #222222; }
QDialog, QMessageBox { background: #dddddd; color: #222222; border: 1px solid #777777; }
QLineEdit, QRadioButton#themeChoice { border: 1px solid #777777; border-radius: 0; background: #ffffff; color: #222222; }
QScrollBar:vertical { width: 12px; border: 1px solid #777777; background: #dddddd; }
QScrollBar::handle:vertical { border: 1px solid #999999; border-radius: 0; background: #aaaaaa; }
"""

APP_STYLE_DARK += """
QMainWindow, QWidget#chatPanel, QScrollArea#messageArea, QWidget#messageBody { background: #242424; color: #dddddd; font-family: "DejaVu Sans"; }
QWidget#rail { background: #303030; border-right: 2px solid #171717; }
QWidget#inbox { background: #292929; border-right: 2px solid #151515; }
QWidget#chatHeader { background: #353535; border-bottom: 1px solid #171717; }
QLabel#brandChat { color: #eeeeee; font-family: "DejaVu Sans"; font-size: 9px; font-weight: 700; letter-spacing: 0; }
QLabel#brandNotice { color: #aaaaaa; font-family: "DejaVu Sans Mono"; font-size: 6px; letter-spacing: 0; }
QPushButton#activeNav, QPushButton#settingsNav { width: 38px; height: 38px; border: 1px solid #777777; border-radius: 0; background: #454545; color: #eeeeee; }
QPushButton#activeNav:hover, QPushButton#settingsNav:hover { border: 1px solid #1793d1; background: #505050; }
QPushButton#profileAvatar { border: 1px solid #777777; border-radius: 3px; background: #555555; }
QFrame#railDivider, QFrame#separator { background: #777777; border: 0; }
QLabel#inboxTitle { font-family: "DejaVu Serif"; font-size: 22px; font-weight: 700; }
QPushButton#newButton { width: 27px; height: 27px; border: 1px solid #888888; border-radius: 0; background: #d4d4d4; color: #222222; }
QLineEdit#searchInput { min-height: 27px; border: 1px solid #777777; border-radius: 0; background: #eeeeee; color: #222222; padding: 0 6px; }
QPushButton#activeFilter, QPushButton#filterButton { border: 1px solid #777777; border-radius: 0; background: #4a4a4a; color: #dddddd; padding: 4px 7px; }
QPushButton#activeFilter { background: #1793d1; color: #ffffff; }
QPushButton#conversationRow { min-height: 55px; border: 1px solid transparent; border-radius: 0; background: transparent; }
QPushButton#conversationRow:hover { border: 1px dashed #777777; background: #343434; }
QPushButton#conversationRow[selected="true"] { border: 1px solid #1793d1; border-left: 5px solid #1793d1; background: #3b3b3b; }
QLabel#avatar, QLabel#headerAvatar, QLabel#introAvatar, QLabel#messageAvatar, QLabel#miniAvatar { border: 1px solid #888888; border-radius: 2px; }
QLabel#conversationName, QLabel#chatName, QLabel#messageAuthor { color: #f2f2f2; font-weight: 700; }
QLabel#conversationPreview, QLabel#chatHandle, QLabel#conversationTime, QLabel#messageTime { color: #bbbbbb; }
QLabel#unreadBadge { border: 1px solid #aaaaaa; border-radius: 0; background: #1793d1; color: #ffffff; }
QLabel#dayDivider, QLabel#dateDivider { color: #cccccc; border-bottom: 1px dotted #777777; font-size: 10px; }
QLabel#theirBubble, QLabel#mineBubble, QLabel#messageText { border: 1px solid #777777; border-radius: 0; font-size: 12px; }
QLabel#theirBubble { background: #454545; color: #eeeeee; }
QLabel#mineBubble { background: #31566b; border-color: #1793d1; color: #ffffff; }
QWidget#messageRow:hover { background: transparent; }
QFrame#composer { border: 1px solid #777777; border-radius: 0; background: #3a3a3a; }
QLineEdit#messageInput { min-height: 38px; border: 0; background: transparent; color: #ffffff; }
QPushButton#toolButton { border: 1px solid #777777; border-radius: 0; background: #454545; color: #dddddd; }
QPushButton#sendButton, QPushButton#primaryButton { border: 2px outset #999999; border-radius: 0; background: #1793d1; color: #ffffff; }
QPushButton#sendButton:pressed, QPushButton#primaryButton:pressed { border-style: inset; }
QPushButton#secondaryButton { border: 2px outset #999999; border-radius: 0; background: #555555; color: #ffffff; }
QPushButton#secondaryButton:pressed { border-style: inset; }
QDialog, QMessageBox { background: #3b3b3b; color: #eeeeee; border: 1px solid #888888; }
QLineEdit, QRadioButton#themeChoice { border: 1px solid #777777; border-radius: 0; background: #eeeeee; color: #222222; }
QLabel#dialogTitle { font-family: "DejaVu Serif"; font-size: 19px; }
QScrollBar:vertical { width: 12px; border: 1px solid #777777; background: #353535; }
QScrollBar::handle:vertical { border: 1px solid #999999; border-radius: 0; background: #555555; }
"""

APP_STYLE_LIGHT += """
QMainWindow, QWidget#chatPanel, QScrollArea#messageArea, QWidget#messageBody { background: #e4e4e4; color: #222222; font-family: "DejaVu Sans"; }
QWidget#rail { background: #cccccc; border-right: 2px solid #777777; }
QWidget#inbox { background: #dddddd; border-right: 2px solid #777777; }
QWidget#chatHeader { background: #eeeeee; border-bottom: 1px solid #777777; }
QLabel#brandChat { color: #222222; font-family: "DejaVu Sans"; font-size: 9px; }
QLabel#brandNotice { color: #555555; font-family: "DejaVu Sans Mono"; font-size: 6px; }
QPushButton#activeNav, QPushButton#settingsNav { width: 38px; height: 38px; border: 1px solid #777777; border-radius: 0; background: #eeeeee; color: #222222; }
QPushButton#activeNav:hover, QPushButton#settingsNav:hover { border: 1px solid #1793d1; background: #f8f8f8; }
QFrame#railDivider, QFrame#separator { background: #777777; border: 0; }
QLabel#inboxTitle { font-family: "DejaVu Serif"; font-size: 22px; }
QPushButton#newButton { border: 2px outset #999999; border-radius: 0; background: #eeeeee; color: #222222; }
QLineEdit#searchInput { min-height: 27px; border: 1px solid #777777; border-radius: 0; background: #ffffff; color: #222222; }
QPushButton#activeFilter, QPushButton#filterButton { border: 1px solid #777777; border-radius: 0; background: #eeeeee; color: #222222; padding: 4px 7px; }
QPushButton#activeFilter { background: #1793d1; color: #ffffff; }
QPushButton#conversationRow { min-height: 55px; border: 1px solid transparent; border-radius: 0; }
QPushButton#conversationRow:hover { border: 1px dashed #777777; background: #eeeeee; }
QPushButton#conversationRow[selected="true"] { border: 1px solid #1793d1; border-left: 5px solid #1793d1; background: #cfe6f2; }
QLabel#conversationName, QLabel#chatName, QLabel#messageAuthor { color: #222222; }
QLabel#conversationPreview, QLabel#chatHandle, QLabel#conversationTime, QLabel#messageTime { color: #555555; }
QLabel#theirBubble { background: #f1f1f1; border: 1px solid #777777; border-radius: 0; color: #222222; }
QLabel#mineBubble { background: #d2e9f4; border: 1px solid #1793d1; border-radius: 0; color: #16313f; }
QFrame#composer { border: 1px solid #777777; border-radius: 0; background: #eeeeee; }
QLineEdit#messageInput { border: 0; background: transparent; color: #222222; }
QPushButton#toolButton { border: 1px solid #777777; border-radius: 0; background: #eeeeee; color: #222222; }
QPushButton#sendButton, QPushButton#primaryButton { border: 2px outset #999999; border-radius: 0; background: #1793d1; color: #ffffff; }
QPushButton#secondaryButton { border: 2px outset #999999; border-radius: 0; background: #eeeeee; color: #222222; }
QDialog, QMessageBox { background: #dddddd; color: #222222; border: 1px solid #777777; }
QLineEdit, QRadioButton#themeChoice { border: 1px solid #777777; border-radius: 0; background: #ffffff; color: #222222; }
QScrollBar:vertical { width: 12px; border: 1px solid #777777; background: #dddddd; }
QScrollBar::handle:vertical { border: 1px solid #999999; border-radius: 0; background: #aaaaaa; }
"""
