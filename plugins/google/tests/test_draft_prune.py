"""임시보관함 오래된 초안 주간 정리 잡(이슈 #2138) — 러너 배선 그물.

지키는 것: ① 옮긴 건수가 0 이면 알리지 않는다(사용자 결정) ② 옮겼으면 `mail_draft` 종류로 건수 한 줄
③ 조회·이동이 깨진 회차는 False(배치 화면 빨강) — 「0건」으로 흘리지 않는다 ④ `gmail.py` 를 기준 일수·
`--yes`·`--json` 으로 부르고 마지막 줄을 읽는다."""
import subprocess

import pytest

import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다

import draft_prune  # noqa: E402


class _Emit:
    def __init__(self):
        self.calls = []

    def __call__(self, kind, title, **kw):
        self.calls.append(dict(kind=kind, title=title, **kw))
        return True


def _spy(monkeypatch):
    spy = _Emit()
    monkeypatch.setattr(draft_prune.notify, "emit", spy)
    return spy


def _res(moved, total=14, unmeasured=0):
    return {"older_than": 30, "total": total, "unmeasured": unmeasured,
            "candidates": [], "moved": moved, "left": total - moved}


def test_nothing_moved_is_silent(monkeypatch):
    spy = _spy(monkeypatch)
    monkeypatch.setattr(draft_prune, "_prune", lambda days: _res(0))
    ok, line = draft_prune.run()
    assert ok and "30일 넘은 0건" in line
    assert spy.calls == []


def test_moved_rings_once_with_the_count(monkeypatch):
    spy = _spy(monkeypatch)
    monkeypatch.setattr(draft_prune, "_prune", lambda days: _res(3))
    ok, line = draft_prune.run()
    assert ok and "3건 휴지통" in line and "남은 11통" in line
    assert len(spy.calls) == 1
    call = spy.calls[0]
    assert call["kind"] == "mail_draft"
    assert "30일 넘은 초안 3건" in call["title"]


def test_unmeasured_is_named_in_the_summary(monkeypatch):
    _spy(monkeypatch)
    monkeypatch.setattr(draft_prune, "_prune", lambda days: _res(0, unmeasured=2))
    ok, line = draft_prune.run()
    assert ok and "못 읽어 둔 것 2통" in line


def test_failure_is_a_red_round_and_silent(monkeypatch):
    spy = _spy(monkeypatch)

    def boom(days):
        raise RuntimeError("멈춤: 초안 4통 — 수신시각을 한 통도 못 읽었다(바뀐 것 없음)")
    monkeypatch.setattr(draft_prune, "_prune", boom)
    ok, line = draft_prune.run()
    assert ok is False and "한 통도 못 읽었다" in line
    assert spy.calls == []


def test_prune_calls_gmail_with_yes_and_json_and_reads_the_last_line(monkeypatch):
    seen = {}

    def fake_run(argv, **kw):
        seen["argv"], seen["cwd"] = argv, kw.get("cwd")
        return subprocess.CompletedProcess(argv, 0, stdout='{"moved": 1, "total": 2, "left": 1}\n',
                                           stderr="")
    monkeypatch.setattr(draft_prune.subprocess, "run", fake_run)
    assert draft_prune._prune(30)["moved"] == 1
    assert seen["argv"] == ["python3", "gmail.py", "prune-drafts", "--older-than", "30",
                            "--yes", "--json"]
    assert seen["cwd"] == draft_prune.GAPI_DIR


def test_prune_nonzero_exit_raises_with_the_stderr_tail(monkeypatch):
    monkeypatch.setattr(draft_prune.subprocess, "run",
                        lambda argv, **kw: subprocess.CompletedProcess(
                            argv, 1, stdout="", stderr="멈춤: EXPUNGE 실패\n"))
    with pytest.raises(RuntimeError, match="EXPUNGE 실패"):
        draft_prune._prune(30)
