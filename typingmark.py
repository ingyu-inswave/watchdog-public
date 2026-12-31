"""글 쓰는 중 신호(이슈 #20877 설계 4절) — 화면이 마지막으로 알린 때 하나를 `<상태 폴더>/update/typing.json` 에 든다.

새 버전을 저절로 까는 쪽이 치는 사람 앞에서 콘솔을 다시 켜지 않으려고 읽는다. 글, 이슈 번호, 사람 이름은 받지도 적지도 않는다."""
import json
import os
import threading
import time

import updateinfo

GAP_S = 10         # 앞 신호가 이 안이면 다시 안 쓴다 — 토큰 없이 부를 수 있는 주소라 디스크 쓰기를 묶는다
FRESH_S = 600      # 마지막 신호가 이 안이면 쓰는 중이다. 막이라 설정으로 빼지 않는다


def path():
    return os.path.join(updateinfo.state_dir(), "typing.json")


def mark(now=None):
    """`{"at": <초>}` 를 원자 쓰기로. 못 써도 던지지 않는다 — 신호 하나 때문에 화면의 요청이 지면 안 된다."""
    if _within(GAP_S, now):
        return
    try:
        os.makedirs(updateinfo.state_dir(), mode=0o700, exist_ok=True)
        # 창 여럿이 같은 때에 알린다 — 임시 파일은 스레드마다 따로 쓴다
        tmp = f"{path()}.{os.getpid()}.{threading.get_ident()}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"at": time.time() if now is None else now}, f)
        os.replace(tmp, path())
    except OSError:
        pass


def recent(now=None):
    """마지막 신호가 10분 안인가. 없거나 깨졌거나 앞날 시각이면 아니다."""
    return _within(FRESH_S, now)


def _within(secs, now):
    try:
        with open(path(), encoding="utf-8") as f:
            at = json.load(f)["at"]
        return 0 <= (time.time() if now is None else now) - at < secs
    except (OSError, ValueError, KeyError, TypeError, ArithmeticError, RecursionError):
        return False
