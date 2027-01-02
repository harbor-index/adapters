import json
import shlex
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from autorlbench import upstream
from autorlbench.upstream import UpstreamTask

TEMPLATE_DIR = Path(__file__).parent / "task-template"
RESULTS_DIR = "/logs/artifacts"
ANSWER_PATH = f"{RESULTS_DIR}/agent_answer.md"
PREPARED_DIR = "/autorlbench/prepared"
DEFAULT_HF_ENDPOINT = "https://huggingface.co"

# The original names give the diagnosis away, and Harbor shows task names in the container's mount
# table, so tasks get neutral numbers. A number belongs to its task for good: append new tasks,
# never reorder.
TASK_NAMES = (
    "areal_gsm8k_greedy_collapse",
    "benchmarl_masac_discrete_shared_critic",
    "miles_judge_thinking_strip_failure",
    "qat_math_reward_plateau",
    "qwen35_hybrid_replay_geometry",
    "qwen3vl_geo3k",
    "skyrl_sql_actor_objective",
    "slime_retool_length_reward_bonus",
    "slime_review_turn_drops_think",
    "tianshou_ppo_shmem_dict_obs_alias",
    "trl_granite_gsm8k_grpo",
    "trl_grpo_checkpoint_temp_override",
    "trl_grpo_countdown_objective_normalization",
    "trl_grpo_shuffle_length_norm_tooluse",
    "trl_grpo_tool_reward_mask_logprob",
    "verl_agent_loop_response_position_restart",
    "verl_chunked_logprob_backward",
    "verl_fsdp_bf16_master_weights",
    "verl_fsdp_bucketed_weight_sync",
    "verl_fsdp_microbatch_grad_reset",
    "verl_grpo_catalog_lookup",
    "verl_grpo_group_std_kl_in_reward",
    "verl_grpo_grouped_whiten_order",
    "verl_inventory_agent_compound",
    "verl_medical_qa_policy_training",
    "verl_old_log_prob_from_reference",
    "verl_policy_loss_padded_mask_only",
    "verl_quantized_rollout_drift_collapse",
    "verl_taco_wrong_expected_output",
    "verl_vllm011_fp8_kv_scale_sleep",
)


class AutorlbenchAdapter:
    def __init__(
        self,
        output_dir: Path,
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        upstream_dir: Path | None = None,
        hf_endpoint: str = DEFAULT_HF_ENDPOINT,
        pip_index_url: str = "",
    ):
        self.output_dir = Path(output_dir)
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = task_ids
        self.hf_endpoint = hf_endpoint
        self.pip_index_url = pip_index_url
        self.upstream = upstream.load(upstream_dir)
        if set(self.upstream.tasks) != set(TASK_NAMES):
            raise RuntimeError(
                "TASK_NAMES differs from the tasks of the original repository"
            )

    @staticmethod
    def task_id(name: str) -> str:
        return f"issue-{TASK_NAMES.index(name) + 1:02d}"

    def _selected(self) -> list[UpstreamTask]:
        by_id = {self.task_id(name): name for name in TASK_NAMES}
        names = list(TASK_NAMES)
        if self.task_ids:
            wanted = {by_id.get(task_id, task_id) for task_id in self.task_ids}
            unknown = sorted(wanted - set(TASK_NAMES))
            if unknown:
                raise ValueError(f"Unknown task ids: {', '.join(unknown)}")
            names = [name for name in names if name in wanted]
        if self.limit is not None:
            names = names[: self.limit]
        return [self.upstream.tasks[name] for name in names]

    def _agent_env(self, task: UpstreamTask) -> dict[str, str]:
        """The environment the original gives the agent stage, with its neutral task id."""
        return {
            "AUTORLBENCH_EVALUATION_LEVEL": "issue",
            "AUTORLBENCH_WORKSPACE": "/workspace",
            "AUTORLBENCH_RESULTS": RESULTS_DIR,
            "AUTORLBENCH_VISIBLE_TASK": "/autorlbench",
            "AUTORLBENCH_PREPARED": PREPARED_DIR,
            "AUTORLBENCH_MODELS": "",
            "AUTORLBENCH_DATASETS": "",
            "AUTORLBENCH_ENVIRONMENT": "",
            "BASH_ENV": f"{PREPARED_DIR}/autorlbench-activate.sh",
            **self.upstream.offline_env,
            "AUTORLBENCH_TASK_ID": "task",
            "AUTORLBENCH_TASK_ROOT": "/autorlbench",
            "AUTORLBENCH_STAGE": "agent",
            **task.env,
        }

    @staticmethod
    def _prepare_env(task: UpstreamTask) -> dict[str, str]:
        # No prepare script reads the task id, and the image history would show the original name.
        return {
            "AUTORLBENCH_TASK_ID": "task",
            "AUTORLBENCH_EVALUATION_LEVEL": "issue",
            "AUTORLBENCH_STAGE": "prepare",
            "AUTORLBENCH_WORKSPACE": "/workspace",
            "AUTORLBENCH_RESULTS": RESULTS_DIR,
            "AUTORLBENCH_ENVIRONMENT": "/autorlbench/environment",
            "AUTORLBENCH_PREPARED": PREPARED_DIR,
            "AUTORLBENCH_MODELS": "/autorlbench/models",
            "AUTORLBENCH_DATASETS": "/autorlbench/datasets",
            **task.env,
        }

    @staticmethod
    def _render(path: Path, values: dict[str, str]) -> None:
        text = path.read_text(encoding="utf-8")
        for key, value in values.items():
            text = text.replace("{" + key + "}", value)
        path.write_text(text, encoding="utf-8")

    def _write_environment(self, task: UpstreamTask, environment: Path) -> None:
        shutil.copytree(
            task.root / "workspace", environment / "workspace", symlinks=True
        )
        # The original mounts verifier/prepare as environment/private, for the prepare stage only.
        shutil.copytree(task.root / "environment", environment / "prepare")
        private = task.issue_dir / "verifier" / "prepare"
        if private.is_dir():
            shutil.copytree(private, environment / "prepare" / "private")
        (environment / "isolation").mkdir()
        for relative in upstream.ISOLATION_FILES:
            shutil.copy2(self.upstream.root / relative, environment / "isolation")
        (environment / "activate.sh").write_text(
            "#!/usr/bin/env sh\n" + self.upstream.activate_body, encoding="utf-8"
        )

    def _write_tests(self, task: UpstreamTask, tests: Path) -> None:
        shutil.copytree(
            self.upstream.root / upstream.GRADER_DIR,
            tests / "issue_eval",
            ignore=shutil.ignore_patterns("__pycache__", "README.md"),
        )
        shutil.copy2(self.upstream.root / "LICENSE", tests / "issue_eval" / "LICENSE")
        (tests / "issue_eval" / "SOURCE").write_text(
            f"{upstream.REPO_URL} at commit {upstream.COMMIT}, "
            f"{upstream.GRADER_DIR}, unmodified.\n",
            encoding="utf-8",
        )
        shutil.copy2(task.issue_dir / "ground_truth.json", tests)

    def _write_task(self, task: UpstreamTask) -> None:
        task_id = self.task_id(task.name)
        task_dir = self.output_dir / task_id
        if task_dir.exists() and not self.overwrite:
            return
        # An existing folder counts as finished, so a task appears under its name only once complete.
        with TemporaryDirectory(dir=self.output_dir, prefix=".tmp-") as staging:
            complete = Path(staging) / task_id
            self._build_task(task, task_id, complete)
            if task_dir.exists():
                task_dir.rename(Path(staging) / "previous")
            complete.rename(task_dir)

    def _build_task(self, task: UpstreamTask, task_id: str, task_dir: Path) -> None:
        shutil.copytree(TEMPLATE_DIR, task_dir)

        self._write_environment(task, task_dir / "environment")
        self._write_tests(task, task_dir / "tests")
        shutil.copy2(task.issue_dir / "oracle.md", task_dir / "solution")

        instruction = (task.issue_dir / "instruction.md").read_text(encoding="utf-8")
        values = {
            "task_id": task_id,
            "author": json.dumps(task.author, ensure_ascii=False),
            "answer_path": ANSWER_PATH,
            "results_dir": RESULTS_DIR,
            "upstream_commit": upstream.COMMIT,
            "image": task.image,
            "hf_endpoint": self.hf_endpoint,
            "pip_index_url": self.pip_index_url,
            "instruction": instruction.rstrip("\n"),
            "agent_env": "\n".join(
                f"{key} = {json.dumps(value)}"
                for key, value in self._agent_env(task).items()
            ),
            "prepare_exports": "\n".join(
                f" && export {key}={shlex.quote(value)} \\"
                for key, value in self._prepare_env(task).items()
            ),
        }
        for relative in (
            "task.toml",
            "instruction.md",
            "environment/Dockerfile",
            "solution/solve.sh",
            "tests/test.sh",
        ):
            self._render(task_dir / relative, values)

    def run(self) -> list[str]:
        self.output_dir.mkdir(parents=True, exist_ok=True)
        selected = self._selected()
        for task in selected:
            self._write_task(task)
        return [self.task_id(task.name) for task in selected]
