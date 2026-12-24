# ArchChat

ArchChat is a local-first desktop messaging prototype for Linux. The interface and application logic are Python with PySide6. Your username and theme are stored in `profile.json`; an uploaded avatar is copied to `profile-picture.png`; friends and chat history are stored in SQLite on this device.

## Requirements

- Python 3.10 or newer
- PySide6 Essentials 6.8 or newer
- Debian--May not work yet
- Arch linux

## Install on Debian or Arch Linux

Install the base Python tools first:

```sh
# Debian
sudo apt install python3 python3-venv python3-pip

# Arch Linux
sudo pacman -S python python-pip
```

From the project directory, create the application-menu launcher:

```sh
cd ArchChat
python3 -m archchat.install
```

The installer creates a private virtual environment and adds **Arch Chat** to your desktop's Applications menu with the transparent cyan Arch Chat mark. It installs per-user and does not require `sudo`. App data remains in the platform data directory, normally `~/.local/share/ArchChat/` on Linux.

## Registered accounts, friends, and presence

Arch Chat can use a shared account server for registration, login, friend requests, direct messages, and online/offline presence:

```sh
python3 -m archchat.server --host 0.0.0.0 --port 8765 --database archchat-server.sqlite3
```

The server requires a network-reachable URL such as `https://chat.example.com`. For local testing, use `http://127.0.0.1:8765`. In the app, click your profile avatar and use **Register** or **Sign in**.

Each account needs a unique username and password. Use **+** in the inbox to send a friend request to another registered username. Accepted friends show **Online** or **Offline** in the conversation header. The app sends heartbeat data every few seconds and polls for new messages and presence updates.

Server deployments should place this HTTP server behind HTTPS, a firewall, and a reverse proxy if it will be exposed to the Internet.

## Run with Flatpak

Install Flatpak and Flatpak Builder, then add Flathub:

```sh
# Debian/Ubuntu
sudo apt install flatpak flatpak-builder

# Arch Linux
sudo pacman -S flatpak flatpak-builder

flatpak --user remote-add --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo
```

From the project directory, build and install Arch Chat for the current user:

```sh
cd ~/Documents/ArchChat
flatpak-builder --force-clean --user --install-deps-from=flathub --install --repo=flatpak/repo flatpak/build flatpak/io.github.blueprismm.archchat.json
```

Run the app from a terminal or launch it from your desktop application menu:

```sh
flatpak run io.github.blueprismm.archchat
```

To rebuild and update the locally installed app after source changes, run the `flatpak-builder` command again.

To uninstall the app:

```sh
flatpak uninstall io.github.blueprismm.archchat
```

## Start from a terminal

From the project directory, install the package in editable mode and start Arch Chat:

```sh
cd ~/Documents/ArchChat
python3 -m pip install --user -e .
python3 -m archchat
```

On systems that protect the system Python, use a virtual environment instead:

```sh
cd ~/Documents/ArchChat
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
python -m archchat
```

## Run tests

```sh
python -m unittest discover -s tests -p 'test_*.py' -v
```

## Data and scope

Application files are in the platform data directory, normally `~/.local/share/ArchChat/` on Linux. `profile.json` stores your chosen username. Friends are local contacts only; username lookup and message delivery between different computers need a server.

Open the gear icon to check for updates, switch between dark and light themes, choose a PNG profile picture, or set a chat wallpaper from PNG, JPG, WEBP, or BMP images (maximum 20 MB, 8192 × 8192 pixels). Theme, avatar, and wallpaper preferences stay in the application data directory on this computer. The wallpaper is dimmed in dark mode and lightened in light mode for message readability.

Use the composer emoji button to insert emoji, the **GIF** button to search Tenor, or the sticker button to send a PNG image. Tenor requires an API key; enter one in the GIF search dialog or set `TENOR_API_KEY`. Entered keys are saved in the local profile. Stickers and selected GIFs are stored with the local chat archive; this prototype does not deliver messages or media to other devices.

Use the **Remove** button to select friends and remove them, or use **Group** to select at least two friends and create a local group chat. Right-click a conversation to remove that conversation.

## Automatic updates

The app checks `BluePrismm/Arch-Chat` GitHub Releases at startup and once per hour when no newer stable release is available or you choose **Remind me in an hour**. A different repository can override this by creating `update-source.json` in the app data directory (normally `~/.local/share/ArchChat/`):

```json
{
	"github_repository": "OWNER/REPOSITORY"
}
```

Push a version tag such as `v1.1.0` to run `.github/workflows/publish-release.yml`; it builds a wheel with the tag's version and publishes it to GitHub Releases. Regular updates increase the minor version by 0.1 (for example, `1.1.0` to `1.2.0`); patch tags are available for fixes. The updater expects the matching asset `archchat-1.1.0-py3-none-any.whl`. It only downloads HTTPS GitHub release assets, requires GitHub's SHA-256 asset digest, verifies the downloaded wheel before pip installs it, and restarts the app after success. The configured repository is currently empty, so it will not find an update until the source and first release are published there.

Arch Chat is an unofficial third-party application and is not endorsed by or affiliated with the Arch Linux project.
