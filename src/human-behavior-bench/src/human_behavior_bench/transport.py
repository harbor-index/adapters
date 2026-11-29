"""OpenAI-compatible chat transport shared by the local Kaggle bridge and Harbor."""
import json
import os
from pathlib import Path
from urllib.request import Request, urlopen
from types import SimpleNamespace


class StructuredChat:
    def __init__(self, model, log: Path):
        if not model:
            raise ValueError("Specify the exact provider model ID")
        self.model = model
        self.url = os.environ["HBB_BASE_URL"].rstrip("/") + "/chat/completions"
        self.token = os.environ["HBB_API_KEY"]
        self.log = log

    def prompt(self, prompt, *, schema, temperature, seed, extra_api_params):
        response_format = {
            "type": "json_schema",
            "json_schema": {
                "name": schema.__name__,
                "strict": True,
                "schema": {
                    "type": "object",
                    "properties": {"values": {"type": "array", "items": {"type": "number"}}},
                    "required": ["values"],
                    "additionalProperties": False,
                },
            },
        }
        settings = dict(extra_api_params)
        if self.model == "gpt-5.4-mini-2026-03-17":
            settings["max_completion_tokens"] = settings.pop("max_tokens")
            settings["reasoning_effort"] = "low"
        else:
            settings.update(temperature=temperature, seed=seed)
        body = dict(model=self.model, messages=[{"role": "user", "content": prompt}],
                    response_format=response_format, **settings)
        request = Request(self.url, data=json.dumps(body).encode(), headers={
            "Content-Type": "application/json", "Authorization": f"Bearer {self.token}"})
        with urlopen(request, timeout=90) as response:
            completion = json.load(response)
        with self.log.open("a") as out:
            print(json.dumps({"endpoint": self.url, "request": body, "response": completion}), file=out)
        content = completion["choices"][0]["message"].get("content")
        try:
            result = json.loads(content)
        except (TypeError, ValueError):
            result = None
        return SimpleNamespace(values=result.get("values") if isinstance(result, dict) else None)
