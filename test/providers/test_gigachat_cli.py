"""Regression tests for the GigaChat JSON and dispatch boundaries."""

import json
import subprocess
from collections import deque

import pytest

from cli_agent_orchestrator.models.terminal import TerminalStatus
from cli_agent_orchestrator.providers import gigachat_bridge, gigachat_cli
from cli_agent_orchestrator.providers.base import OutputExtractionRejected


def test_new_dispatch_never_exposes_previous_result(tmp_path, monkeypatch):
    monkeypatch.setattr(gigachat_cli, "CAO_HOME_DIR", tmp_path)
    provider = gigachat_cli.GigaChatCliProvider("abc12345", "session", "window", None)
    provider._directory.mkdir(parents=True)
    state = provider._directory / "state.json"

    gigachat_bridge.write_state(state, 1, TerminalStatus.COMPLETED, result="first answer")
    assert provider.extract_last_message_from_script("") == "first answer"

    provider.mark_input_received()
    assert provider.get_status("") == TerminalStatus.PROCESSING
    with pytest.raises(OutputExtractionRejected):
        provider.extract_last_message_from_script("first answer")

    gigachat_bridge.write_state(state, 2, TerminalStatus.ERROR)
    assert provider.get_status("") == TerminalStatus.ERROR
    with pytest.raises(OutputExtractionRejected):
        provider.extract_last_message_from_script("first answer")

    gigachat_bridge.write_state(state, 3, TerminalStatus.COMPLETED, result="second answer")
    assert provider.get_status("") == TerminalStatus.COMPLETED
    assert provider.extract_last_message_from_script("truncated pane") == "second answer"
    provider.cleanup()
    assert not state.exists()


def test_native_review_keeps_role_and_multiline_input():
    prompt = gigachat_bridge.format_prompt(
        "Read repository guidance.",
        deque([("first question", "first answer")]),
        "/review Проверь последнее изменение.\nОсобенно тесты.",
    )

    assert prompt.startswith("/review ")
    assert "Read repository guidance." in prompt
    assert "first answer" in prompt
    assert prompt.endswith("Проверь последнее изменение.\nОсобенно тесты.")


def test_request_sends_utf8_on_stdin_and_reads_final_json(monkeypatch):
    monkeypatch.setenv("GIGACHAT_API_KEY", "fake-test-key")
    monkeypatch.setattr(gigachat_bridge, "load_env_vars", lambda: {})
    prompt = "Проверь код.\nСохрани перенос строки."

    def run(command, **kwargs):
        assert command == [
            "/bin/gigachat",
            "-p",
            "--output-format",
            "json",
            "--model=GigaChat-2-Max",
        ]
        assert kwargs["input"] == prompt
        assert kwargs["encoding"] == "utf-8"
        assert kwargs["env"]["GIGACHAT_API_KEY"] == "fake-test-key"
        result = json.dumps({"type": "result", "is_error": False, "result": "Ответ"})
        return subprocess.CompletedProcess(command, 0, stdout=result)

    monkeypatch.setattr(gigachat_bridge.subprocess, "run", run)
    assert gigachat_bridge.request("/bin/gigachat", "GigaChat-2-Max", prompt) == "Ответ"


@pytest.mark.parametrize(
    ("code", "stdout"),
    [
        (1, '{"type":"result","is_error":false,"result":"untrusted diagnostic"}'),
        (0, '{"type":"result","is_error":true,"result":"untrusted diagnostic"}'),
        (0, "untrusted diagnostic"),
        (0, '{"type":"result","is_error":false,"result":"  "}'),
    ],
)
def test_request_rejects_nonfinal_output(monkeypatch, code, stdout):
    monkeypatch.setenv("GIGACHAT_API_KEY", "fake-test-key")
    monkeypatch.setattr(gigachat_bridge, "load_env_vars", lambda: {})
    monkeypatch.setattr(
        gigachat_bridge.subprocess,
        "run",
        lambda command, **kwargs: subprocess.CompletedProcess(command, code, stdout=stdout),
    )

    with pytest.raises(RuntimeError) as error:
        gigachat_bridge.request("/bin/gigachat", None, "review")
    assert "untrusted diagnostic" not in str(error.value)
