"""화면 조각 아홉(오늘·비서)의 계약 — 이름 분기, 실패의 alert-fragment 접기(전체 페이지가 아니라), uid
검증, 404. 옛 `tests/test_fragments.py` 의 `console.fragment_response` 몫을 판 G 이사 커밋 3 이 옮겼다 —
조각은 이제 google 플러그인의 GET 행이고, `ghelpers.fragment` 가 옛 함수 꼴로 그 페이지 함수를 부른다."""
import os

import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다

import assist  # noqa: E402
import sessionlist  # noqa: E402
import today  # noqa: E402
import tracker  # noqa: E402
from helpers import write_job_state  # noqa: E402

fragment = ghelpers.fragment


def _conn():
    # 프로젝트 관례(test_today.py 등) — autouse _isolate_tracker_db 픽스처가
    # tracker.DB_PATH 를 임시화하므로 인자 없이 연다(그래서 호출부도 tmp_path 를
    # 넘기지 않는다 — 안 쓰는 인자를 받으면 "경로를 고를 수 있다"는 거짓말이
    # 된다). render_sessions_fragment 구현도 내부에서 tracker.connect() 를 인자
    # 없이 부르니, 별도 경로(t.db)를 열면 같은 DB 를 안 봐서 세션이 안 잡힌다.
    return tracker.connect()


def test_mail_body_requires_numeric_uid(monkeypatch):
    monkeypatch.setattr(assist, "fetch_mail_read", lambda uid: {
        "frm": "", "to": "", "date": "", "subject": "s", "msgid": "",
        "body": "b"})
    code, _ = fragment("mail-body", {"uid": ["42"]}, False)
    assert code == 200
    code, _ = fragment("mail-body", {"uid": ["../x"]}, False)
    assert code == 404
    code, _ = fragment("mail-body", {}, False)
    assert code == 404


def test_fetch_failure_folds_to_alert_fragment(monkeypatch):
    """수집 실패는 카드 하나의 alert 로 — 전체 페이지(<html>)를 돌려주면 로더가
    페이지를 카드 자리에 통째로 꽂는다."""
    monkeypatch.setattr(assist, "fetch_calendar",
                        lambda: (_ for _ in ()).throw(RuntimeError("gcal 죽음")))
    code, body = fragment("assist-cal", {}, False)
    assert code == 200
    assert "gcal 죽음" in body and '<span class="msr" aria-hidden="true">warning</span>' in body
    assert "<html" not in body


def test_success_returns_card_not_page(monkeypatch):
    monkeypatch.setattr(assist, "fetch_calendar",
                        lambda: [{"when": "w", "title": "회의", "place": "",
                                  "id": ""}])
    code, body = fragment("assist-cal", {}, False)
    assert code == 200
    assert "회의" in body and "<html" not in body


def _seed_expired_mail_cache():
    import json
    import cache
    cache.save(assist.MAIL_RECENT_FRAG, [
        {"uid": "1", "msgid": "", "unread": True, "subject": "옛 메일",
         "frm": "x", "when": "Tue"}])
    p = os.path.join(cache.CACHE_DIR, f"{assist.MAIL_RECENT_FRAG}.json")
    with open(p) as f:
        d = json.load(f)
    d["ts"] = cache.time.time() - cache.TTL_SEC - 7200
    with open(p, "w") as f:
        json.dump(d, f)
    return cache


def _drain(cache, timeout=2.0):
    t0 = cache.time.time()
    while cache._INFLIGHT and cache.time.time() - t0 < timeout:
        cache.time.sleep(0.01)
    assert not cache._INFLIGHT


def test_fragment_expired_cache_serves_stale_and_marks_refetch(monkeypatch):
    """SWR — 만료 캐시는 즉시 '마지막 수집값 + 갱신 중…' 카드로 오고, 카드
    루트의 data-refetch 를 FRAG_JS 가 보고 몇 초 뒤 다시 받아 온다. 동기
    재수집이면 IMAP 꼬리 지연(20초+)이 카드 대기였다."""
    cache = _seed_expired_mail_cache()
    monkeypatch.setattr(assist, "fetch_recent_mail", lambda: [])
    code, body = fragment("assist-mail", {}, False)
    assert code == 200
    assert "옛 메일" in body                          # 즉시 스테일
    assert 'data-refetch="/fragment/assist-mail"' in body
    assert "갱신 중" in body
    assert "시간 전" in body            # 낡음의 크기가 시간 단위로 보인다
    _drain(cache)
    # 백그라운드 갱신 뒤의 재조회는 새 값·마커 없음 — JS 폴링이 여기서 멈춘다
    code, body = fragment("assist-mail", {}, False)
    assert "옛 메일" not in body and "data-refetch" not in body


def test_fragment_fresh_failure_shows_stale_with_note(monkeypatch):
    """새로고침(동기 경로) 실패 — '마지막 수집값 + ⚠ 갱신 실패' 카드. 실패
    표시가 없으면 낡은 값이 현재로 읽히므로 문구까지 잰다."""
    _seed_expired_mail_cache()
    monkeypatch.setattr(assist, "fetch_recent_mail",
                        lambda: (_ for _ in ()).throw(RuntimeError("timed out")))
    code, body = fragment("assist-mail", {}, True)
    assert code == 200
    assert "옛 메일" in body
    assert "갱신 실패" in body and "timed out" in body
    assert "data-refetch" not in body   # 동기 실패엔 폴링을 걸지 않는다


def test_sessions_fragment_sections():
    conn = _conn()
    a = tracker.create(conn, "막힌작업", size="M")
    b = tracker.create(conn, "도는작업", size="M")
    tracker.add_session(conn, a, "i1x1", bg_id="aaaa1111")
    tracker.add_session(conn, b, "i2x1", bg_id="bbbb2222")
    write_job_state("aaaa1111", {"tempo": "blocked"})   # 묶음 근거는 잡 tempo(이슈 #1024)
    agents = {"aaaa1111": {"id": "aaaa1111", "state": "blocked", "name": "i1x1"},
              "bbbb2222": {"id": "bbbb2222", "state": "working", "name": "i2x1"}}
    html = today.render_sessions_fragment(agents)
    # 이슈 #558: 「내 차례」(blocked)는 「나를 기다리는 것」 카드로 이사했다.
    # 관제 카드는 지금 도는 것만 말한다 — 같은 사실을 두 군데서 세지 않는다.
    assert "돌고 있음" in html and "도는작업" in html
    assert "내 차례" not in html and "막힌작업" not in html
    wait = today.waiting_card(agents)
    assert "막힌작업" in wait and "도는작업" not in wait


def test_sessions_fragment_recent_done():
    conn = _conn()
    a = tracker.create(conn, "끝난작업", size="M")
    tracker.update(conn, a, state="done")      # close 이벤트
    html = today.render_sessions_fragment({})
    # 이슈 #558: 행이 아니라 수만 낸다(여덟 행이 폰에서 600px 를 먹었다).
    # 목록은 만든 순 「처리된 순」이 낸다(옛 /recent, #2348 판 2).
    assert "최근 끝남 1건" in html
    assert "끝난작업" not in html
    assert 'href="/issues?view=made&amp;order=done"' in html


def test_sessions_fragment_empty_is_blank():
    _conn()
    assert today.render_sessions_fragment({}) == ""


def test_sessions_fragment_error_alert():
    html = today.render_sessions_fragment(None, "ssh 실패")
    assert "세션 상태를 못 물어봤다" in html and "ssh 실패" in html


def test_sessions_fragment_keeps_rows_regardless_of_kind():
    """kind 로 거르지 않는다(이슈 #62 1항) — 대화형 행은 `parse_agents` 의
    `is_bg_id` 게이트에서 이미 버려지므로 kind 필터는 중복이고, 값이 개명되는 날
    화이트리스트는 **발사한 세션을 통째로 숨긴다**. 이 테스트가 그 회귀 핀이다."""
    conn = _conn()
    a = tracker.create(conn, "발사한작업", size="M")
    tracker.add_session(conn, a, "i1x1", bg_id="aaaa1111")
    agents = {
        "aaaa1111": {"id": "aaaa1111", "state": "working", "name": "i1x1",
                     "kind": "bg"},          # 개명된 kind 를 가정
        "dddd8888": {"id": "dddd8888", "state": "working", "name": "kind없음",
                     "kind": ""}}
    html = today.render_sessions_fragment(agents)
    assert "발사한작업" in html              # 이슈에 매인 행은 반드시 보인다
    assert "kind없음" in html
    # 같은 계약이 「나를 기다리는 것」에도 산다 — blocked 행이 그리로 갔으므로
    # (이슈 #558) 거기서도 kind 로 거르면 막힌 세션이 통째로 숨는다.
    write_job_state("aaaa1111", {"tempo": "blocked"})   # 묶음 근거는 잡 tempo(이슈 #1024)
    # 묶음 판정은 세션마다 10초 기억한다(이슈 #1031) — 같은 세션의 신호를 바꿨으니 기억을 비운다.
    sessionlist._BUCKET_MEMO.clear()
    blocked = {"aaaa1111": {"id": "aaaa1111", "state": "blocked",
                            "name": "i1x1", "kind": "개명된값"}}
    assert "발사한작업" in today.waiting_card(blocked)


# `test_sessions_fragment_deleted_issue_has_no_link` 는 이슈 #558 에서 지웠다 —
# 관제 카드가 끝난 이슈를 행으로 안 그리므로(수만 낸다) 여기엔 잴 것이 없다.
# **계약 자체는 살아 있고 자리만 옮겼다**: `tests/test_recent.py` 의
# `#{gone}(삭제됨)` 단언이 `recent._name` 에서 같은 것을 잰다.


def test_sessions_fragment_chain_generation():
    """auto 사슬의 working 세션엔 'n대째' 가 붙는다."""
    conn = _conn()
    a = tracker.create(conn, "1대", size="M")
    b = tracker.create(conn, "2대", parent_id=a, size="M")
    tracker.update(conn, a, state="done")
    tracker.add_session(conn, b, "i2x1", bg_id="cccc3333")
    agents = {"cccc3333": {"id": "cccc3333", "state": "working", "name": "i2x1"}}
    assert "2대째" in today.render_sessions_fragment(agents)
