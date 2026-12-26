"""The parity agent must send exactly what upstream infer_gpt.py sends.

Needs the MMMU-Pro dataset from Hugging Face (downloaded on first run).
Set MMMU_PRO_SKIP_DATA=1 to skip.
"""

import os
import re

import pytest

from conftest import upstream_infer

pytestmark = pytest.mark.skipif(os.environ.get("MMMU_PRO_SKIP_DATA") == "1", reason="dataset tests disabled")

from mmmu_pro.adapter import MMMUProAdapter, parity_ids, task_name  # noqa: E402
from mmmu_pro.parity_agent import build_payload, load_request_inputs  # noqa: E402
from mmmu_pro.upstream import HF_DATASET, HF_REVISION, SETTINGS  # noqa: E402


@pytest.fixture(scope="module")
def datasets_by_setting():
    from datasets import load_dataset

    return {s: load_dataset(HF_DATASET, SETTINGS[s], split="test", revision=HF_REVISION) for s in SETTINGS}


def pick_rows(ds, setting):
    rows = list(range(25))
    if setting == "standard":
        multi = [i for i, n in enumerate(ds["options"]) if "<image" in n][:15]
        many = [i for i, row in enumerate(ds.select_columns(["image_3"])) if row["image_3"] is not None][:15]
        rows += multi + many
    return sorted(set(rows))


def upstream_content(fns, setting, doc, mode):
    if setting == "standard":
        prompt, order = fns["mmmu_doc_to_text"](doc)
        images = fns["origin_mmmu_doc_to_visual"](doc, order)
    else:
        prompt = fns["prompt_config"]["vision"]
        images = fns["vision_mmmu_doc_to_visual"](doc)
    return fns["make_interleave_content"]([prompt, *images])


@pytest.mark.parametrize("setting", list(SETTINGS))
@pytest.mark.parametrize("mode", ["cot", "direct"])
def test_payload_matches_upstream(datasets_by_setting, setting, mode, tmp_path):
    ds = datasets_by_setting[setting]
    fns = upstream_infer(mode)
    indexes = pick_rows(ds, setting)
    ids = [ds[i]["id"] for i in indexes]
    MMMUProAdapter(tmp_path, task_ids=[task_name(setting, i) for i in ids], settings=[setting]).run()
    assert not list(tmp_path.rglob("__pycache__"))
    for i, upstream_id in zip(indexes, ids):
        doc = ds[i]
        expected = upstream_content(fns, setting, doc, mode)
        task_dir = tmp_path / task_name(setting, upstream_id)
        visible = [task_dir / "instruction.md", *(task_dir / "environment").rglob("*.json")]
        assert not any(upstream_id in p.read_text() for p in visible), upstream_id
        prompt, images = load_request_inputs(task_dir / "environment" / "task", mode)
        got = build_payload("m", prompt, images)["messages"][1]["content"]
        assert got == expected, upstream_id


def test_task_names_unique_and_parity_split(datasets_by_setting):
    standard = datasets_by_setting["standard"]
    vision = datasets_by_setting["vision"]
    assert sorted(standard["id"]) == sorted(vision["id"])
    for setting, ds in datasets_by_setting.items():
        names = [task_name(setting, i) for i in ds["id"]]
        assert len(set(names)) == len(names) == 1730
        assert all(re.fullmatch(r"[a-z0-9-]+", n) for n in names)
    chosen = parity_ids(standard.select_columns(["id", "subject"]))
    assert chosen == parity_ids(standard.select_columns(["id", "subject"]))
    assert len(chosen) == 174


def test_only_tagged_images_are_shipped(datasets_by_setting, tmp_path):
    # These two rows have image columns that no <image N> tag uses, so upstream never sends them.
    ds = datasets_by_setting["standard"]
    fns = upstream_infer("cot")
    ids = ["validation_Pharmacy_4", "validation_Pharmacy_22"]
    MMMUProAdapter(tmp_path, task_ids=[task_name("standard", i) for i in ids], settings=["standard"]).run()
    for upstream_id in ids:
        doc = ds[ds["id"].index(upstream_id)]
        task_dir = tmp_path / task_name("standard", upstream_id)
        _, order = fns["mmmu_doc_to_text"](doc)
        shipped = sorted(int(p.stem.split("_")[1]) for p in (task_dir / "environment" / "task" / "images").iterdir())
        assert shipped == sorted(set(order)), upstream_id
        prompt, images = load_request_inputs(task_dir / "environment" / "task", "cot")
        assert build_payload("m", prompt, images)["messages"][1]["content"] == upstream_content(fns, "standard", doc, "cot")
