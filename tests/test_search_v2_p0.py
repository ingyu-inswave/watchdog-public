"""통합검색 v2 0단계 응급 수리(이슈 #1381) — 설계 `specs/2026-10-30-console-search-everywhere-v2-design.md`
8절 0단계 ①~⑥ 과 B3·B19·B24 의 그물."""
import os
import subprocess
import threading
import time

import codecache
import config
import issue_report
import search
import searchq
import symbols
import tracker
from helpers import LiveConsole, sync_index


# ── ① 바이트 → 문자 위치: 줄당 한 번 디코딩 ─────────────────────────────────────

def test_char_spans_with_korean_and_several_matches():
    """한글이 앞에 선 줄에서 매치가 여럿이어도 문자 위치가 맞는다 — 누적 변환이 앞 매치의
    끝을 다음 매치의 출발점으로 쓰기 때문에 한 번 어긋나면 뒤가 줄줄이 어긋난다."""
    text = "가나다 foo 라마바사 foo 끝 foo"
    b = text.encode("utf-8")
    subs, at = [], 0
    for _ in range(3):
        i = b.index(b"foo", at)
        subs.append({"start": i, "end": i + 3})
        at = i + 3
    spans = codecache._char_spans(b, subs)
    assert [text[s:e] for s, e in spans] == ["foo", "foo", "foo"]
    assert spans == tuple((i, i + 3) for i in (4, 13, 19))


def test_grep_dir_spans_match_text_on_korean_lines(tmp_path):
    (tmp_path / "a.txt").write_text("주석 ClusterSse 이고 다시 ClusterSse\n", encoding="utf-8")
    res = codecache.grep_dir(str(tmp_path), "ClusterSse")
    (_p, _n, text, spans), = res.hits
    assert [text[s:e] for s, e in spans] == ["ClusterSse", "ClusterSse"]


# ── ⑤⑥ 관제소 쪽 정규화 ─────────────────────────────────────────────────────────

def test_compat_jamo_survive_nfkc():
    """NFKC 는 `ㅇㄷㅍ` 를 첫소리 결합 자모로 바꿔 원문과 영영 안 맞게 만든다 — 관제소 쪽은 뺀다."""
    assert searchq.normalize_console("ㅇㄷㅍ") == "ㅇㄷㅍ"
    assert searchq.console_terms("ㅎwtopmanager") == ["ㅎwtopmanager"]
    assert searchq.normalize_console("Ｆｏｏ ＢＡＲ") == "foo bar"      # 전각은 여전히 접힌다
    c = tracker.connect()
    iid = tracker.create(c, "ㅇㄷㅍ 로 친 메모", size="S")
    c.close()
    sync_index(["tracker"])
    assert [h["href"] for h in search.search_all("ㅇㄷㅍ")["이슈"]] == [f"/issues/{iid}"]


def test_mangru_normalization_is_unchanged():
    """mangru 가 import 하는 세 이름은 이름·동작·LRU 그대로다(설계 8절 0단계 ⑤⑥)."""
    assert searchq.normalize_search("issue_log") == "issue log"
    assert searchq.parse_search_terms("kit-roundtrip.mp4") == ["kit", "roundtrip", "mp4"]
    assert hasattr(searchq._normalize_search, "cache_info")


def test_identifier_is_one_term_in_issue_and_log_branches():
    """`issue_log` 는 한 항이고 질의와 필드가 같은 정규화를 쓴다 — 질의에만 걸면 필드가
    `issue log` 로 쪼개져 이슈·로그 갈래에서 0건이 된다."""
    assert search.terms("issue_log") == ["issue_log"]
    assert search.terms("kit-roundtrip.mp4") == ["kit-roundtrip.mp4"]
    c = tracker.connect()
    iid = tracker.create(c, "issue_log 표 정리", size="S")
    other = tracker.create(c, "로그 판", size="S")
    spaced = tracker.create(c, "issue log 는 띄어 쓴 말", size="S")
    tracker.add_log(c, other, "issue_log 의 rowid 고수위를 키로 쓴다")
    c.close()
    sync_index(["tracker"])
    found = search.search_all("issue_log")
    assert [h["href"] for h in found["이슈"]] == [f"/issues/{iid}"]
    assert f"/issues/{spaced}" not in [h["href"] for h in found["이슈"]]
    assert [h["href"] for h in found["결정 로그"]] == [f"/issues/{other}"]
    assert "issue_log" in found["결정 로그"][0]["detail"]


def test_underscores_alone_do_not_return_every_underscore_row():
    """`%` 그물(`test_like_wildcards_do_not_leak`)의 짝 — `_`·`__` 가 밑줄 든 행 전부를 내면 사고다."""
    c = tracker.connect()
    for i in range(3):
        tracker.create(c, f"snake_case_{i} 이름", size="S")
    c.close()
    sync_index(["tracker"])
    for q in ("_", "__", "-", "./"):
        assert search.terms(q) == [], q
        assert all(v == [] for v in search.search_all(q).values()), q
    assert search.terms("%") == []                     # `%` 부분은 그대로
    assert len(search.search_all("snake_case")["이슈"]) == 3


# ── ② 미리 정규화한 말뭉치 — 1단계(이슈 #1382)가 본문 색인으로 바꿨다. 「원천 그대로면 다시 안 읽는다」·
# 「updated 를 안 올리는 고침도 본다」 는 `tests/test_indexer.py` 의 `test_unchanged_signature_skips_reading_rows`·
# `test_edit_without_updated_bump_is_reindexed` 가 잇는다.

# ── ③ 코드 원천: 조상 스냅샷 고르기·기준 표시·latest-develop ──────────────────────

def _git(path, *args):
    return subprocess.run(["git", "-C", str(path), *args], check=True, capture_output=True,
                          text=True).stdout.strip()


def _edge_repo(tmp_path, monkeypatch):
    """main 에 커밋 셋(c1→c2→c3)과 곁가지 x. 스냅샷은 c1·c2·x — x 는 조상이 아니다."""
    repo = tmp_path / "edge"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "t")
    shas = []
    for i in range(3):
        (repo / "Foo.java").write_text(f"class Foo {{ int v = {i}; }}\n", encoding="utf-8")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-q", "-m", f"c{i + 1}")
        shas.append(_git(repo, "rev-parse", "HEAD"))
    _git(repo, "checkout", "-q", "-b", "side", shas[0])
    (repo / "Side.java").write_text("class Side {}\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "x")
    side = _git(repo, "rev-parse", "HEAD")
    _git(repo, "checkout", "-q", "main")
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "path", str(repo))
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "base", "main")
    root = os.path.join(config.CODE_CACHE_ROOT, "edge")
    now = time.time()
    # mtime 은 일부러 c1 을 가장 새것으로 — 고르기가 mtime 을 보면 c1 이 뽑힌다.
    for sha, age in ((shas[0], 0), (shas[1], 500), (side, 100)):
        d = os.path.join(root, sha)
        os.makedirs(d)
        open(os.path.join(d, codecache.FILES_NAME), "w").close()
        with open(os.path.join(d, symbols.SYMBOLS_NAME), "w", encoding="utf-8") as f:
            f.write(f"Foo\x1fT\x1fFoo.java\x1f1\nSnap{sha[:4]}\x1fT\x1fFoo.java\x1f1\n")
        os.utime(d, (now - age, now - age))
    return repo, shas, side


def test_name_tabs_use_the_closest_ancestor_snapshot_not_mtime(tmp_path, monkeypatch):
    repo, (c1, c2, c3), side = _edge_repo(tmp_path, monkeypatch)
    loaded = []
    monkeypatch.setattr(codecache, "load", lambda *a, **kw: loaded.append(a))
    got = search.find_all(searchq.parse("Foo"), "type")
    assert got["type"], got
    row = got["type"][0]
    assert row["href"].startswith(f"/code/edge/{c2}/blob/Foo.java")   # 고른 판 sha 의 그 줄
    note = f"기준 SHA {c2[:7]}, 1커밋 뒤"
    assert got["asof"]["type"] == note and row["detail"].endswith(note)
    assert loaded == [], "스냅샷을 고르며 codecache.load 를 불렀다(utime)"
    html = search.render_hits("Foo", "type")
    assert note in html
    # develop 과 같은 판이 생기면 낡지 않았다 — 기준 표시도, sha 링크도 없다.
    d = os.path.join(config.CODE_CACHE_ROOT, "edge", c3)
    os.makedirs(d)
    open(os.path.join(d, codecache.FILES_NAME), "w").close()
    with open(os.path.join(d, symbols.SYMBOLS_NAME), "w", encoding="utf-8") as f:
        f.write("Foo\x1fT\x1fFoo.java\x1f1\n")
    fresh = search.find_all(searchq.parse("Foo"), "type")
    assert fresh["asof"] == {} and fresh["type"][0]["href"].startswith("/code/edge/main/blob/")


def test_no_ancestor_snapshot_says_so(tmp_path, monkeypatch):
    repo, (c1, c2, c3), side = _edge_repo(tmp_path, monkeypatch)
    import shutil
    for sha in (c1, c2):
        shutil.rmtree(os.path.join(config.CODE_CACHE_ROOT, "edge", sha))
    got = search.find_all(searchq.parse("Foo"), "all")
    assert got["type"] == [] and got["notice"]["type"] == search.NO_ANCESTOR_NOTICE
    assert search.NO_ANCESTOR_NOTICE in search.render_hits("Foo", "all")


def test_file_tab_reads_develop_ls_tree(tmp_path, monkeypatch):
    repo, shas, side = _edge_repo(tmp_path, monkeypatch)
    got = search.find_all(searchq.parse("/Foo.java"), "all")
    assert [h["detail"] for h in got["file"]] == ["Foo.java"]
    assert search.find_all(searchq.parse("/Side.java"), "all")["file"] == []   # 곁가지 파일은 없다


def test_text_tab_reads_latest_develop_and_says_when_it_is_missing(tmp_path, monkeypatch):
    repo, shas, side = _edge_repo(tmp_path, monkeypatch)
    got = search.find_all(searchq.parse("int v"), "text")
    assert got["text"] == [] and got["notice"]["text"].startswith(search._NO_LATEST)
    assert search._NO_LATEST in search.render_hits("int v", "text")
    monkeypatch.setattr(config, "CODE_LATEST_WORKTREE", str(repo))
    got = search.find_all(searchq.parse("int v"), "text")
    assert [h["title"] for h in got["text"]] == ["Foo.java:1"] and "text" not in got["notice"]



# ── 1단계(이슈 #1382 T4): 색인기가 지은 심볼 · 무시 규칙에 가린 추적 파일 ────────────────

def _sync_symbols():
    from helpers import sync_index
    res = sync_index(["symbols"])
    assert res["sources"]["symbols"]["error"] is None, res


def test_name_tab_uses_indexer_symbols_at_develop_without_stale_note(tmp_path, monkeypatch):
    """색인기가 develop 팁에서 지은 심볼이 있으면 이름 탭의 기준이 develop 과 같다 —
    「N커밋 뒤」 가 없다(설계 8절 1단계 「심볼 탭의 기준 SHA 가 develop 과 같아진다」)."""
    repo, (c1, c2, c3), side = _edge_repo(tmp_path, monkeypatch)
    monkeypatch.setattr(config, "CODE_LATEST_WORKTREE", str(repo))
    before = search.find_all(searchq.parse("Foo"), "type")
    assert before["asof"]["type"] == f"기준 SHA {c2[:7]}, 1커밋 뒤"
    _sync_symbols()
    loaded = []
    monkeypatch.setattr(codecache, "load", lambda *a, **kw: loaded.append(a))
    got = search.find_all(searchq.parse("Foo"), "type")
    assert got["asof"] == {} and "type" not in got["notice"]
    assert got["type"][0]["href"].startswith("/code/edge/main/blob/Foo.java")
    assert search.find_all(searchq.parse("Snap"), "type")["type"] == []    # 스냅샷 쪽 색인이 아니다
    assert loaded == []


def test_name_tab_still_picks_closest_ancestor_among_both_kinds(tmp_path, monkeypatch):
    """두 종류(code-cache 스냅샷 · 색인기 산출물)를 한 후보 줄에 놓고 조상·뒤처진 수 최소로 고른다."""
    repo, (c1, c2, c3), side = _edge_repo(tmp_path, monkeypatch)
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "base", c1)
    _sync_symbols()                                   # 색인기 산출물은 c1(develop 이 c1 이던 때 — 지금은 2커밋 뒤)
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "base", "main")
    got = search.find_all(searchq.parse("Snap"), "type")
    assert [h["title"] for h in got["type"]] == [f"Snap{c2[:4]}"]            # c2 스냅샷이 더 가깝다
    assert got["asof"]["type"] == f"기준 SHA {c2[:7]}, 1커밋 뒤"
    import shutil
    shutil.rmtree(os.path.join(config.CODE_CACHE_ROOT, "edge", c2))
    got = search.find_all(searchq.parse("Foo"), "type")
    assert got["asof"]["type"] == f"기준 SHA {c1[:7]}, 2커밋 뒤"            # c1 — 둘 다 있는 sha
    _sync_symbols()                                   # 색인기가 지금 develop(c3)을 지었다
    got = search.find_all(searchq.parse("Foo"), "type")
    assert got["asof"] == {} and got["type"][0]["href"].startswith("/code/edge/main/blob/")
    assert search.find_all(searchq.parse("Snap"), "type")["type"] == []


def test_text_tab_finds_tracked_but_ignored_files(tmp_path, monkeypatch):
    """0단계가 남긴 것 ① — rg 는 `.gitignore` 를 따라 추적 파일도 건너뛴다. 첫 rg 가 상한 밑으로 끝나면
    `git ls-files -ci --exclude-standard` 목록을 한 번 더 훑는다. 그 둘째 훑기도 늘 빼는 자리와 사용자
    좁힘을 지킨다(rg 는 이름으로 준 파일에는 `-g` 를 걸지 않는다)."""
    repo, shas, side = _edge_repo(tmp_path, monkeypatch)
    (repo / ".gitignore").write_text("Hidden.java\nhid/\nagent-win/\n", encoding="utf-8")
    (repo / "Hidden.java").write_text("class Hidden { int gatedneedle; }\n", encoding="utf-8")
    (repo / "hid").mkdir()
    (repo / "hid" / "page.xml").write_text("<x>gatedneedle</x>\n", encoding="utf-8")
    (repo / "agent-win").mkdir()
    (repo / "agent-win" / "A.cs").write_text("// gatedneedle\n", encoding="utf-8")
    (repo / "Plain.java").write_text("class Plain { int gatedneedle; }\n", encoding="utf-8")
    _git(repo, "add", "-f", ".gitignore", "Hidden.java", "hid/page.xml", "agent-win/A.cs", "Plain.java")
    _git(repo, "commit", "-q", "-m", "ignored but tracked")
    monkeypatch.setattr(config, "CODE_LATEST_WORKTREE", str(repo))
    runs = []
    real = codecache.tracked_ignored
    monkeypatch.setattr(codecache, "tracked_ignored",
                        lambda root, head: runs.append(head) or real(root, head))
    got = search.find_all(searchq.parse("gatedneedle"), "text")
    titles = sorted(h["title"] for h in got["text"])
    assert titles == ["Hidden.java:1", "Plain.java:1", "hid/page.xml:1"]     # agent-win 은 늘 뺀다
    only_java = search.find_all(searchq.parse("gatedneedle"), "text",
                                dict(search.code_opts(), globs=["*.java"]))
    assert sorted(h["title"] for h in only_java["text"]) == ["Hidden.java:1", "Plain.java:1"]
    code = search._code("gatedneedle", 10)
    assert sorted(h["title"] for h in code) == ["Hidden.java:1", "Plain.java:1", "hid/page.xml:1"]
    # 목록은 워크트리 HEAD 로 메모한다 — 질의마다 git 을 띄우지 않는다
    assert codecache.tracked_ignored(str(repo), runs[0]) == ("Hidden.java", "agent-win/A.cs",
                                                              "hid/page.xml")
    calls = []
    real_run = codecache.gitlog._run
    monkeypatch.setattr(codecache.gitlog, "_run", lambda *a, **kw: calls.append(a) or real_run(*a, **kw))
    search.find_all(searchq.parse("gatedneedle"), "text")
    assert not any("ls-files" in a for a in calls)


def test_ignored_files_share_the_cap_with_the_first_pass(tmp_path, monkeypatch):
    # 이슈 #1435 D1: 추적·무시 파일은 따로 도는 둘째 훑기가 아니라 같은 단계 1 rg 의 대상이다 — 「상한에 닿으면 둘째
    # 훑기를 건넌다」 대신 둘이 한 상한 안에서 등급·경로 차례로 겨룬다.
    repo, shas, side = _edge_repo(tmp_path, monkeypatch)
    (repo / ".gitignore").write_text("Hidden.java\n", encoding="utf-8")
    (repo / "Hidden.java").write_text("class Hidden {}\n", encoding="utf-8")
    _git(repo, "add", "-f", ".gitignore", "Hidden.java")
    _git(repo, "commit", "-q", "-m", "ignored but tracked")
    monkeypatch.setattr(config, "CODE_LATEST_WORKTREE", str(repo))
    got = search._code("class", 1)
    assert [h["title"] for h in got] == ["Foo.java:1"]
    assert sorted(h["title"] for h in search._code("class", 5)) == ["Foo.java:1", "Hidden.java:1"]

# ── ④ 낡은 요청 끊기 ─────────────────────────────────────────────────────────────

def test_newer_gen_cancels_the_older_request():
    a1 = search.cancel_begin("tabA", 1)
    b1 = search.cancel_begin("tabB", 1)
    a2 = search.cancel_begin("tabA", 2)
    assert a1.is_set() and not a2.is_set() and not b1.is_set()
    late = search.cancel_begin("tabA", 1)              # 늦게 도착한 옛 요청
    assert late.is_set()
    assert search.cancel_begin("bad id!", 3) is None and search.cancel_begin("tabC", "x") is None


def test_grep_dir_kills_a_silent_rg_within_100ms(tmp_path):
    """매치도 출력도 없는 rg(쓰는 쪽 없는 FIFO 에서 막힌다)도 바깥 취소 뒤 100ms 안에 죽는다."""
    fifo = tmp_path / "pipe"
    os.mkfifo(fifo)
    ev = threading.Event()
    out = {}

    def run():
        out["res"] = codecache.grep_dir(str(tmp_path), "needle", files=["pipe"], cancel=ev)
        out["at"] = time.monotonic()

    t = threading.Thread(target=run)
    t.start()
    time.sleep(0.3)
    assert t.is_alive(), "rg 가 FIFO 에서 막히지 않았다 — 시험 전제가 깨졌다"
    set_at = time.monotonic()
    ev.set()
    t.join(2)
    assert not t.is_alive()
    assert out["res"].cancelled
    assert out["at"] - set_at < 0.1, out["at"] - set_at


def test_route_returns_204_for_the_pushed_out_request(monkeypatch):
    """같은 cid 의 더 새 gen 이 오면 앞 요청은 갈래 사이에서 멈추고 204 로 빈다."""
    entered, first = threading.Event(), [True]

    def slow_console(query, limit):
        if first[0]:
            first[0] = False
            entered.set()
            t0 = time.monotonic()
            while time.monotonic() - t0 < 5:
                search._check_cancel()
                time.sleep(0.005)
        return []

    monkeypatch.setattr(search, "_console_hits", slow_console)
    monkeypatch.setattr(search, "_talk_hits", lambda query, limit: ([], None))
    got = {}
    with LiveConsole() as c:
        def older():
            t0 = time.monotonic()
            got["old"] = c.get_raw("/search/hits?q=abc&tab=all&cid=t1&gen=1")[0]
            got["old_s"] = time.monotonic() - t0
        th = threading.Thread(target=older)
        th.start()
        assert entered.wait(5)
        code, _h = c.get("/search/hits?q=abcd&tab=all&cid=t1&gen=2")
        th.join(5)
    assert code == 200
    assert got["old"] == 204 and got["old_s"] < 5


# ── B24 번호 꼴의 빠른 조각 ──────────────────────────────────────────────────────

def test_jump_only_fragment_skips_find_all(monkeypatch):
    c = tracker.connect()
    tracker.create(c, "첫 이슈", size="S")
    c.close()
    monkeypatch.setattr(search, "find_all", lambda *a, **kw: (_ for _ in ()).throw(
        AssertionError("빠른 조각이 갈래를 돌았다")))
    frag = search.render_hits("#1", "all", jump_only=True)
    assert frag.startswith('<div id="hits" data-go="/issues/1" data-partial="1">')
    assert 'id="jump"' in frag
    with LiveConsole() as lc:
        code, h = lc.get("/search/hits?q=%231&tab=all&jump=1")
    assert code == 200 and 'id="jump"' in h and 'data-partial="1"' in h
    assert search.render_hits("hello", "all", jump_only=True) == '<div id="hits" data-partial="1"></div>'


def test_search_page_carries_the_jump_patterns():
    import json
    import jump
    import re
    page = search.render_page("")
    m = re.search(r'data-jump="([^"]*)"', page)
    from html import unescape
    pats = json.loads(unescape(m.group(1)))
    assert pats == [src for _k, src, _l in jump.PATTERNS] + [jump.BARE]


# ── ① 리포트 본문의 base64·data: 잡음 — 1단계는 색인할 때 걷는다(`indexer.clean_text`) ─────────────────

def _report(c, iid, title, body):
    rid = issue_report.save(c, iid, title, body.encode("utf-8"))
    sync_index(["tracker", "reports"])
    return rid


def test_report_skips_base64_and_data_uri_matches():
    b64 = "iVBORw0KGgo" + "A" * 60 + "vlsQ" + "B" * 200
    c = tracker.connect()
    iid = tracker.create(c, "리포트 판", size="S")
    same_line = _report(c, iid, "그림과 글", f'<p><img src="data:image/png;base64,{b64}"> 그리고 vls 설정을 바꿨다</p>')
    only_b64 = _report(c, iid, "그림만", f'<img src="data:image/png;base64,{b64}">')
    later_line = _report(c, iid, "줄이 다른 것",
                         '<img src="data:image/svg+xml,%3Csvg%20vls%3E">\n<p>여기서 vls 를 말한다</p>')
    c.close()
    hits = {h["href"]: h for h in search.search_all("vls")["리포트"]}
    assert f"/issues/{iid}/report/{same_line}" in hits
    assert "vls 설정" in hits[f"/issues/{iid}/report/{same_line}"]["detail"]
    assert f"/issues/{iid}/report/{only_b64}" not in hits
    assert "vls 를 말한다" in hits[f"/issues/{iid}/report/{later_line}"]["detail"]


def test_report_match_inside_a_long_spaceless_json_is_kept():
    """공백 없는 JSON 덩어리(리포트의 파일 목록, 16KB 넘게 이어진다) 속 매치는 사람이 찾는
    글자다 — base64 도 data: 도 아니면 버리지 않는다(2026-10-30 실측 리포트 1269)."""
    blob = ",".join(f"[{i},&quot;File{i}.java&quot;]" for i in range(1500))
    body = f"<pre>{blob},[9,&quot;ClusterSseEmitterService.java&quot;]</pre>"
    assert len(body) > 16384
    c = tracker.connect()
    iid = tracker.create(c, "목록 판", size="S")
    rid = _report(c, iid, "파일 목록", body)
    c.close()
    hits = search.search_all("ClusterSse")["리포트"]
    assert [h["href"] for h in hits] == [f"/issues/{iid}/report/{rid}"]


def test_report_match_after_long_folded_base64_is_found():
    """0단계가 남긴 것 ② — 76열로 접힌 base64 가 200줄 넘게 이어진 뒤의 매치. 옛 꼴은 rg 첫 매치 자리를
    다시 볼 줄 상한(200)에 막혀 놓쳤다. 색인은 접힌 base64 줄을 걷고 나머지를 다 넣는다."""
    line = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mvlsP8DwAGvlsA"
    assert "vls" in line
    folded = "\n".join([line] * 260)
    c = tracker.connect()
    iid = tracker.create(c, "접힌 판", size="S")
    rid = _report(c, iid, "그림 많은 리포트", f"<pre>\n{folded}\n</pre>\n<p>끝에서 vls 설정을 말한다</p>")
    c.close()
    hits = search.search_all("vls")["리포트"]
    assert [h["href"] for h in hits] == [f"/issues/{iid}/report/{rid}"]
    assert "vls 설정" in hits[0]["detail"] and "iVBOR" not in hits[0]["detail"]


# ── 리뷰 반영(이슈 #1381) ───────────────────────────────────────────────────────

def test_file_tab_says_when_ls_tree_fails(tmp_path, monkeypatch):
    repo, shas, side = _edge_repo(tmp_path, monkeypatch)
    monkeypatch.setattr(search, "_develop_files", lambda path, sha: None)
    got = search.find_all(searchq.parse("/Foo.java"), "all")
    assert got["file"] == [] and got["notice"]["file"] == search._NO_FILES


def test_text_rows_link_the_worktree_head_when_it_differs_from_develop(tmp_path, monkeypatch):
    repo, (c1, c2, c3), side = _edge_repo(tmp_path, monkeypatch)
    wt = tmp_path / "latest"
    _git(repo, "worktree", "add", "-q", "--detach", str(wt), c2)
    monkeypatch.setattr(config, "CODE_LATEST_WORKTREE", str(wt))
    got = search.find_all(searchq.parse("int v"), "text")
    row, = got["text"]
    assert row["href"].startswith(f"/code/edge/{c2}/blob/Foo.java")
    assert got["asof"]["text"].startswith(f"기준 SHA {c2[:7]}") and c2[:7] in row["detail"]
