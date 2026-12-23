"""팀 번호대의 상한(이슈 #2294 판 B 3.5) — 상한 값의 유일한 자리.

팀 서버는 일곱 표(이슈, 리포트, 결정, 첨부, 할 일, 로그, 커밋)에 「시작 번호 ~ 상한」 번호대 안에서 번호를
매기고, 개인 콘솔의 다음 번호는 각 상한 + 1 이다. 그래서 두 번호 공간이 겹치지 않는다. 상한을 읽는 곳은
모두 `ceilings()` 를 부른다 — 서버는 `ceilings(sitecfg.get("server.ceilings"))`, 판 C 의 설치는 `ceilings()`.
`config.issue_id_ceiling()` 같은 두 번째 입구를 두지 않는다.

**기본값을 바꾸지 마라.** 전환한 뒤에는 개인 번호가 모든 PC 에서 상한 바로 위에서 시작하므로 올릴 길이 없다.
리포트만 판 C 의 200,000 에서 2,000,000 으로 올렸다(다섯 사람이 모든 리포트를 팀 이슈에 올려도 35년, 판 B 3.5).

맨 위에서는 표준 라이브러리만 싣는다 — 서버(`server/`)와 콘솔이 함께 싣기 때문이다. 합류(판 C 작업 1)가 더한 함수는
받은 연결에 날 SQL 로만 묻고, `reserve` 와 `issue_start` 만 함수 안에서 `tracker` 와 `sitecfg` 를 싣는다(서버는 둘을 부르지 않는다).
"""
import json

RANGES_KEY = "team.ranges"

CEILINGS = {
    "issue": 20_000,
    "issue_report": 2_000_000,
    "issue_decision": 1_000_000,
    "issue_file": 1_000_000,
    "human_todo": 1_000_000,
    "issue_log": 10_000_000,
    "issue_commit": 10_000_000,
}

TABLES = tuple(CEILINGS)


def ceilings(overrides=None):
    """`CEILINGS` 에 `overrides`(표 이름 → 상한)를 덮은 새 사전. 모르는 표·양의 정수가 아닌 값은 ValueError —
    사이트 설정의 오타가 조용히 기본값으로 떨어지면 번호대가 콘솔과 어긋난 채로 뜬다."""
    out = dict(CEILINGS)
    if overrides is None:
        return out
    if not isinstance(overrides, dict):
        raise ValueError(f"상한 덮기는 표 이름 → 정수 사전이다: {overrides!r}")
    for table, value in overrides.items():
        if table not in CEILINGS:
            raise ValueError(f"번호대가 없는 표다: {table!r}(받는 표: {', '.join(CEILINGS)})")
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError(f"{table} 의 상한은 1 이상의 정수다: {value!r}")
        out[table] = value
    return out


# ── 합류(이슈 #2294 판 C 3.1) ─────────────────────────────────────────

def ranges_of(conn):
    """합류한 콘솔의 번호대 `{표: (첫 번호, 상한)}` — `setting` 의 `team.ranges`(JSON `{표: [첫, 상한]}`).
    없거나 깨졌거나 `setting` 표 자체가 없으면(서버 DB 가 아닌 아주 옛 DB) None."""
    try:
        r = conn.execute("SELECT value FROM setting WHERE key=?", (RANGES_KEY,)).fetchone()
    except Exception:  # sqlite3.Error 의 어느 갈래든 — 이 함수는 판정이라 던지지 않는다
        return None
    if r is None:
        return None
    try:
        data = json.loads(r[0])
    except (TypeError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    out = {}
    for table, pair in data.items():
        if (table not in CEILINGS or not isinstance(pair, (list, tuple)) or len(pair) != 2
                or any(isinstance(v, bool) or not isinstance(v, int) for v in pair)):
            return None
        out[table] = (pair[0], pair[1])
    return out or None


def joined(conn):
    """이 DB 의 콘솔이 팀에 합류했나 — `team.ranges` 가 있으면 참."""
    return ranges_of(conn) is not None


def in_range(ranges, table, value):
    """순수 판정 — `value` 가 `ranges[table]` 의 「첫 ~ 상한」 안인가. 표가 없거나 정수가 아니면 거짓."""
    pair = (ranges or {}).get(table)
    if pair is None or isinstance(value, bool) or not isinstance(value, int):
        return False
    return pair[0] <= value <= pair[1]


def is_team_id(conn, table, value):
    """번호대 판정의 유일한 함수 — 합류 안 했으면(`team.ranges` 없음) 늘 거짓, 서버 DB 에서도 거짓이다."""
    ranges = ranges_of(conn)
    return ranges is not None and in_range(ranges, table, value)


def personal_first(table):
    """개인 번호대의 첫 번호 — 상한 + 1."""
    return CEILINGS[table] + 1


def issue_start():
    """이 콘솔의 새 이슈가 시작할 번호 — 사이트 설정 `[instance] issue_start`, 없으면 `personal_first("issue")`(이슈 #20637).

    한 사람이 관제소를 여러 벌 쓸 때 이슈 번호만 보고 어느 벌의 것인지 가리려고 벌린다. 개인 번호대보다 작으면 서버
    번호대와 겹치므로 ValueError 다. `personal_first` 는 개인 번호대의 경계라 이 값을 따르지 않는다."""
    import sitecfg  # 서버는 부르지 않는다 — 함수 안에서만 싣는다
    first = personal_first("issue")
    v = sitecfg.get("instance.issue_start")
    if v is None:
        return first
    if isinstance(v, bool) or not isinstance(v, int) or v < first:
        raise ValueError(f"site.toml 의 [instance] issue_start 는 {first} 이상의 정수여야 한다({first - 1} 까지는 팀 서버의 번호다)"
                         f" — {sitecfg.site_path()}: {v!r}")
    return v


def reserve(conn, *, commit=True):
    """일곱 표의 다음 번호를 각 상한 + 1 로, 이슈는 `issue_start()` 로 올린다(`tracker.bump_next_id` — 내려가지 않으니 두 번 불러도 같다).
    한 번에 커밋한다(`commit=False` 면 호출자가). 표마다 다음 번호를 돌려준다. 합류 전에 반드시 부른다 — 이 뒤로 이
    콘솔이 만드는 행은 서버 번호대 위에 선다."""
    import tracker  # 서버는 부르지 않는다 — 함수 안에서만 싣는다
    firsts = {t: personal_first(t) for t in TABLES} | {"issue": issue_start()}  # 틀린 설정은 쓰기 전에 거절한다
    for table, first in firsts.items():
        tracker.bump_next_id(conn, table, first, commit=False)
    if commit:
        conn.commit()
    return {t: _next_number(conn, t) for t in TABLES}


def _next_number(conn, table):
    """`sqlite_sequence` 다음 번호 — 행이 없으면 1."""
    r = conn.execute("SELECT seq FROM sqlite_sequence WHERE name=?", (table,)).fetchone()
    return (int(r[0]) if r is not None and r[0] is not None else 0) + 1


def check_join(conn, ranges):
    """합류해도 되나 — 어긋남 줄의 목록(빈 목록 = 통과). 읽기만 한다. 표마다
    ① 서버 상한이 이 콘솔 값과 다르다 ② 서버 번호대 안에 로컬 행이 있다 ③ 다음 번호가 서버 상한 이하다."""
    lines = []
    for table in TABLES:
        pair = ranges.get(table)
        if pair is None:
            lines.append(f"{table}: 서버가 번호대를 알리지 않았다")
            continue
        first, ceiling = pair
        if ceiling != CEILINGS[table]:
            lines.append(f"{table} 의 서버 상한 {ceiling} ≠ 이 콘솔 {CEILINGS[table]}")
            continue
        n, lowest = conn.execute(f"SELECT COUNT(*), MIN(id) FROM {table} WHERE id BETWEEN ? AND ?",
                                 (first, ceiling)).fetchone()
        if n:
            lines.append(f"{table} 에 서버 번호대({first}~{ceiling}) 안의 로컬 행 {n}개(가장 작은 번호 {lowest})")
        nxt = _next_number(conn, table)
        if nxt <= ceiling:
            lines.append(f"{table} 다음 번호 {nxt} 가 상한 {ceiling} 이하 — reserve 를 먼저")
    return lines
