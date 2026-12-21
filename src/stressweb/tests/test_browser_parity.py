"""Check controller-facing actions and the one-request policy snapshot offline."""
import importlib.util
import json
import sys
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from stressweb.adapter import PACKAGE

ENVIRONMENT = PACKAGE / "task-template/environment"
URL = "http://localhost:3000"


def load(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def validate():
    # Minimal excerpts of the published action schema. Its keyboard and
    # viewport ranges are narrower than the upstream Playwright controller.
    optional = {"optional": True}
    required = {"optional": False}
    specs = {
        "CLICK": {
            "selector": {**optional, "type": str},
            "x": {**optional, "type": float, "range": [0, 1920]},
            "y": {**optional, "type": float, "range": [0, 1080]},
        },
        "NAVIGATE": {"url": {**required, "type": str}},
        "PRESS": {"key": {**required, "type": str, "range": ["a", "Enter"]}},
        "SCROLL": {"amount": {**optional, "type": int}},
        "WAIT": {"time": {**optional, "type": float, "range": [0, 60]}},
    }
    actions = [{"action_type": kind, "parameters": fields} for kind, fields in specs.items()]
    with patch.dict(sys.modules, {"web_actions": SimpleNamespace(ACTION_SPACE=actions)}):
        return load(ENVIRONMENT / "browser/action_input.py").validate_action


@pytest.mark.parametrize("key", ["A", "Space", "Control+b"])
def test_playwright_key_strings_are_forwarded_unchanged(validate, key):
    action = {"action_type": "PRESS", "parameters": {"key": key, "extra": 1}}
    assert validate(action, URL) == {"action_type": "PRESS", "parameters": {"key": key}}


def test_click_selector_and_coordinates(validate):
    params = {"selector": "button", "x": None, "y": None, "irrelevant": "ignored"}
    assert validate({"action_type": "CLICK", "parameters": params}, URL)["parameters"] == {
        "selector": "button"
    }
    offscreen = {"action_type": "CLICK", "parameters": {"x": -1.5, "y": 1160}}
    assert validate(offscreen, URL) == offscreen


@pytest.mark.parametrize(("kind", "params"), [
    ("PRESS", {"key": 42}),
    ("CLICK", {"x": float("inf"), "y": 10}),
    ("CLICK", {"selector": "css=button >> unknown=label"}),
    ("NAVIGATE", {"url": "https://example.org/"}),
    ("NAVIGATE", {"url": "http://localhost:8765/"}),
    ("SCROLL", {"amount": "1"}),
    ("SCROLL", {"amount": None}),
    ("WAIT", {"time": 61}),
])
def test_safety_constraints_still_apply(validate, kind, params):
    with pytest.raises(ValueError):
        validate({"action_type": kind, "parameters": params}, URL)


@pytest.mark.parametrize(("args", "path"), [([], "/snapshot"), (["--refresh"], "/snapshot/refresh")])
def test_snapshot_is_one_json_request(args, path, capsys):
    cli = load(ENVIRONMENT / "browser_cli.py")
    frame = {"page_info": {"url": URL}, "dom": "page", "screenshot": "YQ==", "steps": 1}
    with patch.object(cli, "request", return_value=frame) as send, patch.object(
        sys, "argv", ["browser", "snapshot", *args]
    ):
        cli.main()
    send.assert_called_once_with(path)
    assert json.loads(capsys.readouterr().out) == frame
