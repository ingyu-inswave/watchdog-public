"""시험용 감독(이슈 #20637) — `ar_super` 를 그대로 돌리되 상자 자리에 가짜 OpenCode 서버(`fake_oc`)를 띄운다. bwrap 도 실물도 필요 없다.

    fake_super.py <sid>                     `ar_super.py` 와 같다
    fake_super.py --oc <폴더> <소켓 번호>    상자 자리에 서는 것. 부모가 죽거나 표준입력이 닫히면 끝난다(상자와 같다)

환경변수 `AR_FAKE`(JSON)로 시간을 줄인다: `idle`(쉼 끄기 초), `boot_fail`(뜨다 죽는 상자), `no_jobs`(도는 명령을 못 묻는 판), `real_fetch`(브랜치를
진짜로 가져온다), `step`(가짜 모델이 토막마다 쉬는 초), 그 밖의 대문자 이름은 `ar_super` 의 상수다."""
import ctypes
import json
import os
import signal
import sys
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]
KNOBS = json.loads(os.environ.get("AR_FAKE") or "{}")


def box(folder, fd):
    ctypes.CDLL(None).prctl(1, signal.SIGKILL)          # PR_SET_PDEATHSIG

    def watch():
        while os.read(0, 4096):
            pass
        os._exit(0)
    threading.Thread(target=watch, daemon=True).start()
    if KNOBS.get("boot_fail"):
        print("가짜 상자가 뜨다 죽는다", flush=True)
        os._exit(3)
    import fake_oc
    if KNOBS.get("no_jobs"):
        fake_oc.FakeOc.no_jobs = property(lambda _: True, lambda *_: None)
    fake_oc.STEP_S = KNOBS.get("step", fake_oc.STEP_S)
    fake_oc.main(["--dir", folder, "--fd", fd])


def supervise():
    import ar_box
    import ar_super

    def command(b, fd, word, _wall):
        return ([sys.executable, os.path.abspath(__file__), "--oc", os.path.join(b.home, "oc"), str(fd)],
                {**os.environ, **dict([("OPENCODE_PASSWORD", word)])})
    ar_super.command = command
    import permask
    permask._notify_ask = lambda conn, rid, key: (True, "")     # 폰에 안 보낸다. 간 것으로 쳐야 열린 채 남는다
    permask._later = lambda fn, *a: None

    def fetch_back(b):                                  # 가져오기는 `test_ar_box` 가 실제 bwrap 으로 잰다. 못 가져온 꼴만 여기서 읽는다
        with open(os.path.join(os.path.dirname(b.home), "fetched"), "a", encoding="utf-8") as f:
            f.write(".")                                # 턴 끝 손질은 글을 적은 뒤에 가져온다. 시험이 손질이 끝난 것을 이것으로 안다
        try:
            with open(os.path.join(os.path.dirname(b.home), "stuck.json"), encoding="utf-8") as f:
                raise ar_box.BoxError("브랜치를 못 가져왔다", (), json.load(f))
        except FileNotFoundError:
            return []
    if KNOBS.get("real_fetch"):                         # 이어달리기는 원래 저장소에 선 브랜치를 본다
        ar_box.scope = lambda *a: []
    else:
        ar_box.fetch_back = fetch_back
    if "db_flag" in KNOBS:                              # 그 파일이 있는 동안 트래커 DB 를 못 읽는다
        import sqlite3

        import tracker
        real = tracker.connect_ro

        def connect_ro(*a, **k):
            if os.path.exists(KNOBS["db_flag"]):
                raise sqlite3.OperationalError("database is locked")
            return real(*a, **k)
        tracker.connect_ro = connect_ro
    ar_super.BUSY_POLL_SEC = 0.02
    ar_super.IDLE_POLL_SEC = 0.1
    if "idle" in KNOBS:
        ar_super.IDLE_SEC = KNOBS["idle"]
    for k, v in KNOBS.items():
        if k.isupper():
            setattr(ar_super, k, v)
    code = ar_super.main()
    os._exit(code)


if __name__ == "__main__":
    if sys.argv[1] == "--oc":
        box(*sys.argv[2:])
    else:
        supervise()
