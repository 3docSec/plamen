"""A worker stuck at an interactive Claude startup dialog stops the run.

Regression: a malformed `permissions.deny` rule in ~/.claude/settings.json made
Claude Code show a blocking "Settings Warning" dialog at startup. PTY workers
cannot answer it, so every recon worker idled until its 50-minute deadline,
then the retry did the same.
"""
from __future__ import annotations

import io
from pathlib import Path

import pytest

import plamen_driver as D
import pty_exec as P

# Captured verbatim (truncated) from a stalled worker's PTY log.
_REAL_DIALOG = (
    "\x1b[3G\x1b[38;5;220m\x1b[1mSettings\x1b[12GWarning\x1b[22m\x1b[39m\r\r\n\r\r\n"
    "\x1b[3G/home/user/.claude/settings.json\r\r\n"
    "\x1b[3G\x1b[38;5;246m├\x1b[5G\x1b[39mpermissions.deny:\x1b[23G"
    "\x1b[38;5;246mInvalid\x1b[31Gpermission\x1b[42Grule\x1b[47G\"Bash(rm"
    "\x1b[56G-rf\x1b[60G/)*\"\x1b[65Gwas\x1b[69Gskipped:\x1b[78GMalformed\r\r\n"
    "\x1b[5G\x1b[38;5;246m2.\x1b[8G\x1b[39mFix\x1b[12Gwith\x1b[17GClaude\r\r\n"
    "\x1b[5G\x1b[38;5;246m3.\x1b[8G\x1b[39mExit\x1b[13Gand\x1b[17Gfix\x1b[21Gmanually\r\r\n"
)


def _session(tmp_path: Path) -> P.ClaudePtySession:
    return P.ClaudePtySession(
        argv=["claude"],
        cwd=tmp_path,
        env={},
        session_id="00000000-0000-0000-0000-000000000000",
        prompt_path=tmp_path / "prompt.md",
        log_file=io.StringIO(),
        claude_home=tmp_path / "claude_home",
    )


def test_excerpt_matches_real_settings_warning_dialog():
    excerpt = P.startup_dialog_excerpt(_REAL_DIALOG)
    assert excerpt is not None
    assert "settings warning" in excerpt
    assert "invalid permission rule" in excerpt


def test_excerpt_ignores_ordinary_output():
    assert P.startup_dialog_excerpt("") is None
    assert P.startup_dialog_excerpt("Reading src/Vault.sol ... wrote analysis") is None


def test_wait_raises_when_dialog_shown_before_first_turn(tmp_path):
    session = _session(tmp_path)
    session._recent_output = _REAL_DIALOG
    with pytest.raises(P.PtyStartupBlocked) as info:
        session.wait_for_turn_complete(timeout_s=5, poll_s=0.01)
    assert "settings warning" in info.value.reason


def test_wait_does_not_raise_once_session_has_started(tmp_path, monkeypatch):
    # Once the transcript has events, dialog-like text in the PTY output is
    # model or tool output (possibly audited prose) and must be ignored.
    monkeypatch.setattr(
        P, "inspect_transcript",
        lambda path, *_: P.TurnCompleteState(complete=False, line_count=3),
    )
    session = _session(tmp_path)
    session._recent_output = _REAL_DIALOG
    state = session.wait_for_turn_complete(timeout_s=5, poll_s=0.01)
    assert state.line_count == 3  # returned normally (process not alive)


def test_startup_blocked_bypasses_generic_exception_handlers():
    # Worker pools turn any `Exception` into a retriable worker failure; this
    # condition must reach the top level instead.
    with pytest.raises(P.PtyStartupBlocked):
        try:
            raise P.PtyStartupBlocked("dialog")
        except Exception:  # noqa: BLE001 - mirrors the pool handlers
            pytest.fail("PtyStartupBlocked was swallowed by `except Exception`")


def test_driver_exits_with_startup_blocked_code(monkeypatch):
    codes: list[int] = []
    monkeypatch.setattr(D, "_hard_exit_after_user_stop", codes.append)
    D._exit_on_startup_blocked(P.PtyStartupBlocked("settings warning ..."))
    assert codes == [D.EXIT_STARTUP_BLOCKED]
    assert D.EXIT_STARTUP_BLOCKED not in (
        D.EXIT_SUCCESS, D.EXIT_ERROR, D.EXIT_RATE_LIMITED, D.EXIT_DEGRADED,
        D.EXIT_CONFIG_MISSING, D.EXIT_HIBERNATING,
    )


# Captured verbatim (truncated) from a depth worker stalled by an untrusted
# --add-dir.
_ADD_DIR_TRUST_DIALOG = (
    "\x1b[38;5;220m\x1b[1mAdding\x1b[9Ga\x1b[11Gnew\x1b[15Gdirectory:\x1b[22m\r\r\n"
    "\x1b[2G\x1b[1m/home/user/repo\x1b[22m\r\r\n"
    "\x1b[2GThis\x1b[7Gsession\x1b[15Ghasn't\x1b[22Gworked\x1b[29Ghere"
    "\x1b[34Gbefore.\x1b[42GIs\x1b[45Gthis\x1b[50Ga\x1b[52Gdirectory\x1b[62Gyou"
    "\x1b[66Gcreated\x1b[74Gor\x1b[77Gone\x1b[81Gyou\x1b[85Gtrust?\r\r\n"
)


@pytest.mark.parametrize("screen", [
    _ADD_DIR_TRUST_DIALOG,
    "Quick safety check: Is this a project you created or one you trust?",
])
def test_excerpt_matches_folder_trust_dialogs(screen):
    assert P.startup_dialog_excerpt(screen) is not None
