"""pccode — 작업자 PC 에 관제소와 같은 코드를 준다(이슈 #20676 판 4, 설계서 7절 「배포」). 여기는 보내는 쪽이고, 받는 쪽은 `pcagent` 다.

작업자에서는 부탁의 자식(`errand.py`)과 거울(`feeder.py`), 세션이 부르는 `bin/` 의 명령, 세션 쪽 플러그인이 돈다. 배포 사본의 파일에
원본의 `bin/` 을 더한 것이 묶음 하나이고, `<PC 쪽 자리>/code-<지문>/` 에 풀려 `code` 링크로 불린다.

- **지문은 내용에서만 나온다**(`fingerprint`): 이름, 실행 비트, 바이트. 때와 자리와 주인은 안 센다. 배포마다 다른 `DEPLOYED_FROM` 과
  `docs/.status.json` 은 묶음에 없다.
- **비밀값은 묶음에 안 들어간다.** 뿌리에서는 아는 이름만 담고, 그 아래에서는 비밀의 이름과 심링크와 이 관제소의 비밀 파일과 바이트가 같은
  파일을 뺀다. 뺀 이름은 배포가 말한다.
- **바깥 플러그인**(`[plugins] path`)은 작업자에서 도는 배치의 몸통이 든 것(표식 `FAR_JOBS`, `farjobs`)만 `plugins/<이름>/` 으로 함께 간다. 그 칸의
  사이트 설정은 안 간다.
- **사이트 설정은 가려 쓴다**(`site_text`). `SITE_KEEP` 에 적은 칸만 가고, 새 칸은 시험이 어느 쪽인지 묻는다. 플러그인의 칸은 켠
  플러그인이 `FAR_SITE` 에 이름을 적은 것만 간다.
- **무엇을 보낼지는 배포가 정한다**(`prepare` 가 `want.json` 에). 다리가 그때그때 재면 아직 배포 안 한 원본의 `bin/` 과 옛 배포 사본이 섞인
  코드를 보낸다. 관제소의 주소도 함께 적지만, 콘솔이 뜨며 적은 것(`tell_console`)이 있으면 그것이 이긴다 — 듣는 주소는 배포 없이도 바뀌고, 배포와
  다리는 콘솔의 환경변수를 모른다.
- **앞 배포가 적은 것은 보낼 것이 아니다**(`placed`). 묶을 때의 배포 사본을 함께 적어 두고, 지금의 것과 다르면 적은 것이 없는 셈 친다.
  `prepare` 가 졌거나 안 불린 배포(작업자가 없던 동안, 팀 설치의 `bin/install`) 뒤에도 다리가 알아보고 다시 짓는다.

    python3 pccode.py prepare [--deploy 자리] [--src 자리]     # 묶음을 짓고 「이것을 보낸다」고 적는다
    python3 pccode.py watch                                    # 작업자마다 그 코드가 놓일 때까지 60초 본다"""
import argparse
import collections
import contextlib
import errno
import fcntl
import fnmatch
import gzip
import hashlib
import io
import json
import os
import re
import sys
import tarfile
import tempfile
import time

import config
import dbdoor
import farjobs
import owner
import pcagent
import sitecfg
import wdhome

TOP = "code"                                    # 묶음 안의 뿌리 이름(`pcagent.unpack_members` 가 받는 꼴)
PLACE = "~/.local/share/watchdog-pc/code"       # `<pcagent.ROOT>/code`. 홈 자리는 PC 마다 다를 수 있어 `~` 로 적는다
DIRS = (".claude-plugin", "assets", "claude-plugin", "diff-report", "docs", "plugins", "prompts", "secret-scrub", "web")
TOP_FILES = ("CLAUDE.md", "release.json", "release-notes.json")
SRC_FILES = ("diff-report/proof", "diff-report/serve")          # `watchdog proof`·`serve`. 배포 사본에는 없다
# 저장소 트리나 관제소 PC 에서만 뜻이 있는 명령(`bin/install` 의 `bin_skip` 과 팀 서버)
BIN_SKIP = frozenset({"deploy-console", "install", "publish", "claude-test", "regen-msr-subset", "uninstall", "watchdog-server"})
REGISTER = "plugin-register.sh"                  # 세션 쪽 플러그인을 등록하는 글. `bash <이것> <code 링크의 자리>`
SKIP_DIRS = frozenset({"tests", "__pycache__", "node_modules"})
MUST = ("errand.py", "feeder.py", "config.py", "bin/watchdog", "bin/issue-log", "claude-plugin/.claude-plugin/plugin.json",
        ".claude-plugin/marketplace.json")                      # 하나라도 없으면 반쯤 놓인 배포 사본이다
# `fileview` 의 비밀 이름에 더하는 것
SECRET_MORE = ("*.crt", "*.cer", "*.properties", "id_*", "known_hosts", "authorized_keys", "*token", "token.*")
SECRET_FILE_MAX = 1 << 20
# 이름만 비밀 꼴인 관제소 명령(이슈 #20726) — 빼면 작업자 PC 의 세션에 그 명령이 없다. 내용이 비밀 파일과 같으면 그래도 뺀다
NOT_SECRET = frozenset({"bin/issue-secret"})
KEEP = 2                                        # 묶음은 지금 것과 그 앞 것만 둔다
WATCH_SEC, AWAY_SEC, LOOK_SEC = 60, 15, 1       # 놓이기를 기다리는 시간 · 안 이어진 PC 를 기다리는 시간

SITE_HEAD = pcagent.CODE_SITE_HEAD
# 작업자에서 도는 명령과 훅과 부탁의 몸통이 읽는 칸. 비밀값도 관제소 PC 의 자리도 아니다.
SITE_KEEP = ("me.name", "me.email", "instance.name", "console.legacy_urls", "console.base_path", "claude.bin", "notify.sinks", "merge.default_repo",
             "repos.neutral_dir", "code.repos", "code.server_url", "issue.id_ceiling", "team.url", "paths.ctx_cmd")
# 안 보내는 칸(그 아래 전부). 콘솔과 배치만 읽거나, 작업자에 없는 파일의 자리이거나, 작업자가 몰라야 하는 값이다.
SITE_DROP = ("auth", "backup", "claude.wrapper", "code.latest_worktree", "console.cookie_secure", "console.mode", "console.prebuild", "console.python",
             "console.redirect", "console.serve_python", "dashboard", "field", "firebase", "instance.issue_start", "links", "menu", "migrate", "paths.personal_src", "pc", "pcrun",
             "plugins", "publish", "repo_suggest", "repos", "retention", "search", "server", "team.promote_without_asking", "team.token_file",
             "team_portal", "tls", "usage", "work_hours")

FAR_SITE = "FAR_SITE"           # 플러그인 폴더의 표식 — 한 줄에 하나씩 적은 제 칸만 `plugins` 의 예외로 간다. 작업자에서 도는 그 플러그인의 몸통이 읽는 칸이다

Row = collections.namedtuple("Row", "name path exe digest")     # path 가 바이트면 자리가 아니라 여기서 지은 내용이다
Want = collections.namedtuple("Want", "code path facts")        # facts 는 관제소의 주소 `{"url", "bind", "port"}`


class Failed(Exception):
    """못 했다 — 까닭 한 줄. 비밀값을 담지 않는다."""


# ── 묶음 ────────────────────────────────────────────────────────────────────

def _home(*parts):
    return wdhome.path("run", "pc-code", *parts)


def _digest(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while part := f.read(1 << 20):
            h.update(part)
    return h.hexdigest()


def _register(src):
    """배포 스크립트에서 플러그인 등록 울타리와 그것이 부르는 함수를 떼어 혼자 도는 글로 만든다. 그 스크립트는 작업자에 안 보낸다 — 거기서 돌면
    받은 코드를 원본으로 삼는다."""
    with open(os.path.join(src, "bin", "deploy-console"), encoding="utf-8") as f:
        lines = f.read().splitlines()
    marks = [[i for i, s in enumerate(lines) if s.strip().startswith(m)] for m in ("# >>> plugin-register", "# <<< plugin-register", "_plugin_ver()")]
    if [len(m) for m in marks] != [1, 1, 1] or marks[0] > marks[1]:
        raise Failed(f"{src}/bin/deploy-console 에서 plugin-register 울타리를 못 뗐다")
    [a], [b], [ver] = marks
    return ("\n".join(["#!/usr/bin/env bash", "# bin/deploy-console 의 울타리 plugin-register 를 pccode.py 가 뗀 것이다. 거기서 고친다.", "set -euo pipefail",
                       'DST="$1"', 'cp_dst="$DST/claude-plugin"', 'WD_INST=""', lines[ver], *lines[a + 1:b]]) + "\n").encode("utf-8")


def _secrets():
    """→ `(비밀의 이름인가, 비밀 파일의 지문들)`."""
    import fileview             # 화면이 안 보여 주는 이름을 그대로 쓴다. 화면 모듈까지 실어 묶을 때만 싣는다
    import teamapi
    names = fileview.secret_names()
    push = os.environ.get("WATCHDOG_WEBPUSH_TOKEN_FILE") or sitecfg.section("webpush").get("token_file") or wdhome.path("webpush-token")
    known = {*fileview._secret_paths(), config.TLS_CERT, config.PC_SSH_KEY, config.PC_SSH_KEY + ".pub", teamapi.token_file(), push,
             *(wdhome.path(n) for n in ("service-token", "watchdog-mobile.jks", "mobile-signing.properties"))}
    digests = set()
    for p in known:
        p = os.path.expanduser(str(p or ""))
        with contextlib.suppress(OSError):
            if os.path.isfile(p) and 0 < os.path.getsize(p) <= SECRET_FILE_MAX:
                digests.add(_digest(p))

    def named(name):
        low = name.lower()
        return fileview.is_secret(name, None, paths=(), names=names) or any(fnmatch.fnmatchcase(low, g) for g in SECRET_MORE)
    return named, digests


def _walk(top, base):
    """`top/base` 아래의 `(상대 이름, 자리)`. 시험과 캐시와 숨은 이름은 안 낸다. 심링크 폴더는 내려가지 않고 이름만 낸다."""
    def broken(e):
        raise e
    for at, dirs, names in os.walk(os.path.join(top, base), onerror=broken):
        rel = os.path.relpath(at, top)
        links = [d for d in dirs if os.path.islink(os.path.join(at, d))]
        dirs[:] = sorted(d for d in dirs if d not in links and d not in SKIP_DIRS and (d == ".claude-plugin" or d[0] != "."))
        for n in [*links, *names]:
            if n[0] != "." and n != "conftest.py" and not n.endswith(".pyc") and not (rel == "diff-report" and n.startswith("test_")):
                yield f"{rel}/{n}", os.path.join(at, n)


def _copied(deploy_dir):
    """배포 사본에서 담을 `(이름, 자리)`."""
    found = [(n, os.path.join(deploy_dir, n)) for n in os.listdir(deploy_dir) if n.endswith(".py") and n != "conftest.py" and n[0] != "."]
    found += [(n, os.path.join(deploy_dir, n)) for n in TOP_FILES if os.path.lexists(os.path.join(deploy_dir, n))]
    for d in DIRS:
        if os.path.isdir(os.path.join(deploy_dir, d)):
            found += [x for x in _walk(deploy_dir, d) if x[0] not in SRC_FILES]
    return found


def _enabled():
    """켠 플러그인 `{이름: 자리}` — 물을 때마다 사이트 설정을 새로 읽는다. 다리는 배포보다 오래 살아서, 뜰 때의 목록으로 세면 목록을 바꾼 뒤의
    `placed` 가 새 프로세스의 `prepare` 와 영영 달라 묶음을 끝없이 다시 짓는다."""
    sitecfg.reset_for_tests()
    return config.enabled_plugin_dirs(configured=config.site_plugins())


def _far_plugins():
    """묶음에 함께 담는 바깥 플러그인 `{이름: 자리}` — 켠 것 가운데 배치의 몸통이 든 것."""
    core = os.path.join(config.WD_DIR, "plugins")
    return {n: d for n, d in _enabled().items()
            if os.path.dirname(d) != core and os.path.isfile(os.path.join(d, farjobs.MARK))}


def _carried():
    """바깥 플러그인에서 담을 `(이름, 자리)`."""
    return [(f"plugins/{name}", path) for d in _far_plugins().values() for name, path in _walk(os.path.dirname(d), os.path.basename(d))]


def _sourced(src):
    """원본에서 담을 `(이름, 자리)`."""
    return [x for x in _walk(src, "bin") if x[0].partition("/")[2] not in BIN_SKIP] \
        + [(n, os.path.join(src, n)) for n in SRC_FILES if os.path.lexists(os.path.join(src, n))]


def placed(deploy_dir, src):
    """지금 놓인 배포 사본의 표. 담을 파일의 이름, 크기, 고친 때로 센다(바이트는 안 읽는다. 1,000개에 2ms). 배포와 `bin/install` 은 옮기는 파일을 새로 쓰고,
    되돌리기는 고친 때까지 되살린다. 원본의 `bin/` 은 원본이 곧 배포 사본일 때만 센다 — 아니면 머지만 되고 배포 전인 것이 섞인다. 못 읽거나 사이트 설정이
    깨졌으면 빈 글."""
    h = hashlib.sha256()
    try:
        for name, path in sorted(_copied(deploy_dir) + _carried() + (_sourced(src) if os.path.realpath(src) == os.path.realpath(deploy_dir) else [])):
            st = os.lstat(path)
            h.update(f"{name}\0{st.st_size}\0{st.st_mtime_ns}\0{st.st_mode}\n".encode("utf-8", "surrogateescape"))
    except (OSError, sitecfg.SiteError):
        return ""
    return h.hexdigest()[:32]


def _sift(found):
    """`(이름, 자리)` 들 → `([Row], 뺀 이름들)`. 뺀 것은 비밀이거나 보통 파일이 아닌 것이다."""
    named, digests = _secrets()
    rows, left = [], []
    for name, path in sorted(found):
        if name not in NOT_SECRET and any(named(part) for part in name.split("/")) or os.path.islink(path) or not os.path.isfile(path):
            left.append(name)
            continue
        digest = _digest(path)
        if digest in digests:
            left.append(name)
        else:
            rows.append(Row(name, path, bool(os.stat(path).st_mode & 0o111), digest))
    return rows, left


def files(deploy_dir, src):
    """→ `([Row] 이름순, 뺀 이름들)`. 늘 안 담는 것(시험, 캐시)은 안 적는다."""
    rows, left = _sift(_copied(deploy_dir) + _carried() + _sourced(src))
    made = _register(src)
    return sorted([*rows, Row(REGISTER, made, False, hashlib.sha256(made).hexdigest())], key=lambda r: r.name), left


def source(src):
    """원본이 묶음에 더하는 것만 본다 → `{이름: 지문}`. 그 원본으로는 묶음을 못 지으면 `Failed`. 관제소를 옮기기 앞에 새 PC 에서 부른다(`console_move`) — 거기 배포 사본은 아직 없다."""
    src = os.path.normpath(os.path.expanduser(src))
    try:
        rows, _left = _sift(_sourced(src))
        made = _register(src)
    except (OSError, UnicodeError) as e:
        raise Failed(f"{getattr(e, 'strerror', None) or type(e).__name__}: {getattr(e, 'filename', None) or src}") from None
    got = {r.name: f"{r.digest} {int(r.exe)}" for r in rows} | {REGISTER: f"{hashlib.sha256(made).hexdigest()} 0"}
    if gone := [n for n in MUST if n.startswith("bin/") and n not in got]:
        raise Failed(f"{src} 에 {gone[0]} 이 없다")
    return got


def sent():
    """지금 작업자에 놓는 묶음에서 원본이 더한 것 → `{이름: 지문}`(`source` 와 같은 꼴). 배포할 때의 원본이라 그 뒤에 머지만 된 것은 안 섞인다. 적은 묶음이 없으면 None."""
    want = wanted()
    if want is None:
        return None
    try:
        with tarfile.open(want.path, "r:gz") as tf:
            rows = ((m.name.partition("/")[2], m) for m in tf if m.isfile())
            return {n: f"{hashlib.sha256(tf.extractfile(m).read()).hexdigest()} {int(bool(m.mode & 0o111))}" for n, m in rows
                    if n.startswith("bin/") or n in (*SRC_FILES, REGISTER)}
    except (OSError, tarfile.TarError, EOFError):
        return None


def fingerprint(rows):
    """`(이름, 실행 비트, 바이트의 sha256)` 들의 지문 — 폴더 이름 `code-<지문>` 이 된다. 받는 쪽이 푼 것으로 똑같이 센다."""
    return pcagent.code_print(rows)


def _print_of(rows):
    return fingerprint((r.name, r.exe, r.digest) for r in rows)


def _pack(rows, f):
    """묶음을 `f` 에 쓰고 **쓴 바이트의** 지문을 낸다 — 재고 나서 바뀐 파일이 옛 지문의 이름으로 담기지 않게."""
    done = []
    with gzip.GzipFile(filename="", fileobj=f, mode="wb", mtime=0) as gz, tarfile.open(fileobj=gz, mode="w", format=tarfile.PAX_FORMAT) as tf:
        for r in rows:
            data = r.path
            if not isinstance(data, bytes):
                with open(r.path, "rb") as fh:
                    data = fh.read()
            info = tarfile.TarInfo(f"{TOP}/{r.name}")
            info.size, info.mode = len(data), 0o755 if r.exe else 0o644
            tf.addfile(info, io.BytesIO(data))
            done.append(r._replace(digest=hashlib.sha256(data).hexdigest()))
    return _print_of(done)


@contextlib.contextmanager
def _locked():
    """묶음을 짓고 치우는 것은 한 번에 하나다."""
    os.makedirs(os.path.dirname(_home()), mode=0o700, exist_ok=True)
    os.makedirs(_home(), mode=0o700, exist_ok=True)
    fd = os.open(_home("lock"), os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _build(deploy_dir, src):
    try:
        rows, left = files(deploy_dir, src)
        gone = [n for n in MUST if n not in {r.name for r in rows}]
        if gone:
            raise Failed(f"작업자에 줄 코드에 {gone[0]} 이 없다 — 배포 사본({deploy_dir})이나 원본({src})이 온전하지 않다")
        code = _print_of(rows)
        path = _home(code + ".tgz")
        if not os.path.isfile(path):
            fd, tmp = tempfile.mkstemp(prefix=".new.", dir=_home())
            try:
                with os.fdopen(fd, "wb") as f:
                    if _pack(rows, f) != code:
                        raise Failed("작업자에 줄 코드가 묶는 사이에 바뀐다 — 배포가 도는 중인지 본다")
                os.replace(tmp, path)
            except BaseException:
                os.unlink(tmp)
                raise
    except (OSError, UnicodeError) as e:
        what = f"{e.strerror}: {e.filename}" if isinstance(e, OSError) and e.strerror else type(e).__name__
        raise Failed(f"작업자에 줄 코드를 못 묶었다({what})") from None
    _sweep(path)
    return code, path, left


def _sweep(keep):
    """지금 것과 가장 새 것 하나를 두고 지운다. 보내던 다리는 연 파일을 끝까지 읽는다. 짓다 죽은 자투리도 치운다(잠금 안이라 산 것이 아니다)."""
    with contextlib.suppress(OSError):
        rest = [e for e in os.scandir(_home()) if e.name.endswith(".tgz") and e.path != keep]
        rest.sort(key=lambda e: e.stat().st_mtime_ns, reverse=True)
        for p in [e.path for e in rest[KEEP - 1:]] + [e.path for e in os.scandir(_home()) if e.name.startswith(".new.")]:
            os.unlink(p)


def bundle(deploy_dir, src):
    """배포 사본과 원본의 `bin/` 을 한 묶음으로 → `(지문, tar.gz 의 자리)`. 같은 내용이면 있던 것을 낸다. 못 하면 `Failed`."""
    with _locked():
        return _build(deploy_dir, src)[:2]


# ── 작업자의 사이트 설정과 토큰 ─────────────────────────────────────────────

def facts():
    """지금 이 프로세스가 아는 관제소의 주소. 환경변수가 이긴 값이다 — 작업자는 그 환경변수를 모른다."""
    return {"url": config.cli_base(), "bind": config.CONSOLE_BIND, "port": config.CONSOLE_PORT}


def _console_path():
    return wdhome.path("run", "console-at.json")


def console_at():
    """콘솔이 마지막으로 뜨며 적은 제 자리. `facts` 의 꼴이고, 적은 적이 없거나 못 읽으면 None."""
    try:
        with open(_console_path(), encoding="utf-8") as f:
            d = json.load(f)
        return {"url": str(d["url"]), "bind": str(d["bind"]), "port": int(d["port"])}
    except (OSError, ValueError, LookupError, TypeError):
        return None


def _not_the_console():
    """이 콘솔의 자리를 작업자에게 알리면 안 되나. 상태 뿌리를 산 콘솔과 함께 쓰는 사본 콘솔이 적으면 작업자들이 모두 사본으로 간다. DB 를 딴 데로
    돌렸거나, 환경변수로 자리를 받았는데 다른 콘솔이 이미 돌면 사본이다."""
    import tracker
    if os.path.realpath(tracker.DB_PATH) != os.path.realpath(wdhome.path("tracker.db")):
        return True
    return bool(os.environ.get("OPS_SVC_HOST") or os.environ.get("OPS_SVC_PORT")) and dbdoor.another("콘솔")


def tell_console():
    """콘솔이 포트를 연 뒤 제 자리를 적는다 → 새로 적었나. 그대로면 파일에 손대지 않는다 — 다리는 이 파일이 바뀌면 작업자의 설정을 다시 맞추고, 자리가
    달라졌으면 다시 잇는다. 못 적어도 콘솔은 돈다."""
    try:
        at, path = facts(), wdhome.own_in_test(_console_path())
        if at == console_at() or _not_the_console():
            return False
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".console-at.", dir=os.path.dirname(path))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(at, f, ensure_ascii=False)
            os.replace(tmp, path)
        except BaseException:
            os.unlink(tmp)
            raise
    except OSError as e:
        print(f"[pccode] 콘솔의 자리를 못 적어 작업자의 명령이 옛 자리로 갈 수 있다: {e}", file=sys.stderr, flush=True)
        return False
    return True


def _tilde(v):
    if isinstance(v, list):
        return [_tilde(x) for x in v]
    me = os.path.expanduser("~").rstrip("/")
    return "~" + v[len(me):] if isinstance(v, str) and me and (v == me or v.startswith(me + "/")) else v


def _toml(v):
    if isinstance(v, list):
        return "[" + ", ".join(_toml(x) for x in v) + "]"
    if type(v) not in (str, int, bool):
        raise Failed(f"사이트 설정에 옮길 수 없는 꼴의 값이 있다({type(v).__name__})")
    return json.dumps(v, ensure_ascii=False).replace("\x7f", "\\u007f")     # 글과 참거짓과 정수는 JSON 의 글이 TOML 의 글이다


def _plugins():
    """작업자에서 켤 플러그인. 안 적으면 관제소가 끈 것까지 작업자의 명령이 켜 관제소의 DB 에 표를 깐다. 켜야 도는 것(`OFF_MARK`)은 설정을 안
    보내므로 뺀다."""
    core = os.path.join(config.WD_DIR, "plugins")
    far = _far_plugins()
    return [n for n, d in _enabled().items()
            if n in far or os.path.dirname(d) == core and not os.path.isfile(os.path.join(d, config.OFF_MARK))]


def _plugin_keys(name):
    """플러그인 `name` 이 작업자에 보내 달라고 적은 제 설정 칸(`FAR_SITE`). 표식이 없으면 없다."""
    try:
        with open(os.path.join(config.WD_DIR, "plugins", name, FAR_SITE), encoding="utf-8") as f:
            return [k for k in f.read().split() if re.fullmatch(r"[a-z][a-z0-9_]*", k)]
    except FileNotFoundError:
        return []


def site_text(at):
    """작업자의 `site.toml`. `at` 은 `facts` 의 꼴이다."""
    tables = {}

    def put(dotted, v):
        table, _, key = dotted.rpartition(".")
        tables.setdefault(table, {})[key] = v
    on = _plugins()
    for dotted in (*SITE_KEEP, *(f"plugins.{n}.{k}" for n in on for k in _plugin_keys(n))):
        v = sitecfg.get(dotted)
        if v not in (None, "", []):
            put(dotted, _tilde(v))
    # 직접 주소를 앞문이 가진 관제소가 묶인 자리는 그 PC 안의 일이다(`[console] redirect`) — 작업자가 읽으면 제 루프백을 콘솔로 안다
    for key in ("port", "url") if sitecfg.get("console.redirect") else ("bind", "port", "url"):
        put("console." + key, at[key])
    put("claude.run_ssh", "local")              # 그 PC 의 세션은 그 PC 가 띄운다
    put("paths.cli_bin", PLACE + "/bin")
    put("paths.deploy_dir", PLACE)
    put("plugins.enabled", on)
    return "\n".join([SITE_HEAD, *(ln for t in sorted(tables) for ln in ("", f"[{t}]", *(f"{k} = {_toml(v)}" for k, v in sorted(tables[t].items()))))]) + "\n"


def token_print():
    """지금 토큰의 지문. 다리가 바뀐 것을 알아보는 데만 쓰고 메모리에만 둔다 — 상태 파일과 로그에 적지 않는다. 못 읽거나 비었으면 빈 글."""
    try:
        return hashlib.sha256(_token().encode("utf-8")).hexdigest()[:16]
    except Failed:
        return ""


def _token():
    wdhome.refuse_live_in_test(config.TOKEN_PATH, "토큰 파일")
    try:
        with open(config.TOKEN_PATH, encoding="utf-8") as f:
            token = f.read().strip()
    except (OSError, UnicodeError) as e:
        raise Failed(f"관제소의 토큰 파일({config.TOKEN_PATH})을 못 읽었다: {errno.errorcode.get(getattr(e, 'errno', 0), type(e).__name__)}") from None
    if not token:
        raise Failed(f"관제소의 토큰 파일({config.TOKEN_PATH})이 비었다")
    return token


def handover(at):
    """작업자에 놓을 둘 `{"site", "token"}` 의 JSON 바이트. **표준 입력으로만 보낸다** — 인자, 로그, 예외 글, 파일에 싣지 않는다."""
    token = _token()
    return json.dumps({"site": site_text(at), "token": token}).encode("ascii")


# ── 보낼 것과 놓인 것 ───────────────────────────────────────────────────────

def _half(deploy_dir):
    """배포가 파일을 옮기는 중이거나 옮기다 죽었나 — 그동안 미완 표식에 글이 있다(`bin/deploy-console` 의 `rb_arm`)."""
    import deploymark
    with contextlib.suppress(OSError):
        return os.path.getsize(os.path.join(deploy_dir, deploymark.PENDING)) > 0
    return False


def deploy_lock_path():
    """`merge_worker.deploy_lock_path` 와 같은 자리. 머지 워커를 여기 싣지 않는다 — 배포가 파일을 옮기는 중에 부르면 반쯤 바뀐 모듈이 실린다."""
    return os.path.join(wdhome.default_root(), "merge-deploy.lock")


def deploying():
    """배포가 도는 중인가. `bin/deploy-console` 이 처음부터 끝까지 쥐는 락을 본다. `bin/install` 은 이 락이 없다."""
    with no_deploy(make=False) as free:
        return not free


@contextlib.contextmanager
def no_deploy(*, make=True):
    """배포가 그사이 시작하지 못하게 그 락을 함께(SH) 쥔다 → 쥐었나. 배포가 도는 중이면 거짓이다. `make` 가 거짓이면 없는 락 파일을 안 만든다."""
    path = deploy_lock_path()
    wdhome.refuse_live_in_test(path, "배포 락")
    try:
        f = open(path, "a" if make else "r", encoding="utf-8")
    except OSError:                                     # 락을 못 여는 PC 에는 배포도 없다
        yield True
        return
    with f:
        try:
            fcntl.flock(f, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
        else:
            yield True


def prepare(deploy_dir="", src=""):
    """묶음을 짓고 다리가 보낼 것으로 적는다 → `(지문, 뺀 이름들)`."""
    deploy_dir = os.path.normpath(os.path.expanduser(deploy_dir or config.DEPLOY_DIR or config.WD_DIR))
    src = os.path.normpath(os.path.expanduser(src or config.CLI_ROOT))
    with _locked():
        if _half(deploy_dir):
            raise Failed("배포가 파일을 옮기는 중이거나 옮기다 멈췄다 — 배포가 끝나야 작업자에 줄 코드를 짓는다")
        mark = placed(deploy_dir, src)
        code, _path, left = _build(deploy_dir, src)
        if not mark or placed(deploy_dir, src) != mark:
            raise Failed("작업자에 줄 코드가 묶는 사이에 바뀐다 — 배포가 도는 중인지 본다")
        fd, tmp = tempfile.mkstemp(prefix=".new.", dir=_home())
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"code": code, "facts": facts(), "deploy": deploy_dir, "src": src, "mark": mark}, f, ensure_ascii=False)
        os.replace(tmp, _home("want.json"))
    return code, left


def wanted():
    """마지막으로 적은 「보낼 것」 → `Want`. 적은 적이 없거나 묶음이 없거나 못 읽거나 그 뒤로 배포 사본이 바뀌었으면(`placed`)
    None 이고, 그러면 `prepare` 를 다시 한다."""
    try:
        with open(_home("want.json"), encoding="utf-8") as f:
            d = json.load(f)
        got = Want(d["code"], _home(d["code"] + ".tgz"), console_at() or {k: d["facts"][k] for k in ("url", "bind", "port")})
        if not d["mark"] or placed(d["deploy"], d["src"]) != d["mark"]:
            return None
    except (OSError, ValueError, LookupError, TypeError):
        return None
    return got if os.path.isfile(got.path) else None


def stamp():
    """「보낼 것」과 콘솔의 자리를 마지막으로 적은 때. 이것이 달라지면 다리가 다시 읽는다. 적은 적이 없는 쪽은 None."""
    def at(path):
        try:
            st = os.stat(path)
        except OSError:
            return None
        return st.st_mtime_ns, st.st_ino
    return at(_home("want.json")), at(_console_path())


def _lag(row, code):
    """다리의 상태 하나 → `(왜 아직인가, 이어져 있나)`. 그 코드가 놓였으면 까닭이 빈 글이다."""
    import pclink
    if not row["alive"] or row["state"] != pclink.LINKED:
        return "지금 닿지 않는다. 이어질 때 놓는다", False
    at = row.get("code") if isinstance(row.get("code"), dict) else {}
    if at.get("at") == code and not at.get("now") and not at.get("why"):
        return "", True
    asks = row.get("errand") if isinstance(row.get("errand"), dict) else {}
    return str(at.get("why") or not at.get("at") and asks.get("why") or "아직 옛 코드다. 다시 이어질 때 놓는다"), True


def watch(code, *, links=None, clock=time.monotonic, sleep=time.sleep):
    """작업자마다 `code` 가 놓일 때까지 `WATCH_SEC` 을 본다 → `{PC: 못 맞춘 까닭(맞췄으면 빈 글)}`. 안 이어진 PC 는 `AWAY_SEC` 까지만 기다린다."""
    import pclink
    begun = clock()
    while True:
        got = {r["name"]: _lag(r, code) for r in (links or pclink.links)() if r["name"] != pclink.LOOP}
        spent = clock() - begun
        if not any(why and spent < (WATCH_SEC if near else AWAY_SEC) for why, near in got.values()):
            return {pc: why for pc, (why, _near) in got.items()}
        sleep(LOOK_SEC)


def main(argv):
    p = argparse.ArgumentParser(prog="pccode.py", description="작업자 PC 에 줄 코드")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("prepare", help="묶음을 짓고 보낼 것으로 적는다")
    a.add_argument("--deploy", default="", help="배포 사본(기본은 사이트 설정의 것)")
    a.add_argument("--src", default="", help="bin/ 이 있는 원본(기본은 cli_bin 의 부모)")
    sub.add_parser("watch", help="작업자마다 그 코드가 놓였나 본다")
    a = p.parse_args(argv)
    owner.require("pccode")
    try:
        if a.cmd == "prepare":
            _code, left = prepare(a.deploy, a.src)
            if left:
                print(f"주의: 비밀값의 이름이거나 보통 파일이 아니어서 작업자에 안 보낸다 — {', '.join(left[:10])}"
                      + (f" 외 {len(left) - 10}개" if len(left) > 10 else ""), file=sys.stderr)
            return 0
        want = wanted()
        if want is None:
            raise Failed("작업자에 보낼 코드를 적은 것이 없다")
    except Failed as e:
        print(f"[pccode] {e}", file=sys.stderr)
        return 1
    for pc, why in sorted(watch(want.code).items()):
        if why:
            print(f"주의: 작업자 {pc} 의 코드를 못 맞췄다 — {why}", file=sys.stderr)
        else:
            print(f"작업자의 코드: {pc} — {want.code[:8]}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
