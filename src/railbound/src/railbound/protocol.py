"""Separate file transport from the upstream model prompt."""

HEADER = (
    "Harbor I/O: the board is /app/board.png. The runner attaches it to the prompt "
    "and saves the raw reply as /app/answer.txt (UTF-8, at most 1 MiB).\n\n"
)
CLI_HEADER = (
    "Solve this railway-routing puzzle. Inspect /app/board.png and write exactly "
    "one JSON object to /app/answer.txt (UTF-8, at most 1 MiB). "
    "Use only the supplied board and rules.\n\n"
)


def model_prompt(instruction):
    if instruction.startswith(CLI_HEADER):
        raise ValueError("CLI tasks require a CLI agent")
    return instruction.removeprefix(HEADER)
