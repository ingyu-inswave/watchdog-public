"""「여기서 묻기」가 함께 보낼 원문 읽기(`herask_src`, 이슈 #20628) — 사람이 그 화면에서 보던 글과 같은 글을 읽고, 화면이 안 여는 것은
여기서도 안 읽으며, 브라우저가 준 고른 글(공백이 눌리고 꾸밈 글자가 없다)의 자리를 원문에서 찾는다.

저장소와 트래커는 모두 임시다. 시각은 지금 기준 상대값이다(`talk_data`)."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import codeview  # noqa: E402
import config  # noqa: E402
import docs_page  # noqa: E402
import herask  # noqa: E402
import herask_src as hs  # noqa: E402
import issue_report  # noqa: E402
import migrate  # noqa: E402
import talk_data as tk  # noqa: E402
import tracker  # noqa: E402
import transcript_data as td  # noqa: E402
from test_codecache import _commit, _g  # noqa: E402

MD = "# 제목\n\n본문 첫 줄이다.\n"
PNG = b"\x89PNG\r\n\x1a\n\x00"


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """본 체크아웃(main)과 가지 `feat` 를 잡은 워크트리 → (저장소, 워크트리). `feat` 에는 커밋 안 된 수정, 미추적 새 파일,
    무시한 파일이 하나씩 있다."""
    base = tmp_path / "repo"
    base.mkdir()
    _g(base, "init", "-q", "-b", "main")
    _commit(base, "base", **{"docs/r.md": MD, "docs/g.html": "<p>안내</p>", "src/a.py": "x = 1\n", "img/p.png": PNG,
                             "bin/b.bin": b"\x00\x01", ".gitignore": "secret.txt\n", "old.txt": "옛 이름의 글\n" * 5})
    work = tmp_path / "feat-wt"
    _g(base, "worktree", "add", "-q", "-b", "feat", str(work))
    (work / "docs/r.md").write_text("# 제목\n\n본문을 고쳤다.\n")
    (work / "new.txt").write_text("새 파일의 글\n")
    (work / "secret.txt").write_text("무시한 파일\n")
    _g(work, "mv", "old.txt", "moved.txt")
    monkeypatch.setattr(config, "CODE_OPEN_REPOS", (str(base),))
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "path", str(base))
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "base", "main")
    codeview._BRANCH_MAP_CACHE.clear()
    return base, work


@pytest.fixture
def docs(repo, monkeypatch):
    monkeypatch.setattr(docs_page, "CONSOLE_DIR", str(repo[0] / "docs"))
    monkeypatch.setattr(config, "SELF_REPO", ("edge", ""), raising=False)


def _load(conn, url, quote="", before="", after="", **kw):
    return hs.load(conn, url, quote, before, after, **kw)


def _why(conn, url, quote="글"):
    with pytest.raises(hs.SrcError) as e:
        _load(conn, url, quote)
    assert e.value.text and str(e.value) == e.value.text
    return e.value.why


def _items(src):
    return dict(map(tuple, src.items))


# ── 코드 화면 ───────────────────────────────────────────────────────────────

def test_커밋_안_된_파일은_화면과_같은_글(conn, repo):
    s = _load(conn, "/code/edge/feat/blob/docs/r.md", "고쳤다")
    assert s.text == "# 제목\n\n본문을 고쳤다.\n" and not s.missing and not s.part
    assert (s.face, s.key, s.keys, s.label, s.here) == ("file", "edge:docs/r.md", ["edge:docs/r.md"], "r.md", "이 글")
    size = len(s.text.encode())
    assert s.name == "파일 전체" and s.full_len == len(s.text)
    assert _items(s)["고른 글"] == "「고쳤다」" and _items(s)["파일 전체"] == f"r.md · {size:,} B" and "안 보낸 것" in _items(s)
    assert _load(conn, "/code/edge/feat/blob/new.txt", "새 파일").text == "새 파일의 글\n"


def test_wt0_이면_커밋된_글(conn, repo):
    s = _load(conn, "/code/edge/feat/blob/docs/r.md?wt=0&tabs=x", "첫 줄")
    assert s.text == MD and s.url == "/code/edge/feat/blob/docs/r.md?wt=0"
    assert s.hash != _load(conn, "/code/edge/feat/blob/docs/r.md", "고쳤다").hash
    assert _why(conn, "/code/edge/feat/blob/new.txt?wt=0") == "gone"


def test_브랜치가_달라도_같은_글(conn, repo):
    a, b = (hs.identity(conn, f"/code/edge/{r}/blob/docs/r.md") for r in ("main", "feat"))
    assert a == b == ("file", "edge:docs/r.md", ["edge:docs/r.md"], "r.md")


def test_지워진_가지는_화면처럼_base_의_글(conn, repo):
    assert _load(conn, "/code/edge/gone-branch/blob/docs/r.md", "첫 줄").text == MD
    assert _why(conn, "/code/edge/gone-branch/blob/no.md") == "gone"


def test_바이너리는_거절(conn, repo):
    assert _why(conn, "/code/edge/main/blob/img/p.png") == "binary"
    assert _why(conn, "/code/edge/main/blob/bin/b.bin") == "binary"


@pytest.mark.parametrize("path", ["../repo2/x", "%2e%2e/%2e%2e/etc/passwd", "docs/../../x", "/etc/passwd", "docs//r.md", "no.md", "",
                                  "a%00b"])
def test_저장소_밖_경로는_거절(conn, repo, path):
    assert _why(conn, "/code/edge/feat/blob/" + path) == "gone"


def test_등록_안_된_저장소와_무시한_파일은_거절(conn, repo):
    assert _why(conn, "/code/nope/main/blob/docs/r.md") == "gone"
    with pytest.raises(hs.SrcError):
        hs.identity(conn, "/code/nope/main/blob/docs/r.md")
    assert _why(conn, "/code/edge/feat/blob/secret.txt") == "gone"
    assert _why(conn, "/code/edge/feat/blob/old.txt") == "gone"          # 옮긴 옛 경로 — 화면도 글을 안 보인다
    (repo[1] / "docs/r.md").unlink()
    assert _why(conn, "/code/edge/feat/blob/docs/r.md") == "gone"


@pytest.mark.parametrize("url", ["/code", "/code/edge/main", "/code/edge/main/raw/docs/r.md", "/code/edge/main/diff/docs/r.md", "/issues",
                                 "/issues/1", "/", "", "/docs", "/issues/1/report/2/a/x.txt", "/issues/1/report/2?dl=1"])
def test_묻기가_없는_화면은_place(conn, repo, url):
    assert _why(conn, url) == "place"


def test_접두가_붙은_주소(conn, repo, monkeypatch):
    monkeypatch.setattr(config, "BASE_PATH", "/watchdog")
    s = _load(conn, "/watchdog/code/edge/main/blob/docs/r.md#L3", "첫 줄")
    assert s.text == MD and s.url == "/code/edge/main/blob/docs/r.md"
    assert hs.identity(conn, "/watchdog/code/edge/main/blob/docs/r.md") == hs.identity(conn, "/code/edge/main/blob/docs/r.md")


# ── 관제소 문서 ─────────────────────────────────────────────────────────────

def test_docs_md_와_code_가_같은_글(conn, repo, docs):
    d = _load(conn, "/docs/console/r.md", "첫 줄")
    c = _load(conn, "/code/edge/main/blob/docs/r.md", "첫 줄")
    assert (d.key, d.keys, d.text, d.hash) == (c.key, c.keys, c.text, c.hash)
    assert d.face == "docs" and d.name == "문서 전체" and d.here == "이 글"
    assert hs.identity(conn, "/docs/console/r.md")[1] == c.key


def test_docs_html_은_거절(conn, repo, docs):
    assert _why(conn, "/docs/console/g.html") == "place"
    assert _why(conn, "/docs/some-brand/index.html") == "place"


def test_docs_없는_이름과_링크는_거절(conn, repo, docs):
    (repo[0] / "docs/link.md").symlink_to(repo[0] / "src/a.py")
    for name in ("no.md", "link.md", "..%2fold.md"):
        with pytest.raises(hs.SrcError):
            _load(conn, "/docs/console/" + name, "글")


# ── 이슈 대화 ───────────────────────────────────────────────────────────────

def _talk(conn, tmp_path, monkeypatch, n=60):
    """답 `n` 줄과 도구 기록 하나, 보낸 글 하나가 든 이슈 → (번호, sid)."""
    iid = tracker.create(conn, "구동기 고르기", body="무엇으로 돌릴지 정한다", size="S")
    sid, _bg = tk.session(conn, iid, 0, n=1)
    tk.chat(conn, iid, 5, sid, "c0000000a", "보낸 물음이다")
    rows = [td.turn_user("발사문", "p1", ts=tk.z(1)),
            td.turn_user(f"[관제소 이슈 #{iid} 대화 c0000000a · 사용자가 보냄 · 2026-12-19 05:00]\n\n보낸 물음이다", "p2", ts=tk.z(5)),
            td.tool_use("Bash", "toolu_1", {"command": "cat 비밀명령"}, ts=tk.z(6)),
            td.tool_result("toolu_1", "도구가 낸 결과", ts=tk.z(7))]
    rows += [td.answer(f"답-{i:03d} 이고 **OpenCode** 를 쓴다", ts=tk.z(10 + i)) for i in range(n)]
    tk.transcript(tmp_path, monkeypatch, sid, rows)
    return iid, sid


def test_대화는_이슈글과_앞뒤_20줄(conn, tmp_path, monkeypatch):
    iid, _sid = _talk(conn, tmp_path, monkeypatch)
    s = _load(conn, f"/issues/{iid}/talk", "답-030 이고 OpenCode")
    assert (s.face, s.key, s.keys, s.here) == ("talk", f"talk:{iid}", [f"talk:{iid}"], "이 대화")
    assert "구동기 고르기" in s.text and "무엇으로 돌릴지 정한다" in s.text and not s.missing and not s.part
    got = [i for i in range(60) if f"답-{i:03d}" in s.text]
    assert got == list(range(10, 51))
    assert _items(s)["대화"] == "고른 글 앞뒤 20줄" and f"#{iid}" in _items(s)["이슈"] and s.label == f"#{iid} 구동기 고르기"
    # 같은 말이 줄마다 있다 — 앞뒤로 그 줄을 짚는다
    s = _load(conn, f"/secretary/{iid}", "OpenCode", "답-005 이고 ", " 를 쓴다")
    assert "답-025" in s.text and "답-026" not in s.text and "보낸 물음이다" in s.text


def test_대화가_자라도_해시는_같다(conn, tmp_path, monkeypatch):
    iid, sid = _talk(conn, tmp_path, monkeypatch, n=3)
    a = _load(conn, f"/issues/{iid}/talk", "답-001")
    tk.transcript(tmp_path, monkeypatch, sid, [td.turn_user("발사문", "p1", ts=tk.z(1))] + [
        td.answer(f"답-{i:03d} 이고 **OpenCode** 를 쓴다", ts=tk.z(10 + i)) for i in range(9)])
    assert _load(conn, f"/issues/{iid}/talk", "답-001").hash == a.hash


def test_대화에_도구_기록은_없다(conn, tmp_path, monkeypatch):
    iid, _sid = _talk(conn, tmp_path, monkeypatch, n=3)
    s = _load(conn, f"/issues/{iid}/talk", "보낸 물음이다")
    assert "답-000" in s.text and "비밀명령" not in s.text and "도구가 낸 결과" not in s.text
    s = _load(conn, f"/issues/{iid}/talk", "도구가 낸 결과")            # 도구 줄에서 골랐다 — 고른 글만 가고, 없는 말은 아니다
    assert "답-000" in s.text and "도구가 낸 결과" not in s.text and not s.missing


def test_결정_카드의_글은_고른_글로만(conn, tmp_path, monkeypatch):
    iid, _sid = _talk(conn, tmp_path, monkeypatch, n=3)
    tk.log(conn, iid, 20, "기록 줄에만 있는 말")
    s = _load(conn, f"/issues/{iid}/talk", "기록 줄에만 있는 말")
    assert not s.missing and "기록 줄에만" not in s.text and "무엇으로 돌릴지" in s.text and "답-000" not in s.text


def test_고른_글이_없으면_마지막_줄들(conn, tmp_path, monkeypatch):
    iid, _sid = _talk(conn, tmp_path, monkeypatch)
    s = _load(conn, f"/issues/{iid}/talk")
    assert "답-059" in s.text and "답-040" in s.text and "답-039" not in s.text and not s.missing
    assert "고른 글" not in _items(s) and _items(s)["대화"] == "마지막 20줄"


def test_옛_회차에서_고른_말은_그_회차의_줄(conn, tmp_path, monkeypatch):
    iid, _sid = _talk(conn, tmp_path, monkeypatch, n=3)
    sid2, _bg = tk.session(conn, iid, 200, n=2)
    tk.transcript(tmp_path, monkeypatch, sid2, [td.turn_user("둘째 발사문", "p9", ts=tk.z(201)),
                                                td.answer("새 회차도 OpenCode 를 말한다", ts=tk.z(205))])
    s = _load(conn, f"/issues/{iid}/talk", "OpenCode", "답-001 이고 ", " 를 쓴다")
    assert "답-000" in s.text and "새 회차도" not in s.text
    assert "새 회차도" in _load(conn, f"/issues/{iid}/talk", "OpenCode", "새 회차도 ", " 를 말한다").text


def test_대화의_없는_말은_missing(conn, tmp_path, monkeypatch):
    iid, _sid = _talk(conn, tmp_path, monkeypatch, n=3)
    assert _load(conn, f"/issues/{iid}/talk", "어디에도 없는 말").missing


def test_긴_대화를_자르면_몇_줄이라고_말하지_않는다(conn, tmp_path, monkeypatch):
    iid, sid = _talk(conn, tmp_path, monkeypatch, n=3)
    tk.transcript(tmp_path, monkeypatch, sid, [td.answer(f"답-{i} " + "가" * 900, ts=tk.z(10 + i)) for i in range(30)])
    s = _load(conn, f"/issues/{iid}/talk", "답-15", scope="near")
    assert s.part and "답-15 " in s.text and "답-3 " not in s.text and len(s.text) <= 2 * herask.NEAR + 5
    assert "대화" not in _items(s) and _items(s)["고른 자리 앞뒤"] == f"#{iid} 이슈 글과 앞뒤 대화 가운데 {len(s.text):,}자"


def test_팀으로_올린_이슈의_옛_번호도_같은_글(conn, tmp_path, monkeypatch):
    old, sid = _talk(conn, tmp_path, monkeypatch, n=3)
    new = tracker.create(conn, "구동기 고르기", body="팀에서 이어 간다", size="S")
    row = conn.execute("SELECT * FROM issue_session WHERE issue_id=?", (old,)).fetchone()
    conn.execute("INSERT INTO issue_session(issue_id, tmux, claude_sid, created, bg_id, origin) VALUES(?,?,?,?,?,'promote')",
                 (new, row["tmux"], sid, row["created"], row["bg_id"]))
    conn.execute(migrate.MAP_SCHEMA)
    conn.commit()
    migrate.seal_one(conn, old, new, f"/issues/{new}")
    a, b = (hs.identity(conn, f"/issues/{n}/talk") for n in (old, new))
    assert set(a[2]) == set(b[2]) == {f"talk:{old}", f"talk:{new}"} and b[1] == f"talk:{new}"
    s = _load(conn, f"/issues/{new}/talk", "보낸 물음이다")
    assert "답-000" in s.text and "팀에서 이어 간다" in s.text


def test_화면이_막는_이슈는_여기서도_막는다(conn, tmp_path, monkeypatch):
    """화면이 가리는 것은 셋이다 — 없는 이슈, 이 이슈 실이 아닌 `?session=`, 다른 이슈와 나눈 세션의 대화(그 실을 짚어 열 때만 보인다)."""
    iid, sid = _talk(conn, tmp_path, monkeypatch, n=3)
    assert _why(conn, f"/issues/{iid}/talk?session=deadbeef") == "gone"
    other = tracker.create(conn, "남의 이슈", size="S")
    row = conn.execute("SELECT * FROM issue_session WHERE issue_id=?", (iid,)).fetchone()
    conn.execute("INSERT INTO issue_session(issue_id, tmux, claude_sid, created, bg_id, origin) VALUES(?,?,?,?,?,'commit')",
                 (other, "", sid, row["created"], row["bg_id"]))
    conn.commit()
    s = _load(conn, f"/issues/{other}/talk", "답-001")
    assert s.missing and "답-000" not in s.text
    s = _load(conn, f"/issues/{other}/talk?session={row['bg_id']}", "답-001")
    assert not s.missing and "답-000" in s.text and s.url.endswith(f"?session={row['bg_id']}")


# ── 결과 리포트 ─────────────────────────────────────────────────────────────

def _report(conn):
    iid = tracker.create(conn, "리포트 이슈", size="S")
    html = ("<!doctype html><html><head><title>머리 제목</title><style>.a{color:red}</style></head><body><h1>무엇을 했나</h1>"
            "<p>첫 문단은 <b>굵은</b> 말이다 &amp; 끝.</p><script>var 나쁜 = 1</script>"
            '<img alt="그림 설명" src="data:image/png;base64,QUJDRA=="><table><tr><td>칸 하나</td><td>칸 둘</td></tr></table>'
            "<!-- 숨은 주석 --><pre>a\n  b</pre></body></html>")
    return iid, issue_report.save(conn, iid, "판 하나 결과", html.encode())


def test_리포트는_글만(conn):
    iid, rid = _report(conn)
    s = _load(conn, f"/issues/{iid}/report/{rid}", "문단은 굵은 말이다 & 끝. 칸 하나 칸 둘")
    assert (s.face, s.key, s.here, s.name, s.label) == ("report", f"report:{iid}:{rid}", "이 리포트", "리포트 전체", "판 하나 결과")
    for bad in ("나쁜", "color:red", "base64", "QUJD", "그림 설명", "숨은 주석", "<b>"):
        assert bad not in s.text
    assert "무엇을 했나" in s.text and "a\n  b" in s.text and not s.missing
    assert hs.identity(conn, f"/issues/{iid}/report/{rid}") == ("report", s.key, [s.key], "판 하나 결과")


def test_글이_든_저장소(conn, docs, monkeypatch):
    """옮긴 새 대화의 폴더(이슈 #20636) — 파일과 문서는 그 저장소, 이슈 대화와 리포트는 그 이슈의 저장소, 모르면 빈 글이다."""
    iid, rid = _report(conn)
    talk, report = f"/issues/{iid}/talk", f"/issues/{iid}/report/{rid}"
    assert hs.repo_of(conn, "/code/edge/feat/blob/docs/r.md?wt=1") == hs.repo_of(conn, "/docs/console/r.md") == "edge"
    assert [hs.repo_of(conn, u) for u in (talk, report)] == ["", ""]          # 저장소를 안 정한 이슈
    for key in ("claude", "none"):
        tracker.update(conn, iid, tags=f"repo:{key}")
        assert [hs.repo_of(conn, u) for u in (talk, report)] == [key, key]
    for url in ("/code/nope/main/blob/a.md", "/issues/99999999/talk", "/settings", ""):
        assert hs.repo_of(conn, url) == ""
    monkeypatch.setattr(config, "SELF_REPO", ("", ""), raising=False)
    assert hs.repo_of(conn, "/docs/console/r.md") == ""                       # 관제소가 든 저장소를 모른다


def test_없는_이슈와_리포트는_gone(conn):
    iid, rid = _report(conn)
    other = tracker.create(conn, "다른 이슈", size="S")
    for url in ("/issues/99999999/talk", f"/issues/{iid}/report/{rid + 500}", f"/issues/{other}/report/{rid}"):
        assert _why(conn, url) == "gone"
        with pytest.raises(hs.SrcError):
            hs.identity(conn, url)
    os.remove(issue_report.path_for(iid, rid))
    assert _why(conn, f"/issues/{iid}/report/{rid}") == "gone"


# ── 고른 글의 자리 ──────────────────────────────────────────────────────────

def test_같은_말이_여럿이면_앞뒤로_짚는다():
    text = "".join(f"{i} 번째 줄에 구동기 를 적는다 끝{i}\n" for i in range(50))
    at = hs.locate(text, "구동기", "31 번째 줄에 ", " 를 적는다 끝31 32 번째")
    assert at == text.index("구동기", text.index("\n31 번째"))
    # 앞뒤에 줄 번호가 섞여 들어와도 더 많이 겹치는 자리를 고른다
    at = hs.locate("a = 1\nreturn None\nb = 2\nccc()\nreturn None\nddd()\n", "return None", "4 ccc() 5 ", " 6 ddd()")
    assert at == 30


def test_줄_번호와_접힌_공백을_넘어_찾는다():
    text = "def f():\n    x = 1\n\n    return  x\n"
    assert hs.locate(text, "x = 1 return x", "", "") == text.index("x = 1")


def test_렌더된_md_에서_고른_글을_원문에서_찾는다():
    md = ("# 첫 **머리**\n\n- `bwrap` 은 [상자](https://example.com/a_b) 다\n- 둘째 **굵은 말** 이다\n\n1. 하나\n2. 둘\n\n"
          "| 이름 | 값 |\n|---|:-:|\n| `키` | 셋 |\n\n> 인용 줄\n\n```py\ncode * 2\n```\n끝줄\n")
    for quote, head in (("첫 머리", "첫"), ("bwrap 은 상자 다 둘째 굵은 말", "bwrap"), ("하나 둘 이름 값 키 셋", "하나"),
                        ("인용 줄 code * 2 끝줄", "인용"), ("이름\t값\n키\t셋", "이름")):
        assert hs.locate(md, quote, "", "") == md.index(head), quote


def test_그대로인_자리가_꾸밈을_뺀_자리보다_먼저():
    assert hs.locate("ab 그리고 a*b", "a*b", "", "") == 7
    assert hs.locate("표시는 | 하나", "|", "", "") == 4


def test_없는_말은_missing(conn, repo):
    assert hs.locate("가나다", "라", "", "") == -1 and hs.locate("가나다", " \n", "", "") == -1
    s = _load(conn, "/code/edge/main/blob/docs/r.md", "없는 말")
    assert s.missing and s.text == MD
    assert not _load(conn, "/code/edge/main/blob/docs/r.md", "").missing         # 고른 글 없이 물었다


def _long(base, name, n):
    text = "".join(f"줄 {i:06d} 되풀이\n" for i in range(n))
    _commit(base, "long", **{name: text})
    return text


def test_둘레만이면_앞뒤_3000자(conn, repo):
    text = _long(repo[0], "long.txt", 2000)
    s = _load(conn, "/code/edge/main/blob/long.txt", "되풀이", "줄 001000 ", " 줄 001001", scope="near")
    assert s.part and "줄 001000 되풀이" in s.text and s.full_len == len(text)
    i = s.text.index("줄 001000 되풀이")
    assert 1500 <= i <= herask.NEAR and 1500 <= len(s.text) - i <= herask.NEAR + 20
    assert "파일 전체" not in _items(s) and s.name == "고른 자리 앞뒤"
    assert not _load(conn, "/code/edge/main/blob/docs/r.md", "첫 줄", scope="near").part


def test_긴_글은_고른_자리가_든다(conn, repo):
    text = _long(repo[0], "long.txt", 20000)
    s = _load(conn, "/code/edge/main/blob/long.txt", "되풀이", "줄 019000 ", " 줄 019001")
    assert s.part and len(s.text) <= herask.MAX_TEXT < len(text)
    assert "줄 019000 되풀이" in s.text and "줄 000100" not in s.text


# ── 사내 이름 ───────────────────────────────────────────────────────────────

def test_사내_이름은_두_자_이상이고_겹치지_않는다(conn, tmp_path, monkeypatch):
    listed = tmp_path / "names.txt"
    listed.write_text("가상고객\n# 주석\n가\n가상고객\n")
    monkeypatch.setenv("WATCHDOG_CUSTOMER_NAMES", str(listed))
    for key, name in (("p1", "가상 프로젝트"), ("p2", "가상고객")):
        conn.execute("INSERT INTO project(key, name, created, updated) VALUES(?,?,'','')", (key, name))
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "path", str(tmp_path / "GasangRepo"))
    got = hs.names(conn)
    assert {"가상 프로젝트", "가상고객", "GasangRepo"} <= set(got)
    assert "가" not in got and len({x.casefold() for x in got}) == len(got) and all(len(x) >= 2 for x in got)
