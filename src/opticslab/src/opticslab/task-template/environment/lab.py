#!/usr/local/bin/python
"""MCP stdio transport and one-shot shell client for the same persistent lab."""

import json
import socket
import sys


def exchange(line):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(300)
        client.connect("/exchange/lab.sock")
        client.sendall(line)
        with client.makefile("rb") as stream:
            return stream.readline()


def request(method, **params):
    msg = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    data = exchange(json.dumps(msg, allow_nan=False).encode() + b"\n")
    reply = json.loads(data)
    if "error" in reply:
        raise RuntimeError(reply["error"])
    return reply["result"]


def call(name, **arguments):
    result = request("tools/call", name=name, arguments=arguments)
    text = result["content"][0]["text"]
    if result.get("isError"):
        raise RuntimeError(text)
    return json.loads(text)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        for line in sys.stdin.buffer:
            if line.strip():
                sys.stdout.buffer.write(exchange(line))
                sys.stdout.buffer.flush()
    elif sys.argv[1:] == ["list"]:
        print(json.dumps(request("tools/list"), ensure_ascii=False))
    elif len(sys.argv) in (3, 4) and sys.argv[1] == "call":
        args = json.loads(sys.argv[3]) if len(sys.argv) == 4 else {}
        result = request("tools/call", name=sys.argv[2], arguments=args)
        print(result["content"][0]["text"])
        sys.exit(int(result.get("isError", False)))
    else:
        sys.exit("usage: opticslab-client [list | call TOOL [JSON_OBJECT]]")
