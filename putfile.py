"""파일을 통째로 갈아 끼우기(이슈 #20757) — 다 쓴 뒤에만 그 이름이 된다. 쓰다가 지면 있던 파일 그대로이고 임시 파일도 안 남는다."""
import contextlib
import os
import tempfile


@contextlib.contextmanager
def whole(path, *, mode=0o600):
    """`path` 에 놓을 이진 파일을 연다. 몸통이 예외 없이 끝나야 갈아 끼운다. `path` 가 심링크면 링크가 파일로 바뀐다."""
    fd, tmp = tempfile.mkstemp(prefix=".put-", dir=os.path.dirname(os.path.abspath(path)))     # 0600 으로 난다
    try:
        with os.fdopen(fd, "wb") as f:
            yield f
            f.flush()
            os.fchmod(f.fileno(), mode)
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise
