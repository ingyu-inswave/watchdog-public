"""#20794 Task 5 — 저녁 한 장(`/decisions?f=revert`): 묶음과 차례, 날 옮기기, 받는 곳, 판의 글, `POST /decisions/seen`."""
import datetime
import html as html_
import json
import re

import pytest

import batch
import console
import decisions
import disposition
import said
import settle
import settled_page
import settleflip
import tracker
from repo_state import josa
from helpers import LiveConsole, capture_notes, new_issue
from test_coord_approve import COORD_BG, F, _ask_plan
from test_settle_flip import SID, _live, _other_open, _quiet, launches, posts      # noqa: F401 — 뒤집기의 대역을 함께 쓴다

NOW = "2026-12-29T20:00:00"
TODAY = "2026-12-29"
OPTS = ["좁게 — 한 화면에 더 선다", "넓게 — 읽기 편하다", "그대로 — 안 바꾼다"]
REG = ["등록만 해 둔다 — 이슈로 남긴다", "등록하고 바로 띄운다 — 세션이 고친다", "기록만 남긴다 — 이슈를 안 만든다"]
HELD = f"{tracker.NO_LAUNCH_TAG},{tracker.DISPOSE_HOLD_TAG}"
BUNDLE = (f"{tracker.DECISION_PREFIX} 설계 묶음 — 줄이 빽빽하다 — 볼 것 2: 시안 /issues/1 — "
          "1) 자리: 위에 둔다 (권장) / 아래에 둔다 · 2) 줄 간격: 좁게 (권장, 더 많이 선다) / 넓게 · 기본값(답 없으면): 없음 — 기다린다")


@pytest.fixture(autouse=True)
def _no_live(monkeypatch):
    """산 세션 표 대역 — `live.add(<이슈>)` 로 산 세션을 둔다."""
    got = set()
    monkeypatch.setattr(decisions, "_live_issues", lambda conn, ids: got & set(ids))
    return got


def _at(conn, did, at):
    conn.execute("UPDATE issue_decision SET answered_at=? WHERE id=?", (at, did))
    conn.commit()
    return did


def _decide(conn, iid, *, title="줄 간격", opts=OPTS, opt=1, kind="fork", why="목록이 빽빽하다", body="", at="2026-12-29T14:00:00"):
    did, _seq = decisions.record_self_decision(conn, iid, title=title, chose=opts[opt - 1],
                                               over=opts[:opt - 1] + opts[opt:], why=why, opt=opt, body=body)
    if kind is not None:
        settle.record(conn, did, iid, kind, opt, "settled", now=at)
    return _at(conn, did, at)


def _default(conn, iid, title="답이 없던 물음", at="2026-12-29T14:00:00"):
    did = tracker.add_decision(conn, iid, title=title, body="b", options=["가", "나"], default_opt=1)
    tracker.answer_decision(conn, did, answer="가", answer_opt=1, by="default-auto")
    return _at(conn, did, at)


def _bundle(conn, iid, pick=1, at="2026-12-29T14:00:00"):
    """승인 카드 하나 — 둘째 물음이 접혔던 갈림길이다."""
    d = tracker.parse_decision(BUNDLE)
    did = tracker.add_decision(conn, iid, title=d["title"], body=BUNDLE, options=d["options"])
    settle.record(conn, did, iid, "fork", 1, "asked", q=2)
    assert decisions.handle_answer(did, {"b0": ["0"], "b1": [str(pick - 1)]})[0] == 200
    settle.note_answer(conn, did, {2: pick}, folded=(2,))
    return _at(conn, did, at)


def _close(conn, iid):
    conn.execute("UPDATE issue SET state='done' WHERE id=?", (iid,))
    conn.commit()


def _made(conn, did, **kw):
    made = new_issue(conn, "버튼 겹침", **kw)
    conn.execute("UPDATE settled SET made_issue=? WHERE did=?", (made, did))
    conn.commit()
    return made


def _groups(conn, day=TODAY, inside=None, now=NOW):
    return settled_page.groups(conn, day, inside, now=now)


def _dids(rows):
    return [(r["did"], r["q"]) for r in rows]


def _render(conn, day="", inside=None, now=NOW, token="tok", **kw):
    return settled_page.render(conn, token, day=day, inside=inside, now=now, **kw)


def _row(h, key):
    """그 행의 `<li>` — 판(`<template>`)까지."""
    return re.search(rf'<li [^>]*data-row="{re.escape(str(key))}".*?</template></li>', h, re.S)[0]


def _text(h):
    return html_.unescape(" ".join(re.sub(r"<[^>]+>", " ", re.sub(r'<span class="msr[^>]*>[a-z_]+</span>', "", h)).split()))


def _panel(h, key):
    return re.search(r"<template>(.*?)</template>", _row(h, key), re.S)[1]


# ---- 묶음 ----

def test_four_groups_and_folds(conn):
    iid = new_issue(conn, "목록 고치기")
    fork = _decide(conn, iid)
    out = _decide(conn, iid, title="[판 밖 등록] 버튼 겹침", opts=REG, kind="outside")
    small = _decide(conn, iid, title="변수 이름", kind=None)
    folded = _bundle(conn, iid)
    auto = _default(conn, iid)
    g = _groups(conn)
    assert list(g) == ["said", "settled", "outside", "small", "auto", "bare"]
    assert _dids(g["settled"]) == [(fork, 0)] and _dids(g["outside"]) == [(out, 0)] and _dids(g["auto"]) == [(auto, 0)]
    assert sorted(_dids(g["small"])) == sorted([(small, 0), (folded, 2)])
    h = _render(conn)
    heads = re.findall(r'<(h3|summary) class="ev-gh"[^>]*>.*?<b>([^<]*)</b><span class="num">(\d+)</span>', h)
    assert heads == [("h3", "묻지 않고 정한 것", "1"), ("h3", "판 밖 발견", "1"),
                     ("summary", "작은 갈림길", "2"), ("summary", "답이 없어 제안대로 된 것", "1")]
    assert "<details" in h and not re.search(r"<details[^>]* open", h)


def test_dispositions_are_outside_rows(conn, origin_bound, monkeypatch):
    """위임 처분(효과 줄)은 자체 결정 행으로 서고 뒤집을 보기를 가진다. 처리 줄이 이은 이슈가 받는 곳이다."""
    tracker.set_src("cli", "issue-dispose", origin_bound.sid)
    fields = {"title": "버튼이 글을 덮는다", "body": "폰에서 단추가 겹친다", "why": "이번 판과 파일이 다르다", "size": "S"}
    code, said = disposition.act(conn, "등록만", origin_bound.iid, fields, origin_bound.sid, agents=origin_bound.agents)
    assert code == 200, said
    code, said = disposition.act(conn, "기록만", origin_bound.iid, {**fields, "title": "여백이 다르다"}, origin_bound.sid,
                                 agents=origin_bound.agents)
    assert code == 200, said
    tracker.clear_src()
    now = tracker._now()
    g = _groups(conn, now[:10], now=now)
    assert [r["title"] for r in g["outside"]] == ["여백이 다르다", "버튼이 글을 덮는다"] and not g["small"]
    made = max(r[0] for r in conn.execute("SELECT id FROM issue_task"))
    h = _render(conn, now=now)
    p = _text(_panel(h, g["outside"][1]["did"]))
    assert f"등록해 둔 #{made} — 새 이슈를 만들지 않고 그 이슈를 닫거나, 보류가 풀리면 띄운다." in p
    assert p.count("뒤집기") >= 2


def test_only_the_leading_mark_is_dropped_from_the_title(conn):
    did = _decide(conn, new_issue(conn, "발견처"), title="[판 밖 등록] 「[판 밖 등록]」 머리가 두 번 선다", opts=REG, kind="outside")
    [r] = _groups(conn)["outside"]
    assert (r["did"], r["title"]) == (did, "「[판 밖 등록]」 머리가 두 번 선다")


@pytest.mark.parametrize("kind", disposition.KINDS)
def test_real_dispositions_group_with_and_without_their_decision(conn, origin_bound, kind):
    """제목과 효과 줄의 꼴은 `disposition` 이 정한다 — 그쪽이 바뀌면 여기서 진다."""
    tracker.set_src("cli", "issue-dispose", origin_bound.sid)
    code, said = disposition.act(conn, kind, origin_bound.iid, {
        "title": "버튼이 글을 덮는다", "body": "폰에서 단추가 겹친다", "why": "이번 판과 파일이 다르다", "size": "S"},
        origin_bound.sid, agents=origin_bound.agents)
    assert code == 200, said
    tracker.clear_src()
    now = tracker._now()
    g = _groups(conn, now[:10], now=now)
    [r] = g["outside"]
    assert r["title"] == "버튼이 글을 덮는다" and r["did"] and not g["small"]
    conn.execute("DELETE FROM issue_decision WHERE id=?", (r["did"],))
    conn.commit()
    [r] = _groups(conn, now[:10], now=now)["outside"]
    assert (r["did"], r["title"], r["pick"]) == (0, "버튼이 글을 덮는다", kind)


def test_real_coordinator_approval_is_outside(conn):
    cid = tracker.create(conn, "큰 일", size="L", tags=tracker.COORD_TAG)
    tracker.coord_slot_set(conn, "", COORD_BG, 1)
    tracker.answer_decision(conn, _ask_plan(conn, cid), answer="이대로 승인", answer_opt=1, by="user")
    code, said = disposition.approve(conn, cid, dict(F), COORD_BG, bin_="/wd/bin")
    assert code == 200, said
    now = tracker._now()
    g = _groups(conn, now[:10], now=now)
    assert [bool(r["did"]) for r in g["outside"]] == [True] and not g["small"]


def test_box_registration_has_no_decision_and_still_shows(conn):
    iid, new = new_issue(conn, "발견처"), new_issue(conn, "버튼 겹침")
    disposition.box_record(conn, iid, new, "버튼 겹침", "abcd1234")
    now = tracker._now()
    [r] = _groups(conn, now[:10], now=now)["outside"]
    assert (r["did"], r["title"], r["pick"]) == (0, "버튼 겹침", "등록만")


def test_disposition_line_without_a_decision_has_no_options(conn):
    iid = new_issue(conn, "발견처")
    tracker.set_src("dispose", "기록만", "")
    tracker.add_log(conn, iid, "[위임 처분] 기록만 「주인 없는 줄」")
    tracker.clear_src()
    conn.execute("UPDATE issue_log SET at='2026-12-29T14:00:00' WHERE text LIKE '[위임 처분]%'")
    conn.commit()
    [r] = _groups(conn)["outside"]
    assert (r["did"], r["title"], r["pick"]) == (0, "주인 없는 줄", "기록만")
    h = _render(conn)
    li = _row(h, r["key"])
    assert "data-flip" not in li and "data-opt" not in li and 'data-reask="0"' in li


def test_answered_flips_and_changed_forks_are_hidden(conn):
    """사람이 답한 결정에 붙은 빈 종류의 줄(물러난 뒤집기)과, 승인하며 사람이 바꾼 갈림길은 세션이 정한 것이 아니다."""
    iid = new_issue(conn, "목록 고치기")
    did = tracker.add_decision(conn, iid, title="[뒤집음] 줄 간격", body="b", options=OPTS)
    tracker.answer_decision(conn, did, answer=OPTS[1], answer_opt=2, by="user")
    settle.record(conn, did, iid, "", 2, "asked")
    _at(conn, did, "2026-12-29T14:00:00")
    _bundle(conn, iid, pick=2)
    assert not any(_groups(conn).values())


def test_reopened_leaves_the_sheet(conn):
    iid = new_issue(conn, "목록 고치기")
    did = _decide(conn, iid)
    assert decisions.handle_reopen(did, {})[0] == 200
    assert not any(_groups(conn).values())


def test_order_open_issue_first(conn):
    done, a, b = (new_issue(conn, t) for t in ("끝난 이슈", "열린 이슈 가", "열린 이슈 나"))
    d1 = _decide(conn, done, at="2026-12-29T19:30:00")
    a1 = _decide(conn, a, at="2026-12-29T09:00:00")
    b1 = _decide(conn, b, at="2026-12-29T12:00:00")
    a2 = _decide(conn, a, title="다른 물음", at="2026-12-29T18:00:00")
    _close(conn, done)
    assert _dids(_groups(conn)["settled"]) == [(a2, 0), (a1, 0), (b1, 0), (d1, 0)]


# ---- 날 ----

def test_window_is_evening_to_evening(conn):
    iid = new_issue(conn, "목록 고치기")
    old = _decide(conn, iid, title="그제 저녁 전", at="2026-12-28T18:30:00")
    night = _decide(conn, iid, title="어제 저녁 뒤", at="2026-12-28T18:30:01")
    late = _decide(conn, iid, title="오늘 알림 뒤", at="2026-12-29T19:10:00")
    assert settled_page.evening(conn) == "18:30"
    assert _dids(_groups(conn)["settled"]) == [(late, 0), (night, 0)]           # 오늘 것은 지금까지다
    assert _dids(_groups(conn, "2026-12-28")["settled"]) == [(old, 0)]
    tomorrow = "2026-12-30T09:00:00"
    assert _dids(_groups(conn, TODAY, now=tomorrow)["settled"]) == [(night, 0)]
    assert _dids(_groups(conn, "2026-12-30", now=tomorrow)["settled"]) == [(late, 0)]


def test_evening_follows_the_batch_schedule(conn):
    assert [("*", settled_page.EVENING)] == batch.CATALOG[settled_page.JOB]["seed"]
    batch.ensure_catalog_jobs(conn, now="2026-12-29T08:00:00")
    job = tracker.batch_job_by_key(conn, settled_page.JOB)
    [s] = tracker.batch_schedules(conn, job["id"])
    tracker.batch_sched_set(conn, s["id"], "*", "21:15")
    assert settled_page.evening(conn) == "21:15"


def _day_links(h):
    return {a: html_.unescape(u) for u, a in re.findall(r'<a class="ev-ib" href="([^"]*)" aria-label="([^"]*)"', h)}


def test_day_moves_within_seven_days(conn):
    h = _render(conn)
    assert "<h2>12월 29일</h2>" in h
    assert _day_links(h) == {"앞 날": "/decisions?f=revert&day=2026-12-28"}
    h = _render(conn, "2026-12-28")
    assert "<h2>12월 28일</h2>" in h
    assert _day_links(h) == {"앞 날": "/decisions?f=revert&day=2026-12-27", "다음 날": "/decisions?f=revert"}
    h = _render(conn, "2026-12-22")
    assert _day_links(h) == {"다음 날": "/decisions?f=revert&day=2026-12-23"}
    for bad in ("2026-12-21", "2026-12-30", "내일", "2026-13-01", "20261228", "2026-W52-1"):
        assert "<h2>12월 29일</h2>" in _render(conn, bad), bad


def test_render_page_reads_day_from_the_address(conn):
    y = datetime.date.today() - datetime.timedelta(days=1)
    h = decisions.render_page("tok", {"f": ["revert"], "day": [y.isoformat()]})
    assert f"<h2>{y.month}월 {y.day}일</h2>" in h


# ---- 빈 날, 브레이크 ----

def test_empty_day_and_brake_band(conn):
    h = _render(conn)
    t = _text(h)
    assert "오늘은 그대로 두면 된다. 세션이 묻지 않고 정한 것이 생기면 여기로 모인다. 어제 것 보기" in t
    assert "ev-band" not in h
    why = {"at": "2026-12-29T18:12:00", "text": "「화면 세부」 종류를 껐다 — 본 8건 가운데 2건이 뒤집혔다(다시 묻는 비율 20%)"}
    tracker.setting_set(conn, settle.OFF_WHY + "screen", json.dumps(why, ensure_ascii=False))
    h = _render(conn)
    assert ("「화면 세부」는 오늘부터 다시 묻는다. 본 것 8건 가운데 2건을 뒤집어 다시 묻는 비율 20퍼센트를 넘었다. "
            "설정에서 다시 켜기") in _text(h)
    assert 'href="/settings#sec-g-settle"' in h
    assert "ev-band" not in _render(conn, "2026-12-27")
    assert "12월 29일부터 다시 묻는다" in _text(_render(conn, now="2026-12-30T10:00:00", day=TODAY))


def test_brake_text_of_the_real_brake_is_read(conn):
    """띠의 글은 `settle.brake` 가 적은 까닭에서 수를 읽는다 — 그쪽 문장이 바뀌면 여기서 진다."""
    iid = new_issue(conn, "목록 고치기")
    for n in range(8):
        did = _decide(conn, iid, title=f"물음 {n}")
        settle.mark_seen(conn, [did])
        if n < 4:
            conn.execute("UPDATE settled SET pick=2 WHERE did=?", (did,))
    assert settle.brake(conn, "fork", now="2026-12-29T19:00:00")
    assert "「설계 갈림길」은 오늘부터 다시 묻는다. 본 것 8건 가운데 4건을 뒤집어 다시 묻는 비율 20퍼센트를 넘었다." in _text(_render(conn))


# ---- 수 한 줄 ----

def _log(conn, iid, text, at, src="cli"):
    tracker.set_src(src, "", "")
    tracker.add_log(conn, iid, text)
    tracker.clear_src()
    conn.execute("UPDATE issue_log SET at=? WHERE id=(SELECT MAX(id) FROM issue_log)", (at,))
    conn.commit()


def test_numbers_line(conn):
    iid = new_issue(conn, "발견처")
    _decide(conn, iid, title="[판 밖 등록] 버튼 겹침", opts=REG, kind="outside")
    _log(conn, iid, f"{disposition.REJECT_HEAD} 등록만 「가」 — 상한: 넘었다", "2026-12-29T10:00:00")
    _log(conn, iid, f"{disposition.REJECT_HEAD} 등록만 「나」 — 위험: db", "2026-12-28T10:00:00")
    _log(conn, iid, disposition.RELEASE_LINE, "2026-12-29T09:10:00", disposition.BATCH_SRC)
    _log(conn, iid, disposition.RELEASE_LINE, "2026-12-28T09:10:00", disposition.BATCH_SRC)
    for n in range(3):
        did = tracker.add_decision(conn, iid, title=f"{disposition.SAMPLE_TITLE} — {n}", body="b", options=["맞다", "틀리다"])
        tracker.answer_decision(conn, did, answer="맞다", answer_opt=1, by="user")
        conn.execute("UPDATE issue_decision SET created='2026-12-29T09:00:00' WHERE id=?", (did,))
    conn.commit()
    h = _render(conn)
    sec = h[h.index("판 밖 발견"):]
    line = sec[:sec.index("</section>")]
    line = line[line.index('class="ev-gf'):]
    assert "거절 1 상한 1 풀림 1 표본 대조 3건 가운데 3건 일치 맡길 거리" in _text(line) and 'href="/delegate"' in line
    assert "<summary>거절 1" in line and "위험" not in line                      # 까닭은 펴면 선다
    past = _render(conn, "2026-12-28")                                          # 지난 날의 수에 그 뒤의 것은 안 든다
    assert "거절 1 위험 1 풀림 1" in _text(past) and "상한" not in past and "표본 대조" not in past


def test_unreported_held_issue_is_named(conn):
    held = new_issue(conn, "묶여 있는 이슈", tags=HELD)
    h = _render(conn)
    assert f"#{held}" in _text(h) and f'href="/issues/{held}' in h
    assert f"#{held}" not in _text(_render(conn, "2026-12-28"))


# ---- 받는 곳 ----

def _recv(conn, did):
    return _text(re.search(r"다른 보기를 누르면 받는 곳</p>(<p.*?</p>)", _panel(_render(conn), did), re.S)[1])


def _end(kind):
    def do(conn, made):
        assert tracker.update(conn, made, state="done", end_kind=kind)
    return do


def _runs(conn, made):
    tracker.add_session(conn, made, "i9x1", claude_sid=SID, bg_id=SID[:8], at="2999-01-01T00:00:00")
    _live()


def _hold(conn, iid):
    tracker.update(conn, iid, state="hold")


def _held_tags(conn, made):
    for t in HELD.split(","):
        tracker.add_issue_tag(conn, made, t)


# 이미 생긴 이슈의 상태마다 — 화면이 말하는 줄, 그리고 띄우기(2)·닫기(3)·글로 뒤집으면 정말 되는 것 `(상태, 답의 글)`
_IDLE = (("issue", "을 띄웠다"), ("issue", "을 닫았다"), ("issue", "이 받았다"))
_ENDED = (("issue", "이미 닫혀"), ("issue", "이미 닫혀"), ("followup", "후속 이슈"))
MADE = {
    "idle": (lambda c, i: None, "등록해 둔 #{n} — 새 이슈를 만들지 않고 그 이슈를 띄우거나 닫는다.", _IDLE),
    "awaiting": (_held_tags, "등록해 둔 #{n} — 새 이슈를 만들지 않고 그 이슈를 닫거나, 보류가 풀리면 띄운다.",
                 (("issue", "보류가 풀릴 때"), ("issue", "을 닫았다"), ("issue", "보류가 풀릴 때"))),
    "blocked": (_hold, "등록해 둔 #{n} — 사람이 보류했다. 닫기만 되고 지금은 안 뜬다.",
                (("wait", "보류"), ("issue", "을 닫았다"), ("wait", "보류"))),
    "running": (_runs, "지금 도는 #{n} — 이미 돌고 있어 띄우거나 닫지 않는다. 글로 적으면 그 세션이 받는다.",
                (("issue", "이미 돌고 있다"), ("failed", "돌고 있어 닫지 않았다"), ("issue", "이 받았다"))),
    "완료": (_end("완료"), "이미 끝난 #{n} — 바꿀 것이 없다. 글로 적으면 후속 이슈가 떠서 바꾼다.", _ENDED),
    "인계": (_end("인계"), "이미 끝난 #{n} — 바꿀 것이 없다. 글로 적으면 후속 이슈가 떠서 바꾼다.", _ENDED),
    "절단": (_end("절단"), "닫아 둔 #{n} — 띄우거나 남기면 다시 연다. 글로 적으면 후속 이슈가 떠서 바꾼다.",
           (("issue", "을 띄웠다"), ("issue", "이미 닫혀"), ("followup", "후속 이슈"))),
}


@pytest.mark.parametrize("how", [0, 1, 2], ids=["launch", "drop", "text"])
@pytest.mark.parametrize("state", MADE)
def test_receiver_of_a_made_issue_matches_the_flip(conn, launches, posts, monkeypatch, state, how):      # noqa: F811
    put, line, results = MADE[state]
    iid = new_issue(conn, "목록 고치기")
    did = _decide(conn, iid, title="[판 밖 등록] 버튼 겹침", opts=REG, kind="outside")
    made = _made(conn, did)
    put(conn, made)
    if state == "blocked":              # 발사 대역은 발사 문을 안 거친다
        launches.line = "launch-held: 사람이 보류했다"
    was = tracker.get(conn, made)["state"]
    assert _recv(conn, did) == line.format(n=made)
    got = settle.flip(conn, did, **({"text": "폰에서만 고쳐라"} if how == 2 else {"opt": how + 2}))
    want, word = results[how]
    assert got["state"] == want and word in got["text"], got
    if want == "followup":              # 후속이 떴으면 그 번호를 댄다
        kid = settleflip.open_follow(conn, made)
        assert _recv(conn, did).endswith(f"글로 적으면 후속 이슈 {josa(f'#{kid}', '이', '가')} 바꾼다.")
    if state == "절단" and how == 0:
        assert (was, tracker.get(conn, made)["state"]) == ("done", "open")


@pytest.mark.parametrize("block, why", [
    (_other_open, "답을 기다리는 결정이 있다"),
    (lambda c, i: tracker.add_issue_tag(c, i, "wait:push"), "push 를 기다린다"),
    (lambda c, i: (tracker.add_issue_tag(c, i, "wait:merge"),
                   c.execute("UPDATE issue SET parent_id=? WHERE id=?", (new_issue(c, "먼저 갈 것"), i)), c.commit()), "머지를 기다린다"),
    (lambda c, i: (c.execute("UPDATE issue SET archived_until='2999-01-01' WHERE id=?", (i,)), c.commit()), "01-01 까지 보관 중이다"),
    (_hold, "사람이 보류했다"),
    (lambda c, i: (c.execute("UPDATE issue SET archived_until='2999-01-01', wait_since='2026-12-01' WHERE id=?", (i,)), c.commit()),
     "다시 챙길 날 01-01(화)이 걸려 있다"),
    (lambda c, i: (c.execute("UPDATE issue_session SET origin='attach' WHERE issue_id=?", (i,)), c.commit()), "관제소가 띄운 적이 없다"),
    (lambda c, i: None, ""),
    # 한 번도 안 뜬 이슈는 재개를 안 거치고 곧바로 뜬다 — 표식과 열린 결정이 막지 않는다
    (lambda c, i: (c.execute("DELETE FROM issue_session WHERE issue_id=?", (i,)), tracker.add_issue_tag(c, i, "wait:push"),
                   _other_open(c, i)), ""),
], ids=["decision", "push", "merge", "archive", "hold", "recheck", "hand", "free", "never"])
def test_receiver_of_a_waiting_issue_matches_the_flip(conn, launches, posts, block, why):      # noqa: F811
    """열린 이슈가 기다리면 새 회차가 안 뜬다 — 화면이 뒤집기와 같은 까닭을 먼저 말한다."""
    iid = new_issue(conn, "목록 고치기")
    tracker.add_session(conn, iid, f"i{iid}x1", claude_sid=SID, bg_id=SID[:8], skip_perms=1, notify=1)
    did = _decide(conn, iid)
    block(conn, iid)
    want = f"{why}. 지금은 안 뜨고, 뒤집은 것은 다음 회차가 읽는다." if why else "새 회차가 떠서 바꾼다."
    assert _recv(conn, did) == f"#{iid} 의 다음 회차 — {want}"
    assert settle.flip(conn, did, opt=2)["state"] == ("wait" if why else "round") and bool(launches.calls) != bool(why)

def test_receiver_line(conn, _no_live):
    live, opened, done = (new_issue(conn, t) for t in ("도는 이슈", "열린 이슈", "닫힌 이슈"))
    d = {k: _decide(conn, i) for k, i in (("live", live), ("open", opened), ("done", done))}
    d["reg"] = _decide(conn, opened, title="[판 밖 등록] 버튼 겹침", opts=REG, kind="outside")
    made = _made(conn, d["reg"])
    d["launch"] = _decide(conn, opened, title="버튼 이슈를 띄울까", opts=REG, opt=2, kind="launch")
    _made(conn, d["launch"], tags=f"{HELD},{tracker.DISPOSE_LAUNCH_TAG}")
    _close(conn, done)
    _no_live.add(live)

    def recv(k):
        return _recv(conn, d[k])
    assert recv("live") == "지금 도는 세션 — 하던 일에 이어서 바꾼다."
    assert recv("open") == f"#{opened} 의 다음 회차 — 새 회차가 떠서 바꾼다."
    assert recv("done") == f"새로 뜨는 후속 이슈 — #{done} 은 끝났다. 후속 이슈가 떠서 바꾼다."
    assert recv("reg") == f"등록해 둔 #{made} — 새 이슈를 만들지 않고 그 이슈를 띄우거나 닫는다."
    assert recv("launch") == "아직 안 뜬 이슈 — 만들어 둔 이슈를 고른 대로 바꾼다. 세션은 뜨지 않는다."
    kid = new_issue(conn, "뒤집은 것", parent_id=done, src=("child", f"#{done} {settleflip.FOLLOW_SRC}"))
    assert recv("done") == f"방금 뜬 후속 이슈 #{kid} — #{done} 은 끝났고, 먼저 뜬 후속 이슈가 함께 바꾼다."


@pytest.mark.parametrize("state", ["완료", "절단"])
def test_receiver_of_a_closed_made_issue_names_the_origin_for_fixing_here(conn, launches, posts, state):      # noqa: F811
    """생긴 이슈가 닫혔어도 「이 판에서 고친다」 로 바꾸면 원래 이슈가 받는다(`settleflip` 의 `back`) — 줄이 먼저 말한다."""
    iid = new_issue(conn, "목록 고치기")
    did = _decide(conn, iid, title="[판 밖 등록] 버튼 겹침", opts=[*REG, "이 판에서 고친다"], kind="outside")
    made = _made(conn, did)
    MADE[state][0](conn, made)
    origin = josa(f"#{iid}", "이", "가")
    said = {"완료": f"「이 판에서 고친다」 쪽으로 바꾸면 {origin} 받고, 다른 보기로는 바꿀 것이 없다.",
            "절단": f"띄우거나 남기면 다시 연다. 「이 판에서 고친다」 쪽으로 바꾸면 {origin} 받는다."}[state]
    assert f"#{made} — {said} 글로 적으면 후속 이슈가 떠서 바꾼다." in _recv(conn, did)
    got = settle.flip(conn, did, opt=4)
    assert got["state"] in ("session", "round") and got["href"] == f"/issues/{iid}", got
    assert tracker.get_decision(conn, got["did"])["issue_id"] == iid
    assert "쪽으로 바꾸면" not in _recv(conn, did)        # 이미 그 보기다


def _will_launch(conn, made):
    _held_tags(conn, made)
    tracker.add_issue_tag(conn, made, tracker.DISPOSE_LAUNCH_TAG)


BACK = "「이 판에서 고친다」 쪽으로 바꾸면 그 이슈를 닫고 #{o} 의 다음 회차가 받는다 — "


@pytest.mark.parametrize("waiting", [False, True], ids=["free", "origin-waits"])
@pytest.mark.parametrize("put, line", [
    (_will_launch, "아직 안 뜬 이슈 — " + BACK + "{how} 다른 보기로는 만들어 둔 이슈만 바꾸고 세션은 뜨지 않는다."),
    (_held_tags, "등록해 둔 #{n} — 새 이슈를 만들지 않고 그 이슈를 닫거나, 보류가 풀리면 띄운다. " + BACK + "{how}"),
    (_hold, "등록해 둔 #{n} — 사람이 보류했다. 닫기만 되고 지금은 안 뜬다. " + BACK + "{how}"),
    (lambda c, i: None, "등록해 둔 #{n} — 새 이슈를 만들지 않고 그 이슈를 띄우거나 닫는다. " + BACK + "{how}"),
], ids=["will-launch", "held", "blocked", "idle"])
def test_receiver_says_which_option_goes_to_the_origin(conn, launches, posts, put, line, waiting):      # noqa: F811
    """생긴 이슈가 열려 있어도 「이 판에서 고친다」 는 그 이슈를 닫고 원래 이슈의 회차를 띄운다."""
    iid = new_issue(conn, "목록 고치기")
    tracker.add_session(conn, iid, f"i{iid}x1", claude_sid=SID, bg_id=SID[:8], skip_perms=1, notify=1)
    did = _decide(conn, iid, title="버튼 이슈를 띄울까", opts=[*REG, "이 판에서 고친다"], opt=2, kind="launch")
    made = _made(conn, did)
    put(conn, made)
    if waiting:
        tracker.add_issue_tag(conn, iid, "wait:push")
    how = "push 를 기다린다. 지금은 안 뜨고, 뒤집은 것은 다음 회차가 읽는다." if waiting else "새 회차가 떠서 바꾼다."
    assert _recv(conn, did) == line.format(n=made, o=iid, how=how)
    got = settle.flip(conn, did, opt=4)
    assert got["state"] == ("wait" if waiting else "round") and got["href"] == f"/issues/{iid}", got
    assert [i for i, _by in launches.calls] == ([] if waiting else [iid])
    assert (tracker.get(conn, made)["state"], tracker.get(conn, made)["end_kind"]) == ("done", "절단")


def test_receiver_names_the_running_session_of_the_origin(conn, _no_live):
    iid = new_issue(conn, "목록 고치기")
    did = _decide(conn, iid, title="버튼 이슈를 띄울까", opts=[*REG, "이 판에서 고친다"], opt=2, kind="launch")
    _will_launch(conn, _made(conn, did))
    _no_live.add(iid)
    assert f"그 이슈를 닫고 #{iid} 의 지금 도는 세션이 받는다 — 하던 일에 이어서 바꾼다. 다른 보기로는" in _recv(conn, did)


def test_receiver_of_a_running_made_issue_says_to_stop_it_first(conn, launches, posts):      # noqa: F811
    iid = new_issue(conn, "목록 고치기")
    did = _decide(conn, iid, title="[판 밖 등록] 버튼 겹침", opts=[*REG, "이 판에서 고친다"], kind="outside")
    made = _made(conn, did)
    _runs(conn, made)
    assert _recv(conn, did).endswith("글로 적으면 그 세션이 받는다. 「이 판에서 고친다」 쪽으로 바꾸려면 그 세션을 먼저 끈다.")
    got = settle.flip(conn, did, opt=4)
    assert got["state"] == "failed" and "그 세션을 끈 뒤 다시 누른다" in got["text"] and launches.calls == []


# ---- 행과 판 ----

def test_unlaunched_row_says_which_morning(conn):
    iid = new_issue(conn, "목록 고치기")
    fresh = _decide(conn, iid, title="버튼 이슈를 띄울까", opts=REG, opt=2, kind="launch")          # 막 정해 이슈가 아직 없다
    only = _decide(conn, iid, title="다른 이슈를 띄울까", opts=REG, opt=1, kind="launch")
    gone = _decide(conn, iid, title="뜬 이슈", opts=REG, opt=2, kind="launch")
    _made(conn, gone)
    h = _render(conn)
    assert "내일 아침 뜸" in _row(h, fresh)
    assert "아침 뜸" not in _row(h, only) and "아침 뜸" not in _row(h, gone)
    assert "아침 뜸" not in _render(conn, TODAY, now="2026-12-30T10:00:00")       # 이슈를 안 만든 채 지난 날


@pytest.mark.parametrize("settled, now, said", [
    ("2026-12-29T14:00:00", "2026-12-29T15:00:00", "내일"),        # 저녁 전에 정했고 저녁 전에 본다
    ("2026-12-29T14:00:00", "2026-12-29T20:00:00", "내일"),        # 그날 저녁에 알렸다
    ("2026-12-29T14:00:00", "2026-12-30T00:30:00", "오늘"),        # 자정을 넘겨 본다
    ("2026-12-29T20:00:00", "2026-12-29T21:00:00", "모레"),        # 저녁 알림 뒤에 정했다 — 다음 저녁에 알린다
    ("2026-12-29T20:00:00", "2026-12-30T00:30:00", "내일"),
    ("2026-12-29T14:00:00", "2026-12-30T12:00:00", "내일"),        # 그 아침이 지났는데 아직 안 떴다
])
def test_morning_follows_the_two_jobs(conn, settled, now, said):
    did = _decide(conn, new_issue(conn, "목록 고치기"), opts=REG, opt=2, kind="launch", at=settled)
    _made(conn, did, tags=f"{HELD},{tracker.DISPOSE_LAUNCH_TAG}")
    day = "2026-12-29" if settled < "2026-12-29T18:30" else "2026-12-30" if now >= "2026-12-30" else TODAY
    assert re.findall(r"(\S+) 아침 뜸", _text(_row(_render(conn, day, now=now), did))) == [said] * 2      # 넓은 화면 몫과 폰 몫


def test_morning_time_is_the_release_job(conn):
    assert [("*", settled_page.MORNING)] == batch.CATALOG[settled_page.RELEASE_JOB]["seed"]
    batch.ensure_catalog_jobs(conn, now="2026-12-29T08:00:00")
    [s] = tracker.batch_schedules(conn, tracker.batch_job_by_key(conn, settled_page.RELEASE_JOB)["id"])
    tracker.batch_sched_set(conn, s["id"], "*", "07:00")
    at = "2026-12-29T14:00:00"
    assert str(settled_page.launch_day(conn, at, "2026-12-30T06:59:00")) == "2026-12-30"
    assert str(settled_page.launch_day(conn, at, "2026-12-30T07:00:00")) == "2026-12-31"


def test_flipped_row_shows_state_and_new_pick(conn, monkeypatch):
    iid = new_issue(conn, "목록 고치기")
    did, text, bad = _decide(conn, iid), _decide(conn, iid, title="글로"), _decide(conn, iid, title="못 전함")
    import settleflip
    monkeypatch.setattr(settleflip, "_send", lambda c, i, d: ("session", "전했다"))
    assert settle.flip(conn, did, opt=2)["state"] == "session"
    settle.flip(conn, text, text="더 촘촘하게")
    monkeypatch.setattr(settleflip, "_send", lambda c, i, d: ("failed", "전하지 못했다"))
    settle.flip(conn, bad, opt=3)
    assert len(_groups(conn)["settled"]) == 3
    h = _render(conn)
    li = _row(h, did)
    assert 'data-first="1"' in li and 'data-pick="2"' in li and 'data-state="session"' in li
    assert "세션이 받음" in li and "넓게" in _text(li.split("<template>")[0]) and "좁게" not in li.split("<template>")[0]
    p = _panel(h, did)
    tags = re.findall(r'data-opt="(\d)" aria-pressed="(\w+)".*?class="ev-act">([^<]*)<', p, re.S)
    assert tags[:3] == [("1", "false", "되뒤집기"), ("2", "true", "뒤집음"), ("3", "false", "뒤집기")]
    li = _row(h, text)
    assert 'data-pick="0"' in li and 'data-text="더 촘촘하게"' in li and "글로 적음 — 더 촘촘하게" in _text(li)
    assert "전하지 못함" in _row(h, bad) and 'data-state="failed"' in _row(h, bad)
    assert "뒤집음 3" in _text(h) and "3건 가운데 3건 뒤집음" in _text(h)


def _said(conn, did):
    """행의 상태 글과 「열기」가 가는 이슈."""
    li = _row(_render(conn), did)
    said = _text(re.search(r'<div class="ev-rs">(.*?)</div>', li, re.S)[1])
    foot = li[li.index('class="ev-pf"'):]
    assert said in _text(foot)
    return said, int(re.search(r'href="/issues/(\d+)">열기', foot)[1])


@pytest.mark.parametrize("pick", [{"opt": 2}, {"text": "더 촘촘하게"}], ids=["opt", "text"])
def test_state_of_a_flip_on_its_own_issue(conn, launches, posts, monkeypatch, pick):      # noqa: F811
    opened, done, waits, going = (new_issue(conn, t) for t in ("열린 이슈", "닫힌 이슈", "보류한 이슈", "가는 이슈"))
    d = [_decide(conn, i) for i in (opened, done, waits, going)]
    _close(conn, done)
    _hold(conn, waits)
    assert settle.flip(conn, d[0], **pick)["state"] == "round" and _said(conn, d[0]) == ("다음 회차가 뜸", opened)
    assert settle.flip(conn, d[1], **pick)["state"] == "followup"
    kid = settleflip.open_follow(conn, done)
    assert _said(conn, d[1]) == (f"후속 이슈 {josa(f'#{kid}', '이', '가')} 뜸", kid)
    launches.line = "launch-held: 사람이 보류했다"
    assert settle.flip(conn, d[2], **pick)["state"] == "wait" and _said(conn, d[2]) == ("기다리는 중", waits)
    monkeypatch.setattr(settleflip, "_wrap_up", lambda *a: "")          # 전하다 죽었다 — 선점한 채 남는다
    settle.flip(conn, d[3], **pick)
    assert _said(conn, d[3]) == ("보내는 중", going)


HERE = "이 판에서 고친다"


@pytest.mark.parametrize("put, pick, said", [
    ("idle", {"opt": 2}, "{n}{이} 뜸"), ("idle", {"opt": 3}, "{n}{을} 닫음"), ("idle", {"text": "폰에서만 고쳐라"}, "{n} 에 글을 더함"),
    ("idle", {"text": "띄운다"}, "{n} 에 글을 더함"),
    ("awaiting", {"opt": 2}, "기다리는 이슈를 바꿈"), ("awaiting", {"text": "폰에서만 고쳐라"}, "기다리는 이슈를 바꿈"),
    ("완료", {"opt": 2}, "{n}{은} 이미 끝남"), ("완료", {"opt": 3}, "{n}{은} 이미 끝남"),
], ids=["launch", "drop", "text", "text-like-an-option", "held", "held-text", "done-launch", "done-drop"])
def test_state_of_a_flip_on_a_made_issue(conn, launches, posts, put, pick, said):      # noqa: F811
    did = _decide(conn, new_issue(conn, "목록 고치기"), title="[판 밖 등록] 버튼 겹침", opts=REG, kind="outside")
    made = _made(conn, did)
    MADE[put][0](conn, made)
    assert settle.flip(conn, did, **pick)["state"] == "issue"
    num = f"#{made}"
    want = said.format(n=num, 이=josa(num, "이", "가")[len(num):], 을=josa(num, "을", "를")[len(num):], 은=josa(num, "은", "는")[len(num):])
    assert _said(conn, did) == (want, made)


def test_state_of_picking_register_or_here(conn, launches, posts):      # noqa: F811
    """「글을 더함」은 글로 뒤집은 것만이다 — 보기로 남기거나 넘긴 것은 그렇게 말한다."""
    iid = new_issue(conn, "목록 고치기")
    back = _decide(conn, iid, title="버튼 이슈를 띄울까", opts=REG, opt=2, kind="launch")
    left = _made(conn, back)
    here = _decide(conn, iid, title="[판 밖 등록] 버튼 겹침", opts=[*REG, HERE], kind="outside")
    took = _made(conn, here)
    assert settle.flip(conn, back, opt=1)["state"] == "issue" and _said(conn, back) == (f"{josa(f'#{left}', '을', '를')} 남겨 둠", left)
    _close(conn, iid)
    assert settle.flip(conn, here, opt=4)["state"] == "issue"
    assert _said(conn, here) == (f"{josa(f'#{took}', '이', '가')} 받음", took)


def test_panel_order_and_contract(conn):
    text, hints = decisions.compose_decision(
        title="줄 간격", goal="목록을 읽기 쉽게 한다", bg=["목록이 빽빽해 훑기 어렵다"], see=["시안 => /issues/1"],
        opts=["좁게 => 한 화면에 더 선다", "넓게 => 읽기 편하다"], pick=1, why="눈이 덜 아프다")
    assert not hints
    iid = new_issue(conn, "목록 고치기")
    did = _decide(conn, iid, opts=tracker.parse_decision(text)["options"], body=text)
    h = _render(conn, token="tk<1>")
    assert f'data-grace="{decisions.BULK_GRACE_SECONDS}"' in h and 'data-token="tk&lt;1&gt;"' in h and 'data-seen="/decisions/seen"' in h
    li = _row(h, did)
    for want in (f'data-did="{did}"', 'data-q="0"', f'data-addr="{iid}.1"', f'data-flip="/decisions/{did}/flip"',
                 'data-first="1"', 'data-pick="1"', 'data-state=""', 'data-reask="1"', f'data-ids="{iid}"', f'data-at="{did}"'):
        assert want in li, want
    p = _panel(h, did)
    t = _text(p)
    order = [t.index(w) for w in (f"#{iid}.1 설계 갈림길 14:00", "줄 간격", "목록 고치기", "다른 보기를 누르면 받는 곳", "세션이 정함",
                                  "글로 적어 뒤집기", "다시 묻게 하기", "세션이 권한 까닭", "눈이 덜 아프다", "배경", "목록이 빽빽해 훑기 어렵다", "시안")]
    assert order == sorted(order)
    assert f'<form class="rev" action="/decisions/{did}/reopen" method="post">' in p


def test_folded_fork_panel(conn):
    iid = new_issue(conn, "목록 고치기")
    did = _bundle(conn, iid)
    h = _render(conn)
    li = _row(h, f"{did}.2")
    assert 'data-q="2"' in li and 'data-reask="0"' in li and "form" not in _panel(h, f"{did}.2")
    t = _text(_panel(h, f"{did}.2"))
    assert "줄 간격" in t and "더 많이 선다" in t and "줄이 빽빽하다" in t and "시안" in t and "위에 둔다" not in t


def test_self_decided_reason_is_the_body(conn):
    iid = new_issue(conn, "목록 고치기")
    did = _decide(conn, iid, kind=None, why="둘 가운데 짧다")
    t = _text(_panel(_render(conn), did))
    assert "세션이 권한 까닭 둘 가운데 짧다" in t and "배경" not in t


def test_text_is_escaped(conn):
    iid = new_issue(conn, "<b>이슈</b>")
    _decide(conn, iid, title="<i>물음</i>", opts=["<u>가</u>", "나"], why="<s>까닭</s>")
    h = _render(conn)
    assert not re.search(r"<(b>이슈|i>물음|u>가|s>까닭)", h)


# ---- 거르기 ----

def test_scope_and_filter_kept(conn):
    a, b = new_issue(conn, "여기 이슈"), new_issue(conn, "저기 이슈")
    da, db = _decide(conn, a), _decide(conn, b)
    assert _dids(_groups(conn, inside=lambda i: i == b)["settled"]) == [(db, 0)]
    h = _render(conn, inside=lambda i: i == a)
    assert f'data-row="{da}"' in h and f'data-row="{db}"' not in h
    page = decisions.render_page("tok", {"f": ["revert"], "q": ["여기"]})
    assert "data-wd-fbar" in page and 'value="여기"' in page and 'aria-current="true"' in page
    li = _row(_render(conn), da)
    assert re.search(r'data-title="[^"]*줄 간격[^"]*여기 이슈', li)            # 필터 칸이 번호, 물음, 이슈 제목으로 거른다
    assert "data-wd-fgroup" in h


def test_filter_name_and_open_view_line(conn):
    iid = new_issue(conn, "목록 고치기")
    _decide(conn, iid, at=tracker._now())
    h = decisions.render_page("tok", {})
    assert dict(decisions._FILTERS)["revert"] == "세션이 정한 것" and "되돌릴 수 있음" not in h
    assert '<a href="/decisions?f=revert">세션이 정한 것 1건</a>' in h


# ---- 본 것 ----

def _seen(did):
    c = tracker.connect()
    try:
        return c.execute("SELECT seen_at FROM settled WHERE did=?", (did,)).fetchone()[0]
    finally:
        c.close()


def test_seen_only_by_person(conn, monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: "TOK")
    iid = new_issue(conn, "목록 고치기")
    did, other = _decide(conn, iid, at=tracker._now()), _decide(conn, iid, title="안 본 것")
    with LiveConsole() as lc:
        assert lc.get("/decisions?f=revert")[0] == 200 and _seen(did) == ""          # 그리기만으로는 본 것이 아니다
        assert lc.post("/decisions/seen", {"dids": str(did)}, token="wrong")[0] == 403 and _seen(did) == ""
        head = {"Content-Type": "application/x-www-form-urlencoded", "X-Watchdog-Src": "cli:issue-ask", "X-Watchdog-Session": "abcd1234"}
        assert lc.request("POST", "/decisions/seen", head, f"token=TOK&dids={did}".encode())[0] == 403 and _seen(did) == ""
        code, _loc, body = lc.post("/decisions/seen", {"dids": f"{did},x,{'9' * 5000}"}, token="TOK")
        assert code == 200 and json.loads(body) == {"ok": True}
        assert _seen(did) and _seen(other) == ""
        first = _seen(did)
        b = "beacon"
        parts = "".join(f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'
                        for k, v in {"token": "TOK", "dids": f"{did},{other}"}.items()) + f"--{b}--\r\n"
        status = lc.request("POST", "/decisions/seen", {"Content-Type": f"multipart/form-data; boundary={b}"}, parts.encode())[0]
        assert status == 200 and _seen(other) and _seen(did) == first
    assert not console._human_press("/decisions/seen", {})


# ---- 시킨 말과 다르게 한 것(이슈 #20836) — 사람 글은 모두 지어낸 글이다 ----

@pytest.fixture
def word(conn, monkeypatch):
    """글을 받은 이슈와 맡은 이슈. 글은 `_say` 가 넣는다."""
    capture_notes(monkeypatch)
    tracker.setting_set(conn, said.SINCE, "2026-12-20T00:00:00")
    return new_issue(conn, "재는 이슈"), new_issue(conn, "맡은 이슈")


def _say(conn, iid, text="게이트도 줄여 줘", n=1, at="2026-12-29T13:33:00"):
    mid = f"c{n:08x}"
    cid = tracker.add_session_chat(conn, iid, SID, mid, "socket", text, ())
    conn.execute("UPDATE issue_session_chat SET created=? WHERE id=?", (at, cid))
    conn.commit()
    return mid


def _off(conn, iid, mid, act="안함", what="게이트 줄이기", now="안 한다", why="그쪽이 먼저 시작했다", at="2026-12-29T14:00:00", **kw):
    return _at(conn, said.mark(conn, iid, mid, act, what=what, now=now, why=why, **kw)["did"], at)


def _outside(li):
    """판을 뺀 행의 글."""
    return _text(li.split("<template>")[0])


def test_group_names_and_order(conn, word):
    assert tuple(settled_page.GROUPS) == ("said", "settled", "outside", "small", "auto", "bare")
    assert settled_page.GROUPS["said"] == "시킨 말과 다르게 한 것" and settled_page.GROUPS["bare"] == "어떻게 했는지 안 적힌 말"
    iid, _to = word
    did = _off(conn, iid, _say(conn, iid))
    _say(conn, iid, "달력도 봐 줘", 2, "2026-12-29T07:00:00")
    _decide(conn, iid)
    g = _groups(conn)
    assert _dids(g["said"]) == [(did, 0)] and not g["small"] and [r["key"] for r in g["bare"]] == ["c00000002"]
    h = _render(conn)
    assert re.findall(r'data-group="(\w+)"', h) == ["said", "settled", "bare"]
    assert '<section class="ev-g" data-group="said"' in h and '<details class="ev-g" data-group="bare"' in h


def test_said_panel_order(conn, word):
    iid, to = word
    did = _off(conn, iid, _say(conn, iid), "넘김", to=to)
    li = _row(_render(conn), did)
    assert f"#{iid} 게이트 줄이기 #{to}" in _outside(li) and "시킨 말과 다르게" not in _outside(li)
    assert 'data-reask="0"' in li and re.search(r'data-title="[^"]*게이트도 줄여 줘', li)          # 내가 한 말로도 거른다
    p = _panel(_render(conn), did)
    t = _text(p)
    order = [t.index(w) for w in (f"#{iid}.1 넘김 14:00", said.title("게이트 줄이기", said.moved_now(to)), "재는 이슈", "내가 한 말 12-29 13:33", "대화에서 보기",
                                  "게이트도 줄여 줘", "다르게 한 까닭", "그쪽이 먼저 시작했다", "뒤집으면 받는 곳", "세션이 한 대로 둔다", "지금",
                                  "말한 대로 한다", "글로 적어 뒤집기")]
    assert order == sorted(order)
    assert "현 상태 유지" not in t and "다시 묻게 하기" not in t and "세션이 정함" not in t and "form.rev" not in p and "<form" not in p
    assert f'href="/issues/{iid}/talk#m-c00000001"' in p
    assert re.search(rf'<a [^>]*href="/issues/{to}"', p[p.index('class="ev-lab">다르게'):]) is None            # 까닭에 번호가 없으면 링크도 없다


def test_reason_numbers_are_links(conn, word):
    iid, to = word
    did = _off(conn, iid, _say(conn, iid), why=f"#{to} 가 이미 고치고 있다")
    assert re.search(rf'<a [^>]*href="/issues/{to}"', _panel(_render(conn), did))


@pytest.mark.parametrize("act, what", [("일부", "뺀 것까지 한다"), ("미룸", "늦추지 않고 지금 한다"), ("안함", "하지 않은 것을 한다")])
def test_what_flipping_does(conn, word, act, what):
    iid, _to = word
    did = _off(conn, iid, _say(conn, iid), act)
    assert f"말한 대로 한다 {what} 뒤집기" in _text(_panel(_render(conn), did))


@pytest.mark.parametrize("done, spot", [(False, "#2 는"), (True, "#3 은")])       # 조사는 손으로 적는다 — 같은 함수로 지으면 틀려도 같이 틀린다
def test_flipping_a_handover_says_what_the_taker_does(conn, word, done, spot):
    iid, to = word
    if done:
        to = new_issue(conn, "끝낸 이슈")
    assert spot.split()[0] == f"#{to}"
    did = _off(conn, iid, _say(conn, iid), "넘김", to=to)
    if done:
        _close(conn, to)
    want = f"{spot} {'이미 끝났다' if done else '멈추지 않는다'}. 어떻게 합칠지는 받은 세션이 정한다"
    assert f"말한 대로 한다 {want} 뒤집기" in _text(_panel(_render(conn), did))


def test_said_text_is_escaped_and_gone_text_is_named(conn, word):
    iid, _to = word
    did = _off(conn, iid, _say(conn, iid, "<b>굵게</b>\n둘째 줄"), what="<i>굵기</i>", why="<s>까닭</s>")
    h = _render(conn)
    assert not re.search(r"<(b>굵게|i>굵기|s>까닭)", h) and "&lt;b&gt;굵게&lt;/b&gt;\n둘째 줄" in _panel(h, did)
    conn.execute("DELETE FROM issue_session_chat")
    conn.commit()
    p = _panel(_render(conn), did)
    assert "(지워진 글)" in _text(p) and "대화에서 보기" not in p


def test_the_word_of_an_old_row_stands_when_the_gate_is_off(conn, word):
    import defaults
    iid, _to = word
    did = _off(conn, iid, _say(conn, iid))
    _say(conn, iid, "달력도 봐 줘", 2, "2026-12-29T07:00:00")
    defaults.put(conn, said.GATE, "0")
    h = _render(conn)
    assert "게이트도 줄여 줘" in _panel(h, did) and 'data-group="bare"' not in h


def test_word_from_a_decision_answer_links_to_that_answer(conn, word):
    iid, _to = word
    ask = tracker.add_decision(conn, iid, title="자리", body="", options=["위", "아래"])
    tracker.answer_decision(conn, ask, answer="아래에 두고 게이트도 줄여", answer_opt=2, by="user")
    _at(conn, ask, "2026-12-29T13:00:00")
    did = _off(conn, iid, f"dec-{ask}")
    p = _panel(_render(conn), did)
    assert f'href="/issues/{iid}/talk#m-dec-{ask}"' in p and "내가 한 말 12-29 13:00" in _text(p)


@pytest.mark.parametrize("pick, act, short, line", [
    ({"opt": 2}, None, "세션이 받음", "말한 대로 한다"),
    ({"opt": 2}, "그대로", "말한 대로 시작함", "지금 한다"),
    ({"text": "반만 해라"}, "그대로", "적은 대로 시작함", "지금 한다"),
    ({}, "그대로", "그 뒤 말한 대로 함", "지금 한다"),
])
def test_said_row_state(conn, word, launches, posts, monkeypatch, pick, act, short, line):      # noqa: F811
    iid, _to = word
    mid = _say(conn, iid)
    did = _off(conn, iid, mid)
    monkeypatch.setattr(settleflip, "_send", lambda c, i, d: ("session", "전했다"))
    if pick:
        mid = f"dec-{settle.flip(conn, did, **pick)['did']}"
    if act:
        said.mark(conn, iid, mid, act, line="지금 한다")
    li, t = _row(_render(conn), did), said.result(conn, conn.execute("SELECT * FROM settled WHERE did=?", (did,)).fetchone())["text"]
    assert t.partition(" — ")[0] == short and f"게이트 줄이기 {line}" in _outside(li) and short in _outside(li)
    assert ("세션의 답 지금 한다" in _text(_panel(_render(conn), did))) == (act is not None)


def test_again_links_to_the_new_row(conn, word, launches, posts, monkeypatch):      # noqa: F811
    iid, _to = word
    did = _off(conn, iid, _say(conn, iid))
    monkeypatch.setattr(settleflip, "_send", lambda c, i, d: ("session", "전했다"))
    flipped = settle.flip(conn, did, opt=2)["did"]
    new = _off(conn, iid, f"dec-{flipped}", "미룸", now="내일 한다", at="2026-12-29T19:00:00")
    h = _render(conn)
    assert "또 다르게 함" in _outside(_row(h, did))
    assert f'href="/decisions?f=revert&amp;day=2026-12-30&amp;row={new}"' in _panel(h, did)
    p = _text(_panel(h, new))                    # 새 줄도 처음 시킨 말을 보인다
    assert "게이트도 줄여 줘" in p and "뒤집으며 한 말" in p and "대화에서 보기 말한 대로 한다" in p


def test_replaced_row_is_not_listed(conn, word):
    iid, to = word
    mid = _say(conn, iid)
    old = _off(conn, iid, mid)
    new = _off(conn, iid, mid, "넘김", to=to)
    g = _groups(conn)
    assert _dids(g["said"]) == [(new, 0)] and not any(r["did"] == old for rows in g.values() for r in rows)
    assert f'data-open-row="{new}"' in _render(conn, row=str(old))


def test_open_view_does_not_count_a_replaced_row(conn, word):
    iid, to = word
    mid = _say(conn, iid)
    for act, kw in (("안함", {}), ("넘김", {"to": to})):
        _off(conn, iid, mid, act, at=tracker._now(), **kw)
    assert '<a href="/decisions?f=revert">세션이 정한 것 1건</a>' in decisions.render_page("tok", {})


# ---- 알림이 가리킨 줄 ----

def test_row_in_the_address_opens_that_row(conn, word):
    iid, _to = word
    did = _off(conn, iid, _say(conn, iid), at="2026-12-27T14:00:00")
    h = _render(conn, day="2026-12-27", row=str(did))
    assert f'data-open-row="{did}"' in h and "<h2>12월 27일</h2>" in h and "못 찾았다" not in h
    assert f'data-open-row="{did}"' in _render(conn, row=str(did))                   # 날이 틀려도 그 줄이 서는 날을 연다
    for bad in ("x", "", "1.2", "-1", "9" * 5000, "²"):
        h = _render(conn, row=bad)
        assert "data-open-row" not in h and "못 찾았다" not in h, bad[:9]
    h = _render(conn, row="99999")
    assert "알림이 가리킨 줄을 못 찾았다" in h and "data-open-row" not in h


def test_row_out_of_the_shown_repository_still_opens(conn, word):
    iid, other = word
    did, by = _off(conn, iid, _say(conn, iid)), _decide(conn, iid)
    h = _render(conn, inside=lambda i: i == other, row=str(did))
    assert f'data-open-row="{did}"' in h and f'data-row="{did}"' in h and f'data-row="{by}"' not in h


def test_kept_row_stays_on_a_second_draw(conn, word):
    """알림으로 연 뒤 주소에는 `keep=` 만 남는다(이슈 #20836) — 저장소 밖 줄은 그대로 서고, 판을 다시 열거나 날을 끌어오지 않는다."""
    iid, other = word
    did, by = _off(conn, iid, _say(conn, iid)), _decide(conn, iid)
    inside = lambda i: i == other
    h = _render(conn, inside=inside, keep=str(did))
    assert f'data-row="{did}"' in h and f'data-row="{by}"' not in h and "data-open-row" not in h and "못 찾았다" not in h
    assert f'data-row="{did}"' not in _render(conn, inside=inside)
    away = _render(conn, day="2026-12-27", inside=inside, keep=str(did))                 # 다른 날로 가면 안 따라온다
    assert "<h2>12월 27일</h2>" in away and f'data-row="{did}"' not in away
    for bad in ("x", "1.2", "-1", "9" * 5000, "99999"):
        h = _render(conn, inside=inside, keep=bad)
        assert f'data-row="{did}"' not in h and "못 찾았다" not in h, bad[:9]


def test_render_page_reads_keep_from_the_address(conn, word, monkeypatch):
    iid, _to = word
    did = _off(conn, iid, _say(conn, iid), at=tracker._now())
    got, real = [], settled_page.render
    monkeypatch.setattr(settled_page, "render", lambda *a, **k: got.append(k.get("keep")) or real(*a, **k))
    decisions.render_page("tok", {"f": ["revert"], "keep": [str(did)]})
    assert got == [str(did)]


def test_row_of_a_moved_issue_opens_the_new_number(conn, word, monkeypatch):
    iid, to = word
    old, new = _off(conn, iid, _say(conn, iid)), _decide(conn, to)
    monkeypatch.setattr(decisions, "_moved", lambda c, did: tracker.get_decision(c, new) if did == old else None)
    assert f'data-open-row="{new}"' in _render(conn, row=str(old))
    assert f'data-row="{new}"' in _render(conn, inside=lambda i: False, keep=str(old))


def test_render_page_reads_row_from_the_address(conn, word):
    iid, _to = word
    did = _off(conn, iid, _say(conn, iid), at=tracker._now())
    assert f'data-open-row="{did}"' in decisions.render_page("tok", {"f": ["revert"], "row": [str(did)]})


# ---- 안 적힌 말 ----

def test_unmarked_words_stand_only_on_the_newest_day(conn, word, monkeypatch):
    iid, to = word
    ended, late = _say(conn, iid, "<b>달력</b>도 봐 줘", 1, "2026-12-29T19:00:00"), _say(conn, to, "색도 봐 줘", 2, "2026-12-29T07:00:00")
    monkeypatch.setattr(said, "_live_issues", lambda conn, ids: {to} & set(ids))
    h = _render(conn)
    li = _row(h, ended)
    assert "data-flip" not in li and "ev-opt" not in li and "글로 적어" not in li and "<b>달력" not in li
    t = _text(_panel(h, ended))
    assert "어떻게 했는지 안 적힌 말" in t and "세션이 끝남 받은 세션이 끝났는데, 이 말을 어떻게 했는지 남기지 않았다." in t and "대화에서 보기" in t
    assert "12시간 지남 12시간이 지나도록 이 말을 어떻게 했는지 남기지 않았다." in _text(_panel(h, late))
    assert 'data-group="bare"' not in _render(conn, day="2026-12-28")
    assert 'data-group="bare"' not in _render(conn, inside=lambda i: False)


def test_head_count_leaves_out_unmarked_words(conn, word, monkeypatch):
    """안 적힌 말은 뒤집을 것이 없다 — 「틀린 것만 뒤집는다」의 수에 안 든다."""
    iid, _to = word
    monkeypatch.setattr(said, "_live_issues", lambda conn, ids: set())
    _say(conn, iid, "색도 봐 줘", 2, "2026-12-29T07:00:00")
    h = _render(conn)
    assert 'data-group="bare"' in h and "data-count" not in h
    _off(conn, iid, _say(conn, iid))
    assert "1건 — 틀린 것만 뒤집는다" in _text(_render(conn))


def test_no_evening_in_the_day_names(conn, word):
    iid, _to = word
    _off(conn, iid, _say(conn, iid))
    _off(conn, iid, _say(conn, iid, "달력도", 2), at="2026-12-28T14:00:00")
    assert "저녁" not in _text(_render(conn)) and "어제 것 보기" in _text(_render(conn))
    t = _text(_render(conn, day="2026-12-28"))
    assert "저녁" not in t and "12월 27일 것 보기" in t and "오늘 것 보기" in t
