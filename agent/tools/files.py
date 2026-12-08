"""Чтение и запись файлов на этом компьютере."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from .base import Tool, ToolError, schema, truncate


def _path(p: str) -> Path:
    return Path(os.path.expanduser(p)).resolve()


def read_file(data: dict[str, Any]) -> str:
    path = _path(data["path"])
    if not path.is_file():
        raise ToolError(f"Файл не найден: {path}")
    if path.stat().st_size > 5_000_000:
        raise ToolError("Файл больше 5 МБ — прочитай его частями через run_command (head/tail/Select-String).")
    return truncate(path.read_text(encoding="utf-8", errors="replace"), 60_000)


def write_file(data: dict[str, Any]) -> str:
    path = _path(data["path"])
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = "a" if data.get("append") else "w"
    with path.open(mode, encoding="utf-8") as fh:
        fh.write(data["content"])
    return f"Записано {len(data['content'])} символов в {path}"


def list_dir(data: dict[str, Any]) -> str:
    path = _path(data.get("path") or "~")
    if not path.is_dir():
        raise ToolError(f"Папка не найдена: {path}")
    lines = []
    for entry in sorted(path.iterdir(), key=lambda e: (not e.is_dir(), e.name.lower()))[:500]:
        if entry.is_dir():
            lines.append(f"[папка] {entry.name}/")
        else:
            try:
                size = entry.stat().st_size
            except OSError:
                size = -1
            lines.append(f"        {entry.name}  ({size} байт)")
    return f"{path}\n" + "\n".join(lines)


def tools() -> list[Tool]:
    return [
        Tool(
            name="read_file",
            description="Прочитать текстовый файл на компьютере пользователя.",
            input_schema=schema({"path": {"type": "string"}}, ["path"]),
            handler=read_file,
            kind="read",
        ),
        Tool(
            name="write_file",
            description="Создать или перезаписать текстовый файл (append=true — дописать в конец).",
            input_schema=schema(
                {"path": {"type": "string"}, "content": {"type": "string"}, "append": {"type": "boolean"}},
                ["path", "content"],
            ),
            handler=write_file,
            kind="write",
            summary=lambda d: f"[компьютер] {'дописать в' if d.get('append') else 'записать'} файл {d.get('path')} ({len(d.get('content', ''))} символов)",
        ),
        Tool(
            name="list_dir",
            description="Показать содержимое папки на компьютере пользователя.",
            input_schema=schema({"path": {"type": "string"}}),
            handler=list_dir,
            kind="read",
        ),
    ]
