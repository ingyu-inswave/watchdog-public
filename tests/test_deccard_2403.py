"""결정 답 그림 판 1 서버 쪽(이슈 #2403) — 결정 화면 목록(판단 1·2·4·5), `?d=` 넘김(7·31), 대화 결정 카드 서버 조각(8·11·12·
29·30·31·42), 대화 띠(28), 공유 판 한 줄(27). 카드의 동작(펴기·넘기기·갈래·그림·보내기)은 스크립트 몫이라 여기서는 마크업만 잰다."""
import re

import pytest

import batch
import commits
import console
import decision_panel as dp
import decisions as dmod
import sessionchat_data as sd
import talkview
import tracker
from helpers import LiveConsole
from tests.test_decide_inline import _seeded_issue


@pytest.fixture()
def conn():
    c = tracker.connect()
    try:
        yield c
    finally:
        c.close()


@pytest.fixture()
def live(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setattr(console, "_agents_or_none", lambda: (sd.live(), ""))
    monkeypatch.setattr(console, "peek_agents", lambda max_age=None: (sd.live(), 0))
    monkeypatch.setattr(console, "_registry_or_none", lambda: ([], ""))
    monkeypatch.setattr(console, "_agents_refresh_bg", lambda min_gap=0.0: None)
    monkeypatch.setattr(commits, "discover", lambda i: ([], ""))
    monkeypatch.setattr(batch, "resume_on_decision", lambda *a, **k: ("", ""))
    with LiveConsole() as c:
        yield c


def _articles(h):
    """카드 안 장(`article.dc-d`) 여는 태그들 — 문서 차례."""
    return re.findall(r"<article [^>]*>", h)


def _attr(tag, name):
    m = re.search(rf'\s{name}="([^"]*)"', tag)
    return m.group(1) if m else None


# ── 결정 화면 목록 ─────────────────────────────────────────────────────────

def test_list_row_is_one_link_with_icon_and_two_lines(conn):
    iid = tracker.create(conn, "목록 줄 이슈", size="S")
    a = tracker.add_decision(conn, iid, title="먼저 물은 결정", body="b", options=["가", "나"])
    tracker.add_decision(conn, iid, title="나중 결정", body="b", options=["다", "라"])
    conn.execute("UPDATE issue_decision SET created=datetime('now','localtime','-30 minutes') WHERE id=?", (a,))
    conn.commit()
    h = dmod.render_page("tok", {})
    row = re.search(r'<a class="row dl-row"[^>]*>.*?</a>', h).group(0)
    assert f'href="/issues/{iid}/talk#dec"' in row and f'title="#{iid} 목록 줄 이슈"' in row
    assert ">contact_support<" in row and ">chevron_right<" in row
    assert '<span class="dl-tt">먼저 물은 결정</span><span class="dl-more">외 1건</span>' in row
    sub = re.search(r'<span class="dl-sub">(.*?)</span></span>', row).group(1)
    # 「전체」(쿠키 없음)면 꼬리 줄 맨 앞에 소속 이름이 선다 — 저장소 없이 만든 이슈라 「안 정함」(이슈 #20179 판 4 작업 6, 판단 60)
    assert sub.startswith(f'<span class="dl-rp un">안 정함</span> · <span class="dl-k">결정</span> · <span class="num">#{iid}</span> · <span class="num">30분째</span>')
    assert sub.endswith("답은 다음 회차가 읽는다")
    assert 'aria-label="먼저 물은 결정 외 1건 — #' in row
    assert "답할 결정" in h and "<form" not in row


def test_list_session_word_and_parked_rows(conn):
    iid = tracker.create(conn, "이어 발사 이슈", size="S")
    tracker.add_decision(conn, iid, title="열린 것", body="b", options=["가", "나"])
    conn.execute("UPDATE issue SET tags=? WHERE id=?", (tracker.WAIT_DECISION_TAG, iid))
    pi = tracker.create(conn, "밀어 둔 이슈", size="S")
    pd = tracker.add_decision(conn, pi, title="밀어 둔 것", body="b", options=["가", "나"])
    tracker.defer_decision(conn, pd, True)
    conn.commit()
    h = dmod.render_page("tok", {})
    assert "답하면 세션이 이어 뜬다" in h
    at = h.index('<h3 class="meta dl-h">')          # 밀어 둔 소제목(3건까지는 접지 않는다, 이슈 #2309)
    fold = h[at:]
    # 밀어 둔 줄은 그 밀어 둔 결정에서 카드를 편다(`#dec` 는 첫 열린 결정이다), 열쇠는 구역으로 가른다
    assert f'href="/issues/{pi}/talk#dec-{pd}"' in fold and '<span class="dl-ic mute">' in fold and ">snooze<" in fold
    assert f'data-key="park-{pi}"' in fold
    assert h.index(f'href="/issues/{iid}/talk#dec"') < at


def test_list_issue_in_both_sections_keeps_distinct_keys(conn):
    """한 이슈에 열린 결정과 밀어 둔 결정이 다 있으면 두 구역에 한 줄씩 — 열쇠가 같으면 줄 걷기·기억이 둘을 한 줄로 본다."""
    iid = tracker.create(conn, "두 구역 이슈", size="S")
    tracker.add_decision(conn, iid, title="열린 것", body="b", options=["가", "나"])
    pd = tracker.add_decision(conn, iid, title="밀어 둔 것", body="b", options=["가", "나"])
    tracker.defer_decision(conn, pd, True)
    conn.commit()
    h = dmod.render_page("tok", {})
    head, fold = h.split('<h3 class="meta dl-h">', 1)
    assert f'data-key="dec-{iid}"' in head and f'href="/issues/{iid}/talk#dec"' in head
    assert f'data-key="park-{iid}"' in fold and f'href="/issues/{iid}/talk#dec-{pd}"' in fold


def test_list_word_counts_the_parked_decision_of_the_same_issue(conn):
    """이슈 #20056 판단 35 — 이어 발사를 기다리는 이슈에 밀어 둔 결정이 남았으면 목록의 두 줄 모두 그것도 답해야 뜬다고 말한다.
    밀어 둔 것뿐인 이슈는 그것이 마지막 열린 결정이라 「답하면 이어 뜬다」다."""
    iid = tracker.create(conn, "두 구역 이슈", size="S")
    tracker.add_decision(conn, iid, title="열린 것", body="b", options=["가", "나"])
    tracker.defer_decision(conn, tracker.add_decision(conn, iid, title="밀어 둔 것", body="b", options=["가", "나"]), True)
    conn.execute("UPDATE issue SET tags=? WHERE id=?", (tracker.WAIT_DECISION_TAG, iid))
    conn.commit()
    h = dmod.render_page("tok", {})
    assert h.count("밀어 둔 1건도 답해야 이어 뜬다") == 2 and "답하면 세션이 이어 뜬다" not in h
    only = tracker.create(conn, "밀어 둔 것뿐", size="S")
    tracker.defer_decision(conn, tracker.add_decision(conn, only, title="혼자", body="b", options=["가", "나"]), True)
    conn.execute("UPDATE issue SET tags=? WHERE id=?", (tracker.WAIT_DECISION_TAG, only))
    conn.commit()
    assert dmod.render_page("tok", {}).count("답하면 세션이 이어 뜬다") == 1


def test_question_card_rows_take_the_same_list_shape(monkeypatch):
    monkeypatch.setattr(dmod, "question_cards", lambda conn: [
        {"iid": 2389, "title": "카드 이슈", "question": "합격선을 이렇게?", "late": True, "path": "/issues/2389/talk#s-abcd1234"}])
    h = dmod.render_page("tok", {})
    row = re.search(r'<a class="row dl-row"[^>]*>.*?</a>', h).group(0)
    assert 'href="/issues/2389/talk#s-abcd1234"' in row and '<span class="dl-tt">합격선을 이렇게?</span>' in row
    assert "질문 카드" in row and dmod.QCARD_LATE in row and 'title="#2389 카드 이슈"' in row
    assert "btn" not in row                                                     # 채운 단추 없음(판단 39)


# ── `?d=` 넘김 ────────────────────────────────────────────────────────────

def test_d_redirects_open_and_parked_decisions_to_talk_card(conn, live):
    iid = tracker.create(conn, "넘김 이슈", size="S")
    o = tracker.add_decision(conn, iid, title="열림", body="b", options=["가", "나"])
    p = tracker.add_decision(conn, iid, title="밀어 둠", body="b", options=["가", "나"])
    d = tracker.add_decision(conn, iid, title="답함", body="b", options=["가", "나"])
    tracker.defer_decision(conn, p, True)
    tracker.answer_decision(conn, d, answer="1) 가", answer_opt=1, by="user")
    assert live.get_raw(f"/decisions?d={o}")[:2] == (302, f"/issues/{iid}/talk#dec-{o}")
    assert live.get_raw(f"/decisions?d={p}")[:2] == (302, f"/issues/{iid}/talk#dec-{p}")
    # 답한 결정 — 기록(「전체」 보기)에서 그 행에 초점(판단 7). 같은 `/decisions` 경로라 대화 카드의 받아짐 판정이 그대로다
    assert live.get_raw(f"/decisions?d={d}")[:2] == (302, f"/decisions?f=all&d={d}")
    code, loc, body = live.get_raw(f"/decisions?f=all&d={d}")
    assert code == 200 and not loc and "autofocus" in body
    assert live.get_raw(f"/decisions?f=all&d={o}")[0] == 200                # 기록 보기는 넘기지 않는다
    for bad in ("x", "99999", "%C2%B2", "99999999999999999999", "9" * 19):  # 형식 밖·없는 결정·sqlite 정수 밖
        assert live.get_raw(f"/decisions?d={bad}")[0] == 200
    assert dmod.focus_redirect({"d": ["99999999999999999999"]}) is None


# ── 대화 결정 카드 ─────────────────────────────────────────────────────────

def test_card_fragment_orders_by_seq_and_carries_panel_field_names(conn, live):
    iid, ids = _seeded_issue(conn)                     # 묶음(제안) · 직접 답할 결정 · 숫자 제안 1 · 숫자 제안 3
    code, h = live.get(f"/issues/{iid}/talk/deccard")
    assert code == 200 and h.startswith(f'<section class="dc" id="deccard" data-iid="{iid}"')
    assert f'data-src="/issues/{iid}/talk/deccard"' in h and ' hidden>' in h[:h.index(">") + 1]
    arts = _articles(h)
    assert [int(_attr(a, "data-did")) for a in arts] == ids                    # seq 오름차순(판단 30)
    assert [" hidden" in a for a in arts] == [False, True, True, True]          # 처음 보이는 장은 첫 열린 결정
    b, free, one, three = arts
    assert _attr(b, "data-kind") == "bundle" and re.fullmatch(r"\d,\d,\d", _attr(b, "data-sug")) and _attr(b, "data-nq") == "3"
    assert " checked" not in h                                                  # 여럿이면 기본값도 미리 고르지 않는다(이슈 #20056 판단 8)
    assert _attr(one, "data-sug") == "1" and _attr(one, "data-kind") == "opt" and _attr(one, "data-dflt") == "1"
    # 스크립트가 읽지 않는 장 속성은 싣지 않는다(리뷰 반영)
    for gone in ("data-fields", "data-go=", "data-go-off", "data-send=", "data-deferred"):
        assert gone not in "".join(arts), gone
    assert '<span class="dc-tag">제안</span>' in h
    # 머리 「1 / 4」·남은 4건, 아래 줄 밀어 두기·이슈 정보, 답 줄 부품
    assert '<b class="dc-i">1</b> / <span class="dc-n">4</span>' in h and '<span class="dc-left num">4</span>건' in h
    assert f'action="/decisions/{ids[0]}/defer"' in h and "밀어 두기" in h and f'href="/issues/{iid}">' in h
    assert f'aria-label="결정 {iid}.1 에 답할 글" placeholder="{iid}.1 에 답할 글"' in h and 'accept="image/*,.heic,.heif" multiple' in h
    assert 'capture="environment"' in h and 'data-dc-go' in h and 'data-mode="free"' in h and 'data-mode="attach"' in h
    assert 'class="btn primary"' not in h and 'name="token" value="tok"' in h


def test_card_answered_and_parked_cards(conn, live):
    iid, ids = _seeded_issue(conn)
    dmod.handle_answer(ids[2], {"opt": ["1"]})
    tracker.defer_decision(conn, ids[3], True)
    h = live.get(f"/issues/{iid}/talk/deccard")[1]
    arts = {int(_attr(a, "data-did")): a for a in _articles(h)}
    assert list(arts) == ids and _attr(arts[ids[2]], "data-state") == "answered"
    done = h[h.index(f'data-did="{ids[2]}"'):]
    done = done[:done.index("</article>")]
    assert "답함 — " in done and dp.CARD_DONE_NOTE in done and "dc-opt" not in done            # 「답함 — 답」만(판단 12)
    parked = h[h.index(f'data-did="{ids[3]}"'):]
    parked = parked[:parked.index("</article>")]
    assert dp.CARD_PARKED in parked and "되올리기" in parked
    assert '<span class="dc-left num">3</span>건' in h and '<span class="dc-done">1</span>' in h  # 「2 / 4 · 답함 1」의 수(판단 31)
    # 대화 띠도 같은 수 — 「남은 결정 3건 · 4건 중 1건 답함」
    page = live.get(f"/issues/{iid}/talk")[1]
    assert "남은 결정 3건" in page and " · 4건 중 1건 답함" in page


def test_card_absent_without_open_decisions_and_404_for_missing_issue(conn, live):
    iid = tracker.create(conn, "결정 없는 이슈", size="S")
    d = tracker.add_decision(conn, iid, title="답한 것", body="b", options=["가", "나"])
    tracker.answer_decision(conn, d, answer="1) 가", answer_opt=1, by="user")
    assert live.get(f"/issues/{iid}/talk/deccard") == (200, "")
    assert 'id="deccard"' not in live.get(f"/issues/{iid}/talk")[1]
    assert live.get("/issues/99999/talk/deccard")[0] == 404
    assert console.parse_issue_path(f"/issues/{iid}/talk/deccard") == (iid, "talk/deccard")


def test_talk_page_puts_the_card_in_its_own_dock_slot(conn, live):
    iid, _ids = _seeded_issue(conn)
    page = live.get(f"/issues/{iid}/talk")[1]
    slot = page.index('<div class="sc-decslot"><section class="dc" id="deccard"')
    assert page.index('class="sc-midslot"') < slot < page.index('<form id="sc-form-')
    frag = live.get(f"/issues/{iid}/talk/deccard")[1]
    assert frag in page                                                          # 같은 마크업(판단 42)


def test_batch_leaves_out_answers_from_before_the_open_batch(conn):
    iid = tracker.create(conn, "묶음 가름", size="S")
    old = tracker.add_decision(conn, iid, title="옛 결정", body="b", options=["가", "나"])
    tracker.answer_decision(conn, old, answer="1) 가", answer_opt=1, by="user", at="2026-01-02T00:00:00")
    conn.execute("UPDATE issue_decision SET created='2026-01-01T00:00:00' WHERE id=?", (old,))
    conn.commit()
    new = tracker.add_decision(conn, iid, title="새 결정", body="b", options=["가", "나"])
    assert [r["id"] for r in dp.batch_rows(conn, iid)] == [new]
    tracker.answer_decision(conn, new, answer="2) 나", answer_opt=2, by="user")
    assert dp.batch_rows(conn, iid) == []


# ── 공유 결정 판 한 줄 ────────────────────────────────────────────────────

def test_shared_panel_lines_add_the_talk_answer_line(conn):
    iid, _ids = _seeded_issue(conn)
    rows = tracker.unanswered_decisions(conn, iid)
    h = dp.lines("tok", iid, rows)
    assert f'<a href="/issues/{iid}/talk#dec">' in h and dp.TALK_ANSWER in h
    assert h.index("밀어 두기") < h.index(dp.TALK_ANSWER) < h.index("결정 화면에서 보기")


def test_talk_card_strings_use_tokens_only():
    """새 색 값 0 — 카드 CSS 는 토큰만 쓴다(판단 37)."""
    import ui
    css = ui.TALK_CSS
    block = css[css.index("#sessionchat.talk .sc-decslot"):css.index("#sessionchat.talk .dc-in{")]
    block = re.sub(r"/\*.*?\*/", "", block, flags=re.S)       # 주석의 이슈 번호(#20006 등)는 색 값이 아니다
    assert not re.search(r"#[0-9a-fA-F]{3,6}\b|rgb\(", block)
    assert talkview.DEC_GO_LINK == "결정 카드 펴기"


# ── 판 3 대화 카드 ③(판단 13·17 꼬리·18·34) ──────────────────────────────────

def _section(h):
    return h[:h.index(">") + 1]


def test_card_bulk_button_counts_suggestions_and_skips_parked(conn, live):
    """머리 「제안대로 n건 고르기」(이슈 #20056 판단 15) — 서버의 처음 n 은 열렸고 밀어 두지 않았고 제안이 있는 결정 수다."""
    iid, ids = _seeded_issue(conn)
    n = sum(1 for r in tracker.unanswered_decisions(conn, iid) if dp.model(r)["has_prop"])
    h = live.get(f"/issues/{iid}/talk/deccard")[1]
    btn = re.search(r'<button type="button" class="dc-all" data-dc-all[^>]*>([^<]*)</button>', h)
    assert btn and btn.group(1) == dp.FILL.format(n=n) and f'title="{dp.FILL_TIP.format(n=n)}"' in btn.group(0)
    pg = h[h.index('<div class="dc-pg"'):h.index('<div class="dc-cards">')]
    assert "data-dc-all" in pg                                                   # 넘기기 줄 안(머리)
    tracker.defer_decision(conn, ids[3], True)
    h = live.get(f"/issues/{iid}/talk/deccard")[1]
    assert f">{dp.FILL.format(n=n - 1)}</button>" in h
    arts = {int(_attr(a, "data-did")): a for a in _articles(h)}
    assert _attr(arts[ids[3]], "data-parked") == "1" and _attr(arts[ids[2]], "data-parked") is None


def test_card_bulk_button_absent_without_proposals(conn, live):
    iid = tracker.create(conn, "제안 없는 이슈", size="S")
    tracker.add_decision(conn, iid, title="하나", body="b", options=["가", "나"])
    tracker.add_decision(conn, iid, title="둘", body="b", options=["다", "라"])
    h = live.get(f"/issues/{iid}/talk/deccard")[1]
    assert 'id="deccard"' in h and "data-dc-all" not in h


def test_card_wait_switch_in_foot_off_and_on(conn, live):
    """이어 발사 스위치(판단 18) — 장 아래 줄에 `_wait_toggle` 과 같은 폼, 머리 세션 낱말은 `dc-word` 칸·`data-word`."""
    iid, ids = _seeded_issue(conn)
    h = live.get(f"/issues/{iid}/talk/deccard")[1]
    foot = h[h.index('<div class="dc-foot">'):]
    foot = foot[:foot.index("</article>")]
    assert foot.index("밀어 두기") < foot.index("다 답하면 이어 발사") < foot.index("이슈 정보")      # 판단 11 차례
    assert f'action="/issues/{iid}/wait-decision"' in foot and 'name="on" value="1"' in foot
    assert 'name="back" value="detail"' in foot and 'role="switch" aria-checked="false"' in foot
    assert '<span class="swst">꺼짐</span>' in foot
    assert 'data-wait="0"' in _section(h) and 'data-live="0"' in _section(h)
    assert '<span class="dc-word">답은 다음 회차가 읽는다</span>' in h            # 여럿이라 숨은 채지만 하나만 남으면 이 글이 선다
    tracker.add_issue_tag(conn, iid, tracker.WAIT_DECISION_TAG)
    h = live.get(f"/issues/{iid}/talk/deccard")[1]
    assert 'role="switch" aria-checked="true"' in h and '<span class="swst on">켜짐</span>' in h
    assert 'name="on" value="0"' in h and 'data-wait="1"' in _section(h)
    assert 'data-word="답하면 세션이 이어 뜬다"' in _section(h) and '<span class="dc-word">답하면 세션이 이어 뜬다</span>' in h
    # 답한 장에는 아래 줄이 없다
    dmod.handle_answer(ids[2], {"opt": ["1"]})
    h = live.get(f"/issues/{iid}/talk/deccard")[1]
    done = h[h.index(f'data-did="{ids[2]}"'):]
    assert "wait-sw" not in done[:done.index("</article>")]


def test_wait_switch_post_redirects_without_body_for_fetch(conn, live):
    """스크립트는 302 를 따라가지 않는다(`redirect: 'manual'`) — 켬·끔이 302 로 받아지고 표식이 바뀌는지만 잰다."""
    iid, _ids = _seeded_issue(conn)
    code, loc, _b = live.post(f"/issues/{iid}/wait-decision", {"on": "1", "back": "detail"}, token="tok")
    assert code == 302 and loc.endswith(f"/issues/{iid}")
    assert tracker.WAIT_DECISION_TAG in (tracker.get(conn, iid)["tags"] or "").split(",")
    code, loc, _b = live.post(f"/issues/{iid}/wait-decision", {"on": "0", "back": "detail"}, token="tok")
    assert code == 302
    assert tracker.WAIT_DECISION_TAG not in (tracker.get(conn, iid)["tags"] or "").split(",")


def _issue_with_open(conn, title, minutes_ago):
    iid = tracker.create(conn, title, size="S")
    did = tracker.add_decision(conn, iid, title=f"{title} 결정", body="b", options=["가", "나"])
    conn.execute(f"UPDATE issue_decision SET created=datetime('now','localtime','-{int(minutes_ago)} minutes') WHERE id=?",
                 (did,))
    conn.commit()
    return iid, did


def test_next_open_issue_follows_the_open_list_order_and_wraps(conn):
    """「다음 결정」(판단 34) — 결정 화면 열림 목록과 같은 차례(최근 등록 묶음이 위), 지금 이슈 다음 것, 끝이면 앞에서 첫 것."""
    a, _ = _issue_with_open(conn, "오래된", 30)
    b, _ = _issue_with_open(conn, "중간", 20)
    c, _ = _issue_with_open(conn, "최근", 10)
    assert dmod.open_issue_order(conn) == [c, b, a]
    h = dmod.render_page("tok", {})
    assert h.index(f'href="/issues/{c}/talk#dec"') < h.index(f'href="/issues/{b}/talk#dec"') < h.index(f'href="/issues/{a}/talk#dec"')
    assert dmod.next_open_issue(conn, c) == b
    assert dmod.next_open_issue(conn, b) == a
    assert dmod.next_open_issue(conn, a) == c                                    # 끝이면 앞에서 첫 것


def test_next_open_issue_skips_parked_and_none_when_alone(conn):
    a, _ = _issue_with_open(conn, "오래된", 30)
    b, bd = _issue_with_open(conn, "밀어 둘", 20)
    c, _ = _issue_with_open(conn, "최근", 10)
    tracker.defer_decision(conn, bd, True)
    assert dmod.open_issue_order(conn) == [c, a]
    assert dmod.next_open_issue(conn, c) == a and dmod.next_open_issue(conn, a) == c
    assert dmod.next_open_issue(conn, b) == c                                    # 밀어 둔 것뿐인 이슈 — 목록의 첫 것
    tracker.defer_decision(conn, bd, False)
    for iid in (a, b):
        for r in tracker.unanswered_decisions(conn, iid):
            tracker.answer_decision(conn, r["id"], answer="1) 가", answer_opt=1, by="user")
    assert dmod.next_open_issue(conn, c) is None                                 # 다른 이슈가 없으면 줄을 안 단다


def test_card_fragment_carries_next_decision(conn, live):
    a, _ = _issue_with_open(conn, "오래된", 30)
    c, _ = _issue_with_open(conn, "최근", 10)
    assert 'data-next="' + str(a) + '"' in _section(live.get(f"/issues/{c}/talk/deccard")[1])
    assert 'data-next="' + str(c) + '"' in _section(live.get(f"/issues/{a}/talk/deccard")[1])
    page = live.get(f"/issues/{a}/talk")[1]
    assert f'data-next="{c}"' in page
    for r in tracker.unanswered_decisions(conn, c):
        tracker.answer_decision(conn, r["id"], answer="1) 가", answer_opt=1, by="user")
    assert 'data-next=""' in _section(live.get(f"/issues/{a}/talk/deccard")[1])
    assert dp.CARD_NEXT.format(n=7) == "다음 결정 #7"


# ── 판 3 그림 손맛 ④(판단 23 = 2회차 판단 11·12) ──────────────────────────────

def test_card_fragment_carries_upload_limits_and_tray_lines(conn, live):
    """상한 값은 서버 상수(`issue_file.MAX_UPLOAD_*`)를 조각에 싣는다 — 스크립트에 수를 따로 적지 않는다. 막는 줄은 그림 줄 맨 위
    (초점을 받는다), HEIC 알림 줄은 그 아래·「n / 20장」 줄 위."""
    import issue_file
    iid, _ = _seeded_issue(conn)
    h = live.get(f"/issues/{iid}/talk/deccard")[1]
    sec = _section(h)
    assert f'data-max-n="{issue_file.MAX_UPLOAD_FILES}"' in sec
    assert f'data-max-bytes="{issue_file.MAX_UPLOAD_BYTES}"' in sec
    tray = h[h.index('<div class="dc-tray" data-dc-tray hidden>'):h.index('<div class="dc-tiles"')]
    assert tray.index("data-dc-lim") < tray.index("data-dc-heic") < tray.index("data-dc-cap")
    assert re.search(r'<p class="dc-note bad dc-lim" data-dc-lim role="alert" tabindex="-1" hidden>'
                     r'<span class="msr"[^>]*>warning</span>', tray)
    assert re.search(r'<p class="dc-note info" data-dc-heic hidden><span class="msr"[^>]*>info</span>', tray)
    assert ui_js_limit_literals() == ""


def ui_js_limit_literals():
    """카드·보내기 공용 스크립트에 상한 수(20·300MB)를 글자로 적지 않았나 — 「/ 20장」 꼴과 314572800 만 본다."""
    import ui
    js = ui.DECCARD_JS + ui.DECSEND_JS
    return " ".join(x for x in ("/ 20", "314572800", "MAX_N = 20") if x in js)
