"""Веб-интерфейс агента: открывайте с планшета или телефона.

Запуск:  python -m web.server
Затем откройте http://IP-компьютера:8765 на планшете и введите WEB_TOKEN.
"""

from __future__ import annotations

import asyncio
import base64
import datetime as dt
import io
import re
import itertools
import secrets
import sys
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, Response

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent.config import settings  # noqa: E402
from agent.core import make_agent  # noqa: E402
from agent.tools.memory import UPLOADS  # noqa: E402

MAX_UPLOAD = 25 * 1024 * 1024

app = FastAPI(title="AI-агент")
STATIC = Path(__file__).resolve().parent / "static"


def _check_token(token: str | None) -> bool:
    if not settings.web_token:
        return settings.web_host in {"127.0.0.1", "localhost"}
    return bool(token) and secrets.compare_digest(token, settings.web_token)


class Hub:
    """Связывает агента (работает в отдельном потоке) со всеми открытыми вкладками."""

    def __init__(self) -> None:
        self.sockets: set[WebSocket] = set()
        self.loop: asyncio.AbstractEventLoop | None = None
        self.busy = False
        self._ids = itertools.count(1)
        self._pending: dict[int, tuple[threading.Event, list[bool]]] = {}
        self.shared: dict[str, Path] = {}
        self.agent = make_agent(self)

    def share_file(self, path: Path) -> str:
        """Делает файл доступным для скачивания в веб-интерфейсе (только этот файл)."""
        fid = secrets.token_urlsafe(12)
        self.shared[fid] = path
        self.send({"type": "file", "id": fid, "name": path.name, "size": path.stat().st_size})
        return f"Файл {path.name} отправлен пользователю — у него появилась кнопка «Скачать»."

    # --- отправка событий из потока агента ---
    def send(self, event: dict[str, Any]) -> None:
        if not self.loop:
            return
        for ws in list(self.sockets):
            asyncio.run_coroutine_threadsafe(self._safe_send(ws, event), self.loop)

    async def _safe_send(self, ws: WebSocket, event: dict[str, Any]) -> None:
        try:
            await ws.send_json(event)
        except Exception:  # noqa: BLE001
            self.sockets.discard(ws)

    # --- интерфейс UI для агента ---
    def on_text(self, delta: str) -> None:
        self.send({"type": "text", "text": delta})

    def on_update(self, text: str) -> None:
        self.send({"type": "update", "text": text})

    def on_tool(self, text: str) -> None:
        self.send({"type": "tool", "text": text})

    def on_tool_result(self, text: str, is_error: bool) -> None:
        self.send({"type": "tool_result", "text": text[:3000], "error": is_error})

    def on_error(self, text: str) -> None:
        self.send({"type": "error", "text": text})

    def on_done(self) -> None:
        self.busy = False
        self.send({"type": "done"})

    def confirm(self, question: str) -> bool:
        cid = next(self._ids)
        event = threading.Event()
        answer = [False]
        self._pending[cid] = (event, answer)
        self.send({"type": "confirm", "id": cid, "text": question})
        event.wait(timeout=600)  # 10 минут на ответ, потом — «нет»
        self._pending.pop(cid, None)
        self.send({"type": "confirm_closed", "id": cid})
        return answer[0]

    def answer(self, cid: int, ok: bool) -> None:
        if cid in self._pending:
            event, answer = self._pending[cid]
            answer[0] = ok
            event.set()

    def start(self, text: str, attachments: list[Path]) -> bool:
        if self.busy:
            return False
        self.busy = True
        threading.Thread(target=self.agent.run, args=(text, attachments), daemon=True).start()
        return True


def _save_upload(item: dict[str, Any]) -> Path:
    raw = base64.b64decode(item.get("data", ""), validate=False)
    if len(raw) > MAX_UPLOAD:
        raise ValueError("Файл больше 25 МБ")
    name = re.sub(r"[^\w.\-]+", "_", Path(str(item.get("name") or "file")).name)[-80:] or "file"
    UPLOADS.mkdir(parents=True, exist_ok=True)
    path = UPLOADS / f"{dt.datetime.now():%Y%m%d-%H%M%S}-{name}"
    path.write_bytes(raw)
    return path


hub: Hub | None = None


@asynccontextmanager
async def lifespan(_: FastAPI):
    global hub
    hub = Hub()
    hub.loop = asyncio.get_running_loop()
    yield


app.router.lifespan_context = lifespan


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(STATIC / "index.html")


@app.get("/screen")
async def screen(token: str | None = Query(default=None)) -> Response:
    """Текущий экран компьютера — чтобы с планшета видеть, что делает агент."""
    if not _check_token(token):
        raise HTTPException(status_code=401)
    if not hub or not hub.agent.desktop:
        raise HTTPException(status_code=404, detail="Управление рабочим столом выключено")
    img = await asyncio.to_thread(hub.agent.desktop._grab)
    img.thumbnail((1600, 1600))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=70)
    return Response(buf.getvalue(), media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@app.get("/files/{fid}")
async def download(fid: str, token: str | None = Query(default=None)) -> FileResponse:
    if not _check_token(token):
        raise HTTPException(status_code=401)
    if not hub or fid not in hub.shared or not hub.shared[fid].is_file():
        raise HTTPException(status_code=404)
    path = hub.shared[fid]
    return FileResponse(path, filename=path.name)


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket, token: str | None = Query(default=None)) -> None:
    if not _check_token(token):
        await ws.close(code=4401)
        return
    await ws.accept()
    assert hub is not None
    hub.sockets.add(ws)
    await ws.send_json({
        "type": "hello", "model": settings.local_model if settings.backend == "ollama" else settings.model, "busy": hub.busy,
        "notes": hub.agent.notes, "desktop": hub.agent.desktop is not None,
    })
    try:
        while True:
            msg = await ws.receive_json()
            kind = msg.get("type")
            if kind == "message":
                text = str(msg.get("text", "")).strip()
                files = msg.get("files") or []
                if not text and not files:
                    continue
                if hub.busy:
                    await ws.send_json({"type": "error", "text": "Агент ещё работает. Дождитесь или нажмите «Стоп»."})
                    continue
                try:
                    saved = [_save_upload(f) for f in files[:10]]
                except Exception as exc:  # noqa: BLE001
                    await ws.send_json({"type": "error", "text": f"Не удалось сохранить файл: {exc}"})
                    continue
                text = text or "Посмотри прикреплённые файлы."
                echo = text + "".join(f"\n📎 {p.name}" for p in saved)
                for sock in list(hub.sockets):
                    await hub._safe_send(sock, {"type": "echo", "text": echo})
                hub.start(text, saved)
            elif kind == "confirm":
                hub.answer(int(msg.get("id", 0)), bool(msg.get("ok")))
            elif kind == "stop":
                hub.agent.stop()
                for cid in list(hub._pending):
                    hub.answer(cid, False)
            elif kind == "reset":
                if hub.busy:
                    await ws.send_json({"type": "error", "text": "Сначала остановите агента."})
                else:
                    hub.agent.reset()
                    hub.send({"type": "reset"})
    except WebSocketDisconnect:
        pass
    finally:
        hub.sockets.discard(ws)


def main() -> None:
    local = settings.web_host in {"127.0.0.1", "localhost"}
    if not local and len(settings.web_token) < 16:
        print("ОШИБКА: WEB_HOST открыт для сети, но WEB_TOKEN пустой или короче 16 символов.")
        print('Сгенерируйте:  python -c "import secrets;print(secrets.token_urlsafe(32))"  и впишите в .env')
        sys.exit(1)
    print(f"Веб-интерфейс: http://{settings.web_host}:{settings.web_port}")
    uvicorn.run(app, host=settings.web_host, port=settings.web_port, log_level="warning", ws_max_size=40 * 1024 * 1024)


if __name__ == "__main__":
    main()
