"""계정 여유 스냅숏(이슈 #20259 설계 4.1).

`publish` 가 계정별 주간 사용 %·초기화 시각·활성 여부를 `config.ACCT_ROOM_PATH`(`~/.watchdog/acct-room.json`)에
원자 쓰기로 적는다. 부르는 쪽은 핵심 밖(계정 정보를 아는 플러그인의 주기 tick)이고 핵심 안에는 없다. `read` 는 판정 계정의
쓴 % 를 읽고, 부르는 곳은 자동 발사 문 `launchgate.acct_block` 하나다 — 콘솔·배치·머지 워커의 자동 발사가 그것을 거친다.

판정 계정은 활성 계정이다 — 자동 세션은 활성 로그인 하나로 뜨고 계정 전환은 사람이 확인하는
hard 동작이라, 다른 계정에 여유가 있어도 활성 계정이 바닥이면 뜬 세션이 선다. 활성 표시가 없는
스냅숏(계정 하나뿐인 공개판 꼴)이면 가장 여유 있는 계정으로 본다. 단 자동 전환이 켜져 있으면(스냅숏 `switch_pct`)
판정 계정은 활성 계정과 바꿀 계정(`next`) 중 덜 쓴 쪽이다 — 활성 계정이 기준에 닿았으면 5분 안에 바꿀 계정으로
바뀌고, 바꿀 계정이 더 썼으면 전환이 안 일어난다. 바꿀 계정이 없거나 꺼져 있으면 활성 계정이다.
`active` 는 활성 계정의 두 창(주간·5시간)과 자동 전환 칸을 돌려준다(이슈 #20275).

`mark_active` 는 사람이 계정을 바꾼 바로 뒤에 활성 표시만 옮긴다(이슈 #20744). 부르는 쪽은 이것도 핵심 밖이다.

활성 계정이 바뀌면 `publish` 가 계정 전환 기록(`config.ACCT_SWITCH_PATH`, 한 줄 `{"at","name"}`, 덧붙이기만)에도 한 줄 적는다.
`switches` 가 읽는다(이슈 #20436 판 3). 기록 실패는 삼키고 스냅숏 쓰기와 무관하다.

같은 `publish` 가 계정마다 한 줄씩 표본 기록(`config.ACCT_ROOM_LOG_PATH`, 덧붙이기)에도 적는다 — 사용 속도를 재는
`pace` 의 입력이다(이슈 #20511). 받은 때 `at` 기준이고, 그 계정 마지막 표본보다 `SAME_S` 넘게 늦을 때만 적고,
`KEEP_DAYS` 일 넘은 줄은 걷는다. 이것도 실패는 삼킨다.

작업자의 계정은 `pcs` 칸에 든다(이슈 #20676): `{"<PC>": {"name", "at", "switched_at", "next"}}`. 한도는 계정의 것이라 사용 % 는 같은 행에서 읽고, 어느 행이
그 PC 의 활성 계정인지만 다르다. 읽는 함수에 `pc` 를 주면 그 PC 의 눈으로 본 행과 전환 칸을 낸다. 그 PC 를 안 적었거나, 들은 지 `STALE_S` 가 넘었거나, 그
계정이 관제소가 모르는 것이면 None 이다. 다른 PC 가 없으면 이 칸을 안 적는다.

파일이 없거나, `STALE_S` 넘게 낡았거나, 꼴이 깨졌거나, 판정할 계정이 없으면 `read` 는 None 이다 —
브레이크가 꺼진 것과 같다. 읽는 쪽(`launchgate`)이 싣으므로 `config` 와 표준 라이브러리만 import 한다.
"""
import datetime
import json
import os
import threading
import time

import config

# 스냅숏이 이보다 오래면(초) 없는 것으로 본다 — 45분.
STALE_S = 2700
# 표본 기록(`_record_samples`, 이슈 #20511) — 남겨 둘 날수, 같은 받기로 보는 간격(초). 받는 주기는 900초라 60초는 다른 받기를 삼키지 않는다.
KEEP_DAYS = 8
SAME_S = 60


def _clean_row(row):
    """한 행을 꼴대로 거른다. 버릴 행이면 None."""
    if not isinstance(row, dict):
        return None
    name = row.get("name")
    if not isinstance(name, str) or not name:
        return None
    pct = row.get("weekly_pct")
    if isinstance(pct, int) and not isinstance(pct, bool):
        pct = max(0, min(100, pct))
    else:
        pct = None
    resets_at = row.get("resets_at")
    if not isinstance(resets_at, str) or not resets_at:
        resets_at = None
    session_pct = row.get("session_pct")
    if isinstance(session_pct, int) and not isinstance(session_pct, bool):
        session_pct = max(0, min(100, session_pct))
    else:
        session_pct = None
    session_resets_at = row.get("session_resets_at")
    if not isinstance(session_resets_at, str) or not session_resets_at:
        session_resets_at = None
    at = row.get("at")
    if not isinstance(at, int) or isinstance(at, bool):
        at = None
    return {"name": name, "weekly_pct": pct, "resets_at": resets_at, "active": bool(row.get("active")),
            "session_pct": session_pct, "session_resets_at": session_resets_at, "at": at,
            "error": row.get("error") is True, "no_auto": row.get("no_auto") is True}     # no_auto: 자동 전환에서 뺀 계정(이슈 #20486)


def _nonneg_int(v):
    """bool 아닌 int 면 그 값, 아니면 0(자동 전환 칸 거르기)."""
    return v if isinstance(v, int) and not isinstance(v, bool) else 0


def _write_snapshot(data):
    """스냅숏을 통째로 갈아 쓴다(임시 파일 → `os.replace`)."""
    path = config.ACCT_ROOM_PATH
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"     # 콘솔의 요청 스레드(`mark_active`)와 tick 이 겹쳐도 서로의 것을 안 덮는다
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(tmp, path)
    except BaseException:
        try:                               # 쓰다 만 임시 파일을 남기지 않는다
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _clean_pcs(pcs):
    """작업자마다의 계정 칸을 꼴대로 거른다. 모르는 칸은 버린다."""
    out = {}
    for pc, row in (pcs.items() if isinstance(pcs, dict) else ()):
        if isinstance(pc, str) and pc and isinstance(row, dict) and _nonneg_int(row.get("at")):
            out[pc] = {**{k: row[k] if isinstance(row.get(k), str) else "" for k in ("name", "next", "id")},
                       **{k: _nonneg_int(row.get(k)) for k in ("at", "switched_at")}, **({"auto": True} if row.get("auto") is True else {})}
    return out


def publish(accounts, *, now=None, switch_pct=None, next_name=None, switched_at=None, pcs=None):
    """계정 목록을 꼴대로 걸러 스냅숏으로 적는다(임시 파일 → `os.replace`). 적은 행 수를 돌려준다.

    `switch_pct`(자동 전환 기준 %)·`next_name`(바꿀 계정)·`switched_at`(마지막으로 바꾼 때 epoch 초) 셋 다 None 이면
    꼭대기에 새 키 없이 옛 꼴 그대로 적는다. 하나라도 주면 셋 다 적는다(`next` 는 str 아니면 빈 글, 나머지는 int 아니면 0).
    `pcs` 는 작업자마다의 계정이다(머리글). 비었으면 칸을 안 적는다."""
    rows = [r for r in (_clean_row(a) for a in (accounts if isinstance(accounts, list) else [])) if r]
    for r in rows:                         # 모르는 새 칸은 적지 않는다 — 옛 꼴 행과 같다
        for k in ("session_pct", "session_resets_at", "at"):
            if r[k] is None:
                del r[k]
        for k in ("error", "no_auto"):     # 오류·재로그인 표시(이슈 #20290)와 자동 전환 제외 표시는 참일 때만 적는다
            if not r[k]:
                del r[k]
    data = {"ts": int(now if now is not None else time.time()), "accounts": rows}
    if switch_pct is not None or next_name is not None or switched_at is not None:
        data["switch_pct"] = _nonneg_int(switch_pct)
        data["next"] = next_name if isinstance(next_name, str) else ""
        data["switched_at"] = _nonneg_int(switched_at)
    if pcs := _clean_pcs(pcs):
        data["pcs"] = pcs
    _write_snapshot(data)
    _record_switch(rows, now=data["ts"], switched_at=data.get("switched_at"))
    _record_samples(rows, now=data["ts"])
    return len(rows)


def mark_active(name):
    """사람이 계정을 바꾼 바로 뒤에 스냅숏의 활성 표시만 `name` 으로 옮긴다(이슈 #20744) — 다음 `publish` 까지 몇 분 동안 옛 계정이
    지금 계정으로 읽히지 않게. 적었으면 True.

    `ts` 와 나머지 칸은 그대로다 — 사용량을 새로 잰 것이 아니다. 목록에 없는 계정이면 사용량을 모르는 행을 더한다. 스냅숏이
    없거나 못 읽거나 못 쓰면 False 이고 올리지 않는다. 부르는 쪽은 이미 바꾼 뒤라, 예외가 나가면 바꾸기가 진 것처럼 보인다.
    전환 기록과 표본은 여기서 적지 않는다 — 다음 `publish` 가 적는다."""
    if not isinstance(name, str) or not name:
        return False
    try:
        with open(config.ACCT_ROOM_PATH, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return False
    if not isinstance(data, dict) or not isinstance(data.get("accounts"), list) or _nonneg_int(data.get("ts")) <= 0:
        return False
    found = False
    for row in data["accounts"]:
        if isinstance(row, dict):
            row["active"] = not found and row.get("name") == name
            found = found or row["active"]
    if not found:
        data["accounts"].append({"name": name, "weekly_pct": None, "resets_at": None, "active": True})
    try:
        _write_snapshot(data)
    except OSError:
        return False
    return True


_KST = datetime.timedelta(hours=9)


def _kst(epoch):
    """epoch 초 → 한국 시간 naive(초 단위로 자른다)."""
    return (datetime.datetime.fromtimestamp(epoch, datetime.timezone.utc) + _KST).replace(tzinfo=None, microsecond=0)


def switches():
    """계정 전환 기록 `[(한국 시간 naive, 계정 이름), …]`, 오래된 순. 파일이 없거나 못 읽으면 [].

    깨진 줄(JSON 아님·꼴 틀림·시각 못 읽음)은 건너뛴다. 같은 시각이면 파일 순서를 지킨다."""
    out = []
    try:
        with open(config.ACCT_SWITCH_PATH, encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    d = json.loads(line)
                    name, at = d["name"], d["at"]
                    if not isinstance(name, str) or not name or not isinstance(at, str):
                        continue
                    out.append((datetime.datetime.fromisoformat(at).replace(tzinfo=None), name))
                except (ValueError, KeyError, TypeError):
                    continue
    except (OSError, ValueError):
        return []
    out.sort(key=lambda x: x[0])
    return out


def _record_switch(rows, *, now, switched_at):
    """활성 계정이 기록의 마지막 계정과 다르면 한 줄 덧붙인다. 활성 행이 없으면 안 적는다.

    기록 실패는 삼킨다 — 기록은 사용량 화면의 덤이라 스냅숏(자동 발사 문의 입력)을 못 쓰게 하면 안 된다.
    시각은 `switched_at` 이 기록의 마지막 줄보다 뒤일 때만 그것을, 아니면 `now`."""
    try:
        act = next((r["name"] for r in rows if r["active"]), None)
        if act is None:
            return
        log = switches()
        if log and log[-1][1] == act:
            return
        at = _kst(now)
        if isinstance(switched_at, int) and not isinstance(switched_at, bool) and switched_at > 0:
            cand = _kst(switched_at)
            if not log or cand > log[-1][0]:
                at = cand
        path = config.ACCT_SWITCH_PATH
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "ab+") as f:
            f.seek(0, os.SEEK_END)
            if f.tell() > 0:               # 쓰다 끊겨 줄바꿈이 없는 끝에 이어 붙이면 새 줄까지 깨진다 — 바이트로 봐야 글자 중간에서도 안 깨진다
                f.seek(-1, os.SEEK_END)
                if f.read(1) != b"\n":
                    f.write(b"\n")
            f.write((json.dumps({"at": at.isoformat(timespec="seconds"), "name": act}, ensure_ascii=False) + "\n").encode("utf-8"))
    except Exception:
        pass


def _record_samples(rows, *, now):
    """계정마다 표본 한 줄을 표본 기록에 덧붙인다(이슈 #20511 설계 2.1).

    `at`(받은 때, 없으면 `now`)가 `KEEP_DAYS` 보다 오래거나 주간·5시간 % 를 다 모르는 행은 안 적는다. 같은 계정의 마지막 표본보다
    `SAME_S` 넘게 늦지 않으면 안 적는다 — 같은 받기를 tick 이 되풀이해 내면 `at` 이 1초씩 흔들리고, 새로 받기에 실패하면 캐시의 옛 점이 다시 온다. 기간 넘은 줄이 있으면 기간 안 줄만 남겨
    다시 쓰고(`os.replace`), 아니면 덧붙이기만 한다. 실패는 삼킨다 — 스냅숏(자동 발사 문의 입력)을 못 쓰게 하면 안 된다."""
    try:
        cutoff = now - KEEP_DAYS * 86400
        new = []
        for r in rows:
            at = r.get("at") or now
            if (r.get("weekly_pct") is None and r.get("session_pct") is None) or at < cutoff:
                continue
            new.append({"at": at, "name": r["name"], "weekly_pct": r.get("weekly_pct"), "resets_at": r.get("resets_at"),
                        "session_pct": r.get("session_pct"), "session_resets_at": r.get("session_resets_at"),
                        "active": bool(r.get("active")), "error": bool(r.get("error")), "no_auto": bool(r.get("no_auto"))})
        if not new:
            return
        path = config.ACCT_ROOM_LOG_PATH
        kept = []
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                for line in f:
                    try:
                        d = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(d, dict) and isinstance(d.get("name"), str) and isinstance(d.get("at"), int) and not isinstance(d["at"], bool):
                        kept.append(d)
        except FileNotFoundError:
            pass
        last = {}
        for d in kept:
            if d["at"] <= now + SAME_S:            # 시계가 앞서 적힌 줄은 막이로 안 쓴다 — 쓰면 그 시각까지 아무것도 못 적는다
                last[d.get("name")] = max(d["at"], last.get(d.get("name"), d["at"]))
        add = []
        for d in new:
            prev = last.get(d["name"])
            # 마지막 표본보다 `SAME_S` 넘게 늦어야 새 받기다 — 같은 받기(1초 흔들림)와, 뜨거운 계정을 새로 받다 실패해 다시 온 캐시의
            # 옛 점(마지막보다 이르다)을 둘 다 거른다(판 1 리뷰 Minor ①)
            if prev is not None and d["at"] <= prev + SAME_S:
                continue
            last[d["name"]] = d["at"]
            add.append(d)
        trim = any(d["at"] < cutoff for d in kept)
        if not add and not trim:
            return
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        dump = lambda d: (json.dumps(d, ensure_ascii=False) + "\n")
        if trim:
            tmp = f"{path}.{os.getpid()}.tmp"
            try:
                with open(tmp, "w", encoding="utf-8") as f:
                    f.write("".join(dump(d) for d in kept if d["at"] >= cutoff) + "".join(dump(d) for d in add))
                os.replace(tmp, path)
            except BaseException:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
                raise
            return
        with open(path, "ab+") as f:           # `_record_switch` 와 같은 바이트 방식 — 줄바꿈 없이 끊긴 끝에 이어 붙이지 않는다
            f.seek(0, os.SEEK_END)
            if f.tell() > 0:
                f.seek(-1, os.SEEK_END)
                if f.read(1) != b"\n":
                    f.write(b"\n")
            f.write("".join(dump(d) for d in add).encode("utf-8"))
    except Exception:
        pass


def _reset_passed(resets_at, now):
    """`resets_at` 이 `now`(epoch 초) 이전이면 참. 못 읽으면 「안 지남」."""
    if resets_at is None:
        return False
    try:
        dt = datetime.datetime.fromisoformat(resets_at)
    except (TypeError, ValueError):
        return False
    if dt.tzinfo is None:
        dt = dt.astimezone()  # tz 없으면 지역 시각으로 본다
    return dt.timestamp() <= now


def _load(now, pc=""):
    """스냅숏을 읽어 `(data, 행 목록, 나이 초, now)`. 없음·낡음·꼴 깨짐이면 None. `pc` 를 주면 활성 표시와 전환 칸이 그 작업자의 것이다."""
    try:
        with open(config.ACCT_ROOM_PATH, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    ts = data.get("ts")
    accounts = data.get("accounts")
    if not isinstance(ts, int) or isinstance(ts, bool) or not isinstance(accounts, list):
        return None
    if now is None:
        now = time.time()
    age = int(now - ts)
    if age < 0 or age > STALE_S:
        return None
    rows = [r for r in (_clean_row(a) for a in accounts) if r]
    if pc:
        got = _clean_pcs(data.get("pcs")).get(pc)
        if got is None or not -60 <= now - got["at"] <= STALE_S or not any(r["name"] == got["name"] for r in rows):
            return None
        rows = [{**r, "active": r["name"] == got["name"]} for r in rows]
        data = {**data, "next": got["next"], "switched_at": got["switched_at"]}
    return data, rows, age, now


def pcs(*, now=None):
    """지금 계정을 아는 작업자의 이름들. 못 읽으면 빈 목록."""
    loaded = _load(now)
    return [pc for pc in _clean_pcs(loaded[0].get("pcs")) if _load(now, pc)] if loaded and loaded[0].get("pcs") else []


def far_rows():
    """마지막으로 적은 작업자 칸 그대로(묵었어도) — 적는 쪽이 앞 것과 견준다."""
    try:
        with open(config.ACCT_ROOM_PATH, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    return _clean_pcs(data.get("pcs")) if isinstance(data, dict) else {}


def strange(pc, *, now=None):
    """작업자 `pc` 가 관제소의 묶음에 없는 계정으로 로그인해 있나 — 쓴 양이 읽힐 날이 없다. 묵었거나 로그인이 없으면 아니다."""
    got = far_rows().get(pc) if pc else None
    return bool(got and got["id"] and not got["name"]) and -60 <= (time.time() if now is None else now) - got["at"] <= STALE_S


def _judge(now, pc=""):
    """판정 계정 행 하나 — `(쓴 %, 행, 나이 초)`, 판정할 수 없으면 None. `read`·`judged` 가 함께 쓴다."""
    loaded = _load(now, pc)
    if loaded is None:
        return None
    data, rows, age, now = loaded
    nxt = None
    if _nonneg_int(data.get("switch_pct")) > 0:
        for r in rows:
            if r["name"] == data.get("next") and r["weekly_pct"] is not None:
                nxt = (0 if _reset_passed(r["resets_at"], now) else r["weekly_pct"], r)
                break
    # 활성 표시는 % 를 모르는 행까지 보고 가른다 — 활성 계정의 % 를 모르면 다른 계정으로 대신 판정하지 않는다.
    if any(r["active"] for r in rows):
        rows = [r for r in rows if r["active"]]
    best = None
    for r in rows:
        if r["weekly_pct"] is None:
            continue
        used = 0 if _reset_passed(r["resets_at"], now) else r["weekly_pct"]
        if best is None or used < best[0]:
            best = (used, r)
    if nxt is not None and (best is None or nxt[0] < best[0]):
        best = nxt
    if best is None:
        return None
    return best[0], best[1], age


def read(*, now=None, pc=""):
    """판정 계정의 `(쓴 %, 계정 이름, 나이 초)`. 없음·낡음·꼴 깨짐·판정할 계정 없음이면 None.

    자동 전환이 켜져 있고(`switch_pct` > 0) `next` 가 행 이름에 있고 그 행의 % 를 알면, 활성 규칙의 판정과 그 행의 판정 중
    덜 쓴 쪽이다(같으면 활성 규칙 쪽). 바꿀 계정이 더 썼으면 전환이 일어나지 않으니 활성 계정으로 판정한다."""
    j = _judge(now, pc)
    return None if j is None else (j[0], j[1]["name"], j[2])


def judged(*, now=None, pc=""):
    """판정 계정의 {"pct", "name", "age", "resets_at"} — `read` 와 같은 계정이다(예약 창 상태 줄이 초기화 시각을 쓴다, 이슈 #20485 3-2).
    못 읽으면 None."""
    j = _judge(now, pc)
    if j is None:
        return None
    return {"pct": j[0], "name": j[1]["name"], "age": j[2], "resets_at": j[1].get("resets_at")}


def rows(*, now=None, pc=""):
    """깨끗한 행 전부와 꼭대기 자동 전환 칸 `{"rows": [행…], "switch_pct", "next", "switched_at"}`(이슈 #20290).

    행은 `name·weekly_pct·resets_at·session_pct·session_resets_at·active·error·no_auto` 를 늘 싣는다(모르는 칸은 None, `error`·`no_auto` 는 bool).
    `switch_pct`·`switched_at` 은 없으면 0, `next` 는 없으면 빈 글. 없음·낡음·꼴 깨짐이면 None — 판정 계정이 없어도 행만 있으면 돌려준다."""
    loaded = _load(now, pc)
    if loaded is None:
        return None
    data, rows_, _age, _now = loaded
    nxt = data.get("next")
    return {"rows": rows_, "switch_pct": _nonneg_int(data.get("switch_pct")), "next": nxt if isinstance(nxt, str) else "",
            "switched_at": _nonneg_int(data.get("switched_at")),
            "ts": data["ts"]}


def active(*, now=None, pc=""):
    """활성 계정의 두 창과 자동 전환 칸 `{name, weekly, session, switch_pct, switched_at, ts}` — `ts` 는 잰 시각(초)이다.

    `weekly`·`session` 은 그 창의 초기화가 지났으면 0, 모르면 None. 없음·낡음·꼴 깨짐·활성 행 없음이면 None."""
    loaded = _load(now, pc)
    if loaded is None:
        return None
    data, rows, _age, now = loaded
    row = next((r for r in rows if r["active"]), None)
    if row is None:
        return None

    def used(pct, resets_at):
        if pct is None:
            return None
        return 0 if _reset_passed(resets_at, now) else pct
    return {"name": row["name"], "weekly": used(row["weekly_pct"], row["resets_at"]),
            "session": used(row["session_pct"], row["session_resets_at"]),
            "switch_pct": _nonneg_int(data.get("switch_pct")), "switched_at": _nonneg_int(data.get("switched_at")),
            "ts": data["ts"]}
