import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from urllib.error import HTTPError
from unittest.mock import patch

from archchat.updater import (
    DEFAULT_GITHUB_REPOSITORY,
    ReleaseUpdate,
    UpdateError,
    check_latest_release,
    download_and_install,
    load_repository,
    select_update,
)


def release(version="v1.1.0", digest=None):
    digest = digest or "sha256:" + ("a" * 64)
    filename = f"archchat-{version.removeprefix('v')}-py3-none-any.whl"
    return {
        "tag_name": version,
        "draft": False,
        "prerelease": False,
        "assets": [{
            "name": filename,
            "digest": digest,
            "browser_download_url": f"https://github.com/example/archchat/releases/download/{version}/{filename}",
        }],
    }


class ReleaseSelectionTests(unittest.TestCase):
    def test_selects_newer_release_and_matching_wheel(self):
        update = select_update("example/archchat", "1.0.0", release())
        self.assertEqual(update.version, "1.1.0")
        self.assertEqual(update.filename, "archchat-1.1.0-py3-none-any.whl")
        self.assertEqual(update.sha256, "a" * 64)

    def test_ignores_same_or_older_version(self):
        self.assertIsNone(select_update("example/archchat", "1.1.0", release()))
        self.assertIsNone(select_update("example/archchat", "1.2.0", release()))

    def test_ignores_prerelease(self):
        payload = release()
        payload["prerelease"] = True
        self.assertIsNone(select_update("example/archchat", "1.0.0", payload))

    def test_requires_matching_wheel_and_sha256_digest(self):
        payload = release(digest=None)
        payload["assets"][0]["digest"] = None
        with self.assertRaises(UpdateError):
            select_update("example/archchat", "1.0.0", payload)

        payload = release()
        payload["assets"][0]["name"] = "unrelated.whl"
        with self.assertRaises(UpdateError):
            select_update("example/archchat", "1.0.0", payload)

    def test_empty_repository_has_actionable_no_release_error(self):
        error = HTTPError("https://api.github.com/releases/latest", 404, "Not Found", {}, None)
        with patch("archchat.updater.urlopen", side_effect=error), self.assertRaisesRegex(
            UpdateError, "no releases yet"
        ):
            check_latest_release("example/archchat", "1.0.0")

    def test_rejects_non_github_asset_url(self):
        payload = release()
        payload["assets"][0]["browser_download_url"] = "https://bad.example/file.whl"
        with self.assertRaises(UpdateError):
            select_update("example/archchat", "1.0.0", payload)


class RepositoryConfigTests(unittest.TestCase):
    def test_missing_config_uses_project_release_repository(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict("os.environ", {}, clear=True):
            self.assertEqual(
                load_repository(Path(directory) / "missing.json"),
                DEFAULT_GITHUB_REPOSITORY,
            )

    def test_loads_repository_from_custom_json_file(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "update-source.json"
            config.write_text(json.dumps({"github_repository": "example/archchat"}), encoding="utf-8")
            with patch.dict("os.environ", {}, clear=True):
                self.assertEqual(load_repository(config), "example/archchat")

    def test_environment_value_overrides_config(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "update-source.json"
            config.write_text(json.dumps({"github_repository": "example/old"}), encoding="utf-8")
            with patch.dict("os.environ", {"ARCHCHAT_GITHUB_REPO": "example/new"}):
                self.assertEqual(load_repository(config), "example/new")

    def test_rejects_malformed_repository(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "update-source.json"
            config.write_text(json.dumps({"github_repository": "https://bad.example"}), encoding="utf-8")
            with patch.dict("os.environ", {}, clear=True), self.assertRaises(UpdateError):
                load_repository(config)


class VerifiedInstallTests(unittest.TestCase):
    def test_hash_is_checked_before_pip_install(self):
        content = b"wheel content"
        update = ReleaseUpdate(
            "1.1.0",
            "https://github.com/example/archchat/releases/download/v1.1.0/wheel.whl",
            hashlib.sha256(content).hexdigest(),
            "archchat-1.1.0-py3-none-any.whl",
        )

        class FakeResponse:
            def __init__(self):
                self.chunks = [content, b""]

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def geturl(self):
                return update.wheel_url

            def read(self, _size):
                return self.chunks.pop(0)

        def fake_pip(command, **_kwargs):
            self.assertTrue(Path(command[-1]).is_file())
            return type("Result", (), {"returncode": 0, "stderr": "", "stdout": ""})()

        with patch("archchat.updater.urlopen", return_value=FakeResponse()), patch(
            "archchat.updater.subprocess.run", side_effect=fake_pip
        ) as pip_run:
            download_and_install(update, "/usr/bin/python3")
        pip_run.assert_called_once()

    def test_bad_hash_never_invokes_pip(self):
        update = ReleaseUpdate(
            "1.1.0",
            "https://github.com/example/archchat/releases/download/v1.1.0/wheel.whl",
            "0" * 64,
            "archchat-1.1.0-py3-none-any.whl",
        )

        class FakeResponse:
            def __init__(self):
                self.chunks = [b"tampered", b""]

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def geturl(self):
                return update.wheel_url

            def read(self, _size):
                return self.chunks.pop(0)

        with patch("archchat.updater.urlopen", return_value=FakeResponse()), patch(
            "archchat.updater.subprocess.run"
        ) as pip_run, self.assertRaises(UpdateError):
            download_and_install(update, "/usr/bin/python3")
        pip_run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
