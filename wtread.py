"""워크트리를 읽는 층 — 이 PC 의 것은 바로 읽고, 다른 PC 의 것은 그 PC 의 창구(`farside`)에 묻는다(이슈 #20676 판 5).

이 파일에 세 묶음이 있다.

- **함께 쓰는 읽기.** git 의 출력을 푸는 것과 `read_*`. git 을 돌리는 손(`git(*args)`)을 받아, 관제소의 `livediff` 와 작업자의 창구가 같은
  코드를 지난다.
- **창구의 몸통 `do_*`.** 작업자 PC 의 서버 프로세스에서 돈다. DB 를 열지 않고 화면 모듈을 싣지 않는다. 받은 경로는 여기서 스스로 뜬
  `git worktree list` 안에 있을 때만 읽고, 파일은 git 이 아는 것(추적하거나 무시되지 않은 새 파일)만 연다. 관제소의 막이
  (`livediff.check_path`)를 믿지 않는다.
- **관제소 쪽.** 다른 PC 의 워크트리 목록(`far_trees`), 바뀐 것(`far_changes`), 내용(`fetch`·`diff`·`work`), 셈(`far_probes`), 원장(`ledger`).

**못 읽은 것을 「바뀐 것 없음」으로 내지 않는다.** PC 에 안 닿으면 떠 둔 것(`refs/wip/<PC>/*`)과 그 시각을 내고, 떠 둔 것이 없으면
`livediff.Unknown` 이다. 브랜치 위에서 깨끗한 워크트리는 떠 둔 것이 없으므로 둘은 다른 말이다.

**파일마다 묻지 않는다.** 화면 하나에 `changes` 한 번과 `diff` 한 번이다. 받은 내용은 그 변경 집합의 `Source` 에 둔다."""
import base64
import contextlib
import dataclasses
import errno
import fnmatch
import glob
import json
import os
import re
import select
import signal
import stat
import subprocess
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import codeopen
import farside
import pathrule
from farside import Away, Failed, Gone, Refused

VIEW_ALL = "all"                # 이 판 전체 — merge-base 대비(기본)
VIEW_WT = "wt"                  # 지금 편집 중 — HEAD 대비

SHA_RE = re.compile(r"[0-9a-f]{40}")
GIT_SEC = 20                    # 창구에서 도는 git 하나 — 부른 쪽은 이보다 먼저 물러난다
WORKERS = 8                     # 워크트리 여럿을 나란히 잴 때
TREES_MAX = 2000                # 한 번에 재는 워크트리
ROWS_MAX = 20000                # 나르는 변경 파일 — 넘으면 자르지 않고 거절한다(자르면 빠진 파일이 「안 바뀜」으로 읽힌다)
BASES_MAX = 4                   # 기준으로 받는 커밋 — 앞의 것이 없으면 다음 것
HEADS = 300                     # 유형을 가르려고 머리를 읽는 파일(최근 것부터) — `/live` 가 한 화면에 그리는 수
SNIFF = 8192                    # 머리 바이트 — `codeview.BLOB_SNIFF_BYTES`
FILES_MAX = 300                 # 한 번에 뜨는 차이
DIFF_SEC = 2.0                  # 차이 한 묶음에 쓰는 시간 — 넘으면 된 데까지 보낸다. `SCREEN_SEC` 보다 짧아야 답이 닿는다
DIFF_BYTES = 8 << 20            # 차이 한 묶음. 첫 파일은 이 두 배까지 싣는다
READ_MAX = (16 << 20) + 1       # 파일 한 번에 읽는 바이트 — `livediff.RAW_MAX_BYTES` 와 넘침을 알 한 바이트
NAMES_MAX = 500                 # 셈에 싣는 안 커밋한 파일의 이름 — 이슈 목록이 문서만 고쳤나를 가른다
LEDGER_BYTES = 1 << 20          # 원장 파일 하나
LEDGERS = 50
LEDGER_ALL = 16 << 20           # 워크트리 여럿의 원장을 한 답에 싣는 바이트 — 넘으면 못 실은 것을 다시 묻는다
SDD_GLOB = (".superpowers", "sdd", "*", "progress.md")          # `workledger.SDD_GLOB` 과 같다
HANDOFF = "HANDOFF.md"

SCREEN_SEC = 3.0                # 사람이 연 화면이 창구를 기다리는 시간
BEHIND_SEC = 30.0               # 뒤에서 재는 것이 창구를 기다리는 시간
BEHIND_KEEP = 600               # 아무도 안 보는 값을 쥐고 있는 시간
PROBE_SEC = 8.0                 # 목록의 셈을 다시 재는 사이 — `/live` 목록의 폴링(10초)보다 짧다
LEDGER_SEC = 15.0

# `diff_report.render_diff` 가 **안 그리는** 머리줄. 「전문 보기 — N줄 더」가
# 거짓말을 안 하려면 남은 줄을 셀 때 같은 줄을 빼야 한다. 전문을 한 번 더
# 렌더해서 세지 않는 이유는 이 머신의 OOM 이력이다(`codeview.py`
# PREVIEW_MAX_BYTES 주석) — 큰 diff 를 세자고 HTML 로 다시 부풀릴 수는 없다.
# 두 곳이 갈리면 `test_diff_rest_count_agrees_with_the_renderer` 가 빨개진다.
DIFF_SKIP_PREFIXES = ("diff --git", "index ", "--- ", "+++ ", "new file",
                      "deleted file", "old mode", "new mode")


# ── 값 ────────────────────────────────────────────────────────────────────

@dataclasses.dataclass(frozen=True)
class WT:
    slug: str          # 다른 PC 의 것은 `<PC>:<폴더 이름>` — `:` 는 폴더 이름(`codeopen.SLUG_RE`)에도 PC 이름에도 못 든다
    path: str          # 그 PC 의 절대경로. 홈 자리가 같아 같은 글자의 다른 폴더가 두 PC 에 있다 — 열쇠로는 `key` 를 쓴다
    repo: str          # 이 워크트리가 속한 저장소 루트(관제소 PC 의 자리)
    trunk: str         # 이 저장소의 base 브랜치(`config.MERGE_REPOS[*]["base"]`)
    pc: str = ""       # 빈 글이면 이 PC
    # 아래는 다른 PC 의 것만 채운다 — 거울의 목록이 말한 값이라 몇 초 낡았을 수 있다
    repo_key: str = dataclasses.field(default="", compare=False)
    branch: str = dataclasses.field(default="", compare=False)
    head: str = dataclasses.field(default="", compare=False)
    main: bool = dataclasses.field(default=False, compare=False)
    ts: float = dataclasses.field(default=0, compare=False)

    @property
    def key(self):
        """워크트리 하나를 가리키는 글 — 이 PC 의 것은 경로 그대로다."""
        return f"{self.pc}:{self.path}" if self.pc else self.path


class Source:
    """다른 PC 에서 온 변경 집합의 원천과, 그 집합으로 받아 둔 내용. `snap` 이 있으면 떠 둔 커밋이고 내용은 관제소의 저장소에서 읽는다."""

    def __init__(self, base, snap=""):
        self.base, self.snap = base, snap
        self.diffs, self.works = {}, {}         # 경로 → (글, 까닭) · 경로 → (바이트, 까닭, 넘쳤나, 물은 크기)


@dataclasses.dataclass
class Change:
    code: str          # A M D R C T ? U
    path: str
    orig: str = ""     # 이름변경·복사의 옛 경로
    raw: str = ""      # git 원문 코드(XY 또는 R100) — 접기 전 값을 title 로 낸다
    add: str = ""      # numstat +
    dele: str = ""     # numstat -
    # 다른 PC 의 것만 채운다. 이 PC 의 것은 부를 때 디스크를 본다
    sig: str = ""      # `stat_sig`
    nul: bool = False  # 머리 바이트에 NUL 이 있다(이진)
    src: object = dataclasses.field(default=None, repr=False, compare=False)


@dataclasses.dataclass
class Changes:
    view: str
    base: str
    base_label: str
    base_err: str
    head: str
    branch: str
    rows: list
    total: int
    truncated: bool
    by_path: dict
    # `git status` 가 낸 경로 전부 = 「지금 편집 중」 갈래의 집합. 두 갈래 모두
    # status 를 부르므로 공짜로 들고 다닌다 — 파일 화면의 갈래 알약이 "저쪽에도
    # 이 파일이 있나"를 git 재호출 없이 판정하는 자리다(리뷰 Important 2).
    status_paths: set = dataclasses.field(default_factory=set)
    # 다른 PC 에 안 닿아 떠 둔 것을 낼 때만 찬다
    away: str = ""     # 안 닿는 까닭
    snap: str = ""     # 떠 둔 커밋
    snap_at: str = ""  # 뜬 시각(ISO)
    skipped: int = 0   # 뜰 때 빠진 파일(비밀값 이름, 너무 큰 것)


@dataclasses.dataclass
class Probe:
    wt: WT
    head: str = ""
    branch: str = ""
    base: str = ""
    n_all: int = 0
    n_wt: int = 0
    err: str = ""
    unknown: bool = False       # 조회가 진 것이 아니라 다른 PC 를 못 물었다 — `err` 이 그 까닭이다
    snap_at: str = ""           # 그때 떠 둔 것이 있으면 뜬 시각
    names: tuple = ()           # 안 커밋한 파일의 이름 앞 `NAMES_MAX` 개. 다른 PC 의 것만 채운다


def pack(view, base, label, head, branch, rows, status_paths, limit):
    """바뀐 행들 → `Changes`. 목록은 `limit` 에서 자르고 `by_path` 는 전수다."""
    rows.sort(key=lambda c: c.path)
    return Changes(view, base, label, "", head, branch, rows[:limit], len(rows), len(rows) > limit,
                   {c.path: c for c in rows}, status_paths)


# ── git 의 출력 풀기 ──────────────────────────────────────────────────────

def _fold_xy(xy):
    """porcelain 의 XY 두 글자 → 한 글자. `??` 는 미추적, 그 밖은 index(X)를
    우선하되 비었으면 worktree(Y). `MM`(스테이지 뒤 재수정)은 M 이다."""
    xy = (xy or "  ")[:2]
    if xy[0] == "?":
        return "?"
    if "U" in xy or xy in ("AA", "DD"):
        return "U"
    return (xy[0] if xy[0] not in (" ", "?") else xy[1]).strip() or "M"


def parse_status_z(raw):
    """`git status --porcelain -z -uall` → [Change]. `-z` 는 경로를 인용하지
    않는다(따옴표 파싱이 필요 없다). 이름변경 항목은 `XY <새경로>\\0<옛경로>\\0`
    로 **새 경로가 먼저** 온다 — `--name-status -z` 와 순서가 반대다."""
    parts = (raw or "").split("\0")
    out, i = [], 0
    while i < len(parts):
        rec = parts[i]
        i += 1
        if len(rec) < 4 or rec[2] != " ":
            continue
        xy, path = rec[:2], rec[3:]
        code, orig = _fold_xy(xy), ""
        if xy[0] in ("R", "C") or xy[1] in ("R", "C"):
            orig = parts[i] if i < len(parts) else ""
            i += 1
        out.append(Change(code=code, path=path, orig=orig, raw=xy))
    return out


def parse_name_status_z(raw):
    """`git diff --name-status -z <base>` → [Change]. 레코드는 `상태\\0경로\\0`,
    이름·복사는 `R100\\0옛경로\\0새경로\\0`(**옛 경로가 먼저**)."""
    parts = [p for p in (raw or "").split("\0")]
    out, i = [], 0
    while i < len(parts):
        st = parts[i]
        i += 1
        if not st:
            continue
        code = st[0]
        if code in ("R", "C"):
            orig = parts[i] if i < len(parts) else ""
            path = parts[i + 1] if i + 1 < len(parts) else ""
            i += 2
            if not path:
                continue
            out.append(Change(code=code, path=path, orig=orig, raw=st))
            continue
        path = parts[i] if i < len(parts) else ""
        i += 1
        if not path:
            continue
        out.append(Change(code=code, path=path, raw=st))
    return out


def parse_numstat_z(raw):
    """`git diff --numstat -z <base>` → {경로: (+, -)}. 이진은 `-\\t-` 로 온다.
    이름변경은 경로 자리가 비고 옛·새 경로가 별도 NUL 필드로 따라온다."""
    parts = (raw or "").split("\0")
    out, i = {}, 0
    while i < len(parts):
        rec = parts[i]
        i += 1
        if not rec:
            continue
        f = rec.split("\t")
        if len(f) < 3:
            continue
        add, dele, path = f[0], f[1], f[2]
        if path == "":
            frm = parts[i] if i < len(parts) else ""
            i += 1
            to = parts[i] if i < len(parts) else ""
            i += 1
            path = to or frm
        if path:
            out[path] = (add, dele)
    return out

def diff_lines(text):
    """`diff_report.render_diff` 가 실제로 그릴 줄 수. 「N줄 더」의 셈이다 —
    `DIFF_SKIP_PREFIXES` 머리 주석이 왜 다시 렌더하지 않는지의 SOT."""
    return sum(1 for ln in (text or "").splitlines()
               if not ln.startswith(DIFF_SKIP_PREFIXES))


# ── 함께 쓰는 읽기 ────────────────────────────────────────────────────────

def head_info(git):
    """(HEAD sha, 브랜치 이름 또는 ""). 한 번의 rev-parse 로 둘 다 — detached 는
    `--abbrev-ref` 가 `HEAD` 를 내므로 빈 이름으로 접는다."""
    out = git("rev-parse", "HEAD", "--abbrev-ref", "HEAD").split()
    sha = out[0] if out else ""
    name = out[1] if len(out) > 1 else ""
    return sha, ("" if name == "HEAD" else name)


def read_rows(git, view, base):
    """([Change], status 가 낸 경로 전부). `base` 는 「이 판 전체」의 기준 커밋이다.

    `이 판 전체`: `git diff --name-status -z <base>`(커밋분+미커밋분) **더하기** 미추적 파일. 미추적은 `git diff` 에 절대 안 나오므로
    status 로 따로 걷는다. `지금 편집 중`: `git status --porcelain -z -uall` 하나로 끝난다(스테이지·작업트리·미추적을 전부 든다)."""
    if view == VIEW_WT:
        rows = parse_status_z(git("status", "--porcelain", "-z", "-uall"))
        st_paths = {c.path for c in rows}
        numstat = parse_numstat_z(git("diff", "--numstat", "-z", "HEAD"))
    else:
        rows = parse_name_status_z(git("diff", "--name-status", "-z", base))
        seen = {r.path for r in rows}
        st = parse_status_z(git("status", "--porcelain", "-z", "-uall"))
        st_paths = {c.path for c in st}
        # 미추적은 `git diff` 관할 밖이다 — 여기서 안 얹으면 방금 만든 파일이
        # 「이 판 전체」에서 통째로 안 보인다.
        rows += [c for c in st if c.code == "?" and c.path not in seen]
        numstat = parse_numstat_z(git("diff", "--numstat", "-z", base))
    _numbers(rows, numstat)
    return rows, st_paths


def _numbers(rows, numstat):
    for c in rows:
        n = numstat.get(c.path)
        if n:
            c.add, c.dele = n


def read_counts(git, base):
    """(이 판의 변경 수, 미커밋 수, 미커밋 이름 앞 `NAMES_MAX` 개). `base` 가 비면 앞의 것도 미커밋 수다."""
    st = parse_status_z(git("status", "--porcelain", "-z", "-uall"))
    mine = [c.path for c in st[:NAMES_MAX]]
    if not base:
        return len(st), len(st), mine
    names = {x for x in git("diff", "--name-only", "-z", base).split("\0") if x}
    return len(names | {c.path for c in st if c.code == "?"}), len(st), mine


def read_diff(git, git_rc, base, code, path, orig=""):
    """파일 하나의 unified diff `(원문, 까닭)`. 까닭이 있으면 못 읽었다."""
    if code == "?":
        # 미추적은 HEAD 블롭이 없다. **`--no-index` 를 쓴다** — 통째로 "추가"로
        # 손수 그리는 대신 git 이 같은 unified diff 를 내주므로 추적/미추적이
        # `dr.render_diff` 한 갈래로 렌더된다(두 번째 렌더러를 안 만든다). 덤으로
        # 이진 판정도 git 이 한다("Binary files … differ"). **rc 1 은 정상**(다르다)
        # 이라 `git` 이 아니라 `git_rc` 로 부른다.
        rc, out, err = git_rc("diff", "--no-index", "--", os.devnull, path)
        last = err.strip().splitlines()[-1] if err.strip() else ""
        if rc not in (0, 1):
            return "", last or f"종료코드 {rc}"
        # **rc 1 은 두 가지 뜻을 겸한다** — "다르다"(정상)와 진짜 실패
        # (`error: Could not access …`). 후자를 그냥 돌려주면 빈 stdout 이
        # `_diff_card` 에서 「차이 없음」으로 그려져 **못 읽은 것과 같은 게
        # 구분이 안 된다**(규칙 5). 실측 재현: 디렉터리 심링크는 `git status
        # -uall` 이 미추적으로 내고 목록에 서는데 여기서 rc 1 + 빈 출력 +
        # stderr 가 나온다. 목록을 뜬 뒤 세션이 파일을 지우는 경합도 같은 자리다.
        return ("", last) if rc == 1 and not out and last else (out, "")
    # 이름변경은 옛 경로까지 함께 넘겨야 git 이 rename 으로 짝짓는다 —
    # 새 경로만 주면 "새 파일 전체 추가"로 보인다.
    return git("diff", base, "--", f":(literal){path}", *([f":(literal){orig}"] if orig else ())), ""


def work_file(wt, path):
    """워크트리 안 실체 경로 — realpath 가 워크트리 아래일 때만. 없거나 밖을
    가리키면 None(`codeview._snap_file` 과 같은 방어). 실측 근거: `?? CLAUDE.md`
    는 `~/.claude/project-configs/…` 로 나가는 심링크다.

    **심링크는 그 자신을 받아들인다**(P25, 이슈 #746 I1 재리뷰) — 가리키는
    대상이 존재하는지·파일인지는 안 본다(`os.path.isfile` 만 보면 대상이 없거나
    디렉터리인 심링크가 조용히 빠지고, 대상이 있으면 **그 대상을 연 것**과
    다를 게 없어져 버린다 — 정확히 이게 뚫린 자리였다: `.gitignore` 된 파일을
    가리키는 심링크가 `git status` 엔 심링크 자신(`??`)만 미추적으로 찍히므로,
    대상을 그대로 열면 gitignore 관문을 심링크 하나로 우회한다).

    **판정은 여전히 대상(realpath)이 결정한다**(재리뷰로 정정 — 이전 문구가
    "자기 자신이 워크트리 경계 안에 있으면"이라 적어 심링크 파일 자신의 위치가
    기준인 것처럼 읽혔다. 심링크 파일은 `path`(관문을 지난 상대 경로)로 만들어져
    **늘** 워크트리 안이라 그 조건은 항상 참이고 아무것도 안 가른다). 아래
    `real == root or real.startswith(root + os.sep)` 판정 그대로 — 대상이 안을
    가리키면(realpath 가 워크트리 아래로 풀리면) 이 함수는 **심링크 경로 자체**
    를 낸다 — 호출부(`_read_work`·`_row_kind`·`render_raw`)가 `os.path.islink`
    로 다시 갈라 **따라가지 않고** 그 글자(`os.readlink`)를 낸다(git 의 심링크
    blob 과 같은 뜻). 대상이 밖을 가리키면(realpath 가 워크트리 밖으로 풀리면)
    **심링크 파일 자신은 안에 있어도** 여전히 거부한다 — 이 판정 자체는
    그대로다(기존 테스트 불변, `test_symlink_pointing_outside_the_worktree_is_
    not_read`)."""
    full = os.path.join(wt.path, path)
    root = os.path.realpath(wt.path)
    try:
        if not (os.path.islink(full) or os.path.isfile(full)):
            return None
        real = os.path.realpath(full)
    except OSError:
        return None
    return full if real == root or real.startswith(root + os.sep) else None


def stat_sig(wt, path):
    """지문 재료 — `lstat`(심링크를 따라가지 않는다: 링크가 다른 곳을 가리키게
    바뀐 것도 변경이다 — 이미 P25 와 같은 정책이다, 이슈 #746 I1 재리뷰로 재확인).
    없으면 `-`."""
    try:
        return sig_of(os.lstat(os.path.join(wt.path, path)))
    except OSError:
        return "-"


def sig_of(st):
    return f"{int(st.st_mtime_ns)}:{st.st_size}"


def sig_ns(sig):
    """지문의 수정 시각(ns). 파일이 사라졌거나(`-`) 시각을 모르면(떠 둔 것) -1 이라 맨 뒤로 간다."""
    head = sig.split(":", 1)[0]
    return int(head) if head.isdigit() else -1


def read_in(top, path, at, size, any_link=False):
    """워크트리 `top` 안 파일의 `at` 부터 `size` 바이트와 그 `stat`. 아니면 `Gone`, 못 읽으면 `OSError`.

    **길에 심링크가 있으면 안 연다.** 폴더를 하나씩 `O_NOFOLLOW` 로 열어 내려가므로, 추적하던 폴더가 무시된 자리나 `.git` 을 가리키는
    심링크로 바뀌었거나 여는 사이에 바뀌어도 그 뒤의 것이 안 나온다. 마지막 조각이 심링크면 그 글자를 낸다(git 의 심링크 blob 과 같은 뜻).
    밖을 가리키는 것은 글자도 안 낸다(`work_file`). `any_link` 면 낸다 — 차이에는 git 도 그 글자를 싣는다."""
    *folders, name = path.split("/")
    if any(x in ("", ".", "..") or x.lower() == ".git" for x in (*folders, name)):
        raise Gone(_NOT_HERE)
    at_dir = os.open(top, _DIR)
    try:
        for x in folders:
            step = os.open(x, _DIR | os.O_NOFOLLOW, dir_fd=at_dir)
            os.close(at_dir)
            at_dir = step
        st = os.stat(name, dir_fd=at_dir, follow_symlinks=False)
        if stat.S_ISLNK(st.st_mode):
            if not any_link and work_file(WT("", top, top, ""), path) is None:
                raise Gone(_NOT_HERE)
            return os.readlink(os.fsencode(name), dir_fd=at_dir)[at:at + size], st
        if not stat.S_ISREG(st.st_mode):
            raise Gone(_NOT_HERE)
        with os.fdopen(os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=at_dir), "rb") as f:
            st = os.fstat(f.fileno())
            if not stat.S_ISREG(st.st_mode):
                raise Gone(_NOT_HERE)
            f.seek(at)
            return f.read(size), st
    except (FileNotFoundError, NotADirectoryError):
        raise Gone(_NOT_HERE) from None
    except OSError as e:
        if e.errno == errno.ELOOP:
            raise Gone(_NOT_HERE) from None
        raise
    finally:
        os.close(at_dir)


_DIR = getattr(os, "O_PATH", os.O_RDONLY) | os.O_DIRECTORY
_NOT_HERE = "워크트리 안 실체 파일이 아니다(무시된 파일이거나, 심링크가 밖을 가리키거나, 사라졌다)"


# ── 창구의 몸통(작업자 PC) ────────────────────────────────────────────────
#
# `farside.VERBS` 가 부른다. 값의 꼴은 여기서 본다 — 창구는 칸의 이름만 본다.

def _need(ok, what):
    if not ok:
        raise Refused(f"{what}의 꼴이 아니다")


def _env():
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")} | {"GIT_OPTIONAL_LOCKS": "0"}      # 세션의 색인을 안 고쳐 쓴다


_NO_TREE = "그 PC 에 이 워크트리가 없다"


def _runner(top, until=None):
    """`top` 에서 도는 `(git, git_rc)`. 지면 `Failed` 다. `until`(monotonic)을 주면 그때까지만 돈다."""
    env = _env()

    def git_rc(*args):
        sec = GIT_SEC if until is None else max(0.01, until - time.monotonic())
        try:
            p = subprocess.run(["git", "-C", top, *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                               timeout=sec, env=env)
        except subprocess.TimeoutExpired:
            raise Failed(f"git {args[0]} 이 {sec:.0f}초 안에 안 끝났다") from None
        return p.returncode, p.stdout, p.stderr

    def git(*args):
        rc, out, err = git_rc(*args)
        if rc:
            raise Failed(err.strip().splitlines()[-1] if err.strip() else f"git {args[0]} 종료코드 {rc}")
        return out
    return git, git_rc


def _listed(key):
    """등록 저장소의 워크트리 경로들."""
    got = [path for path, _branch in codeopen._porcelain(farside.repo_path(key))]
    if not got:                                         # 저장소가 있으면 본체 한 줄은 늘 있다
        raise Failed(f"저장소 {key} 의 워크트리 목록을 못 읽었다")
    return got


def _top(a):
    """받은 경로가 이 PC 의 워크트리면 그 경로."""
    path = a["path"]
    _need(isinstance(path, str) and path, "워크트리의 경로")
    if path not in _listed(a["repo"]) or not os.path.isdir(path):
        raise Gone(_NO_TREE)
    return path


def _odd(v):
    """파일의 경로로 못 받을 글이면 그 까닭, 아니면 빈 글. git 은 안에 든 다른 저장소를 `이름/` 으로 낸다."""
    try:
        v.encode()
        return "" if v and not v.endswith("/") and pathrule.norm_path(v) else "파일의 경로의 꼴이 아니다"
    except (pathrule.NotFound, UnicodeEncodeError):
        return "허용되지 않는 경로다"


def _file_name(v):
    _need(isinstance(v, str), "파일의 경로")
    if why := _odd(v):
        raise Refused(why)
    return v


def _within(v, hi):
    _need(type(v) is int and 0 <= v <= hi, "크기")
    return v


def _known(git, files):
    """git 이 아는 파일(추적하거나 무시되지 않은 새 파일)만 남긴다. `.git` 안과 무시된 것은 안 나온다."""
    if not files:
        return set()
    return {*git("ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", *(f":(literal){f}" for f in files)).split("\0")} & {*files}


def _read(top, known, file, at, size, any_link=False):
    """`read_in` 이되 git 이 아는 파일만이다."""
    if file not in known:
        raise Gone(_NOT_HERE)
    return read_in(top, file, at, size, any_link)


def _why(e):
    return e.why if isinstance(e, farside.Trouble) else f"파일을 못 읽었다({e.strerror})"


def _bases(v):
    """기준으로 받은 커밋들 — 하나거나, 앞의 것이 이 PC 에 없을 때 쓸 것까지 여럿이다. 빈 글이면 없다."""
    got = [v] if v and isinstance(v, str) else v or []
    _need(isinstance(got, list) and len(got) <= BASES_MAX and all(isinstance(x, str) and SHA_RE.fullmatch(x) for x in got), "기준 커밋")
    return got


def _fork_here(git_rc, bases):
    """(이 PC 에 있는 첫 기준과 HEAD 의 갈림점, 까닭)."""
    errs = []
    for base in bases:
        rc, out, err = git_rc("merge-base", base, "HEAD")
        if rc == 0 and out.strip():
            return out.strip(), ""
        errs.append(err.strip())
    if all(git_rc("cat-file", "-e", base + "^{commit}")[0] for base in bases):
        return "", (f"관제소의 기준 커밋 {bases[0][:10]} 이 그 PC 에 아직 없다. 관제소도 그 PC 의 새 커밋을 못 받아 갈림점을 못 잰다. "
                    "받으면 저절로 이어진다")
    return "", f"merge-base {bases[0][:10]} HEAD 실패: {errs[0] or '공통 조상이 없다'}"


def _json(row):
    return {}, json.dumps(row, ensure_ascii=False).encode("utf-8", "replace")


def do_probe(a):
    """`repos` = `{저장소 키: [[경로, 기준(_bases)], …]}` → `{경로: [HEAD, 브랜치, 갈림점, 변경 수, 미커밋 수, 까닭, 미커밋 이름]}`. 못 잰 행에는 이름 칸이 없다."""
    want = a["repos"]
    _need(isinstance(want, dict) and all(isinstance(v, list) for v in want.values()) and sum(map(len, want.values())) <= TREES_MAX, "워크트리 목록")
    jobs, out = [], {}
    for key, rows in want.items():
        for r in rows:
            _need(isinstance(r, list) and len(r) == 2 and isinstance(r[0], str), "워크트리 목록")
        try:
            have = {*_listed(key)} if rows else ()
        except farside.Trouble as e:                    # 저장소 하나의 탈은 그 저장소의 행에만 적는다
            out.update((path, ["", "", "", 0, 0, e.why]) for path, _base in rows)
            continue
        jobs += [(path, _bases(base), path in have) for path, base in rows]

    def one(job):
        path, bases, mine = job
        if not mine or not os.path.isdir(path):
            return path, ["", "", "", 0, 0, _NO_TREE]
        git, git_rc = _runner(path)
        try:
            head, branch = head_info(git)
            fork, why = _fork_here(git_rc, bases) if bases else ("", "")
            *counts, names = read_counts(git, fork)
            return path, [head, branch, fork, *counts, why, names]
        except Failed as e:
            return path, ["", "", "", 0, 0, e.why]

    if jobs:
        with ThreadPoolExecutor(max_workers=min(WORKERS, len(jobs))) as ex:
            out.update(ex.map(one, jobs))
    return _json(out)


def do_changes(a):
    """`{"head", "branch", "views": {갈래: {"base", "err", "rows", "status"}}}`. 행은 `[코드, 경로, 옛 경로, 원문 코드, +, -, 지문, NUL]` 이다. 기준은
    관제소가 정한 커밋과 HEAD 의 갈림점이다 — 이 PC 의 기준 브랜치는 낡았을 수 있다."""
    view, bases = a["view"], _bases(a.get("base", ""))
    _need(view in (VIEW_ALL, VIEW_WT, "both"), "갈래")
    _need(bases or view == VIEW_WT, "기준 커밋")
    top = _top(a)
    git, git_rc = _runner(top)
    head, branch = head_info(git)
    views = {}
    for v in ((VIEW_ALL, VIEW_WT) if view == "both" else (view,)):
        fork, why = _fork_here(git_rc, bases) if v == VIEW_ALL else (head, "")
        rows, status = ([], set()) if why else read_rows(git, v, fork)
        if len(rows) > ROWS_MAX:
            raise Failed(f"바뀐 파일이 {len(rows):,}개라 나르지 않는다")
        views[v] = {"base": fork, "err": why, "rows": _signed(top, rows), "status": sorted(status)}
    return _json({"head": head, "branch": branch, "views": views})


def _signed(top, rows):
    wt = WT("", top, top, "")
    for c in rows:
        c.sig = stat_sig(wt, c.path)
    for c in sorted(rows, key=lambda c: (-sig_ns(c.sig), c.path))[:HEADS]:
        with contextlib.suppress(Gone, OSError):
            c.nul = c.code != "D" and b"\0" in read_in(top, c.path, 0, SNIFF)[0]
    return [[c.code, c.path, c.orig, c.raw, c.add, c.dele, c.sig, c.nul] for c in rows]


# ── 여러 차이를 git 한 번으로 ─────────────────────────────────────────────
#
# 파일마다 `git diff` 를 돌리면 작은 파일 200개에 3초가 넘는다. 한 번에 돌려 받은 글을 파일마다 가른다. 글은 하나씩 뜬 것(`read_diff`)과 같다.

_EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
_EMPTY_BLOB = "e69de29bb2d1d6434b8b29ae775ad8c2e48c5391"
_HEAD = b"diff --git "          # 차이의 내용 줄은 늘 ` +-\\@` 로 시작한다 — 줄머리의 이 글은 새 파일의 시작뿐이다
_ESC = {7: "\\a", 8: "\\b", 9: "\\t", 10: "\\n", 11: "\\v", 12: "\\f", 13: "\\r", 34: '\\"', 92: "\\\\"}


def _heads(old, new):
    """git 이 이 짝에 적을 수 있는 머리줄 둘 — `core.quotePath` 에 따라 ASCII 밖의 글자를 적는 법이 갈린다."""
    def name(text, high):
        raw = text.encode()
        if not any(b < 32 or b in (34, 92, 127) or (high and b > 127) for b in raw):
            return raw
        return b'"' + b"".join(_ESC[b].encode() if b in _ESC else b"\\%03o" % b if b < 32 or b == 127 or (high and b > 127) else bytes((b,))
                               for b in raw) + b'"'
    return {_HEAD + name("a/" + old, high) + b" " + name("b/" + new, high) for high in (True, False)}


class _Cut:
    """흘러오는 차이 한 줄기를 파일마다 가른다. `heads` 는 머리줄 → 파일이다."""

    def __init__(self, heads, lines, per):
        self.heads, self.lines, self.per = heads, lines, per
        self.got, self.strange, self.full = {}, False, False        # 파일 → (글, 까닭) · 모르는 머리나 겹친 머리가 왔나 · 예산이 찼나
        self.buf, self.over, self.used, self.size = bytearray(), 0, 0, 0
        self.head, self.last, self.brim, self.twice = None, None, False, set()

    def feed(self, data):
        seen = max(0, len(self.buf) - len(_HEAD))
        self.buf += data
        while True:
            if self.head is None and (end := self.buf.find(b"\n")) >= 0:
                self.head = bytes(self.buf[:end])
                # 예산이 찼어도 앞 파일의 나머지 반쪽(종류가 바뀐 파일은 지움과 새로 만듦 둘로 온다)인지는 보고 멈춘다
                self.full = self.brim and self.heads.get(self.head) != self.last
            if self.full or (at := self.buf.find(b"\n" + _HEAD, seen)) < 0:
                break
            self._close(at + 1)
            seen = 0
        if self.head is not None and len(self.buf) > 2 * DIFF_BYTES:         # 너무 큰 하나는 세기만 하고 흘려보낸다
            self.over += len(self.buf) - len(_HEAD)
            del self.buf[:-len(_HEAD)]

    def _close(self, end):
        """지금 파일이 `end` 에서 끝났다."""
        body, size = bytes(self.buf[:end]), self.over + end
        head = self.head or body.split(b"\n", 1)[0]
        del self.buf[:end]
        self.head, self.over = None, 0
        self.last = file = self.heads.get(head)
        if file is None or file in self.got or file in self.twice:           # 겹친 머리는 어느 글이 누구 것인지 모른다 — 하나씩 다시 뜬다
            self.strange = True
            self.twice.add(file)
            self.got.pop(file, None)
            return
        text = "" if size > 2 * DIFF_BYTES else body.decode("utf-8", "replace").replace("\r\n", "\n").replace("\r", "\n")
        self.got[file] = (text, "" if text else _too_big(size))
        self.size += len(text)
        self.used += min(diff_lines(text), self.per)
        self.brim = self.size > DIFF_BYTES or bool(self.lines and self.used > self.lines)

    def end(self):
        if self.buf and not self.full:
            self._close(len(self.buf))


def _too_big(n):
    return f"차이가 너무 크다({n:,}바이트)"


def _stream(argv, env, cut, until):
    """git 하나를 돌려 `cut` 에 먹인다. 스스로 끝났으면 참, 시간이나 예산이 다해 끊었으면 거짓. 지면 `Failed`."""
    p = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env, start_new_session=True)
    try:
        fd = p.stdout.fileno()
        wait = select.poll()
        wait.register(fd, select.POLLIN)
        while not cut.full:
            left = until - time.monotonic()
            if left <= 0 or not wait.poll(left * 1000):
                return False
            data = os.read(fd, 1 << 18)
            if not data:
                cut.end() if p.wait(GIT_SEC) == 0 else None         # 진 git 의 마지막 파일은 반쪽일 수 있다
                if p.returncode:
                    raise Failed(f"git diff 종료코드 {p.returncode}")
                return True
            cut.feed(data)
        return False
    finally:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(p.pid, signal.SIGKILL)                        # textconv 자식까지
        p.wait()
        p.stdout.close()


_DIFF = ("diff", "--no-ext-diff", "--no-color", "--submodule=short", "--src-prefix=a/", "--dst-prefix=b/")


def _batch(top, base, kind, rows, until, lines, per):
    """한 꼴의 파일들을 git 한 번으로 → `({파일: (글, 까닭)}, 하나씩 다시 떠 볼 파일들)`. 어느 쪽에도 없는 것은 시간이나 예산이 다해 못 떴다.

    새 파일(`new`)은 색인에 없어 `git diff` 가 안 낸다. 그것들만 든 임시 색인을 세우고 빈 나무와 견준다. 저장소에는 아무것도 안 적는다."""
    names = [file for _code, file, _orig in rows]
    heads = {}
    for _code, file, orig in rows:
        for head in _heads(orig if kind == "moved" else file, file):
            heads[head] = file if heads.get(head, file) == file else None       # 이름 바꾼 둘의 머리줄이 같을 수 있다
    cut = _Cut(heads, lines, per)
    paths = [f":(literal){x}" for _code, file, orig in rows for x in ((orig, file) if kind == "moved" else (file,))]
    git = ["git", "-C", top, "-c", "core.splitIndex=false", "-c", "core.fsmonitor=false"]
    with tempfile.TemporaryDirectory(prefix="wtread-") as tmp:
        env, order = _env(), os.path.join(tmp, "order")
        with open(order, "w", encoding="utf-8") as f:               # 물은 차례대로 나오게 한다. 못 적는 이름은 뒤로 갈 뿐이다
            f.writelines(re.sub(r"([*?\[\\])", r"\\\1", x) + "\n" for x in names if "\n" not in x and not x.startswith("#"))
        ended = True
        try:
            if kind == "new":
                env["GIT_INDEX_FILE"] = os.path.join(tmp, "index")
                subprocess.run([*git, "update-index", "-z", "--index-info"], env=env, capture_output=True, check=True,
                               timeout=max(0.01, until - time.monotonic()),
                               input=b"".join(f"100644 {_EMPTY_BLOB} 0\t{x}\0".encode() for x in names))
            ended = _stream([*git, *_DIFF, "-O" + order,
                             *(() if kind == "moved" else ("--no-renames",)), _EMPTY_TREE if kind == "new" else base, "--", *paths], env, cut, until)
        except (Failed, OSError, subprocess.SubprocessError):
            return cut.got, [x for x in names if x not in cut.got]
    left = [x for x in names if x not in cut.got and (ended or x in cut.twice)]
    if kind == "tracked" and not cut.strange:                       # 그 사이 기준과 같아진 파일은 아무것도 안 나온다
        return {**{x: ("", "") for x in left}, **cut.got}, []
    return cut.got, left


def _new_texts(top, known, files, until):
    """새 파일들의 차이 `{파일: (글, 까닭)}` — 시간 안에 뜬 것만 든다. git 에는 경로가 아니라 `read_in` 이 연 바이트를 준다: 본 뒤에 폴더나 파일이
    심링크로 바뀌어도 그 뒤의 것이 안 나온다. 객체와 색인은 임시 폴더에 적는다."""
    got, index, empty = {}, [], ""
    with tempfile.TemporaryDirectory(prefix="wtread-") as tmp:
        env = _env() | {"GIT_INDEX_FILE": os.path.join(tmp, "index"), "GIT_OBJECT_DIRECTORY": os.path.join(tmp, "objects")}
        os.mkdir(env["GIT_OBJECT_DIRECTORY"])

        def tmp_git(*args, data=b"", env=env):
            sec = max(0.01, until - time.monotonic())
            try:
                p = subprocess.run(["git", "-C", top, "-c", "core.splitIndex=false", "-c", "core.fsmonitor=false", *args], input=data,
                                   capture_output=True, env=env, timeout=sec)
            except subprocess.TimeoutExpired:
                raise Failed(f"git {args[0]} 이 {sec:.0f}초 안에 안 끝났다") from None
            if p.returncode:
                said = p.stderr.decode("utf-8", "replace").strip().splitlines()
                raise Failed(said[-1] if said else f"git {args[0]} 종료코드 {p.returncode}")
            return p.stdout
        for file in files:
            if len(files) > 1 and time.monotonic() >= until:
                break
            try:
                data, st = _read(top, known, file, 0, 2 * DIFF_BYTES + 1, any_link=True)
                link = stat.S_ISLNK(st.st_mode)
                mode = "120000" if link else "100755" if st.st_mode & 0o100 else "100644"
                if len(data) > 2 * DIFF_BYTES:
                    head = min(_heads(file, file)).decode("utf-8", "replace")
                    got[file] = (f"{head}\nnew file mode {mode}\nBinary files /dev/null and b/{file} differ\n", "") if b"\0" in data[:SNIFF] \
                        else ("", _too_big(st.st_size))
                    continue
                sha = not data and empty or tmp_git("hash-object", "-w", "--stdin", *(() if link or not data else ("--path=" + file,)), data=data).decode().strip()
                empty = empty if data else sha                      # 빈 파일은 여럿이어도 객체 하나다
                index.append((file, f"{mode} {sha} 0\t{file}\0".encode()))
            except (Failed, Gone, OSError) as e:
                got[file] = ("", _why(e))
        if not index:
            return got
        try:
            # 저장소의 객체는 이름을 줄이는 길이를 재는 데만 쓰인다
            env["GIT_ALTERNATE_OBJECT_DIRECTORIES"] = os.fsdecode(tmp_git("rev-parse", "--path-format=absolute", "--git-path", "objects", env=_env())).strip()
            tmp_git("update-index", "-z", "--index-info", data=b"".join(row for _file, row in index))
        except Failed as e:
            return got | {file: ("", e.why) for file, _row in index}
        for file, _row in index:
            if len(files) > 1 and time.monotonic() >= until:
                break
            try:
                text = tmp_git(*_DIFF, "--cached", _EMPTY_TREE, "--", f":(literal){file}").decode("utf-8", "replace")
                text = text.replace("\r\n", "\n").replace("\r", "\n")
                got[file] = ("", _too_big(len(text))) if len(text) > 2 * DIFF_BYTES else (text, "")
            except Failed as e:
                got[file] = ("", e.why)
    return got


def _texts(top, base, rows, known, until, lines, per):
    """`{파일: (글, 까닭)}` — 시간이나 예산 안에 뜬 것만 든다."""
    sort = {"tracked": [], "moved": [], "new": [], "alone": []}
    for row in rows:
        code, _file, orig = row
        sort["alone" if len(rows) == 1 or code in "TU" else "new" if code == "?" else "moved" if orig else "tracked"].append(row)
    got, again = {}, {file for _code, file, _orig in sort.pop("alone")}
    jobs = [(kind, rs) for kind, rs in sort.items() if rs]
    if jobs:
        with ThreadPoolExecutor(max_workers=len(jobs)) as ex:
            for some, left in ex.map(lambda j: _batch(top, base, *j, until, lines, per), jobs):
                got.update(some)
                again.update(left)
    git, git_rc = _runner(top, until)
    if new := [file for code, file, _orig in rows if code == "?" and file in again]:
        got.update(_new_texts(top, known, new, until))
    for code, file, orig in rows:
        if code != "?" and file in again and (len(rows) == 1 or time.monotonic() < until):
            try:
                text, why = read_diff(git, git_rc, base, code, file, orig)
                got[file] = ("", _too_big(len(text))) if len(text) > 2 * DIFF_BYTES else (text, why)
            except Failed as e:
                got[file] = ("", e.why)
    return got


def do_diff(a):
    """`files` = `[[코드, 경로, 옛 경로], …]` → `[[경로, 원문, 까닭, 내용(base64) 또는 null, 내용의 까닭], …]`, 물은 차례다. 못 읽을 파일은 제
    행에 까닭을 낼 뿐이고 나머지는 그대로 온다. `DIFF_SEC` 안에 못 뜬 파일은 행이 없다(하나만 물었으면 까닭이 온다).

    `lines` 를 주면 그만큼 그릴 줄이 차는 파일까지만 싣는다(파일마다 `per` 줄까지 센다) — 화면의 예산과 같은 셈이라 한 번에 끝난다. `work` 를
    주면 지금 파일의 앞 `work` 바이트도 함께 싣는다."""
    until = time.monotonic() + DIFF_SEC
    base, files = a["base"], a["files"]
    _need(isinstance(base, str) and SHA_RE.fullmatch(base), "기준 커밋")
    _need(isinstance(files, list) and 0 < len(files) <= FILES_MAX and all(
        isinstance(f, list) and len(f) == 3 and all(isinstance(x, str) for x in f) for f in files), "파일 목록")
    lines, per, work = (_within(a.get(k, 0), hi) for k, hi in (("lines", 1 << 20), ("per", 1 << 20), ("work", READ_MAX)))
    files = list({f[1]: f for f in reversed(files)}.values())[::-1]
    texts = {file: ("", why) for _code, file, orig in files if (why := _odd(file) or (orig and _odd(orig)))}
    top = _top(a)
    known = _known(_runner(top)[0], [f for code, f, _orig in files if f not in texts and (work or code == "?")])
    ask = []
    for code, file, orig in files:
        if file in texts:
            continue
        try:
            if code == "?":
                _read(top, known, file, 0, 0, any_link=True)
            elif code != "D":
                with contextlib.suppress(Gone):
                    read_in(top, file, 0, 0)
            ask.append((code, file, orig))
        except (Gone, OSError) as e:                                # 못 읽는 파일 하나가 묶음의 git 을 죽인다
            texts[file] = ("", _why(e))
    odd = {*texts}
    if ask:
        texts.update(_texts(top, base, ask, known, until, lines, per))
    out, used, size = [], 0, 0
    for code, file, _orig in files:
        if file not in texts:
            continue
        text, why = texts[file]
        row = [file, text, why, None, ""]
        if work and code != "D":
            try:
                row[3] = base64.b64encode(_read(top, known - odd, file, 0, work)[0]).decode("ascii")
            except (Gone, OSError) as e:
                row[4] = _why(e)
        size += len(text) + len(row[3] or "")
        if out and size > DIFF_BYTES:
            break
        out.append(row)
        used += min(diff_lines(text), per)
        if lines and used > lines:
            break
    return _json(out)


def do_file(a):
    """파일의 `at` 부터 `size` 바이트. 머리의 `size` 는 파일의 크기, `sig` 는 지문이다."""
    file, at, size = _file_name(a["file"]), _within(a["at"], 1 << 50), _within(a["size"], READ_MAX)
    top = _top(a)
    try:
        data, st = _read(top, _known(_runner(top)[0], [file]), file, at, size)
    except OSError as e:
        raise Failed(_why(e)) from None
    return {"size": st.st_size, "sig": sig_of(st)}, data


def do_ledger(a):
    """작업 원장과 인계문 → `{"sdd": [[경로, 글], …], "handoff": 글 또는 null, "bad": [못 읽은 경로, …]}`. git 이 무시하는 파일이라 이름이 정해진 것만
    연다. 심링크는 안 연다.

    워크트리 하나(`repo`·`path`)를 물으면 그것이고, 여럿(`repos` = `{저장소 키: [경로, …]}`)을 물으면 `{경로: 그것}` 이다. 그때 못 읽은 워크트리의 값은
    `{"gone": 까닭}`(그 PC 에 없다)이나 `{"why": 까닭}` 이고, 답이 `LEDGER_ALL` 을 넘으면 나머지는 행이 없다."""
    if "repos" not in a:
        _need("repo" in a and "path" in a, "워크트리의 경로")
        return _json(_ledger_in(_top(a)))
    want = a["repos"]
    _need(len(a.keys() & {"repo", "path"}) == 0 and isinstance(want, dict) and all(
        isinstance(v, list) and all(isinstance(x, str) for x in v) for v in want.values()) and sum(map(len, want.values())) <= TREES_MAX, "워크트리 목록")
    out, size = {}, 0
    for key, paths in want.items():
        have, no = (), None
        try:
            have = {*_listed(key)} if paths else ()
        except farside.Trouble as e:                    # 저장소 하나의 탈은 그 저장소의 행에만 적는다
            no = {"gone" if isinstance(e, Gone) else "why": e.why}
        for path in paths:
            row = no or (_ledger_in(path) if path in have and os.path.isdir(path) else {"gone": _NO_TREE})
            size += sum(len(text) for _rel, text in row.get("sdd", ())) + len(row.get("handoff") or "")
            if out and size > LEDGER_ALL:
                return _json(out)
            out[path] = row
    return _json(out)


def _ledger_in(top):
    bad = []

    def read(rel):
        try:
            data, st = read_in(top, rel, 0, LEDGER_BYTES + 1)
            if stat.S_ISREG(st.st_mode) and len(data) <= LEDGER_BYTES:
                return data.decode("utf-8", "replace")
        except Gone:
            if not os.path.lexists(os.path.join(top, rel)):
                return None
        except OSError:
            pass
        bad.append(rel)
        return None

    found = sorted(glob.glob(os.path.join(glob.escape(top), *SDD_GLOB)))[-LEDGERS:]
    sdd = [[rel, text] for rel in (os.path.relpath(p, top) for p in found) if (text := read(rel)) is not None]
    return {"sdd": sdd, "handoff": read(HANDOFF), "bad": bad}


# ── 관제소 쪽: 다른 PC 의 워크트리 목록 ────────────────────────────────────
#
# 목록은 창구에 묻지 않는다. 작업자가 올려 둔 거울의 파일(`mirror/<PC>/trees.json`)을 읽는다 — 끊겨도 마지막 목록이 남는다.

@dataclasses.dataclass(frozen=True)
class Far:
    trees: dict        # 슬러그 → WT
    lost: dict         # 목록을 모르는 PC → 까닭. 「워크트리가 없다」가 아니다


_lists = {}            # trees.json 의 자리 → (파일 지문, 푼 것)


def _pcs():
    """다른 PC 들. 없으면 `mirror/` 를 `stat` 한 번 하고 끝난다."""
    import mirror
    got = [pc for pc in mirror.pcs() if pc != mirror.LOOP]
    if not got:
        return []
    import owner
    return [pc for pc in got if pc != owner.pc_name()]


def _list_of(pc):
    """그 PC 가 올린 목록 `{저장소 키: [행]}`. 못 읽으면 `OSError`, 꼴이 아니면 `ValueError`."""
    import mirror
    path = os.path.join(mirror.root(), pc, "trees.json")
    st = os.stat(path)
    mark = (st.st_mtime_ns, st.st_size, st.st_ino)
    hit = _lists.get(path)
    if hit is None or hit[0] != mark:
        d = mirror.read_json(path)
        repos = d.get("repos") if isinstance(d, dict) else None
        if not isinstance(repos, dict):
            raise ValueError("워크트리 목록의 꼴이 아니다")
        rows = {}
        for key, v in repos.items():
            trees = v.get("trees") if isinstance(v, dict) else None
            if not isinstance(trees, list):
                raise ValueError("워크트리 목록의 꼴이 아니다")
            rows[key] = [r for r in map(_tree_row, trees) if r]
        hit = _lists[path] = (mark, rows)
    return hit[1]


def _tree_row(r):
    import mirror
    path = r.get("path") if isinstance(r, dict) else None
    if not isinstance(path, str) or not os.path.isabs(path) or path != mirror.text(path):
        return None
    branch, head, ts = r.get("branch"), r.get("head"), r.get("ts")
    return {"path": path, "branch": mirror.text(branch) if isinstance(branch, str) else "",
            "head": head if isinstance(head, str) and SHA_RE.fullmatch(head) else "",
            "main": r.get("main") is True, "ts": ts if type(ts) in (int, float) else 0}


def _why_no_list(pc, e):
    return (f"{pc} 에서 워크트리 목록이 아직 안 왔다" if isinstance(e, FileNotFoundError) else f"{pc} 의 워크트리 목록을 못 읽었다"
            f"({getattr(e, 'strerror', None) or e})")


def _trees_of(pc):
    """{슬러그: WT}. 같은 PC 안에서 이름이 겹치면 그 이름은 통째로 뺀다(`livediff.worktrees` 와 같은 판단). 관제소가 열기로 한 저장소
    (`config.CODE_OPEN_REPOS`)의 것만이고 원격 보기 워크트리는 뺀다."""
    import config
    import remoteview
    shown = {os.path.realpath(p) for p in config.CODE_OPEN_REPOS}
    found = {}
    for key, rows in _list_of(pc).items():
        spec = config.MERGE_REPOS.get(key) or {}
        repo = spec.get("path") or ""
        if not repo or os.path.realpath(repo) not in shown:
            continue
        for r in rows:
            name = os.path.basename(r["path"].rstrip("/"))
            if codeopen.SLUG_RE.match(name) and name != remoteview.slug(key):
                found.setdefault(name, []).append(
                    WT(f"{pc}:{name}", r["path"], repo, str(spec.get("base") or ""), pc, key, r["branch"], r["head"], r["main"], r["ts"]))
    return {rows[0].slug: rows[0] for rows in found.values() if len(rows) == 1}


def _never(pcs):
    """이을 PC 로 등록했는데(다리의 상태 파일이 있다) 아직 거울이 없는 PC 들. 거울이 하나도 없으면 안 센다 — 다른 PC 를 안 쓰는 관제소는 한 글자도 안 바뀐다."""
    if not pcs:
        return []
    import mirror
    import pclink
    try:
        names = sorted(f[5:-5] for f in os.listdir(pclink.run_path()) if f.startswith("link-") and f.endswith(".json"))
    except OSError:
        return []
    return [pc for pc in names if pc != mirror.LOOP and pc not in pcs and not os.path.isdir(os.path.join(mirror.root(), pc))]


def far_trees():
    """다른 PC 들의 워크트리 `Far`. 이 PC 의 것은 안 든다 — 둘을 섞은 목록을 이 PC 의 허용 경로로 쓰지 않게 따로 준다."""
    import mirror
    try:
        pcs = _pcs()
    except mirror.Unreadable as e:
        return Far({}, {"": f"다른 PC 의 거울을 못 읽었다({e.strerror or e})"})
    trees, lost = {}, {}
    for pc in pcs:
        try:
            trees.update(_trees_of(pc))
        except (OSError, ValueError) as e:
            lost[pc] = _why_no_list(pc, e)
    return Far(trees, {**lost, **{pc: f"{pc}: 관제소가 아직 이은 적이 없어 거기 무엇이 있는지 모른다" for pc in _never(pcs)}})


def far_tree(slug):
    """`<PC>:<폴더 이름>` → WT, 그 PC 나 폴더가 없으면 None. 목록을 모르면 `livediff.Unknown`."""
    import livediff
    import mirror
    pc = slug.partition(":")[0]
    try:
        if pc not in _pcs():
            return None
        return _trees_of(pc).get(slug)
    except mirror.Unreadable as e:
        raise livediff.Unknown(f"다른 PC 의 거울을 못 읽었다({e.strerror or e})") from None
    except (OSError, ValueError) as e:
        raise livediff.Unknown(_why_no_list(pc, e)) from None


# ── 관제소 쪽: 바뀐 것과 내용 ─────────────────────────────────────────────
#
# `livediff` 의 같은 이름 함수들이 `wt.pc` 를 보고 부른다. 부르는 화면은 `livediff` 만 알면 된다.

_forks = {}            # (저장소, 기준 브랜치의 끝, HEAD) → 갈림점
_FORKS_MAX = 4096


def _repo_git(wt, *args):
    import gitlog
    return gitlog._git(wt.repo, *args)


def _tip(wt):
    return _repo_git(wt, "rev-parse", "--verify", f"refs/heads/{wt.trunk}^{{commit}}").strip()


def _fork(wt, tip, head):
    """관제소의 저장소에서 잰 갈림점. HEAD 를 아직 안 받았으면 빈 글."""
    import gitlog
    if not head:
        return ""
    key = (wt.repo, tip, head)
    if key not in _forks:
        rc, out, _err = gitlog._run(wt.repo, "merge-base", tip, head)
        if rc:
            return ""
        if len(_forks) >= _FORKS_MAX:
            _forks.clear()
        _forks[key] = out.strip()
    return _forks[key]


def _bases_for(wt, head):
    """「이 판 전체」의 기준으로 보낼 커밋 `([sha, …], 까닭)`. 그 PC 가 제게 있는 첫 것과 제 HEAD 의 갈림점을 잰다.

    기준 브랜치의 끝이 먼저다 — 그 PC 에 있으면 HEAD 가 막 바뀌었어도 맞게 나온다. 그 PC 의 것은 낡기 마련이라 없을 때가 많고, 그때는
    관제소가 잰 갈림점이다. HEAD 를 아직 안 받았으면 마지막으로 받은 것(그 브랜치, 그 PC 의 기준 브랜치)과 관제소의 같은 이름 브랜치에서
    잰다. 그 갈림점은 그 PC 에서 온 커밋의 조상이라 그 PC 에 있다."""
    import gitlog
    if not wt.trunk:
        return [], f"이 저장소({wt.repo})의 base 브랜치를 모른다"
    try:
        tip = _tip(wt)
        forks = [_fork(wt, tip, head)]
        if not forks[0]:
            names = [f"refs/pc/{wt.pc}/heads/{b}" for b in (wt.branch, wt.trunk) if b] + [f"refs/heads/{wt.branch}"] * bool(wt.branch)
            seen = dict(x.split(" ", 1) for x in _repo_git(wt, "for-each-ref", "--format=%(refname) %(objectname)", *names).splitlines())
            forks = [_fork(wt, tip, seen[x]) for x in names if x in seen]
        return [*dict.fromkeys(x for x in (tip, *forks) if x)][:BASES_MAX], ""
    except gitlog.GitError as e:
        return [], f"{wt.trunk} 를 못 읽었다: {e}"


_page = threading.local()       # 이 스레드가 그리는 화면이 다른 PC 를 더 기다릴 수 있는 초
SLOW = "다른 PC 가 오래 걸린다"      # 화면의 몫이 다한 까닭의 머리. 화면이 이것으로 「안 닿는다」와 가른다


def page_waits(sec):
    """이제부터 이 스레드가 다른 PC 를 기다리는 시간은 모두 합쳐 `sec` 초다. None 이면 물음마다 제 시한이다."""
    _page.left = sec


def page_left():
    """`page_waits` 의 남은 초. 안 걸었으면 None."""
    return getattr(_page, "left", None)


@contextlib.contextmanager
def spent(want):
    """다른 PC 를 기다리는 일 하나를 화면의 몫(`page_waits`)에서 쓴다 → 이번에 기다릴 초. 몫이 다했거나, 몫이 줄인 시한을 다 쓰고 지면
    까닭이 `SLOW` 로 시작하는 `Away`."""
    left = page_left()
    if left is None:
        yield want
        return
    slow = f"{SLOW}(화면이 기다리는 {SCREEN_SEC:g}초를 다 썼다)"
    if left <= 0:
        raise Away(slow)
    sec, since = min(want, left), time.monotonic()
    try:
        yield sec
    except Away:
        if sec < want and time.monotonic() - since >= sec - 0.05:
            raise Away(slow) from None
        raise
    finally:
        _page.left = left - (time.monotonic() - since)


def _ask(wt, do, args, timeout=SCREEN_SEC):
    """창구의 답을 푼 JSON. `Away` 는 그대로 올리고 나머지는 이 PC 의 워크트리를 읽다 진 것과 같은 예외로 바꾼다."""
    import gitlog
    import livediff
    try:
        with spent(timeout) as sec:
            _row, data = farside.ask(wt.pc, do, {"repo": wt.repo_key, "path": wt.path, **args}, timeout=sec)
        return json.loads(data)
    except Gone as e:
        raise livediff.NoWorktree(f"{wt.slug}: {e}") from None
    except Failed as e:
        raise gitlog.GitError(f"{wt.pc}: {e}") from None
    except ValueError:
        raise gitlog.GitError(f"{wt.pc} 의 답을 못 풀었다") from None


def far_changes(wt, view):
    """`livediff.changes` 의 다른 PC 몫."""
    return _far(wt, (view,))[0]


def pair(wt):
    """(이 판 전체, 지금 편집 중) — 두 갈래가 다 필요한 화면이 다른 PC 에 한 번만 묻게 한다."""
    import livediff
    views = (VIEW_ALL, VIEW_WT)
    return _far(wt, views) if wt.pc else tuple(livediff.changes(wt, v) for v in views)


def _far(wt, views):
    import gitlog
    base, why = _bases_for(wt, wt.head) if VIEW_ALL in views else ([], "")
    ask = [v for v in views if v == VIEW_WT or base]
    try:
        got = _ask(wt, "changes", {"view": "both" if len(ask) == 2 else ask[0], "base": base}) if ask else None
        if got and base:
            # 목록이 말한 HEAD 가 낡았으면 갈림점도 낡았다 — 새 HEAD 로 다시 재서 다를 때만 한 번 더 묻는다
            fork = _fork(wt, _tip(wt), got["head"]) if got["head"] != wt.head else ""
            if fork and fork != got["views"][VIEW_ALL]["base"]:
                got = _ask(wt, "changes", {"view": "both" if len(ask) == 2 else ask[0], "base": fork})
        return tuple(_opened(wt, v, got) if v in ask else _no_base(v, why, wt.head, wt.branch) for v in views)
    except Away as e:
        return _snapped(wt, views, e.why)
    except (KeyError, TypeError, IndexError, AttributeError):
        raise gitlog.GitError(f"{wt.pc} 의 답이 모르는 꼴이다") from None


def _no_base(view, why, head, branch):
    return Changes(view, "", "", why, head, branch, [], 0, False, {}, set())


def _label(wt, view, base):
    return "HEAD(미커밋만)" if view == VIEW_WT else f"{wt.trunk} 갈림점 {base[:10]}"


def _opened(wt, view, got):
    import livediff
    v = got["views"][view]
    if v["err"]:
        return _no_base(view, v["err"], got["head"], got["branch"])
    src = Source(v["base"])
    rows = [Change(code, path, orig, raw, add, dele, sig, nul is True, src) for code, path, orig, raw, add, dele, sig, nul in v["rows"]]
    return pack(view, v["base"], _label(wt, view, v["base"]), got["head"], got["branch"], rows, {*v["status"]}, livediff.LIST_MAX)


def _snaps(repo, pc):
    """{워크트리 경로: 떠 둔 것}. 같은 경로에 둘이면 나중 것."""
    import gitlog
    import wipsnap
    try:
        rows = wipsnap._refs(repo, pc).values()
    except wipsnap.WipError as e:
        raise gitlog.GitError(f"떠 둔 것을 못 읽었다: {e}") from None
    return {r["meta"].get("path"): r for r in sorted(rows, key=lambda r: r["at"])}


def _snapped(wt, views, why):
    """안 닿는 PC 의 마지막으로 떠 둔 것. 없으면 `livediff.Unknown` — 떠 둔 것이 없는 것은 바뀐 것이 없는 것이 아니다."""
    import gitlog
    import livediff
    snap = _snaps(wt.repo, wt.pc).get(wt.path)
    if snap is None:
        raise livediff.Unknown(f"{why} · 떠 둔 것도 없어 무엇이 바뀌었는지 모른다")
    sha, head, meta = snap["sha"], snap["parent"], snap["meta"]
    uncommitted = {x for x in _repo_git(wt, "diff", "--name-only", "-z", head, sha).split("\0") if x}
    out = []

    def aged(ch):
        ch.away, ch.snap, ch.snap_at, ch.skipped = why, sha, str(meta.get("at") or ""), _skipped(meta.get("skipped"))
        return ch
    for view in views:
        base = head
        if view == VIEW_ALL:
            try:
                base, no = _fork(wt, _tip(wt), head), f"{wt.trunk} 과 떠 둔 것의 갈림점을 못 찾았다"
            except gitlog.GitError as e:
                base, no = "", f"{wt.trunk or '기준 브랜치'} 를 못 읽었다: {e}"
            if not base:
                out.append(aged(_no_base(view, no, head, meta.get("branch") or "")))
                continue
        rows = [c for c in parse_name_status_z(_repo_git(wt, "diff", "--name-status", "-z", base, sha))
                if not (c.path in uncommitted and c.code.startswith("A") and fnmatch.fnmatch(c.path, "/".join(SDD_GLOB)))]     # 원장은 무시하는 것도 뜬다
        _numbers(rows, parse_numstat_z(_repo_git(wt, "diff", "--numstat", "-z", base, sha)))
        src = Source(base, sha)
        for c in rows:
            c.sig, c.nul, c.src = "snap:" + sha, c.add == "-", src
        out.append(aged(pack(view, base, _label(wt, view, base), head, meta.get("branch") or "", rows, set(uncommitted), livediff.LIST_MAX)))
    return tuple(out)


def _skipped(rows):
    """뜰 때 빠진 파일 수 — 끝줄은 「그 밖 N개」일 수 있다(`wipsnap.SKIPPED_IN_MESSAGE`)."""
    n = 0
    for r in rows if isinstance(rows, list) else ():
        more = re.fullmatch(r"그 밖 ([0-9]+)개", str(r.get("why"))) if isinstance(r, dict) and not r.get("path") else None
        n += int(more[1]) if more else 1
    return n


def held(c):
    """이 파일의 차이를 다시 묻지 않고 낼 수 있나."""
    return c.src is None or bool(c.src.snap) or c.path in c.src.diffs


def fetch(wt, rows, *, lines=0, per=0, work=0):
    """`rows`(`Change`)의 차이를 한 번에 받아 둔다. 뒤이은 `diff`·`work` 가 다시 묻지 않는다. 이 PC 의 것과 떠 둔 것에는 아무것도 안 한다.
    `lines`·`per`·`work` 는 `do_diff` 의 것이다. 안 닿으면 `livediff.Unknown`."""
    import gitlog
    import livediff
    rows = [c for c in rows if not held(c)][:FILES_MAX]
    if not rows:
        return
    src = rows[0].src
    limits = {k: v for k, v in (("lines", lines), ("per", per), ("work", work and work + 1)) if v}
    try:
        got = _ask(wt, "diff", {"base": src.base, "files": [[c.code, c.path, c.orig] for c in rows], **limits})
        for path, text, why, data, bad in got:
            src.diffs[path] = (text, why)
            if work:
                whole = base64.b64decode(data or "")
                src.works[path] = (whole[:work], bad, len(whole) > work, work)
    except Away as e:
        raise livediff.Unknown(e.why, again=True) from None
    except (TypeError, ValueError):
        raise gitlog.GitError(f"{wt.pc} 의 답이 모르는 꼴이다") from None


def diff(wt, ch, c):
    """파일 하나의 unified diff 원문 — `livediff._diff_text` 의 다른 PC 몫."""
    import gitlog
    if c.src.snap:
        return read_diff(lambda *a: _repo_git(wt, a[0], a[1], c.src.snap, *a[2:]), None, ch.base, c.code, c.path, c.orig)[0]
    if not held(c):
        fetch(wt, [c])
    text, why = c.src.diffs.get(c.path) or ("", "그 PC 가 이 파일의 차이를 안 보냈다")
    if why:
        raise gitlog.GitError(why)
    return text


def work(wt, c, limit):
    """지금 파일의 앞 `limit` 바이트 `(바이트, 까닭, 넘쳤나)` — `livediff._read_work` 의 다른 PC 몫. 안 닿으면 `livediff.Unknown`."""
    import gitlog
    import livediff
    if c.src.snap:
        try:
            if int(_repo_git(wt, "cat-file", "-s", f"{c.src.snap}:{c.path}")) > livediff.RAW_MAX_BYTES:
                return b"", "떠 둔 파일이 너무 크다", False
            data = livediff._show_bytes(wt.repo, c.src.snap, c.path)
        except (gitlog.GitError, gitlog.NotFound, ValueError):
            return b"", "떠 둔 것에 이 파일이 없다", False
        return data[:limit], "", len(data) > limit
    hit = c.src.works.get(c.path)
    if hit and (hit[3] >= limit or not hit[2]):
        return hit[0][:limit], hit[1], len(hit[0]) > limit or hit[2]
    try:
        with spent(SCREEN_SEC) as sec:
            _row, data = farside.ask(wt.pc, "file", {"repo": wt.repo_key, "path": wt.path, "file": c.path, "at": 0, "size": limit + 1},
                                     timeout=sec)
    except Away as e:
        raise livediff.Unknown(e.why, again=True) from None
    except (Gone, Failed) as e:
        return b"", e.why, False
    return data[:limit], "", len(data) > limit


# ── 관제소 쪽: 기다리지 않는 셈 ───────────────────────────────────────────

_behind = {}           # 열쇠 → [잰 때, 값, 재는 중이면 Event, 마지막으로 본 때]
_behind_lock = threading.Lock()


def _later(key, ttl, read, wait, cell=None):
    """마지막으로 잰 값을 바로 주고, 낡았으면 뒤에서 새로 잰다. 잰 적이 없으면 `wait` 초까지 기다려 보고 None. `read` 는 던지지 않는다. `cell` 을 주면
    값(사전)에 그 칸이 없는 것도 잰 적이 없는 것이다."""
    now = time.monotonic()
    with _behind_lock:
        for k in [k for k, r in _behind.items() if now - r[3] > BEHIND_KEEP and r[2] is None]:
            del _behind[k]
        row = _behind.setdefault(key, [None, None, None, now])
        row[3] = now
        first = row[0] is None or cell is not None and isinstance(row[1], dict) and cell not in row[1]
        if row[2] is None and (first or now - row[0] >= ttl):
            row[2] = threading.Event()
            threading.Thread(target=_measure, args=(row, read), name="wtread", daemon=True).start()
        done = row[2]
    if first and wait:
        done.wait(wait)
    return row[1]


def _measure(row, read):
    try:
        value = read()
    except Exception as e:  # noqa: BLE001 — 옆 스레드의 실패는 값으로 나른다
        value = e
    with _behind_lock:
        row[0], row[1], done, row[2] = time.monotonic(), value, row[2], None
    done.set()


def far_probes(wts, wait=0.0):
    """다른 PC 의 워크트리들의 `[Probe]` — PC 마다 창구 한 번이고 화면은 기다리지 않는다(처음이면 `wait` 초까지). 모르면 `unknown` 이 참이고 `err` 에
    까닭이 있다. 메모는 PC 마다 하나라 물은 것만이 아니라 그 PC 의 것을 다 잰다 — 화면마다 묻는 것이 달라도 서로의 값을 안 지운다."""
    out, by_pc = [], {}
    for w in wts:
        by_pc.setdefault(w.pc, []).append(w)
    until = time.monotonic() + wait

    def last(pc, rows, sec):
        def read():
            return _probe_pc(pc, rows)
        got = _later(("probe", pc), PROBE_SEC, read, sec)
        if isinstance(got, dict) and any(w.path not in got for w in rows):      # 잰 뒤에 생긴 워크트리
            _later(("probe", pc), 0, read, 0)
        return got
    for pc, rows in by_pc.items():
        last(pc, rows, 0)                               # 기다리기 전에 모두 띄운다
    for pc, rows in by_pc.items():
        got = last(pc, rows, max(0.0, until - time.monotonic()))
        for w in rows:
            hit = got.get(w.path) if isinstance(got, dict) else None
            if hit is None:
                why = f"{pc}: {got}" if isinstance(got, Exception) else "아직 안 쟀다"
                hit = Probe(w, w.head, w.branch, err=why, unknown=True)
            out.append(dataclasses.replace(hit, wt=w))
    return out


def _probe_pc(pc, rows):
    """그 PC 의 목록 전부와 `rows` 를 잰다 → {경로: Probe}"""
    import gitlog
    with contextlib.suppress(OSError, ValueError):
        rows = [*{w.path: w for w in (*rows, *_trees_of(pc).values())}.values()]
    want, no_base = {}, {}
    for w in rows:
        base, why = _bases_for(w, w.head)
        want.setdefault(w.repo_key, []).append([w.path, base])
        no_base[w.path] = why
    try:
        _row, data = farside.ask(pc, "probe", {"repos": want}, timeout=BEHIND_SEC)
        got, why = json.loads(data), ""
    except (Away, Gone, Failed) as e:
        got, why = {}, e.why
    out, snaps = {}, {}
    for w in rows:
        r = got.get(w.path)
        if r is not None:
            head, branch, base, n_all, n_wt, err, *names = r
            out[w.path] = Probe(w, head, branch, base, n_all, n_wt, err or no_base[w.path], names=tuple(*names))
            continue
        if w.repo not in snaps:
            try:
                snaps[w.repo] = _snaps(w.repo, pc)
            except gitlog.GitError:
                snaps[w.repo] = {}
        at = (snaps[w.repo].get(w.path) or {"meta": {}})["meta"].get("at")
        out[w.path] = Probe(w, w.head, w.branch, err=why or "그 PC 가 답하지 않았다", unknown=True, snap_at=str(at or ""))
    return out


def ledger(wt, wait=0.0):
    """다른 PC 의 워크트리에 있는 작업 원장과 인계문 → `do_ledger` 의 사전. 마지막 값을 먼저 주고 뒤에서 새로 잰다. 모르면 `livediff.Unknown` —
    원장이 없는 것과 다르다. 닿았는데 그 워크트리가 없으면 `livediff.NoWorktree`.

    메모는 PC 마다 하나이고 창구에도 한 번 묻는다 — 이슈마다 묻는 목록이 창구의 자리(`farside.READS`)를 다 쓰지 않는다."""
    import livediff
    got = _later(("ledger", wt.pc), LEDGER_SEC, lambda: _ledgers(wt), wait, cell=wt.path)
    row = got.get(wt.path) if isinstance(got, dict) else got
    if isinstance(row, dict) and "gone" in row:
        raise livediff.NoWorktree(f"{wt.slug}: {row['gone']}")
    if not isinstance(row, dict) or "why" in row:
        raise livediff.Unknown(row["why"] if isinstance(row, dict) else str(row) if row is not None else f"{wt.pc} 의 원장을 아직 안 읽었다",
                               away=isinstance(row, dict) and row["away"])
    return row


def _ledgers(wt):
    """그 PC 의 이슈 워크트리 전부와 `wt` 의 원장 → {경로: `do_ledger` 의 행}. 답이 안 온 것은 `{"why": 까닭, "away": 안 닿았나}` 다."""
    import workledger
    rows = {wt.path: wt}
    with contextlib.suppress(OSError, ValueError):
        rows |= {w.path: w for w in _trees_of(wt.pc).values() if workledger.issue_of_folder(w.path) is not None}
    out, why, away = {}, "그 PC 가 답하지 않았다", False
    while left := [w for path, w in rows.items() if path not in out]:
        repos = {}
        for w in left:
            repos.setdefault(w.repo_key, []).append(w.path)
        try:
            _row, data = farside.ask(wt.pc, "ledger", {"repos": repos}, timeout=BEHIND_SEC)
            got = json.loads(data)
        except (Away, Gone, Failed) as e:
            why, away = e.why, isinstance(e, Away)
            break
        new = {w.path: got[w.path] for w in left if w.path in got}
        if not new:
            break
        out |= new
    return {path: out.get(path) or {"why": why, "away": away} for path in rows}
