"""알림 발송처 — 핵심 내장은 Discord 웹훅 하나다(spec 4절 ⑩, 1절 결정 7).
웹훅 URL 은 비밀값이라 `~/.watchdog/discord-webhook`(권한 600) 에 둔다.
`notify.emit` 만 이 모듈을 부른다 — 다른 모듈이 직접 부르면 `test_notify_net` 이 선다."""
import json
import os
import sys
import urllib.error
import urllib.request

WEBHOOK_PATH = os.path.expanduser("~/.watchdog/discord-webhook")
_PRIO_MARK = {5: "🔴", 4: "🟠"}


def read_webhook(path=None):
    """파일 첫 줄. 없으면 None — 발송처 없음은 알림함 경고 띠의 몫이다(spec 8절)."""
    try:
        with open(path or WEBHOOK_PATH, encoding="utf-8") as f:
            return f.readline().strip() or None
    except OSError:
        return None


def format_note(note):
    """Discord `content` 한 덩이. 2000자 상한 안에서 제목·본문·링크 순."""
    mark = _PRIO_MARK.get(int(note.get("prio") or 3), "")
    lines = [f"{mark} **{note['title']}**".strip()]
    if note.get("body"):
        lines.append(str(note["body"]))
    if note.get("url"):
        lines.append(str(note["url"]))
    return "\n".join(lines)[:1900]


def discord_send(note, *, urlopen=urllib.request.urlopen, webhook=None, timeout=5):
    """발송 성공이면 True. 웹훅이 없으면 False — 예외는 삼키고 stderr 에만 적는다
    (`notify.emit` 의 「발송 실패가 본업을 막으면 안 된다」와 같은 계약)."""
    url = webhook or read_webhook()
    if not url:
        print("[sinks] discord 웹훅 파일이 없다 — 알림함에만 남는다", file=sys.stderr)
        return False
    try:
        # Request 도 try 안에서 만든다 — 꼴이 틀린 주소는 여기서 ValueError 를 내고, 그 글에 주소가 그대로 실린다.
        req = urllib.request.Request(
            url, data=json.dumps({"content": format_note(note)}, ensure_ascii=False).encode(),
            headers={"Content-Type": "application/json", "User-Agent": "watchdog-console"})
        with urlopen(req, timeout=timeout) as r:
            return r.status in (200, 204)
    except Exception as e:  # noqa: BLE001
        print(f"[sinks] discord 발송 실패: {_reason(e, url)}", file=sys.stderr)
        return False


def _reason(e, url):
    """발송 실패 한 줄 — 웹훅 URL 은 그 자체가 비밀값이라 예외 글에 주소가 비치면 글을 버리고 형식 이름만 남긴다
    (이슈 #1108 리뷰). HTTP 오류는 상태 번호만 — 그 글엔 주소가 없고 원인을 가리기에 충분하다."""
    if isinstance(e, urllib.error.HTTPError):
        return f"HTTP {e.code}"
    if isinstance(e, urllib.error.URLError) and isinstance(e.reason, BaseException):
        e = e.reason
    text = " ".join(str(e).split())
    parts = [url] + [p for p in url.split("/") if len(p) >= 8]
    if any(p in text for p in parts) or "://" in text or "webhooks/" in text:
        return f"{type(e).__name__}(글에 주소가 비쳐 가렸다)"
    return f"{type(e).__name__}: {text}"[:200]
