"""이슈 상세 시간순 기록(이슈 #1081, 계획서 #1055 §5.3) — 조립기 `timeline.events`, 렌더, 상세 교체.

세 층을 잰다.

1. 조립기 — 사건이 시각 오름차순이고, 같은 시각이면 계획서의 차례(등록 → 회차 시작 → 로그 → 결정 → 커밋 →
   리포트 → 머지 → 후속 → 회차 끝)다. 묶기: 같은 분의 결정 물음 한 상자, 물음을 만든 로그는 따로 안 냄,
   같은 회차의 연속 커밋 넷 이상은 한 사건.
2. 렌더 — 상세는 새것부터 한 줄씩이고 뒷정리는 앞줄 밑에, 열다섯째부터는 접이 안이다(이슈 #20621 작업 3, `?editlog=` 가 접힌 것이면 열림).
   `newest` 를 안 주면 시간 순 세로선이고 접지 않는다(작업 흐름의 동작 판 — 떠 둔 HTML 과 글자까지 같다).
3. 절별 대조표(태스크 5) — #1049 꼴 픽스처에서 **옛 절이 보이던 글**(리포트 제목, 커밋 sha, 로그 본문, 회차
   대화 링크, 판정, 머지 큐 번호)이 새 상세 html 에 모두 있고, 사건이 새것부터 선다."""
import datetime as dt
import os
import re
import types

import pytest

import commits
import issues
import sessguard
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


def test_round_ends_waits_for_a_far_round_to_reach_the_mirror(monkeypatch):
    """다른 PC 에 막 띄운 회차는 산 목록(거울)에 아직 없을 수 있다 — 「끝남」이 아니라 모름이다. 거울에 설 때가 지나면 목록에 없는 것은 끝난 것이다."""
    now = dt.datetime.now()
    iso = lambda sec: (now - dt.timedelta(seconds=sec)).isoformat(timespec="seconds")
    z = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    monkeypatch.setattr(sessionref, "get", lambda: type("P", (), {"by_id": lambda self, ids: {"sid-a": {"last_activity_at": z}}})())
    far = [{"id": 1, "created": iso(2), "bg_id": "aa", "claude_sid": "sid-a", "pc": "w1"}]
    assert timeline.round_ends(far, {}) == {}
    assert 1 in timeline.round_ends([dict(far[0], created=iso(sessguard.SEEN_SEC + 5))], {})
    assert 1 in timeline.round_ends(far, {"aa": {"state": "done"}})          # 거울에 섰고 끝났다
    assert 1 in timeline.round_ends([dict(far[0], pc="")], {})               # 이 PC 의 회차는 지금처럼


# ── 2. 렌더 ───────────────────────────────────────────────────────────────

def _html(iid, **kw):
    code, h = issues.render_issue_detail("tok", iid, **kw)
    assert code == 200
    return h


def _tl(h):
    at = h.index('<div class="tl"')
    return h[at:h.index('</section>', at)]      # 쓰기 칸은 기록 머리 아래라 줄 앞이다(이슈 #20621 결정 10) — 칸의 끝까지


def test_render_structure():
    f = _issue_1049_like()
    h = _html(f["iid"], agents={})
    tl = _tl(h)
    assert 'role="group"' in tl and tl.count('class="tli') >= 13 and "tcard" not in tl
    assert "1회차 시작" in tl and "2회차 시작" in tl
    # 답한 결정 셋은 한 줄로 모이고, 물음 로그의 원문·딥링크 자리·고치기는 그 줄 안에 있다
    row = _line(tl, "dec_q")
    assert '결정 물음 3건 <span class="mut">3단계 트랙 합격선</span>' in row
    for lid in f["asks"]:
        assert row.count(f'id="log{lid}"') == 1 and f"editlog={lid}#log{lid}" in row
    assert "다른 길 1" in row and "세션이 남긴 원문" in row
    assert '<span class="opt">1</span>기본값 0' in row      # 답 글이 같은 번호로 시작하면 동그라미와 겹치므로 걷는다
    sec = h[h.index('<section class="card isec tlsec"'):]
    assert sec.index('<div class="ish"><h2 class="card-title">기록</h2>') < sec.index('<div class="composer"') < sec.index('<div class="tl"')


def _line(tl, kind, n=0):
    """그 종류의 n 번째 줄(`.tli`) html."""
    at = [m.start() for m in re.finditer(rf'<div class="tli[^>]*data-kind="{kind}"', tl)][n]
    nxt = re.compile(r'<div class="tl[iu][ "]|<details class="tlg"|<details class="ifo tlmore"').search(tl, at + 5)
    return tl[at:nxt.start() if nxt else None]


def _n(fragment):
    return len(re.findall(r'class="tli[ "]', fragment))


def _split(h):
    """→ (펴진 것, 접이 안). 접이가 없으면 뒤가 빈 글."""
    head, _sep, rest = _tl(h).partition('<details class="ifo tlmore"')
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


def _marks(fragment):
    """줄 단위마다 폭 표지 — 3·6 은 넷째부터·일곱째부터."""
    return [("tl-w3" in c) + ("tl-w6" in c) for c in re.findall(r'<div class="(tlu[^"]*)"', fragment)]


def _left(h):
    """접이가 말하는 수 — {폰 3, 두 칸 6, 세 칸 14: 안 보이는 사건 수}."""
    return {int(w): int(n) for w, n in re.findall(r'class="tlr-n" data-w="(\d+)">(\d+)<', h)}


def test_fourteen_are_drawn_outside_the_fold_and_marked_by_width():
    iid, ids = _with_events(20)
    h = _html(iid, agents={})
    head, mid = _split(h)
    assert _logs(head) == ids[:-15:-1] and _marks(head) == [0] * 3 + [1] * 3 + [2] * 8
    assert _logs(mid) == ids[-15::-1] and _marks(mid) == [0] * 6                       # 접이 안에는 표지가 없다
    assert _left(h) == {3: 17, 6: 14, 14: 6} and f"건 · {ui.fmt_dt(T + '09:00:00')} 부터" in mid   # 해가 바뀌면 연도가 붙는다
    tag = re.search(r'<details class="ifo tlmore"[^>]*>', h).group(0)
    assert 'data-keep-tab="tlmore"' in tag and " open" not in tag and 'data-none=""' in tag
    assert 'data-keep="tlmore"' in tag and "data-fresh-ok" in tag    # 폼 제출 뒤 자리, 펴 둔 채 자동 갱신
    assert '<h2 class="card-title">기록</h2><span class="c">20 · 새것이 위</span>' in h


def test_fold_stands_from_the_fourth_line_and_names_the_widths_without_leftovers():
    """접히는 수가 폭마다 달라 한 건이라도 접이가 선다. 접을 것이 없는 폭은 `data-none` 이 말하고 CSS 가 감춘다."""
    iid, _ids = _with_events(3)
    assert "tlmore" not in _tl(_html(iid, agents={}))
    iid, _ids = _with_events(4)
    h = _html(iid, agents={})
    assert _left(h) == {3: 1, 6: 0, 14: 0} and 'data-none="6 14"' in h
    iid, _ids = _with_events(9)
    h = _html(iid, agents={})
    assert _left(h) == {3: 6, 6: 3, 14: 0} and 'data-none="14"' in h


def _says(*texts):
    """로그를 심고 접이가 말하는 실패 수 — {폭: 수}."""
    iid, _ids = _logged(*texts)
    h = _tl(_html(iid, agents={}))
    return {int(w): int(n) for w, n in re.findall(r'class="tlr-n warn" data-w="(\d+)"> · <span class="msr"[^>]*>warning</span> 실패 (\d+)<', h)}


def test_fold_says_how_many_failures_it_hides_at_each_width():
    """접이 속의 실패는 접이의 줄이 말한다 — 폭마다 감추는 것이 달라 수도 따로고, 그 폭에서 보이는 실패는 세지 않는다."""
    plain = [f"기록 글 {i}" for i in range(20)]
    assert _says(*plain) == {}                                       # 실패가 없으면 말도 없다
    assert _says("[발사 실패] 옛것", *plain) == {3: 1, 6: 1, 14: 1}
    assert _says(*plain, "[발사 실패] 새것") == {}                   # 맨 앞줄은 어느 폭에서도 보인다
    assert _says(*plain[:4], "[발사 실패] 넷째", *plain[:3]) == {3: 1}
    assert _says("[완료] 끝", "[배포] a — rc=2", *plain[:7]) == {3: 1, 6: 1}      # 뒷정리 묶음 속의 실패


def _logged(*texts, src=("cli", "x", "")):
    """등록 하나와 그 글들의 로그 — 1분씩 벌린다. (이슈, 로그 번호들)"""
    conn = tracker.connect()
    iid = tracker.create(conn, "기록 줄", size="S", src=("web", "시험"))
    _at(conn, "issue", iid, "created", T + "09:00:00")
    ids = [tracker.add_log(conn, iid, t, src=src) for t in texts]
    for n, lid in enumerate(ids, 1):
        _at(conn, "issue_log", lid, "at", T + f"09:{n:02d}:00")
    conn.commit()
    conn.close()
    return iid, ids


def _groups(tl):
    return [(int(bad), re.sub(r"<[^>]+>", "", re.sub(r'<span class="msr.*?</span>', "", s)))
            for bad, s in re.findall(r'<details class="tlg" data-fail="(\d+)"[^>]*><summary>(.*?)</summary>', tl)]


def test_cleanup_hangs_under_the_line_and_says_what_is_inside():
    iid, ids = _logged("[완료] 끝냈다", "[push] a → origin/main — rc=0 · x", "[배포] a — rc=0 · 배포 완료", "[인계 잠금] 닫음",
                       "[잔여] 다음", "[배포] a — rc=2 · 죽음", "[워크트리 보관] w — 제거 실패: busy")
    tl = _tl(_html(iid, agents={}))
    assert _groups(tl) == [(2, "뒤이어 뒷정리 2줄 · 배포 · 실패 2"), (0, "뒤이어 뒷정리 3줄 · 배포 · push")]
    assert re.findall(r'<div class="tli[^>]*id="log(\d+)"', tl) == [str(ids[i]) for i in (4, 6, 5, 0, 3, 2, 1)]     # 묶음 안도 새것부터
    first = tl[tl.index("<details class=\"tlg\""):]
    assert ">warning<" in first[:first.index("</summary>")]
    # 폰은 실패 없는 묶음을 감추니 그 석 줄도 접이의 수에 든다 — 줄 단위가 셋뿐이어도 접이가 선다
    assert _left(tl) == {3: 3, 6: 0, 14: 0}


def test_round_start_goes_into_the_group_with_its_box():
    f = _issue_1049_like()
    tl = _tl(_html(f["iid"], agents={}))
    texts = [t for _b, t in _groups(tl)]
    assert any("1회차 시작" in t for t in texts) and any("2회차 시작" in t for t in texts)
    s1 = f["sessions"][0]
    row = tl[tl.index(f'id="round{s1}"'):]
    assert "판정: 됐다 — 계획서대로" in row[:row.index("</details>")] and row.index("26de7d30") < row.index("</details>")


def test_open_setting_has_no_groups_and_counts_every_line():
    conn = tracker.connect()
    tracker.setting_set(conn, "issues.log_fold", "open")
    conn.close()
    iid, ids = _logged("[완료] 끝냈다", "[push] a → origin/main — rc=0", "[배포] a — rc=0", "[배포] a — rc=1")
    tl = _tl(_html(iid, agents={}))
    assert "tlg" not in tl and _marks(tl) == [0, 0, 0, 1, 1] and _logs(tl) == ids[::-1]
    assert _left(tl) == {3: 2, 6: 0, 14: 0}


def test_log_line_words_marks_and_icon():
    iid, ids = _logged("[완료] **굵게** 끝", "[잔여 본문]\n## 할 일 `x`\n둘째", "머리표 없는 글", "[처음 보는 표] y", "[push 실패] rc=1",
                       "[push] watchdog → origin/main — rc=0 · 1..2 main -> main")
    tl = _tl(_html(iid, agents={}))

    def row(n):
        at = tl.rindex("<div", 0, tl.index(f'id="log{ids[n]}"'))
        r = tl[at:]
        r = r[:r.index("</details>")]
        s = r[:r.index("</summary>")]
        return r, re.search(r'aria-hidden="true">(\w+)<', s).group(1), re.sub(r"<[^>]+>", "", s[s.index('class="tx">') + 11:s.index("</span><span class=\"tlr-s")])

    r, icon, tx = row(0)
    assert (icon, tx) == ("check_circle", "완료 굵게 끝") and ' say"' in r and 'tlr-i ok' in r
    assert "[완료]" not in r and "기록 고치기</a>" in r and f"editlog={ids[0]}#log{ids[0]}" in r      # 같은 글을 되풀이하지 않는다
    r, icon, tx = row(1)
    assert (icon, tx) == ("forward", "잔여 본문 할 일 x") and "<br>둘째" in r and " say" not in r[:60]
    assert row(2)[1:] == ("edit_note", "머리표 없는 글") and row(3)[1:] == ("label_outline", "처음 보는 표 y")
    assert row(4)[1:] == ("warning", "push 실패 rc=1")
    r, icon, tx = row(5)
    assert tx == "push watchdog 저장소를 origin/main 에 올렸다" and "1..2 main -&gt; main" in r             # 펴면 원문


def test_log_line_lists_links_instead_of_repeating_the_text():
    iid, (lid,) = _logged("[진행] 자료는 https://example.com/a 에 있다")
    tl = _tl(_html(iid, agents={}))
    r = tl[tl.index(f'id="log{lid}"'):]
    summ, full = r[:r.index("</summary>")], r[r.index("</summary>"):r.index("</details>")]
    assert "<a " not in summ and '<p class="tlr-lk"><a ' in full and "자료는" not in full


def test_source_is_the_round_number_when_the_session_is_ours():
    f = _issue_1049_like()
    tl = _tl(_html(f["iid"], agents={}))
    r = tl[tl.index(f'id="log{f["logs"]["done"]}"'):]
    r = r[:r.index("</summary>")]
    assert ">2회차</span>" in r and "CLI eba85a2d · issue-close" in r


def test_report_and_answered_lines():
    f = _issue_1049_like()
    tl = _tl(_html(f["iid"], agents={}))
    r = _line(tl, "report")
    assert '<b>결과 리포트</b> <span class="mut">계획서 승인 반영·판 사슬 등록</span>' in r and "<details" not in r
    assert re.search(rf'href="/issues/{f["iid"]}/report/{f["report"]}" target="_blank"[^>]*>열기</a>', r)


def test_open_decision_line_jumps_to_the_card_and_keeps_the_source():
    iid, did, done, evs = _one_open_one_answered()
    html = timeline.render("TOK", iid, evs, log_item=lambda r: "", dec_log=lambda lid: "원문 글", newest=True,
                           keep=(("back", "issue"), ("iback", "/decisions")))
    asked, answered = _line(html, "dec_q"), _line(html, "dec_q", 1)
    assert '결정 물음 <span class="mut">열린 물음</span>' in asked and 'id="log' in asked and "원문 글" in asked
    assert asked.endswith(f'<a class="jump" href="#d{did}" data-jump="{did}">답하기</a></div>') and "답 대기 · 제안 2) 나" in asked
    assert "<form" not in asked and f'/decisions/{did}/' not in asked
    assert f'action="/decisions/{done}/reopen"' in answered and 'name="iback" value="/decisions"' in answered
    assert answered.index("</summary>") < answered.index("답 고치기</button>") and '<span class="opt">1</span>다' in answered


def test_locked_team_log_has_no_edit():
    e = {"id": 7, "text": "[완료] 끝", "at": T + "09:00:00", "src_kind": "", "src_session": "", "src_detail": ""}
    h = issues._log_row("tok", 1, "/issues", "/issues/1", e, 7, locked=True)
    assert "editlog=" not in h and "<form" not in h and "<details" in h


def test_editing_a_folded_log_opens_what_holds_it():
    opened = re.compile(r'<details class="ifo tlmore"[^>]* open>')
    iid, ids = _with_events(20)
    h = _html(iid, agents={}, editlog=ids[0])
    assert opened.search(h) and "data-all" not in _tl(h)
    # 접이 밖이지만 좁은 폭이 감추는 줄 — 서버는 폭을 모르니 다 보이라는 표식을 단다
    h = _html(iid, agents={}, editlog=ids[-5])
    assert not opened.search(h) and 'aria-label="시간순 기록" data-all>' in h
    h = _html(iid, agents={}, editlog=ids[-1])
    assert not opened.search(h) and "data-all" not in _tl(h)
    # 뒷정리 묶음 안의 줄이면 묶음도 편다
    iid, ids = _logged("[완료] 끝", "[push] a — rc=0", *(f"[진행] {n}" for n in range(16)))
    h = _html(iid, agents={}, editlog=ids[1])
    assert opened.search(h) and re.search(r'<details class="tlg"[^>]* open>', h) and f"/log/{ids[1]}/edit" in h
    # 결정 물음 상자 안의 로그도 같다 — 그 로그가 제 줄로 서고 폼이 열린다
    f = _issue_1049_like()
    h = _html(f["iid"], agents={}, editlog=f["asks"][0])
    assert f'/log/{f["asks"][0]}/edit' in h and ("data-all" in _tl(h) or opened.search(h))


def test_render_keeps_time_order_without_folding_by_default():
    iid, ids = _with_events(20)
    h = timeline.render("TOK", iid, _events(iid), log_item=lambda r: f'<div class="tli" id="log{r["id"]}"></div>')
    assert _logs(h) == ids and "tlmore" not in h and "새것이 위" not in h


PANEL_GOLDEN = os.path.join(os.path.dirname(__file__), "fixtures", "timeline_panel_golden.html")


def _panel_html(monkeypatch):
    """작업 흐름 동작 판이 부르는 꼴(`flow_view._recent_events`)로 #1049 꼴 전부를 그린다 — 오늘 날짜는 못 박는다."""
    import datetime

    import decisions
    monkeypatch.setattr(timeline, "_dt", types.SimpleNamespace(date=types.SimpleNamespace(today=lambda: datetime.date(2026, 10, 14))))
    monkeypatch.setattr(decisions, "_cutoff_iso", lambda days: "2026-10-01")
    real_ts, at = ui.ts, datetime.datetime(2026, 12, 1)      # 리포트 행의 시각 글은 `ui.ts` 가 지금에 맞춰 짓는다
    monkeypatch.setattr(ui, "ts", lambda raw, **kw: real_ts(raw, **{**kw, "now": at}))
    f = _issue_1049_like()
    conn = tracker.connect()
    logs = {e["id"]: e for e in tracker.logs(conn, f["iid"])}
    evs = timeline.events(conn, f["iid"], ends={f["sessions"][0]: T + "14:43:00"})
    conn.close()
    url = f'/issues/{f["iid"]}'
    return timeline.render("tok", f["iid"], evs, lock=lambda *_a: True,
                           log_item=lambda e: issues._log_item("tok", f["iid"], "/issues", url, e, 0, locked=True),
                           dec_log=lambda lid: issues._log_body(logs[lid], url, locked=True) if lid in logs else "")


def test_panel_html_is_untouched_by_the_detail_shape(monkeypatch):
    """새 꼴(이슈 #20621 작업 3)은 상세에만 걸린다 — 동작 판의 HTML 은 그 앞에 떠 둔 것과 글자까지 같다. 판의 꼴을 일부러 바꿨을 때만 다시 뜬다."""
    got = _panel_html(monkeypatch)
    if os.environ.get("PANEL_GOLDEN_WRITE"):
        with open(PANEL_GOLDEN, "w", encoding="utf-8") as fh:
            fh.write(got + "\n")
    with open(PANEL_GOLDEN, encoding="utf-8") as fh:
        assert got + "\n" == fh.read()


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
    want += [("로그 본문", ui.esc(re.sub(r"^\[[^\]]+\] ", "", e["text"])).replace("\n", "<br>")) for e in logs]      # 머리표는 대괄호 없이 선다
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
    ats = re.findall(r'data-at="([^"]*)"', re.sub(r'<details class="tlg".*?</div></details>(?=</div>)', "", tl, flags=re.S))      # 묶음은 앞줄 밑이다
    assert len(ats) >= 12 and ats == sorted(ats, reverse=True)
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
    # 답한 결정엔 「답 고치기」(결정 25, 이름은 이슈 #20683) — 종전 되돌림 끝점, 상세로 돌아오는 칸을 싣는다
    assert f'action="/decisions/{done}/reopen"' in answered and "답 고치기</button>" in answered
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




# ── 뒷정리 가르기(이슈 #20621 작업 2) ──────────────────────────────────────

CLEANUP = ("[워크트리 정리]", "[워크트리 보관]", "[워크트리 프로세스]", "[push]", "[배포]", "[배포 대기]", "[커밋 기록]", "[머지 대기]",
           "[머지 완료]", "[머지 재개]", "[머지 큐 정지 자동 해제]", "[인계 잠금]", "[발사 옵션]", "[결정 재개]",
           "[결정 재개 표식]", "[위임 풀림]", "[리포트 생략]", "[합격선 종료]")


def _lg(text, at="2026-12-17T10:00:00"):
    return {"kind": "log", "at": at, "round": None, "row": {"text": text}, "rows": []}


def _rd(kind, at="2026-12-17T10:00:00"):
    return {"kind": kind, "at": at, "round": 1, "row": {}, "rows": []}


def test_cleanup_tags_are_the_eighteen_and_each_folds():
    assert timeline.CLEANUP_TAGS == CLEANUP and timeline.CLEANUP_KINDS == ("round", "round_end")
    for tag in CLEANUP:
        assert timeline.is_cleanup(_lg(f"{tag} 본문")), tag
    assert timeline.is_cleanup(_rd("round")) and timeline.is_cleanup(_rd("round_end"))


@pytest.mark.parametrize("text", [
    "[완료] 끝", "[잔여] 남음", "[새 머리표] x", "머리표 없는 글", "앞말 [push] 뒤", "", None,
    "[push 실패] rc=1", "[머지 훅 실패] x", "[배포 되돌림] ezk — rc=1", "[머지 재개 실패] x", "[배포 실패] x"])
def test_other_heads_stay_open(text):
    assert not timeline.is_cleanup(_lg(text))


@pytest.mark.parametrize("kind", ["create", "dec_q", "dec_a", "commit", "commits", "report", "merge", "merged", "child"])
def test_other_event_kinds_stay_open(kind):
    assert not timeline.is_cleanup(_rd(kind)) and not timeline.cleanup_failed(_rd(kind))


def test_alarm_is_a_head_with_fail_or_rollback():
    for t in ("[push 실패] a", "[머지 훅 실패] a", "[배포 되돌림] a"):
        assert timeline.is_alarm(_lg(t))
    assert not timeline.is_alarm(_lg("[워크트리 보관] x — 제거 실패: y"))      # 머리표가 아니라 글이 말한다
    assert not timeline.is_alarm(_rd("round"))


@pytest.mark.parametrize("text, want", [
    ("[push] ezk — rc=0", False), ("[배포] ezk — rc=0이다", False), ("[push] ezk — rc=1", True),
    ("[배포] ezk — rc=-9", True), ("[배포] ezk — rc=127", True), ("[배포] a rc=0, b rc=2", True),
    ("[워크트리 보관] w — 제거 실패: busy", True), ("[워크트리 보관] w — 제거는 건너뛴다", False),
    ("[머지 재개] 같은 이슈 — 산 세션 ab12 전달 실패: busy", True), ("[머지 재개] a 머지 완료(1234567) — 세션 자동 발사", False),
    ("[완료] 지난번 rc=1 을 고쳤다", False)])                                # 접는 머리표가 아니면 실패 셈에 안 든다
def test_cleanup_failed_reads_the_body(text, want):
    assert timeline.cleanup_failed(_lg(text)) is want


def _mains(units):
    return [(u["main"]["row"]["text"] if u["main"] else None, [g["row"].get("text", g["kind"]) for g in u["group"]])
            for u in units]


def test_units_attach_cleanup_to_the_earlier_line_newest_first():
    evs = [_lg("[완료] 첫", "2026-12-17T10:00:00"), _lg("[push] p", "2026-12-17T10:01:00"),
           _lg("[배포] d", "2026-12-17T10:02:00"), _lg("[잔여] 둘", "2026-12-17T11:00:00"),
           _lg("[머지 완료] m", "2026-12-17T11:01:00")]
    assert _mains(timeline.units(evs)) == [("[잔여] 둘", ["[머지 완료] m"]), ("[완료] 첫", ["[배포] d", "[push] p"])]
    assert [e["row"]["text"] for e in evs][0] == "[완료] 첫"                  # 받은 목록은 안 뒤집는다


def test_units_leading_cleanup_has_no_main():
    evs = [_rd("round"), _lg("[발사 옵션] o"), _lg("[진행] 일"), _rd("round_end")]
    assert _mains(timeline.units(evs)) == [("[진행] 일", ["round_end"]), (None, ["[발사 옵션] o", "round"])]
    assert timeline.units([]) == []
    assert _mains(timeline.units([_rd("round")])) == [(None, ["round"])]


def test_units_same_time_follows_list_order():
    """같은 시각이면 `events` 의 차례(RANK) 그대로다 — 목록에서 앞선 뜻 있는 줄에 딸린다."""
    at = "2026-12-17T10:00:00"
    evs = [_lg("[진행] a", at), _rd("round", at), _lg("[진행] b", at), _lg("[push] p", at)]
    assert _mains(timeline.units(evs)) == [("[진행] b", ["[push] p"]), ("[진행] a", ["round"])]


def test_units_without_folding_is_one_per_event_and_keeps_every_event():
    evs = [_rd("round"), _lg("[진행] a"), _lg("[push] p"), _lg("[push 실패] f"), _rd("round_end")]
    flat = timeline.units(evs, fold=False)
    assert [u["main"] for u in flat] == list(reversed(evs)) and all(u["group"] == [] for u in flat)
    folded = timeline.units(evs)
    assert sum(len(u["group"]) + bool(u["main"]) for u in folded) == len(evs)
    assert [u["main"]["row"]["text"] for u in folded if u["main"]] == ["[push 실패] f", "[진행] a"]


def test_log_fold_setting_default_and_choices():
    import defaults
    import people
    conn = tracker.connect()
    s = defaults.spec("issues.log_fold")
    assert (s.group, s.kind, s.options, s.default, s.scope) == (
        "ui", "select", (("fold", "접기"), ("open", "모두 펴기")), "fold", "person")
    assert "issues.log_fold" in people.PERSON_KEYS
    assert timeline.log_fold(conn) is True
    tracker.setting_set(conn, "issues.log_fold", "open")
    assert timeline.log_fold(conn) is False
    tracker.setting_set(conn, "issues.log_fold", "bogus")                    # 선택지 밖은 공장값
    assert timeline.log_fold(conn) is True
    conn.close()

    class Broken:
        def execute(self, *a, **k):
            raise RuntimeError("깨짐")
    assert timeline.log_fold(Broken()) is True


def test_reopen_name_is_one():
    """답한 결정을 여는 단추는 어디서나 「답 고치기」다(이슈 #20683) — 「다시 열기」가 결정 화면 글에 남지 않는다."""
    import pathlib
    conn = tracker.connect()
    iid = tracker.create(conn, "이름", size="S")
    did = tracker.add_decision(conn, iid, title="물음", body="b", options=["가", "나"])
    tracker.answer_decision(conn, did, answer="1) 가", answer_opt=1, by="user")
    evs = timeline.events(conn, iid)
    conn.close()
    for newest in (False, True):
        html = timeline.render("TOK", iid, evs, log_item=lambda r: "", dec_log=lambda lid: "", newest=newest)
        assert f"/decisions/{did}/reopen" in html and ">답 고치기</button>" in html
        assert "다시 열기" not in html
    for name in ("web/decide.js", "web/decpanel.js"):
        assert "「다시 열기」" not in (pathlib.Path(__file__).resolve().parents[1] / name).read_text(encoding="utf-8"), name
    import decision_panel
    assert "「답 고치기」" in decision_panel.CARD_DONE_NOTE
