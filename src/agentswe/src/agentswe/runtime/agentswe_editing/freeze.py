from __future__ import annotations

import json
import time

from . import paths

POLL_SEC = 5.0


def main() -> None:
    """[[verifier.collect]] hook, after Harbor's agent phase and the main service have stopped: the Builder session
    ends, and upstream's one-stop goes on as after its Builder trial (session evidence, freeze, held-out cases,
    finalizer). Returns once the formal unit has exited."""
    paths.SESSION_ENDED.write_text(json.dumps({"ended_at": time.time()}) + "\n", encoding="utf-8")
    while not paths.UNIT_EXIT.exists():
        time.sleep(POLL_SEC)
    print(paths.UNIT_EXIT.read_text(encoding="utf-8").strip())


if __name__ == "__main__":
    main()
