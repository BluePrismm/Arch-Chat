import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from archchat.install import desktop_entry, install


class DesktopEntryTests(unittest.TestCase):
    def test_entry_uses_arch_chat_name_and_icon(self):
        entry = desktop_entry(Path("/home/test/.local/share/arch-chat/venv/bin/arch-chat"))
        self.assertIn("Name=Arch Chat\n", entry)
        self.assertIn("Icon=arch-chat\n", entry)
        self.assertIn("Terminal=false\n", entry)

    def test_executable_path_with_spaces_is_quoted(self):
        entry = desktop_entry(Path("/home/test user/Arch Chat/venv/bin/arch-chat"))
        self.assertIn('Exec="/home/test user/Arch Chat/venv/bin/arch-chat"', entry)

    def test_installer_copies_transparent_arch_chat_mark_for_app_icon(self):
        project = Path(__file__).parents[1]
        source_icon = project / "archchat" / "assets" / "arch-chat.svg"
        with tempfile.TemporaryDirectory() as directory, patch("archchat.install.subprocess.run"):
            data_home = Path(directory) / "share"
            install(project, data_home)
            installed_icon = data_home / "icons" / "hicolor" / "scalable" / "apps" / "arch-chat.svg"
            self.assertEqual(installed_icon.read_bytes(), source_icon.read_bytes())


if __name__ == "__main__":
    unittest.main()
