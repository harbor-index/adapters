import unittest

from dcp_bench_open.adapter import public_cpmpy_guide


TITLE = "# CPMpy models for `cpmpy_python`"
SELF_CHECK = "## Check your own model before submitting"
BODY = """Write one Python file.

## The contract

Return `(model, outputs)` from `build(instance)`.

## Gotchas

Use cp.max."""
GUIDE = f"""---
name: cpmpy-python
description: DCP-Bench cpmpy_python integration
---

{TITLE}

{BODY}

{SELF_CHECK}

python -m evaluation.check MODEL.py --problem PROBLEM
"""


class TestPublicGuide(unittest.TestCase):
    def test_keep_modeling_guidance_without_identity_or_private_command(self):
        self.assertEqual(public_cpmpy_guide(GUIDE), f"# CPMpy models\n\n{BODY}\n")

    def test_unexpected_layout_cannot_publish_an_unfiltered_guide(self):
        for marker in (TITLE, SELF_CHECK):
            with self.subTest(marker=marker), self.assertRaises(ValueError):
                public_cpmpy_guide(GUIDE.replace(marker, "changed heading"))
