import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError

from stabletoolbench.mirror_relay import bridge, shim


class RelayFailureTests(unittest.TestCase):
    def test_http_errors_stay_observations_and_transport_errors_are_tagged(self):
        body = {
            "category": "Fixture", "tool_name": "fixture", "api_name": "read",
            "tool_input": "{}", "strip": "truncate", "toolbench_key": "",
        }
        failures = [
            (HTTPError(bridge.ENDPOINT, 500, "fixture", None, io.BytesIO()), 500, None),
            (URLError(ConnectionRefusedError()), 502, "simulator_transport"),
            (URLError(TimeoutError()), 502, "simulator_timeout"),
        ]
        with patch.object(bridge, "build_opener") as make_opener:
            for failure, status, classification in failures:
                with self.subTest(failure=failure):
                    make_opener.return_value.open.side_effect = failure
                    result = bridge.simulate(body, {("Fixture", "fixture", "read")})
                    self.assertEqual(result["status"], status)
                    self.assertEqual(result.get("simulator_failure"), classification)

    def test_shim_forwards_only_supported_failure_categories(self):
        request_id = "a" * 32
        with TemporaryDirectory() as directory, patch.object(shim, "ROOT", Path(directory)), \
                patch.object(shim.uuid, "uuid4", return_value=SimpleNamespace(hex=request_id)):
            for marker in (None, "simulator_timeout"):
                with self.subTest(marker=marker):
                    response = {
                        "status": 502, "data": {"error": "fixture", "response": ""},
                        "simulator_failure": marker,
                    }
                    (Path(directory) / f"{request_id}.response").write_text(json.dumps(response))
                    handler = object.__new__(shim.Handler)
                    handler.path = "/virtual"
                    handler.headers = {"Content-Length": "2"}
                    handler.rfile = io.BytesIO(b"{}")
                    handler.wfile = io.BytesIO()
                    handler.send_response = Mock()
                    handler.send_header = Mock()
                    handler.end_headers = Mock()
                    handler.do_POST()
                    headers = {call.args[0]: call.args[1] for call in handler.send_header.call_args_list}
                    self.assertEqual(headers.get("X-STB-Simulator-Failure"), marker)
