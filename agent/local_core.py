"""Агент на бесплатной локальной модели (Ollama): работает без API-ключа и без оплаты.

Модель запускается на вашем компьютере. Она заметно слабее Claude, поэтому:
- нет встроенного Computer Use — мышью/клавиатурой управляют простые инструменты,
  и только если модель умеет видеть картинки (LOCAL_VISION=true);
- поиск в интернете — через DuckDuckGo (tools/web.py).
"""

from __future__ import annotations

import platform
import threading
from pathlib import Path
from typing import Any

import httpx

from .config import settings
from .core import MAX_STEPS, UI, _load_tools, build_system_prompt, execute_tool
from .tools import web
from .tools.base import Tool, fit_image, image_block, schema

LOCAL_RULES = """
- Чтобы что-то сделать, ВЫЗЫВАЙ инструменты, а не описывай команды текстом. Не выдумывай результаты — сначала выполни и посмотри вывод.
- Если не знаешь ответа или сведения могли устареть — найди через web_search и прочитай источник через web_fetch.
- Делай задачу маленькими шагами: один-два вызова инструментов, затем проверка результата."""


def _desktop_tools(desktop: Any) -> list[Tool]:
    """Простые инструменты мыши и клавиатуры для моделей, которые видят картинки."""

    def shot(_: dict[str, Any]):
        return desktop.execute("screenshot", {}) + [{"type": "text", "text": f"Скриншот {desktop.shown_w}x{desktop.shown_h}. Координаты для мыши — в этих пикселях."}]

    def click(d: dict[str, Any]):
        name = {"left": "left_click", "right": "right_click", "double": "double_click"}.get(d.get("button", "left"), "left_click")
        return desktop.execute(name, {"coordinate": [d["x"], d["y"]]})

    def type_text(d: dict[str, Any]):
        return desktop.execute("type", {"text": d["text"]})

    def key(d: dict[str, Any]):
        return desktop.execute("key", {"text": d["keys"]})

    def scroll(d: dict[str, Any]):
        args: dict[str, Any] = {"scroll_direction": d.get("direction", "down"), "scroll_amount": d.get("amount", 3)}
        if "x" in d and "y" in d:
            args["coordinate"] = [d["x"], d["y"]]
        return desktop.execute("scroll", args)

    xy = {"x": {"type": "integer"}, "y": {"type": "integer"}}
    return [
        Tool("screen_screenshot", "Скриншот экрана компьютера. Делай его перед кликами, чтобы знать координаты.", schema({}), shot),
        Tool("mouse_click", "Кликнуть мышью в точке (x, y) последнего скриншота. button: left, right или double.",
             schema({**xy, "button": {"type": "string", "enum": ["left", "right", "double"]}}, ["x", "y"]), click, kind="action"),
        Tool("keyboard_type", "Напечатать текст в активное окно.", schema({"text": {"type": "string"}}, ["text"]), type_text, kind="action"),
        Tool("keyboard_key", "Нажать клавишу или сочетание: Return, Escape, Tab, ctrl+c, alt+tab, super и т.д.",
             schema({"keys": {"type": "string"}}, ["keys"]), key, kind="action"),
        Tool("mouse_scroll", "Прокрутить колесо мыши (direction: up/down/left/right).",
             schema({"direction": {"type": "string", "enum": ["up", "down", "left", "right"]},
                     "amount": {"type": "integer"}, **xy}), scroll, kind="action"),
    ]


def _coerce(tool: Tool, args: Any) -> Any:
    """Локальные модели иногда присылают числа строками и т.п. — аккуратно приводим типы."""
    if not isinstance(args, dict):
        return args
    props = tool.input_schema.get("properties", {})
    fixed = {}
    for key, value in args.items():
        kind = props.get(key, {}).get("type")
        if value is None:
            continue  # необязательный параметр, который модель передала пустым
        if kind == "integer" and isinstance(value, (str, float)):
            try:
                value = int(float(value))
            except ValueError:
                pass
        elif kind == "boolean" and isinstance(value, str):
            value = value.strip().lower() in {"true", "1", "yes", "да"}
        elif kind == "array" and isinstance(value, str):
            value = [value]
        elif kind == "string" and isinstance(value, (int, float)) and not isinstance(value, bool):
            value = str(value)
        fixed[key] = value
    return fixed


class LocalAgent:
    def __init__(self, ui: UI) -> None:
        from ollama import Client

        self.ui = ui
        self.client = Client(host=settings.ollama_url, timeout=900)
        tools, self.desktop, self.notes = _load_tools(getattr(ui, "share_file", None))
        for t in web.tools():
            tools[t.name] = t
        if self.desktop and settings.local_vision:
            for t in _desktop_tools(self.desktop):
                tools[t.name] = t
        elif self.desktop:
            self.notes.append("Управление мышью выключено: модель не видит экран (включите LOCAL_VISION=true и модель с поддержкой картинок).")
        self.tools = tools
        self.messages: list[dict[str, Any]] = []
        self._stop = threading.Event()
        self._think = settings.local_think
        self.notes.insert(0, f"Локальная модель {settings.local_model} (Ollama, без API-ключа).")

    # ---------- публичное ----------
    def reset(self) -> None:
        self.messages = []

    def stop(self) -> None:
        self._stop.set()

    def run(self, user_text: str, attachments: list[Path] | None = None) -> None:
        from ollama import ResponseError

        self._stop.clear()
        self.messages.append(self._user_message(user_text, attachments or []))
        try:
            self._loop()
        except (ConnectionError, httpx.ConnectError):
            self.ui.on_error(
                f"Не удалось подключиться к Ollama ({settings.ollama_url}). Установите Ollama с ollama.com, "
                f"запустите её и скачайте модель: ollama pull {settings.local_model}"
            )
        except ResponseError as exc:
            text = str(exc.error)
            if exc.status_code == 404 or "not found" in text.lower():
                self.ui.on_error(f"Модель не скачана. Выполните в терминале: ollama pull {settings.local_model}")
            elif "does not support tools" in text:
                self.ui.on_error(f"Модель {settings.local_model} не умеет вызывать инструменты. Выберите другую в LOCAL_MODEL (например qwen3:8b).")
            else:
                self.ui.on_error(f"Ошибка Ollama: {text}")
        except httpx.HTTPError as exc:
            self.ui.on_error(f"Ollama не ответила: {exc}. Возможно, модель слишком большая для этого компьютера.")
        finally:
            self.ui.on_done()

    # ---------- внутреннее ----------
    @staticmethod
    def _images_b64(paths: list[Path]) -> list[str]:
        from PIL import Image

        out = []
        for path in paths:
            if path.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif"}:
                try:
                    img, _ = fit_image(Image.open(path), 1568)
                    out.append(image_block(img, "JPEG")["source"]["data"])
                except Exception:  # noqa: BLE001
                    pass
        return out

    def _user_message(self, text: str, attachments: list[Path]) -> dict[str, Any]:
        msg: dict[str, Any] = {"role": "user", "content": text}
        if attachments:
            listing = "\n".join(f"- {p}" for p in attachments)
            msg["content"] = f"{text}\n\n[Пользователь прикрепил файлы, они сохранены на компьютере:\n{listing}]"
            if settings.local_vision:
                images = self._images_b64(attachments)
                if images:
                    msg["images"] = images
        return msg

    def _caps(self) -> list[str]:
        caps = []
        if settings.enable_shell:
            caps.append(f"- терминал компьютера пользователя (run_command), ОС: {platform.system()} {platform.release()}")
        if settings.enable_files:
            caps.append("- чтение/запись файлов (read_file, write_file, list_dir)")
        if settings.enable_ssh:
            caps.append(f"- SSH на серверы пользователя (ssh_exec): {', '.join(settings.servers) or 'пока не настроены'}")
        if settings.enable_browser:
            caps.append("- собственный браузер (browser_*): открывать сайты, читать, нажимать, заполнять формы, прикреплять файлы")
        if "screen_screenshot" in self.tools:
            caps.append("- экран, мышь и клавиатура компьютера (screen_screenshot, mouse_click, keyboard_type, keyboard_key, mouse_scroll)")
        if settings.enable_android:
            caps.append("- Android-планшет/телефон через ADB (android_*)")
        caps.append("- поиск в интернете (web_search) и чтение страниц (web_fetch)")
        return caps

    def _tool_defs(self) -> list[dict[str, Any]]:
        return [
            {"type": "function", "function": {"name": t.name, "description": t.description, "parameters": t.input_schema}}
            for t in self.tools.values()
        ]

    def _chat(self) -> dict[str, Any] | None:
        from ollama import ResponseError

        messages = [{"role": "system", "content": build_system_prompt(self._caps(), LOCAL_RULES)}] + self.messages
        try:
            stream = self.client.chat(
                model=settings.local_model, messages=messages, tools=self._tool_defs(), stream=True,
                think=self._think or None, options={"num_ctx": settings.local_ctx},
            )
            content, thinking, calls = [], [], []
            for chunk in stream:
                if self._stop.is_set():
                    stream.close()
                    return None
                msg = chunk.message
                if msg.thinking:
                    thinking.append(msg.thinking)
                if msg.content:
                    if thinking:
                        self._show_thinking(thinking)
                    self.ui.on_text(msg.content)
                    content.append(msg.content)
                if msg.tool_calls:
                    calls.extend(msg.tool_calls)
            if thinking:
                self._show_thinking(thinking)
        except ResponseError as exc:
            if self._think and "does not support thinking" in str(exc.error):
                self._think = False  # модель без режима размышлений — повторяем без него
                return self._chat()
            raise
        return {
            "role": "assistant",
            "content": "".join(content),
            "tool_calls": [{"function": {"name": c.function.name, "arguments": dict(c.function.arguments or {})}} for c in calls],
        }

    def _show_thinking(self, parts: list[str]) -> None:
        text = "".join(parts).strip()
        parts.clear()
        if text:
            self.ui.on_update(text if len(text) <= 400 else text[:400] + "…")

    def _loop(self) -> None:
        for _ in range(MAX_STEPS):
            reply = self._chat()
            if reply is None:
                self.ui.on_error("Остановлено.")
                return
            calls = reply["tool_calls"]
            if not calls:
                reply.pop("tool_calls")
                self.messages.append(reply)
                return  # модель ответила текстом — задача выполнена
            self.messages.append(reply)
            self.ui.on_text("\n")

            images: list[str] = []
            for call in calls:
                name, args = call["function"]["name"], call["function"]["arguments"]
                if self._stop.is_set():
                    self.messages.append({"role": "tool", "tool_name": name, "content": "Остановлено пользователем."})
                    continue
                tool = self.tools.get(name)
                if tool is None:
                    out, is_error = f"Неизвестный инструмент {name}. Доступны: {', '.join(self.tools)}", True
                else:
                    out, is_error = execute_tool(self.ui, tool, _coerce(tool, args))
                if isinstance(out, list):  # результат с картинками
                    texts = [b["text"] for b in out if b.get("type") == "text"]
                    pics = [b["source"]["data"] for b in out if b.get("type") == "image"]
                    if pics and settings.local_vision:
                        images.extend(pics)
                        texts.append("[изображение приложено в следующем сообщении]")
                    elif pics:
                        texts.append("[изображение получено, но эта модель не видит картинки]")
                    out = "\n".join(texts) or "OK"
                self.messages.append({"role": "tool", "tool_name": name, "content": f"ОШИБКА: {out}" if is_error else str(out)})
            if images:
                self.messages.append({"role": "user", "content": "Изображения из результатов инструментов:", "images": images})
            if self._stop.is_set():
                self.ui.on_error("Остановлено пользователем.")
                return
        self.ui.on_error(f"Достигнут предел в {MAX_STEPS} шагов. Напишите «продолжай», чтобы агент продолжил.")
