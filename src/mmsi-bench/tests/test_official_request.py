"""Tests for rebuilding the request the official VLMEvalKit harness sends."""

import base64
import io
import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path

HAS_PILLOW = find_spec("PIL") is not None
if HAS_PILLOW:
    from PIL import Image

    from mmsi_bench.official_request import FAIL_MSG, build_payload, image_url, is_success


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

    def test_is_success(self):
        self.assertFalse(is_success(None))
        self.assertFalse(is_success(""))
        self.assertFalse(is_success(FAIL_MSG + "x"))
        self.assertTrue(is_success("``A``"))


if __name__ == "__main__":
    unittest.main()
