"""Development CLI tools; not yet an agent for measuring parity."""
import argparse
import json
from pathlib import Path

from common import controller


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("health")
    shot = commands.add_parser("screenshot")
    shot.add_argument("--output", type=Path, required=True)
    action = commands.add_parser("action")
    action.add_argument("json", help="JSON action in the upstream Linux runtime format")
    for name in ("python", "bash"):
        command = commands.add_parser(name)
        command.add_argument("script", type=Path, help="Local file whose code runs inside the guest")
        command.add_argument("--timeout", type=int, default=30)
    args = parser.parse_args()
    client = controller()
    if args.command == "health":
        result = client.health()
    elif args.command == "screenshot":
        observation = client.observe(include_ui_tree=False)
        if not observation.screenshot_data:
            raise RuntimeError("Empty screenshot")
        args.output.write_bytes(observation.screenshot_data)
        result = {"image": str(args.output), "width": observation.width, "height": observation.height}
    elif args.command == "action":
        result = client.execute_action(json.loads(args.json))
    else:
        run = client.run_python_script if args.command == "python" else client.run_bash_script
        result = run(args.script.read_text(), timeout=args.timeout)
        code = result.get("returncode", result.get("return_code"))
        if code is None or int(code) != 0:
            raise RuntimeError(f"Guest script failed: {result}")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
