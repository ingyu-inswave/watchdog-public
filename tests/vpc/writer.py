"""작업자 PC 안에서 도는 쓰는 프로그램 — `tracker.connect()` 만 쓴다(문인지 파일인지 모른다).

    python3 writer.py <이름> <기록 파일> <멈춤 파일>

트랜잭션 하나에 두 줄(`a`, `b`)을 넣는다. 기록 파일의 `try n` 은 시작 앞, `commit n` 은 커밋하기 `THINK` 초 앞, `ok n 초` 와 `fail n 까닭` 은
답을 받은 뒤다. `asked 답` 은 커밋의 답을 잃어 다시 이은 뒤 문에 됐는지 물은 것이다. 이 프로그램이 본 것과 DB 에 남은 것을 시험이 견준다. 멈춤
파일이 생기면 끝낸다."""
import json
import os
import sqlite3
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
import dbdoor  # noqa: E402
import tracker  # noqa: E402


THINK = 0.01            # 시험이 `commit n` 을 보고 답만 잃게 할 틈
_did = dbdoor.Conn._did


def main(who, log, stop):
    out = open(log, "a", buffering=1, encoding="utf-8")
    n, c = 0, None

    def asked(conn, *a):
        got = _did(conn, *a)
        print("asked", got, file=out)
        return got
    dbdoor.Conn._did = asked                    # 보기만 한다
    while not os.path.exists(stop):
        if n % 20 == 0:                         # 열고 닫는 길도 문이 죽고 사는 때에 걸리게
            if c is not None:
                c.close()
            c = tracker.connect()
            assert type(c) is dbdoor.Conn, "문이 아니라 파일로 열렸다"
        n += 1
        t0 = time.monotonic()
        print("try", n, file=out)
        try:
            c.execute("INSERT INTO vpc_row(who, n, half) VALUES (?, ?, 'a')", (who, n))
            c.execute("INSERT INTO vpc_row(who, n, half) VALUES (?, ?, 'b')", (who, n))
            print("commit", n, file=out)
            time.sleep(THINK)
            c.commit()
        except sqlite3.OperationalError as e:
            c.rollback()
            print("fail", n, e, file=out)
        else:
            print("ok", n, round(time.monotonic() - t0, 4), file=out)
        time.sleep(THINK)                       # 잠금을 놓자마자 다시 쥐면 남이 오래 굶는다(SQLite 의 잠금은 차례가 없다)
    print("end", json.dumps(dbdoor.stats()), flush=True)


main(*sys.argv[1:])
