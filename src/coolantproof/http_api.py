from __future__ import annotations

import json
import re
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

from .app import CoolantApplication


ORDER_PATH = re.compile(r"^/api/orders/([^/]+)(?:/(claim|complete))?$")
GENERATION_PATH = re.compile(r"^/api/generations/([^/]+)/activate$")


def route_table() -> list[dict[str, str]]:
    return [
        {"method": "GET", "path": "/healthz", "purpose": "process health"},
        {"method": "GET", "path": "/routes", "purpose": "route catalog"},
        {"method": "GET", "path": "/api/state", "purpose": "active generation and orders"},
        {"method": "GET", "path": "/api/orders", "purpose": "list work orders"},
        {"method": "GET", "path": "/api/orders/{id}", "purpose": "read one work order"},
        {
            "method": "POST",
            "path": "/api/readings/diagnose",
            "purpose": "publish evidence and issue plan orders",
        },
        {
            "method": "POST",
            "path": "/api/orders/{id}/claim",
            "purpose": "claim a scoped order with generation, rack and action",
        },
        {
            "method": "POST",
            "path": "/api/orders/{id}/complete",
            "purpose": "record an idempotent result carrying the claim receipt",
        },
        {
            "method": "POST",
            "path": "/api/generations/{id}/activate",
            "purpose": "switch or roll back evidence generation",
        },
    ]


def create_handler(application: CoolantApplication) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        server_version = "CoolantProof/1.0"

        def log_message(self, format: str, *args: object) -> None:
            return

        def _json(self, status: int, payload: Any) -> None:
            encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

        def _body(self) -> dict[str, Any]:
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError as exc:
                raise ValueError("invalid Content-Length") from exc
            if length < 1 or length > 2_000_000:
                raise ValueError("request body required")
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("JSON object required")
            return payload

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            try:
                if parsed.path == "/healthz":
                    self._json(HTTPStatus.OK, {"status": "ok"})
                    return
                if parsed.path == "/routes":
                    self._json(HTTPStatus.OK, {"routes": route_table()})
                    return
                if parsed.path == "/api/state":
                    self._json(HTTPStatus.OK, application.snapshot())
                    return
                if parsed.path == "/api/orders":
                    status = parse_qs(parsed.query).get("status", [None])[0]
                    self._json(HTTPStatus.OK, {"orders": application.list_orders(status)})
                    return
                match = ORDER_PATH.match(parsed.path)
                if match and match.group(2) is None:
                    self._json(HTTPStatus.OK, application.get_order(match.group(1)))
                    return
                self._json(HTTPStatus.NOT_FOUND, {"error": "not_found"})
            except KeyError:
                self._json(HTTPStatus.NOT_FOUND, {"error": "not_found"})
            except Exception as exc:
                self._json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            try:
                body = self._body()
                if parsed.path == "/api/readings/diagnose":
                    rows = body.get("rows")
                    if not isinstance(rows, list):
                        raise ValueError("rows must be a list")
                    result = application.publish_and_plan(
                        rows,
                        str(body.get("row_id", "")),
                        str(body.get("generation", "")),
                        str(body.get("strategy", "scoped")),
                        body.get("parent"),
                    )
                    self._json(HTTPStatus.CREATED, result)
                    return
                order_match = ORDER_PATH.match(parsed.path)
                if order_match and order_match.group(2) == "claim":
                    action = body.get("action")
                    if not isinstance(action, str) or not action.strip():
                        raise ValueError("action is required")
                    result = application.claim(
                        order_match.group(1),
                        str(body.get("generation", "")),
                        str(body.get("rack_id", "")),
                        str(body.get("worker", "")),
                        action.strip(),
                    )
                    self._json(HTTPStatus.OK, result)
                    return
                if order_match and order_match.group(2) == "complete":
                    receipt = body.get("receipt")
                    if not isinstance(receipt, str) or not receipt.strip():
                        raise ValueError("claim receipt is required")
                    result = application.complete(
                        order_match.group(1),
                        str(body.get("note", "")),
                        receipt.strip(),
                    )
                    self._json(HTTPStatus.OK, result)
                    return
                generation_match = GENERATION_PATH.match(parsed.path)
                if generation_match:
                    active = application.activate(generation_match.group(1))
                    self._json(HTTPStatus.OK, {"active_generation": active})
                    return
                self._json(HTTPStatus.NOT_FOUND, {"error": "not_found"})
            except KeyError:
                self._json(HTTPStatus.NOT_FOUND, {"error": "not_found"})
            except Exception as exc:
                self._json(HTTPStatus.CONFLICT, {"error": str(exc)})

    return Handler


def build_server(
    application: CoolantApplication, host: str = "127.0.0.1", port: int = 24390
) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), create_handler(application))


def serve(application: CoolantApplication, host: str, port: int) -> None:
    server = build_server(application, host, port)
    print(json.dumps({"listening": f"http://{host}:{port}", "routes": route_table()}))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
