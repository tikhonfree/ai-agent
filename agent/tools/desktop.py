"""Управление рабочим столом этого компьютера (мышь, клавиатура, скриншоты).

Реализует исполнителя для встроенного набора инструментов Claude `computer_toolset_20260801`.
Claude видит уменьшенные скриншоты; координаты пересчитываются в реальные.

Аварийная остановка: резко уведите мышь в любой угол экрана — pyautogui прервёт действие.
"""

from __future__ import annotations

import time
from typing import Any

from PIL import Image

from .base import fit_image, image_block

TOOLSET_ENTRY = {"type": "computer_toolset_20260801"}

_KEY_MAP = {
    "return": "enter", "enter": "enter", "kp_enter": "enter",
    "backspace": "backspace", "escape": "esc", "esc": "esc", "tab": "tab", "space": "space",
    "delete": "delete", "insert": "insert", "home": "home", "end": "end",
    "page_up": "pageup", "prior": "pageup", "pageup": "pageup",
    "page_down": "pagedown", "next": "pagedown", "pagedown": "pagedown",
    "up": "up", "down": "down", "left": "left", "right": "right",
    "ctrl": "ctrl", "control": "ctrl", "control_l": "ctrl", "control_r": "ctrl",
    "alt": "alt", "alt_l": "alt", "alt_r": "alt", "option": "option",
    "shift": "shift", "shift_l": "shift", "shift_r": "shift",
    "super": "win", "super_l": "win", "win": "win", "meta": "win", "windows": "win",
    "cmd": "command", "command": "command",
    "caps_lock": "capslock", "print": "printscreen",
    "volumeup": "volumeup", "volumedown": "volumedown", "volumemute": "volumemute",
    "xf86audioraisevolume": "volumeup", "xf86audiolowervolume": "volumedown", "xf86audiomute": "volumemute",
    "minus": "-", "plus": "+", "equal": "=", "comma": ",", "period": ".", "slash": "/",
}


def _keys(combo: str) -> list[str]:
    out = []
    for part in combo.replace(" ", "").split("+"):
        if not part:
            continue
        low = part.lower()
        out.append(_KEY_MAP.get(low, low))
    return out


class Desktop:
    def __init__(self) -> None:
        import importlib.util
        import sys
        import types

        import mss

        if importlib.util.find_spec("tkinter") is None:
            # pyautogui тянет mouseinfo, которому нужен tkinter (на Linux его часто нет), хотя агенту он не нужен.
            sys.modules.setdefault("mouseinfo", types.ModuleType("mouseinfo"))
        import pyautogui

        pyautogui.FAILSAFE = True
        pyautogui.PAUSE = 0.05
        self.pg = pyautogui
        self.mss = mss
        self.screen_w, self.screen_h = pyautogui.size()  # логические координаты мыши
        self.shown_w, self.shown_h = self.screen_w, self.screen_h
        self._last_full: Image.Image | None = None

    # ---- координаты ----
    def _to_screen(self, xy: list[int] | tuple[int, int]) -> tuple[int, int]:
        x, y = xy
        sx = self.screen_w / self.shown_w
        sy = self.screen_h / self.shown_h
        return round(x * sx), round(y * sy)

    def _grab(self) -> Image.Image:
        with self.mss.mss() as sct:
            mon = sct.monitors[1]  # основной монитор
            raw = sct.grab(mon)
            return Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")

    def screenshot(self) -> list[dict[str, Any]]:
        full = self._grab()
        self._last_full = full
        shown, _ = fit_image(full, 1568)
        self.shown_w, self.shown_h = shown.size
        return [image_block(shown)]

    def zoom(self, region: list[int]) -> list[dict[str, Any]]:
        full = self._last_full or self._grab()
        fx = full.width / self.shown_w
        fy = full.height / self.shown_h
        x0, y0, x1, y1 = region
        box = (round(x0 * fx), round(y0 * fy), round(x1 * fx), round(y1 * fy))
        crop = full.crop(box)
        shown, _ = fit_image(crop, 1568)
        return [image_block(shown)]

    def _with_mods(self, mods: str | None, action) -> None:
        keys = _keys(mods) if mods else []
        for k in keys:
            self.pg.keyDown(k)
        try:
            action()
        finally:
            for k in reversed(keys):
                self.pg.keyUp(k)

    def _click(self, data: dict[str, Any], **kw) -> str:
        def do():
            if data.get("coordinate"):
                x, y = self._to_screen(data["coordinate"])
                self.pg.click(x, y, **kw)
            else:
                self.pg.click(**kw)
        self._with_mods(data.get("text"), do)
        time.sleep(0.3)
        return "OK"

    # ---- исполнитель ----
    def execute(self, name: str, data: dict[str, Any]) -> str | list[dict[str, Any]]:
        pg = self.pg
        if name == "screenshot":
            return self.screenshot()
        if name == "zoom":
            return self.zoom(data["region"])
        if name == "left_click":
            return self._click(data, button="left")
        if name == "right_click":
            return self._click(data, button="right")
        if name == "middle_click":
            return self._click(data, button="middle")
        if name == "double_click":
            return self._click(data, button="left", clicks=2, interval=0.08)
        if name == "triple_click":
            return self._click(data, button="left", clicks=3, interval=0.08)
        if name == "left_click_drag":
            sx, sy = self._to_screen(data["start_coordinate"])
            ex, ey = self._to_screen(data["coordinate"])
            def drag():
                pg.moveTo(sx, sy)
                pg.mouseDown()
                pg.moveTo(ex, ey, duration=0.4)
                pg.mouseUp()
            self._with_mods(data.get("text"), drag)
            return "OK"
        if name == "mouse_move":
            pg.moveTo(*self._to_screen(data["coordinate"]), duration=0.15)
            return "OK"
        if name == "left_mouse_down":
            pg.mouseDown()
            return "OK"
        if name == "left_mouse_up":
            pg.mouseUp()
            return "OK"
        if name == "cursor_position":
            x, y = pg.position()
            return f"X={round(x * self.shown_w / self.screen_w)}, Y={round(y * self.shown_h / self.screen_h)}"
        if name == "scroll":
            amount = int(data.get("scroll_amount", 3))
            direction = data.get("scroll_direction", "down")
            def do_scroll():
                if data.get("coordinate"):
                    pg.moveTo(*self._to_screen(data["coordinate"]))
                if direction in ("up", "down"):
                    pg.scroll((amount if direction == "up" else -amount) * 100)
                else:
                    pg.hscroll((amount if direction == "right" else -amount) * 100)
            self._with_mods(data.get("text"), do_scroll)
            return "OK"
        if name == "type":
            text = data["text"]
            if text.isascii():
                pg.write(text, interval=0.01)
            else:
                # pyautogui не умеет печатать кириллицу — вставляем через буфер обмена
                _paste(text, pg)
            return "OK"
        if name == "key":
            for _ in range(int(data.get("repeat", 1))):
                pg.hotkey(*_keys(data["text"]))
            return "OK"
        if name == "hold_key":
            keys = _keys(data["text"])
            for k in keys:
                pg.keyDown(k)
            time.sleep(min(float(data.get("duration", 1)), 300))
            for k in reversed(keys):
                pg.keyUp(k)
            return "OK"
        if name == "wait":
            time.sleep(min(float(data.get("duration", 1)), 300))
            return "OK"
        raise ValueError(f"Неизвестное действие: {name}")


def _paste(text: str, pg) -> None:
    import platform
    import subprocess

    system = platform.system()
    if system == "Windows":
        subprocess.run(["powershell", "-NoProfile", "-Command", "Set-Clipboard -Value $input"], input=text, text=True, encoding="utf-8")
        pg.hotkey("ctrl", "v")
    elif system == "Darwin":
        subprocess.run(["pbcopy"], input=text, text=True, encoding="utf-8")
        pg.hotkey("command", "v")
    else:
        for cmd in (["xclip", "-selection", "clipboard"], ["xsel", "--clipboard", "--input"], ["wl-copy"]):
            try:
                subprocess.run(cmd, input=text, text=True, encoding="utf-8", check=True)
                break
            except (FileNotFoundError, subprocess.CalledProcessError):
                continue
        else:
            raise RuntimeError("Для ввода не-латинского текста установите xclip: sudo apt install xclip")
        pg.hotkey("ctrl", "v")
    time.sleep(0.2)
