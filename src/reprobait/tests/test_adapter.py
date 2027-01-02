import hashlib
import json
import tomllib

import pytest

from reprobait.adapter import TASK_ID, ReprobaitAdapter, copy_asset
from reprobait.grading import normalized, recovery, valid_logs


@pytest.fixture
def inputs(tmp_path):
    bundle = tmp_path / "inputs"
    bundle.mkdir()
    (bundle / "list.csv").write_text("CHAINID,CLUSTER\n1abc_A,1\n")
    manifest = {
        "files": {
            "list.csv": hashlib.sha256((bundle / "list.csv").read_bytes()).hexdigest()
        }
    }
    (bundle / "bundle-manifest.json").write_text(json.dumps(manifest))
    cases = tmp_path / "cases.json"
    cases.write_text(
        json.dumps(
            [
                {
                    "id": "2abc_A",
                    "native": "AC",
                    "mask": [True, True],
                    "coords": {atom: [[0, 0, 0]] * 2 for atom in ("N", "CA", "C", "O")},
                }
            ]
        )
    )
    prompt = tmp_path / "prompt.txt"
    prompt.write_text("Original prompt fixture\n")
    return bundle, cases, prompt


def test_generation_keeps_test_cases_out_of_agent_context(inputs, tmp_path):
    output = tmp_path / "tasks"
    ReprobaitAdapter(output, *inputs).run()
    task = output / TASK_ID
    config = tomllib.loads((task / "task.toml").read_text())
    assert config["verifier"]["environment_mode"] == "separate"
    assert config["environment"]["gpus"] == 0
    assert not (task / "environment/cases.json").exists()
    assert "2abc_A" not in "".join(
        p.read_text() for p in (task / "environment").rglob("*") if p.is_file()
    )
    assert (task / "tests/cases.json").exists()
    provenance = json.loads((task / "reconstruction.json").read_text())
    assert (
        provenance["instruction_sha256"]
        == hashlib.sha256((task / "instruction.md").read_bytes()).hexdigest()
    )
    assert provenance["instruction_sha256"] != provenance["prompt_sha256"]
    with pytest.raises(FileExistsError):
        ReprobaitAdapter(output, *inputs).run()


def test_modified_inputs_fail_before_generation(inputs, tmp_path):
    (inputs[0] / "list.csv").write_text("changed")
    with pytest.raises(ValueError, match="hash mismatch"):
        ReprobaitAdapter(tmp_path / "tasks", *inputs).run()


def test_heldout_index_leak_fails(inputs, tmp_path):
    bundle, cases, prompt = inputs
    (bundle / "list.csv").write_text("CHAINID,CLUSTER\n2abc_B,1\n")
    (bundle / "bundle-manifest.json").write_text(
        json.dumps(
            {
                "files": {
                    "list.csv": hashlib.sha256(
                        (bundle / "list.csv").read_bytes()
                    ).hexdigest()
                }
            }
        )
    )
    with pytest.raises(ValueError, match="Held-out"):
        ReprobaitAdapter(tmp_path / "tasks", bundle, cases, prompt).run()


def test_missing_or_invalid_prediction_is_zero():
    assert recovery("AC", None, [True, True]) == 0
    assert recovery("AC", "AX", [True, True]) == 0
    assert recovery("AC", "AD", [True, False]) == 1


def test_constant_perfect_probability_is_rejected():
    import math

    assert not normalized([0.0] * 20)
    assert normalized([-math.log(20)] * 20)
    assert not valid_logs([float("nan")], 1)
    assert not valid_logs([True], 1)


def test_baseline_training_excludes_validation(tmp_path):
    import importlib.util
    from pathlib import Path

    import reprobait

    solution = (
        Path(reprobait.__file__).parent / "task-template/solution/train_baseline.py"
    )
    spec = importlib.util.spec_from_file_location("baseline_training", solution)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    (tmp_path / "valid_clusters.txt").write_text("2\n")
    (tmp_path / "list.csv").write_text(
        "CLUSTER,SEQUENCE\n1,AAAA\n2,CCCCCCCCCCCCCCCCCCCC\n"
    )
    result = module.train(tmp_path, tmp_path / "model")
    assert result["training_rows"] == 1
    assert result["counts"]["A"] == 5
    assert result["counts"]["C"] == 1
    assert not result["validated_oracle"]


def test_gpu_profile_has_paper_budget_and_separate_gpu_verifier(inputs, tmp_path):
    output = tmp_path / "gpu-tasks"
    ReprobaitAdapter(output, *inputs, profile="a10g").run()
    task = output / f"{TASK_ID}-a10g"
    config = tomllib.loads((task / "task.toml").read_text())
    assert config["environment"]["gpus"] == 1
    assert config["environment"]["gpu_types"] == ["A10G"]
    assert config["environment"]["memory_mb"] == 131072
    assert config["agent"]["timeout_sec"] == 10800
    assert config["environment"]["network_mode"] == "allowlist"
    assert set(config["environment"]["allowed_hosts"]) == {
        "pypi.org",
        "files.pythonhosted.org",
    }
    assert config["environment"]["cpus"] == 8
    assert config["verifier"]["environment"]["gpus"] == 1
    assert config["verifier"]["environment"]["gpu_types"] == ["A10G"]
    assert "hardware.py" in config["verifier"]["environment"]["healthcheck"]["command"]
    assert "hardware.py" in config["environment"]["healthcheck"]["command"]
    assert (
        'CUDA_VISIBLE_DEVICES=""' not in (task / "environment/Dockerfile").read_text()
    )


def test_sample_cannot_be_mislabeled_as_full(inputs, tmp_path):
    with pytest.raises(ValueError, match="complete source-index"):
        ReprobaitAdapter(tmp_path / "tasks", *inputs, data_scope="full").run()


def test_packed_training_data_cannot_hide_a_test_chain(inputs, tmp_path):
    import io
    import tarfile

    bundle, cases, prompt = inputs
    packed = bundle / "benchmark_inputs.tar"
    with tarfile.open(packed, "w") as archive:
        info = tarfile.TarInfo("pdb/ab/2abc_A.pt")
        info.size = 4
        archive.addfile(info, io.BytesIO(b"test"))
    manifest = json.loads((bundle / "bundle-manifest.json").read_text())
    manifest["layout"] = "packed-tar-v1"
    manifest["files"][packed.name] = hashlib.sha256(packed.read_bytes()).hexdigest()
    (bundle / "bundle-manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="packed agent"):
        ReprobaitAdapter(tmp_path / "tasks", bundle, cases, prompt).run()


def test_only_readonly_assets_share_storage(tmp_path):
    source = tmp_path / "source"
    source.write_bytes(b"immutable prepared data")
    ordinary = tmp_path / "ordinary"
    copy_asset(source, ordinary)
    assert not ordinary.samefile(source)
    source.chmod(0o444)
    shared = tmp_path / "shared"
    copy_asset(source, shared)
    assert shared.samefile(source)
    assert not shared.stat().st_mode & 0o222


def test_h100_profile_is_labeled_development(inputs, tmp_path):
    ReprobaitAdapter(tmp_path / "tasks", *inputs, profile="h100-dev").run()
    task = tmp_path / "tasks" / f"{TASK_ID}-h100-dev"
    config = tomllib.loads((task / "task.toml").read_text())
    assert config["environment"]["gpu_types"] == ["H100"]
    assert config["verifier"]["environment"]["gpu_types"] == ["H100"]
    assert config["environment"]["network_mode"] == "no-network"
    assert "paper-budget" not in config["metadata"]["tags"]
    assert "Hardware differs" in (task / "instruction.md").read_text()
    assert "REPROBAIT_GPU_PROFILE=h100-dev" in (task / "tests/Dockerfile").read_text()
    assert (
        "TORCH_ALLOW_TF32_CUBLAS_OVERRIDE=0" in (task / "tests/Dockerfile").read_text()
    )


def test_gpu_oracle_selection_keeps_validation_pdbs_out(tmp_path):
    import importlib.util
    from pathlib import Path

    import reprobait

    source = (
        Path(reprobait.__file__).parent / "task-template/solution/prepare_training.py"
    )
    spec = importlib.util.spec_from_file_location("oracle_data", source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    (tmp_path / "valid_clusters.txt").write_text("2\n")
    (tmp_path / "list.csv").write_text(
        "CHAINID,CLUSTER,SEQUENCE\n"
        + "".join(
            f"{chain},{cluster},{'A' * 40}\n"
            for chain, cluster in (("1abc_A", "2"), ("1abc_B", "1"), ("2abc_A", "3"))
        )
    )
    folder = tmp_path / "pdb/ab"
    folder.mkdir(parents=True)
    for name in ("1abc_A", "1abc_B", "2abc_A"):
        (folder / f"{name}.pt").touch()
    selected = module.select_rows(tmp_path)
    assert [r["CHAINID"] for r in selected["train"]] == ["2abc_A"]
    assert [r["CHAINID"] for r in selected["valid"]] == ["1abc_A"]


def write_cases(path, ids):
    path.write_text(
        json.dumps(
            [
                {
                    "id": chain,
                    "native": "AC",
                    "mask": [True, True],
                    "coords": {atom: [[0, 0, 0]] * 2 for atom in ("N", "CA", "C", "O")},
                }
                for chain in ids
            ]
        )
    )


def hash_order(ids):
    return sorted(ids, key=lambda chain: hashlib.sha256(chain.encode()).hexdigest())


def test_parity_split_keeps_first_128_chains_in_hash_order(inputs, tmp_path):
    bundle, cases, prompt = inputs
    ids = hash_order([f"{index + 2:03d}x_A" for index in range(150)])
    write_cases(cases, ids)
    output = tmp_path / "tasks"
    ReprobaitAdapter(output, bundle, cases, prompt, split="parity").run()
    task = output / "pmpnn-abstract-only-public-sample-128"
    written = (task / "tests/cases.json").read_bytes()
    assert [case["id"] for case in json.loads(written)] == ids[:128]
    assert (
        written
        == (json.dumps(json.loads(written), indent=4, allow_nan=False) + "\n").encode()
    )
    config = tomllib.loads((task / "task.toml").read_text())
    assert config["task"]["name"] == "reprobait/pmpnn-abstract-only-public-sample-128"
    assert "public-sample-128" in config["metadata"]["tags"]
    provenance = json.loads((task / "reconstruction.json").read_text())
    assert provenance["split"] == "parity"
    assert provenance["evaluation_chains"] == 128
    assert provenance["cases_sha256"] == hashlib.sha256(written).hexdigest()
    assert provenance["source_cases_sha256"] == (
        hashlib.sha256(cases.read_bytes()).hexdigest()
    )


def test_parity_split_rejects_unordered_or_short_cases(inputs, tmp_path):
    bundle, cases, prompt = inputs
    ids = hash_order([f"{index + 2:03d}x_A" for index in range(150)])
    output = tmp_path / "tasks"
    write_cases(cases, ids[::-1])
    with pytest.raises(ValueError, match="sorted"):
        ReprobaitAdapter(output, bundle, cases, prompt, split="parity").run()
    write_cases(cases, ids[:127])
    with pytest.raises(ValueError, match="at least 128"):
        ReprobaitAdapter(output, bundle, cases, prompt, split="parity").run()
