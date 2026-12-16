"""Workers must switch models on a flagged message instead of hanging.

Left unset, Claude Code shows an interactive "switch models?" dialog when a
model's safeguards flag a message. A driver-launched worker cannot answer it
and then sits in the API retry loop until the phase budget. The driver sets
`switchModelsOnFlag: true` on every Claude worker: through the isolation
overlay for non-MCP phases and verify recovery, and as inline `--settings`
JSON when that overlay is not used.
"""
import json
import re
from pathlib import Path

import pty_exec

DRIVER = Path(__file__).with_name("plamen_driver.py").read_text(encoding="utf-8")


def test_isolation_overlay_switches_models_on_flag():
    payload = json.loads(pty_exec.SUBPROCESS_ISOLATION_PAYLOAD)
    assert payload["switchModelsOnFlag"] is True
    # the existing isolation keys stay
    assert payload["enabledPlugins"] == {} and payload["hooks"] == {}
    assert payload["mcpServers"] == {}
    assert payload["skipDangerousModePermissionPrompt"] is True


def test_standalone_settings_is_valid_boolean_json():
    assert json.loads(pty_exec.FLAGGED_FALLBACK_SETTINGS) == {"switchModelsOnFlag": True}


def test_builder_passes_overlay_to_isolated_workers(tmp_path):
    iso = tmp_path / "_subprocess_isolation.json"
    argv = pty_exec.build_claude_pty_argv(
        claude_bin="claude", model="sonnet", session_id="s",
        add_dirs=[], isolation_path=iso,
    )
    assert argv[argv.index("--settings") + 1] == iso.as_posix()


def test_mcp_phases_get_inline_setting():
    # run_phase: MCP phases (no overlay) on the Claude backend still get it.
    m = re.search(
        r'\n    elif backend != "codex":\n(?:\s*#.*\n)*'
        r'\s*cmd\.extend\(\["--settings", FLAGGED_FALLBACK_SETTINGS\]\)',
        DRIVER,
    )
    assert m, "run_phase must pass FLAGGED_FALLBACK_SETTINGS to MCP phases"


def test_overlay_write_failure_still_sets_it():
    # Both overlay sites (run_phase and verify recovery) fall back to inline JSON.
    pat = re.compile(
        r'if isolation_ok:\n(?:.*\n){1,6}?\s*\]\)\n\s*else:\n'
        r'\s*cmd\.extend\(\["--settings", FLAGGED_FALLBACK_SETTINGS\]\)'
    )
    assert len(pat.findall(DRIVER)) == 2
