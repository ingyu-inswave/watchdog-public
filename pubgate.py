#!/usr/bin/env python3
"""공개 게이트와 발행 경계(4단계 계획 「공통 계약」). 표준 라이브러리만 쓰고, 개인 값을 담지 않는다.

발행 경계:
- `PROJECT_PLUGINS` 는 관제소 레포에 들지 않고 자기 프로젝트 레포로 따로 발행하는 플러그인이다(결정
  1083.11, 1083.15). 관제소 테스트 레인 (1) 은 이 플러그인을 켜지 않고, 레인 (2) 가 따로 잰다
  (`bin/claude-test`). 루트 conftest 는 이 이름으로 「관제소 레인의 테스트인가」를 가른다.
- `PUBLISH_EXCLUDE` 는 관제소 발행 트리에서 빼는 자리(관제소 디렉터리 기준, 디렉터리는 `/` 로 끝난다).
  `archive_pathspec` 이 `git archive` pathspec 으로, 리터럴 그물과 이 게이트가 걷기 제외로 쓴다.
- `publish_docs` 는 발행 트리의 문서에서 빠지는 파일로 가는 링크를 걷는다(이슈 #20117).
- `lane1_runs` 는 레인 (1) 과 diff-report 의 `(이름, cwd, 대상, env)` 묶음이다 — `bin/claude-test`, CI
  워크플로(`--pytest`), `bin/publish` 가 같은 목록을 쓴다.

게이트 셋(일치 하나가 `Hit(규칙, 상대경로, 줄)` 하나):
1. 비밀 — secret-scrub `PATTERNS`(Discord 웹훅 URL 포함)를 `<관제소>/secret-scrub/scrub.py` 에서 경로로
   싣는다. `values` 면 이 머신의 비밀 값(`load_secret_values`)도 대조한다.
2. 리터럴 — 일반 규칙 `RULES`(리터럴 그물의 정본) + `local` 이면 이 머신의 신원(홈, 사용자 이름, 호스트명,
   git 메일 — 그때 읽는다, 단어 경계). 플러그인이 `plugin.py` 에 선언한 `TEAM_LITERALS`(팀 공용 값,
   결정 1049.4)는 그 플러그인 디렉터리 안에서만 받는다 — 관제소 대상에서는 트리 안 플러그인 각자, 플러그인
   발행(`--plugin`)에서는 그 플러그인 하나. 그 밖(발행본의 다른 파일)에서는 일치로 센다.
3. 고객사 이름 — 사용자 목록 파일(결정 1083.9). 라틴 이름은 쓴 대소문자 그대로 단어 경계에서, 한글이
   든 이름은 바로 앞 글자가 한글이 아닐 때만 맞는다. 파일이 없으면 경고만.

파일 내용과 함께 파일의 상대경로도 고객사 규칙과 일반 리터럴 규칙으로 잰다 — 경로 일치는 「규칙 · 경로:0」이다.
경로에는 신원 규칙(이 머신의 값)을 대지 않는다 — 홈 값은 상대경로에 설 수 없고(절대경로 꼴은 일반 규칙 `home_abs`
가 잰다), 사용자 이름·호스트명이 든 파일 이름은 없어서다(2026-10-15 발행 트리 실측 0, #1085 재리뷰 Minor ②).

출력은 「규칙 · 파일:줄」뿐이다 — 일치한 글자를 찍지 않는다. CI 로그는 레포에 접근하는 협업자가 보고,
비밀값이나 고객사 이름을 그대로 찍으면 게이트가 누출 통로가 된다.

    python3 pubgate.py --ci <dir>                       # 비밀 패턴 + 일반 규칙(신원·고객사·값 대조 없음)
    python3 pubgate.py --local <dir> [--plugin <이름>]   # 셋 다(고객사 목록은 site.toml [publish])
    python3 pubgate.py --pytest <dir>                   # 레인 (1) 과 diff-report pytest

`quick_groups` 는 머지 등록(`bin/merge-request`) 앞의 빠른 검사다 — 바꾼 파일의 글만 리터럴과 고객사 이름으로 잰다
(이슈 #20102, 트리 전체를 걷는 `--local` 은 80초 남짓이라 등록에 못 붙인다).

이 파일도 발행 트리라 규칙에 걸리는 글자를 그대로 적지 않는다(패턴은 조각을 이어 짓는다).
"""
import argparse
import ast
import collections
import importlib.util
import os
import posixpath
import re
import socket
import subprocess
import sys
import tempfile
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))

PROJECT_PLUGINS = ("edgesquare",)

# 관제소 발행 트리에서 빼는 자리 — 기록(spec 6절), 실제 기록을 캡처한 안내서(결정 1083.7 — 이슈 #20083 에서 편마다
# 캡처를 보고 예시 기록으로 찍은 1~5편은 실었다. 조정자 안내는 캡처에 고객사 이름과 홈 경로가 있어 글과 캡처
# 폴더(이슈 #1622) 둘 다 뺀다), 라이브 콘솔 하네스(판 B Task 0 재측정 3 — 레인 (1) 이 import·경로로 읽지 않는다), 작업 레포 선언과 git 훅(이슈 #2294 판 A
# spec 3.7·3.10 — 작업 레포 몫이라 공개 레포에는 싣지 않는다).
PUBLISH_EXCLUDE = (
    ".watchdog/",
    ".githooks/",
    "evidence/",
    "specs/",
    "plans/",
    "docs/coordinator-guide.html",
    "docs/guide-img/coordinator-guide/",
    "tests/live/",
)
# 추적되지 않는 산출물 자리 — 발행본(`git archive`)에는 없지만 작업 트리를 걸을 때 뺀다(이슈 #1052).
ARTIFACT_PATHS = ("diff-report/served/", "diff-report/.run/")
# 이름으로 어디서든 빼는 디렉터리 — 캐시와 저장소 메타. `.claude` 는 관제소가 레포 뿌리일 때 생기는 워크트리 자리
# (`.claude/worktrees/`, 이슈 #2294 판 A)이고 `.worktrees` 는 손으로 만든 워크트리 자리다(이슈 #20536) — 남의 판 사본을 걷지 않게 뺀다. 같은 이름의 파일도 뺀다 — 워크트리 뿌리의
# `.git` 은 디렉터리가 아니라 본 저장소 자리(홈 절대경로)를 적은 파일이라, 걸으면 머지 게이트(워크트리)가 개인 리터럴로 선다.
SKIP_NAMES = frozenset({".git", "__pycache__", ".pytest_cache", "node_modules", ".claude", ".worktrees"})

Hit = collections.namedtuple("Hit", "rule path line")
Run = collections.namedtuple("Run", "name cwd targets env")


class Skipped(list):
    """빈 일치 목록 — 그 게이트를 건너뛰었다(고객사 이름 목록이 없거나 이름이 0개일 때). 진짜 0 과 요약에서 가르고,
    `reason` 이 왜 건너뛰었는지를 요약 괄호에 싣는다(「목록 없음」·「목록 비어 있음」)."""

    def __init__(self, reason="목록 없음"):
        super().__init__()
        self.reason = reason


def group_label(gate, hits):
    """요약의 게이트 한 칸 — 「고객사 2」, 건너뛴 게이트는 「고객사 건너뜀(목록 없음)」·「고객사 건너뜀(목록 비어 있음)」."""
    if isinstance(hits, Skipped):
        return f"{gate} 건너뜀({hits.reason})"
    return f"{gate} {len(hits)}"


def console_exclude(project=PROJECT_PLUGINS):
    """관제소 발행 트리를 걸을 때 뺄 자리 — 제외 목록, 프로젝트 플러그인, 산출물."""
    return PUBLISH_EXCLUDE + tuple(f"plugins/{p}/" for p in project) + ARTIFACT_PATHS


def archive_pathspec(prefix, project=PROJECT_PLUGINS):
    """`git archive <sha> -- <이것>` 에 넘길 pathspec — `prefix`(저장소 뿌리에서 관제소 디렉터리까지)와
    제외 목록·프로젝트 플러그인의 `:(exclude)` 들."""
    prefix = prefix.strip("/")
    base = (prefix + "/") if prefix and prefix != "." else ""
    out = [prefix if base else "."]
    out += [f":(exclude){base}{e.rstrip('/')}" for e in PUBLISH_EXCLUDE]
    out += [f":(exclude){base}plugins/{p}" for p in project]
    return out


# ── 공개본에 없는 파일로 가는 링크(이슈 #20117) ──────────────────────────────────────────
# 원본 문서는 작업 레포에서 설계서·조정자 안내로 가는 길을 그대로 두고, 발행 트리를 만들 때만 걷는다(`bin/publish`).
# HTML 에서 공개본에 싣지 않을 조각은 이 표지 둘로 감싼다 — 링크만 풀면 「읽을 곳」에 없는 문서 이름이 남아서다.
WORK_ONLY_OPEN, WORK_ONLY_CLOSE = "<!-- 작업 레포만 -->", "<!-- /작업 레포만 -->"
_WORK_ONLY = re.compile(re.escape(WORK_ONLY_OPEN) + ".*?" + re.escape(WORK_ONLY_CLOSE) + r"\n?", re.S)
_MD_LINK = re.compile(r"\[([^\[\]]*)\]\(([^()\s]+)\)")
_HTML_LINK = re.compile(r"""\b(?:href|src)\s*=\s*["']([^"']+)["']""")


def unpublished_target(rel, url):
    """문서 `rel`(관제소 디렉터리 기준)의 상대 링크 `url` 이 발행에서 빠지는 자리를 가리키면 참."""
    path = re.split(r"[?#]", url, maxsplit=1)[0]
    if not path or path.startswith("/") or re.match(r"[A-Za-z][\w+.-]*:", path):
        return False
    to = posixpath.normpath(posixpath.join(posixpath.dirname(rel), path))
    return any(to == e.rstrip("/") or to.startswith(e.rstrip("/") + "/") for e in console_exclude())


def public_text(rel, text):
    """문서 글의 공개본 꼴 — HTML 은 표지로 감싼 조각을 빼고, md 는 공개본에 없는 파일로 가는 링크를 풀어 글자만 남긴다."""
    if rel.endswith(".html"):
        return _WORK_ONLY.sub("", text)
    if rel.endswith(".md"):
        return _MD_LINK.sub(lambda m: m[1] if unpublished_target(rel, m[2]) else m[0], text)
    return text


def unpublished_links(rel, text):
    """공개본 꼴의 글에 남은, 발행에서 빠지는 파일로 가는 링크 → [(줄, 주소)]."""
    found = [(m.start(), m[1]) for m in _HTML_LINK.finditer(text)]
    if rel.endswith(".md"):
        found += [(m.start(), m[2]) for m in _MD_LINK.finditer(text)]
    return [(text.count("\n", 0, at) + 1, url) for at, url in sorted(found) if unpublished_target(rel, url)]


def publish_docs(root):
    """발행 트리(`root`)의 md·html 을 공개본 꼴로 고쳐 쓴다. 고친 파일의 상대경로를 돌려준다."""
    out = []
    for path, rel in files(root):
        if not rel.endswith((".md", ".html")) or os.path.islink(path):
            continue
        text = read_text(path)
        new = text if text is None else public_text(rel, text)
        if new != text:
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(new)
            out.append(rel)
    return out


# ── 리터럴 규칙(리터럴 그물 `tests/test_personal_literals.py` 의 정본) ─────────────────────
_WD = "watch" + "dog"
RULES = {
    "home_abs": re.compile("/" + "home" + r"/[a-z_][a-z0-9_-]*"),
    "priv_ip": re.compile(
        # 점 자리에 정규식 이스케이프도 받는다(`\.`, 따옴표 문자열 안의 `\\.`) — 테스트·하네스가
        # 주소를 패턴으로 적은 자리.
        r"(?<![\d.])(?:10|192\\{0,2}\.168|172\\{0,2}\.(?:1[6-9]|2\d|3[01]))"
        r"(?:\\{0,2}\.\d{1,3}){2,3}(?![\d.]|\\+\.)"),
    "email": re.compile(
        r"(?<![\w.+-])(?!git@)[\w.+-]+@(?!example\.(?:com|org|net)\b)"
        r"(?![\w-]+(?:\.[\w-]+)*\.(?:test|example|invalid|localhost)(?![\w-]|\.[\w-]))"
        r"[\w-]+(?:\.[\w-]+)*\.[A-Za-z]{2,}\b",
        re.ASCII),
    "self_loc": re.compile(re.escape("/".join((".claude", "tools", _WD))) + r"\b"),
    "deploy_loc": re.compile(r"(?:~|%h|\$HOME|\$\{HOME\}|HOME\")/" + _WD + r"\b"),
}
LOCAL = "local_identity"
TEAM = "team_literal"


def _git_email(root):
    try:
        p = subprocess.run(["git", "-C", root, "config", "user.email"],
                           capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return ""
    return p.stdout.strip() if p.returncode == 0 else ""


def local_values(root=HERE):
    """이 머신의 신원 값 — 홈, 사용자 이름, 호스트명, git 메일. 3글자 미만이거나 빈 값은 뺀다."""
    vals = [os.environ.get("HOME", ""), os.environ.get("USER", "")]
    try:
        vals.append(socket.gethostname())
    except OSError:
        pass
    vals.append(_git_email(root))
    out = []
    for v in vals:
        v = (v or "").strip()
        if len(v) >= 3 and v not in out:
            out.append(v)
    return out


def identity_rx(values):
    """신원 값들을 긴 것부터 이은 정규식 하나(한 위치를 한 번만 센다) — 앞뒤가 글자가 아닐 때만 맞는다
    (사용자 이름이 다른 낱말 안에 든 자리, 예컨대 짧은 이름이 흔한 영단어의 앞부분인 경우를 안 센다)."""
    if not values:
        return None
    alts = sorted(values, key=len, reverse=True)
    return re.compile(r"(?<![\w])(?:" + "|".join(re.escape(v) for v in alts) + r")(?![\w])",
                      re.IGNORECASE)


def team_literals(root=HERE):
    """{플러그인 디렉터리(절대경로): frozenset} — `plugins/*/plugin.py` 의 `TEAM_LITERALS` 를 AST 로 읽는다
    (import 하지 않는다). `frozenset({...})`, `frozenset([...])`, 집합·목록·튜플 글자를 받는다."""
    out = {}
    pdir = os.path.join(root, "plugins")
    try:
        names = sorted(os.listdir(pdir))
    except OSError:
        return out
    for n in names:
        lits = plugin_team_literals(os.path.join(pdir, n))
        if lits is not None:
            out[os.path.join(pdir, n)] = lits
    return out


def plugin_team_literals(plugin_dir):
    """플러그인 디렉터리 하나의 `TEAM_LITERALS`(frozenset). `plugin.py` 가 없거나 선언이 없으면 None."""
    path = os.path.join(plugin_dir, "plugin.py")
    if not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8") as f:
        return team_literals_source(f.read())


def team_literals_source(src):
    """`plugin.py` 글 하나의 `TEAM_LITERALS`(frozenset), 선언이 없으면 None — `plugin_team_literals` 와 등록 전
    빠른 검사(브랜치 끝의 글을 읽는다)가 같이 쓴다."""
    tree = ast.parse(src)
    for node in tree.body:
        if not (isinstance(node, ast.Assign) and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)
                and node.targets[0].id == "TEAM_LITERALS"):
            continue
        v = node.value
        if isinstance(v, ast.Call) and getattr(v.func, "id", "") == "frozenset":
            if not v.args:
                return frozenset()
            v = v.args[0]
        return frozenset(ast.literal_eval(v))
    return None


# ── 트리 걷기 ────────────────────────────────────────────────────────────────

def files(root, exclude=()):
    """(절대경로, `/` 로 이은 상대경로) — 이름 순. `exclude` 는 root 기준 자리(디렉터리는 `/` 로 끝난다)."""
    ex = set(exclude)
    for dp, dns, fns in os.walk(root):
        rel_dp = os.path.relpath(dp, root)
        rel_dp = "" if rel_dp == "." else rel_dp.replace(os.sep, "/") + "/"
        dns[:] = sorted(d for d in dns if d not in SKIP_NAMES and rel_dp + d + "/" not in ex)
        for fn in sorted(fns):
            if fn not in SKIP_NAMES and rel_dp + fn not in ex:
                yield os.path.join(dp, fn), rel_dp + fn


def read_text(path):
    """UTF-8 글이면 그 글, 바이너리(NUL)·다른 인코딩·못 읽음이면 None."""
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError:
        return None
    return decode_text(raw)


def decode_text(raw):
    """바이트 → UTF-8 글, 바이너리(NUL)·다른 인코딩이면 None(`read_text` 와 같은 잣대)."""
    if b"\0" in raw:
        return None
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return None


def _line(text, pos):
    return text.count("\n", 0, pos) + 1


def _spans(text, lits):
    out = []
    for lit in lits:
        start = text.find(lit)
        while start != -1:
            out.append((start, start + len(lit)))
            start = text.find(lit, start + 1)
    return out


def scan(root, rules, exclude=(), team=None, path_rules=()):
    """[Hit] — `rules` 는 {규칙: 정규식} 이나 (규칙, 정규식) 목록(같은 규칙 이름이 여럿일 때). `team` 은 {디렉터리(절대경로): 글자 셋} — 그 디렉터리 안 파일에서
    그 글자가 덮는 자리의 일치는 안 센다. `path_rules` 에 든 규칙은 파일의 상대경로에도 대 보고, 맞으면
    줄 0 으로 센다(바이너리 파일의 경로도 잰다)."""
    team = team or {}
    rules = list(rules.items()) if isinstance(rules, dict) else list(rules)
    on_path = [(n, rx) for n, rx in rules if n in set(path_rules)]
    out = []
    for path, rel in files(root, exclude):
        lits = next((t for d, t in team.items()
                     if path.startswith(d.rstrip(os.sep) + os.sep)), frozenset())
        out += _scan_one(rel, read_text(path), rules, on_path, lits)
    return out


def _scan_one(rel, text, rules, on_path, lits):
    """파일 하나의 [Hit] — 경로 규칙(`on_path`)은 `rel` 에, 모든 규칙은 글에 댄다. `text` 는 글이나 None(바이너리 —
    경로만 잰다). `lits` 가 덮는 자리의 일치는 안 센다."""
    out = []
    if on_path:
        pspans = _spans(rel, lits) if lits else []
        for name, rx in on_path:
            if any(not any(a <= m.start() and m.end() <= b for a, b in pspans)
                   for m in rx.finditer(rel)):
                out.append(Hit(name, rel, 0))
    if text is None:
        return out
    spans = _spans(text, lits) if lits else []
    for name, rx in rules:
        for m in rx.finditer(text):
            if any(a <= m.start() and m.end() <= b for a, b in spans):
                continue
            out.append(Hit(name, rel, _line(text, m.start())))
    return out


def in_publish_tree(rel, exclude=None):
    """관제소 디렉터리 기준 상대경로 `rel` 을 발행 게이트의 트리 걷기(`files(root, console_exclude())`)가 밟는가 —
    `SKIP_NAMES` 에 든 마디, 제외 자리(디렉터리는 접두, 파일은 같음)를 뺀다. 등록 전 빠른 검사가 게이트보다 넓게
    잡지 않게 하는 잣대다."""
    ex = console_exclude() if exclude is None else exclude
    if any(part in SKIP_NAMES for part in rel.split("/")):
        return False
    return not any(rel.startswith(e) if e.endswith("/") else rel == e for e in ex)


def text_hits(items, rules, team=None, path_rules=()):
    """[Hit] — `scan` 의 글 꼴. `items` 는 [(상대경로, 글 또는 None)], `team` 은 {상대 디렉터리: 글자 셋}(그
    디렉터리 안 경로에서만 받는다)."""
    team = team or {}
    rules = list(rules.items()) if isinstance(rules, dict) else list(rules)
    on_path = [(n, rx) for n, rx in rules if n in set(path_rules)]
    out = []
    for rel, text in items:
        lits = next((t for d, t in team.items() if rel.startswith(d.rstrip("/") + "/")), frozenset())
        out += _scan_one(rel, text, rules, on_path, lits)
    return out


# ── 팀 모드 허용 플러그인 목록(시험이 쓰는 도우미 — 게이트가 아니다) ───────────────────────

def team_plugin_names(wd=HERE):
    """`plugin_registry.TEAM_PLUGINS` 의 이름들 — AST 로 읽는다(`plugin_registry` 는 `config`·`notify` 를 끌고
    오는 무거운 모듈이라 게이트가 import 하지 않는다). 선언이 없으면 LookupError."""
    with open(os.path.join(wd, "plugin_registry.py"), encoding="utf-8") as f:
        tree = ast.parse(f.read())
    for node in tree.body:
        if (isinstance(node, ast.Assign) and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name) and node.targets[0].id == "TEAM_PLUGINS"):
            return tuple(ast.literal_eval(node.value))
    raise LookupError("plugin_registry.TEAM_PLUGINS 선언을 못 찾았다")


def plugin_dirs_outside_team(root, team=None):
    """발행 트리 `root` 의 `plugins/*` 디렉터리 가운데 팀 허용 목록 밖 이름(이름 순). `plugins/` 가 없으면 빈 목록.
    캐시 디렉터리(`SKIP_NAMES`)와 디렉터리가 아닌 것은 플러그인이 아니라 뺀다. 발행을 막는 데 쓰지 않는다 — 개인
    콘솔을 쓰는 팀원 몫의 일반 플러그인도 발행 트리에 실린다. 무엇을 켤지는 각 관제소의 `config.wanted_plugins` 가 정하고
    이 목록으로는 거르지 않는다."""
    team = set(team_plugin_names() if team is None else team)
    pdir = os.path.join(root, "plugins")
    try:
        names = sorted(os.listdir(pdir))
    except OSError:
        return []
    return [n for n in names
            if n not in SKIP_NAMES and os.path.isdir(os.path.join(pdir, n)) and n not in team]


# ── 게이트 ① 비밀 ─────────────────────────────────────────────────────────────

_SCRUB = []


class ScrubMissing(FileNotFoundError):
    """비밀 거름 규칙 파일이 이 트리에 없다 — 배포나 설치가 싣지 않았다. 규칙 없이 이어 가지 않는다."""


def scrub_module():
    """`<관제소>/secret-scrub/scrub.py` 를 경로로 싣는다(한 번). 파일이 없으면 `ScrubMissing` — 빈 규칙으로 넘기지 않는다."""
    if not _SCRUB:
        path = os.path.join(HERE, "secret-scrub", "scrub.py")
        if not os.path.isfile(path):
            raise ScrubMissing(f"비밀 거름 규칙 파일이 없다 — {path}")
        spec = importlib.util.spec_from_file_location("pubgate_scrub", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _SCRUB.append(mod)
    return _SCRUB[0]


def _secret_rule(repl):
    """치환 태그(`[REDACTED-GITHUB]`, `\\1[REDACTED-CLI-PASSWORD]`)에서 규칙 이름을 짓는다."""
    m = re.search(r"\[REDACTED-?([A-Z0-9_-]*)\]", repl)
    return "secret:" + ((m.group(1) or "value").lower() if m else "pattern")


def secret_hits(root, values=True, exclude=(), home=None):
    """[Hit] — secret-scrub 패턴(+Discord 웹훅 URL). `values` 면 이 머신의 비밀 값도 대조한다(규칙
    `secret:value`). 값은 출력에 실리지 않는다."""
    from pathlib import Path
    scrub = scrub_module()
    out = scan(root, [(_secret_rule(repl), pat) for pat, repl in scrub.PATTERNS], exclude)
    if values:
        vals = scrub.load_secret_values(Path(home) if home else Path.home())
        vals = sorted({v for v in vals if len(v) >= scrub._MIN_DEDICATED_LEN}, key=len, reverse=True)
        if vals:
            rx = re.compile("|".join(re.escape(v) for v in vals))
            out += scan(root, {"secret:value": rx}, exclude)
    return out


# ── 게이트 ② 리터럴 ───────────────────────────────────────────────────────────

def literal_rules(local):
    """{규칙: 정규식} — 일반 규칙 `RULES` 에 신원 값 목록 `local`(비었으면 없음)의 `LOCAL` 규칙을 더한다."""
    rules = dict(RULES)
    lrx = identity_rx(list(local or ()))
    if lrx is not None:
        rules[LOCAL] = lrx
    return rules


def literal_hits(root, local=True, team=frozenset(), exclude=(), team_root=None):
    """[Hit] — 일반 규칙 + 신원 규칙. `local` 은 True(이 머신의 값을 그때 읽는다), False·None(신원 없음),
    또는 값 목록. `team` 은 받아 줄 팀 공용 글자다 — frozenset 이면 `team_root`(없으면 root) 안의
    파일에서만, {플러그인 디렉터리: frozenset}(`team_literals`)이면 각 디렉터리 안에서만 받는다."""
    if local is True:
        local = local_values(root)
    rules = literal_rules(local)
    if isinstance(team, dict):
        tmap = {os.path.abspath(d): frozenset(t) for d, t in team.items()}
    else:
        tmap = {os.path.abspath(team_root or root): frozenset(team)} if team else {}
    return scan(root, rules, exclude, tmap, path_rules=RULES)


# ── 게이트 ③ 고객사 이름 ──────────────────────────────────────────────────────

_HANGUL = "ᄀ-ᇿ㄰-㆏가-힣"
_HANGUL_RX = re.compile(f"[{_HANGUL}]")


def customer_names(names_file):
    """목록 파일의 이름들 — 한 줄에 하나, `#` 뒤는 주석. 파일이 없으면 None."""
    try:
        with open(names_file, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except (OSError, TypeError):
        return None
    out = []
    for ln in lines:
        name = ln.split("#", 1)[0].strip()
        if name and name not in out:
            out.append(name)
    return out


def customer_rx(names):
    """이름들의 정규식 하나 — 한글이 든 이름은 앞 글자가 한글이 아닐 때만, 라틴 이름은 쓴 대소문자 그대로
    앞뒤가 영숫자가 아닐 때만 맞는다(결정 1083.9). 이름이 없으면 None."""
    alts = []
    for n in sorted(names, key=len, reverse=True):
        if _HANGUL_RX.search(n):
            alts.append(f"(?<![{_HANGUL}])" + re.escape(n))
        else:
            alts.append(r"(?<![A-Za-z0-9_])" + re.escape(n) + r"(?![A-Za-z0-9_])")
    return re.compile("|".join(alts)) if alts else None


def customer_hits(root, names_file, exclude=()):
    """[Hit] — 규칙 `customer`(파일 내용과 상대경로). 목록 파일이 없으면 빈 `Skipped` 와 stderr 경고
    (결정 1083.9) — 요약은 「고객사 건너뜀(목록 없음)」으로 찍혀 진짜 0 과 갈린다. 파일은 있되 비었거나 주석뿐이라
    이름이 0개여도 대조를 하나도 안 한 것이라 같은 `Skipped`(「목록 비어 있음」)다 — 평범한 `[]` 로 돌려주면
    요약이 「고객사 0」이 되고 머지 게이트(`bin/claude-test` 의 `pubgate` 레인)가 큐 마크를 찍는 거짓 초록이다(#1961)."""
    rx = customer_rule(names_file)
    if isinstance(rx, Skipped):
        return rx
    return _named_hits(((rel, read_text(path)) for path, rel in files(root, exclude)), names_file)


def _named_hits(items, names_file):
    """[(상대경로, 글 또는 None)] 의 고객사 [Hit]. 이름 전부를 이은 정규식(긴 갈래 + 앞 살피기)은 글자마다 1µs 남짓이라 큰 파일 하나에 0.6초,
    트리 전체에 70초다. 일치는 이름 글자를 그대로 품으므로 파일마다 글자로 든 이름만 이은 정규식으로 재도 적중이 같다(긴 것부터 잇는 순서도 같다)."""
    names = customer_names(names_file) or []
    hits, rxs = [], {}
    for rel, text in items:
        present = tuple(n for n in names if n in rel or (text is not None and n in text))
        if present:
            sub = rxs.get(present) or rxs.setdefault(present, customer_rx(present))
            hits += text_hits([(rel, text)], {"customer": sub}, path_rules=("customer",))
    return hits


def customer_rule(names_file):
    """목록 파일의 고객사 이름 정규식, 못 쓰면 stderr 경고와 빈 `Skipped`(목록 없음·이름 0개 — `customer_hits` 머리말)."""
    names = customer_names(names_file) if names_file else None
    if names is None:
        print(f"[pubgate] 경고 · 고객사 이름 목록이 없다({names_file or '설정 안 됨'}) — 고객사 이름 그물을"
              " 건너뛴다(site.toml [publish] customer_names_file)", file=sys.stderr)
        return Skipped()
    rx = customer_rx(names)
    if rx is None:
        print(f"[pubgate] 경고 · 고객사 이름 목록에 이름이 없다({names_file} — 비었거나 주석뿐) — 고객사 이름 그물을"
              " 건너뛴다", file=sys.stderr)
        return Skipped("목록 비어 있음")
    return rx


# ── 등록 전 빠른 검사(이슈 #20102) ─────────────────────────────────────────────

def quick_groups(items, names_file, local=True, team=None, root=HERE):
    """{게이트: [Hit]} — 머지 등록(`bin/merge-request`) 직전에 브랜치가 바꾼 파일만 리터럴(신원 포함)과 고객사
    이름으로 잰다. 트리 전체를 걷는 `local_groups` 는 20초 남짓이라 등록에 못 붙인다. 비밀 게이트는 밖이다.

    `items` 는 관제소 디렉터리 기준 [(상대경로, 글 또는 None(바이너리))] — 게이트 걷기가 밟지 않는 자리
    (`in_publish_tree`)는 여기서 뺀다. 그래서 여기 적중은 게이트도 건다(거꾸로는 아니다 — 안 바꾼 파일은 안 본다).
    `local` 은 `literal_hits` 와 같다(True 면 이 머신의 신원을 `root` 기준으로 읽는다 — 게이트 레인과 같다).
    `team` 은 {플러그인 상대 디렉터리: `TEAM_LITERALS`} — 그 안에서만 받는다. 목록 파일이 없으면 고객사는
    `customer_hits` 와 같은 경고와 `Skipped`."""
    items = [(rel, text) for rel, text in items if in_publish_tree(rel)]
    if local is True:
        local = local_values(root)
    groups = {"리터럴": text_hits(items, literal_rules(local), team, path_rules=RULES)}
    rx = customer_rule(names_file)
    if isinstance(rx, Skipped):
        groups["고객사"] = rx
        return groups
    groups["고객사"] = _named_hits(items, names_file)
    return groups


# ── 레인 (1) ─────────────────────────────────────────────────────────────────

def team_plugins(wd):
    """트리 안 팀 플러그인 이름(이름 순) — `plugins/<이름>/plugin.py` 가 있는 디렉터리."""
    root = os.path.join(wd, "plugins")
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return []
    return [n for n in names if os.path.isfile(os.path.join(root, n, "plugin.py"))]


def off_plugins(wd, project=PROJECT_PLUGINS):
    """기본으로 꺼진 팀 플러그인 이름(이름 순) — `OFF_BY_DEFAULT` 파일이 든 것(프로젝트 플러그인 제외, #20632)."""
    import config                     # 표식 이름의 정본(`config.OFF_MARK`)
    return [n for n in team_plugins(wd)
            if n not in project and os.path.isfile(os.path.join(wd, "plugins", n, config.OFF_MARK))]


def console_plugins(wd, project=PROJECT_PLUGINS):
    """관제소 레인이 켜는 플러그인 — 찾은 팀 플러그인에서 프로젝트 플러그인과 기본으로 꺼진 것을 뺀 것. 평소 관제소의
    상태를 재야 해서다."""
    off = set(off_plugins(wd, project))
    return [n for n in team_plugins(wd) if n not in project and n not in off]


def lane1_runs(wd, project=PROJECT_PLUGINS):
    """[Run] — 레인 (1) 관제소(`tests/`, `secret-scrub/tests/`, 일반 팀 플러그인 테스트)와 diff-report
    (제 `pytest.ini` 가 rootdir). `env` 는 물려받은 env 위에 덮어쓸 값이다 — 바깥 플러그인 경로 없음,
    켤 목록은 관제소 레인의 것, diff-report 는 없는 site.toml 까지(`bin/claude-test` 머리말). 뒤에 기본으로 꺼진
    플러그인마다 그것만 켠 `off-<이름>` 묶음이 붙는다(시험 디렉터리가 있을 때)."""
    plugins = console_plugins(wd, project)
    tests = [os.path.join("plugins", n, "tests") for n in plugins
             if os.path.isdir(os.path.join(wd, "plugins", n, "tests"))]
    nosite = os.path.join(tempfile.gettempdir(), f"claude-test-nosite-{uuid.uuid4().hex}", "site.toml")
    return [
        Run("core", wd, ["tests/", "secret-scrub/tests/", *tests],
            {"WATCHDOG_TEST_PLUGIN_PATH": "", "WATCHDOG_TEST_PLUGINS": ",".join(plugins)}),
        Run("diff-report", os.path.join(wd, "diff-report"), ["."],
            {"WATCHDOG_PLUGIN_PATH": "", "WATCHDOG_PLUGINS": ",".join(plugins), "WATCHDOG_SITE": nosite}),
        *(Run(f"off-{n}", wd, [os.path.join("plugins", n, "tests")],
              {"WATCHDOG_TEST_PLUGIN_PATH": "", "WATCHDOG_TEST_PLUGINS": n})
          for n in off_plugins(wd, project) if os.path.isdir(os.path.join(wd, "plugins", n, "tests"))),
    ]


def run_lane1(wd):
    """레인 (1) 을 차례로 돌린다(출력은 그대로 흘린다). 모두 rc=0 이면 0.

    맨 pytest 의 전체 시험은 루트 conftest 가 거절한다(`fullslots`). 여기는 CI 와 새 클론이 부르는 자리라 이 머신이 빌 때까지 기다려 돈다."""
    bad = 0
    for r in lane1_runs(os.path.abspath(wd)):
        if not os.path.isdir(r.cwd):
            print(f"[pubgate] {r.name} · 디렉터리가 없다 — {r.cwd}", flush=True)
            bad += 1
            continue
        print(f"[pubgate] {r.name} · 시작 — {' '.join(r.targets)}", flush=True)
        p = subprocess.run([sys.executable, "-m", "pytest", *r.targets, "-q", "-rfE", "--color=no"],
                           cwd=r.cwd, env={**os.environ, "WATCHDOG_FULL_TEST_WAIT": "1", **r.env})
        print(f"[pubgate] {r.name} · {'초록' if p.returncode == 0 else '빨강'} (rc={p.returncode})",
              flush=True)
        bad += p.returncode != 0
    return 0 if not bad else 1


# ── 명령 ─────────────────────────────────────────────────────────────────────

def _site_customer_file():
    env = os.environ.get("WATCHDOG_CUSTOMER_NAMES", "")
    if env:                      # 등록 PC 에서 도는 시험은 site.toml 이 없다 — 관제소가 목록 자리를 env 로 알려 준다(이슈 #20228 판 3)
        return os.path.expanduser(env)
    sys.path.insert(0, HERE)
    try:
        import sitecfg
        v = sitecfg.get("publish.customer_names_file", "")
    except Exception as e:  # noqa: BLE001 — 설정을 못 읽으면 목록 없음과 같다(경고)
        print(f"[pubgate] 경고 · site.toml 을 못 읽었다: {type(e).__name__}", file=sys.stderr)
        return None
    return os.path.expanduser(v) if v else None


def _plugin_dir(root, name):
    for cand in (os.path.join(root, "plugins", name), os.path.join(root, name), root):
        if os.path.isfile(os.path.join(cand, "plugin.py")) and os.path.basename(
                os.path.normpath(cand)) == name:
            return cand
    return None


def ci_groups(root):
    """`--ci` 의 {게이트: [Hit]} — 비밀 패턴과 일반 규칙만(신원·고객사·값 대조 없음)."""
    ex = console_exclude()
    return {"비밀": secret_hits(root, values=False, exclude=ex),
            "리터럴": literal_hits(root, local=False, team=team_literals(root), exclude=ex)}


def local_groups(root, plugin=None, names_file=None):
    """`--local` 의 {게이트: [Hit]} — 비밀(값 대조 포함), 리터럴(신원 포함), 고객사 이름(`names_file`,
    없으면 경고만) `plugin` 이면 플러그인 발행 대상 — 그 플러그인의 `TEAM_LITERALS` 를 그 안에서만 받는다.
    `bin/publish` 도 이 함수를 부른다. 플러그인 디렉터리를 못 찾으면 LookupError."""
    if plugin:
        pdir = _plugin_dir(root, plugin)
        if pdir is None:
            raise LookupError(f"플러그인 디렉터리를 못 찾았다 — {plugin}")
        team, ex = {pdir: plugin_team_literals(pdir) or frozenset()}, ARTIFACT_PATHS
    else:
        team, ex = team_literals(root), console_exclude()
    return {"비밀": secret_hits(root, values=True, exclude=ex),
            "리터럴": literal_hits(root, local=True, team=team, exclude=ex),
            "고객사": customer_hits(root, names_file, exclude=ex)}


def text_rules(names_file, root=HERE, home=None):
    """(규칙 목록, 고객사 건너뜀) — 발행 트리 밖에서 온 짧은 글(`bin/publish` 의 업데이트 기록 이슈 제목, 이슈 #20312)을
    `text_hits` 로 잴 규칙. `local_groups` 의 세 게이트와 같은 규칙이다 — 비밀(패턴 + 이 머신의 값), 리터럴(일반 규칙 +
    `root` 기준 신원), 고객사 이름. 팀 공용 글자는 받아 주지 않는다(글이 어느 플러그인 안에 있지 않다). 고객사 목록이
    없거나 비면 둘째 값이 `Skipped`(경고는 `customer_rule` 이 찍는다)이고 규칙에 고객사가 없다 — 부르는 쪽이 그 글을
    싣지 않기로 가른다. 아니면 둘째 값은 None."""
    from pathlib import Path
    scrub = scrub_module()
    rules = [(_secret_rule(repl), pat) for pat, repl in scrub.PATTERNS]
    vals = scrub.load_secret_values(Path(home) if home else Path.home())
    vals = sorted({v for v in vals if len(v) >= scrub._MIN_DEDICATED_LEN}, key=len, reverse=True)
    if vals:
        rules.append(("secret:value", re.compile("|".join(re.escape(v) for v in vals))))
    rules += list(literal_rules(local_values(root)).items())
    rx = customer_rule(names_file)
    if isinstance(rx, Skipped):
        return rules, rx
    rules.append(("customer", rx))
    return rules, None


def report(groups):
    """{게이트 이름: [Hit]} 을 「규칙 · 파일:줄」로 찍고 합계 한 줄. 일치한 글자는 찍지 않는다."""
    total = 0
    for gate, hits in groups.items():
        for h in sorted(hits, key=lambda h: (h.path, h.line, h.rule)):
            print(f"{h.rule} · {h.path}:{h.line}")
        total += len(hits)
    print("[pubgate] " + " · ".join(group_label(g, h) for g, h in groups.items()) + f" · 합계 {total}")
    return total


def main(argv=None):
    ap = argparse.ArgumentParser(prog="pubgate.py", description="관제소 공개 게이트")
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--ci", metavar="DIR", help="비밀 패턴 + 일반 규칙만")
    mode.add_argument("--local", metavar="DIR", help="비밀(값 대조 포함) + 리터럴(신원 포함) + 고객사 이름")
    mode.add_argument("--pytest", metavar="DIR", help="레인 (1) 과 diff-report pytest")
    ap.add_argument("--plugin", metavar="NAME", help="(--local) 플러그인 발행 대상 — 그 TEAM_LITERALS 를 그 안에서만 받는다")
    ap.add_argument("--customer-names", metavar="FILE",
                    help="(--local) 고객사 이름 목록(없으면 site.toml [publish] customer_names_file)")
    a = ap.parse_args(argv)
    if a.plugin and not a.local:
        ap.error("--plugin 은 --local 과 같이 쓴다")
    if a.pytest:
        return run_lane1(a.pytest)
    root = os.path.abspath(a.ci or a.local)
    if not os.path.isdir(root):
        print(f"[pubgate] 디렉터리가 없다 — {root}", file=sys.stderr)
        return 2
    if a.ci:
        groups = ci_groups(root)
    else:
        names = a.customer_names if a.customer_names is not None else _site_customer_file()
        try:
            groups = local_groups(root, plugin=a.plugin, names_file=names)
        except LookupError as e:
            print(f"[pubgate] {e}", file=sys.stderr)
            return 2
    return 1 if report(groups) else 0


if __name__ == "__main__":
    sys.exit(main())
