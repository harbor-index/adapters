"""Host-side Harbor adapter for the shared four-tool loop."""

import json
import shlex
from pathlib import Path
from tempfile import TemporaryDirectory

from harbor.agents.base import BaseAgent

from .parity import ToolRejected, run_episode

# The transport is fixed. Calculations run in a separate, networkless container.
_REQUEST = """
import json, runpy, sys
request = runpy.run_path("/usr/local/bin/wwb")["request"]
print(json.dumps(request(*json.loads(sys.argv[1]))))
"""


class FourTools(BaseAgent):
    @staticmethod
    def name():
        return "whatworkedbench-four-tools"

    def version(self):
        return "0.1.5"

    async def setup(self, environment):
        """The task already includes the broker client."""

    async def run(self, instruction, environment, context):
        if not self.model_name:
            raise ValueError("FourTools requires a model (-m)")
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "messages.json"
            await environment.download_file("/workspace/messages.json", path)
            messages = json.loads(path.read_bytes())

        async def dispatch(action, payload):
            args = json.dumps([action, payload], allow_nan=False)
            command = shlex.join(["python", "-I", "-c", _REQUEST, args])
            reply = await environment.exec(command=command, user="scientist")
            if reply.return_code:
                error = (reply.stderr or reply.stdout or "").strip()
                if error.startswith('{"error":'):
                    raise ToolRejected(json.loads(error)["error"])
                raise RuntimeError(f"Measurement service failed: {error[:256]}")
            return json.loads(reply.stdout)

        report = await run_episode(self.model_name, messages, dispatch)
        context.metadata = report
        context.n_input_tokens = report.get("n_input_tokens")
        context.n_output_tokens = report.get("n_output_tokens")
