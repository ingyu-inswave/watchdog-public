"""판 B 작업 1(이슈 #2294) — 공유 스키마와 번호 장치.

그물의 축: ① 2.4 의 공유 칸이 옛 DB 사본에 붙는다 ② `bump_next_id` 는 번호를 내리지 않고 `commit=False` 면
되돌릴 수 있다 ③ 상한의 유일한 자리 `teamrange.ceilings` ④ 덧붙는 행이 받은 시각(`at`)을 그대로 갖는다
⑤ 출처 `sync` — 머리로는 `web` 으로 접히고, 모듈 안에서 심으면 맡는 방식 문턱을 지난다 ⑥ 띠 자리는 모드가
아니라 원천이 정한다 ⑦ 쿠키 Secure 기본은 모드와 떨어져 거짓이다."""
import json
import os
import sqlite3
import subprocess
import sys

import pytest

import config
import console
import issue_file
import issue_report
import teamrange
import tracker
import ui

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 2.4 「공유 스키마에 더하는 칸」 표 — 표 이름 → (칸, 새 행의 기본값)
NEW_COLS = {
    "issue": (("created_login", ""), ("assignee", ""), ("closed_login", ""), ("sync_seq", None)),
    "issue_decision": (("answered_login", ""),),
    "human_todo": (("done_login", ""),),
    "repo": (("team", 0),),
    "project": (("team", 0),),
    "issue_report": (("sha256", ""), ("bundle_files", 0), ("bundle_bytes", 0)),
    "issue_file": (("sha256", ""),),
}
AT = "2025-01-02T03:04:05"


def _cols(conn, table):
    return {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}


# ── ① 공유 칸 ────────────────────────────────────────────────────────────

def test_new_db_has_shared_columns(conn):
    for table, cols in NEW_COLS.items():
        assert {c for c, _ in cols} <= _cols(conn, table), table


def test_shared_columns_attach_on_old_db_copy(tmp_path, monkeypatch):
    """옛 DB(칸 없이 만든 것)를 `connect` 가 열면 칸이 붙고 옛 행은 기본값이다 — 칸은 `_MIGRATE_COLS` 로만 붙는다."""
    p = str(tmp_path / "old.db")
    stripped = dict(tracker._MIGRATE_COLS)
    for table, cols in NEW_COLS.items():
        drop = {c for c, _ in cols}
        stripped[table] = tuple((c, d) for c, d in stripped.get(table, ()) if c not in drop)
    with monkeypatch.context() as mp:
        mp.setattr(tracker, "_MIGRATE_COLS", stripped)
        old = tracker.connect(p)
        for table, cols in NEW_COLS.items():
            assert not ({c for c, _ in cols} & _cols(old, table)), table
        iid = tracker.create(old, "옛 이슈", size="M", src=("web", "", ""))
        rid = tracker.add_report(old, iid, "옛 리포트", 10, todos=[("", "옛 할 일")])
        tracker.add_file(old, iid, "a.txt", 3)
        old.execute("INSERT INTO issue_decision(issue_id, seq, title, created) VALUES(?,1,'옛 결정',?)", (iid, AT))
        old.execute("INSERT INTO project(key, name, created, updated) VALUES('old','옛',?,?)", (AT, AT))
        old.execute("INSERT INTO repo(key, base, created, updated) VALUES('old','main',?,?)", (AT, AT))
        old.commit()
        old.close()
    # 두 번 열어도 멱등이다(ALTER 를 다시 하지 않는다).
    tracker.connect(p).close()
    c = tracker.connect(p)
    try:
        for table, cols in NEW_COLS.items():
            row = c.execute(f"SELECT * FROM {table} LIMIT 1").fetchone()
            assert row is not None, table
            for col, want in cols:
                assert row[col] == want, (table, col)
        assert c.execute("SELECT report_id FROM human_todo").fetchone()[0] == rid
    finally:
        c.close()


def test_assignee_is_editable(conn):
    iid = tracker.create(conn, "담당", size="S", src=("web", "", ""))
    assert tracker.update(conn, iid, assignee=" alice ")
    assert tracker.get(conn, iid)["assignee"] == "alice"
    assert tracker.update(conn, iid, assignee="")
    assert tracker.get(conn, iid)["assignee"] == ""


def test_connect_takes_a_connection_factory(tmp_path):
    class Mine(sqlite3.Connection):
        pass

    c = tracker.connect(str(tmp_path / "f.db"), factory=Mine)
    try:
        assert isinstance(c, Mine)
        assert c.row_factory is sqlite3.Row
        assert "assignee" in _cols(c, "issue")
    finally:
        c.close()
    plain = tracker.connect(str(tmp_path / "g.db"))
    try:
        assert not isinstance(plain, Mine)
    finally:
        plain.close()


# ── ② 번호 장치 ──────────────────────────────────────────────────────────

def _seq(conn, table):
    r = conn.execute("SELECT seq FROM sqlite_sequence WHERE name=?", (table,)).fetchone()
    return r[0] if r else None


def test_bump_next_id_raises_and_never_lowers(conn):
    assert _seq(conn, "issue_report") is None           # 빈 표 — 행이 아직 없다
    tracker.bump_next_id(conn, "issue_report", 2000001)
    assert _seq(conn, "issue_report") == 2000000
    tracker.bump_next_id(conn, "issue_report", 5)       # 내려가지 않는다
    assert _seq(conn, "issue_report") == 2000000
    iid = tracker.create(conn, "번호", size="S", src=("web", "", ""))
    assert tracker.add_report(conn, iid, "r", 1) == 2000001


def test_bump_next_issue_id_delegates(conn, monkeypatch):
    seen = []
    monkeypatch.setattr(tracker, "bump_next_id", lambda c, t, n, **kw: seen.append((t, n, kw)))
    tracker.bump_next_issue_id(conn, 20001)
    assert seen == [("issue", 20001, {})]


def test_bump_next_id_commit_false_can_roll_back(conn):
    tracker.bump_next_id(conn, "issue_log", 100)
    assert not conn.in_transaction
    tracker.bump_next_id(conn, "issue_log", 500, commit=False)
    tracker.bump_next_id(conn, "human_todo", 300, commit=False)   # 여러 표를 한 트랜잭션에
    assert conn.in_transaction
    assert (_seq(conn, "issue_log"), _seq(conn, "human_todo")) == (499, 299)
    conn.rollback()
    assert (_seq(conn, "issue_log"), _seq(conn, "human_todo")) == (99, None)


@pytest.mark.parametrize("table, next_id", [
    ("no_such_table", 10), ("issue", 0), ("issue", True), ("issue", "10"), ("", 10),
])
def test_bump_next_id_rejects_bad_input(conn, table, next_id):
    with pytest.raises(ValueError):
        tracker.bump_next_id(conn, table, next_id)


# ── ③ 상한 ───────────────────────────────────────────────────────────────

def test_teamrange_defaults():
    assert teamrange.CEILINGS == {
        "issue": 20_000, "issue_report": 2_000_000, "issue_decision": 1_000_000, "issue_file": 1_000_000,
        "human_todo": 1_000_000, "issue_log": 10_000_000, "issue_commit": 10_000_000}
    assert teamrange.ceilings() == teamrange.CEILINGS
    assert teamrange.ceilings(None) == teamrange.CEILINGS
    assert teamrange.ceilings({}) == teamrange.CEILINGS


def test_teamrange_overrides_win_and_rest_stay_default():
    got = teamrange.ceilings({"issue_report": 300, "issue": 50})
    assert got["issue_report"] == 300 and got["issue"] == 50
    assert {k: v for k, v in got.items() if k not in ("issue", "issue_report")} == {
        k: v for k, v in teamrange.CEILINGS.items() if k not in ("issue", "issue_report")}
    got["issue_log"] = 1                                 # 돌려받은 사전을 고쳐도 기본값은 그대로다
    assert teamrange.CEILINGS["issue_log"] == 10_000_000


@pytest.mark.parametrize("bad", [{"issue_x": 5}, {"issue": 0}, {"issue": -1}, {"issue": True},
                                 {"issue": "100"}, ["issue"]])
def test_teamrange_rejects_bad_overrides(bad):
    with pytest.raises(ValueError):
        teamrange.ceilings(bad)


# ── ④ 받은 시각 ──────────────────────────────────────────────────────────

def test_rows_given_at_keep_that_time(conn):
    iid = tracker.create(conn, "시각", size="S", src=("web", "", ""))
    lid = tracker.add_log(conn, iid, "로그", at=AT)
    rid = tracker.add_report(conn, iid, "리포트", 5, todos=[("", "할 일")], at=AT)
    fid = tracker.add_file(conn, iid, "a.txt", 3, at=AT)
    assert conn.execute("SELECT at FROM issue_log WHERE id=?", (lid,)).fetchone()[0] == AT
    assert conn.execute("SELECT created FROM issue_report WHERE id=?", (rid,)).fetchone()[0] == AT
    assert conn.execute("SELECT created FROM human_todo WHERE report_id=?", (rid,)).fetchone()[0] == AT
    assert conn.execute("SELECT created FROM issue_file WHERE id=?", (fid,)).fetchone()[0] == AT
    # 안 주면 지금 시각이다.
    lid2 = tracker.add_log(conn, iid, "지금")
    assert conn.execute("SELECT at FROM issue_log WHERE id=?", (lid2,)).fetchone()[0] != AT


def test_blob_saves_pass_at_through(conn):
    iid = tracker.create(conn, "올리기", size="S", src=("web", "", ""))
    r1 = issue_report.save(conn, iid, "한 장", b"<html><body>x</body></html>", at=AT)
    r2 = issue_report.save_with_bundle(conn, iid, "묶음", b"<html><body>y</body></html>",
                                       {"img/a.png": b"\x89PNG"}, at=AT)
    f1 = issue_file.save(conn, iid, "b.txt", b"abc", at=AT)
    for table, rid in (("issue_report", r1), ("issue_report", r2), ("issue_file", f1)):
        assert conn.execute(f"SELECT created FROM {table} WHERE id=?", (rid,)).fetchone()[0] == AT
    assert issue_report.read(conn, iid, r2) is not None


# ── ⑤ 출처 sync ──────────────────────────────────────────────────────────

def test_sync_is_a_source_kind_that_opens_the_owner_gate(conn):
    assert "sync" in tracker.SRC_KINDS
    assert tracker.SRC_LABEL["sync"] == "동기화"
    assert "sync" in tracker.OWNER_GATE_OPEN
    assert "sync" not in tracker.SRC_BLIND
    tracker.set_src("sync", "team")
    try:
        iid = tracker.create(conn, "보낼 칸에서 온 쓰기", size="S", owner="claude")
    finally:
        tracker.clear_src()
    row = tracker.get(conn, iid)
    assert (row["owner"], row["owner_hint"], row["src_kind"]) == ("claude", "", "sync")


@pytest.mark.parametrize("raw", ["sync", "sync:team", "cli:sync"])
def test_sync_header_folds_into_web(raw):
    """머리로는 `cli:` 접두만 받는다 — `sync` 머리는 `web` 이고 `cli:sync` 는 이름이 sync 인 CLI 다."""
    h = console.Handler.__new__(console.Handler)
    h.headers = {"X-Watchdog-Src": raw, "X-Watchdog-Session": ""}
    h.path = "/issues/new"
    kind = h._req_src()[0]
    assert kind == ("cli" if raw.startswith("cli:") else "web")


# ── ⑥ 띠 자리 ────────────────────────────────────────────────────────────

def test_band_source_shows_band_on_personal_screen(monkeypatch):
    monkeypatch.setattr(ui, "_BAND_SOURCE", None)
    plain = ui.page("이슈", "<p>본문</p>", active="/issues")
    monkeypatch.setattr(ui, "_BAND_SOURCE", lambda active: "")
    assert ui.page("이슈", "<p>본문</p>", active="/issues") == plain, "빈 띠는 출력을 바꾸지 않는다"
    seen = []

    def src(active):
        seen.append(active)
        return '<div class="pband">띠</div>'

    monkeypatch.setattr(ui, "_BAND_SOURCE", src)
    body = ui.page("이슈", "<p>본문</p>", active="/issues")
    assert seen == ["/issues"]
    assert body.index('<div class="top"') < body.index('class="pband"') < body.index("<p>본문</p>")
    seen.clear()
    assert 'class="pband"' not in ui.page("이슈", "<p>본문</p>", active="/issues", chrome=False)
    assert seen == [], "크롬 없는 화면은 원천을 부르지도 않는다"


def test_band_source_error_leaves_page_whole(monkeypatch):

    def boom(active):
        raise RuntimeError("x")

    monkeypatch.setattr(ui, "_BAND_SOURCE", boom)
    assert "<p>본문</p>" in ui.page("이슈", "<p>본문</p>")


# ── ⑦ 쿠키 Secure ────────────────────────────────────────────────────────

@pytest.mark.parametrize("site, want", [
    ("", False),
    ("[console]\ncookie_secure = true\n", True),
])
def test_cookie_secure_default_is_false(tmp_path, site, want):
    sp = tmp_path / "site.toml"
    sp.write_text(site, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith("OPS_SVC")}
    env.update(WATCHDOG_SITE=str(sp), HOME=str(tmp_path))
    p = subprocess.run([sys.executable, "-c", "import json, config; print(json.dumps(config.COOKIE_SECURE))"],
                       cwd=WD, env=env, capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr[-2000:]
    assert json.loads(p.stdout.strip().splitlines()[-1]) is want
