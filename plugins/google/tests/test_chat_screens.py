"""google 채팅이 핵심의 자리로 들어가는 길(판 G 이사 커밋 1, #1022) — 화면 감사 건, 이슈 상세 채팅 카드
조각, 발사 프롬프트 조각, 끈 콘솔.

핵심은 chat 을 import 하지 않는다. 이슈 상세의 채팅 카드는 조각 `issue.chat_card` 로, 발사 프롬프트의
채팅 절은 프롬프트 조각 `issue_chat` 으로 받는다. 화면 감사 3회차(#760)의 채팅 건 G1-24·25·26 은
`tests/test_ux_r3_p1.py` 에서 옮겨 왔다. 플러그인을 끈 콘솔은 import 자체가 갈리므로 자식
프로세스(`HOME`, `WATCHDOG_TRACKER_DB` 임시)에서 잰다."""
import datetime
import json
import os
import re
import subprocess
import sys

import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다

import pytest  # noqa: E402

import chat  # noqa: E402
import chat_ui  # noqa: E402
import issues  # noqa: E402
import plugin_registry  # noqa: E402
import prompt_pieces  # noqa: E402
import tracker  # noqa: E402
from helpers import LiveConsole  # noqa: E402


# ── G1-24·25·26 채팅(화면 감사 3회차, #760) ───────────────────────────────────

def test_g1_24_epoch_zero_activity_is_no_activity():
    now = datetime.datetime(2026, 9, 24, 12, 0, tzinfo=chat.KST)
    assert chat._ts("1970-01-01T00:00:00Z") is None
    assert chat.activity_label("1970-01-01T00:00:00Z", now) == ""
    assert chat._ts("2026-09-20T10:00:00+09:00") is not None
    rows = [{"name": "a", "last_active": "1970-01-01T00:00:00Z"},
            {"name": "b", "last_active": "2026-09-20T10:00:00+09:00"}]
    assert [r["name"] for r in chat._by_activity(rows)] == ["b", "a"]


def test_g1_25_empty_room_text_has_no_direction_and_hides_in_one_column():
    html = chat.render_page("tok", {})
    assert "왼쪽에서 공간을 고른다" not in html
    assert ('<div class="card chat-noroom"><div class="row-detail">'
            '공간을 고르면 대화가 여기 열린다.</div></div>') in html
    assert re.search(r"@media \(max-width:899\.98px\)\{\s*\.chat-noroom\{display:none\}",
                     chat_ui.CHAT_CSS)


def test_g1_25_hide_rule_does_not_touch_the_message_pick_checkboxes():
    """`.chat-pick` 은 메시지 고르기 체크박스다 — 빈 방 안내를 숨기는 규칙이 그
    이름을 쓰면 폰에서 체크박스가 통째로 사라진다(구현 중 실제로 한 번 그렇게 썼다)."""
    hides = [sel for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", chat_ui.CHAT_CSS)
             if "display:none" in body]
    assert any(".chat-noroom" in s for s in hides)          # 그물이 규칙을 본다
    for sel in hides:
        assert ".chat-pick" not in [s.strip() for s in sel.split(",")], sel


def test_g1_26_space_row_carries_its_full_name_as_title(monkeypatch):
    label = "DM: 이대리 <lee@example.com>"
    monkeypatch.setattr(chat, "_run", lambda argv: json.dumps(
        {"name": "spaces/A", "type": "DIRECT_MESSAGE", "label": label,
         "last_active": ""}, ensure_ascii=False) + "\n")
    body = chat.render_spaces_fragment()
    assert 'title="DM: 이대리 &lt;lee@example.com&gt;"' in body
    # 기존 계약(클래스 바로 뒤 href)은 그대로 — 고른 행 찾기가 이 순서에 기댄다
    assert re.search(r'class="row chat-space" href="/assist/chat\?space=spaces/A', body)


def _issue(title="채팅 조각 시험"):
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, title, size="M")
        conn.commit()
    finally:
        conn.close()
    return iid


def _forward(iid, n=1):
    conn = tracker.connect()
    try:
        chat.chat_add(conn, iid, [{"space": "spaces/A", "space_label": "시험 공간",
                                   "msg": f"spaces/A/messages/{n}", "at": "2026-10-01T10:00:00+09:00",
                                   "sender": "홍길동 <h@example.com>", "text": f"메시지 {n}"}], "pick")
        conn.commit()
    finally:
        conn.close()


def _sessions_box(body):
    """이슈 상세의 세션 칸(`#sessions`) 안쪽."""
    i = body.index('id="sessions"')
    return body[i:body.index("</section>", i)]


# ── 이슈 상세 채팅 카드 조각(⑦ issue.chat_card) ───────────────────────────────

def test_chat_fragment_is_a_line_when_empty_and_a_card_otherwise(monkeypatch):
    """전달분 0 이면 세션 칸 끝의 「구글 채팅에서 메시지 가져오기」 한 줄, 1 이면 세션 칸 뒤의 카드다(이슈 #20621 답 27)."""
    monkeypatch.setattr(chat, "_run", lambda argv: "")
    assert any(p == "google" for p, _fn in plugin_registry.FRAGMENTS["issue.chat_card"])
    empty, full = _issue("빈 채팅"), _issue("찬 채팅")
    _forward(full)
    line, name = chat.issue_card("tok", empty)
    assert name == "채팅 전달 0" and line.startswith('<a class="ses-chat"') and "arrow_right_alt" in line
    assert chat.issue_card("tok", full)[1] == ""
    with LiveConsole() as c:
        s1, b1 = c.get(f"/issues/{empty}")
        s2, b2 = c.get(f"/issues/{full}")
    assert (s1, s2) == (200, 200)
    box = _sessions_box(b1)
    assert "구글 채팅에서 메시지 가져오기" in box and f'href="/assist/chat?issue={empty}"' in box
    assert "구글 채팅에서 메시지 가져오기" not in b2
    card = f'href="/assist/chat?issue={full}"'
    assert "메시지 1" in b2 and card not in _sessions_box(b2)
    assert b2.index(card) > b2.index('id="sessions"')


# ── 발사 프롬프트 조각(⑨ issue_chat) ───────────────────────────────────────

def test_issue_prompt_carries_chat_block_through_piece(monkeypatch):
    """전달분이 있는 이슈의 발사 프롬프트에 채팅 절이 실린다 — 핵심은 조각 자리로만 부른다."""
    monkeypatch.setattr(chat, "_run", lambda argv: "")
    assert "issue_chat" in prompt_pieces.PIECES
    iid = _issue("프롬프트 조각 시험")
    _forward(iid)
    conn = tracker.connect()
    try:
        row = tracker.get(conn, iid)
    finally:
        conn.close()
    p = issues.session_prompt(row)
    assert "채팅 전달분(최근이 위" in p and "홍길동 <h@example.com>: 메시지 1" in p
    # 조각을 비우면 절이 없다(핵심 기본값은 빈 글)
    monkeypatch.delitem(prompt_pieces.PIECES, "issue_chat")
    assert "채팅 전달분" not in issues.session_prompt(row)


# ── google 을 끈 콘솔(자식 프로세스) ──────────────────────────────────────────

_OFF_PROBE = r'''
import json, os, sys
sys.path.insert(0, os.path.join(os.getcwd(), "tests"))
import console, issues, prompt_pieces, tracker, ui
from helpers import LiveConsole
c = tracker.connect()
try:
    iid = tracker.create(c, "끈 채팅", size="M")
    c.commit()
    row = tracker.get(c, iid)
finally:
    c.close()
with LiveConsole() as lc:
    get_chat = lc.get_raw("/chat")[0]
    get_frag = lc.get("/fragment/chat-spaces")[0]
    post_pick = lc.post("/chat/pick", {"x": "1"})[0]
    detail = lc.get(f"/issues/{iid}")
print(json.dumps({
    "plugins": sorted([r.name, r.state] for r in console.PLUGINS),
    "get_chat": get_chat, "get_frag": get_frag, "post_pick": post_pick,
    "drawer": "/chat" in ui.drawer("/"), "group": "/chat" in ui.GROUP,
    "key": "/chat" in ui.HOTKEY_DEFAULTS,
    "detail": detail[0], "card": "채팅 전달 0" in detail[1] or "/chat?issue=" in detail[1],
    "prompt": "채팅 전달분" in issues.session_prompt(row),
    "piece": "issue_chat" in prompt_pieces.PIECES,
}))
'''


@pytest.fixture(scope="module")
def off_state(tmp_path_factory):
    """google 을 뺀 켤 목록으로 띄운 콘솔의 상태. 콘솔 import 가 무거워 모듈에서 한 번만 띄운다."""
    tmp = tmp_path_factory.mktemp("google-off")
    home = tmp / "home"
    home.mkdir()
    env = {k: v for k, v in os.environ.items()
           if k not in ("WATCHDOG_PLUGINS", "WATCHDOG_PLUGIN_PATH")}
    env.update({"HOME": str(home), "WATCHDOG_TRACKER_DB": str(tmp / "t.db"),
                "WATCHDOG_PLUGINS": "edgesquare,meetings", "WATCHDOG_PLUGIN_PATH": "",
                "XDG_RUNTIME_DIR": str(home)})       # 사용자 systemd 없음 — 세션 조회가 진짜 scope 를 안 띄운다(이슈 #20710)
    p = subprocess.run([sys.executable, "-c", _OFF_PROBE], cwd=ghelpers.WD, env=env,
                       capture_output=True, text=True, timeout=180)
    assert p.returncode == 0, p.stderr[-2000:]
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_chat_routes_absent_when_google_off(off_state):
    st = off_state
    assert ["google", "off"] in st["plugins"]
    # 옛 `/chat` 은 코어 흡수 표가 받는다 — 흡수처 `/assist` 는 끈 설치에 없다(#2348 판 2)
    assert (st["get_chat"], st["get_frag"], st["post_pick"]) == (302, 404, 404)
    assert (st["drawer"], st["group"], st["key"]) == (False, False, False)
    # 이슈 상세에는 채팅 카드도 빈 카드 묶음의 「채팅 전달 0」도 없고, 발사 프롬프트에 채팅 절이 없다
    assert st["detail"] == 200 and st["card"] is False
    assert (st["prompt"], st["piece"]) == (False, False)
