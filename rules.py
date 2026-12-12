"""규칙 화면 재기(이슈 #20293 판 1) — 세션에 실리는 규칙 파일을 읽어 글자 수·끊긴 링크·안 실리는 줄을 잰다.

무엇을 재나(설계 4·4.1):
- 글자 수 — `CLAUDE.md` 꼴 규칙 파일과 팀 규칙은 코드포인트 수(`len(str)`, `wc -m` 과 같다), 메모리 목차
  (`MEMORY.md`)는 UTF-16 길이(`u16`)다. Claude Code 가 목차를 UTF-16 으로 잘라 싣기 때문이다.
- 상한 — 규칙 파일은 설정 `rules.claude_md_limit`, 팀 규칙은 `TEAM_LIMIT`, 메모리 목차는 `MEMORY_LIMIT` 와
  `MEMORY_LINES`. 뒤의 셋은 외부 계약이라 설정이 아니라 상수다. 기준(고칠 것·살필 것)은 `judge` 하나가 정한다.
- 끊긴 링크 — 규칙 글 안의 md 링크와 줄머리 `@` 불러오기 가운데 가리키는 파일이 없는 것(`links`).
- 안 실리는 줄 — 메모리 목차가 줄 한도나 길이 한도를 넘어 세션에 안 실리는 줄(`lost_lines`).

읽기만 한다 — 파일을 바꾸지 않고 DB 에도 쓰지 않는다(설정 읽기만). 앞 절의 함수는 모두 순수 함수다(`links` 만
대상이 있는지 파일 체계를 본다). 가운데 절(`Ctx`)은 파일 사실 — 주인 저장소·바뀐 때·git — 을 잰다. 끝 절은 겹(실리는
자리)을 세우고 문제 여섯 종류를 뽑는다(`measure`), 화면은 `cached` 로 캐시를 거쳐 받는다.

다시 안 읽기(설계 4.1, 결정 R2) — 글에서 나온 값은 (실경로, mtime_ns, 크기)로, 커밋 시각은 (저장소 뿌리, HEAD)로 모듈에
기억한다(잠금 하나, `forget()` 이 비운다). `git status`(커밋 안 됨)는 기억하지 않고 한 번 재기(`Ctx`)마다 다시 돈다. 시험은 라이브 `~/.claude`·배포 자리를 읽지 않는다 — 루트 conftest 가 env 둘
(`WATCHDOG_RULES_HOME`·`WATCHDOG_RULES_DEPLOY`)을 없는 임시 경로로 돌린다(작업 5).
"""
import datetime
import os
import re
import subprocess
import threading
import time
import urllib.parse

import cache
import claudedirs
import config
import defaults
import scope
import slashcmds

TEAM_LIMIT = 8000          # 팀 규칙 글자 상한 — 외부 계약
MEMORY_LIMIT = 25000       # 메모리 목차 읽기 한도(UTF-16)
MEMORY_LINES = 200         # 메모리 목차 줄 한도
VERSION = 2                # 캐시 이름 꼬리 — 결과 꼴을 바꾸면 올린다. 판 2: 줄 rel·src, 문제 target·ratio·dir, 요약 first

# 줄머리(들여쓰기 셋까지) 백틱·물결 셋 이상으로 열고 같은 글자로 닫는다(CommonMark 울타리). 닫지 않은 울타리는 글 끝까지다.
# `\1` 은 연 글자열 그대로라 「````` 로 열고 ```` 로 닫기」(긴 쪽으로 닫는 CommonMark 허용)는 놓친다 — 그 꼴은 규칙 파일에 없다
_FENCE = re.compile(r"^[ ]{0,3}(`{3,}|~{3,})[^\n]*\n.*?(?:^[ ]{0,3}\1[ \t]*$|\Z)", re.S | re.M)
_COMMENT = re.compile(r"<!--.*?-->", re.S)
_INLINE = re.compile(r"`[^`\n]*`")
# 대상 안 괄호 한 겹까지(`a_(b).md`) — 더 깊은 괄호는 쓰지 않는다
_LINK = re.compile(r"\]\(((?:[^()\s]|\([^()\s]*\))+)\)")
_IMPORT = re.compile(r"^@(\S+)", re.M)
_SCHEME = re.compile(r"^[a-z]+:", re.I)


def u16(text):
    """UTF-16 길이 — BMP 밖 글자(이모지 등)는 둘로 센다."""
    return len(text.encode("utf-16-le")) // 2


def _same_newlines(m):
    return "\n" * m.group(0).count("\n")


def strip_code(text):
    """울타리 코드·HTML 주석은 같은 수의 줄바꿈으로, 한 줄 안 인라인 코드는 빈 글로 — 줄 번호가 그대로다."""
    text = _FENCE.sub(_same_newlines, text)
    text = _COMMENT.sub(_same_newlines, text)
    return _INLINE.sub("", text)


def _link_targets(path, text, home):
    """규칙 글의 링크 대상 → `[(적힌 글(앵커 뗀 것), 편 절대경로, 줄 번호)]` — 파일 체계를 보지 않는다(`links` 와 `Ctx.row` 가 함께 쓴다)."""
    base = os.path.dirname(path)
    out = []
    body = strip_code(text.replace("\r\n", "\n"))
    for n, line in enumerate(body.split("\n"), 1):
        found = [(m, True) for m in _LINK.finditer(line)] + [(m, False) for m in _IMPORT.finditer(line)]
        for m, is_link in found:
            t = m.group(1).split("#")[0]
            if not t or _SCHEME.match(t) or t.startswith("<"):
                continue
            if is_link and (t.startswith("/") or ("/" not in t and "." not in t)):
                continue            # 사이트 주소(`/issues/5`), 경로꼴이 아닌 낱말(`[답하기](터미널)`)
            if not is_link and "/" not in t and not t.endswith(".md"):
                continue            # `@사람` 같은 글
            if t.startswith("~"):
                p = os.path.normpath(home + urllib.parse.unquote(t[1:]))
            else:
                p = os.path.normpath(os.path.join(base, urllib.parse.unquote(t)))
            out.append((t, p, n))
    return out


def _check_links(cands):
    """`_link_targets` 의 결과 → (대상 목록, 끊긴 것). 같은 줄의 같은 대상은 한 번만 센다(문제 id 가 겹치지 않게).
    있는지는 부를 때마다 본다 — 대상은 규칙 글이 안 바뀌어도 생기고 없어진다."""
    seen, broken = set(), []
    for t, p, n in cands:
        if (n, t) not in seen and not os.path.exists(p):
            broken.append({"target": t, "line": n})
        seen.add((n, t))
    return [p for _t, p, _n in cands], broken


def links(path, text, home):
    """규칙 글의 링크 대상 → (대상 절대경로 목록, 끊긴 것 `[{"target", "line"}]`).

    대상은 링크를 쓴 파일 자리(`path` 의 디렉터리) 기준으로 글자 그대로 편다 — 심링크를 풀지 않는다(풀면 심링크
    너머 자리 기준이 되어 거짓 경보가 난다, 설계 4절). `~` 는 `home` 기준이다(시험의 가짜 홈). 끊긴 것의
    `target` 은 적힌 글(앵커 뗀 것)이다."""
    return _check_links(_link_targets(path, text, home))


def _pieces(text):
    """줄 조각 — `"\n"` 으로 가르고, 끝 줄바꿈 뒤의 빈 조각은 줄로 세지 않는다(`links` 와 같은 줄 번호)."""
    out = text.split("\n")
    if out and out[-1] == "":
        out.pop()
    return out


def line_count(text):
    """줄 수 — `lost_lines` 가 줄 번호를 매기는 대로 센다(결정 R14)."""
    return len(_pieces(text))


def lost_lines(text):
    """메모리 목차에서 세션에 안 실리는 줄 `[{"line", "partial", "text"}]` — 넘지 않으면 `[]`.

    시작 줄은 201번째 줄과 UTF-16 누적이 `MEMORY_LIMIT` 를 처음 넘는 줄 가운데 앞선 것이고, 그 줄부터 끝까지
    낸다. `partial` 은 시작 줄이 길이로 정해졌고 그 앞까지가 한도 안일 때(줄 가운데서 잘린다) 그 한 줄만 참이다.
    `text` 는 줄바꿈을 뗀 앞 80자. 줄은 `"\n"` 으로만 가른다 — `links` 와 같은 줄 번호다(`_pieces`, 결정 R13).
    누적에는 줄바꿈 글자도 든다."""
    acc, out = 0, []
    pieces = _pieces(text)
    for i, line in enumerate(pieces, 1):
        n = u16(line) + (1 if i < len(pieces) or text.endswith("\n") else 0)     # 줄바꿈도 한 글자다
        if not out:
            if i > MEMORY_LINES:
                partial = False
            elif acc + n > MEMORY_LIMIT:
                partial = acc < MEMORY_LIMIT
            else:
                acc += n
                continue
        else:
            partial = False
        out.append({"line": i, "partial": partial, "text": line.rstrip("\r")[:80]})
    return out


def judge(chars, limit, unit, lim, lines=None):
    """한 줄의 상태 `"fix"`(고칠 것)·`"look"`(살필 것)·`"ok"`.

    - `unit == "cp"`(규칙 파일·팀 규칙): `chars > limit` 이면 고칠 것, `chars >= limit × near/100` 이면 살필 것.
    - `unit == "u16"`(메모리 목차): `lines > MEMORY_LINES` 또는 `chars > limit` 이면 고칠 것,
      `chars > limit × target/100` 이면 살필 것. `lines` 를 안 주면 줄 수는 보지 않는다.
    - `limit` 이 None(상한 없는 줄)이면 늘 기준 안. `lim` 은 `limits` 의 결과(% 는 정수)."""
    if unit == "u16" and lines is not None and lines > MEMORY_LINES:
        return "fix"
    if limit is None:
        return "ok"
    if chars > limit:
        return "fix"
    if unit == "u16":
        return "look" if chars * 100 > limit * lim["target"] else "ok"
    return "look" if chars * 100 >= limit * lim["near"] else "ok"


def limits(conn):
    """재기 기준 설정 셋 — `{"limit": 규칙 파일 상한, "near": 가까움 %, "target": 메모리 목차 목표 %}`."""
    return {"limit": defaults.get(conn, "rules.claude_md_limit"),
            "near": defaults.get(conn, "rules.near_ratio"),
            "target": defaults.get(conn, "rules.memory_index_target")}


# ── 파일 사실(주인·바뀐 때·git) ─────────────────────────────────────────────

GIT_TIMEOUT_S = 20

_LOCK = threading.Lock()
_FILES = {}     # 실경로 → ((mtime_ns, 크기), 글에서 나온 값)
_CANDS = {}     # (실린 자리, 홈) → ((실경로, mtime_ns, 크기), 링크 대상 후보)
_TIMES = {}     # 저장소 뿌리 → (HEAD, {상대 경로: 커밋 시각 | ""}) — 키의 뜻은 (뿌리, HEAD, 상대 경로), 뿌리마다 최신 HEAD 하나


def forget():
    """파일·git 기억을 비운다 — 「새로 재기」가 부른다."""
    with _LOCK:
        _FILES.clear()
        _CANDS.clear()
        _TIMES.clear()


def tilde(path, home):
    """`home` 으로 시작하면 `~` 꼴."""
    if path == home:
        return "~"
    if home and path.startswith(home.rstrip("/") + "/"):
        return "~" + path[len(home.rstrip("/")):]
    return path


def registry():
    """등록 저장소 → `{키: {"name", "path"(펼친 절대경로), "base"}}` — `config.MERGE_REPOS` 등록 순."""
    out = {}
    for key, spec in config.MERGE_REPOS.items():
        out[key] = {"name": scope.name(key), "path": os.path.abspath(os.path.expanduser(spec.get("path") or "")),
                    "base": spec.get("base") or "main"}
    return out


def _run_git(root, *args):
    """`git -C <root> …` → (성공, 표준 출력, 실패 까닭 한 줄). 시간 넘김·실행 못 함도 실패로 접는다."""
    try:
        p = subprocess.run(["git", "--no-optional-locks", "-C", root, *args], capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=GIT_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        return False, "", f"{GIT_TIMEOUT_S}초 안에 끝나지 않았다"
    except OSError as e:
        return False, "", e.strerror or str(e)
    if p.returncode != 0:
        lines = [x for x in p.stderr.splitlines() if x.strip()]
        return False, p.stdout, lines[0].strip() if lines else f"rc={p.returncode}"
    return True, p.stdout, ""


def _status_names(out):
    """`git status --porcelain -z` → 바뀐 이름 집합. 이름은 레코드 4번째 글자부터, 이름 바뀜(`R`·`C`)은 다음 레코드가
    옛 이름이라 건너뛴다."""
    names, recs, i = set(), out.split("\0"), 0
    while i < len(recs):
        rec = recs[i]
        i += 1
        if len(rec) < 4:
            continue
        names.add(rec[3:])
        if "R" in rec[:2] or "C" in rec[:2]:
            i += 1
    return names


def _mtime(real):
    try:
        return time.strftime("%Y-%m-%dT%H:%M", time.localtime(os.stat(real).st_mtime))
    except OSError:
        return None


def _text_facts(text):
    """글에서 나온 값 — 두 단위의 글자 수, 줄 수, 메모리 목차의 안 실리는 줄."""
    return {"cp": len(text), "u16": u16(text), "lines": line_count(text), "lost": lost_lines(text)}


class Ctx:
    """한 번 재기의 문맥 — `home`, `cfg`(= `home/.claude`), `reg`(`registry`), `lim`(`limits`).

    저장소마다의 git 사실(HEAD·추적 파일·커밋 안 된 파일)과 폴더마다의 git 뿌리는 이 문맥 안에서만 기억한다 —
    다음 재기는 `git status` 를 다시 돈다. 글과 커밋 시각은 모듈 기억(`forget`)을 쓴다."""

    def __init__(self, home, reg, lim):
        self.home = home
        self.cfg = os.path.join(home, ".claude")
        self.reg = reg
        self.lim = lim
        self._tops = {}         # 폴더 → git 뿌리 실경로 | None
        self._facts = {}        # 키 → git_facts
        self._log_failed = set()    # (뿌리, 상대 경로) — 커밋 시각 조회가 실패한 것, 이 재기에서는 다시 묻지 않는다
        self._by_real = {}      # 등록 경로 실경로 → 키(등록 순 첫 키)
        for key, spec in reg.items():
            self._by_real.setdefault(os.path.realpath(spec["path"]), key)

    def owner_of(self, path):
        """`(키, 실경로, 키 저장소 안 상대 경로)` — 실경로 폴더의 git 뿌리가 등록 경로(실경로)와 같은 키. 없으면 `(None, 실경로, None)`."""
        real = os.path.realpath(path)
        folder = os.path.dirname(real)
        if folder not in self._tops:
            ok, out, _e = _run_git(folder, "rev-parse", "--show-toplevel")
            self._tops[folder] = os.path.realpath(out.strip()) if ok and out.strip() else None
        top = self._tops[folder]
        key = self._by_real.get(top) if top else None
        return (key, real, os.path.relpath(real, top)) if key else (None, real, None)

    def git_facts(self, key):
        """`{"ok", "err", "head", "tracked": [rel…], "dirty": set[rel]}` — 저장소마다 한 번. 셋 중 하나라도 실패면 `ok=False` 와 까닭 한 줄."""
        if key in self._facts:
            return self._facts[key]
        spec = self.reg.get(key)
        f = {"ok": False, "err": "등록된 폴더 없음", "head": "", "tracked": [], "dirty": set()}
        if spec:
            root = spec["path"]
            ok1, head, e1 = _run_git(root, "rev-parse", "HEAD")
            ok2, files, e2 = _run_git(root, "ls-files", "-z") if ok1 else (False, "", "")
            ok3, st, e3 = _run_git(root, "status", "--porcelain", "-z", "--untracked-files=no") if ok2 else (False, "", "")
            if ok1 and ok2 and ok3:
                f = {"ok": True, "err": "", "head": head.strip(), "tracked": [x for x in files.split("\0") if x],
                     "dirty": _status_names(st)}
            else:
                f["err"] = e1 or e2 or e3
        self._facts[key] = f
        return f

    def _commit_time(self, key, rel):
        """마지막 커밋 시각(이 PC 시각, 분까지) — 커밋된 적 없으면 `""`, git 이 실패하면 None.

        파일 하나씩 `git log -1` 이다(결정 R15) — 이력 전체를 훑는 묶음 log 는 커밋 1만 건대 저장소에서 한 번에 7초가
        걸렸다. (뿌리, HEAD, 상대 경로)로 모듈에 기억하고, 실패는 기억하지 않되 이 재기 안에서는 한 번만 묻는다."""
        root, head = self.reg[key]["path"], self.git_facts(key)["head"]
        with _LOCK:
            have = _TIMES.get(root)
            if have and have[0] == head and rel in have[1]:
                return have[1][rel]
        if (root, rel) in self._log_failed:
            return None
        ok, out, _e = _run_git(root, "--literal-pathspecs", "log", "-1", "--format=%cI", "--", rel)
        if not ok:
            self._log_failed.add((root, rel))
            return None
        raw = out.strip()
        try:
            at = datetime.datetime.fromisoformat(raw).astimezone().strftime("%Y-%m-%dT%H:%M") if raw else ""
        except ValueError:
            at = raw[:16]           # 모르는 꼴 — 예전처럼 앞 16자
        with _LOCK:
            have = _TIMES.get(root)
            if not have or have[0] != head:
                have = _TIMES[root] = (head, {})
            have[1][rel] = at
        return at

    def changed(self, key, rel, real):
        """`(바뀐 때 ISO 분까지, 커밋 안 됨)` — 주인이 있고 깨끗하면 마지막 커밋 시각. 커밋 안 됨(바뀌었거나 커밋된 적
        없다)이면 파일 mtime 과 참, git 밖(주인 없음·git 실패·커밋 시각 조회 실패)이면 mtime 과 거짓 — 모르는 것을
        「커밋 안 됨」으로 적지 않는다."""
        if key is None or not self.git_facts(key)["ok"]:
            return _mtime(real), False
        if rel in self.git_facts(key)["dirty"]:
            return _mtime(real), True
        at = self._commit_time(key, rel)
        if at is None:
            return _mtime(real), False
        return (at, False) if at else (_mtime(real), True)

    def _read(self, real):
        """글에서 나온 값과 글 서명 — 안 바뀐 파일(같은 mtime_ns·크기)은 다시 열지 않는다. 못 열면 `OSError`."""
        st = os.stat(real)
        sig = (st.st_mtime_ns, st.st_size)
        with _LOCK:
            have = _FILES.get(real)
            if have and have[0] == sig:
                return sig, have[1], None
        with open(real, encoding="utf-8", errors="replace") as fh:
            text = fh.read()
        facts = _text_facts(text)
        with _LOCK:
            _FILES[real] = (sig, facts)
        return sig, facts, text

    def _targets(self, path, real, sig, text):
        """링크 대상 후보 — (실린 자리, 홈)마다 글 서명이 같으면 기억한 것. 있는지는 부를 때마다 본다."""
        mark = (real,) + sig
        with _LOCK:
            have = _CANDS.get((path, self.home))
            if have and have[0] == mark:
                return have[1]
        if text is None:
            with open(real, encoding="utf-8", errors="replace") as fh:
                text = fh.read()
        cands = _link_targets(path, text, self.home)
        with _LOCK:
            _CANDS[(path, self.home)] = (mark, cands)
        return cands

    def row(self, path, kind, name, limit, unit, *, measure_links=True):
        """자료 꼴의 「줄」 하나와 링크 대상 목록. 못 읽은 파일은 `error` 를 단 기준 안 줄이다(그 저장소 재기를 죽이지 않는다)."""
        key, real, rel = self.owner_of(path)
        spec = self.reg.get(key) if key else None
        r = {"path": tilde(path, self.home), "real": tilde(real, self.home) if real != path else None,
             "name": name, "kind": kind, "chars": 0, "unit": unit, "limit": limit, "pct": None, "st": "ok",
             "lines": 0 if unit == "u16" else None, "changed": None, "dirty": False,
             "owner": key, "owner_name": spec["name"] if spec else "등록 밖 저장소",
             "code": f"/code/{key}/{spec['base']}/blob/{urllib.parse.quote(rel)}" if spec else None,
             "tag": None, "same": False, "broken": [], "lost": [], "error": None,
             "rel": rel, "src": None}
        targets = []
        try:
            sig, facts, text = self._read(real)
            if measure_links:
                targets, r["broken"] = _check_links(self._targets(path, real, sig, text))
        except OSError as e:
            r["error"] = f"읽지 못했다 — {e.strerror or e}"        # 바뀐 때도 모른다(끊긴 심링크가 「커밋 안 됨」이 되지 않게)
            return r, []
        r["chars"] = facts[unit]
        if unit == "u16":
            r["lines"], r["lost"] = facts["lines"], facts["lost"]
        if limit:
            r["pct"] = r["chars"] * 100 // limit
        r["st"] = judge(r["chars"], limit, unit, self.lim, lines=r["lines"] if unit == "u16" else None)
        r["changed"], r["dirty"] = self.changed(key, rel, real)
        return r, targets



# ── 겹·문제·재기(작업 5) ───────────────────────────────────────────────────

TTL_S = 600                 # 캐시 신선 판정 — 넘으면 낡은 값을 바로 내고 뒤에서 다시 잰다(SWR)
TEAM_RULES = "claude-plugin/rules/team-rules.md"    # 팀 규칙 — 관제소 저장소 원문과 배포 자리의 상대 경로
_ST_ORDER = {"fix": 0, "look": 1, "ok": 2}
_KIND_ORDER = ("memidx", "over", "link", "drift", "missing", "near", "memnear", "orphan")
_MEM_INDEXES = ("MEMORY.md", "MEMORY-archive.md")


def paths():
    """`{"home", "deploy"}` — 홈은 `$WATCHDOG_RULES_HOME` 또는 `~`, 배포 자리는 `$WATCHDOG_RULES_DEPLOY` 또는 `config.DEPLOY_DIR`
    (빈 값이면 `""`). 부를 때마다 읽는다 — 시험이 env 로 돌린다(루트 conftest)."""
    deploy = os.environ.get("WATCHDOG_RULES_DEPLOY") or (os.path.expanduser(config.DEPLOY_DIR) if config.DEPLOY_DIR else "")
    return {"home": os.environ.get("WATCHDOG_RULES_HOME") or os.path.expanduser("~"), "deploy": deploy}


def _layer(lid, title, when, rows=None, **extra):
    return {"id": lid, "title": title, "when": when, "rows": rows or [], "note": None, **extra}


def _part(key, name):
    return {"key": key, "name": name, "layers": [], "problems": [], "fix": 0, "look": 0, "error": None}


def _memdir(d, home):
    """메모리 폴더 → `{"dir", "files", "orphans"}`. 이름만 본다 — 메모리 파일 본문은 열지 않고, 두 목차(`MEMORY.md`·
    `MEMORY-archive.md`) 본문을 이어 붙인 글에 이름이 글자로 없으면 목차 밖이다."""
    try:
        names = sorted(n for n in os.listdir(d) if n.endswith(".md") and n not in _MEM_INDEXES)
    except OSError:
        names = []
    index = ""
    for n in _MEM_INDEXES:
        try:
            with open(os.path.join(d, n), encoding="utf-8", errors="replace") as fh:
                index += fh.read() + "\n"
        except OSError:
            pass
    return {"dir": tilde(d, home), "files": len(names),
            "orphans": [n for n in names if not re.search(r"(?<![\w.-])" + re.escape(n) + r"(?![\w.-])", index)]}


def _real(path):
    return os.path.realpath(path)


def _reals(layers, home):
    """겹들에 이미 선 줄의 실경로 집합 — 줄 `path` 는 `~` 꼴이라 `home` 으로 편다."""
    return {_real(home + r["path"][1:] if r["path"].startswith("~/") else r["path"]) for L in layers for r in L["rows"]}


def _linked(ctx, targets, skip):
    """링크 대상 가운데 있는 `.md` 한 단 → 연결 문서 줄. `skip` 은 이미 선 실경로 집합(넣으면서 늘린다)."""
    rows = []
    for t in targets:
        if not t.endswith(".md") or not os.path.isfile(t) or _real(t) in skip:
            continue
        skip.add(_real(t))
        key, _r, rel = ctx.owner_of(t)
        r, _t = ctx.row(t, "linked", rel if key else tilde(t, ctx.home), None, "cp")
        rows.append(r)
    return rows


def _team_layer(ctx, deploy):
    """관제소 팀 규칙 — 배포 자리 사본이 있으면 그것을, 없으면 관제소 저장소 작업 트리의 원문을 잰다. 주인·원문 링크는 실경로가
    아니라 `config.SELF_REPO` 로 고정한다(설계 3절). 배포본은 저장소 `<base>` 의 원문과 글을 맞댄다."""
    key, prefix = config.SELF_REPO
    spec = ctx.reg.get(key) if key else None
    rel = f"{prefix}/{TEAM_RULES}" if prefix else TEAM_RULES
    dep = os.path.join(deploy, TEAM_RULES) if deploy else ""
    layer = _layer("team", "관제소 팀 규칙", "매 세션")
    if dep and os.path.isfile(dep):
        path, tag = dep, None
    elif spec:
        path, tag = os.path.join(spec["path"], rel), "배포 자리를 모른다"
    else:
        return layer
    r, _t = ctx.row(path, "team", os.path.basename(TEAM_RULES), TEAM_LIMIT, "cp")      # 링크는 읽은 자리(배포본) 기준
    r["owner"] = key if spec else None
    r["src"] = tilde(os.path.join(spec["path"], rel), ctx.home) if spec else None      # 맡기기 표지 — 배포본이 아니라 원문
    r["rel"] = rel if spec else None            # 배포본은 저장소 밖이라 owner_of 가 None 을 준다 — 원문 상대 경로로
    r["owner_name"] = spec["name"] if spec else "등록 밖 저장소"
    r["code"] = f"/code/{key}/{spec['base']}/blob/{urllib.parse.quote(rel)}" if spec else None
    if tag is None:
        tag = "원문을 못 읽었다"
        if spec and r["error"] is None:
            ok, src, _e = _run_git(spec["path"], "show", f"{spec['base']}:{rel}")
            try:
                with open(dep, encoding="utf-8", errors="replace") as fh:
                    here = fh.read()
            except OSError:
                ok = False
            if ok:
                tag = "배포본과 같다" if src == here else "배포본과 다르다"
    r["tag"] = tag
    layer["rows"].append(r)
    return layer


def _common(ctx, deploy):
    """공통 몫 — 글로벌(`CLAUDE.md`·전역 메모리 목차), 관제소 팀 규칙, 글로벌 `CLAUDE.md` 의 연결 문서 한 단."""
    part = _part("", "공통")
    g = _layer("global", "글로벌", "매 세션", mem=_memdir(os.path.join(ctx.cfg, "memory-global"), ctx.home))
    targets = []
    main = os.path.join(ctx.cfg, "CLAUDE.md")
    if os.path.lexists(main):
        r, targets = ctx.row(main, "global", "CLAUDE.md", ctx.lim["limit"], "cp")
        g["rows"].append(r)
    gmem = os.path.join(ctx.cfg, "memory-global", "MEMORY.md")
    if os.path.lexists(gmem):
        g["rows"].append(ctx.row(gmem, "gmem", "memory-global/MEMORY.md", MEMORY_LIMIT, "u16")[0])
    team = _team_layer(ctx, deploy)
    skip = _reals((g, team), ctx.home)
    rows = _linked(ctx, targets, skip)
    part["layers"] = [g, team, _layer("linked", "연결 문서", "필요할 때", rows, n=len(rows))]
    _problems(part, ctx.lim, "전역 메모리")
    return part


def _count_md(d):
    try:
        return sum(1 for n in os.listdir(d) if n.endswith(".md") and os.path.isfile(os.path.join(d, n)))
    except OSError:
        return 0


def _skills_layer(ctx, root):
    """스킬·에이전트 — 스킬은 `slashcmds.listing` 의 출처별 수(플러그인은 이름별), 에이전트는 사용자·저장소·켠 플러그인의
    `agents/*.md` 수. 줄은 세우지 않는다."""
    roots = slashcmds.plugin_roots(root, cfg=ctx.cfg, home=ctx.home)
    skills = {"user": 0, "project": 0, "plugin": {name: 0 for name, _p in roots}}
    for it in slashcmds.listing(root, cfg=ctx.cfg, home=ctx.home):
        if it["src"] == "plugin":
            name = it["cmd"].split(":", 1)[0]
            skills["plugin"][name] = skills["plugin"].get(name, 0) + 1
        elif it["src"] in ("user", "project"):
            skills[it["src"]] += 1
    agents = {"user": _count_md(os.path.join(ctx.cfg, "agents")),
              "project": _count_md(os.path.join(root, ".claude", "agents")) if root else 0,
              "plugin": {}}
    for name, p in roots:
        agents["plugin"][name] = agents["plugin"].get(name, 0) + _count_md(os.path.join(p, "agents"))
    return _layer("skills", "스킬·에이전트", "이름·설명은 매 세션, 본문은 부를 때", skills=skills, agents=agents)


def _top_rules(root):
    """저장소 규칙 자리 둘 가운데 있는 것 — `<root>/CLAUDE.md`, `<root>/.claude/CLAUDE.md`."""
    return [p for p in (os.path.join(root, "CLAUDE.md"), os.path.join(root, ".claude", "CLAUDE.md")) if os.path.lexists(p)]


def _repo_bodies(ctx, key):
    """다른 등록 저장소의 저장소 규칙 실경로 → 그 저장소 이름."""
    out = {}
    for k, spec in ctx.reg.items():
        if k == key or not os.path.isdir(spec["path"]):
            continue
        for p in _top_rules(spec["path"]):
            if os.path.exists(p):
                out.setdefault(_real(p), spec["name"])
    return out


def _repo_error(ctx, key):
    spec = ctx.reg.get(key)
    if not spec:
        return {"kind": "nopath", "text": "등록된 폴더 없음"}
    root = spec["path"]
    if not os.path.isdir(root):
        return {"kind": "nopath", "text": f"등록 경로가 없다 — {tilde(root, ctx.home)}"}
    try:
        os.listdir(root)
    except PermissionError:
        return {"kind": "perm", "text": f"읽기 권한이 없다 — {tilde(root, ctx.home)}"}
    except OSError:
        return {"kind": "nopath", "text": f"등록 경로가 없다 — {tilde(root, ctx.home)}"}
    f = ctx.git_facts(key)
    if not f["ok"]:
        return {"kind": "git", "text": f"git 이 실패했다 — {f['err']}"}
    return None


def _repo_part(ctx, key, common):
    """저장소 몫 — 저장소 규칙, 프로젝트 메모리, 하위 폴더 규칙, 연결 문서 한 단, 스킬·에이전트, 머지 게이트(실리는 차례)."""
    part = _part(key, scope.name(key))
    part["error"] = _repo_error(ctx, key)
    if part["error"]:
        return part
    root = ctx.reg[key]["path"]
    glob = os.path.join(ctx.cfg, "CLAUDE.md")
    glob_row = next((r for r in common["layers"][0]["rows"] if r["kind"] == "global"), None)
    top, targets = _layer("repo", "저장소 규칙", "매 세션"), []
    for p in _top_rules(root):
        if glob_row and os.path.exists(glob) and _real(p) == _real(glob):
            r = dict(glob_row, kind="repo", same=True, tag="글로벌과 같은 파일", path=tilde(p, ctx.home), name=os.path.relpath(p, root),
                     real=tilde(_real(p), ctx.home) if _real(p) != p else None)
        else:
            r, t = ctx.row(p, "repo", os.path.relpath(p, root), ctx.lim["limit"], "cp")    # CLAUDE.md · .claude/CLAUDE.md
            targets += t
            if r["owner"] != key:
                r["tag"] = f"본체는 {r['owner_name']}"
        top["rows"].append(r)

    mdir = os.path.join(ctx.cfg, "projects", claudedirs.project_slug(root), "memory")
    mem = _layer("mem", "프로젝트 메모리", "매 세션(앞 200줄 · 25,000자)", mem=None)
    index = os.path.join(mdir, "MEMORY.md")
    if os.path.lexists(index):
        mem["rows"].append(ctx.row(index, "mem", "MEMORY.md", MEMORY_LIMIT, "u16")[0])
        mem["mem"] = _memdir(mdir, ctx.home)
    else:
        mem["note"] = "이 저장소에서 뜬 세션이 교훈을 적으면 생긴다"

    bodies = _repo_bodies(ctx, key)
    subs = []
    for rel in ctx.git_facts(key)["tracked"]:
        if os.path.basename(rel) != "CLAUDE.md" or rel in ("CLAUDE.md", ".claude/CLAUDE.md"):
            continue
        p = os.path.join(root, rel)
        name = f"{os.path.basename(os.path.dirname(rel))}/CLAUDE.md"
        owner = bodies.get(_real(p))
        r, _t = ctx.row(p, "sub", name, ctx.lim["limit"], "cp", measure_links=owner is None)
        if owner:
            r["tag"] = f"{owner} 저장소 규칙 본체"
        subs.append(r)
    subs.sort(key=lambda r: (_ST_ORDER[r["st"]], -r["chars"]))
    sub = _layer("sub", "하위 폴더 규칙", "그 폴더 파일을 다룰 때", subs)

    skip = _reals(common["layers"] + [top, mem, sub], ctx.home)
    rows = _linked(ctx, targets, skip)
    linked = _layer("linked", "연결 문서", "필요할 때", rows, n=len(rows))

    gate = _layer("gate", "머지 게이트", "세션이 아니라 머지 큐가 읽는다")
    toml = os.path.join(root, ".watchdog/repo.toml")
    if os.path.isfile(toml):
        gate["rows"].append(ctx.row(toml, "gate", ".watchdog/repo.toml", None, "cp", measure_links=False)[0])
    part["layers"] = [top, mem, sub, linked, _skills_layer(ctx, root), gate]
    _problems(part, ctx.lim, "프로젝트 메모리", root=tilde(ctx.reg[key]["path"], ctx.home))
    return part


_SAME = object()           # `add` 의 fixpath 를 안 줬다 — `path` 를 쓴다


def _tail(target):
    """링크 대상 뒤 두 마디 — `../nope/x.md` → `nope/x.md`."""
    bits = [b for b in target.split("/") if b]
    return "/".join(bits[-2:])


def _problems(part, lim, where, root=None):
    """몫의 문제 목록과 `fix`·`look` 수를 채운다 — 줄은 `path` 로 한 번만 보고 「글로벌과 같은 파일」 줄은 건너뛴다.
    차례는 고칠 것 먼저, 그 안은 `_KIND_ORDER`(같은 종류는 나온 차례). `root` 는 저장소 몫의 `~` 꼴 뿌리(맡기기 표지 경로)."""
    out, seen, near = [], set(), []

    def add(kind, st, title, sub, path=None, fixpath=_SAME, **extra):
        out.append({"id": extra.pop("id", f"{kind}:{path}"), "kind": kind, "st": st, "title": title, "sub": sub,
                    "path": path, "fixpath": path if fixpath is _SAME else fixpath, **extra})

    for L in part["layers"]:
        for r in L["rows"]:
            if r["same"] or r["path"] in seen:
                continue
            seen.add(r["path"])
            fp = r["src"] if r["kind"] == "team" else r["path"]         # 고칠 파일 — 팀 규칙은 배포본이 아니라 원문
            if r["error"]:
                # 실리는 자리에 있는데 읽지 못하는 파일(끊긴 심링크 등) — 세션에 안 실리니 빠진 규칙이다
                add("missing", "fix", "규칙 파일을 읽지 못한다", f"{r['name']} · {r['error']}", r["path"],
                    fixpath=fp, id=f"unread:{r['path']}")
                continue
            if r["unit"] == "u16" and r["st"] == "fix":
                head = f"{r['lines']}줄 · " if r["lines"] > MEMORY_LINES else ""
                add("memidx", "fix", "메모리 목차가 읽기 한도를 넘었다",
                    f"{head}{r['chars']:,} / {MEMORY_LIMIT:,}자 · 끝 {len(r['lost'])}줄이 안 실린다", r["path"],
                    fixpath=fp, lost=r["lost"])
            elif r["unit"] == "u16" and r["st"] == "look":
                add("memnear", "look", f"메모리 목차가 목표 {lim['target']}%를 넘었다",
                    f"{r['chars']:,} / {MEMORY_LIMIT:,}자 · {r['pct']}%", r["path"],
                    fixpath=fp)
            elif r["unit"] == "cp" and r["limit"] and r["chars"] > r["limit"]:
                add("over", "fix", "규칙 파일이 글자 상한을 넘었다", f"{r['chars']:,} / {r['limit']:,}자 · {r['name']}", r["path"],
                    fixpath=fp)
            elif r["unit"] == "cp" and r["st"] == "look":
                near.append(r)
            for b in r["broken"]:
                add("link", "fix", "규칙의 링크가 없는 파일을 가리킨다", f"{b['line']}행 · {_tail(b['target'])} · {r['name']}",
                    r["path"], fixpath=fp, id=f"link:{r['path']}:{b['line']}:{b['target']}", line=b["line"],
                    target=b["target"])
            if r["kind"] == "team" and r["tag"] == "배포본과 다르다":
                add("drift", "look", "팀 규칙 배포본이 저장소 원문과 다르다", r["name"], r["path"], fixpath=fp, id="drift")
    if part["key"]:
        top = next(L for L in part["layers"] if L["id"] == "repo")
        if not top["rows"]:
            n = len(next(L for L in part["layers"] if L["id"] == "sub")["rows"])
            add("missing", "look", "저장소 규칙 파일이 없다", f"하위 폴더 규칙 {n}개만 있다" if n else "규칙 파일이 하나도 없다",
                id="missing", fixpath=f"{root}/CLAUDE.md" if root else None)
    if near:
        near.sort(key=lambda r: (-r["pct"], -r["chars"]))
        sub = " · ".join(f"{r['name']} {r['pct']}%" for r in near[:3]) + (f" 외 {len(near) - 3}개" if len(near) > 3 else "")
        add("near", "look", f"상한 {lim['near']}% 이상 {len(near)}개 파일", sub, id=f"near:{part['key'] or 'common'}",
            paths=[r["path"] for r in near], fixpath=None, ratio=lim["near"])
    for L in part["layers"]:
        m = L.get("mem")
        if m and m["orphans"]:
            n = len(m["orphans"])
            add("orphan", "look", f"목차에 없는 메모리 {n}개", f"{where} {n} / {m['files']}개", id=f"orphan:{m['dir']}",
                orphans=m["orphans"], where=where, fixpath=m["dir"], dir=m["dir"])
    out.sort(key=lambda p: (_ST_ORDER[p["st"]], _KIND_ORDER.index(p["kind"])))
    seen_ids = {}
    for p in out:                   # 같은 id 는 `~2`·`~3` 으로 — 화면 키가 겹치지 않게
        n = seen_ids.get(p["id"], 0) + 1
        seen_ids[p["id"]] = n
        if n > 1:
            p["id"] = f"{p['id']}~{n}"
    part["problems"] = out
    part["fix"] = sum(1 for p in out if p["st"] == "fix")
    part["look"] = len(out) - part["fix"]


def _summary(part):
    """「전체」 한 줄 — 저장소 몫의 수와 바뀐 때(「글로벌과 같은 파일」 줄은 공통 몫이라 뺀다)."""
    times = [r["changed"] for L in part["layers"] for r in L["rows"] if r["changed"] and not r["same"]]
    first = next(({"title": p["title"], "kind": p["kind"]} for p in part.get("problems") or () if p["st"] == "fix"), None)
    return {"key": part["key"], "name": part["name"], "fix": part["fix"], "look": part["look"],
            "first": first, "changed": max(times) if times else None, "error": part["error"]}


def measure(scope_key, *, lim=None):
    """자료 꼴의 「결과」 — 범위 키(등록 키 · None 전체 · 「저장소 없음」·「안 정함」)마다 공통 몫과 저장소 몫을 잰다.

    한 번 부를 때마다 새 문맥(`Ctx`)이라 `git status` 는 늘 새로 돈다(결정 R2). `lim` 이 None 이면 설정에서 읽는다."""
    import repos
    if lim is None:
        import tracker
        conn = tracker.connect()
        try:
            lim = limits(conn)
        finally:
            conn.close()
    p = paths()
    ctx = Ctx(p["home"], registry(), lim)
    common = _common(ctx, p["deploy"])
    out = {"at": datetime.datetime.now().strftime("%Y-%m-%dT%H:%M"), "scope": scope_key, "common": common,
           "repo": None, "repos": None, "skills": None}
    if scope_key is None:
        out["repos"] = [_summary(_repo_part(ctx, key, common)) for key in ctx.reg]
    elif scope_key in (repos.NO_REPO, ""):
        out["skills"] = _skills_layer(ctx, None)
    else:
        out["repo"] = _repo_part(ctx, scope_key, common)
    return out


def cache_name(scope_key, lim):
    """캐시 이름 — 범위 낱말과 재기 기준 셋이 든다(기준을 바꾸면 다른 이름). 낱말이 없는 키는 `ValueError`(결정 R9)."""
    word = scope.word_of(scope_key)
    if word is None:
        raise ValueError(f"범위 낱말이 없는 키: {scope_key!r}")
    return f"rules-v{VERSION}-{word}-{lim['limit']}-{lim['near']}-{lim['target']}"


def cached(scope_key, *, fresh=False):
    """`(결과, age, err, refreshing)` — `cache.cached` 그대로. 캐시가 아예 없는 첫 방문만 기다려 재고, 그 뒤로는 낡은 값을
    바로 내고 뒤에서 다시 잰다(SWR). `fresh`(「새로 재기」)는 파일·git 기억을 비우고 기다려 잰다."""
    import tracker
    conn = tracker.connect()
    try:
        lim = limits(conn)
    finally:
        conn.close()
    name = cache_name(scope_key, lim)

    def fetch():
        return measure(scope_key, lim=lim)
    if fresh:
        forget()
        return cache.cached(name, fetch, fresh=True, ttl=TTL_S)
    return cache.cached(name, fetch, ttl=TTL_S)
