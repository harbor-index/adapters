"""Record chat-completions requests and answer each one with a fixed reply.

Checks, at no API cost, that the official harness and the Harbor parity agent
send the same requests: point both at this server and compare the captures
with compare_requests.py.

Usage: python capture_server.py --port 8765 --out DIR [--reply TEXT]
"""

import argparse
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


def make_handler(path: Path, reply: str):
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            payload = json.loads(body)
            with lock, open(path, "a", encoding="utf-8") as f:
                f.write(json.dumps(payload, ensure_ascii=False) + "\n")
            data = json.dumps(
                {
                    "id": "chatcmpl-capture",
                    "object": "chat.completion",
                    "created": int(time.time()),
                    "model": payload.get("model", ""),
                    "choices": [
                        {
                            "index": 0,
                            "message": {"role": "assistant", "content": reply},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
                }
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, format, *args):
            pass

    return Handler


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--reply", default="``A``")
    args = parser.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    path = args.out / "requests.jsonl"
    if path.exists():
        raise SystemExit(f"{args.out} already holds a capture; use a new --out dir for each run.")
    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(path, args.reply))
    print(f"Listening on 127.0.0.1:{args.port}, writing {path}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
