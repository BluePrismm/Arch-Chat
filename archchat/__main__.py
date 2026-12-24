import sys
import os
from pathlib import Path
import subprocess

from PySide6.QtCore import QStandardPaths, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

from archchat.profile import ProfileStore
from archchat.store import ChatStore
from archchat.ui import MainWindow, UsernameDialog
from archchat.updater import UpdateError, load_repository


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("ArchChat")
    app.setApplicationDisplayName("Arch Chat")
    flatpak_id = os.environ.get("FLATPAK_ID")
    app.setDesktopFileName(f"{flatpak_id}.desktop" if flatpak_id else "arch-chat.desktop")
    app.setOrganizationName("ArchChat")
    app.setWindowIcon(QIcon(str(Path(__file__).parent / "assets" / "arch-chat.svg")))

    data_dir = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppDataLocation))
    update_config_error = None
    if flatpak_id:
        update_repository = None
    else:
        try:
            update_repository = load_repository(data_dir / "update-source.json")
        except UpdateError as error:
            update_repository = None
            update_config_error = str(error)

    profile_store = ProfileStore(data_dir / "profile.json")
    if profile_store.username is None:
        dialog = UsernameDialog(
            "Choose your username",
            "Pick a local username. It is saved in profile.json on this computer.",
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return 0
        profile_store.save_username(dialog.username)

    mark_name = "arch-chat-light.svg" if profile_store.theme == "light" else "arch-chat-dark.svg"
    app.setWindowIcon(QIcon(str(Path(__file__).parent / "assets" / mark_name)))

    store = ChatStore(data_dir / "messages.sqlite3")
    window = MainWindow(store, profile_store, update_repository)
    window.show()
    if update_config_error:
        QTimer.singleShot(
            500,
            lambda: QMessageBox.warning(window, "Update checks unavailable", update_config_error),
        )
    result = app.exec()
    window.wait_for_update_workers()
    store.close()
    if window.restart_requested:
        subprocess.Popen([sys.executable, "-m", "archchat"], start_new_session=True)
    return result


if __name__ == "__main__":
    raise SystemExit(main())
