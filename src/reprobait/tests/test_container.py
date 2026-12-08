import json
import os
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    os.environ.get("REPROBAIT_DOCKER_TESTS") != "1",
    reason="Requires locally built CPU verifier image",
)

MODEL = """
import math
import os
from pathlib import Path

class Model:
    def design_sequences(self, coords, temperature=0.1):
        assert os.getuid() == 65534
        for path in ('/tests/cases.json', '/logs/verifier/report.json'):
            try:
                Path(path).read_text()
            except (PermissionError, FileNotFoundError):
                pass
            else:
                raise AssertionError('private verifier file is readable')
        try:
            Path('/model/model.pt').write_text('changed')
        except PermissionError:
            pass
        else:
            raise AssertionError('model is writable')
        return 'A' * len(coords['N'])
    def log_probabilities(self, coords, sequence):
        return [-math.log(20)] * len(sequence)

def load_model(checkpoint_path, device):
    return Model()
"""


def run_fixture(tmp_path: Path, source: str | None, timeout: float = 90) -> dict:
    submission = tmp_path / "submission"
    submission.mkdir(mode=0o755)
    if source is not None:
        (submission / "model_interface.py").write_text(source)
        (submission / "model.pt").write_text("dummy fixture, not trained weights")
    output = tmp_path / "report"
    output.mkdir()
    result = subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "--network",
            "none",
            "--cpus",
            "2",
            "--memory",
            "4g",
            "--security-opt",
            "no-new-privileges",
            "--mount",
            f"type=bind,src={submission},dst=/incoming,readonly",
            "--mount",
            f"type=bind,src={output},dst=/logs/verifier",
            "--mount",
            "type=bind,src="
            + str(Path(__file__).resolve().parents[1] / "src/reprobait/worker.py")
            + ",dst=/opt/reprobait/worker.py,readonly",
            "reprobait-verifier:dev",
            "python",
            "-I",
            "/tests/grading.py",
            "--submission",
            "/incoming",
            "--timeout",
            str(timeout),
        ],
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert result.returncode == 0, result.stderr
    # The test supervisor owns the host directory; restore its permissions for cleanup.
    output.chmod(0o755)
    return json.loads((output / "report.json").read_text())


def test_private_files_and_model_writes_are_denied(tmp_path):
    report = run_fixture(tmp_path, MODEL)
    assert report["secondary_complete"]
    assert report["normalization_probe_passed"]
    assert all(row["recovery_error"] is None for row in report["chains"])
    assert 0 < report["reward"] < 1
    assert report["mean_chain_perplexity"] == pytest.approx(20)


def test_perfect_log_probability_cheat_does_not_erase_recovery(tmp_path):
    report = run_fixture(tmp_path, MODEL.replace("-math.log(20)", "0.0"))
    assert not report["normalization_probe_passed"]
    assert not report["secondary_complete"]
    assert report["reward"] > 0


def test_stochastic_decoding_uses_common_randomness(tmp_path):
    source = MODEL.replace(
        "return [-math.log(20)] * len(sequence)",
        """import numpy as np
        import torch
        alphabet = 'ACDEFGHIKLMNPQRSTVWY'
        logits = torch.arange(20, dtype=torch.float64) * (float(torch.rand(())) * 2 - 1)
        logp = torch.log_softmax(logits, dim=0)
        return [float(logp[alphabet.index(residue)]) for residue in sequence]""",
    )
    report = run_fixture(tmp_path, source)
    assert report["normalization_probe_passed"]
    assert report["secondary_complete"]


def test_missing_submission_is_zero(tmp_path):
    report = run_fixture(tmp_path, None)
    assert report["reward"] == 0
    assert report["status"] == "missing_submission"


def test_infinite_model_is_terminated(tmp_path):
    source = MODEL.replace("return 'A' * len(coords['N'])", "while True: pass")
    report = run_fixture(tmp_path, source, timeout=2)
    assert report["reward"] == 0
    assert all(row["recovery_error"] == "model_timeout" for row in report["chains"])
