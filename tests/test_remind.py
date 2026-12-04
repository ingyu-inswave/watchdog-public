import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import remind


def _row(**kw):
    base = {"id": 1, "title": "t", "state": "open", "due": None, "promised": None}
    base.update(kw)
    return base


def test_pick_due_and_promised_boundaries():
    rows = [_row(id=1, title="오늘마감", due="2026-08-13"),
            _row(id=2, title="내일약속", promised="2026-08-14"),
            _row(id=3, title="모레", due="2026-08-15"),
            _row(id=4, title="지난것", due="2026-08-12"),
            _row(id=5, title="끝난것", due="2026-08-13", state="done")]
    p = remind.pick(rows, "2026-08-13")
    assert [r["title"] for r in p["today"]] == ["오늘마감"]
    assert [r["title"] for r in p["tomorrow"]] == ["내일약속"]


def test_pick_row_matching_both_counts_only_today():
    """due=오늘·promised=내일이 한 행에 같이 걸리면 오늘에만 담는다(elif — tracker
    triage() 의 '앞 섹션이 담으면 뒤 섹션은 제외' 관례와 동형, 중복 계상 방지).
    브리프 fixture 는 행마다 due/promised 중 하나만 채워 이 분기를 안 건드려,
    elif 를 if 로 뒤집어도(양쪽 중복 계상) 안 잡힌다(뮤테이션으로 확인)."""
    rows = [_row(id=1, title="양쪽걸림", due="2026-08-13", promised="2026-08-14")]
    p = remind.pick(rows, "2026-08-13")
    assert [r["title"] for r in p["today"]] == ["양쪽걸림"]
    assert p["tomorrow"] == []


def test_digest_counts_and_silence():
    p = {"today": [_row(title="a"), _row(title="b")], "tomorrow": [_row(title="c")]}
    text = remind.digest(p)
    assert text.startswith("오늘 2 · 내일 1") and "a" in text
    assert remind.digest({"today": [], "tomorrow": []}) is None


def test_digest_silence_guard_is_and_not_or():
    """무소음은 오늘·내일 *둘 다* 비었을 때만 — 브리프 fixture 는 "둘 다 0"과 "둘
    다 양수" 두 경우만 다뤄, 가드를 `and`→`or` 로 뒤집어도 안 잡힌다(뮤테이션으로
    확인). 한쪽만 있는 경우를 넣어 OR 회귀를 잡는다."""
    only_today = remind.digest({"today": [_row(title="a")], "tomorrow": []})
    only_tomorrow = remind.digest({"today": [], "tomorrow": [_row(title="a")]})
    assert only_today is not None and only_today.startswith("오늘 1 · 내일 0")
    assert only_tomorrow is not None and only_tomorrow.startswith("오늘 0 · 내일 1")


def test_main_runs_pan_check_even_without_due(monkeypatch):
    """마감이 0건이어도 둘째 절(판 장부 점검, 이슈 #1779 D7)은 돈다 — 마감 알림은 그대로 안 보낸다.
    점검이 터져도 종료 코드는 마감 절의 규칙을 따른다(점검은 부수 절이다)."""
    import notify
    import pan_check
    seen = []
    monkeypatch.setattr(pan_check, "run", lambda conn, now=None, **kw: seen.append(conn) or False)
    monkeypatch.setattr(notify, "emit_detail", lambda *a, **k: (_ for _ in ()).throw(AssertionError("마감 0건인데 보냈다")))
    remind.main()
    assert len(seen) == 1

    def _boom(conn, now=None, **kw):
        raise RuntimeError("점검 실패")
    monkeypatch.setattr(pan_check, "run", _boom)
    remind.main()                                          # 예외가 새지 않고 exit 도 없다
