"""Exercise the same response filter Docker copies into the private lab."""

import json
import runpy
import unittest

from opticslab.adapter import PACKAGE

filter_reply = runpy.run_path(
    str(PACKAGE / "task-template" / "environment" / "public_response.py")
)["public_response"]


def encode(result):
    return (json.dumps({"jsonrpc": "2.0", "id": 5, "result": result}) + "\n").encode()


class PublicResponseTests(unittest.TestCase):
    def test_initialize(self):
        result = {
            "serverInfo": {"name": "opticslab-T10_1005", "version": "0.3.0"},
            "instructions": "Lab instructions",
        }
        raw = filter_reply({"method": "initialize"}, encode(result))
        self.assertTrue(raw.endswith(b"\n"))
        result["serverInfo"]["name"] = "opticslab"
        self.assertEqual(json.loads(raw), json.loads(encode(result)))

    def call(self, name, value):
        request = {"method": "tools/call", "params": {"name": name}}
        raw = encode({"content": [{"type": "text", "text": json.dumps(value)}]})
        reply = filter_reply(request, raw)
        self.assertNotIn(b"T10_1005", reply)
        self.assertEqual(json.loads(reply)["id"], 5)
        return json.loads(json.loads(reply)["result"]["content"][0]["text"])

    def test_brief_preserves_prompts_and_budget(self):
        public = {"system_prompt": "Measure", "user_prompt": "α", "lab_hours": 4.5}
        self.assertEqual(
            self.call("lab_task_brief", dict(public, task_id="T10_1005")), public
        )

    def test_submit_omits_record_path_and_identifier(self):
        status = {"ok": True, "submitted": True, "crash": False}
        summary = dict(status, task_id="T10_1005", out_json="/runs/trial/T10_1005.json")
        self.assertEqual(
            self.call("submit", {"submitted": True, "score_summary": summary}),
            {"submitted": True, "score_summary": status},
        )

    def test_instrument_and_error_blocks_pass_through(self):
        rpc = {"method": "tools/call", "params": {"name": "scan"}}
        raw = encode({"content": [{"type": "text", "text": "measurement"}]})
        self.assertEqual(filter_reply(rpc, raw), raw)
        rpc["params"]["name"] = "lab_task_brief"
        error = encode(
            {"isError": True, "content": [{"type": "text", "text": "bad arguments"}]}
        )
        self.assertEqual(filter_reply(rpc, error), error)
