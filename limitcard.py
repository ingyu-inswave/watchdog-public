"""한도 알림 카드 — 계정 한도·로그인 끊김으로 선 세션을 한 판에 카드 하나(표지 `wd.acct`)로 알린다(이슈 #20290).

정본: 설계서 `specs/2026-12-11-20253-pan2-schedule-and-limit.md` 4.1(차례)·4.3(로그인 끊김), 시안 판단 29~31·3절 빈칸 11(판의
시작·끝), 매트릭스 `specs/2026-12-12-20290-limit-realign.md`(행마다 카드 차례 — 이 모듈은 `limitcase.case` 의 판정을 읽는다).

- 판: 열린 판이 없을 때 한도·로그인 갈래 세션이 서면 열린다. 그 세션 수가 0 이 되면 마지막으로 한 번 고쳐 쓰고 닫힌다(카드를 낸
  판만). 열린 지 7일(`CLOSE_S`)이 지나면 조용히 닫고, 그때 선 세션은 새 판을 다시 열지 않는다(`aged`). 판 상태는 깨운 기록 옆
  `config.LIMIT_CARD_PATH` 에 적는다 — 콘솔·배치가 다시 떠도 이어 쓰고 소리 갈래를 되풀이하지 않는다.
- 차례: 1(바꿀 계정 있음, 조용히) · 1′(모든 계정 한도·관제소가 시각에 깨움, 소리) · 1″(관제소가 안 깨움, 소리, 누르면 계정 화면 —
  스냅숏을 모르면 내 차례) · 로그인 끊김만 있고 바꿀 성한 계정이 없으면 「로그인 끊김 — 재로그인이 필요하다」(소리) · 2(깨운 뒤,
  상한이 남으면 「내 손이 필요」 소리). 판이 1 을 넘어가면 1 로 되돌아가지 않는다(깨운 직후 대화 기록이 늦어도).
- 소리: 한 판에 첫 소리(1′·1″·로그인) 한 번, 실패·상한(차례 2) 한 번 더(판단 30). 자동 전환 실패는 늘 소리다(요구). 소리 차례는
  요구 종류 `acct_limit`(prio 4)에 소리 표지(`notify.ACCT_SOUND_TAG`)를 단다. 조용한 고쳐 쓰기는 판이 폰에서 울린 적이 있으면
  표지 없는 `acct_limit`(prio 3 — 낮 묶음으로 새지 않고 폰 카드를 조용히 갈아 끼운다), 울린 적 없는 판이면 통지 `limit_wake`
  (prio 3, 공장값 `notify.phone_notice=hold` 에서 낮 묶음). 모두 `notify._slot` 이 표지 `wd.acct` 로 낸다(리뷰 I4).

부르는 곳: 배치 10분 tick(`batch.limit_wake` 의 `limitwake.run(card=after_wake)` 와 그 뒤 `batch.limit_card` → `tick`), 개인 플러그인
`acct_room` 의 전환(`on_switch` — 판이 없으면 False 를 돌려 플러그인이 지금처럼 자기 알림을 낸다). 핵심 모듈이라 개인 플러그인을
import 하지 않는다.
"""
import contextlib
import fcntl
import json
import os
import sys
import time
import zlib

import acctroom
import config
import defaults
import limitcase
import limitwake
import notify

CLOSE_S = 7 * 86400                 # 판 7일 닫기(주간 창) — 안전 막이라 설정으로 빼지 않는다
NAMES_MAX = 3                       # 본문 첫머리에 적는 이름 수
FIRST = ("1′", "1″", "login")       # 첫 소리 갈래 — 한 판에 한 번
HELP = "2"                          # 실패·상한 소리 — 한 판에 한 번 더
QUIET_KIND, SOUND_KIND = "limit_wake", "acct_limit"
URL_LIM, URL_ME, URL_ACCT = "/issues#wf-g-resv", "/issues#wf-g-me", "/infra/claude"
_HUMAN_1PP = ("off", "no_switch", "unknown")       # 관제소가 안 깨우는 사람 몫(차례 1″)


# ---- 판 상태 파일 ----------------------------------------------------------------

def load(path):
    """판 상태 — 없음·깨짐이면 `{"open": False}`. 꼴이 틀린 칸은 버린다."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {"open": False}
    if not isinstance(data, dict) or data.get("open") not in (True, False):
        return {"open": False}
    st = {"open": data["open"]}
    for k, typ in (("since", int), ("n", int), ("step", str), ("eid", str), ("title", str)):
        v = data.get(k)
        if isinstance(v, typ) and not isinstance(v, bool):
            st[k] = v
    for k in ("sounded", "aged"):
        v = data.get(k)
        if isinstance(v, list):
            st[k] = [x for x in v if isinstance(x, str)]
    if st["open"] and "since" not in st:
        return {"open": False}
    return st


@contextlib.contextmanager
def _locked(path):
    """판 상태를 읽고 고쳐 쓰는 동안 잡는 잠금 — 배치 tick 과 플러그인 tick(전환)이 겹쳐도 한쪽 쓰기가 다른 쪽을 덮지 않는다."""
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path + ".lock", "a") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lk, fcntl.LOCK_UN)


def _new(now, aged=()):
    return {"open": True, "since": int(now), "step": "", "sounded": [], "eid": str(int(now)), "title": "", "n": 0,
            "aged": sorted(aged)}


# ---- 글 도우미 -------------------------------------------------------------------

def _name(x):
    iid, title = x.get("iid"), x.get("title") or ""
    return f"#{iid} {title}".strip() if iid else (title or (x.get("sid") or "")[:8])


def _names_line(names):
    names = [n for n in names if n]
    if not names:
        return ""
    more = len(names) - NAMES_MAX
    return " · ".join(names[:NAMES_MAX]) + (f" 외 {more}개" if more > 0 else "")


def _wait_title(head):
    """구획 머리 꼬리(`Case.head`) → 차례 1′ 제목. 「00:00 에 관제소가 깨운다 · 모든 계정 한도 · edge01 이 먼저 풀린다」 →
    「모든 계정 한도 — 00:00 에 관제소가 깨운다(edge01 이 먼저 풀린다)」. 모든 계정 한도가 아니면(행렬 5·15번) 「계정 한도 — …」."""
    parts = [p for p in (head or "").split(" · ") if p]
    if not parts:
        return "계정 한도 — 풀리면 관제소가 깨운다"
    leads = (limitcase.ALL_LIMITED, limitcase.AUTO_LIMITED)
    lead = next((p for p in parts if p in leads), "계정 한도")
    rest = [p for p in parts[1:] if p not in leads]
    return f"{lead} — {parts[0]}" + (f"({rest[-1]})" if rest else "")


def _healthy_other(acct, now, floor):
    """바꿀 성한 계정이 있나(활성 밖, 오류 없음, 두 창 모두 기준 −5%p 이하 — `limitcase._healthy`)."""
    rows = (acct or {}).get("rows") or []
    thr = limitwake.threshold({"switch_pct": (acct or {}).get("switch_pct") or 0}, floor)
    return any(not r.get("active") and limitcase._healthy(r, thr, now) for r in rows)


# ---- 차례(순수) ------------------------------------------------------------------

def _stage(items, acct, *, mode, now, floor):
    """지금 선 세션들의 차례 `(차례, 제목, 본문, 갈 곳, 소리 갈래인가)` — 없으면 None."""
    if not items:
        return None
    lim = [x for x in items if x["case"].why == "limit"]
    log = [x for x in items if x["case"].why == "login"]
    if lim:
        tail = f"로그인 끊김 {len(log)}개는 계정이 바뀌면 깨운다" if log else ""

        def body(xs):
            return "\n".join(b for b in (_names_line([_name(x) for x in xs]), tail) if b)
        human = [x for x in lim if x["case"].owner == "human" and x["case"].reason in _HUMAN_1PP]
        waits = [x for x in lim if x["case"].owner == "console" and not x["case"].soon]
        soon = [x for x in lim if x["case"].owner == "console" and x["case"].soon]
        if human:                                                                   # 1″(행렬 4·6·7·9·14)
            url = URL_ME if all(x["case"].reason == "unknown" for x in human) else URL_ACCT
            return "1″", "계정 한도 — 계정을 바꾸면 들고 있던 글부터 보낸다", body(human), url, True
        if waits:                                                                   # 1′(행렬 2·3·5·15)
            first = min(waits, key=lambda x: (x["case"].wake_at is None, x["case"].wake_at or 0))
            return "1′", _wait_title(first["case"].head), body(waits), URL_LIM, True
        if soon:                                                                    # 1(행렬 1·8·10)
            return "1", "계정 한도 — 곧 다른 계정으로 이어 간다", body(soon), URL_LIM, False
        cap = [x for x in lim if x["case"].reason == "cap"]                         # 상한·잡 표지·7일 지남(행렬 11·12)
        lead = "내 손이 필요" if cap else "계정 한도"
        extra = "" if cap else "자동으로 안 깨운다 — 배치 화면에서 본다"
        return (HELP, f"{lead} — {len(lim)}개는 멈춘 채",
                "\n".join(b for b in (body(cap or lim), extra) if b), URL_ME if cap else URL_LIM, bool(cap))
    names = _names_line([_name(x) for x in log])
    off = [x for x in log if x["case"].reason in ("off", "marked") or mode == "off"]
    if off:                                                                         # 행렬 18
        return "1″", "로그인 끊김 — 계정을 바꾸고 대화에서 보낸다", names, URL_ACCT, True
    cap = [x for x in log if x["case"].reason == "cap"]
    if cap:                                                                         # 행렬 19
        return HELP, f"내 손이 필요 — 로그인 끊김 {len(cap)}개는 멈춘 채", _names_line([_name(x) for x in cap]), URL_ME, True
    if all(x["case"].soon for x in log):                                            # 로그인이 이미 바뀌었다 — 다음 tick 에 깨운다
        return "1", "로그인 끊김 — 곧 관제소가 깨운다", names, URL_LIM, False
    if _healthy_other(acct, now, floor):                                            # 행렬 16
        return "1″", "로그인 끊김 — 계정을 바꾸면 관제소가 깨운다", names, URL_ACCT, True
    return "login", "로그인 끊김 — 재로그인이 필요하다", names, URL_ACCT, True      # 행렬 17(설계서 4.3)


def _kind(st, sound):
    """낼 종류 — 소리 차례와 이미 울린 판의 조용한 고쳐 쓰기는 `acct_limit`(폰 카드를 갈아 끼운다), 울린 적 없는 판은 `limit_wake`."""
    return SOUND_KIND if sound or st.get("sounded") else QUIET_KIND


def _advance(st, stage, title, body, url, wants_sound, *, force=False):
    """차례를 판 상태에 싣고 낼 글을 돌려준다 — 같은 차례 같은 제목이면 None. 소리는 갈래마다 한 판에 한 번.
    `force` 는 늘 소리인 차례(자동 전환 실패) — 같은 글이어도 내고 앞서 울렸어도 울린다."""
    if not force and (stage, title) == (st.get("step"), st.get("title")):
        return st, None
    sounded = list(st.get("sounded") or [])
    if force:
        sound = True
    elif stage in FIRST:
        sound = wants_sound and not (set(sounded) & set(FIRST))
    else:
        sound = wants_sound and HELP not in sounded
    kind = _kind(st, sound)
    if sound and stage not in sounded:
        sounded.append(stage)
    st = dict(st, step=stage, title=title, sounded=sounded)
    return st, {"kind": kind, "title": title, "body": body, "url": url, "sound": sound}


def step(state, cases, acct, *, mode, now, floor=90):
    """판 하나의 다음 상태와 낼 카드 `(새 상태, msg | None)` — 순수. `msg = {"kind", "title", "body", "url"(관제소 안 경로), "sound"}`.

    `cases` 는 `[{"sid", "iid", "title", "case": limitcase.Case}]`(한도·로그인 갈래 세션만), `acct` 는 `acctroom.rows()` 값,
    `mode` 는 `launch.limit_wake`, `floor` 는 `launch.acct_floor`(로그인 끊김의 「바꿀 성한 계정」 판정). 사람 터미널 세션은 세지
    않는다(행렬 13번)."""
    st = dict(state or {"open": False})
    counted = [x for x in cases if x["case"].reason != "interactive"]
    sids = {x["sid"] for x in counted}
    if st.get("open") and now - st.get("since", now) > CLOSE_S:                     # 7일 — 조용히 닫는다
        return {"open": False, "aged": sorted(sids)}, None
    aged = set(st.get("aged") or ()) & sids
    if not st.get("open"):
        fresh = [x for x in counted if x["sid"] not in aged]
        if not fresh:
            return {"open": False, "aged": sorted(aged)}, None
        st, use = _new(now, aged), fresh
    elif not counted:                                                               # 선 세션 수 0 — 마지막 고쳐 쓰기 뒤 닫는다
        if not st.get("step"):
            return {"open": False, "aged": []}, None
        # 닫힌 상태엔 eid 가 없다 — 끝 카드 dedup 이 판마다 갈리게 그 판의 eid 를 글에 싣는다(리뷰 I3)
        return {"open": False, "aged": []}, {"kind": _kind(st, False), "title": "계정 한도 끝 — 한도로 선 세션이 없다",
                                             "body": "", "url": "/issues", "sound": False, "eid": st.get("eid") or ""}
    else:
        st, use = dict(st, aged=sorted(aged)), counted
    st["n"] = len(use)
    got = _stage(use, acct, mode=mode, now=now, floor=floor)
    if got is None:
        return st, None
    if got[0] == "1" and st.get("step") not in ("", "1"):                          # 1 을 넘어간 판은 1 로 되돌리지 않는다
        return st, None
    return _advance(st, *got)


def step_after_wake(state, result, *, names, now):
    """차례 2(깨운 뒤) — `limitwake.run` 의 결과 dict 로. `names` 는 이슈 번호 → 「#N 제목」. 판이 없었으면 연다(행렬 8번)."""
    st = dict(state or {"open": False})
    if not st.get("open"):
        st = _new(now, st.get("aged") or ())
    a, failed = int(result.get("woken") or 0), int(result.get("failed") or 0)
    cap, push = len(result.get("cap") or ()), int(result.get("marked_live") or 0)
    unsure = int(result.get("unsure") or 0)
    bits = ([f"{a}개 다시 돎"] if a else []) + ([f"{unsure}개는 깨웠는지 모른다"] if unsure else []) \
        + ([f"{cap + push}개는 멈춘 채"] if cap + push else []) \
        + ([f"{failed}개는 다시 깨운다"] if failed else [])
    if not bits:
        return st, None
    stuck = sorted(result.get("stuck") or (), key=lambda s: s.get("why") != "cap")
    first = _names_line([names.get(s.get("issue_id")) or (s.get("bg") or s.get("sid") or "")[:8] for s in stuck])
    pcs = "·".join(sorted({s["pc"] for s in stuck if s.get("why") == "unsure" and s.get("pc")}))
    body = "\n".join(b for b in (first, f"{pcs} 에서 떴는지 모른다 — 저절로 다시 깨우지 않는다" if pcs else "",
                                  f"push 세션 {push}개는 배치 화면에서 본다" if push else "") if b)
    title = ("내 손이 필요" if cap else "계정 한도") + " — " + " · ".join(bits)
    return _advance(st, HELP, title, body, URL_ME if cap else URL_LIM, bool(cap))


# ---- 부수효과 --------------------------------------------------------------------

def _path(path):
    return path or config.LIMIT_CARD_PATH


def _emit(emit, st, msg):
    """카드 한 장 — 원장 dedup 은 판(eid, 닫는 글은 글에 실린 eid)·차례·글 서명(늘 소리인 차례는 시각까지). 소리 차례만 소리 표지를
    단다. 알림 실패가 판 상태를 되돌리지 않는다(이미 적었다)."""
    if msg is None:
        return
    sig = zlib.crc32(f"{msg['title']}\n{msg['body']}".encode("utf-8"))
    eid = msg.get("eid") or st.get("eid") or "x"
    nonce = f":{msg['at']}" if msg.get("at") else ""
    try:
        (emit or notify.emit)(msg["kind"], msg["title"], body=msg["body"],
                              url=config.OPS_SVC_BASE.rstrip("/") + msg["url"], prio=4 if msg["sound"] else 3,
                              tags=[notify.ACCT_SOUND_TAG] if msg["sound"] else [],
                              dedup=f"acct:{eid}:{st.get('step') or 'end'}:{sig:08x}{nonce}")
    except Exception as e:  # noqa: BLE001 — 알림 실패가 tick 을 끊으면 안 된다
        print(f"[limitcard] 알림 실패: {type(e).__name__}: {e}", file=sys.stderr)


def _apply(path, fn):
    """잠근 채 읽고 `fn(state) -> (새 상태, msg)` 를 적은 뒤 `(새 상태, msg)`."""
    path = _path(path)
    with _locked(path):
        st = load(path)
        new, msg = fn(st)
        if new != st:
            limitwake.save_state(path, new)
    return new, msg


def _counted_row(r):
    """카드가 셀 세션 목록 행인가 — 한도·로그인 갈래이고, 이슈가 닫히지 않았고, 살아 있거나 관제소가 이어 깨울 수 있는 꺼진 회차
    (이슈의 다음 회차 후보 `relaunch`·이슈 없는 배치 세션)."""
    if not r.get("limit_why") or r.get("kind") == "closed":
        return False
    return bool(r.get("live")) or r.get("kind") == "relaunch" or r.get("iid") is None


def tick(conn, *, now, emit=None, rows=None, case_of=None, path=None):
    """판 진행(차례 1·1′·1″·닫기) — 세션 목록 행에서 `limitcase.of_row` 를 모아 `step` 하고 바뀐 것만 낸다.
    `rows`(세션 목록 행)·`case_of(conn, 행, now)` 는 시험 대역 자리다 — 기본은 `sessionlist.list_rows_with_hidden` 과 `of_row`."""
    if rows is None:
        import sessionlist
        rows = sessionlist.list_rows_with_hidden(conn)[0]
    case_of = case_of or (lambda c, r, t: limitcase.of_row(c, r, now=t))
    cases = []
    for r in rows:
        if not _counted_row(r):
            continue
        try:
            c = case_of(conn, r, now)
        except Exception as e:  # noqa: BLE001 — 한 행의 판정 실패가 카드를 막지 않는다
            print(f"[limitcard] 판정 실패 {r.get('bg') or r.get('sid')}: {type(e).__name__}: {e}", file=sys.stderr)
            continue
        if c is not None:
            cases.append({"sid": r.get("sid") or r.get("bg") or "", "iid": r.get("iid"), "title": r.get("title") or "",
                          "case": c})
    acct = acctroom.rows(now=now)
    mode = defaults.get(conn, "launch.limit_wake")
    floor = defaults.get(conn, "launch.acct_floor") or 0
    st, msg = _apply(path, lambda s: step(s, cases, acct, mode=mode, now=now, floor=floor))
    _emit(emit, st, msg)


def _issue_names(stuck):
    """멈춘 것의 이슈 번호 → 「#N 제목」. 못 읽으면 빈 dict(본문이 세션 id 로 떨어진다)."""
    ids = {s.get("issue_id") for s in stuck or () if s.get("issue_id")}
    if not ids:
        return {}
    try:
        import tracker
        c = tracker.connect()
        try:
            out = {}
            for iid in ids:
                issue = tracker.get(c, iid)
                if issue is not None:
                    out[iid] = f"#{iid} {issue['title']}"
            return out
        finally:
            c.close()
    except Exception as e:  # noqa: BLE001
        print(f"[limitcard] 이슈 이름 못 읽음: {type(e).__name__}: {e}", file=sys.stderr)
        return {}


def after_wake(result, *, now=None, emit=None, path=None):
    """차례 2 — `limitwake.run(card=after_wake)` 가 깨운 tick 끝에 부른다."""
    now = time.time() if now is None else now
    names = _issue_names(result.get("stuck"))
    st, msg = _apply(path, lambda s: step_after_wake(s, result, names=names, now=now))
    _emit(emit, st, msg)


def _wake_mode():
    """`launch.limit_wake` — 전환 카드 글이 깨우기 약속을 할지 가른다. 못 읽으면 None(약속 없는 글)."""
    try:
        import tracker
        c = tracker.connect()
        try:
            return defaults.get(c, "launch.limit_wake")
        finally:
            c.close()
    except Exception as e:  # noqa: BLE001 — 설정을 못 읽어도 카드는 낸다
        print(f"[limitcard] 깨우기 설정 못 읽음: {type(e).__name__}: {e}", file=sys.stderr)
        return None


def switch_title(new, mode):
    """전환 성공 카드 제목 — 깨우기가 켜져 있을 때만 「곧 이어 간다」(m1). 꺼져 있으면 사람이 보내야 이어 간다."""
    head = f"계정 한도 — {limitcase._josa(new, '으로', '로')} 바꿨다"
    if mode == "off":
        return f"{head} · 자동 깨우기가 꺼져 있다 — 대화에서 보내면 이어 간다"
    return f"{head} · 곧 이어 간다" if mode else head


def on_switch(old, new, *, ok, detail="", now=None, emit=None, path=None, mode=None):
    """개인 플러그인 `acct_room` 의 전환 — 판이 열려 있으면 카드를 고쳐 쓰고 True(플러그인은 자기 알림을 안 낸다), 판이 없으면
    False(지금처럼 `acct_switch`·`acct_switch_fail` 을 낸다). 성공은 조용히(글은 `switch_title`, `mode` 를 안 주면 설정에서 읽는다),
    실패는 늘 소리 `acct_limit` 「자동 전환 실패 — 내 손이 필요」다 — 요구라 앞서 울렸어도, 같은 글이어도 낸다(리뷰 I4)."""
    del old
    now = time.time() if now is None else now
    seen = {}
    if ok and mode is None:
        mode = _wake_mode()

    def fn(st):
        seen["open"] = bool(st.get("open"))
        if not seen["open"]:
            return st, None
        if ok:
            return _advance(st, "sw", switch_title(new, mode), detail, URL_LIM, False)
        st, msg = _advance(st, HELP, "자동 전환 실패 — 내 손이 필요", detail, URL_ACCT, True, force=True)
        return st, dict(msg, at=int(now))
    st, msg = _apply(path, fn)
    if seen["open"]:
        _emit(emit, st, msg)
    return seen["open"]
