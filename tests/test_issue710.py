"""#710 — 분류기의 「안 함」 제안.

「안 함」은 **저장되는 판단**(AI 가 낸 `owner_hint='drop'`)이고 담당이 아니다. 오래 멈춘 건의 preselect 는 상태별 목록의
판정 칸과 함께 걷었다(이슈 #20619).
"""
import console  # noqa: F401 — 콘솔 import 가 플러그인 디렉터리(google)를 sys.path 에 얹는다(판 G)
import issue_triage
import issues
import tracker
from test_driver_route import fake  # noqa: E402,F401 — API 구동기를 실은 관제소


def _mk(conn, **kw):
    tracker.set_src("web", "t")
    try:
        return tracker.create(conn, kw.pop("title", "이슈"),
                              size=kw.pop("size", "M"), **kw)
    finally:
        tracker.clear_src()


# ── 제안 값 목록 ──────────────────────────────────────────────────────

def test_hint_list_is_not_owner_list(conn):
    """'drop' 은 제안에만 있다. OWNERS 에 새면 `owner` 컬럼에 저장된다."""
    assert "drop" in tracker.HINTS
    assert "drop" not in tracker.OWNERS


def test_owner_drop_is_rejected_by_update(conn):
    """거절은 False 다(update 의 계약 — 사유 문자열이 아니다)."""
    iid = _mk(conn)
    assert tracker.update(conn, iid, owner="drop") is False, \
        "owner='drop' 이 저장되면 claude_queue·위임 화면이 모르는 값을 만난다"
    assert tracker.get(conn, iid)["owner"] == ""


def test_set_owner_hint_takes_drop(conn):
    iid = _mk(conn)
    assert tracker.set_owner_hint(conn, iid, "drop") is None
    assert tracker.get(conn, iid)["owner_hint"] == "drop"


def test_set_owner_hint_rejects_unknown(conn):
    iid = _mk(conn)
    reason = tracker.set_owner_hint(conn, iid, "maybe")
    assert reason and "maybe" in reason
    assert tracker.get(conn, iid)["owner_hint"] == "", "거절했는데 저장됐다"


# ── 분류기 파싱 ───────────────────────────────────────────────────────

def test_parse_accepts_drop():
    sug = issue_triage.parse_suggestion(
        '{"size":"S","owner_hint":"drop","deps":[],"reason":"부모가 흡수"}')
    assert sug and sug["owner_hint"] == "drop"


def test_parse_still_rejects_garbage_hint():
    assert issue_triage.parse_suggestion(
        '{"size":"S","owner_hint":"nobody","deps":[],"reason":"x"}') is None


def test_parse_keeps_empty_hint_passthrough():
    sug = issue_triage.parse_suggestion(
        '{"size":"S","owner_hint":"","deps":[],"reason":"x"}')
    assert sug is not None and sug["owner_hint"] == ""


def test_prompt_documents_drop():
    """프롬프트가 drop 을 안 말하면 모델은 영원히 그 값을 안 낸다 —
    파싱만 넓히고 프롬프트를 빠뜨리는 것이 이 변경의 가장 쉬운 반쪽이다.

    **통짜 `"drop" in SYSTEM_PROMPT` 는 fail-open 이다**(변이 실측
    2026-09-21): 스키마 줄에서 drop 을 지워도 아래 설명 산문에 남은
    "drop" 에 걸려 초록이 났다. 출력 형식을 정하는 **그 줄**을 잰다."""
    line = next(l for l in issue_triage.SYSTEM_PROMPT.splitlines()
                if l.lstrip().startswith('{"size"'))
    assert '"claude|me|drop"' in line, line
    # 기준 문장도 함께 — 값만 열어 두고 언제 쓰는지를 안 말하면 모델이
    # 값어치 판단으로 drop 을 남발한다.
    assert "근거가 본문에 있을 때만" in issue_triage.SYSTEM_PROMPT


# ── 상세 화면 제안 카드 ───────────────────────────────────────────────

def test_detail_card_does_not_delegate_a_drop_hint(conn):
    """「안 함」 제안이 「클로드에게 위임」으로 둔갑하면 안 된다.

    머지 전 리뷰 I2: `_propose_card` 가 `owner_hint` **값을 안 보고** 늘
    위임 문구와 [위임 확정] 버튼을 냈다. 알림 딥링크로 상세에 바로 들어온
    사람이 그 버튼을 누르면 AI 가 접자고 한 이슈가 `owner='claude'` 로
    확정돼 위임 큐에 들어간다."""
    iid = _mk(conn)
    tracker.set_owner_hint(conn, iid, "drop")
    html = issues._propose_card("tok", dict(tracker.get(conn, iid)), "/issues")
    assert "안 함" in html
    assert "위임 확정" not in html
    assert "클로드에게 위임" not in html
    assert f'/issues/{iid}/owner' not in html, "owner 확정 폼이 남아 있다"


def test_detail_card_still_delegates_a_claude_hint(conn):
    iid = _mk(conn)
    tracker.set_owner_hint(conn, iid, "claude")
    html = issues._propose_card("tok", dict(tracker.get(conn, iid)), "/issues")
    assert "클로드에게 위임" in html and "위임 확정" in html


def test_detail_card_wording_for_me_hint(conn):
    """종전 문구는 hint 와 무관하게 "클로드에게 위임" 이라 me 제안에서
    틀린 말을 했다."""
    iid = _mk(conn)
    tracker.set_owner_hint(conn, iid, "me")
    html = issues._propose_card("tok", dict(tracker.get(conn, iid)), "/issues")
    assert "클로드에게 위임" not in html
    assert "직접 처리" in html


def test_detail_card_wording_follows_driver_setting(fake, conn):  # noqa: F811
    """API 모델만 켠 관제소에는 Claude 가 없다 — 카드 이름과 위임 문구가 바뀌고,
    Claude 를 켠 관제소(claude·both)는 종전 글 그대로다(이슈 #20731)."""
    import defaults
    iid = _mk(conn)
    tracker.set_owner_hint(conn, iid, "claude")
    for on, title, phrase in (("claude", "Claude 제안", "클로드에게 위임"),
                              ("both", "Claude 제안", "클로드에게 위임"),
                              ("api", "제안", "세션에 맡기기")):
        defaults.put(conn, "driver.on", on)
        html = issues._propose_card("tok", dict(tracker.get(conn, iid)), "/issues")
        assert f"{title}</span>" in html and f"{title}: " in html
        assert phrase in html and "위임 확정" in html and f'/issues/{iid}/owner' in html
        assert ("클로드" in html) is (on != "api")
        if on != "api":
            assert "클로드에게 위임" in html and "세션에 맡기기" not in html
        else:
            assert "클로드에게 위임" not in html

    # 「안 함」 제안 카드의 이름도 같은 규칙이다
    drop = _mk(conn)
    tracker.set_owner_hint(conn, drop, "drop")
    for on, title in (("claude", "Claude 제안"), ("api", "제안")):
        defaults.put(conn, "driver.on", on)
        html = issues._propose_card("tok", dict(tracker.get(conn, drop)), "/issues")
        assert f"{title}</span>" in html
