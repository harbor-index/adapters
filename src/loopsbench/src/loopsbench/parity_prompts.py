"""Run with the pinned *upstream* Python environment, on staged task paths."""
from pathlib import Path
import json
import sys
import shlex
from unittest.mock import Mock
from loopsbench.agents.codex.codex_agent import CodexAgent
from loopsbench.terminal.tmux_session import TmuxSession
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from loopsbench.agents.agent_name import AgentName
from loopsbench.handlers.trial_handler import Task
from loopsbench.harness.harness import Harness
from loopsbench.harness.instruction_composer import compose_instruction

if __name__ == "__main__":
    gemini = sys.argv[1] == "--gemini"
    if gemini:
        sys.argv.pop(1)
    harness = object.__new__(Harness)
    prompts = []
    with TemporaryDirectory() as tmp:
        for name in sys.argv[1:]:
            directory = Path(name)
            handler = SimpleNamespace(task_dir=directory, trial_paths=SimpleNamespace(
                requirement_patches_path=Path(tmp) / "fresh-trial"))
            task = Task.from_yaml(directory / "task.yaml")
            base = compose_instruction(task.instruction, None if gemini else AgentName.CODEX)
            prompt = harness._build_progress_instruction(base, harness._progress_state(handler))
            if not gemini:
                # Keep the real TmuxSession key normalization and sentinel logic.
                # Intercept only the final container invocation and wait.
                session = object.__new__(TmuxSession)
                session._session_name = "agent-1"
                session._commands_path = None
                session._exec = Mock()
                session._wait_for_sentinel = Mock()
                CodexAgent.perform_task(object.__new__(CodexAgent), prompt, session)
                tmux = shlex.split(session._exec.call_args.args[0])
                if tmux[:4] != ["tmux", "send-keys", "-t", "agent-1"] or tmux[5:] != ["Enter"]:
                    raise ValueError("Unexpected upstream tmux invocation")
                argv = shlex.split(tmux[4])
                prompt = argv[argv.index("-o") + 2]
            prompts.append(prompt)
    print(json.dumps(prompts))
