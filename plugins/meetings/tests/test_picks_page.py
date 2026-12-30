"""회의록에서 할 일을 고르는 화면(`picks_page.py`) — 서버가 그리는 자리(이슈 #20788). 손짓과 키는 `tests/live/meeting-picks.mjs` 가 잰다."""
import html
import json
import os
import re
import sqlite3
import sys

import pytest

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))

import config
import keytable
import meetings
import memos
import picks
import picks_page
import tracker

SUBJECT = "가온물산 단말 교체 일정 통화"
FOUR = ["- [ ] (한도윤) 입고 화면이 늦게 뜨는 까닭을 알려 준다 [⏱ 02:41]",
        "- [ ] 창고 와이파이 음영 구역을 다시 잰다 [⏱ 09:05]",
        "- [ ] (배 과장) 작업자 명단과 교대표를 보내 준다 [⏱ 12:10]",
        "- [x] (한도윤) 지난 회의록을 돌린다"]


@pytest.fixture(autouse=True)
def _env(monkeypatch, tmp_path):
    monkeypatch.setattr(meetings, "MEETINGS_DIR", str(tmp_path / "m"))
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(config, "ME_NAME", "한도윤")
    monkeypatch.setattr(meetings, "_live_run_labels", lambda: set())


def _mk(lines=FOUR, status="완료", opened=True, **more):
    os.makedirs(meetings.MEETINGS_DIR, exist_ok=True)
    mid = meetings.create_meeting("02:30\n입고 화면이 늦게 떠요.\n", "통화", "paste")
    meetings._write_meta(mid, {**meetings.load_meta(mid), "status": status, "subject": SUBJECT, **more})
    with open(os.path.join(meetings.MEETINGS_DIR, mid, "notes.md"), "w", encoding="utf-8") as f:
        f.write("# 회의\n\n요약 첫 줄이다.\n\n" + ("## 액션 아이템\n\n" + "\n".join(lines) + "\n" if lines else ""))
    if opened:
        picks.opened(mid)
    return mid


def _page(mid):
    code, page = meetings.render_detail_page(mid, "TOK")
    assert code == 200
    return page


def _board(page):
    return json.loads(re.search(r'<script type="application/json" id="mp-board">(.*?)</script>', page, re.S).group(1))


def _choose(mid, n, act):
    conn = tracker.connect()
    try:
        it = picks.board(mid, conn)["items"][n]
        picks.apply(mid, conn, [{"key": it["k"], "act": act, "rev": it["rev"]}])
    finally:
        conn.close()


def _fab_cell(page):
    return re.search(r'<[a-z]+ [^>]*data-fab-pact="seen"', page)


def _head(page):
    return re.search(r'<header class="card mt-head">.*?</header>', page, re.S).group(0)


def test_page_carries_the_board_and_both_landing_places():
    mid = _mk()
    page = _page(mid)
    conn = tracker.connect()
    try:
        assert _board(page) == json.loads(json.dumps(picks.board(mid, conn)))
    finally:
        conn.close()
    side = page[page.index("data-mp "):page.index('id="mp-board"')]
    assert 'id="pick"' in side and 'id="reply"' in side and 'data-token="TOK"' in side
    assert page.count(f"<script>{picks_page.JS}</script>") == 1 and page.count(f"<style>{picks_page.CSS}</style>") == 1


def test_picks_come_before_the_summary():
    """문서의 차례는 폰의 차례다 — 데스크톱은 꼴이 오른쪽 칸으로 옮긴다."""
    page = _page(_mk())
    at = [page.index(m) for m in ('<header class="card mt-head">', "data-mp ", "data-mt-sum", 'id="tools"', "원문 보기")]
    assert at == sorted(at)


def test_item_text_cannot_leave_the_script():
    text = '</script><script>alert(1)</script> <!-- & "따옴표"'
    page = _page(_mk([f"- [ ] (한도윤) {text}"]))
    assert _board(page)["items"][0]["text"] == text
    body = page[page.index("data-mp "):page.index("data-mt-sum")]
    assert "</script><script>alert" not in body and "<!-- &" not in body


@pytest.mark.parametrize("how", ["broken", "locked"])
def test_unreadable_record_keeps_the_meeting(monkeypatch, how):
    mid = _mk()
    if how == "broken":
        with open(os.path.join(meetings.MEETINGS_DIR, mid, "picks.json"), "w", encoding="utf-8") as f:
            f.write("{깨진")
    else:
        def boom():
            raise sqlite3.OperationalError("database is locked")
        monkeypatch.setattr(tracker, "connect", boom)
    page = _page(mid)
    assert "무엇을 골랐는지 읽지 못했다" in page and "다시 읽기" in page and 'id="pick"' in page
    assert "요약 첫 줄이다" in page and "원문 보기" in page
    assert "mp-board" not in page and picks_page.JS not in page


@pytest.mark.parametrize("where", ["board", "state"])
def test_any_failure_stays_inside_the_card(monkeypatch, capsys, where):
    """기록 값의 꼴처럼 미리 이름 붙이지 못한 오류도 회의록을 못 읽게 하지 않는다."""
    mid = _mk()

    def boom(*_a, **_k):
        raise TypeError("값의 꼴이 다르다")
    monkeypatch.setattr(picks, *(("board", boom) if where == "board" else ("tally", boom)))
    page = _page(mid)
    assert "무엇을 골랐는지 읽지 못했다" in page and "요약 첫 줄이다" in page and "원문 보기" in page
    assert "값의 꼴이 다르다" in capsys.readouterr().err


def test_old_meeting_keeps_its_state_and_button():
    """이 판 전의 회의록은 저절로 확인되지 않는다(설계 3.7) — 고를 것이 있어도 상태가 머리에 선다."""
    page = _page(_mk(opened=False))
    assert "확인 필요" in _head(page) and "data-mp " in page and _board(page)["since"] == ""
    mid = _mk(opened=False)
    _choose(mid, 0, "drop")
    _choose(mid, 1, "drop")
    page = _page(mid)
    forms = re.findall(r'<form class="mt-(?:pc|seen)"[^>]*>', page)
    assert "확인 필요" in _head(page) and len(forms) == 2 and not any(" hidden" in f for f in forms)


def test_no_items_means_no_card():
    page = _page(_mk([]))
    assert "data-mp " not in page and "mp-board" not in page and "섹션이 없다" not in page
    assert '<div class="mt-two mt-one">' in page         # 요약이 오른쪽 칸까지 쓴다


def test_no_picking_while_tidying():
    page = _page(_mk(status="처리중", run={"label": "", "at": 1, "rc": 0}))
    assert "요약 첫 줄이다" in page and "data-mp " not in page and "mp-board" not in page


def test_draft_without_items_still_lands():
    """재정리로 할 일이 없어져도 써 둔 회신 글은 보인다 — 알림이 `#reply` 로 온다."""
    mid = _mk([])
    with picks.locked(mid):
        rec = picks.load(mid)
        rec["replies"].append({"n": 1, "state": "kept", "nomail": True, "subject": "회신", "count": 1, "at": 1})
        picks.save(mid, rec)
    assert 'id="reply"' in _page(mid)


def test_seen_button_sits_in_the_head_and_at_the_end_of_the_summary():
    page = _page(_mk())
    form = r'<form class="{}"[^>]*action="[^"]*/reviewed"[^>]*>'
    assert re.search(form.format("mt-pc"), _head(page))                        # 폰에서는 감춘다
    end = page[page.index("data-mt-sum"):page.index('id="tools"')]
    assert re.search(form.format("mt-seen"), end) and "남은 할 일은 버리지 않고 그대로 둔다" in end
    assert 'data-pact="seen"' in end and _fab_cell(page)       # ＋ 의 「이 화면」 칸
    assert "btn sm ghost" in _head(page)                                       # 채운 단추는 고르는 칸의 몫이다


def test_seen_button_goes_when_everything_is_picked():
    mid = _mk()
    _choose(mid, 0, "drop")
    _choose(mid, 1, "drop")
    page = _page(mid)
    forms = re.findall(r'<form class="mt-(?:pc|seen)"[^>]*>', page)
    assert forms and all(" hidden" in f for f in forms)
    assert _fab_cell(page)              # ＋ 칸은 싣고 스크립트가 감춘다 — 하나를 풀면 돌아와야 한다


def test_seen_button_for_a_meeting_of_others():
    page = _page(_mk([FOUR[2]]))
    assert "다 읽었으면 누른다" in page and 'class="mt-pc"' in page and "확인 필요" in _head(page)


def test_head_does_not_repeat_the_count():
    """수는 바로 아래의 묶음과 고르는 칸이 말한다. 「확인함」은 그대로 선다."""
    mid = _mk()
    assert "고를 것" not in html.unescape(_head(_page(mid)))
    meetings.handle_reviewed(mid, {})
    page = _page(mid)
    assert "확인함 " in re.sub(r"<[^>]+>", "", _head(page)) and "/reviewed" not in _head(page) and 'class="mt-seen"' not in page


def test_old_card_is_gone_and_memos_have_no_card_either():
    page = _page(_mk())
    assert "mt-take" not in page and "to-issues" not in page and "고른 아이템 담기" not in page
    assert "mt-act" not in meetings.CSS and "mt-take" not in meetings.CSS
    # 메모 상세의 카드도 걷었다(이슈 #20856) — 그 자리는 「아이디어」와 같은 행이다
    src = open(memos.__file__, encoding="utf-8").read()
    assert "_to_issue_card" not in src and "_PICK_JS" not in src and "memo_part" in src


def test_keys_are_in_the_table():
    rows = [r for r in keytable.ROWS if "plugins/meetings/web/picks.js" in r.by]
    assert {"1", "5", "j", "k"} <= {k for r in rows for k in r.keys} and any(r.keys == ("Ctrl", "Z") for r in rows)
    assert all(r.when.startswith("[data-mp") for r in rows)
