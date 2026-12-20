#!/usr/bin/env python3
"""Write the prompt note upstream adds for Claude Code, for the Harbor parity runs.

For Claude Code only, LatchBio's harness appends one sentence about background
processes to the prompt (``BACKGROUND_PROCESS_NOTE`` in
``latch_eval_tools.harness.claudecode``). The Harbor side of a parity run has to
add the same sentence, which the job configurations in this directory do with
``extra_instruction_paths``. The sentence is LatchBio's and is not kept in this
repository: this script reads it from the installed latch-eval-tools release
(checked against ``graders.lock.json``) and writes it next to itself.

    uv run python parity/write_claude_code_note.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ADAPTER_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ADAPTER_ROOT / "src"))

from latchbio.graders_release import claude_code_background_note  # noqa: E402

NOTE_PATH = Path(__file__).resolve().parent / "claude_code_background_note.md"


def main() -> int:
    # Upstream joins prompt and note as f"{prompt}{note}" with the note starting
    # "\n\n"; Harbor joins instruction and extra file with a blank line, so the
    # file holds the note without its leading newlines (and no trailing one).
    NOTE_PATH.write_text(claude_code_background_note().strip(), encoding="utf-8")
    print(f"wrote {NOTE_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
