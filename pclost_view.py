"""끊긴 PC 의 화면(이슈 #20676 판 7, 시안 `specs/2026-12-26-workers-20676-mockups/`) — 언제 옮기나, 왜 안 옮기나, 「기다린다」와 「옮긴다」.

사실과 판정과 까닭의 글은 모두 `pcmove` 의 것이고 여기서는 그리기만 한다. 고르기는 PC 전체(이슈 0)와 이슈 하나를 따로 받고 이슈의 것이 이긴다. 누르면
고른 것만 적고 옮기는 일은 다음 5분 점검이 한다. 스스로 멈춘다는 보장이 없는 세션이 있으면 「꺼진 것을 봤나?」를 먼저 묻는다.

상자(`data-pcm-box`)는 이슈 목록의 머리, 이슈의 판과 상세, 「PC」 카드, 현황 › PC 가 함께 쓴다. 누른 답은 `web/pcmove.js` 가 그 상자만 갈아 끼우고, 거절의
까닭도 그 안에 선다. 끊긴 PC 가 없으면 아무 글도 안 내고, 세션을 받는 다른 PC 가 없으면 SQL 도 없다."""
import sys
import time
import traceback
import urllib.parse

import pcmark
import pcmove
import ui
from repo_state import josa

PATH = "/pc/move"               # 고르기의 폼
SHOW_SEC = 300                  # 이만큼 안 닿은 뒤에야 칸과 띠가 선다. 배포가 코드를 맞추는 몇 초에 행이 뛰어다니지 않게
BACK_DAYS = 1                   # 돌아온 PC 의 화면이 지난번에 옮긴 이슈를 말하는 동안
HUB = "관제소 PC"
SEEN = "move-seen"              # 「꺼졌다, 옮긴다」 — 꺼진 것을 봤다고 말한 「옮긴다」
CHOICES = {"wait": "wait", "move": "move", SEEN: pcmove.SEEN_OFF, "clear": ""}
ASK_FIRST = "꺼진 것을 봤는지 먼저 답한다 — 켜져 있으면 한 이슈를 둘이 한다"
UNREAD = "거기 세션이 스스로 멈추는지 못 읽었다 — 잠시 뒤에 다시 고른다"
_AT = ("pc", "set")             # 상자가 선 화면 — 스크립트 없이 눌렀을 때 돌아갈 곳(현황 › PC, 설정). 그 밖은 이슈


def href(pc):
    return "/issues?pc=" + urllib.parse.quote(pc, safe="")


def read(conn, now, only=None):
    """`pcmove.facts` 의 답. 못 읽었으면 None 이고 까닭은 로그에 선다 — 화면은 「모름」으로 남는다."""
    try:
        return pcmove.facts(conn, now, only=only)
    except Exception:  # noqa: BLE001 — 이 상자 때문에 목록이나 카드가 죽지 않는다
        traceback.print_exc(file=sys.stderr)
        return None


def due(pc_f, now, ripe=False):
    """옮길 때의 글. 이미 옮길 것으로 정해졌거나(`ripe`) 허가를 준 적이 없으면 다음 점검이다."""
    age = pc_f["age"] if not ripe and isinstance(pc_f["age"], (int, float)) else pcmove.MOVE_SEC
    return pcmove.due_text(pcmove.due(age, now, pcmove.last_check(now)), now)


def stands(f):
    """칸과 띠가 설 만큼 끊겨 있었나."""
    return f["lost"] is True and (f["heard"] is None or f["heard"] >= SHOW_SEC)


def _repo(key):
    import config
    return (config.MERGE_REPOS.get(key) or {}).get("label") or key


def _asks(x):
    """이 이슈를 옮기려면 꺼진 것을 봤다는 말이 있어야 하는데 아직 없나."""
    return bool(pcmove._unsafe(x)) and pcmove._word(x["choice"], x["pc_choice"]) != pcmove.SEEN_OFF


def _link_says(pc, f):
    """그 PC 의 다리가 말하는 것 가운데 고르기 앞에 알 것, 없으면 빈 글 — 옛 코드의 다리로는 아무것도 못 옮기고, 답하는 PC 는 켜져 있다."""
    import pclink
    link = f["link"]
    if link and not link.get("unread") and not pclink.sees_moved(link):
        return f"{pc} 의 다리가 옛 코드라 옮긴 것을 모른다. 다리를 다시 띄우면 고를 수 있다"
    return f"이어지지는 않지만 {josa(pc, '이', '가')} 다리에 답한다. 켜져 있다" if pcmove._answers(link) else ""


def plan(pc, iid, x, now):
    """이슈 하나의 앞일 → `{"kind": soon|wait|ask|stuck|hold, "at": 옮길 때의 글, "word": 꼬리의 글, "say": 까닭의 한 문장, "on": 눌린 쪽, "can": 고를 수 있나, "ask":
    「꺼진 것을 봤나」를 묻나, "own": 이 이슈만 따로 골랐나, "nowhere": 갈 PC 가 없나}`."""
    what, why = pcmove.shown(x)
    at, soon = due(x, now, what == pcmove.MOVING), what == pcmove.MOVING or (what, why) == (pcmove.NOTHING, "early")
    say = pcmove.why_text(why, pc, issue=iid, repo=_repo(x["repo"]) if x["repo"] else "", at=at, stuck=(x.get("stuck") or {}).get("why") or "")
    if soon and not say:
        say = f"{at} 다른 PC 에서 이어 간다. 그 앞에 {josa(pc, '이', '가')} 이어지면 하던 그대로 간다"
    if why == "chosen" and x["to"] is False:
        say += ". " + pcmove.why_text("nowhere", pc, repo=_repo(x["repo"]) if x["repo"] else "")
    kind = "soon" if soon else "stuck" if why == "stuck" else "ask" if what == pcmove.ASKING else "wait" if why in ("chosen", "nowhere") else "hold"
    word = {"soon": f"{at} 옮긴다", "stuck": "못 옮겼다", "ask": "옮길지 고를 차례"}.get(kind, f"{josa(pc, '을', '를')} 기다린다")
    return {"kind": kind, "at": at, "word": word, "say": say, "on": "move" if kind in ("soon", "stuck") else "wait" if why == "chosen" else "",
            "can": why != "hub" and x["age"] != "unknown" and x["to"] is not False, "ask": _asks(x), "own": bool(x["choice"]),
            "nowhere": x["to"] is False}


def whole(pc, f, now):
    """PC 전체의 앞일 → `{"parts": 둘째 줄의 조각들, "why": 까닭들, "on", "can", "ask", "word": 한 줄의 글}`."""
    issues = f["issues"]
    if f["hub"]:
        text = pcmove.why_text("hub", pc)
        return {"parts": [text], "why": [], "on": "", "can": False, "ask": False, "word": text}
    if issues is None or f["age"] == "unknown":
        text = pcmove.why_text("unknown", pc)
        return {"parts": [text], "why": [], "on": "", "can": False, "ask": False, "word": text}
    plans = [plan(pc, i, x, now) for i, x in issues.items()]
    n = {k: sum(p["kind"] == k for p in plans) for k in ("soon", "ask", "stuck", "hold")}
    alone, chosen = sum(p["nowhere"] for p in plans), sum(p["kind"] == "wait" and not p["nowhere"] for p in plans)
    ats = {}
    for p in plans:
        if p["kind"] == "soon":
            ats[p["at"]] = ats.get(p["at"], 0) + 1
    ats = dict(sorted(ats.items(), key=lambda kv: (kv[0] != "곧", kv[0])))
    parts = [t for t, k in ((", ".join(f"{at} 이슈 {k}개" for at, k in ats.items()) + "를 옮긴다", n["soon"]), (f"{n['ask']}개는 옮길지 고를 차례다", n["ask"]), (f"{n['stuck']}개는 못 옮겨 다음 점검에 다시 해 본다", n["stuck"]),
                            (f"{chosen}개는 기다리게 골랐다", chosen), (f"{alone}개는 갈 PC 가 없어 {josa(pc, '을', '를')} 기다린다", alone),
                            (f"{n['hold']}개는 형편을 못 읽어 옮기지 않는다", n["hold"])) if k]
    if not issues:
        parts = ["옮길 이슈가 없다" if not f["moved"] else "더 옮길 이슈가 없다"]
    ask = any(_asks(x) and x["choice"] != "wait" for x in issues.values())           # 이슈에서 「기다린다」를 고른 것에는 여기서 고른 것이 안 든다
    on = "wait" if f["pc_choice"] == "wait" else "move" if not ask and (f["pc_choice"] or plans and all(p["kind"] in ("soon", "stuck") for p in plans)) else ""
    whys = list(dict.fromkeys(p["say"] for p in plans if p["kind"] in ("ask", "stuck")))[:3]
    return {"parts": parts, "why": whys, "on": on, "can": any(p["can"] for p in plans), "ask": ask,
            "word": f"{next(iter(ats))} 옮긴다" if n["soon"] else "옮길지 고를 차례" if n["ask"] else parts[0]}


# ── 상자 ────────────────────────────────────────────────────────────────────

def _choices(token, pc, iid, at, g, f, *, clear=False):
    """「기다린다」와 「옮긴다」 — 지금 정해진 쪽이 눌려 있다. 묻고 옮길 것이면 「옮긴다」가 물음을 편다. 폼은 이 화면이 본 이음의 표지(`met`)를 싣는다: 그 뒤에 그 PC 가
    답했으면 누른 것을 안 받는다."""
    def btn(v, icon, name, on):
        return (f'<button class="btn sm ghost" type="submit" name="choice" value="{v}" aria-pressed="{"true" if on else "false"}">{ui.icon(icon)} {name}</button>')
    whom = f"#{iid}" if iid else f"{pc} 의 이슈 모두"
    move = btn("move", "play_circle", "옮긴다", g["on"] == "move")
    if g["ask"]:
        move = (f'<details class="pcm-ask"><summary class="btn sm ghost">{ui.icon("play_circle")} 옮긴다</summary><div class="pcm-q"><p><b>{ui.esc(josa(pc, "이", "가"))} 꺼진 것을 봤나?</b> '
                f'거기 세션이 스스로 멈춘다는 보장이 없다. 켜져 있으면 한 이슈를 둘이 한다.</p>{btn(SEEN, "play_circle", "꺼졌다, 옮긴다", False)}</div></details>')
    return (f'<form class="pcm-f" data-pcm method="post" action="{ui.esc(ui.addr(PATH))}" role="group" aria-label="{ui.esc(whom)}">'
            f'<input type="hidden" name="token" value="{ui.esc(token)}"><input type="hidden" name="pc" value="{ui.esc(pc)}">'
            f'<input type="hidden" name="issue" value="{int(iid)}"><input type="hidden" name="at" value="{ui.esc(at)}">'
            f'<input type="hidden" name="met" value="{ui.esc(pcmove.met_of(f["link"]))}">'
            + btn("wait", "hourglass_top", "기다린다", g["on"] == "wait") + move
            + ('<button class="btn sm ghost" type="submit" name="choice" value="clear">PC 전체에 고른 것을 따른다</button>' if clear else "") + "</form>")


def _box(key, cls, icon, head, body, *, err="", role=""):
    e = f'<p class="pcm-err" role="alert">{ui.esc(err)}</p>' if err else ""
    return (f'<div class="pcm {cls}" data-pcm-box="{ui.esc(key)}"{role}>{ui.icon(icon)}<div class="pcm-b"><p class="pcm-h">{head}</p>{body}'
            f'<div data-pcm-err>{e}</div></div></div>')


def _p(text):
    return f'<p class="pcm-s">{ui.esc(text)}</p>' if text else ""


def _since(pc, f, now):
    """「lg 가 14:31 부터 12분째 닿지 않는다」."""
    if f["heard"] is None:
        return f"{josa(pc, '이', '가')} 닿지 않는다 · {pcmark.NEVER}"
    return f"{josa(pc, '이', '가')} {time.strftime('%H:%M', time.localtime(now - f['heard']))} 부터 {pcmark._ago(f['heard'])} 닿지 않는다"


def _links(ids):
    return ", ".join(f'<a href="{ui.esc(ui.addr(f"/issues/{i}"))}">#{i}</a>' for i in ids)


def _moves(conn, pc, *, back=False):
    """이번 끊김에 옮긴 이슈마다의 갈 곳 `{이슈: PC}`. `back` 이면 돌아온 뒤 하루 안의 지난번 것이다."""
    if back:
        rows = conn.execute("SELECT issue_id, to_pc FROM pc_move WHERE pc=? AND done_at<>'' AND back_at>=? ORDER BY id", (pc, pcmove._stamp(time.time() - BACK_DAYS * 86400)))
    else:
        rows = conn.execute("SELECT issue_id, to_pc FROM pc_move WHERE pc=? AND done_at<>'' AND back_at='' ORDER BY id", (pc,))
    return {r["issue_id"]: r["to_pc"] for r in rows}


def _unstarted(pc, f):
    """그 PC 에서 옮겼는데 다음 회차를 못 띄운 이슈 → `{이슈: 까닭의 글}`. PC 가 돌아온 뒤에도 뜰 때까지 있다."""
    return {i: pcmove.why_text(pcmove.shown(x)[1], pc, issue=i, stuck=x["stuck"]["why"]) for i, x in f["unstarted"].items()}


def _unstarted_html(pc, f):
    return "".join(f'<p class="pcm-s">{_links([i])} {ui.esc(why)}</p>' for i, why in _unstarted(pc, f).items())


def _moved_html(moves, head):
    by = {}
    for i, to in moves.items():
        by.setdefault(to or HUB, []).append(i)
    return "".join(f'<p class="pcm-s">{ui.esc(head)} {ui.esc(josa(to, "으로", "로"))} 옮긴 이슈 {_links(ids)}</p>' for to, ids in by.items())


def band(token, pc, f, now, *, at="", err="", moves=None):
    """끊긴 PC 하나의 띠 — 언제부터 안 닿나, 몇 개를 언제 옮기나, 두 단추. `at` 은 상자가 선 화면(`_AT` 의 하나나 빈 글)이다."""
    g = whole(pc, f, now)
    body = _p(" · ".join([pcmove._sessions(f), *g["parts"]])) + "".join(_p(w) for w in g["why"]) + (_p(_link_says(pc, f)) if f["issues"] else "")
    if f["issues"] and g["can"]:
        body += _choices(token, pc, 0, at, g, f)
    if f["issues"] and any(x["to"] is False for x in f["issues"].values()):
        body += f'<p class="pcm-s pcm-lk"><a href="{ui.esc(ui.addr("/settings#sec-pc"))}">받을 PC 더하기</a></p>'
    body += _moved_html(moves or {}, "이번에") + _unstarted_html(pc, f)
    if at:
        n = len(f["issues"] or ()) + len(moves or ())
        body += f'<p class="pcm-s pcm-lk"><a href="{ui.esc(ui.addr(href(pc)))}">이슈 {n}개 보기</a></p>' if n else ""
    else:
        body += f'<p class="pcm-s pcm-lk"><a href="{ui.esc(ui.addr("/infra/pc"))}">PC 상태 보기</a></p>'
    return _box(f"{pc}/0", "warn" if g["word"] == "옮길지 고를 차례" else "lost", "cloud_off", ui.esc(_since(pc, f, now)), body, err=err)


def issue_box(token, pc, iid, f, now, *, err=""):
    """이슈 하나의 앞일과 두 단추 — 이슈의 판과 상세, 대화 화면에 선다."""
    g = plan(pc, iid, f["issues"][iid], now)
    body = _p(g["say"].removeprefix(f"{g['word']} — ")) + _p(_link_says(pc, f)) + (_p("이 이슈만 따로 골랐다") if g["own"] else "")
    if g["can"]:
        body += _choices(token, pc, iid, "", g, f, clear=g["own"])
    elif g["nowhere"]:
        body += f'<p class="pcm-s pcm-lk"><a href="{ui.esc(ui.addr("/settings#sec-pc"))}">받을 PC 더하기</a></p>'
    body += f'<p class="pcm-s pcm-lk"><a href="{ui.esc(ui.addr(href(pc)))}">{ui.esc(pc)} 의 이슈 모두</a></p>'
    return _box(f"{pc}/{iid}", "warn" if g["kind"] == "ask" else "lost", "cloud_off", ui.esc(g["word"]), body, err=err)


def _late_box(iid, head, why):
    """옮겼는데 다음 회차를 못 띄운 이슈의 상자 — 띄우는 단추는 그 화면이 이미 든다."""
    return _box(f"late/{iid}", "warn", "report_problem", ui.esc(head), _p(why))


def _held(f):
    """돌아왔지만 옮긴 세션을 멈추는 중인가(격리)."""
    import pclink
    return bool(f["link"]) and f["lost"] is False and f["link"]["state"] == pclink.HELD


def _held_box(pc, f, moves):
    """격리로 돌아온 PC — 옮긴 세션이 멈출 때까지 일을 안 시킨다. 안 멈추면 다리가 적은 까닭이 함께 선다."""
    why = f["link"].get("why") or ""
    stays = "안 멈춘다" in why or "멈출 길이" in why
    return _box(f"{pc}/-", "warn" if stays else "calm", "hourglass_top", ui.esc(f"{josa(pc, '이', '가')} 돌아왔다 — 옮긴 세션{'이 안 멈춘다' if stays else '을 멈추는 중이다'}"),
                (_p(why) if stays else "") + _p("다 멈춘 뒤에 다시 일을 시킨다. 그 앞에는 옮긴 세션이 도구를 못 쓴다") + _moved_html(moves, "지난번에") + _unstarted_html(pc, f))


def assets():
    """상자의 꼴과 스크립트 — 상자가 있는 화면에만 싣는다."""
    return f"<style>{ui.PCMOVE_CSS}</style><script>{ui.PCMOVE_JS}</script>"


def bands(token, now, at):
    """「PC」 카드와 현황 › PC 의 띠들, 끊겼거나 격리로 돌아온 PC 가 없으면 빈 글. 모두 함께 끊겼으면 하나로 말한다."""
    import tracker
    conn = tracker.connect()
    try:
        got = read(conn, now)
        if got is None:
            return assets() + _box("?", "lost", "report_problem", "끊긴 PC 가 있는지 못 읽었다", _p("30초 뒤나 다시 열 때 다시 읽는다"))
        lost = [(pc, f) for pc, f in got.items() if stands(f)]
        held = "".join(_held_box(pc, f, _moves(conn, pc)) for pc, f in got.items() if _held(f))
        if not lost:
            return held and assets() + held
        if lost[0][1]["hub"]:
            names = ", ".join(pc for pc, _f in lost)
            return assets() + _box("hub", "lost", "cloud_off", ui.esc(f"{josa(names, '이', '가')} 함께 닿지 않는다"), _p(pcmove.why_text("hub", names)))
        return assets() + "".join(band(token, pc, f, now, at=at, moves=_moves(conn, pc)) for pc, f in lost) + held
    finally:
        conn.close()


# ── `/issues?pc=<PC>` ───────────────────────────────────────────────────────

def picked(token, pc, now):
    """그 PC 로 거른 이슈 목록의 머리와 남길 이슈들 → `(html, {이슈})`. 돌아왔거나, 옮긴 세션을 멈추는 중이거나, 등록에서 뺐거나, 모르는 이름이면 그렇게 말한다."""
    import pcs
    import tracker

    def say(head, *body, icon="info", moves=None, when="지난번에"):
        late = _unstarted_html(pc, f) if f else ""
        return assets() + _box(f"{pc}/-", "warn" if late else "calm", icon, ui.esc(head), "".join(_p(b) for b in body) + _moved_html(moves or {}, when) + late)
    conn = tracker.connect()
    try:
        row, got = pcs.get(conn, pc), read(conn, now)
        f = (got or {}).get(pc)
        ran = {r[0] for r in conn.execute("SELECT DISTINCT issue_id FROM issue_session WHERE pc=? AND moved_at=''", (pc,))}
        ran |= set(f["unstarted"]) if f else set()
        past = _moves(conn, pc, back=True) if row else {**_moves(conn, pc, back=True), **_moves(conn, pc)}
        if row is None:
            return ((say(f"{josa(pc, '은', '는')} 등록에서 뺀 PC 다", "거기서 돌던 이슈만 남긴다", moves=past), ran | set(past)) if ran or past
                    else (say(f"{pc[:40]} 이라는 PC 가 없다", "주소의 이름을 확인한다"), set()))
        if row["ssh"] == "local":
            return say(f"{josa(pc, '은', '는')} 관제소 PC 다", "끊긴 작업자 PC 의 이슈만 여기서 고른다"), {r[0] for r in conn.execute("SELECT DISTINCT issue_id FROM issue_session WHERE pc=''")}
        if got is None:
            return say(f"{pc} 의 형편을 못 읽었다", "이슈는 마지막으로 안 값이다", icon="report_problem"), ran
        if f is None:
            return say(f"{josa(pc, '은', '는')} 세션을 받는 PC 가 아니다", "무거운 실행만 받는다", moves=past), ran | set(past)
        if f["lost"] is True:
            moves = _moves(conn, pc)
            return assets() + band(token, pc, f, now, moves=moves), set(f["issues"] or ran) | set(moves) | set(f["unstarted"])
        if f["lost"] is None:
            return say(pcmove.why_text("unknown", pc), icon="report_problem"), ran
        now_moved = _moves(conn, pc)
        if _held(f):
            return assets() + _held_box(pc, f, now_moved), ran | set(now_moved)
        past = {**past, **now_moved}
        return (say(f"{josa(pc, '은', '는')} 이어져 있다", pcmove._sessions(f) if past else f"{pcmove._sessions(f)} · 옮긴 이슈가 없다", icon="check_circle", moves=past), ran | set(past))
    finally:
        conn.close()


# ── 이슈의 행과 상세 ────────────────────────────────────────────────────────

def attach(conn, rows, now):
    """행에 `row["lostpc"]` 를 단다 — 끊긴 PC 의 이슈면 `{"pc", "iid", "x", "f", "plan", "slot": PC 칸에 서나}`, 이번 끊김에 옮긴 이슈면 `{"moved": 글, "why": 다음 회차를
    못 띄운 까닭이나 빈 글}`(못 띄운 것은 PC 가 돌아온 뒤에도). 끊긴 PC 가 없으면 행을
    안 건드린다. 다른 PC 를 기다리는 여느 행에는 그 까닭을 덧말로 단다. 다시 할 수 있다."""
    import flow
    got = read(conn, now) or {}
    lost, late = {pc: f for pc, f in got.items() if stands(f)}, {}
    for pc, f in got.items():
        late.update({i: (pc, f["unstarted"][i]["at"], why) for i, why in _unstarted(pc, f).items()})
    if not got:
        return
    at, went = {}, {i: (pc, to) for i, (pc, to, _why) in late.items()}
    for pc, f in lost.items():
        at.update({i: (pc, x) for i, x in (f["issues"] or {}).items()})
        went.update({i: (pc, to) for i, to in _moves(conn, pc).items()})
    for r in rows:
        if r.get("free") or r.get("iid") is None:
            continue
        ids = (r["iid"], *(r.get("member_ids") or ()))
        if i := next((i for i in ids if i in at), None):
            pc, x = at[i]
            g = plan(pc, i, x, now)
            f = lost[pc]
            r["lostpc"] = {"pc": pc, "iid": i, "f": f, "plan": g, "slot": bool(r.get("lost")) and r.get("bucket") == "run"}
            r["pc_short"] = g["word"]
            r["pc_note"] = f"{g['word']} · {pcmark.lost_short(pc) or pc}"
        elif i := next((i for i in ids if i in went), None):
            pc, to = went[i]
            said = head = f"{pc} 에서 {josa(to or HUB, '으로', '로')} 옮겨 왔다"
            r["lostpc"] = {"moved": said, "why": late[i][2] if i in late else ""}
            if i in late:
                said += " · 다음 회차를 못 띄웠다"
                if r.get("bucket") == "wait":           # 고친 뒤 사람이 띄워야 넘어간다. 접힌 대기에 묻히면 안 보인다
                    r["bucket"] = "me"
            elif why := _waits(conn, i):
                said = f"{why} · {said}"        # 폰의 한 줄은 뒤가 잘린다
            r["note"] = [*(n for n in r.get("note") or () if head not in n), said]
        elif flow.PC_WAIT in (r.get("why") or "") and (why := next(filter(None, (_waits(conn, i, True) for i in ids)), "")):
            r["note"] = [*(n for n in r.get("note") or () if n != why), why]


def _waits(conn, iid, name=False):
    """다음 회차가 못 뜨고 기다리는 까닭의 짧은 글, 없으면 빈 글. 뜨면 표식이 떨어져 사라진다. `name` 이면 어느 PC 인지도 말한다 — 옮겨 왔다는 말이 옆에 없고,
    행의 PC 는 마지막 회차가 돈 곳이라 다를 수 있다."""
    import farwait
    import tracker
    held = farwait.read(conn, iid) if tracker.WAIT_PC_TAG in ((tracker.get(conn, iid) or {}).get("tags") or "").split(",") else None
    said = farwait.brief(held.why) if held else ""
    return f"{held.pc}: {said}" if said and name and held.pc else said


def lines(rows, now):
    """PC 칸 맨 위의 줄 — PC 마다 하나. 누르면 그 PC 의 이슈와 고르기다."""
    seen = {}
    for r in rows:
        seen.setdefault(r["lostpc"]["pc"], r["lostpc"]["f"])
    out = []
    for pc, f in seen.items():
        g = whole(pc, f, now)
        out.append(f'<a class="pcm-l" data-pcm-line href="{ui.esc(ui.addr(href(pc)))}">{ui.icon("cloud_off")}<span class="pcm-lt"><b>{ui.esc(_since(pc, f, now))}</b>'
                   f'<span class="pcm-ls">{ui.esc(" · ".join(g["parts"]))}</span></span>'
                   + (f'<span class="pcm-go">{"고르기" if g["can"] else "보기"}</span>' if f["issues"] else "") + f'{ui.icon("chevron_right")}</a>')
    return f"<style>{ui.PCMOVE_CSS}</style>" + "".join(out)


def row_box(row, token, now):
    """행의 판에 설 상자, 끊긴 PC 의 이슈가 아니면 빈 글."""
    got = row.get("lostpc") or {}
    if got.get("why"):
        return assets() + _late_box(row["iid"], got["moved"], got["why"])
    return assets() + issue_box(token, got["pc"], got["iid"], got["f"], now) if got.get("pc") else ""


def mark(conn, pc, iid):
    """대화 조각의 도장에 드는 몫 — 고른 것과 옮긴 것이 바뀌면 달라진다. 끊긴 시간은 `pcmark.tick` 이 센다."""
    return tuple(tuple(r) for r in conn.execute("SELECT issue_id, choice, done_at, more FROM pc_move WHERE pc=? AND issue_id IN (0, ?) AND back_at='' ORDER BY id", (pc, int(iid))))


def tally_mark(conn):
    """메뉴 숫자의 계기에 드는 몫 — 닿지 않는 PC 들과 지금 고른 것들. 다른 PC 가 없으면 SQL 없이 빈 튜플이다."""
    if not pcmark.far():
        return ()
    return pcmark.shut(), tuple(tuple(r) for r in conn.execute("SELECT pc, issue_id, choice FROM pc_move WHERE back_at='' AND choice<>'' ORDER BY id"))


def talk_box(conn, token, iid, now):
    """대화의 지금 줄 밑에 설 한 줄 — 앞일이고, 누르면 이슈 상세와 같은 상자가 펴진다. 끊긴 PC 의 이슈가 아니면 빈 글. 꼴과 스크립트는 화면이 미리 싣는다(`assets`):
    1초마다 받는 조각의 스크립트는 안 돈다."""
    for pc, f in (read(conn, now, only=iid) or {}).items():
        if stands(f) and iid in (f["issues"] or {}):
            g = plan(pc, iid, f["issues"][iid], now)
            return (f'<details class="pcm-tk"><summary><span class="pcm-tw">{ui.esc(g["word"])}</span><span class="pcm-go"><span class="when-closed">{"고르기" if g["can"] else "까닭 보기"}</span>'
                    f'<span class="when-open">접기</span></span></summary>{issue_box(token, pc, iid, f, now)}</details>')
    return ""


def detail(conn, token, iid, now):
    """이슈 상세의 머리 밑에 설 상자. 옮긴 이슈면 어디서 어디로 갔는지 한 줄이다. 없으면 빈 글."""
    got = read(conn, now, only=iid) or {}
    lost = {pc: f for pc, f in got.items() if f["lost"] is True}
    for pc, f in lost.items():
        if stands(f) and iid in (f["issues"] or {}):
            return assets() + issue_box(token, pc, iid, f, now)
    for pc, f in got.items():
        if why := _unstarted(pc, f).get(iid):
            return assets() + _late_box(iid, f"{pc} 에서 {josa(f['unstarted'][iid]['at'] or HUB, '으로', '로')} 옮겨 왔다", why)
    for pc, f in lost.items():              # 옮겨 간 PC 도 끊겼으면 위의 상자가 먼저다
        if iid in f["moved"] and iid in (moves := _moves(conn, pc)):
            return assets() + _box(f"{pc}/{iid}", "calm", "play_circle", ui.esc(f"{pc} 에서 {josa(moves[iid] or HUB, '으로', '로')} 옮겨 왔다"),
                                   _p(f"{josa(pc, '이', '가')} 끊겨 옮겼다. {pc} 에 남은 세션은 돌아오면 멈춘다"))
    return ""


# ── 고르기를 받는다 ─────────────────────────────────────────────────────────

def _again(conn, token, pc, iid, at, now, err):
    """누른 뒤의 그 상자. 그 사이 돌아왔거나 옮겼으면 그 말이다."""
    f = (read(conn, now, only=iid or None) or {}).get(pc)
    if f and f["lost"] is True:
        if iid and iid in (f["issues"] or {}):
            return issue_box(token, pc, iid, f, now, err=err)
        if not iid:
            return band(token, pc, f, now, at=at, err=err, moves=_moves(conn, pc))
    return _box(f"{pc}/{iid}", "calm", "info", ui.esc("고르지 못했다" if err else f"{pc} 의 형편이 바뀌었다"), _p("" if err else "화면을 다시 읽으면 지금 값이 선다"), err=err)


def handle(form, *, token, by, now):
    """`POST /pc/move` 의 칸 → `(거절의 까닭이나 빈 글, 다시 그린 상자, 스크립트 없이 눌렀을 때 돌아갈 곳)`."""
    import tracker
    pc, raw, at = form.get("pc", "")[:64], form.get("issue", ""), form.get("at", "")
    iid = int(raw) if raw.isascii() and raw.isdigit() and len(raw) < 12 else -1
    back = {"pc": "/infra/pc", "set": "/settings#sec-pc"}.get(at) or (f"/issues/{iid}" if iid > 0 else href(pc))
    choice = CHOICES.get(form.get("choice", ""))
    conn = tracker.connect()
    try:
        err = "고를 수 없는 값이다" if choice is None else ""
        if choice == "move" and iid >= 0:       # 그 말 없는 「옮긴다」는 모두 스스로 멈춘다고 읽혔을 때만 받는다. 갈 PC 가 지금 없는 것도 센다
            got = read(conn, now, only=iid or None)
            f = (got or {}).get(pc)
            if got is None or f and f["lost"] is not False and f["issues"] is None:
                err = UNREAD
            elif f and any(_asks(x) and (iid or x["choice"] != "wait") for i, x in f["issues"].items() if iid in (0, i)):
                err = ASK_FIRST
            elif f and (f["issues"].get(iid, {}).get("choice") if iid else f["pc_choice"]) == pcmove.SEEN_OFF:
                choice = pcmove.SEEN_OFF        # 눌린 꼴의 「옮긴다」를 다시 눌렀다 — 꺼진 것을 봤다는 말을 지우지 않는다
        err = err or pcmove.choose(conn, pc, iid, choice, by=by, now=pcmove._stamp(now), met=form.get("met", "-"))
        return err, _again(conn, token, pc, iid, at if at in _AT else "", now, err), back
    finally:
        conn.close()
