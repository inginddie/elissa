"""Paths, settings and secrets.

Everything the app writes lives in the user's data folder (override with ELISSA_HOME for tests):
%APPDATA%\\Elissa on Windows, ~/Library/Application Support/Elissa on macOS, ~/.local/share/Elissa on Linux. The
program itself lives elsewhere (on Windows %LOCALAPPDATA%\\Elissa): uninstalling never touches the user's memory.
API keys and the mail password never touch disk: they go to the system's keychain via keyring (Credential Manager,
macOS Keychain, Secret Service).
"""
import json
import os
import shutil
import sys
from pathlib import Path

import keyring
from platformdirs import user_data_dir, user_desktop_dir, user_documents_dir, user_downloads_dir

APP_NAME = "Elissa"
KEYRING_SERVICE = "Elissa"

HOME = Path(os.getenv("ELISSA_HOME") or user_data_dir(APP_NAME, appauthor=False, roaming=True))
# v0.1 kept its data where the program is installed now.
LEGACY_HOME = Path(os.getenv("LOCALAPPDATA", Path.home())) / APP_NAME


def migrate_legacy_home() -> None:
    if sys.platform != "win32" or os.getenv("ELISSA_HOME") or HOME.exists():  # v0.1 existed only on Windows
        return
    items = [LEGACY_HOME / name for name in ("settings.json", "memoria", "logs")]
    if not any(p.exists() for p in items):
        return
    HOME.mkdir(parents=True, exist_ok=True)
    for p in items:
        if p.exists():
            shutil.move(str(p), str(HOME / p.name))


SETTINGS_FILE = HOME / "settings.json"
LOG_DIR = HOME / "logs"
SOUNDS_DIR = HOME / "sounds"  # the user's replacements for the built-in sounds
DOWNLOADS = Path.home() / "Downloads"

# Static files live next to the package, or inside the PyInstaller bundle when frozen.
BUNDLE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
STATIC = BUNDLE / "elissa" / "static"

def default_folders() -> list[str]:
    """Documents, Desktop and Downloads, wherever the system keeps them (OneDrive, localized XDG names…).

    Never the whole home folder: on macOS and Linux it also holds dotfolders with tokens and keys (.config, .netrc,
    .git-credentials…) that a prompt injection could ask her to read. Settings saved before this change keep their
    folders: only new installs start here, and the user can add any folder in Settings.
    """
    home = Path.home().resolve()
    folders = []
    for where in (user_documents_dir, user_desktop_dir, user_downloads_dir):
        try:
            folder = str(Path(where()))
        except Exception:  # an unusual system without that folder
            continue
        # some Linux setups point XDG_DESKTOP_DIR (or another) at $HOME itself
        if Path(folder).resolve() != home and folder not in folders:
            folders.append(folder)
    return folders


DEFAULTS = {
    "name": "Elissa",
    "user_name": "",
    "ui_language": "auto",     # auto (from Windows) | es | en
    "language_autosynced": False,  # speech language already matched to Windows' once (never forced again)
    "theme": "auto",           # auto (light, dark when the system is dark) | light | dark
    # LLM
    "provider": "",            # empty until the first-run wizard is completed
    "model": "",
    "base_url": "",            # only for the "custom" provider
    "context_budget": 30000,   # tokens of history before compacting older turns
    # voice
    "voice": "es-CO-SalomeNeural",
    "speed": 1.1,
    "stt": "auto",             # auto | openai | groq | local | endpoint (auto: a cloud key, else endpoint, else local)
    "stt_local_model": "base", # whisper.cpp model when stt == local: base | small
    "stt_url": "",             # OpenAI-compatible /audio/transcriptions endpoint when stt == endpoint
    "language": "es-CO",
    # behaviour
    "continuous": True,
    "hotkey": "ctrl+alt+space",  # global shortcut to talk
    "wake_word": False,
    "barge_in": False,         # talking over Elissa interrupts her (best with headphones)        # « Hola Elissa »: local wake phrase (keeps the microphone open)
    "pinned": True,
    "sounds": True,
    "sound_volume": 0.6,
    "allowed_folders": default_folders(),  # an empty list means no folder at all, not the home folder
    "computer_use": True,
    "mcp_servers": [],         # integrations: [{id, name, transport: stdio|http, command, args, url, enabled, trust_reads}]      # see, focus and act on other windows (reading and acting always need approval)
    # mail (IMAP to read, SMTP to send)
    "mail_enabled": False,
    "mail_send": False,        # sending is a separate opt-in; every message still needs approval
    "mail_server": "",
    "mail_user": "",
    "agent_alerts_voice": False,
    "spotify_client_id": "",
    "duck_level": 0.2,  # other apps play at this fraction while Elissa listens and answers (1 = leave them)  # the user's own app in the Spotify developer dashboard (PKCE, no secret)  # also say Claude Code / Codex alerts out loud
}


# Chat models switched off (or with a shutdown date) and their replacement, applied to stored settings.
RETIRED_MODELS = {
    "gpt-5-mini": "gpt-6-luna",  # OpenAI, shutdown 2026-12-11
    "openai/gpt-5-mini": "openai/gpt-6-luna",  # same model on OpenRouter
    "llama-3.3-70b-versatile": "openai/gpt-oss-120b",  # Groq, off since 2026-08-16
}


def load_settings() -> dict:
    settings = dict(DEFAULTS)
    if SETTINGS_FILE.exists():
        stored = json.loads(SETTINGS_FILE.read_text("utf-8"))
        settings.update({k: v for k, v in stored.items() if k in DEFAULTS})
    if settings["theme"] not in ("auto", "light", "dark"):
        settings["theme"] = "auto"
    if settings["stt"] not in ("auto", "openai", "groq", "local", "endpoint"):  # v0.1 used Edge's recognizer
        settings["stt"] = "endpoint" if settings["stt_url"] else "auto"
    settings["model"] = RETIRED_MODELS.get(settings["model"], settings["model"])
    return settings


def save_settings(settings: dict) -> None:
    HOME.mkdir(parents=True, exist_ok=True)
    SETTINGS_FILE.write_text(json.dumps(settings, indent=2, ensure_ascii=False), "utf-8")


def get_secret(name: str) -> str:
    try:
        return keyring.get_password(KEYRING_SERVICE, name) or ""
    except Exception:
        return ""


def set_secret(name: str, value: str) -> None:
    if value:
        keyring.set_password(KEYRING_SERVICE, name, value)
    else:
        try:
            keyring.delete_password(KEYRING_SERVICE, name)
        except Exception:
            pass


def api_key_name(provider: str) -> str:
    return f"api_key:{provider}"
