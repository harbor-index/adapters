"""Codex 0.167.0 integration for Harbor's separate submission boundary."""

import asyncio

from harbor.agents.installed.base import NonZeroAgentExitCodeError
from harbor.agents.installed.codex import Codex, filter_jsonl_events


class CodexInvalidEncryptedContentError(NonZeroAgentExitCodeError):
    """The predictor rejected encrypted content in the Codex session."""


class PhySciBenchCodex(Codex):
    """Only a successful Codex process can submit a response to grading."""

    def _classify_exec_error(self, command, result):
        if "codex exec" in command:
            errors = filter_jsonl_events(
                result.stdout, lambda event: event.get("type") in {"turn.failed", "error"}
            )
            if "invalid_encrypted_content" in errors or "invalid_encrypted_content" in (result.stderr or ""):
                return CodexInvalidEncryptedContentError(
                    "Predictor rejected encrypted content (invalid_encrypted_content)."
                )
        return super()._classify_exec_error(command, result)

    async def run(self, instruction, environment, context):
        try:
            await super().run(instruction, environment, context)
        except (asyncio.CancelledError, NonZeroAgentExitCodeError) as exc:
            # Harbor can collect artifacts after an Agent timeout or nonzero
            # exit. Retire the workspace before collection. A surviving process
            # can still hold the old directory, so unlinking only the response
            # would let it create a new one under the artifact path.
            result = await environment.exec(
                command=(
                    "cd / && retired=$(mktemp -d /tmp/unfinished.XXXXXXXX) "
                    "&& mv -- /workspace \"$retired/workspace\" "
                    "&& install -d -m 0555 /workspace"
                ),
                user="root",
                timeout_sec=10,
            )
            if result.return_code != 0:
                raise RuntimeError("Failed to retire the unsubmitted Codex workspace.")
            if isinstance(exc, CodexInvalidEncryptedContentError):
                raise
            if isinstance(exc, NonZeroAgentExitCodeError):
                raise RuntimeError("Codex execution failed before an answer could be submitted.") from exc
            raise
