"""Run with the pinned *upstream* Python environment, on staged task paths."""
from pathlib import Path
import json
import sys
import shlex
from unittest.mock import Mock
from loopsbench.agents.codex.codex_agent import CodexAgent
from loopsbench.agents.mini_swe_agent.mini_swe_agent import MiniSweAgent
from loopsbench.terminal.tmux_session import TmuxSession
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from loopsbench.agents.agent_name import AgentName
from loopsbench.handlers.trial_handler import Task
from loopsbench.harness.harness import Harness
from loopsbench.harness.instruction_composer import compose_instruction

if __name__ == "__main__":
    mode = "codex"
    if sys.argv[1:2] == ["--gemini"]:
        mode = "gemini"
        sys.argv.pop(1)
    elif sys.argv[1:2] == ["--mini-swe-agent"]:
        mode = "mini-swe-agent"
        sys.argv.pop(1)
    harness = object.__new__(Harness)
    prompts = []
    with TemporaryDirectory() as tmp:
        for name in sys.argv[1:]:
            directory = Path(name)
            handler = SimpleNamespace(task_dir=directory, trial_paths=SimpleNamespace(
                requirement_patches_path=Path(tmp) / "fresh-trial"))
            task = Task.from_yaml(directory / "task.yaml")
            agent_name = {
                "gemini": None,
                "codex": AgentName.CODEX,
                "mini-swe-agent": AgentName.MINI_SWE_AGENT,
            }[mode]
            base = compose_instruction(task.instruction, agent_name)
            prompt = harness._build_progress_instruction(base, harness._progress_state(handler))
            if mode in ("codex", "mini-swe-agent"):
                # Keep the real TmuxSession key normalization and sentinel logic.
                # Intercept only the final container invocation and wait.
                session = object.__new__(TmuxSession)
                session._session_name = "agent-1"
                session._commands_path = None
                session._exec = Mock()
                session._wait_for_sentinel = Mock()
                if mode == "codex":
                    CodexAgent.perform_task(object.__new__(CodexAgent), prompt, session)
                else:
                    agent = object.__new__(MiniSweAgent)
                    agent._model_name = "gemini/gemini-3.8-flash"
                    MiniSweAgent.perform_task(agent, prompt, session)
                tmux = shlex.split(session._exec.call_args.args[0])
                if tmux[:4] != ["tmux", "send-keys", "-t", "agent-1"] or tmux[5:] != ["Enter"]:
                    raise ValueError("Unexpected upstream tmux invocation")
                argv = shlex.split(tmux[4])
                if mode == "codex":
                    prompt = argv[argv.index("-o") + 2]
                else:
                    prompt = argv[argv.index("-t") + 1]
            prompts.append(prompt)
    print(json.dumps(prompts))
