"""이슈 목록 상태별 보기의 「예약」(이슈 #20018, 판 1 작업 5, 시안 판단 15·37) — 진행과 대기 사이 제 구획과 칩. 진행·보류·열림
목록에서 빠지고, 끌어 놓는 자리도 끌리는 행도 아니다."""
import datetime as dt
import re

import issues
import pan_ledger
import pytest
import tracker
import ui


def _day(n):
    return (dt.date.today() + dt.timedelta(days=n)).isoformat()


def _body(status):
    return (f"{pan_ledger.BEGIN}\n## 판 장부\n크기: M\n판수: 1\n\n### 판 1/1 — 재기\n크기: S\n상태: {status}\n"
            f"{pan_ledger.END}\n")


@pytest.fixture
def ids(monkeypatch):
    import sessionlist
    monkeypatch.setattr(sessionlist, "_assembled", lambda more, now, wait=True: (([], [], 0), ""))
    c = tracker.connect()
    out = {}

    def mk(name, body="", state="open", ours=False, **kw):
        i = out[name] = tracker.create(c, name, size="M", body=body, **kw)
        if state != "open":
            tracker.update(c, i, state=state)
        if ours:
            tracker.add_event(c, pan_ledger.WAIT_BLOCK_EV, issue_id=i, detail=f"1:{_day(6)}")
    mk("late", _body(f"기다림 {_day(9)} — 늦은 조건"), "doing")
    mk("held", _body(f"기다림 {_day(6)} — 이레 지켜보기"), "hold", ours=True)
    mk("close", _body("끝남 abc1234"), "hold", ours=True)           # #1520 꼴 — 옛 기계 보류. 사람 보류면 「보류」가 먼저다
    mk("mine", _body(f"기다림 {_day(6)} — 재기"), "hold")
    mk("doing", state="doing")
    mk("open")
    c.close()
    return out


def _page(**kw):
    return issues.render_issues_page("T", **kw)


def _sects(html):
    """구획 열쇠 → (이름과 수, 그 구획 행의 이슈 번호들)."""
    out = {}
    for part in re.split(r'(?=<div class="sect" data-sect=)', html)[1:]:
        key = re.match(r'<div class="sect" data-sect="(\w+)"', part).group(1)
        head = re.sub(r"<[^>]+>", " ", part.split("</div>")[0])
        out[key] = (" ".join(head.split()[1:]), [int(x) for x in re.findall(r'data-key="issue-(\d+)"', part)])
    return out


def test_reserved_section_stands_between_doing_and_waiting(ids):
    got = _sects(_page())
    assert list(got) == ["pin", "doing", "resv", "wait"]
    assert got["resv"] == ("예약 2", [ids["held"], ids["late"]])           # 이른 날짜 먼저
    assert got["doing"] == ("진행 1", [ids["doing"]])
    assert set(got["wait"][1]) == {ids["close"], ids["mine"], ids["open"]}


def _row(html, iid):
    return re.search(rf'<div class="row[^>]*data-key="issue-{iid}".*?(?=<div class="row |<div class="sect"|</div><script>)', html,
                     re.S).group(0)


def test_reserved_rows_say_the_date_and_do_not_drag(ids):
    h = _page()
    r = _row(h, ids["held"])
    assert f"예약 {_day(6)[5:]} · 뜨면 먼저: 이레 지켜보기" in r
    for no in ("보류 ·", "미판정", 'class="drag-h"', "data-rid", "data-sid", "data-mv", "/verdict"):
        assert no not in r, no
    assert 'class="drag-h"' in _row(h, ids["open"]) and " data-fixed>" in r.split("<div", 2)[1]
    close = re.sub(r"<[^>]+>", " ", _row(h, ids["close"]).split('class="row-detail"')[1].split("</div>")[0])
    assert "닫을 차례 · 1판 모두 끝남" in close and "보류" not in close
    assert f"보류 · {_day(6)[5:]} 예약 멈춤" in _row(h, ids["mine"])           # 사람이 세운 보류가 예약을 이긴다


def test_reserved_is_not_a_drop_bucket():
    assert "resv" not in issues.DRAG_BUCKETS
    assert "n.dataset.sect==='resv'" in ui.REORDER_JS and "!n.hasAttribute('data-fixed')" in ui.REORDER_JS


def test_no_reserved_section_when_there_is_none(monkeypatch):
    c = tracker.connect()
    tracker.create(c, "하나", size="S")
    assert list(_sects(_page())) == ["pin", "doing", "wait"]


def test_state_filters_leave_reserved_issues_to_the_reserved_chip(ids):
    h = _page(state="resv")
    assert [int(x) for x in re.findall(r'data-key="issue-(\d+)"', h)] == [ids["held"], ids["late"]]
    assert re.findall(r'href="/issues\?state=(\w+)"', h)[:6] == ["open", "doing", "resv", "hold", "pend", "done"]
    held = _page(state="hold")
    assert f'issue-{ids["held"]}"' not in held and f'issue-{ids["mine"]}"' in held
    assert f'issue-{ids["late"]}"' not in _page(state="doing")


def test_empty_hold_list_explains_hold(monkeypatch):
    h = _page(state="hold")
    assert "내가 미룬 이슈가 없다" in h
    assert "보류는 내가 일부러 미룬 이슈만 선다. 이슈의 행 메뉴에서 「보류로」를 누르면 여기로 온다." in h
    assert "필터·검색 풀고 전체 보기" in _page(state="hold", tag="x")
    assert "예약한 이슈가 없다" in _page(state="resv")
