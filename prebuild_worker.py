"""미리 짓기 프로세스(이슈 #20060 판 3 작업 4) — 콘솔이 띄우는 그리기 전용 파이썬 하나.

콘솔은 파이썬 프로세스 하나라 같은 안에서 미리 지으면 화면 요청과 CPU(GIL)를 다툰다. 그래서 같은 코드를 실은 이
프로세스가 파이프로 「이 열쇠를 이 ctx 로 지어라」를 받아 본문을 돌려준다(설계 2.4). 포트를 열지 않고, DB·캐시 파일을
쓰지 않고, 감시기·색인기·배치 스레드를 띄우지 않는다(`console.main` 을 부르지 않는다).

주고받는 꼴 — 표준입출력의 틀(frame): 4바이트 big-endian 길이 + UTF-8 JSON 한 덩이.
- 뜨면 먼저 `{"fp": 지문}` 한 틀을 낸다. 콘솔은 `fingerprint()` 와 견주고 다르면 짓기를 끈다(코드 판 어긋남, 계획 사실 5).
- 그 뒤 요청 `{"key": [경로, 접두|null, 꼴, 범위|null], "ctx": {...}}` 하나에 답 하나(범위는 보는 저장소, 이슈 #20179 판 4):
  `{"ok": true, "code": 상태, "body": 본문, "fp": 지문, "stale": [갱신을 못 건 캐시 이름…],
  "fresh": {읽은 캐시 이름: 신선 기한까지 남은 초}}` 또는
  `{"ok": false, "error": 사유, "fp": 지문}`(캐시가 아예 없으면 `"miss": 캐시 이름` 도 싣는다).
  꼴이 틀린 요청(JSON 아님·칸 없음)도 `ok: false` 로 답하고 계속 받는다.
- 화면이 아닌 부탁 하나 — `{"op": "menu-issues", "repos": 등록 판}` 은 메뉴의 이슈 수를 세어(`menucount.issue_count`,
  이슈 #20115) `{"ok": true, "n": 수, "rows": [앞 행…], "bad": 문제 수, "by": {범위: 수}, "field_n", "field_bad", "field_by"(서브탭
  「기술지원」 몫, 이슈 #20243), "fp": 지문, "stale": [...]}` 로 답한다. 실패는 화면과 같은 `ok: false` 다.
- 표준입력이 틀 경계에서 끝나면(EOF) 0 으로 나간다. 길이가 상한을 넘으면 틀 경계를 잃은 것이라 답 하나를 내고 1 로 나간다.

표준출력에는 틀만 실린다 — 들머리에서 fd 1 을 따로 떼어 두고 fd 1 자리에는 stderr 를 꽂는다(import 의 print·자식 git 의
출력이 틀 사이에 끼지 않게). 표준입력도 따로 떼고 fd 0 에는 /dev/null 을 꽂는다(자식 프로세스가 요청 틀을 먹지 않게).

막는 것(`isolate`):
- DB 쓰기 — `sqlite3.connect` 를 감싸 모든 연결에 `PRAGMA query_only=ON` 을 건다(`tracker.connect` 도 이 길이다). 쓰기는
  `sqlite3.OperationalError` 로 떨어지고, 그리기가 그것을 못 견디면 답은 `ok: false` → 콘솔이 직접 그린다.
- 캐시 쓰기·갱신 걸기 — `cache.save`·`invalidate`·`invalidate_prefix`·`sweep_tmp`·`sweep_old` 는 할 일 없음,
  `cache._refresh_async` 는 이름만 적는다(답의 `stale`). 캐시 세대 표(`_GEN`)가 프로세스마다 따로라, 여기서 갱신이 돌면
  콘솔의 `drop_list_cache` 뒤에 옛 행을 되살린다(#20004 퇴행, 계획 사실 2). 갱신은 낼 때 콘솔이 건다.
  읽은 캐시마다 신선 기한까지 남은 초를 `fresh` 로 돌린다 — 지어 둔 본문은 그 기한이 지나면 콘솔이 「낡은 값 + 갱신 걸기」로
  다룬다(지금 라우트가 그 캐시를 읽으며 하던 일, `prebuild.decide`).
- 캐시가 아예 없을 때의 동기 수집 — `cache.cached` 는 파일이 없으면 기다려 모은다(`push_pending` 의 `git fetch` 최대
  60초, 커밋 카드의 `git log`). 여기서는 모으지 않고 `CacheMiss` 를 던져 짓기를 접는다(`ok: false`, `miss`) — 콘솔이 직접
  그리며 모으고 저장한다. 낡았어도 파일이 있으면 그 값으로 그린다(콘솔도 같은 낡은 값을 낸다). `CacheMiss` 가
  `BaseException` 인 까닭: 부르는 쪽(`push_pending_cached`·`commits._cached_repo_rows`)이 `except Exception` 으로 오류
  글을 값으로 바꿔 그린다 — 그러면 「확인 못 함」 본문이 지어져 콘솔 본문과 갈린다.

지문(`fingerprint`)은 콘솔도 부른다 — 이 모듈은 머리에서 표준 라이브러리만 싣고 `ui`·`teamver` 는 함수 안에서 싣는다
(콘솔이 이 모듈을 import 해도 고리가 생기지 않는다).
"""
import json
import os
import sqlite3
import struct
import sys

_LEN = struct.Struct(">I")
MAX_FRAME = 64 << 20          # 64MB — 화면 본문 하나는 많아야 수 MB 다. 넘으면 길이 칸이 깨진 것으로 본다


class CacheMiss(BaseException):
    """짓기 프로세스에서 캐시 파일이 아예 없다 — 모으지 않고 짓기를 접는다(머리말 「막는 것」)."""

    def __init__(self, name):
        super().__init__(name)
        self.name = name


class FrameError(Exception):
    """틀 경계를 잃었다(길이 상한 넘음·틀 중간의 EOF) — 더 읽을 수 없다."""


def fingerprint():
    """코드 판 지문 — 셸과 칸(`slot.js`·`desk.css`, 단계 칸 `stageslot.js`·`stage.css`)의 자산 주소(내용 해시), 팀 판 짝. 콘솔과 짓기
    프로세스가 같은 값을 내야 짓는다."""
    import teamver
    import ui
    return (f"{ui.SHELL_JS_URL}|{ui.SHELL_CSS_URL}|{ui.SLOT_JS_URL}|{ui.DESK_CSS_URL}|{ui.STAGESLOT_JS_URL}|{ui.STAGE_CSS_URL}"
            f"|{teamver.mine_text()}")


# ── 틀 ────────────────────────────────────────────────────────────────────────────────────────

def encode_frame(obj):
    data = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return _LEN.pack(len(data)) + data


def write_frame(f, obj):
    f.write(encode_frame(obj))
    f.flush()


def _read_exact(f, n):
    buf = b""
    while len(buf) < n:
        got = f.read(n - len(buf))
        if not got:
            return buf
        buf += got
    return buf


def read_frame(f):
    """틀 하나의 본문 bytes. 틀 경계의 EOF 면 None. 길이 상한 넘음·틀 중간 EOF 는 `FrameError`."""
    head = _read_exact(f, _LEN.size)
    if not head:
        return None
    if len(head) < _LEN.size:
        raise FrameError("길이 칸 중간에 끝났다")
    (n,) = _LEN.unpack(head)
    if n > MAX_FRAME:
        raise FrameError(f"틀이 너무 크다: {n}")
    data = _read_exact(f, n)
    if len(data) < n:
        raise FrameError("본문 중간에 끝났다")
    return data


# ── 막기 ──────────────────────────────────────────────────────────────────────────────────────

_STALE = set()                # 이번 짓기에서 갱신을 못 건 캐시 이름(`_refresh_async` 를 부른 것)
_FRESH = {}                   # 이번 짓기에서 읽은 캐시 이름 → 신선 기한까지 남은 초(음수면 이미 낡았다 — `_STALE` 에도 든다)
_FAILING = set()              # 콘솔이 갱신 실패를 기억하는 캐시 이름(ctx `fails`) — 그 이름을 읽는 짓기는 miss 로 돌린다
_ORIG = {}                    # 바꾸기 전 함수 — 대역이 진짜를 부를 때 쓴다. 비어 있지 않으면 이미 막았다


def _in_memory(db):
    db = os.fsdecode(db) if isinstance(db, (bytes, os.PathLike)) else str(db)
    return db in ("", ":memory:") or db.startswith("file::memory:") or (db.startswith("file:") and "mode=memory" in db)


def _ro_connect(*a, **kw):
    """`sqlite3.connect` 대역 — 파일 DB 연결은 읽기 전용(`query_only`)으로 준다. 메모리 DB 는 그대로 둔다: 이 프로세스
    안에서만 사는 데다, 플러그인 표 검사(`tracker.check_plugin_schema`)가 import 때 메모리 DB 에 표를 만들어 본다 — 막으면
    그 플러그인이 꺼진 채로 지어 콘솔 본문과 갈린다."""
    conn = _ORIG["sqlite3.connect"](*a, **kw)
    db = a[0] if a else kw.get("database", "")
    if not _in_memory(db):
        conn.execute("PRAGMA query_only=ON")
    return conn


def _noop(*_a, **_kw):
    return None


def _refresh_noted(name, _fetch, lag=0.0):
    del lag
    _STALE.add(name)


def _cached_no_miss(name, fetch, fresh=False, ttl=None, lag=0.0):
    import cache
    got = None if fresh or name in _FAILING else cache.load(name, ttl=float("inf"))
    if got is None:
        raise CacheMiss(name)
    left = (cache.TTL_SEC if ttl is None else ttl) - got[1]
    _FRESH[name] = min(_FRESH.get(name, left), left)
    kw = {"lag": lag} if ttl is None else {"ttl": ttl, "lag": lag}
    return _ORIG["cache.cached"](name, fetch, **kw)


def _nowait_no_miss(name, fetch, ttl=None, lag=0.0):
    """`cached_nowait` 자리 — 파일이 없으면 「모으는 중」 본문을 짓지 않고 miss 로 돌린다. 그 꼴은 콘솔의 실패 기억
    (`cache.fail_info`, 프로세스 메모리)에 따라 「모으는 중」·「못 모음」으로 갈려 짓기 프로세스는 같은 본문을 못 낸다."""
    import cache
    if cache.load(name, ttl=float("inf")) is None:
        raise CacheMiss(name)
    return _cached_no_miss(name, fetch, ttl=ttl, lag=lag)


def isolate():
    """DB·캐시 쓰기와 갱신 걸기를 막는다(머리말 「막는 것」). 여러 번 불러도 한 번만 바꾼다. 콘솔을 싣기 전에 부른다 —
    import 때 여는 연결도 읽기 전용이어야 한다."""
    if _ORIG:
        return
    import cache
    _ORIG["sqlite3.connect"] = sqlite3.connect
    _ORIG["cache.cached"] = cache.cached
    sqlite3.connect = _ro_connect
    for name in ("save", "invalidate", "invalidate_prefix", "sweep_tmp", "sweep_old"):
        _ORIG[f"cache.{name}"] = getattr(cache, name)
        setattr(cache, name, _noop)
    _ORIG["cache._refresh_async"] = cache._refresh_async
    cache._refresh_async = _refresh_noted
    cache.cached = _cached_no_miss
    _ORIG["cache.cached_nowait"] = cache.cached_nowait
    cache.cached_nowait = _nowait_no_miss


# ── 짓기 ──────────────────────────────────────────────────────────────────────────────────────

def warm():
    """콘솔 기동(`console.main`)이 그리기 전에 채우는 프로세스 캐시 다섯 — 내 링크·단축키·「폰 녹음」 칸의 조건·내 메뉴·따로 창 설정(manifest 는 플러그인을 실은 뒤의
    모집단으로 다시 짓는다). 모두 DB 를 읽기만 한다. 요청마다의 값은 ctx 가 덮는다(`render_target(adopt_shell=True)`)."""
    import applink
    import desk
    import hotkeys
    import mylinks
    import mymenu
    mymenu.apply_site_hide()      # 사이트가 숨긴 화면(이슈 #20203) — 콘솔 기동과 같은 차례로 데우기 앞에
    mylinks.warm()                # 내 링크(이슈 #20434) — 단축키 칸이 되므로 글자보다 먼저
    hotkeys.warm()
    applink.warm_menu()           # 「폰 녹음」 칸의 조건(이슈 #20594) — 내 메뉴보다 먼저
    mymenu.warm()
    desk.warm_popout()            # 따로 창 설정 두 키(이슈 #20297)


def _menu_issues(req, fp):
    """메뉴의 이슈 수와 앞 행, 범위별 수(`by`, 이슈 #20179 판 3)·문제 수(`bad_by`, 판 4)(머리말 「화면이 아닌 부탁」) — 낡은 세션 목록도 있는 값으로 센다(화면도 그렇다). 등록 판은 화면처럼 콘솔을 따른다."""
    import auth
    import config
    import menucount
    _STALE.clear()
    _FRESH.clear()
    _FAILING.clear()
    try:
        config.adopt_repos(req.get("repos"))
        conn = auth.light_connect()
        try:
            got = menucount.issue_count(conn)
        finally:
            conn.close()
    except CacheMiss as e:
        return {"ok": False, "error": f"캐시 없음: {e.name}", "miss": e.name, "fp": fp}
    except Exception as e:  # noqa: BLE001 — 못 셈은 콘솔이 그 칸에 적는다
        return {"ok": False, "error": f"{type(e).__name__}: {e}"[:500], "fp": fp}
    return {"ok": True, "n": got.n, "rows": got.rows, "bad": got.bad, "by": dict(got.by), "bad_by": dict(got.bad_by),
            "field_n": got.field_n, "field_bad": got.field_bad, "field_by": dict(got.field_by), "done_by": dict(got.done_by), "fp": fp,
            "stale": sorted(_STALE)}


def handle(data, fp):
    """요청 틀 본문(bytes) → 답 dict. 예외는 `ok: false` 로 접는다(`BaseException` 중 `CacheMiss` 도)."""
    try:
        req = json.loads(data)
        if isinstance(req, dict) and req.get("op") == "menu-issues":
            return _menu_issues(req, fp)
        key, ctx = req["key"], req["ctx"]
        # 범위(넷째 칸, 이슈 #20179 판 4)는 범위 키 글이나 전체 None 이다 — 셋짜리는 범위를 모르는 옛 콘솔의 요청이다
        if not (isinstance(key, list) and len(key) == 4 and (key[3] is None or isinstance(key[3], str))
                and isinstance(ctx, dict)):
            raise ValueError("요청 꼴이 아니다 — {key: [경로, 접두, 꼴, 범위], ctx: {...}}")
        key = (key[0], key[1], key[2], key[3])
    except (ValueError, KeyError, TypeError) as e:
        return {"ok": False, "error": f"요청 꼴: {type(e).__name__}: {e}", "fp": fp}
    import console
    _STALE.clear()
    _FRESH.clear()
    _FAILING.clear()
    _FAILING.update(n for n in (ctx.get("fails") or ()) if isinstance(n, str))
    try:
        code, body = console.render_target(key, ctx, adopt_shell=True)
    except CacheMiss as e:
        return {"ok": False, "error": f"캐시 없음: {e.name}", "miss": e.name, "fp": fp}
    except Exception as e:  # noqa: BLE001 — 짓기 실패는 콘솔 직접 그리기로 넘긴다
        return {"ok": False, "error": f"{type(e).__name__}: {e}"[:500], "fp": fp}
    return {"ok": True, "code": code, "body": body, "fp": fp, "stale": sorted(_STALE),
            "fresh": {n: round(max(0.0, v), 1) for n, v in sorted(_FRESH.items())}}


def _claim_stdio():
    """(입력 파일, 출력 파일) — fd 0·1 을 이 프로세스만 쓰게 떼어 내고, 자리에는 /dev/null·stderr 를 꽂는다."""
    in_fd, out_fd = os.dup(0), os.dup(1)          # dup 은 자식에게 물려주지 않는 fd 를 준다
    null = os.open(os.devnull, os.O_RDONLY)
    os.dup2(null, 0)
    os.close(null)
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    return os.fdopen(in_fd, "rb", buffering=0), os.fdopen(out_fd, "wb", buffering=0)


def serve(fin, fout):
    """틀 고리. 돌려주는 값은 나갈 코드."""
    isolate()
    import console  # noqa: F401 — 그리기 코드와 플러그인을 싣는다(`main` 은 부르지 않는다)
    warm()
    fp = fingerprint()
    write_frame(fout, {"fp": fp})
    while True:
        try:
            data = read_frame(fin)
        except FrameError as e:
            write_frame(fout, {"ok": False, "error": f"틀: {e}", "fp": fp})
            return 1
        if data is None:
            return 0
        write_frame(fout, handle(data, fp))


def main():
    import servepy
    servepy.adopt()               # 콘솔을 따라 다른 파이썬으로 돌아도 여기서 띄우는 자식은 지금 파이썬이다(이슈 #20670)
    fin, fout = _claim_stdio()
    try:
        return serve(fin, fout)
    except BrokenPipeError:       # 콘솔이 먼저 닫았다
        return 0


if __name__ == "__main__":
    import dbdoor
    dbdoor.beside("prebuild_worker")      # 콘솔의 자식 — DB 파일 곁에서 돈다 — DB 문을 안 지난다(이슈 #20676)
    sys.exit(main())
