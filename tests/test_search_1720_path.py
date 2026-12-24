"""통합검색 경로 칸(이슈 #1720 후보 2·3, 시안 `specs/2026-11-13-search-path-scope-mockups/decisions.md` D3·D4·D7·D8·D18·
D19·D20·D21·D30, 15.1·15.2절) 서버 몫.

경로 말을 rg glob 으로 읽는 함수는 하나다(`codecache.path_globs`). rg(`--glob-case-insensitive`)·`glob_keep`·이름 색인의
경로 술어(`PathScope.match`)가 같은 결과를 내는지 진짜 rg 와 대 본다. 15.2절 기준 꼴 표는 develop 의 `devicerelay` 를 본뜬
작은 트리로 잰다(rg 가 없으면 건너뛴다)."""
import json
import os
import shutil
import subprocess

import pytest

import codecache
import nameindex
import search
import searchq
import searchstream

_REAL = searchstream.CONTRIBUTORS
Q = "FEATURE_DISABLED"
JAVA = "webapp-manager/src/main/java/com/inswave/edgesquare"
TEST = "webapp-manager/src/test/java/com/inswave/edgesquare"
HOLD = f"{JAVA}/devicerelay/share/service/HoldService.java"
FILES = {
    HOLD: "a\n" * 96 + 'throw of(404, "FEATURE_DISABLED", "주변기기 공유가 꺼져 있다");\n',
    f"{JAVA}/devicerelay/share/web/DeviceShareController.java": "/** {@code FEATURE_DISABLED} */\n",
    f"{TEST}/devicerelay/share/HoldServiceTest.java": "assert FEATURE_DISABLED;\n",
    f"{TEST}/devicerelay/share/DeviceShareControllerTest.java": "x FEATURE_DISABLED\n",
    f"{JAVA}/sharedDevice/SharedThing.java": "FEATURE_DISABLED elsewhere\n",
    f"{JAVA}/other/Other.java": "FEATURE_DISABLED other\n",
    "docs/feature.md": "FEATURE_DISABLED doc\n",
    **{f"nitrite-shaded/src/N{i}.java": "class N {}\n" for i in range(8)},
}


@pytest.fixture(autouse=True)
def _roomy(monkeypatch):
    monkeypatch.setattr(searchstream, "CONTRIBUTORS",
                        tuple(c._replace(soft_ms=max(c.soft_ms, 5000)) for c in _REAL))


def _need_rg():
    if not os.path.exists(codecache.RG):
        pytest.skip("rg 없음")


@pytest.fixture
def tree(tmp_path):
    _need_rg()
    for p, body in FILES.items():
        f = tmp_path / p
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(body, encoding="utf-8")
    return str(tmp_path)


def _items():
    return [nameindex.Item(f"f:edge:{p}", "file", "edge", p.rsplit("/", 1)[-1], p, p, f"/code/edge/develop/blob/{p}")
            for p in FILES]


@pytest.fixture
def index(monkeypatch):
    ix = nameindex.NameIndex(_items(), asof=123.0).warm()
    monkeypatch.setattr(nameindex, "_CURRENT", ix)
    return ix


class _Src:
    sha, spec = "abc", {"base": "develop"}

    def __init__(self, root):
        self.text_root = root

    def text_head(self):
        return "abc"


def _chunks(q, tab="body", g="", **kw):
    opts = searchstream.parse_opts({"g": [g]} if g else {})
    chunks = [json.loads(b) for b in searchstream.response(q, tab, opts=opts, **kw) if b.strip()]
    return [c for c in chunks if c["contrib"] != searchstream.END_CONTRIB]     # 끝 표시는 행이 없다


# ── 15.1 경로 말 읽는 법 ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("raw,want", [
    ("devicerelay", ["**/devicerelay*/**", "**/devicerelay*"]),
    ("devicerelay/shar", ["**/devicerelay/shar*/**", "**/devicerelay/shar*"]),
    ("devicerelay/", ["**/devicerelay/**"]),
    ("devicerelay/**", ["**/devicerelay/**"]),
    ("**/devicerelay/**", ["**/devicerelay/**"]),
    ("*.java", ["**/*.java"]),
    ("/webapp-manager/src", ["/webapp-manager/src*/**", "/webapp-manager/src*"]),
    ("/webapp-manager/**", ["/webapp-manager/**"]),
    (" share , !test ", ["**/share*/**", "**/share*", "!**/test*/**", "!**/test*"]),
    ("*.{java,xml}", ["**/*.{java,xml}"]),                    # 묶음 안 쉼표는 가르지 않는다
    (",, ,", []), ("!", []), ("/", []),
])
def test_path_globs_rules(raw, want):
    assert codecache.path_globs(raw) == want


def test_path_globs_caps_at_globs_max():
    assert len(codecache.path_words(",".join(f"d{i}/" for i in range(20)))) == codecache.GLOBS_MAX


_FORMS = ["devicerelay", "devicerelay/", "devicerelay/**", "**/devicerelay/**", "devicerelay/shar", "DEVICERELAY",
          "DeviceRelay/SHARE/", "shar", "share/", "*Share*", "/webapp-manager/src/main", "/docs", "!test",
          "devicerelay, !test", "*.java, !**/test/**", "nitrite-shaded", "devicerelai", "/src", "*.{java,md}",
          "webapp-manager/src/main/java/com/inswave/edgesquare/devicerelay/**", "s?ared*"]


@pytest.mark.parametrize("raw", _FORMS)
def test_rg_and_python_matchers_agree(tree, raw):
    """같은 glob 을 rg 와 파이썬 매처(`PathScope.match`, `glob_keep`)가 같은 뜻으로 건다 — 대소문자를 가리지 않고, 부정
    glob 은 폴더 밑 전부를 뺀다."""
    scope = codecache.path_scope(raw)
    args = [codecache.RG, "--files", "--hidden", "--glob-case-insensitive"]
    for g in scope.globs:
        args += ["-g", g]
    got = subprocess.run(args, cwd=tree, capture_output=True, text=True)
    rg = sorted(p for p in got.stdout.splitlines() if p)
    py = sorted(p for p in FILES if scope.match(p))
    assert py == rg
    assert sorted(p for p in FILES if codecache.glob_keep(p, list(scope.globs), ci=True)) == rg


def test_glob_keep_keeps_exclusions_after_user_globs():
    """늘 빼는 자리(`!/agent-win`·`!*.png`)는 사용자 긍정 glob 뒤라 이긴다 — 옛 `glob_keep` 과 같은 몫."""
    globs = ["**/*"] + ["!/agent-win", "!*.png"]
    assert codecache.glob_keep("a/b.java", globs) is True
    assert codecache.glob_keep("agent-win/A.cs", globs) is False
    assert codecache.glob_keep("x/y.png", globs) is False
    assert codecache.glob_keep("x/y.PNG", globs) is True and codecache.glob_keep("x/y.PNG", globs, ci=True) is False
    assert codecache.glob_keep("plain.txt", ["!/agent-win"]) is True           # 부정만이면 나머지는 남는다


def test_glob_error_text_and_rg_original(tree):
    """경로 말 오류(D30) — 한국어 한 줄 + 둘째 줄에 rg 원문. 파이썬이 먼저 알아도 rg 와 같은 글이다."""
    scope = codecache.path_scope("devicerelay/[share")
    head, orig = scope.error.split("\n")
    assert head == "경로 말을 읽지 못했다 — 「[」 를 닫는 「]」 가 없다. 경로 칸을 고친다"
    rg = subprocess.run([codecache.RG, "--files", "-g", "**/devicerelay/[share"], cwd=tree,
                        capture_output=True, text=True).stderr.strip()
    assert rg.endswith(orig)                                                  # rg: error parsing glob '…': unclosed …
    assert codecache.path_scope("*.{java").error.split("\n")[0] == \
        "경로 말을 읽지 못했다 — 「{」 를 닫는 「}」 가 없다. 경로 칸을 고친다"
    assert codecache.path_error("rg: error parsing glob 'x': something else").split("\n")[0] == \
        "경로 말을 읽지 못했다. 경로 칸을 고친다"
    assert not codecache.path_scope("devicerelay[s]").error and codecache.path_scope("*.[j]ava").match("s/x.JAVA")


# ── 15.2 기준 꼴 표 — 코드 본문 ───────────────────────────────────────────────────

@pytest.mark.parametrize("g", ["devicerelay", "devicerelay/", "devicerelay/**", "**/devicerelay/**",
                               "devicerelay/shar", "DEVICERELAY"])
def test_body_forms_find_the_four_lines(tree, g):
    hits = search._grep_latest(tree, Q, 50, None, globs=[g])
    paths = sorted(h[0] for h in hits)
    assert len(paths) == 4 and HOLD in paths
    assert all("/devicerelay/share/" in p for p in paths)


def test_root_anchored_form(tree):
    hits = search._grep_latest(tree, Q, 50, None, globs=[f"/{JAVA}/devicerelay"])
    paths = [h[0] for h in hits]
    assert len(paths) >= 2 and HOLD in paths and not any("/src/test/" in p for p in paths)
    assert search._grep_latest(tree, Q, 50, None, globs=[f"{JAVA}/devicerelay"])            # 뿌리 아니면 어느 깊이든


def test_empty_path_is_the_old_call(tree, monkeypatch):
    """경로가 비었으면 rg 인자가 옛 그대로다 — `--glob-case-insensitive` 도 사용자 `-g` 도 없다(회귀 기준선)."""
    seen = []
    real = codecache._rg_stream
    monkeypatch.setattr(codecache, "_rg_stream", lambda args, *a, **kw: seen.append(list(args)) or real(args, *a, **kw))
    search._grep_latest(tree, Q, 50, None)
    search._grep_latest(tree, Q, 50, None, globs=[])
    search._grep_latest(tree, Q, 50, None, globs=[" , "])
    assert seen and not any("--glob-case-insensitive" in a for a in seen)
    assert all([x for x in a if x == "-g"] == ["-g"] * len([x for x in a if x.startswith("!")]) for a in seen)


def test_mixed_case_query_still_case_sensitive_with_path(tree):
    """경로는 늘 대소문자를 안 가리지만 검색어의 대소문자 규칙(smart-case·Alt+C)은 그대로다."""
    assert search._grep_latest(tree, "feature_disabled", 50, None, globs=["devicerelay"])        # 소문자면 안 가림
    assert not search._grep_latest(tree, "Feature_Disabled", 50, None, globs=["devicerelay"])    # 대문자 섞이면 가림


def test_code_row_link_carries_rg_globs(tree):
    """코드 화면의 좁힘 칸은 rg glob 그대로 읽는다 — 창이 읽은 꼴을 넘긴다(옛 `g=devicerelay` 는 거기서 0행)."""
    import urllib.parse

    class Sh:
        def code_source(self):
            return _Src(tree)
    ctx = searchstream._Ctx(searchq.parse(Q), "body", False, Sh(), 0, opts=searchstream.parse_opts({"g": ["devicerelay"]}))
    items, _a, err, _n = searchstream._code(ctx)
    assert err is None and len(items) == 4
    g = urllib.parse.parse_qs(urllib.parse.urlsplit(items[0]["href"]).query)["g"]
    assert g == ["**/devicerelay*/**,**/devicerelay*"]


# ── D7·D30 — 경로 조각과 빈 화면 둘 ────────────────────────────────────────────────

def test_path_chunk_counts_files(tree, index, monkeypatch):
    monkeypatch.setattr(search, "_code_source", lambda: _Src(tree))
    ch = _chunks(Q, g="devicerelay")
    assert ch[0]["contrib"] == "path" and ch[0]["items"] == [] and ch[0]["error"] is None
    assert ch[0]["note"] == {"kind": "path", "text": "devicerelay", "files": 4}
    code = next(c for c in ch if c["contrib"] == "code")
    assert len(code["items"]) == 4


def test_path_matching_no_file_does_not_search(tree, index, monkeypatch):
    """D7 (가) — 경로가 어느 파일에도 안 맞으면 서버가 먼저 알고 검색어를 찾지 않는다."""
    monkeypatch.setattr(search, "_code_source", lambda: _Src(tree))
    ch = _chunks(Q, g="devicerelai")
    assert [c["contrib"] for c in ch] == ["path"] and ch[0]["note"]["files"] == 0


def test_path_with_files_but_no_line(tree, index, monkeypatch):
    """D7 (나) — 맞는 파일은 8개인데 줄이 없다. 코드 조각은 0행이고 경로 조각이 파일 수를 말한다."""
    monkeypatch.setattr(search, "_code_source", lambda: _Src(tree))
    ch = _chunks(Q, g="nitrite-shaded")
    assert ch[0]["note"]["files"] == 8
    code = next(c for c in ch if c["contrib"] == "code")
    assert code["items"] == [] and code["error"] is None


def test_path_glob_error_chunk(tree, index, monkeypatch):
    monkeypatch.setattr(search, "_code_source", lambda: _Src(tree))
    ch = _chunks(Q, g="devicerelay/[share")
    assert [c["contrib"] for c in ch] == ["path"]
    assert ch[0]["error"].startswith("경로 말을 읽지 못했다 — 「[」 를 닫는 「]」 가 없다. 경로 칸을 고친다\n")
    assert "unclosed character class" in ch[0]["error"] and ch[0]["note"]["files"] is None


def test_rg_glob_error_becomes_d30_text(tree):
    """파이썬 매처를 지나 rg 가 내는 glob 오류도 같은 D30 글이다(둘째 줄은 rg 원문)."""
    err = []
    real = codecache.path_scope
    try:
        codecache.path_scope = lambda w: (lambda s: (setattr(s, "error", None), s)[1])(real(w))
        search._grep_latest(tree, Q, 50, None, globs=["a/[b"], err=err)
    finally:
        codecache.path_scope = real
    assert err and err[0].startswith("경로 말을 읽지 못했다 — 「[」 를 닫는 「]」 가 없다.")
    assert err[0].split("\n")[1].startswith("rg: error parsing glob")


def test_no_path_no_path_chunk(tree, index, monkeypatch):
    monkeypatch.setattr(search, "_code_source", lambda: _Src(tree))
    assert all(c["contrib"] != "path" for c in _chunks(Q))
    assert all(c["contrib"] != "path" for c in _chunks(Q, g=" , "))


def test_scope_files_counts_copies_only_with_inc(monkeypatch):
    items = _items() + [nameindex.Item("f:claude:.local/evolving-ui-backups/devicerelay/a.html", "file", "claude",
                                       "a.html", ".local/evolving-ui-backups/devicerelay/a.html",
                                       ".local/evolving-ui-backups/devicerelay/a.html", "/x", None, None, 1, "backup")]
    ix = nameindex.NameIndex(items, copy_places=("backup",)).warm()
    scope = codecache.path_scope("devicerelay")
    assert ix.scope_files(scope) == 4 and ix.scope_files(scope, inc=True) == 5


# ── 후보 3 — 이름 색인 안의 경로 술어(D4), 경로 없는 기여자 빼기, 빈 질의 최근(D21) ────────────────────

def _file(p, repo="edge"):
    return nameindex.Item(f"f:{repo}:{p}", "file", repo, p.rsplit("/", 1)[-1], p, p, f"/code/{repo}/develop/blob/{p}")


def _publish(monkeypatch, items):
    ix = nameindex.NameIndex(items, asof=1.0).warm()
    monkeypatch.setattr(nameindex, "_CURRENT", ix)
    return ix


def _only(monkeypatch, *names):
    monkeypatch.setattr(searchstream, "CONTRIBUTORS", tuple(c._replace(soft_ms=5000) for c in _REAL
                                                            if c.name in names))


ES = ["elasticsearch.yml", "tiebreaker/elasticsearch.yml", "docker/tiebreaker/conf/elasticsearch.yml",
      "docker/es/elasticsearch.yml", "edge-es/config/elasticsearch.yml", "webapp-manager/conf/elasticsearch.yml"]


def test_file_tab_path_narrows_same_names(monkeypatch):
    """파일 탭 `elasticsearch.yml` + 경로 `tiebreaker` → 2행(시안 5절 후보 3 기준)."""
    _publish(monkeypatch, [_file(p) for p in ES])
    _only(monkeypatch, "name")
    rows = [it for c in _chunks("elasticsearch.yml", "file", g="tiebreaker") for it in c["items"]]
    assert sorted(r["loc"] for r in rows) == ["docker/tiebreaker/conf/elasticsearch.yml", "tiebreaker/elasticsearch.yml"]
    assert len([it for c in _chunks("elasticsearch.yml", "file") for it in c["items"]]) == 6     # 대비 — 경로 없이 6행


def test_path_reaches_rows_ranked_below_limit(monkeypatch):
    """경로는 상위 50 을 자르기 전에 건다 — 경로 없이 51위 밖이던 맞는 행도 경로를 켜면 나온다."""
    items = [_file(f"a/FooBar{i:02d}.java") for i in range(60)] + [_file("zone/deep/FooBarWithLongerName.java")]
    _publish(monkeypatch, items)
    _only(monkeypatch, "name")
    plain = [it["key"] for c in _chunks("FooBar", "file") for it in c["items"]]
    assert len(plain) == searchstream.LIMIT and "f:edge:zone/deep/FooBarWithLongerName.java" not in plain
    scoped = [it["key"] for c in _chunks("FooBar", "file", g="zone") for it in c["items"]]
    assert scoped == ["f:edge:zone/deep/FooBarWithLongerName.java"]


def test_code_names_judged_by_declaring_file(monkeypatch):
    """코드 이름(타입·메서드·DB 테이블·설정 키)은 선언이 든 파일의 경로로 판정한다."""
    items = [nameindex.Item("s:edge:a/devicerelay/HoldService.java:3:HoldService", "name", "T", "HoldService",
                            "a/devicerelay/HoldService.java", "a/devicerelay/HoldService.java", "/x#L3", 3),
             nameindex.Item("s:edge:b/other/HoldServiceOld.java:3:HoldServiceOld", "name", "T", "HoldServiceOld",
                            "b/other/HoldServiceOld.java", "b/other/HoldServiceOld.java", "/y#L3", 3),
             nameindex.Item("t:hold_service", "name", "table", "HOLD_SERVICE", "db/ddl/postgreSQL/hold.sql",
                            "db/ddl/postgreSQL/hold.sql:1", "/z#L1", 1)]
    items += [_file(it.path) for it in items]          # 선언이 든 파일(경로가 맞는 파일 0 이면 찾지 않는다 — D7 가)
    _publish(monkeypatch, items)
    _only(monkeypatch, "name")
    keys = [it["key"] for c in _chunks("HoldService", "name", g="devicerelay") for it in c["items"]]
    assert keys == ["s:edge:a/devicerelay/HoldService.java:3:HoldService"]
    keys = [it["key"] for c in _chunks("hold", "name", g="db/ddl") for it in c["items"]]
    assert keys == ["t:hold_service"]


def test_all_tab_with_path_drops_records_but_keeps_jump_and_actions(monkeypatch):
    """경로가 켜지면 이슈·기록·대화 행이 0 이고(기여자를 띄우지 않는다), 번호 바로 가기와 관제소 화면 행은 남는다."""
    items = [_file("devicerelay/Hold1720.java"),
             nameindex.Item("i:1720", "rec", "issue", "통합검색 1720 경로", "", "#1720", "/issues/1720"),
             nameindex.Item("a:/issues", "act", "screen", "이슈 1720 화면", "/issues", "", "/issues")]
    _publish(monkeypatch, items)
    import jump
    monkeypatch.setattr(jump, "lookup", lambda t: ([jump.Target("issue", "#1720", "통합검색", "열림", "/issues/1720")]
                                                   if "1720" in (t or "") else [], None))
    _only(monkeypatch, "jump", "name", "text", "talk", "session")
    ch = _chunks("1720", "all", g="devicerelay")
    assert {c["contrib"] for c in ch} == {"path", "jump", "name"}
    keys = {it["key"] for c in ch for it in c["items"]}
    assert "i:1720" not in keys and "f:edge:devicerelay/Hold1720.java" in keys and "a:/issues" in keys
    ch = _chunks("#1720", "all", g="devicerelay")
    assert any(it["kind"] == "jump" for c in ch for it in c["items"])


@pytest.mark.parametrize("tab,want", [
    ("all", {"jump", "name", "list", "code", "branch"}), ("file", {"name", "branch"}), ("name", {"name"}),
    ("body", {"code", "branch"}),
    ("rec", set()), ("talk", set()), ("act", {"name", "list"}),
])
def test_select_with_path(tab, want):
    scope = codecache.path_scope("devicerelay")
    assert searchstream.select(searchq.parse("foo"), tab, scope=scope) == want
    assert searchstream.select(searchq.parse("foo"), tab) != want or tab in ("file", "name", "body", "act")


def test_act_tab_ignores_path(monkeypatch):
    _publish(monkeypatch, [nameindex.Item("a:/issues", "act", "screen", "이슈", "/issues", "", "/issues")])
    _only(monkeypatch, "name")
    ch = _chunks("이슈", "act", g="devicerelay")
    assert [c["contrib"] for c in ch] == ["name"] and ch[0]["items"]


def test_empty_query_recent_in_path(monkeypatch):
    """빈 질의 + 경로(D21) — 경로 조각이 최근 연 것 가운데 경로 안의 키를 싣는다(테이블은 선언 파일 경로로)."""
    items = [_file("a/devicerelay/H.java"),
             nameindex.Item("t:hold", "name", "table", "HOLD", "db/devicerelay.sql", "db/devicerelay.sql:1", "/t", 1)]
    _publish(monkeypatch, items)
    import searchrecent
    rows = [{"key": k} for k in ("f:edge:a/devicerelay/H.java", "f:edge:b/Other.java", "i:12", "a:/issues",
                                 "x:esq-qa:devicerelay-notes/n.md", "s:edge:a/devicerelay/X.java:3:X",
                                 "c:a/devicerelay/Y.java:9", "c:z/Y.java:9", "t:hold")]
    monkeypatch.setattr(searchrecent, "recent", lambda user, limit=50, **kw: rows)
    ch = _chunks("", "all", g="devicerelay")
    assert [c["contrib"] for c in ch] == ["path"]
    assert ch[0]["note"]["recent"] == ["f:edge:a/devicerelay/H.java", "x:esq-qa:devicerelay-notes/n.md",
                                       "s:edge:a/devicerelay/X.java:3:X", "c:a/devicerelay/Y.java:9", "t:hold"]
    assert _chunks("", "all") == []                                               # 경로 없으면 옛 그대로 빈 200


# 머지 전 리뷰가 찾은 두 갈림 — 긍정 glob 이 둘 이상일 때 파이썬 빠른 길의 `\Z` 묶음, 펼친 glob 이 8개를 넘을 때 rg 의 자르기.
_BAIT = ["web/app.js", "web/app.json", "web/app.jsp", "web/a.css", "x/Foo.java", "x/Foo.java.orig", "x/Foo.javax",
         "docs/r.md", "a1/test/x.txt", "a1/y.txt", "b1/z.txt", "e1/w.txt"]


@pytest.fixture
def bait(tmp_path):
    _need_rg()
    for p in _BAIT:
        f = tmp_path / p
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("needle\n", encoding="utf-8")
    return str(tmp_path)


@pytest.mark.parametrize("raw", ["*.js, *.css", "*.java, *.md", "*.java,*.xml", "a,b,c,d,!test", "a,b,c,d,e",
                                 "x1, x2, x3, a1, !test"])
def test_matchers_agree_on_multi_globs(bait, raw):
    scope = codecache.path_scope(raw)
    args = [codecache.RG, "--files", "--hidden", "--glob-case-insensitive"]
    for g in scope.globs:
        args += ["-g", g]
    rg = sorted(p for p in subprocess.run(args, cwd=bait, capture_output=True, text=True).stdout.splitlines() if p)
    assert sorted(p for p in _BAIT if scope.match(p)) == rg
    assert sorted(p for p in _BAIT if codecache.glob_keep(p, list(scope.globs), ci=True)) == rg


@pytest.mark.parametrize("raw", ["a,b,c,d,!test", "a,b,c,d,e"])
def test_grep_dir_takes_every_expanded_glob(bait, raw):
    """경로 말 다섯이 glob 열로 펴져도 `grep_dir` 이 전부 rg 에 넘긴다 — 끝의 빼기·다섯째 폴더가 잘리지 않는다."""
    scope = codecache.path_scope(raw)
    assert len(scope.globs) > codecache.GLOBS_MAX
    got = codecache.grep_dir(bait, "needle", globs=list(scope.globs), glob_ci=True)
    assert sorted({h[0] for h in got.hits}) == sorted(p for p in _BAIT if scope.match(p))
