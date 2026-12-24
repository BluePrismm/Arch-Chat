from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from PySide6.QtCore import QThread, Signal


_REPOSITORY_PATTERN = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_VERSION_PATTERN = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")
_DIGEST_PATTERN = re.compile(r"^sha256:([a-fA-F0-9]{64})$")
DEFAULT_GITHUB_REPOSITORY = "BluePrismm/Arch-Chat"
_MAX_WHEEL_BYTES = 100 * 1024 * 1024
_ALLOWED_DOWNLOAD_HOSTS = {
    "github.com",
    "release-assets.githubusercontent.com",
    "objects.githubusercontent.com",
}


class UpdateError(RuntimeError):
    pass


@dataclass(frozen=True)
class ReleaseUpdate:
    version: str
    wheel_url: str
    sha256: str
    filename: str


def _version_tuple(value: str) -> tuple[int, int, int]:
    match = _VERSION_PATTERN.fullmatch(value)
    if not match:
        raise UpdateError(f"Unsupported release version: {value}")
    return tuple(int(part) for part in match.groups())


def load_repository(config_path: Path) -> str | None:
    configured = os.environ.get("ARCHCHAT_GITHUB_REPO")
    if configured is None:
        try:
            data = json.loads(Path(config_path).read_text(encoding="utf-8"))
        except FileNotFoundError:
            data = {}
        except (OSError, json.JSONDecodeError) as error:
            raise UpdateError(f"Could not read update source config: {error}") from error
        configured = data.get("github_repository", DEFAULT_GITHUB_REPOSITORY) if isinstance(data, dict) else DEFAULT_GITHUB_REPOSITORY

    if not configured:
        return None
    if not isinstance(configured, str) or not _REPOSITORY_PATTERN.fullmatch(configured):
        raise UpdateError("github_repository must be written as owner/repository.")
    return configured


def select_update(repository: str, current_version: str, release: dict) -> ReleaseUpdate | None:
    if release.get("draft") or release.get("prerelease"):
        return None

    tag = release.get("tag_name", "")
    remote_version = _version_tuple(tag)
    if remote_version <= _version_tuple(current_version):
        return None

    version_text = ".".join(str(part) for part in remote_version)
    filename = f"archchat-{version_text}-py3-none-any.whl"
    assets = release.get("assets", [])
    asset = next((item for item in assets if item.get("name") == filename), None)
    if asset is None:
        raise UpdateError(f"Release {tag} does not contain {filename}.")

    digest_match = _DIGEST_PATTERN.fullmatch(asset.get("digest") or "")
    if not digest_match:
        raise UpdateError("GitHub did not provide a SHA-256 digest for the release wheel; refusing an unverified update.")

    download_url = asset.get("browser_download_url", "")
    parsed_url = urlparse(download_url)
    if parsed_url.scheme != "https" or parsed_url.hostname != "github.com":
        raise UpdateError("The release wheel URL is not a trusted GitHub HTTPS URL.")

    return ReleaseUpdate(version_text, download_url, digest_match.group(1).lower(), filename)


def check_latest_release(repository: str, current_version: str) -> ReleaseUpdate | None:
    if not _REPOSITORY_PATTERN.fullmatch(repository):
        raise UpdateError("GitHub repository must be written as owner/repository.")
    request = Request(
        f"https://api.github.com/repos/{repository}/releases/latest",
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "Arch-Chat-Updater",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    try:
        with urlopen(request, timeout=15) as response:
            payload = json.loads(response.read(2 * 1024 * 1024))
    except HTTPError as error:
        error.close()
        if error.code == 404:
            raise UpdateError(
                f"No public GitHub release was found for {repository}. The repository may be empty or have no releases yet."
            ) from error
        raise UpdateError(f"Could not check GitHub Releases: {error}") from error
    except (URLError, TimeoutError, OSError, json.JSONDecodeError) as error:
        raise UpdateError(f"Could not check GitHub Releases: {error}") from error
    return select_update(repository, current_version, payload)


def download_and_install(update: ReleaseUpdate, python_executable: str | None = None) -> None:
    request = Request(update.wheel_url, headers={"User-Agent": "Arch-Chat-Updater"})
    digest = hashlib.sha256()
    total = 0
    try:
        with urlopen(request, timeout=30) as response:
            final_host = urlparse(response.geturl()).hostname
            if final_host not in _ALLOWED_DOWNLOAD_HOSTS:
                raise UpdateError("GitHub redirected the wheel download to an untrusted host.")
            with tempfile.TemporaryDirectory(prefix="arch-chat-update-") as temporary_dir:
                wheel_path = Path(temporary_dir) / update.filename
                with wheel_path.open("wb") as wheel_file:
                    while chunk := response.read(1024 * 1024):
                        total += len(chunk)
                        if total > _MAX_WHEEL_BYTES:
                            raise UpdateError("The release wheel exceeds the 100 MB download limit.")
                        digest.update(chunk)
                        wheel_file.write(chunk)

                if total == 0 or digest.hexdigest() != update.sha256:
                    raise UpdateError("The downloaded wheel failed its SHA-256 integrity check.")

                command = [
                    python_executable or sys.executable,
                    "-m",
                    "pip",
                    "install",
                    "--no-deps",
                    "--force-reinstall",
                    str(wheel_path),
                ]
                result = subprocess.run(command, capture_output=True, text=True, timeout=600)
                if result.returncode:
                    detail = result.stderr.strip() or result.stdout.strip()
                    raise UpdateError(f"Could not install Arch Chat {update.version}: {detail[-1500:]}")
    except (HTTPError, URLError, TimeoutError, OSError, subprocess.SubprocessError) as error:
        if isinstance(error, UpdateError):
            raise
        raise UpdateError(f"Could not download or install the update: {error}") from error


class ReleaseChecker(QThread):
    checked = Signal(object)
    failed = Signal(str)

    def __init__(self, repository: str, current_version: str, parent=None):
        super().__init__(parent)
        self.repository = repository
        self.current_version = current_version

    def run(self) -> None:
        try:
            self.checked.emit(check_latest_release(self.repository, self.current_version))
        except UpdateError as error:
            self.failed.emit(str(error))


class ReleaseInstaller(QThread):
    installed = Signal()
    failed = Signal(str)

    def __init__(self, update: ReleaseUpdate, python_executable: str | None = None, parent=None):
        super().__init__(parent)
        self.update = update
        self.python_executable = python_executable

    def run(self) -> None:
        try:
            download_and_install(self.update, self.python_executable)
        except UpdateError as error:
            self.failed.emit(str(error))
        else:
            self.installed.emit()
