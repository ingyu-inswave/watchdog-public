"""onelook — 화면 하나를 짓는 동안 같은 것을 한 번만 읽는다(이슈 #20853).

이슈 목록 한 번에 머지 요청 표 전부를 다섯 번, `git worktree list` 를 저장소마다 두 번 읽었다. 읽는 자리가 서로 다른 모듈이라 값을 넘기는
대신, 짓는 쪽이 `look()` 안에서 짓고 읽는 쪽이 `once(열쇠, 읽기)` 로 묻는다.

**읽기만 하는 그리기만 연다** — 미리 짓기 대상 화면(`console.render_target`)과 목록이 스스로 다시 받는 조각(`/issues/flow`)이다. 쓰는 요청은 열지 않는다. 제가 쓴 것을
옛 값으로 읽는다. 상자는 스레드마다 따로라 함께 도는 다른 요청과 섞이지 않는다. 열지 않은 자리의 `once` 는 그냥 읽는다.

돌려주는 값은 여러 자리가 나눠 쥔다 — 고치는 쪽이 있으면 `once` 를 부르는 자리가 베껴 준다."""
import contextlib
import threading

_HERE = threading.local()           # .box — 이 스레드가 지금 짓는 화면의 상자


@contextlib.contextmanager
def look():
    """이 안에서 처음 읽은 것을 끝날 때까지 쓴다. 나가면 모두 버린다."""
    was, _HERE.box = getattr(_HERE, "box", None), {}
    try:
        yield
    finally:
        _HERE.box = was


def looking():
    """지금 `look()` 안인가 — 표를 통째로 읽어 두고 고르는 편이 나을 때를 가르는 자리만 묻는다."""
    return getattr(_HERE, "box", None) is not None


def once(key, read):
    """`read()` 의 값 — `look()` 안이면 같은 열쇠는 한 번만 읽는다. 예외는 기억하지 않는다."""
    box = getattr(_HERE, "box", None)
    if box is None:
        return read()
    if key not in box:
        box[key] = read()
    return box[key]
