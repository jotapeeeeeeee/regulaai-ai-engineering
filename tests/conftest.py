"""Shared fixtures and zero-dependency pure-Python ASGI test client (no httpx needed)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import pytest

from regulaai.api.app import create_app
from regulaai.config import Settings


class AsgiResponse:
    def __init__(self, status_code: int, headers: dict[str, str], body: bytes) -> None:
        self.status_code = status_code
        self.headers = headers
        self.content = body

    @property
    def text(self) -> str:
        return self.content.decode("utf-8", errors="replace")

    def json(self) -> Any:
        return json.loads(self.text)


class AsgiClient:
    """Minimal synchronous ASGI 3.0 test client exercising FastAPI apps without httpx."""

    def __init__(self, app: Any) -> None:
        self.app = app

    def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> AsgiResponse:
        query_string = urlencode(params or {}).encode("latin-1")
        body_bytes = json.dumps(json_body).encode("utf-8") if json_body is not None else b""
        headers = [(b"host", b"testserver")]
        if json_body is not None:
            headers.append((b"content-type", b"application/json"))
            headers.append((b"content-length", str(len(body_bytes)).encode("latin-1")))

        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": method.upper(),
            "scheme": "http",
            "path": path,
            "raw_path": path.encode("latin-1"),
            "query_string": query_string,
            "headers": headers,
            "client": ("127.0.0.1", 50000),
            "server": ("testserver", 80),
        }

        status_code = 500
        resp_headers: dict[str, str] = {}
        chunks: list[bytes] = []

        async def _run() -> None:
            nonlocal status_code
            done_event = asyncio.Event()
            sent = False

            async def receive() -> dict[str, Any]:
                nonlocal sent
                if not sent:
                    sent = True
                    return {"type": "http.request", "body": body_bytes, "more_body": False}
                await done_event.wait()
                return {"type": "http.disconnect"}

            async def send(message: dict[str, Any]) -> None:
                nonlocal status_code
                if message["type"] == "http.response.start":
                    status_code = int(message["status"])
                    for k, v in message.get("headers", []):
                        resp_headers[k.decode("latin-1").lower()] = v.decode("latin-1")
                elif message["type"] == "http.response.body":
                    chunks.append(message.get("body", b""))
                    if not message.get("more_body", False):
                        done_event.set()

            await self.app(scope, receive, send)

        asyncio.run(_run())
        return AsgiResponse(status_code, resp_headers, b"".join(chunks))

    def get(self, path: str, params: dict[str, Any] | None = None) -> AsgiResponse:
        return self.request("GET", path, params=params)

    def post(self, path: str, json_body: dict[str, Any] | None = None) -> AsgiResponse:
        return self.request("POST", path, json_body=json_body)


@pytest.fixture
def isolated_settings(tmp_path: Path) -> Settings:
    corpus_dir = Path(__file__).resolve().parent.parent / "data" / "corpus"
    return Settings(
        default_provider="offline",
        db_path=tmp_path / "test_regulaai.sqlite3",
        corpus_dir=corpus_dir,
        eval_report_path=tmp_path / "latest_ablation.json",
        anthropic_api_key="",
        gemini_api_key="",
        ollama_base_url="http://127.0.0.1:19999",
    )


@pytest.fixture
def api_client(isolated_settings: Settings) -> AsgiClient:
    app = create_app(isolated_settings)
    return AsgiClient(app)
