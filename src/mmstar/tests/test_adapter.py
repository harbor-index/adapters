import json

import pytest

from conftest import jpeg_b64, write_tsv
from mmstar.adapter import MMStarAdapter, parity_indices, task_name
from mmstar.upstream import CATEGORIES


def rows(n_per_axis=12):
    out, i = [], 0
    for category, axes in CATEGORIES.items():
        for axis in axes:
            for _ in range(n_per_axis):
                out.append({"index": str(i), "question": f'Q{i} "quoted"?\nOptions: A: x, B: y, C: z, D: w', "answer": "ABCD"[i % 4],
                            "category": category, "l2_category": axis, "bench": "MMBench", "image": jpeg_b64()})
                i += 1
    return out


def test_full_and_parity(tmp_path):
    data = rows()
    tsv = write_tsv(tmp_path / "MMStar.tsv", data)
    written = MMStarAdapter(tmp_path / "out", tsv_path=tsv).run()
    assert len(written) == len(data)
    task = tmp_path / "out" / task_name("5")
    assert json.loads((task / "tests" / "config.json").read_text()) == {"task_id": "mmstar-0005", "answer": "B"}
    assert "Question: Q5" in (task / "instruction.md").read_text()
    assert (task / "environment" / "task" / "image.jpg").read_bytes()[:2] == b"\xff\xd8"
    assert "B" in (task / "solution" / "solve.sh").read_text()
    # The answer never reaches an agent-visible file.
    question = json.loads((task / "environment" / "task" / "question.json").read_text())
    assert set(question) == {"question", "image"}

    keep = parity_indices(data)
    assert len(keep) == 18 * round(12 * 0.1)
    assert keep == parity_indices(data)  # stable
    parity = MMStarAdapter(tmp_path / "parity", tsv_path=tsv, split="parity").run()
    assert sorted(p.name for p in parity) == sorted(task_name(i) for i in keep)


def test_task_ids_limit_and_no_overwrite(tmp_path):
    tsv = write_tsv(tmp_path / "MMStar.tsv", rows(2))
    assert [p.name for p in MMStarAdapter(tmp_path / "o", tsv_path=tsv, task_ids=["mmstar-0003", "7"]).run()] == ["mmstar-0003", "mmstar-0007"]
    assert MMStarAdapter(tmp_path / "o", tsv_path=tsv, task_ids=["3"]).run() == []
    assert len(MMStarAdapter(tmp_path / "l", tsv_path=tsv, limit=5).run()) == 5


def test_failed_task_leaves_nothing(tmp_path):
    bad = rows(1)[:1]
    bad[0]["image"] = "bm90IGFuIGltYWdl"  # "not an image"
    tsv = write_tsv(tmp_path / "MMStar.tsv", bad)
    with pytest.raises(Exception):
        MMStarAdapter(tmp_path / "out", tsv_path=tsv).run()
    assert list((tmp_path / "out").iterdir()) == []


def test_rejects_unknown_answer(tmp_path):
    bad = rows(1)[:1]
    bad[0]["answer"] = "E"
    tsv = write_tsv(tmp_path / "MMStar.tsv", bad)
    with pytest.raises(ValueError):
        MMStarAdapter(tmp_path / "out", tsv_path=tsv).run()


def test_limit_is_stable_and_validated(tmp_path):
    tsv = write_tsv(tmp_path / "MMStar.tsv", rows(2))
    first = [p.name for p in MMStarAdapter(tmp_path / "l", tsv_path=tsv, limit=3).run()]
    assert first == ["mmstar-0000", "mmstar-0001", "mmstar-0002"]
    # A rerun without --overwrite keeps the same first 3 tasks and writes nothing new.
    assert MMStarAdapter(tmp_path / "l", tsv_path=tsv, limit=3).run() == []
    assert sorted(p.name for p in (tmp_path / "l").iterdir()) == first
    for bad in (0, -1):
        with pytest.raises(ValueError):
            MMStarAdapter(tmp_path / "l", tsv_path=tsv, limit=bad)


def test_task_ids_prefix_and_unknown(tmp_path):
    tsv = write_tsv(tmp_path / "MMStar.tsv", rows(2))
    written = MMStarAdapter(tmp_path / "o", tsv_path=tsv, task_ids=["mmstar/mmstar__mmstar-0004"]).run()
    assert [p.name for p in written] == ["mmstar-0004"]
    with pytest.raises(ValueError, match="mmstar-9999"):
        MMStarAdapter(tmp_path / "o", tsv_path=tsv, task_ids=["mmstar-0004", "mmstar-9999"]).run()
    # An id outside the parity split is unknown there.
    keep = parity_indices(rows(2))
    outside = next(str(i) for i in range(36) if str(i) not in keep)
    with pytest.raises(ValueError):
        MMStarAdapter(tmp_path / "p", tsv_path=tsv, split="parity", task_ids=[outside]).run()


def test_stale_partial_dirs_are_removed(tmp_path):
    tsv = write_tsv(tmp_path / "MMStar.tsv", rows(1)[:1])
    stale = tmp_path / "out" / ".mmstar-0099.partial"
    stale.mkdir(parents=True)
    MMStarAdapter(tmp_path / "out", tsv_path=tsv).run()
    assert not stale.exists()
    assert sorted(p.name for p in (tmp_path / "out").iterdir()) == ["mmstar-0000"]
