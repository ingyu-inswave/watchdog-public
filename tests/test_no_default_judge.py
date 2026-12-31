"""이슈의 저장소 판정이 사이트 기본 저장소로 떨어지지 않는다는 그물(이슈 #20179 판 2 작업 6).

`repos.repo_key_for` 는 꼬리표·프로젝트 기본·화면 보내기 기본 밖이면 빈 키(「안 정함」)를 낸다. 사이트 설정 `merge.default_repo` 와
그 값을 담은 `config.MERGE_REPO_DEFAULT` 는 머지 줄(빈 저장소 칸 = 기본 저장소)·정지 키·push 기준선·설정 적재에만 쓴다. 이 그물은
저장소의 생산 `.py` 에서 그 둘을 **읽는 자리**를 모아 아래 허용 목록과 맞춘다 — 목록 밖에서 읽는 새 자리(특히 `repos.py`)가 생기면
빨강이다. 그 자리가 이슈 판정이면 고치고, 머지 줄·정지 키·push 기준선이면 이름으로 목록에 더한다.

읽는 자리 = `MERGE_REPO_DEFAULT` 이름(속성이든 이름이든), 그리고 docstring 이 아닌 글자 안의 `merge.default_repo`. 주석과 docstring 은
읽는 것이 아니라 말하는 것이라 세지 않는다. 소스 스캔인 이유는 `tests/test_no_default_launch.py` 와 같다 — 경로별 행동 시험은 다음에
생길 자리를 못 본다. 개인 묶음(claude-home)은 이 저장소 밖이라 재지 않는다.
"""
import ast
import pathlib
import subprocess

import pubgate
from helpers import in_work_checkout

WD = pathlib.Path(__file__).resolve().parents[1]

NAME = "MERGE_REPO_DEFAULT"
SITE_KEY = "merge.default_repo"

# 읽어도 되는 자리 — (관제소 루트 상대 파일, 둘러싼 함수 이름) → 까닭. 모두 이슈의 저장소를 정하는 자리가 아니다.
READ_OK = {
    # 설정 적재 — 값을 정하고(site → 켜진 등록 행의 첫 키) 다시 읽는다
    ("config.py", "<module>"): "설정 적재: site `merge.default_repo` → 첫 등록 행",
    ("config.py", "repos_reload"): "설정 적재: 등록이 바뀌면 기본 키를 다시 정한다",
    ("config.py", "repos_mark"): "설정 적재: 짓기 프로세스에 건네는 표지",
    ("config.py", "adopt_repos"): "설정 적재: 표지로 받은 기본 키",
    # push 기준선 — 앞 끝(`repo_push`)을 저장소별로 두고, 저장소를 안 밝히면 기본 저장소의 것이다
    ("batch.py", "resume_on_push"): "push 기준선: `repo` 를 안 주면 기본 저장소의 push (이슈 쪽은 `repo_key_for == repo` 로 거른다)",
    ("batch.py", "_push_prev"): "push 기준선: 기본 저장소만 옛 감지 파일을 기준선으로 잇는다",
    ("batch.py", "_push_carries_one"): "머지 줄: 머지 행의 저장소 칸이 비면 기본 저장소의 ref",
    # 머지 줄 — 요청 행의 빈 저장소 칸은 기본 저장소다(`repo` 컬럼 전 행은 전부 그 저장소였다)
    ("merge_queue.py", "<module>"): "머지 줄: `PUSH_REPO` — push 기준선의 저장소",
    ("merge_queue.py", "_repo_of"): "머지 줄: 요청 행의 빈 저장소 칸",
    ("linestate.py", "_terms"): "머지 줄: 자리 없는 요청이 설 저장소의 정지·머지 뒤 작업을 볼 때 빈 저장소 칸",
    ("linestate.py", "_ride"): "머지 줄: 함께 갈 요청을 고를 때 진 요청의 빈 저장소 칸",
    ("merge_halts.py", "_key"): "머지 줄: 요청 행의 빈 저장소 칸(merge_queue._repo_of 와 같은 규칙, 순환 import 를 피해 따로 둔다)",
    ("merge_queue.py", "handle_request_api"): "머지 줄: 요청 등록의 저장소 기본",
    ("merge_queue.py", "handle_resume"): "머지 줄: 정지 풀기의 저장소 기본",
    ("merge_predict.py", "for_request"): "머지 줄: 충돌 예측이 줄 앞 요청을 고르는 저장소 칸",
    ("merge_predict.py", "queue_ahead"): "머지 줄: 충돌 예측이 줄 앞 요청을 고르는 저장소 칸",
    ("links.py", "merge_queue_repo"): "머지 줄: 요청 행의 빈 저장소 칸(`merge_queue._repo_of` 와 같은 규칙)",
    ("links.py", "of_request"): "머지 줄: 요청 행의 빈 저장소 칸",
    ("tracker.py", "merge_req_create"): "머지 줄: 요청 등록의 저장소 기본",
    ("tracker.py", "merge_counts"): "머지 줄: 머지된 수를 저장소별로 센다 — 빈 칸은 기본 저장소",
    ("tracker.py", "_merge_repo_where"): "머지 줄: 저장소 칸을 눕혀 비교한다",
    ("tracker.py", "_merge_lane_ahead"): "머지 줄: 같은 줄의 앞 요청",
    ("tracker.py", "merge_req_bump"): "머지 줄: 줄 차례를 바꾼다",
    ("tracker.py", "merge_req_lanes"): "머지 줄: 일하는 줄 목록",
    ("merge_worker.py", "_repo_key"): "머지 줄: 요청 행의 빈 저장소 칸",
    ("redfollow.py", "repo_of"): "머지 줄: 요청 행의 빈 저장소 칸(`merge_worker._repo_key` 와 같은 규칙, 순환 import 를 피해 따로 둔다)",
    ("mergebundle.py", "_repo"): "머지 줄: 요청 행의 빈 저장소 칸(`merge_worker._repo_key` 와 같은 규칙, 순환 import 를 피해 따로 둔다)",
    ("merge_worker.py", "halt_key"): "정지 키: 기본 저장소의 정지 키는 접미사가 없다",
    ("merge_worker.py", "_quick_of"): "머지 줄: 저장소 선언의 짧은 점검",
    ("merge_worker.py", "repo_gate_budget"): "머지 줄: 저장소 선언의 게이트 시간",
    ("merge_worker.py", "repo_sync_budget"): "머지 줄: 저장소 선언의 동기화 시간",
    ("merge_worker.py", "pass_end_reserve"): "머지 줄: 저장소 선언의 배포 시간",
    ("merge_worker.py", "settle_uncertain"): "머지 줄: 불확실한 머지 일의 저장소 칸",
    ("merge_worker.py", "_measure"): "머지 줄: 머지 일의 저장소 선언",
    ("mergehome.py", "wake_after_deploy"): "머지 줄: 요청 행의 빈 저장소 칸(`merge_worker._repo_key` 와 같은 규칙)",
    ("linepump.py", "_useless"): "머지 줄: 불확실한 머지 일의 저장소 칸(`merge_worker.settle_uncertain` 과 같은 규칙)",
    ("pccode.py", "<module>"): "설정 나르기: 작업자 PC 의 site.toml 에 이 칸을 그대로 옮긴다 — 값을 보고 정하는 것이 없다",
    ("updateinfo.py", "history_author"): "머지 줄: 업데이트 기록이 머지된 요청 행을 관제소 저장소로 거른다 — 빈 저장소 칸은 기본 저장소(`merge_queue._repo_of` 와 같은 규칙)",
}

# 이슈 판정의 몫인 파일 — 이 파일들은 목록에 올릴 수 없다(올리면 이 시험이 빨강이다).
JUDGE_FILES = {"repos.py", "repo_pick.py", "repo_state.py", "repo_add.py", "dispatch.py", "issues.py", "coord.py",
               "screensend.py", "delegate_model.py", "inbox.py", "secretary.py", "fieldstart.py", "talkview.py"}


def _docstrings(tree):
    """docstring 인 글자 노드의 `id` — 모듈·클래스·함수 본문 첫 줄의 글자."""
    out = set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and n.body:
            first = n.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                out.add(id(first.value))
    return out


def collect(source, filename="<src>"):
    """[(둘러싼 함수 이름, 줄)] — 소스 한 덩이에서 기본 저장소를 읽는 자리 전부(주석·docstring 은 뺀다)."""
    tree = ast.parse(source, filename=filename)
    owner = {}
    for fn in ast.walk(tree):
        if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for n in ast.walk(fn):
                owner[id(n)] = fn.name                  # 안쪽 함수가 나중에 덮는다 — ast.walk 는 바깥부터 돈다
    docs = _docstrings(tree)
    out = []
    for n in ast.walk(tree):
        hit = ((isinstance(n, ast.Attribute) and n.attr == NAME) or (isinstance(n, ast.Name) and n.id == NAME)
               or (isinstance(n, ast.Constant) and isinstance(n.value, str) and SITE_KEY in n.value and id(n) not in docs))
        if hit:
            out.append((owner.get(id(n), "<module>"), n.lineno))
    return out


def _candidates():
    """상대경로 — 작업 체크아웃이면 git 이 추적하는 `.py`, 아니면 발행 게이트의 걷기(`pubgate.files`)로 훑는다(이슈 #2381)."""
    if in_work_checkout():
        out = subprocess.run(["git", "ls-files", "-z", "*.py"], cwd=WD, capture_output=True, text=True,
                             check=True).stdout
        return [f for f in out.split("\0") if f]
    return [rel for _full, rel in pubgate.files(str(WD)) if rel.endswith(".py")]


def _sources():
    """관제소 저장소의 생산 `.py` — `tests/`(플러그인의 `tests/` 도)와 루트 conftest 를 뺀 것."""
    return [f for f in _candidates()
            if "tests" not in pathlib.PurePosixPath(f).parts and f != "conftest.py"]


def _all_reads():
    """{(파일, 함수): [줄]} — 저장소 전체에서 기본 저장소를 읽는 자리."""
    out = {}
    for rel in _sources():
        path = WD / rel
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        if NAME not in text and SITE_KEY not in text:
            continue                                # 파싱을 아낀다 — 글자로도 없으면 읽는 자리도 없다
        for fn, line in collect(text, str(path)):
            out.setdefault((rel, fn), []).append(line)
    return out


# ------------------------------------------------------------------ 모으는 쪽의 꼴

def test_collect_counts_reads_but_not_words_about_them():
    src = '''
"""모듈 글 — merge.default_repo 를 말한다."""
X = config.MERGE_REPO_DEFAULT
def a(conn):
    """docstring 은 말하는 것 — MERGE_REPO_DEFAULT 와 merge.default_repo."""
    # 주석: MERGE_REPO_DEFAULT
    return config._site("merge.default_repo", "") or config.MERGE_REPO_DEFAULT
def b():
    def inner():
        return MERGE_REPO_DEFAULT
    return inner
class C:
    """클래스 글 merge.default_repo"""
    def m(self):
        return sitecfg.get(f"merge.default_repo")
'''
    assert sorted(fn for fn, _line in collect(src)) == ["<module>", "a", "a", "inner", "m"]


# ------------------------------------------------------------------ 저장소

def test_default_repo_is_read_only_where_listed():
    """기본 저장소를 읽는 자리가 허용 목록과 같다 — 목록 밖은 새 읽기, 목록에만 있는 것은 지워진 자리다."""
    got = set(_all_reads())
    new, gone = sorted(got - set(READ_OK)), sorted(set(READ_OK) - got)
    assert not new, (f"기본 저장소(`merge.default_repo`·`MERGE_REPO_DEFAULT`)를 새로 읽는 자리 {new} — 이슈의 저장소를 정하는 자리면 "
                     "안 된다(`repos.repo_key_for` 는 「안 정함」을 낸다). 머지 줄·정지 키·push 기준선이면 READ_OK 에 이름으로 더한다")
    assert not gone, f"허용 목록에만 있고 코드에는 없는 자리 {gone} — 목록에서 지운다"


def test_issue_judgment_files_never_read_the_default_repo():
    """이슈 판정의 몫인 파일(저장소 판정·고르기·발사 자리·화면 보내기 …)은 기본 저장소를 한 번도 안 읽는다 — `repos.py` 가 다시 읽으면 빨강."""
    bad = sorted((rel, fn, lines) for (rel, fn), lines in _all_reads().items() if rel in JUDGE_FILES)
    assert not bad, f"이슈 판정 파일이 기본 저장소를 읽는다: {bad}"
    assert not [k for k in READ_OK if k[0] in JUDGE_FILES], "허용 목록에 이슈 판정 파일을 올릴 수 없다"


def test_every_allowed_read_has_a_reason():
    assert all(why.strip() for why in READ_OK.values())
