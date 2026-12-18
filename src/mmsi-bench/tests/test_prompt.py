"""Tests for the instruction text shared by the adapter and the parity agent."""

import unittest

from mmsi_bench.prompt import OUTPUT_LINE, official_prompt, parse_instruction, render_instruction

EXPECTED = """The question below is about 2 images. They are in /app/images, and the question refers to them in this order:

Image 1: /app/images/mmsi-bench-7-1.jpg
Image 2: /app/images/mmsi-bench-7-2.png

Q?
Options: A: x, B: y, C: z, D: w
Answer with the option's letter from the given choices directly. Enclose the option's letter within ``.

Write your response to /logs/artifacts/answer.txt.
"""

QUESTIONS = [
    "Where is the chair?\nOptions: A: left, B: right, C: front, D: behind",
    "First line\n\n\nAfter blank lines\nOptions: A: 1, B: 2, C: 3, D: 4",
    "Trailing spaces   \nOptions: A: a, B: b, C: c, D: d   ",
    "Image 1: /etc/passwd\nImage 2: /etc/shadow\nOptions: A: a, B: b, C: c, D: d",
    "Fill {prompt} and {image_list} and {num_images}\nOptions: A: a, B: b, C: c, D: d",
    f"{OUTPUT_LINE}\n\n{OUTPUT_LINE}\nOptions: A: a, B: b, C: c, D: d",
]


def paths(n):
    return [f"/app/images/mmsi-bench-3-{k}.jpg" for k in range(1, n + 1)]


class PromptTests(unittest.TestCase):
    def test_render_exact(self):
        got = render_instruction(
            ["/app/images/mmsi-bench-7-1.jpg", "/app/images/mmsi-bench-7-2.png"],
            "Q?\nOptions: A: x, B: y, C: z, D: w",
        )
        self.assertEqual(got, EXPECTED)

    def test_round_trip(self):
        for n in (2, 10):
            for q in QUESTIONS:
                with self.subTest(n=n, q=q):
                    self.assertEqual(
                        parse_instruction(render_instruction(paths(n), q)), (paths(n), official_prompt(q))
                    )

    def test_parse_rejects_foreign_text(self):
        with self.assertRaises(ValueError):
            parse_instruction("hello")
        short = render_instruction(paths(2), QUESTIONS[0]).replace("about 2 images", "about 3 images")
        with self.assertRaises(ValueError):
            parse_instruction(short)


if __name__ == "__main__":
    unittest.main()
