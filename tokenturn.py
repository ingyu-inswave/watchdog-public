"""토큰 바꾸기(이슈 #20757) — 토큰 파일의 값을 새 값으로 갈아 끼운다. `watchdog door rotate` 가 부르는 `POST /api/door/rotate` 의 몸통이다.

갈아 끼우는 것은 `os.replace` 한 번이다. 그 앞에서 무엇이 져도 옛 값이 그대로 살고 임시 파일이 안 남으며, 그 뒤로는 옛 값을 아는 곳이 없다 — 토큰을 쓰는
쪽은 모두 부를 때마다 파일을 읽는다. 값은 예외 글과 로그에 싣지 않는다."""
import contextlib
import os
import secrets
import stat

import putfile
import wdhome

TOKEN_BYTES = 24                    # `bin/install` 이 처음 만드는 꼴과 같다


class Refused(Exception):
    """바꾸지 않았다 — 까닭 한 줄. 값을 담지 않는다."""


def _check(path):
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        raise Refused(f"토큰 파일이 없다({path})") from None
    if stat.S_ISLNK(st.st_mode):
        raise Refused(f"토큰 파일이 심링크다({path}) — 가리키는 파일의 옛 값이 남아 바꾸지 않는다")
    if not stat.S_ISREG(st.st_mode):
        raise Refused(f"토큰 파일이 보통 파일이 아니다({path})")
    if st.st_uid != os.geteuid():
        raise Refused(f"토큰 파일이 이 사용자의 것이 아니다({path})")
    if st.st_nlink != 1:
        raise Refused(f"토큰 파일에 다른 이름이 걸려 있다({path}) — 그 이름에 옛 값이 남아 바꾸지 않는다")


def turn(path):
    """`path` 의 토큰을 새 값으로 바꾼다. 못 바꿀 파일이면 `Refused`, 쓰다가 지면 `OSError` 이고 어느 쪽이든 옛 값 그대로다."""
    wdhome.refuse_live_in_test(path, "토큰 파일")
    _check(path)
    with putfile.whole(path) as f:
        f.write(secrets.token_urlsafe(TOKEN_BYTES).encode("ascii") + b"\n")
    with contextlib.suppress(OSError):                              # 이미 바뀌었다 — 여기서 져도 실패로 말하지 않는다
        at = os.open(os.path.dirname(os.path.abspath(path)), os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(at)
        finally:
            os.close(at)
