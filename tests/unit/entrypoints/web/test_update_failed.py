"""The emergency mode after a failed update: 503 with the reason in every language (DAT-04)."""

import json
import socket
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import cast
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer
from wsgiref.simple_server import make_server as real_make_server
from wsgiref.types import StartResponse, WSGIApplication

import pytest

from app.entrypoints.web import update_failed
from app.entrypoints.web.update_failed import application, update_messages
from app.kernel.errors import UpdateFailedError
from conftest import ROOT

ERROR = UpdateFailedError(
    "update_failed", version="2.0.0", previous="1.0.0", backup="a<b>.tar.gz", detail="x"
)


def _call(path: str) -> tuple[str, dict[str, str], bytes]:
    answer: list[tuple[str, dict[str, str]]] = []

    def start_response(status: str, headers: list[tuple[str, str]]) -> None:
        answer.append((status, dict(headers)))

    app = application({"en": "<en>", "de": "de"})
    body = b"".join(app({"PATH_INFO": path}, cast("StartResponse", start_response)))
    ((status, headers),) = answer
    return status, headers, body


def test_the_message_names_both_versions_and_the_backup_in_every_language() -> None:
    messages = update_messages(ROOT / "config" / "frontend" / "i18n", ERROR)
    expected = {"en"}
    expected.add("de")  # aquarium:language de
    assert set(messages) == expected
    for text in messages.values():
        assert "2.0.0" in text
        assert "1.0.0" in text
        assert "a<b>.tar.gz" in text


def test_every_page_answers_503_and_loads_nothing() -> None:
    status, headers, body = _call("/app/jobs")
    assert status.startswith("503")
    assert headers["Content-Security-Policy"] == "default-src 'none'"
    assert headers["Cache-Control"] == "no-store"
    assert b'<p lang="en">&lt;en&gt;</p>' in body
    assert b"<script" not in body


def test_health_answers_503_with_the_reason() -> None:
    status, headers, body = _call("/health")
    assert status.startswith("503")
    assert headers["Content-Type"] == "application/json"
    assert json.loads(body) == {"status": "update_failed", "messages": {"en": "<en>", "de": "de"}}


def test_a_silent_connection_does_not_block_a_second_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    created: list[WSGIServer] = []
    ready = threading.Event()

    def capture(
        host: str,
        port: int,
        app: WSGIApplication,
        server_class: type[WSGIServer] = WSGIServer,
        handler_class: type[WSGIRequestHandler] = WSGIRequestHandler,
    ) -> WSGIServer:
        server = real_make_server(
            host, port, app, server_class=server_class, handler_class=handler_class
        )
        created.append(server)
        ready.set()
        return server

    monkeypatch.setattr("app.entrypoints.web.update_failed.make_server", capture)
    state_file = tmp_path / "serve.json"
    thread = threading.Thread(
        target=update_failed.serve_update_failed,
        args=(ROOT / "config" / "frontend" / "i18n", ERROR, 0, state_file),
    )
    thread.start()
    assert ready.wait(timeout=5)
    server = created[0]
    port = server.server_port
    url = f"http://127.0.0.1:{port}/health"
    try:
        with (
            socket.create_connection(("127.0.0.1", port), timeout=2),
            pytest.raises(urllib.error.HTTPError) as answer,
        ):
            urllib.request.urlopen(url, timeout=2)
        try:
            assert answer.value.code == 503
        finally:
            answer.value.close()
    finally:
        server.shutdown()
        thread.join(timeout=5)
    assert not thread.is_alive()
