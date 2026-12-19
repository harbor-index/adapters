"""File submission for the pinned upstream AdsBench taskset, run outside Harbor."""

import json
from types import SimpleNamespace

import verifiers.v1 as vf

from adsbench import AdsBenchConfig, AdsBenchTask, AdsBenchTaskset

__all__ = ["FileTaskset"]

# Run in the solver's workdir. Only transfer the answer, never the grading key.
# Encode the entire UTF-8 string for transport so duplicate keys survive.
READ_ANSWER = """
import errno, json, os, stat
answer = ""
try:
    fd = os.open("answer.json", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
except OSError as exc:
    if exc.errno not in (errno.ENOENT, errno.ELOOP, errno.EISDIR, errno.ENXIO):
        raise
else:
    with os.fdopen(fd, "rb") as stream:
        if stat.S_ISREG(os.fstat(fd).st_mode):
            data = stream.read(65537)
            if len(data) <= 65536:
                try:
                    answer = data.decode("utf-8")
                except UnicodeDecodeError:
                    pass
print(json.dumps(answer))
"""


class FileTask(AdsBenchTask):
    async def finalize(self, trace: vf.Trace, runtime: vf.Runtime) -> None:
        result = await runtime.run(["python3", "-I", "-S", "-c", READ_ANSWER], {})
        if result.exit_code:
            raise RuntimeError(f"Could not collect answer.json: {result.stderr}")
        trace.info["answer_file"] = json.loads(result.stdout)

    def _grade_trace(self, trace: vf.Trace) -> dict:
        # The upstream scorer reads last_reply and writes info. Preserve the real
        # transcript and use the collected string for both reward and metrics.
        submission = SimpleNamespace(
            last_reply=trace.info["answer_file"], info=trace.info
        )
        try:
            return super()._grade_trace(submission)
        except RecursionError:
            # Match the Harbor verifier's handling of excessively nested JSON.
            submission.last_reply = ""
            return super()._grade_trace(submission)

    async def validate(self, trace: vf.Trace, runtime: vf.Runtime) -> bool:
        # The upstream model-free validation hook injects a synthetic gold reply.
        trace.info["answer_file"] = json.dumps(self.data.expected, ensure_ascii=False)
        return await super().validate(trace, runtime)


class FileTaskset(vf.Taskset[FileTask, AdsBenchConfig]):
    def load(self) -> list[FileTask]:
        cfg = self.config
        if (
            cfg.split,
            cfg.mode,
            cfg.enforce_offline,
            cfg.task.scoring_mode,
            cfg.task.strip_thinking_tags,
        ) != ("test", "workspace_files", True, "strict", False):
            raise ValueError("Use the offline v1.3 test split with strict file scoring")
        tasks = []
        for task in AdsBenchTaskset(cfg).load():
            prompt = task.data.prompt + (
                "\n\nSave the same JSON object you return as your final response to "
                "`/workspace/answer.json`. Only this file is graded.\n"
            )
            tasks.append(
                FileTask(task.data.model_copy(update={"prompt": prompt}), task.config)
            )
        return tasks
