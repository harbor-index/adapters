import hashlib
import json
import os


def load_config(model):
    from models import ModelConfig

    path = os.getenv("RAILBOUND_CONFIG")
    if not path:
        raise ValueError(
            "Set RAILBOUND_CONFIG to a dated Chat Completions configuration"
        )
    config = ModelConfig.load(path)
    if config.provider != "openai_compatible" or not config.supports_images:
        raise ValueError(
            "Railbound receipts require multimodal OpenAI Chat Completions"
        )
    if not model or model.removeprefix("openai/") != config.api_model:
        raise ValueError("Harbor model must match RAILBOUND_CONFIG api_model")
    return config


def save_receipt(response, path):
    request = response.request
    (message,) = request["messages"]
    text, image = message["content"]
    if (
        message["role"] != "user"
        or text["type"] != "text"
        or request.get("tools")
        or not image["image_url"]["url"].startswith("data:image/png;base64,")
    ):
        raise ValueError("Expected a single tool-free prompt and PNG")
    digest = hashlib.sha256(json.dumps(request, sort_keys=True).encode()).hexdigest()
    data = {
        "request_sha256": digest,
        "model": response.raw.get("model"),
        "id": response.raw.get("id"),
        "finish": response.finish_reason,
        "usage": response.usage,
        "elapsed": response.elapsed_seconds,
        "text": response.text,
    }
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf8")
    print(path.parent.name, data["model"], data["finish"], flush=True)
