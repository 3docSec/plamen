"""A worker stopped by a usage cap mid-task resumes its Claude session.

Before: the retry started a fresh session, discarding everything the worker
had read and reasoned (costly on long Opus/Fable depth workers). Now the
driver finds the previous session through the stdio log header and resumes it
with `claude --resume`, judging the resumed turn only on new transcript
events.
"""
from __future__ import annotations

import io
import json
import uuid
from pathlib import Path

import plamen_driver as D
import pty_exec as P

PRODUCTIVE = {"type": "assistant", "message": {
    "role": "assistant", "stop_reason": "tool_use",
    "content": [{"type": "tool_use", "id": "t1", "name": "Read", "input": {}}]}}
CAP = {"type": "assistant", "isApiErrorMessage": True, "apiErrorStatus": 429,
       "error": "rate_limit", "message": {"role": "assistant", "content": [
           {"type": "text", "text": "You've hit your 5-hour limit"}]}}
TURN_END = {"type": "assistant", "message": {
    "role": "assistant", "stop_reason": "end_turn",
    "content": [{"type": "text", "text": "DONE: wrote the file"}]}}
USER = {"type": "user", "message": {"role": "user", "content": "go"}}


def _write_transcript(path: Path, events: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")


def _setup(tmp_path, events, *, kind="depth", output="depth_x_findings.md",
           baseline=None):
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    sid = str(uuid.uuid4())
    transcript = tmp_path / "projects" / f"{sid}.jsonl"
    _write_transcript(transcript, events)
    header = f"CLAUDE_TRANSCRIPT={transcript}\n"
    if baseline is not None:
        header += f"CLAUDE_TRANSCRIPT_BASELINE={baseline}\n"
    stem = Path(output).stem
    (scratch / f"_stdio_{kind}_worker_{stem}.attempt1.log").write_text(
        header + "...pty output...\n", encoding="utf-8")
    snap = scratch / f"_prompt_{kind}_worker_{stem}.attempt1.md"
    snap.write_text("full task", encoding="utf-8")
    base_cmd = ["claude", "--model", "m", "--session-id", "placeholder",
                "--dangerously-skip-permissions",
                D._argv_bootstrap_instruction(snap)]
    return scratch, sid, snap, base_cmd


def _plan(scratch, snap, base_cmd, kind="depth", output="depth_x_findings.md"):
    return D._plan_worker_session(
        scratchpad=scratch, kind=kind, output=output, base_cmd=base_cmd,
        snap=snap, fresh_session_id="fresh-id")


def test_resumes_session_stopped_by_usage_cap(tmp_path):
    events = [USER, PRODUCTIVE, PRODUCTIVE, CAP]
    scratch, sid, snap, base_cmd = _setup(tmp_path, events)
    session_id, cmd, baseline = _plan(scratch, snap, base_cmd)
    assert session_id == sid
    assert cmd[:3] == ["claude", "--resume", sid]
    assert "--session-id" not in cmd
    assert baseline == len(events)
    cont = snap.with_name(snap.stem + ".resume.md")
    assert cont.is_file() and "do not start over" in cont.read_text()
    assert cont.as_posix() in cmd[-1]


def _assert_fresh(plan):
    session_id, cmd, baseline = plan
    assert session_id == "fresh-id"
    assert cmd[cmd.index("--session-id") + 1] == "fresh-id"
    assert "--resume" not in cmd
    assert baseline == 0


def test_fresh_when_no_previous_log(tmp_path):
    scratch = tmp_path / "s"
    scratch.mkdir()
    snap = scratch / "_prompt.md"
    base_cmd = ["claude", "--session-id", "x", D._argv_bootstrap_instruction(snap)]
    _assert_fresh(_plan(scratch, snap, base_cmd))


def test_fresh_when_previous_turn_finished_normally(tmp_path):
    # Incomplete after a normal end (or a timeout) is not a cap stop.
    scratch, _, snap, base_cmd = _setup(tmp_path, [USER, PRODUCTIVE, CAP, TURN_END])
    _assert_fresh(_plan(scratch, snap, base_cmd))


def test_fresh_when_cap_hit_before_any_work(tmp_path):
    scratch, _, snap, base_cmd = _setup(tmp_path, [USER, CAP])
    _assert_fresh(_plan(scratch, snap, base_cmd))


def test_fresh_when_previous_resume_added_nothing(tmp_path):
    events = [USER, PRODUCTIVE, CAP]
    scratch, _, snap, base_cmd = _setup(tmp_path, events, baseline=len(events))
    _assert_fresh(_plan(scratch, snap, base_cmd))


def test_resumes_again_when_previous_resume_progressed(tmp_path):
    events = [USER, PRODUCTIVE, CAP, USER, PRODUCTIVE, CAP]
    scratch, sid, snap, base_cmd = _setup(tmp_path, events, baseline=3)
    session_id, _, baseline = _plan(scratch, snap, base_cmd)
    assert session_id == sid and baseline == len(events)


def test_fresh_after_too_many_cap_stops(tmp_path):
    events = [USER, PRODUCTIVE] + [CAP, USER, PRODUCTIVE] * 5 + [CAP]
    scratch, _, snap, base_cmd = _setup(tmp_path, events)
    _assert_fresh(_plan(scratch, snap, base_cmd))


def test_disabled_by_env(tmp_path, monkeypatch):
    monkeypatch.setenv("PLAMEN_WORKER_RESUME", "0")
    scratch, _, snap, base_cmd = _setup(tmp_path, [USER, PRODUCTIVE, CAP])
    _assert_fresh(_plan(scratch, snap, base_cmd))


def test_other_output_logs_are_ignored(tmp_path):
    scratch, _, snap, base_cmd = _setup(tmp_path, [USER, PRODUCTIVE, CAP],
                                        output="depth_other_findings.md")
    _assert_fresh(_plan(scratch, snap, base_cmd))


def test_inspect_transcript_skips_pre_resume_events(tmp_path):
    t = tmp_path / "t.jsonl"
    _write_transcript(t, [USER, PRODUCTIVE, TURN_END, CAP, USER, PRODUCTIVE])
    full = P.inspect_transcript(t)
    assert full.complete and full.rate_limited
    resumed = P.inspect_transcript(t, skip_events=4)
    assert not resumed.complete and not resumed.rate_limited
    assert resumed.line_count == 2


def test_resumed_session_ignores_redrawn_cap_text(tmp_path, monkeypatch):
    # The resumed TUI may redraw the old cap message; with no new transcript
    # events yet it must not be read as a fresh rate limit.
    t = tmp_path / "t.jsonl"
    _write_transcript(t, [USER, PRODUCTIVE, CAP])
    session = P.ClaudePtySession(
        argv=["claude"], cwd=tmp_path, env={}, session_id=str(uuid.uuid4()),
        prompt_path=tmp_path / "p.md", log_file=io.StringIO(),
        transcript_baseline=3)
    monkeypatch.setattr(P.ClaudePtySession, "transcript_path", property(lambda self: t))
    session._recent_output = "You've hit your weekly limit"
    state = session.wait_for_turn_complete(timeout_s=5, poll_s=0.01)
    assert not state.rate_limited
