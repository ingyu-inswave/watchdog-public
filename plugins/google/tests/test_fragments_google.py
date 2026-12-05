"""화면 조각(비서·메일 본문)의 계약 — 이름 분기, 실패의 alert-fragment 접기(전체 페이지가 아니라), uid
검증, 404. 옛 `tests/test_fragments.py` 의 `console.fragment_response` 몫을 판 G 이사 커밋 3 이 옮겼다 —
조각은 이제 google 플러그인의 GET 행이고, `ghelpers.fragment` 가 옛 함수 꼴로 그 페이지 함수를 부른다.
오늘 화면의 조각 여섯과 그 시험은 #2348 판 4 로 걷었다."""
import os

import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다

import assist  # noqa: E402

fragment = ghelpers.fragment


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
