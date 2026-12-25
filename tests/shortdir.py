"""유닉스 소켓을 둘 짧은 임시 폴더. 소켓의 이름은 107바이트까지인데 PC 로 보낸 시험과 공개 발행의 TMPDIR 은 70바이트를 넘어, pytest 의 `tmp_path`
나 그 아래의 `mkdtemp` 에 소켓을 두면 거기서만 진다. 시험에서는 픽스처 `short_dir`(루트 conftest)를 쓴다."""
import os
import tempfile

ROOM = 50                   # 뿌리의 이름이 이보다 짧아야 `<이름>-xxxxxxxx/f/run/console.<16자>.sock` 이 들어간다


def make(prefix="wd-"):
    """새 폴더(0700)의 자리. 지우는 것은 부른 쪽이다."""
    base = tempfile.gettempdir()
    return tempfile.mkdtemp(prefix=prefix, dir=base if len(os.fsencode(base)) < ROOM else "/tmp")
