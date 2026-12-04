"""쓰기 목적지 그물 — 공유 중인 개인 캘린더에 쓰지 않는다.

scope(`calendar.app.created`)가 경계를 강제하지만, 토큰엔 기존
`calendar.events` 도 남는다(assist 의 '일정 만들기' 폼이 primary 에 진짜 약속을
잡는다). 그래서 scope 만으로는 완전 격리가 아니고, **쓰기 호출부를 한 함수로
좁혔는지**를 소스에서 확인한다. test_notify_net(publish 직접 호출 금지)과 같은
자리의 그물이다.

**문자열이 아니라 ast 로 본다.** 정규식 판은 `cal = _write_cal(args)` 로 한 번
받아 쓰는 정상 코드를 위반으로 잡았다 — 그러면 그물이 안전이 아니라 코드 모양을
강요하게 된다. ast 는 gcal.py 를 실행하지 않으므로 구글 라이브러리가 없는 이
스위트에서도 안전하다.

경로는 이 파일 기준으로 푼다 — `~` 로 박으면 워크트리에서 돌려도 메인
체크아웃을 재게 되어 초록만 뜬다.
"""
import ast
import os

GCAL = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "gapi", "gcal.py"))

# 쓰기 메서드 — 이 호출들의 calendarId 는 _write_cal 에서 와야 한다.
WRITE_CALLS = ("insert", "patch", "update", "delete")


def _src():
    return open(GCAL, encoding="utf-8").read()


class _Splat:
    """`**{...}` 로 넘긴 인자 자리. **무조건 위반**으로 센다.

    googleapiclient 의 생성 메서드는 시그니처가 `(self, **kwargs)` 라
    `delete(**{"calendarId": "primary", ...})` 가 **정상 동작하는 유효한
    쓰기**다. 키워드 이름만 훑는 그물은 그걸 못 보고, 그러면 "위반 0건" 과
    "안 훑음" 이 구분되지 않는다 — 증거 없음은 통과가 아니므로 fail-closed."""

    def __init__(self, node):
        self.node = node


def _writes(tree):
    """(함수, 호출메서드, calendarId 인자 노드) 목록.

    함수 밖(모듈 최상위) 호출과 async 함수도 훑는다 — 스캔 대상을
    `ast.FunctionDef` 로만 좁히면 거기로 옮긴 쓰기가 그물 밖이 된다."""
    out = []
    scopes = [n for n in ast.walk(tree)
              if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    seen = {id(n) for sc in scopes for n in ast.walk(sc)}
    scopes.append(tree)                      # 최상위 잔여 호출
    for sc in scopes:
        for call in [n for n in ast.walk(sc) if isinstance(n, ast.Call)]:
            if sc is tree and id(call) in seen:
                continue                     # 함수 안에서 이미 셌다
            if not isinstance(call.func, ast.Attribute):
                continue
            if call.func.attr not in WRITE_CALLS:
                continue
            for kw in call.keywords:
                if kw.arg is None:
                    out.append((sc, call.func.attr, _Splat(kw.value)))
                elif kw.arg == "calendarId":
                    out.append((sc, call.func.attr, kw.value))
    return out


def _from_write_cal(fn, node):
    """이 값이 _write_cal 에서 왔나. 직접 호출이거나, 같은 함수 안에서
    `x = _write_cal(...)` 로 받은 이름이면 통과한다.

    **한 단계 변수 추적을 허용하는 이유**: 값을 한 번 받아 두는 것은 정상적인
    코드다(cmd_update 가 patch 와 to_record 에 같은 값을 쓴다). 그걸 막으면
    그물이 안전이 아니라 코드 모양을 강요하게 된다."""
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
            and node.func.id == "_write_cal"):
        return True
    if isinstance(node, ast.Name):
        # **그 이름에 대한 모든 대입**이 _write_cal 이어야 한다. "하나라도
        # 있으면 통과" 로 두면 죽은 가지가 조임목 통과로 읽힌다:
        #     cal = "primary"
        #     if args.force: cal = _write_cal(args)
        #     ...insert(calendarId=cal)
        # 위 코드가 그물을 그냥 지나간다(리뷰 I-1 실측).
        assigns = [a for a in ast.walk(fn) if isinstance(a, ast.Assign)
                   and any(isinstance(t, ast.Name) and t.id == node.id
                           for t in a.targets)]
        if not assigns:
            return False
        return all(isinstance(a.value, ast.Call)
                   and isinstance(a.value.func, ast.Name)
                   and a.value.func.id == "_write_cal" for a in assigns)
    return False


def test_no_literal_calendar_on_write_calls():
    """`events().insert(calendarId="primary")` 류가 남아 있으면 실패."""
    bad = [f"{fn.name}: {meth}(calendarId={ast.unparse(v)})"
           for fn, meth, v in _writes(ast.parse(_src()))
           if isinstance(v, (ast.Constant, _Splat))]
    assert not bad, f"쓰기 호출에 리터럴 캘린더가 박혔다: {bad}"


def test_write_calls_go_through_the_choke_point():
    """쓰기 호출의 calendarId 는 _write_cal 에서 와야 한다."""
    off = [f"{fn.name}: {meth}(calendarId={ast.unparse(v)})"
           for fn, meth, v in _writes(ast.parse(_src()))
           if not _from_write_cal(fn, v)]
    assert not off, f"조임목을 안 지나는 쓰기: {off}"


def test_there_are_write_calls_at_all():
    """그물이 0건을 훑고 초록을 내면 안 된다 — 파서가 바뀌거나 이름이 바뀌어
    아무것도 못 잡는 상태와 '전부 통과' 가 구분되지 않는다(증거 없음은 통과가
    아니다)."""
    found = _writes(ast.parse(_src()))
    assert len(found) >= 3, f"쓰기 호출을 {len(found)}건밖에 못 찾았다 — 그물이 헛돈다"


def _fn(name):
    for n in ast.walk(ast.parse(_src())):
        if isinstance(n, ast.FunctionDef) and n.name == name:
            return n
    raise AssertionError(f"{name} 이 없다")


def test_choke_point_exists_and_demands_explicit_cal():
    """_write_cal 이 --cal 없이도 통과하면 조임목이 아니다."""
    fn = _fn("_write_cal")
    src = ast.unparse(fn)
    assert "sys.exit(2)" in src, "--cal 부재를 거부하지 않는다"


def test_choke_point_never_produces_primary_as_a_value():
    """**성질을 잰다: primary 를 값으로 내지 않는가.**

    문자열 존재만 보면 `cal == "primary"` 같은 정당한 **비교**까지 폴백으로
    읽는다(--allow-primary 가드가 정확히 그 형태다). 그러면 그물이 안전이
    아니라 코드 모양을 강요하게 되므로, 비교 밖에 있는 리터럴만 위반으로 센다."""
    fn = _fn("_write_cal")
    compared = {id(c) for cmp in ast.walk(fn) if isinstance(cmp, ast.Compare)
                for c in ast.walk(cmp) if isinstance(c, ast.Constant)}
    produced = [c for c in ast.walk(fn)
                if isinstance(c, ast.Constant) and c.value == "primary"
                and id(c) not in compared]
    assert not produced, "_write_cal 이 primary 를 값으로 낸다(폴백)"


def test_choke_point_gates_primary_behind_explicit_approval():
    """primary 는 공유 캘린더라 한 번 더 명시를 요구해야 한다."""
    src = ast.unparse(_fn("_write_cal"))
    assert "allow_primary" in src, "primary 쓰기가 무방비로 열려 있다"


def test_read_calls_may_default_to_primary():
    """읽기는 개인 캘린더도 허용한다 — 겹쳐보기가 그 권한으로 돈다.
    이 그물이 읽기까지 막으면 그 기능이 통째로 못 선다."""
    src = _src()
    assert "def _read_cal(" in src
    body = src.split("def _read_cal(", 1)[1].split("\ndef ", 1)[0]
    assert "primary" in body, "읽기 기본값이 없다"
