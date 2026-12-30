"""Exercise response extraction with local fixtures, never a live client."""

import json
import tempfile
import unittest
from pathlib import Path

from olymmath_lean.parity import MODEL, chat_result, complete

PROOF = "import Mathlib\ntheorem to_prove : True := by trivial\n"


def message(text, phase=None):
    return {
        "type": "message",
        "role": "assistant",
        "phase": phase,
        "content": [{"type": "output_text", "text": text}],
    }


class DeliveryTest(unittest.TestCase):
    def extract(self, *messages, capped=False):
        def fixture(body):
            self.assertFalse(json.loads(body).get("tools"))
            return {
                "model": MODEL,
                "id": "fixture",
                "status": "incomplete" if capped else "completed",
                "incomplete_details": {"reason": "max_output_tokens"}
                if capped
                else None,
                "output": list(messages),
            }

        with tempfile.TemporaryDirectory() as root:
            return complete("test", Path(root) / "proof", fixture).read_bytes()

    def test_only_final_source(self):
        for phase in ("final_answer", None):
            self.assertEqual(
                self.extract(message("Notes", "commentary"), message(PROOF, phase)),
                PROOF.encode(),
            )

    def test_commentary_only(self):
        with self.assertRaisesRegex(RuntimeError, "No final message"):
            self.extract(message("Notes", "commentary"))
        self.assertEqual(self.extract(message("Notes", "commentary"), capped=True), b"")

    def test_multiple_unphased_messages(self):
        self.assertEqual(self.extract(message("Notes"), message(PROOF)), PROOF.encode())

    def test_chat(self):
        msg = {"role": "assistant", "reasoning_content": "Notes", "content": PROOF}
        choice = {"message": msg, "finish_reason": "stop"}
        data = {"model": MODEL, "id": "fixture", "choices": [choice]}
        self.assertEqual(chat_result(data)["output"][0]["content"][0]["text"], PROOF)
        choice["finish_reason"] = "error"
        with self.assertRaises(RuntimeError):
            chat_result(data)

    def test_verbatim(self):
        fenced = chr(96) * 3 + "lean\n" + PROOF + chr(96) * 3
        self.assertEqual(self.extract(message(fenced)), fenced.encode())
        self.assertEqual(self.extract(message("partial"), capped=True), b"partial")


if __name__ == "__main__":
    unittest.main()
