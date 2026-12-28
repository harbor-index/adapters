"""Direct HTTPS transport for the two independent evaluation paths."""

import os
import http.client
import json

HOST = "api.deepseek.com"
MODEL = "deepseek-flash"


def read_key():
    value = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if not value:
        raise RuntimeError("Set DEEPSEEK_API_KEY in the host environment.")
    return value


def api_request(key, payload=None, timeout=20):
    # Direct HTTPS only. Never follow a redirect with the Authorization header.
    conn = http.client.HTTPSConnection(HOST, timeout=timeout)
    try:
        headers = {"Authorization": "Bearer " + key, "Content-Type": "application/json"}
        if payload is None:
            conn.request("GET", "/models", headers=headers)
        else:
            conn.request("POST", "/chat/completions", body=payload, headers=headers)
        response = conn.getresponse()
        if response.status != 200:
            hint = {
                401: "check the key",
                402: "check the API balance",
                429: "rate limited",
            }
            raise RuntimeError(
                f"HTTP {response.status} ({hint.get(response.status, 'request failed')})"
            )
        return json.loads(response.read())
    finally:
        conn.close()


def verify(key):
    if MODEL not in {row["id"] for row in api_request(key)["data"]}:
        raise RuntimeError("Account does not list deepseek-flash.")
