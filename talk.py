#!/usr/bin/env python3
"""talk — 지난 **대화 발화**의 파생 캐시(이슈 #619 5단계).

관제소 검색이 닿지 못하던 자리가 둘이었다. 하나는 리포트 본문(4단계), 다른
하나가 여기 — "그때 내가 뭐라고 했더라"다. 원본은 `~/.claude/projects/**/*.jsonl`
세션 전사 3.7GB(2,487 파일, 2026-09-16 실측)인데 **그대로 rg 하면 못 쓴다**:
CLAUDE.md 에 있는 낱말 하나(`합격선`)가 2,449 파일에 걸리고 그 대부분이 매
세션 주입되는 시스템 리마인더 사본이다. 잡음이 신호를 덮는다.

그래서 **발화만 뽑아 따로 둔다**. 전사에서 발화가 차지하는 비율은 0.8%라
(표본 25파일 103MB 중 0.8MB) 캐시는 수십 MB 로 떨어진다. 검색은 이 캐시를
직접 훑지 않는다 — 본문 색인기(이슈 #1382)가 캐시 파일의 늘어난 꼬리를
`parse_line` 으로 읽어 `~/.watchdog/search` 의 대화 문서로 들이고, 돋보기는
그 색인을 읽는다.

**캐시 형태** — 한 줄이 발화 하나다:

    ~/.watchdog/talk/<프로젝트 슬러그>/<세션id>.txt
    ~/.watchdog/talk/<프로젝트 슬러그>/<부모 세션id>/<agent-….txt>   ← 부속 세션
    ~/.watchdog/talk/api/<세션id>.txt                                ← 다른 구동기의 세션(이슈 #20637)
    <ISO 시각>\\t<user|assistant|sub-user|sub-assistant>\\t<줄로 접은 발화>

**부모 세션을 경로에 담는 이유**: 서브에이전트가 누구 밑에서 돌았는지는 전사
**경로에만** 있다(`…/<부모 sid>/subagents/agent-….jsonl`). 행 안에는 없고
mangru FTS 에도 없다. 캐시를 만들 때 안 적어 두면 "누가 시킨 일인지"가 영영
안 보인다 — 검색 결과의 `#596 세션의 서브에이전트` 가 거기서 나온다.

**갱신은 증분**이다. `talk_scan` 표가 `(경로, mtime, size, 마지막 줄 오프셋)` 을
들고 바뀐 파일만 다시 읽는다(agmon 의 `file_scan_state` 와 같은 패턴). 주체는
`systemd/talk-index.timer.in`(10분) 하나다 — 본문 색인기도 이 모듈의 `refresh()`
를 부르지 않고 캐시를 읽기만 한다(같은 유닛의 다음 단계가 색인기 1회 실행이다).
**검색 경로는 `refresh()` 도 색인기도 부르지 않는다.** 돋보기가 무거운 일을 트리거하지 않는다는 기존 불변
(`search.py` 의 `_code`·`_snapshot` 주석, 회귀 테스트
`test_search_still_does_not_build_snapshot`)이 여기에도 그대로 선다.

**`talk_scan` 이 `tracker.db` 가 아니라 캐시 옆(`<캐시>/.scan.db`)에 사는 이유**:
둘은 한 몸이라 같이 사라져야 한다. 캐시만 지우고 스캔 상태가 남으면 "전부
최신" 이라 우기며 **영영 빈 캐시**가 된다. 같은 디렉터리에 두면 `rm -rf` 한
번이 둘 다 지우고 다음 tick 이 다시 만든다. 백업 대상이 아닌 것도 같은 이유다
(`state_backup.sources()` 는 담을 것만 적는 허용목록이라 여기를 안 적으면 그게
제외다 — 하루 144MiB 백업을 파생물로 늘릴 이유가 없다).

**원본이 사라져도 캐시는 남긴다.** 파생물이지만 원본이 없으면 다시 만들 수
없는 기록이라, 지우면 영영 없다. 대신 스캔 행도 남아 있어 쓸데없이 다시 읽지는
않는다.
"""
import contextlib
import fcntl
import json
import os
import re
import sqlite3
import sys
import time

import mirror
import wdhome

PROJECTS_DIR = os.environ.get("WATCHDOG_PROJECTS_DIR",
                              os.path.expanduser("~/.claude/projects"))
TALK_DIR = os.environ.get("WATCHDOG_TALK_DIR",
                          wdhome.path("talk"))
SCAN_DB = ".scan.db"          # 캐시 디렉터리 안 — 위 머리말의 "한 몸" 근거
LOCK_NAME = ".lock"
BUSY_TIMEOUT_SEC = 15
COMMIT_EVERY = 100            # 파일 몇 개마다 커밋하나 — 죽어도 다시 읽는 양의 상한

# 다른 구동기의 기록(`driver` 계약의 `rows`)이 담기는 슬러그. Claude 의 슬러그는 절대경로에서 와 `-` 로 시작하므로 안 겹친다.
DRIVER_SLUG = "api"
_SID_FILE = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\.jsonl")

# 담는 행. `type=="user"|"assistant"` 의 `message.content` 중 `type=="text"`
# 블록(content 가 문자열이면 그 자체)만이다. `tool_result`·`tool_use`·
# `thinking`·`attachment` 는 발화가 아니라 도구 왕복이라 안 담는다 — 도구 출력
# 검색은 이 판 밖이다(계획서 "판 밖").
TALK_TYPES = ("user", "assistant")
# 역할 칸. 부속 세션(서브에이전트)은 접두로 가른다 — 검색 결과에서 "사람이 한
# 말" 과 "심부름꾼이 한 말" 이 같은 무게로 섞이면 안 된다.
SUB_PREFIX = "sub-"

# 시스템 리마인더 — **이 캐시의 존재 이유**다. 세션마다 CLAUDE.md·메모리·훅
# 안내가 통째로 주입되는데, 그걸 담으면 낱말 하나가 수천 파일에 걸려 잡음이
# 신호를 덮는다. 닫는 태그가 없는 꼴(잘린 전사)도 있어 **열린 채로 끝나면
# 끝까지** 버린다 — 남기면 그 한 줄이 CLAUDE.md 전문이 된다.
_REMINDER = re.compile(r"<system-reminder>.*?</system-reminder>", re.S)
_REMINDER_OPEN = re.compile(r"<system-reminder>.*\Z", re.S)
_FOLD = re.compile(r"\s+")
# 스킬 본문 주입. 하네스가 스킬을 읽힐 때 **평범한 `type:"text"` user 블록**
# 으로 통째 밀어 넣으므로 `<system-reminder>` 그물에 안 걸린다 — 같은 잡음이
# 채널만 바꿔 남은 꼴이다. 실측(2026-09-16 전량 빌드): 2,472 세션 중 520 개
# 파일, 캐시의 **14.3MB / 21.5%**. 사람이 친 말이 아니고 검색 결과에서
# "내가 그때 뭐라고 했더라"를 통째로 덮으므로 버린다. `<command-name>` 래퍼는
# 반대로 **남긴다** — 어느 슬래시 명령을 쳤나는 신호다.
_SKILL_BODY = "Base directory for this skill:"


def scan_db_path():
    """스캔 DB 경로 — **호출 시점에** `TALK_DIR` 를 읽는다. 모듈 전역에 박으면
    테스트가 임시 경로로 돌려도 라이브 캐시를 만진다(`state_backup.sources()`
    와 같은 계약)."""
    return os.path.join(TALK_DIR, SCAN_DB)


def connect():
    """스캔 DB. 없으면 만든다 — 캐시 디렉터리째 지워지는 것이 정상 경로라
    `CREATE TABLE IF NOT EXISTS` 가 곧 복구다."""
    os.makedirs(TALK_DIR, mode=0o700, exist_ok=True)
    con = sqlite3.connect(scan_db_path(), timeout=BUSY_TIMEOUT_SEC)
    con.row_factory = sqlite3.Row
    con.execute("""CREATE TABLE IF NOT EXISTS talk_scan (
        path         TEXT PRIMARY KEY,   -- 전사 원본 절대경로
        mtime        REAL,               -- 원본 st_mtime — size 와 함께 "안 바뀜" 판정
        size         INTEGER,
        last_offset  INTEGER,            -- 마지막으로 **완결된** 줄의 끝 바이트
        cache        TEXT,               -- 캐시 상대경로(부모 세션이 여기 담긴다)
        cache_bytes  INTEGER,            -- 그때 캐시 파일 크기 — 재개 전 잔재를 자른다
        lines        INTEGER,            -- 캐시에 쓴 발화 줄 수(누적)
        seen         TEXT)""")
    con.commit()
    return con


def acquire_lock():
    """단일 실행 보장. 잡으면 파일 객체(닫으면 풀림), 못 잡으면 None.

    timer 가 도는 중에 사람이 손으로 한 번 더 돌리면 같은 캐시 파일에 두
    프로세스가 쓴다 — 줄이 섞이는 게 아니라 **offset 이 어긋나** 다음 회차가
    같은 발화를 다시 담는다. 반환값은 반드시 변수에 들고 있어야 한다(GC 가
    닫으면 락이 조용히 풀린다 — `merge_worker.acquire_lock` 과 같은 함정)."""
    os.makedirs(TALK_DIR, mode=0o700, exist_ok=True)
    f = open(os.path.join(TALK_DIR, LOCK_NAME), "w")
    try:
        fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


# ── 추출 ────────────────────────────────────────────────────────────────

def strip_reminders(text):
    """`<system-reminder>…</system-reminder>` 구획 제거(위 상수 머리말 참조)."""
    return _REMINDER_OPEN.sub("", _REMINDER.sub(" ", text or ""))


def fold(text):
    """개행·탭을 접어 한 줄로. **탭이 남으면 칸 구분이 무너진다** — 캐시 한 줄은
    `시각\\t역할\\t발화` 세 칸이라 발화 안의 탭이 네 번째 칸을 만든다."""
    return _FOLD.sub(" ", text or "").strip()


def texts(rec, *, keep_lines=False):
    """전사 한 행 → 발화 텍스트 목록(비면 빈 목록). `keep_lines` 면 공백을 접지 않고 줄바꿈을 살린다(앞뒤 공백만 걷는다) —
    강제 이어달리기 인계문이 옛 세션 글을 원문 꼴로 싣는다(이슈 #20300, `forcerelay.last_texts`).

    `content` 가 문자열인 꼴도 담는다 — 서브에이전트 작업지시서가 그 꼴이고
    (실측), 그건 도구 출력이 아니라 사람이 친 말과 같은 자리다. 리스트면
    `type=="text"` 블록만 — `tool_result`·`tool_use`·`thinking` 은 발화가 아니다.

    **최상위 `toolUseResult` 가 있는 행은 통째로 버린다.** 도구 결과를 실어
    나르는 행이라, 안에 텍스트 블록이 섞여 있어도 그건 명령의 출력이다.

    스킬 본문 주입 블록도 버린다 — `_SKILL_BODY` 머리말 참조."""
    if rec.get("type") not in TALK_TYPES:
        return []
    if rec.get("toolUseResult") is not None:
        return []
    content = (rec.get("message") or {}).get("content")
    if isinstance(content, str):
        raw = [content]
    elif isinstance(content, list):
        raw = [b.get("text") for b in content
               if isinstance(b, dict) and b.get("type") == "text"]
    else:
        return []
    out = []
    for t in raw:
        if not isinstance(t, str):
            continue
        if t.lstrip().startswith(_SKILL_BODY):
            continue
        line = strip_reminders(t).strip() if keep_lines else fold(strip_reminders(t))
        if line:
            out.append(line)
    return out


def extract(rec, *, sub=False):
    """전사 한 행 → `[(시각, 역할, 발화), …]`.

    `sub` 는 **파일 자리**에서 오는 판정이다(`subagents/` 밑). 행 자신의
    `isSidechain` 도 같이 본다 — 옛 꼴에서는 부속 대화가 부모 전사 안에
    그대로 들어 있다."""
    role = rec.get("type")
    if role not in TALK_TYPES:
        return []
    if sub or rec.get("isSidechain"):
        role = SUB_PREFIX + role
    ts = rec.get("timestamp") or ""
    return [(ts, role, t) for t in texts(rec)]


# ── 캐시 자리 ────────────────────────────────────────────────────────────

def cache_rel(src):
    """전사 원본 경로 → 캐시 **상대**경로. 꼴이 다르면 None.

    `<슬러그>/<세션id>.jsonl`                      → `<슬러그>/<세션id>.txt`
    `<슬러그>/<부모 sid>/subagents/agent-….jsonl`  → `<슬러그>/<부모 sid>/agent-….txt`
    `<슬러그>/<부모 sid>/subagents/workflows/<wf>/agent-….jsonl`
                                       → `<슬러그>/<부모 sid>/workflows/<wf>/agent-….txt`
    `PROJECTS_DIR` 밖의 `<세션 UUID>.jsonl`(다른 구동기의 기록)   → `api/<세션id>.txt`
    거울의 `projects/` 아래(다른 PC 의 기록, 이슈 #20676)는 `PROJECTS_DIR` 아래와 같다.

    마지막 꼴도 경로만 보고 정한다 — 대화 목록 찾기(`plainlist`)가 행마다 부르는데 구동기에 물으면 그만큼 늦는다.
    부모를 경로에 담으므로 검색 히트 하나만 있으면 계보가 나온다 — 표를 한 번
    더 물을 필요가 없다(검색 경로는 DB 를 안 여는 쪽이 싸다).

    **`subagents/` 밑이 한 겹이라고 보면 안 된다**(2026-09-16 실측): 워크플로가
    띄운 서브에이전트는 `subagents/workflows/<wf_…>/` 밑에 산다. 한 겹만 받으면
    그 84개가 캐시에서 통째로 빠지는데, 빠진 것은 세어지지 않아 아무도 모른다.
    가운데 칸은 그대로 옮겨 담는다 — 접으면 같은 이름이 부딪힌다."""
    top = mirror.root() + os.sep
    if src.startswith(top):
        parts = src[len(top):].split(os.sep)
        if len(parts) < 3 or parts[1] != "projects":
            return None
        parts = parts[2:]
    else:
        try:
            rel = os.path.relpath(src, PROJECTS_DIR)
        except ValueError:
            return None
        parts = rel.split(os.sep)
    if parts[0] == ".." and _SID_FILE.fullmatch(parts[-1]):
        return os.path.join(DRIVER_SLUG, parts[-1][:-len(".jsonl")] + ".txt")
    if ".." in parts or not parts[-1].endswith(".jsonl"):
        return None
    stem = parts[-1][:-len(".jsonl")]
    if len(parts) == 2:
        return os.path.join(parts[0], stem + ".txt")
    if len(parts) >= 4 and parts[2] == "subagents":
        return os.path.join(parts[0], parts[1], *parts[3:-1], stem + ".txt")
    return None


def parse_cache_rel(rel):
    """캐시 상대경로 → `(슬러그, 세션id, 부모 세션id)`. 부모가 없으면 None.

    6단계(대화 갈래)가 결과 행에 `#596 세션의 서브에이전트` 를 달 때 쓰는 유일한
    출처다 — 부모 id 는 전사 경로에만 있었고, 그 정보가 사는 자리가 이제 여기다."""
    parts = (rel or "").split(os.sep)
    if not parts or not parts[-1].endswith(".txt"):
        return None
    if len(parts) == 2:
        return parts[0], parts[-1][:-4], None
    if len(parts) >= 3:
        # 세 칸 이상이면 둘째 칸이 언제나 부모다 — 워크플로 서브에이전트는
        # 그 밑에 칸이 더 있지만(`workflows/<wf_…>`) 부모 자리는 안 움직인다.
        return parts[0], parts[-1][:-4], parts[1]
    return None


def parse_line(raw):
    """캐시 한 줄 `시각\t역할\t발화` → `(시각, 역할, 발화)`. 꼴이 다르거나 발화가 비면 None.

    읽는 쪽이 둘이다 — 옛 대화 갈래(`search`)와 본문 색인기(`indexer` 의 talk 원천, 이슈 #1382). 캐시
    꼴을 정하는 이 모듈이 읽는 법도 하나로 든다."""
    parts = (raw or "").split("\t", 2)
    return tuple(parts) if len(parts) == 3 and parts[2] else None


def cache_path(src):
    rel = cache_rel(src)
    return os.path.join(TALK_DIR, rel) if rel else None


def sources():
    """훑을 전사 파일 목록(절대경로, 정렬). 캐시 자리를 못 잡는 꼴은 뺀다. 다른 PC 의 거울(이슈 #20676)도 훑고, 같은 세션이 여러 곳에
    있으면 하나만 낸다(`transcript.one_copy`)."""
    far = [(mirror.pc_at(d), _walk(d)) for d in mirror.walk_roots()]
    if not far:
        return sorted(_walk(PROJECTS_DIR) + _driver_sources())
    import transcript                                   # 늦게 — 검색 경로가 이 모듈을 싣는다
    roots = [(pc, [(_after_slug(cache_rel(p)), _size(p), p) for p in files]) for pc, files in (("", _walk(PROJECTS_DIR)), *far)]
    return sorted(transcript.one_copy(roots) + _driver_sources())


def _after_slug(rel):
    return rel.partition(os.sep)[2]


def _walk(top):
    import herask_db                                    # 늦게 — 이 모듈은 평소 트래커를 안 싣는다
    # 「여기서 묻기」의 기록에는 읽던 글 전문이 든다 — 검색에 들어가면 두는 날이 지나도 캐시에 남는다(이슈 #20628)
    skip = os.path.basename(herask_db.transcript_dir())
    out = []
    for root, dirs, files in os.walk(top):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d != skip]
        for name in files:
            if not name.endswith(".jsonl"):
                continue
            p = os.path.join(root, name)
            if cache_rel(p):
                out.append(p)
    return out


def _driver_sources():
    """다른 구동기의 기록 파일. 못 물으면 사유를 남기고 뺀다 — 담아 둔 캐시와 스캔 행은 그대로라 다음 회차가 잇는다."""
    import driver                                       # 늦게 — 검색 경로가 이 모듈을 싣는다
    out = []
    try:
        for d in driver.others():
            out += [p for sid in d.row_names() if (p := d.rows(sid)) and cache_rel(p)]
    except Exception as e:  # noqa: BLE001
        driver.say(f"[talk] 구동기에 기록 목록을 못 물어 이번에는 뺀다: {e}")
    return out


# ── 갱신 ────────────────────────────────────────────────────────────────

def _size(path):
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def _scan_rows(con):
    return {r["path"]: r for r in con.execute("SELECT * FROM talk_scan")}


def _copies(rows):
    """스캔 행들 → `{프로젝트 폴더를 뺀 자리: [(원본 경로, 캐시 자리)]}`. 거울을 담은 적도 없고 지금도 없으면 빈 표다."""
    if not mirror.walk_roots() and not any(mirror.pc_at(p) for p in rows):
        return {}
    out = {}
    for path, r in rows.items():
        out.setdefault(_after_slug(r["cache"] or ""), []).append((path, r["cache"] or ""))
    return out


def _kept(srcs, copies):
    """`srcs` 가운데 안 담을 것 — 다른 PC 에서 담은 같은 자리의 캐시가 있고 그 원본은 이미 없는데, 그 세션이 이 기록의 PC 에 산다고 세션 행이
    말하지 않는 것이다. 원본이 정리된 세션은 캐시가 하나뿐인 사본이라, 같은 번호로 올라온 남의 글에 내주면 되찾을 데가 없다."""
    if not copies:
        return set()
    import transcript                                   # 늦게 — 검색 경로가 이 모듈을 싣는다
    asked = {}
    for src in srcs:
        key = _after_slug(cache_rel(src))
        if any(mirror.pc_at(p) != mirror.pc_at(src) and not os.path.exists(p) for p, _cache in copies.get(key, ())):
            asked[src] = transcript.key_sid(key)
    home = transcript.homes(set(asked.values()))
    return {src for src, sid in asked.items() if home[sid] != mirror.pc_at(src)}


def _drop_other_copies(con, src, copies):
    """`src` 를 캐시에 담은 뒤, 다른 뿌리(이 PC 또는 다른 PC)에서 담았던 같은 세션의 스캔 행과 캐시를 지운다 — 남으면 한 세션이 둘로
    세어지고, 그 PC 의 것으로 되돌아올 때 옛 오프셋에서 이어 붙는다."""
    rel = cache_rel(src)
    for path, old in copies.get(_after_slug(rel), ()):
        if mirror.pc_at(path) == mirror.pc_at(src):
            continue
        con.execute("DELETE FROM talk_scan WHERE path = ?", (path,))
        if old and old != rel:
            with contextlib.suppress(OSError):
                os.unlink(os.path.join(TALK_DIR, old))


def _one(src, row):
    """파일 하나를 증분 추출 → `(마지막 오프셋, 캐시 크기, 새 줄 수, 누적 줄 수)`.
    안 바뀐 파일이면 None 을 낸다(열지도 않는다).

    재개 판정은 셋이 모두 맞을 때만이다 — 원본이 **줄지 않았고**, 캐시가
    기록된 크기보다 **작지 않고**, 스캔 행이 있을 때. 하나라도 어긋나면 처음부터
    다시 만든다: 전사는 append-only 지만 회전·재생성이 없다고 보장할 수 없고,
    틀린 자리에서 이어 붙이면 **가운데가 빈 캐시**가 된다(검색은 그걸 모른다).

    재개할 땐 캐시를 기록된 크기로 **자르고** 시작한다. 캐시를 쓰고 DB 를
    커밋하기 전에 죽으면 그 줄들이 남아 있는데, 다음 회차가 같은 오프셋에서
    다시 읽으므로 자르지 않으면 같은 발화가 두 번 들어간다."""
    st = os.stat(src)
    dst = cache_path(src)
    if dst is None:
        return None
    cache_now = _size(dst)
    if (row is not None and st.st_size == row["size"] and st.st_mtime == row["mtime"]
            and cache_now == row["cache_bytes"]):
        return None                    # 원본도 캐시도 그대로다
    resume = (row is not None and st.st_size >= (row["last_offset"] or 0)
              and cache_now >= (row["cache_bytes"] or 0))
    start = (row["last_offset"] or 0) if resume else 0
    kept = (row["lines"] or 0) if resume else 0
    if resume:
        if cache_now > (row["cache_bytes"] or 0):
            os.truncate(dst, row["cache_bytes"] or 0)
    elif cache_now:
        os.truncate(dst, 0)            # 다시 만든다 — 옛 내용이 남으면 두 겹이 된다
    sub = parse_cache_rel(cache_rel(src))[2] is not None
    off, new, out = start, 0, None
    try:
        with open(src, "rb") as f:
            f.seek(start)
            for raw in f:
                if not raw.endswith(b"\n"):
                    break              # 쓰는 중인 마지막 줄 — 다음 회차에 다시 읽는다
                off += len(raw)
                try:
                    rec = json.loads(raw.decode("utf-8", "replace"))
                except ValueError:
                    continue           # 깨진 줄 하나가 그 세션을 통째로 버리게 두지 않는다
                if not isinstance(rec, dict):
                    continue
                for ts, role, text in extract(rec, sub=sub):
                    if out is None:
                        os.makedirs(os.path.dirname(dst), mode=0o700, exist_ok=True)
                        out = open(dst, "ab" if resume else "wb")
                        os.chmod(dst, 0o600)   # 전사엔 무엇이든 들어 있다 — 토큰 파일과 같은 권한
                    out.write(("%s\t%s\t%s\n" % (ts, role, text)).encode("utf-8"))
                    new += 1
    finally:
        if out is not None:
            out.close()
    return off, _size(dst), new, kept + new


def refresh(now=None):
    """바뀐 전사만 증분 추출 → `(훑은 파일 수, 다시 읽은 파일 수, 새 발화 줄 수)`.

    락을 못 잡으면 `(0, 0, 0)` — 이미 도는 회차가 있다는 뜻이라 조용히 물러난다
    (실패가 아니다)."""
    lock = acquire_lock()
    if lock is None:
        return 0, 0, 0
    try:
        # 시각 꼴은 `tracker._now()` 와 같다 — 화면이 `ui.ts()` 로 "N분 전" 을
        # 내려면 관제소 안 시각이 한 꼴이어야 한다.
        now = now or time.strftime("%Y-%m-%dT%H:%M:%S")
        con = connect()
        try:
            rows = _scan_rows(con)
            copies = _copies(rows)
            seen = touched = added = 0
            srcs = sources()
            kept = _kept(srcs, copies)
            for src in srcs:
                seen += 1
                if src in kept:
                    continue
                try:
                    res = _one(src, rows.get(src))
                except OSError:
                    continue           # 읽는 중 사라진 파일 — 다음 회차에 다시 본다
                if res is None:
                    continue
                off, cbytes, new, total = res
                st = os.stat(src)
                con.execute(
                    "INSERT OR REPLACE INTO talk_scan"
                    "(path, mtime, size, last_offset, cache, cache_bytes, lines, seen)"
                    " VALUES(?,?,?,?,?,?,?,?)",
                    (src, st.st_mtime, st.st_size, off, cache_rel(src), cbytes,
                     total, now))
                if copies:
                    _drop_other_copies(con, src, copies)
                touched += 1
                added += new
                if touched % COMMIT_EVERY == 0:
                    con.commit()
            con.commit()
            return seen, touched, added
        finally:
            con.close()
    finally:
        lock.close()


def indexed_at():
    """캐시가 마지막으로 갱신된 시각(ISO)과 세션 수 `(seen, n)`. 없으면 `("", 0)`.

    `stats()` 와 갈라 둔 이유는 **디렉터리를 안 걷기 위해서**다. 검색 조각은
    타이핑마다 도는데 `stats()` 는 캐시 크기를 재려고 2,500 파일을 stat 한다 —
    화면에 쓰는 것은 신선도 한 줄뿐이라 그 값을 위해 그 비용을 낼 이유가 없다."""
    try:
        con = sqlite3.connect("file:%s?mode=ro" % scan_db_path(), uri=True,
                              timeout=BUSY_TIMEOUT_SEC)
    except sqlite3.Error:
        return "", 0
    try:
        n, seen = con.execute(
            "SELECT COUNT(*), MAX(seen) FROM talk_scan").fetchone()
    except sqlite3.Error:
        return "", 0
    finally:
        con.close()
    return seen or "", n or 0


def stats():
    """`(세션 수, 발화 줄 수, 캐시 바이트, 마지막 갱신)` — 화면의 "색인 N분 전"
    재료. 파일을 안 읽고 스캔 표만 본다."""
    try:
        con = sqlite3.connect("file:%s?mode=ro" % scan_db_path(), uri=True,
                              timeout=BUSY_TIMEOUT_SEC)
    except sqlite3.Error:
        return 0, 0, 0, ""
    try:
        n, lines, seen = con.execute(
            "SELECT COUNT(*), COALESCE(SUM(lines), 0), MAX(seen) FROM talk_scan"
        ).fetchone()
    except sqlite3.Error:
        return 0, 0, 0, ""
    finally:
        con.close()
    total = 0
    for root, _dirs, files in os.walk(TALK_DIR):
        for name in files:
            if name.endswith(".txt"):
                total += _size(os.path.join(root, name))
    return n or 0, lines or 0, total, seen or ""


if __name__ == "__main__":
    import dbdoor
    import owner
    cmd = sys.argv[1] if len(sys.argv) > 1 else "refresh"
    if cmd == "refresh":
        owner.require("talk refresh")     # 주기 회차는 관제소 PC 만 돈다
    dbdoor.beside("talk")                 # DB 파일 곁에서 돈다 — DB 문을 안 지난다(이슈 #20676)
    if cmd == "refresh":
        t0 = time.monotonic()
        files, touched, added = refresh()
        print("talk: 파일 %d · 다시 읽음 %d · 새 발화 %d · %.1fs"
              % (files, touched, added, time.monotonic() - t0))
    elif cmd == "stats":
        n, lines, total, seen = stats()
        print("talk: 세션 %d · 발화 %d줄 · %.1fMB · 마지막 %s"
              % (n, lines, total / 1048576.0, seen or "-"))
    else:
        print("사용법: talk.py [refresh|stats]", file=sys.stderr)
        sys.exit(2)
