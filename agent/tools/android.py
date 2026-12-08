"""Управление Android-планшетом/телефоном через ADB (по USB или Wi-Fi).

Подготовка: включите «Режим разработчика» → «Отладка по USB» (или «Беспроводная отладка»),
установите Android platform-tools (adb) и выполните `adb connect IP:ПОРТ` или подключите кабель.
"""

from __future__ import annotations

import io
import shlex
import subprocess
from typing import Any

from PIL import Image

from .base import Tool, ToolError, fit_image, image_block, schema, truncate

_scale = {"x": 1.0, "y": 1.0}


def _adb(args: list[str], device: str | None = None, timeout: int = 60, binary: bool = False):
    cmd = ["adb"] + (["-s", device] if device else []) + args
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=timeout)
    except FileNotFoundError as exc:
        raise ToolError("adb не найден. Установите Android platform-tools и добавьте adb в PATH.") from exc
    except subprocess.TimeoutExpired as exc:
        raise ToolError(f"adb не ответил за {timeout} с") from exc
    if proc.returncode != 0:
        raise ToolError(proc.stderr.decode("utf-8", "replace") or f"adb завершился с кодом {proc.returncode}")
    return proc.stdout if binary else proc.stdout.decode("utf-8", "replace")


def _xy(x: int, y: int) -> tuple[int, int]:
    return round(x * _scale["x"]), round(y * _scale["y"])


def android_devices(_: dict[str, Any]) -> str:
    return _adb(["devices", "-l"])


def android_screenshot(data: dict[str, Any]) -> list[dict[str, Any]]:
    png = _adb(["exec-out", "screencap", "-p"], data.get("device"), binary=True)
    full = Image.open(io.BytesIO(png))
    shown, _ = fit_image(full, 1568)
    _scale["x"] = full.width / shown.width
    _scale["y"] = full.height / shown.height
    return [image_block(shown), {"type": "text", "text": f"Размер скриншота {shown.width}x{shown.height}. Координаты для android_tap — в этих пикселях."}]


def android_tap(data: dict[str, Any]) -> str:
    x, y = _xy(data["x"], data["y"])
    _adb(["shell", "input", "tap", str(x), str(y)], data.get("device"))
    return "OK"


def android_swipe(data: dict[str, Any]) -> str:
    x1, y1 = _xy(data["x1"], data["y1"])
    x2, y2 = _xy(data["x2"], data["y2"])
    ms = int(data.get("duration_ms") or 300)
    _adb(["shell", "input", "swipe", str(x1), str(y1), str(x2), str(y2), str(ms)], data.get("device"))
    return "OK"


def android_type(data: dict[str, Any]) -> str:
    text = data["text"]
    if not text.isascii():
        raise ToolError(
            "adb input text не поддерживает кириллицу. Установите на планшет клавиатуру ADBKeyboard "
            "и используй android_shell: am broadcast -a ADB_INPUT_TEXT --es msg 'текст'"
        )
    escaped = text.replace(" ", "%s")
    _adb(["shell", "input", "text", shlex.quote(escaped)], data.get("device"))
    return "OK"


def android_key(data: dict[str, Any]) -> str:
    _adb(["shell", "input", "keyevent", str(data["key"])], data.get("device"))
    return "OK"


def android_open_url(data: dict[str, Any]) -> str:
    _adb(["shell", "am", "start", "-a", "android.intent.action.VIEW", "-d", shlex.quote(data["url"])], data.get("device"))
    return "Открыто"


def android_shell(data: dict[str, Any]) -> str:
    return truncate(_adb(["shell", data["command"]], data.get("device"), timeout=int(data.get("timeout") or 60)))


def tools() -> list[Tool]:
    dev = {"device": {"type": "string", "description": "Серийный номер устройства, если подключено несколько"}}
    return [
        Tool("android_devices", "Список подключённых Android-устройств (планшет/телефон).", schema({}), android_devices),
        Tool("android_screenshot", "Скриншот экрана планшета. Делай его перед нажатиями, чтобы знать координаты.",
             schema(dev), android_screenshot),
        Tool("android_tap", "Нажать на экран планшета в точке (x, y) — координаты из последнего android_screenshot.",
             schema({"x": {"type": "integer"}, "y": {"type": "integer"}, **dev}, ["x", "y"]), android_tap, kind="action"),
        Tool("android_swipe", "Провести пальцем по экрану планшета.",
             schema({"x1": {"type": "integer"}, "y1": {"type": "integer"}, "x2": {"type": "integer"},
                     "y2": {"type": "integer"}, "duration_ms": {"type": "integer"}, **dev}, ["x1", "y1", "x2", "y2"]),
             android_swipe, kind="action"),
        Tool("android_type", "Ввести латинский текст в активное поле на планшете.",
             schema({"text": {"type": "string"}, **dev}, ["text"]), android_type, kind="action"),
        Tool("android_key", "Нажать системную клавишу: KEYCODE_HOME, KEYCODE_BACK, KEYCODE_ENTER, KEYCODE_APP_SWITCH, KEYCODE_POWER и т.д.",
             schema({"key": {"type": "string"}, **dev}, ["key"]), android_key, kind="action"),
        Tool("android_open_url", "Открыть ссылку на планшете (в браузере или приложении по умолчанию).",
             schema({"url": {"type": "string"}, **dev}, ["url"]), android_open_url, kind="action"),
        Tool("android_shell", "Выполнить shell-команду на планшете (am start, pm list packages, settings и т.д.).",
             schema({"command": {"type": "string"}, "timeout": {"type": "integer"}, **dev}, ["command"]),
             android_shell, kind="command", summary=lambda d: f"[планшет] $ {d.get('command')}"),
    ]
