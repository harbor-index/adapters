"""Exercise Harbor's collect command and the verifier import with local Git repos."""

from __future__ import annotations

import shlex
import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest

TEMPLATE = Path(__file__).resolve().parents[1] / "src/swe_cc/task-template"


def git(repo: Path, *args: str) -> str:
    return subprocess.check_output(["git", "-C", repo, *args], text=True).rstrip()


@pytest.fixture
def repositories(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    agent = tmp_path / "agent"
    verifier = tmp_path / "verifier"
    agent.mkdir()
    git(agent, "init", "-q")
    git(agent, "config", "user.email", "tester@example.org")
    git(agent, "config", "user.name", "Tester")
    (agent / "code").write_text("base\n")
    (agent / "removed").write_text("delete me\n")
    (agent / ".gitignore").write_text("ignored\n")
    git(agent, "add", ".")
    git(agent, "commit", "-qm", "initial")
    shutil.copytree(agent, verifier)
    return agent, verifier


def export_submission(agent: Path, verifier: Path) -> Path:
    template = (TEMPLATE / "task.toml").read_text()
    task = tomllib.loads(
        template.replace("{base_commit}", git(verifier, "rev-parse", "HEAD"))
        .replace("{n_policies}", "1")
        .replace("{cpus}", "1")
        .replace("{max_timeout}", "3000")
    )
    submission = agent.parent / "submission"
    command = task["verifier"]["collect"][0]["command"]
    command = command.replace("/testbed", shlex.quote(str(agent))).replace(
        task["artifacts"][0], shlex.quote(str(submission))
    )
    subprocess.run(["bash", "-c", command], check=True)
    return submission


def restore_submission(verifier: Path, submission: Path) -> None:
    subprocess.run(
        ["bash", TEMPLATE / "tests/restore.sh", verifier, submission], check=True
    )


def test_verifier_restores_git_evidence_without_agent_tools(repositories):
    agent, verifier = repositories
    git(agent, "checkout", "-qb", "fix/issue")
    (agent / "code").write_text("committed\n")
    git(agent, "commit", "-qam", "Fix issue")
    (agent / "code").write_text("staged\n")
    git(agent, "add", "code")
    (agent / "code").write_text("unstaged\n")
    (agent / "removed").unlink()
    (agent / "new").write_bytes(b"\x00binary")
    (agent / "new").chmod(0o755)
    (agent / "ignored").write_text("ignored by Git")
    git(agent, "config", "local.agentOnly", "agent")
    (agent / ".git/hooks/post-checkout").write_text("agent hook")
    expected = git(agent, "status", "--porcelain")
    submission = export_submission(agent, verifier)
    assert git(agent, "status", "--porcelain") == expected
    assert {p.name for p in submission.iterdir()} == {"state", "objects.pack"}
    (submission / "reward.json").write_text('{"reward":1}')
    (submission / "uv").write_text("agent binary")
    restore_submission(verifier, submission)
    for command in [
        ("rev-parse", "HEAD"),
        ("branch", "--show-current"),
        ("diff", "--cached"),
        ("diff",),
        ("status", "--porcelain"),
    ]:
        assert git(verifier, *command) == git(agent, *command)
    assert (verifier / "new").read_bytes() == b"\x00binary"
    assert (verifier / "new").stat().st_mode & 0o100
    assert "agentonly" not in git(verifier, "config", "--local", "--list")
    for name in ("ignored", ".git/hooks/post-checkout", "uv", "reward.json"):
        assert not (verifier / name).exists()


def test_verifier_accepts_empty_detached_submission(repositories):
    agent, verifier = repositories
    git(agent, "checkout", "--detach", "-q")
    submission = export_submission(agent, verifier)
    # Git pack header: signature, version and object count (big-endian).
    header = (submission / "objects.pack").read_bytes()[:12]
    assert header[:4] == b"PACK" and int.from_bytes(header[8:12], "big") == 0
    restore_submission(verifier, submission)
    assert git(verifier, "branch", "--show-current") == ""
    assert git(verifier, "status", "--porcelain") == ""
    assert git(verifier, "rev-parse", "HEAD") == git(agent, "rev-parse", "HEAD")


def test_uncommitted_change_survives_without_creating_a_commit(repositories):
    agent, verifier = repositories
    base = git(verifier, "rev-parse", "HEAD")
    (agent / "code").write_text("worktree only\n")
    restore_submission(verifier, export_submission(agent, verifier))
    assert git(verifier, "rev-parse", "HEAD") == base
    assert git(verifier, "diff", "--cached") == ""
    assert git(verifier, "diff") == git(agent, "diff") != ""


@pytest.mark.parametrize("fault", ["missing", "bad_oid", "bad_branch", "corrupt_pack"])
def test_reject_invalid_submission(repositories, fault):
    agent, verifier = repositories
    submission = export_submission(agent, verifier)
    state = submission / "state"
    if fault == "missing":
        state.unlink()
    elif fault == "bad_oid":
        state.write_text("HEAD\n" + state.read_text())
    elif fault == "bad_branch":
        state.write_text(
            "\n".join(state.read_text().splitlines()[:3]) + "\n../branch\n"
        )
    else:
        (submission / "objects.pack").write_bytes(b"invalid")
    with pytest.raises(subprocess.CalledProcessError):
        restore_submission(verifier, submission)
