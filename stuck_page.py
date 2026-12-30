"""막힌 이슈 화면(이슈 #20795, 설계 `specs/2026-12-30-stuck-20795-design.md` 5절) — `/issues/stuck` 의 쪽, 목록 조각, JSON.

판정은 `stucksheet` 가 하고 여기는 그 답을 글과 폼으로 옮긴다. 쪽은 바로 서고 목록은 조각으로 받는다 — 이슈마다 진단을 읽어 몇 초가 걸린다.
쓰는 폼은 이미 있는 둘이다: 띄우기(`next_view._launch_btn`)와 선행 빼기·넣기(`POST /issues/N/dep`). 스크립트가 없으면 폼이 그대로 가고,
있으면 `web/stuck.js` 가 그 자리에서 보내 결과를 세운다."""
import datetime as dt
import sys
import time

import flow_view
import linewords
import menucount
import next_view
import sessionlist
import stucksheet
import tracker
import ui

PATH = "/issues/stuck"
LIST_PATH = "/issues/stuck/list"
JSON_PATH = "/issues/stuck.json"
TITLE = "막힌 이슈"
NONE = "막힌 이슈가 없다"
UNREAD = "세션 상태를 아직 못 읽었다"
FAILED = "막힌 이슈를 못 읽었다"
NO_LIST = "세션 목록을 제때 새로 못 받았다"
LIST_WAIT_S = 30.0       # 새 세션 목록을 기다리는 끝 — tick 은 60초에 놓고(`tick.STUCK_ASK_S`), 바쁠 때 판정이 20초를 넘으니 그 몫을 남긴다
LIST_STEP_S = 0.2


def _undep_form(iid, act, token):
    """앞 이슈를 빼는 폼. 스크립트가 세울 결과 글을 함께 싣는다 — 「누르면」을 뗀 도움말이 곧 뺀 뒤의 사실이다. 그 뒤로도
    막힌 이슈면 앞일은 틀렸으니 뺐다는 말(`data-did`)만 남긴다."""
    dep = linewords.josa(f"#{act.dep}", "를")
    did = f"앞 이슈 {dep} 뺐다"
    said = f"{did}. {act.hint.removeprefix('누르면 ')}"
    return (f'<form class="sk-f" action="{ui.addr(f"/issues/{iid}/dep")}" method="post" data-sk-undep data-said="{ui.esc(said)}" data-did="{ui.esc(did)}"'
            f' data-undone="{ui.esc(f"앞 이슈 {dep} 다시 넣었다")}">'
            + ui.hidden("token", token) + ui.hidden("op", "del") + ui.hidden("dep_id", str(act.dep)) + ui.hidden("back", PATH)
            + f'<button type="submit" class="btn sm">{ui.esc(act.label)}</button></form>')


def _act(x, token, filled):
    """줄의 단추 하나와 누르면 바뀌는 것 한 줄."""
    a = x.act
    if a is None:
        return ""
    if a.kind == "launch":
        btn = next_view._launch_btn(x.ctx, token, a.label, filled=filled, back=PATH, picks=False)
    elif a.kind == "undep":
        btn = _undep_form(x.iid, a, token)
    else:
        btn = f'<a class="btn sm{"" if filled else " ghost nx-b"}" href="{ui.esc(ui.addr(a.href))}">{ui.esc(a.label)}</a>'
    return f'<div class="sk-a">{btn}' + (f'<span class="sk-h">{ui.esc(a.hint)}</span>' if a.hint else "") + "</div>"


def _behind(ids):
    if not ids:
        return ""
    who = linewords.josa(f"#{ids[0]}", "가") if len(ids) == 1 else f"#{ids[0]} 외 {len(ids) - 1}건이"
    return f'<p class="sk-n">뒤에서 {who} 함께 기다린다</p>'


def _line(key, href, title, why, rest, act):
    """행 하나 — 행 이동 키(j·k)가 걷고 Enter 는 제목 링크를 연다. 띄우기 단추에도 `data-nav-main` 이 있어 제목이 그보다 앞이어야 한다."""
    why = f'<p class="sk-w">{ui.esc(why)}</p>' if why else ""
    return (f'<div class="sk-r" data-nav-item data-key="{ui.esc(key)}"><div class="sk-b"><a class="sk-t" data-nav-main href="{ui.esc(ui.addr(href))}">'
            f'{title}</a>{why}{rest}</div>{act}</div>')


def _item(x, token, filled=True):
    href = f"{x.href}?back={PATH}" if x.iid is not None and x.href == f"/issues/{x.iid}" else x.href
    num = f"<b>#{x.iid}</b>" if x.iid is not None else ""
    return _line(f"stuck-{x.iid if x.iid is not None else x.href}", href, num + ui.esc(x.title), x.why, _behind(x.behind), _act(x, token, filled))


def _asks(n, since, now):
    why = f"가장 오래된 것은 {stucksheet._clock(since, now)} 부터 기다린다." if since else ""
    act = f'<div class="sk-a"><a class="btn sm ghost nx-b" href="{ui.addr("/decisions")}">답하러 가기</a></div>'
    return _line("stuck-asks", "/decisions", f"답할 결정 {n}건", why, "", act)


def render_sheet(s, token, now, old=False):
    """`stucksheet.Sheet` 하나를 조각으로. 뿌리는 하나다(`web/frag.js` 가 첫 요소만 끼운다).

    낡은 세션 목록으로 판정했으면 「지금 기준」 자리에 이슈 목록과 같은 한마디(`group_view` 의 「세션 목록 N분 전 값」)가 선다. `old` 는
    목록이 신선 기한을 넘겼다는 표시다 — 뿌리의 `data-sk-old` 를 보고 `web/stuck.js` 가 한 번 더 받는다."""
    sess = flow_view._sess_state([], s.stale, "work")[2]
    said = f'<span title="{ui.esc(sess.why)}">{ui.esc(sess.old)}</span>' if sess.old else ""
    root = f'<div class="sk"{" data-sk-old" if old or s.stale else ""}>'
    if not (s.me or s.auto or s.asks):
        sub = f'<p class="sk-sub">{said}</p>' if said else ""
        return f'{root}{sub}<p class="sk-none">{NONE}</p></div>'
    out = f'<p class="sk-sub">{said or "지금 기준"} · 내가 풀 것 {len(s.me)} · 저절로 풀릴 것 {len(s.auto)}</p>'
    if s.me or s.asks:
        out += (f'<section aria-label="내가 풀 것"><h2>내가 풀 것 <span>{len(s.me)}</span></h2>'
                + "".join(_item(x, token) for x in s.me) + (_asks(s.asks, s.asks_since, now) if s.asks else "") + "</section>")
    if s.auto:
        day, _, hm = s.until.partition("T")
        until = f'<span class="sk-h">{ui.esc(next_view._resv_day(day, hm, f"{now:%Y-%m-%d}"))} 까지</span>' if s.until else ""
        out += (f'<section aria-label="저절로 풀릴 것"><details data-fresh-ok><summary>저절로 풀릴 것 <span>{len(s.auto)}</span>{until}{ui.icon("expand_more")}</summary>'
                + "".join(_item(x, token, filled=False) for x in s.auto) + "</details></section>")
    return f'{root}{out}</div>'


def _read():
    conn = tracker.connect()
    try:
        return stucksheet.sheet(conn)
    finally:
        conn.close()


def _said(e):
    print(f"[stuck_page] 막힌 이슈를 못 읽었다: {type(e).__name__}: {e}", file=sys.stderr, flush=True)


def render_list(token):
    """`GET /issues/stuck/list` — 목록 조각. 못 읽은 것을 빈 목록으로 그리지 않는다."""
    try:
        old = sessionlist.list_old()        # 읽기 전에 — 읽으면 뒤 갱신이 걸린다
        return render_sheet(_read(), token, dt.datetime.now(), old)
    except stucksheet.Unread:
        return ui.alert(UNREAD, "도는 세션과 멈춘 세션을 아직 못 가른다. 잠시 뒤 다시 읽는다", act=ui.reread())
    except Exception as e:  # noqa: BLE001 — 조각 하나만 접는다
        _said(e)
        return ui.alert(FAILED, str(e) or type(e).__name__, act=ui.reread())


def _fresh_list(lists=menucount.SessionList, *, clock=time.time, sleep=time.sleep):
    """지금부터 모으기 시작한 세션 목록이 설 때까지 기다린다 — 섰으면 참, `LIST_WAIT_S` 안에 안 서거나 모으기가 실패하면 거짓.

    목록은 누가 물어야 새로 모인다. 밤새 연 창이 없으면 07:30 의 목록은 몇 시간 전 것이라 끝난 세션을 산 것으로 센다. 부를 때 이미 돌던 모으기는
    그 전에 시작한 것이라 끝나기를 기다렸다가 다시 건다. 등록부와 DB 는 판정이 그때그때 읽으니 기다릴 것이 없다."""
    asked, kicked = clock(), False
    while 0 <= clock() - asked < LIST_WAIT_S:
        if (lists.started() or 0) >= asked:
            return True
        if not lists.busy():
            if kicked and lists.failed():
                return False
            lists.refresh()
            kicked = True
        sleep(LIST_STEP_S)
    return False


def json_reply():
    """`GET /issues/stuck.json` 의 `(상태 코드, 답)` — 아침 알림이 읽는다. 물은 뒤에 모은 세션 목록으로만 판정한다. 그런 목록이 제때 안 오면 503,
    판정이 던지면 500 이다. DB 는 기다린 뒤에 연다."""
    try:
        if not _fresh_list():
            return 503, {"error": NO_LIST}
        return 200, stucksheet.as_json(_read())
    except stucksheet.Unread as e:
        return 503, {"error": str(e)}
    except Exception as e:  # noqa: BLE001 — 부르는 쪽이 옛 알림으로 돌아간다
        _said(e)
        return 500, {"error": str(e) or type(e).__name__}


def render_page():
    """`GET /issues/stuck` — 쪽 한 장. 목록은 조각이 채운다."""
    body = (f'<link rel="stylesheet" href="{ui.addr(ui.STUCK_CSS_URL)}">' + f'<div data-sk-list="{ui.addr(LIST_PATH)}">' + ui.frag(LIST_PATH, TITLE, "block")
            + f'</div><script src="{ui.addr(ui.STUCK_JS_URL)}" defer></script>')
    return ui.page(TITLE, body, active="/issues", fresh="issues decisions perms")      # 다시 받기는 `web/stuck.js` 가 목록만 간다
