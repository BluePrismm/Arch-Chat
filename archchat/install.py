import os
import shutil
import subprocess
import sys
from pathlib import Path

from archchat import __desktop_id__


APP_ID = "arch-chat"


def _quote_exec(value: Path) -> str:
    escaped = str(value).replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def desktop_entry(executable: Path) -> str:
    command = _quote_exec(executable)
    return (
        "[Desktop Entry]\n"
        "Version=1.0\n"
        "Type=Application\n"
        "Name=Arch Chat\n"
        "GenericName=Messaging Client\n"
        "Comment=Global direct and group messaging for Linux\n"
        f"Exec={command}\n"
        f"TryExec={command}\n"
        f"Icon={APP_ID}\n"
        "Terminal=false\n"
        "Categories=Network;InstantMessaging;\n"
        "StartupNotify=true\n"
        f"StartupWMClass={__desktop_id__}\n"
    )


def _default_data_home() -> Path:
    configured = os.environ.get("XDG_DATA_HOME")
    return Path(configured).expanduser() if configured else Path.home() / ".local" / "share"


def install(project_root: Path | None = None, data_home: Path | None = None) -> Path:
    if not sys.platform.startswith("linux"):
        raise RuntimeError("The desktop launcher installer supports Linux only.")
    if sys.version_info < (3, 10):
        raise RuntimeError("Arch Chat requires Python 3.10 or newer.")

    project_root = Path(project_root or Path(__file__).resolve().parents[1]).resolve()
    data_home = Path(data_home or _default_data_home()).expanduser().resolve()
    install_dir = data_home / APP_ID
    environment_dir = install_dir / "venv"
    environment_python = environment_dir / "bin" / "python"
    ready_marker = install_dir / ".install-complete"
    install_dir.mkdir(parents=True, exist_ok=True)

    if not environment_python.exists():
        subprocess.run(
            [sys.executable, "-m", "venv", str(environment_dir)],
            check=True,
        )

    if ready_marker.exists():
        install_command = [
            str(environment_python), "-m", "pip", "install", "--force-reinstall", "--no-deps", str(project_root)
        ]
    else:
        install_command = [str(environment_python), "-m", "pip", "install", str(project_root)]
    subprocess.run(install_command, check=True)

    icon_dir = data_home / "icons" / "hicolor" / "scalable" / "apps"
    applications_dir = data_home / "applications"
    icon_dir.mkdir(parents=True, exist_ok=True)
    applications_dir.mkdir(parents=True, exist_ok=True)
    source_icon = project_root / "archchat" / "assets" / f"{APP_ID}.svg"
    installed_icon = icon_dir / f"{APP_ID}.svg"
    shutil.copyfile(source_icon, installed_icon)

    converter = shutil.which("convert")
    if converter:
        for size in (16, 22, 24, 32, 48, 64, 128, 256):
            sized_icon_dir = data_home / "icons" / "hicolor" / f"{size}x{size}" / "apps"
            sized_icon_dir.mkdir(parents=True, exist_ok=True)
            subprocess.run(
                [converter, "-background", "none", str(source_icon), "-resize", f"{size}x{size}", str(sized_icon_dir / f"{APP_ID}.png")],
                check=False,
            )

    executable = environment_dir / "bin" / APP_ID
    desktop_file = applications_dir / f"{__desktop_id__}.desktop"
    desktop_file.write_text(desktop_entry(executable), encoding="utf-8")
    desktop_file.chmod(0o644)
    legacy_desktop_file = applications_dir / f"{APP_ID}.desktop"
    if legacy_desktop_file != desktop_file and legacy_desktop_file.is_file():
        legacy_entry = legacy_desktop_file.read_text(encoding="utf-8")
        if (
            "Name=Arch Chat\n" in legacy_entry
            and f"Exec={_quote_exec(executable)}\n" in legacy_entry
            and f"Icon={APP_ID}\n" in legacy_entry
        ):
            legacy_desktop_file.unlink()
    ready_marker.write_text("installed\n", encoding="utf-8")

    updater = shutil.which("update-desktop-database")
    if updater:
        subprocess.run([updater, str(applications_dir)], check=False)

    icon_cache_updater = shutil.which("gtk-update-icon-cache")
    if icon_cache_updater:
        subprocess.run([icon_cache_updater, "-t", "-f", str(data_home / "icons" / "hicolor")], check=False)
    return desktop_file


def main() -> int:
    try:
        desktop_file = install()
    except (OSError, RuntimeError, subprocess.CalledProcessError) as error:
        print(f"Could not install Arch Chat: {error}", file=sys.stderr)
        return 1
    print(f"Arch Chat is installed in your application menu. Launcher: {desktop_file}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
