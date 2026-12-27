"""One single-threaded measurement service per trial, with no host port."""

import json
import tempfile
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from episode import Episode, strict_json


class Session:
    def __init__(self, directory, reference, budget):
        self.episode = Episode(directory)
        self.episode.start(reference, budget)
        self.started = None
        self.calculations = 0
        self.estimator = None

    def submission(self, payload):
        if not isinstance(payload, dict):
            raise TypeError("Expected predictions_json or estimator")
        if set(payload) == {"predictions_json"}:
            return payload["predictions_json"], None
        if set(payload) != {"estimator"} or payload["estimator"] not in (
            "ridge_main",
            "ridge_pair",
        ):
            raise ValueError("Choose exactly one submission mode")
        from wwb_helpers import fit_surface

        estimator = payload["estimator"]
        observed = self.episode.action("status")["observations"]
        inputs = [{"mask": mask, "utility": value} for mask, value in observed.items()]
        fit = fit_surface(inputs, degree=1 if estimator == "ridge_main" else 2)
        return fit["predictions"], estimator

    def dispatch(self, action, payload=None):
        if action == "score":
            # Only post-submission, never disclose the reference or a partial grade.
            if not self.episode.action("status")["closed"]:
                return {"submitted": False}
            result = self.episode.action("score")
            result.pop("prediction_table")
            return {"submitted": True, "metrics": result, "estimator": self.estimator}

        # Harbor's readiness probe calls status before the first model request.
        # Repeated probes and agent status calls must never reset the clock.
        if self.started is None:
            if action != "status":
                raise ValueError(
                    "Initialize the session with status before running the agent"
                )
            self.started = time.monotonic()
        elapsed = time.monotonic() - self.started
        if elapsed >= 1800:
            raise ValueError("Time budget exhausted")
        if action == "calculate":
            if self.calculations >= 20 or self.episode.action("status")["closed"]:
                raise ValueError("Calculation unavailable")
            self.calculations += 1
            action = "status"
        if action not in {"status", "observe", "submit"}:
            raise ValueError("Unknown action")
        if action == "submit":
            if self.episode.action("status")["closed"]:
                raise ValueError("Episode is already closed")
            table, estimator = self.submission(payload)
            elapsed = time.monotonic() - self.started
            if elapsed >= 1800:
                raise ValueError("Time budget exhausted")
            receipt = self.episode.action(action, table)
            self.estimator = estimator
            receipt["estimator"] = estimator
        else:
            receipt = self.episode.action(action, payload)
        return dict(
            receipt,
            elapsed=elapsed,
            remaining=1800 - elapsed,
            calculations_remaining=20 - self.calculations,
        )


class Handler(BaseHTTPRequestHandler):
    def send_json(self, data, status=200):
        encoded = json.dumps(data, allow_nan=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def do_GET(self):
        self.send_json({"ready": True}, 200 if self.path == "/health" else 404)

    def do_POST(self):
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 65536:
                raise ValueError("Invalid request length")
            payload = strict_json(self.rfile.read(size).decode())
            self.send_json(self.server.session.dispatch(self.path[1:], payload))
        except (ValueError, TypeError, RecursionError, OverflowError) as error:
            self.send_json({"error": str(error)[:256]}, 400)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp, HTTPServer(("", 8080), Handler) as http:
        http.session = Session(
            Path(tmp) / "episode", "reference.json", int(Path("budget").read_text())
        )
        http.serve_forever()
