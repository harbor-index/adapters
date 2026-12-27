"""Verify both entry paths offline, without model credentials or network calls."""

import asyncio
import json
import os
import sys
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from braillebench.agent import BrailleAgent
from braillebench.vision import MODEL, PROMPT, transcribe


async def test_one(task, work, prediction):
    photo = (task / "environment/image.png").read_bytes()
    requests = []

    def respond(req, timeout):
        requests.append(req.data)
        assert json.loads(req.data)["tools"] == []
        assert json.loads(req.data)["input"][0]["content"][0]["text"] == PROMPT
        return BytesIO(
            json.dumps(
                {
                    "model": MODEL,
                    "status": "completed",
                    "output": [
                        {
                            "type": "message",
                            "content": [
                                {
                                    "type": "output_text",
                                    "text": "  " + prediction + "\r\n",
                                }
                            ],
                        }
                    ],
                }
            ).encode()
        )

    class Environment:
        async def download_file(self, source, dest):
            assert source == "/workspace/image.png"
            Path(dest).write_bytes(photo)

        async def upload_file(self, source, dest):
            assert dest == "/logs/artifacts/answer.txt"
            self.answer = Path(source).read_bytes()

    env = Environment()
    with (
        patch.dict(os.environ, OPENAI_API_KEY="offline-test"),
        patch("braillebench.vision.urlopen", respond),
    ):
        original = transcribe(photo, work / "original")
        agent = BrailleAgent(logs_dir=work / "agent", model_name="openai/" + MODEL)
        await agent.setup(env)
        await agent.run((task / "instruction.md").read_text(), env, None)
    assert len(requests) == 2 and requests[0] == requests[1]
    assert env.answer == original.encode() == prediction.encode()


async def check():
    tasks = sorted(Path(sys.argv[1]).glob("grade-2-*"))
    assert len(tasks) == 44
    bundle = Path(sys.argv[2]) if len(sys.argv) == 3 else None
    if bundle is not None:
        n = json.loads((bundle / "summary.json").read_bytes())["n"]
        assert n >= 2
    with TemporaryDirectory() as tmp:
        count = 0
        for task in tasks:
            answers = ["Ab C!"]
            if bundle is not None:
                logs = [
                    bundle / f"{side}_parity/trial{i}/{task.name}.json"
                    for side in ("original", "harbor")
                    for i in range(1, n + 1)
                ]
                assert set(logs) == set(
                    bundle.glob(f"*_parity/trial*/{task.name}.json")
                )
                answers = [json.loads(f.read_bytes())["transcription"] for f in logs]
            for answer in answers:
                await test_one(task, Path(tmp) / task.name, answer)
                count += 1
    print(
        f"{count} byte-identical request/answer pairs; mocked transport; zero real API calls."
    )


if __name__ == "__main__":
    asyncio.run(check())
