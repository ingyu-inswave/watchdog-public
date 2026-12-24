"""맥락 선 설정 내보내기 — subagent 브레이크(이슈 #20341)와 본 세션의 기본 상한(이슈 #20692).

설정 화면 「subagent 맥락」 다섯 칸(`defaults.SPECS` 의 `subagent.*`)을 `<관제소 상태 뿌리>/subagent-brake.json`
한 파일로 낸다. 읽는 쪽은 claude-home `hooks/context-budget-guard.py` 다 — 훅은 관제소 모듈을 싣지 않으므로
DB 대신 이 파일을 읽고, 파일이 없거나 값이 틀리면 키마다 자기 공장값으로 돈다(계약: 계획서 「Shared contract」).

`session_cut` 은 `launch.ctx_max` 를 토큰으로 바꾼 값이다. 관제소가 띄운 세션은 발사 때 받은 env `ESQ_CTX_BUDGET` 이 이기고,
env 가 없는 세션(사람 터미널, 배치)만 이 값을 읽는다. 읽는 쪽은 같은 훅과 플러그인 `lib/ctx.py` 둘이다.

콘솔이 기동할 때와 설정을 저장한 뒤에 `export()` 를 부른다. 쓰기는 tmp + `os.replace` 라 훅이 반쯤 쓴 파일을
읽지 않는다. 실패는 삼키고 False 를 돌려준다 — 콘솔 기동과 설정 저장이 이 파일 하나 때문에 서지 않는다.

import 는 `config`·`defaults`·`tracker` 만.
"""
import json
import os

import config
import defaults
import tracker

NAME = "subagent-brake.json"
# 시험 자리 — 루트 conftest 가 tmp 로 돌린다(None 이면 상태 뿌리 아래). 시험이 진짜 뿌리에 쓰지 않게 한다.
FILE = None

# 파일 키 → (설정 키, 값 바꾸개). 파일 키 이름과 값의 형은 훅과의 계약이다 — 선·간격은 select 칸이라 저장값이
# 글자지만 파일에는 수로 낸다.
KEYS = (("cut", "subagent.brake_cut", int),
        ("step", "subagent.brake_step", int),
        ("scope", "subagent.brake_scope", str),
        ("read_rule", "subagent.read_rule", bool),
        ("ux_round", "subagent.ux_round", str),
        ("session_cut", "launch.ctx_max", defaults.ctx_tokens))


def path():
    """내보낼 파일 자리 — `config.wdhome` 의 상태 뿌리 아래(부를 때마다 `WATCHDOG_HOME` 을 읽는다)."""
    return FILE or config.wdhome.path(NAME)


def payload(conn):
    """설정 여섯 값 → 훅이 읽는 dict(행이 없으면 공장값)."""
    return {name: conv(defaults.get(conn, key)) for name, key, conv in KEYS}


def export(conn=None):
    """지금 값을 파일로 쓴다. 성공이면 True, DB·파일 실패는 삼키고 False."""
    own = conn is None
    try:
        if own:
            conn = tracker.connect()
        try:
            data = payload(conn)
        finally:
            if own:
                conn.close()
        dest = path()
        os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
        tmp = f"{dest}.{os.getpid()}.tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
                f.write("\n")
            os.replace(tmp, dest)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
    except Exception:                              # 기동 경로 — 설정 하나 때문에 콘솔이 서지 않는다
        return False
    return True
