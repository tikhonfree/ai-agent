"""Общая основа для инструментов агента."""

from __future__ import annotations

import base64
import io
from dataclasses import dataclass
from typing import Any, Callable

from PIL import Image

# Результат инструмента: строка или список блоков контента (text / image) для tool_result.
ToolOutput = str | list[dict[str, Any]]


class ToolError(Exception):
    """Ошибка, которую нужно вернуть модели как tool_result с is_error=True."""


@dataclass
class Tool:
    name: str
    description: str
    input_schema: dict[str, Any]
    handler: Callable[[dict[str, Any]], ToolOutput]
    # read   — только читает (не спрашиваем)
    # action — действие мышью/клавиатурой/в браузере
    # write  — меняет файлы
    # command — выполняет команду (терминал, SSH, adb shell)
    kind: str = "read"
    # Текст, который проверяется на опасность и показывается пользователю при подтверждении
    summary: Callable[[dict[str, Any]], str] | None = None

    def definition(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": self.input_schema,
        }

    def describe(self, data: dict[str, Any]) -> str:
        if self.summary:
            return self.summary(data)
        return f"{self.name}({data})"


def schema(properties: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": required or [],
        "additionalProperties": False,
    }


def truncate(text: str, limit: int = 30_000) -> str:
    if len(text) <= limit:
        return text
    half = limit // 2
    return f"{text[:half]}\n\n... [обрезано {len(text) - limit} символов] ...\n\n{text[-half:]}"


def image_block(img: Image.Image, fmt: str = "PNG") -> dict[str, Any]:
    buf = io.BytesIO()
    if fmt == "JPEG":
        img = img.convert("RGB")
        img.save(buf, format="JPEG", quality=80)
        media = "image/jpeg"
    else:
        img.save(buf, format="PNG", optimize=True)
        media = "image/png"
    return {
        "type": "image",
        "source": {"type": "base64", "media_type": media, "data": base64.b64encode(buf.getvalue()).decode()},
    }


def fit_image(img: Image.Image, max_long_edge: int = 1568) -> tuple[Image.Image, float]:
    """Уменьшает картинку под лимиты модели. Возвращает (картинка, масштаб real/shown)."""
    w, h = img.size
    long_edge = max(w, h)
    if long_edge <= max_long_edge:
        return img, 1.0
    ratio = max_long_edge / long_edge
    resized = img.resize((round(w * ratio), round(h * ratio)), Image.LANCZOS)
    return resized, long_edge / max_long_edge
