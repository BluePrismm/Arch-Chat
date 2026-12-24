import sys
import os
from pathlib import Path
import subprocess
import shutil

from PySide6.QtCore import QStandardPaths, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMessageBox

from archchat.profile import ProfileStore
from archchat.store import ChatStore
from archchat.ui import MainWindow
from archchat.updater import UpdateError, load_repository
from archchat import __desktop_id__


def resolve_app_data_dir() -> Path:
    data_dir = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppDataLocation))
    data_dir.mkdir(parents=True, exist_ok=True)

    for legacy_name in ("archchat", "arch-chat"):
        legacy_dir = data_dir.parent / legacy_name
        if legacy_dir == data_dir or not legacy_dir.is_dir():
            continue
        for source in legacy_dir.rglob("*"):
            relative = source.relative_to(legacy_dir)
            destination = data_dir / relative
            if source.is_dir():
                destination.mkdir(parents=True, exist_ok=True)
            elif not destination.exists():
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, destination)
    return data_dir


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("ArchChat")
    app.setApplicationDisplayName("Arch Chat")
    flatpak_id = os.environ.get("FLATPAK_ID")
    app.setDesktopFileName(flatpak_id if flatpak_id else __desktop_id__)
    app.setOrganizationName("ArchChat")
    app.setWindowIcon(QIcon(str(Path(__file__).parent / "assets" / "arch-chat.svg")))

    data_dir = resolve_app_data_dir()
    update_config_error = None
    try:
        update_repository = load_repository(data_dir / "update-source.json")
    except UpdateError as error:
        update_repository = None
        update_config_error = str(error)

    profile_store = ProfileStore(data_dir / "profile.json")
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
