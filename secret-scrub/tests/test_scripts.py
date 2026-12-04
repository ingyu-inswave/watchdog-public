"""secret-scrub 의 테스트 스크립트를 pytest 로 모은다(4단계 판 B).

`test_scrub.py` 는 pytest 함수가 아니라 `main()` 이 실패 수로 끝나는 스크립트라 pytest 로 모으면 0건이다. 여기서
자식 프로세스로 돌려 `main()` 의 종료코드 0(실패 0)을 단언한다. 훅 경로 스크립트(`test_hooks.py`)는 그 훅을 가진
claude-home 으로 옮겼다(이슈 #2294 판 A 작업 5) — claude-home 게이트의 `scrub-hooks` 레인이 돌린다.
"""
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent


def _run(name):
    r = subprocess.run([sys.executable, str(HERE / name)], capture_output=True, text=True, timeout=600)
    fails = [line for line in r.stdout.splitlines() if line.startswith("FAIL")]
    assert r.returncode == 0 and not fails, \
        f"{name} rc={r.returncode}\n" + "\n".join(fails[:40]) + f"\n{r.stderr[-2000:]}"


def test_scrub_script():
    _run("test_scrub.py")


# 옛 자리 `tools/secret-scrub` 를 부르는 실행 호출자(결정 1083.6) — (파일, 그 파일이 적은 경로 글자, 뿌리 기준 경로).
_CALLERS = (
    (".githooks/pre-commit", "$ROOT/tools/secret-scrub/scrub.py", "tools/secret-scrub/scrub.py"),
    (".githooks/pre-push", "$ROOT/tools/secret-scrub/scrub.py", "tools/secret-scrub/scrub.py"),
    ("scripts/sync-pull.sh", "$CLAUDE_HOME/tools/secret-scrub/scrub.py", "tools/secret-scrub/scrub.py"),
    ("tools/gmail/harness-scrub", "$HERE/../secret-scrub/scrub.py", "tools/gmail/../secret-scrub/scrub.py"),
    ("tools/gmail/harness_scrub.py", "Path(__file__).resolve().parent.parent / 'secret-scrub'",
     "tools/gmail/../secret-scrub/scrub.py"),
)


def test_old_secret_scrub_path_is_proxy():
    """옛 자리는 실제 디렉터리이고, 그 안의 `scrub.py` 는 트리 안 `secret-scrub/scrub.py` 를 싣는 대리 파일이다
    (이슈 #2294 판 A, spec 3.5 ㄱ — claude-home 은 관제소 트리를 `wdtree` 규칙으로만 찾는다). 실행 호출자 다섯이
    부르는 경로가 그 대리 파일로 풀린다. 옛 자리는 claude-home 에 있고 관제소는 제 레포라, claude-home 자리는
    `helpers.claude_home_root()` 로 받는다 — 그 자리에 옛 자리가 없으면(관제소 발행본) skip 한다."""
    from helpers import skip_without_claude_home
    old = skip_without_claude_home("tools", "secret-scrub")
    root = old.parent.parent
    new = HERE.parent / "scrub.py"
    proxy = old / "scrub.py"
    assert old.is_dir() and not old.is_symlink(), "옛 자리 tools/secret-scrub 는 실제 디렉터리여야 한다"
    assert proxy.is_file() and not proxy.is_symlink(), "옛 자리의 scrub.py 는 대리 파일이어야 한다"
    assert 'wdfacade.load("secret-scrub/scrub.py", globals())' in proxy.read_text(encoding="utf-8"), \
        "대리 파일이 트리 안 secret-scrub/scrub.py 를 싣지 않는다"
    for caller, literal, rel in _CALLERS:
        text = (root / caller).read_text(encoding="utf-8")
        assert literal in text, f"{caller} 가 부르는 경로 글자가 바뀌었다 — 이 표를 고쳐라: {literal}"
        got = (root / rel).resolve()
        assert got == proxy.resolve(), f"{caller} 의 {rel} 이 옛 자리의 대리 파일로 안 풀린다: {got}"
    assert new.is_file(), "대리 파일이 싣는 진짜 파일이 트리에 없다"
