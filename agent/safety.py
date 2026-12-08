"""Решает, нужно ли спрашивать пользователя перед действием."""

from __future__ import annotations

import re
from typing import Any

from .config import settings
from .tools.base import Tool

DANGEROUS_PATTERNS = [
    r"\brm\s+(-[a-zA-Z]*[rf][a-zA-Z]*\s+)+",      # rm -rf / rm -r / rm -f
    r"\bmkfs(\.\w+)?\b",
    r"\bdd\s+.*\bof=",
    r"\b(shutdown|reboot|poweroff|halt|init\s+0|init\s+6)\b",
    r"\bformat\s+[a-zA-Z]:",
    r"\b(del|erase)\s+/[sq]",
    r"\b(rd|rmdir)\s+/s",
    r"Remove-Item\b.*-Recurse",
    r"\bStop-Computer\b|\bRestart-Computer\b",
    r"\bchmod\s+(-R\s+)?[0-7]*777\s+/",
    r"\bchown\s+-R\b",
    r":\(\)\s*\{",                                  # fork bomb
    r">\s*/dev/(sd|nvme|hd|mmcblk)",
    r"\b(DROP|TRUNCATE)\s+(DATABASE|TABLE|SCHEMA)\b",
    r"\bDELETE\s+FROM\b(?!.*\bWHERE\b)",
    r"\bgit\s+push\b.*(--force|-f\b)",
    r"\bgit\s+(reset\s+--hard|clean\s+-[a-z]*f)",
    r"(curl|wget)[^|]*\|\s*(sudo\s+)?(ba|z)?sh\b",
    r"\bsystemctl\s+(stop|disable|mask)\b",
    r"\b(iptables\s+-F|ufw\s+(enable|disable|reset|deny))",
    r"\b(userdel|deluser|passwd|usermod)\b",
    r"\bkill(all)?\s+-9\b",
    r"\bcrontab\s+-r\b",
    r"\bdocker\s+(system\s+prune|volume\s+(rm|prune)|rm\s+-f|rmi)\b",
    r"\b(apt(-get)?|yum|dnf|pacman|brew)\s+(remove|purge|autoremove|-R)\b",
    r"\bpm\s+(uninstall|clear)\b",                  # android
    r"\b(truncate|shred|wipefs|fdisk|parted)\b",
    r"\bsudo\s+su\b",
]
_DANGEROUS = re.compile("|".join(DANGEROUS_PATTERNS), re.IGNORECASE)


def confirmation_reason(tool: Tool, data: dict[str, Any]) -> str | None:
    """Возвращает текст вопроса, если нужно подтверждение, иначе None."""
    mode = settings.confirm_mode
    if mode == "never":
        return None
    text = tool.describe(data)
    if tool.kind == "command" and _DANGEROUS.search(text):
        return f"⚠️ Опасная команда:\n{text}"
    if mode == "commands" and tool.kind in {"command", "write"}:
        return text
    return None
