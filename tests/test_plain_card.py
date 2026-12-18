"""못 띄움과 계정 여유의 화면(이슈 #20544 판 1 Task 11) — 새 대화 칸의 여유 줄, 세션이 없는 대화의 안내 칸, 목록 행 메뉴의 재료.

서버의 판단과 동작은 `test_plain_room.py` 가 잰다. 여기서는 그린 글과 스크립트의 순수 판단만 본다."""
import html as H
import json
import re

import pytest

import commits
import plainchat
import plainpage
import talkview
import transcript
import ui
from test_plain_launch import conn, runs  # noqa: F401 — 픽스처다
from test_plain_room import _held, _quiet, _room  # noqa: F401 — `_quiet` 는 autouse 픽스처다


@pytest.fixture(autouse=True)
def _no_commits(monkeypatch):
    monkeypatch.setattr(commits, "discover", lambda i: ([], ""))


def _bare(h):
    return re.sub(r"<(script|style)\b.*?</\1>", "", h, flags=re.S)


def _flow(conn, iid):
    code, h = talkview.render_flow(conn, iid, sid="", token="tok", agents={}, registry=())
    assert code == 200
    return h


def _talk(iid):
    code, h = talkview.render_page("tok", iid, agents={}, registry=())
    assert code == 200
    return _bare(h)


def _ops(h):
    return re.findall(r'<button type="button" class="btn sm (pri|ghost)" data-pc-do="(\w+)"', h)


def _failed(conn, kind, why="Workspace not trusted"):
    iid = plainchat.create(conn, "lg타워 ip 바뀌었어? 접속이 안되네.", repo="none", nonce="nonce-0009")[0]
    plainchat._set(conn, iid, fail_kind=kind, fail_text=why)
    return iid


# ── 새 대화 칸 ──

def test_new_box_says_when_it_would_start(conn):
    _room(98)
    h, r = _bare(plainpage.render_page("tok", agents={})), plainchat.room(conn)
    line = re.search(r'<p class="pc-room"[^>]*>(.*?)</p>', h, re.S)
    assert "hidden" not in line.group(0).split(">")[0] and r["head"] in line.group(1) and r["new"] in line.group(1)
    assert 'aria-label="여유가 돌아오면 보내기"' in h and "<span data-pc-sl>여유가 돌아오면 보내기</span>" in h
    assert "여유 없음" in h and r["fact"] in h


def test_new_box_with_room_is_as_before(conn):
    _room(27)
    h = _bare(plainpage.render_page("tok", agents={}))
    assert re.search(r'<p class="pc-room"[^>]* hidden>', h) and "<span data-pc-sl>보내기</span>" in h and "이번 주 27% 씀" in h


def test_list_fragment_carries_the_room(conn):
    _room(98)
    h = plainpage.render_list(conn, {}, {})
    d = json.loads(H.unescape(re.search(r'data-room="([^"]*)"', h).group(1)))
    assert d["ok"] is False and d["new"] == plainchat.room(conn)["new"] and d["label"] == "여유가 돌아오면 보내기" and d["account"]


# ── 대화 안의 안내 칸 ──

@pytest.mark.parametrize("kind,ops", [("trust", [("pri", "place"), ("ghost", "retry")]), ("glitch", [("pri", "retry"), ("ghost", "place")])])
def test_failed_chat_shows_the_text_the_way_out_and_no_composer(conn, kind, ops):
    iid = _failed(conn, kind)
    h = _flow(conn, iid)
    assert _ops(h) == ops and "못 보냈다" in h and "lg타워 ip 바뀌었어?" in h and f'data-card="{kind}"' in h
    assert "이 대화는 아직 시작하지 않았다. 시작되면 여기서 이어 쓴다" in h and "세션 없음" not in h
    assert 'class="po-places"' in h and 'data-repo="none"' in h
    page = _talk(iid)
    assert f'data-card="{kind}"' in page and "#launch" not in page


def test_failed_reason_is_there_but_folded(conn):
    h = _flow(conn, _failed(conn, "glitch", "시간 초과 <b>"))
    assert re.search(r"<details[^>]*><summary>.*?까닭", h, re.S) and "시간 초과 &lt;b&gt;" in h


def test_waiting_chat_says_when_and_keeps_the_composer(conn, runs):
    _room(98)
    iid = _held()
    h = _flow(conn, iid)
    assert _ops(h) == [("ghost", "edit"), ("ghost", "recall"), ("ghost", "startnow")] and "아직 안 보냈다" in h
    assert 'data-card="hold"' in h and 'data-lock=""' in h and "덧붙일 글 — 시작할 때 함께 간다" in h and "계정 여유 기다림" in h
    assert "<textarea" in _talk(iid) and "#launch" not in _talk(iid)


def test_gone_chat_keeps_only_the_word_and_a_composer(conn, runs, monkeypatch):
    import test_plain_launch as L
    iid = L._new()[1]["id"]
    plainchat._set(conn, iid, turn="done")
    monkeypatch.setattr(transcript, "sid_names", lambda: [])
    h = _flow(conn, iid)
    assert 'data-card="gone"' in h and "보관 기간이 지나 대화가 없다" in h and 'data-lock=""' in h
    assert _ops(h) == [] and 'data-send="같은 폴더에서 새로 시작"' in h


def test_launching_chat_is_not_called_without_a_session(conn):
    iid = plainchat.create(conn, "첫 글", repo="none", nonce="nonce-0010")[0]
    plainchat._set(conn, iid, turn="work")
    h = _flow(conn, iid)
    assert 'data-card="boot"' in h and "띄우는 중" in h and "세션 없음" not in h and _ops(h) == []


def test_stamp_moves_with_the_card(conn, runs):
    _room(98)
    iid = _held()
    stamp = lambda: re.search(r'data-stamp="([^"]*)"', _flow(conn, iid)).group(1)  # noqa: E731
    a = stamp()
    assert stamp() == a
    plainchat.edit(conn, iid, "고친 글")
    b = stamp()
    plainchat._set(conn, iid, hold_at="", fail_kind="glitch", fail_text="x")
    assert len({a, b, stamp()}) == 3


# ── 목록 행 ──

def test_row_carries_why_it_cannot_be_archived_and_that_the_folder_can_change(conn, runs):
    _room(98)
    iid = _held()
    h = plainpage.render_list(conn, {}, {})
    row = re.search(rf'<a class="pc-row[^>]*data-id="{iid}"[^>]*>', h).group(0)
    assert 'data-why="글을 거둔 뒤에"' in row and 'data-can-place="1"' in row
    page = _bare(plainpage.render_page("tok", agents={}))
    assert 'data-pc-op="place"' in page


# ── 스크립트 ──

def test_name_box_has_the_servers_limit():
    assert f"NAME_MAX = {plainchat.NAME_MAX}" in ui.PLAINOPS_JS and "maxlength" in ui.PLAINOPS_JS



# ── 폰 머리의 낱말, 덧붙이는 글, 꺼진 배치 ──

def test_the_phone_subtitle_word_and_the_bottom_line_stay_on_the_phone(conn, runs):
    """폰은 지금 줄을 접지만 `data-rest` 가 달린 줄은 남긴다(web/talk.css). 부제의 첫 낱말은 `data-word` 다."""
    h = _flow(conn, _failed(conn, "trust"))
    assert 'data-word="못 띄움"' in h and 'data-rest="foot"' in h
    _room(98)
    h = _flow(conn, _held())
    assert 'data-word="계정 여유 기다림"' in h and 'data-rest="hold"' in h


def test_adding_to_a_waiting_chat_is_named_after_when_it_goes(conn, runs):
    _room(98)
    iid = _held()
    h = _flow(conn, iid)
    assert 'data-send="여유가 돌아오면 보내기" data-later="1"' in h and "data-room=" not in h
    _room(10)
    assert 'data-send="" data-later="0"' in _flow(conn, iid)


def test_trust_card_calls_the_folder_by_the_name_in_the_head(conn):
    iid = _failed(conn, "trust")
    assert "저장소 없이 여는 폴더를 처음 본다" in plainchat.start_card(conn, iid)["body"]


def test_with_the_wake_job_off_nothing_promises_a_time(conn, runs):
    import batch
    import tracker
    batch.ensure_catalog_seed(conn)
    _room(98)
    iid = _held()
    memo = {}
    before = talkview._card_stamp(conn, iid, memo)
    conn.execute("UPDATE batch_job SET enabled=0 WHERE id=?", (tracker.batch_job_by_key(conn, "pan-wake")["id"],))
    conn.commit()
    r = plainchat.room(conn)
    assert "배치가 꺼져 있어" in r["new"] and "늦어도" not in r["new"] and "늦어도" in r["send"]       # 멈춘 대화에 보내는 글은 이 잡과 무관하다
    assert r["new"] in _bare(plainpage.render_page("tok", agents={}))
    h = _flow(conn, iid)
    assert "저절로는 시작하지 않는다" in h and "늦어도" not in h
    assert talkview._card_stamp(conn, iid, {}) != before


def test_young_chat_without_a_record_is_not_called_expired_in_the_flow(conn, runs, monkeypatch):
    """새 대화를 보낸 뒤 기록 파일이 서기 전(약 3초)에도 흐름 줄이 「보관 기간이 지나 없다」라 하지 않고 「회차」라 하지도 않는다."""
    import test_plain_launch as L
    iid = L._new()[1]["id"]
    monkeypatch.setattr(transcript, "sid_names", lambda: [])
    h = _bare(_flow(conn, iid))
    assert "보관 기간이 지나" not in h and "회차" not in h, re.findall(r'<div class="seam".*?</div>', h, flags=re.S)


def _launched(conn, runs, *, ago=5, turn="work", nonce="nonce-0101"):
    """첫 세션을 띄운 대화 — 세션 행이 `ago` 초 전에 섰고 기록은 아직 없다. → 번호."""
    import time
    import test_plain_launch as L
    iid = L._new(nonce=nonce)[1]["id"]
    at = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - ago))
    conn.execute("UPDATE issue_session SET created=?, bg_id=? WHERE issue_id=?", (at, f"{iid:08x}", iid))      # 대역은 세션마다 같은 bg id 를 주니 갈라 둔다
    conn.execute("UPDATE plain_chat SET created=?, turn=?, turn_at=? WHERE issue_id=?", (at, turn, at, iid))
    conn.commit()
    return iid


def test_launching_card_stands_only_while_the_launch_is_on(conn, runs, monkeypatch):
    """세션 행이 서고 기록이 아직 없는 사이는 「띄우는 중」이고, 120초가 지나면(`plainlist.STUCK_S`) 아니다."""
    monkeypatch.setattr(transcript, "sid_names", lambda: [])
    young, old = _launched(conn, runs, ago=5), _launched(conn, runs, ago=130, nonce="nonce-0102")
    th = lambda i: __import__("talkflow").threads(conn, i)
    assert (talkview.plain_card(conn, young, th(young)) or {}).get("kind") == "boot"
    assert talkview.plain_card(conn, old, th(old)) is None


def test_launching_card_needs_a_session_of_its_own(conn, runs, monkeypatch):
    """대화가 제 세션 없이 남과 나눈 세션만 가졌으면 띄우는 중이 아니다. 세션 행이 아직 없는 첫 순간은 띄우는 중이다."""
    monkeypatch.setattr(transcript, "sid_names", lambda: [])
    iid = _launched(conn, runs, ago=5)
    th = [dict(t, only=False) for t in __import__("talkflow").threads(conn, iid)]
    assert talkview.plain_card(conn, iid, th) is None
    assert (talkview.plain_card(conn, iid, []) or {}).get("kind") == "boot"


def test_chat_whose_launch_is_over_says_neither_expired_nor_round_in_the_flow(conn, runs, monkeypatch):
    """띄우는 중이 끝난(120초) 뒤에도 기록이 아직 안 선 대화(10분 안)의 흐름 첫 줄은 「시작 · 폴더」이고 「보관 기간이 지나 없다」도 「회차」도 아니다."""
    monkeypatch.setattr(transcript, "sid_names", lambda: [])
    iid = _launched(conn, runs, ago=130)
    h = _bare(_flow(conn, iid))
    assert "보관 기간이 지나" not in h and "회차" not in h and "시작" in h, re.findall(r'<div class="seam".*?</div>', h, flags=re.S)
