"""이슈 상세 시간순 기록(이슈 #1081, 계획서 #1055 §5.3) — 조립기 `timeline.events`, 렌더, 상세 교체.

세 층을 잰다.

1. 조립기 — 사건이 시각 오름차순이고, 같은 시각이면 계획서의 차례(등록 → 회차 시작 → 로그 → 결정 → 커밋 →
   리포트 → 머지 → 후속 → 회차 끝)다. 묶기: 같은 분의 결정 물음 한 상자, 물음을 만든 로그는 따로 안 냄,
   같은 회차의 연속 커밋 넷 이상은 한 사건.
2. 렌더 — 세로선 구조(`.tl`·`.tli`·`.tcard`), 상세는 새것이 위이고 셋만 편다(이슈 #2309, `?editlog=` 가 접힌 것이면 열림).
   `newest` 를 안 주면 시간 순이고 접지 않는다(작업 흐름 패널).
3. 절별 대조표(태스크 5) — #1049 꼴 픽스처에서 **옛 절이 보이던 글**(리포트 제목, 커밋 sha, 로그 본문, 회차
   대화 링크, 판정, 머지 큐 번호)이 새 상세 html 에 모두 있고, 사건이 새것부터 선다."""
import re

import pytest

import commits
import issues
import sessionref
import timeline
import tracker
import ui


@pytest.fixture(autouse=True)
def _no_git_scan(monkeypatch):
    # 커밋 자동 수집(git 스캔)은 이 그물의 재료가 아니다 — 등록분만으로 잰다.
    monkeypatch.setattr(commits, "discover", lambda iid: ([], ""))


def _at(conn, table, rid, col, at):
    conn.execute(f"UPDATE {table} SET {col}=? WHERE id=?", (at, rid))


def _commit(conn, iid, sha, at, subject, branch="worktree-i1049-phase3-plan", source="merge"):
    cur = conn.execute(
        "INSERT INTO issue_commit (issue_id, sha, subject, at, branch, source, recorded)"
        " VALUES (?,?,?,?,?,?,?)", (iid, sha, subject, at, branch, source, at[:19]))
    return cur.lastrowid


T = "2026-10-13T"


def _issue_1049_like():
    """#1049 의 모양 — 회차 둘, 같은 분의 결정 물음 셋과 그 답, 사람 댓글, 기계 로그, 커밋 셋(회차 1에 하나,
    회차 2에 둘), 리포트, 머지된 요청, 후속 하나. 시각은 라이브 #1049 의 것을 줄여 옮겼다."""
    conn = tracker.connect()
    iid = tracker.create(conn, "[1/6] 관제소 분리 3단계 설계 판", size="M", src=("cli", "issue-new", "0db72a91"))
    _at(conn, "issue", iid, "created", T + "14:17:06")
    s1 = tracker.add_session(conn, iid, "t1", "26de7d30-3390-425c-b43c-a2997be80504", "26de7d30",
                             model="opus", effort="high")
    s2 = tracker.add_session(conn, iid, "t2", "eba85a2d-08e8-4e11-8004-86930245fe72", "eba85a2d")
    _at(conn, "issue_session", s1, "created", T + "14:17:39")
    _at(conn, "issue_session", s2, "created", T + "14:44:33")
    conn.execute("UPDATE issue_session SET verdict='ok', verdict_at=?, verdict_note='계획서대로'"
                 " WHERE id=?", (T + "14:40:00", s1))
    decs, asks = [], []
    for n, title in enumerate(("3단계 트랙 합격선", "판 나누기", "리터럴 그물 도입 시점")):
        at = T + f"14:30:5{5 + n}"
        lid = tracker.add_log(conn, iid, f"[결정 필요] {title} — 1) 기본값 {n} 2) 다른 길 {n}",
                              src=("cli", "issue-decide", "26de7d30"))
        _at(conn, "issue_log", lid, "at", at)
        did = tracker.add_decision(conn, iid, log_id=lid, title=title, body="b",
                                   options=(f"기본값 {n}", f"다른 길 {n}"), at=at)
        decs.append(did)
        asks.append(lid)
    logs = {}
    logs["resume"] = tracker.add_log(conn, iid, "[결정 재개 표식] 세션이 켰다 — 답하면 이어 발사한다",
                                     src=("cli", "issue-wait", "26de7d30"))
    _at(conn, "issue_log", logs["resume"], "at", T + "14:31:13")
    for n, (did, at) in enumerate(zip(decs, ("14:43:29", "14:43:47", "14:44:03"))):
        tracker.answer_decision(conn, did, answer=f"1) 기본값 {n}", answer_opt=1, by="user", at=T + at)
        lid = tracker.add_log(conn, iid, f"[결정] 물음 {n} → 1) 기본값 {n}", src=("web", "답 폼"))
        _at(conn, "issue_log", lid, "at", T + at)
        logs[f"ans{n}"] = lid
    logs["human"] = tracker.add_log(conn, iid, "사람이 쓴 댓글\n둘째 줄", src=("web", "댓글 폼"))
    _at(conn, "issue_log", logs["human"], "at", T + "14:45:00")
    logs["done"] = tracker.add_log(conn, iid, "[완료] 3단계 계획서 승인 반영 — 리포트 956",
                                   src=("cli", "issue-close", "eba85a2d"))
    _at(conn, "issue_log", logs["done"], "at", T + "14:48:53")
    shas = ["aa14a0e3a9d6dc5bb0d3caff35b17e7fcf118bb9", "9bfd6ba11947d03808c389383ced41c069e6c6b0",
            "42d17576e05919ae203603467c5427851aa3f49d"]
    _commit(conn, iid, shas[0], T + "14:24:13+09:00", "[#1049] 구현 계획서 초안")
    _commit(conn, iid, shas[1], T + "14:46:02+09:00", "[#1049] 사용자 답 반영")
    _commit(conn, iid, shas[2], T + "14:46:41+09:00", "Merge branch 'main' into worktree-i1049")
    rid = tracker.add_report(conn, iid, "계획서 승인 반영·판 사슬 등록", 853000)
    _at(conn, "issue_report", rid, "created", T + "14:48:42")
    mid = tracker.merge_req_create(conn, iid, "worktree-i1049-phase3-plan", "계획서 문서만 변경",
                                   base="main", repo="claude")
    conn.execute("UPDATE merge_request SET state='merged', detail=?, created=?, updated=? WHERE id=?",
                 ("553f23bcfc4e6f14603b86ae38fb7097c8bc1995 --no-ff", T + "14:46:30", T + "14:54:56", mid))
    child = tracker.create(conn, "[2/6] 판 A: 설정 기반", size="M", parent_id=iid)
    _at(conn, "issue", child, "created", T + "14:46:12")
    conn.commit()
    conn.close()
    return {"iid": iid, "sessions": (s1, s2), "decs": decs, "asks": asks, "logs": logs, "shas": shas,
            "report": rid, "merge": mid, "child": child}


def _events(iid, **kw):
    conn = tracker.connect()
    try:
        return timeline.events(conn, iid, **kw)
    finally:
        conn.close()


# ── 1. 조립기 ─────────────────────────────────────────────────────────────

def test_events_are_oldest_first_with_the_planned_kinds():
    f = _issue_1049_like()
    evs = _events(f["iid"])
    ats = [e["at"] for e in evs]
    assert ats == sorted(ats)
    kinds = [e["kind"] for e in evs]
    assert kinds[:3] == ["create", "round", "commit"]
    for k in ("dec_q", "dec_a", "log", "report", "merge", "merged", "child"):
        assert k in kinds, k
    assert "round_end" not in kinds            # 끝 시각을 모르면 내지 않는다
    rounds = [e["round"] for e in evs if e["kind"] == "commit"]
    assert rounds == [1, 2, 2]                 # 커밋은 시각으로 회차에 든다(+09:00 을 지역 시각으로 바꿔 견준다)


def test_decisions_in_one_minute_are_one_box_and_their_ask_logs_do_not_repeat():
    f = _issue_1049_like()
    evs = _events(f["iid"])
    qs = [e for e in evs if e["kind"] == "dec_q"]
    assert len(qs) == 1 and [d["id"] for d in qs[0]["rows"]] == f["decs"]     # 한 상자 3건
    log_ids = {e["row"]["id"] for e in evs if e["kind"] == "log"}
    assert not log_ids & set(f["asks"])       # 물음을 만든 로그는 상자 안에서만
    ans = [len(e["rows"]) for e in evs if e["kind"] == "dec_a"]
    assert ans == [2, 1]                       # 14:43 둘, 14:44 하나 — 같은 분·같은 이의 답은 한 줄
    # 고치기 폼을 편 줄은 따로 선다(폼이 설 자리)
    kept = _events(f["iid"], keep_logs=(f["asks"][1],))
    assert f["asks"][1] in {e["row"]["id"] for e in kept if e["kind"] == "log"}


def test_backfilled_decision_sits_at_its_original_log_not_the_backfill_date():
    """`decisions.backfill` 은 옛 로그에서 결정을 지어 내며 `created`·`answered_at` 에 **채운 날**을 박았다(라이브
    174건). 물음 상자는 물음을 남긴 로그의 자리에 서고, 채워 넣은 답(`backfill`)은 채운 날에 답 줄을 안 낸다."""
    conn = tracker.connect()
    iid = tracker.create(conn, "옛 이슈", size="S")
    _at(conn, "issue", iid, "created", "2026-08-01T09:00:00")
    ask = tracker.add_log(conn, iid, "[결정 필요] 옛 물음 — 1) 가 2) 나")
    _at(conn, "issue_log", ask, "at", "2026-08-01T10:00:00")
    done = tracker.add_log(conn, iid, "[완료] 닫음")
    _at(conn, "issue_log", done, "at", "2026-08-02T10:00:00")
    did = tracker.add_decision(conn, iid, log_id=ask, title="옛 물음", body="b", options=("가", "나"),
                               at="2026-09-08T12:00:00")
    tracker.answer_decision(conn, did, answer="가", answer_opt=1, by="backfill", at="2026-09-08T12:00:01")
    conn.commit()
    evs = timeline.events(conn, iid)
    kept = timeline.events(conn, iid, keep_logs=(ask,))
    conn.close()
    kinds = [e["kind"] for e in evs]
    assert kinds == ["create", "dec_q", "log"]               # 상자가 닫힘 로그 앞, 채운 날 답 줄 없음
    assert evs[1]["at"] == "2026-08-01T10:00:00"
    # 두 상태 — 고치기 폼을 편 물음 로그와 상자가 같은 시각이면 차례는 로그(2) → 결정(3)이다
    assert [e["kind"] for e in kept] == ["create", "log", "dec_q", "log"]
    assert kept[1]["row"]["id"] == ask and kept[1]["at"] == kept[2]["at"]


def test_same_second_order_follows_the_plan():
    conn = tracker.connect()
    iid = tracker.create(conn, "동시각", size="S")
    at = "2026-10-13T10:00:00"
    _at(conn, "issue", iid, "created", at)
    sid = tracker.add_session(conn, iid, "t", "s-1", "b1")
    _at(conn, "issue_session", sid, "created", at)
    lid = tracker.add_log(conn, iid, "[메모] 같은 초")
    _at(conn, "issue_log", lid, "at", at)
    _commit(conn, iid, "b" * 40, at + "+09:00", "커밋")
    rid = tracker.add_report(conn, iid, "리포트", 1)
    _at(conn, "issue_report", rid, "created", at)
    mid = tracker.merge_req_create(conn, iid, "br-x", "초록", base="main", repo="claude")
    conn.execute("UPDATE merge_request SET created=?, updated=? WHERE id=?", (at, at, mid))
    child = tracker.create(conn, "후속", size="S", parent_id=iid)
    _at(conn, "issue", child, "created", at)
    conn.commit()
    evs = timeline.events(conn, iid, ends={sid: at})
    conn.close()
    assert [e["kind"] for e in evs] == ["create", "round", "log", "commit", "report", "merge", "child",
                                        "round_end"]


def test_four_consecutive_commits_of_a_round_fold_into_one_event():
    conn = tracker.connect()
    iid = tracker.create(conn, "커밋 무리", size="S")
    _at(conn, "issue", iid, "created", "2026-10-13T09:00:00")
    sid = tracker.add_session(conn, iid, "t", "s-2", "b2")
    _at(conn, "issue_session", sid, "created", "2026-10-13T09:00:01")
    for n in range(5):
        _commit(conn, iid, f"{n:x}" * 40, f"2026-10-13T09:1{n}:00+09:00", f"커밋 {n}")
    lid = tracker.add_log(conn, iid, "[메모] 사이")
    _at(conn, "issue_log", lid, "at", "2026-10-13T09:20:00")
    for n in range(3):          # 셋은 묶지 않는다
        _commit(conn, iid, f"{n + 10:x}" * 20, f"2026-10-13T09:3{n}:00+09:00", f"뒤 커밋 {n}")
    conn.commit()
    evs = timeline.events(conn, iid)
    conn.close()
    kinds = [e["kind"] for e in evs]
    assert kinds == ["create", "round", "commits", "log", "commit", "commit", "commit"]
    grp = evs[2]
    assert len(grp["rows"]) == 5 and grp["round"] == 1


def test_round_ends_only_with_a_real_time_and_not_while_alive(monkeypatch):
    sess = [{"id": 1, "created": "2026-10-13T10:00:00", "bg_id": "aa", "claude_sid": "sid-a"},
            {"id": 2, "created": "2026-10-13T11:00:00", "bg_id": "bb", "claude_sid": "sid-b"},
            {"id": 3, "created": "2026-10-13T12:00:00", "bg_id": "cc", "claude_sid": "sid-c"}]

    class P:
        def by_id(self, ids):
            return {"sid-a": {"last_activity_at": "2026-10-13T01:30:00Z"},     # 10:30 KST
                    "sid-c": {"last_activity_at": "2026-10-13T03:10:00Z"}}

    monkeypatch.setattr(sessionref, "get", lambda: P())
    monkeypatch.setattr(timeline.sessionlist, "_transcript_last", lambda sid: "")
    # 세션 b 는 mangru 행도 대화 기록도 없다 — 끝 시각을 모르니 안 낸다
    assert timeline.round_ends(sess, {}) == {1: "2026-10-13T10:30:00", 3: "2026-10-13T12:10:00"}
    # 아직 도는 세션은 끝이 아니다
    assert 3 not in timeline.round_ends(sess, {"cc": {"state": "working"}})
    # 세션 조회가 실패하면 가장 최근 회차는 모른다
    assert 3 not in timeline.round_ends(sess, None) and 1 in timeline.round_ends(sess, None)
    # bg id 가 없는 최근 회차(커밋·붙이기로 들어온 대화형 세션)는 살았는지 물을 길이 없다
    nobg = sess[:2] + [dict(sess[2], bg_id="")]
    assert 3 not in timeline.round_ends(nobg, {})


# ── 2. 렌더 ───────────────────────────────────────────────────────────────

def _html(iid, **kw):
    code, h = issues.render_issue_detail("tok", iid, **kw)
    assert code == 200
    return h


def _tl(h):
    return h[h.index('<div class="tl"'):h.index('<div class="composer"')]


def test_render_structure_and_boxes():
    f = _issue_1049_like()
    h = _html(f["iid"], agents={})
    tl = _tl(h)
    assert 'role="group"' in tl and tl.count('class="tli') >= 15
    assert 'data-kind="round"' in tl and "1회차 시작" in tl and "2회차 시작" in tl
    # 회차 1(범위 diff·판정), 결정 물음, 리포트 — 곁가지가 없는 회차 2 는 한 줄이다
    assert tl.count('class="tcard"') == 3
    box = tl[tl.index('data-kind="dec_q"'):]
    box = box[:box.index('data-kind=', 20)]
    for lid in f["asks"]:
        assert f'id="log{lid}"' in box       # 딥링크 자리는 상자 안 물음 줄이 진다
        assert f"editlog={lid}#log{lid}" in box
    assert "다른 길 1" in box                 # 물음 로그의 선택지 원문
    # 답 글이 같은 번호로 시작하면 동그라미와 겹치므로 걷는다
    assert '<span class="opt">1</span>기본값 0' in box
    # 작성칸은 타임라인 바로 아래다
    sec = h[h.index('<section class="tlsec"'):]
    assert sec.index('<div class="tl"') < sec.index('<div class="composer"') < sec.index("</section>")


def _n(fragment):
    return len(re.findall(r'class="tli[ "]', fragment))


def _split(h):
    """→ (펴진 것, 접이 안). 접이가 없으면 뒤가 빈 글."""
    head, _sep, rest = _tl(h).partition('<details class="tlmore"')
    mid, _sep, tail = rest.partition("</details><!--/tlmore-->")
    assert _n(tail) == 0
    return head, mid


def _with_events(n):
    """등록 하나와 로그 `n - 1` 개 — 시각을 1분씩 벌린다."""
    conn = tracker.connect()
    iid = tracker.create(conn, "기록 접기", size="S")
    _at(conn, "issue", iid, "created", T + "09:00:00")
    ids = []
    for i in range(1, n):
        ids.append(tracker.add_log(conn, iid, f"기록 글 {i}"))
        _at(conn, "issue_log", ids[-1], "at", T + f"09:{i:02d}:00")
    conn.commit()
    conn.close()
    return iid, ids


def _logs(fragment):
    return [int(x) for x in re.findall(r'id="log(\d+)"', fragment)]


def test_newest_three_are_open_and_the_rest_fold():
    iid, ids = _with_events(5)
    h = _html(iid, agents={})
    head, mid = _split(h)
    assert _logs(head) == ids[:0:-1] and _n(head) == 3               # 새것부터 셋
    assert _logs(mid) == ids[:1] and _n(mid) == 2                    # 가장 이른 로그와 등록
    assert "이전 기록 2건" in mid and "기록 1" in mid and "10-13 09:00~09:01" in mid
    tag = re.search(r'<details class="tlmore"[^>]*>', h).group(0)
    assert 'data-keep-tab="tlmore"' in tag and " open" not in tag    # 기본은 닫힘
    assert 'data-keep="tlmore"' in tag and "data-fresh-ok" in tag    # 폼 제출 뒤 자리, 펴 둔 채 자동 갱신
    sec = h[h.index('<section class="tlsec"'):h.index('<div class="tl"')]
    assert "기록 5 · 새것이 위" in sec


def test_a_single_leftover_is_not_folded():
    """접힐 것이 한 건이면 요약 줄 하나로 바꿔 봐야 줄지 않는다."""
    iid, _ids = _with_events(4)
    head, mid = _split(_html(iid, agents={}))
    assert _n(head) == 4 and mid == ""


def test_editing_a_folded_log_opens_the_fold():
    iid, ids = _with_events(6)
    opened = re.compile(r'<details class="tlmore"[^>]* open>')
    assert opened.search(_html(iid, agents={}, editlog=ids[0]))
    assert not opened.search(_html(iid, agents={}, editlog=ids[-1]))
    # 결정 물음 상자 안의 로그도 같다
    f = _issue_1049_like()
    h = _html(f["iid"], agents={})
    assert f'id="log{f["asks"][0]}"' in _split(h)[1]
    assert opened.search(_html(f["iid"], agents={}, editlog=f["asks"][0]))


def test_render_keeps_time_order_without_folding_by_default():
    iid, ids = _with_events(20)
    h = timeline.render("TOK", iid, _events(iid), log_item=lambda r: f'<div class="tli" id="log{r["id"]}"></div>')
    assert _logs(h) == ids and "tlmore" not in h and "새것이 위" not in h


def test_scan_note_reaches_the_timeline(monkeypatch):
    f = _issue_1049_like()
    monkeypatch.setattr(commits, "discover", lambda iid: ([], "자동 수집이 불완전하다 — 못 읽은 저장소: x"))
    assert "자동 수집이 불완전하다" in _html(f["iid"], agents={})


# ── 3. 절별 대조표(태스크 5) ─────────────────────────────────────────────

def test_every_piece_the_old_sections_showed_is_in_the_new_detail():
    """옛 절(회차 카드, 리포트·커밋 카드, 이전 회차, 회차 이전 기록, 댓글·결정 로그)이 보이던 글이 새 상세에
    다 있다. 기대 글은 **DB 행에서** 뽑는다 — 옛 html 을 긁으면 옛 렌더의 모양을 새 렌더에 강요하게 된다."""
    f = _issue_1049_like()
    h = _html(f["iid"], agents={})
    conn = tracker.connect()
    try:
        logs = tracker.logs(conn, f["iid"])
        reports = tracker.reports_for(conn, f["iid"])
        sess = tracker.sessions_for(conn, f["iid"])
        merges = tracker.merge_reqs_for(conn, f["iid"])
    finally:
        conn.close()
    want = []
    want += [("리포트 제목", ui.esc(r["title"])) for r in reports]
    want += [("리포트 열기", f'/issues/{f["iid"]}/report/{r["id"]}"') for r in reports]
    want += [("커밋 sha", sha[:commits.SHA_SHOW]) for sha in f["shas"]]
    want += [("로그 본문", ui.esc(e["text"]).replace("\n", "<br>")) for e in logs]
    want += [("로그 고치기", f'editlog={e["id"]}#log{e["id"]}') for e in logs]
    want += [("로그 앵커", f'id="log{e["id"]}"') for e in logs]
    want += [("회차 대화", ui.esc(sessionref.get().href(s["claude_sid"]))) for s in sess]
    want += [("회차 bg", s["bg_id"]) for s in sess]
    want += [("판정", "판정: 됐다 — 계획서대로")]
    want += [("머지 큐", f'큐 {m["id"]}') for m in merges]
    want += [("머지 커밋", "553f23bc"), ("머지 초록", "계획서 문서만 변경")]
    want += [("후속", f'#{f["child"]}</a>')]
    missing = [(what, s) for what, s in want if s not in h]
    assert not missing, missing


def test_events_appear_newest_first_in_the_html():
    f = _issue_1049_like()
    tl = _tl(_html(f["iid"], agents={}))
    ats = re.findall(r'data-at="([^"]*)"', tl)
    assert len(ats) >= 15 and ats == sorted(ats, reverse=True)
    # 줄 끝 시각은 HH:MM, 날짜는 띠 한 줄 — 같은 날이면 띠가 하나다
    assert tl.count('class="tlday"') == 1 and "10-13 (화)" in tl
    assert ">14:17</span>" in tl


# --- 결정 상자에서 바로 답하기(이슈 #1219, 마킹 #1218·#1220) ---------------------------------------------

def _one_open_one_answered():
    conn = tracker.connect()
    iid = tracker.create(conn, "결정 이슈", size="S")
    ask = tracker.add_log(conn, iid, "[결정 필요] 열린 물음 — 1) 가 2) 나")
    did = tracker.add_decision(conn, iid, log_id=ask, title="열린 물음", body="열린 물음 — 1) 가 2) 나",
                               options=("가", "나"), default_opt=2)
    done = tracker.add_decision(conn, iid, title="답한 물음", body="b", options=("다", "라"))
    tracker.answer_decision(conn, done, answer="다", answer_opt=1, by="user")
    conn.commit()
    evs = timeline.events(conn, iid)
    conn.close()
    return iid, did, done, evs


def test_open_decision_row_in_the_box_is_a_status_line_with_a_jump():
    """열린 결정 줄은 답 조작 없이 상태 한 줄 + 「결정 대기에서 답하기」(`#d<id>`)다 — 한 결정에 답하는 곳은 결정 대기
    카드 한 곳이다(이슈 #1326 결정 13·30). 알림 딥링크 자리(`id="log<id>"`)와 원문은 그 줄에 그대로 남는다."""
    iid, did, done, evs = _one_open_one_answered()
    html = timeline.render("TOK", iid, evs, log_item=lambda r: "", dec_log=lambda lid: "원문 글",
                           keep=(("back", "issue"), ("iback", "/decisions")))
    box = html[html.index('data-kind="dec_q"'):]
    open_row = box[box.index('class="tq"'):box.index('<div class="tdq-w">')]
    assert f'/decisions/{did}/answer' not in open_row and "<form " not in open_row
    assert f'<a class="jump" href="#d{did}" data-jump="{did}">결정 대기에서 답하기</a>' in open_row
    assert "답 대기 · 제안 2) 나" in open_row
    assert 'id="log' in open_row and '원문 글' in open_row           # 알림 딥링크 자리와 원문은 그대로
    assert "<summary>세션이 남긴 원문</summary>" in open_row
    answered = box[box.index('<div class="tdq-w">'):]
    assert f'/decisions/{done}/answer' not in answered                # 답한 결정엔 답 폼이 없다
    assert '<span class="opt">1</span>다' in answered
    # 답한 결정엔 「다시 열기」(결정 25) — 종전 되돌림 끝점, 상세로 돌아오는 칸을 싣는다
    assert f'action="/decisions/{done}/reopen"' in answered and "다시 열기</button>" in answered
    assert 'name="back" value="issue"' in answered and 'name="iback" value="/decisions"' in answered


def test_open_decision_without_proposal_says_direct_answer():
    conn = tracker.connect()
    iid = tracker.create(conn, "직접", size="S")
    tracker.add_decision(conn, iid, title="물음", body="물음 — 1) 가 2) 나", options=("가", "나"))
    evs = timeline.events(conn, iid)
    conn.close()
    html = timeline.render("TOK", iid, evs, log_item=lambda r: "", dec_log=lambda lid: "")
    assert "답 대기 · 직접 답할 결정" in html


def test_reopen_with_back_issue_returns_to_the_issue_detail():
    import decisions
    iid, _did, done, _evs = _one_open_one_answered()
    code, _b, loc = decisions.handle_reopen(done, {"back": ["issue"], "iback": ["/issues"]})
    assert code == 200 and loc == f"/issues/{iid}"
    conn = tracker.connect()
    assert tracker.get_decision(conn, done)["state"] == "open"
    conn.close()


@pytest.mark.parametrize("iback, want", [
    ("/decisions", "/issues/{iid}?back=/decisions"),
    ("/issues", "/issues/{iid}"),
    ("https://evil.example/", "/issues/{iid}"),                    # BACKS 밖은 목록으로 접힌다
])
def test_answer_with_back_issue_returns_to_the_issue_detail(iback, want):
    import decisions
    iid, did, _done, _evs = _one_open_one_answered()
    code, _b, loc = decisions.handle_answer(did, {"opt": ["1"], "back": ["issue"], "iback": [iback]})
    assert code == 200 and loc == want.format(iid=iid)


def test_answer_without_back_still_goes_to_the_decisions_inbox():
    import decisions
    _iid, did, _done, _evs = _one_open_one_answered()
    assert decisions.handle_answer(did, {"opt": ["1"]})[2] == f"/decisions?d={did}"


def test_detail_decision_card_answers_return_to_the_detail():
    """상세의 결정 대기 카드는 keep 없이 불린다 — 답 폼이 상세로 돌아오는 칸을 싣는다(예전엔 `/decisions` 로 튀었다)."""
    iid, did, _done, _evs = _one_open_one_answered()
    card = issues.decision_card("TOK", iid, "/decisions")
    assert 'name="back" value="issue"' in card and 'name="iback" value="/decisions"' in card


