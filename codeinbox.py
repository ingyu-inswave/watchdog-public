"""코드 코멘트 우편함(이슈 #746) — 관제소 `/code` 가 세션에 보내는 코멘트의 자리.

보내는 쪽(관제소 `codesend`)과 받는 쪽(전역 훅 `hooks/code-inbox.py`, 세션 안에서 돈다)이
같은 파일 형식을 보도록 이 모듈 하나에 모은다. 훅은 이 파일을 **자기 위치 기준 상대
경로**로 import 한다 — 워크트리에서 돌면 워크트리 사본을, 본 체크아웃에서 돌면 본 사본을 본다.

    <root>/<세션ID>/pending/<msg>.json    보냈고 아직 안 집힌 우편
    <root>/<세션ID>/delivered/<msg>.json  집힌 우편(+ delivered_at)
    <root>/<세션ID>/<msg>.md              전문 — 조각이 길면 Claude 가 이 파일을 읽는다
    <root>/where/<세션ID>.json            세션이 지금 있는 폴더(SessionStart·CwdChanged 훅이 적는다)

`<root>` 는 `WATCHDOG_CODE_INBOX` 또는 `~/.watchdog/code-inbox` 다. **호출 때마다 다시 읽는다**
— 테스트와 스파이크가 환경변수로 바꾼다. 모듈 상수로 굳히면 못 바꾼다.

**한 번만 전달한다.** 집기는 `pending/x.json` → `delivered/x.json` 의 `os.rename` 이다. 같은
파일시스템 안의 rename 은 원자적이라, 도구 사용 뒤 훅과 대기자가 동시에 집어도 한 쪽만
성공한다. 진 쪽은 `FileNotFoundError` 를 받고 건너뛴다.

**경로 관문.** 세션 ID 는 UUID 꼴만 받는다(`SID_RE`). 훅 입력이나 폼 값이 `../` 를 싣고
와도 우편함 밖으로 못 나간다.

**세션당 뮤테이션 락.** `post()`·`claim()` 은 `.mutate.lock`(`lock_path()` 가 주는
`.waiter.lock` 과는 다른 파일이다 — 그건 대기자가 몇 시간씩 쥐고 있어 같이 쓰면 훅이
막힌다)을 블로킹으로 잠깐 쥔다. `sweep()` 은 세션마다 논블로킹으로 같은 락을 시도해
못 잡으면(= 그 세션에서 `post`/`claim` 이 도는 중) 그 세션은 이번 판을 통째로 건너뛴다.
이게 없으면 `claim()` 의 rename 직후~`delivered_at` 기록 전 사이에 `sweep()` 이
"pending 이 비었다"고 오판해 방금 집힌 사본을 세션 폴더째 지우는 경합이 있었다
(리뷰 라운드 1, Important).

**청소.** 훅은 세션마다 영원히 돈다 — 안 치우면 파일이 무한히 쌓인다. `sweep(days=7)` 가
`where` 기록·이미 집힌 우편·전문 md·대기 우편이 없는 빈 세션 폴더 중 `days` 보다 오래된
것을 지운다. **대기(pending) 우편과 그 전문은 나이와 무관하게 절대 안 건드린다.**
`where_set()` 이 `SessionStart` 때마다 마커 파일 mtime 으로 시간당 최대 1회만 기회 삼아 부른다
(이슈 #746 P16a).
"""
import fcntl
import json
import os
import re
import secrets
import shutil
import time
import wdhome

SID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
MSG_RE = re.compile(r"^\d{14}-[0-9a-f]{8}$")
# 훅 출력(additionalContext)의 상한은 10,000자다(Claude Code hooks 공식 문서). 여러 통을 한 번에
# 붙일 때 이어 붙이는 꼬리 몫을 남긴다.
CONTEXT_MAX = 9000
JOINED_MAX = 10000  # joined() 최종 산출물의 진짜 하드 상한 — 위 문서의 그 10,000자다.
# 코멘트 바구니 한 통에 담을 수 있는 곳 수 상한(이슈 #746 판 2, 판정 P47) — SOT 는
# 여기 하나다. `codesend.clean()` 이 자르는 값이자, `codeview._rail` 이 `#codetray`
# 의 `data-max` 로 그대로 내려 tray.js 의 클라이언트 쪽 상한과 같은 숫자를 보게 한다.
# `codeview`가 `codesend`를 그대로 import 하면(claude_run 을 끌고 들어와) 순환은
# 없지만 더 무거워진다 — 이 모듈은 stdlib 뿐이라 값싼 SOT 자리다.
ITEMS_MAX = 20


def root():
    return os.environ.get("WATCHDOG_CODE_INBOX") or wdhome.path("code-inbox")


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _box(sid, *parts):
    if not SID_RE.match(sid or ""):
        raise ValueError(f"세션 ID 꼴이 아니다: {sid!r}")
    return os.path.join(root(), sid, *parts)


def _mkdirs(path):
    os.makedirs(path, mode=0o700, exist_ok=True)


def _write_atomic(path, data):
    tmp = f"{path}.{os.getpid()}.{secrets.token_hex(4)}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(data)
    os.replace(tmp, path)


def new_id():
    return time.strftime("%Y%m%d%H%M%S") + "-" + secrets.token_hex(4)


_MUTATE_LOCK_NAME = ".mutate.lock"  # lock_path() 의 대기자용 `.waiter.lock` 과는 다른 파일


def _mutation_lock_path(sid):
    return _box(sid, _MUTATE_LOCK_NAME)


def post(sid, full, short, meta):
    """우편 한 통을 넣고 msg id 를 돌려준다. `.md`(전문)를 먼저 쓰고 `.json` 을 나중에 쓴다 —
    `.json` 이 보이는 순간이 「준비됨」이라 집는 쪽이 반쪽 우편을 못 본다. 세션 뮤테이션
    락을 블로킹으로 짧게 쥐고 그 안에서만 파일을 건드린다(`sweep()` 과의 경합 차단).

    전문이 `CONTEXT_MAX` 를 넘으면 `short` + 전문 경로로 싣는다. `short` 자체가 아무리 길어도
    최종 `text` 는 `CONTEXT_MAX` 를 절대 넘지 않는다 — 경로 꼬리는 그대로 두고 `short` 만 자른다
    (이슈 #746 P7: short 20,000자짜리가 들어와도 훅 출력이 하네스 상한에 안 걸려야 한다)."""
    mid = new_id()
    base = _box(sid)
    _mkdirs(base)
    with open(_mutation_lock_path(sid), "a") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        try:
            for sub in ("pending", "delivered"):
                _mkdirs(os.path.join(base, sub))
            md = os.path.join(base, mid + ".md")
            _write_atomic(md, full)
            if len(full) <= CONTEXT_MAX:
                text = full
            else:
                suffix = f"\n\n(조각 전문: {md})"
                room = max(0, CONTEXT_MAX - len(suffix))
                text = short[:room] + suffix
            rec = {"id": mid, "at": _now(), "text": text, "md": md, "meta": meta}
            _write_atomic(os.path.join(base, "pending", mid + ".json"),
                          json.dumps(rec, ensure_ascii=False))
        finally:
            fcntl.flock(lk, fcntl.LOCK_UN)
    return mid


def pending_any(sid):
    try:
        return any(n.endswith(".json") for n in os.listdir(_box(sid, "pending")))
    except (OSError, ValueError):
        return False


def claim(sid):
    """집을 수 있는 우편 전부를 보낸 순서대로 돌려준다. 집기는 rename(원자적)이다.

    호출 전체(모든 통의 rename + delivered_at 기록)를 세션 뮤테이션 락으로 감싼다 —
    안 그러면 rename 직후~delivered_at 기록 전 사이에 `sweep()` 이 "이 세션 pending 이
    비었다"고 오판해 방금 집힌 사본을 세션 폴더째 지울 수 있다(리뷰 라운드 1, Important:
    대기 7일 넘은 메시지가 재개 시점에 정확히 이 틈으로 영구 소실될 수 있었다)."""
    try:
        base = _box(sid)
    except ValueError:
        return []
    try:
        lk = open(_mutation_lock_path(sid), "a")
    except OSError:
        return []
    with lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        try:
            try:
                names = sorted(n for n in os.listdir(os.path.join(base, "pending"))
                                if n.endswith(".json"))
            except OSError:
                names = []
            out = []
            for n in names:
                src = os.path.join(base, "pending", n)
                dst = os.path.join(base, "delivered", n)
                try:
                    os.rename(src, dst)
                except FileNotFoundError:
                    continue                  # 다른 집는 쪽이 먼저 가져갔다
                try:
                    with open(dst, encoding="utf-8") as f:
                        rec = json.load(f)
                except (OSError, ValueError):
                    continue
                rec["delivered_at"] = _now()
                _write_atomic(dst, json.dumps(rec, ensure_ascii=False))
                out.append(rec)
            return out
        finally:
            fcntl.flock(lk, fcntl.LOCK_UN)


def joined(recs):
    """여러 통을 한 덩어리로 — 훅 출력 상한(`JOINED_MAX` = 10,000자) 밑을 하드 보장한다.
    레코드 하나가 이미 상한을 넘어도(`post()` 를 거치지 않은 레코드일 수 있다) 여기서 다시
    잘라 눈에 띄는 마커를 남긴다(이슈 #746 P7). 넘치는 뒤 통들은 전문 경로만 남긴다."""
    parts, used = [], 0
    for i, r in enumerate(recs):
        t = r.get("text", "")
        room = JOINED_MAX if not parts else CONTEXT_MAX - used
        if len(t) > room:
            if parts:
                rest = ", ".join(x.get("md", "") for x in recs[i:] if x.get("md"))
                tail = f"(우편이 더 있다 — 전문: {rest})" if rest else "(우편이 더 있다)"
                room2 = max(0, JOINED_MAX - used - 2)
                parts.append(tail[:room2])
            else:
                md = r.get("md", "")
                marker = f"…(잘림 — 전문: {md})" if md else "…(잘림)"
                parts.append(t[:max(0, room - len(marker))] + marker)
            break
        parts.append(t)
        used += len(t) + 2
    return "\n\n".join(parts)[:JOINED_MAX]


def status(sid, mid):
    """('pending'|'delivered'|'missing', 집힌 시각)."""
    if not MSG_RE.match(mid or ""):
        return "missing", ""
    try:
        if os.path.exists(_box(sid, "pending", mid + ".json")):
            return "pending", ""
        with open(_box(sid, "delivered", mid + ".json"), encoding="utf-8") as f:
            return "delivered", json.load(f).get("delivered_at", "")
    except (OSError, ValueError):
        return "missing", ""


def lock_path(sid):
    base = _box(sid)
    _mkdirs(base)
    return os.path.join(base, ".waiter.lock")


def where_set(sid, cwd, event, pid=0):
    if not SID_RE.match(sid or "") or not cwd:
        return
    d = os.path.join(root(), "where")
    _mkdirs(d)
    _write_atomic(os.path.join(d, sid + ".json"),
                  json.dumps({"cwd": cwd, "event": event, "pid": pid, "at": _now()},
                             ensure_ascii=False))
    if event == "SessionStart":
        _sweep_opportunistically()


def where_all():
    """세션 → 그 세션이 지금 있는 폴더의 기록. 다른 PC 의 세션(이슈 #20676)은 거울에서 읽고 그 기록에만 `pc` 가 있다 — 같은 번호면 이
    PC 의 것이다. 못 읽는 것은 빠진다."""
    import mirror               # 함수 안 — 이 모듈은 세션마다 도는 훅이 싣는다
    out = {}
    try:
        pcs = [pc for pc in mirror.pcs() if pc != mirror.LOOP]
    except mirror.Unreadable:
        pcs = []
    for pc in pcs:
        for sid, rec in _where_in(os.path.join(mirror.root(), pc, "code-inbox", "where")).items():
            if isinstance(rec, dict):
                out[sid] = {**rec, "pc": pc}
    out.update(_where_in(os.path.join(root(), "where")))
    return out


def _where_in(d):
    import mirror               # 함수 안 — `where_all` 과 같다
    out = {}
    try:
        names = os.listdir(d)
    except OSError:
        return out
    for n in names:
        sid = n[:-5] if n.endswith(".json") else ""
        if not SID_RE.match(sid):
            continue
        try:
            out[sid] = mirror.read_json(os.path.join(d, n))
        except (OSError, ValueError):
            continue
    return out


# --- 청소(이슈 #746 P16a) ----------------------------------------------------
# 전역 훅이 세션마다 영원히 돌기 때문에 안 치우면 `where`·delivered·md 가 무한히 쌓이고
# `where_all()` 이 매 요청 이걸 다 훑는다. 대기(pending) 우편은 어떤 경우에도 안 건드린다.

_SWEEP_MARKER = ".swept"
_SWEEP_THROTTLE_S = 3600  # 시간당 최대 1회


def _sweep_due(marker):
    try:
        return time.time() - os.path.getmtime(marker) >= _SWEEP_THROTTLE_S
    except OSError:
        return True                            # 마커가 없다 — 아직 한 번도 안 돌았다


def _sweep_opportunistically():
    marker = os.path.join(root(), _SWEEP_MARKER)
    if not _sweep_due(marker):
        return
    try:
        _write_atomic(marker, "")
        sweep()
    except OSError:
        pass


def _stale(path, cutoff):
    try:
        return os.path.getmtime(path) < cutoff
    except OSError:
        return False


def _try_lock_session(base):
    """세션 뮤테이션 락을 논블로킹으로 시도한다. 잡으면 파일 객체(닫으면 풀린다),
    바쁘면(post()/claim() 이 지금 이 세션을 쥐고 있으면) None. **반환값은 반드시
    변수에 들고 있어야 한다** — GC 가 닫으면 락이 조용히 풀린다(talk.acquire_lock·
    merge_worker.acquire_lock 과 같은 함정)."""
    try:
        f = open(os.path.join(base, _MUTATE_LOCK_NAME), "a")
    except OSError:
        return None
    try:
        fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


def sweep(days=7, now=None):
    """오래된 우편함 찌꺼기를 지운다 — `where` 기록, 이미 집힌 우편, 전문 md, 대기 우편이
    없는 빈 세션 폴더(그 안의 잠금 파일도 함께). **대기 우편과 그 전문 md 는 나이와 무관하게
    절대 안 건드린다** — 아직 안 집힌 우편의 md 를 지우면 그 우편의 `text` 가 가리키는 경로가
    끊긴다. 세션마다 뮤테이션 락을 논블로킹으로 시도해 못 잡으면(`post`/`claim` 진행 중)
    그 세션은 통째로 건너뛴다 — 방금 집힌 사본을 지우는 경합 차단(리뷰 라운드 1).
    `OSError` 는 전부 삼킨다 — 청소 실패가 훅 경로(SessionStart)를 막으면 안 된다."""
    cutoff = (time.time() if now is None else now) - days * 86400
    r = root()

    where_dir = os.path.join(r, "where")
    try:
        where_names = os.listdir(where_dir)
    except OSError:
        where_names = []
    for n in where_names:
        p = os.path.join(where_dir, n)
        if _stale(p, cutoff):
            try:
                os.remove(p)
            except OSError:
                pass

    try:
        sids = os.listdir(r)
    except OSError:
        sids = []
    for sid in sids:
        if not SID_RE.match(sid):
            continue                           # "where" · ".swept" 등 세션 폴더가 아닌 것들
        base = os.path.join(r, sid)

        lk = _try_lock_session(base)
        if lk is None:
            continue                           # post()/claim() 이 지금 이 세션을 쥐고 있다 —
                                                # 경합을 피해 이번 판은 통째로 건너뛴다
        try:
            try:
                pending_names = set(os.listdir(os.path.join(base, "pending")))
            except OSError:
                pending_names = set()

            if not pending_names and _stale(base, cutoff):
                try:
                    shutil.rmtree(base)
                except OSError:
                    pass
                continue                       # 폴더째 지웠다 — 아래 낱개 청소는 의미 없다

            delivered_dir = os.path.join(base, "delivered")
            try:
                delivered_names = os.listdir(delivered_dir)
            except OSError:
                delivered_names = []
            for n in delivered_names:
                p = os.path.join(delivered_dir, n)
                if _stale(p, cutoff):
                    try:
                        os.remove(p)
                    except OSError:
                        pass

            try:
                base_names = os.listdir(base)
            except OSError:
                base_names = []
            for n in base_names:
                if not n.endswith(".md"):
                    continue
                if (n[:-3] + ".json") in pending_names:
                    continue                   # 아직 대기 중인 우편의 전문 — 절대 안 건드린다
                p = os.path.join(base, n)
                if _stale(p, cutoff):
                    try:
                        os.remove(p)
                    except OSError:
                        pass
        finally:
            try:
                fcntl.flock(lk, fcntl.LOCK_UN)
            except OSError:
                pass
            lk.close()
