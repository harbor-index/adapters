"""An out-of-tree job plugin: snapshot the returned PCB without changing its grade."""

import json
from hashlib import file_digest
from pathlib import Path


class BoardReceipt:
    async def on_job_start(self, job) -> None:
        job.on_trial_ended(self.on_trial_end)

    async def on_job_end(self, job_result) -> None:
        pass

    async def on_trial_end(self, trial) -> None:
        trial_dir = Path(trial.config.trials_dir) / trial.trial_name
        output = trial_dir / "artifacts" / "output"
        board = output / "mini_encabulator.kicad_pcb"
        receipt = {"task": trial.task_name, "trial": trial.trial_name, "sha256": None}
        if board.is_file() and not any(
            part.is_symlink() for part in (output.parent, output, board)
        ):
            with board.open("rb") as stream:
                receipt["sha256"] = file_digest(stream, "sha256").hexdigest()
        (trial_dir / "board-receipt.json").write_text(
            json.dumps(receipt, indent=2) + "\n", encoding="utf-8"
        )
