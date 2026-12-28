"""Native CLI entry point for the paired run. Read the private registry via stdin."""
import json
import runpy
import sys

from geb.pipeline import common
from geb.scaffold import codex

upstream_command = codex.build_codex_command


def aligned_command(**kwargs):
    command = upstream_command(**kwargs)
    flag = "codex exec --json "
    if command.count(flag) != 1:
        raise ValueError("Inspect the upstream Codex command before continuing")
    return command.replace(flag, flag + "--enable unified_exec -c web_search=disabled ")


def main():
    registry = json.load(sys.stdin)["models"]
    provider = common.resolve_provider(registry, "gpt-5-mini", "codex")
    if (set(registry) != {"gpt-5-mini"} or provider["id"] != "gpt-5-mini"
            or provider["base_url"] != "https://app.ppapi.ai/v1"
            or provider["wire_api"] != "responses" or not provider["api_key"]
            or provider["context_window"] != 400000):
        raise ValueError("Unexpected provider configuration")
    # Install these before geb.cli imports the solve and judge pipelines.
    common.load_models = lambda project_root: registry
    codex.build_codex_command = aligned_command
    runpy.run_module("geb.cli", run_name="__main__")


if __name__ == "__main__":
    main()
