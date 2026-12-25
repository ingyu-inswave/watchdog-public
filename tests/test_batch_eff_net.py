"""배치 v2 불변식의 그물(이슈 #146, 리뷰 라운드 1 반영).

`batch_job` 의 `dow`·`at`·`last_run`·`dow_override`·`at_override` 는
**죽은 칸**이다 — 값은 스케줄로 옮겼고, 컬럼만 롤백 대비로 남겼다(SQLite
컬럼 삭제는 표 재작성이라 편도가 된다). 죽은 칸은 지워진 칸보다 위험하다:
새 코드가 `job["at"]` 을 한 번 읽으면 화면이 말하는 시각과 도는 시각이
갈리고, 그 어긋남은 목요일 아침에야 드러난다.

같은 모양의 처방이 이 저장소에 이미 있다 — `test_notify_net.py` 가
`publish.publish()` 직접 호출을 소스 전역 스캔으로 막는다.

**리뷰 라운드 1 결함 3건과 대응**(전문은 task-6-report.md):
1. 이름 검사가 `job`/`jobN` 만 알아 `j` 관용구(batch.py:332,711 이미 실존)를
   놓쳤다 — `_PAT` 의 이름 쪽에 `j` 를 추가했다. 이름 기반 검사가 근본적으로
   "어떤 이름이든" 을 다 못 잡는다는 한계는 남는다(예: `row["at"]` 처럼
   출처 추적이 안 되는 매개변수) — 이건 스케줄 값도 같은 키 이름(`sched["at"]`)
   을 정당하게 쓰기 때문에 이름을 버리면 그쪽을 오탐한다. task-6-report.md
   가 이 잔여 구멍을 실측하고 명시한다.
2. `_PAT` 의 키 쪽이 `at`·`dow`·`last_run` 만 알고 `at_override`·
   `dow_override` 를 몰랐다 — 키 목록에 추가했다.
3. 원시 SQL(`conn.execute("SELECT at,dow FROM batch_job...")` 후
   `row["at"]`)은 AST 함수 스캔을 완전히 우회한다 — 별도 정규식 검사
   (`test_no_raw_sql_selects_dead_columns_from_batch_job`)를 추가했다."""
import ast
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from helpers import module_sources  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 죽은 칸을 읽어도 되는 함수. 늘리려면 **왜 스케줄 값이 아니어도 되는지**를
# 여기 한 줄로 적어라 — 늘리는 것 자체가 이 그물의 판정 지점이다.
ALLOWED = {}

# 죽은 칸 키 5개(원래 3개 + override 2개, 리뷰 결함 2). job 쪽 이름은
# `job`/`job1`.../`j` 다 — `j` 는 batch.py:332(`[j for j in
# tracker.batch_jobs(conn) ...]`)·711(`sum(1 for j in jobs if j["enabled"])`)
# 의 실존 관용구를 읽어서 넣었다(리뷰 결함 1). `sched`/`s`/`new_sched`/
# `fresh` 등 스케줄 쪽 이름은 **의도적으로 뺐다** — 스케줄 딕셔너리도 같은
# 키 이름(`sched["at"]`)을 정당하게 쓰므로 이름을 넓히면 그쪽이 오탐된다.
_DEAD_KEYS = r"(?:at_override|dow_override|at|dow|last_run)"
_PAT = re.compile(r"""(?:job(?:\d*)?|j)\s*(?:\[\s*["']""" + _DEAD_KEYS
                  + r"""["']\s*\]|\.get\(\s*["']""" + _DEAD_KEYS + r"""["'])""")


def _funcs_reading_dead_columns(path):
    src = open(path, encoding="utf-8").read()
    tree = ast.parse(src)
    out = set()
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        seg = ast.get_source_segment(src, node) or ""
        if _PAT.search(seg):
            out.add(node.name)
    return out


def test_no_function_reads_the_dead_job_columns():
    found = _funcs_reading_dead_columns(os.path.join(ROOT, "batch.py"))
    assert found <= set(ALLOWED), (
        "batch_job 의 죽은 칸(dow·at·last_run·dow_override·at_override)을 "
        f"읽는 함수가 생겼다: {sorted(found - set(ALLOWED))} — 값은 "
        "batch_schedule 이 든다")


def test_the_allowlist_is_not_stale():
    found = _funcs_reading_dead_columns(os.path.join(ROOT, "batch.py"))
    assert set(ALLOWED) - found == set(), (
        f"허용목록에 남았지만 이제 죽은 칸을 안 읽는 이름: "
        f"{sorted(set(ALLOWED) - found)} — 지워라")


def test_tracker_reads_no_dead_job_column():
    """`tracker` 의 어느 함수도 옛 칸을 읽지 않는다.

    옛 값을 스케줄로 옮기던 마이그레이션(`batch_migrate_v2`)이 유일한 예외였는데,
    라이브 DB 에 옮길 행이 0 이라 지웠다(이슈 #1051, 결정 1049.10). 그래서 허용
    목록은 비었다 — 옛 칸은 스키마에만 남는다."""
    found = _funcs_reading_dead_columns(os.path.join(ROOT, "tracker.py"))
    assert found == set(), sorted(found)


# 표 이름을 아는 모듈 — 셋째 모듈은 이유 한 줄과 함께 여기 올리고, 이 파일의 죽은 칸
# 검사가 그 모듈도 보게 한다(아래 steward 두 곳).
_TABLE_OWNERS = {
    "batch_job": {
        "batch.py", "tracker.py",
        # 관리인은 제 잡 행의 `enabled` 칸 하나만 읽어, 배치 화면에서 잡을 끄면 API 도 거절한다(이슈 #914 spec 5.2·8).
        "steward.py",
        # 대시보드 집계는 지난 24시간 실패한 배치의 잡 이름(`name`) 한 칸만 읽기 전용 연결로 읽는다(이슈 #2386).
        "dash_collect.py",
        # 화면 목록은 잡의 `id`·`name`·`catalog_key` 만 읽어 검색 창에 배치 이름을 싣는다(이슈 #20485 6-1).
        "findlist.py",
        # 무거운 시험 줄의 펌프는 잡의 `enabled` 칸 하나만 읽어, 끄거나 지운 잡의 자리를 거둔다(이슈 #20701).
        "linepump.py",
    },
    "batch_schedule": {"batch.py", "tracker.py"},
}
# 개인 플러그인의 예외 — 개인 묶음이 없는 트리(발행본)에는 파일이 없어 「있으면 허락」으로만 본다. 이름이 모두 `plugin.py` 라 폴더째 적는다.
_PERSONAL_OWNERS = {
    # 폴더 정리 플러그인은 제 잡 행의 `enabled` 칸 하나만 읽기 전용으로 읽어, 배치 화면에서 끈 잡이면 비우기도 달지 않는다(이슈 #20588).
    "batch_job": {"jobs_sweep/plugin.py"},
}


def _owner_name(path):
    """그물에 적는 파일 이름 — 플러그인의 `plugin.py` 는 이름이 모두 같아 `<플러그인>/plugin.py` 로 가른다."""
    name = os.path.basename(path)
    return f"{os.path.basename(os.path.dirname(path))}/{name}" if name == "plugin.py" else name


def test_only_batch_and_tracker_know_the_tables():
    """`batch_job`·`batch_schedule` 표를 아는 모듈은 batch.py 와 tracker.py
    둘뿐이다(`_TABLE_OWNERS` 의 이유 달린 예외 하나는 빼고). 셋째 모듈이 생기면
    그쪽은 이 파일의 검사를 안 받는다.

    단순 substring 검사(`table in f.read()`)를 그대로 썼다 — 단어 경계로
    좁히면 오히려 실측과 어긋난다: batch.py 안에서 "batch_schedule" 이
    걸리는 자리는 `handle_schedules` 같은 라우팅 이름이 아니라
    `tracker.batch_schedules(...)` 실제 DAO 호출(테이블명 뒤에 복수형 "s"가
    붙어 단어 경계가 안 맞는다)과 상단 docstring 코멘트 둘 다다 — 어느
    쪽이든 batch.py 가 그 표를 정말 아는 근거지, 우연한 매치가 아니다.
    반대로 "batch_job" 쪽은 `tracker.batch_job(conn, jid)` 호출 자체가
    표 이름과 동일해 단어 경계를 걸어도 잡힌다. 셋째 파일이 표 이름을
    부분 문자열로라도 담그면(직접 SQL 이든, DAO 함수를 새로 부르든) 이
    검사가 그 파일을 owners 에 얹어 잡아낸다 — 임시 셋째 모듈을 넣어 RED 로
    확인했다(리뷰가 독립 재현, 커밋에는 안 남긴다)."""
    for table in ("batch_job", "batch_schedule"):
        owners = set()
        for path in module_sources():
            with open(path, encoding="utf-8") as f:
                if table in f.read():
                    owners.add(_owner_name(path))
        owners -= _PERSONAL_OWNERS.get(table, set())
        assert owners == _TABLE_OWNERS[table], (table, owners)


def test_findlist_reads_no_dead_job_columns():
    """화면 목록(findlist.py)도 `batch_job` 을 읽는 모듈이다(`_TABLE_OWNERS`)."""
    assert _funcs_reading_dead_columns(os.path.join(ROOT, "findlist.py")) == set()


def test_steward_reads_no_dead_job_columns():
    """관리인(steward.py)도 `batch_job` 을 읽는 모듈이다(`_TABLE_OWNERS`) — 읽는 칸은
    `enabled` 하나뿐이어야 한다. 허용 목록은 없다."""
    found = _funcs_reading_dead_columns(os.path.join(ROOT, "steward.py"))
    assert found == set(), sorted(found)


def test_payloads_carry_no_clock():
    """카탈로그 payload 가 시각을 다시 들면 잡을 2벌로 복제할 이유가 되살아난다.

    `_prefix_line()` 이 그 자리를 채우는 것이 D4 의 계약이다."""
    import batch
    # `command` 잡엔 payload 가 없다(절차를 코드가 진다). 대상이 0 건이 되면 이 그물이
    # 아무것도 안 지키면서 초록을 내므로 그 사실을 함께 잰다.
    payloads = {k: v["payload"] for k, v in batch.CATALOG.items() if "payload" in v}
    assert payloads, "payload 를 가진 잡이 하나도 없다 — 이 그물이 죽었다"
    for key, p in payloads.items():
        assert not re.search(r"\d{1,2}:\d{2}", p), key


# ── 원시 SQL 우회 차단(리뷰 결함 3) ─────────────────────────────────────
#
# AST 함수 스캔은 파이썬 딕셔너리 접근만 본다 — `conn.execute("SELECT at,
# dow FROM batch_job ...")` 로 죽은 칸을 직접 뽑아 오면 그 열은 이후
# `row["at"]` 처럼 **어떤 이름으로도** 다시 읽힐 수 있어 이름 기반 검사가
# 원천적으로 못 막는다. 그래서 "죽은 칸을 다시 읽나" 대신 "죽은 칸을 SQL 로
# 뽑아 오나" 를 잰다 — SELECT 열 목록에 죽은 칸 이름이 있고 FROM 이
# `batch_job` 이면 그 함수를 잡는다. `SELECT *` 는 대상이 아니다 — DAO
# 계층(`batch_job()`/`batch_jobs()`)이 정당하게 전체 행을 dict 로 반환하는
# 자리라, 그 반환값을 이후 딕셔너리로 읽는 시점은 위의 검사가 이미 지킨다.
RAW_SQL_ALLOWED = {}

_RAW_SQL_SELECT_FROM_BATCH_JOB = re.compile(
    r"SELECT\s+((?:(?!\bFROM\b).)*?)\s+FROM\s+batch_job\b",
    re.IGNORECASE | re.DOTALL)
_DEAD_KEY_WORD = re.compile(r"\b" + _DEAD_KEYS + r"\b")


def _funcs_with_raw_dead_column_sql(path):
    src = open(path, encoding="utf-8").read()
    tree = ast.parse(src)
    out = set()
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        seg = ast.get_source_segment(src, node) or ""
        # 파이썬 인접 문자열 리터럴("...""...")로 SQL 을 여러 줄에 나눠
        # 적는 관례가 이 저장소에 있다 — 따옴표를 지워 이어 붙이면 정규식이
        # 그 경계를 안 타고 한 문장으로 본다.
        joined = seg.replace('"', "").replace("'", "")
        for m in _RAW_SQL_SELECT_FROM_BATCH_JOB.finditer(joined):
            if _DEAD_KEY_WORD.search(m.group(1)):
                out.add(node.name)
                break
    return out


def test_no_raw_sql_selects_dead_columns_from_batch_job():
    """`batch_job` 을 겨냥한 원시 SQL 이 죽은 칸을 열 목록에 직접 이름
    올리면 잡는다 — 그 값은 곧 `row["at"]` 류로 다시 읽힐 수 있는 통로다.

    지금은 죽은 칸을 SELECT 절에 이름 올리는 함수가 없다 — 그래서 이
    허용목록은 비어 있는 게 맞다. 나중에
    누가 정말 죽은 칸을 SQL 로 직접 겨냥해야 하면(그럴 이유가 상상되진
    않는다) 여기 이유와 함께 등재해라 — 패턴 자체에 예외를 새기지 마라."""
    for path in ("batch.py", "tracker.py", "steward.py"):
        found = _funcs_with_raw_dead_column_sql(os.path.join(ROOT, path))
        assert found <= set(RAW_SQL_ALLOWED), (path, sorted(found))
