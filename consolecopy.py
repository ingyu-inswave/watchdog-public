"""consolecopy — 이 관제소의 사본을 설정 「사본을 둘 PC」(`copy.pc`)에 보낸다(이슈 #20676).

계획은 `plans/2026-12-24-console-copy-20676-p1.md` 3절이다. 받는 쪽은 `pcagent.py` 의 `copy-*` 이고 되살리는 쪽은
`consolecopy_restore.py` 다(사본 안에 `bin/console-copy` 로 함께 놓인다).

- 배치의 10분 tick 이 `run_batch` 로 유닛 하나를 띄우고, 그 유닛이 `send` 한 회차를 돈다. 손으로 친 `--now` 와는 잠금으로
  안 겹친다.
- 걸음 하나가 져도 나머지를 간다. 모두 됐을 때만 `copystate` 의 `ok_at` 이 새로 적힌다. 늦음은 그것으로 잰다.
- **비밀값은 표준 입력으로만 나간다.** 명령줄, 기록, 예외, 상태 파일, 요약에는 이름만 적는다.
- 지운 것은 자리마다 하루에 한 번만 따라 지우고, 그때도 사본 PC 가 `trash/<날짜>/` 로 옮긴다.
"""
import argparse
import collections
import contextlib
import fcntl
import glob
import json
import os
import pwd
import re
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.parse
import zlib

import chain_state
import claude_run
import config
import consolecopy_restore
import copystate
import defaults
import deploymark
import owner
import pcaddr
import pcs
import sessguard
import showreg
import sitecfg
import state_backup
import teamapi
import teampromote
import tracker
import transcript
import wdhome
import wipsnap

UNIT = config.unit_name("watchdog-console-copy")
RUN_MAX_SEC = 6 * 3600               # 첫 회차는 수십 GB 다
LOG_MAX_BYTES = 1_000_000
MIN_FREE = 30 << 30                  # 사본 PC 에 늘 남겨 둘 자리 — 그 PC 의 시험이 쓴다
DB_COPIES = 10                       # 새것 여섯, 하루 한 벌 셋, 방금 것 — 첫 사본의 어림셈에만 쓴다
BWLIMIT = 30000                      # KiB/s. git push 에는 상한을 거는 옵션이 없다
RSYNC_IO_S = 600
FILE_MAX = 20 << 20                  # 도는 이슈의 증거와 임시 자리: 파일 하나
ISSUE_MAX = 500 << 20                # 이슈 하나
ISSUE_FILES = 5000                   # 이슈 하나에서 보는 파일 수 — 사본 콘솔의 캐시 하나가 4만 개였다(실측 47만 개)
DIR_FILES = 500                      # 폴더 하나 — 캐시 폴더 하나가 그 이슈의 몫을 다 쓰지 않게
REMAKE = {"node_modules", "__pycache__", ".pytest_cache", "site-packages", ".gradle", ".git"}     # 되만드는 폴더
NAMES_MAX = 200                      # 요약에 적는 이름 수
REPO_KEY_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")       # `pcagent.REPO_RE`
KEEP = ("-a", "--numeric-ids", f"--timeout={RSYNC_IO_S}", f"--bwlimit={BWLIMIT}")
SEND = (*KEEP, "--partial-dir=.rsync-partial", "--stats")
RSYNC_OK = (0, 24)                   # 24: 보내는 사이 사라진 파일
HOST_KEYS = "/etc/ssh"                # 이 PC 의 ssh 호스트 키가 있는 곳
# 상태 뿌리의 작은 파일 — 없이 켜면 5분 점검이 앞 상태를 몰라 산 알림을 다시 내고, 떠 있는 알림 카드를 못 거두고, 끈 타이머를 켠다.
LOOSE = ("acct-room-log.jsonl", "acct-room.json", "agents-state.json", "install.json", "limit-card.json", "limit-wake.json", "main-check.json", "people.json",
         "publish-last", "push-state.json", "selfcheck-state.json", "sweep-keep", "sweep-state.json", "timers-off.json", "webpush-card.json",
         "webpush-close.json", "webpush-events.log")
_BLOCKED_RE = re.compile(r"could not make way for .*?: (.+)")
_SENT_RE = re.compile(r"Total bytes sent: ([0-9,]+)")
# 유닛에 넘길 환경. 값은 명령줄에 안 적고(`--setenv=<이름>`), 토큰이 든 변수는 넘기지 않는다.
_ENV_PREFIX, _ENV_MORE, _ENV_NOT = "WATCHDOG_", ("SESSION_PROOF_ROOT",), "_TOKEN"

Secret = collections.namedtuple("Secret", "name path text")        # text 는 파일을 통째로 보내지 않을 때의 바이트
Job = collections.namedtuple("Job", "name ok note")


class Failed(Exception):
    """걸음 하나가 졌다 — 까닭 한 줄. 비밀값을 담지 않는다."""


class Stop(Exception):
    """더 갈 수 없다 — 닿지 않음, 낡은 프로그램, 디스크 모자람."""


# ── 자리와 잠금 ──────────────────────────────────────────────────────────

def _home(*parts):
    return wdhome.path("console-copy", *parts)


def _try_lock():
    """회차 하나만 돌게 하는 잠금 → 열린 파일(쥔 동안 연 채로 둔다) 또는 None(남이 쥐었다)."""
    os.makedirs(_home(), mode=0o700, exist_ok=True)
    f = open(_home("send.lock"), "a")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


def _notes(pc):
    """`pc` 의 기록 `{"days": {자리: 날}, "free0": …}` — 잃어도 한 번 더 할 뿐이라 깨졌으면 빈 것으로 친다."""
    try:
        with open(_home("sent.json"), encoding="utf-8") as f:
            d = json.load(f)
        if d["pc"] == pc and isinstance(d["days"], dict):
            return d
    except (OSError, ValueError, LookupError, TypeError):
        pass
    return {"pc": pc, "days": {}, "free0": None}


def _write_notes(d):
    fd, tmp = tempfile.mkstemp(dir=_home(), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False)
        os.replace(tmp, _home("sent.json"))
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(tmp)


def _under(path, top):
    """`top` 아래면 상대 경로, 아니면 절대 경로 — 요약에 적는 꼴이다."""
    path, top = os.path.abspath(path), os.path.abspath(top)
    return os.path.relpath(path, top) if path.startswith(top.rstrip("/") + "/") else path


def _of_console(path):
    return _under(path, wdhome.root())


def _of_home(path):
    return _under(path, os.path.expanduser("~"))


def chosen(conn):
    """설정 `copy.pc` — 빈 글이면 끔."""
    return defaults.get(conn, "copy.pc") or ""


def local_name(conn):
    """이 PC 의 이름 — 떠 둔 ref 가 `refs/wip/<이름>/…` 다."""
    return next((r["name"] for r in pcs.rows(conn) if r["ssh"] == "local"), "local")


def _tree_bytes(path):
    total = 0
    for top, _dirs, files in os.walk(path):
        for n in files:
            with contextlib.suppress(OSError):
                total += os.lstat(os.path.join(top, n)).st_blocks * 512
    return total


# ── 무엇을 보내나 ────────────────────────────────────────────────────────

def repos():
    """등록한 저장소 → `[{key, path, base}]`. 실경로가 같은 것은 하나로 친다."""
    out, seen = [], set()
    for key, spec in config.MERGE_REPOS.items():
        real = os.path.realpath(os.path.expanduser(spec["path"]))
        if real not in seen:
            seen.add(real)
            out.append({"key": key, "path": real, "base": spec.get("base") or ""})
    return out


def talk_places():
    """대화 기록 폴더 → `[(이름, 실경로)]`. 콘솔이 읽는 자리(`transcript.projects_root`)와 이 계정의 기본 자리, 실경로로 겹침을 없앤다."""
    out, seen = [], set()
    for raw in (transcript.projects_root(), os.path.expanduser(transcript.DEFAULT_PROJECTS)):
        real = os.path.realpath(raw)
        if real in seen or not os.path.isdir(real):
            continue
        seen.add(real)
        base = re.sub(r"[^A-Za-z0-9]+", "-", os.path.dirname(_of_home(real))).strip("-") or "projects"
        taken = {n for n, _p in out}
        out.append((base if base not in taken else f"{base}-{len(out) + 1}", real))
    return out


def running(conn, numbers):
    """`numbers`(폴더 이름에 적힌 이슈 번호) 가운데 도는 이슈 → `(집합, 세션 등록부를 읽었나)`.

    도는 이슈는 진행 중(`doing`)이거나, 산 세션이 있거나(`chain_state.live_ids`), 답을 기다리는 결정이 있거나
    (`tracker.open_decision_counts`), 머지 줄에 있는(`tracker.merge_reqs_live`) 것이다. 다음 회차를 예약하고 멈춘 이슈도
    `doing` 이라 든다. 팀으로 올린 이슈는 폴더에 옛 번호가 남아 있어 새 번호로도 본다."""
    names = {n: {n, teampromote.promoted_to(conn, n) or n} for n in numbers}
    ids = set().union(*names.values()) if names else set()
    live = chain_state.live_ids(conn, ids)
    busy = set(live or ()) | set(tracker.open_decision_counts(conn)) | {r["issue_id"] for r in tracker.merge_reqs_live(conn)}
    for i in ids - busy:
        row = tracker.get(conn, i)
        if row and row["state"] == "doing":
            busy.add(i)
    return {n for n, both in names.items() if both & busy}, live is not None


def _issue_dirs():
    """증거와 임시 자리의 폴더 → `[(이슈 번호, "proof"|"scratch", 이름)]`. 심볼릭 링크인 폴더는 안 본다."""
    out = []
    for kind, top, pat in (("proof", showreg.PROOF_ROOT, r"([0-9]+)(?:-.*)?"), ("scratch", scratch_root(), r"i([0-9]+)")):
        with contextlib.suppress(FileNotFoundError):
            for e in os.scandir(top):
                m = re.fullmatch(pat, e.name, re.S)
                if m and e.is_dir(follow_symlinks=False):
                    out.append((int(m.group(1)), kind, e.name))
    return sorted(out)


def scratch_root():
    return os.path.expanduser("~/.cache")


def _issue_files(dirs):
    """이슈 하나의 폴더들 → `({갈래: [상대 경로]}, [뺀 것])`. 링크는 링크로 보내고 따라가지 않는다.

    증거를 먼저, 임시 자리는 얕은 것부터 담는다. 사람과 세션이 쓴 기록과 스크립트는 위쪽에 있고 깊은 곳은 캐시라, 새것부터 담으면
    캐시가 기록을 밀어낸다. 파일을 `ISSUE_FILES` 개 보면 멈추므로 훑는 시간도 거기서 끝난다. 임시 자리 안의 저장소 체크아웃은
    담지 않고 이름만 적는다 — 등록한 저장소의 워크트리면 떠 두기가 이미 담았다."""
    out, skipped, total, seen = {"proof": [], "scratch": []}, [], 0, 0
    tops = {"proof": showreg.PROOF_ROOT, "scratch": scratch_root()}
    proof, scratch = (collections.deque(sorted(d for d in dirs if d[0] == k)) for k in ("proof", "scratch"))
    while proof or scratch:
        queue = proof or scratch                                # 증거를 바닥까지 담은 뒤 임시 자리로 간다
        kind, rel = queue.popleft()
        rows = []
        with contextlib.suppress(OSError), os.scandir(os.path.join(tops[kind], rel)) as it:
            for e in it:
                sub = f"{rel}/{e.name}"
                with contextlib.suppress(OSError):
                    if e.is_symlink():
                        rows.append((e.stat(follow_symlinks=False).st_mtime, sub, 0))
                    elif e.is_file():
                        st = e.stat(follow_symlinks=False)
                        rows.append((st.st_mtime, sub, st.st_size))
                    elif not e.is_dir() or kind == "scratch" and e.name in REMAKE:
                        continue
                    elif kind == "scratch" and os.path.lexists(os.path.join(e.path, ".git")):
                        skipped.append({"path": f"{kind}/{sub}/", "size": 0, "why": "저장소 체크아웃"})
                    else:
                        queue.append((kind, sub))
        rows.sort(reverse=True)
        if len(rows) > DIR_FILES:
            skipped.append({"path": f"{kind}/{rel}/", "size": 0, "why": f"한 폴더에 {len(rows)}개 — 새것 {DIR_FILES}개만"})
        for _at, sub, size in rows[:DIR_FILES]:
            if seen >= ISSUE_FILES:
                skipped.append({"path": f"{kind}/{rel}/", "size": 0, "why": f"이슈 {ISSUE_FILES}개 넘음 — 여기부터 안 담았다"})
                return out, skipped
            seen += 1
            why = f"{FILE_MAX >> 20}MB 넘음" if size > FILE_MAX else f"이슈 {ISSUE_MAX >> 20}MB 넘음" if total + size > ISSUE_MAX else ""
            if why:
                skipped.append({"path": f"{kind}/{sub}", "size": size, "why": why})
            else:
                total += size
                out[kind].append(sub)
    return out, skipped


def secret_files(conn):
    """사본 PC 에 놓을 비밀값(결정 20672.7) → `[Secret]`. 관제소를 켜는 데 드는 것을 하나씩 적는다. 없는 파일은 건너뛴다.

    폰 앱 서명 열쇠 두 파일은 켜는 데는 안 들지만 넣는다 — 잃으면 깔린 앱을 업데이트할 수 없다(결정 20676.1). Claude 계정과 메일 같은 사람의 자격은 넣지 않는다 — 관제소가 켜지는 데 필요 없다.
    Jira 자격은 콘솔 유닛이 읽고, 캘린더와 채팅의 토큰은 다시 받으려면 사람이 로그인해야 해서 넣는다."""
    def push_token():
        return (os.environ.get("WATCHDOG_WEBPUSH_TOKEN_FILE") or sitecfg.section("webpush").get("token_file")
                or wdhome.path("webpush-token"))

    out = [Secret(name, os.path.abspath(os.path.expanduser(path)), None) for name, path in (
        ("token", config.TOKEN_PATH),
        ("site.toml", sitecfg.site_path()),
        ("tls.crt", config.TLS_CERT),
        ("tls.key", config.TLS_KEY),
        ("webpush-token", push_token()),
        ("team-token", teamapi.token_file()),
        ("service-token", wdhome.path("service-token")),
        ("firebase-key.json", config.FIREBASE_KEY),
        ("app-push-key.pem", config.APP_PUSH_KEY),
        ("watchdog-mobile.jks", wdhome.path("watchdog-mobile.jks")),
        ("mobile-signing.properties", wdhome.path("mobile-signing.properties")),
        ("pc-ssh-key", config.PC_SSH_KEY),
        ("pc-ssh-key.pub", config.PC_SSH_KEY + ".pub"),
        ("site.local.toml", sitecfg.local_path(sitecfg.site_path())),
        ("app-console-id", wdhome.path("app-console-id")),
        ("jira-cred", wdhome.path("jira-cred")),
        *(("google-" + os.path.basename(p), p) for p in sorted(glob.glob(os.path.join(glob.escape(wdhome.path("google")), "*.json")))),
    ) if path]
    out = [s for s in out if os.path.isfile(s.path) and os.path.getsize(s.path)]
    hosts = _known_hosts([r["ssh"] for r in pcs.rows(conn) if r["ssh"] != "local"]) + _own_hosts(reach(conn))
    return out + ([Secret("known_hosts", os.path.expanduser("~/.ssh/known_hosts"), hosts)] if hosts else [])


def _ssh_conf(target):
    """`ssh -G` 가 푼 설정 `{키: 값}`. 접속하지 않는다. 못 풀면 빈 사전."""
    conf = {}
    with contextlib.suppress(OSError, subprocess.TimeoutExpired):
        p = subprocess.run([config.PC_SSH_BIN, "-G", target], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10)
        for ln in p.stdout.splitlines() if p.returncode == 0 else ():
            k, _, v = ln.partition(" ")
            conf.setdefault(k, v)
    return conf


def ways(conn):
    """등록한 다른 PC 들의 ssh 대상이 이 PC 에서 풀리는 뜻 `{이름: {"host", "user", "port", "odd"}}`. 대상이 이 PC 의 `~/.ssh/config` 에만 있는 별칭이면 사본으로 켠 관제소가
    이것으로 찾아간다. `odd` 는 그 셋만으로는 못 닿는 까닭이다(`proxy`, `hostkeyalias`). 프록시의 명령은 안 옮긴다."""
    out = {}
    for r in pcs.rows(conn):
        conf = _ssh_conf(r["ssh"]) if r["ssh"] != "local" else {}
        if conf.get("hostname"):
            out[r["name"]] = {"host": conf["hostname"], "user": conf.get("user", ""), "port": conf.get("port", "22"), "odd": consolecopy_restore.ssh_odd(conf)}
    return out


def reach(conn):
    """사본 PC 가 이 PC 에 닿을 ssh 대상 `사용자@주소` — 그 PC 로 나갈 때 쓰는 이 PC 의 주소다. 모르면 빈 글."""
    row = pcs.get(conn, chosen(conn)) if chosen(conn) else None
    if row is None or row["ssh"] == "local":
        return ""
    way = pcaddr.look(row["ssh"])                               # 이름이 안 풀리는 동안에는 회차가 마지막 주소로 간다 — 그 길의 주소다(이슈 #20797)
    host = way and way["addr"] or _ssh_conf(row["ssh"]).get("hostname") or row["ssh"].rpartition("@")[2]
    try:
        kind, _t, _p, _n, addr = socket.getaddrinfo(host, 9, type=socket.SOCK_DGRAM)[0]
        with socket.socket(kind, socket.SOCK_DGRAM) as s:       # 보내지 않는다 — 나갈 길만 고른다
            s.connect(addr)
            return f"{pwd.getpwuid(os.getuid()).pw_name}@{s.getsockname()[0]}"
    except (OSError, KeyError):
        return ""


def _own_hosts(target):
    """이 PC 의 호스트 키 줄 — 사본으로 켠 관제소가 되살아난 이 PC 를 작업자로 부를 때 쓴다."""
    host, out = target.rpartition("@")[2], b""
    for p in sorted(glob.glob(os.path.join(HOST_KEYS, "ssh_host_*_key.pub"))) if host else ():
        with contextlib.suppress(OSError), open(p, "rb") as f:
            words = f.read().split()
            out += b" ".join((host.encode(), *words[:2])) + b"\n" if len(words) >= 2 else b""
    return out


def units():
    """관제소의 유닛 `{이름: {"enabled", "active"}}`. 못 물었으면 None."""
    import seat                 # 함수 안 — 요약을 지을 때만 쓴다
    try:
        return seat.hub_units()
    except (seat.Failed, OSError, subprocess.SubprocessError, wdhome.LiveStateInTest):
        return None


def _known_hosts(targets):
    """등록한 PC 들의 호스트 키 줄만. 별칭이면 `ssh -G` 로 푼다(접속하지 않는다)."""
    lines = []
    for target in targets:
        conf = _ssh_conf(target)
        host = conf.get("hostkeyalias") or conf.get("hostname") or target.rpartition("@")[2]
        if conf.get("port", "22") != "22" and not conf.get("hostkeyalias"):
            host = f"[{host}]:{conf['port']}"
        with contextlib.suppress(OSError, subprocess.TimeoutExpired):
            p = subprocess.run(["ssh-keygen", "-F", host, "-f", os.path.expanduser("~/.ssh/known_hosts")],
                               stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10)
            lines += [ln for ln in p.stdout.splitlines() if ln and not ln.startswith("#") and ln not in lines]
    return "".join(ln + "\n" for ln in lines).encode()


def _stamp(s):
    """크기와 mtime. 값에서 끌어낸 것을 상태 파일에 적지 않는다(호스트 키 줄은 비밀이 아니라 내용으로 잰다)."""
    if s.text is not None:
        return f"{len(s.text)}-{zlib.crc32(s.text):08x}"
    st = os.stat(s.path)
    return f"{st.st_size}-{st.st_mtime_ns}"


def _put(target, s):
    """비밀값 하나를 놓는다. 답한 바이트 수가 다르면 한 번 더 보낸다. 까닭에 원격의 글을 옮기지 않는다."""
    if s.text is not None:
        data = s.text
    else:
        with open(s.path, "rb") as f:
            data = f.read()
    why = ""
    for _ in range(2):
        rc, out, _err = pcs.call_raw(target, ["copy-put", s.name], input=data, timeout=60)
        reply = pcs._parse_reply(out) or {}
        if rc == 0 and reply.get("ok") is True and reply.get("bytes") == len(data):
            return
        if rc in (124, 255):
            raise Failed(f"{s.name}: " + ("시한을 넘겼다" if rc == 124 else "PC 에 닿지 않는다"))
        if reply.get("ok") is False:
            raise Failed(f"{s.name}: PC 가 거절했다({str(reply.get('code'))[:40]})")
        why = "받은 바이트 수가 다르다"
    raise Failed(f"{s.name}: {why}")


def place_secrets(conn, pc, target, *, now, only_changed):
    """비밀값을 놓고 `(놓은 이름들, 진 까닭들)`. 놓인 것의 도장은 하나라도 놓이면 적는다."""
    had = copystate.status(pc, now)["secrets"]
    stamps, placed, bad = dict(had or {}) if only_changed else {}, [], []
    for s in secret_files(conn):
        try:
            stamp = _stamp(s)
            if only_changed and stamps.get(s.name) == stamp:
                continue
            _put(target, s)
            stamps[s.name] = stamp
            placed.append(s.name)
        except Failed as e:
            bad.append(str(e))
        except OSError as e:
            bad.append(f"{s.name}: {e.strerror or type(e).__name__}")
    if placed:
        copystate.secrets(pc, stamps, now)
    return placed, bad


def clean_url(url):
    """원격 주소에서 자격을 뺀다. `git@host:path` 꼴은 자격이 없어 그대로다."""
    if "://" not in url:
        return url
    u = urllib.parse.urlsplit(url)
    who, _, host = u.netloc.rpartition("@")
    user = who.partition(":")[0]
    return urllib.parse.urlunsplit((u.scheme, f"{user}@{host}" if user and u.scheme not in ("http", "https") else host, u.path, "", ""))


def _git_env(**more):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_") or k in consolecopy_restore.KEEP_ENV}
    env.update(LC_ALL="C", GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0", **more)
    return env


def _git_out(path, *args):
    p = subprocess.run(["git", "-C", path, *args], env=_git_env(), stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
    return p.stdout.strip() if p.returncode == 0 else ""


_TWICE_MAX = 500          # 빼는 줄마다 git 이 ref 전부와 견준다 — 6,000줄이면 27초이고, 겹친 채 보내면 0.2초다


def _twice(path):
    """다른 PC 에서 받아 둔 ref 가운데 사본에 두 번 실을 까닭이 없는 것을 빼는 refspec 들(이슈 #20676). 같은 값이 `refs/heads`·`refs/handoff` 에
    있는 것과, `refs/remotes/origin` 으로 옮겨 놓는 `origin/*`, 옮기는 중의 표지 `moving/*` 이다. `shown/*` 은 보낸다 — 없으면 되살린 관제소가 옮겨 놓은 브랜치를 제 것으로
    알아 다시는 따라가지 않는다. `gone/*` 도 보낸다 — 그 PC 에서 없어진 브랜치의 마지막 한 벌이다. 다른 PC 가 없으면 git 을 안 부른다. 모르면 다 보낸다."""
    try:
        if not sessguard.has_far():
            return []
    except sessguard.RegistryError:
        return []
    refs = dict(ln.split(" ") for ln in _git_out(path, "for-each-ref", "--format=%(refname) %(objectname)",
                                                 "refs/heads", "refs/handoff", "refs/pc").splitlines())
    same, origins = [], set()
    for ref, sha in refs.items():
        _refs, ns, *rest = ref.split("/", 3)
        if ns != "pc" or len(rest) < 2:
            continue
        pc, name = rest
        if name.startswith(("origin/", "moving/")):
            origins.add(f"^refs/pc/{pc}/{name.split('/')[0]}/*")
        elif name.startswith(("heads/", "handoff/")) and refs.get("refs/" + name) == sha:
            same.append("^" + ref)
    return sorted(origins) + (same if len(same) <= _TWICE_MAX else [])


def _code_commit():
    top = _git_out(config.WD_DIR, "rev-parse", "--show-toplevel")
    if top and os.path.realpath(top) == os.path.realpath(config.WD_DIR):
        return _git_out(config.WD_DIR, "rev-parse", "HEAD")
    return (deploymark.read(config.WD_DIR) or {}).get("sha", "")


def _escape(name):
    return re.sub(r"([\\*?\[])", r"\\\1", name)


def _literal(name):
    """rsync 규칙에 적을 이름. 규칙에 별표류가 하나도 없으면 rsync 는 역슬래시도 글자로 읽는다."""
    return _escape(name) if re.search(r"[*?\[]", name) else name


# ── 한 회차 ──────────────────────────────────────────────────────────────

class _Round:
    def __init__(self, conn, pc, now):
        self.conn, self.pc, self.now, self.target = conn, pc, now, ""
        self.far = False            # 세션 PC 를 등록했나. 없으면 다른 PC 의 ref 를 가리러 DB 에 더 묻지 않는다
        self.day = time.strftime("%Y%m%d", time.localtime(now))
        self.end = time.monotonic() + RUN_MAX_SEC
        self.notes, self.jobs = _notes(pc), []
        self.repos, self.trees, self.dbs, self.worktrees, self.issues = [], [], [], [], []

    # -- 걸음 --

    def step(self, name, fn):
        """걸음 하나 — `fn` 은 `(알릴 말, 보낸 바이트)` 를 돌려주거나 `Failed` 를 던진다. `Stop` 만 밖으로 나간다."""
        began, size, stop = time.monotonic(), None, None
        try:
            note, size = fn()
            ok = True
        except Stop as e:
            ok, note, stop = False, str(e), e
        except Failed as e:
            ok, note = False, str(e)
        except Exception as e:                                  # noqa: BLE001 — 걸음 하나가 져도 나머지를 간다
            ok, note = False, f"{type(e).__name__}: {e}"[:300]
        self.jobs.append(Job(name, ok, note))
        copystate.step(name, ok, time.time(), secs=round(time.monotonic() - began, 1), err=note, bytes_=size)
        print(f"{'됨' if ok else '짐'} {name} {time.monotonic() - began:.1f}초" + (f" — {note}" if note else ""), flush=True)
        if stop:
            raise stop

    def ok(self, name):
        return any(j.name == name and j.ok for j in self.jobs)

    # -- 나르기 --

    def left(self):
        return max(1.0, self.end - time.monotonic())

    def ask(self, words, data=None, timeout=60):
        """동사 하나 → 답 사전. 못 닿거나 거절이면 `Failed`."""
        rc, out, err = pcs.call_raw(self.target, words, input=data, timeout=timeout)
        reply = pcs._classify(rc, out, err)
        if reply.kind == "ok":
            return reply.data
        why = (reply.data or {}).get("reason") or {"timeout": "시한을 넘겼다", "nokey": "PC 열쇠 파일이 없다"}.get(reply.kind) or reply.err
        raise Failed(f"{words[0]}: {' '.join(str(why or reply.kind).split())[:200]}")

    def rsync(self, *args, data=None):
        """rsync 한 번 → `(rc, 표준 오류, 보낸 바이트)`. 시한을 넘기면 rc 124."""
        env = {k: v for k, v in os.environ.items() if not k.startswith("RSYNC_")}
        shell = shlex.join([config.PC_SSH_BIN, "-i", config.PC_SSH_KEY, *pcs.PUSH_SSH_OPTS])
        argv = ["rsync", "-e", shell, "--rsync-path=copy-rsync", *args]
        try:
            p = subprocess.run(argv, input=data, stdin=None if data is not None else subprocess.DEVNULL, capture_output=True,
                               env=dict(env, LC_ALL="C"), timeout=self.left())
        except subprocess.TimeoutExpired:
            return 124, "", 0
        except OSError as e:
            return 127, f"rsync 를 못 돌렸다: {e.strerror}", 0
        m = _SENT_RE.search(p.stdout.decode("utf-8", "replace"))
        return p.returncode, p.stderr.decode("utf-8", "replace"), int(m.group(1).replace(",", "")) if m else 0

    @staticmethod
    def why(rc, err):
        line = next((ln for ln in err.splitlines() if ln.strip() and not ln.startswith("rsync error:")), err.strip())
        return "시한을 넘겼다" if rc == 124 else f"rsync rc {rc}: {' '.join(line.split())[:200]}"

    def due(self, what):
        return self.notes["days"].get(what) != self.day

    def done_today(self, what):
        self.notes["days"][what] = self.day
        _write_notes(self.notes)

    def _bin(self, dest):
        return ("--delete", "--backup", "--backup-dir=" + "../" * (dest.count("/") + 1) + f"trash/{self.day}/{dest}")

    def tree(self, src, dest):
        """폴더 하나를 보내고, 하루 한 번(또는 폴더였던 이름이 파일이 됐을 때 바로) 따라 지운다. 보낸 바이트를 준다."""
        ends = (src.rstrip("/") + "/", f"{self.target}:{dest}/")
        rc, err, size = self.rsync(*SEND, *ends)
        blocked = rc == 23 and _BLOCKED_RE.search(err)
        # 통째로 빈 폴더는 따라 지우지 않는다 — 떼어진 디스크도 빈 폴더로 보인다.
        if blocked or (rc in RSYNC_OK and self.due(dest) and any(os.scandir(src))):
            rc, err, _ = self.rsync(*KEEP, *self._bin(dest), *ends)
            if rc in RSYNC_OK:
                self.done_today(dest)
        if rc not in RSYNC_OK:
            raise Failed(f"{dest}: {self.why(rc, err)}")
        return size

    def many(self, pairs):
        """`(원본, 자리)` 여럿 — 하나가 져도 나머지를 보내고, 진 것이 있으면 모아서 던진다."""
        total, bad = 0, []
        for src, dest in pairs:
            try:
                total += self.tree(src, dest)
            except Failed as e:
                bad.append(str(e))
        return total, bad

    # -- 차례 --

    def connect(self):
        rows = pcs.rows(self.conn)
        self.far = any(r["jobs"] == "session" and r["ssh"] != "local" for r in rows)
        row = next((r for r in rows if r["name"] == self.pc), None)
        if row is None or row["ssh"] == "local":
            import repo_state       # 함수 안 — 조사 도우미만 쓴다
            raise Stop(f"등록 안 된 PC: {self.pc}" if row is None else f"{repo_state.josa(self.pc, '은', '는')} 이 PC 다")
        self.target = row["ssh"]
        reply = pcs.call(self.target, ["version"])
        if reply.kind != "ok":
            raise Stop(f"PC 에 닿지 않는다({reply.kind}): {' '.join(reply.err.split())[:200]} — `bin/pc check {self.pc}` 로 본다")
        if (reply.data.get("version") or 0) < pcs.COPY_AGENT_MIN:
            raise Stop(f"PC 쪽 프로그램이 판 {reply.data.get('version')} 이다 — 판 {pcs.COPY_AGENT_MIN} 이 있어야 한다. "
                       f"`bin/pc check {self.pc}` 가 찍는 명령으로 바꾼다")
        try:
            room = self.ask(["copy-begin"])
        except Failed as e:
            raise Stop(str(e)) from None
        copystate.watched(self.pc, room.get("watch"))
        self.repos = repos()
        need = self.need(room["free"])
        if room["free"] < need:
            raise Stop(f"{self.pc} 의 디스크가 모자란다 — 남은 것 {room['free'] / 1e9:.0f}GB, 있어야 할 것 {need / 1e9:.0f}GB")
        return "", None

    def need(self, free):
        """있어야 할 여유. 첫 사본이면 보낼 양의 어림을 더한다 — 끊긴 첫 사본이 이미 놓은 만큼은 뺀다."""
        if copystate.status(self.pc, self.now)["ok_at"] is not None:
            return MIN_FREE
        if not isinstance(self.notes.get("free0"), int):
            self.notes["free0"] = free
            _write_notes(self.notes)
        size = sum(_tree_bytes(p) for _n, p in talk_places())
        size += sum(_tree_bytes(_git_out(r["path"], "rev-parse", "--path-format=absolute", "--git-common-dir") or r["path"]) for r in self.repos)
        for kind, _name, path, _t in state_backup.sources():
            size += _tree_bytes(path) if kind == "tree" else DB_COPIES * (os.path.getsize(path) if os.path.exists(path) else 0)
        return MIN_FREE + max(0, size - max(0, self.notes["free0"] - free))

    def program(self):
        """되살리는 프로그램을 맨 먼저 놓는다 — 첫 회차가 몇 시간 도는 사이에 죽어도 온 것까지는 되살린다."""
        with self.stage() as tmp:
            path = os.path.join(tmp, "console-copy")
            shutil.copy2(consolecopy_restore.__file__, path)
            os.chmod(path, 0o755)
            shutil.copy2(os.path.join(os.path.dirname(os.path.abspath(__file__)), "copywatch.py"), tmp)
            rc, err, size = self.rsync(*SEND, tmp + "/", f"{self.target}:bin/")
        if rc not in RSYNC_OK:
            raise Failed(self.why(rc, err))
        return "", size

    @contextlib.contextmanager
    def stage(self):
        """보낼 것을 잠깐 두는 자리(0700). 앞 회차가 끊겨 남긴 것부터 비운다."""
        top = _home("stage")
        shutil.rmtree(top, ignore_errors=True)
        os.makedirs(top, mode=0o700)
        try:
            yield top
        finally:
            shutil.rmtree(top, ignore_errors=True)

    def snap(self):
        """떠 두기. 워크트리 하나를 못 뜬 것은 알리기만 한다 — 늘 이상한 워크트리 하나가 모든 회차를 빨갛게 만들지 않게."""
        if not self.repos:
            raise Failed("등록한 저장소를 하나도 못 읽었다")
        me, bad = local_name(self.conn), []
        have = {r["key"] for r in self.repos} | set(config.MERGE_REPOS)
        odd = [f"{k} 는 안 보낸다({config.repo_problem(k) or '등록을 못 읽었다'})"
               for (k,) in self.conn.execute("SELECT key FROM repo ORDER BY key") if k not in have]
        for r in self.repos:
            try:
                rows = wipsnap.snapshot_repo(r["path"], me, base=r["base"] or None)
            except Exception as e:                              # noqa: BLE001 — 저장소 하나가 져도 나머지를 뜬다
                bad.append(f"{r['key']}: {' '.join(str(e).split())[:200]}")
                continue
            self.worktrees += [dict(w, repo=r["key"]) for w in rows]
            lost = [w for w in rows if w["error"]]
            if lost and len(lost) == len(rows):
                bad.append(f"{r['key']}: 하나도 못 떴다({lost[0]['error']})")
                continue
            odd += [f"{r['key']}:{w['id']}({w['error']})" for w in lost]
            try:
                wipsnap.prune(r["path"], me, r["base"] or None)
            except wipsnap.WipError as e:
                odd.append(f"{r['key']} 옛것 걷기({e})")
        said = f"빠진 것 {len(odd)}: {', '.join(odd[:3])}{' …' if len(odd) > 3 else ''}" if odd else ""
        if bad:
            raise Failed(" · ".join(bad + ([said] if said else [])))
        return said, None

    def db(self):
        bad = []
        with self.stage() as tmp:
            for kind, name, path, tables in state_backup.sources():
                if kind != "db":
                    continue
                self.dbs.append({"name": name, "path": _of_console(path)})
                to = os.path.join(tmp, name)
                try:
                    got = state_backup._copy_db(path, to, tables)
                except Exception as e:                          # noqa: BLE001 — DB 하나가 져도 나머지를 보낸다
                    got, why = None, f"{type(e).__name__}: {e}"[:200]
                else:
                    why = "파일이 없다" if got is None else "" if got["ok"] else (
                        f"뜬 것이 검사에 졌다({got['integrity'][:1]} {got['row_mismatch'] or got['missing_tables']})")
                if why:
                    bad.append(f"{name}: {why}")
                    with contextlib.suppress(FileNotFoundError):
                        os.unlink(to)
            rc, err, size = self.rsync(*SEND, tmp + "/", f"{self.target}:db/cur/")
        if rc not in RSYNC_OK:
            bad.append(self.why(rc, err))
        if bad:
            raise Failed(" · ".join(bad))
        return "", size

    def secrets(self):
        if chosen(self.conn) != self.pc:
            return "설정이 다른 PC 로 바뀌어 놓지 않았다", None
        if copystate.status(self.pc, self.now)["secrets_lost"]:
            raise Failed(f"상태 파일이 깨져 무엇을 놓았는지 모른다 — `bin/console-copy --secrets {self.pc}` 를 다시 친다")
        placed, bad = place_secrets(self.conn, self.pc, self.target, now=time.time(), only_changed=True)
        if bad:
            raise Failed(" · ".join(bad))
        return "다시 놓음: " + ", ".join(placed) if placed else "", None

    def state(self):
        trees = [(n, p) for kind, n, p, _t in state_backup.sources() if kind == "tree"]
        broken = state_backup.plugin_failures()
        gone = [n for n, p in trees if not os.path.isdir(p)]
        self.trees = [{"name": n, "path": _of_console(p)} for n, p in trees if os.path.isdir(p)]
        # 배포된 바깥 플러그인 — 그 커밋을 저장소에서 되짚지 않고 도는 그대로를 보낸다
        more = [(f"plugins-{i}", p) for i, p in enumerate(map(os.path.abspath, config.plugin_path())) if os.path.isdir(p)]
        self.trees += [{"name": n, "path": p} for n, p in more]
        size, bad = self.many([(p, "state/" + n) for n, p in trees + more if os.path.isdir(p)])
        with self.stage() as tmp:
            for n in LOOSE:
                with contextlib.suppress(FileNotFoundError):
                    src = wdhome.path(n)
                    shutil.copytree(src, os.path.join(tmp, n), symlinks=True) if os.path.isdir(src) else shutil.copy2(src, tmp)
            if os.listdir(tmp):
                self.trees.append({"name": "loose", "path": "."})
                try:
                    size += self.tree(tmp, "state/loose")
                except Failed as e:
                    bad.append(str(e))
        bad += [f"플러그인 {n} 의 자리를 모른다({' '.join(str(why).split())[:120]})" for n, why in broken.items()]
        if bad:
            raise Failed(" · ".join(bad))
        return f"여기 없어 안 보낸 것: {', '.join(gone)}" if gone else "", size

    def push(self, repo, prune):
        """저장소 하나의 모든 ref 를 민다 → `(rc, 까닭)`. 훅과 곁들여 미는 설정은 끈다."""
        path, key = repo["path"], repo["key"].lower()
        if not REPO_KEY_RE.fullmatch(key):
            return -1, "사본 PC 가 못 받는 저장소 이름이다"
        specs = ["+refs/*:refs/*"]
        # git 은 `refs/stash` 를 안 보내고, 둘째부터의 stash 는 reflog 에만 있다.
        for n, sha in enumerate(_git_out(path, "stash", "list", "--format=%H").split()):
            specs.append(f"+{sha}:refs/kept/stash" + (f"-{n}" if n else ""))
        specs += _twice(path) if self.far else []
        ssh = shlex.join([config.PC_SSH_BIN, "-i", config.PC_SSH_KEY, *pcs.PUSH_SSH_OPTS])
        argv = ["git", "-C", path]
        for c in ("core.hooksPath=/dev/null", "push.gpgSign=false", "push.recurseSubmodules=no", "push.followTags=false", "gc.auto=0"):
            argv += ["-c", c]
        argv += ["push", "--porcelain", "--no-verify", *(["--prune"] if prune else []),
                 f"{self.target}:.local/share/watchdog-pc/copy/repo/{key}.git", *specs]
        try:
            p = subprocess.run(argv, env=_git_env(GIT_SSH_COMMAND=ssh, GIT_SSH_VARIANT="ssh"), stdin=subprocess.DEVNULL,
                               capture_output=True, text=True, errors="replace", timeout=self.left())
        except subprocess.TimeoutExpired:
            return 124, "시한을 넘겼다"
        no = [ln for ln in p.stdout.splitlines() if ln.startswith("!")]
        tail = no or [ln for ln in p.stderr.splitlines() if ln.startswith(("fatal:", "error:", "remote:"))] or p.stderr.splitlines()
        return p.returncode, (f"거절된 ref {len(no)}: " if no else "") + " ".join((tail or [str(p.returncode)])[0].split())[:200]

    def push_all(self):
        bad = []
        for r in self.repos:
            what = "repo/" + r["key"]
            prune = self.due(what)
            rc, why = self.push(r, prune)
            if rc == 1 and not prune:        # 브랜치 `a` 가 `a/b` 로 바뀌면 옛 것을 지워야 들어간다
                prune = True
                rc, why = self.push(r, prune)
            if rc:
                bad.append(f"{r['key']}: {why}")
            elif prune:
                self.done_today(what)
        if bad or not self.repos:
            raise Failed(" · ".join(bad) or "등록한 저장소를 하나도 못 읽었다")
        return "", None

    def running_issues(self):
        dirs = _issue_dirs()
        busy, known = running(self.conn, {n for n, _k, _d in dirs})
        files = {"proof": [], "scratch": []}
        for n in sorted(busy):
            got, skipped = _issue_files([(k, d) for i, k, d in dirs if i == n])
            for k in files:
                files[k] += got[k]
            self.issues.append({"id": n, "skipped": skipped[:NAMES_MAX], "skipped_count": len(skipped)})
        total, bad = 0, []
        for kind, top in (("proof", showreg.PROOF_ROOT), ("scratch", scratch_root())):
            if not os.path.isdir(top):
                continue
            keep = [d for i, k, d in dirs if k == kind and i in busy]
            try:
                total += self.picked(kind, top, files[kind], keep, known)
            except Failed as e:
                bad.append(str(e))
        if not known:
            bad.append("세션 등록부를 못 읽어 산 세션을 모른다 — 안 도는 것을 치우지 않았다")
        if bad:
            raise Failed(" · ".join(bad))
        cut = [i["id"] for i in self.issues if i["skipped_count"]]
        return f"이슈 {len(busy)}" + (f" · 다 담지 않은 이슈: {', '.join(f'#{i}' for i in cut)}" if cut else ""), total

    def picked(self, kind, top, files, keep, known):
        """도는 이슈의 파일만 `kind/` 로 보내고, 하루 한 번 안 도는 이슈의 폴더와 지운 파일을 따라 지운다."""
        ends = (top.rstrip("/") + "/", f"{self.target}:{kind}/")
        data = b"".join(os.fsencode(f) + b"\0" for f in sorted(files))

        def go():
            return self.rsync(*SEND, "--ignore-missing-args", "--files-from=-", "--from0", f"--max-size={FILE_MAX >> 20}m", *ends, data=data) if files else (0, "", 0)
        rc, err, size = go()
        blocked = [m.group(1) for m in map(_BLOCKED_RE.search, err.splitlines()) if m] if rc == 23 else []
        if blocked and self.sweep(kind, ends, keep, known, blocked)[0] in RSYNC_OK:
            rc, err, size = go()
        if rc in RSYNC_OK and known and self.due(kind):
            rc, err = self.sweep(kind, ends, keep, known)
            if rc in RSYNC_OK:
                self.done_today(kind)
        if rc not in RSYNC_OK:
            raise Failed(f"{kind}: {self.why(rc, err)}")
        return size

    def sweep(self, kind, ends, keep, known, hide=()):
        """여기 없는 것만 따라 지운다(새로 보내지 않는다). `keep` 밖의 폴더와 `hide` 는 여기 없는 것으로 친다. 무엇이 도는지 모르면
        (`known` 이 거짓) `keep` 밖의 폴더는 그대로 둔다."""
        rules = [f"H /{_literal(h)}" for h in hide] + [f"S /{_escape(d)}/***" for d in keep] + ["H /*" if known else "- /*"]
        with self.stage() as tmp:
            path = os.path.join(tmp, "rules")
            with open(path, "wb") as f:
                f.write(b"".join(os.fsencode(r) + b"\0" for r in rules))
            rc, err, _ = self.rsync(*KEEP, "--existing", "--ignore-existing", *self._bin(kind), "--from0", f"--filter=merge {path}", *ends)
        return rc, err

    def talks(self):
        places = talk_places()
        size, bad = self.many([(p, "projects/" + n) for n, p in places])
        if bad or not places:
            raise Failed(" · ".join(bad) or "대화 기록 폴더를 못 찾았다")
        return "", size

    def keep(self):
        """DB 를 못 보냈으면 굳히지 않는다 — 반만 새것인 벌이 멀쩡한 벌을 밀어낸다."""
        if not self.ok("DB"):
            return "DB 를 못 보내 건너뛰었다", None
        try:
            self.ask(["copy-keep", time.strftime("%Y%m%d-%H%M%S", time.localtime(self.now))], timeout=600)
        except Failed as e:
            if "이미 있다" not in str(e):
                raise
        return "", None

    def manifest(self):
        bad = [j.name for j in self.jobs if not j.ok]
        before = copystate.status(self.pc, self.now)["ok_at"]
        by_key = {w["repo"]: w for w in self.worktrees if w["id"] == wipsnap.MAIN_ID}
        return {"version": 1, "at": self.now, "when": time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(self.now)),
                "complete": not bad, "failed": bad, "ok_at": before if bad else self.now,
                "host": socket.gethostname(), "pc": local_name(self.conn), "home": os.path.expanduser("~"),
                "console_home": _of_home(wdhome.root()), "code": _code_commit(),
                "owner": dict(zip(("gen", "name"), owner.mine())), "units": units(), "reach": reach(self.conn), "ssh": ways(self.conn), "copy_pc": self.pc,
                "dbs": self.dbs, "trees": self.trees,
                "projects": [{"name": n, "path": _of_home(p)} for n, p in talk_places()],
                "proof": _of_home(showreg.PROOF_ROOT), "scratch": _of_home(scratch_root()),
                "repos": [{"key": r["key"].lower(), "path": _of_home(r["path"]), "base": r["base"],
                           "branch": (by_key.get(r["key"]) or {}).get("branch"),
                           "url": clean_url(_git_out(r["path"], "config", "--get", "remote.origin.url"))} for r in self.repos],
                "worktrees": [dict(w, repo=w["repo"].lower(), path=_of_home(w["path"]), skipped=w["skipped"][:NAMES_MAX],
                                   skipped_count=len(w["skipped"])) for w in self.worktrees],
                "issues": self.issues, "secrets": [{"name": s.name, "path": _of_console(s.path)} for s in secret_files(self.conn)]}

    def done(self):
        """요약. 진 걸음이 있어도 보낸다 — 되살릴 때 무엇이 빠졌는지와 워크트리의 지금 목록이 필요하다."""
        self.ask(["copy-done"], json.dumps(self.manifest(), ensure_ascii=True).encode())
        return "", None

    def tidy(self):
        """하루 한 번 사본 PC 의 손질. 못 띄운 것은 사본이 낡은 것이 아니라 알리기만 한다."""
        if not self.due("tidy"):
            return "", None
        try:
            self.ask(["copy-tidy"])
        except Failed as e:
            return str(e), None
        self.done_today("tidy")
        return "", None

    def go(self):
        self.step("PC", self.connect)
        self.step("되살리는 프로그램", self.program)
        self.step("떠 두기", self.snap)
        self.step("DB", self.db)
        st = copystate.status(self.pc, self.now)
        if st["secrets"] is not None or st["secrets_lost"]:
            self.step("비밀값", self.secrets)
        self.step("상태 파일", self.state)
        self.step("저장소", self.push_all)
        self.step("증거와 임시 자리", self.running_issues)
        self.step("대화 기록", self.talks)
        self.step("DB 벌", self.keep)
        self.step("요약", self.done)
        self.step("손질", self.tidy)


def send(now=None):
    """사본 한 회차 → `(다 됐나, 한 줄)`. 부르는 쪽이 `_try_lock` 을 쥔다."""
    now = time.time() if now is None else now
    conn = tracker.connect()
    try:
        pc = chosen(conn)
        if not pc:
            return True, "설정 「사본을 둘 PC」 가 「없음」이라 보내지 않았다"
        copystate.begin(pc, now)
        r, error = _Round(conn, pc, now), ""
        try:
            with contextlib.suppress(Stop):
                r.go()
        except Exception as e:                                  # noqa: BLE001 — 걸음 밖에서 져도 회차를 닫는다
            error = f"{type(e).__name__}: {e}"[:300]
        bad = [j for j in r.jobs if not j.ok]
        ok = not bad and not error
        copystate.finish(time.time(), ok, error)
        return ok, f"{pc} 에 사본을 보냈다" if ok else f"{pc} 사본이 다 못 갔다 — " + (error or f"{bad[0].name}: {bad[0].note}")
    finally:
        conn.close()


# ── 띄우기 ───────────────────────────────────────────────────────────────

def _is_active():
    p = subprocess.run(["systemctl", "--user", "is-active", UNIT], capture_output=True, text=True, timeout=30)
    return (p.stdout or "").strip().splitlines()[-1:] in (["active"], ["activating"], ["deactivating"])


def _unit_argv(child, log):
    argv = ["systemd-run", "--user", f"--unit={UNIT}", "--collect",
            f"--property=StandardOutput=append:{log}", f"--property=StandardError=append:{log}",
            "--property=Nice=19", "--property=IOSchedulingClass=idle", f"--property=RuntimeMaxSec={RUN_MAX_SEC}"]
    argv += [f"--setenv={k}" for k in sorted(os.environ)
             if (k.startswith(_ENV_PREFIX) or k in _ENV_MORE) and not k.endswith(_ENV_NOT)]
    return argv + [f"--working-directory={config.WD_DIR}", "--", *child]


def run_batch():
    """배치가 부르는 자리 — 회차 하나를 자식 유닛으로 띄우고 바로 `(띄웠나, 한 줄)`. 설정이 비었으면 아무것도 안 한다.

    유닛으로 떼는 까닭과 systemd 없는 자리의 길은 `usagescan.run_batch` 와 같다."""
    conn = tracker.connect()
    try:
        if not chosen(conn):
            return True, "설정 「사본을 둘 PC」 가 「없음」이라 보내지 않았다"
    finally:
        conn.close()
    held = _try_lock()
    if held is None:
        return True, "이미 도는 회차가 있다"
    held.close()                                        # 살펴보기만 했다 — 자식이 다시 쥔다
    log = _home("send.log")
    with contextlib.suppress(OSError):
        if os.path.getsize(log) > LOG_MAX_BYTES:
            os.replace(log, log + ".1")
    child = [sys.executable, os.path.join(config.WD_DIR, "consolecopy.py"), "--now"]
    if not claude_run.systemd_user_ok():
        import merge_queue                              # 지연 import — merge_queue 가 batch 를 거쳐 이 모듈에 닿는다
        if not merge_queue._spawn_detached(config.WD_DIR, ["nice", "-n", "19", *child], log_path=log, who="consolecopy.run_batch"):
            return False, "떼어 띄우기 실패(systemd 사용자 인스턴스 없음)"
        return True, "보내기 시작 — 떼어 띄움(systemd 사용자 인스턴스 없음)"
    try:
        subprocess.run(["systemctl", "--user", "reset-failed", UNIT], capture_output=True, timeout=30)
        if _is_active():
            return True, f"이미 도는 중 — 유닛 {UNIT}"
        p = subprocess.run(_unit_argv(child, log), capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as e:
        return False, f"사본 유닛을 못 띄웠다: {type(e).__name__}"
    if p.returncode != 0:
        return False, f"사본 유닛 기동 실패(rc={p.returncode}): {(p.stderr or p.stdout or '').strip()[:150]}"
    return True, f"보내기 시작 — 유닛 {UNIT}"


# ── CLI ──────────────────────────────────────────────────────────────────

def _now_cli():
    held = _try_lock()
    if held is None:
        print("이미 도는 회차가 있다 — 끝낸다")
        return 0
    with held:
        ok, line = send()
    print(line)
    return 0 if ok else 1


def _status_cli():
    now, conn = time.time(), tracker.connect()
    try:
        st = copystate.status(chosen(conn), now)
    finally:
        conn.close()
    if not st["on"]:
        print("꺼짐 — 설정 「사본을 둘 PC」 가 「없음」이다")
        return 0
    age = consolecopy_restore.age
    last = f"{age(now - st['ok_at'])} 전" if st["ok_at"] is not None else "아직 없다"
    print(f"사본 PC {st['pc']} · 마지막으로 다 된 사본 {last}" + (" · 늦다" if st["late"] else ""))
    if st["started"]:
        print(("도는 중" if st["running"] else "마지막 회차") + f" — {age(now - st['started'])} 전에 시작")
    for s in st["steps"]:
        size = f" {s['bytes'] / 1e6:.1f}MB" if s.get("bytes") else ""
        print(f"  {'됨' if s['ok'] else '짐'} {s['name']} {s.get('secs') or 0}초{size}" + (f" — {s['err']}" if s.get("err") else ""))
    if st["error"]:
        print(f"까닭: {st['error']}")
    print("비밀값: " + (", ".join(sorted(st["secrets"])) if st["secrets"] else f"안 놓았다 — `console-copy --secrets {st['pc']}`"))
    return 1 if st["late"] else 0


def _secrets_cli(pc):
    conn, now = tracker.connect(), time.time()
    try:
        want = chosen(conn)
        if pc != want:
            print(f"거절: 설정 「사본을 둘 PC」 는 {want or '「없음」'} 이다. {pc} 에는 놓지 않는다", file=sys.stderr)
            return 2
        r = _Round(conn, pc, now)
        row = pcs.get(conn, pc)
        if row is None or row["ssh"] == "local":
            print(f"거절: 등록 안 된 PC 다: {pc}", file=sys.stderr)
            return 2
        r.target = row["ssh"]
        try:
            if (r.ask(["version"]).get("version") or 0) < pcs.COPY_AGENT_MIN:
                raise Failed(f"PC 쪽 프로그램이 낡았다 — `bin/pc check {pc}` 가 찍는 명령으로 바꾼다")
        except Failed as e:
            print(f"못 했다: {e}", file=sys.stderr)
            return 1
        placed, bad = place_secrets(conn, pc, r.target, now=now, only_changed=False)
    finally:
        conn.close()
    print(f"{pc} 에 놓은 것 {len(placed)}: {', '.join(placed) or '없음'}")
    for why in bad:
        print(f"못 놓은 것 — {why}", file=sys.stderr)
    return 1 if bad or not placed else 0


def _worktree_here(name, to):
    """이 PC 의 저장소에 떠 둔 것으로 — 저장소를 복제하지 않고 워크트리를 하나 더 단다."""
    cr = consolecopy_restore
    here = {r["key"].lower(): r["path"] for r in repos()}
    if not here:
        raise cr.Refused("등록한 저장소가 없다")
    row = cr.pick([w for k, g in here.items() for w in cr.snapped(k, g)], here, name)
    to = os.path.abspath(os.path.expanduser(to or cr.folder(row)))
    cr.need_empty(to)
    branch, sha, note = cr.stand(row)
    if branch and f"branch refs/heads/{branch}" in cr.git(row.git, "worktree", "list", "--porcelain")[1].splitlines():
        note, branch = f"브랜치 {branch} 는 다른 워크트리에 꺼내져 있어 브랜치 없이(detached) 세웠다", None
    cr.git(row.git, "worktree", "add", "-q", "--no-checkout", *([to, branch] if branch else ["--detach", to, sha]))
    try:
        cr.spread(to, row.commit or sha)
    except BaseException:
        cr.git(row.git, "worktree", "remove", "--force", to, ok=(0, 128))
        raise
    cr.told(row, to, note)
    return 0


def main(argv=None):
    ap, act = consolecopy_restore.parser()
    ap.description = "관제소의 사본을 다른 PC 에 보내고 되살린다."
    act.add_argument("--now", action="store_true", help="사본 한 회차를 지금 보낸다")
    act.add_argument("--status", action="store_true", help="마지막 사본의 때와 걸음을 본다(늦으면 종료코드 1)")
    act.add_argument("--secrets", metavar="PC", help="비밀값을 사본 PC 에 놓는다 — 이름만 찍는다")
    args = list(sys.argv[1:] if argv is None else argv)
    a = ap.parse_args(args)
    if a.now:
        return _now_cli()
    if a.status:
        return _status_cli()
    if a.secrets is not None:
        return _secrets_cli(a.secrets)
    try:
        if a.worktree is not None and not a.copy:
            return _worktree_here(a.worktree, a.to)
        root = consolecopy_restore.find_root(a.copy)
        if root:
            return consolecopy_restore.run(a, root)
    except (consolecopy_restore.Refused, OSError) as e:
        print(f"못 했다: {e}", file=sys.stderr)
        return 2
    print("이 PC 에는 사본이 없다. 사본 PC 에서 아래를 친다:\n")
    print(f"python3 {consolecopy_restore.DEFAULT_ROOT}/bin/console-copy {shlex.join(args)}")
    return 2


if __name__ == "__main__":
    import dbdoor
    dbdoor.beside("consolecopy")          # DB 파일을 그대로 베낀다 — DB 파일 곁에서 돈다 — DB 문을 안 지난다(이슈 #20676)
    sys.exit(main())
