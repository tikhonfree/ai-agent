"""Настройки агента: читаются из .env и servers.yaml."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


def _bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None or value.strip() == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on", "да"}


@dataclass
class Settings:
    # claude — Claude по API-ключу; ollama — бесплатная локальная модель без ключа
    backend: str = os.getenv("AGENT_BACKEND", "claude").strip().lower()
    ollama_url: str = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434")
    local_model: str = os.getenv("LOCAL_MODEL", "qwen3:8b")
    local_ctx: int = int(os.getenv("LOCAL_CTX", "32768"))
    local_vision: bool = _bool("LOCAL_VISION", False)
    local_think: bool = _bool("LOCAL_THINK", True)

    model: str = os.getenv("AGENT_MODEL", "claude-opus-5-5")
    effort: str = os.getenv("AGENT_EFFORT", "high")
    confirm_mode: str = os.getenv("CONFIRM_MODE", "dangerous").strip().lower()

    enable_shell: bool = _bool("ENABLE_SHELL", True)
    enable_files: bool = _bool("ENABLE_FILES", True)
    enable_ssh: bool = _bool("ENABLE_SSH", True)
    enable_browser: bool = _bool("ENABLE_BROWSER", True)
    enable_desktop: bool = _bool("ENABLE_DESKTOP", True)
    enable_android: bool = _bool("ENABLE_ANDROID", False)

    browser_headless: bool = _bool("BROWSER_HEADLESS", False)
    # chrome / msedge — использовать установленный Chrome или Edge вместо отдельного Chromium
    browser_channel: str = os.getenv("BROWSER_CHANNEL", "")
    browser_executable: str = os.getenv("BROWSER_EXECUTABLE", "")

    web_host: str = os.getenv("WEB_HOST", "127.0.0.1")
    web_port: int = int(os.getenv("WEB_PORT", "8765"))
    web_token: str = os.getenv("WEB_TOKEN", "")

    servers: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.confirm_mode not in {"dangerous", "commands", "never"}:
            self.confirm_mode = "dangerous"
        servers_file = ROOT / "servers.yaml"
        if servers_file.exists():
            data = yaml.safe_load(servers_file.read_text(encoding="utf-8")) or {}
            self.servers = data.get("servers", {}) or {}


settings = Settings()
