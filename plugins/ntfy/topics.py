"""ntfy 발행 토픽. 카테고리는 토픽 증식이 아니라 태그로 가른다.

폰 명령 채널 토픽(`claude-cmd`)은 home 플러그인이 구독만 하므로 그쪽(`homeconf.CMD_URL`)에 있다."""

TOPICS = {
    "ask": "claude-ask",      # 대화형 질문(phone-say)
    "watch": "claude-watch",  # 감시 알림(watchdog)
}


def subscribe_urls(ntfy_base):
    """토픽별 구독 URL — 폰에서 열거나 QR로 만들 때 사용."""
    return {k: f"{ntfy_base.rstrip('/')}/{v}" for k, v in TOPICS.items()}
