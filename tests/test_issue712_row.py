"""#712 태스크 C — 목록 한 줄의 세 층(말·태그·알약).

이 파일이 재는 것은 **위계**다. 종전엔 조각이 전부 같은 무게로 가운뎃점에
꿰여 있었다(실측 2026-09-21 라이브 /issues: 조각 최대 6·중앙 3). 그 상태에서
사람은 「열림」과 「미판정」이 같은 말인지, 「제안 클로드」가 기계의 추측인지
확정인지를 줄에서 못 읽었다.
"""
import re

import issues
import tracker


def _mk(conn, **kw):
    tracker.set_src("web", "t")
    try:
        return tracker.create(conn, kw.pop("title", "이슈"),
                              size=kw.pop("size", "M"), **kw)
    finally:
        tracker.clear_src()


def _detail(html, iid):
    """그 행의 `.row-detail` 안쪽만 자른다 — 통짜 html 을 재면 옆 행이나
    폼 마크업에 우연히 걸려 거짓 초록이 난다(test_triage_row._verdict_form
    과 같은 이유)."""
    i = html.index(f"#{iid} ")
    j = html.index('<div class="row-detail">', i) + len('<div class="row-detail">')
    return html[j:html.index("</div>", j)]


# ── 진단 2 — 태그는 쉼표 원문이 아니라 토큰이다 ───────────────────

def test_tags_split_into_tokens(conn):
    iid = _mk(conn, tags="edgesquare,feature")
    html = issues.issue_rows([dict(tracker.get(conn, iid))], "tok", "/issues")
    d = _detail(html, iid)
    assert '<span class="tag">edgesquare</span>' in d
    assert '<span class="tag">feature</span>' in d
    # 쉼표째 원문이 그대로 흐르면 안 된다 — 이것이 종전 동작이다.
    assert "edgesquare,feature" not in d


def test_tag_token_is_not_a_tap_target_class(conn):
    """태그를 `.chip`·`a.pill` 로 만들면 폰 블록의 min-height:44px 가 걸려
    태그 하나가 44px 표적이 되고 **행이 되레 자란다** — 이 판의 목표와
    정반대다. 태그는 누를 것이 아니라 읽을 것이라 그 규칙 밖이 맞다."""
    iid = _mk(conn, tags="db")
    d = _detail(issues.issue_rows([dict(tracker.get(conn, iid))], "tok", "/"),
                iid)
    assert '<span class="tag">db</span>' in d
    assert 'class="chip"' not in d
    assert '<a class="pill' not in d


def test_empty_and_dirty_tags_make_no_token(conn):
    """`a,,b` 같은 값이 빈 토큰을 낳으면 안 된다 — 빈 상자가 줄에 선다."""
    iid = _mk(conn, tags="a,,b")
    d = _detail(issues.issue_rows([dict(tracker.get(conn, iid))], "tok", "/"),
                iid)
    assert d.count('<span class="tag">') == 2
    assert '<span class="tag"></span>' not in d


# ── 진단 1 — 「열림 · 미판정」은 같은 말을 두 번 한다 ──────────────

def test_open_label_dropped_when_untriaged(conn):
    iid = _mk(conn)                      # owner='' → 칩은 untriaged
    d = _detail(issues.issue_rows([dict(tracker.get(conn, iid))], "tok", "/"),
                iid)
    assert tracker.CHIP_LABEL["untriaged"] in d
    assert tracker.STATE_LABEL["open"] not in d


def test_other_states_keep_their_label(conn):
    """진행·보류·완료의 라벨은 미판정과 **다른 사실**이라 그대로 둔다.
    생략 규칙을 `chip == untriaged` 하나로만 걸면 여기가 무너진다."""
    for st in ("doing", "hold", "done"):
        iid = _mk(conn, title=f"상태{st}")
        tracker.update(conn, iid, state=st)
        d = _detail(issues.issue_rows([dict(tracker.get(conn, iid))],
                                      "tok", "/"), iid)
        assert tracker.STATE_LABEL[st] in d, st


# ── 진단 3 — 층 사이의 구분자 ────────────────────────────────────

def test_pills_are_not_strung_by_middot(conn):
    """알약은 제 배경으로 이미 갈려 있다 — 가운뎃점을 또 넣으면 두 번 가르는
    꼴이고, 그래서 조각이 여섯이 됐다. 알약 사이는 공백이다."""
    iid = _mk(conn, tags="db")
    tracker.set_owner_hint(conn, iid, "claude")
    row = dict(tracker.get(conn, iid))
    html = issues.issue_rows([row], "tok", "/", idle={iid: 30})
    d = _detail(html, iid)
    assert re.search(r'</span>\s*·\s*<span class="pill', d) is None


# ── 진단 4 — 기계의 추측과 시간 사실은 같은 색이면 안 된다 ────────

def test_hint_is_neutral_and_idle_is_warn(conn):
    iid = _mk(conn)
    tracker.set_owner_hint(conn, iid, "claude")
    row = dict(tracker.get(conn, iid))
    d = _detail(issues.issue_rows([row], "tok", "/",
                                  idle={iid: tracker.IDLE_DROP_DAYS + 3}), iid)
    # 제안 = 기계의 추측 → 중립. 멈춤 = 시간 사실 → 경고.
    assert '<span class="pill idle">제안 클로드</span>' in d
    assert f'<span class="pill warn">{tracker.IDLE_DROP_DAYS + 3}일 멈춤</span>' in d
    # 둘이 같은 톤으로 서면 사람이 추측을 사실로 읽는다.
    assert '<span class="pill warn">제안 클로드</span>' not in d


# ── 진단 5 — 판정은 세그먼트 한 덩어리 ───────────────────────────

def test_verdict_is_a_segment_and_keeps_its_contract(conn):
    """모양만 바뀌고 제출 계약(handle_row_verdict)은 그대로여야 한다 —
    이름·값·checked 가 살아 있지 않으면 화면은 예뻐지고 판정은 죽는다."""
    iid = _mk(conn)
    tracker.set_owner_hint(conn, iid, "claude")
    html = issues.issue_rows([dict(tracker.get(conn, iid))], "tok", "/issues")
    i = html.index(f'action="/issues/{iid}/verdict">')
    form = html[i:html.index("</form>", i)]
    assert '<div class="seg">' in form
    for v in ("claude", "me", "drop"):
        assert f'name="verdict" value="{v}"' in form
    # 제안이 claude 였으니 그 칸이 미리 찍혀 있어야 한다(#710 계약).
    assert 'value="claude" checked' in form


# ── 사용자 피드백 2026-09-21 ②③ ─────────────────────────────────

def _css():
    import ui
    return ui.CSS


def test_confirm_button_is_the_same_size_but_a_different_kind(conn):
    """「확정」의 **키는** 세그먼트와 같고 **결은 달라야** 한다.

    1회차 피드백: 맨 `<button>` 이라 전역 `button{font-size:16px}` 를 받아
    혼자 16px 로 섰다 — 키를 맞췄다. 2회차: 그러면서 배경까지 세그먼트의
    회색으로 맞췄더니 셋과 확정이 **통째로 한 덩어리**로 보였다("버튼 3개는
    괜찮았는데 라디오 박스가 됐다"). 고를 것 셋과 누를 것 하나는 다른
    물건이다 — 채움이 아니라 테두리로 갈린다."""
    css = _css()
    i = css.index(".row.rowform>form.vform button[type=submit]{")
    rule = css[i:css.index("}", i)]
    assert "font-size:calc(12px * var(--uz, 1))" in rule                 # 키는 같다
    assert "background:var(--surface-2)" not in rule  # 안 고른 칸과 안 겹친다
    assert "border:1px solid var(--accent)" in rule   # 결로 갈린다
    # 셋은 그대로 세그먼트다 — 확정을 고치며 셋을 건드리지 마라.
    j = css.index(".vform .seg label{")
    assert "border-left:1px solid var(--border)" in css[j:css.index("}", j)]


def test_action_buttons_sit_at_the_row_end_on_desktop(conn):
    """✓ 와 ⋯ 가 판정 칸 있는 행에서만 가운데로 밀려, 같은 버튼이 행마다
    다른 자리에 섰다(사용자 피드백). flex `order` 로 **시각 순서만** 바꾼다 —
    DOM 을 바꾸면 `_rowmenu` JS·키보드 순회가 따라 움직인다. 폰에는 안 건다:
    거기선 ⋯ 가 이미 첫 줄 오른쪽 끝이고, 바꾸면 셋째 줄로 밀린다."""
    css = _css()
    i = css.index("@media (min-width:701px)")
    block = css[i:i + 200]
    assert ".row.rowform>form.quickdone" in block
    assert ".row.rowform>details.rowmenu" in block
    assert "order:1" in block
    # DOM 순서는 그대로여야 한다 — 판정 칸이 여전히 마지막이다.
    iid = _mk(conn)
    tracker.set_owner_hint(conn, iid, "claude")
    html = issues.issue_rows([dict(tracker.get(conn, iid))], "tok", "/issues")
    assert html.index("rowmenu") < html.index('class="vform"')


def test_saving_keeps_the_scroll_position(conn):
    """이 콘솔의 폼은 전부 POST → 302 → 새 GET 이라 브라우저가 스크롤을 0 으로
    놓는다 — 143행짜리 목록에서 판정 한 번, 메뉴 항목 한 번마다 보던 자리를
    잃으면 「훑으며 처리한다」가 성립하지 않는다(사용자 피드백 2026-09-21).

    좌표를 되돌린다. 앵커(`#i123`)가 아닌 이유는 둘이다 — 앵커는 그 행을
    화면 맨 위로 올려 붙여 앞뒤 맥락이 날아가고, 저장 뒤 **사라지는** 행
    (보관·판정 확정)에는 붙일 앵커 자체가 없다."""
    import ui
    assert ui.SCROLL_KEEP_JS in ui.SHELL_JS_PARTS
    js = ui.SCROLL_KEEP_JS
    # 제출 때 담고, 같은 경로로 돌아왔을 때만 되돌린다 — 상세로 튕기는
    # 동작(고정 등)이 쓰고 간 값으로 엉뚱한 화면을 내리면 안 된다.
    assert "addEventListener('submit'" in js
    assert "v.p===here()" in js
    # **읽는 즉시 지운다** — 안 지우면 사람이 손으로 맨 위로 올린 뒤
    # 새로고침했을 때 화면이 제멋대로 도로 내려간다.
    assert js.count("removeItem(K)") == 2
    # 해시로 들어온 이동은 건드리지 않는다.
    assert "location.hash" in js
