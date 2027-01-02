"""Minimal stdio MCP server for implemented ZENBOX execution operations.

The server exposes no shell, filesystem, or arbitrary network tools. API
credentials are read only from the process environment.
"""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Callable, Mapping

from .client import Zenbox, ZenboxAPIError, ZenboxError

_PROTOCOL_VERSION = "2025-03-26"
_MAX_MESSAGE_BYTES = 256 * 1024
_SERVER_INFO = {"name": "zenbox", "version": "0.1.0"}
_TOOLS = [
    {
        "name": "zenbox_create_execution",
        "description": "Admit a code execution request to ZENBOX.",
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["runtime", "runtime_version", "source", "idempotency_key"],
            "properties": {
                "runtime": {"type": "string", "minLength": 1, "maxLength": 64},
                "runtime_version": {"type": "string", "minLength": 1, "maxLength": 64},
                "source": {"type": "string", "minLength": 1, "maxLength": 65536},
                "idempotency_key": {"type": "string", "minLength": 8, "maxLength": 128},
                "limits": {
                    "type": "object",
                    "additionalProperties": {"type": "integer", "minimum": 1},
                    "maxProperties": 8,
                },
                "egress": {
                    "type": "array",
                    "maxItems": 16,
                    "items": {"type": "string", "maxLength": 255},
                },
            },
        },
    },
    {
        "name": "zenbox_get_execution",
        "description": "Read an execution owned by the authenticated ZENBOX principal.",
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["execution_id"],
            "properties": {
                "execution_id": {"type": "string", "minLength": 1, "maxLength": 128}
            },
        },
    },
    {
        "name": "zenbox_cancel_execution",
        "description": "Request cancellation of an execution owned by the authenticated principal.",
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["execution_id"],
            "properties": {
                "execution_id": {"type": "string", "minLength": 1, "maxLength": 128}
            },
        },
    },
]


def _client_from_environment(environ: Mapping[str, str]) -> Zenbox:
    api_key = environ.get("ZENBOX_API_KEY")
    base_url = environ.get("ZENBOX_API_BASE_URL")
    if not api_key or not base_url:
        raise ZenboxError("ZENBOX_API_KEY and ZENBOX_API_BASE_URL must be configured")
    return Zenbox(api_key, base_url=base_url)


def _jsonrpc_error(request_id: object, code: int, message: str) -> dict[str, object]:
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "error": {"code": code, "message": message},
    }


def handle_message(
    message: object,
    *,
    environ: Mapping[str, str] | None = None,
    client_factory: Callable[[Mapping[str, str]], Zenbox] = _client_from_environment,
) -> dict[str, object] | None:
    """Handle one parsed JSON-RPC message; return None for notifications."""
    if type(message) is not dict or message.get("jsonrpc") != "2.0":
        return _jsonrpc_error(None, -32600, "invalid JSON-RPC request")

    method = message.get("method")
    request_id = message.get("id")
    has_id = "id" in message
    params = message.get("params", {})
    if type(method) is not str or type(params) is not dict:
        return _jsonrpc_error(request_id, -32600, "invalid JSON-RPC request")

    if method.startswith("notifications/"):
        return None

    if method == "ping":
        return {"jsonrpc": "2.0", "id": request_id, "result": {}}

    if method == "initialize":
        requested = params.get("protocolVersion")
        version = requested if requested == _PROTOCOL_VERSION else _PROTOCOL_VERSION
        return {
            "jsonrpc": "2.0",
            "id": request_id,
            "result": {
                "protocolVersion": version,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": _SERVER_INFO,
            },
        }

    if method == "tools/list":
        return {
            "jsonrpc": "2.0",
            "id": request_id,
            "result": {"tools": _TOOLS},
        }

    if method != "tools/call":
        return _jsonrpc_error(request_id, -32601, "method not found")
    if not has_id:
        return None

    name = params.get("name")
    arguments = params.get("arguments", {})
    if type(name) is not str or type(arguments) is not dict:
        return _jsonrpc_error(request_id, -32602, "invalid tool arguments")

    try:
        if name == "zenbox_create_execution":
            allowed = {
                "runtime",
                "runtime_version",
                "source",
                "idempotency_key",
                "limits",
                "egress",
            }
            if not set(arguments) <= allowed:
                return _jsonrpc_error(request_id, -32602, "unknown tool argument")
            client = client_factory(environ if environ is not None else os.environ)
            result = client.create_execution(
                runtime=arguments.get("runtime"),
                runtime_version=arguments.get("runtime_version"),
                source=arguments.get("source"),
                idempotency_key=arguments.get("idempotency_key"),
                limits=arguments.get("limits"),
                egress=arguments.get("egress"),
            )
        elif name == "zenbox_get_execution":
            if set(arguments) != {"execution_id"}:
                return _jsonrpc_error(request_id, -32602, "invalid tool arguments")
            client = client_factory(environ if environ is not None else os.environ)
            result = client.get_execution(arguments["execution_id"])
        elif name == "zenbox_cancel_execution":
            if set(arguments) != {"execution_id"}:
                return _jsonrpc_error(request_id, -32602, "invalid tool arguments")
            client = client_factory(environ if environ is not None else os.environ)
            result = client.cancel_execution(arguments["execution_id"])
        else:
            return _jsonrpc_error(request_id, -32602, "unknown tool")
    except ZenboxAPIError as error:
        return {
            "jsonrpc": "2.0",
            "id": request_id,
            "result": {
                "isError": True,
                "content": [
                    {
                        "type": "text",
                        "text": json.dumps(
                            {
                                "status": error.status,
                                "code": error.code,
                                "message": error.message,
                                "request_id": error.request_id,
                            },
                            separators=(",", ":"),
                        ),
                    }
                ],
            },
        }
    except (ZenboxError, TypeError, ValueError):
        return {
            "jsonrpc": "2.0",
            "id": request_id,
            "result": {
                "isError": True,
                "content": [{"type": "text", "text": "ZENBOX tool request failed"}],
            },
        }

    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "result": {
            "content": [
                {"type": "text", "text": json.dumps(result, ensure_ascii=False)}
            ]
        },
    }


def main() -> None:
    """Run the newline-delimited MCP stdio transport."""
    source = sys.stdin.buffer
    sink = sys.stdout.buffer
    while True:
        raw = source.readline(_MAX_MESSAGE_BYTES + 1)
        if not raw:
            break
        if len(raw) > _MAX_MESSAGE_BYTES:
            response = _jsonrpc_error(None, -32600, "message exceeds size limit")
        else:
            try:
                message = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                response = _jsonrpc_error(None, -32700, "parse error")
            else:
                response = handle_message(message)
        if response is not None:
            sink.write(
                json.dumps(response, separators=(",", ":")).encode("utf-8") + b"\n"
            )
            sink.flush()


if __name__ == "__main__":
    main()
