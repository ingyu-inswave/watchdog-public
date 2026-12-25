"""ctx — 한도 판정 그물(플러그인 사본 `claude-plugin/lib/ctx.py`, 옛 `tools/ctx/tests/test_ctx.py` 를 복사 — 이슈 #1106).

이 파일이 지키는 것 하나: **모르는 것을 단정하지 않는다.** 옛 판은 1M 창
세션을 200k 눈금으로 재서, 그 세션이 200k 를 넘기 전까지 위험 구간(60~99%)을
통째로 거짓 경보로 지나갔다(2026-08-15 이슈 #36 세션이 80.9% 를 보고 인계 —
실제 잔량 83%). 그래서 `known=False` 를 확인하는 단언이 이 그물의 중심이다.
"""
import os
import sys

import importlib.util  # noqa: E402

_CTX_PY = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                       "claude-plugin", "lib", "ctx.py")
_spec = importlib.util.spec_from_file_location("plugin_ctx", _CTX_PY)
ctx = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ctx)


class TestResolveLimit:
    def test_explicit_wins_and_is_certain(self):
        assert ctx.resolve_limit(10, "claude-opus-5", explicit=123) == (123, True)

    def test_env_wins_over_guess(self):
        assert ctx.resolve_limit(10, "claude-opus-5", env=ctx.BIG_LIMIT) == (
            ctx.BIG_LIMIT, True)

    def test_explicit_beats_env(self):
        assert ctx.resolve_limit(10, "m", explicit=7, env=9) == (7, True)

    def test_model_marker_is_certain(self):
        assert ctx.resolve_limit(10, "claude-opus-5[1m]") == (ctx.BIG_LIMIT, True)
        assert ctx.resolve_limit(10, "CLAUDE-OPUS-5[1M]") == (ctx.BIG_LIMIT, True)

    def test_above_std_is_certainly_big(self):
        # 200k 를 넘겨 살아 있는 세션은 확장 창이 확실하다(표준 창이면 죽었다)
        assert ctx.resolve_limit(ctx.STD_LIMIT + 1, "claude-opus-5") == (
            ctx.BIG_LIMIT, True)

    def test_below_std_without_marker_is_uncertain(self):
        """결함의 핵심 자리 — 여기서 True 를 내면 거짓 경보가 부활한다."""
        limit, known = ctx.resolve_limit(171_632, "claude-opus-5")
        assert limit == ctx.STD_LIMIT   # 보수적으로 잡되
        assert known is False           # **단정하지 않는다**

    def test_uncertain_band_covers_the_whole_danger_zone(self):
        # 60~99% 로 읽히는 구간 전체가 미확정이어야 한다 — 한 점만 막으면
        # 바로 옆 값에서 같은 사고가 난다
        for used in (120_000, 150_000, 171_632, 195_000, 200_000):
            assert ctx.resolve_limit(used, "claude-opus-5")[1] is False

    def test_missing_model_name_is_not_evidence(self):
        assert ctx.resolve_limit(10, None)[1] is False
        assert ctx.resolve_limit(10, "")[1] is False


class TestOccupancy861:
    """#861 — advisor 요청은 top-level usage 가 실행 반복을 합산한다(320K→637K)."""

    def test_last_message_iteration_wins(self):
        u = {"input_tokens": 34, "cache_creation_input_tokens": 2463,
             "cache_read_input_tokens": 640_000,
             "iterations": [
                 {"type": "message", "input_tokens": 32, "cache_read_input_tokens": 320_000},
                 {"type": "advisor_message", "input_tokens": 320_000},
                 {"type": "message", "input_tokens": 2, "cache_read_input_tokens": 320_000,
                  "cache_creation_input_tokens": 2118}]}
        assert ctx.occupancy(u) == 322_120

    def test_plain_usage_sums(self):
        assert ctx.occupancy({"input_tokens": 1, "cache_read_input_tokens": 9}) == 10


def test_json_flags_past_cut_line(tmp_path, monkeypatch, capsys):
    import json as _j
    t = tmp_path / "abc.jsonl"
    t.write_text(_j.dumps({"type": "assistant", "message": {
        "model": "claude-opus-5", "usage": {"input_tokens": 5,
                                            "cache_read_input_tokens": 298_000}}}) + "\n")
    monkeypatch.setattr(ctx, "find_transcript", lambda sid: str(t))
    monkeypatch.delenv("ESQ_CTX_BUDGET", raising=False)
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path / "none"))
    monkeypatch.setattr(sys, "argv", ["ctx.py", "abc", "--json"])
    assert ctx.main() == 0
    out = _j.loads(capsys.readouterr().out)
    assert out["past_cut_line"] is True and out["cut_line"] == 250_000
    assert out["note"].startswith("⚠ 이 세션에 정한 상한 250K")
    # 상한이 40만인 세션(이슈 #20692)에는 같은 점유를 넘었다고 하지 않는다
    monkeypatch.setenv("ESQ_CTX_BUDGET", "400000")
    assert ctx.main() == 0
    out = _j.loads(capsys.readouterr().out)
    assert out["past_cut_line"] is False and out["cut_line"] == 400_000 and "상한" not in out["note"]


def test_cut_line_sources(tmp_path):
    """발사가 준 값 → 관제소가 내보낸 기본값 → 못 읽을 때만 25만(이슈 #20692)."""
    import json as _j
    env = {"WATCHDOG_HOME": str(tmp_path)}
    f = tmp_path / "subagent-brake.json"
    assert ctx.cut_line(env) == 250_000
    f.write_text(_j.dumps({"session_cut": 400_000}))
    assert ctx.cut_line(env) == 400_000
    assert ctx.cut_line({**env, "ESQ_CTX_BUDGET": "700000"}) == 700_000
    for bad in ('{"cut": 0}', '{"session_cut": "400000"}', '{"session_cut": 40}', "[1]", "x"):
        f.write_text(bad)
        assert ctx.cut_line(env) == 250_000, bad


# ── 관제소가 재어 준 크기(이슈 #20643) ───────────────────────────────────────

FIELDS = {"session", "model", "turns", "used", "limit", "left", "used_pct", "limit_known", "guessed_session", "note", "cut_line",
          "past_cut_line"}
SID = "abcdef12-0000-4000-8000-000000000000"


def _boxed(tmp_path, monkeypatch, capsys, *args, **cells):
    import json as _j
    f = tmp_path / "ctx.json"
    if cells:
        f.write_text(_j.dumps({"session": SID, "model": "lab/ds", "turns": 3, "used": None, "limit": None, "cut": None, **cells}))
    monkeypatch.setenv("WATCHDOG_CTX_FILE", str(f))
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SID)
    monkeypatch.setattr(ctx, "newest_transcript", lambda: None)
    monkeypatch.setattr(sys, "argv", ["ctx.py", *args])
    rc = ctx.main()
    got = capsys.readouterr()
    return rc, got.out, got.err


def test_given_file_answers_with_the_same_fields(tmp_path, monkeypatch, capsys):
    import json as _j
    rc, out, _ = _boxed(tmp_path, monkeypatch, capsys, "--json", used=50_000, limit=200_000, cut=140_000)
    d = _j.loads(out)
    assert rc == 0 and set(d) == FIELDS
    assert (d["session"], d["used"], d["limit"], d["left"], d["used_pct"]) == (SID, 50_000, 200_000, 150_000, 25.0)
    assert d["limit_known"] is True and d["past_cut_line"] is False and "상한" not in d["note"]
    rc, out, _ = _boxed(tmp_path, monkeypatch, capsys, used=150_000, limit=200_000, cut=140_000)
    assert rc == 0 and "75.0%" in out and "150,000 / 200,000" in out and "상한 140K 를 넘었다" in out


def test_given_file_without_a_limit_says_it_does_not_know(tmp_path, monkeypatch, capsys):
    import json as _j
    rc, out, _ = _boxed(tmp_path, monkeypatch, capsys, used=50_000)
    assert rc == 0 and "50,000" in out and "한도 모름" in out and "%" not in out
    d = _j.loads(_boxed(tmp_path, monkeypatch, capsys, "--json", used=50_000)[1])
    assert set(d) == FIELDS and d["limit"] is d["left"] is d["used_pct"] is None and d["limit_known"] is False


def test_unmeasured_size_is_said_plainly(tmp_path, monkeypatch, capsys):
    for cells in ({}, {"limit": 200_000, "cut": 140_000}):       # 파일이 없다, 아직 못 쟀다
        rc, out, err = _boxed(tmp_path, monkeypatch, capsys, **cells)
        assert rc == 1 and out == "" and "맥락 크기를 모른다" in err


def test_another_session_is_not_answered_with_mine(tmp_path, monkeypatch, capsys):
    rc, out, _ = _boxed(tmp_path, monkeypatch, capsys, "11111111-0000-4000-8000-000000000000", used=50_000, limit=200_000)
    assert rc == 1 and out == ""
