from pathlib import Path

IMAGE_PATH = "/app/image.png"
ANSWER_PATH = "/app/answer.txt"
# evaluate.py's command-line defaults.
CHOICE_PROMPT = "choice_reasoning_tagged"
DIRECT_PROMPT = "direct_reasoning_tagged"

# The original text, then the only sentence the adapter adds: where the image and the reply file are.
TEMPLATE_PATH = Path(__file__).parent / "task-template" / "instruction.md"
_TEXT_SLOT = "{original_text}"


def original_prompt(evaluate, record: dict) -> tuple[dict, str]:
    """The prompt spec and user text the original evaluate.py sends for a question."""
    prompt_specs = evaluate._prepare_prompt_specs(CHOICE_PROMPT, DIRECT_PROMPT)
    return evaluate.resolve_prompt_for_item(record, prompt_specs, False)


def _frame() -> tuple[str, str]:
    template = TEMPLATE_PATH.read_text(encoding="utf-8")
    head, tail = template.split(_TEXT_SLOT)
    return head, tail.replace("{image_path}", IMAGE_PATH).replace("{answer_path}", ANSWER_PATH)


def render_instruction(original_text: str) -> str:
    head, tail = _frame()
    return head + original_text + tail


def split_instruction(instruction: str) -> str:
    """Return the original user text that render_instruction placed in an instruction."""
    head, tail = _frame()
    if not (instruction.startswith(head) and instruction.endswith(tail)):
        raise ValueError("The instruction does not have the layout this adapter generates.")
    return instruction[len(head) : len(instruction) - len(tail)]
