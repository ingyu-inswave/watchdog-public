"""작은 읽기 사본(이슈 #20676 판 2, 설계서 4절 5항) — 관제소가 다른 PC 에 있을 때 작업자의 `tracker.db` 자리에 놓이는 파일을 짓는다.

DB 문을 지나지 않고 파일을 바로 읽는 프로그램이 셋 있다. 너무 자주 불리거나(상태 줄은 3초마다) 관제소가 꺼져도 돌아야 하는(워크트리
삭제 막이, subagent 모델 훅) 것들이다. 그 셋이 읽는 표에서 읽는 칸과 행만 담는다. 읽는 쪽은 원본인지 사본인지 모른다 — 질의가 같고
답도 같다. 다리(`pclink`)가 10초마다 지어 바뀌었을 때만 보내고 `pcagent` 가 놓는다.

| 표 | 읽는 쪽 | 담는 행 |
|---|---|---|
| `issue_session`, `issue_task` | 상태 줄의 이슈 링크 | 살아 있을 수 있는 세션(`_SESSIONS`)과 그 이슈의 번호 |
| `merge_request` | 상태 줄의 머지 칸, `statusline_merge` | 산 요청, 저장소마다 최근 머지 `SCAN` 건(번호와 저장소만) |
| `merge_progress`, `merge_stage` | `statusline_merge` | 산 요청, 보통 시간을 세는 요청과 단계 목록을 따오는 요청 |
| `pc_run` | `statusline_merge` | 도는 머지 게이트 |
| `repo`, `executor_repo` | `config._read_registry` | 전부(실행기는 이 관제소) |
| `setting` | subagent 모델 훅 | `SETTINGS` 의 키만 |

- **설정은 허용 목록이다.** 빼는 목록이면 비밀값 하나를 새로 만든 사람이 여기를 고쳐야 안 샌다. 이슈의 제목과 본문은 안 담는다.
- **내용이 같으면 바이트도 같다.** 빈 메모리 DB 에 같은 차례로 넣는다. 그래서 바뀌었나를 지문으로 가른다. 시각 칸(`updated` 류)을
  안 담는 까닭도 이것이다 — 읽지 않는 칸 때문에 10초마다 새것이 된다.
- **`merge_progress` 의 셈을 되풀이하지 않는다.** 그 셈이 볼 행을 고를 뿐이고, 상수와 답이 같은지는 `tests/test_slimdb.py` 가 잰다."""
import contextlib
import hashlib
import json
import sqlite3
import time
import urllib.parse

import gate_stages as gs

APP_ID = 0x5744534C             # 파일 머리의 표지(「WDSL」). `pcagent` 는 이것이 든 파일만 덮어쓴다 — 진짜 DB 는 0 이다
LIMIT_SEC = 10                  # 짓기의 상한. 디스크가 막혀도 다리가 짓기 하나를 영영 쥐지 않게

SESSIONS = 2000                 # 가장 새 세션 행 몇 개 — 보름치가 넘는다
SCAN, PLAN_SCAN, WINDOW = 200, 50, 20       # `merge_progress` 의 _NORMAL_SCAN · _PLAN_SCAN · NORMAL_WINDOW
LIVE = ("waiting", "approved", "running")
DETAIL_HEAD = 8                 # 도는 요청의 `detail` 은 머리로 게이트의 갈래를 가른다(`merge_worker.running_limit`)

ROLES = ("default", "review", "check", "recipient", "uiux", "qa")
SETTINGS = tuple(f"subagent.{what}_{role}" for what in ("model", "effort") for role in ROLES)
TEAM, OWN = "team.srv.cs.", "team.own."     # `defaults.TEAM_PREFIX` · `OWN_PREFIX`

_SCHEMA = """
CREATE TABLE repo(key TEXT PRIMARY KEY, label TEXT, github TEXT, base TEXT, project_id INTEGER, manifest_path TEXT, enabled INTEGER,
  maint_executor TEXT, merge_executor TEXT, merge_redirect TEXT, team INTEGER, home TEXT);
CREATE TABLE executor_repo(executor_id TEXT, repo_key TEXT, local_path TEXT, trusted INTEGER, manifest_sha TEXT, manifest_ok INTEGER,
  manifest_text TEXT, manifest_error TEXT, PRIMARY KEY(executor_id, repo_key));
CREATE TABLE setting(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE issue_task(id INTEGER PRIMARY KEY);
CREATE TABLE issue_session(id INTEGER PRIMARY KEY, issue_id INTEGER, bg_id TEXT, attached_at TEXT);
CREATE TABLE merge_request(id INTEGER PRIMARY KEY, repo TEXT, state TEXT, issue_id INTEGER, branch TEXT, base TEXT, detail TEXT,
  created TEXT, updated TEXT, executor TEXT, bump INTEGER);
CREATE TABLE merge_progress(mr_id INTEGER PRIMARY KEY, picked_at TEXT, gate_start_at TEXT, gate_end_at TEXT, finished_at TEXT,
  gate_where TEXT, gate_profile TEXT, gate_skipped INTEGER, gate_ok INTEGER, gate_timeout INTEGER, gate_note TEXT);
CREATE TABLE merge_stage(mr_id INTEGER, name TEXT, seq INTEGER, lane INTEGER, started_at TEXT, ended_at TEXT, result TEXT,
  PRIMARY KEY(mr_id, name));
CREATE TABLE pc_run(id INTEGER PRIMARY KEY, pc TEXT, caller TEXT, label TEXT, state TEXT, beat INTEGER);
"""

# 최근 것, 켜 둔 것, 안 끝난 이슈의 것. 같은 세션의 옛 행도 함께 담는다 — 상태 줄은 그 가운데 가장 앞의 이슈를 고른다.
_SESSIONS = """
SELECT id, issue_id, bg_id, attached_at FROM issue_session
WHERE issue_id IN (SELECT id FROM issue_task) AND bg_id IN (
  SELECT bg_id FROM issue_session WHERE bg_id <> '' AND (id > (SELECT MAX(id) FROM issue_session) - ? OR keep = 1
    OR issue_id IN (SELECT id FROM issue_task WHERE state <> 'done')))
ORDER BY id"""


def _marks(ids):
    return ",".join("?" * len(ids))


def _merged(ask):
    """→ `([(번호, 저장소, 'merged')], 진행과 단계까지 담을 번호들)`. 저장소마다 최근 머지 가운데 `merge_progress` 가 볼 것을 고른다:
    보통 시간을 세는 최근 `WINDOW` 건(`_qualifies`)과 단계 목록을 따오는 한 건(`stage_plan`)."""
    rows, deep = [], set()
    for (repo,) in ask("SELECT DISTINCT repo FROM merge_request ORDER BY repo"):
        ids = [i for i, in ask("SELECT id FROM merge_request WHERE repo = ? AND state = 'merged' ORDER BY id DESC LIMIT ?", (repo, SCAN))]
        rows += [(i, repo, "merged") for i in ids]
        deep.update(i for i, in ask(
            f"SELECT mr_id FROM merge_progress WHERE mr_id IN ({_marks(ids)}) AND picked_at <> '' AND finished_at <> ''"
            " AND gate_start_at <> '' AND COALESCE(gate_skipped, 0) = 0 AND gate_ok = 1 AND COALESCE(gate_timeout, 0) = 0"
            " AND COALESCE(gate_note, '') <> 'fallback' ORDER BY mr_id DESC LIMIT ?", (*ids, WINDOW)))
        near = ids[:PLAN_SCAN]
        deep.update(i for i, in ask(
            f"SELECT MAX(mr_id) FROM merge_stage WHERE mr_id IN ({_marks(near)}) AND COALESCE(lane, 0) = 0 AND name NOT IN (?, ?)",
            (*near, gs.PREP, gs.UPLOAD)) if i is not None)
    return rows, deep


def _settings(ask):
    want = [p + k for k in SETTINGS for p in ("", TEAM, OWN)]
    out = []
    for key, value in ask(f"SELECT key, value FROM setting WHERE key IN ({_marks(want)}) ORDER BY key", want):
        if key.startswith(OWN):
            value = ""                          # 있나만 본다
        elif key.startswith(TEAM):              # 훅이 읽는 두 칸만. 못 읽는 값은 훅에게 없는 것과 같다
            try:
                d = json.loads(value)
                value = json.dumps({k: d[k] for k in ("mode", "value") if k in d}, ensure_ascii=False)
            except (ValueError, TypeError):
                continue
        out.append((key, value))
    return out


def _pick(ask):
    """원본에서 `{표: (칸들, 행들)}`. 차례가 곧 바이트라 모든 질의에 차례를 적는다."""
    repo = "key, label, github, base, project_id, manifest_path, enabled, maint_executor, merge_executor, merge_redirect, team, home"
    exe = "executor_id, repo_key, local_path, trusted, manifest_sha, manifest_ok, manifest_text, manifest_error"
    live_cols = "id, repo, state, issue_id, branch, base, created, updated, executor, bump"
    prog = ("mr_id, picked_at, gate_start_at, gate_end_at, finished_at, gate_where, gate_profile, gate_skipped, gate_ok, gate_timeout,"
            " gate_note")
    stage = "mr_id, name, seq, lane, started_at, ended_at, result"
    out = {"repo": (repo, ask(f"SELECT {repo} FROM repo ORDER BY rowid")),          # 등록 차례가 화면과 기본 저장소를 정한다
           "executor_repo": (exe, ask(f"SELECT {exe} FROM executor_repo WHERE executor_id = 'local' ORDER BY repo_key")),
           "setting": ("key, value", _settings(ask))}
    sess = ask(_SESSIONS, (SESSIONS,))
    out["issue_session"] = ("id, issue_id, bg_id, attached_at", sess)
    out["issue_task"] = ("id", sorted({(r[1],) for r in sess}))
    merged, deep = _merged(ask)
    live = ask(f"SELECT {live_cols}, substr(detail, 1, {DETAIL_HEAD}) FROM merge_request WHERE state IN ({_marks(LIVE)}) ORDER BY id", LIVE)
    out["merge_request"] = (live_cols + ", detail", sorted([*live, *(r + (None,) * 8 for r in merged)], key=lambda r: r[0]))
    ids = sorted(deep.union(r[0] for r in live))
    out["merge_progress"] = (prog, ask(f"SELECT {prog} FROM merge_progress WHERE mr_id IN ({_marks(ids)}) ORDER BY mr_id", ids))
    out["merge_stage"] = (stage, ask(f"SELECT {stage} FROM merge_stage WHERE mr_id IN ({_marks(ids)}) ORDER BY mr_id, name", ids))
    # 라벨은 `merge #<번호> ` 머리만 읽는다. 뒤는 사람이 읽는 글이다.
    out["pc_run"] = ("id, pc, caller, label, state, beat", ask(
        "SELECT id, pc, caller, substr(label, 1, 7 + instr(substr(label, 8), ' ')), state, beat FROM pc_run"
        " WHERE state = 'running' AND caller = 'merge' AND label LIKE 'merge #% %' ORDER BY id"))
    return out


def build(conn):
    """원본의 연결 → 작은 사본 파일의 바이트. 읽기 트랜잭션 하나에서 다 읽어 표끼리 어긋나지 않는다. 원본에 쓰지 않는다."""
    cur = conn.cursor()
    cur.row_factory = None

    def ask(sql, args=()):
        return cur.execute(sql, tuple(args)).fetchall()

    own = not conn.in_transaction
    if own:
        cur.execute("BEGIN")
    try:
        got = _pick(ask)
    finally:
        if own:
            conn.rollback()
    with contextlib.closing(sqlite3.connect(":memory:", isolation_level=None)) as out:
        out.execute("PRAGMA page_size = 4096")
        out.execute(f"PRAGMA application_id = {APP_ID}")
        out.executescript(_SCHEMA)
        out.execute("BEGIN")
        for table, (cols, rows) in got.items():
            out.executemany(f"INSERT INTO {table}({cols}) VALUES({_marks(cols.split(','))})", rows)
        out.execute("COMMIT")
        return out.serialize()                  # 메모리 DB 의 머리는 롤백 저널 꼴이다 — 곁에 `-wal` 을 안 만든다


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read(path):
    """DB 파일 하나에서 짓는다. 파일 곁의 프로그램(다리)만 부른다. 못 읽거나 `LIMIT_SEC` 를 넘으면 던진다."""
    until = time.monotonic() + LIMIT_SEC
    with contextlib.closing(sqlite3.connect("file:" + urllib.parse.quote(path) + "?mode=ro", uri=True, timeout=2)) as conn:
        conn.set_progress_handler(lambda: time.monotonic() > until, 1000)
        return build(conn)
