"""#703 — 목록 한 줄의 칩·크기와 판정 칸(spec §5 · §9)."""
import re

import pytest

import console
import issues
import tracker


def _mk(conn, **kw):
    tracker.set_src("web", "t")
    try:
        return tracker.create(conn, kw.pop("title", "이슈"),
                              size=kw.pop("size", "M"), **kw)
    finally:
        tracker.clear_src()


def _verdict_form(html, iid):
    """판정 칸 폼 자신의 마크업만 자른다 — 같은 행의 toggle·menu 폼도
    같은 `name="back"` 값을 싣고 라디오 계열 입력을 전혀 안 쓰지만,
    통짜 `html` 을 그대로 재면 우연히 그쪽 문자열에 걸려 거짓 초록이
    난다(1라운드 리뷰 finding 4 — `test_verdict_form_carries_back` 이
    `ui.hidden("back", back)` 삭제를 못 잡았던 이유).

    닫는 `>` 까지 찾는다 — `iid=1` 을 찾는 검색어가 `>` 없이 끝나면
    `/issues/1/verdict` 가 `/issues/10/verdict` 나 `/issues/11/verdict`
    의 앞부분과도 겹친다. 지금 테스트는 DB 마다 이슈 하나뿐이라 안
    걸리지만, 이 헬퍼는 공유 유틸이라 다음에 여러 행을 같이 넣는
    테스트가 이 함정을 밟을 수 있다(1라운드 컨트롤러 재검토)."""
    i = html.index(f'action="/issues/{iid}/verdict">')
    return html[i:html.index("</form>", i)]


def test_row_shows_chip_and_size(conn):
    iid = _mk(conn, owner="claude", size="S")
    rows = [dict(tracker.get(conn, iid))]
    html = issues.issue_rows(rows, "tok", "/issues")
    assert tracker.CHIP_ICON["ready"] in html
    assert tracker.SIZE_LABEL["S"] in html


def test_row_shows_wait_reason(conn):
    dep = _mk(conn, owner="claude", title="선행")
    iid = _mk(conn, owner="claude", title="후행")
    tracker.add_dep(conn, iid, dep)
    rows = [dict(tracker.get(conn, iid))]
    html = issues.issue_rows(rows, "tok", "/issues",
                             blockers={iid: [dep]})
    assert f"#{dep} 대기" in html


def test_verdict_cell_only_on_untriaged(conn):
    """판정 칸은 미판정 이슈에만 뜬다 — 판정한 줄에 또 뜨면 43건을 훑는
    동안 손이 멈추는 자리가 늘어난다."""
    un = _mk(conn, title="미판정")
    done = _mk(conn, title="판정됨", owner="me")
    html_un = issues.issue_rows([dict(tracker.get(conn, un))], "tok", "/issues")
    html_done = issues.issue_rows([dict(tracker.get(conn, done))], "tok", "/issues")
    assert 'name="verdict"' in html_un
    assert 'name="verdict"' not in html_done


def test_verdict_cell_never_shows_on_done_rows(conn):
    """완료된 이슈는 owner 가 비어 있어도 판정 칸을 안 낸다.

    라이브 사본 실측(2026-09-20): owner='' 인 이슈 637건 중 581건이 이미
    state='done' 다(크기·owner 게이트가 이 계획부터 걸려, 그 이전에 닫힌
    이슈는 owner 가 영원히 빈 채로 남는다). `triage_chip` 은 상태를
    "완료"로는 안 보고 owner 빈 값만 보므로 이 행도 "untriaged" 를 낸다 —
    걸러내지 않으면 끝난 일에 「확정」 버튼이 남고, 잘못 누르면
    `handle_row_verdict` 의 「안 함」 갈래가 이미 정해진 end_kind 를
    '절단'으로 덮어쓴다(데이터 훼손)."""
    iid = _mk(conn, title="옛날에 닫힘")  # owner="" 기본값 — 게이트 이전 자료 재현
    tracker.update(conn, iid, state="done", end_kind="완료")
    rows = [dict(tracker.get(conn, iid))]
    html = issues.issue_rows(rows, "tok", "/issues")
    assert 'name="verdict"' not in html


def test_verdict_row_is_a_rowform(conn):
    """판정 칸이 붙은 행은 `.row.rowform` 으로 난다 — 폼이 형제로 서는 행의
    레이아웃 관용구(ui.py, 이슈 #395 I2)다.

    이 표지가 없으면 `.row-main{flex:1;min-width:0}` 이 제목을 min-content
    까지 내주고 폼만 온전히 남는다. 폰 390 라이브 실측(2026-09-21, 이슈
    #707): 145 행 중 43 행의 본문이 28px 로 눌려 제목이 한 글자씩 세로로
    흘렀다. 판정 칸 없는 행에는 **안 붙는다** — 붙으면 목록 전체가
    `flex-wrap:wrap` 이 되어 폼 없는 행의 배지가 둘째 줄로 떨어진다."""
    un = _mk(conn, title="미판정")
    triaged = _mk(conn, title="판정됨", owner="me")
    html_un = issues.issue_rows([dict(tracker.get(conn, un))], "tok", "/issues")
    html_tr = issues.issue_rows([dict(tracker.get(conn, triaged))], "tok",
                                "/issues")

    def _row_tokens(html):
        # 속성이 `row` 로 끝나거나 뒤에 공백이 오는 것만 — 그냥 `row` 로
        # 열면 바깥 컨테이너 `<div class="rows">` 가 먼저 걸린다.
        m = re.search(r'<div class="(row(?: [^"]*)?)"', html)
        return set(m.group(1).split()) if m else set()

    assert "rowform" in _row_tokens(html_un)
    assert "rowform" not in _row_tokens(html_tr)
    # 폼 자신도 표지를 갖는다 — 같은 행의 빠른완료 폼과 갈려야 그 둘에
    # 서로 다른 폭 규칙이 선다(ui.py `.row.rowform>form.vform`).
    assert '<form class="vform"' in html_un


def test_hint_is_preselected(conn):
    """AI 제안이 **정확히 그 라디오에만** 찍혀 있다 — `"checked" in html`
    처럼 존재 유무만 보면, 엉뚱한 라디오(예: 항상 「안 함」)에 찍히는
    결함도 초록으로 통과한다. 이 계획의 여덟 거짓 초록 중 다섯째가 바로
    이 모양이었다(1라운드 리뷰 finding 5, 컨트롤러 판정 — 강화 의무:
    "브리프 스니펫은 논거지 계약이 아니다").

    43건을 훑는 동안 손이 멈추는 자리는 제안이 틀린 줄뿐이어야 한다."""
    iid = _mk(conn, title="제안 있음")
    tracker.set_owner_hint(conn, iid, "claude")
    html = issues.issue_rows([dict(tracker.get(conn, iid))], "tok", "/issues")
    form = _verdict_form(html, iid)
    assert 'value="claude" checked' in form
    assert 'value="me" checked' not in form
    assert 'value="drop" checked' not in form


def test_verdict_claude_sets_owner(conn):
    """판정 칸은 사람 클릭이라 src_kind='web' 이고 게이트를 통과한다."""
    iid = _mk(conn)
    tracker.set_src("web", "판정 칸")
    try:
        issues.handle_row_verdict(iid, {"verdict": ["claude"]})
    finally:
        tracker.clear_src()
    assert tracker.get(conn, iid)["owner"] == "claude"


def test_verdict_me_sets_owner(conn):
    iid = _mk(conn)
    tracker.set_src("web", "판정 칸")
    try:
        issues.handle_row_verdict(iid, {"verdict": ["me"]})
    finally:
        tracker.clear_src()
    assert tracker.get(conn, iid)["owner"] == "me"


def test_verdict_drop_closes_as_cut(conn):
    """「안 함」은 state='drop' 이 아니다 — 그 값은 STATES 에 없다(D1).

    착수 전 절단이고, 글로벌 룰이 "절단은 미완이 아니다" 로 그 어휘를
    이미 정했다."""
    iid = _mk(conn)
    tracker.set_src("web", "판정 칸")
    try:
        issues.handle_row_verdict(iid, {"verdict": ["drop"]})
    finally:
        tracker.clear_src()
    row = tracker.get(conn, iid)
    assert row["state"] == "done"
    assert row["end_kind"] == "절단"


def test_proposed_dep_chip_renders_seen_dep_hidden_field(conn):
    """최종 리뷰(재검토) — I2 의 방어는 **렌더 쪽에 그물이 없었다**.

    이제까지 `seen_dep` 를 쓰는 테스트 셋은 전부 `handle_row_verdict` 에
    직접 손으로 `{"seen_dep": [str(dep)]}` 을 써넣었다 — 렌더 함수
    (`_proposed_dep_chips`, `issue_rows` 를 거쳐 실제 화면이 쓰는 경로)가
    정말 그 필드를 내는지는 아무 테스트도 안 물었다. 그 줄이 지워져도
    5,789건이 전부 초록이었다(재검토 실측) — `seen` 이 늘 빈 집합이 되면
    `proposed_ids - seen` 이 제안 있는 **모든** 정상 판정 클릭에서 참이
    돼 400 이 나는데, 그 방향의 결함을 아무 테스트도 못 잡는다는 뜻이다
    (분류기가 평일마다 도니 43건 훑기의 상당수가 막힌다 — I2 가 막으려던
    것의 방향만 바뀐 재발).

    `issue_rows` 로 실제 화면이 부르는 경로 그대로 렌더해 `seen_dep`
    가 정말 나오는지 문자열로 직접 잰다 — **주의: 미판정(owner='') 이슈
    라야 판정 칸 자체가 렌더된다**(칩이 untriaged 가 아니면 `issue_rows`
    가 그 `<form>` 을 아예 안 낸다, `test_verdict_cell_only_on_untriaged`
    와 같은 전제)."""
    dep = _mk(conn, title="선행")
    iid = _mk(conn, title="후행")   # owner='' 로 남긴다 — 판정 칸이 뜨려면 필수
    tracker.add_dep(conn, iid, dep)
    conn.execute("UPDATE issue_dep SET proposed=1 WHERE issue_id=? AND dep_id=?",
                 (iid, dep))
    conn.commit()
    html = issues.issue_rows([dict(tracker.get(conn, iid))], "tok", "/issues",
                             proposed={iid: [dep]})
    form = _verdict_form(html, iid)
    assert f'name="seen_dep" value="{dep}"' in form


def test_verdict_confirms_proposed_deps(conn):
    """제안된 선행조건도 같은 클릭에서 굳는다. 이 동작이 없으면 AI 가
    제안한 의존은 영원히 제안으로 남아 칩 계산에 한 번도 안 잡힌다.

    `seen_dep`(최종 리뷰 I2)에 이 dep 를 실어 "판정 칸이 이 제안을 렌더
    했다"를 흉내 낸다 — 안 실으면 새로 생긴 제안으로 오인돼 400 이 난다
    (아래 `test_verdict_rejects_unseen_new_proposal` 이 그 경로 자체를
    잰다)."""
    dep = _mk(conn, title="선행")
    iid = _mk(conn, title="후행")
    tracker.add_dep(conn, iid, dep)
    conn.execute("UPDATE issue_dep SET proposed=1 WHERE issue_id=? AND dep_id=?",
                 (iid, dep))
    conn.commit()
    tracker.set_src("web", "판정 칸")
    try:
        issues.handle_row_verdict(
            iid, {"verdict": ["claude"], "seen_dep": [str(dep)]})
    finally:
        tracker.clear_src()
    row = conn.execute(
        "SELECT proposed FROM issue_dep WHERE issue_id=? AND dep_id=?",
        (iid, dep)).fetchone()
    assert row["proposed"] == 0


def test_verdict_drops_unchecked_deps(conn):
    """사용자가 × 로 지운 제안은 삭제된다.

    `seen_dep`(최종 리뷰 I2) — 위 테스트와 같은 이유로 렌더가 본 것을
    흉내 낸다. `drop_dep` 는 체크한 것만, `seen_dep` 는 렌더된 전부다
    (실제 HTML 이 그렇게 낸다 — `_proposed_dep_chips` 참고)."""
    dep = _mk(conn, title="선행")
    iid = _mk(conn, title="후행")
    tracker.add_dep(conn, iid, dep)
    conn.execute("UPDATE issue_dep SET proposed=1 WHERE issue_id=? AND dep_id=?",
                 (iid, dep))
    conn.commit()
    tracker.set_src("web", "판정 칸")
    try:
        issues.handle_row_verdict(
            iid, {"verdict": ["claude"], "drop_dep": [str(dep)],
                 "seen_dep": [str(dep)]})
    finally:
        tracker.clear_src()
    assert conn.execute(
        "SELECT COUNT(*) c FROM issue_dep WHERE issue_id=? AND dep_id=?",
        (iid, dep)).fetchone()["c"] == 0


def test_verdict_rejects_new_proposal_the_form_never_saw(conn):
    """최종 리뷰 I2 — 판정 칸을 연 뒤(=`seen_dep` 를 만든 뒤) AI 분류기가
    이 이슈에 새 `proposed=1` dep 를 심으면, 그 렌더 시점 폼을 그대로
    제출해도 확정되면 안 된다("AI 제안을 확정으로 쓰지 않는다", 글로벌
    제약). 제출은 400 으로 거절되고 새 제안은 proposed=1 그대로 남는다
    — 사람이 한 번도 못 본 제안이 판정 클릭 하나로 조용히 굳는 것이
    이 그물이 막는 것이다."""
    old_dep = _mk(conn, title="렌더 시점에 있던 제안")
    iid = _mk(conn, title="후행")
    tracker.add_dep(conn, iid, old_dep)
    conn.execute("UPDATE issue_dep SET proposed=1 WHERE issue_id=? AND dep_id=?",
                 (iid, old_dep))
    conn.commit()
    # 폼이 렌더될 때 본 것은 old_dep 뿐이다(seen_dep 가 그걸 증언한다).
    new_dep = _mk(conn, title="렌더 뒤 분류기가 새로 제안")
    tracker.add_dep(conn, iid, new_dep)
    conn.execute("UPDATE issue_dep SET proposed=1 WHERE issue_id=? AND dep_id=?",
                 (iid, new_dep))
    conn.commit()
    tracker.set_src("web", "판정 칸")
    try:
        code, *_ = issues.handle_row_verdict(
            iid, {"verdict": ["claude"], "seen_dep": [str(old_dep)]})
    finally:
        tracker.clear_src()
    assert code == 400
    rows = {r["dep_id"]: r["proposed"] for r in conn.execute(
        "SELECT dep_id, proposed FROM issue_dep WHERE issue_id=?", (iid,))}
    assert rows == {old_dep: 1, new_dep: 1}, (
        "거절이면 아무것도 안 바뀐다 — old_dep 도 함께 확정되면 안 된다")
    assert tracker.get(conn, iid)["owner"] == "", "거절이면 owner 도 안 바뀐다"


def test_verdict_rejects_unknown_value(conn):
    iid = _mk(conn)
    code, *_ = issues.handle_row_verdict(iid, {"verdict": ["아무거나"]})
    assert code == 400


# ─────────────────────────────────────────────────────────────────────────
# 브리프에 없던 경로를 추가로 고정한다 — proposed_deps_map 신설·today.py
# 세 번째 호출부·back 왕복은 브리프 원문에 없던 교정이라, 브리프의 시나리오
# 만으로는 회귀를 못 잡는다. 라이브 사본(2026-09-20) 렌더로 실측하다 드러난
# 완료 행 오작동(done+owner='' 581건에 판정 칸이 붙던 것)도 여기 포함한다.

def test_open_blockers_map_excludes_proposed(conn):
    """proposed=1 인 선행은 '미완 선행'에 안 잡힌다 — 잡히면 승인 전 제안이
    분류 칩을 ⛔ 로 세워, 자동 발사가 사람 승인 전에 멎는다."""
    dep = _mk(conn, title="선행")
    iid = _mk(conn, owner="claude", title="후행")
    tracker.add_dep(conn, iid, dep)
    conn.execute("UPDATE issue_dep SET proposed=1 WHERE issue_id=? AND dep_id=?",
                 (iid, dep))
    conn.commit()
    assert tracker.open_blockers_map(conn, [iid]) == {}


def test_row_decisions_dcounts_are_different_shapes(conn):
    """dcounts(이슈당 열린 결정 **개수**, 정수)를 decisions(열린 결정
    **목록**) 자리에 잘못 넘기면 `triage_chip` 이 정수를 리스트로
    인덱싱하다 TypeError 로 죽는다 — issue_rows 가 둘을 안 섞어 쓴다는
    것을 고정한다."""
    iid = _mk(conn, owner="claude", title="결정 있음")
    rows = [dict(tracker.get(conn, iid))]
    html = issues.issue_rows(rows, "tok", "/issues",
                             decisions={iid: [{"title": "이 값이 맞나"}]},
                             dcounts={iid: 3})
    assert "이 값이 맞나" in html
    assert tracker.CHIP_LABEL["mine"] in html


def test_verdict_form_carries_back(conn):
    """판정 칸 폼 **자신이** `back` 을 실어야 확정 후 같은 필터 화면으로
    돌아간다 — `/issues` 로 고정하면 필터 걸고 훑던 사람이 판정 한
    번마다 무필터 목록 최상단으로 튕긴다.

    같은 행의 toggle·menu 폼도 같은 back 값을 싣는다 — 통짜 html 을
    그대로 재면 그쪽에 걸려 판정 폼 자신에서 `ui.hidden("back", back)`
    을 지워도 초록이 나온다(1라운드 리뷰 finding 4, 실측: 19건 전부
    통과했었다). `_verdict_form` 으로 판정 폼 자신의 마크업만 자른다."""
    iid = _mk(conn, title="미판정")
    html = issues.issue_rows([dict(tracker.get(conn, iid))], "tok",
                             "/issues?state=open")
    form = _verdict_form(html, iid)
    assert 'name="back" value="/issues?state=open"' in form


def test_verdict_redirects_to_back(conn):
    """핸들러가 그 `back` 을 실제로 돌려준다 — 폼이 실어도 핸들러가
    무시하면 왕복이 반쪽이다."""
    iid = _mk(conn)
    tracker.set_src("web", "판정 칸")
    try:
        code, _body, loc = issues.handle_row_verdict(
            iid, {"verdict": ["claude"], "back": ["/issues?state=open"]})
    finally:
        tracker.clear_src()
    assert (code, loc) == (200, "/issues?state=open")


def test_today_triage_wires_proposed_deps(conn):
    """`/`(today._triage_cards)도 `/issues` 와 같은 제안 칩을 낸다 —
    proposed= 를 안 넘기면 같은 이슈인데 화면마다 판정 칸 모양이
    달라진다(컨트롤러 판정 — today.py 는 브리프가 셌던 두 호출부 밖의
    세 번째 호출부다)."""
    import today
    dep = _mk(conn, title="선행")
    iid = _mk(conn, title="긴급 미판정", kind="urgent")
    tracker.add_dep(conn, iid, dep)
    conn.execute("UPDATE issue_dep SET proposed=1 WHERE issue_id=? AND dep_id=?",
                 (iid, dep))
    conn.commit()
    html = today._triage_cards("tok")
    assert 'name="verdict"' in html
    assert f'value="{dep}"' in html


def test_today_triage_wires_decisions(conn):
    """`/`(today._triage_cards) 의 owner='me' 행도 열린 결정 제목을 칩
    사유로 낸다 — decisions= 를 안 넘기면 `triage_chip` 이 6단계
    (owner=='me')로 떨어져 사유가 "내가 함"으로 뭉개지고, 그 줄에 결정이
    열려 있다는 사실이 화면에서 사라진다.

    owner='me' 를 쓰는 이유는 이 실패 모양의 진짜 경계다 — owner=''
    (미판정) 행은 `triage_chip` 2단계에서 이미 "untriaged" 로 끝나
    decisions 를 아예 안 보므로, 그 값으로는 이 배선이 빠져도 안 걸린다."""
    import today
    iid = _mk(conn, title="긴급 결정 대기", owner="me", kind="urgent")
    tracker.add_decision(conn, iid, title="N 기본값을 얼마로 둘까", body="b")
    html = today._triage_cards("tok")
    assert "N 기본값을 얼마로 둘까" in html


def test_parse_issue_path_accepts_verdict_action():
    """화이트리스트가 첫 관문 — 여기 없으면 폼 elif 는 영영 안 불린다
    (이슈 #192·#200 이 이미 두 번 밟은 함정과 같은 유형)."""
    assert console.parse_issue_path("/issues/7/verdict") == (7, "verdict")
    assert console.parse_issue_path("/issues/7/verdict/x") == (None, "")


def test_console_routes_verdict_before_catchall():
    """폼 elif 누락 시 catch-all(handle_update)이 제목·본문을 비운다 —
    소스 스캔으로 배선을 고정(test_issue192.test_console_routes_dep_before_catchall
    과 같은 관용). 핸들러 이름은 `handle_row_verdict` 다 — `handle_verdict`
    는 `verdict.py` 의 접힌 화면 몫이라 console.py 소스에 그 문자열이 있으면
    안 된다(test_issue494.test_verdict_post_route_stays_folded_and_is_documented
    가 지킨다, 여기서는 되풀이하지 않는다)."""
    # 이슈 #737 — 소스 글자 대신 동작 표를 실제로 지나가 잰다.
    from helpers import issue_action_dispatch
    assert issue_action_dispatch("verdict") == ["handle_row_verdict"]


# ─────────────────────────────────────────────────────────────────────────
# 1라운드 리뷰 수리 — 독립 리뷰(Critical 1 · Important 2) + 컨트롤러 측정·
# 판정(finding 3·5·6). 렌더 쪽 방어(issue_rows 의 verdict_cell 게이트)는
# 이미 있었지만 핸들러 자신엔 없던 것 셋(완료 행 거절·proposed 재검증·
# 결정 폐기), 그리고 거짓 초록이던 기존 테스트 둘의 강화다.

def test_verdict_rejects_missing_issue(conn):
    """없는 이슈 id 는 404 다 — `state` 게이트를 달려고 `tracker.get` 을
    새로 불러 얻은 부산물이다(`handle_pin` 과 같은 관용). 원래는 없는
    id 도 `tracker.update` 가 조용히 rowcount=0 으로 끝나 200 을 냈다 —
    행동이 바뀐 자리라 따로 고정한다."""
    code, *_ = issues.handle_row_verdict(999999, {"verdict": ["claude"]})
    assert code == 404


def test_verdict_claude_rejected_on_done_row(conn):
    """완료 행은 세 갈래 다 거절한다 — 렌더는 판정 칸을 안 그리지만
    핸들러 자신은 그때까지 state 를 전혀 안 봤다(1라운드 리뷰 Critical).
    낡은 탭·재생 요청으로도 도달할 수 있어 렌더 쪽 방어만으론 안 막힌다."""
    iid = _mk(conn, title="이미 완료")
    tracker.update(conn, iid, state="done", end_kind="완료")
    code, *_ = issues.handle_row_verdict(iid, {"verdict": ["claude"]})
    assert code == 400
    assert tracker.get(conn, iid)["owner"] == ""


def test_verdict_me_rejected_on_done_row(conn):
    iid = _mk(conn, title="이미 완료")
    tracker.update(conn, iid, state="done", end_kind="완료")
    code, *_ = issues.handle_row_verdict(iid, {"verdict": ["me"]})
    assert code == 400
    assert tracker.get(conn, iid)["owner"] == ""


def test_verdict_drop_rejected_on_done_row(conn):
    """세 갈래 중 이게 핵심이다 — 막지 않으면 「안 함」이 이미 정해진
    end_kind(완료·인계)를 '절단'으로 덮어쓴다. 라이브 사본 실측: owner=''
    인 이슈 637건 중 581건이 이미 완료라 표적이 작지 않다."""
    iid = _mk(conn, title="이미 완료")
    tracker.update(conn, iid, state="done", end_kind="완료")
    code, *_ = issues.handle_row_verdict(iid, {"verdict": ["drop"]})
    assert code == 400
    row = tracker.get(conn, iid)
    assert row["state"] == "done"
    assert row["end_kind"] == "완료"   # '절단'으로 덮이지 않았다


def test_verdict_does_not_drop_confirmed_dep(conn):
    """`drop_dep` 에 실린 id 라도 실제로 proposed=1 이 아니면 안 지워진다
    — 사람이 `--dep` 로 직접 건 확정 선행(proposed=0)까지 지워지면
    폼이 원래 제안하지 않은 권한을 행사하게 된다(1라운드 리뷰
    Important). `_proposed_dep_chips` 는 proposed=1 인 dep 만 × 칩으로
    내므로, 정상 폼이라면 애초에 proposed=0 dep 의 id 를 안 싣는다 —
    이 테스트는 조작되거나 낡은 폼이 그 id 를 실어 보내는 경우다."""
    dep = _mk(conn, title="선행")
    iid = _mk(conn, title="후행")
    tracker.add_dep(conn, iid, dep)   # 기본값 proposed=0(확정 선행)
    tracker.set_src("web", "판정 칸")
    try:
        issues.handle_row_verdict(
            iid, {"verdict": ["claude"], "drop_dep": [str(dep)]})
    finally:
        tracker.clear_src()
    assert conn.execute(
        "SELECT COUNT(*) c FROM issue_dep WHERE issue_id=? AND dep_id=?",
        (iid, dep)).fetchone()["c"] == 1


def test_verdict_drop_dismisses_pending_decisions(conn):
    """「안 함」은 미응답 결정도 함께 치운다 — 안 그러면 이미 「안 함」한
    이슈를 `/decisions` 대기함·홈 배지가 계속 쫓는다(controller 측정,
    `handle_close_api` 의 `drop_decisions` 갈래가 막는 것과 같은 구멍,
    이슈 #404 "최종 리뷰 finding 1" 과 동일 유형)."""
    iid = _mk(conn, title="결정 있는 이슈")
    tracker.add_decision(conn, iid, title="이거 어떻게 할까", body="b")
    tracker.set_src("web", "판정 칸")
    try:
        issues.handle_row_verdict(iid, {"verdict": ["drop"]})
    finally:
        tracker.clear_src()
    assert tracker.unanswered_decisions(conn, iid) == []


def test_verdict_claude_leaves_decisions_alone(conn):
    """클로드·내가 판정은 결정을 안 건드린다 — 그 이슈는 여전히 사람
    몫으로 남으므로 결정도 열린 채로 있어야 한다. 폐기는 「안 함」에서만
    일어난다."""
    iid = _mk(conn, title="결정 있는 이슈")
    tracker.add_decision(conn, iid, title="이거 어떻게 할까", body="b")
    tracker.set_src("web", "판정 칸")
    try:
        issues.handle_row_verdict(iid, {"verdict": ["claude"]})
    finally:
        tracker.clear_src()
    assert len(tracker.unanswered_decisions(conn, iid)) == 1


def test_chip_badge_blank_on_done_rows(conn):
    """완료 행은 칩 배지 자체를 안 낸다(컨트롤러 판정) — 칩은 "다음에 뭘
    하나" 인데 끝난 일엔 다음이 없다. "완료" 옆에 "미판정" 칩이 나란히
    서면 같은 이슈에 모순된 두 말을 하는 꼴이다. `triage_chip` 자신은
    이 테스트가 안 건드린다 — 그 계약은 Task 1 것이고 Task 9 자동
    발사가 그대로 소비한다."""
    iid = _mk(conn, title="완료된 것")
    tracker.update(conn, iid, state="done", end_kind="완료")
    rows = [dict(tracker.get(conn, iid))]
    html = issues.issue_rows(rows, "tok", "/issues")
    assert tracker.CHIP_LABEL["untriaged"] not in html
    assert tracker.CHIP_ICON["untriaged"] not in html


# ─────────────────────────────────────────────────────────────────────────
# 이슈 #759 항목 1 — 진행(doing) 행의 판정 칸. 발사(`_mark_doing`)는 상태만
# doing 으로 옮기고 owner 는 안 채운다 — 미판정 이슈를 띄우면 doing +
# owner='' 가 되고(라이브 #720·#749 가 그 모양이었다, 2026-09-24),
# `triage_chip` 은 owner 빈 값만 보고 "untriaged" 를 낸다. 그 행에 「안 함」이
# 살아 있으면 세션이 일하는 도중 이슈가 '절단'으로 닫힌다. 판정은 착수
# **전** 절단이다(handle_row_verdict 독스트링) — 착수한 행은 대상이 아니다.

def _doing(conn, **kw):
    """owner='' 인 채로 발사돼 진행 중인 이슈 — 라이브에 실제로 있는 모양."""
    iid = _mk(conn, **kw)
    tracker.update(conn, iid, state="doing")
    assert tracker.get(conn, iid)["owner"] == ""
    return iid


def test_verdict_cell_never_shows_on_doing_rows(conn):
    """목록(`/issues`) — 한 번의 렌더에 세 상태를 나란히 그려 판정 칸이
    열림 행에만 서는지 잰다. 열림 행을 같이 넣는 이유: 조건을 통째로 끄는
    회귀(판정 칸이 어디에도 안 선다)도 초록으로 통과하면 안 된다."""
    un = _mk(conn, title="미판정 열림")
    doing = _doing(conn, title="발사돼 진행 중")
    closed = _mk(conn, title="닫힘")
    tracker.update(conn, closed, state="done", end_kind="완료")
    rows = [dict(tracker.get(conn, i)) for i in (un, doing, closed)]
    html = issues.issue_rows(rows, "tok", "/issues")
    assert f'href="/issues/{doing}"' in html, "진행 행 자체는 그려진다"
    assert f'action="/issues/{un}/verdict">' in html
    assert f'action="/issues/{doing}/verdict">' not in html
    assert f'action="/issues/{closed}/verdict">' not in html


def test_today_triage_hides_verdict_on_doing_rows(conn):
    """홈(`/` — `today._triage_cards`)도 같은 `issue_rows` 로 행을 그린다.
    진행 행은 「오늘 다룰 이슈」 절에 서므로(tracker.triage) 홈에서 판정 칸이
    가장 잘 보이는 자리다 — 목록만 재면 이 호출부가 빠진다."""
    import today
    un = _mk(conn, title="긴급 미판정", kind="urgent")
    doing = _doing(conn, title="진행 중 미판정")
    html = today._triage_cards("tok")
    assert f'href="/issues/{doing}"' in html, "진행 행이 홈에 안 그려지면 이 그물은 헛돈다"
    assert f'action="/issues/{un}/verdict">' in html
    assert f'action="/issues/{doing}/verdict">' not in html


@pytest.mark.parametrize("state,verdict,accepted", [
    ("open", "claude", True), ("open", "me", True), ("open", "drop", True),
    ("doing", "claude", False), ("doing", "me", False), ("doing", "drop", False),
    ("done", "claude", False), ("done", "me", False), ("done", "drop", False),
])
def test_verdict_handler_state_matrix(conn, state, verdict, accepted):
    """핸들러는 렌더와 **따로** 막는다 — 판정 칸을 연 탭을 켜 둔 사이 세션이
    발사되면 낡은 폼의 「확정」이 그대로 여기 닿는다(완료 행 거절과 같은
    논거). 세 상태 × 세 갈래를 한 표로 잰다: 진행 행을 막는 수정이 열림
    행까지 막거나(반대 방향 회귀) 완료 행 거절을 풀면 같은 표에서 걸린다.

    거절이면 **아무것도 안 바뀐다** — 상태·담당·태그·종료 유형, 그리고
    「안 함」이 치우는 미응답 결정까지."""
    iid = _mk(conn, title="판정 대상", tags="keep-me")
    tracker.add_decision(conn, iid, title="열린 결정", body="b")
    if state == "doing":
        tracker.update(conn, iid, state="doing")
    elif state == "done":
        tracker.update(conn, iid, state="done", end_kind="완료")
    before = dict(tracker.get(conn, iid))
    tracker.set_src("web", "판정 칸")
    try:
        code, *_ = issues.handle_row_verdict(iid, {"verdict": [verdict]})
    finally:
        tracker.clear_src()
    after = dict(tracker.get(conn, iid))
    if not accepted:
        assert code == 400
        for k in ("state", "owner", "tags", "end_kind"):
            assert after[k] == before[k], k
        assert len(tracker.unanswered_decisions(conn, iid)) == 1
        return
    assert code == 200
    if verdict == "drop":
        assert (after["state"], after["end_kind"]) == ("done", "절단")
    else:
        assert (after["state"], after["owner"]) == ("open", verdict)
