"""저장소 화면의 PC 쪽(이슈 #20676 판 7) — 어느 PC 에 있나, 어디가 집(머지와 push 를 하는 PC)인가, 작업자에 놓기, 집 옮기기.

**다른 세션 PC 가 없으면 `facts` 가 None 이고 화면은 지금 그대로다.** 「PC」 칸도 절도 「집」이라는 말도 안 선다.

걸음 둘이 판과 시트에 선다(`repos_steps` 의 틀). 놓는 일은 콘솔 밖의 유닛이 하고(`repolay`) 여기는 그 상태 파일을 그린다. 집을 옮기는 일은 1~2분이라 이 프로세스의
스레드가 `repohome.change` 를 부른다 — 콘솔이 그사이 다시 떴으면 DB 의 집을 읽어 됐는지 말한다. 후보마다 로그인과 커밋 안 한 것을 묻는 일도 스레드다(길면 20초). 도는 걸음은
`form[data-repo-live]` 를 품어 스크립트가 때마다 다시 묻는다.

- 못 읽은 것은 「없다」가 아니라 「모른다」다. 닿지 않는 PC 의 값은 마지막으로 본 것이라고 말한다.
- 집이 닿지 않으면 여기서 못 옮긴다. 기다릴지 옮길지는 「PC」 카드와 이슈 목록에서 PC 마다 고른다.
- 집을 옮겨도 안 따라가는 것(`differs`)은 고르기 앞에 말한다. 저장소의 이름이 아니라 선언과 배치의 사실로 가른다.
글과 배치는 `specs/2026-12-26-workers-20676-mockups/repo-home/decisions.md` 가 정본이다.
"""
import contextlib
import os
import shlex
import threading
import time

import config
import mirror
import pcmark
import pcready
import pcs
import repo_state
import repolay
import repos_page as page
import sessguard
import tracker
import ui

PC_PATH, LAY_PATH, STOP_PATH = "/repos/pc", "/repos/lay", "/repos/lay-stop"
HOME_PATH, MOVE_PATH, LIST_PATH = "/repos/home", "/repos/move", "/repos/live"
PATHS = (PC_PATH, LAY_PATH, STOP_PATH, HOME_PATH, MOVE_PATH, LIST_PATH)
LIVE_MS, LIST_MS = 2000, 10000
LOOK_KEEP = 60                  # 후보를 확인한 답을 다시 쓰는 시간(초)
SETTLE_SEC = 120                # 다 놓은 뒤 새 폴더가 거울에 닿기를 기다리는 시간. 넘겨도 안 보이면 없는 것이다
AWAY = ("cloud_off", "rs-c-off")
NOBODY = "관제소 PC"
AFTER = "창을 닫아도, 관제소가 다시 떠도 이어서 보낸다. 끝나거나 지면 알린다."
_LOCK = threading.Lock()
_LOOKS, _MOVES = {}, {}         # 저장소 키 → {"at", "want", "got": {PC: 답}} · {"to", "at", "done", "ok", "text"}
josa = repo_state.josa


# ── 사실 ─────────────────────────────────────────────────────────────

def facts(conn, items):
    """`{저장소 키: {"home", "hub", "pcs": [{"name", "hub", "state", …}]}}`, 다른 세션 PC 가 없으면 None. 집이 맨 앞이다. `items` 는 `repo_state.collect` 의 `repos`."""
    try:
        if not sessguard.has_far():
            return None
    except sessguard.RegistryError:
        return {k: None for k in items}
    rows = pcs.rows(conn)
    far = [r for r in rows if r["jobs"] == "session" and r["ssh"] != "local"]
    if not far:
        return None
    hub = next((r["name"] for r in rows if r["ssh"] == "local"), NOBODY)
    moving = {k for k, m in list(_MOVES.items()) if not m["done"]}      # 집보다 먼저 읽는다 — 그새 끝나면 옛 집을 말하는 행이 다시 안 묻는다
    homes = {r[0]: r[1] or "" for r in conn.execute("SELECT key, home FROM repo")}
    out = {}
    for key, it in items.items():
        home = homes.get(key, "")
        got = [{"name": hub, "hub": True, "ssh": "local", "path": it["path"], "state": "ok" if it["exists"] else "none", "why": ""}]
        got += [{"name": r["name"], "hub": False, "ssh": r["ssh"], **_place(r, key, it["path"])} for r in far]
        got.sort(key=lambda p: p["name"] != (home or hub))
        out[key] = {"home": home or hub, "hub": hub, "pcs": got, "far_home": bool(home), "moving": key in moving}
        if home and got[0]["state"] == "away":
            out[key]["plan"] = lost_plan(conn, key)
    return out


def lost_plan(conn, key, now=None):
    """닿지 않는 집의 앞일 → `{"pc", "to", "soon", "ask", "cell", "say"}`. 집이 닿거나 관제소 PC 면 None 이다. `/repos` 와 `/merge` 가 함께 쓰고, 판정은 옮기는 유닛의
    것(`repohome._adopt_or_say`)과 같은 함수로 한다. 고치지 않고 망에도 안 묻는다. `soon` 은 저절로 옮길 것, `ask` 는 사람이 골라야 하는 것이다."""
    import pcmove
    import pclink
    import repohome
    now = time.time() if now is None else now
    pc, on = conn.execute("SELECT COALESCE(home, ''), enabled FROM repo WHERE key=?", (key,)).fetchone() or ("", 0)
    if not pc or not (gone := pcmark.lost_text(pc)):
        return None
    out = {"pc": pc, "to": "", "soon": False, "ask": False, "since": gone.split(" 닿지")[0].rpartition(" ")[2] if "째 닿지" in gone else ""}

    def told(short, say, **more):
        return {**out, **more, "cell": f"집 {pc} 안 닿음 · {short}", "say": say}
    if not on:                      # `repohome.tend` 가 켠 저장소만 본다
        return told("꺼진 저장소라 안 옮긴다", f"꺼진 저장소라 집을 옮기지 않는다. 켜면 그때부터 {josa(pc, '이', '가')} 끊긴 때를 보고 옮긴다.")
    try:
        f = pcmove.facts(conn, now, only=0).get(pc)
        if f is None:
            return told("모름", f"{pc} 의 형편을 못 읽어 집을 옮길지 모른다.")
        link = f["link"]
        blind = link is not None and not pclink.sees_moved(link)
        what, why = pcmove.verdict({**{k: f[k] for k in ("lost", "age", "hub", "on", "hand", "pc_choice", "lent")}, **({"age": "unknown"} if blind else {}),
                                    "choice": "", "to": True, "terminal": False, "old": False})
        stuck = repohome._get(conn, repohome.STUCK + key)
        nowhere = stuck.get("why") == "nowhere" and stuck.get("pc") == pc and stuck.get("tie") == pcmove._tie(link)
        if what == pcmove.MOVING or (what, why) == (pcmove.NOTHING, "early"):
            if nowhere:
                return told("집을 받을 PC 가 없다", "지금은 집을 받을 PC 가 없다. 하나라도 풀리면 5분 안에 저절로 옮긴다.", ask=True, nowhere=stuck.get("whys") or {})
            to = repohome._takers(conn, pc, key, now)[0] or next((r["name"] for r in pcs.rows(conn) if r["ssh"] == "local"), NOBODY)
            at = pcmove.due(f["age"] if isinstance(f["age"], (int, float)) else pcmove.MOVE_SEC, now, pcmove.last_check(now))
            when = time.strftime("%H:%M 뒤에", time.localtime(at)) if at > now else "곧"
            return told(f"{when.removesuffix('에')} {josa(to, '으로', '로')} 옮긴다",
                        f"{when} 집을 {josa(to, '으로', '로')} 저절로 옮긴다. 기다리는 머지는 거기서 이어진다. 그 앞에 {josa(pc, '이', '가')} 이어지면 하던 대로 간다.", to=to, soon=True)
        if what == pcmove.ASKING:
            return told("사람이 고른다", f"{pcmove.why_text(why, pc)}. 「PC」 카드에서 {josa(pc, '을', '를')} 「옮긴다」로 고르면 저장소의 집도 옮긴다.", ask=True)
        return told("기다린다", (pcmove.why_text(why, pc) or f"{josa(pc, '이', '가')} 다시 이어지기를 기다린다") + ".")
    except Exception as e:  # noqa: BLE001 — 앞일을 못 읽어도 집이 안 닿는 것은 말한다
        print(f"[repos] {key} 의 집이 어떻게 될지 못 읽었다: {type(e).__name__}: {e}", flush=True)
        return told("모름", f"{pc} 의 형편을 못 읽어 집을 옮길지 모른다.")


def _place(row, key, path):
    """작업자 하나의 형편 — `state` 는 `lay`·`away`·`blind`·`none`·`fail`·`trust`·`env`·`pc`·`look`·`ok` 이고 `there` 는 저장소가 거기 있나(모르면 None)다."""
    pc, rec = row["name"], repolay.look(row["name"], key, row["ssh"])
    st = pcready.state(pc)
    mine = st["repos"].get(key) or {}
    path = mine.get("path") or (rec or {}).get("path") or path
    try:
        folders, trust = mirror.places(pc)
    except mirror.Unreadable:
        folders = trust = None
    there = None if folders is None else path in folders
    out = {"path": path, "there": there, "rec": rec, "why": "", "cmd": ""}
    if rec and rec["state"] == "run":
        return {**out, "state": "lay"}
    if gone := pcmark.lost_text(pc):
        return {**out, "state": "away", "why": gone.split(" · ")[0]}
    bad = next((i for i in mine.get("items", ()) if i["level"] == "block" and i["key"] != "trust"), None)
    halted = bool(rec) and rec["state"] in ("failed", "lost", "stopped")
    # 진 기록은, 그 뒤에 본 갖출 것에 이 저장소가 기준 브랜치 막힘 없이 있을 때만 넘긴다 — 지기 앞의 기록으로는 폴더가 온전한지 모른다
    if halted and not (there and mine and (st.get("at") or 0) > rec["tick"] and not (bad and bad["key"] == "base")):
        return {**out, "state": "fail"}
    if there is None:
        return {**out, "state": "blind"}
    if not there:
        # 막 놓은 폴더는 거울이 다음에 알려 올 때까지 안 보인다. 「없다」고 하면 다 놓인 판이 누르기 앞의 폼으로 돌아간다
        fresh = bool(rec) and rec["state"] == "done" and 0 <= time.time() - rec["tick"] < SETTLE_SEC
        return {**out, "state": "look", "settling": True} if fresh else {**out, "state": "none"}
    if trust is not None and path not in trust:
        return {**out, "state": "trust", "cmd": repolay.trust_cmd(row["ssh"], path)}
    if pcready.takes(pc, key)[0]:
        return {**out, "state": "ok"}
    if bad:
        return {**out, "state": "env", "why": bad["text"], "cmd": _typed(row, bad)}
    if whole := next((i for i in pcready.missing(st) if i["level"] == "block"), None):
        return {**out, "state": "pc", "why": whole["text"]}
    return {**out, "state": "look"}


def _typed(row, item):
    """그 항목의 칠 명령 — 그 PC 에서 칠 것이면 ssh 로 감싼다."""
    if not item.get("cmd") or item.get("on") == pcs.HUB:
        return item.get("cmd") or ""
    return f"ssh -t {row['ssh']} {shlex.quote(item['cmd'])}"


def _far(j):
    return j.get("far")


def _lost_home(far):
    """집이 닿지 않으면 그 PC 의 사실, 닿으면 None."""
    p = far["pcs"][0]
    return p if p["state"] == "away" else None


def _pct(rec):
    return f"{rec['pct']}%" if rec.get("phase") == "write" and "pct" in rec else ""


def _mins(sec):
    return f"{int(sec)}초째" if sec < 60 else f"{int(sec // 60)}분째"


# ── 행의 칸 ──────────────────────────────────────────────────────────

def _others(far):
    return ", ".join(p["name"] for p in far["pcs"][1:] if p["state"] in ("ok", "env", "pc", "look", "trust") or p["state"] == "away" and p.get("there"))


def _now(far):
    """행에서 다른 PC 들 앞에 서는 한마디 `(글, 색)` — 놓는 중, 못 놓았다, 할 일. 없으면 빈 글."""
    for want, say in (("lay", lambda p: (f"{p['name']} 에 놓는 중 {_pct(p['rec'])}".rstrip(), "rs-c-run")),
                      ("fail", lambda p: (f"{p['name']} 에 못 놓았다", "rs-c-warn")),
                      ("trust", lambda p: (f"{p['name']} 에서 할 일 하나", "rs-c-warn"))):
        if p := next((p for p in far["pcs"][1:] if p["state"] == want), None):
            return say(p)
    return "", ""


def cell(j):
    """표의 「PC」 칸."""
    far = _far(j)
    if far is None:
        return '<span class="rs-tl rs-cell rh-cell">모름</span>'
    (now, cls), rest, lost = _now(far), _others(far), _lost_home(far)
    more, dim = f'<span class="{cls}">{ui.esc(now)}</span>' if now else ui.esc(rest), ' class="rs-c-off"' if lost else ""
    full = f"집 {far['home']}" + (f" · {rest}" if rest else "") + (f" · {now}" if now else "")
    return (f'<span class="rs-tl rs-cell rh-cell" title="{ui.esc(full)}"><span class="rs-vh">PC </span>집 <b{dim}>{ui.esc(far["home"])}</b>'
            + (f" · {more}" if more else "") + "</span>")


def tail(j):
    """폰 둘째 줄 앞쪽에 서는 글."""
    far = _far(j)
    if far is None:
        return ""
    if lost := _lost_home(far):
        return f"{(far.get('plan') or {}).get('cell') or lost['why']} · "
    now, rest = _now(far)[0], _others(far)
    return (f"{now} · " if now else "") + f"집 {far['home']}" + (f" · {rest}" if rest else "") + " · "


def busy(judged):
    """놓거나 집을 옮기는 중인 저장소가 있나 — 열어 둔 목록이 때마다 다시 묻는다."""
    return any(j["far"].get("moving") or any(p["state"] == "lay" or p.get("settling") for p in j["far"]["pcs"]) for j in judged if _far(j))


def list_live(judged, token):
    return _live(LIST_PATH, token, {}, LIST_MS) if busy(judged) else ""


# ── 판의 절 ──────────────────────────────────────────────────────────

def _line(p, far):
    """PC 한 줄의 `(아이콘, 글)`."""
    ok, warn, off = page.STATE["ok"], page.STATE["fix"], page.FACT["none"]
    hub, st = f"{NOBODY} · " if p["hub"] and p["name"] != NOBODY else "", p["state"]
    if p["name"] == far["home"]:
        return (AWAY, f"{p['why']} · 머지와 push 가 섰다") if st == "away" else (ok, f"{hub}머지와 push 를 한다")
    rec = p.get("rec") or {}
    return {"ok": (ok, f"{hub}세션이 뜬다"), "none": (off, f"{hub}아직 없다" + ("" if p["hub"] else " · 눌러서 놓는다")), "away": (AWAY, p["why"]),
            "blind": (AWAY, "저장소가 있는지 아직 못 들었다"), "fail": (warn, "못 놓았다 · 눌러서 까닭을 본다" if rec.get("state") != "stopped" else "보내기를 그만두었다 · 눌러서 잇는다"),
            "trust": (warn, "한 번 할 일이 남았다 · 폴더 신뢰"), "env": (warn, "세션이 안 뜬다 · 눌러서 까닭을 본다"), "pc": (warn, "세션이 안 뜬다 · 이 PC 에 모자란 것이 있다"),
            "look": (page.STATE["wait"], "갖출 것을 다시 확인하는 중"),
            "lay": (page.STATE["run"], " · ".join(x for x in ("놓는 중", _pct(rec), _mins(time.time() - rec.get("at", time.time()))) if x))}[st]


def section(j, token):
    """판의 「이 저장소가 있는 PC」 절."""
    far = _far(j)
    if far is None:
        return page._note("다른 PC 의 형편을 못 읽어 저장소가 어느 PC 에 있는지 지금은 모른다. 저장소가 없어진 것은 아니다.")
    out = ""
    for p in far["pcs"]:
        icon, text = _line(p, far)
        out += "<li>" + page.go_form(PC_PATH, token, {"key": j["key"], "pc": p["name"]}, (
            f'<button type="submit" class="rs-fr rh-pc">{_ic(icon)}<span><b>{ui.esc(p["name"])}{_HOME if p["name"] == far["home"] else ""}</b>'
            f'<span class="rs-tail">{page.waiting(ui.esc(text), "여는 중")}</span></span>{ui.icon("chevron_right")}</button>')) + "</li>"
    lost = _lost_home(far)
    why = (f"{josa(far['home'], '이', '가')} 닿지 않는 동안에는 여기서 못 옮긴다. 기다릴지 옮길지는 PC 카드에서 고른다." if lost
           else "꺼진 저장소는 집을 못 옮긴다." if not j["enabled"] else "집은 이 저장소의 머지와 push 를 하는 PC 하나다.")
    act = ('<button type="button" class="rs-btn" disabled>집 옮기기</button>' if lost or not j["enabled"]
           else page.go_form(HOME_PATH, token, {"key": j["key"]}, f'<button type="submit" class="rs-btn">{page.waiting("집 옮기기", "여는 중")}</button>'))
    return (f'<h3 class="rs-sub">이 저장소가 있는 PC</h3><ul class="rs-rows rh-pcs">{out}</ul>'
            f'<div class="rh-act">{act}{page._note(why)}</div>')


_HOME = '<span class="rh-home">집</span>'


def head(j):
    """판 맨 위의 상자 — 집이 닿지 않을 때만 선다."""
    far = _far(j)
    lost = far and _lost_home(far)
    if not lost:
        return ""
    pc, plan = lost["name"], far.get("plan") or {}
    lines = [f"집 {lost['why']}.", plan.get("say") or "이어지면 하던 대로 간다."]
    if "nowhere" in plan:           # 맡겨 본 PC 는 거절한 까닭, 못 갖춰 안 맡겨 본 PC 는 지금 형편이다
        lines += [f"{p['name']}: {plan['nowhere'].get('' if p['hub'] else p['name']) or _line(p, far)[1]}" for p in far["pcs"][1:]]
    kind, icon = ("", ("priority_high", "rs-c-warn")) if plan.get("ask") else (" rs-f-wait", AWAY)
    return (f'<div class="rs-fix{kind}"><h3>{_ic(icon)}머지와 push 가 섰다</h3>{"".join(f"<p>{ui.esc(x)}</p>" for x in lines)}'
            f'<div class="rs-btns">{_card(pc)}</div></div>')


def _card(pc):
    return page._link(f"/settings#pc-edit-{pc}", ui.esc(f"PC 카드에서 {pc} 보기"), "rs-btn")


def _ic(pair):
    spin = " rh-spin" if pair[0] == page.STATE["run"][0] else ""
    return f'<span class="{pair[1]}{spin}">{ui.icon(pair[0])}</span>'


def differs(key, to, hub):
    """집을 작업자 `to` 로 옮기면 달라지는 것 `[(제목, 글), …]`."""
    import batch
    spec, out = config.MERGE_REPOS.get(key) or {}, []
    if (spec.get("push") or {}).get("how") == "batch":
        out += [("주간 push 집계가 빈다", f"집계는 {hub} 의 기록만 읽는다. 옮긴 뒤의 push 는 주간 숫자에 안 든다."),
                ("개발 슬롯은 안 따라간다", f"push 세션과 수리 세션이 {to} 에서 뜬다. {to} 에 개발 슬롯과 DB 컨테이너가 있어야 화면까지 띄워 본다.")]
        if any(item.get("where") == "res:backup" for item in batch.CATALOG.values()):
            out.append(("서버 백업은 받을 자리를 따로 정한다", f"백업을 받을 자리는 {hub} 의 설정에만 있다. 그 배치까지 {josa(to, '으로', '로')} 보내려면 받을 자리와 ssh 열쇠를 {to} 에 먼저 둔다."))
    if spec.get("path") and os.path.islink(os.path.join(os.path.expanduser(spec["path"]), ".claude")):
        out.append(("규칙 폴더의 링크를 따로 놓는다", f"이 저장소의 .claude 는 git 에 없는 링크다. {to} 에 없으면 거기서 뜬 세션이 저장소의 규칙을 덜 읽는다."))
    if config.SELF_REPO and key == config.SELF_REPO[0]:
        out += [(f"공개 발행은 {josa(hub, '이', '가')} 계속한다", f"main 전체 시험과 발행은 {to} 의 main 을 받은 뒤에 돈다. {josa(to, '이', '가')} 닿지 않으면 그동안 쉰다."),
                (f"배포도 {josa(hub, '이', '가')} 한다", f"머지 뒤 {josa(hub, '이', '가')} {to} 의 main 을 받아 배포한다.")]
    return out


# ── 걸음의 조각 ──────────────────────────────────────────────────────

def _live(path, token, fields, ms=LIVE_MS):
    """스크립트가 `ms` 마다 보내 걸음이나 목록을 새로 그리는 숨은 폼."""
    hidden = "".join(f'<input type="hidden" name="{k}" value="{ui.esc(v)}">' for k, v in {"token": token, **fields}.items())
    return f'<form method="post" action="{ui.url(path)}" class="rh-live" data-repo-live="{ms}">{hidden}<button type="submit" class="rs-btn">다시 보기</button></form>'


def _step(j, kind, title, body, *, back=None):
    import repos_steps
    row = f"repo-{j['key']}"
    return repos_steps._step(kind, title, body, row=row, back=back or repos_steps._back_row(row))


def _lead(text):
    return f'<p class="rs-note rh-lead">{text}</p>'


def _steps(rows):
    """걸음 목록 — `[(done|now|bad|wait, 이름, 글, 더 붙일 HTML)]`."""
    icon = {"done": page.FACT["ok"], "now": page.STATE["run"], "bad": page.STATE["fix"], "wait": page.FACT["none"]}
    return '<ol class="rh-steps">' + "".join(
        f'<li class="is-{st}">{_ic(icon[st])}<div><b>{ui.esc(name)}</b><span class="rs-tail">{ui.esc(text)}</span>{more}</div></li>' for st, name, text, more in rows) + "</ol>"


def _fix(j, kind, title, *lines, cmd=""):
    return page._fix_box(repo_state._fix(kind, title, lines, cmd=cmd), j)


def _lay_rows(j, p):
    """놓는 걸음 넷."""
    pc, st, rec = p["name"], p["state"], p.get("rec") or {}
    at = {"none": 0, "trust": 2, "env": 3, "pc": 3, "look": 2 if p.get("settling") else 3, "ok": 4}.get(st, 0 if rec.get("step") in ("start", "make", None) else 1)
    texts = [f"{pc} 의 {p['path']}", f"{j['base']} 의 이력 전체. 짧으면 1분, 길면 한 시간", f"{pc} 에서 사람이 한 번 한다", "신뢰한 뒤 관제소가 저절로 본다"]
    out = []
    for i, name in enumerate(("폴더 만들기", f"{j['base']} 보내기", "폴더 신뢰", "개발 환경 확인")):
        text, more = texts[i], ""
        how = "done" if i < at else "wait" if i > at or st == "none" else "now" if st in ("lay", "look") else "bad"
        if how == "done" and i == 1:
            text = "집과 같다"
        if how == "now" and i == 1:
            text, more = _sending(j, p)
        if how == "now" and i == 2:
            text = f"다 보냈다 · {josa(pc, '이', '가')} 새 폴더를 알려 오기를 기다린다"
        if how == "bad" and i == 1 and _pct(rec):
            text = f"{_pct(rec)} 에서 멈췄다 · {time.strftime('%H:%M', time.localtime(rec['tick']))}"
        out.append((how, name, text, more))
    return _steps(out)


def _sending(j, p):
    rec = p["rec"]
    since, phase = _mins(time.time() - rec["at"]), rec.get("phase")
    if phase == "unpack":
        return f"다 보냈다 · {josa(p['name'], '이', '가')} 풀고 있다 · {since}", ""
    if phase != "write":
        return f"보낼 것을 세는 중 · {since}", ""
    bar = (f'<div class="rh-bar" role="progressbar" aria-label="{ui.esc(j["name"])} 저장소를 {ui.esc(p["name"])} 에 보내는 중" aria-valuemin="0" aria-valuemax="100"'
           f' aria-valuenow="{int(rec["pct"])}"><i style="width:{int(rec["pct"])}%"></i></div>')
    return " · ".join(x for x in (_pct(rec), f"보낸 양 {rec['sent']}" if rec.get("sent") else "", since) if x), bar


_FAILS = {"refused": "안 했다", "unsure": "됐는지 모른다", "send": "못 보냈다", "base": "기준 브랜치를 못 맞췄다", "broken": "도중에 멈췄다"}


def pc_step(j, p, token, err=""):
    """PC 줄을 눌렀을 때의 걸음 — 다음 할 일 하나를 내민다."""
    far, st, pc, rec = j["far"], p["state"], p["name"], p.get("rec") or {}
    is_home, ids = pc == far["home"], {"key": j["key"], "pc": pc}
    say = page.SAY.replace("></p>", f">{ui.esc(err)}</p>")

    def lay(label):
        return page.go_form(LAY_PATH, token, ids, f'<div class="rs-foot">{say}<button type="submit" class="rs-btn rs-pri rs-wide">{page.waiting(ui.esc(label), "시작하는 중")}</button>'
                            f'<p class="rs-note rh-foot">{AFTER if st == "none" else "만든 폴더는 그대로 쓰고 보내기만 이어서 한다."}</p></div>')
    if st == "lay":
        halt = page.go_form(STOP_PATH, token, ids, f'<button type="submit" class="rs-btn">{page.waiting("그만 보내기", "그만두는 중")}</button>')
        return _step(j, "pc", f"{pc} 에 {j['name']} 놓는 중", _lead(AFTER) + _lay_rows(j, p) + f'<div class="rs-btns rh-stop">{halt}</div>{say}' + _live(PC_PATH, token, ids))
    if st == "away":
        lines = [f"{p['why']}." if is_home else f"{p['why']}. 다시 이어지면 이어 간다.",
                 f"{josa(pc, '은', '는')} 이 저장소의 집이라 머지와 push 가 함께 섰다. {(far.get('plan') or {}).get('say') or '다시 이어지면 이어 간다.'}" if is_home else "이 PC 에 있는 것은 마지막으로 본 값이다."]
        return _step(j, "pc", f"{j['name']} · {pc}", f'<div class="rs-fix rs-f-wait"><h3>{_ic(AWAY)}{ui.esc(josa(pc, "이", "가"))} 닿지 않는다</h3>'
                     + "".join(f"<p>{ui.esc(x)}</p>" for x in lines) + f'<div class="rs-btns">{_card(pc)}</div></div>')
    if st == "blind":
        return _step(j, "pc", f"{j['name']} · {pc}", _fix(j, "wait", "아직 모른다", f"{pc} 의 저장소 폴더를 아직 못 들었다. 조금 뒤에 다시 연다."))
    if st == "none" and not p["hub"]:
        lead = f"다 되면 이 저장소의 이슈가 {pc} 에서도 뜬다. 집은 그대로 {josa(far['home'], '이다', '다')}."
        if not j["enabled"]:
            return _step(j, "pc", f"{pc} 에 {j['name']} 놓기", _fix(j, "wait", "꺼진 저장소다", "저장소를 다시 켠 뒤에 놓는다."))
        return _step(j, "pc", f"{pc} 에 {j['name']} 놓기", _lead(ui.esc(lead)) + _lay_rows(j, p) + lay(f"{pc} 에 놓기"))
    if st == "fail":
        if rec["state"] == "stopped":
            box = _fix(j, "wait", "보내기를 그만두었다", "만든 폴더는 그대로 있다. 다시 누르면 이어서 보낸다.")
        elif rec["state"] == "lost":
            box = _fix(j, "fix", "보내던 것이 끝을 안 적고 사라졌다", "PC 가 꺼졌거나 프로세스가 끝난 것이다. 다시 누르면 이어서 보낸다.")
        else:
            box = _fix(j, "fix", "못 놓았다", f"{_FAILS.get(rec.get('how'), '못 놓았다')}. {_named(rec.get('why') or '까닭을 모른다', j)}")
        return _step(j, "pc", f"{pc} 에 {j['name']} 놓기", box + _lay_rows(j, p) + (lay("다시 놓기") if j["enabled"] else ""))
    title, box = f"{j['name']} · {pc}", ""
    if st == "trust":
        box = _fix(j, "fix", "한 번 할 일이 남았다", f"{pc} 의 그 폴더에서 claude 를 한 번 켜고 「이 폴더를 신뢰한다」를 고른다. 고르면 이 줄이 저절로 바뀐다.", cmd=p["cmd"])
    elif st == "env":
        box = _fix(j, "fix", "세션이 안 뜬다", _named(p["why"], j), cmd=p["cmd"])
    elif st == "pc":
        box = _fix(j, "fix", "세션이 안 뜬다", p["why"]) + f'<div class="rs-btns rh-stop">{_card(pc)}</div>'
    if box or st == "look":
        return _step(j, "pc", title, box + _lay_rows(j, p) + _live(PC_PATH, token, ids, LIST_MS))
    if st == "none":
        return _step(j, "pc", title, _fix(j, "fix", "이 저장소의 폴더가 없다", f"{NOBODY} 의 폴더는 앞 화면의 「폴더 고르기」로 묶는다."))
    if is_home:
        top, note = "이 저장소의 집이다", "머지와 push 를 여기서 한다"
    else:
        top, note = "세션이 뜬다", f"머지와 push 는 집 {josa(far['home'], '이', '가')} 한다"
    move = "" if is_home or not j["enabled"] or _lost_home(far) else page.go_form(HOME_PATH, token, {"key": j["key"], "to": pc}, (
        '<button type="submit" class="rs-btn">' + page.waiting(ui.esc(f"집을 {josa(pc, '으로', '로')} 옮기기"), "여는 중") + "</button>"))
    return _step(j, "pc", title, f'<div class="rs-st">{_ic(page.STATE["ok"])}<p><b class="rs-c-ok">{top}</b><span class="rs-tail">{ui.esc(note)}</span></p></div>'
                 + page.kv([("폴더", p["path"]), ("기준 브랜치", f"{j['base']} · 이 PC 의 것이 정본이다" if is_home else j["base"])])
                 + (f'<div class="rs-btns">{move}</div>' if move else "") + say)


def _named(text, j):
    """몸통의 글은 저장소를 키로 부르고 칠 명령을 역따옴표로 싼다 — 화면의 이름과 낫표로 바꾼다. 명령 안의 키는 그대로다."""
    bits = text.split("`")
    out = [" ".join(j["name"] if w == j["key"] else w for w in x.split(" ")) if i % 2 == 0 else f"「{x}」" for i, x in enumerate(bits)]
    return "".join(out)


def _of(name):
    return name + ("의" if "가" <= name[-1:] <= "힣" else " 의")


# ── 집 옮기기 ────────────────────────────────────────────────────────

def _look(j):
    """후보마다 집이 될 만한지 묻는다 → 지금까지 온 답 `{"done", "stuck", "got": {PC: (되나, 글, 칠 명령)}}`. 묻는 일은 스레드가 하고 1분 동안 다시 쓴다."""
    key = j["key"]
    want = [p for p in j["far"]["pcs"][1:] if p["state"] in ("ok", "env", "pc", "look")]
    names = sorted(p["name"] for p in want)
    with _LOCK:
        hit = _LOOKS.get(key)
        if hit is None or hit["names"] != names or time.monotonic() - hit["at"] > LOOK_KEEP:
            hit = _LOOKS[key] = {"at": time.monotonic(), "names": names, "got": {}, "stuck": None}
            for p in want:
                threading.Thread(target=_ask, args=(hit, j, p), daemon=True).start()
            threading.Thread(target=_ask_home, args=(hit, key), daemon=True).start()
        return {"done": hit["stuck"] is not None and len(hit["got"]) == len(names), "stuck": hit["stuck"] or [], "got": dict(hit["got"])}


def _ask_home(hit, key):
    import repohome
    try:
        with contextlib.closing(tracker.connect()) as conn:
            hit["stuck"] = list(repohome.show(conn, key)["stuck"])
    except Exception as e:  # noqa: BLE001 — 까닭은 걸음에 선다
        hit["stuck"] = [str(e) or f"지금 집을 못 봤다({e.__class__.__name__})"]


def _ask(hit, j, p):
    """후보 하나."""
    import farside
    import repohome
    key, base, name, push = j["key"], j["base"], p["name"], bool((config.MERGE_REPOS.get(j["key"]) or {}).get("push"))
    try:
        got = repohome._at("" if p["hub"] else name, key, push)
        why = repohome._unfit(key, name, base, got).partition(" — ")[0]
        cmd = "gh auth login" if got.get("login") else f"cd {shlex.quote(p['path'])} && git status" if got.get("dirty") or got.get("doing") or got.get("on") != base else ""
        out = (False, why, "" if not cmd else cmd if p["hub"] else f"ssh -t {p['ssh']} {shlex.quote(cmd)}") if why else (
            True, "GitHub 에 push 가 된다" if push else "저장소가 깨끗하다", "")
    except farside.Trouble as e:
        out = (False, repohome._told(key, name, e).partition(" — ")[0], "")
    except Exception as e:  # noqa: BLE001 — 답이 안 오면 화면이 끝없이 확인한다
        out = (False, f"확인하다 멈췄다({e.__class__.__name__})", "")
    hit["got"][name] = out


_NO = {"none": "저장소가 없다. 먼저 놓는다", "fail": "저장소를 못 놓았다. 다시 놓는다", "lay": "놓는 중이다", "trust": "폴더 신뢰가 남았다", "blind": "저장소가 있는지 아직 못 들었다"}


def home_step(j, token, *, to="", err=""):
    """새 집을 고르는 걸음, 옮기는 중이거나 막 옮겼으면 그 걸음."""
    far, key = j["far"], j["key"]
    if (doing := _MOVES.get(key)) and not (doing["done"] and not doing["ok"]):
        return _moving(j, doing, token)
    seen, home = _look(j), far["home"]
    if doing:
        err, doing["shown"] = err or doing["text"], True
    good = [p["name"] for p in far["pcs"][1:] if (seen["got"].get(p["name"]) or (False,))[0]]
    pick = to if to in good else good[0] if len(good) == 1 and seen["done"] else ""
    rows, warn, aside = "", "", ""
    for p in far["pcs"][1:]:
        name, got = p["name"], seen["got"].get(p["name"])
        hub = f"{NOBODY} · " if p["hub"] and name != NOBODY else ""
        if p["state"] in _NO or p["state"] == "away":
            lay = p["state"] == "none" and not p["hub"]           # 관제소 PC 에는 놓지 않는다
            text = p["why"] if p["state"] == "away" else "이 저장소의 폴더가 없다" if p["state"] == "none" and p["hub"] else _NO[p["state"]]
            more = ""
            if p["state"] != "away":                    # 폼 안에 폼을 못 둔다 — 단추가 바깥 폼을 가리킨다
                more = f'<button type="submit" form="rh-{ui.esc(name)}" class="rs-btn">{ui.esc(f"{name} 에 놓기" if lay else f"{name} 보기")}</button>'
                aside += page.go_form(PC_PATH, token, {"key": key, "pc": name}, "", f' id="rh-{ui.esc(name)}"')
            rows += _no_pick(name, f"{hub}못 고른다 · {text}", more)
        elif got is None:
            rows += (f'<li><div class="rh-pick is-off">{_ic(page.STATE["run"])}<span><b>{ui.esc(name)}</b><span class="rs-tail">로그인과 커밋 안 한 것을 확인하는 중 · 길면 20초</span></span></div></li>')
        elif not got[0]:
            more = "" if not got[2] else f'<code class="rs-cmd">{ui.esc(got[2])}</code><div class="rs-btns"><button type="button" class="rs-btn rs-copy" data-copy="{ui.esc(got[2])}">명령 복사</button></div>'
            rows += _no_pick(name, f"{hub}못 고른다 · {_named(got[1], j)}", more)
        else:
            rows += (f'<li><label class="rh-pick"><input type="radio" name="to" value="{ui.esc(name)}" data-rh-label="{ui.esc(josa(name, "으로", "로"))} 집 옮기기"{" checked" if name == pick else ""}>'
                     f'<span><b>{ui.esc(name)}</b><span class="rs-tail">{ui.esc(f"{hub}옮길 수 있다 · {got[1]}")}</span></span></label></li>')
            if not p["hub"] and (diff := differs(key, name, far["hub"])):
                warn += (f'<div data-rh-for="{ui.esc(name)}"><h3 class="rs-sub">{ui.esc(josa(name, "으로", "로"))} 옮기면 달라지는 것</h3><ul class="rs-says">'
                         + "".join(f'<li>{_ic(page.STATE["fix"])}<div><b>{ui.esc(a)}</b><span class="rs-tail">{ui.esc(b)}</span></div></li>' for a, b in diff) + "</ul></div>")
    is_a = josa(home, "이다", "다")[len(home):]
    top = _lead(f"집은 머지와 push 를 하는 PC 하나다. 지금은 <b>{ui.esc(home)}</b>{is_a}. 세션은 저장소가 있는 PC 어디서나 뜬다.")
    if err:
        top += _fix(j, "fix", f"안 옮겼다. 집은 그대로 {josa(home, '이다', '다')}", _named(err, j))
    elif seen["stuck"]:
        top += _fix(j, "fix", "지금은 못 옮긴다", *(_named(x, j) for x in seen["stuck"]))
    none = page._note("고를 수 있는 PC 가 없다. 위의 까닭을 하나 풀고 다시 연다.") if seen["done"] and not good else ""
    can = bool(good) and seen["done"] and not seen["stuck"]
    label = f"{josa(pick, '으로', '로')} 집 옮기기" if pick else "집 옮기기"
    body = (f'<ul class="rs-rows rh-picks" role="radiogroup" aria-label="새 집">{rows}</ul>{none}{warn}'
            f'<div class="rs-foot">{page.SAY}<button type="submit" class="rs-btn rs-pri rs-wide"{"" if can else " disabled"}>{page.waiting(f"<span data-rh-go>{ui.esc(label)}</span>", "시작하는 중")}</button>'
            '<p class="rs-note rh-foot">1~2분 걸린다. 그동안 이 저장소의 머지만 잠깐 선다.</p></div>')
    return _step(j, "home", f"{_of(j['name'])} 집 옮기기", top + page.go_form(MOVE_PATH, token, {"key": key}, body, " data-rh-picks") + aside + ("" if seen["done"] else _live(HOME_PATH, token, {"key": key, "to": to, "again": "1"})))


def _no_pick(name, text, more):
    return (f'<li><div class="rh-pick is-off"><input type="radio" name="to" value="" disabled aria-label="{ui.esc(name)}"><span><b>{ui.esc(name)}</b><span class="rs-tail">{ui.esc(text)}</span></span></div>'
            + (f'<div class="rh-more">{more}</div>' if more else "") + "</li>")


def _begin_move(j, to):
    """옮기기를 스레드로 시작한다. 이미 도는 것이 있으면 거기 붙는다."""
    with _LOCK:
        doing = _MOVES.get(j["key"])
        if doing and not doing["done"]:
            return
        doing = _MOVES[j["key"]] = {"to": to, "at": time.time(), "done": False, "ok": False, "text": ""}
        _LOOKS.pop(j["key"], None)
    threading.Thread(target=_move, args=(doing, j["key"], j["far"]["hub"]), daemon=True).start()


def _move(doing, key, hub):
    import farside
    import gather
    import repohome
    try:
        with contextlib.closing(tracker.connect()) as conn:
            doing["text"] = repohome.change(conn, key, gather.hub_name() if doing["to"] == hub else doing["to"])
        doing["ok"] = True
    except repohome.Refused as e:
        doing["text"] = str(e)
    except farside.Trouble as e:
        doing["text"] = f"집을 못 봤다({e.why}) — 잠시 뒤 다시 한다"
    except Exception as e:  # noqa: BLE001 — 끝을 안 적으면 화면이 끝없이 옮기는 중이다
        doing["text"] = f"관제소 오류로 멈췄다({e.__class__.__name__}) — 집이 어디인지 다시 열어 본다"
    finally:
        doing["done"] = True


def _moving(j, doing, token):
    to = doing["to"]
    if doing["done"]:
        with _LOCK:
            _MOVES.pop(j["key"], None)
        return _moved(j, to, doing["text"])
    body = _lead("1~2분 걸린다. 창을 닫아도 이어서 한다.") + _steps([("now", "새 집을 보고, 기준 브랜치를 맞추고, 머지를 잠깐 세운 채 집을 바꾼다", _mins(time.time() - doing["at"]), "")])
    return _step(j, "home", f"집을 {josa(to, '으로', '로')} 옮기는 중", body + _live(HOME_PATH, token, {"key": j["key"], "was": to}))


def _moved(j, to, text=""):
    note = f'<p class="rs-note">{ui.esc(_named(text, j))}</p>' if " 아직 " in text else ""
    return _step(j, "home", f"집을 {josa(to, '으로', '로')} 옮겼다", f'<div class="rs-st">{_ic(page.STATE["ok"])}<p><b class="rs-c-ok">{ui.esc(josa(to, "이", "가"))} 이 저장소의 집이다</b>'
                 f'<span class="rs-tail">다음 머지부터 {ui.esc(to)} 에서 돈다. 기다리던 머지도 바로 이어진다.</span></p></div>{note}')


# ── 받는 길 ──────────────────────────────────────────────────────────

def handle(path, form, token):
    """`PATHS` 의 POST 하나 → `(HTTP 코드, 사전)`. `step` 이 그 걸음이고, `row`·`row_html` 은 그새 바뀌었을 그 저장소의 행이다."""
    import repo_add
    import repos
    judged, now = page.judged()
    if path == LIST_PATH:
        return 200, {"ok": True, "fresh": page.render_list(judged, token, now=now["now"]), "at": time.time_ns() // 1000}
    key, pc, to = (repos._form(form, k) for k in ("key", "pc", "to"))
    j = next((x for x in judged if x["key"] == key), None)
    if j is None:
        raise repo_add.Refused("등록된 저장소가 아니다. 화면을 새로 연다")
    far = _far(j)
    if far is None:
        raise repo_add.Refused("저장소를 놓을 다른 PC 가 없거나 형편을 못 읽었다. 화면을 새로 연다")
    if path in (HOME_PATH, MOVE_PATH):
        return _home(path, j, form, token, to)
    p = next((x for x in far["pcs"] if x["name"] == pc), None)
    if p is None:
        raise repo_add.Refused("그런 PC 가 없다. 화면을 새로 연다")
    err = ""
    if path == LAY_PATH:
        err = "" if p["state"] in ("lay", "ok") else sessguard.away_why(pc) if not p["hub"] else "관제소 PC 다"
        if not err and p["state"] not in ("lay", "ok"):
            with contextlib.closing(tracker.connect()) as conn:
                row = pcs.get(conn, pc)
            err = _named(repolay.begin(row, key), j) if row else "그런 PC 가 없다"
    elif path == STOP_PATH:
        repolay.stop(pc, key)
        until = time.monotonic() + 3            # 도는 쪽이 1초마다 본다
        while repolay.running(pc, key) and time.monotonic() < until:
            time.sleep(0.1)
    if path != PC_PATH:
        j = next(x for x in page.judged()[0] if x["key"] == key)
        p = next((x for x in (j.get("far") or far)["pcs"] if x["name"] == pc), p)
    return _shown(j, pc_step(j, p, token, err), token, err)


def _home(path, j, form, token, to):
    import repo_add
    import repos
    far, err = j["far"], ""
    if not j["enabled"]:
        raise repo_add.Refused("꺼진 저장소는 집을 못 옮긴다. 다시 켠 뒤에 옮긴다")
    was = repos._form(form, "was")
    if path == MOVE_PATH:
        if to not in {p["name"] for p in far["pcs"][1:]}:
            err = "새 집을 고르지 않았다"
        elif _lost_home(far):
            err = f"집 {josa(far['home'], '이', '가')} 닿지 않는다. 기다릴지 옮길지는 PC 카드에서 고른다"
        else:
            _begin_move(j, to)
            far["moving"] = True
        if err:
            return _shown(j, home_step(j, token, to=to, err=err), token, err)
    elif was and j["key"] not in _MOVES:            # 콘솔이 다시 떴다 — DB 의 집이 답이다
        if far["home"] == was:
            return _shown(j, _moved(j, was), token)
        err = f"옮기는 도중에 관제소가 다시 떠서 그쳤다. {josa(was, '으로', '로')} 다시 옮긴다"
    elif not was and not repos._form(form, "again") and (m := _MOVES.get(j["key"]) or {}).get("done") and (m["ok"] or m.get("shown")):
        _MOVES.pop(j["key"], None)                  # 지난 회차의 답은 새로 연 걸음에 안 세운다. 아직 못 보인 실패는 남긴다
    return _shown(j, home_step(j, token, to=to, err=err), token)


def _shown(j, step, token, err=""):
    """`live` 는 이 저장소에 도는 것이 있을 때의 목록 폼이다 — 쪽을 그린 뒤에 시작한 것은 목록에 그 폼이 없다."""
    live = list_live([j], token)
    return (400 if err else 200), {"ok": not err, "step": step, "row": f"repo-{j['key']}", "row_html": page.row_html(j, token), **({"live": live} if live else {}),
                                   **({"error": err} if err else {})}
