import asyncio
import hashlib
import json
from datetime import datetime
from unittest.mock import AsyncMock, Mock

import pytest

pytest.importorskip("harbor")
openai = pytest.importorskip("openai")


@pytest.mark.parametrize("finish", ["stop", "content_filter", "error"])
def test_offline_request(monkeypatch, tmp_path, finish):
    from harbor.models.agent.context import AgentContext
    from openai.types.chat import ChatCompletion

    from mindedit_bench import agent

    model = "test/vision-2026-01-01"
    question = "Which object?\n\nA. café\nB. sofa"
    files = {
        "/app/view1.jpg": b"first",
        "/app/view2.jpg": b"second",
        "/app/view3.jpg": b"third",
        "/app/question.txt": question.encode(),
    }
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
                    "message": {"role": "assistant", "content": " B\n"},
                }
            ],
            usage={"prompt_tokens": 99, "completion_tokens": 2, "total_tokens": 101},
        )

    monkeypatch.setattr(agent, "AsyncOpenAI", client)
    worker = agent.MindEditAgent(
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
        assert uploads == {"/app/answer.txt": b" B\n"}
        assert (context.n_input_tokens, context.n_output_tokens) == (99, 2)
        assert context.metadata["response"] == " B\n"
        assert context.metadata["served_model"] == "served-snapshot"
    else:
        with pytest.raises(RuntimeError, match="MindEdit request failed"):
            asyncio.run(run)
        assert not uploads

    create.assert_awaited_once()
    config = client.call_args.kwargs
    assert config["timeout"] == 300 and config["max_retries"] == 3
    payload = create.await_args.kwargs
    assert payload["model"] == model
    assert payload["max_tokens"] == 2048 and payload["temperature"] == 0
    system, user = payload["messages"]
    assert system == {"role": "system", "content": agent.SYSTEM_PROMPT}
    assert user["content"] == [
        *(
            {
                "type": "image_url",
                "image_url": {"detail": "auto", "url": "data:image/jpeg;base64," + b64},
            }
            for b64 in ("Zmlyc3Q=", "c2Vjb25k", "dGhpcmQ=")
        ),
        {"type": "text", "text": question},
    ]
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
    assert all(s not in raw for s in ["sensitive-key", "base64", "Zmlyc3Q=", question])
    assert datetime.fromisoformat(
        context.metadata["started_at"]
    ) <= datetime.fromisoformat(context.metadata["finished_at"])
