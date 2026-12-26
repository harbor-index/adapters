"""An out-of-tree job plugin: snapshot the returned PCB without changing its grade."""

import json
from hashlib import file_digest

from agents_last_exam.runtime.plugins import Plugin, TrialEnd


class BoardReceipt(Plugin):
    async def on_trial_end(self, trial: TrialEnd) -> None:
        output = trial.trial_dir / "artifacts" / "output"
        board = output / "mini_encabulator.kicad_pcb"
        receipt = {"task": trial.task_name, "trial": trial.trial_name, "sha256": None}
        if board.is_file() and not any(
            part.is_symlink() for part in (output.parent, output, board)
        ):
            with board.open("rb") as stream:
                receipt["sha256"] = file_digest(stream, "sha256").hexdigest()
        (trial.trial_dir / "board-receipt.json").write_text(
            json.dumps(receipt, indent=2) + "\n", encoding="utf-8"
        )
