"""
HTTP wrapper for running GlitchHunter scans in a Cloudflare Container.

Routes:
  GET  /health -> basic liveness response
  POST /scan   -> executes one full run_scan() pipeline
"""
from __future__ import annotations

import asyncio
import json
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlparse

from main import run_scan

HOST = "0.0.0.0"
PORT = 8080

_scan_lock = threading.Lock()


def _write_json(handler: BaseHTTPRequestHandler, status_code: int, payload: dict[str, Any]) -> None:
    body = json.dumps(payload).encode("utf-8")
    handler.send_response(status_code)
    handler.send_header("Content-Type", "application/json")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


class Handler(BaseHTTPRequestHandler):
    server_version = "GlitchHunterContainerHTTP/1.0"

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path == "/health":
            _write_json(self, 200, {"status": "ok"})
            return
        _write_json(self, 404, {"error": "not_found"})

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        if path != "/scan":
            _write_json(self, 404, {"error": "not_found"})
            return

        if not _scan_lock.acquire(blocking=False):
            _write_json(self, 409, {"error": "scan_already_running"})
            return

        started = time.perf_counter()
        try:
            result = asyncio.run(run_scan())
            wall_seconds = time.perf_counter() - started
            _write_json(
                self,
                200,
                {
                    "status": "ok",
                    "elapsed_wall_seconds": round(wall_seconds, 2),
                    "result": result,
                },
            )
        except Exception as exc:  # pragma: no cover - defensive runtime guard
            _write_json(
                self,
                500,
                {
                    "status": "error",
                    "error": str(exc),
                    "traceback": traceback.format_exc(),
                },
            )
        finally:
            _scan_lock.release()

    def log_message(self, fmt: str, *args: Any) -> None:
        # Keep container logs available in `wrangler tail` / dashboard.
        print(
            "%s - - [%s] %s"
            % (self.address_string(), self.log_date_time_string(), fmt % args)
        )


def main() -> None:
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"GlitchHunter container server listening on http://{HOST}:{PORT}")
    server.serve_forever()


if __name__ == "__main__":
    main()
