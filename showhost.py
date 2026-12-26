"""작업자 PC 가 제 것을 `/show` 로 내주는 쪽(이슈 #20676 판 5) — 열쇠를 적고, 적어 둔 것만 연다.

    등록   관제소 =부탁 `show_add`=> `add`·`drop`          run/show/<열쇠>.json
    열기   관제소 =창구 `show`·`place`=> `do_show`·`do_place`

여기가 **작업자의 어떤 폴더·파일·포트가 관제소 주소로 나가도 되는가**의 경계다. 관제소는 열쇠와 그 뒤의 경로만 보내고, 뿌리와 포트는 이 PC 가
적어 둔 것에서 온다. 등록할 때의 검사(`showreg.check_*`)와 열 때의 막이(`showreg.resolve`·`check_live`, `fileview.resolve_under`)는 관제소 PC 가 제
것에 쓰는 바로 그 함수다. 여는 것마다 다시 잰다. DB 는 안 연다."""
import contextlib
import fcntl
import json
import os
import select
import socket
import tempfile
import urllib.parse

import config
import fileview
import showreg
import wdhome
import wtread
from farside import Failed, Gone, Refused

FOLDER = ("run", "show")
CONNECT_SEC = 5
CHUNK = 1 << 16
ENTRIES_MAX = 20000             # 목록에 싣는 항목 — 넘으면 자르지 않고 거절한다
NO_FILE = "없는 파일이다"
WHY = {"far": "등록한 이름이 이제 그 PC 를 가리키지 않는다",
       "down": "그 포트에서 듣는 서버가 없다",
       "moved": "그 포트를 다른 폴더의 프로그램이 쥐고 있다",
       "console": "그 포트에 관제소나 팀 포털이 떠 있다",
       "unsure": "그 포트의 서버가 관제소인지 확인하지 못했다",
       "gone": "등록한 폴더(파일)가 그 자리에서 지워졌다"}


# ── 적어 둔 열쇠 ─────────────────────────────────────────────────────────────

def _path(key):
    return wdhome.path(*FOLDER, f"{key}.json")


@contextlib.contextmanager
def _held():
    """열쇠의 폴더를 쥔다 — 거두는 부탁의 자식과 pid 를 고쳐 적는 창구의 서버가 다른 프로세스다."""
    fd = os.open(wdhome.path(*FOLDER), os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _write(key, row):
    folder = wdhome.path(*FOLDER)
    os.makedirs(folder, mode=0o700, exist_ok=True)
    os.chmod(folder, 0o700)
    fd, tmp = tempfile.mkstemp(prefix=".", dir=folder)       # 0600 이다
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(row, f, ensure_ascii=False)
        os.replace(tmp, _path(key))
    except BaseException:
        os.unlink(tmp)
        raise


def written(key):
    """적어 둔 열쇠의 행 `{key, kind, target, workdir, pid}`. 안 적힌 열쇠면 `Refused`."""
    if not isinstance(key, str) or not showreg.KEY_RE.fullmatch(key):
        raise Refused("열쇠의 꼴이 아니다")
    try:
        with open(_path(key), encoding="utf-8") as f:
            row = json.load(f)
    except FileNotFoundError:
        raise Refused("이 PC 가 등록해 둔 열쇠가 아니다 — 세션이 `show` 로 다시 등록한다") from None
    except (OSError, ValueError):
        raise Failed("등록해 둔 열쇠를 못 읽었다") from None
    if not isinstance(row, dict) or row.get("kind") not in ("folder", "file", "port") or not isinstance(row.get("target"), str):
        raise Failed("등록해 둔 열쇠의 꼴이 아니다")
    return {**row, "key": key}


def add(key, target, old="", workdir=""):
    """이 PC 의 검사를 지난 대상을 적는다 → `{key, kind, target, workdir, pid, replaced}`. 거절은 `showreg.Refused`.

    `old` 는 관제소의 표에 이미 있는 그 대상의 열쇠이고 `workdir` 는 그 행의 작업 폴더다. 열쇠가 여는 것은 바뀌지 않는다(공유 허용이 열쇠에
    붙는다) — `old` 에 적어 둔 갈래와 대상이 지금 잰 것과 같고 포트를 쥔 폴더도 같으면 `old` 를 그대로 쓴다. 아니거나 적어 둔 것을 못
    읽으면 `key` 를 쓰고 `replaced` 가 참이다. 안 쓰는 쪽의 열쇠는 지운다."""
    config.repos_reload()                                    # 이 프로세스가 뜬 뒤에 등록된 저장소도 허용 자리다
    kind, norm, folder, pid = showreg.measure(target)
    was = None
    if old:
        with contextlib.suppress(Refused, Failed):
            was = written(old)
    replaced = bool(old) and (was is None or (was["kind"], was["target"]) != (kind, norm) or kind == "port" and folder != workdir)
    use, drop_ = (key, old) if replaced or not old else (old, key)
    os.makedirs(wdhome.path(*FOLDER), mode=0o700, exist_ok=True)
    with _held():
        _write(use, {"kind": kind, "target": norm, "workdir": folder, "pid": pid})
    if drop_:
        drop(drop_)
    showreg.forget(use)
    return {"key": use, "kind": kind, "target": norm, "workdir": folder, "pid": pid, "replaced": replaced}


def drop(key):
    """열쇠를 거둔다 → 있었나."""
    showreg.forget(key)
    try:
        with _held():
            os.unlink(_path(key))
    except FileNotFoundError:
        return False
    return True


# ── 창구의 몸통 ──────────────────────────────────────────────────────────────

def check_show(a):
    """`key` 만이면 지금 열리나, `file`(열쇠 뒤의 경로, 퍼센트를 푼 글)이면 `at`·`size` 도 함께, `port` 면 그것만이다."""
    more = a.keys() - {"key"}
    if more not in (set(), {"file", "at", "size"}, {"port"}):
        raise Refused("show 의 칸이 다르다")
    if "file" in more and not isinstance(a["file"], str) or "port" in more and type(a["port"]) is not int:
        raise Refused("show 의 값의 꼴이 아니다")
    return a


def do_show(a, conn=None):
    row = written(a["key"])
    if "port" in a:
        return _port(row, a["port"], conn)
    if "file" not in a:
        return {"why": _live(row)}, b""
    return _file(row, a["file"], wtread._within(a["at"], 1 << 50), wtread._within(a["size"], wtread.READ_MAX))


def _live(row):
    def save(key, pid):
        with contextlib.suppress(OSError, Refused, Failed), _held():       # 재는 사이에 거뒀거나 다시 등록했으면 안 적는다. 못 적어도 열기는 그대로다
            if (now := written(key)) == row:
                _write(key, {**{k: now[k] for k in ("kind", "target", "workdir")}, "pid": pid})
    return showreg.check_live(row, save=save)


_HELD_BY = {}          # 열쇠 → (대상, 작업 폴더, 듣는 소켓들) — 그대로면 쥔 프로그램도 그대로라 `/proc` 을 다시 안 훑는다


def _port_live(row, port):
    seen = row["target"], row["workdir"], showreg._listen_lines(port)
    if seen[2] and _HELD_BY.get(row["key"]) == seen:
        return ""
    if not (why := _live(row)):
        if len(_HELD_BY) >= 256:
            _HELD_BY.clear()
        _HELD_BY[row["key"]] = seen
    return why


def _port(row, port, conn):
    """등록한 포트에 이어 바이트를 그대로 나른다. https 도 그대로라 부르는 쪽이 푼다."""
    p = urllib.parse.urlsplit(row["target"]) if row["kind"] == "port" else None
    if p is None or p.port != port:
        raise Refused("등록한 포트가 아니다")
    if why := _port_live(row, port):
        raise Failed(WHY[why], why)
    app = None
    for addr in showreg.local_addrs(p.hostname):             # 잰 주소로 잇는다 — 이름을 다시 풀지 않는다
        with contextlib.suppress(OSError):
            app = socket.create_connection((addr, port), CONNECT_SEC)
            break
    if app is None:
        raise Failed(WHY["down"], "down")
    with app:
        conn.start()
        _pump(conn.sock, app)


def _pump(caller, app):
    """둘을 잇는다. 부르는 쪽이 끝내면(제 쪽만 닫은 것도) 남은 것을 버리고, 서버가 끝내면 받은 것까지 보내고 돌아온다 — 안 그러면 흐르는 화면을
    닫은 뒤에도 서버가 말할 때까지 자리를 쥔다."""
    up = down = b""                                          # 받아 두고 아직 못 보낸 것
    done = deaf = False                                      # 서버가 다 말했다 · 서버가 더 안 듣는다(답은 마저 나른다)
    for s in (caller, app):
        s.setblocking(False)
    with contextlib.suppress(OSError):
        while down or not done:
            poll = select.poll()
            poll.register(caller, (select.POLLOUT if down else 0) | (0 if up else select.POLLIN))
            if not done and (up or not down):                # 볼 것이 없을 때 걸어 두면 끊긴 소켓이 쉬지 않고 깨운다
                poll.register(app, (select.POLLOUT if up else 0) | (0 if down else select.POLLIN))
            seen = dict(poll.poll())
            its, mine = seen.get(caller.fileno(), 0), seen.get(app.fileno(), 0)
            if its & (select.POLLHUP | select.POLLERR):
                return
            if its & select.POLLIN:
                if not (up := caller.recv(CHUNK)):
                    return
            if up and not deaf and mine:
                try:
                    up = up[app.send(up):]
                except BlockingIOError:
                    pass
                except OSError:
                    deaf = True
            if deaf or done:
                up = b""
            if down and its & select.POLLOUT:
                down = down[caller.send(down):]
            elif mine and not down:
                try:
                    down = app.recv(CHUNK)
                    done = not down
                except BlockingIOError:
                    pass


def _file(row, name, at, size):
    if row["kind"] == "port":
        raise Refused("포트로 등록한 열쇠다")
    kind, path, root, parts = showreg.resolve(row, name)
    if kind == "lost":
        raise Failed(WHY["gone"], "lost")
    if kind == "none":
        raise Gone(NO_FILE)
    if kind == "move":
        return {"kind": "move", "name": parts[-1]}, b""
    if kind == "list":
        dirs, files = showreg.listing_entries(root, path)
        if len(dirs) + len(files) > ENTRIES_MAX:
            raise Failed(f"폴더의 항목이 {ENTRIES_MAX}개를 넘는다")
        return {"kind": "list", "parts": parts}, json.dumps({"dirs": dirs, "files": files}).encode()
    return _bytes(root if row["kind"] == "folder" else os.path.dirname(root), path, at, size)


def _bytes(top, path, at, size):
    """막이를 지난 `path` 를 `top` 부터 링크 없이 걸어 연다 — 잰 뒤에 길이 바뀌었어도 뿌리 밖의 것이 안 나온다."""
    try:
        data, st = wtread.read_in(top, os.path.relpath(path, top), at, size)
    except Gone:
        raise Gone(NO_FILE) from None
    except OSError as e:
        raise Failed(f"파일을 못 읽었다({e.strerror})") from None
    return {"kind": "file", "name": os.path.basename(path), "size": st.st_size, "mtime": st.st_mtime}, data


def check_place(a):
    if not isinstance(a["place"], str) or not isinstance(a["file"], str):
        raise Refused("place 의 값의 꼴이 아니다")
    return a


def do_place(a):
    """저장소 밖 허용 자리의 파일. 자리의 표와 비밀 이름의 그물은 `/f/` 의 것이고, 자리의 경로는 이 PC 의 설정에서 온다."""
    at, size = wtread._within(a["at"], 1 << 50), wtread._within(a["size"], wtread.READ_MAX)
    if not (root := fileview.places().get(a["place"])):
        config.repos_reload()                                # 저장소 안의 자리(`@edge/…`)는 등록이 늦게 올 수 있다
        root = fileview.places().get(a["place"])
    if not root:
        raise Gone("그 PC 에 없는 자리다")
    code, path = fileview.resolve_under(root, a["file"].split("/"))
    if code == 403:
        raise Refused("허용 자리 밖을 가리킨다")
    if code != 200:
        raise Gone("그 자리에 그 파일이 없다")
    return _bytes(os.path.realpath(root), path, at, size)
