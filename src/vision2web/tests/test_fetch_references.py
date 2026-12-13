"""Offline tests of pinned public candidate downloads. No submissions are executed."""

import hashlib
import importlib.util
import io
import json
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location(
    "fetch_references", Path(__file__).parents[1] / "tools/fetch_references.py"
)
fetcher = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(fetcher)


def file(name):
    return {"path": f"submission/webpage/demo/{name}", "type": "file"}


def select(rows):
    return fetcher.select_files("submission/webpage", rows, ["demo"])["demo"]


def test_select_staged_sources_only():
    rows = [
        file(n)
        for n in (
            "start.sh",
            "src/index.js",
            "results/trial.json",
            "workflow.json",
            ".playwright-cli/log",
            "test_results/reward.txt",
            ".env.local",
            ".npmrc",
            ".server.pid",
        )
    ]
    assert set(select(rows)) == {"start.sh", "src/index.js"}
    with pytest.raises(ValueError, match="startup"):
        select(rows[1:])
    with pytest.raises(ValueError, match="Duplicate"):
        select([rows[0], rows[0]])
    for invalid in (
        file("../other"),
        file("logs/../../start.sh"),
        file("src//x"),
        {"path": "wrong/webpage/demo/start.sh", "type": "file"},
    ):
        with pytest.raises(ValueError):
            select(rows + [invalid])


def test_follow_pinned_tree_pages(monkeypatch):
    items = iter([file("start.sh"), file("src/app")])
    links = iter([f'<{fetcher.TREE}next>; rel="next"', None])

    def get(*args, **kwargs):
        resp = io.BytesIO(json.dumps([next(items)]).encode())
        resp.headers = {"Link": next(links)}
        return resp

    monkeypatch.setattr(fetcher.urllib.request, "urlopen", get)
    assert list(fetcher.list_files("submission/webpage")) == [file("start.sh"), file("src/app")]


def test_replacement_is_a_whole_submission_without_mixing_files(monkeypatch):
    monkeypatch.setattr(fetcher, "SUBMISSIONS", {"webpage": "primary", "website": "other"})
    monkeypatch.setattr(fetcher, "REPLACEMENTS", {"webpage/b": "replacement"})
    seen = []

    def tree(prefix):
        seen.append(prefix)
        paths = {
            "primary/webpage": ["a/start.sh", "b/start.sh", "b/unusable.html"],
            "replacement/webpage/b": ["start.sh", "index.html", "evaluation_result.json"],
        }
        return [{"type": "file", "path": f"{prefix}/{p}"} for p in paths[prefix]]

    monkeypatch.setattr(fetcher, "list_files", tree)
    tasks = ["webpage/b", "webpage/a"]
    chosen = list(fetcher.candidate_sources(tasks))
    assert [(tid, src, sorted(files)) for tid, src, files in chosen] == [
        ("webpage/b", "replacement", ["index.html", "start.sh"]),
        ("webpage/a", "primary", ["start.sh"]),
    ]
    assert seen == ["primary/webpage", "replacement/webpage/b"]
    assert chosen[0][2]["start.sh"]["path"] == "replacement/webpage/b/start.sh"


@pytest.mark.parametrize("lfs", [False, True])
def test_verify_cached_contents_and_detect_corruption(tmp_path, lfs, monkeypatch):
    data = b"test"
    sha = hashlib.sha256(data).hexdigest()
    oid = hashlib.sha1(b"blob 4\0test").hexdigest()
    item = {**file("start.sh"), "size": 4, "oid": oid}
    if lfs:
        item["lfs"] = {"oid": sha}
    cache = tmp_path / "cache"
    cache.mkdir()
    monkeypatch.setattr(fetcher.urllib.request, "urlopen", lambda *a, **k: io.BytesIO(data))
    assert fetcher.materialize(item, tmp_path / "first", cache) == sha
    assert (tmp_path / "first").read_bytes() == data
    monkeypatch.setattr(
        fetcher.urllib.request, "urlopen", lambda *a, **k: pytest.fail("unexpected network")
    )
    assert fetcher.materialize(item, tmp_path / "second", cache) == sha
    (cache / (sha if lfs else oid)).write_bytes(b"oops")
    with pytest.raises(ValueError, match="differs"):
        fetcher.materialize(item, tmp_path / "third", cache)
    assert not (tmp_path / "third").exists()
