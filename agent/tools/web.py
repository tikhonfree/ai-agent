"""Бесплатный поиск в интернете (DuckDuckGo) и чтение страниц — для локальной модели.

У Claude есть свой встроенный поиск, а локальной модели нужны эти инструменты.
"""

from __future__ import annotations

import html
import re
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

import httpx

from .base import Tool, ToolError, schema, truncate

_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0 Safari/537.36"
)
_HEADERS = {"User-Agent": _UA, "Accept-Language": "ru,en;q=0.8"}

_TITLE = re.compile(r'<a[^>]+class="result__a"[^>]+href="(?P<href>[^"]+)"[^>]*>(?P<title>.*?)</a>', re.S)
_SNIPPET = re.compile(r'class="result__snippet"[^>]*>(?P<snippet>.*?)</a>', re.S)


def _clean(fragment: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", fragment or "")).strip()


def _real_url(href: str) -> str:
    """DuckDuckGo заворачивает ссылки в //duckduckgo.com/l/?uddg=<настоящий адрес>."""
    if href.startswith("//"):
        href = "https:" + href
    parsed = urlparse(href)
    if "duckduckgo.com" in parsed.netloc and parsed.path.startswith("/l/"):
        target = parse_qs(parsed.query).get("uddg", [""])[0]
        return unquote(target) or href
    return href


def parse_results(page: str, limit: int = 8) -> list[dict[str, str]]:
    results = []
    titles = list(_TITLE.finditer(page))
    for i, m in enumerate(titles):
        # описание ищем только до начала следующего результата
        end = titles[i + 1].start() if i + 1 < len(titles) else len(page)
        snip = _SNIPPET.search(page, m.end(), end)
        url = _real_url(html.unescape(m.group("href")))
        if "duckduckgo.com/y.js" in url:  # реклама
            continue
        results.append({"title": _clean(m.group("title")), "url": url, "snippet": _clean(snip.group("snippet") if snip else "")})
        if len(results) >= limit:
            break
    return results


def web_search(data: dict[str, Any]) -> str:
    query = data["query"]
    try:
        resp = httpx.post("https://html.duckduckgo.com/html/", data={"q": query, "kl": "ru-ru"},
                          headers=_HEADERS, timeout=20, follow_redirects=True)
        resp.raise_for_status()
    except httpx.HTTPError as exc:
        raise ToolError(f"Поиск недоступен ({exc}). Открой поисковик в браузере: browser_open "
                        f"https://duckduckgo.com/?q=... и прочитай browser_read.") from exc
    results = parse_results(resp.text, int(data.get("max_results") or 8))
    if not results:
        raise ToolError("Ничего не найдено (или поисковик попросил капчу). Попробуй другой запрос "
                        "или открой поиск в браузере через browser_open.")
    return "\n\n".join(f"{i}. {r['title']}\n{r['url']}\n{r['snippet']}" for i, r in enumerate(results, 1))


def html_to_text(page: str) -> str:
    page = re.sub(r"(?is)<(script|style|noscript|svg|head)[^>]*>.*?</\1>", " ", page)
    page = re.sub(r"(?i)<br\s*/?>|</(p|div|li|h[1-6]|tr|section|article)>", "\n", page)
    text = html.unescape(re.sub(r"<[^>]+>", " ", page))
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    return re.sub(r"\n\s*\n+", "\n\n", text).strip()


def web_fetch(data: dict[str, Any]) -> str:
    url = data["url"]
    if "://" not in url:
        url = "https://" + url
    try:
        resp = httpx.get(url, headers=_HEADERS, timeout=30, follow_redirects=True)
        resp.raise_for_status()
    except httpx.HTTPError as exc:
        raise ToolError(f"Не удалось загрузить {url}: {exc}. Попробуй browser_open.") from exc
    ctype = resp.headers.get("content-type", "")
    if "html" in ctype:
        text = html_to_text(resp.text)
    elif ctype.startswith("text/") or "json" in ctype or "xml" in ctype:
        text = resp.text
    else:
        raise ToolError(f"Это не текстовая страница ({ctype}). Скачай файл через run_command, если он нужен.")
    return truncate(f"{resp.url}\n\n{text}", int(data.get("max_chars") or 20_000))


def tools() -> list[Tool]:
    return [
        Tool("web_search", "Найти информацию в интернете. Возвращает заголовки, ссылки и краткие описания.",
             schema({"query": {"type": "string"}, "max_results": {"type": "integer"}}, ["query"]), web_search),
        Tool("web_fetch", "Загрузить страницу по ссылке и получить её текст (быстрее браузера, но без JavaScript).",
             schema({"url": {"type": "string"}, "max_chars": {"type": "integer"}}, ["url"]), web_fetch),
    ]
