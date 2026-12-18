import json
from pathlib import Path

from harbor.agents.base import BaseAgent
from harbor.agents.capabilities import AgentCapabilities
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext

from .errors import RuntimeRequestError
from .gateway import ClinicGateway

WRONG_DIAGNOSIS = "Common cold"
IN_FLIGHT_QUESTION = "What brings you in today?"


class WrongDiagnosisAgent(BaseAgent):
    capabilities = AgentCapabilities(mcp_servers=True)

    def __init__(
        self,
        logs_dir: Path,
        model_name: str | None = None,
        clinic_url: str = "http://clinic:8000",
        python: str = "python3",
        diagnosis: str = WRONG_DIAGNOSIS,
        **kwargs,
    ):
        super().__init__(logs_dir=logs_dir, model_name=model_name, **kwargs)
        self.clinic_url = clinic_url
        self.python = python
        self.diagnosis = diagnosis

    @staticmethod
    def name() -> str:
        return "agentclinic-wrong-diagnosis"

    def version(self) -> str:
        return "1.0.0"

    async def setup(self, environment: BaseEnvironment) -> None:
        return None

    async def run(self, instruction: str, environment: BaseEnvironment, context: AgentContext) -> None:
        status, reply = await ClinicGateway(environment, self.clinic_url, self.python).post(
            "submit_diagnosis", self.diagnosis
        )
        if status != "submitted":
            raise RuntimeRequestError(
                f"the clinic did not accept the control diagnosis (status {status}): {reply[:200]}"
            )
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        (self.logs_dir / "control.json").write_text(json.dumps({"submitted": self.diagnosis, "reply": reply}, indent=2))


class InFlightExitAgent(BaseAgent):
    capabilities = AgentCapabilities(mcp_servers=True)

    def __init__(
        self,
        logs_dir: Path,
        model_name: str | None = None,
        clinic_url: str = "http://clinic:8000",
        python: str = "python3",
        question: str = IN_FLIGHT_QUESTION,
        settle_sec: float = 1.0,
        **kwargs,
    ):
        super().__init__(logs_dir=logs_dir, model_name=model_name, **kwargs)
        self.clinic_url = clinic_url
        self.python = python
        self.question = question
        self.settle_sec = float(settle_sec)

    @staticmethod
    def name() -> str:
        return "agentclinic-in-flight-exit"

    def version(self) -> str:
        return "1.0.0"

    async def setup(self, environment: BaseEnvironment) -> None:
        return None

    async def run(self, instruction: str, environment: BaseEnvironment, context: AgentContext) -> None:
        request = ClinicGateway(environment, self.clinic_url, self.python).command("ask_patient", self.question)
        result = await environment.exec(
            f"nohup {request} >/dev/null 2>&1 & sleep {self.settle_sec}", timeout_sec=int(self.settle_sec) + 60
        )
        if result.return_code != 0:
            raise RuntimeRequestError(f"could not start the background request: {(result.stderr or '')[:200]}")
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        (self.logs_dir / "control.json").write_text(
            json.dumps({"started_in_background": self.question, "exited_after_sec": self.settle_sec}, indent=2)
        )


class ScriptedMessagesAgent(BaseAgent):
    capabilities = AgentCapabilities(mcp_servers=True)

    def __init__(
        self,
        logs_dir: Path,
        model_name: str | None = None,
        clinic_url: str = "http://clinic:8000",
        python: str = "python3",
        messages: str | list[str] = "[]",
        flood_chars: int = 0,
        **kwargs,
    ):
        super().__init__(logs_dir=logs_dir, model_name=model_name, **kwargs)
        self.clinic_url = clinic_url
        self.python = python
        parsed = json.loads(messages) if isinstance(messages, str) else list(messages)
        flood = ["\U0001d538" * int(flood_chars)] if int(flood_chars) > 0 else []
        self.messages = flood + [str(message) for message in parsed]

    @staticmethod
    def name() -> str:
        return "agentclinic-scripted-messages"

    def version(self) -> str:
        return "1.0.0"

    async def setup(self, environment: BaseEnvironment) -> None:
        return None

    async def run(self, instruction: str, environment: BaseEnvironment, context: AgentContext) -> None:
        gateway = ClinicGateway(environment, self.clinic_url, self.python)
        sent = []
        for message in self.messages:
            status, reply = await gateway.post("ask_patient", message)
            sent.append(
                {
                    "characters": len(message),
                    "bytes": len(message.encode("utf-8")),
                    "status": status,
                    "reply": reply[:500],
                }
            )
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        (self.logs_dir / "control.json").write_text(json.dumps({"sent": sent}, indent=2))
