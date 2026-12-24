"""통합검색 창의 거르기·본문 손잡이 서버 몫(이슈 #1449) — IntelliJ 처럼 고른 조건으로 다시 찾는다.

거르기 칸은 화면이 상위 50행 안에서 숨기던 것을 서버 색인 안으로 옮겼다(`x=`). 본문 탭의 대소문자·낱말·정규식·파일
마스크(`c`·`w`·`mode`·`g`)는 코드 본문 rg 가 받는다. 반대 상태(칸을 안 끄면 종전 그대로)를 함께 본다."""
import json
import urllib.parse

import pytest

import config
import nameindex
import search
import searchq
import searchstream
import textindex
from helpers import LiveConsole

_REAL = searchstream.CONTRIBUTORS


@pytest.fixture(autouse=True)
def _roomy(monkeypatch):
    monkeypatch.setattr(searchstream, "CONTRIBUTORS",
                        tuple(c._replace(soft_ms=max(c.soft_ms, 5000)) for c in _REAL))


def _only(monkeypatch, *names):
    monkeypatch.setattr(searchstream, "CONTRIBUTORS",
                        tuple(c._replace(soft_ms=5000) for c in _REAL if c.name in names))


def _chunks(q, tab="all", **kw):
    got = [json.loads(b) for b in searchstream.response(q, tab, **kw) if b.strip()]
    return [c for c in got if c["contrib"] != searchstream.END_CONTRIB]


def _methods_and_types():
    items = [nameindex.Item(key=f"s:edge:src/A{i}.java:1:fooBar{i:03d}", kind="name", sub="M", name=f"fooBar{i:03d}",
                            path=f"src/A{i}.java", href=f"/x/{i}") for i in range(80)]
    items += [nameindex.Item(key=f"s:edge:src/T{i}.java:1:FooBarType{i:02d}", kind="name", sub="T",
                             name=f"FooBarType{i:02d}", path=f"src/T{i}.java", href=f"/t/{i}") for i in range(5)]
    return items


def test_name_filter_reaches_rows_ranked_below_limit(monkeypatch):
    """코드 이름 탭에서 「메서드」 칸을 끄면 상위 50 밖에 있던 타입이 온다 — 화면 쪽 거르기면 메서드 50행만 와서 0행이었다.
    반대 상태: 칸을 안 끄면 메서드 50행이 그대로다."""
    nameindex.publish(nameindex.NameIndex(_methods_and_types(), asof="t"))
    _only(monkeypatch, "name")
    (ch,) = _chunks("fooBar", "name", drop="method")
    assert {r["kind"] for r in ch["items"]} == {"type"} and len(ch["items"]) == 5
    (ch,) = _chunks("fooBar", "name")
    assert len(ch["items"]) == searchstream.LIMIT and {r["kind"] for r in ch["items"]} == {"method"}


def test_name_filter_and_prefix_letters_intersect(monkeypatch):
    """접두 `#` 종류 글자와 거르기 칸은 둘 다 걸린다 — `#` 는 TMFD, 거르기에서 메서드를 끄면 타입만."""
    nameindex.publish(nameindex.NameIndex(_methods_and_types(), asof="t"))
    _only(monkeypatch, "name")
    (ch,) = _chunks("#fooBar", "name", drop="method,func")
    assert {r["kind"] for r in ch["items"]} == {"type"}


def test_file_filter_drops_repo_and_outside_places(monkeypatch):
    """파일 탭 — edge 를 끄면 claude-home·밖 자리만, 「저장소 밖 자리」 를 끄면 저장소 파일만."""
    items = [nameindex.Item(key="f:edge:a/zqfile.txt", kind="file", sub="edge", name="zqfile.txt", path="a/zqfile.txt",
                            href="/e"),
             nameindex.Item(key="f:claude:b/zqfile.md", kind="file", sub="claude", name="zqfile.md",
                            path="b/zqfile.md", href="/c"),
             nameindex.Item(key="x:Downloads:zqfile.pdf", kind="file", sub="Downloads", name="zqfile.pdf",
                            path="~/Downloads/zqfile.pdf", href="/d", place="Downloads")]
    nameindex.publish(nameindex.NameIndex(items, asof="t"))
    _only(monkeypatch, "name")

    def keys(drop):
        (ch,) = _chunks("zqfile", "file", drop=drop)
        return sorted(r["key"].split(":")[0] + ":" + r["key"].split(":")[1] for r in ch["items"])

    assert keys("") == ["f:claude", "f:edge", "x:Downloads"]
    assert keys("edge") == ["f:claude", "x:Downloads"]
    assert keys("place") == ["f:claude", "f:edge"]
    assert keys("edge,claude-home,place") == []


def test_file_filter_has_a_watchdog_branch(monkeypatch):
    """등록 저장소가 늘어도(전환 뒤 `watchdog`) 그 파일은 「저장소 밖 자리」가 아니라 자기 칸으로 거른다 — 칸을 끄면
    그 저장소만 빠지고, 「저장소 밖 자리」를 꺼도 남는다(이슈 #2294 판 A 작업 3)."""
    items = [nameindex.Item(key="f:claude:b/zqfile.md", kind="file", sub="claude", name="zqfile.md",
                            path="b/zqfile.md", href="/c"),
             nameindex.Item(key="f:watchdog:w/zqfile.py", kind="file", sub="watchdog", name="zqfile.py",
                            path="w/zqfile.py", href="/w"),
             nameindex.Item(key="x:Downloads:zqfile.pdf", kind="file", sub="Downloads", name="zqfile.pdf",
                            path="~/Downloads/zqfile.pdf", href="/d", place="Downloads")]
    nameindex.publish(nameindex.NameIndex(items, asof="t"))
    _only(monkeypatch, "name")

    def keys(drop):
        (ch,) = _chunks("zqfile", "file", drop=drop)
        return sorted(r["key"].split(":")[0] + ":" + r["key"].split(":")[1] for r in ch["items"])

    assert searchstream.parse_drop("file", "watchdog,edge,zz") == {"watchdog", "edge"}
    assert keys("") == ["f:claude", "f:watchdog", "x:Downloads"]
    assert keys("watchdog") == ["f:claude", "x:Downloads"]
    assert keys("place") == ["f:claude", "f:watchdog"]
    assert keys("claude-home,watchdog,place") == []


def test_abs_path_query_reads_every_registered_repo(monkeypatch, tmp_path):
    """붙여 넣은 절대 경로를 저장소 상대 경로로 바꿀 때 등록 저장소 전부를 훑는다(키를 박지 않는다)."""
    import types
    root = str(tmp_path / "wd-main")
    monkeypatch.setitem(config.MERGE_REPOS, "watchdog", {"path": root, "base": "main"})
    q = types.SimpleNamespace(path=True, text=root.lstrip("/") + "/bin/claude-test")
    assert searchstream._abs_path_query(q) == "bin/claude-test"


def test_parse_drop_reads_only_that_tabs_keys():
    assert searchstream.parse_drop("name", "method,edge,zz") == {"method"}
    assert searchstream.parse_drop("all", "body,talk,type") == {"body", "talk"}
    assert searchstream.parse_drop("body", "method") == frozenset()
    assert searchstream.parse_drop("console", "report") == {"report"}       # 옛 탭 이름은 새 이름으로 읽는다
    assert searchstream.parse_drop("doc", "guide,brand:b1,type") == {"guide", "brand:b1"}


@pytest.mark.parametrize("drop,want", [
    ("", {"jump", "name", "list", "text", "doc", "code", "talk", "session", "branch"}),
    # 기록이 남아 본문 색인은 돈다 — 코드 rg 만 빠진다. 브랜치는 파일 칸이 남아 안 본 곳(`note`)만 낸다(이슈 #1722 D10)
    ("body", {"jump", "name", "list", "text", "doc", "talk", "session", "branch"}),
    ("body,rec", {"jump", "name", "list", "text", "doc", "talk", "session", "branch"}),     # 이슈 제목이 남는다(이슈 #20646)
    ("body,rec,issue", {"jump", "name", "list", "doc", "talk", "session", "branch"}),
    ("rec,issue", {"jump", "name", "list", "text", "doc", "code", "talk", "session", "branch"}),   # 본문만 남아도 기록 본문을 찾는다
    ("talk", {"jump", "name", "list", "text", "doc", "code", "branch"}),
    ("file,name,act", {"jump", "name", "text", "doc", "code", "talk", "session", "branch"}),   # 이름 색인이 기록(이슈 제목)도 맡는다
    # 「문서」 칸이 켜져 있으면 이름 기여자가 돈다 — 문서 제목을 이름 색인이 낸다(이슈 #2203)
    ("file,name,act,rec", {"jump", "name", "text", "doc", "code", "talk", "session", "branch"}),
    ("branch", {"jump", "name", "list", "text", "doc", "code", "talk", "session"}),
    ("issue,file,name,body,rec,talk,act", {"jump", "name", "doc"}),
    ("doc", {"jump", "name", "list", "text", "code", "talk", "session", "branch"}),
    ("issue,file,name,body,rec,doc,talk,act", {"jump"}),                 # 번호 바로 가기는 늘 남는다
])
def test_all_tab_kind_filter_selects_contributors(drop, want):
    """전체 탭 깔때기(IntelliJ 의 기여자 거르기) — 끈 종류의 기여자는 아예 안 띄운다."""
    tab = "all"
    assert searchstream.select(searchq.parse("Foo"), tab, searchstream.parse_drop(tab, drop)) == want


def test_all_tab_filter_narrows_name_kinds(monkeypatch):
    """전체 탭에서 「파일」 을 끄면 이름 기여자가 파일 항목을 색인 안에서 뺀다."""
    items = [nameindex.Item(key="f:edge:a/zqmix.txt", kind="file", sub="edge", name="zqmix.txt", path="a/zqmix.txt",
                            href="/e"),
             nameindex.Item(key="s:edge:a/Z.java:1:ZqMix", kind="name", sub="T", name="ZqMix", path="a/Z.java",
                            href="/z")]
    nameindex.publish(nameindex.NameIndex(items, asof="t"))
    _only(monkeypatch, "name")
    (ch,) = _chunks("zqmix", "all")
    assert {r["kind"] for r in ch["items"]} == {"file", "type"}
    (ch,) = _chunks("zqmix", "all", drop="file")
    assert {r["kind"] for r in ch["items"]} == {"type"}


class _Res:
    asof = {}


def test_rec_filter_asks_the_index_only_for_kept_kinds(monkeypatch):
    """기록 탭 거르기 — 본문 색인에 물을 종류에서 뺀다(상위 50 뒤 숨기기가 아니다). 플러그인 갈래는 한 칸이다."""
    asked = []

    def fake_rows(ctx, kinds, grades=None, on_hits=None):
        asked.append(tuple(kinds))
        return _Res(), [], None

    monkeypatch.setattr(searchstream, "_index_rows", fake_rows)
    monkeypatch.setattr(textindex, "console_kinds", lambda: ("issue", "log", "project", "report", "plugin:meetings",
                                                             "plugin:memos"))
    ctx = searchstream._Ctx(searchq.parse("Foo"), "rec", False, None, 0, drop=frozenset({"report", "plugin"}))
    searchstream._text(ctx)
    assert asked == [("project",)]                                   # 이슈·이슈 기록은 이슈 탭 몫이다(이슈 #20646)
    asked.clear()
    ctx = searchstream._Ctx(searchq.parse("Foo"), "rec", False, None, 0)
    searchstream._text(ctx)
    assert asked == [("project", "report", "plugin:meetings", "plugin:memos")]


def _hit(grade):
    return textindex.Hit(kind="issue", key=f"k{grade}", title=f"t{grade}", href="/h", snip="s", when="", grade=grade,
                         rank=0.0, copies=1, meta={})


def test_body_options_keep_console_body_rows(monkeypatch):
    """단추를 켜도 본문 색인 종류의 본문 맞음은 남는다 — 색인 대신 원문을 훑는다(이슈 #20646). 등급 범위도 그대로다."""
    asked = []

    def rows(ctx, kinds, grades=None, on_hits=None):
        asked.append(grades)
        return _Res(), [_hit(g) for g in (0, 3) if grades is None or grades[0] <= g <= grades[1]], None

    monkeypatch.setattr(searchstream, "_index_rows", rows)
    monkeypatch.setattr(search, "_existing_reports", lambda pairs: set())

    def grades(tab, opts):
        ctx = searchstream._Ctx(searchq.parse("Foo"), tab, False, None, 0, opts=opts)
        return [r["grade"] for r in searchstream._text(ctx)[0]]

    on = searchstream.parse_opts({"c": ["s"]})
    assert grades("rec", None) == [0, 3] and grades("rec", on) == [0, 3]
    assert grades("all", on) == [0, 3]
    assert asked == [None] * 3


def test_parse_opts_and_opts_on():
    assert searchstream.parse_opts({}) is None
    o = searchstream.parse_opts({"c": ["s"], "w": ["1"], "mode": ["re"], "g": ["*.java,!docs/**"]})
    assert o == {"case": "s", "word": True, "regex": True, "globs": ["*.java", "!docs/**"]}
    assert searchstream.opts_on(o)
    assert not searchstream.opts_on(searchstream.parse_opts({"c": ["i"]}))
    assert not searchstream.opts_on(searchstream.parse_opts({"g": ["*.py"]}))   # 경로 칸은 단추가 아니다


class _Src:
    text_root, sha, spec = "/r", "abc", {"base": "develop"}

    def text_head(self):
        return "abc"


class _Shared:
    def code_source(self):
        return _Src()


def test_code_contributor_passes_options_to_rg_and_to_the_link(monkeypatch):
    """코드 본문 기여자 — 손잡이를 rg 로 넘기고(다시 찾기), 행 링크에도 실어 코드 화면이 같은 말을 강조한다. rg 오류
    (잘못 친 정규식)는 「0건」 이 아니라 그 조각의 error 다."""
    seen = {}

    def fake_grep(root, q, limit, head, partial=False, err=None, **kw):
        seen.update(kw)
        err.append("정규식 오류: unclosed group")
        return [("src/A.java", 3, "foo(bar", ((0, 3),))]

    monkeypatch.setattr(search, "_grep_latest", fake_grep)
    opts = searchstream.parse_opts({"c": ["s"], "w": ["1"], "mode": ["re"], "g": ["*.java"]})
    ctx = searchstream._Ctx(searchq.parse("foo("), "body", False, _Shared(), 0, opts=opts)
    items, _asof, error, note = searchstream._code(ctx)
    assert seen == {"case": "s", "word": True, "regex": True, "globs": ["*.java"]}
    assert note is None                                  # 정규식이면 다시 찾지 않는다(이슈 #1720 ①)
    assert error == "정규식 오류: unclosed group"
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(items[0]["href"]).query)
    # 경로 칸은 rg glob 으로 읽은 꼴로 넘긴다 — 코드 화면의 좁힘 칸은 rg glob 그대로다(이슈 #1720, `codecache.path_globs`)
    assert q["mode"] == ["re"] and q["c"] == ["s"] and q["w"] == ["1"] and q["g"] == ["**/*.java"]


def test_code_contributor_without_options_keeps_old_call(monkeypatch):
    seen = {}

    def fake_grep(root, q, limit, head, partial=False, err=None, **kw):
        seen["kw"] = kw
        return []

    monkeypatch.setattr(search, "_grep_latest", fake_grep)
    ctx = searchstream._Ctx(searchq.parse("foo"), "body", False, _Shared(), 0)
    assert searchstream._code(ctx) == ([], "abc", None, None)
    assert seen["kw"] == {}


def test_route_carries_filter_and_options(monkeypatch):
    """`/search/stream` 이 `x`·`c`·`w`·`mode`·`g` 를 기여자까지 싣는다."""
    got = {}
    real = searchstream.response

    def spy(q, tab="all", **kw):
        got.update(kw, tab=tab)
        return real(q, tab, **kw)

    monkeypatch.setattr(searchstream, "response", spy)
    path = "/search/stream?" + urllib.parse.urlencode({"q": "zzq", "tab": "body", "x": "method", "c": "s",
                                                        "w": "1", "mode": "re", "g": "*.py"})
    with LiveConsole() as lc:
        st, _b = lc.get(path)
    assert st == 200
    assert got["drop"] == "method" and got["tab"] == "body"
    assert got["opts"] == {"case": "s", "word": True, "regex": True, "globs": ["*.py"]}
