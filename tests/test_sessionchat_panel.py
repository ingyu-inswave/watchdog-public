"""이슈 대화 면의 세션 대화(옛 정보 면 패널, 이슈 #769 spec 8.1·8.5 → #2245)와 web/sessionchat.js.

JS 의 행동은 라이브 확인(Task 8, tests/live/sessionchat.mjs)이 브라우저에서 잰다. 여기서는
그 방어가 소스에서 사라지는 것을 막는다.
"""
import re

import issues
import sessionchat_data as sd
import tracker
import ui

JS = ui.SESSIONCHAT_JS


def _talk(iid, monkeypatch, agents=None):
    """대화 면(`/issues/<id>/talk`) — 옛 정보 면 작성칸 패널의 붙박이는 여기로 옮겼다(이슈 #2245)."""
    import commits
    import talkview
    monkeypatch.setattr(commits, "discover", lambda i: ([], ""))
    code, html = talkview.render_page("tok", iid, agents=agents, registry=None)
    assert code == 200
    return html


def test_talk_face_carries_the_dock_form_with_the_script_once(conn, monkeypatch):
    iid = sd.issue_with_session(conn)
    conn.commit()
    html = _talk(iid, monkeypatch)
    assert html.count('id="sessionchat"') == 1
    assert html.count(JS) == 1
    assert f'action="/issues/{iid}/sessionchat"' in html and 'enctype="multipart/form-data"' in html
    # 파일도 받는다(#2022) — 클립 칸(`name="img"`)과 ＋ 서랍의 「파일」 칸은 형식을 거르지 않는다. 그림만 고르는 칸은 서랍의
    # 「사진」·「카메라」 둘뿐이다(#2395)
    import re
    assert 'name="img" multiple class="sc-pick"' in html          # hidden 이면 키보드로 못 고른다(이슈 #20799)
    files = re.findall(r'<input type="file"[^>]*>', html)
    img = next(f for f in files if 'name="img"' in f)
    assert "accept=" not in img
    assert sum('accept="image/*"' in f for f in files) == 2
    assert any("accept=" not in f and 'name="img"' not in f for f in files)
    assert '<span class="sc-lab">파일</span>' in html
    # 붙박이(이슈 #2112): 새 줄 칩 · 알림 줄(#20061 ⋮ 메뉴 알림 줄이 바로 위) · 확인 칸 · 머리 칸 자리 · 지금 줄 자리 · 작성칸.
    # 처음 지금 줄은 「불러오는 중」이다
    dock = html[html.index('<div class="sc-dockwrap">'):]
    assert dock.startswith('<div class="sc-dockwrap"><button type="button" class="sc-newc" hidden></button>'
                           '<div class="tk-noteslot" role="status"></div>'
                           '<div class="sc-noteslot"></div><div class="sc-confirmslot"></div>')
    assert dock.index('data-kind="loading"') < dock.index("<form ")
    assert "불러오는 중" in dock and "기록과 상태를 받는 중" in dock


def test_info_face_has_no_panel_whatever_the_session(conn):
    """정보 면에는 세션 대화 패널이 없다 — 세션 행이 있어도, 살아 있는 목록으로 풀려도(이슈 #2245)."""
    bare = tracker.create(conn, "세션 없는 이슈", size="M")
    iid = sd.issue_with_session(conn, claude_sid="")
    conn.commit()
    for i, agents in ((bare, None), (iid, None), (iid, sd.live())):
        code, html = issues.render_issue_detail("tok", i, agents=agents)
        assert code == 200 and 'id="sessionchat"' not in html and JS not in html


def test_js_is_one_iife_without_reserved_marks():
    """표지 문구를 쓰지 않고 해시를 바꿔 이동하지 않는다(#769 설계 — #717 함정). 대화 면은 처음 자리(판단 30)에서 해시
    `#s-<sid8>` 을 **읽기만** 한다 — 쓰기(`….hash =`)는 여전히 없다."""
    body = re.sub(r"/\*.*?\*/", "", JS, flags=re.S).strip()
    assert body.startswith("(function(){") and body.endswith("})();")
    for bad in ("조회 실패", "줄 중", "못 물어봤다"):
        assert bad not in JS, bad
    assert not re.search(r"\.hash\s*=(?!=)", body)


def test_js_polls_with_stamp_and_no_stream():
    """이슈 #807 → #2112 — 이벤트 스트림 없이 바뀔 때까지 기다리는 요청(`wait=1`)이나 5초 주기로 다시 받고, 지난 조각의
    stamp 를 실어 304 를 받는다."""
    assert "stamp=" in JS and "wait=1" in JS and "EventSource" not in JS


def test_js_clears_input_whenever_mid_came_back():
    """Review Focus 3 — 이어 깨우기만 실패해도 우편은 들어갔다. 다시 보내면 중복이다."""
    assert "if (j.mid) {" in JS


def test_js_paste_keeps_text():
    """Review Focus 4 — 글과 이미지가 함께 든 클립보드면 글 붙여넣기를 막지 않는다."""
    assert "getData('text/plain')" in JS


def test_js_add_does_not_filter_by_type():
    """Review Focus 5 — 형식 표지가 없는 폰 파일을 조용히 버리지 않는다(판별은 서버가 한다)."""
    start = JS.index("function add(")
    assert "image/" not in JS[start:JS.index("function send(")]


def test_js_guards_double_send_and_sends_json_accept():
    assert "if (btn.disabled) return;" in JS
    assert "'Accept': 'application/json'" in JS


def test_js_retries_after_a_failed_fetch():
    """Review Important 1 — 조각 refetch 가 실패해도 대기·작업 중 폴링이 영영 멈추면
    안 된다(spec 8.5 "5초 뒤 다시 받는다"). schedule() 은 성공 경로에서만 불려 실패
    한 번이 재시도 타이머를 영영 안 거는 결함이 있었다 — catch 가 스스로 5초 뒤
    재시도를 걸어야 한다. 성공하면 그 실패 메시지만 지운다(보내기·이어 깨우기
    메시지는 그대로 둔다)."""
    start = JS.index("function load(")
    end = JS.index("function draw(")
    fn = JS[start:end]
    catch_at = fn.index(".catch(")
    then_part, catch_part = fn[:catch_at], fn[catch_at:]
    assert "fail(" in catch_part                       # 실패 처리는 시간 초과와 한 함수다(이슈 #20026)
    assert "again(5000)" in JS[JS.index("function fail("):JS.index("function tick(")]
    assert "loadErr" in then_part and "say('')" in then_part


def _phone_now_block():
    """`#sessionchat .now{…}` 폰 규칙을 든 `@media (max-width:767px){…}` 블록 본문."""
    from helpers import media_block
    css, head, i = ui.CSS, "@media (max-width:767px){", 0
    while True:
        i = css.index(head, i)
        body = media_block(css[i:], head)
        if "#sessionchat .now{" in body:
            return body
        i += len(head)


def test_phone_stopping_line_puts_the_seconds_on_their_own_row():
    """합격 측정 D6 — 390 폭 「멈추는 중」(단추 둘, `.now.two`)에서 이름과 초 글이 겹쳤다(초 칸이 0 으로 줄어 왼쪽으로 넘침).
    단추 둘인 지금 줄은 폰에서 초를 제 줄로 내린다. 데스크톱 한 줄(`"k d sec acts"`)은 그대로다."""
    body = _phone_now_block()
    rule = body[body.index("#sessionchat .now.two{"):]
    rule = rule[:rule.index("}")]
    rows = re.search(r'grid-template-areas:((?:"[^"]*"\s*)+)', rule).group(1)
    first, *rest = re.findall(r'"([^"]*)"', rows)
    assert "sec" not in first and "k" in first and "acts" in first and any("sec" in r for r in rest)
    assert ('\n#sessionchat .now{display:grid;grid-template-columns:auto minmax(0,1fr) auto auto;'
            'grid-template-areas:"k d sec acts";') in ui.CSS


def test_phone_now_line_without_buttons_is_one_short_row():
    """이슈 #2333 — 폰 바닥 칸의 지금 줄이 「쉬는 중」 / 「HH:MM:SS 턴 끝 — …」 두 줄에 첫 줄 48px(터치 `--row`)을 써서 바닥 칸이
    화면 1/4 을 먹었다. 폰에서 지금 줄 글자는 보조 글 크기이고, 단추가 없는 지금 줄은 이름·설명·초 한 줄(높이는 글 높이)이다.
    단추가 있는 줄(`.now` 기본 폰 규칙)은 첫 줄 `var(--row)` 누름 높이를 그대로 둔다."""
    body = _phone_now_block()
    assert "#sessionchat .now{font-size:var(--fs-meta)}" in body
    rule = body[body.index("#sessionchat .now:not(:has(.acts)){"):]
    rule = rule[:rule.index("}")]
    rows = re.findall(r'"([^"]*)"', re.search(r'grid-template-areas:((?:"[^"]*"\s*)+)', rule).group(1))
    assert rows == ["k d sec"]
    assert "grid-template-rows:auto" in rule and "min-height:0" in rule
    base = body[body.index("#sessionchat .now{grid-template-columns"):]
    assert "grid-template-rows:var(--row) auto" in base[:base.index("}")]
