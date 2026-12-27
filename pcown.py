"""세션을 받을 PC 에 「누구의 작업자인가」를 적는다(이슈 #20676 판 7, 설계서 11.4절) — 사람이 관제소 PC 의 터미널에서 한 번 친다.

    ssh <PC> 'python3 - <번호> <관제소>' < pcown.py              # 갖출 것의 한 줄(`pcs.own_cmd`)이 이 꼴이다
    ssh <PC> 'python3 - <번호> <관제소> <앞 관제소>' < pcown.py  # 앞 관제소의 작업자인 것을 떼어 온다

그 PC 의 `~/.watchdog/owner.json` 을 적는다. 이것이 있어야 짝(`pcagent link`)이 다리를 받는다. **그 PC 에 관제소의 코드가 아직 없을 때 돈다** — 코드는 다리가
이어진 뒤에 다리로 간다. 그래서 표준 라이브러리만 쓰고, 파일의 꼴과 잠금과 「작은 번호는 안 쓴다」는 `owner.write` 와 같게 따로 적었다(시험이 맞춘다).

**남의 것을 말없이 안 뺏는다.** 제 관제소를 돌리던 PC(제 DB 가 있거나 파일이 관제소 PC 라고 한다), 다른 관제소의 작업자, 더 큰 번호를 아는 PC, 못 읽는 파일이면
아무것도 안 바꾸고 누구의 것인지와 할 일을 말한다. 다른 관제소의 작업자를 떼어 오는 것은 그 관제소의 이름을 함께 적었을 때뿐이다."""
import contextlib
import datetime
import fcntl
import json
import os
import re
import sys
import tempfile

SLIM_MARK = b"WDSL"         # 다리가 DB 자리에 놓는 작은 사본의 표지(`pcagent.SLIM_MARK`) — 제 DB 가 아니다


class Kept(Exception):
    """안 바꾼 까닭."""


def _now(path):
    """지금 파일 → `(here, gen, owner)`, 없으면 None. 못 읽으면 `Kept`(`owner.state` 와 같은 답이다)."""
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError, RecursionError) as e:
        if isinstance(e, FileNotFoundError) and not os.path.islink(path):
            return None
        raise Kept("%s 를 못 읽는다(%s). 무엇인지 보고 지운 뒤 다시 친다" % (path, type(e).__name__))
    if not (isinstance(d, dict) and type(d.get("here")) is bool and type(d.get("gen")) is int and d["gen"] >= 0 and isinstance(d.get("owner"), str)):
        raise Kept("%s 의 꼴이 다르다. 무엇인지 보고 지운 뒤 다시 친다" % path)
    return d["here"], d["gen"], d["owner"]


def _seen(root):
    """이 PC 의 짝이 받아 본 가장 큰 번호(`pcagent._link_seen`)."""
    path = os.path.join(root, "run", "link-gen")
    try:
        with open(path, encoding="ascii") as f:
            text = f.read().strip()
    except FileNotFoundError:
        return 0
    except (OSError, ValueError):
        text = ""
    if not re.fullmatch(r"[0-9]{1,9}", text):
        raise Kept("%s 를 못 읽는다. 무엇인지 보고 지운 뒤 다시 친다" % path)
    return int(text)


def _own_db(path):
    """이 PC 가 제 관제소의 DB 를 들었나."""
    try:
        with open(path, "rb") as f:
            head = f.read(100)
    except FileNotFoundError:
        return False
    except OSError as e:
        raise Kept("%s 를 못 읽는다(%s)" % (path, e.strerror))
    return bool(head) and head[68:72] != SLIM_MARK


def _called(name):
    return name or "이름을 안 적은 관제소"


def _may(root, now, gen, hub, was):
    """적어도 되나 — 안 되면 `Kept`."""
    if now is None:
        db = os.path.join(root, "tracker.db")
        if _own_db(db):
            raise Kept("이 PC 에 제 관제소의 DB(%s)가 있다. 적으면 그 관제소의 콘솔과 배치가 선다. 쓰는 관제소면 작업자로 더하지 않는다. "
                       "안 쓰면 그 콘솔과 타이머를 끄고 %s* 를 다른 폴더로 옮긴 뒤 다시 친다" % (db, db))
    else:
        here, have, owner = now
        if here:
            raise Kept("이 PC 가 관제소 PC 다(%s, 번호 %d). 관제소 PC 는 작업자로 더하지 않는다" % (_called(owner), have))
        if have > gen:
            raise Kept("이 PC 는 %s(번호 %d)의 작업자다. %s 의 번호는 %d 라 그보다 옛 관제소다. 정말 옮겨 오려면 그 관제소에서 이 PC 를 빼고, "
                       "이 PC 에서 owner.json 과 run/link-gen 을 지운 뒤 다시 친다" % (_called(owner), have, hub, gen))
        if owner not in (hub, was):
            how = "명령의 %s 뒤에 %s 를 붙여" % (hub, owner) if re.fullmatch(r"[A-Za-z0-9._/-]+", owner) else "이 PC 에서 owner.json 을 지운 뒤 다시"
            raise Kept("이 PC 는 다른 관제소 %s(번호 %d)의 작업자다. 거기서 먼저 이 PC 를 뺀다. 그 뒤에 떼어 오려면 %s 친다" % (_called(owner), have, how))
    seen = _seen(root)
    if seen > gen:
        raise Kept("이 PC 는 번호 %d 의 관제소와 이어진 적이 있다. %s 의 번호는 %d 라 그보다 옛 관제소다. 정말 옮겨 오려면 이 PC 에서 run/link-gen 을 "
                   "지운 뒤 다시 친다" % (seen, hub, gen))


def put(root, gen, hub, was=None):
    """`root` 의 주인 파일을 「`hub` 의 작업자」로 적는다 → 사람에게 할 말 한 줄. 안 바꿨으면 `Kept`."""
    if os.path.islink(root):
        raise Kept("%s 가 심링크다. 짝은 진짜 폴더만 받는다" % root)
    os.makedirs(root, mode=0o700, exist_ok=True)
    path = os.path.join(root, "owner.json")
    lock = os.open(path + ".lock", os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o600)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        now = _now(path)
        _may(root, now, gen, hub, was)
        if now == (False, gen, hub):
            return "이미 %s 의 작업자로 적혀 있다(번호 %d)" % (hub, gen)
        row = {"gen": gen, "here": False, "owner": hub, "at": datetime.datetime.now().astimezone().isoformat(timespec="seconds")}
        fd, tmp = tempfile.mkstemp(prefix="owner.json.", dir=root)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(row, f, ensure_ascii=False)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise
    finally:
        os.close(lock)
    took = " %s 에서 떼어 왔다." % _called(now[2]) if now and now[2] != hub else ""
    return "이 PC 를 %s 의 작업자로 적었다(번호 %d).%s 1분 안에 다리가 저절로 이어진다" % (hub, gen, took)


def main(argv):
    args = [os.fsencode(a).decode("utf-8", "replace") for a in argv]
    if len(args) not in (2, 3) or not re.fullmatch(r"[0-9]{1,9}", args[0]) or not args[1]:
        rc, text = 2, "쓰는 법: python3 - <번호> <관제소> [<떼어 올 앞 관제소>] < pcown.py"
    else:
        try:
            rc, text = 0, put(os.environ.get("WATCHDOG_HOME") or os.path.expanduser("~/.watchdog"), int(args[0]), *args[1:])
        except Kept as e:
            rc, text = 1, "안 바꿨다 — %s" % e
        except OSError as e:
            rc, text = 1, "못 적었다 — %s" % e
    out = sys.stderr if rc else sys.stdout
    out.buffer.write(text.encode("utf-8") + b"\n")      # 로캘이 없는 셸에서도 한글이 나가게
    out.flush()
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
