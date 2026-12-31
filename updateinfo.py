"""이 관제소의 버전·최신 버전·업데이트 기록 읽기와 판정(이슈 #20310, 설계서 `specs/2026-12-11-20253-pan4-update.md` 3·4절).

`deploymark` 처럼 읽기와 판정만 한다 — 그리기는 화면(`/update`, 상태 표시줄 「버전」 칸) 몫이다.

**갈래는 배포 자리 하나(`deploymark.deploy_dir()`)에서 가른다**(판단 49) — `config.WD_DIR` 로 가르면 메인 체크아웃에서 도는
작성자 CLI 가 두 파일을 다 못 찾는다.

- (A) 작성자 관제소 `author` — 배포 자리에 `release.json` 이 없고 `DEPLOYED_FROM` 이 있다. 이 관제소 = 배포 표의 sha·시각·dirty,
  최신 = 머지 저장소 main HEAD(망에 닿지 않는다). 「배포 전 n건」은 `/merge` 알약과 같은 함수(`merge_queue.deploy_probe`)로 센다.
- (B) 공개 설치 `public` — 배포 자리에 `release.json` 이 있다. 이 관제소 = 그 파일의 번호·발행 날짜·원본, 최신 = 확인(`check_now`)이
  `<상태 폴더>/update/check.json` 에 남긴 값.
- (C) 팀 연결 — 사이트 설정 `[team] url` 이 있다. 위 둘과 겹치는 축이다.
- 팀 갈래 `channel == "team"` — (B) 가운데 설치 기록의 갈래(`installrec.channel`)가 `team` 인 것이다(이슈 #20574). 여기서만 최신이
  팀 서버가 말한 **팀 버전**이고, 공개 저장소에 더 새 발행이 있어도 말하지 않는다. 묻기와 견주기는 `teamtake`, 어느 장면인지는
  `team_case` 하나가 정한다(화면·띠·상태 표시줄이 함께 쓴다).
- 버전 모름 `unknown` — 둘 다 없다.

**망에 닿는 곳은 `check_now` 하나다**(3.2) — 공개 클론(`install.json` `src`)에서 `git fetch --tags --quiet origin` 을 20초 안에.
(A)·모름 갈래에서는 망에 닿지 않는다. 화면과 상태 표시줄은 `check.json` 만 읽는다. 저절로 확인은 핵심 tick 일 `update_check`
(`tick_check`)이 설정 `update.auto_check`·`update.check_every` 를 따라 한다 — 끄면 저절로 닿는 것은
저절로 깔기(`autoupdate`, 이슈 #20877)가 켜진 시간대의 확인뿐이다.
팀 갈래의 확인은 공개 저장소에 앞서 팀 서버에 한 번 묻는다.
「지금 업데이트」가 (B)에서 끝나면 실행기가 `note_installed` 로 `check.json` 을 받은 번호 이상으로 고쳐 쓴다(망 없이 로컬 태그, 이슈 #20428).

`tracker`·`defaults`·`merge_queue`·`links`·`teamapi` 는 함수 안에서 싣는다(tick 프로세스가 화면 모듈을 끌어오지 않게).
"""
import datetime as _dt
import fcntl
import json
import os
import re
import subprocess
import sys
import time

import config
import deploymark
import sitecfg
import teamrange
import wdhome

AUTHOR, PUBLIC, UNKNOWN = "author", "public", "unknown"
TEAM = "team"                 # `channel` 의 값 — 공개 설치의 갈래는 `team` 아니면 `public` 이다(`installrec`)
RELEASE_FILE = "release.json"
NOTES_FILE = "release-notes.json"

# 코드 상수(설계서 6절 — 안전 막이·외부 계약이라 설정으로 빼지 않는다)
CHECK_FLOOR_MIN = 10          # 확인 간격의 바닥 — 공개 저장소를 두드리지 않는다(`update.check_every` 받는 값의 아래 끝)
CHECK_CEIL_MIN = 1440         # 확인 간격의 위 끝(하루)
SCREEN_REASK_S = 600          # 화면을 열 때 마지막 확인이 이 안이면 다시 묻지 않는다
FETCH_TIMEOUT_S = 20          # fetch 시간 제한
PUBLISH_WINDOW = 30           # 발행 기록 창(최근 30 발행)
GIT_TIMEOUT_S = 10            # 로컬 git 읽기 시간 제한
LOCK_WAIT_S = 60              # 업데이트가 도는 중인 다른 확인을 기다리는 위 끝(`check_now(wait=True)`)

_TAG_RE = re.compile(r"r([0-9]{1,9})")
_SRC_RE = re.compile(r"watchdog ([0-9a-f]{7,64})")
_SHORT = 8


# ── 자리 ────────────────────────────────────────────────────────────────

def state_dir():
    """`<상태 폴더>/update` — 부를 때마다 `WATCHDOG_HOME` 을 읽는다(이름 있는 벌, 시험)."""
    return wdhome.path("update")


def check_path():
    return os.path.join(state_dir(), "check.json")


def install_src():
    """공개 클론 자리 — `<상태 폴더>/install.json` 의 `src`(`bin/install` 9단계가 쓴다). 없거나 깨졌으면 ""."""
    try:
        with open(wdhome.path("install.json"), encoding="utf-8") as f:
            src = json.load(f).get("src")
    except (OSError, ValueError, AttributeError):
        return ""
    return os.path.expanduser(src) if isinstance(src, str) and src else ""


def publish_dir():
    """발행 클론 자리 — site `[publish] repo_dir`(`bin/publish` `--repo-dir` 기본값). 없으면 ""."""
    v = sitecfg.get("publish.repo_dir")
    return os.path.expanduser(v) if isinstance(v, str) and v else ""


def repo_key():
    """관제소가 든 머지 저장소 키 — `config.SELF_REPO`(글자를 코드에 박지 않는다), 못 쟀으면 `watchdog`."""
    try:
        key = config.SELF_REPO[0]
    except Exception:  # noqa: BLE001 — 재는 길의 어떤 실패든 기본 키로
        key = ""
    return key or "watchdog"


def repo_path():
    return (config.merge_repo(repo_key()) or {}).get("path", "")


def team_url():
    """팀 서버 주소 — 없으면 ""(`teamapi.url`)."""
    try:
        import teamapi
        return teamapi.url()
    except Exception:  # noqa: BLE001
        return ""


# ── 갈래 ────────────────────────────────────────────────────────────────

def branch(dst=None):
    """`{"kind": author|public|unknown, "team": bool, "deploy_dir": 배포 자리, "channel": team|public|""}` — 3.1 표.
    `channel` 은 공개 설치가 어느 최신을 따르나이고(기록이 없으면 `public`), 작성자·모름은 ""다."""
    dst = deploymark.deploy_dir() if dst is None else dst
    if dst and os.path.isfile(os.path.join(dst, RELEASE_FILE)):
        kind = PUBLIC
    elif dst and os.path.isfile(os.path.join(dst, deploymark.FILE)):
        kind = AUTHOR
    else:
        kind = UNKNOWN
    channel = ""
    if kind == PUBLIC:
        import installrec
        channel = TEAM if installrec.channel() == installrec.TEAM else PUBLIC
    return {"kind": kind, "team": bool(team_url()), "deploy_dir": dst, "channel": channel}


def read_release(dst):
    """배포 자리 `release.json` → `{"number", "compat", "source", "published"}`, 없거나 깨졌으면 None.
    번호가 0 이상의 정수가 아니면 깨진 것이다(`release.number` 와 같은 잣대)."""
    try:
        with open(os.path.join(dst, RELEASE_FILE), encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError, TypeError):
        return None
    if not isinstance(d, dict):
        return None
    n = d.get("number")
    if isinstance(n, bool) or not isinstance(n, int) or n < 0:
        return None
    src = d.get("source") if isinstance(d.get("source"), str) else ""
    return {"number": n, "compat": d.get("compat") if isinstance(d.get("compat"), int) else None,
            "source": src, "published": d.get("published") if isinstance(d.get("published"), str) else ""}


# ── git ────────────────────────────────────────────────────────────────

def _git_env():
    env = {k: v for k, v in os.environ.items() if k not in config._GIT_LOCATION_ENV}
    env["GIT_TERMINAL_PROMPT"] = "0"          # 사람이 없는 자리 — 인증을 묻다 서지 않게
    return env


def _git(path, *args, timeout=GIT_TIMEOUT_S, env=None):
    """(rc, stdout, stderr) — 못 띄웠거나 시한을 넘기면 rc 는 -1. `env` 는 덧붙일 환경변수다."""
    try:
        p = subprocess.run(["git", "-C", path, *args], capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=timeout, env={**_git_env(), **(env or {})}, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return -1, "", f"{timeout}초 안에 끝나지 않았다"
    except (OSError, subprocess.SubprocessError) as e:
        return -1, "", str(e)
    return p.returncode, p.stdout or "", p.stderr or ""


def tag_table(path):
    """그 클론의 로컬 발행 태그 `{번호: {"date": YYYY-MM-DD, "source": 원본 sha 앞자리}}` — 망에 닿지 않는다.
    날짜는 태그가 가리키는 발행 커밋의 날짜, 원본은 그 커밋 제목(`관제소 발행 r<n> — watchdog <sha>`)에서 읽는다. 못 읽으면 {}."""
    if not path or not os.path.isdir(path):
        return {}
    rc, out, _err = _git(path, "for-each-ref", "--format=%(refname:strip=2)%09%(creatordate:short)%09%(contents:subject)",
                         "refs/tags/r*")
    if rc != 0:
        return {}
    got = {}
    for ln in out.splitlines():
        name, _, rest = ln.partition("\t")
        date, _, subject = rest.partition("\t")
        m = _TAG_RE.fullmatch(name)
        if not m:
            continue
        s = _SRC_RE.search(subject)
        got[int(m.group(1))] = {"date": date, "source": s.group(1) if s else ""}
    return got


def _latest_tag(path):
    nums = tag_table(path)
    return max(nums) if nums else None


def commit_at(path, ref):
    """그 클론에서 커밋 `ref` 의 커밋 시각(ISO, 오프셋 포함) — 망에 닿지 않는다. 못 읽으면 ""(화면 「main」 줄의 시각, 이슈 #20310 작업 나)."""
    if not path or not ref or not os.path.isdir(path):
        return ""
    rc, out, _err = _git(path, "log", "-1", "--format=%cI", str(ref), "--")
    return out.strip() if rc == 0 else ""


def full_sha(path, ref):
    """그 클론에서 `ref`(짧은 sha·태그)를 전체 sha 로 — 못 풀면 ""(공개 발행 원본을 `deploymark.deployed_split` 의 표 sha 로 쓸 때)."""
    if not path or not ref or not os.path.isdir(path):
        return ""
    rc, out, _err = _git(path, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
    sha = out.strip()
    return sha if rc == 0 and re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", sha) else ""


def repo_view_url(path):
    """그 클론 원격(`origin`)의 웹 주소 — `https://…`(끝 `.git` 과 사용자 정보는 뗀다). ssh 꼴 `git@host:a/b` 도 편다. 못 읽으면 ""."""
    if not path or not os.path.isdir(path):
        return ""
    rc, out, _err = _git(path, "remote", "get-url", "origin")
    if rc != 0:
        return ""
    u = out.strip()
    m = re.fullmatch(r"(?:ssh://)?[^@/\s]+@([^:/\s]+)[:/](.+?)(?:\.git)?/?", u)
    if m:
        return f"https://{m.group(1)}/{m.group(2)}"
    m = re.fullmatch(r"https?://(?:[^@/\s]+@)?([^/\s]+)/(.+?)(?:\.git)?/?", u)
    return f"https://{m.group(1)}/{m.group(2)}" if m else ""


# ── 발행 기록 파일(4.2 읽는 쪽) ──────────────────────────────────────────

def _int(v):
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def parse_notes(data):
    """`release-notes.json` 의 값 → 발행 목록(새것 먼저) `[{rel, source, published, merges: [{issue, pan, sha8, at, q, title}]}]`.
    꼴이 아니면 None. 목록 자체 또는 `{"releases": [...]}` 를 받는다. 깨진 발행·머지 한 건은 그것만 빠진다."""
    if isinstance(data, dict):
        data = data.get("releases")
    if not isinstance(data, list):
        return None
    out = []
    for e in data:
        if not isinstance(e, dict) or _int(e.get("rel")) is None:
            continue
        merges = []
        for m in e.get("merges") if isinstance(e.get("merges"), list) else ():
            if not isinstance(m, dict) or _int(m.get("issue")) is None:
                continue
            merges.append({"issue": m["issue"], "pan": _int(m.get("pan")) or 0,
                           "sha8": m.get("sha8") if isinstance(m.get("sha8"), str) else "",
                           "at": m.get("at") if isinstance(m.get("at"), str) else "",
                           "q": _int(m.get("q")),
                           "title": m.get("title") if isinstance(m.get("title"), str) else ""})
        out.append({"rel": e["rel"], "source": e.get("source") if isinstance(e.get("source"), str) else "",
                    "published": e.get("published") if isinstance(e.get("published"), str) else "",
                    "merges": merges})
    out.sort(key=lambda e: -e["rel"])
    return out


def read_notes_file(dst):
    """배포 자리(설치된 발행)의 `release-notes.json` → `parse_notes` 값, 없거나 깨졌으면 None."""
    try:
        with open(os.path.join(dst, NOTES_FILE), encoding="utf-8") as f:
            return parse_notes(json.load(f))
    except (OSError, ValueError, TypeError):
        return None


def notes_at_tag(path, n):
    """`git show r<n>:release-notes.json` → `parse_notes` 값. 그 발행에 파일이 없으면 None(판단 28 꼴로 그린다)."""
    rc, out, _err = _git(path, "show", f"r{int(n)}:{NOTES_FILE}")
    if rc != 0:
        return None
    try:
        return parse_notes(json.loads(out))
    except ValueError:
        return None


# ── 확인 저장값(check.json) ──────────────────────────────────────────────

def _now_iso(now=None):
    t = time.time() if now is None else now
    return _dt.datetime.fromtimestamp(t).astimezone().isoformat(timespec="seconds")


def _age_s(at, now=None):
    """ISO 시각 `at` 이 지금(`now` 초)보다 몇 초 앞인가 — 못 읽으면 무한."""
    try:
        d = _dt.datetime.fromisoformat(at)
    except (TypeError, ValueError):
        return float("inf")
    if d.tzinfo is None:
        d = d.astimezone()
    return (time.time() if now is None else now) - d.timestamp()


def _empty_check(channel=PUBLIC):
    return {"channel": channel, "latest": None, "notes": None, "at": "", "error": "", "ok_at": "", "team": None}


def _team_part(d):
    """`check.json` 의 `team` 칸 — 사전이 아니거나 모르는 상태면 None, 칸 하나가 깨졌으면 그 칸만 빈 값."""
    if not isinstance(d, dict) or d.get("server") not in ("ok", "down", "token", "none"):
        return None
    out = {k: d.get(k) if isinstance(d.get(k), str) else ""
           for k in ("commit", "known_at", "server", "server_error", "take", "take_error", "public_commit")}
    return {**out, "own": _int(d.get("own"))}


def read_check():
    """`check.json` → `{"channel": 이 값을 남긴 갈래, "latest": 번호|None, "notes": 발행 목록|None, "at": 마지막 확인 시각,
    "error": 마지막 확인의 실패 까닭(성공이면 ""), "ok_at": 마지막으로 성공한 시각, "team": 팀 갈래의 칸|None}` — 없거나 깨졌으면
    빈 꼴(모두 None·"").

    저장된 갈래가 지금과 다르면(합류·떠나기 뒤) 빈 꼴이다 — 공개 최신과 팀 버전은 서로의 최신이 아니다. 칸이 없는 옛 파일은 공개다.

    팀 갈래에서 `latest` 는 팀 버전이고 `team` 은 `{"commit": 서버가 말한 커밋|"", "own": 서버가 도는 번호|None, "known_at": 서버가 팀 버전을
    말한 마지막 시각(`ok_at` 과 같다), "server": ok|down|token|none(답했는데 팀 버전이 없다), "server_error": down 의 까닭,
    "take": 팀 버전이 이 관제소보다 높을 때 ok|down|missing|mismatch 아니면 "", "take_error": take 가 down 인 까닭,
    "public_commit": mismatch 때 공개 저장소의 커밋|""}` 이다."""
    channel = branch()["channel"] or PUBLIC
    out = _empty_check(channel)
    try:
        with open(check_path(), encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return out
    if not isinstance(d, dict) or d.get("channel", PUBLIC) != channel:
        return out
    out["latest"] = _int(d.get("latest"))
    out["notes"] = parse_notes(d.get("notes")) if d.get("notes") is not None else None
    for k in ("at", "error", "ok_at"):
        out[k] = d.get(k) if isinstance(d.get(k), str) else ""
    if channel == TEAM:
        out["team"] = _team_part(d.get("team"))
    return out


def _write_check(data):
    """원자 쓰기(임시 파일 + `os.replace`) — 배치 프로세스(tick)와 콘솔이 함께 쓴다."""
    d = state_dir()
    os.makedirs(d, mode=0o700, exist_ok=True)
    tmp = os.path.join(d, f".check.json.{os.getpid()}.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"channel": PUBLIC, "team": None, **data}, f, ensure_ascii=False)
    os.replace(tmp, check_path())


def _fetch(src):
    """공개 클론에서 태그를 받는다 → 실패 까닭 한 줄(성공이면 ""). 망에 닿는 유일한 자리."""
    rc, _out, err = _git(src, "fetch", "--tags", "--quiet", "origin", timeout=FETCH_TIMEOUT_S)
    if rc == 0:
        return ""
    tail = [ln.strip() for ln in err.splitlines() if ln.strip()]
    return "공개 저장소에 닿지 못했다" + (f" — {tail[-1][:200]}" if tail else "")


def _check_public(now=None):
    prev = read_check()
    src = install_src()
    at = _now_iso(now)
    if not src or not os.path.isdir(src):
        why = "공개 클론 자리를 모른다 — install.json 이 없거나 그 자리가 없다"
        data = {**prev, "at": at, "error": why}
    else:
        why = _fetch(src)
        if why:
            data = {**prev, "at": at, "error": why}       # 마지막으로 안 최신·기록은 그대로 둔다(판단 42)
        else:
            latest = _latest_tag(src)
            if latest is None and prev.get("latest") is not None:
                # fetch 는 됐는데 태그를 못 읽었다 — 「태그 없음」과 「못 읽음」을 못 가르니 마지막으로 안 최신을 지우지 않는다
                data = {**prev, "at": at, "error": "받은 발행 태그를 읽지 못했다"}
            else:
                notes = notes_at_tag(src, latest) if latest is not None else None
                data = {"latest": latest, "notes": notes, "at": at, "error": "", "ok_at": at}
    _write_check(data)
    return read_check()


def team_look(prev, src, cur, now=None, record=True, fetch=True):
    """팀 갈래의 확인 한 번 → 새 `check.json` 값(쓰지는 않는다). `prev` 는 앞 값, `src` 는 공개 클론, `cur` 는 이 관제소의 번호다.

    서버가 안 닿거나 토큰을 안 받으면 앞에서 안 팀 버전을 지키고 실패만 적는다. 공개 저장소는 팀 버전이 더 높을 때만 견주고, 아니면 기록에 쓸
    태그만 받는다. `record`·`fetch` 가 거짓이면 연결 상태를 안 고치고 공개 저장소에 안 닿는다(dry-run)."""
    import teamtake
    at = _now_iso(now)
    ans = teamtake.ask(record=record)
    old = prev["team"] or {}
    latest = prev["latest"]
    team = {"commit": old.get("commit", ""), "own": old.get("own"), "known_at": old.get("known_at", ""),
            "server": ans["server"], "server_error": ans["server_error"], "take": "", "take_error": "", "public_commit": ""}
    if ans["server"] == "ok":
        latest = ans["release"]
        team.update(commit=ans["commit"], own=ans["own"], known_at=at)
    elif ans["server"] == "none":
        latest = None
        team.update(commit="", own=None)
    has_src = bool(src) and os.path.isdir(src)
    if fetch and ans["server"] != "token":
        if latest is not None and cur is not None and latest > cur:
            team.update(teamtake.probe(src, latest, team["commit"], timeout=FETCH_TIMEOUT_S) if has_src
                        else {"take": "down", "take_error": "공개 클론 자리를 모른다"})
        elif has_src:
            teamtake.fetch_only(src, timeout=FETCH_TIMEOUT_S)
    notes = None
    if has_src and latest is not None and (team["take"] == "ok" or latest == cur):
        notes = notes_at_tag(src, latest)
    return {"channel": TEAM, "latest": latest, "notes": prev["notes"] if notes is None else notes, "at": at,
            "error": team["server_error"] or team["take_error"], "ok_at": team["known_at"], "team": team}


def _check_team(dst, now=None):
    rel = read_release(dst)
    _write_check(team_look(read_check(), install_src(), rel["number"] if rel else None, now))
    return read_check()


def check_now(now=None, wait=False):
    """「업데이트 확인」 — (B) 공개 설치면 fetch 하고(팀 갈래면 팀 서버에 먼저 묻고) `check.json` 을 고쳐 쓴 뒤 그 값(`read_check` 꼴)을
    낸다. 다른 확인이 돌고 있으면 기다리지 않고 저장값을 낸다. `wait` 면 `LOCK_WAIT_S` 까지 기다린 뒤 새로 확인한다. (A)·모름은 망에
    닿지 않고 None 이다 — (A)의 확인은 로컬 다시 읽기라 화면이 `status` 를 다시 부른다."""
    b = branch()
    if b["kind"] != PUBLIC:
        return None
    os.makedirs(state_dir(), mode=0o700, exist_ok=True)
    until = time.monotonic() + (LOCK_WAIT_S if wait else 0)
    with open(os.path.join(state_dir(), "check.lock"), "a") as lk:
        while True:
            try:
                fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= until:
                    return read_check()
                time.sleep(0.5)
        return _check_team(b["deploy_dir"], now) if b["channel"] == TEAM else _check_public(now)


def note_installed(n, now=None):
    """「지금 업데이트」가 (B)에서 r<n> 을 깔고 끝난 뒤 — `check.json` 의 최신을 받은 번호 이상으로 고쳐 쓴다(이슈 #20428).

    실행기의 `git pull --ff-only` 가 방금 origin 을 받았으니(발행 태그도 따라온다) 망에 다시 닿지 않고 로컬 태그로 다시 잰다 —
    최신 = max(마지막으로 안 최신, 받은 번호, 로컬 가장 큰 태그). 안 고치면 끝난 화면의 「최신 발행」이 다음 저절로 확인까지
    이 관제소보다 낮게 남는다. 고쳐 쓴 값(`read_check` 꼴)을 낸다. `n` 이 None 이면 아무것도 쓰지 않는다.
    팀 갈래도 쓰지 않는다 — 최신은 팀 서버가 말한 값이고 실행기가 받기 직전에 이미 다시 물었다."""
    prev = read_check()
    if n is None or prev["channel"] == TEAM:
        return prev
    src = install_src()
    local = _latest_tag(src) if src and os.path.isdir(src) else None
    latest = max(x for x in (prev["latest"], int(n), local) if x is not None)
    notes = notes_at_tag(src, latest) if local is not None else None
    if notes is None and latest == prev["latest"]:
        notes = prev["notes"]
    at = _now_iso(now)
    _write_check({"latest": latest, "notes": notes, "at": at, "error": "", "ok_at": at})
    return read_check()


def cached_or_check(max_age=SCREEN_REASK_S, now=None):
    """화면을 열 때 — (B)에서 마지막 확인(`at`)이 `max_age` 초 안이면 저장값, 아니면 `check_now`. (A)·모름은 None."""
    if branch()["kind"] != PUBLIC:
        return None
    data = read_check()
    if data["at"] and _age_s(data["at"], now) < max_age:
        return data
    return check_now(now)


def _settings():
    """(저절로 확인 켬, 간격 분) — 간격은 바닥·위 끝으로 한 번 더 묶는다."""
    import defaults
    import tracker
    conn = tracker.connect()
    try:
        on = bool(defaults.get(conn, "update.auto_check"))
        every = int(defaults.get(conn, "update.check_every"))
    finally:
        conn.close()
    return on, max(CHECK_FLOOR_MIN, min(CHECK_CEIL_MIN, every))


def tick_check(now=None):
    """핵심 tick 일 `update_check` — 한 일 이름 하나를 낸다: `skip:branch`((A)·모름 — 망에 닿을 일이 없다) · `skip:off`(설정이 껐다) ·
    `skip:fresh`(간격 안) · `checked` · `error`. **던지지 않는다** — 실패는 stderr 한 줄이다."""
    try:
        if branch()["kind"] != PUBLIC:
            return "skip:branch"
        on, every = _settings()
        if not on:
            return "skip:off"
        at = read_check()["at"]
        if at and _age_s(at, now) < every * 60:
            return "skip:fresh"
        check_now(now)
        return "checked"
    except Exception as e:  # noqa: BLE001 — tick 을 죽이지 않는다
        print(f"[watch] 새 버전 확인 실패: {type(e).__name__}: {e}", file=sys.stderr)
        return "error"


def settings_now():
    """`{"auto_check": bool, "check_every": 분}` — 화면 머리 꼬리 「저절로 확인 꺼짐」 재료. 못 읽으면 공장값."""
    try:
        on, every = _settings()
    except Exception:  # noqa: BLE001
        on, every = True, 30
    return {"auto_check": on, "check_every": every}


# ── (A) 배포 전 ─────────────────────────────────────────────────────────

def author_pending(conn, mark=None):
    """(A)의 「배포 전」 — `/merge` 알약과 같은 재료·창(`merge_queue.deploy_probe`, `DEPLOY_PROBE` 30건)으로 센다.
    `{"merges": 배포 전 머지 수(알약 수와 같다), "issues": [배포 전 머지의 이슈 id — 최근 순, 겹침 없음],
    "over": 창 30건이 모두 배포 전이고 그 밖에도 머지가 있다(「30건 넘음」), "err": 못 쟀다}`. 표가 없으면 None."""
    import merge_queue
    import tracker
    mark = deploymark.read() if mark is None else mark
    if mark is None:
        return None
    cand, split, more = merge_queue.deploy_probe(tracker.merge_reqs(conn), repo_key(), mark["sha"])
    if split is None:
        return {"merges": 0, "issues": [], "over": False, "err": True}
    import links
    _dep, pre = split
    rows = [r for r in cand if links.merge_sha_of(r) in pre]
    issues = []
    for r in rows:
        if int(r["issue_id"]) not in issues:
            issues.append(int(r["issue_id"]))
    return {"merges": len(rows), "issues": issues, "over": more and len(rows) >= merge_queue.DEPLOY_PROBE, "err": False}


def publish_axis():
    """(A)의 공개 발행 축(흐린 글 한 줄, 판단 38) — 발행 클론의 로컬 태그만 읽는다. `{"latest": 번호|None, "date": 그 발행 날짜}`."""
    tags = tag_table(publish_dir())
    if not tags:
        return {"latest": None, "date": ""}
    n = max(tags)
    return {"latest": n, "date": tags[n]["date"]}


# ── 팀 갈래의 장면 ───────────────────────────────────────────────────────

def takeable(cur, chk):
    """팀 버전이 이 관제소(`cur`)보다 높고 지금 받을 수 있나 — 「지금 업데이트」를 세울지."""
    return bool(cur is not None and chk["latest"] is not None and chk["latest"] > cur
                and (chk["team"] or {}).get("take") == "ok")


def team_case(cur, chk, link=""):
    """팀 갈래의 장면 이름 하나 — 화면, 띠, 상태 표시줄이 모두 이것을 쓴다(시안 `decisions.md` 3절 「겹칠 때 고르는 차례」).

    `cur` 는 이 관제소의 번호, `chk` 는 `read_check` 값, `link` 는 `teamver.state()["state"]` 다. `token`(연결 끊김) · `blocked`(서버가 이 버전을
    안 받음 — 둘째 줄은 `link` 없이 다시 불러 고른다) · `unknown`(어느 쪽이든 번호를 모름) · `ahead` · `same`·`srvoff`(같다, 뒤는 서버에
    안 닿음) · `ghoff`·`bothoff`·`missing`·`mismatch`(더 높은데 못 받음) · `new`·`early`·`srvoff-new`(받을 수 있음, 가운데는 서버도 아직
    안 도는 버전)."""
    team = chk["team"] or {}
    server, take, latest, own = team.get("server"), team.get("take"), chk["latest"], team.get("own")
    if "token" in (server, link):      # 확인이 통한 뒤 폐기됐을 수도 있다 — 되살아나면 200 을 받는 순간 `teamver.observe` 가 푼다
        return "token"
    if link == "blocked":
        return "blocked"
    if latest is None or cur is None:
        return "unknown"
    if cur > latest:
        return "ahead"
    down = server == "down"
    if cur == latest:
        return "srvoff" if down else "same"
    if take == "down":
        return "bothoff" if down else "ghoff"
    if take in ("missing", "mismatch"):
        return take
    if down:
        return "srvoff-new"
    return "early" if own is not None and own < latest else "new"


# ── 지금 버전·최신 버전 ─────────────────────────────────────────────────

def status(conn=None):
    """화면 한 장의 재료(망에 닿지 않는다). 칸:

    - `branch`: author|public|unknown · `channel`: team|public|"" · `team_url` · `deploy_dir`
    - `team`: 팀 갈래면 `read_check` 의 `team` 칸(아직 안 물었으면 None), 그 밖은 팀 주소가 있나(bool)
    - `current`: (A) `{"sha", "short", "at", "dirty", "pending_mark", "bad_copy"}` — 표가 깨졌으면 None ·
      (B) `{"number", "published", "source", "compat"}` · 모름 None
    - `latest`: (A) `{"sha", "short"}`(머지 저장소 main HEAD, 못 재면 None) · (B) `{"number", "at", "ok_at", "error"}`(`check.json`,
      팀 갈래의 번호는 팀 버전) · 모름 None
    - `pending`: (A) `author_pending` 값(`conn` 이 없으면 tracker 를 연다) · 그 밖 None
    - `publish`: (A) `publish_axis` 값 · 그 밖 None
    - `newer`: (B) 최신 번호가 지금 번호보다 크다(팀 갈래는 `takeable` — 받을 수도 있어야 한다) · (A) 최신 sha 가 표 sha 와 다르다 · 모름 False
    - `settings`: `settings_now` 값"""
    b = branch()
    out = {"branch": b["kind"], "channel": b["channel"], "team": b["team"], "team_url": team_url(), "deploy_dir": b["deploy_dir"],
           "current": None, "latest": None, "pending": None, "publish": None, "newer": False,
           "settings": settings_now()}
    dst = b["deploy_dir"]
    if b["kind"] == AUTHOR:
        mark = deploymark.read(dst)
        if mark is not None:
            out["current"] = {**mark, "short": mark["sha"][:_SHORT], "pending_mark": deploymark.pending(dst),
                              "bad_copy": deploymark.bad_copy(dst)}
        spec = config.merge_repo(repo_key()) or {}
        head = deploymark.ref_sha(spec.get("path", ""), spec.get("base") or "main")
        out["latest"] = {"sha": head, "short": head[:_SHORT]} if head else None
        out["newer"] = bool(head and mark and head != mark["sha"])
        out["publish"] = publish_axis()
        if mark is not None:
            if conn is None:
                import tracker
                c = tracker.connect()
                try:
                    out["pending"] = author_pending(c, mark)
                finally:
                    c.close()
            else:
                out["pending"] = author_pending(conn, mark)
    elif b["kind"] == PUBLIC:
        rel = read_release(dst)
        out["current"] = rel
        chk = read_check()
        out["latest"] = {"number": chk["latest"], "at": chk["at"], "ok_at": chk["ok_at"], "error": chk["error"]}
        if b["channel"] == TEAM:
            out["team"] = chk["team"]
            out["newer"] = takeable(rel["number"] if rel else None, chk)
        else:
            out["newer"] = bool(rel and chk["latest"] is not None and chk["latest"] > rel["number"])
    return out


# ── 업데이트 기록 ───────────────────────────────────────────────────────

def _team_ranges(conn):
    return teamrange.ranges_of(conn) if conn is not None else None


def releases_by_day(path=None):
    """{YYYY-MM-DD: 그날 가장 큰 발행 번호} — 발행 클론(기본 `publish_dir()`)의 로컬 태그로. 묶음 머리 꼬리(판단 19)."""
    out = {}
    for n, t in tag_table(publish_dir() if path is None else path).items():
        if t["date"] and n > out.get(t["date"], -1):
            out[t["date"]] = n
    return out


def _issue_state(states):
    kinds = {s for s in states if s in ("in", "pre")}
    if kinds == {"in"}:
        return "in"
    if kinds == {"pre"}:
        return "pre"
    if kinds:
        return "partial"
    return "unknown"


def history_author(conn, *, limit=None):
    """(A) 업데이트 기록(4.1) — tracker `merge_request`(관제소 저장소, merged)를 배포 표로 갈라 이슈 하나 한 줄로 묶는다.

    `{"measured": 배포 표로 갈랐나(못 쟀으면 줄 상태가 모두 unknown), "groups": [묶음]}`. 묶음
    `{"key": "pre"|날짜, "day": 날짜|"", "rel": 그날 공개 발행 번호|None, "rows": [줄]}` — 「배포 전」(배포 전 머지가 하나라도 있는 이슈,
    일부 들어옴 포함)이 먼저, 그 뒤로 이슈의 마지막 머지 날짜마다 새것 먼저. 줄
    `{"issue", "title", "state": in|pre|partial|unknown, "pans": [판], "more": 머지 수-1(「+n」), "at": 마지막 머지 시각, "team": 팀 번호대인가,
    "merges": [{"q": 큐 번호, "sha": 짧은 sha, "pan", "at", "state": in|pre|unknown}]}`. `limit` = 최근 머지 행 수 상한."""
    import links
    import tracker
    key = repo_key()
    rows = [r for r in tracker.merge_reqs(conn, "merged")
            if (r.get("repo") or config.MERGE_REPO_DEFAULT) == key and links.merge_sha_of(r)]
    if limit is not None:
        rows = rows[:int(limit)]
    mark = deploymark.read()
    split = deploymark.deployed_split(repo_path(), mark["sha"], [links.merge_sha_of(r) for r in rows]) if mark else None
    dep, pre = split if split is not None else (set(), set())
    ranges = _team_ranges(conn)
    titles = tracker.issue_titles(conn, [r["issue_id"] for r in rows])
    by_issue = {}
    for r in rows:                                       # id 큰 순 — 이슈의 첫 행이 마지막 머지다
        sha = links.merge_sha_of(r)
        st = "in" if sha in dep else "pre" if sha in pre else "unknown"
        iid = int(r["issue_id"])
        line = by_issue.get(iid)
        if line is None:
            line = by_issue[iid] = {"issue": iid, "title": titles.get(iid, ""), "at": r.get("updated") or "",
                                    "team": teamrange.in_range(ranges, "issue", iid), "merges": []}
        line["merges"].append({"q": int(r["id"]), "sha": sha, "pan": int(r.get("pan") or 0),
                               "at": r.get("updated") or "", "state": st})
    lines = list(by_issue.values())
    for line in lines:
        line["state"] = _issue_state([m["state"] for m in line["merges"]])
        line["pans"] = sorted({m["pan"] for m in line["merges"] if m["pan"]})
        line["more"] = len(line["merges"]) - 1
    days = releases_by_day()
    groups = []
    pre_rows = [ln for ln in lines if ln["state"] in ("pre", "partial")]
    if pre_rows:
        groups.append({"key": "pre", "day": "", "rel": None, "rows": pre_rows})
    by_day = {}
    for ln in lines:
        if ln["state"] in ("pre", "partial"):
            continue
        by_day.setdefault(ln["at"][:10], []).append(ln)
    for day in sorted(by_day, reverse=True):
        groups.append({"key": day, "day": day, "rel": days.get(day), "rows": by_day[day]})
    return {"measured": split is not None, "groups": groups}


def history_public(conn=None):
    """(B) 업데이트 기록(4.2 읽는 쪽) — 발행마다 한 묶음, 새것 먼저, 최근 `PUBLISH_WINDOW` 발행.

    재료: 설치된 발행의 `release-notes.json`(배포 자리)과 확인이 받아 둔 최신 태그의 기록(`check.json` `notes`), 공개 클론의 로컬 태그
    (날짜·원본). 묶음 `{"rel", "published", "source", "installed": 이 관제소에 들었나, "current": 지금 도는 발행인가, "ahead",
    "notes": 기록이 있나, "merges": [{"issue", "pan", "sha8", "at", "q", "title", "team"}] | None, "view_url": 공개 저장소의 그 발행 주소|""}`.
    `"ahead"` 는 팀 버전보다 새것인데 이미 깔린 발행이다(「팀은 아직 안 엶」). 팀 갈래에서 아는 최신은 지금 번호와 팀 버전 가운데 큰 것이라,
    공개 저장소의 더 새 발행은 태그를 받아 뒀어도 싣지 않는다.
    기록이 없는 발행(r82 까지)은 `notes` 거짓·`merges` None — 화면은 판단 28 꼴(발행 날짜 + 원본 sha + 「공개 저장소에서 보기」)로 그린다.
    `{"repo_url": 공개 저장소 주소|"", "current": 지금 번호|None, "latest": 아는 최신|None, "groups": [묶음]}`."""
    b = branch()
    dst = b["deploy_dir"]
    rel = read_release(dst) if dst else None
    cur = rel["number"] if rel else None
    src = install_src()
    tags = tag_table(src)
    chk = read_check()
    notes = {}
    for e in (read_notes_file(dst) if dst else None) or ():
        notes[e["rel"]] = e
    for e in chk["notes"] or ():                          # 확인이 받은 최신 태그의 기록이 더 새것을 든다
        notes[e["rel"]] = e
    team = b["channel"] == TEAM
    known = [cur, chk["latest"]] if team else [cur, chk["latest"], max(tags) if tags else None, max(notes) if notes else None]
    known = [n for n in known if n is not None]
    latest = max(known) if known else None
    repo_url = repo_view_url(src)
    ranges = _team_ranges(conn)
    groups = []
    if latest is not None:
        for n in range(latest, max(0, latest - PUBLISH_WINDOW), -1):
            e = notes.get(n)
            t = tags.get(n, {})
            published = (e or {}).get("published") or t.get("date", "") or (rel["published"] if rel and n == cur else "")
            source = (e or {}).get("source") or t.get("source", "") or (rel["source"] if rel and n == cur else "")
            merges = None
            if e is not None:
                merges = [{**m, "team": teamrange.in_range(ranges, "issue", m["issue"])} for m in e["merges"]]
            groups.append({"rel": n, "published": published, "source": source,
                           "installed": cur is not None and n <= cur, "current": n == cur,
                           "ahead": bool(team and cur is not None and chk["latest"] is not None and chk["latest"] < n <= cur),
                           "notes": e is not None, "merges": merges,
                           "view_url": f"{repo_url}/tree/r{n}" if repo_url else ""})
    return {"repo_url": repo_url, "current": cur, "latest": latest, "groups": groups}
