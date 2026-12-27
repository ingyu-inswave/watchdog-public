"""제 망을 가진 가상 PC 의 문지기(이슈 #20676 판 8). 그 PC 의 망에서 만든 소켓을 장면을 모는 프로세스에 넘긴다.

    python3 net.py <1번 프로세스의 번호> [<이 PC 만의 주소>]        0번이 유닉스 소켓이다

보통의 가상 PC 는 루프백을 이 기계와 함께 쓴다. 직접 주소를 한 PC 만 가진 장면은 그 틀로 못 만든다. 이것은 그 PC 의 이름공간에 들어가 루프백에 주소 하나를
더하고, `dial 주소 포트` 와 `listen 포트 [주소]` 를 받아 소켓을 준다(루프백이 아닌 주소는 듣는 동안만 이 PC 의 것이고 `drop` 이 뗀다). 소켓은 만든 망에 남으니 받은 쪽은 제 망에서 그 PC 에 닿는다."""
import ctypes
import fcntl
import os
import socket
import struct
import sys

CLONE_NEWUSER, CLONE_NEWNET, NS_GET_USERNS, SIOCSIFADDR, SIOCSIFNETMASK, SIOCSIFFLAGS = 0x10000000, 0x40000000, 0xB701, 0x8916, 0x891C, 0x8914


def enter(pid):
    """그 PC 의 망으로. bwrap 은 사용자 이름공간을 둘 겹치고 망은 바깥 것의 소유라, 망의 주인을 물어 거기로 들어간다."""
    libc = ctypes.CDLL(None, use_errno=True)
    net = os.open(f"/proc/{pid}/ns/net", os.O_RDONLY)
    for fd, flag in ((fcntl.ioctl(net, NS_GET_USERNS), CLONE_NEWUSER), (net, CLONE_NEWNET)):
        if libc.setns(fd, flag):
            raise OSError(ctypes.get_errno(), "setns")
        os.close(fd)


def own(ip):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        for call, value in ((SIOCSIFADDR, ip), (SIOCSIFNETMASK, "255.255.255.255")):
            fcntl.ioctl(s, call, struct.pack("16sH2x4s8x", b"lo:1", socket.AF_INET, socket.inet_aton(value)))


def drop():
    """더한 주소를 뗀다 — 이름표 붙은 주소의 장치를 내리면 커널이 지운다."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        fcntl.ioctl(s, SIOCSIFFLAGS, struct.pack("16sh14x", b"lo:1", 0))


def make(what, *args):
    if what == "dial":
        return socket.create_connection((args[0], int(args[1])), 5)
    if what == "drop":
        drop()
    s = socket.socket()
    if what == "drop":
        return s
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    if args[1:]:
        own(args[1])
    s.bind((args[1] if args[1:] else "127.0.0.1", int(args[0])))
    s.listen(64)
    return s


def main(pid, ip=""):
    enter(int(pid))
    if ip:
        own(ip)
    with socket.socket(fileno=0) as box:
        box.send(b"up")
        while words := box.recv(200).decode().split():
            try:
                with make(*words) as s:
                    socket.send_fds(box, [b"ok"], [s.fileno()])
            except OSError as e:
                box.send(str(e.errno or 110).encode())


if __name__ == "__main__":
    main(*sys.argv[1:])
