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
        ([_place(i) for i in range(1, 8)], "자리는 6곳까지다"),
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
    assert inbox.handle_mark(_mark(places=[_place(i) for i in range(1, 8)])) == (400, {"error": "자리는 6곳까지다"})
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
    assert f'/issues/{a["id"]}/file/{files[f"mark-{a["id"]}-1.jpg"]}/img"' in html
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
    assert 'html[style*="--secw"] .markpill{right:calc(var(--secw) + 16px)}' in css
    assert "body.secsheet .markpill{visibility:hidden}" in css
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
