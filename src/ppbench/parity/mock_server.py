"""Local streaming fixture. Store only raw request bodies, never headers."""

import argparse
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from ppbench_adapter.check_task_set import check_task_set


def fixtures(dataset: Path) -> dict:
    names = json.loads(
        (Path(__file__).resolve().parents[1] / "parity_task_ids.json").read_text()
    )
    check_task_set(dataset, names)
    replies = {}
    for index, name in enumerate(names):
        task = dataset / name.split("/")[-1]
        instruction = (task / "instruction.md").read_text()
        prompt = instruction.split("<!-- PPBENCH_USER_PROMPT_BEGIN -->\n")[1].split(
            "\n<!-- PPBENCH_USER_PROMPT_END -->"
        )[0]
        golden = (
            (task / "solution/solve.sh")
            .read_text()
            .split("PPBENCH_ANSWER'\n")[1]
            .split("\nPPBENCH_ANSWER")[0]
        )
        reply = [
            golden,
            '["newboard,1,1"]',
            '["mouse,leftx1000000000,1,1"]',
            "[]",
            "invalid JSON",
        ][index % 5]
        replies[prompt] = (task.name, reply)
    assert len(replies) == 40
    return replies


def handler(replies, directory):
    class MockHandler(BaseHTTPRequestHandler):
        def do_POST(self):
            if self.path != "/chat/completions":
                self.send_error(404)
                return
            raw = self.rfile.read(int(self.headers["Content-Length"]))
            body = json.loads(raw)
            prompt = body["messages"][-1]["content"]
            if prompt not in replies:
                self.send_error(400, "Unknown prompt")
                return
            name, reply = replies[prompt]
            with (directory / f"{name}.json").open("xb") as file:
                file.write(raw)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for delta, finish in [
                ({"role": "assistant", "reasoning_content": "mock reasoning"}, None),
                ({"content": reply}, None),
                ({}, "stop"),
            ]:
                chunk = {
                    "id": "mock-" + name,
                    "object": "chat.completion.chunk",
                    "created": 1_700_000_000,
                    "model": "mock-flash-version",
                    "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
                }
                if finish:
                    chunk["usage"] = {
                        "prompt_tokens": 101,
                        "completion_tokens": 53,
                        "total_tokens": 154,
                        "completion_tokens_details": {"reasoning_tokens": 12},
                    }
                self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
            self.wfile.write(b"data: [DONE]\n\n")

    return MockHandler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("requests", type=Path)
    args = parser.parse_args()
    args.requests.mkdir(parents=True, exist_ok=False)
    with HTTPServer(
        ("127.0.0.1", 0), handler(fixtures(args.dataset), args.requests)
    ) as server:
        print(server.server_port, flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
