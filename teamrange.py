"""팀 번호대의 상한(이슈 #2294 판 B 3.5) — 상한 값의 유일한 자리.

팀 서버는 일곱 표(이슈, 리포트, 결정, 첨부, 할 일, 로그, 커밋)에 「시작 번호 ~ 상한」 번호대 안에서 번호를
매기고, 개인 콘솔의 다음 번호는 각 상한 + 1 이다. 그래서 두 번호 공간이 겹치지 않는다. 상한을 읽는 곳은
모두 `ceilings()` 를 부른다 — 서버는 `ceilings(sitecfg.get("server.ceilings"))`, 판 C 의 설치는 `ceilings()`.
`config.issue_id_ceiling()` 같은 두 번째 입구를 두지 않는다.

**기본값을 바꾸지 마라.** 전환한 뒤에는 개인 번호가 모든 PC 에서 상한 바로 위에서 시작하므로 올릴 길이 없다.
리포트만 판 C 의 200,000 에서 2,000,000 으로 올렸다(다섯 사람이 모든 리포트를 팀 이슈에 올려도 35년, 판 B 3.5).

표준 라이브러리만 쓰고 관제소 모듈을 import 하지 않는다 — 서버(`server/`)와 콘솔이 함께 싣는다.
"""

CEILINGS = {
    "issue": 20_000,
    "issue_report": 2_000_000,
    "issue_decision": 1_000_000,
    "issue_file": 1_000_000,
    "human_todo": 1_000_000,
    "issue_log": 10_000_000,
    "issue_commit": 10_000_000,
}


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
