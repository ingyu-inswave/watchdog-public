"""본문 색인기(이슈 #1382 T2) — tracker·리포트·플러그인 원천, 단일 쓰기 잠금, 스키마 판, 스레드, 1회 실행.

계획 `plans/2026-10-30-search-v2-p1-1382.md` T2·결정 3·7·12·13, 설계 4.6 갱신 표의 tracker·리포트 줄,
9.3 팀 범위(본문 몫)."""
import fcntl
import json
import os
import sqlite3
import threading

import pytest

import config
import console
import indexer
import issue_report
import plugin_registry
import state_backup
import textindex
import tracker
from helpers import sync_index


def _docs():
    """`{키: 행 사전}` — 색인 파일을 직접 읽는다(질의 모듈의 순위와 무관하게 칸을 잰다)."""
    conn = sqlite3.connect(textindex.db_path())
    conn.row_factory = sqlite3.Row
    try:
        return {r["key"]: dict(r) for r in conn.execute("SELECT * FROM doc")}
    finally:
        conn.close()


def _state():
    conn = sqlite3.connect(textindex.db_path())
    conn.row_factory = sqlite3.Row
    try:
        return {r["name"]: dict(r) for r in conn.execute("SELECT * FROM source_state")}
    finally:
        conn.close()


def _keys(q, kinds=textindex.CONSOLE_KINDS):
    return [h.key for h in textindex.search(q, kinds=kinds).hits]


def _report(iid, title, body):
    c = tracker.connect()
    try:
        return issue_report.save(c, iid, title, body.encode("utf-8"))
    finally:
        c.close()


def _issue(title="리포트 판", **kw):
    c = tracker.connect()
    try:
        return tracker.create(c, title, size="S", **kw)
    finally:
        c.close()


# ── tracker 원천 ─────────────────────────────────────────────────────────────────

def test_tracker_rows_become_docs():
    c = tracker.connect()
    pid = tracker.project_create(c, "console-hub", "관제소 허브")
    tracker.brief_set(c, pid, "현재: 배치 골격 설계 중", "", "web")
    iid = tracker.create(c, "배치 트리거 붙이기", body="## 할 일\n**목요일** 아침 세션 발사",
                         tags="벼리태그", requester="요청자바늘", size="M")
    tracker.add_log(c, iid, "배치 실행 주기는 10분으로 정했다")
    lid = c.execute("SELECT max(id) FROM issue_log").fetchone()[0]
    c.close()
    res = sync_index()
    assert res["sources"]["tracker"]["error"] is None
    docs = _docs()
    i = docs[f"i:{iid}"]
    assert (i["kind"], i["label"], i["href"]) == ("issue", f"#{iid} 배치 트리거 붙이기", f"/issues/{iid}")
    assert "벼리태그" in i["title"] and "요청자바늘" in i["title"]
    assert i["body"] == "할 일 목요일 아침 세션 발사"          # 마크다운 평문
    assert json.loads(i["meta"]) == {"state": "open"}
    log = docs[f"l:{lid}"]
    assert (log["kind"], log["title"], log["label"], log["href"]) == (
        "log", "", f"#{iid} 배치 트리거 붙이기", f"/issues/{iid}")
    assert "10분" in log["body"]
    p = docs["p:console-hub"]
    assert p["kind"] == "project" and p["href"] == "/projects/console-hub"
    assert "관제소 허브" in p["title"] and "골격 설계" in p["body"]
    assert _keys("벼리태그") == [f"i:{iid}"]
    assert _keys("주기는") == [f"l:{lid}"]
    assert _state()["tracker"]["asof"]


def test_unchanged_signature_skips_reading_rows(monkeypatch):
    iid = _issue("서명 판")
    sync_index(["tracker"])
    calls = []
    real = indexer._tracker_docs
    monkeypatch.setattr(indexer, "_tracker_docs", lambda conn, scope=None: calls.append(1) or real(conn, scope))
    sync_index(["tracker"])
    assert calls == [], "원천이 그대로인데 행을 다시 읽었다"
    assert _state()["tracker"]["error"] is None
    c = tracker.connect()
    tracker.add_log(c, iid, "새바늘 로그")
    c.close()
    sync_index(["tracker"])
    assert calls == [1]
    assert len(_keys("새바늘")) == 1


def test_edit_without_updated_bump_is_reindexed():
    """태그 붙이기는 `updated` 를 안 올린다 — 원천 서명이 파일 서명을 함께 봐야 놓치지 않는다
    (0단계 `test_corpus_sees_an_edit_that_does_not_bump_updated` 의 이어받음)."""
    iid = _issue("태그 판")
    sync_index(["tracker"])
    assert _keys("붙인태그") == []
    c = tracker.connect()
    c.execute("UPDATE issue SET tags='붙인태그' WHERE id=?", (iid,))
    c.commit()
    c.close()
    sync_index(["tracker"])
    assert _keys("붙인태그") == [f"i:{iid}"]


def test_open_close_without_writes_skips_the_tracker_rescan(monkeypatch):
    """화면 요청마다 `tracker.connect()` 가 열고 닫는다 — 쓰기가 없는 열고 닫기는 WAL 파일을 지웠다 새로 만들어
    파일 서명을 바꿨다(리뷰 지적 1, 회차마다 1.7만 행 다시 읽기). 판정은 `PRAGMA data_version` 이라 쓰기가 없으면
    행을 읽지 않는다."""
    _issue("열고 닫기 판")
    sync_index(["tracker"])
    calls = []
    real = indexer._tracker_docs
    monkeypatch.setattr(indexer, "_tracker_docs", lambda conn, scope=None: calls.append(1) or real(conn, scope))
    for _ in range(3):
        tracker.connect().close()
        res = sync_index(["tracker"])
        assert res["sources"]["tracker"]["skipped"] is True
    assert calls == [], "쓰기 없는 열고 닫기에 행을 다시 읽었다"


def test_log_only_edit_is_reindexed():
    """로그 글 고치기는 이슈의 `updated` 도 표 집계도 안 바꾼다 — 그래도 다시 읽고 색인에 반영한다."""
    iid = _issue("로그 고침 판")
    c = tracker.connect()
    tracker.add_log(c, iid, "고치기전바늘 로그")
    lid = c.execute("SELECT max(id) FROM issue_log").fetchone()[0]
    c.close()
    sync_index(["tracker"])
    assert _keys("고치기전바늘") == [f"l:{lid}"]
    c = tracker.connect()
    c.execute("UPDATE issue_log SET text='고친뒤바늘 로그' WHERE id=?", (lid,))
    c.commit()
    c.close()
    res = sync_index(["tracker"])
    assert res["sources"]["tracker"]["skipped"] is False
    assert _keys("고친뒤바늘") == [f"l:{lid}"] and _keys("고치기전바늘") == []


def test_commit_from_another_process_is_seen():
    """색인기 스레드의 오래 사는 연결이 다른 프로세스(세션의 CLI)의 커밋을 본다."""
    import subprocess
    import sys
    iid = _issue("다른 프로세스 판")
    sync_index(["tracker"])
    assert sync_index(["tracker"])["sources"]["tracker"]["skipped"] is True
    code = ("import sqlite3, sys; c = sqlite3.connect(sys.argv[1]);"
            " c.execute(\"UPDATE issue SET tags='딴프로세스태그' WHERE id=?\", (int(sys.argv[2]),));"
            " c.commit(); c.close()")
    subprocess.run([sys.executable, "-c", code, tracker.DB_PATH, str(iid)], check=True)
    res = sync_index(["tracker"])
    assert res["sources"]["tracker"]["skipped"] is False
    assert _keys("딴프로세스태그") == [f"i:{iid}"]


def test_a_fresh_runner_rescans_and_the_thread_then_skips_again():
    """`indexer.py once` 는 새 프로세스다 — 새 연결의 `data_version` 은 견줄 값이 아니라 늘 다시 읽는다(행 서명이
    같으면 쓰지 않는다). 그 뒤 스레드는 원천 서명이 자기 것이 아니라 한 번 다시 읽고, 그다음부터 다시 건넌다."""
    iid = _issue("백업 판")
    sync_index(["tracker"])
    got = {}

    def other():                                   # 다른 스레드 = 오래 사는 연결이 없는 새 실행
        c = tracker.connect()
        c.execute("UPDATE issue SET tags='백업이본태그' WHERE id=?", (iid,))
        c.commit()
        c.close()
        got["res"] = sync_index(["tracker"])
        got["again"] = sync_index(["tracker"])
    th = threading.Thread(target=other)
    th.start()
    th.join(30)
    assert got["res"]["sources"]["tracker"]["skipped"] is False
    assert got["again"]["sources"]["tracker"]["skipped"] is True
    assert _keys("백업이본태그") == [f"i:{iid}"]
    assert sync_index(["tracker"])["sources"]["tracker"]["skipped"] is False     # 서명이 남의 것이다
    assert sync_index(["tracker"])["sources"]["tracker"]["skipped"] is True


def test_unchanged_rows_keep_their_rowid():
    """행 서명이 같은 문서는 다시 넣지 않는다 — rowid 가 「마지막으로 바뀐 순서」 로 남는다(결정 8)."""
    a = _issue("바뀔 판")
    b = _issue("그대로 판")
    sync_index(["tracker"])
    before = {k: d["id"] for k, d in _docs().items()}
    c = tracker.connect()
    c.execute("UPDATE issue SET title='바뀐 판' WHERE id=?", (a,))     # 오래된 쪽을 고친다
    c.commit()
    c.close()
    sync_index(["tracker"])
    after = {k: d["id"] for k, d in _docs().items()}
    assert after[f"i:{b}"] == before[f"i:{b}"]
    assert after[f"i:{a}"] > max(before.values())


def test_deleted_rows_leave_the_index():
    keep = _issue("남는 판")
    gone = _issue("지울 판")
    c = tracker.connect()
    tracker.add_log(c, gone, "지울판 로그")
    tracker.add_log(c, keep, "남는판 로그 하나")
    tracker.add_log(c, keep, "남는판 로그 둘")
    lids = [r[0] for r in c.execute("SELECT id FROM issue_log WHERE issue_id=? ORDER BY id", (keep,))]
    c.close()
    sync_index(["tracker"])
    assert f"i:{gone}" in _docs()
    c = tracker.connect()
    tracker.delete(c, gone)
    c.execute("DELETE FROM issue_log WHERE id=?", (lids[0],))
    c.commit()
    c.close()
    sync_index(["tracker"])
    docs = _docs()
    assert f"i:{gone}" not in docs and f"i:{keep}" in docs
    assert f"l:{lids[0]}" not in docs and f"l:{lids[1]}" in docs
    # 이슈가 지워져도 로그는 표에 남는다 — 이름만 「(지워진 이슈)」 로
    [orphan] = [d for d in docs.values() if d["kind"] == "log" and "지울판" in d["body"]]
    assert orphan["label"] == f"#{gone} (지워진 이슈)"


def test_idea_fragment_logs_are_not_indexed():
    c = tracker.connect()
    idea = tracker.create(c, "조각 하나", kind="idea")
    tracker.add_log(c, idea, "조각바늘 로그")
    c.close()
    sync_index(["tracker"])
    assert not any("조각" in (d["body"] + d["title"]) for d in _docs().values())
    assert _keys("조각바늘") == []


# ── 리포트 원천 ──────────────────────────────────────────────────────────────────

_SPLIT = ('<html><head><style>.x{color:red} 스타일바늘</style></head><body>'
          '<h1>요약칸바늘</h1><p>설명 &amp; 근거</p>'
          '<div class="allbar"><span>파일 3</span></div>'
          '<pre>diff칸바늘 코드 줄</pre><script>var 스크립트바늘 = 1;</script></body></html>')


def test_report_fields_split_at_allbar():
    iid = _issue()
    rid = _report(iid, "나눔 리포트", _SPLIT)
    sync_index(["reports"])
    d = _docs()[f"r:{iid}:{rid}"]
    assert (d["kind"], d["title"], d["href"]) == ("report", "나눔 리포트", f"/issues/{iid}/report/{rid}")
    assert "요약칸바늘" in d["body"] and "설명 & 근거" in d["body"] and "diff칸바늘" not in d["body"]
    assert "diff칸바늘" in d["diff"] and "요약칸바늘" not in d["diff"]
    kinds = (textindex.KIND_REPORT,)
    [hb] = textindex.search("요약칸바늘", kinds=kinds).hits
    [hd] = textindex.search("diff칸바늘", kinds=kinds).hits
    assert (hb.grade, hd.grade) == (2, 3)
    assert textindex.search("스크립트바늘", kinds=kinds).hits == []
    assert textindex.search("스타일바늘", kinds=kinds).hits == []
    assert _state()["reports"]["asof"]


def test_report_without_marker_is_all_summary():
    iid = _issue()
    rid = _report(iid, "통짜", "<h1>머리</h1><pre>통짜바늘 diff 처럼 보이는 줄</pre>")
    sync_index(["reports"])
    d = _docs()[f"r:{iid}:{rid}"]
    assert "통짜바늘" in d["body"] and d["diff"] == ""


def test_report_diff_is_capped(monkeypatch):
    monkeypatch.setattr(indexer, "REPORT_DIFF_MAX", 500)
    iid = _issue()
    rid = _report(iid, "긴 diff", '<p>요약</p><div class="allbar"></div><pre>앞쪽바늘 '
                  + "줄 " * 400 + "뒤쪽바늘</pre>")
    sync_index(["reports"])
    d = _docs()[f"r:{iid}:{rid}"]
    assert len(d["diff"]) <= 500
    kinds = (textindex.KIND_REPORT,)
    assert len(textindex.search("앞쪽바늘", kinds=kinds).hits) == 1
    assert textindex.search("뒤쪽바늘", kinds=kinds).hits == []


def test_base64_and_data_uri_are_never_indexed():
    """B26 의 단위 몫 — `vls` 가 base64·`data:`·접힌 base64 안에만 있는 리포트는 0행."""
    b64 = "iVBORw0KGgo" + "A" * 60 + "vlsQ" + "B" * 200
    wrapped = "\n".join(("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mvlsP8DwAG",
                         "QUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQvlsBB",
                         "AAAA"))
    iid = _issue()
    same_line = _report(iid, "그림과 글", f'<p><img src="data:image/png;base64,{b64}"> 그리고 vls 설정을 바꿨다</p>')
    later_line = _report(iid, "줄이 다른 것",
                         '<img src="data:image/svg+xml,%3Csvg%20vls%3E">\n<p>여기서 vls 를 말한다</p>')
    only_attr = _report(iid, "그림만", f'<img src="data:image/png;base64,{b64}">')
    text_uri = _report(iid, "글 속 data", "<pre>url(data:image/png;base64,AAAAvlsAAAA) &quot;data:x,vls&quot;</pre>")
    text_blob = _report(iid, "글 속 덩어리", f"<pre>{b64}</pre>")
    folded = _report(iid, "접힌 덩어리", f"<pre>\n{wrapped}\n</pre>")
    sync_index(["reports"])
    got = set(_keys("vls", kinds=(textindex.KIND_REPORT,)))
    assert got == {f"r:{iid}:{same_line}", f"r:{iid}:{later_line}"}
    for rid in (only_attr, text_uri, text_blob, folded):
        assert "vls" not in _docs()[f"r:{iid}:{rid}"]["body"].lower(), rid


def test_long_spaceless_url_is_kept():
    """결정 7 — 120자를 넘는 공백 없는 토막 전부를 빼면 URL·JSON 속 진짜 매치를 잃는다(리포트 1269 꼴)."""
    url = ("https://192.0.2.8:8097/issues/1269/report/1374?q=ClusterSseEmitterService"
           "&tab=text&cid=" + "a1b2c3d4" * 12)
    blob = ",".join(f"[{i},&quot;File{i}.java&quot;]" for i in range(300))
    iid = _issue()
    rid = _report(iid, "목록", f"<p>{url}</p><pre>{blob},[9,&quot;EmitterRegistryBean.java&quot;]</pre>")
    sync_index(["reports"])
    kinds = (textindex.KIND_REPORT,)
    assert [h.key for h in textindex.search("ClusterSseEmitterService", kinds=kinds).hits] == [f"r:{iid}:{rid}"]
    assert [h.key for h in textindex.search("EmitterRegistryBean", kinds=kinds).hits] == [f"r:{iid}:{rid}"]


def test_report_without_file_is_title_only():
    iid = _issue()
    c = tracker.connect()
    rid = tracker.add_report(c, iid, "파일없는바늘 리포트", 100)
    c.close()
    sync_index(["reports"])
    d = _docs()[f"r:{iid}:{rid}"]
    assert (d["title"], d["body"], d["diff"]) == ("파일없는바늘 리포트", "", "")
    assert _keys("파일없는바늘") == [f"r:{iid}:{rid}"]


def test_report_changes_and_removals_follow_the_rows():
    iid = _issue()
    rid = _report(iid, "고칠 리포트", "<p>옛바늘</p>")
    gone = _report(iid, "지울 리포트", "<p>지울바늘</p>")
    sync_index(["reports"])
    with open(issue_report.path_for(iid, rid), "w") as f:
        f.write("<p>새바늘 본문으로 다시 썼다</p>")
    c = tracker.connect()
    tracker.delete_report(c, iid, gone)
    c.close()
    sync_index(["reports"])
    docs = _docs()
    assert f"r:{iid}:{gone}" not in docs                       # DB 행이 있어야 연다
    assert "새바늘" in docs[f"r:{iid}:{rid}"]["body"] and "옛바늘" not in docs[f"r:{iid}:{rid}"]["body"]


# ── 플러그인 원천 ────────────────────────────────────────────────────────────────

def _memo_source(monkeypatch, rows, read=lambda i: f"{i} 본문 메모본문바늘"):
    monkeypatch.setitem(plugin_registry.SEARCH_SOURCES, "메모",
                        ("fake", lambda: rows, read, "/memos"))


def test_plugin_files_become_docs_without_the_old_200_cap(monkeypatch):
    rows = [{"id": f"m{i}", "title": f"메모 {i}", "subject": "주제바늘", "created": f"2026-10-{i % 28 + 1:02d}"}
            for i in range(250)]
    _memo_source(monkeypatch, rows)
    sync_index(["plugins"])
    docs = {k: d for k, d in _docs().items() if k.startswith("m:")}
    assert len(docs) == 250
    d = docs["m:메모:m7"]
    assert (d["kind"], d["href"], d["label"]) == ("plugin:메모", "/memos/m7", "메모 7")
    assert json.loads(d["meta"]) == {"label": "메모"}
    assert "주제바늘" in d["title"] and "메모본문바늘" in d["body"]
    kinds = (textindex.plugin_kind("메모"),)
    assert len(textindex.search("메모본문바늘", kinds=kinds, limit=1000).hits) == 250
    assert textindex.plugin_kind("메모") in textindex.console_kinds()


def test_plugin_list_failure_keeps_old_docs_and_records_the_error(monkeypatch):
    _memo_source(monkeypatch, [{"id": "m1", "title": "남을 메모"}])
    sync_index(["plugins"])

    def boom():
        raise OSError("디렉터리 없음")
    monkeypatch.setitem(plugin_registry.SEARCH_SOURCES, "메모", ("fake", boom, lambda i: "", "/memos"))
    sync_index(["plugins"])
    assert "m:메모:m1" in _docs()
    assert "디렉터리 없음" in _state()["plugins"]["error"]


def test_team_mode_registers_no_owner_only_sources(monkeypatch):
    """9.3 팀 범위(본문 몫) — 팀 콘솔은 주인만의 원천(플러그인 파일 갈래)을 아예 색인하지 않는다."""
    _memo_source(monkeypatch, [{"id": "m1", "title": "팀에 새면 안 될 메모"}])
    assert "plugins" in [s.name for s in indexer.sources()]
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    names = [s.name for s in indexer.sources()]
    assert "plugins" not in names and names[:2] == ["tracker", "reports"]
    assert not any(s.personal_only for s in indexer.sources())
    _issue("팀 이슈")
    sync_index()
    assert not any(k.startswith("m:") for k in _docs())
    assert "plugins" not in _state()
    assert textindex.console_kinds() == textindex.CONSOLE_KINDS


# ── 잠금·판·실패 격리 ────────────────────────────────────────────────────────────

def test_lock_held_skips_sync():
    os.makedirs(config.SEARCH_DIR, exist_ok=True)
    with open(os.path.join(config.SEARCH_DIR, ".lock"), "w") as held:
        fcntl.flock(held.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert sync_index() == {"skipped": "locked"}
        assert not os.path.exists(textindex.db_path())
    assert "sources" in sync_index()


def test_schema_version_mismatch_rebuilds():
    os.makedirs(config.SEARCH_DIR, exist_ok=True)
    old = sqlite3.connect(textindex.db_path())
    old.execute("CREATE TABLE junk(x)")
    old.execute("PRAGMA user_version=99")
    old.commit()
    old.close()
    iid = _issue("판 갈이")
    sync_index(["tracker"])
    conn = sqlite3.connect(textindex.db_path())
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == indexer.SCHEMA_VERSION
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master")}
    finally:
        conn.close()
    assert "junk" not in names and "doc" in names
    # 데이터베이스가 아닌 파일도 지우고 다시 짓는다
    with open(textindex.db_path(), "wb") as f:
        f.write(b"not a database" * 100)
    sync_index(["tracker"])
    assert _keys("갈이") == [f"i:{iid}"]


def test_transient_probe_error_keeps_the_index(monkeypatch):
    """판 확인이 일시 오류(`database is locked`)면 색인을 지우지 않고 그 회차만 건넌다 — 지우면 3분 다시 짓기다
    (리뷰 지적 6). 판이 다르거나 데이터베이스가 아닌 파일만 지운다(`test_schema_version_mismatch_rebuilds`)."""
    iid = _issue("잠김 판")
    sync_index(["tracker"])
    monkeypatch.setattr(indexer, "BUSY_TIMEOUT_SEC", 0.05)
    holder = sqlite3.connect(textindex.db_path())
    try:
        holder.execute("PRAGMA locking_mode=EXCLUSIVE")
        holder.execute("BEGIN EXCLUSIVE")
        holder.execute("UPDATE source_state SET note = note WHERE 0")
        res = sync_index(["tracker"])
        assert res.get("skipped", "").startswith("busy"), res
    finally:
        holder.rollback()
        holder.close()
    assert _keys("잠김") == [f"i:{iid}"]
    assert _state()["tracker"]["asof"]


# ── 짝 tracker(#2152) ────────────────────────────────────────────────────────────

def _other_tracker(monkeypatch, tmp_path, title):
    """다른 자리의 tracker DB 로 원천을 바꾼다 — 사본 콘솔이 `WATCHDOG_TRACKER_DB` 만 바꾼 꼴. 이슈 하나를 넣는다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "copy-tracker.db"))
    return _issue(title)


def _pair():
    conn = sqlite3.connect(textindex.db_path())
    try:
        return conn.execute("SELECT v FROM pair WHERE k = 'tracker'").fetchone()[0]
    finally:
        conn.close()


def test_pair_refuses_a_different_tracker(monkeypatch, tmp_path, capsys):
    """처음 쓴 tracker 가 색인의 짝이 되고, 다른 tracker 로는 한 원천도 쓰지 않는다 — 문서도 서명도 그대로(#2152)."""
    live = _issue("라이브 이슈")
    assert "sources" in sync_index()
    live_db = tracker.DB_PATH
    assert _pair() == os.path.realpath(live_db)
    before_docs, before_state = _docs(), _state()
    _other_tracker(monkeypatch, tmp_path, "사본에만 있는 이슈")
    res = sync_index()
    assert set(res) == {"refused"} and os.path.realpath(tracker.DB_PATH) in res["refused"], res
    assert _docs() == before_docs and _state() == before_state
    assert _keys("라이브") == [f"i:{live}"] and _keys("사본에만") == []
    # 1회 실행은 이유를 찍고 2 로 끝난다
    capsys.readouterr()
    assert indexer.main(["once", "--only", "tracker"]) == 2
    assert "쓰지 않았다" in capsys.readouterr().err
    # 원래 tracker 로 돌아오면 다시 쓴다(`monkeypatch.undo()` 는 conftest 의 검색 폴더 격리까지 풀어 쓰지 않는다)
    monkeypatch.setattr(tracker, "DB_PATH", live_db)
    assert "sources" in sync_index(["tracker"])


def test_pair_unclaimed_live_folder_takes_only_the_live_tracker(monkeypatch, tmp_path):
    """짝 표가 생기기 전의 라이브 검색 폴더는 라이브 tracker 만 맺는다 — 사본이 먼저 차지하지 못한다."""
    monkeypatch.setattr(indexer, "LIVE_SEARCH_DIR", config.SEARCH_DIR)
    monkeypatch.setattr(indexer, "LIVE_TRACKER_DB", tracker.DB_PATH)
    live_db = tracker.DB_PATH
    _other_tracker(monkeypatch, tmp_path, "사본 이슈")
    res = sync_index()
    assert "라이브가 아닌 tracker" in res.get("refused", ""), res
    conn = sqlite3.connect(textindex.db_path())
    try:
        assert conn.execute("SELECT count(*) FROM pair").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM doc").fetchone()[0] == 0
    finally:
        conn.close()
    monkeypatch.setattr(tracker, "DB_PATH", live_db)
    assert "sources" in sync_index(["tracker"])
    assert _pair() == os.path.realpath(live_db)


def test_pair_copy_with_its_own_folder_still_indexes(monkeypatch, tmp_path):
    """안내대로 검색 폴더도 따로 준 사본은 제 폴더를 맺고 제 문서를 짓는다 — 라이브 폴더 짝은 그대로다."""
    _issue("라이브 이슈")
    sync_index()
    live_pair = _pair()
    iid = _other_tracker(monkeypatch, tmp_path, "사본 폴더 이슈")
    monkeypatch.setattr(config, "SEARCH_DIR", str(tmp_path / "copy-search"))
    assert "sources" in sync_index(["tracker"])
    assert _pair() == os.path.realpath(tracker.DB_PATH) != live_pair
    assert _keys("폴더") == [f"i:{iid}"]


def test_pair_search_db_copied_to_another_folder_is_reclaimed(monkeypatch, tmp_path):
    """라이브 색인을 backup 으로 떠 간 사본 폴더(`tests/live/README.md` 의 사본 콘솔)는 사본 tracker 가 다시 맺는다 —
    짝은 폴더와 함께 적혀, 옮겨 온 파일의 옛 짝은 그 폴더 밖에서 효력이 없다."""
    _issue("라이브 이슈")
    sync_index()
    live_pair = _pair()
    copy_dir = tmp_path / "copy-search"
    copy_dir.mkdir()
    src = sqlite3.connect(textindex.db_path())
    dst = sqlite3.connect(str(copy_dir / os.path.basename(textindex.db_path())))
    src.backup(dst)
    dst.close()
    src.close()
    iid = _other_tracker(monkeypatch, tmp_path, "떠 간 사본 이슈")
    monkeypatch.setattr(config, "SEARCH_DIR", str(copy_dir))
    assert "sources" in sync_index(["tracker"])
    assert _pair() == os.path.realpath(tracker.DB_PATH) != live_pair
    assert _keys("사본") == [f"i:{iid}"] and _keys("라이브") == []


def test_loop_stops_on_refusal(monkeypatch, capsys):
    """짝이 아니면 다시 해도 같다 — 고리는 이유 한 줄을 남기고 멈춘다(매 틱 거절을 되풀이하지 않는다)."""
    calls = []
    monkeypatch.setattr(indexer, "sync_once",
                        lambda names=None, **_kw: calls.append(1) or {"refused": "짝이 아니다"})
    indexer._loop(wait=lambda _s: pytest.fail("멈춰야 한다"), clock=lambda: 0)
    assert calls == [1]
    assert capsys.readouterr().err.strip() == "search-indexer: 색인기를 멈춘다 — 짝이 아니다"


def test_loop_retries_a_busy_round_next_tick(monkeypatch):
    calls = []
    results = iter([{"skipped": "busy: database is locked"}, {"sources": {}}])
    monkeypatch.setattr(indexer, "sync_once", lambda names=None, **_kw: calls.append(tuple(names)) or next(results))
    clock = iter([0, 1])

    class Done(Exception):
        pass

    def wait(_sec):
        if len(calls) >= 2:
            raise Done()
    with pytest.raises(Done):
        indexer._loop(wait=wait, clock=lambda: next(clock))
    assert calls[0] == calls[1]


def test_source_error_is_recorded_and_others_continue(monkeypatch):
    iid = _issue("실패 격리")
    rid = _report(iid, "격리 리포트", "<p>격리바늘</p>")

    def boom(conn):
        raise RuntimeError("tracker 터짐")
    real = indexer._sync_tracker
    monkeypatch.setattr(indexer, "_sync_tracker", boom)
    res = sync_index()
    st = _state()
    assert "tracker 터짐" in st["tracker"]["error"] and st["tracker"]["asof"] is None
    assert st["reports"]["asof"] and st["reports"]["error"] is None
    assert f"r:{iid}:{rid}" in _docs()
    assert "tracker 터짐" in res["sources"]["tracker"]["error"]
    monkeypatch.setattr(indexer, "_sync_tracker", real)
    sync_index()
    st = _state()
    assert st["tracker"]["error"] is None and st["tracker"]["asof"]
    assert f"i:{iid}" in _docs()


def test_asof_waits_for_the_first_full_sync():
    """원천마다 첫 동기화가 끝나야 `asof` 가 선다(결정 3) — 그 전의 갈래는 「짓는 중」 이다."""
    _issue("기다림 판")
    sync_index(["tracker"])
    res = textindex.search("기다림", kinds=(textindex.KIND_ISSUE, textindex.KIND_REPORT))
    assert res.asof[textindex.KIND_ISSUE] and res.asof[textindex.KIND_REPORT] is None


# ── 스레드·1회 실행·기동 ─────────────────────────────────────────────────────────

def test_loop_runs_each_source_on_its_own_interval(monkeypatch):
    ran = []
    monkeypatch.setattr(indexer, "sync_once", lambda names=None, **_kw: ran.append(tuple(names)) or {"sources": {}})
    clock = iter([0, 1, 2, 3, 10, 11])

    class Done(Exception):
        pass

    def wait(_sec):
        if len(ran) >= 3:
            raise Done()
    with pytest.raises(Done):
        indexer._loop(wait=wait, clock=lambda: next(clock))
    names = [s.name for s in indexer.sources()]
    assert ran[0] == tuple(names)                     # 처음엔 원천 순서대로 전부
    assert ran[1] == ("tracker",)                     # 3초 뒤엔 tracker 만
    assert set(ran[2]) == {"tracker", "reports", "names"}   # 10초 뒤엔 리포트도(이름 색인은 5초 — #1409)


def test_loop_retries_a_locked_round_next_tick(monkeypatch):
    calls = []
    results = iter([{"skipped": "locked"}, {"sources": {}}])
    monkeypatch.setattr(indexer, "sync_once", lambda names=None, **_kw: calls.append(tuple(names)) or next(results))
    clock = iter([0, 1])

    class Done(Exception):
        pass

    def wait(_sec):
        if len(calls) >= 2:
            raise Done()
    with pytest.raises(Done):
        indexer._loop(wait=wait, clock=lambda: next(clock))
    assert calls[0] == calls[1]                       # 못 잡은 회차는 다음 틱에 같은 원천으로


def test_loop_gives_an_unfinished_slice_the_next_tick_and_tracker_its_turn(monkeypatch):
    """긴 원천(첫 talk 들이기 150초)은 회차 예산(`SLICE_SEC`)만 돌고 「더 있다」 를 낸다 — 고리는 그 원천을 다음
    틱에 다시 부르고, 그 사이 tracker 가 제 주기(3초)에 돈다(설계 4.6 「2~5초」, 리뷰 지적 7)."""
    ran, budgets = [], []
    left = {"talk": 4}

    def fake(names=None, budget=None):
        ran.append(tuple(names))
        budgets.append(budget)
        out = {}
        for n in names:
            more = n == "talk" and left["talk"] > 1
            if n == "talk":
                left["talk"] -= 1
            out[n] = {"error": None, "more": more}
        return {"sources": out}
    monkeypatch.setattr(indexer, "sync_once", fake)
    clock = iter(range(100))

    class Done(Exception):
        pass

    def wait(_sec):
        if len(ran) >= 6:
            raise Done()
    with pytest.raises(Done):
        indexer._loop(wait=wait, clock=lambda: next(clock))
    assert set(budgets) == {indexer.SLICE_SEC}
    talk_at = [k for k, names in enumerate(ran) if "talk" in names]
    assert talk_at[:4] == [0, 1, 2, 3]                 # 다 못 든 회차는 주기(30초)를 기다리지 않는다
    assert "talk" not in ran[4] and "talk" not in ran[5]
    assert "tracker" in ran[3]                         # 3초 뒤 tracker 가 제 차례를 받는다


def test_sliced_talk_round_resumes_from_its_offsets(tmp_path, monkeypatch):
    """예산이 다 된 talk 회차는 들인 데까지의 오프셋을 남기고 「더 있다」 다 — `asof` 는 끝까지 돈 회차만 세운다."""
    import talk
    d = tmp_path / "talk-cache"
    for f in ("a", "b"):
        (d / "proj").mkdir(parents=True, exist_ok=True)
        with open(d / "proj" / f"{f}.txt", "w", encoding="utf-8") as fh:
            for k in range(3):
                fh.write(f"2026-10-30T01:00:0{k}Z\tassistant\t조각바늘 {f}{k}\n")
    monkeypatch.setattr(talk, "TALK_DIR", str(d))
    rounds = 0
    while True:
        rounds += 1
        res = indexer.sync_once(["talk"], budget=0)
        st = res["sources"]["talk"]
        assert st["error"] is None
        if not st["more"]:
            break
        assert _state()["talk"]["asof"] is None
        assert rounds < 20
    assert rounds >= 3
    assert _state()["talk"]["asof"]
    got = sorted(h.key for h in textindex.search("조각바늘", kinds=(textindex.KIND_TALK,), limit=50).hits)
    assert len(got) == 6


def test_sliced_reports_round_does_not_drop_unvisited_docs(monkeypatch):
    iid = _issue("리포트 조각 판")
    rids = [_report(iid, f"조각 리포트 {k}", f"<p>리포트조각바늘 {k}</p>") for k in range(3)]
    rounds = 0
    while True:
        rounds += 1
        st = indexer.sync_once(["reports"], budget=0)["sources"]["reports"]
        assert st["error"] is None
        if not st["more"]:
            break
        assert rounds < 20
    assert rounds >= 2
    assert {f"r:{iid}:{r}" for r in rids} <= set(_docs())


def test_start_thread_is_a_named_daemon(monkeypatch):
    ran = threading.Event()
    monkeypatch.setattr(indexer, "_loop", lambda **_kw: ran.set())
    th = indexer.start_thread()
    th.join(5)
    assert th.name == "search-indexer" and th.daemon and ran.is_set()


def _run_main(monkeypatch, mode):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setattr(console.cache, "sweep_tmp", lambda: None)
    monkeypatch.setattr(console.cache, "sweep_old", lambda: None)
    monkeypatch.setattr(console.hotkeys, "warm", lambda: None)
    monkeypatch.setattr(console.config, "CONSOLE_MODE", mode)
    monkeypatch.setattr(console, "_team_setup_hint", lambda: None)
    monkeypatch.setattr(console, "HOST", "192.0.2.1")
    monkeypatch.setattr(console.tlsserve, "load_context_or_exit", lambda cert, key, who: object())
    monkeypatch.setattr(console, "start_preview", lambda ssl_ctx=None: None)

    class FakeServer:
        def __init__(self, *a, **k):
            pass

        def serve_forever(self):
            pass
    monkeypatch.setattr(console.tlsserve, "Server", FakeServer)
    console.main()


@pytest.mark.parametrize("mode", ["personal", "team"])
def test_console_main_starts_the_indexer_thread(monkeypatch, _no_console_threads, mode):
    _run_main(monkeypatch, mode)
    assert "search-indexer" in _no_console_threads


@pytest.mark.parametrize("mode", ["personal", "team"])
def test_console_main_applies_gc_tune_after_indexer_start(monkeypatch, _no_console_threads, mode):
    """기동 뒤 GC 조정(결정 이력 50) — 색인기 스레드를 띄운 다음에 부른다."""
    _run_main(monkeypatch, mode)
    assert "gc-tune" in _no_console_threads
    assert _no_console_threads.index("gc-tune") > _no_console_threads.index("search-indexer")


def test_console_gc_tune_collects_then_freezes(monkeypatch):
    """기동 객체를 얼리고, 그 뒤 색인기가 지어 내걸 이름 색인도 얼리게 켠다(#1409 결정 이력 52)."""
    from helpers import _REAL_GC_TUNE
    calls = []
    monkeypatch.setattr(console.gc, "collect", lambda *a: calls.append("collect"))
    monkeypatch.setattr(console.gc, "freeze", lambda: calls.append("freeze"))
    monkeypatch.setattr(console.gc, "get_freeze_count", lambda: 7)
    assert indexer.GC_FREEZE is False
    assert _REAL_GC_TUNE() == 7 and calls == ["collect", "freeze"]
    assert indexer.GC_FREEZE is True


def _gc_calls(monkeypatch):
    calls = []
    monkeypatch.setattr(indexer.gc, "collect", lambda *a: calls.append(("collect",) + a))
    monkeypatch.setattr(indexer.gc, "freeze", lambda: calls.append(("freeze",)))
    monkeypatch.setattr(indexer.gc, "unfreeze", lambda: calls.append(("unfreeze",)))
    return calls


def test_gc_park_freezes_young_then_full_once_a_day(monkeypatch):
    """내건 이름 색인을 GC 밖에 둔다(#1409 결정 이력 52 — 색인 항목 18만여 개가 증분 GC 회차마다 훑여 15~44ms 멈춤이
    name 기여자의 20ms 마감을 넘겼다). 평소엔 젊은 세대만 거두고 얼리고(첫 회차도 — 기동 직후 첫 질의가 전부 거두기
    멈춤에 걸리지 않게), 첫 얼림에서 하루가 지나면 풀고 전부 거둔 뒤 다시 얼린다. 콘솔이 켜지 않으면 아무것도 안 한다."""
    calls = _gc_calls(monkeypatch)
    assert indexer._gc_park(now=100.0) is None and calls == []
    monkeypatch.setattr(indexer, "GC_FREEZE", True)
    assert indexer._gc_park(now=100.0) == "young"
    assert indexer._gc_park(now=100.0 + indexer.GC_FULL_EVERY_SEC - 1) == "young"
    assert calls == [("collect", 0), ("freeze",)] * 2
    calls.clear()
    assert indexer._gc_park(now=100.0 + indexer.GC_FULL_EVERY_SEC) == "full"
    assert calls == [("unfreeze",), ("collect",), ("freeze",)]
    calls.clear()
    assert indexer._gc_park(now=101.0 + indexer.GC_FULL_EVERY_SEC) == "young"


def test_sync_names_parks_after_publish_only_when_built(monkeypatch):
    """얼리기는 새 색인을 내건 바로 뒤 — 내걸기 전 얼리면 그 사이 쓰레기만 얼고, 짓지 않은 회차엔 얼릴 새 객체가 없다."""
    order = []
    monkeypatch.setattr(indexer, "GC_FREEZE", True)
    _gc_calls(monkeypatch)
    real_publish = indexer.nameindex.publish
    monkeypatch.setattr(indexer.nameindex, "publish", lambda ix: order.append("publish") or real_publish(ix))
    real_park = indexer._gc_park
    monkeypatch.setattr(indexer, "_gc_park", lambda *a, **k: order.append("park") or real_park(*a, **k))
    sync_index(["names"])
    assert order == ["publish", "park"]
    sync_index(["names"])                          # 원천이 그대로면 다시 짓지 않는다
    assert order == ["publish", "park"]


def test_console_search_indexer_starts_the_real_thread(monkeypatch):
    from helpers import _REAL_SEARCH_INDEXER
    ran = threading.Event()
    monkeypatch.setattr(indexer, "_loop", lambda **_kw: ran.set())
    th = _REAL_SEARCH_INDEXER()
    th.join(5)
    assert th.name == "search-indexer" and ran.is_set()


def test_cli_once_and_stats(capsys):
    _issue("명령줄 판")
    assert indexer.main(["once", "--only", "tracker"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["sources"]["tracker"]["error"] is None and "reports" not in out["sources"]
    assert indexer.main(["stats"]) == 0
    st = json.loads(capsys.readouterr().out)
    assert st["docs"]["issue"] == 1 and st["bytes"] > 0 and st["sources"]["tracker"]["asof"]


def test_cli_once_leaves_the_plugin_source_to_the_console(monkeypatch, capsys):
    """플러그인 갈래(`SEARCH_SOURCES`)는 콘솔 프로세스에서만 찬다 — 1회 실행이 그 원천을 돌면 빈 목록으로
    보고 문서를 다 지운다. 그래서 1회 실행은 그 원천을 건너뛴다."""
    _issue("명령줄 판")
    _memo_source(monkeypatch, [{"id": "m1", "title": "콘솔이 넣은 메모"}])
    sync_index(["plugins"])
    monkeypatch.setattr(plugin_registry, "SEARCH_SOURCES", {})
    # 심볼·변경분(#1722) 원천은 edge 저장소가 없으면 실패다(rc 1) — 이 시험이 재는 것은 플러그인 원천뿐이다
    monkeypatch.setattr(indexer, "_sync_symbols", lambda conn: {})
    monkeypatch.setattr(indexer, "_sync_changes", lambda conn: {})
    assert indexer.main(["once"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert "plugins" not in out["sources"]
    assert "m:메모:m1" in _docs()
    assert indexer.main(["once", "--only", "plugins"]) == 2


def test_search_dir_is_not_backed_up():
    """색인은 파생물이다 — 백업 허용목록에 안 적는다(결정 12)."""
    os.makedirs(config.SEARCH_DIR, exist_ok=True)
    search_dir = os.path.realpath(config.SEARCH_DIR)
    default = os.path.realpath(os.path.expanduser("~/.watchdog/search"))
    for _kind, name, path, *_rest in state_backup.sources():
        p = os.path.realpath(str(path))
        assert not (p == search_dir or p.startswith(search_dir + os.sep)), name
        assert not (p == default or p.startswith(default + os.sep)), name
        assert "search" not in str(name).lower(), name


# ── 증분(이슈 #2142) ─────────────────────────────────────────────────────────────

def _full_rebuild_docs():
    """지금 색인 문서를 떠 두고, 색인을 지워 전수로 다시 지은 문서와 함께 돌려준다."""
    kinds = ("issue", "log", "project")
    inc = {k: (d["sig"], d["label"], d["body"]) for k, d in _docs().items() if d["kind"] in kinds}
    for f in os.listdir(config.SEARCH_DIR):
        if f.startswith(textindex.DB_NAME):
            os.remove(os.path.join(config.SEARCH_DIR, f))
    indexer._drop_watch()
    sync_index(["tracker"])
    full = {k: (d["sig"], d["label"], d["body"]) for k, d in _docs().items() if d["kind"] in kinds}
    return inc, full


def _spy_scopes(monkeypatch):
    scopes = []
    real = indexer._tracker_docs
    monkeypatch.setattr(indexer, "_tracker_docs", lambda conn, scope=None: scopes.append(scope) or real(conn, scope))
    return scopes


def test_write_reads_only_journaled_rows(monkeypatch):
    """전수 한 번 뒤로는 일지가 짚은 행만 읽는다 — 로그 한 줄을 쓰면 그 로그 하나다."""
    iid = _issue("증분 판")
    _issue("건드리지 않는 판")
    sync_index(["tracker"])
    scopes = _spy_scopes(monkeypatch)
    c = tracker.connect()
    c.execute("INSERT INTO issue_log(issue_id, at, text) VALUES(?,?,?)", (iid, tracker._now(), "증분바늘 로그"))
    c.commit()
    lid = c.execute("SELECT max(id) FROM issue_log").fetchone()[0]
    c.close()
    res = sync_index(["tracker"])
    assert res["sources"]["tracker"]["error"] is None
    assert scopes == [{"issues": set(), "issue_logs": set(), "logs": {lid}, "projects": False}]
    assert _keys("증분바늘") == [f"l:{lid}"]


def test_title_kind_and_delete_follow_through_the_journal():
    """제목이 바뀌면 그 이슈 로그의 라벨이, 조각이 되면 이슈와 로그가, 지운 로그·이슈는 문서가 따라간다 — 끝에 전수로
    다시 지은 색인과 같다."""
    c = tracker.connect()
    pid = tracker.project_create(c, "jr-proj", "일지 프로젝트")
    a = tracker.create(c, "옛제목 판", size="S")
    tracker.add_log(c, a, "라벨따라 로그")
    b = tracker.create(c, "조각될 판", size="S")
    tracker.add_log(c, b, "조각로그바늘")
    d = tracker.create(c, "지울 판", size="S")
    tracker.add_log(c, d, "지울로그바늘")
    gone = c.execute("SELECT max(id) FROM issue_log").fetchone()[0]
    c.close()
    sync_index(["tracker"])
    assert _keys("조각로그바늘") and _keys("지울로그바늘")
    c = tracker.connect()
    c.execute("UPDATE issue SET title='새제목 판' WHERE id=?", (a,))
    c.execute("UPDATE issue SET kind='idea' WHERE id=?", (b,))
    c.execute("DELETE FROM issue_log WHERE id=?", (gone,))
    tracker.brief_set(c, pid, "일지브리프바늘", "", "web")
    c.commit()
    c.close()
    res = sync_index(["tracker"])
    assert res["sources"]["tracker"]["error"] is None
    docs = _docs()
    la = [v for v in docs.values() if v["kind"] == "log" and json.loads(v["meta"])["iid"] == a]
    assert la and all(v["label"] == f"#{a} 새제목 판" for v in la)
    assert f"i:{b}" not in docs and _keys("조각로그바늘") == []
    assert _keys("지울로그바늘") == []
    assert _keys("일지브리프바늘") == ["p:jr-proj"]
    c = tracker.connect()
    c.execute("DELETE FROM issue_log WHERE issue_id=?", (d,))
    c.execute("DELETE FROM issue WHERE id=?", (d,))
    c.execute("DELETE FROM project WHERE id=?", (pid,))
    c.commit()
    c.close()
    sync_index(["tracker"])
    assert f"i:{d}" not in _docs() and "p:jr-proj" not in _docs()
    inc, full = _full_rebuild_docs()
    assert inc == full


@pytest.mark.parametrize("how", ["gap", "no_journal", "daily", "old_sig"])
def test_falls_back_to_full_scan(monkeypatch, how):
    """일지로 이어 갈 수 없으면 전수다 — 일지 앞이 잘려 틈이 났다 · 일지 표가 없다(트리거 전의 DB) · 하루가 지났다 ·
    옛 꼴 서명(배포 직후)."""
    iid = _issue("전수 판")
    sync_index(["tracker"])
    c = tracker.connect()
    if how == "gap":
        tracker.add_log(c, iid, "틈 앞 로그")
        tracker.add_log(c, iid, "틈 뒤 로그")
        c.execute("DELETE FROM search_journal")          # 잘라 내기가 지난번 뒤 번호까지 먹었다
    elif how == "no_journal":
        for t in [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND name LIKE 'sj_%'")]:
            c.execute(f"DROP TRIGGER {t}")
        c.execute("DROP TABLE search_journal")
        tracker.add_log(c, iid, "일지 없는 로그")
    elif how == "daily":
        monkeypatch.setattr(indexer, "FULL_EVERY_SEC", 0)
        tracker.add_log(c, iid, "하루 뒤 로그")
    else:
        ic = indexer.connect_rw()
        ic.execute("UPDATE source_state SET sig='dv:옛꼴:1' WHERE name='tracker'")
        ic.commit()
        ic.close()
        tracker.add_log(c, iid, "옛 꼴 로그")
    c.commit()
    c.close()
    if how == "no_journal":
        monkeypatch.setattr(tracker, "connect", lambda *a, **k: pytest.fail("색인기가 쓰기 연결을 열었다"))
    scopes = _spy_scopes(monkeypatch)
    res = sync_index(["tracker"])
    assert res["sources"]["tracker"]["error"] is None
    assert scopes == [None], "전수로 돌아가지 않았다"
    # 일지 표가 없으면 이어 갈 번호를 안 남긴다 — 트리거가 생긴 뒤 첫 회차도 전수다(리뷰 Minor)
    assert ("|seq=" in _state()["tracker"]["sig"]) is (how != "no_journal")


def test_prune_between_head_and_read_falls_back_to_full(monkeypatch):
    """일지 끝 번호를 잰 뒤 읽기 전에 잘라 내기가 끼어들면(리뷰 Important — 다른 연결의 일괄 커밋이 1000번 경계를
    넘었다) 읽은 범위에 빠진 줄이 생긴다. 읽은 뒤에 첫 번호를 다시 재 전수로 가야 그 로그를 놓치지 않는다."""
    iid = _issue("잘라 내기 경합 판")
    sync_index(["tracker"])
    c = tracker.connect()
    for n in range(5):
        tracker.add_log(c, iid, f"경합바늘{n} 로그")
    c.close()
    real = indexer._journal_scope

    def racing(src, since, upto):
        w = sqlite3.connect(tracker.DB_PATH)
        w.execute("DELETE FROM search_journal WHERE seq <= ?", (since + 3,))   # sj_prune 이 앞을 먹었다
        w.commit()
        w.close()
        return real(src, since, upto)

    monkeypatch.setattr(indexer, "_journal_scope", racing)
    res = sync_index(["tracker"])
    assert res["sources"]["tracker"]["error"] is None
    assert all(len(_keys(f"경합바늘{n}")) == 1 for n in range(5)), "잘라 낸 줄의 로그를 놓쳤다"


def test_journal_prunes_itself():
    """일지는 1000번째마다 `JOURNAL_KEEP` 앞을 잘라 낸다 — 끝없이 자라지 않는다."""
    c = tracker.connect()
    iid = tracker.create(c, "자르기 판", size="S")
    c.executemany("INSERT INTO issue_log(issue_id, at, text) VALUES(?,?,?)",
                  [(iid, tracker._now(), f"줄 {n}") for n in range(2500)])
    c.commit()
    c.execute("UPDATE sqlite_sequence SET seq = seq + ? WHERE name='search_journal'", (tracker.JOURNAL_KEEP,))
    c.executemany("INSERT INTO issue_log(issue_id, at, text) VALUES(?,?,?)",
                  [(iid, tracker._now(), f"줄 {n}") for n in range(1000)])
    c.commit()
    top = c.execute("SELECT max(seq) FROM search_journal").fetchone()[0]
    low = c.execute("SELECT min(seq) FROM search_journal").fetchone()[0]
    n = c.execute("SELECT count(*) FROM search_journal").fetchone()[0]
    c.close()
    assert low > top - tracker.JOURNAL_KEEP and n <= 1000
