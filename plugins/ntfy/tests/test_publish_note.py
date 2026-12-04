"""publish.build_note — 세션 알림 경량 payload(스펙 2026-08-17 D).

note 를 ntfy payload 로 바꾸는 바탕이다(`send_note`). 감시 알림의 복구 단추는 home 플러그인이
note 의 `actions` 로 넘긴다(옛 `build()` 는 home `recovery` 로 갔다)."""
import os, sys
_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))    # 핵심(config) — 플러그인→핵심 import 는 허용
import publish
import topics


def test_build_note_payload():
    p = publish.build_note("🏁 완주", "요약", "http://x/issues/7")
    assert p["topic"] == topics.TOPICS["watch"]
    assert p["title"].endswith("완주") and p["message"] == "요약"
    assert p["actions"] == [{"action": "view", "label": "이슈 열기",
                             "url": "http://x/issues/7"}]


def test_build_note_no_url():
    p = publish.build_note("t", "m")
    assert "actions" not in p and "click" not in p


def test_build_note_click_opens_the_url():
    """알림 몸통을 탭해도 열린다(이슈 #1231 최종 리뷰 I3) — 단추만 있으면 펼쳐서 단추를 눌러야 해, `phone-say
    --link` 가 관제소를 거치면서 「탭하면 열리는」 링크가 사라졌다. 주소는 단추와 같다."""
    p = publish.build_note("🔗 링크", "", "https://x/r/1")
    assert p["click"] == "https://x/r/1" == p["actions"][0]["url"]
