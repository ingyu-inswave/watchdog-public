"""끝난 아이디어 통화의 쪽(`/thoughts/call/<rid>`, 이슈 #20896) — 맨 위가 「정리하는 중」에서 정리된 글로 바뀐다. 화면 판단과 글은
`specs/2027-01-01-idea-call-20896-mockups/decisions.md` 의 판단 18·27·38, 4.3절, 5.5절이다. 통화 플러그인이 없어도 열린다.

고르기가 없을 뿐 「아이디어」의 행과 같은 길을 쓴다 — 뿌리는 `#th.ca`, 맨 위 칸과 주제는 `.th-it` 이고 「이슈로」·「다시 하기」·「되돌리기」와 저절로
다시 받기는 `web/thoughts.js` 몫이다. 이 쪽만의 것은 맨 위 칸의 `data-do="tidy"`(정리)와 폰 바닥의 `.ca-bot`(주제가 하나일 때, `data-for` 가 그
주제)이다. 조각(`frag=1`)은 껍데기 없는 같은 몸통이다. 오간 말은 로그와 예외 글에 싣지 않는다."""
import sqlite3

import defaults
import ideacall
import ideafrom
import meetings
import memos
import memounits
import plugin_registry
import thoughts
import thoughts_page
import thoughts_work
import tidy
import tracker
import ui
import went
from mdrender import md_html

PREFIX = "/thoughts/call/"
TITLE = "아이디어 통화"
CSS = meetings._web("ideacall.css")
# 저절로 끝난 까닭(메타의 `why`, 이름은 통화 방이 정한다) — 사람이 끝낸 것은 까닭을 안 말한다
WHY = {"off": "관제소가 꺼져 통화가 끝났다",
       "net": "망이 끊겨 통화가 끝났다", "hidden": "화면이 2분 가려져 통화가 끝났다", "gone": "창을 닫아 통화가 끝났다",
       "restart": "관제소가 다시 켜져 통화가 끝났다", "engine": "통화 도구가 멈춰 통화가 끝났다"}
ENDED = {"idle": "말이 없어 통화를 끝냈다. ", "long": "60분이 되어 통화를 끝냈다. ", "moved": "다른 통화를 걸어 이 통화를 끝냈다. "}      # 저절로 정리하는 끝. 정리하는 중의 앞에 붙는다


def _keeps():
    """설정이 「남기기만 한다」인가. 못 읽으면 아니라고 본다."""
    try:
        conn = tracker.connect()
        try:
            return defaults.get(conn, "idea.end") == "keep"
        finally:
            conn.close()
    except (sqlite3.Error, OSError):
        return False


def _ears(rid):
    """끝난 통화의 마무리가 어디인가(`call` 제공자의 `hearing`) — `hear`·`end`, 없거나 통화 플러그인이 꺼졌으면 빈 글."""
    ask = getattr(plugin_registry.PROVIDERS.get("call"), "hearing", None)
    return ask(rid) if ask else ""


# ── 맨 위 칸 ────────────────────────────────────────────────────────────────


def _cell(meta, now, ic, head, say, act="", *, kind="text", bad=False, more=""):
    """아직 글이 아닌 때의 맨 위 칸. `kind` 가 wait 면 스크립트가 자주 다시 받는다."""
    rid = meta["id"]
    return (f'<article class="th-it ca-top{" bad" if bad else ""}" id="{rid}" data-rid="{rid}" data-kind="{kind}" data-call data-pick="0" data-at="{meta["at"]}" '
            f'data-when="{thoughts_work.when(meta["at"], now)}" role="{"alert" if bad else "status"}" tabindex="-1">{ui.icon(ic)}'
            f'<div><p><b>{head}</b></p><p>{say}</p>{more}</div>{act}</article>')


def _going(meta, m, view, token, states, now):
    """정리하는 중이거나 못 한 메모의 칸."""
    acts = thoughts_work.memo_acts(m, view, token, states)
    if m["state"] == "run":
        who = thoughts_work.reads(m["who"], m["kind"])
        say = ENDED.get(meta.get("why"), "") + (f"{who}이 읽는다 · " if who else "") + "보통 1~3분. 떠나도 된다. 다 되면 폰으로 알린다"
        return _cell(meta, now, "hourglass_top", "이슈 글 쓰는 중" if m["one"] or m["each"] else "정리하는 중", ui.esc(say), acts, kind="wait")
    memo = memos.load_meta(m["mid"]) or {}
    run = memo.get("run")
    if not acts and view and not view.whole(m["mid"]) and thoughts.one_call(memo) == meta["id"]:
        # 합치려던 앞의 것이 그새 딴 데로 가 그 메모는 다시 못 돌린다. 남은 것을 새로 풀어 정리한다
        acts = '<button type="button" class="th-lk" data-do="tidy">다시 하기</button>'
    why = str(run.get("why") or "").strip().rstrip(".") if isinstance(run, dict) else ""
    return _cell(meta, now, "warning_amber", "이슈 글을 못 썼다" if m["one"] or m["each"] else "정리하지 못했다",
                 (f"{ui.esc(why)}. " if why else "") + "오간 말은 아래에 그대로 있다", acts, bad=True)


def _left(meta, reader, now, ears, issues=()):
    """정리하지 않은 통화의 칸 — 까닭과 「정리」, 누가 읽나. 아직 마무리하는 중이면 기다리는 칸이고 저절로 넘어간다. `issues` 는 받아쓴 그대로 만든 이슈다 — 그 길은
    정리한 글을 안 남긴다."""
    tidies = meta["mine"] >= ideacall.MINE_MIN and (meta.get("why") in ("user", *ENDED)) and not meta.get("unread") and not _keeps()
    if ears == "hear":
        return _cell(meta, now, "hourglass_top", "말한 것을 다시 듣는 중", "2분까지 걸린다. " + ("끝나면 정리한다. " if tidies else "") + "떠나도 된다", kind="wait")
    if issues:
        return _cell(meta, now, "sticky_note_2", "이슈로 만들었다", "".join(map(thoughts_work.tag, issues)))
    if ears and tidies and not meta.get("untidied"):
        return _cell(meta, now, "hourglass_top", "정리하는 중", ENDED.get(meta.get("why"), "") + "보통 1~3분. 떠나도 된다. 다 되면 폰으로 알린다", kind="wait")
    if meta.get("untidied") and not meta["memos"]:
        why = ui.esc(str(meta["untidied"]).strip().rstrip("."))
        return _cell(meta, now, "warning_amber", "정리하지 못했다", f"{why}. 오간 말은 아래에 그대로 있다",
                     '<button type="button" class="th-lk" data-do="tidy">다시 하기</button>', bad=True,
                     more=f'<p class="ca-who">{thoughts_page.who_html(reader, now)}</p>')
    if meta["mine"] < ideacall.MINE_MIN:
        head, say = "짧아서 그대로 남겼다", "필요하면 지금 정리할 수 있다"
    else:
        unread = ENDED.get(meta.get("why"), "") + "읽을 계정을 몰라 정리하지 않았다" if meta.get("unread") and not meta["memos"] else ""
        head, say = "정리하지 않고 남겼다", WHY.get(meta.get("why")) or unread or ("끝나면 남기기만 하도록 설정했다" if _keeps() else "필요하면 지금 정리할 수 있다")
    return _cell(meta, now, "sticky_note_2", head, say, '<button type="button" class="th-lk" data-do="tidy">정리</button>',
                 more=f'<p class="ca-who">{thoughts_page.who_html(reader, now)}</p>')


# ── 정리된 글 ───────────────────────────────────────────────────────────────


def _note(mid, meta, unit, state, busy, now, *, ok, many, src):
    """주제 하나 — 자르지 않는다. 단추는 「이슈로」 하나고, 이미 갔으면 간 곳이 그 자리에 선다. 주제가 하나면(`many` 가 거짓) 폰의 단추는 바닥에 있다."""
    uid, name = memounits.uid(mid, unit.key), ui.esc(unit.title)
    if ok and state:
        end = thoughts_work._gone(state)
    elif busy:
        end = f'<a class="th-is" href="{ui.addr("/memos/" + busy)}">{ui.icon("hourglass_top")}<span>묶는 중</span></a>'
    else:
        end = f'<button type="button" class="th-lk{"" if many else " ca-one"}" data-do="issue" aria-label="이슈로 — {name}">이슈로</button>' if ok else ""
    return (f'<article class="th-it ca-nt" id="{uid}" data-rid="{uid}" data-kind="unit" data-pick="0" data-at="{thoughts_work._at(mid, meta)}" data-when="{name}" '
            f'data-nav-item tabindex="-1"><header><h2 class="th-ti">{name}</h2><div class="th-en">{end}</div></header>'
            + (f'<div class="th-tx th-md">{md_html(unit.body)}</div>' if unit.body else "") + (f'<p class="th-sr">{src}</p>' if src else "") + "</article>")


def _topics(rid, ms):
    """이 통화에서 나와 서 있는 주제 `[(mid, 메모 메타, Unit)]` 와 맨 앞 메모의 할 일. 가장 최근의 다 된 메모가 먼저다. 그 메모가 이 통화의 주제 하나를 묶어 간
    것이면(통화의 글은 안 들었다) 앞 메모에 남은 주제도 선다 — 안 그러면 그것이 이 쪽에서 사라진다."""
    out, todos = [], []
    for n, mid in enumerate(m["mid"] for m in ms if m["state"] == "done"):
        memo, units = memos.load_meta(mid) or {}, went.of_memo(mid)
        mine, topics = thoughts.one_call(memo) == rid, [u for u in units if u.kind != "todo"]
        if not mine:                    # 녹음과 묶어 정리했으면 이 통화가 든 주제만
            topics = [u for u in topics if rid in went.rids(memo, u)] or topics
        elif not n:
            todos = [u for u in units if u.kind == "todo"]
        out += [(mid, memo, u) for u in topics]
        if rid in memo.get("recs", (rid,)):
            break
    return out, todos


def _came(meta):
    """이어 간 통화가 무엇을 이었나 한 줄. 지운 것이면 링크가 없다."""
    if not meta.get("from"):
        return ""
    line, href = ideafrom.origin(meta["from"])
    name = f'<a href="{ui.addr(href)}">{ui.esc(line)}</a>' if href else ui.esc(line)
    return f'<p class="ca-from">이어 온 글 · {name}</p>'


def _talk(meta, said):
    """오간 말 — 접혀 있다. 내 말은 오른쪽 말풍선, 통화 쪽은 그림 옆의 글이다."""
    who = f'<span class="ca-vh">{ui.esc(meta.get("name") or "통화 답")} </span>'
    out = "".join(f'<p class="me"><span class="ca-vh">나 </span>{ui.esc(words)}</p>' if side == "me"
                  else f'<div class="you">{ui.icon("call")}<p>{who}{ui.esc(words)}</p></div>' for side, words in said)
    return (f'<details class="ca-log" data-keep-tab="log-{meta["id"]}"><summary>{ui.icon("chevron_right")}<span>오간 말 {len(said)}</span></summary>'
            f'<div class="ca-talk">{out}</div></details>')


def _copy(name, text):
    return f'<button type="button" class="th-lk" data-do="copy" data-copy="{ui.esc(text)}">{name}</button>'


# ── 쪽 ──────────────────────────────────────────────────────────────────────


def _sub(meta):
    """머리의 둘째 줄 `오늘 18:05 · 7분 20초`. 통화 쪽에서 몸통만 갈 때는 조각의 `data-sub` 로 읽는다(`web/ideacall.js`)."""
    near, far = thoughts_work.day(meta["at"], thoughts_page._now())
    return f"{near or far} {thoughts_work.hm(meta['at'])} · {thoughts_page._long(meta['secs'])}"


def _body(meta, token, ears):
    rid, now, states, reader = meta["id"], thoughts_page._now(), thoughts_work.States(), tidy.reader()
    view, said = thoughts_work.book(), thoughts.turns(thoughts.read_text(rid) or "")
    ms = [m for m in (states.get(x["mid"]) for x in reversed(meta["memos"])) if m]      # 지운 메모는 없는 것이다
    cur = next((m for m in ms if m["state"] == "run"), ms[0] if ms else None)
    got, todos = _topics(rid, ms)
    top, bottom = "", ""
    if cur and cur["state"] != "done":
        top = _going(meta, cur, view, token, states, now)
    if got or todos:
        ok, state, busy = view is not None, {}, {}
        for mid in dict.fromkeys(mid for mid, _memo, _u in got):
            units = [u for m, _memo, u in got if m == mid]
            state |= {(mid, u.key): view.of(mid, u) for u in units} if ok else {}
            busy |= {(mid, key): new for key, new in thoughts_work.busy_in(view, states, mid, units).items()}
        newest = got[0][0] if got else ""              # 앞 메모의 것은 남은 주제만 — 간 것은 새 메모에 서 있다
        got = [g for g in got if g[0] == newest or not state.get((g[0], g[2].key))]
        top += "".join(_note(mid, memo, u, state.get((mid, u.key)), busy.get((mid, u.key)), now, ok=ok, many=len(got) > 1,
                             src="" if memo.get("thoughts") == [rid] else thoughts_work._times(went.rids(memo, u))) for mid, memo, u in got)
        if todos:
            top += f'<div class="ca-do{" in" if len(got) == 1 else ""}" data-k="todos"><h3>할 일</h3><ul>{"".join(f"<li>{ui.esc(u.title)}</li>" for u in todos)}</ul></div>'
        one = (newest, got[0][2].key) if len(got) == 1 else None
        if ok and one and not state.get(one) and one not in busy:
            bottom = f'<div class="ca-bot"><button type="button" class="btn" data-do="issue" data-for="{memounits.uid(*one)}">이슈로</button></div>'
    topics = [u for _mid, _memo, u in got]
    issues = view.issues_of(rid) if view else []
    top = top or _left(meta, reader, now, ears, issues)
    text = "\n\n".join("\n".join(filter(None, (u.title, u.body))) for u in topics) + ("\n\n할 일\n" + "\n".join(f"- {u.title}" for u in todos) if todos else "")
    item = {"id": rid, "call": True, "memos": ms, "issues": issues}
    # 다시 듣는 중이거나 저절로 정리하기 직전(`_left` 의 기다리는 칸)에는 `seed` 가 받아도 안 세운다 — 곧 정리가 가져갈 글이다
    line = "" if 'data-kind="wait"' in top else thoughts_work.talk_lines(view, states)(rid)
    acts = (thoughts_work.talk_button(rid, line, "이 아이디어로 통화하기") + (_copy("글 복사", text) if topics else "")
            + _copy("오간 말 복사", thoughts.said_text(meta, said))
            + thoughts_page._form(item, "delete", '<button type="submit" class="th-lk th-rm">지우기</button>', token, (),
                                  f' data-ask="{ui.esc(thoughts_page.ask_drop(item, thoughts_work.when(meta["at"], now)))}" onsubmit="return confirm(this.dataset.ask)"'))
    return (f'<div class="th ca{" one" if bottom else ""}" id="th" data-th data-sub="{ui.esc(_sub(meta))}" data-now="{int(now)}" data-view="" data-q="" data-page="1" data-total="1" '
            f'data-reader="{ui.esc(reader["key"])}"{thoughts_page._sets()} data-keep="call-{rid}"' + ("" if view else ' data-broken="1"')
            + f'>{thoughts_page._lost(view)}<div class="th-list" data-th-list data-fresh-ignore>{top}</div>{_came(meta)}{_talk(meta, said)}'
            f'<div class="ca-acts">{acts}</div>{bottom}{thoughts_page.bar_html(reader, now, token)}</div>')


def page(path, q, token=""):
    """GET /thoughts/call/<rid>. 없거나 통화가 아니면 404."""
    rid = path[len(PREFIX):]
    ears = _ears(rid)           # 항목보다 먼저 묻는다. 거꾸로면 그 사이에 정리가 떴을 때 「정리하지 않고 남겼다」가 서고, 그 칸은 다시 안 받는다
    meta = thoughts.load_meta(rid) if thoughts.ID_RE.fullmatch(rid) else None
    if meta is None or not thoughts.is_call(meta):
        return 404, ui.not_found_page(path), None
    body = _body(meta, token, ears)
    if (q.get("frag") or [""])[0]:
        return 200, body, None
    style, scripts = thoughts_page.assets()
    up = f'<a class="ca-back" href="{ui.addr(thoughts_page.PATH)}" aria-label="뒤로 — {thoughts_page.TITLE}">{ui.icon("chevron_left")}{thoughts_page.TITLE}</a>'
    return 200, ui.page(TITLE, f"{style}<style>{CSS}</style>{up}{body}{scripts}", active=thoughts_page.PATH, back=(thoughts_page.PATH, thoughts_page.TITLE),
                        subtitle=_sub(meta)), None
