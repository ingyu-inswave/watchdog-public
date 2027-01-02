"""설정 「PC」 카드의 「구성」 줄(이슈 #20676 판 8) — 지금 구성과, 다른 구성으로 갈 때 칠 명령.

구성은 어디에도 저장하지 않는다. 주인 파일(`owner`)과 이미 읽은 PC 행, `<상태 뿌리>/move/` 의 기록 셋에서 끌어낸다(DB 를 안 연다).
상태마다의 글은 `specs/2026-12-27-console-move-20676-mockups/decisions.md` 가 정본이다.

`records` 가 파일을 읽고, `direct` 가 직접 주소를 누가 받는지 재고, `derive` 가 상태 사전 하나를 내고(파일을 안 읽는다), `line` 이 HTML 로 그린다. 다른 PC 가 등록돼 있지 않고
옮긴 기록도 없으면 `derive` 가 None 이다. 있는데 못 읽은 기록은 `BAD` 이고, 「못 읽었다」·「못 쟀다」로 적는다 — 괜찮다고 읽지 않는다.

점검 기록에 `"busy": true` 가 있으면 재는 중이다(`BUSY_S` 를 넘기면 멈춘 것으로 본다). 되돌릴 곳의 이름은 이 자리의 `state.json`
(끝이 `done` 이고 `to` 가 이 PC)에서 읽는다. 장부의 끝이 비었는데 적힌 프로세스(`pid`, `born`)가 없으면 옮기던 명령이 죽은 것이다."""
import datetime as dt
import json
import os
import re
import time
import traceback
import urllib.parse

import owner
import sitecfg
import ui
import wdhome

NAMES = {"one": "한 PC", "add": "한 PC 에 작업자 더하기", "own": "관제소 따로"}
BAD = object()                  # 기록 파일이 있는데 못 읽었다
BUSY_S = 900                    # 「재는 중」 표지가 이보다 묵으면 재던 명령이 멈춘 것이다
FAIL_MARK_S = 7 * 86400         # 「옮기다 되돌렸다」 표지가 접힌 줄에 서는 동안
HELD = "새 발사를 멈춰 두었다"
NOWHERE = "이 머신"             # 관제소 PC 의 행이 없을 때의 이름
STATUS_CMD = "bin/console-move --status"
STEPS = ("멈추고 도는 일이 끝나기를 기다린다", "콘솔을 끄고 쓰기를 막는다", "자료를 마지막으로 옮긴다", "{to} 에서 켜고 화면 셋을 열어 본다",
         "직접 주소를 넘기고 멈춘 것을 다시 켠다")
STEP_AT = {"prepare": 1, "hold": 1, "stop": 2, "send": 3, "yield": 3, "sit": 4, "link": 5, "go": 5}
STEP_SAY = ("배치와 5분 점검과 머지 큐를 멈췄다. 산 세션은 그대로 돈다.", "이때부터 새로 적는 것은 받지 않는다.", "DB 와 그사이 바뀐 것을 보낸다.",
            "{to} 의 콘솔을 켜고 화면이 열리는지 본다.", "같은 주소가 {to} 의 관제소로 간다.")
ORDINAL = ("첫", "둘째", "셋째", "넷째", "다섯째")
DIRECT = {"here": " 직접 주소는 {hub} 바로 받는다. {old} 꺼져도 열린다.", "old": " 직접 주소는 {old} 받아 넘긴다. {old} 꺼지면 도메인으로 연다.",
          "other": " 직접 주소는 다른 PC 가 받아 넘긴다. 그 PC 가 꺼지면 도메인으로 연다.", "unknown": " 직접 주소를 지금 어느 PC 가 받는지는 모른다. 안 열리면 도메인으로 연다.", "": ""}
ARROW = {"ok": "check_circle", "no": "warning", "na": "circle"}
CHIPS = {"ok": ("모자란 것이 없다", "check_circle", "ok"), "need": ("모자란 것", "warning", "wr"), "slow": ("지금보다 느리다", "warning", "wr"),
         "busy": ("재는 중", "progress_activity", "mut"), "err": ("못 쟀다", "priority_high", "dg")}


# ── 읽기 ─────────────────────────────────────────────────────────────────────

def _load(path):
    """기록 하나 → 사전, 없으면 None, 못 읽었으면 `BAD`."""
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
    except FileNotFoundError:
        return BAD if os.path.islink(path) else None
    except (OSError, ValueError, RecursionError):
        return BAD
    return d if isinstance(d, dict) else BAD


def _mtime(path):
    try:
        return os.stat(path).st_mtime
    except OSError:
        return 0.0


def records():
    """`move/` 의 기록 → `{"move": (장부, 고친 때) | None, "copy": 사본 장부 | None, "checks": {PC: (점검, 고친 때)}}`."""
    base = wdhome.path("move")
    try:
        names = os.listdir(base)
    except FileNotFoundError:
        return {"move": None, "copy": None, "checks": {}}
    except OSError:
        return {"move": (BAD, 0.0), "copy": None, "checks": {}}
    def one(n):
        p = os.path.join(base, n)
        return _load(p), _mtime(p)
    checks = {m[1]: one(n) for n in names if (m := re.fullmatch(r"check-([a-z0-9][a-z0-9-]{0,23})\.json", n))}
    move = one("state.json") if "state.json" in names else None
    if move and _ledger(move[0]) and move[0]["end"] == "" and move[0].get("pid"):
        import copystate
        # pid 는 다시 쓰이니 뜬 때까지 견준다
        move[0]["cut"] = not move[0].get("born") or copystate._proc_start(move[0]["pid"]) != move[0]["born"]
    return {"move": move,
            "copy": one("copy.json")[0] if "copy.json" in names else None, "checks": checks}


def direct(move):
    """직접 주소를 지금 누가 받나 → `here`(이 콘솔) | `old`(장부의 앞 PC 가 앞문으로) | `other`(다른 PC 의 앞문) | `unknown` | 빈 글(직접 주소가 없다).

    장부는 옮기던 때의 값이라 그것만 믿지 않는다(이슈 #20913). 콘솔이 듣는 자리(`[console] bind`)와 앞문의 주소(`redirect`)가 먼저이고, 장부는
    앞문이 앞의 PC 인지 가르는 데만 쓴다. 앞문의 주소가 이 PC 로 왔는데 콘솔이 거기서 안 들으면 모르는 것이다."""
    import config           # 함수 안 — 설정 카드에서만 싣는다
    import front
    bind, ahead = config.CONSOLE_BIND.strip().strip("[]"), config.CONSOLE_REDIRECT
    listens = not sitecfg.is_loopback(bind)
    if not ahead:
        return "here" if listens else ""
    book = move[0] if move and isinstance(move[0], dict) else {}
    door = book.get("front")
    old = isinstance(door, dict) and bool(_text(door.get("bind"))) and book.get("url") == ahead
    try:
        ip = front.address(door["bind"] if old else urllib.parse.urlsplit(ahead).hostname)
        if not front.here(ip):
            return "old" if old else "other"
        return "here" if listens and (bind in ("0.0.0.0", "::") or front.address(bind) == ip) else "unknown"
    except front.Failed:
        return "unknown"


# ── 판정 ─────────────────────────────────────────────────────────────────────

def _epoch(v):
    """기록의 때(epoch 초나 ISO 글) → epoch 초, 못 읽으면 None."""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v) if 0 < v < 1e11 else None
    try:
        return dt.datetime.fromisoformat(v).timestamp()
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _when(t, now):
    if t is None:
        return "때를 모른다"
    d = dt.datetime.fromtimestamp(t)
    return d.strftime("%H:%M" if d.date() == dt.datetime.fromtimestamp(now).date() else "%m-%d %H:%M")


def _text(v):
    return v if isinstance(v, str) else ""


def _list(v):
    return [x for x in v if isinstance(x, dict)] if isinstance(v, list) else []


def _josa(word, a, b):
    import repo_state       # 함수 안 — 조사 도우미만 쓴다
    if re.search(r"[aeiou]r$", word.lower()):       # tower 는 「타워」로 읽는다 — 받침이 없다
        return f"{word} {b}"
    return repo_state.josa(word, a, b)


def _ledger(v):
    """옮기기 장부의 꼴이 맞나 — 끝(`end`)과 걸음이 있어야 읽는다."""
    return isinstance(v, dict) and v.get("end") in ("", "done", "undone", "failed") and isinstance(v.get("steps"), list)


def _pos(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and x > 0


def _speed(sp):
    """점검의 `speed` → (줄, 다 쟀나, 판정). 화면마다의 두 값(ms)에서 배수를 낸다."""
    sp = sp if isinstance(sp, dict) else {}
    screens = sp.get("screens") if isinstance(sp.get("screens"), dict) else {}
    pairs = {n: (s["here"], s["there"]) for n, s in screens.items() if isinstance(s, dict) and _pos(s.get("here")) and _pos(s.get("there"))}
    verdict = sp.get("verdict")
    if not pairs or verdict not in ("faster", "same", "slower"):
        why = _text(sp.get("why"))
        return ("na", "빠르기", f"못 쟀다 — {why}" if why else "못 쟀다", ""), False, ""
    ratios = [t / h if verdict == "slower" else h / t for h, t in pairs.values()]
    lo, hi = f"{min(ratios):.1f}", f"{max(ratios):.1f}"
    times = lo if lo == hi else f"{lo}~{hi}"
    said = {"faster": f"{times}배 빠르다", "slower": f"{times}배 느리다", "same": f"빨라지지 않는다. 화면에 따라 {times}배"}[verdict]
    if "issues" in pairs:
        said += ". 이슈 목록이 {:.2f}초에서 {:.2f}초".format(*(v / 1000 for v in pairs["issues"]))
    missing = len(screens) - len(pairs)
    if missing:
        said += f". 화면 {missing}개는 못 쟀다"
    return ("na" if missing else "no" if verdict == "slower" else "ok", "빠르기", said, ""), not missing, verdict


def _check(pc, got, hub, now):
    """점검 기록 하나 → `{"pc", "at", "kind": ok|need|slow|busy|err, "rows": [(ok|no|na, 이름, 값, 고칠 것)], "say", "n"}`."""
    d, mtime = got
    out = {"pc": pc, "rows": [], "say": "", "n": 0}
    if d is BAD:
        return {**out, "at": f"{_when(mtime or None, now)} 에 적혔다", "kind": "err", "say": "재 본 결과를 못 읽었다. 다시 친다."}
    at = _epoch(d.get("at")) or mtime or None
    if d.get("busy"):
        age = now - (at or 0)
        if age < BUSY_S:
            return {**out, "at": f"{max(1, int(age // 60) + 1)}분째", "kind": "busy", "say": f"{hub} 와 {pc} 에서 같은 화면 다섯을 번갈아 짓는다."}
        return {**out, "at": f"{_when(at, now)} 에 시작했다", "kind": "err", "say": "재다가 멈췄다. 다시 친다."}
    speed, measured, verdict = _speed(d.get("speed"))
    items = _list(d.get("items"))
    rows, blocks, unknown = [speed], 0, False
    for i in items:
        level = i.get("level")
        blocks += level == "block"
        unknown |= level not in ("ok", "block", "warn")
        kind = {"ok": "ok", "block": "no", "warn": "no"}.get(level, "na")
        rows.append((kind, _text(i.get("label")) or _text(i.get("key")), _text(i.get("text")) or ("못 쟀다" if kind == "na" else ""), _text(i.get("fix"))))
    if verdict == "slower":
        kind = "slow"
    elif blocks:
        kind = "need"
    elif not items or unknown or not measured or d.get("ok") is not True:
        kind = "err"
    else:
        kind = "ok"
    return {**out, "at": f"{_when(at, now)} 에 쟀다", "kind": kind, "rows": rows, "say": _text(d.get("why")), "n": blocks}


def _moving(m, now):
    steps = _list(m.get("steps"))
    cur = next((s for s in reversed(steps) if not s.get("done_at")), steps[-1] if steps else {})
    at, began = STEP_AT.get(cur.get("name"), 1), _epoch(cur.get("at"))
    to = _text(m.get("to")) or "새 PC"
    said = " ".join(x for x in (STEP_SAY[at - 1].format(to=to), _text(cur.get("note"))) if x)
    return {"from": _text(m.get("from")), "to": to, "at": at, "right": "" if began is None else f"{max(1, int((now - began) // 60) + 1)}분째", "body": said}


def _failed(m, mtime, checks, now):
    """지거나 되돌린 옮기기 → 띠에 쓸 것, 다음 `--check` 가 덮었으면 None. 콘솔을 끈 뒤에 지고 되돌리기를 못 마친 것(`lost`)은 안 덮인다."""
    steps = _list(m.get("steps"))
    by = {s.get("name"): s for s in steps}
    at_step = m.get("at_step")
    t = _epoch(by.get(at_step, {}).get("at")) or mtime or None
    lost = m.get("end") == "failed" and "stop" in by
    if not lost and t is not None and any((_epoch(d.get("at") if isinstance(d, dict) else None) or mt) > (mtime or t) for d, mt in checks.values()):
        return None
    why = _text(m.get("why")) or "까닭은 적혀 있지 않다"
    if not why.endswith("."):
        why += "."
    if at_step in STEP_AT:
        why = f"{ORDINAL[STEP_AT[at_step] - 1]} 걸음에서 졌다: {why}"
    down = None
    if "stop" in by:
        began = _epoch(by["stop"].get("at"))
        sec = mtime - began if began and mtime else 0
        down = f"{max(1, round(sec / 60))}분" if 0 < sec < 86400 else "몇 분"
    fresh = lost or t is None or now - t < FAIL_MARK_S
    return {"at": _when(t, now), "to": _text(m.get("to")) or "새 PC", "why": why, "down": down, "lost": lost, "fresh": fresh}


def _copyrun(c, hub, sess, now):
    old = _text(c.get("from")) or "앞의 관제소 PC"
    waiting = [(_text(w.get("pc")), _text(w.get("why"))) for w in _list(c.get("waiting")) if _text(w.get("pc"))]
    done = {s if isinstance(s, str) else s.get("name") for s in c.get("steps", ()) if isinstance(s, str) or (isinstance(s, dict) and s.get("done_at"))} \
        if isinstance(c.get("steps"), list) else set()
    held = [w for w, _ in waiting]
    total = [x for x in dict.fromkeys([*sess, *held]) if x != old]
    back = [x for x in total if x not in held]
    return {"old": old, "on": f'{_when(_epoch(c.get("at")), now)} 에 켰다', "copy": f'마지막 사본 {_when(_epoch(c.get("copy_at")), now)}',
            "n": f"{len(back)} / {len(total)}", "back": back, "waiting": waiting, "done": done}


def derive(own, board, rec, copy_pc="", now=None, direct="unknown"):
    """주인(`owner.state`), PC 행(`pcs.board` 꼴), `records()`, `direct()` 의 답 → 줄의 상태 사전, 줄이 없으면 None."""
    now = time.time() if now is None else now
    hub_row = next((p for p in board if p["ssh"] == "local"), None)
    hub = hub_row["name"] if hub_row else NOWHERE
    others = [p for p in board if p["ssh"] != "local"]
    move, mtime = rec["move"] or (None, 0.0)
    copy, checks = rec["copy"], rec["checks"]
    bad = [w for w, broken in (("주인 파일", bool(own.error)), ("옮긴 기록", move is not None and not _ledger(move)),
                               ("사본으로 켠 기록", copy is not None and (copy is BAD or not isinstance(copy.get("end"), str)))) if broken]
    mv = move if move is not None and "옮긴 기록" not in bad else None
    cp = copy if copy is not None and "사본으로 켠 기록" not in bad else None
    pending = cp is not None and cp["end"] != "done"
    if not others and not (own.gen >= 1 or bad or pending or (mv and mv["end"] != "done")):
        return None
    workers = [p["name"] for p in others if p["jobs"] == "session" and not p.get("leaving")]
    cur = "one" if not workers else "own" if hub_row and hub_row["jobs"] != "session" else "add"
    sess = ([hub] if cur != "own" else []) + workers
    s = {"cur": cur, "hub": hub, "sess": sess, "pcs": [p["name"] for p in board], "bad": bad, "error": own.error}
    if bad:
        return {**s, "open": True}
    if mv and mv["end"] == "" and mv.get("cut"):
        return {**s, "cut": _moving(mv, now), "open": True}
    if mv and mv["end"] == "":
        return {**s, "move": _moving(mv, now), "open": True}
    if pending:
        to = _text(cp.get("to")) or hub
        return {**s, "hub": to, "copyrun": _copyrun(cp, to, sess, now), "open": True}

    live = [p for p in others if not p.get("leaving")]
    cands = [p for p in live if p["on_mode"] == "always"]
    rest = [p["name"] for p in live if p["on_mode"] != "always"]
    seen = [((_epoch(d.get("at")) if d is not BAD else None) or mt, p["name"]) for p in cands for d, mt in [checks.get(p["name"], (None, 0))]
            if d is not None]
    to = max(seen)[1] if seen else min(cands, key=lambda p: (p["rank"], p["name"]))["name"] if cands else None
    s["to"] = to
    s["skip"] = f'{_josa(", ".join(rest), "은", "는")} 가끔 켜는 PC 라 뺐다.' if rest else ""
    s["check"] = _check(to, checks[to], hub, now) if to in checks else None
    s["copy"] = "" if copy_pc == (hub_row and hub_row["name"]) else copy_pc
    s["copy_is_hub"] = bool(copy_pc) and not s["copy"]
    if mv and mv["end"] in ("undone", "failed"):
        if fail := _failed(mv, mtime, checks, now):
            s["fail"], s["open"] = fail, fail["fresh"]
    moved = mv and mv["end"] == "done" and mv.get("to") == hub
    by_copy = cp is not None and cp.get("to") == hub and not moved
    back = _text(mv.get("from")) if moved else _text(cp.get("from")) if by_copy else ""
    # 옮긴 근거. 번호는 처음 옮기다 되돌린 때에도 오른다
    was = bool(moved or by_copy or own.gen >= 1 and not (mv and mv["end"] in ("undone", "failed") and mv.get("first")))
    if was and not back and len(others) == 1:
        back = others[0]["name"]
    s["back"], s["by_copy"], s["was"] = back, by_copy, was
    # 사본으로 켠 관제소의 앞문은 앞의 PC 가 `--join` 으로 돌아와야 서는데, 섰는지는 여기 안 적힌다
    s["direct"] = "unknown" if by_copy and direct in ("old", "other") else "other" if direct == "old" and not moved else direct
    return s


# ── 그리기 ───────────────────────────────────────────────────────────────────

def _mu(h):
    return f'<p class="mu">{h}</p>'


def _edit(pc, pcs, text=None):
    return f'<a href="#pc-edit-{ui.esc(pc)}">{ui.esc(text or f"{pc} 고치기")}</a>' if pc in pcs else ui.esc(text or pc)


def _stp(title, *body):
    return f'<div class="stp"><p>{title}</p>{"".join(body)}</div>'


def _row(key, cur, right, desc, body=""):
    r = '<span class="cur">지금</span>' if cur else f"<span>{right}</span>"
    return f'<li{" aria-current=true" if cur else ""}><div class="ch"><b>{NAMES[key]}</b>{r}</div>{_mu(desc)}{body}</li>'


def _result(c, pcs):
    import pc_view
    esc = ui.esc
    word, ic, tone = CHIPS[c["kind"]]
    if c["kind"] == "need":
        word = f'{word} {c["n"]}'

    def one(r):
        kind, name, value, fix = r
        fix = esc(fix)
        for pc in pcs:
            fix = re.sub(rf"(?<![a-z0-9-]){re.escape(pc)} 고치기", _edit(pc, pcs), fix)
        return f'<div class="{kind}">{ui.icon(ARROW[kind])}<dt>{esc(name)}</dt><dd>{esc(value)}{_mu(fix) if fix else ""}</dd></div>'
    show = [r for i, r in enumerate(c["rows"]) if not i or r[0] != "ok"]        # 첫 줄은 빠르기다 — 갖췄어도 편다
    rest = [r for i, r in enumerate(c["rows"]) if i and r[0] == "ok"]
    h = (f'<div class="ckh"><p><b>{esc(c["pc"])} 를 잰 결과</b></p><span class="st {tone}">{ui.icon(ic)}{word}</span><span class="s12">{esc(c["at"])}</span></div>')
    if c["say"]:
        h += _mu(esc(c["say"]))
    if show:
        h += f'<dl>{"".join(map(one, show))}</dl>'
    if rest:
        h += pc_view._more(f"갖춘 것 {len(rest)}", f'<dl>{"".join(map(one, rest))}</dl>')
    return f'<div class="pc-ckr" aria-live="polite">{h}</div>'


def _go(s, pc):
    """「관제소 따로」로 가는 길 — 지금 칠 명령만 상자로 선다."""
    import pc_view
    esc, c = ui.esc, s["check"] if pc == s["to"] else None
    if not pc:
        return _mu(f'늘 켜 둔 다른 PC 가 없다. {esc(s["skip"])}{" " if s["skip"] else ""}PC 를 더한 뒤 여기에 명령이 나온다.')
    where = _mu(f'명령은 관제소 PC({esc(s["hub"])}) 의 관제소 디렉터리에서 친다. 터미널이 없으면 복사해서 세션에 맡겨도 된다.'
                + (f' {esc(s["skip"])}' if s["skip"] else ""))
    check = pc_view._cmd(f"bin/console-move --check {pc}", f"{pc} 를 재 본다")
    move = f"bin/console-move {pc}"

    def later(why):
        return _stp("옮긴다", _mu(f"<code>{esc(move)}</code> — {why}"))
    if not c:
        return (where + _stp(f"{esc(pc)} 를 재 본다", _mu("같은 화면을 거기서 지어 몇 배 빠른지 보고, 디스크와 메모리와 시계와 연결을 본다. 아무것도 안 옮긴다."), check)
                + later("재 본 결과에 모자란 것이 없으면 여기에 나온다."))
    result = _result(c, s["pcs"])
    if c["kind"] == "busy":
        return where + _stp(f"{esc(pc)} 를 재 본다", result) + later("다 재면 여기에 나온다.")
    if c["kind"] == "ok":
        cost = f'관제소가 몇 분 멈추고 이 화면도 그동안 안 열린다. 도는 세션은 그대로 돈다. 10분을 넘기거나 어디서든 지면 {esc(s["hub"])} 로 되돌린다.'
        return where + result + _stp("옮긴다", _mu(cost + " 날은 사람이 정한다."), pc_view._cmd(move, f"{_josa(pc, '으로', '로')} 옮긴다"))
    if c["kind"] == "slow":
        return where + result + later("모자란 것이 없으면 옮길 수는 있지만, 화면이 느려진다. 다른 PC 를 재 본다." if c["n"] else "옮길 수는 있지만 화면이 느려진다. 다른 PC 를 재 본다.")
    return where + result + _stp("다시 재 본다" if c["kind"] == "err" else "채운 뒤 다시 재 본다", check) + later("모자란 것이 없으면 여기에 나온다.")


def _dead(s):
    import pc_view
    cp = s["copy"]
    if cp:
        body = (_mu(f"{ui.esc(cp)} 의 관제소 디렉터리에서 친다. 잃는 것은 길어야 마지막 10분이다. 그때는 이 화면이 안 열린다. 사본 감시를 깔아 두었으면 {ui.esc(_josa(cp, '이', '가'))} 보내는 알림에 이 명령이 적힌다.")
                + pc_view._cmd("bin/console-move --from-copy", "사본으로 켠다"))
    else:
        why = "사본을 둘 PC 가 관제소 PC 자신이다." if s["copy_is_hub"] else "사본을 둘 PC 를 안 골랐다."
        body = _mu(f'{why} {ui.esc(_josa(s["hub"], "이", "가"))} 죽으면 켤 사본이 없다. <a href="{ui.addr("/settings?at=copy.pc")}">사본을 둘 PC 고르기</a>')
    return f'<li><div class="ch"><b>관제소 PC 가 죽으면</b></div>{body}</li>'


def _rows(s):
    """구성 셋의 줄 — 늘 같은 차례이고 지금 것에 「지금」."""
    import pc_view
    esc, cur, hub = ui.esc, s["cur"], s["hub"]
    workers = [x for x in s["sess"] if x != hub]
    if cur == "own" and not s["was"]:           # 관제소 PC 의 「받는 일」을 줄여 만든 구성이다. 되돌릴 곳도 앞문도 없다
        screen, full = "화면에서 바꾼다 · 안 멈춘다", f"{_edit(hub, s['pcs'])}에서 「받는 일」을 「세션까지」로 바꾼다."
        return [_row("one", False, screen, f'{full} 그 뒤 {", ".join(_edit(x, s["pcs"]) for x in workers)}에서 「세션 그만 받기」를 누른다.'),
                _row("add", False, screen, full),
                _row("own", True, "", f"{esc(_josa(hub, '은', '는'))} 화면과 DB 만 맡고 세션은 {esc(_josa(', '.join(workers), '이', '가'))} 돌린다. 관제소를 다른 PC 로 옮길 수도 있다.",
                     _go(s, s["to"]))]
    if cur == "own":
        old = s["back"] or "앞의 관제소 PC"
        back = "add" if len(workers) > 1 else "one"
        if s["by_copy"]:
            said = _mu(f"사본으로 켠 관제소라 되돌리는 명령은 없다. {esc(_josa(old, '을', '를'))} 켜서 <code>bin/console-move --join</code> 으로 받은 뒤 아래 차례로 옮긴다.")
            body, how = said + (_go({**s, "to": old, "check": s["check"] if s["to"] == old else None}, old) if s["back"] else ""), "명령으로 옮긴다"
        else:
            body = (_mu(f"명령은 관제소 PC({esc(hub)}) 의 관제소 디렉터리에서 친다. 관제소가 몇 분 멈추고, 그사이 새로 생긴 이슈와 대화도 함께 돌아온다. 지면 {esc(hub)} 의 것을 그대로 쓴다.")
                    + pc_view._cmd("bin/console-move --back", f"{_josa(old, '으로', '로')} 되돌린다"))
            how = "명령으로 되돌린다"
        own = (f"{esc(_josa(hub, '은', '는'))} 화면과 DB 만 맡고 세션은 {esc(_josa(', '.join(workers), '이', '가'))} 돌린다."
               + esc(DIRECT[s["direct"]].format(hub=_josa(hub, "이", "가"), old=_josa(old, "이", "가"))))
        return [_row("one", False, how if back == "one" else "되돌린 뒤 화면에서",
                     f"관제소도 세션도 {esc(old)} 에서." if back == "one" else "되돌린 뒤 작업자마다 고치기의 「세션 그만 받기」를 누른다.", body if back == "one" else ""),
                _row("add", False, how if back == "add" else "되돌린 뒤 화면에서",
                     f"관제소는 {esc(old)}, 세션은 나눠서." if back == "add" else "되돌린 뒤 아래 목록에서 PC 를 눌러 「받는 일」을 「세션까지」로 바꾼다.",
                     body if back == "add" else ""),
                _row("own", True, "", own)]
    screen = "화면에서 바꾼다 · 안 멈춘다"
    one = "관제소도 세션도 한 PC 에서." if cur == "one" else f'{", ".join(_edit(x, s["pcs"]) for x in workers)}에서 「세션 그만 받기」를 누른다.'
    add = ("아래 목록에서 PC 를 눌러 「받는 일」을 「세션까지」로 바꾼다. 살 것 없이 세션을 나눈다." if cur == "one"
           else f"관제소는 {esc(hub)} 에 두고 세션을 {esc(_josa(', '.join(s['sess']), '이', '가'))} 나눠 돈다.")
    own = "다른 PC 하나가 화면과 DB 만 맡는다. 세션과 시험이 바빠도 화면이 안 느려진다."
    if s["to"] in s["sess"]:
        own += (f" {esc(_josa(s['to'], '은', '는'))} 옮긴 뒤 새 이슈의 세션을 안 받는다. 거기서 하던 저장소 이슈는 워크트리가 있는 그 PC 에서 잇고, "
                "띄울 때 고르면 다른 PC 로 간다.")
    return [_row("one", cur == "one", screen, one), _row("add", cur == "add", screen, add),
            _row("own", False, "명령으로 옮긴다 · 몇 분 멈춘다", own, _go(s, s["to"]))]


def _band(kind, title, *body):
    return (f'<div class="band{" dg" if kind == "dg" else ""}" role="status">{ui.icon("priority_high" if kind == "dg" else "warning")}'
            f'<div><p class="t">{title}</p>{"".join(f"<p>{b}</p>" for b in body)}</div></div>')


def line(s):
    """상태 사전 → 「구성」 줄의 HTML."""
    import pc_view
    esc, rung = ui.esc, pc_view._rung
    cur, hub = s["cur"], s["hub"]
    name, chip, busy = NAMES[cur], "", ""
    say = f"화면도 세션도 {hub} 에서 돈다" if cur == "one" else f'관제소는 {hub}, 세션은 {", ".join(s["sess"])}'

    def mark(tone, ic, word):
        return f'<span class="st {tone}">{ui.icon(ic)}{word}</span>'
    if s["bad"]:
        chip = mark("wr", "warning", "기록을 못 읽었다")
        why = esc(s["error"]) or f'{esc(", ".join(s["bad"]))}이 있는데 못 읽었다.'
        body = (_band("wr", f'{esc(_josa(", ".join(s["bad"]), "을", "를"))} 못 읽었다', why, "관제소가 어디까지 옮겨졌는지 이 화면은 모른다. 아래를 쳐서 본다.")
                + pc_view._cmd(STATUS_CMD, "지금 상태를 본다"))
    elif m := s.get("cut"):
        to = esc(_josa(m["to"], "으로", "로"))
        chip = mark("dg", "priority_high", "옮기다 끊겼다")
        body = (_band("dg", f"{to} 옮기다 끊겼다", f'옮기는 명령이 {ORDINAL[m["at"] - 1]} 걸음에서 끝났다: {esc(STEPS[m["at"] - 1].format(to=m["to"]))}.',
                      "새 발사는 멈춘 채일 수 있다. 관제소 디렉터리에서 아래를 치면 이어서 되돌린다. 마지막 걸음이었으면 앞으로 마친다.")
                + pc_view._cmd("bin/console-move --undo", "이어서 되돌린다") + pc_view._cmd(STATUS_CMD, "지금 상태를 본다"))
    elif m := s.get("move"):
        name, say = "옮기는 중", f'{m["from"] or hub} 에서 {_josa(m["to"], "으로", "로")}'
        chip = mark("mut", "progress_activity", f'{m["at"]} / 5')
        rungs = "".join(rung("ok" if i < m["at"] else "now" if i == m["at"] else "wait", title.format(to=m["to"]), m["right"] if i == m["at"] else "",
                             f'<p>{esc(m["body"])}</p>' if i == m["at"] else "") for i, title in enumerate(STEPS, 1))
        body = f'<ul class="pc-rungs">{rungs}</ul>' + _mu(f'둘째 걸음부터 몇 분 동안 이 화면이 안 열린다. 끝나면 같은 주소로 {esc(m["to"])} 의 관제소가 열린다. 지면 {esc(hub)} 의 것이 다시 열린다.')
        busy = f' data-busy="{ui.esc(ui.addr("/settings"))}"'
    elif f := s.get("copyrun"):
        name, say, chip = "사본으로 켰다", f"관제소는 {hub}", mark("dg", "priority_high", HELD)
        wait = ""
        if f["waiting"]:
            who = ", ".join(w for w, _ in f["waiting"])
            whys = ", ".join(w for _, w in f["waiting"] if w)
            wait = ((f'{esc(_josa(", ".join(f["back"]), "은", "는"))} 되살렸다. ' if f["back"] else "")
                    + (f'{esc(_josa(who, "을", "를"))} 기다린다({esc(whys)}). ' if whys else f'{esc(_josa(who, "이", "가"))} 닿지 않아 기다린다. ')
                    + "산 세션을 모른 채 풀면 한 이슈에 세션이 둘 뜬다. 다시 안 켤 PC 면 "
                    + ", ".join(_edit(w, s["pcs"]) for w, _ in f["waiting"]) + "에서 지운다.")
        names = ("start", "sessions", "merges", "go")
        titles = (f"{hub} 의 사본으로 켰다", "그사이 뜬 세션을 되살린다", "끝난 머지를 git 과 맞춘다", "발사를 푼다")
        at = next((i for i, n in enumerate(names) if n not in f["done"] and i), len(names))
        kinds = ["ok" if i < at else ("hold" if wait and i == 1 else "now") if i == at else "wait" for i in range(len(names))]
        rungs = "".join(rung(k, t, f["on"] if i == 0 else f["n"] if i == 1 else "", f"<p>{wait}</p>" if i == 1 and wait else "")
                        for i, (k, t) in enumerate(zip(kinds, titles)))
        body = f'<ul class="pc-rungs">{rungs}</ul>' + _mu(f'{esc(f["copy"])} 뒤에 적은 이슈와 결정은 없을 수 있다. {esc(_josa(f["old"], "이", "가"))} 다시 켜져도 옛 관제소는 안 뜬다. '
                                                          f'{esc(_josa(f["old"], "으로", "로"))} 돌아가는 명령은 발사가 풀린 뒤 여기에 나온다.')
    else:
        top = ""
        if x := s.get("fail"):
            to = esc(_josa(x["to"], "으로", "로"))
            if x["lost"]:
                chip = mark("dg", "priority_high", "옮기다 졌다")
                top = (_band("dg", f'{esc(x["at"])} 에 {to} 옮기다 졌다', esc(x["why"]), "되돌리기를 마쳤는지 모른다. 상태를 보고, 끊겼으면 이어서 되돌린다.")
                       + pc_view._cmd(STATUS_CMD, "지금 상태를 본다") + pc_view._cmd("bin/console-move --undo", "이어서 되돌린다"))
            else:
                chip = mark("wr", "warning", "옮기다 되돌렸다") if x["fresh"] else ""
                after = "콘솔은 멈추지 않았다." if x["down"] is None else f'{x["down"]} 멈췄고, 그동안 쓰기를 막아 잃은 것은 없다.'
                top = _band("wr", f'{esc(x["at"])} 에 {to} 옮기다 되돌렸다', esc(x["why"]), f"관제소는 {esc(hub)} 에서 그대로 돈다. {after}")
        # 되돌리기를 마쳤는지 모르면 다른 명령을 내지 않는다
        body = top if (s.get("fail") or {}).get("lost") else top + f'<ul class="pc-cfs">{"".join(_rows(s))}{_dead(s)}</ul>'
    return (f'<div class="pcs pc-conf" id="pc-conf"{busy}><details class="pmore"{" open" if s.get("open") else ""}><summary>{ui.icon("expand_more")}'
            f'<span class="cl"><span class="mu">구성</span><b>{name}</b><span class="mu">{esc(say)}</span>{chip}</span></summary>'
            f'<div class="in">{body}</div></details></div>')


def card(board, copy_pc="", now=None):
    """「PC」 카드에 실을 것 → `(끊긴 PC 의 띠보다 위인가, HTML)`. 줄이 없으면 `(False, "")`."""
    try:
        rec = records()
        s = derive(owner.state(), board, rec, copy_pc, now, direct(rec["move"]))
        return (False, "") if s is None else (bool(s.get("move") or s.get("copyrun")), line(s))
    except Exception:  # noqa: BLE001 — 뜻밖의 꼴인 기록이 「PC」 카드를 죽이지 않는다. 읽은 것으로도 치지 않는다
        traceback.print_exc()
        broken = {"move": (BAD, 0.0), "copy": None, "checks": {}}
        return False, line(derive(owner.state(), board, broken, copy_pc, now))


# ── 상태 줄과 이슈 목록의 머리 ────────────────────────────────────────────────

def held():
    """발사를 멈춘 까닭, 안 멈췄으면 빈 글."""
    import hold             # 함수 안 — 화면 밖 판정이다
    return hold.why()


def hold_band():
    """이슈 목록 머리의 붉은 한 줄 — 안 멈췄으면 빈 글. 누르면 까닭과 「구성」 줄로 가는 링크가 펴진다."""
    why = held()
    if not why:
        return ""
    return (f'<details class="sinkband" role="status"><summary>{ui.icon("priority_high")} {HELD}</summary>'
            f'<div class="sinkband-more">{ui.esc(why)}<div class="why"><a href="{ui.addr("/settings#pc-conf")}">구성 보기</a></div></div></details>')
