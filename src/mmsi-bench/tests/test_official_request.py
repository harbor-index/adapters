"""Tests for rebuilding the request the official VLMEvalKit harness sends."""

import base64
import io
import re
import tempfile
import tomllib
import unittest
from importlib.util import find_spec
from pathlib import Path

HAS_PILLOW = find_spec("PIL") is not None
if HAS_PILLOW:
    from PIL import Image

    from mmsi_bench.official_request import (
        FAIL_MSG,
        RETRY,
        WAIT,
        build_payload,
        image_url,
        is_success,
        request_timeout,
    )

TASK_TOML = Path(__file__).resolve().parents[1] / "src" / "mmsi_bench" / "task-template" / "task.toml"


def make_image(fmt: str, mode: str = "RGB") -> bytes:
    img = Image.new("RGB", (64, 48))
    img.putdata([(x * 4, y * 5, (x + y) * 2) for y in range(48) for x in range(64)])
    if mode != "RGB":
        img = img.convert(mode)
    buf = io.BytesIO()
    img.save(buf, format=fmt)
    return buf.getvalue()


def decode_url(url: str) -> "Image.Image":
    return Image.open(io.BytesIO(base64.b64decode(url.split(",", 1)[1])))


@unittest.skipUnless(HAS_PILLOW, "Needs Pillow, which the parity agent uses")
class OfficialRequestTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_image_url_png_and_jpeg(self):
        for fmt in ("PNG", "JPEG"):
            with self.subTest(fmt=fmt):
                url = image_url(make_image(fmt), self.tmp, fmt.lower())
                self.assertTrue(url.startswith("data:image/jpeg;base64,"))
                img = decode_url(url)
                self.assertEqual((img.format, img.size), ("JPEG", (64, 48)))

    def test_image_url_palette_png_becomes_rgb_jpeg(self):
        img = decode_url(image_url(make_image("PNG", mode="P"), self.tmp, "p"))
        self.assertEqual((img.format, img.mode, img.size), ("JPEG", "RGB", (64, 48)))

    def test_image_url_matches_manual_reencode(self):
        raw = make_image("PNG")
        path = self.tmp / "manual.jpg"
        Image.open(io.BytesIO(raw)).save(path)  # dump_image writes {index}_{i}.jpg
        buf = io.BytesIO()
        Image.open(path).save(buf, format="JPEG")  # prepare_itlist re-encodes it
        expected = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("utf-8")
        self.assertEqual(image_url(raw, self.tmp, "0"), expected)

    def test_build_payload_gpt41(self):
        self.assertEqual(
            build_payload("gpt-4.1-2025-04-14", ["data:image/jpeg;base64,AA", "data:image/jpeg;base64,BB"], "Q?\nP"),
            {
                "model": "gpt-4.1-2025-04-14",
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,AA", "detail": "high"}},
                            {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,BB", "detail": "high"}},
                            {"type": "text", "text": "Q?\nP"},
                        ],
                    }
                ],
                "n": 1,
                "temperature": 0,
                "max_tokens": 2048,
            },
        )

    def test_build_payload_o3(self):
        payload = build_payload("o3-2025-04-16", ["data:image/jpeg;base64,AA"], "Q?")
        self.assertEqual(payload["max_completion_tokens"], 2048)
        self.assertNotIn("temperature", payload)
        self.assertNotIn("max_tokens", payload)

    def test_build_payload_max_tokens_option(self):
        # GPT4V(max_tokens=...) in the harness; the parity runs raise it on both sides.
        payload = build_payload("deepseek-v4.1-flash", ["data:image/jpeg;base64,AA"], "Q?", max_tokens=16384)
        self.assertEqual(payload["max_tokens"], 16384)
        self.assertEqual(payload["temperature"], 0)
        o3 = build_payload("o3-2025-04-16", ["data:image/jpeg;base64,AA"], "Q?", max_tokens=4096)
        self.assertEqual(o3["max_completion_tokens"], 4096)

    def test_request_timeout_is_the_harness_timeout_times_1_1(self):
        # OpenAIWrapper sends requests.post(..., timeout=self.timeout * 1.1), with timeout=60 by default.
        self.assertEqual(request_timeout(), 66.0)
        self.assertEqual(request_timeout(300), 330.0)

    def test_is_success(self):
        self.assertFalse(is_success(None))
        self.assertFalse(is_success(""))
        self.assertFalse(is_success(FAIL_MSG + "x"))
        self.assertTrue(is_success("``A``"))



@unittest.skipUnless(HAS_PILLOW, "Needs Pillow, which the parity agent uses")
class AgentTimeLimitTests(unittest.TestCase):
    def test_agent_time_limit_fits_the_parity_agent_at_the_parity_settings(self):
        # The parity runs send each request with a 300 s timeout (330 s on the wire).
        # All 10 attempts and the waits between them must end before Harbor stops the agent.
        agent = re.search(r"^\[agent\]\n(.*?)^\[", TASK_TOML.read_text(encoding="utf-8"), re.S | re.M).group(1)
        worst_case = RETRY * request_timeout(300) + (RETRY - 1) * 2 * WAIT
        self.assertGreaterEqual(tomllib.loads(agent)["timeout_sec"], worst_case)


if __name__ == "__main__":
    unittest.main()
