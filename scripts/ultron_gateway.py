"""Small local model gateway for Ultron's cloud brain.

Ultron sends every cloud chat to http://127.0.0.1:20128/v1/chat/completions
with model "ultron-free". This script answers that call and forwards it to
OpenRouter free models in order, then to the local Ollama model if all of
them fail. It speaks the OpenAI chat-completions API, so it stands in for
OmniRoute on this PC.

Run:  .venv\\Scripts\\python.exe scripts\\ultron_gateway.py
Stop: Ctrl+C, or close the window.
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HOST = "127.0.0.1"
PORT = int(os.environ.get("ULTRON_GATEWAY_PORT", "20128"))
OPENROUTER = "https://openrouter.ai/api/v1/chat/completions"
OLLAMA = os.environ.get("OLLAMA_HOST", "http://localhost:11434").rstrip("/")
LOCAL_MODEL = os.environ.get("OMNIROUTE_LOCAL_FALLBACK", "qwen2.5:3b")

# Free OpenRouter models that accept tool calls, fastest first.
MODELS = [
    m.strip()
    for m in os.environ.get(
        "ULTRON_CLOUD_MODELS",
        "nvidia/nemotron-3.5-lightning:free,"
        "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free,"
        "nvidia/nemotron-3.5-super-vl:free",
    ).split(",")
    if m.strip()
]

KEYS_FILE = Path.home() / ".openjarvis" / "cloud-keys.env"


def api_key() -> str:
    """Key from cloud-keys.env first, then the environment."""
    try:
        for raw in KEYS_FILE.read_text(encoding="utf-8-sig").splitlines():
            line = raw.strip()
            if line.startswith("OPENROUTER_API_KEY="):
                key = line.split("=", 1)[1].strip().strip('"').strip("'")
                if key:
                    return key
    except OSError:
        pass
    return os.environ.get("OPENROUTER_API_KEY", "").strip()


def log(msg: str) -> None:
    print(f"{time.strftime('%H:%M:%S')} {msg}", flush=True)


def upstream(payload: dict) -> urllib.request.Request:
    return urllib.request.Request(
        OPENROUTER,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key()}",
            "Content-Type": "application/json",
            "HTTP-Referer": "http://localhost",
            "X-Title": "Ultron",
        },
        method="POST",
    )


def local_reply(messages: list[dict]) -> str:
    """Last-resort answer from the local Ollama model (no tools)."""
    clean = [m for m in messages if m.get("role") != "tool"]
    req = urllib.request.Request(
        f"{OLLAMA}/v1/chat/completions",
        data=json.dumps(
            {"model": LOCAL_MODEL, "messages": clean, "max_tokens": 700}
        ).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=180) as r:
        data = json.loads(r.read().decode("utf-8"))
    return (data.get("choices") or [{}])[0].get("message", {}).get("content", "") or ""


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args) -> None:  # quieter default log
        log(fmt % args)

    def _json(self, code: int, body: dict) -> None:
        raw = json.dumps(body).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:  # noqa: N802 - http.server API
        if self.path.rstrip("/") in ("/api/health", "/health", ""):
            self._json(200, {"status": "ok", "models": MODELS, "local": LOCAL_MODEL})
        elif self.path.rstrip("/") == "/v1/models":
            self._json(
                200,
                {
                    "object": "list",
                    "data": [
                        {"id": "ultron-free", "object": "model", "owned_by": "ultron"}
                    ],
                },
            )
        else:
            self._json(404, {"error": {"message": "not found"}})

    def do_POST(self) -> None:  # noqa: N802 - http.server API
        if self.path.split("?")[0].rstrip("/") != "/v1/chat/completions":
            self._json(404, {"error": {"message": "not found"}})
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            self._json(400, {"error": {"message": "bad JSON"}})
            return

        messages = body.get("messages") or []
        stream = bool(body.get("stream"))
        if not api_key():
            log("no OPENROUTER_API_KEY; using local model")
            self._answer_locally(messages, stream)
            return

        if stream:
            self._stream(messages, body)
        else:
            self._complete(messages, body)

    # -- non-streaming ------------------------------------------------------
    def _complete(self, messages: list[dict], body: dict) -> None:
        for model in MODELS:
            payload = {**body, "model": model, "stream": False}
            try:
                with urllib.request.urlopen(upstream(payload), timeout=90) as r:
                    data = r.read()
                log(f"{model}: ok")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                log(f"{model}: failed ({exc})")
        self._answer_locally(messages, False)

    # -- streaming ----------------------------------------------------------
    def _stream(self, messages: list[dict], body: dict) -> None:
        for model in MODELS:
            payload = {**body, "model": model, "stream": True}
            try:
                resp = urllib.request.urlopen(upstream(payload), timeout=90)
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                log(f"{model}: failed ({exc})")
                continue

            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.end_headers()
            log(f"{model}: streaming")
            try:
                with resp:
                    for line in resp:
                        if not line.strip():
                            continue
                        self.wfile.write(line)
                        self.wfile.flush()
                        if line.strip() == b"data: [DONE]":
                            return
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                log(f"{model}: stream broke ({exc})")
                self._close_stream()
                return
            return  # stream ended without [DONE]
        self._answer_locally(messages, True)

    def _close_stream(self) -> None:
        try:
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
        except OSError:
            pass

    def _answer_locally(self, messages: list[dict], stream: bool) -> None:
        try:
            text = local_reply(messages)
        except Exception as exc:  # noqa: BLE001 - report, never crash the gateway
            log(f"local model failed ({exc})")
            self._json(
                502,
                {"error": {"message": f"cloud and local models both failed: {exc}"}},
            )
            return
        if not stream:
            self._json(
                200,
                {
                    "id": "chatcmpl-ultron-local",
                    "object": "chat.completion",
                    "model": LOCAL_MODEL,
                    "choices": [
                        {
                            "index": 0,
                            "message": {"role": "assistant", "content": text},
                            "finish_reason": "stop",
                        }
                    ],
                },
            )
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        chunk = {
            "id": "chatcmpl-ultron-local",
            "object": "chat.completion.chunk",
            "model": LOCAL_MODEL,
            "choices": [{"index": 0, "delta": {"content": text}, "finish_reason": "stop"}],
        }
        self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode("utf-8"))
        self.wfile.write(b"data: [DONE]\n\n")
        self.wfile.flush()


def main() -> int:
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    log(f"Ultron gateway on http://{HOST}:{PORT} -> {', '.join(MODELS)}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
