import pytest

from zenbox.client import ZenboxAPIError
from zenbox.mcp_server import handle_message


class Client:
    def create_execution(self, **kwargs):
        return {"execution_id": "exec-1", "received": kwargs}

    def get_execution(self, execution_id):
        return {"execution_id": execution_id}

    def cancel_execution(self, execution_id):
        return {"execution_id": execution_id, "cancel_requested": True}


def factory(_environ):
    return Client()


def test_initialize_and_list_tools():
    initialized = handle_message(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"protocolVersion": "2025-03-26"},
        }
    )
    assert initialized["result"]["serverInfo"]["name"] == "zenbox"
    listed = handle_message(
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        client_factory=factory,
    )
    assert [tool["name"] for tool in listed["result"]["tools"]] == [
        "zenbox_create_execution",
        "zenbox_get_execution",
        "zenbox_cancel_execution",
    ]


def test_create_tool_calls_only_the_supported_client_operation():
    result = handle_message(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "zenbox_create_execution",
                "arguments": {
                    "runtime": "python",
                    "runtime_version": "3.12",
                    "source": "print(1)",
                    "idempotency_key": "request-0001",
                },
            },
        },
        client_factory=factory,
    )
    assert result["result"]["content"][0]["text"].find("exec-1") >= 0


def test_unknown_tool_argument_is_rejected():
    result = handle_message(
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {
                "name": "zenbox_create_execution",
                "arguments": {"source": "x", "hostPath": "/"},
            },
        },
        client_factory=factory,
    )
    assert result["error"]["code"] == -32602


def test_unknown_method_is_jsonrpc_error():
    result = handle_message({"jsonrpc": "2.0", "id": 5, "method": "shell/exec"})
    assert result["error"]["code"] == -32601


def test_notifications_do_not_emit_responses():
    assert (
        handle_message({"jsonrpc": "2.0", "method": "notifications/initialized"})
        is None
    )


def test_api_error_is_returned_without_secret_details():
    class DeniedClient(Client):
        def get_execution(self, execution_id):
            raise ZenboxAPIError(403, "FORBIDDEN", "missing scope", "req-1")

    result = handle_message(
        {
            "jsonrpc": "2.0",
            "id": 6,
            "method": "tools/call",
            "params": {
                "name": "zenbox_get_execution",
                "arguments": {"execution_id": "exec-1"},
            },
        },
        client_factory=lambda _environ: DeniedClient(),
    )
    assert result["result"]["isError"] is True
    assert "FORBIDDEN" in result["result"]["content"][0]["text"]
