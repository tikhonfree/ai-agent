"""Команды в терминале этого компьютера."""

from __future__ import annotations

import os
import platform
import subprocess
from pathlib import Path
from typing import Any

from .base import Tool, ToolError, schema, truncate

IS_WINDOWS = platform.system() == "Windows"
SHELL_NAME = "PowerShell" if IS_WINDOWS else "bash"


def _argv(command: str) -> list[str]:
    if IS_WINDOWS:
        return ["powershell", "-NoProfile", "-NonInteractive", "-Command", command]
    shell = "/bin/bash" if Path("/bin/bash").exists() else "/bin/sh"
    return [shell, "-lc", command]


def run_command(data: dict[str, Any]) -> str:
    command = data["command"]
    cwd = os.path.expanduser(data.get("cwd") or "~")
    if not Path(cwd).is_dir():
        raise ToolError(f"Папка не найдена: {cwd}")

    if data.get("background"):
        kwargs: dict[str, Any] = {"cwd": cwd, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
        if IS_WINDOWS:
            kwargs["creationflags"] = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        else:
            kwargs["start_new_session"] = True
        proc = subprocess.Popen(_argv(command), **kwargs)
        return f"Запущено в фоне, PID {proc.pid}"

    timeout = int(data.get("timeout") or 120)
    try:
        proc = subprocess.run(
            _argv(command), cwd=cwd, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        out = (exc.stdout or "") if isinstance(exc.stdout, str) else ""
        raise ToolError(f"Команда не завершилась за {timeout} с. Вывод до этого момента:\n{truncate(out)}")
    out = proc.stdout
    if proc.stderr:
        out += f"\n[stderr]\n{proc.stderr}"
    return truncate(f"[код выхода {proc.returncode}]\n{out}".strip())


def tools() -> list[Tool]:
    return [
        Tool(
            name="run_command",
            description=(
                f"Выполнить команду в {SHELL_NAME} на компьютере пользователя ({platform.system()}). "
                "Возвращает код выхода, stdout и stderr. Для программ, которые не завершаются сами "
                "(открыть приложение, запустить сервер), ставь background=true."
            ),
            input_schema=schema(
                {
                    "command": {"type": "string", "description": "Команда целиком"},
                    "cwd": {"type": "string", "description": "Рабочая папка (по умолчанию домашняя)"},
                    "timeout": {"type": "integer", "description": "Таймаут в секундах, по умолчанию 120"},
                    "background": {"type": "boolean", "description": "Запустить и не ждать завершения"},
                },
                ["command"],
            ),
            handler=run_command,
            kind="command",
            summary=lambda d: f"[компьютер] $ {d.get('command')}",
        )
    ]
