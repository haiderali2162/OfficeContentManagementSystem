"""Local web grid editor session (Option 2, self-contained, no commercial deps).

Serves ui/web_grid_editor/index.html + grid JSON on localhost.
The browser editor POSTs edited JSON to /save; the desktop app imports it.
Data contract: services.export_grid_service grid JSON.
"""
from __future__ import annotations

import json
import threading
import webbrowser
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

EDITOR_HTML = Path(__file__).resolve().parents[1] / "ui" / "web_grid_editor" / "index.html"

# Names commonly used for Urdu/Arabic typography. These are only search hints;
# actual Urdu capability comes from the existing Naqsha font probe.
FONT_NAME_HINTS = (
    "urdu", "jameel", "nastaleeq", "nastaliq", "noto", "arabic",
    "kufi", "naskh", "quran", "qur'an", "segoe ui",
)


def font_hints() -> dict[str, Any]:
    """Return installed font names plus verified Urdu fonts for the editor.

    Absolute paths are intentionally omitted. The browser stores readable font
    family names so CSS and Excel can use them; ``key`` keeps the file name for
    the existing Naqsha probe. ``urdu_verified`` marks fonts that passed that
    probe, so the editor can warn about PDF fallback honestly.
    """
    from services import naqsha_font_service

    items: list[dict[str, Any]] = []
    candidates: list[str] = []
    families: dict[str, str] = {}
    for entry in naqsha_font_service.list_system_fonts():
        key = str(entry.get("key") or "")
        label = str(entry.get("label") or key)
        if not key:
            continue
        family = naqsha_font_service.font_family_name(key)
        families[key] = family
        haystack = f"{key} {label} {family}".casefold()
        hinted = any(word in haystack for word in FONT_NAME_HINTS)
        items.append({
            "key": key,
            "label": label,
            "family": family,
            "urdu_hint": hinted,
            "urdu_verified": False,
        })
        if hinted:
            candidates.append(key)
    verified: list[str] = []
    for key in candidates[:50]:
        try:
            status = naqsha_font_service.font_status(key)
        except Exception:
            continue
        if status.get("available") and status.get("urdu"):
            verified.append(key)
    verified_set = set(verified)
    for item in items:
        item["urdu_verified"] = item["key"] in verified_set
    return {
        "items": items,
        "urdu_fonts": verified,
        "families": families,
        "count": len(items),
    }


@dataclass
class WebGridSession:
    grid: dict[str, Any]
    title: str = "Naqsha Grid Editor"
    saved_grid: dict[str, Any] | None = None
    port: int = 0
    _server: ThreadingHTTPServer | None = field(default=None, repr=False)
    _thread: threading.Thread | None = field(default=None, repr=False)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/" if self.port else ""


def start_session(grid: dict[str, Any], *, title: str = "Naqsha Grid Editor") -> WebGridSession:
    session = WebGridSession(grid=json.loads(json.dumps(grid)), title=title)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):  # quiet
            return

        def _send(self, code: int, body: bytes, content_type: str = "text/plain; charset=utf-8"):
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path in ("/", "/index.html"):
                html = EDITOR_HTML.read_text(encoding="utf-8")
                html = html.replace("Naqsha Grid Editor (before export)", title.replace("<", "").replace(">", ""))
                embedded = json.dumps(session.grid, ensure_ascii=False).replace("</", "<\\/")
                html = html.replace("const EMBEDDED_GRID = null;", f"const EMBEDDED_GRID = {embedded};")
                self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")
                return
            if self.path == "/fonts.json":
                try:
                    payload = font_hints()
                except Exception as exc:
                    payload = {
                        "items": [], "urdu_fonts": [], "families": {},
                        "count": 0,
                        "error": "NAQ-971 · Could not read system fonts: "
                        + (str(exc) or exc.__class__.__name__),
                    }
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self._send(200, body, "application/json; charset=utf-8")
                return
            if self.path == "/grid.json":
                body = json.dumps(session.grid, ensure_ascii=False).encode("utf-8")
                self._send(200, body, "application/json; charset=utf-8")
                return
            self._send(404, b"Not found")

        def do_POST(self):
            if self.path != "/save":
                self._send(404, b"Not found")
                return
            try:
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length)
                data = json.loads(raw.decode("utf-8"))
                if not isinstance(data, dict) or not isinstance(data.get("rows"), list):
                    raise ValueError("Invalid grid payload (missing rows).")
                session.saved_grid = data
                self._send(200, b'{"ok":true}', "application/json; charset=utf-8")
            except Exception as exc:
                body = json.dumps({"ok": False, "error": str(exc)}).encode("utf-8")
                self._send(400, body, "application/json; charset=utf-8")

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    session._server = server
    session.port = int(server.server_address[1])
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    session._thread = thread
    thread.start()
    return session


def open_session(session: WebGridSession) -> None:
    if session.url:
        webbrowser.open(session.url)


def stop_session(session: WebGridSession) -> None:
    server = session._server
    session._server = None
    if server is not None:
        try:
            server.shutdown()
            server.server_close()
        except Exception:
            pass
