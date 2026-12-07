"""Interactive CAO pane backed by GigaChat-Cli's one-shot JSON interface."""

import json
import os
import re
import subprocess
import sys
import tempfile
from collections import deque
from pathlib import Path

from cli_agent_orchestrator.models.terminal import TerminalStatus
from cli_agent_orchestrator.utils.env import load_env_vars

HISTORY_TURNS = 3
HISTORY_CHARS_PER_MESSAGE = 4_000
REQUEST_TIMEOUT = 300
_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")


def write_state(path: Path, turn: int, status: TerminalStatus, result: str = "") -> None:
    """Replace the snapshot so readers see one complete status and result."""
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, delete=False
    ) as f:
        temporary = Path(f.name)
        try:
            json.dump(
                {"turn": turn, "status": status.value, "result": result},
                f,
                ensure_ascii=False,
            )
            f.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def format_prompt(instructions: str, history: deque[tuple[str, str]], message: str) -> str:
    # Preserve the native headless review trigger even when adding role and context.
    review = message.split(maxsplit=1)[0] == "/review"
    if review:
        message = message[len("/review") :].lstrip()
    sections = []
    if instructions:
        sections.append(f"Role instructions:\n{instructions}")
    if history:
        transcript = "\n\n".join(
            f"User: {question}\nAssistant: {answer}" for question, answer in history
        )
        sections.append(f"Previous conversation:\n{transcript}")
    if message:
        sections.append(f"Current request:\n{message}" if sections else message)
    body = "\n\n".join(sections)
    return f"/review {body}".rstrip() if review else body


def request(binary: str, model: str | None, prompt: str) -> str:
    environment = os.environ.copy()
    managed = load_env_vars()
    for key in ("GIGACHAT_API_KEY", "GIGACHAT_CA_BUNDLE_FILE"):
        if key in managed:
            environment.setdefault(key, managed[key])
    if not environment.get("GIGACHAT_API_KEY"):
        raise RuntimeError("Set GIGACHAT_API_KEY in the GigaChat pane or in the CAO .env file.")

    command = [binary, "-p", "--output-format", "json"]
    if model:
        command.append(f"--model={model}")
    try:
        completed = subprocess.run(
            command,
            input=prompt,
            capture_output=True,
            encoding="utf-8",
            timeout=REQUEST_TIMEOUT,
            env=environment,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"GigaChat request timed out after {REQUEST_TIMEOUT}s.") from exc
    except (OSError, UnicodeError) as exc:
        raise RuntimeError("Could not run GigaChat-Cli or decode its UTF-8 output.") from exc

    if completed.returncode:
        # CLI diagnostics may contain credential or request details.
        raise RuntimeError(
            f"GigaChat-Cli exited with code {completed.returncode}. "
            "Check authentication and TLS in the standalone CLI."
        )
    try:
        payload = json.loads(completed.stdout)
    except ValueError as exc:
        raise RuntimeError("GigaChat-Cli did not return valid JSON.") from exc
    if (
        isinstance(payload, dict)
        and payload.get("type") == "result"
        and payload.get("is_error") is False
    ):
        answer = payload.get("result")
        if isinstance(answer, str):
            answer = _CONTROL_CHARS.sub("", answer).strip()
            if answer:
                return answer
    raise RuntimeError("GigaChat-Cli did not return a successful non-empty result.")


def main(config: Path) -> None:
    # The optional CAO extra is needed only in the interactive bridge process.
    from prompt_toolkit import PromptSession

    settings = json.loads(config.read_text(encoding="utf-8"))
    state = config.with_name("state.json")
    history: deque[tuple[str, str]] = deque(maxlen=HISTORY_TURNS)
    session: PromptSession[str] = PromptSession()
    turn = 0

    write_state(state, turn, TerminalStatus.IDLE)
    print("GigaChat-Cli | /exit to quit", flush=True)
    try:
        while True:
            try:
                message = session.prompt("gigachat> ").strip()
            except KeyboardInterrupt:
                continue
            if message == "/exit":
                break
            if not message:
                continue
            turn += 1
            write_state(state, turn, TerminalStatus.PROCESSING)
            print("GigaChat is processing…", flush=True)
            try:
                answer = request(
                    settings["binary"],
                    settings["model"],
                    format_prompt(settings["instructions"], history, message),
                )
            except (RuntimeError, KeyboardInterrupt) as exc:
                error = str(exc) or "GigaChat request interrupted."
                write_state(state, turn, TerminalStatus.ERROR)
                print(error, flush=True)
                continue
            history.append(
                (message[-HISTORY_CHARS_PER_MESSAGE:], answer[-HISTORY_CHARS_PER_MESSAGE:])
            )
            write_state(state, turn, TerminalStatus.COMPLETED, result=answer)
            print(answer, flush=True)
    except EOFError:
        pass
    finally:
        write_state(state, turn, TerminalStatus.ERROR)
        print("GigaChat session ended.", flush=True)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
