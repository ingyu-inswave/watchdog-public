"""사람 기억에 걸린 트리거의 알림화(관제소 이슈 #363) — 알림 종류 등록 그물.

트리거 둘은 각자 플러그인으로 갔다 — 초안 체류(`mail_drafts`)의 순수 계산·러너 배선 그물은 판 G
이사 커밋 3 이 `plugins/google/tests/test_mail_drafts.py` 로, Studio 데모 라이선스는 판 D(#998)가
`plugins/edgesquare/tests/test_studio_license.py` 로 옮겼다. 알림 종류(`mail_draft`·`license`)는 핵심
알림함의 표라 여기 남는다. 셋째였던 낡음 초안 SLA 는 #742 에서 낡음 트랙과 함께 걷었다.
"""
import notify
import notifications


# ── 알림 등록 ───────────────────────────────────────────────────────────

def test_new_kinds_are_registered_and_are_demands_not_notices():
    """KINDS 미등록이면 `other` 로 강등돼 '기타'에 섞이고, NOTICE_KINDS 에
    들어가면 배지에서 빠진다 — 둘 다 사람이 못 보는 결과다."""
    for kind in ("mail_draft", "license"):
        assert kind in notify.KINDS
        assert kind not in notify.NOTICE_KINDS
        assert kind in notifications.KIND_LABEL
