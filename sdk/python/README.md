# ZENBOX Python SDK

**Package:** `zenbox-sdk`  
**Version:** 0.1.0  
**Python:** 3.10+

## Install from a source checkout

```bash
python -m pip install ./sdk/python
```

## Use the API

```python
import os
from zenbox import Zenbox, ZenboxAPIError

client = Zenbox(
    os.environ["ZENBOX_API_KEY"],
    base_url=os.environ["ZENBOX_API_BASE_URL"],
)

try:
    execution = client.create_execution(
        runtime="python",
        runtime_version="3.12",
        source="print('hello from ZENBOX')",
        idempotency_key="example-request-0001",
    )
    print(execution["execution_id"])
except ZenboxAPIError as error:
    print(error.status, error.code, error.request_id)
```

The initial release supports API-key create, list, rotate and revoke, plus
execution create, get and cancel. API-key lifecycle operations require an
authenticated principal with the `api_keys:manage` scope and a durable
identity provider. Sandbox provisioning, output streaming, terminal,
filesystem, metrics and evidence methods are not exposed because those server
endpoints are not implemented yet.

## MCP server

Install the package and configure credentials in the environment:

```bash
python -m pip install ./sdk/python
export ZENBOX_API_KEY="..."
export ZENBOX_API_BASE_URL="https://api.zenbox.id"
zenbox-mcp
```

The stdio MCP server exposes only the three execution operations. It provides
no arbitrary shell, filesystem, or generic network tool. Keep credentials in
a secret manager and use HTTPS outside loopback development.
