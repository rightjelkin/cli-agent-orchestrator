"""CAO provider for the third-party GigaChat-Cli."""

import hashlib
import importlib.util
import json
import shlex
import shutil
import sys
from pathlib import Path

from cli_agent_orchestrator.backends.registry import get_backend
from cli_agent_orchestrator.constants import CAO_HOME_DIR
from cli_agent_orchestrator.models.agent_profile import AgentProfile
from cli_agent_orchestrator.models.terminal import TerminalStatus
from cli_agent_orchestrator.providers.base import BaseProvider, OutputExtractionRejected
from cli_agent_orchestrator.utils.agent_profiles import load_agent_profile
from cli_agent_orchestrator.utils.private_files import private_directory, write_exclusive
from cli_agent_orchestrator.utils.terminal import wait_for_shell, wait_until_status


class GigaChatCliProvider(BaseProvider):
    """Run the read-only JSON mode via a persistent terminal bridge."""

    BINARY_NAME = "gigachat"

    def __init__(
        self,
        terminal_id: str,
        session_name: str,
        window_name: str,
        agent_profile: str | None,
        allowed_tools: list[str] | None = None,
        model: str | None = None,
    ) -> None:
        super().__init__(terminal_id, session_name, window_name, allowed_tools)
        self._agent_profile = agent_profile
        self._model = model
        key = hashlib.sha256(terminal_id.encode()).hexdigest()
        self._directory = CAO_HOME_DIR / "tmp" / "gigachat" / key
        self._last_dispatched_turn = -1

    @classmethod
    def honors_model(
        cls,
        agent_profile: str | None,
        profile: AgentProfile | None,
        requested_model: str | None,
    ) -> bool:
        return True

    @property
    def paste_enter_count(self) -> int:
        return 1

    @property
    def allow_raw_transcript_fallback(self) -> bool:
        return False

    @property
    def assume_processing_on_dispatch(self) -> bool:
        return True

    async def initialize(self) -> bool:
        binary = shutil.which(self.BINARY_NAME)
        if not binary:
            raise RuntimeError("gigachat not found on the CAO server PATH. Install gigachat-cli.")
        if importlib.util.find_spec("prompt_toolkit") is None:
            raise RuntimeError("Install CAO with the gigachat extra to launch this provider.")

        profile = load_agent_profile(self._agent_profile) if self._agent_profile else None
        settings = {
            "binary": str(Path(binary).absolute()),
            "model": self._model or (profile.model if profile else None),
            "instructions": (profile.system_prompt or "") if profile else "",
        }

        if not await wait_for_shell(self.terminal_id, timeout=10.0):
            raise TimeoutError("Shell initialization timed out before GigaChat launch")

        self._directory.parent.parent.mkdir(parents=True, exist_ok=True)
        private_directory(self._directory.parent)
        private_directory(self._directory)
        config = self._directory / "config.json"
        write_exclusive(config, json.dumps(settings).encode("utf-8"), [])
        command = shlex.join(
            [
                sys.executable,
                "-u",
                "-m",
                "cli_agent_orchestrator.providers.gigachat_bridge",
                str(config),
            ]
        )
        get_backend().send_keys(self.session_name, self.window_name, command)
        if not await wait_until_status(self.terminal_id, {TerminalStatus.IDLE}, timeout=15.0):
            raise TimeoutError("GigaChat bridge initialization timed out")
        return True

    def _read_state(self) -> tuple[int, TerminalStatus, str]:
        try:
            state = json.loads((self._directory / "state.json").read_text(encoding="utf-8"))
            return int(state["turn"]), TerminalStatus(state["status"]), state["result"]
        except (OSError, KeyError, TypeError, ValueError):
            return -1, TerminalStatus.UNKNOWN, ""

    def mark_input_received(self) -> None:
        super().mark_input_received()
        self._last_dispatched_turn = self._read_state()[0]

    def mark_redelivery_received(self) -> None:
        # Keep the original turn boundary when CAO retries a dropped paste.
        super().mark_input_received()

    def get_status(self, buffer: str) -> TerminalStatus:
        turn, status, _ = self._read_state()
        if status != TerminalStatus.ERROR and 0 <= turn <= self._last_dispatched_turn:
            return TerminalStatus.PROCESSING
        return status

    def extract_last_message_from_script(self, script_output: str) -> str:
        turn, status, result = self._read_state()
        if status != TerminalStatus.COMPLETED or turn <= self._last_dispatched_turn or not result:
            raise OutputExtractionRejected("GigaChat has no successful result for the current turn")
        return result

    def exit_cli(self) -> str:
        return "/exit"

    def cleanup(self) -> None:
        if self._directory.exists():
            shutil.rmtree(self._directory)
