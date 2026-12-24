"""상태 뿌리 글자 그물(이슈 #20204 판 1) — `~/.watchdog` 가 `wdhome` 밖에 다시 박히면 실패한다.

한 리눅스 계정에 관제소를 여러 벌 깔려면 상태 경로가 모두 `WATCHDOG_HOME` 뿌리에서 나와야 한다. 새 코드가
`~/.watchdog/…` 를 문자열로 박으면 둘째 벌이 첫 벌의 DB·토큰을 쓴다.

통과하는 꼴(계획서 「규칙」):
- `wdhome.py` 자체.
- 같은 줄에 `WATCHDOG_HOME` 이 있다 — 트리 모듈을 싣지 않는 독립 스크립트의 한 줄 폴백, 셸의 `${WATCHDOG_HOME:-…}`.
- 글자 앞이 「기본 」·「기본: 」 — 사람에게 보이는 안내 글(`$WATCHDOG_HOME/token(기본 ~/.watchdog/token)`).
- 문서 문자열·주석은 보지 않는다.

보는 곳: 관제소 루트·`bin/`·`plugins/`·`claude-plugin/`·`diff-report/`·`secret-scrub/` 의 시험 밖 파이썬(확장자 없는
파이썬 `bin/*` 포함)과 셸, 그리고 핵심·플러그인 유닛 템플릿(`systemd/*.in`). 팀 서버(`server/`, 뿌리
`~/.watchdog-server`)·증거·spec·plan·문서·시험은 밖이다.
유닛 템플릿은 줄마다 systemd 지정자 꼴 `%h/.watchdog` 만 본다(주석 포함) — 상태 뿌리는 `@WD_HOME@` 으로 쓴다(판 2).
주석·`Description=` 의 `~/.watchdog` 은 systemd 가 펴지 않는 사람 글이라 통과한다.
"""
import io
import os
import re
import tokenize

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCAN_DIRS = ("", "bin", "plugins", "claude-plugin", "diff-report", "secret-scrub", "systemd")
SKIP_DIRS = {".git", "node_modules", "tests", "specs", "plans", "docs", "evidence", "server", "web", "assets",
             "__pycache__", ".claude", "live-copy"}
SKIP_FILES = {"wdhome.py", "conftest.py"}
# 일부러 기본 뿌리 글자를 둔 자리 — 파일 → 그 줄에 든 글자. 줄 번호가 아니라 글자로 묶어 줄이 밀려도 산다.
ALLOW = {
    # 옛 홈 상대 TLS 상수 — 시험과 `fileview` 비밀 자리 목록이 기본 뿌리 자리로 읽는다(새 기본값은 wdhome.path("tls")).
    "config.py": ('TLS_CERT_REL = ".watchdog/tls/console.crt"', 'TLS_KEY_REL = ".watchdog/tls/console.key"'),
    # 이름 있는 벌을 걷을 때도 기본 벌 뿌리를 배포 사본 자리로 지우지 않는다(이슈 #20204 판 2). 벌 가드는 `instances.py` 가 견준다.
    "bin/uninstall": ('WD_DEFAULT_ROOT="$HOME/.watchdog"',),
    # 배포 락은 머지 워커 락과 같이 기계 전체 — 기본 뿌리다(이슈 #20204 판 1 결정). 벌 가드는 `instances.py` 가 견준다.
    "bin/deploy-console": ('DEPLOY_LOCK="$HOME/.watchdog/merge-deploy.lock"',),
    # 기본 벌 자리 — `WATCHDOG_HOME` 과 상관없이 기본 뿌리를 견준다(`wdhome` 을 import 하지 않는 모듈, 이슈 #20204 판 2).
    "instances.py": ('DEFAULT_REL = ".watchdog"',),
    # 받은 HOME 아래 기본 뿌리를 늘 훑고 `WATCHDOG_HOME` 뿌리를 더한다.
    "secret-scrub/scrub.py": ('dirs = [home / ".watchdog"]',),
    # 관제소 코드 없는 사본 PC 에서 도는 한 파일 — 원래 뿌리는 사본의 요약이 말하고, 요약이 없을 때만 짐작한다(이슈 #20676).
    "consolecopy_restore.py": ('HOME_GUESS = ".watchdog"',),
}

# 문자열 토큰 안의 `.watchdog` 경로 조각 — 앞이 따옴표·`/`·`}`(f-string 자리) 이고 뒤가 `-`·글자가 아니면 상태 뿌리다
# (`~/.watchdog`, `".watchdog"`, `f"{home}/.watchdog/x"`, `"$HOME/.watchdog"`). `.watchdog-server` 는 팀 서버다.
PY_LIT = re.compile(r"""(?:^|(?<=[/"'}]))\.watchdog(?![-\w])""")
SH_LIT = re.compile(r"""(?:\$\{?HOME\}?"?|~)/\.watchdog(?![-\w])""")
# 저장소 안 상대 경로(상태 뿌리가 아니다) — `<저장소>/.watchdog/repo.toml`.
REPO_REL = re.compile(r"""^[rbufRBUF]*['"]\.watchdog/(?:repo\.toml)?['"]$""")
OK_BEFORE = re.compile(r"기본:? ?$")
# 유닛 템플릿의 상태 뿌리 — systemd 지정자 꼴. `%h/.watchdog-server` 는 팀 서버다.
TPL_LIT = re.compile(r"%h/\.watchdog(?![-\w])")


def _is_python(path):
    if path.endswith(".py"):
        return True
    if "." in os.path.basename(path):
        return False
    try:
        with open(path, encoding="utf-8") as f:
            first = f.readline()
    except (UnicodeDecodeError, OSError):
        return False
    return first.startswith("#!") and "python" in first


def _is_shell(path):
    if path.endswith(".sh"):
        return True
    if "." in os.path.basename(path):
        return False
    try:
        with open(path, encoding="utf-8") as f:
            first = f.readline()
    except (UnicodeDecodeError, OSError):
        return False
    return first.startswith("#!") and ("sh" in first.split("/")[-1]) and "python" not in first


def _files():
    for top in SCAN_DIRS:
        base = os.path.join(WD, top)
        if top == "":
            for fn in sorted(os.listdir(base)):
                p = os.path.join(base, fn)
                if os.path.isfile(p) and fn not in SKIP_FILES:
                    yield p
            continue
        for dp, dns, fns in os.walk(base):
            dns[:] = sorted(d for d in dns if d not in SKIP_DIRS)
            for fn in sorted(fns):
                if fn in SKIP_FILES or fn.startswith("test_"):
                    continue
                yield os.path.join(dp, fn)


def _ok(code, line, start):
    """`code` 는 주석을 뗀 줄 — 줄 끝 `# WATCHDOG_HOME` 주석으로 통과하는 구멍을 막는다(리뷰 I4)."""
    return "WATCHDOG_HOME" in code or bool(OK_BEFORE.search(line[:start]))


def _py_hits(path):
    src = open(path, encoding="utf-8").read()
    lines = src.splitlines()
    toks = list(tokenize.generate_tokens(io.StringIO(src).readline))
    code = list(lines)  # 줄마다 주석을 뗀 글
    for t in toks:
        if t.type == tokenize.COMMENT:
            ln = t.start[0] - 1
            code[ln] = code[ln][:t.start[1]]
    hits = []
    prev = None
    for t in toks:
        if t.type in (tokenize.STRING, getattr(tokenize, "FSTRING_MIDDLE", -1)):
            doc = t.type == tokenize.STRING and prev in (None, tokenize.NEWLINE, tokenize.INDENT,
                                                          tokenize.DEDENT)
            if not doc and not REPO_REL.match(t.string):
                for m in PY_LIT.finditer(t.string):
                    if t.string[m.end():].startswith("/repo.toml"):  # 저장소 안 상대 경로
                        continue
                    ln = t.start[0] + t.string[:m.start()].count("\n")
                    line = lines[ln - 1]
                    col = line.find(".watchdog")
                    if not _ok(code[ln - 1], line, max(col - 2, 0)):
                        hits.append((ln, line.strip()[:120]))
        if t.type not in (tokenize.COMMENT, tokenize.NL):
            prev = t.type
    return hits


def _sh_hits(path):
    hits = []
    for ln, line in enumerate(open(path, encoding="utf-8").read().splitlines(), 1):
        if line.lstrip().startswith("#"):
            continue
        code = re.sub(r"\s#.*$", "", line)
        for m in SH_LIT.finditer(code):
            if not _ok(code, line, m.start()):
                hits.append((ln, line.strip()[:120]))
    return hits


def _tpl_hits(path):
    return [(ln, line.strip()[:120]) for ln, line in enumerate(open(path, encoding="utf-8").read().splitlines(), 1)
            if TPL_LIT.search(line)]


def test_no_state_root_literal_outside_wdhome():
    bad = []
    for p in _files():
        rel = os.path.relpath(p, WD)
        if p.endswith(".in"):
            hits = _tpl_hits(p)
        elif _is_python(p):
            hits = _py_hits(p)
        elif _is_shell(p):
            hits = _sh_hits(p)
        else:
            continue
        for ln, text in hits:
            if any(a in text for a in ALLOW.get(rel, ())):
                continue
            bad.append(f"{rel}:{ln}: {text}")
    assert not bad, ("상태 뿌리 글자 `~/.watchdog` 는 wdhome.path(...)·한 줄 폴백(WATCHDOG_HOME)·「기본 」 안내로만 —\n"
                     + "\n".join(bad))


def test_net_catches_a_planted_literal(tmp_path):
    """그물이 실제로 잡는지 — 심은 글자는 잡고 허용 꼴은 통과시킨다."""
    bad = tmp_path / "bad.py"
    bad.write_text('import os\nP = os.path.expanduser("~/.watchdog/x")\nQ = os.path.join("~", ".watchdog")\n'
                   'R = f"{HOME}/.watchdog/token"\nS = os.path.join(HOME, ".watchdog/token")\n'
                   'T = os.path.expanduser("~") + "/.watchdog/x"\nU = "$HOME/.watchdog/x"\n'
                   'V = "~/.watchdog/x"  # WATCHDOG_HOME 주석으로는 못 빠진다\n'
                   'W = "~/.watchdog-server/x"\nX = ".watchdog/repo.toml"\n', encoding="utf-8")
    assert sorted({ln for ln, _ in _py_hits(str(bad))}) == [2, 3, 4, 5, 6, 7, 8]
    ok = tmp_path / "ok.py"
    ok.write_text('"""~/.watchdog 문서."""\nimport os\n'
                  'H = os.environ.get("WATCHDOG_HOME") or os.path.expanduser("~/.watchdog")\n'
                  'M = "WATCHDOG_TOKEN 또는 $X/token(기본 ~/.watchdog/token)"\n', encoding="utf-8")
    assert _py_hits(str(ok)) == []
    sh = tmp_path / "s.sh"
    sh.write_text('#!/bin/sh\n# ~/.watchdog 주석\nWD_HOME="${WATCHDOG_HOME:-$HOME/.watchdog}"\n'
                  'cat "$HOME/.watchdog/token"\nX="$HOME"/.watchdog/a\nY=~/.watchdog/b  # WATCHDOG_HOME\n',
                  encoding="utf-8")
    assert [ln for ln, _ in _sh_hits(str(sh))] == [4, 5, 6]
    tpl = tmp_path / "t.service.in"
    tpl.write_text('[Service]\nEnvironmentFile=-%h/.watchdog/x\nEnvironmentFile=-@WD_HOME@/x\n# ~/.watchdog 주석\n'
                   'Environment=WATCHDOG_SITE=%h/.watchdog-server/site.toml\n# %h/.watchdog 주석도 잡는다\n'
                   'WorkingDirectory=%h/.watchdog\n', encoding="utf-8")
    assert [ln for ln, _ in _tpl_hits(str(tpl))] == [2, 6, 7]
    # 그물이 템플릿 자리를 실제로 훑는다(핵심·플러그인 둘 다).
    seen = {os.path.relpath(p, WD) for p in _files() if p.endswith(".in")}
    assert "systemd/console.service.in" in seen and "plugins/meetings/systemd/stt-ingest.service.in" in seen
