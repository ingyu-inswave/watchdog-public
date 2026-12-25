"""본문 색인기(이슈 #1382, 설계 `specs/2026-10-30-console-search-everywhere-v2-design.md` 4.2·4.6) —
`config.SEARCH_DIR/search.db` 를 짓고 맞추는 **유일한 쓰는 쪽**이다. 읽는 쪽은 `textindex`.

색인은 원천(tracker DB, 리포트 파일, …)에서 다시 지을 수 있는 파생물이라 백업하지 않고, 스키마 판
(`PRAGMA user_version`)이 다르면 파일을 지우고 다시 짓는다. 문서 표 `doc` 에 글을 두고 FTS5 두 벌이
외부 내용으로 색인한다 — `fts_word`(낱말, 열 셋)는 `doc` 를, `fts_tri`(trigram)는 세 칸을 줄바꿈으로 이은
뷰 `doc_tri` 의 한 열을 본다(`detail=none` 은 열을 못 가려, 열마다 `LIKE` 를 걸면 다른 열에서 맞은 후보를
모두 다시 읽는다). 둘은 트리거 셋이 맞춘다. 문서를 고칠 때는 지우고 다시 넣는다: rowid 가 「마지막으로 바뀐
순서」 가 되어, 질의 쪽의 상한 있는 본문 질의(`rowid DESC LIMIT`)가 그것을 최근성으로 쓴다(계획 결정 8).
rowid 는 무리마다 따로 센다 — 대화는 `textindex.TALK_ID_BASE` 부터, 문서(`doc:*`, #2203)는 `textindex.DOC_ID_BASE` 부터, 그 밖은 1부터. 관제소 종류만 묻는 질의가
rowid 범위로 대화 행을 건너뛴다(대화가 문서의 9할이다). 작은 칸(종류·주입·시각·이름 …)을 긴 글 세 칸보다 앞에
둔다 — 질의가 후보마다 읽는 `kind`·`injected` 가 긴 글 뒤에 있으면 넘침 페이지 사슬을 끝까지 따라간다.

쓰는 글은 모두 `clean_text` 를 지난다 — NFKC(호환 자모 제외)와 base64·`data:` 걷기(결정 7).

**원천과 주기(결정 3·13).** tracker(3초) → 리포트(10초) → 관제소 문서(60초, 절 단위 — #2203) → 매뉴얼(60초, 문서
제공자가 있는 콘솔 프로세스에서만 — #2203) → 플러그인 파일 갈래(60초, 개인 모드만) → talk 캐시
(30초, 개인 모드만 — 캐시를 짓는 것은 talk 타이머이고 여기는 꼬리를 읽기만 한다, 결정 1) → 브랜치·워크트리 변경분
(60초, 개인 모드만 — `SEARCH_DIR/changes/` 에 바뀐 줄만 남긴 슬롯과 목록을 짓는다, #1722) → 심볼(15초, edge develop 의
`git archive` 에서 `SEARCH_DIR/symbols/` 로, 결정 10·결정 이력 31) 순서다. 원천마다
끝까지 돌아야 `source_state.asof` 가 선다 — 그 전의 갈래는 「짓는 중」 이고, 한 원천의 실패는 `error` 에 남을 뿐
다른 원천을 막지 않는다. 스레드의 회차는 원천마다 예산(`SLICE_SEC`)이 있다 — 긴 원천(첫 talk 들이기 150초, 첫
리포트 30초)은 들인 데까지 남기고 「더 있다」 를 내고 다음 틱에 이어 간다. 그 사이 tracker 가 제 주기에 돈다.
콘솔 프로세스의 데몬 스레드(`start_thread`)가 주체이고 `python3 indexer.py once` 가 타이머
백업이다. 둘은 `SEARCH_DIR/.lock` flock 하나로 갈린다 — 못 잡은 쪽은 조용히 건넌다.

**짝 tracker(#2152).** 색인 파일은 처음 쓴 tracker DB 와 그때 검색 폴더의 실제 경로를 `pair` 표에 적고, 같은
폴더에서 다른 tracker 로는 쓰지 않는다(`pair_refusal` — 파일째 다른 폴더로 떠 간 사본은 다시 맺는다). 사본 콘솔이 `WATCHDOG_TRACKER_DB` 만 바꾸고 검색 폴더는 라이브를 그대로 쓰면 두 색인기가
서명을 번갈아 덮어 회차마다 전수로 돌고 서로의 문서를 지웠다. 거절된 스레드는 이유 한 줄을 남기고 멈추고, 1회
실행은 종료 코드 2 다. 짝이 아직 없는 라이브 검색 폴더(`~/.watchdog/search`)는 라이브 tracker 만 맺을 수 있다.
"""
import argparse
import collections
import fcntl
import gc
import hashlib
import html
import json
import os
import re
import shutil
import sqlite3
import sys
import threading
import time
import traceback
import urllib.parse
import uuid

import changesrc
import codecache
import config
import docs_page
import docsections
import findlist
import gitlog
import issue_report
import malloctune
import nameindex
import namesrc
import plugin_registry
import projects
import searchq
import searchrecent
import symbols
import talk
import textindex
import tracker
import wdhome

SCHEMA_VERSION = 2
BUSY_TIMEOUT_SEC = 15

SCHEMA = """
CREATE TABLE IF NOT EXISTS doc (
  id       INTEGER PRIMARY KEY,
  kind     TEXT NOT NULL,
  key      TEXT NOT NULL UNIQUE,
  injected INTEGER NOT NULL DEFAULT 0,
  copies   INTEGER NOT NULL DEFAULT 1,
  at       TEXT,
  label    TEXT,
  href     TEXT,
  sig      TEXT,
  meta     TEXT,
  title    TEXT NOT NULL DEFAULT '',
  body     TEXT NOT NULL DEFAULT '',
  diff     TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_doc_kind ON doc(kind);
CREATE VIRTUAL TABLE IF NOT EXISTS fts_word USING fts5(
  title, body, diff, content='doc', content_rowid='id',
  tokenize="unicode61 remove_diacritics 2 tokenchars '_'", prefix='2 3 4 5 6');
CREATE VIEW IF NOT EXISTS doc_tri AS
  SELECT id, title || char(10) || body || char(10) || diff AS t FROM doc;
CREATE VIRTUAL TABLE IF NOT EXISTS fts_tri USING fts5(
  t, content='doc_tri', content_rowid='id', tokenize='trigram', detail=none);
CREATE TRIGGER IF NOT EXISTS doc_ai AFTER INSERT ON doc BEGIN
  INSERT INTO fts_word(rowid, title, body, diff) VALUES (new.id, new.title, new.body, new.diff);
  INSERT INTO fts_tri(rowid, t) VALUES (new.id, new.title || char(10) || new.body || char(10) || new.diff);
END;
CREATE TRIGGER IF NOT EXISTS doc_ad AFTER DELETE ON doc BEGIN
  INSERT INTO fts_word(fts_word, rowid, title, body, diff)
    VALUES ('delete', old.id, old.title, old.body, old.diff);
  INSERT INTO fts_tri(fts_tri, rowid, t)
    VALUES ('delete', old.id, old.title || char(10) || old.body || char(10) || old.diff);
END;
CREATE TRIGGER IF NOT EXISTS doc_au AFTER UPDATE OF title, body, diff ON doc BEGIN
  INSERT INTO fts_word(fts_word, rowid, title, body, diff)
    VALUES ('delete', old.id, old.title, old.body, old.diff);
  INSERT INTO fts_tri(fts_tri, rowid, t)
    VALUES ('delete', old.id, old.title || char(10) || old.body || char(10) || old.diff);
  INSERT INTO fts_word(rowid, title, body, diff) VALUES (new.id, new.title, new.body, new.diff);
  INSERT INTO fts_tri(rowid, t) VALUES (new.id, new.title || char(10) || new.body || char(10) || new.diff);
END;
CREATE TABLE IF NOT EXISTS source_state (
  name  TEXT PRIMARY KEY,
  asof  TEXT,
  error TEXT,
  sig   TEXT,
  note  TEXT
);
CREATE TABLE IF NOT EXISTS pair (
  k TEXT PRIMARY KEY,
  v TEXT
);
CREATE TABLE IF NOT EXISTS talk_ingest (
  rel  TEXT PRIMARY KEY,
  size INTEGER,
  off  INTEGER,
  head TEXT
);
CREATE TABLE IF NOT EXISTS talk_occ (
  hash   TEXT NOT NULL,
  rel    TEXT NOT NULL,
  sid    TEXT,
  parent TEXT,
  role   TEXT,
  at     TEXT,
  PRIMARY KEY (hash, rel)
);
CREATE INDEX IF NOT EXISTS idx_occ_rel ON talk_occ(rel);
"""


def _now():
    """관제소 시각 꼴(`tracker._now` 와 같은 꼴)."""
    return time.strftime("%Y-%m-%dT%H:%M:%S")


# ── 글 걷기(결정 7) ────────────────────────────────────────────────────────────
#
# 0단계의 옛 리포트 판정(지운 `search._spot_ok`, 0단계 계획 결정 이력 2)과 같은 규칙을 색인할 글에 건다 — 모든
# 종류에 공통이다. ① 76열에서 접힌 base64 줄(64자 이상이 통째로 base64 글자) ② `data:` URI 토큰(토큰
# 머리 또는 `=`·`;`·`,` 뒤의 `data:` — `metadata:` 처럼 낱말 속은 아니다) ③ 공백 없는 base64 글자
# 덩어리 120자 이상. **「120자를 넘는 공백 없는 토큰」 전부를 빼지는 않는다** — 관제소 URL·CSS·코드 줄의
# 진짜 매치를 잃는다(계획 확인 14). 그런 긴 토막은 `unicode61` 이 구두점에서 어차피 낱말로 쪼갠다.
B64_RUN = 120
B64_WRAPPED = 64
_WRAPPED_LINE = re.compile(r"^[ \t]*[A-Za-z0-9+/=]{%d,}[ \t]*$" % B64_WRAPPED, re.M)
_DATA_URI = re.compile(r"(?:^|(?<=[\s\"'<>()`=;,]))data:[^\s\"'<>()`]*", re.I)
_B64_BLOB = re.compile(r"[A-Za-z0-9+/=]{%d,}" % B64_RUN)
_WS = re.compile(r"\s+")
_SCRIPT_STYLE = re.compile(r"<(script|style)\b.*?</\1\s*>", re.S | re.I)
_COMMENT = re.compile(r"<!--.*?-->", re.S)
_TAG = re.compile(r"<[^>]*>")


def clean_text(s):
    """색인할 글 — NFKC(호환 자모 제외) → 접힌 base64 줄·`data:` URI·base64 덩어리 걷기 → 공백 접기.
    대소문자는 그대로 둔다(`unicode61`·trigram 이 접는다)."""
    s = searchq.nfkc_keep_jamo(s)
    s = _WRAPPED_LINE.sub(" ", s)
    s = _DATA_URI.sub(" ", s)
    s = _B64_BLOB.sub(" ", s)
    return _WS.sub(" ", s).strip()


def html_plain(s):
    """HTML → 평문. script·style·주석을 통째로, 태그는 공백으로 걷고 실체참조를 푼다. 줄바꿈은 남긴다 —
    접힌 base64 줄 판정(`clean_text`)이 줄을 본다."""
    s = _SCRIPT_STYLE.sub(" ", s or "")
    s = _COMMENT.sub(" ", s)
    return html.unescape(_TAG.sub(" ", s))


# ── 쓰기 연결 ──────────────────────────────────────────────────────────────────

def _remove_db(path):
    for suf in ("", "-wal", "-shm"):
        try:
            os.remove(path + suf)
        except FileNotFoundError:
            pass


# 지워도 되는 판 확인 실패 — 데이터베이스가 아니거나 깨진 파일. `database is locked` 같은 일시 오류는 여기 없다:
# 그때 지우면 멀쩡한 색인을 3분 들여 다시 짓는다(리뷰 지적 6) — 그 회차만 건넌다(`sync_once` 의 `busy`).
_CORRUPT_CODES = frozenset({11, 26})          # SQLITE_CORRUPT, SQLITE_NOTADB(기본 코드)


def _corrupt(e):
    code = getattr(e, "sqlite_errorcode", None)
    if code is not None:
        return (code & 0xFF) in _CORRUPT_CODES
    return not isinstance(e, sqlite3.OperationalError)


def connect_rw():
    """쓰기 연결(WAL). 자리는 0700 으로 만든다. 판(`user_version`)이 다르거나 데이터베이스가 아닌·깨진 파일이면
    지우고 다시 짓는다 — 파생물이라 잃는 것이 없다. 일시 오류(`sqlite3.OperationalError` — 잠김 등)는 그대로
    던진다(지우지 않는다). 호출자가 닫는다."""
    os.makedirs(config.SEARCH_DIR, mode=0o700, exist_ok=True)
    path = textindex.db_path()
    if os.path.exists(path):
        try:
            probe = sqlite3.connect(path, timeout=BUSY_TIMEOUT_SEC)
            try:
                ver = probe.execute("PRAGMA user_version").fetchone()[0]
            finally:
                probe.close()
        except sqlite3.DatabaseError as e:
            if not _corrupt(e):
                raise
            ver = None
        if ver != SCHEMA_VERSION:
            _remove_db(path)
    conn = sqlite3.connect(path, timeout=BUSY_TIMEOUT_SEC)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(SCHEMA)
    conn.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
    conn.commit()
    return conn


# ── 문서 연산 ──────────────────────────────────────────────────────────────────

def doc_sig(*parts):
    """색인할 칸들의 서명 — 원문(걷기 전)으로 잰다. 같으면 걷기·쓰기를 건너뛴다."""
    raw = json.dumps(parts, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def upsert_doc(conn, kind, key, *, title="", body="", diff="", label=None, href=None, at=None,
               injected=0, copies=1, meta=None, sig=None, cleaned=False):
    """문서 하나를 넣는다 → 썼으면 참. 서명이 같으면 아무것도 안 하고, 다르면 지우고 다시 넣는다(rowid 가
    새로 선다 — 결정 8). rowid 는 그 종류의 무리(`textindex.id_range` — 대화, 문서, 그 밖) 안에서 다음 번호다. `cleaned` 면 글이 이미 `clean_text` 를 지났다(리포트처럼 걷은 뒤 자르는 원천)."""
    meta_s = json.dumps(meta, ensure_ascii=False, sort_keys=True) if meta is not None else None
    if sig is None:
        sig = doc_sig(kind, title, body, diff, label, href, at, injected, copies, meta_s)
    row = conn.execute("SELECT sig FROM doc WHERE key = ?", (key,)).fetchone()
    if row is not None and row[0] == sig:
        return False
    if row is not None:
        conn.execute("DELETE FROM doc WHERE key = ?", (key,))
    if not cleaned:
        title, body, diff = clean_text(title), clean_text(body), clean_text(diff)
    lo, hi = textindex.id_range(kind)
    top = conn.execute("SELECT max(id) FROM doc WHERE id >= ? AND id < ?", (lo, hi)).fetchone()[0]
    conn.execute(
        "INSERT INTO doc(id, kind, key, title, body, diff, label, href, at, sig, injected, copies, meta)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (lo if top is None else top + 1, kind, key, title or "", body or "", diff or "", label, href, at, sig,
         int(bool(injected)), int(copies or 1), meta_s))
    return True


def delete_doc(conn, key):
    return conn.execute("DELETE FROM doc WHERE key = ?", (key,)).rowcount > 0


def doc_sigs(conn, kinds):
    """`{키: 서명}` — 그 종류들의 지금 문서."""
    kinds = tuple(kinds)
    if not kinds:
        return {}
    q = ",".join("?" * len(kinds))
    return dict(conn.execute(f"SELECT key, sig FROM doc WHERE kind IN ({q})", kinds))


def mark_source(conn, name, *, error=None, sig=None, note=None, partial=False):
    """원천 상태. 실패(`error`)면 글만 남기고 `asof` 는 그대로(마지막 성공), 성공이면 `asof` 를 지금으로 두고
    `error` 를 지운다. `partial`(예산이 다 돼 들인 데까지만 — 「더 있다」)이면 `asof` 는 그대로 두고 `error` 만
    지운다(끝까지 돈 회차만 `asof` 를 세운다). `sig`·`note` 는 준 것만 바꾼다."""
    if partial and error is None:
        conn.execute("INSERT INTO source_state(name, error, note) VALUES (?, NULL, ?)"
                     " ON CONFLICT(name) DO UPDATE SET error = NULL,"
                     " note = COALESCE(excluded.note, source_state.note)", (name, note))
        return
    if error is not None:
        conn.execute("INSERT INTO source_state(name, error) VALUES (?, ?)"
                     " ON CONFLICT(name) DO UPDATE SET error = excluded.error",
                     (name, str(error)))
        return
    conn.execute(
        "INSERT INTO source_state(name, asof, error, sig, note) VALUES (?, ?, NULL, ?, ?)"
        " ON CONFLICT(name) DO UPDATE SET asof = excluded.asof, error = NULL,"
        " sig = COALESCE(excluded.sig, source_state.sig),"
        " note = COALESCE(excluded.note, source_state.note)",
        (name, _now(), sig, note))


def source_sig(conn, name):
    row = conn.execute("SELECT sig FROM source_state WHERE name = ?", (name,)).fetchone()
    return row[0] if row else None


# ── 원천(T2) ───────────────────────────────────────────────────────────────────

# 원천 하나 — 이름, 채우는 문서 종류, 주기(초). 실행 함수는 `_sync_<이름>(conn)` 이고 부를 때
# 이름으로 찾는다(시험이 바꿔 끼운다). 결과 사전의 `sig`·`note` 는 `source_state` 에 남고, `error` 가 있으면
# 쓴 데까지 남긴 채 실패로 친다.
Source = collections.namedtuple("Source", "name kinds interval_sec")
_SOURCES = (
    Source("tracker", (textindex.KIND_ISSUE, textindex.KIND_LOG, textindex.KIND_PROJECT), 3),
    Source("reports", (textindex.KIND_REPORT,), 10),
    Source("docs", (), 60),            # 종류는 `doc:<묶음>` — 목록표(`docs/index.toml`)가 정한다(#2203)
    Source("manual", (), 60),          # 종류는 `doc:manual` — 문서 제공자의 `search_sections`(#2203)
    Source("plugins", (), 60),         # 종류는 `plugin:<갈래>` — 켠 플러그인이 정한다
    Source("talk", (textindex.KIND_TALK,), 30),
    Source("changes", (), 60),         # 문서가 아니라 SEARCH_DIR/changes/ 슬롯과 목록을 짓는다(#1722)
    Source("symbols", (), 15),         # 문서가 아니라 `SEARCH_DIR/symbols/<sha>.symbols` 를 짓는다
    Source("names", (), 5),            # 문서가 아니라 메모리 이름 색인(`nameindex`)을 짓고 내건다(#1409)
)
# 콘솔 프로세스에서만 도는 원천. `plugin_registry.SEARCH_SOURCES` 는 콘솔이 플러그인을 실을 때만 차므로, 1회 실행
# (`indexer.py once`)이 이 원천을 돌면 빈 목록을 보고 문서를 다 지운다. 이름 색인은 콘솔 프로세스 메모리라 밖에서
# 지을 뜻이 없다(#1409 계획 결정 1). 매뉴얼도 문서 제공자가 콘솔에서만 서므로 같다(#2203 — 원천 자체도 제공자가
# 없으면 행을 건드리지 않는다).
CONSOLE_ONLY = frozenset({"plugins", "names", "manual"})
COMMIT_EVERY = 200
TICK_SEC = 1.0
LOCK_NAME = ".lock"
REPORT_MARK = '<div class="allbar">'      # diff-report 의 diff 구획 표지 — 앞이 요약, 뒤가 diff(결정 7)
REPORT_DIFF_MAX = 60000                   # diff 평문 상한(글자)
# 스레드 회차의 원천별 예산(초). 넘기면 원천은 들인 데까지 남기고 「더 있다」(`more`)를 낸다 — 고리가 다음 틱에 이어
# 부르고, 그 사이 tracker(3초)가 제 차례를 받는다(설계 4.6 「2~5초」, 리뷰 지적 7). 1회 실행(`once`)은 예산 없이
# 끝까지 돈다. 한 회차는 적어도 한 걸음(글 한 줄·리포트 하나)은 나아간다.
SLICE_SEC = 1.0
_SLICE = threading.local()


def _slice_over():
    """지금 원천의 예산이 다 됐나. 예산 없는 실행(1회 실행·시험)은 늘 거짓."""
    until = getattr(_SLICE, "until", None)
    return until is not None and time.monotonic() >= until


def sources():
    """도는 원천, 정한 순서대로(결정 3·13)."""
    return list(_SOURCES)


class _Batch:
    """쓰기 묶음 — 200건마다 커밋하고, 문서마다 GIL 을 내준다(콘솔 스레드가 화면 요청을 막지 않게)."""

    def __init__(self, conn):
        self.conn, self.n, self.written, self.deleted = conn, 0, 0, 0

    def put(self, kind, key, **fields):
        time.sleep(0)
        if upsert_doc(self.conn, kind, key, **fields):
            self.written += 1
            self._tick()

    def drop(self, key):
        if delete_doc(self.conn, key):
            self.deleted += 1
            self._tick()

    def _tick(self):
        self.n += 1
        if self.n % COMMIT_EVERY == 0:
            self.conn.commit()

    def counts(self):
        return {"written": self.written, "deleted": self.deleted}


def _file_sig(path):
    try:
        st = os.stat(path)
        return [st.st_mtime_ns, st.st_size, st.st_ino]
    except OSError:
        return None


def _ro(path):
    """원천 DB 읽기 전용 연결. 없는 파일은 만들지 않고 실패로 친다."""
    if not os.path.exists(path):
        raise FileNotFoundError(f"원천 DB 가 없다: {path}")
    conn = sqlite3.connect(f"file:{urllib.parse.quote(path)}?mode=ro", uri=True, timeout=BUSY_TIMEOUT_SEC)
    conn.row_factory = sqlite3.Row
    return conn


# ── tracker ───────────────────────────────────────────────────────────────────
#
# 바뀜 판정은 **오래 사는 읽기 전용 연결 하나의 `PRAGMA data_version`** 이다(`_tracker_watch`, 스레드마다 하나 —
# 색인기 스레드가 들고 산다). 그 값은 다른 연결(다른 프로세스 포함)이 커밋할 때마다 바뀌고 쓰기가 없으면 그대로다
# — 어느 표든, `updated` 를 안 올리는 쓰기(태그 붙이기, 로그 고치기)도 놓치지 않는다. 처음엔 DB·WAL 파일의
# (mtime_ns, 크기, inode)를 서명으로 썼는데, 쓰기 없는 열고 닫기(화면 요청마다 `tracker.connect()`)가 WAL 을
# 지웠다 새로 만들어 3초마다 1.7만 행을 다시 읽었다(리뷰 지적 1). 이 연결이 열려 있는 동안은 마지막 연결이 아니라
# WAL 이 지워지지도 않는다.
#
# `data_version` 은 그 연결 안에서만 견줄 수 있어 연결마다 새 표(uuid)를 붙인다(`dv:<연결 표>:<data_version>`). 같으면
# 아무것도 읽지 않는다. 다르면 무엇을 읽을지는 아래 「증분」(바뀜 일지, 이슈 #2142)이 정한다.
_ISSUES_SQL = "SELECT id, title, tags, requester, body, state, updated FROM issue_task"
_PROJECTS_SQL = "SELECT key, name, brief, updated FROM project"
_MD_HEAD_RE = re.compile(r"^\s{0,3}#{1,6}(\s+|$)")


def _md_plain(text):
    """마크다운 → 평문(굵게·코드·링크·글머리·머리글 기호) — 옛 `search._md_plain` 과 같은 걷기. 줄마다 건다."""
    return "\n".join(projects._plain(_MD_HEAD_RE.sub("", line)) for line in (text or "").splitlines())


_WATCH = threading.local()


def _drop_watch():
    w = getattr(_WATCH, "w", None)
    _WATCH.w = None
    if w is not None:
        try:
            w["conn"].close()
        except sqlite3.Error:
            pass


def _tracker_watch():
    """이 스레드의 tracker 읽기 전용 연결 `{"ident", "conn", "token"}`. 파일이 갈렸으면(경로·inode — 연결이 옛
    파일을 열고 있는 동안은 inode 가 다시 쓰이지 않는다) 새로 연다. 없는 파일은 `_ro` 처럼 실패다."""
    path = tracker.DB_PATH
    st = os.stat(path)
    ident = (path, st.st_dev, st.st_ino)
    w = getattr(_WATCH, "w", None)
    if w is not None and w["ident"] == ident:
        return w
    _drop_watch()
    _WATCH.w = w = {"ident": ident, "conn": _ro(path), "token": uuid.uuid4().hex[:12]}
    return w


def _tracker_sig(w):
    """이 연결에서 견줄 수 있는 원천 서명 — 읽기 **전에** 잰다(읽는 사이 커밋이 오면 다음 회차가 다시 읽는다)."""
    dv = w["conn"].execute("PRAGMA data_version").fetchone()[0]
    return f'dv:{w["token"]}:{dv}'


def _in_chunks(ids, n=500):
    ids = sorted(ids)
    for i in range(0, len(ids), n):
        yield ids[i:i + n]


def _marks(ids):
    return ",".join("?" * len(ids))


def _typed_dec(src, cache, d):
    """결정 로그 한 줄(`[결정] …`) → 그 답이 사람이 결정 카드에 쓴 글인 결정 id, 아니면 None(이슈 #20260,
    `decisions.typed_log_id`). 이슈마다 답한 결정을 한 번만 읽는다(`cache`)."""
    if d["iid"] is None or not (d["text"] or "").startswith("[결정] "):
        return None
    import decisions                # 늦은 import — 결정 로그가 있을 때만 싣는다(decisions 가 ui 를 싣는다)
    if d["iid"] not in cache:
        cache[d["iid"]] = [dict(r) for r in src.execute(
            "SELECT * FROM issue_decision WHERE issue_id=? AND state='answered' AND answered_by=?",
            (d["iid"], decisions.TYPED_BY))]
    if "\0me" not in cache:
        cache["\0me"] = decisions.mine_login(src)
    return decisions.typed_log_id(d["text"], d["at"], cache[d["iid"]], cache["\0me"])


def _tracker_docs(src, scope=None):
    """tracker 행 → `(종류, 키, 행 서명, 문서 칸 만들기)`. 칸은 바뀐 문서만 만든다(평문화가 든다).

    `scope` 가 없으면 전수다. 있으면 일지(`tracker.JOURNAL_SCHEMA`)가 짚은 행만 읽는다 — `issues`(이슈 번호),
    `issue_logs`(그 이슈와 그 이슈의 로그 전부), `logs`(로그 번호), `projects`(참이면 프로젝트 전부, 열두 행 남짓)."""
    if scope is None:
        issue_q = [("", ())]
    else:
        issue_q = [(f" WHERE id IN ({_marks(c)})", tuple(c)) for c in _in_chunks(scope["issues"] | scope["issue_logs"])]
    for w, args in issue_q:
        for r in src.execute(_ISSUES_SQL + w, args):
            d = dict(r)
            label = f'#{d["id"]} {d["title"]}'
            yield (textindex.KIND_ISSUE, f'i:{d["id"]}',
                   doc_sig("i", d["title"], d["tags"], d["requester"], d["body"], d["state"], d["updated"]),
                   lambda d=d, label=label: dict(
                       title=" ".join(x for x in (d["title"], d["tags"], d["requester"]) if x),
                       body=_md_plain(d["body"]), label=label, href=f'/issues/{d["id"]}',
                       at=d["updated"], meta={"state": d["state"]}))
    # 로그는 원표에 LEFT JOIN 한다 — 지워진 이슈(제목 NULL → 「(지워진 이슈)」)와 이슈가 아닌 행(`tracker.HIDDEN_KINDS`,
    # 이슈 화면 어디에도 없어야 한다)을 가르려면 뷰가 아니라 원표의 `kind` 를 봐야 한다(옛 `search._logs` 머리말의 계약,
    # `tests/test_inbox_leak.py` 허용 목록).
    logs_sql = ("SELECT l.id AS lid, l.issue_id AS iid, l.at AS at, l.text AS text, i.title AS ititle"
                " FROM issue_log l LEFT JOIN issue i ON i.id = l.issue_id"
                f" WHERE (i.kind IS NULL OR i.kind NOT IN ({_marks(tracker.HIDDEN_KINDS)}))")
    if scope is None:
        log_q = [("", ())]
    else:
        log_q = [(f" AND l.issue_id IN ({_marks(c)})", tuple(c)) for c in _in_chunks(scope["issue_logs"])]
        log_q += [(f" AND l.id IN ({_marks(c)})", tuple(c)) for c in _in_chunks(scope["logs"])]
    decs = {}                       # 이슈 → 사람이 답한 결정 행(결정 로그를 볼 때만 읽는다, 이슈 #20260)
    for w, args in log_q:
        for r in src.execute(logs_sql + w, (*tracker.HIDDEN_KINDS, *args)):
            d = dict(r)
            label = f'#{d["iid"]} {d["ititle"] or "(지워진 이슈)"}'
            href, sig = f'/issues/{d["iid"]}', doc_sig("l", label, d["text"], d["at"])
            did = _typed_dec(src, decs, d)
            if did is not None:     # 결정 카드에 쓴 글은 대화의 내 말풍선으로 간다 — 서명에 주소를 넣어 옛 문서도 다시 쓴다
                href = f'/issues/{d["iid"]}/talk#m-dec-{did}'
                sig = doc_sig("l", label, d["text"], d["at"], href)
            yield (textindex.KIND_LOG, f'l:{d["lid"]}', sig,
                   lambda d=d, label=label, href=href: dict(
                       title="", body=_md_plain(d["text"]), label=label, href=href,
                       at=d["at"], meta={"iid": d["iid"]}))
    if scope is not None and not scope["projects"]:
        return
    for r in src.execute(_PROJECTS_SQL):
        d = dict(r)
        yield (textindex.KIND_PROJECT, f'p:{d["key"]}',
               doc_sig("p", d["name"], d["key"], d["brief"], d["updated"]),
               lambda d=d: dict(
                   title=f'{d["name"]} {d["key"]}', body=_md_plain(d["brief"]), label=d["name"],
                   href=f'/projects/{d["key"]}', at=d["updated"]))


# 증분(이슈 #2142). tracker 쓰기는 거의 3초마다 오므로 바뀔 때마다 전수를 읽으면 비용이 쌓인 이력(이슈 2천·로그 3만)에
# 비례했다. 그래서 tracker 의 바뀜 일지(`tracker.JOURNAL_SCHEMA`, 트리거)에서 지난번 뒤에 적힌 행만 다시 읽는다.
# 원천 서명은 `dv:<연결 표>:<data_version>|seq=<일지 번호>|full=<마지막 전수 epoch>|ino=<tracker.db inode>` 다. 앞
# 토막은 「바뀐 게 없다」 건너뛰기에만 쓰고(그 연결 안에서만 견줄 수 있다), 뒤 셋이 증분의 출발점이다(DB 에 든 값이라
# `indexer.py once` 도 이어받는다). 전수로 돌아가는 때: 옛 꼴·빈 서명 · 일지 표가 없다(트리거를 깔기 전의 DB) · 일지 끝
# 번호가 지난번보다 작다(DB 를 갈았다) · 일지 앞이 잘려 지난번 뒤 번호가 빠졌다 · tracker.db inode 가 바뀌었다 · 마지막
# 전수에서 하루가 지났다.
FULL_EVERY_SEC = 86400


def _tracker_state(sig):
    out = {"dv": None, "seq": None, "full": None, "ino": None}
    if not sig:
        return out
    head, *rest = sig.split("|")
    out["dv"] = head
    for part in rest:
        k, _, v = part.partition("=")
        if k in ("seq", "full", "ino"):
            try:
                out[k] = int(v)
            except ValueError:
                pass
    return out


def _journal_head(src):
    """일지 `(끝 번호, 남은 첫 번호)` — 표가 없으면 None. 끝 번호는 `sqlite_sequence` 라 잘라 내도 줄지 않는다."""
    try:
        first = src.execute("SELECT min(seq) FROM search_journal").fetchone()[0]
    except sqlite3.OperationalError:
        return None
    row = src.execute("SELECT seq FROM sqlite_sequence WHERE name = 'search_journal'").fetchone()
    return (row[0] if row else 0), first


def _journal_scope(src, since, upto):
    scope = {"issues": set(), "issue_logs": set(), "logs": set(), "projects": False}
    for tbl, rid in src.execute("SELECT tbl, rid FROM search_journal WHERE seq > ? AND seq <= ?", (since, upto)):
        if tbl == "issue":
            scope["issues"].add(rid)
        elif tbl == "issue+logs":
            scope["issue_logs"].add(rid)
        elif tbl == "log":
            scope["logs"].add(rid)
        elif tbl == "project":
            scope["projects"] = True
    return scope


def _scope_keys(conn, src, scope):
    """이번에 들여다본 문서 키 — 이 안에서 행이 안 나온 키는 지운다(지운 행, 조각이 된 이슈와 그 로그). 지운 로그와
    다른 이슈로 옮긴 로그는 제 일지 줄(`log`)이 따로 짚는다."""
    keys = {f"i:{i}" for i in scope["issues"] | scope["issue_logs"]}
    keys |= {f"l:{i}" for i in scope["logs"]}
    for c in _in_chunks(scope["issue_logs"]):
        keys |= {f"l:{r[0]}" for r in src.execute(
            f"SELECT id FROM issue_log WHERE issue_id IN ({_marks(c)})", tuple(c))}
    if scope["projects"]:
        keys |= set(doc_sigs(conn, (textindex.KIND_PROJECT,)))
    return keys


def _sync_tracker(conn):
    if not os.path.exists(tracker.DB_PATH):
        _drop_watch()
        raise FileNotFoundError(f"원천 DB 가 없다: {tracker.DB_PATH}")
    w = _tracker_watch()
    try:
        dv = _tracker_sig(w)
        stored = source_sig(conn, "tracker")
        st = _tracker_state(stored)
        if dv == st["dv"]:
            return {"sig": stored, "skipped": True}
        src = w["conn"]
        head = _journal_head(src)            # 읽기 **전에** 잰다 — 읽는 사이 적힌 줄은 다음 회차가 다시 읽는다
        now, ino = int(time.time()), w["ident"][2]
        full = (head is None or st["seq"] is None or st["full"] is None or st["ino"] != ino
                or now - st["full"] >= FULL_EVERY_SEC or head[0] < st["seq"]
                or (head[0] > st["seq"] and (head[1] is None or head[1] > st["seq"] + 1)))
        seq = head[0] if head is not None else 0
        scope = None
        if not full:
            scope = _journal_scope(src, st["seq"], seq)
            # 잘라 내기(`sj_prune`)는 앞에서부터만 지운다. 일지를 읽은 **뒤에도** 지난번 바로 뒤 번호가 남아 있으면 읽은
            # 범위에 빠진 줄이 없다. head 를 잰 뒤 읽기 전에 잘라 내기가 끼어들었으면 여기서 틈이 보인다 — 전수로 간다
            # (head 의 `min` 만 보면 다음 회차도 그 틈을 못 본다).
            low = src.execute("SELECT min(seq) FROM search_journal").fetchone()[0]
            if seq > st["seq"] and (low is None or low > st["seq"] + 1):
                full, scope = True, None
        batch, seen = _Batch(conn), set()
        if full:
            kinds = (textindex.KIND_ISSUE, textindex.KIND_LOG, textindex.KIND_PROJECT)
            have = doc_sigs(conn, kinds)
            for kind, key, rsig, build in _tracker_docs(src):
                seen.add(key)
                if have.get(key) != rsig:
                    batch.put(kind, key, sig=rsig, **build())
            gone = have.keys() - seen
            stamp = now
        else:
            for kind, key, rsig, build in _tracker_docs(src, scope):
                seen.add(key)
                row = conn.execute("SELECT sig FROM doc WHERE key = ?", (key,)).fetchone()
                if row is None or row[0] != rsig:             # 같으면 평문화(`build`)도 건넌다
                    batch.put(kind, key, sig=rsig, **build())
            gone = _scope_keys(conn, src, scope) - seen
            stamp = st["full"]
        for key in sorted(gone):
            batch.drop(key)
        # 일지 표가 없으면(트리거 전의 DB) 이어 갈 번호를 남기지 않는다 — 트리거가 생긴 뒤 첫 회차가 전수로 돌아, 이
        # 전수와 트리거 설치 사이의 쓰기를 놓치지 않는다.
        cont = f"|seq={seq}|full={stamp}|ino={ino}" if head is not None else ""
        return {"sig": dv + cont, "full": full, **batch.counts()}
    except BaseException:
        _drop_watch()                         # 읽다 만 커서가 읽기 트랜잭션을 쥐고 있지 않게 연결째 버린다
        raise


# ── 리포트 ─────────────────────────────────────────────────────────────────────
#
# 서명은 DB 행(제목·만든 때) + 파일 서명이다. 바뀐 것만 읽어 표지 앞(요약)과 뒤(diff, 상한까지)로 나눈다.
# 행이 없어진 리포트는 지운다 — 화면은 DB 행이 있어야 연다(`issue_report.read`).

def _report_text(path):
    with open(path, "rb") as f:
        data = f.read(issue_report.MAX_REPORT_BYTES)
    text = data.decode("utf-8", "replace")
    i = text.find(REPORT_MARK)
    head, tail = (text, "") if i < 0 else (text[:i], text[i:])
    return clean_text(html_plain(head)), clean_text(html_plain(tail))[:REPORT_DIFF_MAX]


def _sync_reports(conn):
    src = _ro(tracker.DB_PATH)
    try:
        rows = [dict(r) for r in src.execute("SELECT id, issue_id, title, created FROM issue_report")]
    finally:
        src.close()
    have = doc_sigs(conn, (textindex.KIND_REPORT,))
    more = False
    batch, seen = _Batch(conn), set()
    for r in rows:
        iid, rid = r["issue_id"], r["id"]
        key = f"r:{iid}:{rid}"
        seen.add(key)
        path = issue_report.path_for(iid, rid)
        fs = _file_sig(path)
        rsig = doc_sig("r", r["title"], r["created"], fs, REPORT_DIFF_MAX)
        if have.get(key) == rsig:
            continue
        body, diff = ("", "")
        if fs is not None:
            try:
                body, diff = _report_text(path)
            except OSError:
                body, diff = ("", "")
        batch.put(textindex.KIND_REPORT, key, title=clean_text(r["title"]), body=body, diff=diff,
                  label=r["title"], href=f"/issues/{iid}/report/{rid}", at=r["created"],
                  meta={"iid": iid}, sig=rsig, cleaned=True)
        if _slice_over():
            more = True                       # 예산이 다 됐다 — 남은 행은 다음 틱(안 본 행의 문서는 지우지 않는다)
            break
    if more:
        return {**batch.counts(), "more": True}
    for key in have.keys() - seen:
        batch.drop(key)
    return batch.counts()


# ── 관제소 문서·매뉴얼(#2203) ──────────────────────────────────────────────────
#
# 관제소 문서(`docs_page.index_root()`)는 문서 한 행(제목·한 줄 설명)과 절마다 한 행이다. 절 가르기와 주소는 허브와
# 같은 `docsections.doc_info` 다. 파일 서명(`_file_sig`)은 **읽기를 건너뛰는 데만** 쓴다(note 의 `files`) — 행 서명은
# `upsert_doc` 기본(칸 내용)이다. 배포가 `docs/` 를 통째로 다시 깔아 파일 서명이 배포마다 바뀌는데, 행 서명에 넣으면
# 배포마다 문서 행이 모두 새 rowid 로 다시 들어가 최근 행부터 뽑는 후보에서 앞으로 뛴다(설계 6.2). 목록표 서명이
# 바뀌면(묶음이 바뀔 수 있다) 모든 문서를 다시 읽는다. 폴더를 못 읽으면 실패로 치고 행을 지우지 않는다.
#
# 매뉴얼은 문서 제공자의 선택 메서드 `search_sections(since)` 가 준다(핵심은 매뉴얼 경로·브랜드를 모른다). 제공자가
# 없는 실행(1회 실행, 플러그인이 꺼진 콘솔)은 행을 건드리지 않고 성공으로 선다 — 「싣는 중」이 끝없이 남지 않고,
# 검색 쪽은 제공자가 없으면 매뉴얼 행을 내지 않는다(설계 10.2 5항). 한 브랜드라도 못 읽은 회차(`partial`)는 지우지 않는다.
#
# 예산(`_slice_over`)은 무언가 쓴 걸음 뒤에만 본다 — 「더 있다」 회차는 note·서명을 남기지 않아 다음 회차가 처음부터
# 다시 훑는데, 이미 실은 문서는 쓰지 않고 지나가므로 회차마다 적어도 한 문서(한 행)씩 나아간다.

def _doc_keys(have, name):
    """지금 색인에 있는 그 문서의 키 — 문서 행과 절 행."""
    head = "doc:" + name
    return {k for k in have if k == head or k.startswith(head + "#")}


def _sync_docs(conn):
    root = docs_page.index_root()
    if not os.path.isdir(root):
        return {"error": f"관제소 문서 폴더를 못 읽었다: {root}"}
    docs = docs_page.console_docs(root)
    groups, _why = docs_page.hub_groups(docs, root)
    prev = _source_note(conn, "docs")
    prev_files = prev.get("files") if isinstance(prev.get("files"), dict) else {}
    index_sig = _file_sig(os.path.join(root, docs_page.INDEX_NAME))
    if (not docs or (index_sig is None and prev.get("index") is not None)) and not prev.get("gone"):
        # 배포(`rm -rf docs && cp -r`)의 틈 — 폴더는 있는데 문서가 0편이거나, 있던 목록표가 아직 없다. 이 회차는 통째로
        # 건넌다(지우지 않고, 묶음을 「분류 안 됨」으로 뒤집지 않는다). 다음 회차(60초 뒤)에도 그대로면 정말 비웠거나
        # 목록표를 뺀 것이라 그때는 지금처럼 돈다 — note 의 `gone` 이 그 한 번을 기억한다.
        return {"skipped": True, "note": json.dumps({**prev, "gone": True}, ensure_ascii=False)}
    full = index_sig != prev.get("index")
    have = {k for (k,) in conn.execute("SELECT key FROM doc WHERE kind LIKE ? AND kind != ?",
                                       (textindex.DOC_KIND_PREFIX + "%", textindex.KIND_MANUAL))}
    batch, seen, files = _Batch(conn), set(), {}
    for group, mine in groups:
        kind = textindex.doc_kind(group["key"])
        word = group.get("word") or "문서"
        for d in mine:
            name, title = d["name"], d["title"]
            path = os.path.join(root, name)
            fs = _file_sig(path)
            files[name] = fs
            old = _doc_keys(have, name)
            if not full and fs is not None and prev_files.get(name) == fs and ("doc:" + name) in old:
                seen |= old                   # 안 바뀐 파일 — 읽지 않고 지금 행을 본 것으로 친다
                continue
            before = batch.written
            info = docsections.doc_info(path)
            md = name.lower().endswith(".md")
            secs, keys = [], set()
            for sec in info.sections:
                key = f"doc:{name}#{sec.anchor}"
                if key in keys:
                    continue                  # 같은 주소가 또 나오면(손으로 쓴 html id) 처음 것만
                keys.add(key)
                secs.append(sec)
            batch.put(kind, "doc:" + name, title=title, label=title, body=info.lead, href=docs_page.doc_href(name),
                      meta={"word": word, "doc": title, "file": name, "n": len(secs),
                            "secs": [[s.heading, s.anchor, s.parent] for s in secs]})
            for sec in secs:
                batch.put(kind, f"doc:{name}#{sec.anchor}", title=sec.heading, label=sec.heading,
                          body=_md_plain(sec.text) if md else sec.text, href=docs_page.doc_href(name, sec.anchor),
                          meta={"word": word, "doc": title, "file": name, "parent": sec.parent, "level": sec.level})
            seen.add("doc:" + name)
            seen |= {f"doc:{name}#{s.anchor}" for s in secs}
            if batch.written > before and _slice_over():
                return {**batch.counts(), "more": True}   # 안 본 문서의 행은 지우지 않는다
    for key in have - seen:
        batch.drop(key)
    note = {"files": files, "index": index_sig}
    return {**batch.counts(), "note": json.dumps(note, ensure_ascii=False)}


def _sync_manual(conn):
    fn = plugin_registry.provider_method(docs_page.PROVIDER, "search_sections")
    if fn is None:
        return {"skipped": True}
    got = fn(since=source_sig(conn, "manual"))
    if not isinstance(got, dict) or not isinstance(got.get("sig"), str):
        return {"error": f"매뉴얼 제공자가 낸 꼴이 틀렸다: {type(got).__name__}"}
    sig, rows = got["sig"], got.get("rows")
    if rows is None:
        return {"sig": sig, "skipped": True}
    if not isinstance(rows, list):
        return {"error": f"매뉴얼 제공자의 rows 꼴이 틀렸다: {type(rows).__name__}"}
    partial = bool(got.get("partial"))
    have = doc_sigs(conn, (textindex.KIND_MANUAL,))
    batch, seen = _Batch(conn), set()
    for r in rows:
        rid = r.get("id") if isinstance(r, dict) else None
        if not isinstance(rid, str) or not rid:
            partial = True                    # 꼴이 틀린 행이 섞이면 지우기를 하지 않는다
            continue
        key = "doc:m:" + rid
        if key in seen:
            continue
        seen.add(key)
        title = str(r.get("title") or "")
        before = batch.written
        batch.put(textindex.KIND_MANUAL, key, title=title, label=title, body=str(r.get("body") or ""),
                  href=str(r.get("href") or ""),
                  meta={"word": "매뉴얼", "doc": str(r.get("doc") or ""), "brands": r.get("brands") or [],
                        "level": r.get("level")})
        if batch.written > before and _slice_over():
            return {**batch.counts(), "more": True}
    if not partial:
        for key in have.keys() - seen:
            batch.drop(key)
    note = {"brands": got.get("brands") or [], "partial": partial}
    return {**batch.counts(), "sig": sig, "note": json.dumps(note, ensure_ascii=False)}


# ── 플러그인 파일 갈래(개인 모드만) ─────────────────────────────────────────────
#
# `SEARCH_SOURCES` 갈래마다 `list_fn()` 전부와 `read_fn(id)`. 옛 200건 상한(`MAX_FILE_SCAN`)은 없다 — 색인은
# 질의마다가 아니라 주기마다 읽는다. 목록이 실패한 갈래의 문서는 지우지 않는다(「없음」 과 「못 봤음」 을 가른다).

def _sync_plugins(conn):
    have = {k: (s, kind) for k, s, kind in conn.execute(
        "SELECT key, sig, kind FROM doc WHERE kind LIKE ?", (textindex.PLUGIN_KIND_PREFIX + "%",))}
    batch, seen, failed, errors = _Batch(conn), set(), set(), []
    for branch, (_plugin, list_fn, read_fn, prefix) in list(plugin_registry.SEARCH_SOURCES.items()):
        kind = textindex.plugin_kind(branch)
        try:
            rows = list(list_fn())
        except Exception as e:                                  # noqa: BLE001 — 갈래 하나의 실패는 그 갈래만
            failed.add(kind)
            errors.append(f"{branch}: {type(e).__name__}: {e}")
            continue
        for m in rows:
            mid = m.get("id") if isinstance(m, dict) else None
            if mid in (None, ""):
                continue
            try:
                body = read_fn(mid) or ""
            except Exception:                                   # noqa: BLE001
                body = ""
            key = f"m:{branch}:{mid}"
            seen.add(key)
            batch.put(kind, key,
                      title=" ".join(str(x) for x in (m.get("title"), m.get("subject")) if x),
                      body=body, label=m.get("title") or str(mid), href=f"{prefix}/{mid}",
                      at=str(m.get("created", "") or "") or None, meta={"label": branch})
    for key, (_sig, kind) in have.items():
        if key not in seen and kind not in failed:
            batch.drop(key)
    out = batch.counts()
    if errors:
        out["error"] = "; ".join(errors)
    return out


# ── talk 캐시(개인 모드만, T3) ─────────────────────────────────────────────────
#
# 캐시(`talk.TALK_DIR` 아래 `*.txt`, 한 줄이 발화 하나)를 짓는 것은 talk 타이머뿐이다(결정 1) — 여기는 그
# 파일의 늘어난 꼬리를 자기 오프셋(`talk_ingest`)으로 읽기만 한다. 갱신 함수·스캔 DB·잠금은 부르지 않는다
# (전사 3.9GB 훑기를 콘솔 프로세스 밖에 두고, 산출물마다 쓰는 쪽을 하나로 둔다).
#
# 파일이 처음부터 다시 쓰였는지는 크기와 해시 둘로 가른다 — 타이머는 원본이 바뀌면 캐시를 0으로 자르고
# 다시 쓴다(`talk._one`). 해시는 **들인 데까지의** 앞 4KB 와 오프셋 바로 앞 4KB 창이다(`_talk_head`, `앞:창:mtime_ns`
# 꼴 — 크기가 오프셋과 같고 mtime 이 그대로면 파일을 열지 않는다. 회차마다 캐시 7천여 파일이라 해시가 회차 CPU
# 의 절반이었다). 앞만 재면 같은 세션의 앞부분을 그대로 둔 다시 쓰기에서 바뀐 가운데를 건너뛴다(리뷰 지적 5). 다시
# 쓰였으면 그 파일의 등장을 지우고 처음부터 읽는다. 옛 꼴(콜론 없는 앞 해시 하나)은 앞만 견주고 새 꼴로 고쳐
# 쓴다 — 배포 뒤 캐시 전부를 다시 읽지 않게.
#
# 같은 글(걷은 뒤의 sha1)은 문서 하나 `t:<해시>` 이고, 어느 세션의 언제·어느 역할로 나왔는지는 `talk_occ` 에
# 둔다(결정 6, X2). `copies` 는 그 글이 나온 서로 다른 세션 수, 문서의 `at`·`meta` 는 가장 최근 등장이다.
TALK_HEAD_BYTES = 4096
TALK_FLUSH = 2000                         # 문서를 다시 매기기 전에 모아 두는 글 수 — 첫 들이기의 되풀이를 줄인다
TALK_LABEL = 120
INJECTED_MAX_CHARS = 1500
INJECTED_COPIES = 3
# 주입 글의 머리말(결정 6, 설계 4.3 「대화 잡음」). user·sub-user 역할로만 나온 글에 건다.
INJECTED_HEADS = (
    "[Image: original", "Independent check — round", "You are reviewing one task's",
    "You are re-reviewing", "[SYSTEM NOTIFICATION", "The coordinator sent",
    "Another Claude session sent")
_USER_ROLES = frozenset({"user", talk.SUB_PREFIX + "user"})
# 슬래시 명령 래퍼 — 어느 명령을 쳤나는 신호라 talk 캐시가 일부러 남긴다(`talk.py` `_SKILL_BODY` 머리말).
# 여러 세션에 같은 글로 나오는 것이 정상이라 주입으로 숨기지 않는다.
_COMMAND_WRAPPER = "<command-name>"


def talk_injected(body, roles, copies):
    """주입 표식(결정 6) — user·sub-user 로만 나온 글이 1,500자를 넘거나, 머리말 목록으로 시작하거나,
    세 세션 이상에 나왔으면 참. assistant 가 한 번이라도 말한 글과 슬래시 명령 래퍼는 숨기지 않는다."""
    if not roles or not set(roles) <= _USER_ROLES or _COMMAND_WRAPPER in body:
        return False
    return (len(body) > INJECTED_MAX_CHARS or body.startswith(INJECTED_HEADS)
            or copies >= INJECTED_COPIES)


def _talk_files(root):
    """캐시 상대경로들(정렬). 점으로 시작하는 이름(스캔 DB·잠금)은 뺀다."""
    out, cut = [], len(os.path.join(root, ""))
    for cur, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        pre = os.path.join(cur, "")[cut:]                    # relpath 보다 싸다 — 회차마다 파일 7천여 개
        for name in files:
            if name.endswith(".txt") and not name.startswith("."):
                out.append(pre + name)
    return sorted(out)


def _sha1(b):
    return hashlib.sha1(b).hexdigest()


def _talk_head(f, off):
    """`off` 까지 들인 파일의 서명 `앞 4KB 해시:오프셋 앞 4KB 창 해시`. 파일 위치는 바뀐다."""
    f.seek(0)
    head = _sha1(f.read(min(TALK_HEAD_BYTES, off)))
    lo = max(0, off - TALK_HEAD_BYTES)
    f.seek(lo)
    return head + ":" + _sha1(f.read(off - lo))


def _talk_same(f, off, stored):
    """저장한 서명이 지금 파일의 `off` 까지와 같나(mtime 칸은 보지 않는다). 옛 꼴(앞 해시 하나)은 앞만 견준다."""
    parts = (stored or "").split(":")
    if len(parts) == 1:
        f.seek(0)
        return _sha1(f.read(min(TALK_HEAD_BYTES, off))) == stored
    return _talk_head(f, off) == ":".join(parts[:2])


_OCC_UPSERT = (
    "INSERT INTO talk_occ(hash, rel, sid, parent, role, at) VALUES (?,?,?,?,?,?)"
    " ON CONFLICT(hash, rel) DO UPDATE SET"
    " at = max(COALESCE(talk_occ.at, ''), COALESCE(excluded.at, '')),"
    # 한 세션 안에서 같은 글을 assistant 도 말했으면 그 역할이 남는다 — 주입으로 숨기지 않게
    " role = CASE WHEN talk_occ.role IN ('user', 'sub-user') THEN excluded.role ELSE talk_occ.role END")


class _TalkRound:
    """talk 한 회차 — 등장을 넣고, 건드린 글을 모아 문서를 다시 매긴다. 파일의 오프셋(`talk_ingest`)은 그
    파일이 건드린 글의 문서를 다 매긴 **뒤에** 쓴다 — 중간에 죽으면 그 파일을 다시 읽는다(등장 넣기는
    멱등이다)."""

    def __init__(self, conn):
        self.conn, self.batch = conn, _Batch(conn)
        self.hashes, self.texts, self.ingest = set(), {}, []
        self.files = self.lines = 0
        self.more = False

    def drop_rel(self, rel):
        self.hashes |= {r[0] for r in self.conn.execute("SELECT hash FROM talk_occ WHERE rel = ?", (rel,))}
        self.conn.execute("DELETE FROM talk_occ WHERE rel = ?", (rel,))

    def read(self, root, rel, prev):
        path = os.path.join(root, rel)
        try:
            st = os.stat(path)
        except OSError:
            return                                            # 읽는 사이 사라졌다 — 다음 회차가 본다
        size, mt = st.st_size, str(st.st_mtime_ns)
        if prev is not None and size == (prev[1] or 0) and (prev[2] or "").split(":")[2:] == [mt]:
            return                                            # 크기·mtime 이 그대로다 — 열지 않는다
        try:
            f = open(path, "rb")
        except OSError:
            return
        with f:
            off = 0
            if prev is not None:
                _psize, poff, phead = prev
                poff = poff or 0
                if size >= poff and _talk_same(f, poff, phead):
                    if size == poff:                          # 그대로인데 mtime·꼴이 다르다 — 서명만 고쳐 둔다
                        self.ingest.append((rel, size, poff, _talk_head(f, poff) + ":" + mt))
                        return                                # 늘어난 것이 없다 — 꼬리를 열지 않는다
                    off = poff
                else:
                    self.drop_rel(rel)                        # 다시 쓰였다 — 처음부터
            self.files += 1
            parsed = talk.parse_cache_rel(rel) or (None, None, None)
            _slug, sid, parent = parsed
            f.seek(off)
            for raw in f:
                if not raw.endswith(b"\n"):
                    break                                     # 쓰다 만 마지막 줄 — 다음 회차로
                if self.lines and _slice_over():
                    self.more = True                          # 예산이 다 됐다 — 이 줄부터 다음 틱
                    break
                off += len(raw)
                row = talk.parse_line(raw[:-1].decode("utf-8", "replace"))
                if row is None:
                    continue
                at, role, text = row
                body = clean_text(text)
                if not body:
                    continue
                h = _sha1(body.encode("utf-8"))
                self.texts.setdefault(h, body)
                self.hashes.add(h)
                self.conn.execute(_OCC_UPSERT, (h, rel, sid, parent, role, at))
                self.lines += 1
                time.sleep(0)
            head = _talk_head(f, off) + ":" + mt          # mtime 은 읽기 전 것 — 읽는 사이 자랐으면 다음 회차가 해시로 본다
        self.ingest.append((rel, size, off, head))
        if len(self.hashes) >= TALK_FLUSH:
            self.flush()

    def forget(self, rel):
        """캐시 파일이 없어졌다 — 그 등장과 오프셋을 지운다."""
        self.drop_rel(rel)
        self.ingest.append((rel, None, None, None))

    def flush(self):
        for h in sorted(self.hashes):
            self._doc(h)
        for rel, size, off, head in self.ingest:
            if size is None:
                self.conn.execute("DELETE FROM talk_ingest WHERE rel = ?", (rel,))
            else:
                self.conn.execute("INSERT OR REPLACE INTO talk_ingest(rel, size, off, head) VALUES (?,?,?,?)",
                                  (rel, size, off, head))
        self.hashes, self.texts, self.ingest = set(), {}, []

    def _doc(self, h):
        key = "t:" + h
        rows = self.conn.execute(
            "SELECT rel, sid, parent, role, at FROM talk_occ WHERE hash = ?"
            " ORDER BY COALESCE(at, '') DESC, rel DESC", (h,)).fetchall()
        if not rows:
            self.batch.drop(key)
            return
        body = self.texts.get(h)
        if body is None:
            got = self.conn.execute("SELECT body FROM doc WHERE key = ?", (key,)).fetchone()
            if got is None:
                return
            body = got[0]
        copies = len(rows)                                    # 등장은 (글, 캐시 파일)마다 한 행 = 세션마다
        rel, sid, parent, role, at = rows[0]
        slug = (talk.parse_cache_rel(rel) or (None,))[0]
        self.batch.put(textindex.KIND_TALK, key, title="", body=body, label=body[:TALK_LABEL],
                       at=at or None, copies=copies,
                       injected=talk_injected(body, {r[3] for r in rows}, copies),
                       meta={"sid": sid, "parent": parent, "slug": slug, "role": role, "rel": rel},
                       cleaned=True)


def _sync_talk(conn):
    root = talk.TALK_DIR
    prev = {r[0]: (r[1], r[2], r[3]) for r in conn.execute("SELECT rel, size, off, head FROM talk_ingest")}
    files = _talk_files(root) if os.path.isdir(root) else []
    rnd = _TalkRound(conn)
    for rel in sorted(set(prev) - set(files)):
        rnd.forget(rel)
    for rel in files:
        if rnd.more:
            break
        rnd.read(root, rel, prev.get(rel))
    rnd.flush()
    return {**rnd.batch.counts(), **({"more": True} if rnd.more else {}),
            "note": json.dumps({"files": len(files), "read": rnd.files, "lines": rnd.lines,
                                "sessions": conn.execute("SELECT count(DISTINCT sid) FROM talk_occ").fetchone()[0]})}


# ── 심볼(두 모드, T4) ───────────────────────────────────────────────────────────
#
# 0단계가 미룬 심볼 재생성(설계 8절 1단계 행, 결정 10). edge 저장소의 develop SHA 를 직접 읽고, 그 SHA 의 색인이
# 없으면 `git archive <sha>` 에서 `symbols.build` 가 읽는 종류(`SYMBOL_GLOBS`)만 `SEARCH_DIR` 안 임시 트리로 풀어
# `symbols.build(트리, out=<SEARCH_DIR 안 임시 파일>)` 로 짓고 `os.replace` 한 뒤 트리를 지운다 — **저장소·워크트리에는
# 아무것도 쓰지 않는다**. 이름 탭(`search._snapshot_candidates`)이 이 파일들을 code-cache 스냅샷과 한 후보 줄로
# 읽어 조상·뒤처진 수 최소로 고른다. 지금 develop 과 바로 앞 것, 둘만 남긴다.
#
# 처음엔 latest-develop 워크트리 HEAD 를 원천으로 삼았지만, 워크트리를 develop 으로 옮기는 타이머의 지연(이력
# p95 57초)에 색인기 주기가 더해져 「머지 뒤 60초」 를 넘었다 — 결정 10 이 미리 허용한 `git archive` 원천으로
# 옮겼다(결정 이력 31). 머지 → 심볼은 주기(15초) + 짓기다. `note` 의 `{develop, develop_seen, head, built, ms}`
# 로 실측이 그 지연을 잰다(`head` 는 지은 SHA — 이제 develop 과 같다).
SYMBOLS_SUFFIX = textindex.SYMBOLS_SUFFIX
SYMBOLS_KEEP = 2
SYMBOLS_TMP_STALE_SEC = 600               # 죽은 회차가 남긴 임시 파일 — 이보다 오래면 지운다
NO_DEVELOP = "edge 저장소의 develop 을 못 읽었다"
SYMBOL_GLOBS = ("*.java", "*.js", "*.py", "*.xml")    # `symbols._LANES`·화면 레인이 읽는 종류
SYMBOLS_TREE_PREFIX = ".symtree-"


def _source_note(conn, name):
    row = conn.execute("SELECT note FROM source_state WHERE name = ?", (name,)).fetchone()
    try:
        got = json.loads(row[0]) if row and row[0] else {}
    except ValueError:
        got = {}
    return got if isinstance(got, dict) else {}


def _stamp(path):
    try:
        return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(os.stat(path).st_mtime))
    except OSError:
        return None


def _prune_symbols(sdir, keep):
    """`keep`(지금 HEAD, 바로 앞 HEAD 순)을 먼저 남기고, 모자라면 새것부터 채워 `SYMBOLS_KEEP` 개만 둔다.
    오래된 임시 파일도 치운다."""
    built, now = [], time.time()
    for name in os.listdir(sdir):
        p = os.path.join(sdir, name)
        if name.startswith(".") and name.endswith(".tmp"):
            try:
                if now - os.stat(p).st_mtime > SYMBOLS_TMP_STALE_SEC:
                    os.unlink(p)
            except OSError:
                pass
            continue
        sha = name[:-len(SYMBOLS_SUFFIX)]
        if name.endswith(SYMBOLS_SUFFIX) and codecache.SHA40.match(sha):
            try:
                built.append((os.stat(p).st_mtime_ns, sha))
            except OSError:
                pass
    have = {sha for _m, sha in built}
    order = [k for k in keep if k in have]
    order += [sha for _m, sha in sorted(built, reverse=True) if sha not in order]
    for sha in order[SYMBOLS_KEEP:]:
        try:
            os.unlink(os.path.join(sdir, sha + SYMBOLS_SUFFIX))
        except FileNotFoundError:
            pass


def _sync_symbols(conn):
    spec = config.code_repo("edge")
    develop = None
    if spec is not None:
        try:
            develop = gitlog.resolve(spec["path"], spec["base"])
        except (gitlog.NotFound, gitlog.GitError):
            develop = None
    if not develop or not codecache.SHA40.match(develop):
        where = f'{spec["path"]} {spec["base"]}' if spec else "edge 저장소 없음"
        return {"error": f"{NO_DEVELOP} ({where})"}
    prev = _source_note(conn, "symbols")
    note = {"develop": develop,
            "develop_seen": prev.get("develop_seen") if prev.get("develop") == develop else _now(),
            "head": develop, "built": None, "ms": None}
    sdir = textindex.symbols_dir()
    os.makedirs(sdir, mode=0o700, exist_ok=True)
    path = os.path.join(sdir, develop + SYMBOLS_SUFFIX)
    if os.path.exists(path):
        note["built"] = _stamp(path)
        note["ms"] = prev.get("ms") if prev.get("head") == develop else None
    else:
        tag = f"{os.getpid()}.{threading.get_ident()}"
        tmp = os.path.join(sdir, f".{develop}{SYMBOLS_SUFFIX}.{tag}.tmp")
        tree = os.path.join(config.SEARCH_DIR, f"{SYMBOLS_TREE_PREFIX}{develop[:12]}.{tag}")
        t0 = time.monotonic()
        try:
            os.makedirs(tree, mode=0o700)
            codecache.archive(spec["path"], develop, tree, SYMBOL_GLOBS)
            t1 = time.monotonic()
            symbols.build(tree, out=tmp)
            os.replace(tmp, path)
            note["built"] = _stamp(path)
            note["ms"] = round((time.monotonic() - t0) * 1000, 1)
            note["archive_ms"] = round((t1 - t0) * 1000, 1)
        finally:
            shutil.rmtree(tree, ignore_errors=True)
            try:
                os.unlink(tmp)
            except FileNotFoundError:
                pass
    _prune_symbols(sdir, [develop, prev.get("head")])
    _prune_trees(config.SEARCH_DIR)
    return {"note": json.dumps(note, ensure_ascii=False)}


def _sync_changes(conn):
    """브랜치·워크트리 변경분(#1722 D5) — 원천 예산 안에서 모은 데까지 목록에 걸고 남으면 「더 있다」."""
    res = changesrc.sync(over=_slice_over)
    return {"more": res["more"], "note": json.dumps(res["note"], ensure_ascii=False)}


def _prune_trees(root):
    """죽은 회차가 남긴 임시 트리 — `SYMBOLS_TMP_STALE_SEC` 보다 오래면 지운다."""
    now = time.time()
    try:
        names = os.listdir(root)
    except OSError:
        return
    for name in names:
        if not name.startswith(SYMBOLS_TREE_PREFIX):
            continue
        p = os.path.join(root, name)
        try:
            if now - os.stat(p).st_mtime > SYMBOLS_TMP_STALE_SEC:
                shutil.rmtree(p, ignore_errors=True)
        except OSError:
            pass


# ── 이름 색인(두 모드, #1409 T4) ─────────────────────────────────────────────────
#
# 원천(`namesrc.parts()`)마다 버전을 보고 바뀐 원천만 항목을 다시 만든다. 항목이 실제로
# 바뀌었거나 아직 내건 색인이 없으면 새 `NameIndex` 를 짓고 게으른 표까지 채운 뒤 참조 하나를 바꿔 끼운다
# (`nameindex.publish`). 검색 경로는 `nameindex.current()` 로 읽기만 한다(설계 9.2). 디스크에 남기지 않는다 — 재기동
# 때 첫 회차가 다시 짓는다(설계 4.6). 회차 끝에 사람별 최근 기록의 보존 기간 지우기(`searchrecent.sweep`, 계획 결정 8)를
# 하루 한 번 돈다 — 마지막 지운 시각은 이 원천의 쪽지(`swept`)에 남는다.
_NAMES = namesrc.Memo()
_LISTS = {}                        # 화면 목록(`findlist.sync`)의 지난 버전
SWEEP_EVERY_SEC = 86400
# 콘솔이 켠다(`console._gc_tune`) — 내건 색인을 GC 밖에 둔다. 색인 항목(`Item` 18만여 개)은 tuple 하위 꼴이라 GC 가
# 추적을 풀지 않아, 기동 때 얼린(`gc.freeze`) 뒤에 지은 색인은 증분 GC 회차마다 훑여 15~44ms 멈춤을 만들었고
# 그 멈춤이 name 기여자의 20ms 마감을 넘겼다(결정 이력 52 — 마감 조각 전부가 GC 멈춤과 겹쳤다). 시험 프로세스는
# 얼리지 않는다(거짓 기본값).
GC_FREEZE = False
GC_FULL_EVERY_SEC = 86400
_GC_FULL_AT = None


def _gc_park(now=None):
    """내건 색인을 GC 밖에 둔다 — 젊은 세대만 거둔 뒤 얼린다(수 ms). 첫 얼림부터 하루가 지났으면 얼린 것을 풀고 전부
    거둔 뒤 다시 얼린다(약 150ms — 얼릴 때 마침 쓰레기였던 순환 객체가 영구 세대에 남는 것을 거둔다. 그 몫은 실제 요청
    흐름에서 1MB 안팎이라 더 자주 거두지 않는다, 이슈 #2168 실측). 첫 회차에
    전부 거두지 않는 것은 기동 직후 첫 질의가 그 멈춤에 걸리지 않게다. 얼리지 않는 프로세스면 None."""
    global _GC_FULL_AT
    if not GC_FREEZE:
        return None
    now = time.monotonic() if now is None else now
    if _GC_FULL_AT is None:
        _GC_FULL_AT = now
    full = now - _GC_FULL_AT >= GC_FULL_EVERY_SEC
    if full:
        gc.unfreeze()
        gc.collect()
        _GC_FULL_AT = now
    else:
        gc.collect(0)
    gc.freeze()
    return "full" if full else "young"


def _sync_lists(note):
    """화면 목록(`findlist`, 이슈 #20485 6-1)을 같은 회차에 맞춘다 — 실패는 쪽지에만 남고 이름 색인을 막지 않는다. 연결은 이름 원천이
    들고 사는 읽기 전용 연결이다(회차마다 새로 열면 스키마를 다시 읽는다, 이슈 #2147). 그 연결은 행이 튜플이라 원천이 이름으로 읽게
    잠깐 `sqlite3.Row` 로 바꾼다."""
    try:
        ro = namesrc._tracker_conn(_NAMES)
        prev, ro.row_factory = ro.row_factory, sqlite3.Row
        try:
            findlist.sync(_LISTS, ro)
        finally:
            ro.row_factory = prev
    except Exception as e:                                      # noqa: BLE001
        note["lists_error"] = f"{type(e).__name__}: {e}"
    table = findlist.current()
    if table is not None:
        note["lists"] = {k: len(v) for k, v in table.entries.items()}
        if table.error:
            note.setdefault("lists_error", table.error)


def _sync_names(conn):
    t0 = time.monotonic()
    prev = _source_note(conn, "names")
    changed = namesrc.refresh(_NAMES)
    note = {"built": prev.get("built"), "build_ms": prev.get("build_ms"), "swept": prev.get("swept")}
    if changed or nameindex.current() is None:
        t1 = time.monotonic()
        ix = namesrc.build(_NAMES, asof=_now())
        nameindex.publish(ix)
        _gc_park()
        if GC_FREEZE:                    # 콘솔에서만(시험 프로세스는 건드리지 않는다)
            malloctune.trim()
        note["built"] = _now()
        note["build_ms"] = round((time.monotonic() - t1) * 1000, 1)
        note["items"] = len(ix)
    else:
        note["items"] = len(nameindex.current())
    note["parts"] = namesrc.summary(_NAMES)
    _sync_lists(note)
    now = time.time()
    if not note.get("swept") or now - float(note["swept"]) >= SWEEP_EVERY_SEC:
        try:
            note["swept_rows"] = searchrecent.sweep(now)
            note["swept"] = now
        except Exception as e:                                  # noqa: BLE001 — 지우기 실패는 다음 회차에 다시
            note["sweep_error"] = f"{type(e).__name__}: {e}"
    note["ms"] = round((time.monotonic() - t0) * 1000, 1)
    return {"note": json.dumps(note, ensure_ascii=False)}


# ── 한 회차·잠금·스레드 ──────────────────────────────────────────────────────────

def _acquire_lock():
    """단일 쓰기 보장. 잡으면 파일 객체(닫으면 풀림 — 변수에 들고 있어야 한다), 못 잡으면 None."""
    os.makedirs(config.SEARCH_DIR, mode=0o700, exist_ok=True)
    f = open(os.path.join(config.SEARCH_DIR, LOCK_NAME), "w")
    try:
        fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


LIVE_SEARCH_DIR = wdhome.path("search")
LIVE_TRACKER_DB = wdhome.path("tracker.db")


def _real(path):
    return os.path.realpath(os.path.expanduser(path))


def pair_refusal(conn):
    """이 색인 파일의 짝 tracker 가 지금 원천(`tracker.DB_PATH`)이 아니면 거절 이유 한 줄, 맞으면 "" (#2152).

    짝은 (맺은 검색 폴더, tracker) 의 실제 경로 한 쌍이다 — 복원이 tracker 파일을 바꿔 끼워도 경로는 같다. 적힌 폴더가
    지금 폴더와 다르면 파일째 옮겨 온 것(사본 콘솔이 라이브 색인을 backup 으로 떠 온 꼴, `tests/live/README.md`)이라
    짝이 없는 것으로 보고 지금 원천으로 다시 맺는다. 짝이 없을 때 라이브 검색 폴더에 라이브가 아닌 tracker 가 맺으려
    하면 거절한다 — 짝 표가 생기기 전부터 있던 라이브 색인을 사본이 먼저 차지하지 못하게."""
    mine, here = _real(tracker.DB_PATH), _real(config.SEARCH_DIR)
    got = dict(conn.execute("SELECT k, v FROM pair WHERE k IN ('dir', 'tracker')").fetchall())
    if got.get("dir") == here and got.get("tracker"):
        if got["tracker"] == mine:
            return ""
        return (f"검색 폴더 {config.SEARCH_DIR} 는 tracker {got['tracker']} 의 색인이라 tracker {mine} 로는 쓰지 않는다"
                " — 사본 콘솔이면 WATCHDOG_SEARCH_DIR 를 사본 폴더로 줘라")
    if here == _real(LIVE_SEARCH_DIR) and mine != _real(LIVE_TRACKER_DB):
        return (f"라이브 검색 폴더 {config.SEARCH_DIR} 에 라이브가 아닌 tracker {mine} 로는 쓰지 않는다"
                " — 사본 콘솔이면 WATCHDOG_SEARCH_DIR 를 사본 폴더로 줘라")
    conn.executemany("INSERT OR REPLACE INTO pair(k, v) VALUES (?, ?)", (("dir", here), ("tracker", mine)))
    conn.commit()
    return ""


def _run_source(conn, src, budget=None):
    t0 = time.monotonic()
    res, err = {}, None
    _SLICE.until = None if budget is None else t0 + budget
    try:
        res = globals()["_sync_" + src.name](conn) or {}
        err = res.get("error")
        conn.commit()
    except Exception as e:                                      # noqa: BLE001 — 원천 하나의 실패는 그 원천만
        conn.rollback()
        err = f"{type(e).__name__}: {e}"
    finally:
        _SLICE.until = None
    more = bool(res.get("more")) and err is None
    mark_source(conn, src.name, error=err, sig=None if err or more else res.get("sig"), note=res.get("note"),
                partial=more)
    conn.commit()
    return {"error": err, "written": res.get("written", 0), "deleted": res.get("deleted", 0),
            "skipped": bool(res.get("skipped")), "more": more, "ms": round((time.monotonic() - t0) * 1000, 1)}


def sync_once(names=None, budget=None):
    """원천을 정한 순서대로 한 번씩 맞춘다 → `{"sources": {이름: 결과}}`. 잠금을 못 잡으면
    `{"skipped": "locked"}`(다른 쪽이 도는 중 — 조용히 건넌다), 색인 파일이 일시 오류(잠김)로 안 열리면
    `{"skipped": "busy: …"}`(지우지 않는다 — 다음 틱에 다시), 짝이 아닌 tracker 면 `{"refused": 이유}`(아무것도 쓰지
    않는다 — `pair_refusal`). `names` 로 원천을 고른다. `budget`(초)을 주면
    원천마다 그만큼만 돌고 남으면 결과에 `more` 가 선다(스레드 고리 — 1회 실행은 주지 않는다)."""
    lock = _acquire_lock()
    if lock is None:
        return {"skipped": "locked"}
    try:
        try:
            conn = connect_rw()
        except sqlite3.OperationalError as e:
            return {"skipped": f"busy: {e}"}
        try:
            why = pair_refusal(conn)
            if why:
                return {"refused": why}
            out = {}
            for src in sources():
                if names is None or src.name in names:
                    out[src.name] = _run_source(conn, src, budget)
            return {"sources": out}
        finally:
            conn.close()
    finally:
        lock.close()


def _loop(*, wait=time.sleep, clock=time.monotonic):
    """1초 틱, 원천별 주기. 첫 틱엔 모든 원천을 순서대로(첫 기동). 잠금을 못 잡았거나 색인 파일이 잠겨 건넌
    회차는 다음 틱에 다시 한다. 예산(`SLICE_SEC`) 안에 다 못 든 원천(`more`)도 주기를 기다리지 않고 다음 틱에 잇는다."""
    last = {}
    while True:
        now = clock()
        due = [s.name for s in sources() if s.name not in last or now - last[s.name] >= s.interval_sec]
        if due:
            try:
                res = sync_once(due, budget=SLICE_SEC)
            except Exception:                                   # noqa: BLE001 — 고리는 죽지 않는다
                traceback.print_exc()
                res = {}
            if "refused" in res:                                # 짝이 아니다 — 다시 해도 같다(#2152)
                print(f"search-indexer: 색인기를 멈춘다 — {res['refused']}", file=sys.stderr, flush=True)
                return
            if "skipped" not in res:
                got = res.get("sources") or {}
                for n in due:
                    if not (got.get(n) or {}).get("more"):
                        last[n] = now
        wait(TICK_SEC)


def start_thread():
    """콘솔이 뜰 때 부른다(`console._search_indexer`) — 데몬 스레드 `search-indexer`."""
    th = threading.Thread(target=_loop, name="search-indexer", daemon=True)
    th.start()
    return th


# ── 명령줄 ─────────────────────────────────────────────────────────────────────

def stats():
    """종류별 문서 수, 주입 표식 수, 파일 크기, 원천 상태."""
    path = textindex.db_path()
    if not os.path.exists(path):
        return {"missing": True}
    conn = _ro(path)
    try:
        docs = dict(conn.execute("SELECT kind, count(*) FROM doc GROUP BY kind").fetchall())
        injected = conn.execute("SELECT count(*) FROM doc WHERE injected").fetchone()[0]
        src = {r["name"]: {"asof": r["asof"], "error": r["error"], "note": r["note"]}
               for r in conn.execute("SELECT name, asof, error, note FROM source_state")}
        try:
            row = conn.execute("SELECT v FROM pair WHERE k = 'tracker'").fetchone()
        except sqlite3.OperationalError:                        # 짝 표가 생기기 전 파일(읽기 전용이라 못 만든다)
            row = None
    finally:
        conn.close()
    size = sum(os.path.getsize(path + s) for s in ("", "-wal") if os.path.exists(path + s))
    return {"missing": False, "docs": docs, "injected": injected, "bytes": size, "sources": src,
            "tracker": row[0] if row else None}


def main(argv=None):
    ap = argparse.ArgumentParser(prog="indexer.py", description="관제소 본문 색인기(이슈 #1382)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    once = sub.add_parser("once", help="원천을 한 번 맞춘다(잠금을 못 잡으면 건넌다)")
    once.add_argument("--only", default="", help="원천 이름을 쉼표로(기본: 이 모드의 원천 전부, 플러그인 제외)")
    sub.add_parser("stats", help="종류별 문서 수·파일 크기·원천 상태")
    a = ap.parse_args(argv)
    if a.cmd == "stats":
        print(json.dumps(stats(), ensure_ascii=False))
        return 0
    allowed = [s.name for s in sources() if s.name not in CONSOLE_ONLY]
    names = [n.strip() for n in a.only.split(",") if n.strip()] or allowed
    bad = [n for n in names if n not in allowed]
    if bad:
        print(f"indexer: 이 실행에서 못 도는 원천: {', '.join(bad)} — 쓸 수 있는 것: {', '.join(allowed)}"
              " (플러그인 갈래는 콘솔 프로세스에서만 돈다)", file=sys.stderr)
        return 2
    res = sync_once(names)
    print(json.dumps(res, ensure_ascii=False))
    if "refused" in res:
        print(f"indexer: 쓰지 않았다 — {res['refused']}", file=sys.stderr)
        return 2
    if "skipped" in res:
        return 0
    return 1 if any(v["error"] for v in res["sources"].values()) else 0


if __name__ == "__main__":
    import dbdoor
    import owner
    if sys.argv[1:2] == ["once"]:
        owner.require("indexer once")     # 주기 회차는 관제소 PC 만 돈다
    dbdoor.beside("indexer")              # DB 파일 곁에서 돈다 — DB 문을 안 지난다(이슈 #20676)
    sys.exit(main())
