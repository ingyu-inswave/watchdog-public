"""화면 마킹 한 마크에 자리 여럿(이슈 #20485 판 2, 설계 specs/2026-12-18-multishot-design.md) — 순수 함수와 저장."""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import inbox  # noqa: E402
import tracker  # noqa: E402

JPEG = b"\xff\xd8\xff\xe0" + b"\x00\x10JFIF\x00" + b"x" * 64
PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 64


@pytest.fixture()
def conn(tmp_path, monkeypatch):
    p = str(tmp_path / "t.db")
    monkeypatch.setattr(tracker, "DB_PATH", p)
    c = tracker.connect(p)
    yield c
    c.close()


def _mark(**kw):
    d = {"path": "/issues?state=open", "title": "이슈", "selector": "main > div.card:nth-child(2)",
         "excerpt": "열린 이슈 12건", "vw": 1280, "vh": 800,
         "rect": {"x": 10, "y": 20, "w": 300, "h": 40}, "memo": "여기 글자가 잘린다"}
    d.update(kw)
    return json.dumps(d, ensure_ascii=False)


def _place(n=1, kind="el", **kw):
    d = {"n": n, "kind": kind, "selector": "section#lines", "excerpt": "줄 · 12-17 하루 …",
         "rect": {"x": 264, "y": 72, "w": 992, "h": 208}, "note": "", "pic": "", "nopic": "", "shell": None}
    d.update(kw)
    return d


def _parsed(payload):
    m, why = inbox.parse_mark(payload)
    assert why is None
    places, why = inbox.parse_places(payload, m)
    return m, places, why


@pytest.mark.parametrize("payload", [
    _mark(),
    _mark(excerpt="", rect={}),
    _mark(selector=""),
])
def test_legacy_payload_body_is_byte_identical(payload):
    m, places, why = _parsed(payload)
    assert why is None and len(places) == 1
    assert inbox.mark_body(m) == inbox.mark_body(m, places=places)


def test_single_place_with_picture_adds_one_line():
    m, places, _ = _parsed(_mark(places=[_place()]))
    places[0]["shot"] = "mark-20498-1.jpg"
    assert inbox.mark_body(m, places=places).split("\n") == [
        "화면: /issues?state=open (이슈) · 1280×800",
        "자리: section#lines",
        "글: 「줄 · 12-17 하루 …」",
        "좌표: 264,72 · 992×208",
        "그림: mark-20498-1.jpg"]


def test_single_area_place_head():
    m, places, _ = _parsed(_mark(places=[_place(kind="area", selector="section#done > ul.rows")]))
    assert inbox.mark_body(m, places=places).split("\n")[1] == "자리: (끌어 고름) section#done > ul.rows"


def test_single_shell_place_coord_suffix():
    m, places, _ = _parsed(_mark(places=[_place(shell={"vw": 1600, "vh": 900})]))
    assert "좌표: 264,72 · 992×208 · 셸 창 1600×900" in inbox.mark_body(m, places=places).split("\n")


def test_single_place_note_is_not_written():
    m, places, _ = _parsed(_mark(places=[_place(note="이건 안 쓴다")]))
    assert "메모:" not in inbox.mark_body(m, places=places)


def test_two_places_body_matches_design():
    payload = _mark(path="/merge", title="머지 큐", places=[
        _place(1, note="각 행에서 볼게 아니라 최상단에서 보였으면 해."),
        _place(2, kind="area", selector="section#done > ul.rows:nth-child(2)", excerpt="머지 #20456 …",
               rect={"x": 305, "y": 338, "w": 790, "h": 192}, nopic="fail"),
    ])
    m, places, _ = _parsed(payload)
    places[0]["shot"] = "mark-20498-1.jpg"
    places[1]["shot"] = "fail"
    assert inbox.mark_body(m, places=places) == "\n".join([
        "화면: /merge (머지 큐) · 1280×800",
        "자리 1: section#lines",
        "  글: 「줄 · 12-17 하루 …」",
        "  좌표: 264,72 · 992×208",
        "  메모: 각 행에서 볼게 아니라 최상단에서 보였으면 해.",
        "  그림: mark-20498-1.jpg",
        "자리 2: (끌어 고름) section#done > ul.rows:nth-child(2)",
        "  글: 「머지 #20456 …」",
        "  좌표: 305,338 · 790×192",
        "  그림 없음(찍지 못했다)",
    ])


def test_whole_place_has_no_text_or_coord_lines():
    m, places, _ = _parsed(_mark(places=[_place(1), _place(2, kind="whole")]))
    body = inbox.mark_body(m, places=places).split("\n")
    i = body.index("자리 2: (화면 전체)")
    assert body[i + 1:] == []


def test_places_refusals():
    m, _ = inbox.parse_mark(_mark())
    cases = [
        ([_place(i) for i in range(1, 14)], "자리는 12곳까지다"),
        ([_place(1), _place(1)], "자리 형식이 아니다"),
        ([_place(1, kind="box")], "자리 형식이 아니다"),
        ({"n": 1}, "자리 형식이 아니다"),
        ([], "자리 형식이 아니다"),
        (["x"], "자리 형식이 아니다"),
    ]
    for places, why in cases:
        assert inbox.parse_places(_mark(places=places), m) == (None, why)
    got, why = inbox.parse_places(_mark(places=[_place(3), _place(1)]), m)
    assert why is None and [p["n"] for p in got] == [1, 3]


def test_place_fields_are_clipped():
    m, _ = inbox.parse_mark(_mark())
    got, _ = inbox.parse_places(_mark(places=[_place(
        selector="a" * 500, excerpt="b" * 200, note="줄\n바꿈 " + "c" * 300, pic="photo")]), m)
    p = got[0]
    assert len(p["selector"]) == 400 and len(p["excerpt"]) == 80
    assert len(p["note"]) == 200 and p["note"].startswith("줄 바꿈 ")
    assert p["pic"] == ""
    got, _ = inbox.parse_places(_mark(places=[_place(pic="pic2")]), m)
    assert got[0]["pic"] == "pic2"
    got, _ = inbox.parse_places(_mark(places=[_place(kind="el", selector="")]), m)
    assert got[0]["kind"] == "whole" and got[0]["rect"] is None


def test_take_pics_marks_bad_pictures_fail():
    m, _ = inbox.parse_mark(_mark())
    places, _ = inbox.parse_places(_mark(places=[
        _place(1, pic="pic1"), _place(2, pic="pic2"), _place(3, pic="pic3"), _place(4, pic="pic4"),
        _place(5, pic="pic5"), _place(6, nopic="fail")]), m)
    big = JPEG + b"x" * inbox.MARK_MAX_PIC
    got = inbox.take_pics(places, {"pic1": JPEG, "pic2": PNG, "pic3": b"", "pic4": big})
    assert list(got) == [1] and got[1] == JPEG
    assert [p["shot"] for p in places] == ["", "fail", "fail", "fail", "fail", "fail"]


def test_constants_agree_with_team_branch():
    import markbatch
    import markreq
    assert inbox.MARK_MAX_PIC == markbatch.MAX_PIC
    assert inbox.MARK_PIC_FAIL == markreq.PIC_FAIL
    assert inbox.MARK_MAX_POST == 50_593_792


def test_mark_pics_reads_single_and_multi():
    single = "\n".join(["화면: /merge (머지 큐) · 1280×800", "자리: section#lines", "글: 「줄」",
                        "좌표: 264,72 · 992×208", "그림: mark-20498-1.jpg", "", "그림: mark-1-2.jpg"])
    assert inbox.mark_pics(single) == [(1, "", "mark-20498-1.jpg")]
    multi = "\n".join([
        "화면: /merge (머지 큐) · 1280×800",
        "자리 1: section#lines", "  글: 「줄」", "  메모: 맨 위로", "  그림: mark-20498-1.jpg",
        "자리 2: (끌어 고름) section#done", "  그림 없음(찍지 못했다)",
        "자리 3: (화면 전체)", "  그림: mark-20498-3.jpg"])
    assert inbox.mark_pics(multi) == [(1, "맨 위로", "mark-20498-1.jpg"), (3, "", "mark-20498-3.jpg")]
    old = "\n".join(["화면: /issues · 1280×800", "자리: main", "좌표: 1,2 · 3×4"])
    assert inbox.mark_pics(old) == []


def test_handle_mark_without_pics_is_unchanged(conn):
    for payload in (_mark(), _mark(selector=""), _mark(excerpt="", rect={})):
        code, obj = inbox.handle_mark(payload)
        assert code == 200
        m, _ = inbox.parse_mark(payload)
        assert tracker.get(conn, obj["id"])["body"] == inbox.mark_body(m)
        assert tracker.files_for(conn, obj["id"]) == []


def test_handle_mark_saves_pictures_named_by_mark_id(conn):
    payload = _mark(memo="제목\n둘째 줄", places=[_place(1, pic="pic1"), _place(2, kind="whole", pic="pic2"),
                                                 _place(4, kind="area", nopic="fail")])
    code, obj = inbox.handle_mark(payload, pics={"pic1": JPEG, "pic2": JPEG, "pic9": JPEG})
    assert code == 200
    iid = obj["id"]
    body = tracker.get(conn, iid)["body"]
    assert body.split("\n") == [
        "화면: /issues?state=open (이슈) · 1280×800",
        "자리 1: section#lines", "  글: 「줄 · 12-17 하루 …」", "  좌표: 264,72 · 992×208", f"  그림: mark-{iid}-1.jpg",
        "자리 2: (화면 전체)", f"  그림: mark-{iid}-2.jpg",
        "자리 4: (끌어 고름) section#lines", "  글: 「줄 · 12-17 하루 …」", "  좌표: 264,72 · 992×208",
        "  그림 없음(찍지 못했다)",
        "", "둘째 줄"]
    assert sorted(f["name"] for f in tracker.files_for(conn, iid)) == [f"mark-{iid}-1.jpg", f"mark-{iid}-2.jpg"]
    assert inbox.mark_pics(body) == [(1, "", f"mark-{iid}-1.jpg"), (2, "", f"mark-{iid}-2.jpg")]


def test_handle_mark_refuses_bad_places(conn):
    assert inbox.handle_mark(_mark(places=[_place(i) for i in range(1, 14)])) == (400, {"error": "자리는 12곳까지다"})
    assert tracker.list_ideas(conn) == []


def _pic_mark(memo="그림 마크"):
    return inbox.handle_mark(_mark(memo=memo, places=[_place(1, pic="pic1"), _place(2, pic="pic2")]),
                             pics={"pic1": JPEG, "pic2": JPEG})[1]


def test_carry_copies_child_pictures_once(conn):
    a, b = _pic_mark(), _pic_mark("둘째")
    gid = a["group"]
    assert inbox.carry_mark_files(conn, gid) == (4, 0)
    assert inbox.carry_mark_files(conn, gid) == (0, 0)
    names = sorted(f["name"] for f in tracker.files_for(conn, gid))
    assert names == sorted(f"mark-{m['id']}-{n}.jpg" for m in (a, b) for n in (1, 2))


def test_carry_skips_team_portal_group(conn):
    gid = tracker.create(conn, "팀 묶음", kind="idea", tags=inbox.TEAM_MARK_TAG)
    a = _pic_mark()
    tracker.set_parent(conn, a["id"], gid)
    conn.commit()
    assert inbox.carry_mark_files(conn, gid) == (0, 0)
    assert tracker.files_for(conn, gid) == []


def test_carry_keeps_child_files(conn):
    a = _pic_mark()
    inbox.carry_mark_files(conn, a["group"])
    assert len(tracker.files_for(conn, a["id"])) == 2


def test_carry_counts_unreadable_file_as_lost(conn):
    import issue_file
    a = _pic_mark()
    gid = a["group"]
    f = tracker.files_for(conn, a["id"])[0]
    os.remove(issue_file.path_for(a["id"], f["id"]))
    code, _, _ = inbox.handle_promote(gid, {})
    assert code == 302
    assert len(tracker.files_for(conn, gid)) == 1
    logs = [r["text"] for r in tracker.logs(conn, gid)]
    assert any("그림 1장을 옮기지 못했다" in t for t in logs), logs


def test_detail_shows_place_pictures(conn):
    a = inbox.handle_mark(_mark(memo="첫째", places=[_place(1, pic="pic1", note="<b>위로</b>"),
                                                    _place(2, pic="pic2")]),
                          pics={"pic1": JPEG, "pic2": JPEG})[1]
    inbox.handle_mark(_mark(memo="둘째"))
    html = inbox.render_detail("tok", a["group"])
    assert html.count('<figure class="markpic">') == 2
    assert "자리 1 · &lt;b&gt;위로&lt;/b&gt;" in html and "<b>위로</b>" not in html
    files = {f["name"]: f["id"] for f in tracker.files_for(conn, a["id"])}
    fid = files[f"mark-{a['id']}-1.jpg"]
    img = f'/issues/{a["id"]}/file/{fid}/img'
    # 누르면 새 탭에 그림이 뜬다 — 첨부를 내려 주는 주소로 가면 폰 셸이 안 올 화면을 기다린다(이슈 #20606)
    assert f'{img}" target="_blank" rel="noopener"><img src="' in html and f'{img}" alt="' in html
    assert f'/file/{fid}"' not in html
    one = inbox.render_detail("tok", a["id"])
    assert one.count('<figure class="markpic">') == 2


def test_detail_stacks_each_spot_with_its_own_text(conn):
    """상세 행은 제목·자리 칸·시각을 위에서 아래로 쌓고(`row markkid`), 자리마다 그림과 그 자리 글줄이 한 칸(`markspot`)에 든다 —
    한 줄 flex 에 글줄을 두면 폰에서 글줄 칸이 70px 로 눌렸다(후 상태 캡처)."""
    a = inbox.handle_mark(_mark(memo="첫째", places=[_place(1, pic="pic1", selector="div.a > span.b:nth-child(2)"),
                                                    _place(2, pic="pic2", selector="div.c")]),
                          pics={"pic1": JPEG, "pic2": JPEG})[1]
    html = inbox.render_detail("tok", a["group"])
    assert '<div class="row markkid">' in html
    assert html.count('<div class="markspot">') == 2
    cells = html.split('<div class="markspot">')[1:]
    assert cells[0].index('class="markpic"') < cells[0].index("div.a &gt; span.b")
    assert "div.c" not in cells[0] and "div.c" in cells[1]
    assert "그림: mark-" not in html          # 그림이 선 자리는 그림 줄을 또 적지 않는다
    assert "화면: /issues" in html.split('<div class="markspots">')[0]


def test_detail_spot_without_file_keeps_text_and_pic_line(conn):
    import issue_file
    a = inbox.handle_mark(_mark(places=[_place(1, pic="pic1"), _place(2, pic="pic2")]),
                          pics={"pic1": JPEG, "pic2": JPEG})[1]
    f = tracker.files_for(conn, a["id"])[0]
    issue_file.delete(conn, a["id"], f["id"])
    html = inbox.render_detail("tok", a["group"])
    assert html.count('<div class="markspot">') == 2 and html.count('<figure class="markpic">') == 1
    assert html.count("그림: mark-") == 1      # 그림이 빠진 자리는 줄이 남는다


def test_detail_css_stacks_spots_on_phone():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    css = open(os.path.join(root, "web", "shell.css"), encoding="utf-8").read()
    assert ".row.markkid{display:block}" in css
    phone = css[css.index(".markkid>.markrow"):]
    phone = phone[phone.index("@media (max-width:640px)"):]
    assert ".markspot{display:block}" in phone.split("}\n")[0] + "}"


def test_mark_pill_steps_aside_for_side_window():
    """조수 창이 열린 동안 마킹 알약은 창 왼쪽(넓은 화면)으로 서고 폰 시트 위에서는 감춘다 — 창 바닥줄 「담기만」을 덮었다."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    css = open(os.path.join(root, "web", "secwin.css"), encoding="utf-8").read()
    js = open(os.path.join(root, "web", "secwin.js"), encoding="utf-8").read()
    assert 'html[style*="--secw"] :is(.markpill,.markchip){right:calc(var(--secw) + 16px)}' in css
    assert "body.secsheet :is(.markpill,.markchip){visibility:hidden}" in css
    assert "if (shell) { if (w) rootEl().style.setProperty('--secw'" in js


def test_detail_skips_missing_files(conn):
    import issue_file
    a = inbox.handle_mark(_mark(places=[_place(1, pic="pic1"), _place(2, pic="pic2")]),
                          pics={"pic1": JPEG, "pic2": JPEG})[1]
    f = tracker.files_for(conn, a["id"])[0]
    issue_file.delete(conn, a["id"], f["id"])
    html = inbox.render_detail("tok", a["group"])
    assert html.count('<figure class="markpic">') == 1


def test_idea_attachment_img_route_serves(conn, monkeypatch):
    """`/issues/<id>/file/<fid>/img` 은 행 종류를 가리지 않는다 — 마크(조각)의 첨부도 낸다."""
    import urllib.request
    from helpers import LiveConsole
    a = inbox.handle_mark(_mark(places=[_place(1, pic="pic1")]), pics={"pic1": JPEG})[1]
    fid = tracker.files_for(conn, a["id"])[0]["id"]
    with LiveConsole() as c:
        with urllib.request.urlopen(f"{c.base}/issues/{a['id']}/file/{fid}/img") as r:
            assert r.status == 200 and r.headers["Content-Type"].startswith("image/jpeg")
            assert r.read() == JPEG


# ── 화면 여럿(이슈 #20568 판 1, 시안 9절) ────────────────────────────────

def _scr(path, title="", vw=1040, vh=760):
    return {"path": path, "title": title, "vw": vw, "vh": vh}


def _two(places, **kw):
    """/issues 와 /merge 두 화면에 자리를 건 마크 — 맨 위 칸은 첫 화면의 것이다."""
    return _mark(path="/issues", title="이슈", vw=1040, vh=760,
                 screens=[_scr("/issues", "이슈"), _scr("/merge", "머지 큐")], places=places, **kw)


def _parsed3(payload):
    m, why = inbox.parse_mark(payload)
    assert why is None
    screens, why = inbox.parse_screens(payload, m)
    assert why is None
    places, why = inbox.parse_places(payload, m, screens)
    assert why is None
    return m, screens, places


def test_parse_screens_defaults_to_the_top_four_fields():
    payload = _mark()
    m, _ = inbox.parse_mark(payload)
    assert inbox.parse_screens(payload, m) == ([{"path": "/issues?state=open", "title": "이슈", "vw": 1280, "vh": 800}], None)


def test_parse_screens_reads_each_screen_like_the_top_fields():
    payload = _mark(screens=[_scr("/a b$x", "t" * 200, 100, 200), _scr("/merge", "머지")])
    m, _ = inbox.parse_mark(payload)
    got, why = inbox.parse_screens(payload, m)
    assert why is None and len(got) == 2
    assert got[0]["path"] == "/a%20b%24x" and (got[0]["vw"], got[0]["vh"]) == (100, 200)
    assert got[0]["title"] == inbox.parse_mark(_mark(title="t" * 200))[0]["title"]      # 맨 위 칸과 같은 거르개
    assert got[1]["path"] == "/merge"


@pytest.mark.parametrize("screens, why", [
    ([_scr("//evil.test/x")], "화면 주소가 관제소 경로가 아니다"),
    ([_scr("/ok"), _scr("https://x.test/")], "화면 주소가 관제소 경로가 아니다"),
    ([], "화면 형식이 아니다"),
    ({"path": "/a"}, "화면 형식이 아니다"),
    (["/a"], "화면 형식이 아니다"),
    ([_scr(f"/p{i}") for i in range(13)], "화면은 12곳까지다"),
])
def test_parse_screens_refusals(screens, why):
    payload = _mark(screens=screens)
    m, _ = inbox.parse_mark(payload)
    assert inbox.parse_screens(payload, m) == (None, why)


def test_parse_screens_twelve_pass():
    payload = _mark(screens=[_scr(f"/p{i}") for i in range(12)])
    m, _ = inbox.parse_mark(payload)
    got, why = inbox.parse_screens(payload, m)
    assert why is None and len(got) == 12


def test_parse_places_reads_screen_index_and_window():
    m, screens, places = _parsed3(_two([_place(1), _place(2, s=1, win={"vw": 800, "vh": 600}),
                                        _place(3, s=1, shell={"vw": 1600, "vh": 900}, win={"vw": 1, "vh": 2})]))
    assert [(p["s"], p["win"], p["shell"]) for p in places] == [(0, None, None), (1, (800, 600), None), (1, None, (1600, 900))]


@pytest.mark.parametrize("s", [2, -1, "0", 1.5, True])
def test_parse_places_screen_index_out_of_range(s):
    payload = _two([_place(1, s=s)])
    m, _ = inbox.parse_mark(payload)
    screens, _ = inbox.parse_screens(payload, m)
    assert inbox.parse_places(payload, m, screens) == (None, "자리 형식이 아니다")


def test_parse_places_without_s_means_first_screen():
    m, screens, places = _parsed3(_two([_place(1)]))
    assert places[0]["s"] == 0
    m, places, _ = _parsed(_mark())
    assert places[0]["s"] == 0 and places[0]["win"] is None


def test_design_example_body_two_screens():
    """시안 9절의 본문 예시 — 화면 1 의 자리 1(글·좌표·메모·그림)과 화면 2 의 자리 2."""
    m, screens, places = _parsed3(_two([
        _place(1, selector="section#is-doing > ul.rows:nth-child(2) > li:nth-child(3) > button.r:nth-child(1)",
               excerpt="#20600 결정 답에 그림 말고 다른 파일도 붙인다 관제소 12-21 19:41",
               rect={"x": 25, "y": 217, "w": 990, "h": 48}, note="조수 텍스트 이상해."),
        _place(2, s=1, selector="section#mq-lines", excerpt="", rect={"x": 10, "y": 20, "w": 300, "h": 40}),
    ]))
    places[0]["shot"] = "mark-20603-1.jpg"
    assert inbox.mark_body(m, places=places, screens=screens) == "\n".join([
        "화면 1: /issues (이슈) · 1040×760",
        "자리 1: section#is-doing > ul.rows:nth-child(2) > li:nth-child(3) > button.r:nth-child(1)",
        "  글: 「#20600 결정 답에 그림 말고 다른 파일도 붙인다 관제소 12-21 19:41」",
        "  좌표: 25,217 · 990×48",
        "  메모: 조수 텍스트 이상해.",
        "  그림: mark-20603-1.jpg",
        "화면 2: /merge (머지 큐) · 1040×760",
        "자리 2: section#mq-lines",
        "  좌표: 10,20 · 300×40",
    ])


def test_screens_group_places_in_screen_order():
    """자리 1·2·3 이 화면 0·1·0 이면 화면 1 아래 자리 1·3, 화면 2 아래 자리 2 다."""
    m, screens, places = _parsed3(_two([_place(1, selector="a"), _place(2, s=1, selector="b"), _place(3, selector="c")]))
    head = [ln for ln in inbox.mark_body(m, places=places, screens=screens).split("\n") if not ln.startswith("  ")]
    assert head == ["화면 1: /issues (이슈) · 1040×760", "자리 1: a", "자리 3: c",
                    "화면 2: /merge (머지 큐) · 1040×760", "자리 2: b"]


def test_screens_skip_screens_without_places_and_count_from_one():
    payload = _mark(path="/a", title="", screens=[_scr("/a"), _scr("/b", "비"), _scr("/c", "씨")],
                    places=[_place(1, s=1, selector="x"), _place(2, s=2, selector="y")])
    m, screens, places = _parsed3(payload)
    assert [ln for ln in inbox.mark_body(m, places=places, screens=screens).split("\n") if not ln.startswith("  ")] == [
        "화면 1: /b (비) · 1040×760", "자리 1: x", "화면 2: /c (씨) · 1040×760", "자리 2: y"]


def test_screens_one_place_per_screen_still_writes_notes():
    m, screens, places = _parsed3(_two([_place(1, note="첫째"), _place(2, s=1, note="둘째")]))
    body = inbox.mark_body(m, places=places, screens=screens).split("\n")
    assert "  메모: 첫째" in body and "  메모: 둘째" in body


def test_only_a_later_screen_used_writes_that_screens_head_in_the_single_form():
    m, screens, places = _parsed3(_two([_place(1, s=1, note="안 쓴다")]))
    assert inbox.mark_body(m, places=places, screens=screens).split("\n") == [
        "화면: /merge (머지 큐) · 1040×760", "자리: section#lines", "글: 「줄 · 12-17 하루 …」", "좌표: 264,72 · 992×208"]


@pytest.mark.parametrize("extra", [{}, {"screens": [_scr("/issues?state=open", "이슈", 1280, 800)]}])
def test_one_screen_body_is_byte_identical_with_or_without_screens(extra):
    base = _mark(places=[_place(1, note="x"), _place(2, kind="whole")])
    with_screens = _mark(places=[_place(1, note="x"), _place(2, kind="whole")], **extra)
    m, places, _ = _parsed(base)
    m2, screens, places2 = _parsed3(with_screens)
    assert inbox.mark_body(m2, places=places2, screens=screens) == inbox.mark_body(m, places=places)
    one = _mark(**extra)
    m, places, _ = _parsed(one)
    m2, screens, places2 = _parsed3(one)
    assert inbox.mark_body(m2, places=places2, screens=screens) == inbox.mark_body(m)


def test_window_suffix_after_the_coordinates():
    m, screens, places = _parsed3(_two([_place(1), _place(2, s=1, win={"vw": 800, "vh": 600}),
                                        _place(3, s=1, shell={"vw": 1600, "vh": 900})]))
    body = inbox.mark_body(m, places=places, screens=screens).split("\n")
    assert body.count("  좌표: 264,72 · 992×208") == 1
    assert "  좌표: 264,72 · 992×208 · 창 800×600" in body
    assert "  좌표: 264,72 · 992×208 · 셸 창 1600×900" in body
    m, places, _ = _parsed(_mark(places=[_place(1, win={"vw": 800, "vh": 600})]))
    assert "좌표: 264,72 · 992×208 · 창 800×600" in inbox.mark_body(m, places=places).split("\n")


def _two_screen_body():
    m, screens, places = _parsed3(_two([_place(1, note="첫"), _place(2, s=1, note="둘"), _place(3, note="셋")]))
    for p in places:
        p["shot"] = f"mark-9-{p['n']}.jpg"
    return inbox.mark_body(m, places=places, screens=screens) + "\n\n그림: mark-9-9.jpg"


def test_mark_pics_finds_pictures_across_two_screens():
    assert inbox.mark_pics(_two_screen_body()) == [(1, "첫", "mark-9-1.jpg"), (3, "셋", "mark-9-3.jpg"), (2, "둘", "mark-9-2.jpg")]


def test_mark_pics_html_one_head_per_screen():
    html = inbox._mark_pics_html(7, _two_screen_body(), {"mark-9-1.jpg": 11, "mark-9-2.jpg": 12, "mark-9-3.jpg": 13})
    assert html.count('class="markspots"') == 2 and html.count("<figure") == 3
    assert html.index("화면 1: /issues") < html.index("자리 1:") < html.index("자리 3:") < html.index("화면 2: /merge") < html.index("자리 2:")
    assert "<br>" in html and "화면 1: /issues (이슈) · 1040×760" in html


def test_mark_pics_html_single_screen_unchanged():
    body = "\n".join(["화면: /a · 1×1", "자리 1: x", "  그림: mark-1-1.jpg", "자리 2: y", "  그림: mark-1-2.jpg"])
    html = inbox._mark_pics_html(5, body, {"mark-1-1.jpg": 1, "mark-1-2.jpg": 2})
    assert html.startswith('<div class="row-detail markrow">화면: /a · 1×1</div><div class="markspots">')
    assert html.count('class="markspots"') == 1


def test_twelve_places_pass_and_thirteen_do_not():
    m, _ = inbox.parse_mark(_mark())
    assert inbox.MARK_MAX_PLACES == 12
    got, why = inbox.parse_places(_mark(places=[_place(i) for i in range(1, 13)]), m)
    assert why is None and len(got) == 12
    assert inbox.parse_places(_mark(places=[_place(i) for i in range(1, 14)]), m) == (None, "자리는 12곳까지다")
    assert inbox.MARK_MAX_POST == 6 * inbox.MARK_MAX_PIC + 256 * 1024


def test_handle_mark_two_screens_saves_body_and_pictures(conn):
    code, obj = inbox.handle_mark(_two([_place(1, pic="pic1"), _place(2, s=1, pic="pic2")], memo="두 화면\n둘째"),
                                  pics={"pic1": JPEG, "pic2": JPEG})
    assert code == 200
    iid = obj["id"]
    assert tracker.get(conn, iid)["body"].split("\n") == [
        "화면 1: /issues (이슈) · 1040×760",
        "자리 1: section#lines", "  글: 「줄 · 12-17 하루 …」", "  좌표: 264,72 · 992×208", f"  그림: mark-{iid}-1.jpg",
        "화면 2: /merge (머지 큐) · 1040×760",
        "자리 2: section#lines", "  글: 「줄 · 12-17 하루 …」", "  좌표: 264,72 · 992×208", f"  그림: mark-{iid}-2.jpg",
        "", "둘째"]
    assert sorted(f["name"] for f in tracker.files_for(conn, iid)) == [f"mark-{iid}-1.jpg", f"mark-{iid}-2.jpg"]


def test_handle_mark_refuses_bad_screens(conn):
    assert inbox.handle_mark(_mark(screens=[_scr("//x")])) == (400, {"error": "화면 주소가 관제소 경로가 아니다"})
    assert inbox.handle_mark(_mark(screens=[])) == (400, {"error": "화면 형식이 아니다"})
    assert inbox.handle_mark(_two([_place(1, s=2)])) == (400, {"error": "자리 형식이 아니다"})
    assert tracker.list_ideas(conn) == []


def test_preamble_mentions_several_screens(conn):
    gid = tracker.create(conn, "묶음", kind="idea", tags=inbox.MARK_TAG)
    text = inbox.mark_preamble(tracker.get(conn, gid))
    assert "「화면 1:」" in text and "「화면 2:」" in text
