from pathlib import Path

RESPONSE_PATH = "/app/response.md"
# The only sentence the adapter adds to the original prompt.
ANSWER_INSTRUCTION = f"Write your complete response, in the output format above, to the file `{RESPONSE_PATH}`."

TEMPLATE_PATH = Path(__file__).parent / "task-template" / "instruction.md"
_USER_SLOT = "{user_prompt}"


def _frame(system_prompt: str) -> tuple[str, str]:
    template = TEMPLATE_PATH.read_text(encoding="utf-8")
    head, tail = template.split(_USER_SLOT)
    return (
        head.replace("{system_prompt}", system_prompt),
        tail.replace("{answer_instruction}", ANSWER_INSTRUCTION),
    )


def render_instruction(system_prompt: str, user_prompt: str) -> str:
    head, tail = _frame(system_prompt)
    return head + user_prompt + tail


def split_instruction(instruction: str, system_prompt: str) -> str:
    """Return the original user prompt that render_instruction placed in an instruction."""
    head, tail = _frame(system_prompt)
    if not (instruction.startswith(head) and instruction.endswith(tail)):
        raise ValueError(
            "The instruction does not have the layout this adapter generates."
        )
    return instruction[len(head) : len(instruction) - len(tail)]
