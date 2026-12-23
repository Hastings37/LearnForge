from learnforge.config import Settings
from learnforge.repository import Worktree


def test_coder_endpoint_override_does_not_forward_another_providers_key(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LF_CHAT_BASE_URL", "https://chat.invalid/v1")
    monkeypatch.setenv("LF_CHAT_MODEL", "chat")
    monkeypatch.setenv("LF_CHAT_API_KEY", "chat-placeholder")
    monkeypatch.setenv("LF_CODER_BASE_URL", "https://different-provider.invalid/v1")
    monkeypatch.delenv("LF_CODER_API_KEY", raising=False)
    assert Settings.load().coder.api_key == ""


def test_repository_hooks_cannot_run_during_worktree_creation(settings, repo, tmp_path):
    marker = tmp_path / "hook-ran"
    hook = repo / ".git" / "hooks" / "post-checkout"
    hook.write_text(f'#!/bin/sh\ntouch "{marker}"\n')
    hook.chmod(0o755)
    Worktree(repo, settings.home, "hook-check").prepare()
    assert not marker.exists()
