"""하위 프로세스 팀 서버 도우미(`team_server`)의 포트 지킴(이슈 #20602) — 서버가 뜨기 전과 꺼진 사이에도 옆 시험이 그 포트를 못 집는다."""
import socket

import pytest

from server import app
from team_server import _hold_port


def test_held_port_refuses_others_but_lets_the_server_stand():
    held = _hold_port()
    port = held.getsockname()[1]
    try:
        for _ in range(2):                                          # 껐다 켜도 같다
            other = socket.socket()
            with pytest.raises(OSError):
                other.bind(("127.0.0.1", port))                     # 고르고 놓는 옆 시험의 꼴
            other.close()
            srv = app.make_server("127.0.0.1", port, router=object(), base="")
            srv.server_close()
    finally:
        held.close()


def test_kernel_never_hands_out_a_held_port():
    """빈 포트를 다 훑을 만큼 `bind(0)` 을 불러도 붙든 포트는 안 나온다 — 서버처럼 `SO_REUSEADDR` 를 켠 소켓에도."""
    held = [_hold_port() for _ in range(300)]
    ports = {h.getsockname()[1] for h in held}
    try:
        assert len(ports) == 300
        for i in range(20_000):
            with socket.socket() as s:
                if i % 2:
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                s.bind(("127.0.0.1", 0))
                assert s.getsockname()[1] not in ports
    finally:
        for h in held:
            h.close()
