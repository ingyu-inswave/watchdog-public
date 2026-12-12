"""이슈 없는 발사가 사이트 기본 저장소로 가지 않는다는 그물(이슈 #20179 판 1 작업 7).

`repos.launch_cwd`·`launch_cwd_open`·`dispatch.launch_place`·`launch_place_open` 를 이슈 없이 부르면 부른 쪽이 `repo=` 로
저장소를 밝히고, 안 밝히면 「저장소 없음」의 중립 작업 폴더(`config.NEUTRAL_DIR`)에서 뜬다. 중립 폴더로 보내는 것은 그 자리가
어느 저장소의 일도 아니라고 정한 경우뿐이라, 그런 자리는 아래 허용 목록에 이름으로 적는다. 새 자리가 이슈도 `repo=` 도 없이
부르면 빨강이다 — 그 세션이 어느 저장소에서 떠야 하는지 정하고 `repo=` 를 넘기거나, 정말 저장소가 없는 일이면 목록에 더한다.

「이슈 없음」은 이슈 자리가 비었거나(`launch_place_open()`), 그 자리에 `None` 리터럴을 박았거나(`launch_place(conn, None)`),
`issue_id=None` 을 넘긴 호출이다. 이슈 자리에 이름(`iid`)을 넘기면 이슈 판정의 몫이라 이 그물 밖이다. `repo=None` 리터럴은 안
밝힌 것과 같다. 소스 스캔인 이유는 `tests/test_unattended_perms.py` 와 같다 — 경로별 행동 시험은 다음에 생길 자리를 못 본다.
개인 묶음(claude-home)은 이 저장소 밖이라 재지 않는다.
"""
import ast
import pathlib
import subprocess

import pubgate
from helpers import in_work_checkout

WD = pathlib.Path(__file__).resolve().parents[1]

# 이름 → 이슈 인자의 위치 자리(연결을 받는 둘은 두 번째, `_open` 둘은 첫 번째)
LAUNCHERS = {"launch_cwd": 1, "launch_place": 1, "launch_cwd_open": 0, "launch_place_open": 0}

# 이슈도 `repo=` 도 없이 불러 중립 작업 폴더로 가는 자리 — (관제소 루트 상대 파일, 둘러싼 함수 이름).
NEUTRAL_OK = {
    ("console.py", "handle_claude_run"),            # /claude-run — 사람이 친 1회성 지시, 어느 저장소의 일도 아니다
    ("issues.py", "_launch_merge"),                 # 이슈 병합 제안(1회성)
    ("issues.py", "_launch_owner_propose"),         # 담당 제안(1회성)
    ("plugins/meetings/meetings.py", "launch"),     # 회의록 정리
    ("plugins/meetings/memos.py", "launch"),        # 메모 정리
}


def _is_none(node):
    return isinstance(node, ast.Constant) and node.value is None


def _kw(call, key):
    for k in call.keywords:
        if k.arg == key:
            return k.value
    return None


def _name(call):
    f = call.func
    if isinstance(f, ast.Attribute):
        return f.attr
    if isinstance(f, ast.Name):
        return f.id
    return None


def _shape(call, pos):
    """`"issue"`(이슈를 넘겼다)·`"repo"`(이슈 없이 저장소를 밝혔다)·`"none"`(이슈도 저장소도 없다)·`"opaque"`(`*a`·`**kw` 라 모른다)."""
    if any(isinstance(a, ast.Starred) for a in call.args) or any(k.arg is None for k in call.keywords):
        return "opaque"
    issue = call.args[pos] if len(call.args) > pos else _kw(call, "issue_id")
    if issue is not None and not _is_none(issue):
        return "issue"
    repo = _kw(call, "repo")
    return "repo" if repo is not None and not _is_none(repo) else "none"


def collect(source, filename="<src>"):
    """[(둘러싼 함수 이름, 줄, 부른 이름, 꼴)] — 소스 한 덩이에서 발사 자리 넷을 부르는 호출 전부(`def` 는 빼고)."""
    tree = ast.parse(source, filename=filename)
    owner = {}
    for fn in ast.walk(tree):
        if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for n in ast.walk(fn):
                # 안쪽 함수가 나중에 덮게 — ast.walk 는 바깥부터 돈다
                owner[id(n)] = fn.name
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and _name(node) in LAUNCHERS:
            name = _name(node)
            out.append((owner.get(id(node), "<module>"), node.lineno, name, _shape(node, LAUNCHERS[name])))
    return out


def _candidates():
    """상대경로 — 작업 체크아웃이면 git 이 추적하는 `.py`, 아니면 트리를 걷는다.

    발행 pytest 는 `git archive` 로 뜬 사본(git 저장소가 아니거나 남의 저장소 안)에서 돈다(이슈 #2381). 거기서는
    `tests/test_no_team_mode.py` 와 같이 발행 게이트의 걷기(`pubgate.files` — 캐시·`.git` 이름은 뺀다)를 쓴다."""
    if in_work_checkout():
        out = subprocess.run(["git", "ls-files", "-z", "*.py"], cwd=WD, capture_output=True, text=True,
                             check=True).stdout
        return [f for f in out.split("\0") if f]
    return [rel for _full, rel in pubgate.files(str(WD)) if rel.endswith(".py")]


def _sources():
    """관제소 저장소의 생산 `.py` — `tests/`(플러그인의 `tests/` 도)와 루트 conftest 를 뺀 것."""
    return [f for f in _candidates()
            if "tests" not in pathlib.PurePosixPath(f).parts and f != "conftest.py"]


def _all_calls():
    out = []
    for rel in _sources():
        path = WD / rel
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        if not any(n in text for n in LAUNCHERS):
            continue                                # 파싱을 아낀다 — 이름이 글자로도 없으면 부르는 자리도 없다
        for fn, line, name, shape in collect(text, str(path)):
            out.append((rel, fn, line, name, shape))
    return out


# ------------------------------------------------------------------ 모으는 쪽의 꼴

def test_collect_reads_each_call_shape():
    src = '''
def a(conn, iid):
    repos.launch_cwd(conn, iid)
    dispatch.launch_place(conn, None, kind="oneshot")
    dispatch.launch_place(conn, issue_id=None)
    dispatch.launch_place_open(kind="oneshot")
    dispatch.launch_place_open(repo=key, kind="session")
    repos.launch_cwd_open(None, repo=None)
    repos.launch_cwd_open(iid)
    launch_cwd(conn, repo="edge")
    launch_cwd(conn, *args)
    def inner():
        dispatch.launch_place_open()
'''
    got = [(fn, name, shape) for fn, _line, name, shape in collect(src)]
    assert got == [
        ("a", "launch_cwd", "issue"),
        ("a", "launch_place", "none"),
        ("a", "launch_place", "none"),
        ("a", "launch_place_open", "none"),
        ("a", "launch_place_open", "repo"),
        ("a", "launch_cwd_open", "none"),
        ("a", "launch_cwd_open", "issue"),
        ("a", "launch_cwd", "repo"),
        ("a", "launch_cwd", "opaque"),
        ("inner", "launch_place_open", "none"),
    ]


# ------------------------------------------------------------------ 저장소 전체

def test_issueless_launches_declare_a_repo_or_are_listed():
    calls = _all_calls()
    # 0건 통과는 fail-open 이다 — 배치가 `repo=` 로 밝히는 자리를 실제로 봤는지 잰다
    assert any(rel == "batch.py" and shape == "repo" for rel, _fn, _l, _n, shape in calls), calls
    bad = [f"{rel}:{line} {fn}() 의 {name}(…)" for rel, fn, line, name, shape in calls
           if shape == "opaque" or (shape == "none" and (rel, fn) not in NEUTRAL_OK)]
    assert not bad, ("이슈 없는 발사가 저장소를 안 밝힌다 — repo= 로 뜰 저장소를 넘기거나, 정말 어느 저장소의 일도 아니면 "
                     "tests/test_no_default_launch.py NEUTRAL_OK 에 더한다: " + "; ".join(bad))


def test_neutral_allowlist_has_no_stale_entries():
    """목록을 작게 지킨다 — 자리가 옮겨 가거나 `repo=` 를 밝히게 되면 그 줄을 지운다."""
    seen = {(rel, fn) for rel, fn, _l, _n, shape in _all_calls() if shape == "none"}
    # 발행 사본처럼 그 파일이 빠진 트리에서는 그 줄을 재지 않는다
    stale = {(rel, fn) for rel, fn in NEUTRAL_OK - seen if (WD / rel).is_file()}
    assert not stale, f"허용 목록에 있지만 이슈 없이 부르는 자리가 없다 — 지워라: {sorted(stale)}"
