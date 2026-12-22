"""One bounded, host-side Gemini terminal loop shared by both harnesses."""
import hashlib
import json
import os
from pathlib import Path
import shlex

import httpx

MODEL = "gemini-3.8-flash"
DEFAULT_STEPS = 48
MAX_HISTORY_CHARS = 36000
SYSTEM = """Solve the task in /workspace. Return one bash script per turn in the JSON command field. No tools are available.
Each script runs in a fresh shell in /workspace, with a 90 second limit.
Read and edit the files with shell commands. Use heredocs for multiline edits.
Only the first and last 4000 characters of long outputs are returned.
Use at most three initial exploration scripts. Combine related reads in one command.
Start implementing by turn four. Work on one requirement at a time. Test and commit
completed work before moving on. Never change grading tests or expected results.
Older command/output pairs may be removed. Keep notes in /tmp if needed.
Reserve the final few turns for tests and commits. Set command to DONE when finished.
You have at most {steps} turns."""


async def solve(instruction, execute, logs):
    steps = int(os.environ.get("LOOPSBENCH_GEMINI_STEPS", DEFAULT_STEPS))
    if not 1 <= steps <= 128:
        raise ValueError("LOOPSBENCH_GEMINI_STEPS must be between 1 and 128")
    system = SYSTEM.format(steps=steps)
    logs = Path(logs)
    logs.mkdir(parents=True, exist_ok=True)
    messages = [{"role": "user", "parts": [{"text": instruction}]}]
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent"
    counts = [0, 0]
    with (logs / "gemini.jsonl").open("w") as log:
        def record(**data):
            print(json.dumps(data), file=log, flush=True)

        record(model=MODEL, max_steps=steps, system_sha256=hashlib.sha256(system.encode()).hexdigest(),
               prompt_sha256=hashlib.sha256(instruction.encode()).hexdigest())
        async with httpx.AsyncClient(timeout=120, trust_env=False) as client:
            for step in range(steps):
                response = await client.post(url, headers={"x-goog-api-key": os.environ["GEMINI_API_KEY"]},
                    json={"systemInstruction": {"parts": [{"text": system}]}, "contents": list(messages),
                          "generationConfig": {
                              "maxOutputTokens": 8192, "responseMimeType": "application/json",
                              "responseSchema": {"type": "OBJECT", "required": ["command"],
                                                 "properties": {"command": {"type": "STRING"}}},
                          }})
                response.raise_for_status()
                data = response.json()
                usage = data["usageMetadata"]
                counts[0] += usage["promptTokenCount"]
                counts[1] += usage["totalTokenCount"] - usage["promptTokenCount"]
                candidate = data["candidates"][0]
                parts = candidate.get("content", {}).get("parts", [])
                raw = "".join(p.get("text", "") for p in parts if not p.get("thought")).strip()
                command = json.loads(raw)["command"] if raw and candidate["finishReason"] == "STOP" else ""
                record(step=step + 1, usage=usage, command=command, finish=candidate["finishReason"])
                if not command or candidate["finishReason"] != "STOP":
                    raise ValueError(f"Incomplete Gemini command: {candidate['finishReason']}")
                if command == "DONE":
                    break
                messages.append(candidate["content"])
                if command.startswith("```") and command.endswith("```"):
                    command = command.partition("\n")[2][:-3]
                output = await execute("cd /workspace && timeout -k 5 90 bash -c " + shlex.quote(command))
                if len(output) > 8000:
                    output = output[:4000] + "\n...\n" + output[-4000:]
                record(output=output)
                left = steps - step - 1
                reminder = f"Turn {step+2}/{steps}. {left} turns left including this one."
                if left <= 4:
                    reminder += " Finish your edits, verify and commit now."
                elif step >= 2:
                    reminder += " Implement the next change now. Avoid repeated exploration."
                messages.append({"role": "user", "parts": [{"text": output}, {"text": reminder}]})
                # Keep the task and newest exchange intact, including thought signatures.
                while len(messages) > 3 and sum(
                    len(part.get("text", "")) for m in messages[1:] for part in m["parts"]
                ) > MAX_HISTORY_CHARS:
                    del messages[1:3]
        record(stop="done" if command == "DONE" else "turn_limit", turns=step + 1)
    return counts
