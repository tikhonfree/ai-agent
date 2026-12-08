"""Долговременная память агента и обмен файлами с пользователем."""

from __future__ import annotations

import datetime as dt
import os
from pathlib import Path
from typing import Any, Callable

from ..config import ROOT
from .base import Tool, ToolError, schema

MEMORY_FILE = ROOT / "data" / "memory.md"
UPLOADS = ROOT / "data" / "uploads"


def read_memory() -> str:
    if MEMORY_FILE.exists():
        return MEMORY_FILE.read_text(encoding="utf-8").strip()
    return ""


def remember(data: dict[str, Any]) -> str:
    MEMORY_FILE.parent.mkdir(parents=True, exist_ok=True)
    with MEMORY_FILE.open("a", encoding="utf-8") as fh:
        fh.write(f"- {data['fact'].strip()}  ({dt.date.today().isoformat()})\n")
    return "Запомнил."


def forget(data: dict[str, Any]) -> str:
    text = read_memory()
    needle = data["text"].strip().lower()
    lines = [ln for ln in text.splitlines() if needle not in ln.lower()]
    removed = len(text.splitlines()) - len(lines)
    MEMORY_FILE.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    return f"Удалено записей: {removed}"


def tools(share_file: Callable[[Path], str] | None) -> list[Tool]:
    result = [
        Tool("remember",
             "Запомнить надолго факт о пользователе, его устройствах, серверах, предпочтениях (сохраняется между разговорами). "
             "Не сохраняй пароли и секретные ключи.",
             schema({"fact": {"type": "string"}}, ["fact"]), remember, kind="read"),
        Tool("forget", "Удалить из памяти записи, содержащие этот текст.",
             schema({"text": {"type": "string"}}, ["text"]), forget, kind="write",
             summary=lambda d: f"[память] удалить записи с «{d.get('text')}»"),
    ]
    if share_file:
        def send_file(data: dict[str, Any]) -> str:
            path = Path(os.path.expanduser(data["path"])).resolve()
            if not path.is_file():
                raise ToolError(f"Файл не найден: {path}")
            return share_file(path)

        result.append(Tool(
            "send_file_to_user",
            "Отправить пользователю файл с этого компьютера (он сможет скачать его на планшет/телефон). "
            "Используй, когда создал документ, картинку, архив и т.п. для пользователя.",
            schema({"path": {"type": "string"}}, ["path"]), send_file, kind="read"))
    return result
