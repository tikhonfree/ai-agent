"""Чат с агентом в терминале.  Запуск:  python cli.py"""

from __future__ import annotations

import shlex
import sys
import threading
from pathlib import Path

from agent.config import settings
from agent.core import make_agent

GRAY, CYAN, RED, YELLOW, RESET = "\033[90m", "\033[36m", "\033[31m", "\033[33m", "\033[0m"


class TerminalUI:
    def on_text(self, delta: str) -> None:
        sys.stdout.write(delta)
        sys.stdout.flush()

    def on_update(self, text: str) -> None:
        print(f"\n{GRAY}… {text}{RESET}")

    def on_tool(self, text: str) -> None:
        print(f"{CYAN}{text}{RESET}")

    def on_tool_result(self, text: str, is_error: bool) -> None:
        lines = text.strip().splitlines()
        preview = "\n   ".join(lines[:6]) + (f"\n   … ещё {len(lines) - 6} строк" if len(lines) > 6 else "")
        print(f"{RED if is_error else GRAY}   {preview}{RESET}")

    def confirm(self, question: str) -> bool:
        print(f"\n{YELLOW}{question}{RESET}")
        return input(f"{YELLOW}Разрешить? [y/N]: {RESET}").strip().lower() in {"y", "yes", "д", "да"}

    def on_error(self, text: str) -> None:
        print(f"\n{RED}{text}{RESET}")

    def on_done(self) -> None:
        print()

    def share_file(self, path: Path) -> str:
        print(f"{CYAN}📄 Файл для вас: {path}{RESET}")
        return f"Пользователю показан путь к файлу: {path}"


def main() -> None:
    agent = make_agent(TerminalUI())
    print(f"AI-агент готов. Модель: {settings.local_model if settings.backend == 'ollama' else settings.model}. Подтверждения: {settings.confirm_mode}.")
    for note in agent.notes:
        print(f"{YELLOW}{note}{RESET}")
    print("Команды: /new — новый разговор, /file фото.jpg -- задача — прикрепить файл, /exit — выход.")
    print("Ctrl+C во время работы — остановить агента.\n")
    while True:
        try:
            text = input("Вы> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not text:
            continue
        if text in {"/exit", "/quit", "выход"}:
            break
        if text == "/new":
            agent.reset()
            print("Начат новый разговор.")
            continue
        attachments: list[Path] = []
        if text.startswith("/file "):
            # /file путь/к/фото.jpg [путь2 ...] -- текст задачи
            head, _, text = text[6:].partition("--")
            attachments = [Path(x).expanduser().resolve() for x in shlex.split(head)]
            missing = [str(a) for a in attachments if not a.is_file()]
            if missing:
                print(f"{RED}Не найдено: {', '.join(missing)}{RESET}")
                continue
            text = text.strip() or "Посмотри прикреплённые файлы."
        worker = threading.Thread(target=agent.run, args=(text, attachments), daemon=True)
        worker.start()
        while worker.is_alive():
            try:
                worker.join(0.2)
            except KeyboardInterrupt:
                print(f"\n{YELLOW}Останавливаю…{RESET}")
                agent.stop()


if __name__ == "__main__":
    main()
