from __future__ import annotations

import json
import tempfile
from pathlib import Path
from wsgiref.simple_server import WSGIRequestHandler, make_server

from zen_platform.contracts import ExecutionView
from zen_platform.gateway import Gateway
from zen_platform.http_api import create_wsgi_app
from zen_platform.identity import SCOPES
from zen_platform.identity_sqlite import SQLiteIdentityService
from zen_platform.policy import Limits, PLATFORM_CEILINGS, PolicyEngine, TenantPolicy


class QuietHandler(WSGIRequestHandler):
    def log_message(self, _format, *args):
        return


class ExecutionStore:
    """In-process test service; this fixture does not execute sandbox workloads."""

    def __init__(self):
        self.records = {}

    def find_by_idempotency(self, principal, key):
        return self.records.get((principal.tenant_id, principal.project_id, key))

    def admit(self, principal, key, spec, decision):
        view = ExecutionView(
            decision.execution_id,
            principal.tenant_id,
            principal.project_id,
            decision.request_digest,
            "UNDECIDED",
            "ADMITTING",
            "RESERVED",
            "NOT_STARTED",
            decision.policy_digest,
        )
        self.records[(principal.tenant_id, principal.project_id, key)] = view
        return view

    def get(self, principal, execution_id):
        return next(
            (
                view
                for view in self.records.values()
                if view.tenant_id == principal.tenant_id
                and view.execution_id == execution_id
            ),
            None,
        )

    def cancel(self, principal, execution_id):
        return self.get(principal, execution_id)


def main():
    with tempfile.TemporaryDirectory(prefix="zenbox-ts-sdk-") as directory:
        identity = SQLiteIdentityService(
            Path(directory) / "identity.sqlite3",
            b"i" * 32,
        )
        identity.create_tenant("acme")
        identity.create_agent("acme", "project-a", "agent-a")
        manager_key = identity.issue_key("acme", "agent-a", SCOPES, 3600)

        policy = PolicyEngine(b"p" * 32)
        policy.set_policy(
            "acme",
            TenantPolicy(
                "1",
                frozenset({("python", "3.12")}),
                Limits(**PLATFORM_CEILINGS),
            ),
        )
        app = create_wsgi_app(Gateway(identity, policy, ExecutionStore()))
        server = make_server("127.0.0.1", 0, app, handler_class=QuietHandler)
        print(
            json.dumps(
                {
                    "base_url": f"http://127.0.0.1:{server.server_port}",
                    "api_key": manager_key,
                }
            ),
            flush=True,
        )
        server.serve_forever()


if __name__ == "__main__":
    main()
