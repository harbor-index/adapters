import asyncio
import base64
import hashlib
import json
from datetime import datetime
from io import BytesIO
from unittest.mock import AsyncMock, Mock

import pytest
from PIL import Image

pytest.importorskip("harbor")
openai = pytest.importorskip("openai")


@pytest.mark.parametrize("finish", ["stop", "content_filter", "error"])
def test_offline_request(monkeypatch, tmp_path, finish):
    from harbor.models.agent.context import AgentContext
    from openai.types.chat import ChatCompletion

    from ssi_bench import agent

    model = "test/vision-2026-01-01"
    question = "Rank the highlighted areas in ascending order."
    files = {"/app/view_count.txt": b"6", "/app/question.txt": question.encode()}
    for i in range(1, 7):
        buf = BytesIO()
        Image.new("RGB", (640, 320), (i * 40, 50, 60)).save(buf, format="JPEG")
        files[f"/app/view{i}.jpg"] = buf.getvalue()
    env = AsyncMock()
    env.download_file.side_effect = lambda src, dst: dst.write_bytes(files[src])
    uploads = {}

    def upload(src, dst):
        uploads[dst] = src.read_bytes()

    env.upload_file.side_effect = upload
    client = Mock(return_value=AsyncMock())
    create = client.return_value.__aenter__.return_value.chat.completions.create
    if finish == "error":
        create.side_effect = openai.OpenAIError("sensitive-key")
    else:
        create.return_value = ChatCompletion(
            id="offline",
            created=0,
            object="chat.completion",
            model="served-snapshot",
            choices=[
                {
                    "index": 0,
                    "finish_reason": finish,
                    "message": {"role": "assistant", "content": " [1,2,3]\n"},
                }
            ],
            usage={"prompt_tokens": 99, "completion_tokens": 2, "total_tokens": 101},
        )

    monkeypatch.setattr(agent, "AsyncOpenAI", client)
    worker = agent.SSIAgent(
        logs_dir=tmp_path,
        model_name=model,
        skip_model_parsing=True,
        extra_env={
            "OPENAI_API_KEY": "sensitive-key",
            "OPENAI_BASE_URL": "https://offline.invalid/v1",
        },
    )
    context = AgentContext()
    asyncio.run(worker.setup(env))
    run = worker.run("Do not include this CLI instruction", env, context)
    if finish == "stop":
        asyncio.run(run)
        assert uploads == {"/app/answer.txt": b"[1,2,3]"}
        assert (context.n_input_tokens, context.n_output_tokens) == (99, 2)
        assert context.metadata["response"] == "[1,2,3]"
        assert context.metadata["served_model"] == "served-snapshot"
    else:
        with pytest.raises(RuntimeError, match="SSI request failed"):
            asyncio.run(run)
        assert not uploads

    create.assert_awaited_once()
    config = client.call_args.kwargs
    assert config["timeout"] == 300 and config["max_retries"] == 3
    payload = create.await_args.kwargs
    assert payload["model"] == model
    assert payload["max_tokens"] == 2048 and payload["temperature"] == 0
    assert payload["n"] == 1
    [user] = payload["messages"]
    assert user["role"] == "user"
    *images, text = user["content"]
    assert text == {"type": "text", "text": question}
    assert len(images) == 6
    for i, item in enumerate(images, 1):
        assert item["image_url"]["detail"] == "low"
        data = base64.b64decode(item["image_url"]["url"].split(",", 1)[1])
        with Image.open(BytesIO(data)) as im:
            assert im.size == (512, 256)
            assert im.getpixel((1, 1))[0] == pytest.approx(i * 40, abs=4)
    encoded = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    assert (
        context.metadata["payload_sha256"]
        == hashlib.sha256(encoded.encode()).hexdigest()
    )
    assert context.metadata["failed_call"] == (finish != "stop")
    raw = (tmp_path / "request.json").read_text()
    assert json.loads(raw) == context.metadata
    assert all(s not in raw for s in ["sensitive-key", "base64", question])
    assert datetime.fromisoformat(
        context.metadata["started_at"]
    ) <= datetime.fromisoformat(context.metadata["finished_at"])
