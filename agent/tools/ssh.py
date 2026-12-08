"""Команды на серверах пользователя по SSH (серверы описаны в servers.yaml)."""

from __future__ import annotations

import os
import threading
from typing import Any

import paramiko

from ..config import settings
from .base import Tool, ToolError, schema, truncate

_clients: dict[str, paramiko.SSHClient] = {}
_lock = threading.Lock()


def _connect(name: str) -> paramiko.SSHClient:
    cfg = settings.servers.get(name)
    if not cfg:
        raise ToolError(f"Сервер '{name}' не найден. Доступные: {', '.join(settings.servers) or 'нет (заполните servers.yaml)'}")
    with _lock:
        client = _clients.get(name)
        if client and client.get_transport() and client.get_transport().is_active():
            return client
        client = paramiko.SSHClient()
        client.load_system_host_keys()
        # Первое подключение к новому серверу: ключ запоминается (как ssh с accept-new).
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        password = os.getenv(cfg["password_env"]) if cfg.get("password_env") else None
        key_file = os.path.expanduser(cfg["key_file"]) if cfg.get("key_file") else None
        try:
            client.connect(
                hostname=cfg["host"], port=int(cfg.get("port", 22)), username=cfg.get("user", "root"),
                key_filename=key_file, password=password, timeout=20,
                allow_agent=True, look_for_keys=key_file is None and password is None,
            )
        except Exception as exc:  # noqa: BLE001
            raise ToolError(f"Не удалось подключиться к '{name}' ({cfg['host']}): {exc}") from exc
        _clients[name] = client
        return client


def ssh_exec(data: dict[str, Any]) -> str:
    name = data["server"]
    client = _connect(name)
    timeout = int(data.get("timeout") or 120)
    try:
        _, stdout, stderr = client.exec_command(data["command"], timeout=timeout, get_pty=False)
        out = stdout.read().decode("utf-8", errors="replace")
        err = stderr.read().decode("utf-8", errors="replace")
        code = stdout.channel.recv_exit_status()
    except Exception as exc:  # noqa: BLE001
        _clients.pop(name, None)
        raise ToolError(f"Ошибка при выполнении на '{name}': {exc}") from exc
    result = f"[{name}] [код выхода {code}]\n{out}"
    if err:
        result += f"\n[stderr]\n{err}"
    return truncate(result.strip())


def list_servers(_: dict[str, Any]) -> str:
    if not settings.servers:
        return "Серверы не настроены. Пользователь должен заполнить servers.yaml."
    return "\n".join(
        f"- {name}: {cfg.get('user', 'root')}@{cfg.get('host')}:{cfg.get('port', 22)} — {cfg.get('description', '')}"
        for name, cfg in settings.servers.items()
    )


def tools() -> list[Tool]:
    return [
        Tool(
            name="list_servers",
            description="Список серверов пользователя, к которым есть SSH-доступ.",
            input_schema=schema({}),
            handler=list_servers,
        ),
        Tool(
            name="ssh_exec",
            description=(
                "Выполнить shell-команду на сервере пользователя по SSH. Команда выполняется "
                "неинтерактивно (без ввода с клавиатуры): используй флаги -y, sudo -n и т.п."
            ),
            input_schema=schema(
                {
                    "server": {"type": "string", "description": "Имя сервера из list_servers"},
                    "command": {"type": "string"},
                    "timeout": {"type": "integer", "description": "Секунды, по умолчанию 120"},
                },
                ["server", "command"],
            ),
            handler=ssh_exec,
            kind="command",
            summary=lambda d: f"[сервер {d.get('server')}] $ {d.get('command')}",
        ),
    ]
