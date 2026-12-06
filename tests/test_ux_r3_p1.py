"""관제소 UI/UX 감사 3회차(이슈 #760) — 구현자 p1 몫의 그물.

항목마다 테스트가 하나 이상이고, 테스트 이름이 감사 결과의 번호(G1-N·G6-N)를
든다 — 되돌림이 빨갛게 설 때 어느 결함이 되살아났는지 이름만으로 읽힌다.

옛 http 관제소 주소는 글자로 적지 않는다 — `config.LEGACY_OPS_BASES` 에서 짓는다
(옛 주소 그물 `test_https_addresses.py` 가 저장소 전체에서 그 글자를 막는다 — claude-home 게이트의 시험이다).
"""
import re

import batch
import config
import issue_report
import notifications
import notify
import search
import searchq
import symbols
import tracker
from helpers import sync_index


# ── G1-2·G1-3 비서 화면 — google 플러그인 `tests/test_ux_r3_p1_google.py` 로 옮겼다(판 G)


# ── G1-4 검색 경로 상세줄은 「/」 뒤에서 꺾인다 ──────────────────────────

def test_g1_4_path_detail_gets_a_break_chance_after_each_slash():
    h = search._hit("파일", "C.java", "/x", detail="webapp-manager/src/C.java",
                    wbr=("detail",))
    html = search._hit_rows([h])
    assert "webapp-manager/<wbr>src/<wbr>C.java" in html


def test_g1_4_prose_detail_is_left_alone():
    """경로가 아닌 상세(이슈 스니펫 등)에는 <wbr> 을 뿌리지 않는다."""
    h = search._hit("이슈", "#1 a/b 정리", "/issues/1", detail="열림 · a/b 이야기")
    assert "<wbr>" not in search._hit_rows([h])


def test_g1_4_every_path_branch_marks_its_path(monkeypatch):
    spec = {"base": "develop"}
    q = searchq.parse("C")
    monkeypatch.setattr(search.codecache, "path_hits",
                        lambda snap, text, limit: ["a/b/C.java"])
    assert "a/<wbr>b/<wbr>C.java" in search._hit_rows(
        search._file_hits(q, 5, None, spec))

    class _Ix:
        def find(self, text, kinds=None, limit=20):
            return [symbols.Hit("C", "t", "a/b/C.java", 3, 0)]
    assert "a/<wbr>b/<wbr>C.java" in search._hit_rows(
        search._name_hits(q, "t", 5, _Ix(), spec))

    search.touch_recent("edge", "d/e/F.java")
    assert "d/<wbr>e/<wbr>F.java" in search._hit_rows(search._recent_opened(10))

    monkeypatch.setattr(search.gitlog, "_git", lambda *a, **kw: "g/h/I.java\n")
    assert "g/<wbr>h/<wbr>I.java" in search._hit_rows(search._recent_committed(10))


# ── G1-5 관제소 갈래 스니펫은 평문 ───────────────────────────────────────

def test_g1_5_console_snippets_drop_markdown_marks():
    c = tracker.connect()
    iid = tracker.create(c, "후속 인계 축", size="M",
                         body="## 할 일\n1. `wait:merge` 태그 + **머지 워커** 발사\n"
                              "- [링크](http://x) 끝")
    pid = tracker.project_create(c, "hub", "허브")
    tracker.brief_set(c, pid, "## 최근 결정\n- **배치 출처** — `merge-worker` 에 둔다",
                      "", "web")
    tracker.add_log(c, iid, "## 실측\n**payload** 칸이 `merge` 뒤 낡았다")
    c.close()
    sync_index(["tracker"])
    found = search.search_all("merge")
    for kind in ("이슈", "프로젝트", "결정 로그"):
        assert found[kind], kind
        d = found[kind][0]["detail"]
        assert "##" not in d and "`" not in d and "**" not in d, (kind, d)
        assert "](" not in d, (kind, d)
    assert "wait:merge 태그 + 머지 워커" in found["이슈"][0]["detail"]


def test_g1_5_markdown_only_body_leaves_no_dangling_separator():
    """본문이 머리글 기호뿐이면 평문화 뒤 스니펫이 비고, 상세가 「열림 · 」 로
    끝나면 안 된다 — 상태 말만 선다."""
    c = tracker.connect()
    iid = tracker.create(c, "시그마낱말 제목", size="M", body="## \n###")
    state = tracker.get(c, iid)["state"]
    c.close()
    sync_index(["tracker"])
    d = search.search_all("시그마낱말")["이슈"][0]["detail"]
    assert d == tracker.STATE_LABEL.get(state, ""), d


# ── G1-6 관제소 갈래의 종류 배지·로그 행·리포트 번호 ─────────────────────

def _fake_found(**kinds):
    def fake(q, tab, opts=None):
        out = {s: [] for s, _l in search.TABS}
        out["notice"] = {}
        out.update(kinds)
        return out
    return fake


def test_g1_6_console_rows_carry_a_kind_badge_and_other_cards_do_not(monkeypatch):
    monkeypatch.setattr(search, "find_all", _fake_found(
        console=[search._hit("이슈", "#1 제목", "/issues/1", detail="열림"),
                 search._hit("회의록", "주간회의", "/meetings/x", detail="요약")],
        file=[search._hit("파일", "C.java", "/x", detail="a/C.java")]))
    frag = search.render_hits("Foo", "all")
    assert frag.count('<span class="badge">') == 2
    assert '<div class="row-name"><span class="badge">이슈</span> #1 제목</div>' in frag
    assert '<span class="badge">회의록</span>' in frag
    file_card = frag[frag.index("파일"):frag.index("관제소")]
    assert "badge" not in file_card


def test_g1_6_log_row_titles_its_issue_and_details_the_log():
    c = tracker.connect()
    iid = tracker.create(c, "흐름 즉시 처리", size="M")
    tracker.add_log(c, iid, "쓰기 직전 상태를 다시 읽어 확인했다 오메가낱말")
    c.close()
    sync_index(["tracker"])
    hit = search.search_all("오메가낱말")["결정 로그"][0]
    assert hit["title"] == f"#{iid} 흐름 즉시 처리"
    assert "오메가낱말" in hit["detail"] and f"#{iid}" not in hit["detail"]


def test_g1_6_report_detail_drops_the_prefix_the_snippet_already_says():
    c = tracker.connect()
    iid = tracker.create(c, "후속 축", size="M")
    issue_report.save(c, iid, "wait:merge 축",
                      f"<h1>이슈 #{iid} — 후속 인계에 축 추가 감마낱말</h1>".encode())
    c.close()
    sync_index(["tracker", "reports"])
    d = search.search_all("감마낱말")["리포트"][0]["detail"]
    assert d.count(f"이슈 #{iid}") == 1, d


def test_g1_6_report_detail_prefix_rule_respects_number_boundary():
    assert search._report_detail(5, "이슈 #5 — 후속") == "이슈 #5 — 후속"
    assert search._report_detail(5, "이슈 #51 — 딴 이슈") == "이슈 #5 · 이슈 #51 — 딴 이슈"
    assert search._report_detail(5, "압착 비율") == "이슈 #5 · 압착 비율"
    assert search._report_detail(5, "") == "이슈 #5"


# ── G1-7 전체 탭 알약의 상한 표시·더 보기 ────────────────────────────────

def _files(n):
    return [search._hit("파일", f"F{i}.java", f"/x{i}", detail=f"a/F{i}.java")
            for i in range(n)]


def test_g1_7_capped_card_says_plus_and_links_to_its_tab(monkeypatch):
    monkeypatch.setattr(search, "find_all", _fake_found(file=_files(5)))
    frag = search.render_hits("Foo", "all")
    assert '<span class="pill idle">5+</span>' in frag
    assert '<a href="/search?q=Foo&amp;tab=file">더 보기 →</a>' in frag


def test_g1_7_under_cap_or_single_tab_count_stays_exact(monkeypatch):
    monkeypatch.setattr(search, "find_all", _fake_found(file=_files(4)))
    frag = search.render_hits("Foo", "all")
    assert '<span class="pill idle">4</span>' in frag and "더 보기" not in frag
    monkeypatch.setattr(search, "find_all", _fake_found(file=_files(5)))
    frag = search.render_hits("Foo", "file")
    assert '<span class="pill idle">5</span>' in frag and "더 보기" not in frag


def test_g1_7_console_cap_is_per_kind(monkeypatch):
    """관제소 카드는 갈래마다 상한(3)이라 합계가 상한을 넘어도 잘린 게 아닐 수 있다."""
    def hits(kinds):
        return [search._hit(k, f"{k}{i}", f"/{i}", detail="d")
                for i, k in enumerate(kinds)]
    monkeypatch.setattr(search, "find_all", _fake_found(
        console=hits(["이슈", "이슈", "프로젝트", "리포트"])))
    frag = search.render_hits("Foo", "all")
    assert '<span class="pill idle">4</span>' in frag and "더 보기" not in frag
    monkeypatch.setattr(search, "find_all", _fake_found(
        console=hits(["이슈", "이슈", "이슈", "프로젝트"])))
    frag = search.render_hits("Foo", "all")
    assert '<span class="pill idle">4+</span>' in frag
    assert 'href="/search?q=Foo&amp;tab=console"' in frag


# ── G1-8 본문 결과는 경로(짧게)를 댄다 ────────────────────────────────────

def test_g1_8_text_hit_title_is_a_short_path_with_line(monkeypatch):
    class _Res:
        hits = [(".claude-shared/skills/archify/assets/template.html", 97,
                 "  copy, merge, embed", []),
                ("a/B.md", 3, "merge", [])]
    _Res.cancelled = False
    _Res.truncated = False                 # `codecache.GrepResult` 계약
    _Res.error = None
    # 이슈 #1435 D1: 본문 갈래의 rg 입구는 `grep_ranked` 다(`grep_dir` 은 그 단계 2) — 대역도 그 자리에 둔다
    monkeypatch.setattr(search.codecache, "grep_ranked", lambda *a, **kw: _Res())
    hits = search._text_hits(searchq.parse("merge"), 8, "/latest", {"base": "develop"})
    assert hits[0]["title"] == "…/archify/assets/template.html:97"
    assert hits[1]["title"] == "a/B.md:3"          # 짧으면 통째로
    html = search._hit_rows(hits)
    assert "…/<wbr>archify/<wbr>assets/<wbr>template.html:97" in html
    assert hits[0]["detail"] == "copy, merge, embed"   # 맞은 줄은 그대로


# ── G1-9·G1-12 알림 필터 표시 ───────────────────────────────────────────

def _emit(kind, title, n=1, body=""):
    conn = tracker.connect()
    try:
        for i in range(n):
            notify.emit(kind, f"{title} {i}", body=body,
                        now=f"2026-09-20T12:{i:02d}:00", conn=conn)
    finally:
        conn.close()


def test_g1_9_active_chip_is_always_visible_without_scrolling():
    """G1-9 는 켜진 칩이 가로 스크롤 칩 줄 밖이라 필터를 못 읽던 결함이었다. 이슈 #2308 판 3 은 칩을 여섯으로 줄이고
    줄을 감싸므로(판단 17) 켜진 칩은 늘 보인다 — 칩 줄을 옮기던 스크립트는 걷었다."""
    _emit("decision", "결정 필요")
    html = notifications.render_page("tok", kind=("decision", "decision_resume"))
    tail = html[html.index('class="chips nchips"'):]
    assert "scrollLeft" not in tail[:tail.index("</form>")]
    assert '<a class="chip on" aria-current="true"' in tail


def test_g1_12_unread_count_is_said_once_on_the_default_page():
    _emit("decision", "결정 필요", n=2)
    html = notifications.render_page("tok")
    assert html.count("미확인 요구 2건") == 1
    assert '<span class="pill warn">2</span>' not in html
    assert '<p class="sub">' not in html


def test_g1_12_kind_page_subtitle_names_the_filter_and_offers_a_clear():
    _emit("decision", "결정 필요")
    html = notifications.render_page("tok", kind="decision")
    # 머리 부제 「결정만」은 걷었다(이슈 #2308) — 필터를 말하는 자리는 칩 줄 앞 한 줄 하나다
    assert '<p class="sub">' not in html
    assert re.search(r'<p class="meta">결정 알림만 보는 중 · '
                     r'<a href="/notifications" data-keepq>해제</a></p>', html)
    # 해제 줄은 칩 줄 바로 앞 — 필터를 말하는 자리와 바꾸는 자리가 붙는다
    assert html.index(">해제</a>") < html.index('class="chips nchips"')


# ── G1-10 가로 폰의 칩 줄 ───────────────────────────────────────────────

def test_g1_10_chip_strip_wraps_on_every_width():
    """옛 G1-10(터치 가로에서도 한 줄 가로 스크롤)은 칩 여섯을 감싸는 판 3(판단 17)으로 바뀌었다 — 폭과 무관하게 감싼다."""
    css = notifications._CSS
    q = "@media (max-width:700px),(max-width:1023px) and (pointer:coarse){"
    assert q in css
    assert "overflow-x:auto" not in css
    assert ".nchips{position:relative;flex-wrap:wrap}" in css[:css.index(q)]
    # 계약(전역 규칙 먼저, @media 한 블록이 맨 뒤) 그대로
    assert css.endswith("}}</style>") and css.count("@media") == 1


# ── G1-11 본문 미리보기 말줄임 ──────────────────────────────────────────

def test_g1_11_cut_preview_ends_with_an_ellipsis():
    n = notifications.BODY_CHARS
    cut = notifications._body_text({"body": "가" * (n + 30)})
    assert cut == "가" * n + "…"
    assert notifications._body_text({"body": "짧은 본문"}) == "짧은 본문"
    assert notifications._body_text({"body": "가" * n}) == "가" * n


def test_g1_11_ellipsis_comes_after_the_cut_reference_is_dropped():
    n = notifications.BODY_CHARS
    body = "가" * (n - 3) + "#12" + "34 뒤"
    out = notifications._body_text({"body": body})
    assert out.endswith("…") and "#12" not in out


# ── G1-19 메모 상세의 그룹·되돌아가기 — meetings 플러그인 `tests/test_meetings_ux.py` 로 옮겼다(판 E)


# ── G1-24·25·26 채팅 — google 플러그인 `tests/test_chat_screens.py` 로 옮겼다(판 G)


# ── G1-27 홈 일별 처리 — google 플러그인 `tests/test_ux_r3_p1_google.py` 로 옮겼다(판 G)


# ── G6-15 배치 상세의 리포트 주소 ──────────────────────────────────────

def test_g6_15_report_url_becomes_a_relative_open_link(legacy_console_base):
    old = legacy_console_base
    base = config.OPS_SVC_BASE.rstrip("/")
    out = batch._detail_html(f"초록 · flaky 1 · 리포트 {old}/nightly/2026-09-23")
    assert out.endswith('<a href="/nightly/2026-09-23">리포트 열기</a>'), out
    assert "http" not in out and "리포트 리포트" not in out
    out = batch._detail_html(f"스캔 부재 — 알림 발송 · {base}/docs-stale/2026-09-20")
    assert out.endswith('· <a href="/docs-stale/2026-09-20">리포트 열기</a>'), out


def test_g6_15_other_urls_stay_text():
    base = config.OPS_SVC_BASE.rstrip("/")
    ext = batch._detail_html("참고 https://example.com/x")
    assert "https://example.com/x" in ext and "<a " not in ext
    # 포트 경계 — `:8097` 이 `:80971` 을 삼키면 남의 주소가 관제소 링크로 둔갑한다
    other = batch._detail_html(f"리포트 {base}1/x")
    assert "<a " not in other
