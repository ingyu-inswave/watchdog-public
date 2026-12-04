"""채팅 말풍선의 글 속 링크(이슈 #1638) — 맨 URL·실재 경로가 새 창 링크가 되고, 체크 상자용 hidden 값은 원문 그대로다.

말풍선은 `<label>` 이라 안의 앵커를 누르면 체크가 아니라 링크가 먼저다(HTML 규칙 — label 의 대화형 자손은 연결된
입력을 켜지 않는다). 화면 스크립트도 앵커 위 클릭은 건너뛴다(`chat_ui` 의 `up(t,'a')`)."""
import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다

import chat  # noqa: E402
import chat_ui  # noqa: E402
import textlinks  # noqa: E402

_URL = "https://192.0.2.10:8097/issues/1624/report/1499"


def test_bubble_text_links_url_and_path(monkeypatch):
    monkeypatch.setattr(textlinks, "path_href",
                        lambda p, line=None: "/x/" + p if p.startswith("docs/") else None)
    text = f"리포트 {_URL} · docs/a.md · nope/b.md"
    msgs = [{"name": "spaces/s/messages/m1", "at": "2026-11-10T01:00:00Z", "sender_id": "u1",
             "sender": "사람", "text": text}]
    h = chat.render_messages(msgs, {})
    bubble = h[h.index('<span class="chat-text">'):]
    bubble = bubble[:bubble.index("</span>")]
    assert f'<a href="{_URL}" target="_blank" rel="noopener">{_URL}</a>' in bubble
    assert '<a href="/x/docs/a.md" target="_blank" rel="noopener">docs/a.md</a>' in bubble
    assert "nope/b.md" in bubble and "/x/nope" not in bubble
    # 폼으로 넘기는 hidden 글은 원문 그대로(앵커가 섞이면 전달된 이슈 본문에 마크업이 굳는다)
    assert f'name="text" value="리포트 {_URL} · docs/a.md · nope/b.md"' in h


def test_bubble_click_script_skips_anchor():
    """앵커 위 클릭은 선택(글 고르기) 판정에서 빠진다 — 링크가 먼저다."""
    assert "up(t,'a')" in str(chat_ui.CHAT_JS)
