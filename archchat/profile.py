import json
import re
import shutil
from pathlib import Path


_USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_]{3,24}$")
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_MAX_AVATAR_BYTES = 8 * 1024 * 1024
_MAX_BACKGROUND_BYTES = 20 * 1024 * 1024
_IMAGE_SIGNATURES = {
    ".png": (b"\x89PNG\r\n\x1a\n",),
    ".jpg": (b"\xff\xd8\xff",),
    ".jpeg": (b"\xff\xd8\xff",),
    ".webp": (b"RIFF",),
    ".bmp": (b"BM",),
}
_BACKGROUND_FILENAMES = {f"chat-background{extension}" for extension in _IMAGE_SIGNATURES}


def normalize_username(value: str) -> str:
    username = value.strip()
    if username.startswith("@"):
        username = username[1:]
    if not _USERNAME_PATTERN.fullmatch(username):
        raise ValueError("Use 3 to 24 letters, numbers, or underscores for a username.")
    return username


class ProfileStore:
    def __init__(self, path: Path):
        self.path = Path(path)

    def _read_data(self) -> dict:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        return data if isinstance(data, dict) else {}

    def _write_data(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary_path = self.path.with_suffix(self.path.suffix + ".tmp")
        temporary_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        temporary_path.replace(self.path)

    @property
    def username(self) -> str | None:
        try:
            return normalize_username(self._read_data().get("username", ""))
        except (AttributeError, ValueError):
            return None

    def save_username(self, username: str) -> str:
        clean_username = normalize_username(username)
        data = self._read_data()
        data["username"] = clean_username
        self._write_data(data)
        return clean_username

    @property
    def theme(self) -> str:
        theme = self._read_data().get("theme", "dark")
        return theme if isinstance(theme, str) and theme in {"dark", "light"} else "dark"

    def save_theme(self, theme: str) -> None:
        if theme not in {"dark", "light"}:
            raise ValueError("Theme must be 'dark' or 'light'.")
        data = self._read_data()
        data["theme"] = theme
        self._write_data(data)

    @property
    def tenor_api_key(self) -> str | None:
        value = self._read_data().get("tenor_api_key")
        return value.strip() if isinstance(value, str) and value.strip() else None

    def save_tenor_api_key(self, api_key: str) -> None:
        data = self._read_data()
        cleaned_key = api_key.strip()
        if cleaned_key:
            data["tenor_api_key"] = cleaned_key
        else:
            data.pop("tenor_api_key", None)
        self._write_data(data)

    @property
    def avatar_path(self) -> Path | None:
        if self._read_data().get("avatar_file") != "profile-picture.png":
            return None
        path = self.path.parent / "profile-picture.png"
        return path if path.is_file() else None

    def save_avatar(self, source: Path) -> Path:
        source = Path(source)
        if source.suffix.lower() != ".png" or not source.is_file():
            raise ValueError("Choose a PNG image file.")
        if source.stat().st_size > _MAX_AVATAR_BYTES:
            raise ValueError("Profile pictures must be 8 MB or smaller.")
        with source.open("rb") as image_file:
            if image_file.read(len(_PNG_SIGNATURE)) != _PNG_SIGNATURE:
                raise ValueError("The selected file is not a valid PNG image.")

        destination = self.path.parent / "profile-picture.png"
        temporary_path = self.path.parent / "profile-picture.png.tmp"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, temporary_path)
        temporary_path.replace(destination)
        data = self._read_data()
        data["avatar_file"] = destination.name
        self._write_data(data)
        return destination

    def clear_avatar(self) -> None:
        data = self._read_data()
        data.pop("avatar_file", None)
        self._write_data(data)
        (self.path.parent / "profile-picture.png").unlink(missing_ok=True)

    @property
    def background_path(self) -> Path | None:
        filename = self._read_data().get("background_file")
        if filename not in _BACKGROUND_FILENAMES:
            return None
        path = self.path.parent / filename
        return path if path.is_file() else None

    def save_background(self, source: Path) -> Path:
        source = Path(source)
        extension = source.suffix.lower()
        signatures = _IMAGE_SIGNATURES.get(extension)
        if not signatures or not source.is_file():
            raise ValueError("Choose a PNG, JPG, WEBP, or BMP image.")
        if source.stat().st_size > _MAX_BACKGROUND_BYTES:
            raise ValueError("Chat backgrounds must be 20 MB or smaller.")
        with source.open("rb") as image_file:
            header = image_file.read(12)
        if not any(header.startswith(signature) for signature in signatures):
            raise ValueError("The selected file does not match its image format.")
        if extension == ".webp" and header[8:12] != b"WEBP":
            raise ValueError("The selected file is not a valid WEBP image.")

        filename = f"chat-background{extension}"
        destination = self.path.parent / filename
        temporary_path = self.path.parent / f"{filename}.tmp"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, temporary_path)
        temporary_path.replace(destination)
        data = self._read_data()
        data["background_file"] = filename
        self._write_data(data)
        for old_filename in _BACKGROUND_FILENAMES - {filename}:
            (self.path.parent / old_filename).unlink(missing_ok=True)
        return destination

    def clear_background(self) -> None:
        data = self._read_data()
        data.pop("background_file", None)
        self._write_data(data)
        for filename in _BACKGROUND_FILENAMES:
            (self.path.parent / filename).unlink(missing_ok=True)

    @property
    def server_url(self) -> str:
        value = self._read_data().get("server_url")
        return value.strip().rstrip("/") if isinstance(value, str) and value.strip() else ""

    def save_server_url(self, server_url: str) -> None:
        data = self._read_data()
        cleaned = server_url.strip().rstrip("/")
        if cleaned:
            data["server_url"] = cleaned
        else:
            data.pop("server_url", None)
        self._write_data(data)

    @property
    def account_token(self) -> str | None:
        value = self._read_data().get("account_token")
        return value.strip() if isinstance(value, str) and value.strip() else None

    def save_account_token(self, token: str | None) -> None:
        data = self._read_data()
        if token:
            data["account_token"] = token.strip()
        else:
            data.pop("account_token", None)
        self._write_data(data)

    def save_account_session(self, username: str, server_url: str, token: str) -> str:
        clean_username = normalize_username(username)
        clean_server_url = server_url.strip().rstrip("/")
        clean_token = token.strip()
        if not clean_server_url:
            raise ValueError("Enter the server URL.")
        if not clean_token:
            raise ValueError("The server returned an empty account token.")
        data = self._read_data()
        data["username"] = clean_username
        data["server_url"] = clean_server_url
        data["account_token"] = clean_token
        self._write_data(data)
        return clean_username

    def sign_out(self) -> None:
        self.save_account_token(None)
