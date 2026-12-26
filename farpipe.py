"""창구로 잇는 관(이슈 #20676 판 5) — `git` 이 ssh 대신 부르는 작은 프로그램이고, 창구의 말을 주고받는 바닥(`dial`·`read_head`)도 여기 있다.

    python3 -IS farpipe.py <관제소의 창구 소켓> [ssh 의 인자…] far "git-upload-pack '<저장소 키>'"

`farside.git_env` 가 이 명령을 `GIT_SSH_COMMAND` 에 세운다. git 의 표준 입출력을 창구의 이음에 그대로 잇고, 못 이으면 표준 오류에 `[far] <코드>: <까닭>`
한 줄을 찍고 1 로 끝난다(읽는 쪽은 `farside.git_fault`).

받기 하나마다 새로 뜨므로 표준 라이브러리만, 그것도 몇 개만 싣는다."""
import json
import os
import socket
import sys
import threading
import time

VERSION = 1                     # 말의 꼴이 바뀌면 올린다
HEAD_MAX = 256 << 10            # 머리 한 줄. 워크트리 수백 개의 경로가 한 줄에 실린다
DIAL_SEC = 10
CHUNK = 1 << 18


class Cut(ConnectionError):
    """닿았는데 한 마디도 없이 끊겼다. ssh 는 넘기기를 거절당해도 이음을 먼저 받아 이렇게 보인다."""


def left(until):
    """시한까지 남은 초. 지났으면 `TimeoutError`."""
    sec = until - time.monotonic()
    if sec <= 0:
        raise TimeoutError("시한이 지났다")
    return sec


def read_head(sock, until):
    """머리 한 줄 → 사전. 줄 뒤의 바이트는 소켓에 그대로 둔다 — 그 소켓을 다른 프로세스에 넘긴다. 한 바이트도 없이 끝났으면 `Cut`, 도중에 끊기면
    `ConnectionError`, 꼴이 아니면 `ValueError`."""
    buf = bytearray()
    while True:
        sock.settimeout(left(until))
        try:
            seen = sock.recv(CHUNK, socket.MSG_PEEK)
            got = sock.recv(seen.find(b"\n") + 1 or len(seen)) if seen else b""
        except (ConnectionResetError, BrokenPipeError):
            got = b""
        if not got:
            raise ConnectionError("말하다가 끊겼다") if buf else Cut("말없이 끊겼다")
        buf += got
        if len(buf) > HEAD_MAX:
            raise ValueError("머리가 너무 길다")
        if buf.endswith(b"\n"):
            break
    row = json.loads(buf.decode("utf-8"))
    if not isinstance(row, dict):
        raise ValueError("머리가 사전이 아니다")
    return row


def send_head(sock, row):
    sock.sendall(json.dumps(row).encode("ascii") + b"\n")   # utf-8 이 아닌 파일 이름(짝 없는 대리 문자)도 escape 로 실려 읽는 쪽에 그대로 선다


def dial(path, row, until):
    """창구에 이어 머리 한 줄을 보내고 답의 머리를 듣는다 → `(소켓, 답)`. 못 이으면 `OSError`."""
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        sock.settimeout(left(until))
        sock.connect(path)
        try:
            send_head(sock, {"v": VERSION, **row})
        except (ConnectionResetError, BrokenPipeError):
            pass                                    # 자리가 없다는 답은 물음을 읽기 전에 온다
        return sock, read_head(sock, until)
    except BaseException:
        sock.close()
        raise


def _want(argv):
    """git 이 준 인자 → 창구의 칸."""
    import shlex
    words = shlex.split(argv[-1])
    if len(words) != 2:
        raise ValueError("모르는 명령이다")
    proto = os.environ.get("GIT_PROTOCOL", "")
    return {"do": "git", "service": words[0], "repo": words[1], **({"proto": proto} if proto else {})}


def _up(sock):
    """git 의 말을 창구로. 다 했으면 이쪽만 닫는다 — 답은 더 온다."""
    try:
        while data := os.read(0, CHUNK):
            sock.sendall(data)
        sock.shutdown(socket.SHUT_WR)
    except OSError:
        pass


def main(argv):
    def no(code, why):
        print(f"[far] {code}: {why}", file=sys.stderr, flush=True)
        return 1
    try:
        sock, row = dial(argv[1], _want(argv), time.monotonic() + DIAL_SEC)
    except ValueError as e:
        return no("failed", e)
    except OSError as e:
        return no("away", e.strerror or e)
    if not (row.get("ok") is True and row.get("raw") is True):
        return no(row.get("code") or "failed", row.get("why") or "까닭 없이 거절했다")
    sock.settimeout(None)
    threading.Thread(target=_up, args=(sock,), daemon=True).start()
    try:
        while data := sock.recv(CHUNK):
            view = memoryview(data)
            while view:
                view = view[os.write(1, view):]
    except OSError:
        return 1
    return 0


if __name__ == "__main__":
    code = main(sys.argv)
    sys.stderr.flush()
    os._exit(code)              # git 이 아직 관을 쥐고 있으면 `_up` 이 읽기에서 안 돌아온다
