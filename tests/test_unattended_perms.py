"""무인 발사 경로의 권한 명시 그물(이슈 #267).

글로벌 settings 의 기본 모드가 `auto` 라, `dispatch.run_claude` 에 권한을 안
넘기면 그 세션은 auto 분류기 아래서 돈다. 분류기는 `git status`·`bin/esq-test`·
`git commit`·`bin/merge-request` 같은 일상 명령까지 막았고(2026-09-02 잡 기록
433건 전수: 차단 21건이 전부 플래그 없는 세션, bypass 세션은 0건), 막힌 무인
세션은 push 를 사람에게 떠넘기거나 조용히 서 있다.

규칙은 하나다 — **`run_claude` 호출부는 권한을 스스로 말한다**: `once=True`
(`-p` 1턴 — 그 여섯 경로의 권한 모드는 이번 판 범위 밖, 별도 판정) 이거나
`skip_perms`/`perm_mode` 키워드를 명시한다. 이슈 카드처럼 사람이 고르는 자리는 변수를 넘기면 되고,
무인 4경로(배치·머지 수리·`/claude-run`·ntfy)는 리터럴 `True` 여야 한다.
소스 스캔인 이유: 다섯 번째 경로가 생길 때 그 경로만 빠뜨리는 것이 정확히
이번 결함의 모양이라, 경로별 행동 테스트만으로는 새 경로를 못 잡는다.
"""
import ast
import pathlib

from helpers import module_sources

WD = pathlib.Path(__file__).resolve().parents[1]
UNATTENDED = {"batch.py", "merge_worker.py", "console.py", "subexec.py"}
# `subexec.py` 는 개인 home 플러그인(개인 묶음 `config.PERSONAL_SRC`)이다 — 개인 묶음이 없는 작업 체크아웃 밖
# 사본(공개 레포)에서만 핵심 셋을 잰다(4단계 판 A · 이슈 #2294 판 A, `helpers.needs_personal` 규칙). 작업 체크아웃에서는
# 늘 넷이다 — 옮기거나 이름이 바뀌면 아래 「못 찾았다」 단언이 빨갛게 선다.
from helpers import in_work_checkout, personal_root  # noqa: E402
if not in_work_checkout() and not (personal_root() and (personal_root() / "home" / "subexec.py").is_file()):
    UNATTENDED = UNATTENDED - {"subexec.py"}


def _is_ref(node):
    return ((isinstance(node, ast.Attribute) and node.attr == "run_claude")
            or (isinstance(node, ast.Name) and node.id == "run_claude"))


def _run_claude_calls(path):
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and _is_ref(node.func):
            yield node


def _stray_refs(path):
    """호출 자리 밖의 `run_claude` 참조 — 별칭(`f = dispatch.run_claude`)·partial
    로 우회하면 호출 스캔이 못 보므로(fail-open) 그 참조 자체를 0건으로 못 박는다."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    call_funcs = {id(n.func) for n in ast.walk(tree) if isinstance(n, ast.Call)}
    return [n for n in ast.walk(tree) if _is_ref(n) and id(n) not in call_funcs]


def _kw(call, key):
    for k in call.keywords:
        if k.arg == key:
            return k.value
    return None


def _is_true(node):
    return isinstance(node, ast.Constant) and node.value is True


def test_every_run_claude_call_states_its_permissions():
    seen = {}
    for path in map(pathlib.Path, module_sources()):
        for call in _run_claude_calls(path):
            if path.name == "dispatch.py":
                continue  # 정의부·내부 위임
            once = _kw(call, "once")
            explicit = (_is_true(once) or _kw(call, "skip_perms") is not None
                        or _kw(call, "perm_mode") is not None)
            assert explicit, (f"{path.name}:{call.lineno} run_claude 가 권한을 "
                              "안 말한다 — once=True 또는 skip_perms/perm_mode 명시")
            seen.setdefault(path.name, []).append(call)
        strays = _stray_refs(path)
        assert not strays, (f"{path.name}:{strays[0].lineno} run_claude 를 호출이 "
                            "아닌 자리에서 참조 — 별칭·partial 은 그물 밖이다")
    # 그물이 실제로 호출부를 봤는지 — 0건 통과는 fail-open 이다
    assert UNATTENDED <= set(seen), f"무인 경로 호출부를 못 찾았다: {seen.keys()}"


def _source(name):
    """이름으로 생산 코드 파일 하나를 찾는다 — 핵심 최상위만이 아니라 플러그인도(subexec 는 판 C 부터
    `watchdog-personal/home/` 에 산다). 같은 이름이 둘이면 어느 쪽을 쟀는지 모르므로 빨강."""
    found = [pathlib.Path(p) for p in module_sources() if pathlib.Path(p).name == name]
    assert len(found) == 1, f"{name}: {found}"
    return found[0]


def test_unattended_paths_pass_literal_skip_perms_and_trusted_cwd():
    for name in sorted(UNATTENDED):
        calls = list(_run_claude_calls(_source(name)))
        assert calls, name
        for call in calls:
            assert _is_true(_kw(call, "skip_perms")), \
                f"{name}:{call.lineno} 무인 경로는 skip_perms=True 리터럴"
            cwd = _kw(call, "cwd")
            assert cwd is not None, f"{name}:{call.lineno} cwd 명시 없음(기본 ~ 는 미신뢰 홈)"
            homes = [n for n in ast.walk(cwd)
                     if isinstance(n, ast.Constant) and n.value == "~"]
            assert not homes, f"{name}:{call.lineno} cwd 에 '~' 리터럴 — bypass 세션을 미신뢰 홈에 세운다"


# 1회성(`once=True`) 발사(메모·회의록 정리, 재해석·이정표·병합·분류 제안)도
# 등록 저장소 자리(`repos.launch_cwd`·`launch_cwd_open`, 팀 모드는 고른 실행기의 묶음인 `dispatch.launch_place`·
# `launch_place_open` — 이슈 #1159 D1)에서 뜬다(이슈 #759 항목 5 · #1155). 문자열을 박아 두면
# 등록 저장소를 옮길 때 그 자리들만 옛 폴더에 남는다 — 권한 명시 그물(위)과 같은 이유로 소스를 스캔한다.
ONE_SHOT = {"plugins/meetings/memos.py", "plugins/meetings/meetings.py", "issues.py"}  # 관제소 루트 상대(판 E)


_REGISTRY_CALLS = {("repos", "launch_cwd"), ("repos", "launch_cwd_open"),
                   ("dispatch", "launch_place"), ("dispatch", "launch_place_open")}


def _is_registry_call(node):
    """`repos.launch_cwd(...)`·`repos.launch_cwd_open(...)`·`dispatch.launch_place(...)`·`dispatch.launch_place_open(...)`
    — 폴백 인자 없이(이슈 #1155: 못 풀면 거절한다)."""
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and (node.func.value.id, node.func.attr) in _REGISTRY_CALLS
            and _kw(node, "fallback") is None)


def _cwd_target(t):
    """묶인 이름 — `cwd = repos.launch_cwd(…)` 의 `cwd`, `cwd, eid = dispatch.launch_place(…)` 의 첫 자리."""
    if isinstance(t, ast.Tuple) and t.elts:
        t = t.elts[0]
    return t.id if isinstance(t, ast.Name) else None


def _registry_names(tree):
    """함수마다 `이름 = repos.launch_cwd…(…)`(또는 `이름, 실행기 = dispatch.launch_place…(…)`)로 묶인 이름 — 거절을
    `try` 로 받는 자리는 값을 이름에 담아 넘긴다."""
    out = {}
    for fn in ast.walk(tree):
        if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            names = {_cwd_target(t) for n in ast.walk(fn) if isinstance(n, ast.Assign) and _is_registry_call(n.value)
                     for t in n.targets} - {None}
            for n in ast.walk(fn):
                out.setdefault(id(n), set()).update(names)
    return out


def test_one_shot_launches_take_cwd_from_the_registry():
    for name in sorted(ONE_SHOT):
        path = WD / name
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        bound = _registry_names(tree)
        calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and _is_ref(n.func)]
        once = [c for c in calls if _is_true(_kw(c, "once"))]
        assert once, f"{name}: once=True 호출부를 못 찾았다 — 0건 통과는 fail-open 이다"
        for call in once:
            cwd = _kw(call, "cwd")
            ok = _is_registry_call(cwd) or (isinstance(cwd, ast.Name) and cwd.id in bound.get(id(call), ()))
            assert ok, (f"{name}:{call.lineno} 1회성 발사의 cwd 는 repos.launch_cwd(…)·launch_cwd_open()·"
                        "dispatch.launch_place(…)·launch_place_open() 이다")
