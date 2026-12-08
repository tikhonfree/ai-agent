"""Браузер (Chromium через Playwright): открывать сайты, читать, нажимать, заполнять формы.

Профиль браузера хранится в папке browser-profile/, поэтому входы на сайты сохраняются
между запусками. Все вызовы Playwright выполняются в одном отдельном потоке.
"""

from __future__ import annotations

import concurrent.futures
from typing import Any, Callable

from PIL import Image
import io

from ..config import ROOT, settings
from .base import Tool, ToolError, fit_image, image_block, schema, truncate

_MARK_JS = r"""
() => {
  document.querySelectorAll('[data-agent-id]').forEach(e => e.removeAttribute('data-agent-id'));
  const sel = 'a[href], button, input, textarea, select, summary, [role=button], [role=link], [role=tab], [role=menuitem], [role=checkbox], [onclick], [contenteditable=true]';
  const out = [];
  let i = 0;
  for (const el of document.querySelectorAll(sel)) {
    const r = el.getBoundingClientRect();
    const st = getComputedStyle(el);
    if (r.width < 2 || r.height < 2 || st.visibility === 'hidden' || st.display === 'none') continue;
    if (r.bottom < 0 || r.top > window.innerHeight * 3) continue;
    i += 1;
    el.setAttribute('data-agent-id', String(i));
    const tag = el.tagName.toLowerCase();
    const type = el.getAttribute('type') ? `[${el.getAttribute('type')}]` : '';
    let label = (el.innerText || el.value || el.getAttribute('aria-label') || el.getAttribute('placeholder') || el.getAttribute('title') || el.getAttribute('name') || '').trim().replace(/\s+/g, ' ');
    if (label.length > 80) label = label.slice(0, 80) + '…';
    const href = tag === 'a' ? ` -> ${el.getAttribute('href')}`.slice(0, 120) : '';
    out.push(`[${i}] ${tag}${type} "${label}"${href}`);
    if (i >= 300) break;
  }
  return out.join('\n');
}
"""


class _Browser:
    def __init__(self) -> None:
        self._executor = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="browser")
        self._pw = None
        self._ctx = None
        self._page = None

    def run(self, fn: Callable[[], Any]) -> Any:
        return self._executor.submit(fn).result()

    # --- выполняется в потоке браузера ---
    def page(self):
        if self._ctx is None:
            from playwright.sync_api import sync_playwright

            self._pw = sync_playwright().start()
            extra: dict[str, Any] = {}
            if settings.browser_channel:
                extra["channel"] = settings.browser_channel
            if settings.browser_executable:
                extra["executable_path"] = settings.browser_executable
            self._ctx = self._pw.chromium.launch_persistent_context(
                user_data_dir=str(ROOT / "browser-profile"),
                headless=settings.browser_headless,
                **extra,
                viewport={"width": 1280, "height": 800},
                locale="ru-RU",
            )
            self._ctx.on("page", self._on_new_page)
            self._page = self._ctx.pages[0] if self._ctx.pages else self._ctx.new_page()
        if self._page is None or self._page.is_closed():
            pages = [p for p in self._ctx.pages if not p.is_closed()]
            self._page = pages[-1] if pages else self._ctx.new_page()
        return self._page

    def _on_new_page(self, page) -> None:
        self._page = page  # новая вкладка (target=_blank) становится активной

    def state(self) -> str:
        p = self.page()
        tabs = [pg for pg in self._ctx.pages if not pg.is_closed()]
        return f"URL: {p.url}\nЗаголовок: {p.title()}\nВкладок: {len(tabs)}"

    def locate(self, target: str):
        p = self.page()
        t = str(target).strip()
        if t.isdigit():
            loc = p.locator(f'[data-agent-id="{t}"]')
            if loc.count() == 0:
                raise ToolError(f"Элемент [{t}] не найден — вызови browser_read заново, страница могла измениться.")
            return loc.first
        candidates = [
            lambda: p.get_by_role("button", name=t),
            lambda: p.get_by_role("link", name=t),
            lambda: p.get_by_label(t),
            lambda: p.get_by_placeholder(t),
            lambda: p.get_by_text(t, exact=False),
            lambda: p.locator(t),  # CSS-селектор
        ]
        for make in candidates:
            try:
                loc = make()
                if loc.count() > 0:
                    return loc.first
            except Exception:  # noqa: BLE001 — например, текст не является валидным селектором
                continue
        raise ToolError(f"Не нашёл элемент '{t}'. Используй номер из browser_read.")


_b = _Browser()


def _settle(page) -> None:
    try:
        page.wait_for_load_state("domcontentloaded", timeout=10_000)
        page.wait_for_load_state("networkidle", timeout=3_000)
    except Exception:  # noqa: BLE001 — некоторые сайты никогда не «затихают»
        pass


def browser_open(data: dict[str, Any]) -> str:
    def go():
        url = data["url"]
        if "://" not in url:
            url = "https://" + url
        p = _b.page()
        if data.get("new_tab"):
            p = _b._ctx.new_page()
            _b._page = p
        p.goto(url, timeout=45_000, wait_until="domcontentloaded")
        _settle(p)
        return _b.state() + "\n\nВызови browser_read, чтобы увидеть текст и элементы страницы."

    return _b.run(go)


def browser_read(data: dict[str, Any]) -> str:
    def read():
        p = _b.page()
        _settle(p)
        elements = p.evaluate(_MARK_JS)
        text = p.inner_text("body") if p.locator("body").count() else ""
        limit = int(data.get("max_chars") or 12_000)
        return (
            f"{_b.state()}\n\n=== Текст страницы ===\n{truncate(text, limit)}\n\n"
            f"=== Интерактивные элементы (номер для browser_click / browser_type) ===\n{elements}"
        )

    return _b.run(read)


def browser_click(data: dict[str, Any]) -> str:
    def click():
        loc = _b.locate(data["target"])
        loc.scroll_into_view_if_needed(timeout=5_000)
        loc.click(timeout=10_000)
        _settle(_b.page())
        return "Нажато.\n" + _b.state()

    return _b.run(click)


def browser_type(data: dict[str, Any]) -> str:
    def type_():
        loc = _b.locate(data["target"])
        loc.fill(data["text"], timeout=10_000)
        if data.get("press_enter"):
            loc.press("Enter")
            _settle(_b.page())
        return "Введено.\n" + _b.state()

    return _b.run(type_)


def browser_upload(data: dict[str, Any]) -> str:
    import os

    paths = [os.path.expanduser(x) for x in data["paths"]]
    for f in paths:
        if not os.path.isfile(f):
            raise ToolError(f"Файл не найден: {f}")

    def upload():
        p = _b.page()
        loc = _b.locate(data["target"])
        is_file_input = loc.evaluate("e => e.tagName === 'INPUT' && e.type === 'file'")
        if is_file_input:
            loc.set_input_files(paths, timeout=15_000)
        else:
            # Кнопка «Добавить фото», которая открывает окно выбора файла
            with p.expect_file_chooser(timeout=15_000) as fc:
                loc.click(timeout=10_000)
            fc.value.set_files(paths)
        p.wait_for_timeout(1500)
        return f"Загружено файлов: {len(paths)}.\n" + _b.state()

    return _b.run(upload)


def browser_press(data: dict[str, Any]) -> str:
    def press():
        p = _b.page()
        p.keyboard.press(data["key"])
        _settle(p)
        return "OK\n" + _b.state()

    return _b.run(press)


def browser_scroll(data: dict[str, Any]) -> str:
    def scroll():
        p = _b.page()
        dy = 700 if data.get("direction", "down") == "down" else -700
        p.mouse.wheel(0, dy * int(data.get("times") or 1))
        p.wait_for_timeout(400)
        return "Прокручено."

    return _b.run(scroll)


def browser_back(_: dict[str, Any]) -> str:
    def back():
        p = _b.page()
        p.go_back(timeout=20_000)
        _settle(p)
        return _b.state()

    return _b.run(back)


def browser_tabs(data: dict[str, Any]) -> str:
    def tabs():
        pages = [pg for pg in _b._ctx.pages if not pg.is_closed()] if _b._ctx else []
        if "switch_to" in data and data["switch_to"] is not None:
            idx = int(data["switch_to"])
            if not 0 <= idx < len(pages):
                raise ToolError("Нет такой вкладки.")
            _b._page = pages[idx]
            pages[idx].bring_to_front()
        if "close" in data and data["close"] is not None:
            idx = int(data["close"])
            if 0 <= idx < len(pages):
                pages[idx].close()
            pages = [pg for pg in _b._ctx.pages if not pg.is_closed()]
        current = _b.page()
        return "\n".join(
            f"{'*' if pg == current else ' '} [{i}] {pg.title()[:60]} — {pg.url}" for i, pg in enumerate(pages)
        ) or "Вкладок нет."

    return _b.run(tabs)


def browser_screenshot(_: dict[str, Any]) -> list[dict[str, Any]]:
    def shot():
        png = _b.page().screenshot(full_page=False)
        img, _ = fit_image(Image.open(io.BytesIO(png)))
        return [image_block(img), {"type": "text", "text": _b.state()}]

    return _b.run(shot)


def tools() -> list[Tool]:
    target = {"type": "string", "description": "Номер элемента из browser_read (например \"12\"), видимый текст или CSS-селектор"}
    return [
        Tool("browser_open", "Открыть сайт в браузере агента (входы на сайты сохраняются).",
             schema({"url": {"type": "string"}, "new_tab": {"type": "boolean"}}, ["url"]), browser_open, kind="action"),
        Tool("browser_read", "Прочитать текст текущей страницы и получить пронумерованный список кнопок, ссылок и полей.",
             schema({"max_chars": {"type": "integer"}}), browser_read),
        Tool("browser_click", "Нажать на элемент страницы.",
             schema({"target": target}, ["target"]), browser_click, kind="action"),
        Tool("browser_type", "Ввести текст в поле на странице (поле очищается перед вводом).",
             schema({"target": target, "text": {"type": "string"}, "press_enter": {"type": "boolean"}}, ["target", "text"]),
             browser_type, kind="action"),
        Tool("browser_upload", "Прикрепить файл(ы)/фото с компьютера к форме на сайте: target — поле input[type=file] "
             "или кнопка «Загрузить фото», paths — полные пути к файлам.",
             schema({"target": target, "paths": {"type": "array", "items": {"type": "string"}}}, ["target", "paths"]),
             browser_upload, kind="action"),
        Tool("browser_press", "Нажать клавишу в браузере, например Enter, Escape, Tab, Control+A.",
             schema({"key": {"type": "string"}}, ["key"]), browser_press, kind="action"),
        Tool("browser_scroll", "Прокрутить страницу.",
             schema({"direction": {"type": "string", "enum": ["up", "down"]}, "times": {"type": "integer"}}),
             browser_scroll, kind="action"),
        Tool("browser_back", "Назад к предыдущей странице.", schema({}), browser_back, kind="action"),
        Tool("browser_tabs", "Список вкладок; switch_to — переключиться на вкладку по номеру, close — закрыть.",
             schema({"switch_to": {"type": "integer"}, "close": {"type": "integer"}}), browser_tabs, kind="action"),
        Tool("browser_screenshot", "Снимок видимой части страницы (если по тексту непонятно, как она выглядит).",
             schema({}), browser_screenshot),
    ]
