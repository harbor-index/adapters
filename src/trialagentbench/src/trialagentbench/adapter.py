"""Generate Harbor tasks for TrialAgentBench's TrialEval benchmark.

One Harbor task is written per TrialEval task of the headline panel: 84 trials with their raw
records. The other 336 TrialEval tasks are the same trials under four reduced evidence views,
two of them with a plan target that the grader here does not score; they are not generated.
Everything that is TrialAgentBench's own (the participant files as the agent sees them, the
prompt, the grading key record, the reference quantities) is produced by TrialAgentBench's
code at a pinned commit, through ``upstream_bridge.py``; this module selects tasks and renders
the task template.
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import zipfile
from collections.abc import Iterable
from pathlib import Path

from huggingface_hub import snapshot_download

TEMPLATE_DIR = Path(__file__).resolve().parent / "task-template"
BRIDGE_SCRIPT = Path(__file__).resolve().parent / "upstream_bridge.py"

UPSTREAM_REPOSITORY = "https://github.com/BradSegal/TrialAgentBench"
UPSTREAM_COMMIT = "1a0ce5e343a1937566d7de3d1472c1945b333655"
# SHA-256 of GitHub's archive of the pinned commit (archive/<commit>.tar.gz), which the task images install from.
UPSTREAM_ARCHIVE_SHA256 = (
    "f22067051d5b30bbf2a90376a309a82f9904a3b19ca17f624c3d4a446cffae1d"
)
DATA_REPOSITORY = "BradSegal/TrialAgentBench"
DATA_REVISION = "v1.1.1"
# The commit of DATA_REVISION; downloads are pinned to it.
DATA_COMMIT = "b8780d1ab3a1853872ebdfa33f1fab420122512d"
DATA_URL = f"https://huggingface.co/datasets/{DATA_REPOSITORY}/resolve/{DATA_REVISION}"
# The small files every run reads (about 6 MB). The replay bank's archive of each task is
# fetched when its task is written.
INDEX_FILES = (
    "full/release-set-manifest.json",
    "full/trialeval-evaluator.assets.json",
    "full/trialeval-participant.assets.json",
    "main/headline-tasks.csv",
    "fixed-analyses/fixed_analysis_rows.csv",
    "replay-bank/manifest.json",
    "replay-bank/records.jsonl",
)
SPLITS = ("headline", "parity")
# The parity subset (--split parity). The 84 headline tasks are 21 design cells of four tasks
# each. With the cells sorted by the names of their design family, effect measure and cell
# reference, these are one task from each of nine cells: first the first cell of every family
# (seven), then, in the individually randomised family, the first cell of each effect measure
# those leave out (two), so every family and all four effect measures are in it. Within a cell
# the task is the one whose effect state (favourable, near null, unfavourable) had been taken
# least often in a walk of all 21 cells in that order; ties go to the state named first, then
# to the lowest id.
PARITY_TASK_IDS = (
    "te_c7a873428efe858fae1b",
    "te_b55abd0952f5f0821e2f",
    "te_36dad22fb1e251c368d1",
    "te_786d3b0321e061edfeed",
    "te_5908cf1c2fae81bae293",
    "te_c0099bc899e8c4c8ab9a",
    "te_9bcfc91d2ca342f2c488",
    "te_55f247b225f35b83cc96",
    "te_c8131120832c7422e564",
)
# Fresh executions one verification may run: 2 at submission, 2 at grading, 30 replays; a
# timed-out grading run or replay is rerun once. Each may take the release time limit.
VERIFIER_EXECUTIONS = 2 + 2 * (2 + 30)
SESSION_STARTUP_ALLOWANCE_SECONDS = 60.0
# test.sh stops the grader this long before the verifier's time limit, so that the reward of a
# stopped grader is written and collected before the verifier itself is stopped.
GRADER_STOP_MARGIN_SECONDS = 600.0


class AdapterError(Exception):
    """A run that cannot be done, reported in one line: a bad request, a failed download or export."""


def sha256_file(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def release_files(*names: str) -> Path:
    """Fetch files of the pinned dataset into the Hugging Face cache; return its snapshot folder."""
    try:
        return Path(
            snapshot_download(
                DATA_REPOSITORY,
                repo_type="dataset",
                revision=DATA_COMMIT,
                allow_patterns=list(names),
            )
        )
    except Exception as error:
        # The hub's own errors and, once its retries are spent, those of its HTTP client.
        raise AdapterError(
            f"cannot fetch {DATA_REPOSITORY} at {DATA_REVISION} from Hugging Face: "
            f"{type(error).__name__}: {str(error)!r}"
        ) from error


def dataset_sha256(payloads: Iterable[bytes]) -> str:
    """Digest a dataset's ``data/`` files as the oracle script does: by their contents alone.

    Paths and repeats are left out because upstream stages some files at two paths of the
    workspace (for example ``data/standards.zip`` and ``data/raw/standards.zip``), while the
    replay bank stores each file once.
    """
    contents = sorted({hashlib.sha256(payload).hexdigest() for payload in payloads})
    return hashlib.sha256("\n".join(contents).encode("ascii")).hexdigest()


def toml_string(value: str) -> str:
    """Return ``value`` as a TOML basic string (JSON string escaping is a subset of TOML's)."""
    return json.dumps(value, ensure_ascii=False)


def render(text: str, values: dict[str, str]) -> str:
    """Replace ``{key}`` tokens of the task template; other braces are left alone."""
    for key, value in values.items():
        text = text.replace("{" + key + "}", value)
    return text


def translate_system_prompt(
    prompt: str, *, agent_minutes: int, scratch_entries: int, scratch_megabytes: int
) -> str:
    """Translate upstream's TrialEval system prompt for an agent that works in a shell.

    Upstream's agent calls tools (``execute_code``, ``check_analysis``, ``submit_response``) in a
    turn-limited loop; a Harbor agent has a shell and a time limit. Exactly five passages are
    changed and each must occur once, so a different upstream prompt fails here instead of being
    translated wrongly. Everything else is upstream's text. The README lists the five changes
    ("Prompt changes" under "Notes & Caveats").
    """
    changes: tuple[tuple[str, str], ...] = (
        (
            re.escape(
                "in a persistent session started in the task workspace, with no network; each execution may use"
            ),
            "from a shell in the task workspace, /workspace; each run of your saved script has no network and may use",
        ),
        (
            re.escape(
                "R file connections do not persist across executions; reopen files within each call. "
                "After an R timeout, objects and settings revert to the last completed execution; "
                "rerun setup from the timed-out call.\n"
            ),
            "",
        ),
        (
            re.escape(
                "Submit the Markdown report with submit_response, or save it in scratch/ and call "
                "submit_response_file. Your saved script is rerun at submission; if it fails or omits a "
                "result, fix it, or resubmit with accept_incomplete=true."
            ),
            (
                "Before you submit, run `check-analysis` (`check-analysis --language r` for scratch/analysis.R): "
                "it reruns the saved analysis script twice in a fresh session, as happens at submission, and "
                "reports whether it reproduces and covers every current target; a reproduced result is written "
                "to scratch/estimates.csv. It does not judge accuracy or submit anything. "
                "Keep scratch/ free of symbolic links, hard links and special files and within "
                f"{scratch_entries:,} files and folders and {scratch_megabytes:,} MiB in total: check-analysis "
                "reports a scratch/ that is not, and at submission nothing in such a scratch/ is graded.\n"
                "Submit the Markdown report by writing /workspace/response.json, the arguments of submit_response "
                'as one JSON object: {"content": "<the Markdown report>"}. Your saved script is rerun at '
                'submission; if it fails or omits a result, fix it, or add "accept_incomplete": true.'
            ),
        ),
        (
            (
                r"You have \d+ turns total\. Analysis tools are available only during [^\n]*"
                r"you cannot run code or modify files then\.\n"
            ),
            (
                f"You have {agent_minutes} minutes of agent time in total. Save your analysis script, run "
                "check-analysis and write /workspace/response.json before it runs out.\n"
            ),
        ),
        (
            (
                r"The task ends if an interactive execution exceeds the memory limit or the turns or agent "
                r"time run out; a report not yet submitted is then recorded as missing\. [^\n]*"
                r"so print compact summaries\.\n"
            ),
            "The task ends when the agent time runs out; a report not yet submitted is then recorded as missing.\n",
        ),
    )
    for pattern, replacement in changes:
        prompt, count = re.subn(pattern, lambda _match, text=replacement: text, prompt)
        if count != 1:
            raise ValueError(
                f"upstream system prompt no longer matches the translated passage: {pattern!r}"
            )
    return prompt


class TrialAgentBenchAdapter:
    """Write TrialAgentBench TrialEval tasks in Harbor's task format."""

    def __init__(
        self,
        output_dir: Path,
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        *,
        split: str = "headline",
        participant_dir: Path | None = None,
    ) -> None:
        if limit is not None and limit < 0:
            raise AdapterError(f"--limit cannot be negative: {limit}")
        self.output_dir = Path(output_dir)
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = task_ids
        self.split = split
        self.participant_dir = participant_dir
        self.data = release_files(*INDEX_FILES)

    # -- selection ---------------------------------------------------------------------------

    def selected_task_ids(self) -> list[str]:
        """Return the tasks to generate: the split, narrowed by ``task_ids``, then ``limit``."""
        if self.split == "parity":
            available = list(PARITY_TASK_IDS)
        else:
            panel = self.data / "main" / "headline-tasks.csv"
            with panel.open(newline="", encoding="utf-8") as handle:
                available = [
                    row["task_id"]
                    for row in csv.DictReader(handle)
                    if row["benchmark"] == "trialeval"
                ]
        if self.task_ids is not None:
            unknown = sorted(set(self.task_ids) - set(available))
            if unknown:
                raise AdapterError(
                    f"--task-ids: not TrialEval tasks of the {self.split} split: {unknown}"
                )
            available = [task_id for task_id in available if task_id in self.task_ids]
        return available if self.limit is None else available[: self.limit]

    # -- upstream ----------------------------------------------------------------------------

    def _export_from_upstream(self, task_ids: list[str], work: Path) -> Path:
        """Run ``upstream_bridge.py`` under the pinned upstream packages and return its output."""
        source = f"git+{UPSTREAM_REPOSITORY}@{UPSTREAM_COMMIT}"
        out = work / "upstream"
        # --no-project keeps this adapter's own package out of the bridge's environment;
        # upstream supports Python 3.11 and 3.12.
        command = [
            "uv",
            "run",
            "--no-project",
            "--python",
            "3.12",
            "--with",
            f"trial-agent-bench @ {source}",
            "--with",
            f"trialagentbench-verifier @ {source}#subdirectory=verifier",
            "--with",
            f"clinical-data-tables @ {source}#subdirectory=clinical-data",
            "python",
            str(BRIDGE_SCRIPT),
            *(
                ["--participant-dir", str(self.participant_dir)]
                if self.participant_dir
                else []
            ),
            str(self.data),
            str(out),
            *task_ids,
        ]
        # Upstream's loaders read their asset cache and download address from these two variables.
        env = {**os.environ, "TRIALAGENTBENCH_ASSET_BASE_URL": f"{DATA_URL}/full"}
        env.setdefault(
            "TRIALAGENTBENCH_CACHE_DIR", str(Path.home() / ".cache" / "trialagentbench")
        )
        try:
            status = subprocess.run(command, check=False, env=env).returncode
        except OSError as error:
            raise AdapterError(f"cannot run uv: {error}") from error
        if status:  # the export has printed why
            raise AdapterError(
                f"the export through upstream's code failed (exit status {status})"
            )
        return out

    # -- the oracle --------------------------------------------------------------------------

    def _oracle(self, meta: dict, workspace: Path, archive: Path) -> dict[str, str]:
        """Return the oracle script's tables: the reference route's report per dataset digest."""
        task_id, primary = meta["task_id"], meta["primary_target_id"]
        ratio = {
            row["target_id"]
            for row in meta["targets"]
            if row["effect_measure"] == "rate_ratio"
        }
        answered = [
            row["comparison"]
            for row in meta["references"]
            if row["comparison"] is not None
        ]
        # Where the reference route gave no report on a replay, the oracle reports the mean of its
        # reports on the task's other replays, which must not be worse than the reference's error.
        pooled = [statistics.fmean(column) for column in zip(*answered, strict=True)]
        # The bank's archive holds <task>/<replay index>/data/<file> for every replay dataset.
        replay_files: dict[int, list[bytes]] = {}
        with zipfile.ZipFile(archive) as bank:
            for info in bank.infolist():
                parts = Path(info.filename).parts
                if (
                    not info.is_dir()
                    and len(parts) >= 4
                    and parts[0] == task_id
                    and parts[2] == "data"
                ):
                    replay_files.setdefault(int(parts[1]), []).append(bank.read(info))
        reports: dict[str, list[float]] = {}
        for row in meta["references"]:
            report = row["comparison"]
            if report is None:
                error = abs(pooled[0] - row["truth"]) / meta["scale"]
                if error > meta["reference_error"]:
                    raise ValueError(
                        f"{task_id}: the pooled reference report is worse than the reference"
                    )
                report = pooled
            digest = dataset_sha256(replay_files[row["replay_index"]])
            if digest in reports:
                raise ValueError(f"{task_id}: two replay datasets have the same data")
            reports[digest] = report
        original = dataset_sha256(
            path.read_bytes()
            for path in (workspace / "data").rglob("*")
            if path.is_file()
        )
        if original in reports:
            raise ValueError(
                f"{task_id}: the original dataset is also a replay dataset"
            )
        credited_by_target = {
            row["target_id"]: row["credited"] for row in meta["targets"]
        }
        defaults = {}
        for target_id in meta["reported_target_ids"]:
            credited = credited_by_target.get(target_id)
            if credited is None:
                defaults[target_id] = (
                    pooled if target_id == primary else [0.0, -1.0, 1.0]
                )
            else:
                defaults[target_id] = (
                    [math.log(value) for value in credited]
                    if target_id in ratio
                    else credited
                )
        return {
            "ratio_targets": repr(sorted(ratio)),
            "replay_reports": json.dumps(reports, indent=4, sort_keys=True),
            "default_reports": json.dumps(defaults, indent=4, sort_keys=True),
            "primary_target!r": repr(primary),
        }

    # -- rendering ---------------------------------------------------------------------------

    def _write_task(self, exported: Path, destination: Path) -> None:
        meta = json.loads((exported / "meta.json").read_text(encoding="utf-8"))
        task_id = meta["task_id"]
        bank = self.data / "replay-bank"
        archive = bank / "tasks" / f"{task_id}.zip"
        limits = meta["limits"]
        agent_timeout = float(meta["wall_time_limit_seconds"])
        verifier_timeout = VERIFIER_EXECUTIONS * (
            float(limits["timeout_seconds"]) + SESSION_STARTUP_ALLOWANCE_SECONDS
        )
        values = {
            "task_id": task_id,
            "context": meta["context"],
            "context_lower": meta["context"].lower(),
            "description": toml_string(meta["title"]),
            "effect_measure": meta["effect_measure"],
            "upstream_commit": UPSTREAM_COMMIT,
            "upstream_archive_sha256": UPSTREAM_ARCHIVE_SHA256,
            "data_revision": DATA_REVISION,
            "agent_timeout_sec": repr(agent_timeout),
            "verifier_timeout_sec": repr(verifier_timeout),
            "grader_timeout_sec": str(
                int(verifier_timeout - GRADER_STOP_MARGIN_SECONDS)
            ),
            "cpus": str(int(limits["cpu_count"])),
            "memory_mb": str(int(limits["memory_mb"])),
            "bank_url": f"{DATA_URL}/replay-bank",
            "bank_manifest_sha256": sha256_file(bank / "manifest.json"),
            "bank_records_sha256": sha256_file(bank / "records.jsonl"),
            "bank_task_sha256": sha256_file(archive),
        }

        def copy_template(
            relative: str, target: Path, extra: dict[str, str] | None = None
        ) -> None:
            template = (TEMPLATE_DIR / relative).read_text(encoding="utf-8")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(
                render(template, {**values, **(extra or {})}), encoding="utf-8"
            )
            shutil.copymode(TEMPLATE_DIR / relative, target)

        instruction = translate_system_prompt(
            meta["system_prompt"],
            agent_minutes=round(agent_timeout / 60),
            scratch_entries=int(limits["workspace_file_count"]),
            scratch_megabytes=int(limits["workspace_mb"]),
        )
        # Upstream's two texts are put in last, so nothing in them is rendered; the template ends the file.
        copy_template(
            "instruction.md",
            destination / "instruction.md",
            {
                "instruction": instruction.rstrip("\n")
                + "\n\n"
                + meta["visible_context"].rstrip("\n")
            },
        )

        environment = destination / "environment"
        copy_template("environment/Dockerfile", environment / "Dockerfile")
        for name in ("check_analysis.py", "docker.py", "prune_upstream.py"):
            shutil.copyfile(TEMPLATE_DIR / "environment" / name, environment / name)
        shutil.copytree(exported / "workspace", environment / "workspace")
        public = {
            key: meta[key] for key in ("task_id", "target_ids", "evidence_artifacts")
        }
        (environment / "task.json").write_text(
            json.dumps(public, indent=1, sort_keys=True) + "\n", encoding="utf-8"
        )

        tests = destination / "tests"
        copy_template("tests/Dockerfile", tests / "Dockerfile")
        copy_template("tests/test.sh", tests / "test.sh")
        for name in ("verify.py", "reward.py"):
            shutil.copyfile(TEMPLATE_DIR / "tests" / name, tests / name)
        shutil.copyfile(TEMPLATE_DIR / "environment/docker.py", tests / "docker.py")
        shutil.copytree(exported / "participant", tests / "participant")
        shutil.copyfile(
            exported / "grading_key_record.json", tests / "grading_key_record.json"
        )
        config = {
            "task_id": task_id,
            "target_ids": meta["target_ids"],
            "evidence_artifacts": meta["evidence_artifacts"],
            "replay_bank_manifest_sha256": values["bank_manifest_sha256"],
            "worst_fixed_analysis_error": meta["worst_fixed_analysis_error"],
        }
        (tests / "task_config.json").write_text(
            json.dumps(config, indent=1, sort_keys=True) + "\n", encoding="utf-8"
        )

        solution = destination / "solution"
        copy_template("solution/solve.sh", solution / "solve.sh")
        copy_template("solution/report.md", solution / "report.md")
        copy_template(
            "solution/analysis.py",
            solution / "analysis.py",
            self._oracle(meta, exported / "workspace", archive),
        )
        # Last, and whole at once: a folder without task.toml is no task, to Harbor or to the
        # next run.
        copy_template("task.toml", destination / "task.toml.part")
        (destination / "task.toml.part").replace(destination / "task.toml")

    def run(self) -> None:
        """Write one Harbor task directory per selected TrialEval task under ``self.output_dir``."""
        task_ids = self.selected_task_ids()
        pending = [
            task_id
            for task_id in task_ids
            if self.overwrite or not (self.output_dir / task_id / "task.toml").exists()
        ]
        # The participant slices come from the same export, also for tasks that exist already.
        exported_ids = task_ids if self.participant_dir else pending
        if exported_ids:
            if pending:
                release_files(
                    *(f"replay-bank/tasks/{task_id}.zip" for task_id in pending)
                )
            with tempfile.TemporaryDirectory(prefix="trialagentbench-adapter-") as work:
                exported = self._export_from_upstream(exported_ids, Path(work))
                for task_id in pending:
                    destination = self.output_dir / task_id
                    if destination.exists():
                        (destination / "task.toml").unlink(missing_ok=True)
                        shutil.rmtree(destination)
                    self._write_task(exported / task_id, destination)
        kept = len(task_ids) - len(pending)
        print(
            f"TrialAgentBench: wrote {len(pending)} task(s) to {self.output_dir}"
            + (f", kept {kept} existing (pass --overwrite to replace)" if kept else ""),
            file=sys.stderr,
        )
