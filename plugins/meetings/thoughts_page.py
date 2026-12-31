"""「아이디어」 화면(`/thoughts`, 이슈 #20744, 옛 이름 「녹음한 생각」) — 폰의 바로 녹음이 글로 쌓이는 자리다. 쌓인 것(`thoughts`)과 아직 글이 아닌 것
(`apprec`)을 녹음한 시각의 새것부터 날짜로 묶는다. 화면 판단은 `specs/2026-12-26-quick-rec-20744-mockups/decisions.md` 다. 정리한 것과 이슈가 된
것의 목록은 `thoughts_work` 가 그리고, 어디로 갔나는 `went` 가 말한다(이슈 #20856).

스크립트 없이도 읽힌다 — 펼침은 `details`, 필터는 GET 폼, 다시 옮기기와 지우기는 POST 폼이다. 고르기와 「정리」, 여럿 지우기, 저절로 다시 받기는
`web/thoughts.js` 몫이다. 조각(`frag=1`)은 껍데기 없는 같은 몸통이다. 녹음 글은 로그와 예외 글에 싣지 않는다."""
import contextlib
import datetime
import json
import os
import pathlib
import re
import sqlite3
import time
import urllib.parse

import acctroom
import apprec
import meetings
import memos
import memounits
import recdoor
import thoughts
import thoughts_work
import tidy
import tracker
import ui
import went
from mdrender import md_html

PATH = "/thoughts"
TITLE = "아이디어"
PAGE_SIZE = 50
LATE_S = 600                    # 녹음이 끝나고 이만큼 넘게 지나 온 것은 「도착」 시각을 단다
VIEWS = (("", "모두"), ("todo", "정리 안 한 것"), ("done", "정리한 것"), ("issue", "이슈가 된 것"), ("fail", "못 옮긴 것"))
PICKING = ("todo", "done")      # 일감을 고르는 보기 — 폰에서도 체크 칸이 늘 선다
ONLY_RE = re.compile(r"[0-9a-f]{12,32}")
TYPES = {".ogg": "audio/ogg", ".m4a": "audio/mp4", ".mp3": "audio/mpeg", ".wav": "audio/wav"}
# 지운 소리가 브라우저 캐시에서 다시 들리지 않게 남기지 않는다
SOUND_HEAD = (("X-Content-Type-Options", "nosniff"), ("Cache-Control", "no-store"))
CSS = meetings._web("thoughts.css")
JS = meetings._web("thoughts.js")
# 폰 ＋ 「이 화면」 — 폰 위쪽에 누르는 것을 더 두지 않는다. 목록이 있을 때만 선다
ACTS = (("pick", "여러 개 고르기", "check", "pick"), ("todo", "정리 안 한 것", "sticky_note_2", PATH + "?view=todo"),
        ("done", "정리한 것", "stacks", PATH + "?view=done"), ui.FIND_ACT)
_day, _hm, _when, _mark = thoughts_work.day, thoughts_work.hm, thoughts_work.when, thoughts_work.mark
_now = time.time


def _href(view="", q="", page=1, **more):
    """이 화면의 주소(접두 없이). 기본값은 싣지 않는다. 필터 글의 꼴은 `web/filterbox.js` `enc` 와 같다(공백은 `%20`)."""
    args = {"view": view, "q": q, "page": page if page > 1 else "", **more}
    qs = "&".join(f"{k}={urllib.parse.quote(str(v), safe='').replace('~', '%7E')}" for k, v in args.items() if v)
    return PATH + (f"?{qs}" if qs else "")


# ── 길이의 말 ────────────────────────────────────────────────────────


def _long(secs):
    m, s = divmod(secs, 60)
    return f"{s}초" if not m else f"{m}분" + (f" {s}초" if s else "")


# ── 한 건의 지금 ────────────────────────────────────────────────────────────


_WHY = {"tool": "글로 바꾸는 도구가 이 PC 에 없다", "stopped": "「녹음 받기」가 꺼져 있다", "empty": "말소리가 없다",
        "repeat": f"{apprec.TRY_MAX}번 해도 안 됐다"}


def _waiting(rec, why_not):
    """아직 글이 아닌 녹음 → 목록의 한 건. 도구가 없거나 꺼져 있으면 「다시 옮기기」를 안 둔다 — 한 번 고쳐 다 풀리는 일이다."""
    got = recdoor.item(rec, why_not)
    failed, sound = got["state"] == "failed", apprec.audio_path(rec) if rec["state"] != "receiving" else None
    if failed:
        word = "글로 못 옮김" + (f" — {_WHY[got['why']]}" if got["why"] in _WHY else "")
    else:
        word = {"receiving": f"받는 중 {rec['got'] * 100 // rec['size']}%", "queued": "차례를 기다린다"}.get(got["state"], "글로 옮기는 중")
    return {"id": rec["id"], "at": thoughts.at_secs(rec), "secs": thoughts.ogg_secs(sound) if sound else None, "arrived": int(rec["created"]),
            "kind": "failed" if failed else "wait", "word": word, "again": bool(rec["state"] == "failed" and not why_not and sound),
            "sound": bool(sound), "getting": rec["state"] == "receiving", "text": "", "memos": [], "new": False, "tidied": False}


def _collect(seen, states=None):
    """(모든 건, 글로 못 옮기는 까닭). 받은 자리를 먼저 읽는다 — 거꾸로면 그 사이 글이 된 것이 어느 쪽에도 없다. `states` 는 화면이 함께 쓰는
    메모 상태다(`thoughts_work.States`)."""
    recs = [r for r in apprec.all_recs() if r["kind"] == apprec.QUICK and r["state"] != "done"]
    why_not, states, out = recdoor.can()["why"], states or thoughts_work.States(), []
    for i in thoughts.all_items():
        ms = [m for m in (states.get(m["mid"]) for m in reversed(i["memos"])) if m]        # 지운 메모는 없는 것이다
        out.append({"id": i["id"], "at": i["at"], "secs": i["secs"], "arrived": i["arrived"], "kind": "text", "word": "", "again": False,
                    "sound": True, "getting": False, "text": i["text"], "memos": ms, "new": i["made"] > seen,
                    "tidied": any(m["state"] == "done" for m in ms)})
    have = {i["id"] for i in out}
    out += [_waiting(r, why_not) for r in recs if r["id"] not in have]
    return sorted(out, key=lambda i: (i["at"], i["id"]), reverse=True), why_not


def _in_view(item, view):
    return not view or (item["kind"] == "failed" if view == "fail" else item["kind"] == "text" and not item["tidied"] and not item["off"])


def _hit(item, words, now):
    hay = " ".join((item["text"], thoughts_work.day_words(item["at"], now), *(m["title"] for m in item["memos"]))).lower()
    return all(w in hay for w in words)


# ── 행 ──────────────────────────────────────────────────────────────────────


def _memo_lines(ms, words, now, issues, view, token, states):
    """정리한 메모와 그 뒤의 이슈 번호 — 접힌 행에는 메모의 첫 줄(과 그 단추)과 「외 n」만 보이고, 펼치면 모두 보인다. 가장 최근이 앞이고 도는
    것이 있으면 그것이 먼저다. 못 쓴 줄의 단추는 `ms` 의 맨 앞(그 녹음의 가장 최근 메모)에만 선다."""
    newest = ms[0]["mid"] if ms else ""
    ms = sorted(ms, key=lambda m: m["state"] != "run")
    lines = [x for m in ms for x in (thoughts_work.memo_line(m, words, now),
                                     "" if m["state"] == "fail" and m["mid"] != newest else thoughts_work.memo_acts(m, view, token, states))
             if x]
    if len(ms) > 1:
        lines.insert(1, f'<span class="th-x">외 {len(ms) - 1}</span>')
    if issues:
        lines.append(f'<span class="th-iss">{ui.icon("chevron_right") if lines else ""}{"".join(map(thoughts_work.tag, issues))}</span>')
    return f'<div class="th-ms">{"".join(lines)}</div>' if lines else ""


def _may_off(item):
    """「일 아님」을 둘 자리인가 — 「정리 안 한 것」에 서 있고 정리하는 중도 이슈가 된 것도 아닌 글이다. 여럿을 고른 「일 아님」도 이 잣대다(`_off`)."""
    return _in_view(item, "todo") and not item["issues"] and all(m["state"] != "run" for m in item["memos"])


def _ready(item, view, states):
    """행 끝의 「이슈로」가 담을 것 `(mid, [uid, …])` — 가장 최근 메모가 다 된 이슈 글이고 남은 주제가 있을 때만."""
    m = item["memos"][0] if item["memos"] else None
    if not (view and m and m["one"] and m["state"] == "done"):
        return None
    left = thoughts_work.free(view, states, m["mid"], went.of_memo(m["mid"]))
    return (m["mid"], left) if left else None


def _path(item, act):
    return f"{PATH}/{item['id']}/{act}"


def _form(item, act, inner, token, back, attrs=""):
    return (f'<form action="{ui.addr(_path(item, act))}" method="post"{attrs}>{ui.hidden("token", token)}'
            + "".join(ui.hidden(k, v) for k, v in back if v) + inner + "</form>")


def _end(item, name, token, back):
    """행 끝 — 「다시 옮기기」나 다 된 이슈 글의 「이슈로」(`_ready`), 그리고 ⋯ 메뉴."""
    again = _form(item, "again", '<button type="submit" class="th-lk" data-do="again">다시 옮기기</button>', token, back,
                  ' class="th-again"') if item["again"] else ""
    ready = item.get("ready")
    go = (f'<button type="button" class="th-lk" data-do="issue" data-ids="{",".join(ready[1])}" data-mid="{ready[0]}">이슈로</button>'
          if ready else "")
    copy = f'<button type="button" class="mi" data-do="issue">{ui.icon("add_task")}이슈로</button>' if item["can_off"] else ""
    # 「고르기」는 폰에만 보인다 — 데스크톱에는 체크 칸이 늘 있다
    copy += (f'<button type="button" class="mi th-ph" data-do="pick">{ui.icon("check")}고르기</button>') if not item["getting"] else ""
    copy += f'<button type="button" class="mi" data-do="copy">{ui.icon("content_copy")}글 복사</button>' if item["kind"] == "text" else ""
    copy += f'<button type="button" class="mi" data-do="off">{ui.icon("inventory_2")}일 아님</button>' if item["can_off"] else ""
    if item["getting"]:
        drop = '<p class="th-no">다 받은 뒤에 지울 수 있다</p>'
    else:
        ask = f"{name} 녹음을 지울까요?\n글과 소리를 함께 지운다. 되돌릴 수 없다." + (" 이미 정리한 메모는 남는다." if item["memos"] else "")
        ask += f" 이미 만든 이슈 {', '.join('#' + str(i['id']) for i in item['issues'])} 는 남는다." if item["issues"] else ""
        drop = _form(item, "delete", f'<button type="submit" class="mi danger" data-do="del">{ui.icon("delete")}지우기</button>', token, back,
                     f' id="del-{item["id"]}" data-ask="{ui.esc(ask)}" onsubmit="return confirm(this.dataset.ask)"')
    return (f'<div class="th-en">{again}{go}<details class="rowmenu th-mn"><summary aria-label="더 보기"{ui.tip("더 보기")}>{ui.icon("more_horiz")}</summary>'
            f'<div class="rmenu">{copy}{drop}</div></details></div>')


def _row(item, words, now, token, back, opened, view, states):
    full = f'{_day(item["at"], now)[1]} {_hm(item["at"])}'
    text = item["kind"] == "text"
    if text:
        body = f'<p class="th-tx">{_mark(item["text"], words)}</p>'
    else:
        failed = item["kind"] == "failed"
        body = (f'<p class="th-tx st{" bad" if failed else ""}">{ui.icon("warning_amber" if failed else "hourglass_top")}'
                f'<span>{ui.esc(item["word"])}</span></p>')
    can = not item["getting"]             # 글이 안 된 것도 고른다 — 지우기만 되고 「정리」에서는 빠진다(이슈 #20838)
    if item["sound"]:
        copy = (f'<button type="button" class="th-ib" data-do="copy" aria-label="글 복사"{ui.tip("글 복사")}>{ui.icon("content_copy")}</button>'
                if text else "")
        play = (f'<audio controls preload="none" src="{ui.addr(_path(item, "audio"))}" aria-label="{full} 녹음 소리"></audio>{copy}')
    else:
        play = f'<span class="th-no">{"다 받으면 여기서 들을 수 있다" if item["getting"] else "소리가 없다"}</span>'
    if item["can_off"]:
        play += ('<button type="button" class="th-lk" data-do="issue">이슈로</button>'
                 '<button type="button" class="th-lk" data-do="off">일 아님</button>')
    if can:                               # 펼치면 바로 보이는 지우기(이슈 #20838) — ⋯ 의 폼을 함께 써 묻는 글이 하나다
        play += f'<button type="submit" form="del-{item["id"]}" class="th-lk th-rm" data-do="drop">지우기</button>'
    off = "" if can else ' title="다 받은 뒤에 고를 수 있다"'
    late = item["arrived"] - item["at"] - (item["secs"] or 0) > LATE_S
    made = f' data-made="{",".join(str(i["id"]) for i in item["issues"])}"' if item["issues"] else ""
    aside = (f'<div class="th-off">{ui.icon("inventory_2")}<span>일 아님</span>{thoughts_work.BACK}</div>') if item["off"] else ""
    return (f'<article class="th-it{" tidied" if item["tidied"] or item["off"] else ""}" id="{item["id"]}" data-rid="{item["id"]}" data-kind="{item["kind"]}" '
            f'data-pick="{int(can)}" data-at="{item["at"]}" data-when="{_when(item["at"], now)}"{made} data-nav-item tabindex="-1">'
            f'<label class="th-pk{"" if can else " off"}"{off}><input type="checkbox" name="pick" value="{item["id"]}" tabindex="-1" '
            f'aria-label="{_hm(item["at"])} 고르기"{"" if can else " disabled"}></label>'
            f'<div class="th-tm"><b>{_hm(item["at"])}</b>{"<span class=th-new>새로</span>" if item["new"] else ""}'
            + (f'<span class="ln">{_long(item["secs"])}</span>' if item["secs"] is not None else "")
            + (f'<span class="ln">{_when(item["arrived"], item["at"])} 도착</span>' if late else "")
            + f'</div><details class="th-op"{" open" if opened else ""} data-keep-tab="{item["id"]}"><summary aria-label="{full} 녹음"></summary><div class="th-pl">{play}</div></details>'
            f'<div class="th-bd">{body}{_memo_lines(item["memos"], words, now, item["issues"], view, token, states)}{aside}</div>'
            f'{_end(item, full, token, back)}</article>')


# ── 목록 밖 ─────────────────────────────────────────────────────────────────


def _note(why_not):
    if why_not == "tool":
        cmd = recdoor.install_cmd()
        say = ('<p><b>글로 바꾸는 도구가 이 PC 에 없다.</b> 녹음은 받아 두었고, 깔면 밀린 것부터 저절로 글이 된다. 디스크 5GB 쯤 든다. '
               '관제소가 도는 PC 의 터미널에서 이 명령을 친다.</p>'
               f'<div class="th-cmd"><code>{ui.esc(cmd)}</code>'
               f'<button type="button" class="btn sm ghost" data-copy="{ui.esc(cmd)}">명령 복사</button></div>')
    elif why_not == "stopped":
        say = ('<p><b>「녹음 받기」가 꺼져 있다.</b> 새로 온 녹음이 글이 되지 않고 기다린다. '
               f'<a href="{ui.addr("/batch")}">배치 화면에서 켜기</a></p>')
    else:
        return ""
    return f'<div class="th-note">{ui.icon("warning_amber")}<div>{say}</div></div>'


def _lost(book):
    return "" if book else f'<div class="th-note th-lost">{ui.icon("warning_amber")}<div><p>{thoughts_work.BROKEN}</p></div></div>'


def _failed(n, view, q):
    """못 옮긴 녹음의 한 줄 — 이 흐름의 단계가 아니라 고장이라 보기 칸에 안 세우고, 있을 때만 「모두」 위에 선다."""
    if view == "fail":
        return f'<p class="th-fl"><span>글로 못 옮긴 녹음만 보인다</span><a class="th-lk" href="{ui.esc(ui.addr(_href("", q)))}">모두 보기</a></p>'
    if view or not n:
        return ""
    return (f'<p class="th-fl">{ui.icon("warning_amber")}<span>글로 못 옮긴 녹음 {n:,}건</span>'
            f'<a class="th-lk" href="{ui.esc(ui.addr(_href("fail", q)))}">그것만 보기</a></p>')


def _blank(ic, say, act="", more="", role=""):
    more = f"<p>{more}</p>" if more else ""
    return f'<div class="th-blank"{role}>{ui.icon(ic)}<p><b>{say}</b></p>{more}{act}</div>'


def _go(href, label, cls="ghost"):
    return f'<a class="btn sm {cls}" href="{ui.esc(ui.addr(href))}">{label}</a>'


def _refill(name):
    """그 계정의 이번 주 한도가 채워지는 때(초). 모르면 None."""
    row = next((r for r in (acctroom.rows() or {}).get("rows", ()) if r["name"] == name), None)
    try:
        return datetime.datetime.fromisoformat(row["resets_at"]).timestamp() if row else None
    except (TypeError, ValueError):
        return None


def who_html(reader, now):
    """누가 읽나 — 고른 것 줄의 가운데 칸. 「정리」가 거절된 답에도 같은 글이 실린다. `data-th-if` 는 읽는 이 이름 앞의 「묶어 정리하면」
    자리이고, 갈래가 무엇이든 있다(스크립트가 채운다)."""
    slot = "<span data-th-if hidden></span>"
    said = lambda what: f'{ui.icon("person")}<span>{slot}<b>{ui.esc(reader["name"])}</b> {what}이 읽는다</span>'  # noqa: E731
    if reader["kind"] == "model":
        return said("모델")
    swap = f'<a href="{ui.addr("/infra/claude")}">계정 바꾸기</a>'
    if reader["kind"] == "none":
        return f'{ui.icon("person")}<span>{slot}글을 읽을 계정을 모른다</span>{swap}'
    used = ""
    if reader["used"] is not None:
        full = _refill(reader["name"]) if reader["tight"] else None
        used = (f'<span class="th-used{" w" if reader["tight"] else ""}"><span class="th-wk">이번 주 </span>{reader["used"]:g}% 씀'
                + (f" · {_when(full, now)}에 채워진다" if full else "") + "</span>")
    return f'{said("계정")}{used}{swap}'


def bar_html(reader, now, token):
    """고른 것 줄. 고르기는 스크립트가 해서 숨은 채 나간다. 무엇을 골랐나에 따라 서고 꺼지는 단추도 스크립트가 고른다. 「이슈로」만 채운 단추다. 안 보이는 단추 둘은 다른 자리가 대신 누른다 — ＋ 의 「여러 개
    고르기」와 폰의 당겨서 다시 읽기(`data-ptr-press` — 화면을 새로 싣지 않아 펼친 것과 듣던 소리가 남는다)."""
    return ('<div class="th-bar" data-th-bar data-wd-foot role="region" aria-label="고른 것" hidden><div class="th-err" data-th-err role="alert" hidden></div>'
            '<button type="button" class="btn sm ghost th-redo" data-do="redo" hidden></button>'
            f'{ui.hidden("token", token)}<button type="button" data-pact="pick" data-do="mode" hidden>여러 개 고르기</button>'
            '<button type="button" data-ptr-press data-do="reload" hidden>다시 읽기</button>'
            '<div class="th-cnt" data-th-cnt aria-live="polite"><b>녹음을 고른다</b><span>행을 누르면 골라진다</span></div>'
            f'<div class="th-who" data-th-who>{who_html(reader, now)}</div>'
            '<div class="th-who th-say" data-th-say hidden></div>'
            '<button type="button" class="btn sm ghost th-stop" data-do="stop">그만</button>'
            '<button type="button" class="btn sm danger th-del" data-do="wipe" disabled>지우기</button>'
            '<button type="button" class="btn sm ghost th-aside" data-do="offall" hidden>일 아님</button>'
            '<button type="button" class="btn sm ghost th-go" data-do="go" disabled>정리</button>'
            '<button type="button" class="btn sm th-go" data-do="issueall" disabled>이슈로</button></div>')


def _sets():
    """뿌리에 싣는 설정 둘 — 「녹음에서 이슈로」가 글을 쓰나, 다 되면 창을 여나."""
    text, opened = tidy.settings("thoughts.issue_text", "thoughts.issue_open")
    return f' data-text="{text}" data-open="{opened}"'


def assets():
    """(꼴, 스크립트) — 행이 서는 화면이 싣는다. 행 메뉴와 필터 칸, 길게 누르기 엔진이 먼저다(`thoughts.js` 는 서자마자 쓴다)."""
    scripts = "".join(f"<script>{js}</script>" for js in (ui.ROWMENU_JS, ui.FILTERBOX_JS))
    return f"<style>{CSS}</style>", scripts + f'<script src="{ui.addr(ui.SWIPE_JS_URL)}"></script><script>{JS}</script>'


def memo_part(mid, meta, view, token):
    """메모 상세의 `#th`(이슈 #20856) — 「정리한 것」과 같은 행과 고른 것 줄이고, 행이 안 되는 글은 위아래에 그대로 선다. 단위가 없으면 빈 글.
    `frag=1` 로 다시 받는 것도 이 조각이다."""
    units = went.of_memo(mid)
    if not units:
        return ""
    now, reader = _now(), tidy.reader()
    above, below = memounits.rest(memos.read_text(mid, "notes.md"))
    # 카드 제목과 같은 `# ` 한 줄뿐이면 제목이 두 번 선다 — 안 그린다
    if above.startswith("# ") and "\n" not in above and above[2:].strip() == went._memo_title(mid, meta).strip():
        above = ""
    head, tail = (f'<div class="card">{md_html(t)}</div>' if t else "" for t in (above, below))
    return (f'<div class="th cb" id="th" data-th data-now="{int(now)}" data-view="" data-q="" data-page="1" data-total="{len(units)}" data-reader="{ui.esc(reader["key"])}"{_sets()} '
            f'data-keep="memo-{mid}"' + ("" if view else ' data-broken="1"') + f'>{head}{_lost(view)}'
            f'<div class="th-list" data-th-list data-fresh-ignore>{thoughts_work.detail(mid, meta, units, view, now)}</div>'
            f'{tail}{bar_html(reader, now, token)}</div>')


# ── 화면 ────────────────────────────────────────────────────────────────────


def _picked(items, only):
    """`only=`(id 앞자리들)에 걸리는 것만 — 세션이 지우기를 청한 카드의 「볼 것」이 이 보기로 온다(이슈 #20838)."""
    return [i for i in items if i["id"].startswith(only)]


def _only_note(n, only):
    lost = len(only) - n
    return (f'<div class="th-only"><span>고른 녹음 <b>{n:,}건</b>만 보인다' + (f" · {lost:,}건은 이미 없다" if lost > 0 else "")
            + f'</span>{_go(PATH, "모두 보기")}</div>')


_NONE = {"todo": ("sticky_note_2", "쌓인 것을 모두 정리했다", ""), "fail": ("sticky_note_2", "못 옮긴 것이 없다", ""), "": ("lightbulb", "쌓인 녹음이 없다", "")}


def _nothing(view, q, memos_, book):
    """보기가 비었을 때 — 까닭과 다음 걸음."""
    what = {"done": "정리한 것을", "issue": "이슈를"}.get(view, "녹음을")
    if q:
        return _blank("filter_list_off", f"「{ui.esc(q)}」이 든 {what} 못 찾았다", _go(_href(view), "필터 지우기"))
    if view == "done":
        if memos_:
            return _blank("sticky_note_2", "정리한 것이 모두 갈 곳을 찾았다", _go(_href("todo"), "정리 안 한 것 보기"), "이슈가 되었거나 「일 아님」이다.")
        return _blank("sticky_note_2", "아직 정리한 것이 없다", _go(_href("todo"), "정리 안 한 것 보기"), "녹음을 골라 「정리」를 누르면 주제로 나뉘어 여기에 선다.")
    if view == "issue":
        if book is None:
            return _blank("warning_amber", "이슈가 된 것을 보일 수 없다", _go(_href("done"), "정리한 것 보기"))
        return _blank("add_task", "아직 이슈로 만든 것이 없다", _go(_href("done"), "정리한 것 보기"), "정리한 것에서 「이슈로」를 누르면 여기에 번호가 선다.")
    ic, say, more = _NONE[view]
    return _blank(ic, say, _go(PATH, "모두 보기") if view else "", more)


def _rec_rows(vis, shown, words, now, token, back, at, last, view, states):
    """날짜로 묶은 녹음 행."""
    out, day = [], None
    for i in shown:
        names = _day(i["at"], now)
        if names != day:
            ids = [thoughts_work.pick(x["id"], _when(x["at"], now), x["at"], int(x["kind"] == "text"), x["issues"]) for x in vis
                   if not x["getting"] and _day(x["at"], now) == names]
            out.append(f'<div class="th-day"><label class="th-pk{"" if ids else " off"}"><span>모두</span><input type="checkbox" data-th-day tabindex="-1" '
                       f"data-ids='{json.dumps(ids, ensure_ascii=False)}' aria-label=\"{names[1]} 모두 고르기\"{'' if ids else ' disabled'}></label>"
                       f'<h2>{names[0] or names[1]}</h2>' + (f"<span>{names[1]}</span>" if names[0] else "")
                       + (f'<span class="r">{last}</span>' if day is None else "") + "</div>")
            day = names
        out.append(_row(i, words, now, token, back, i["id"] == at, view, states))
    return "".join(out)


def _make(mid, book, states):
    """`?make=` 의 메모가 다 됐으면 창에 채울 주제의 uid 들 — 남은 것, 하나도 안 남았으면 이미 이슈가 된 것(창이 간 번호를 말한다)."""
    units = [u for u in went.of_memo(mid) if u.kind != "todo"] if book else []
    return thoughts_work.free(book, states, mid, units) or [memounits.uid(mid, u.key) for u in units
                                                           if (book.of(mid, u) or {}).get("act") == "issue"]


def _body(token, view, q, page, at, seen, stay, only=(), make=""):
    now, states = _now(), thoughts_work.States()
    root = lambda attrs, inner: (f'<div class="th{" cb" if view in PICKING else ""}" id="th" data-th data-now="{int(now)}"{attrs}>{inner}</div>')  # noqa: E731
    try:
        items, why_not = _collect(seen, states)
    except OSError as e:
        return root("", '<div class="th-list">' + _blank("warning_amber", f"쌓인 녹음을 못 읽었다 · {type(e).__name__}", _go(
            _href(view, q, page), "다시 읽기", ""), "녹음과 글은 그대로 있다. 이 화면이 읽지 못한 것이다.", ' role="alert"') + "</div>")
    book = thoughts_work.book()
    memos_, made = thoughts_work.tidied(book, states), book.made() if book else []
    runs = thoughts_work.runs(states, book)
    if not items and not memos_ and not made and not runs:
        return root(' data-empty="1"', _note(why_not) + '<div class="th-list">' + _blank(
            "lightbulb", "폰에서 「바로 녹음」으로 말하면 여기에 글로 쌓인다", _go("/settings#sec-app", "폰 앱 잇기", ""),
            "폰에 앱이 없으면 먼저 잇는다. 이은 폰이면 녹음한 뒤 이 화면이 저절로 채워진다.") + "</div>")
    if only:
        items, view, q, at = _picked(items, only), "", "", ""
        if not items:
            return root(' data-empty="1"', '<div class="th-list">' + _blank("check", "이 녹음은 이미 지웠다", _go(PATH, "모두 보기")) + "</div>")
    issues = thoughts_work.made_of(made)
    for i in items:
        i.update(off=bool(book) and book.off(i["id"]), issues=issues.get(i["id"], []))
        # 메모째 이슈가 됐으면 글이 아직 안 왔어도 정리된 것이다 — 그 이슈를 지우면 돌아온다
        i["tidied"] = i["tidied"] or bool(book) and any(book.whole(m["mid"]) for m in i["memos"])
        i["can_off"] = bool(book) and _may_off(i)
    n = {v: sum(_in_view(i, v) for i in items) for v in ("todo", "fail")}
    if view == "fail" and not n["fail"] and not stay:
        view = ""
    if at in {i["id"] for i in items}:          # 다른 쪽에 있는 녹음으로 온 링크 — 보기와 필터를 풀고 그 쪽을 연다
        view, q, page = "", "", next(k for k, i in enumerate(items) if i["id"] == at) // PAGE_SIZE + 1
    words = q.lower().split()
    came = max((i["arrived"] for i in items), default=None)
    last = f"마지막 도착 {_day(came, now)[0] or _day(came, now)[1]} {_hm(came)}" if came is not None else ""
    if view == "done":
        span, rows = thoughts_work.done_list(memos_, book, words, now, page, PAGE_SIZE, stay)
        if span["n"] == 1:
            rows = thoughts_work.run_group(runs, words, book, now, token, states) + rows
    elif view == "issue":
        span, rows = thoughts_work.issue_list(made, words, now, page, PAGE_SIZE, stay)
    else:
        vis = [i for i in items if (_in_view(i, view) or i["id"] in stay) and _hit(i, words, now)]
        span = ui.page_span(len(vis), page, PAGE_SIZE)
        # 새 녹음에 밀려 다음 쪽으로 넘어간 것도 화면에 있던 것이면 남긴다 — 읽거나 듣던 것이 사라지지 않는다
        shown = vis[span["start"]:span["end"]] + [i for i in vis[span["end"]:] if i["id"] in stay]
        for i in shown:                 # 메모의 주제를 읽는다 — 보이는 행만 잰다
            i["ready"] = _ready(i, book, states)
        back = ("view", view), ("q", q), ("page", span["n"] if span["n"] > 1 else "")
        rows = _rec_rows(vis, shown, words, now, token, back, at, last, book, states)
    page = span["n"]
    many = {"todo": f" {n['todo']:,}", "done": f" {sum(len(m.left()) for m in memos_):,}" if book else "", "issue": f" {len(made):,}" if book else ""}
    segs = [(_href(v, q), name + many.get(v, ""), v == ("" if view == "fail" else view), f'data-keepq data-view="{v}"') for v, name in VIEWS if v != "fail"]
    bar = (f'<div class="wf-bar th-tools">{ui.view_bar(segs)}'
           f'<form class="fbox-line" data-wf-fold="{"open" if q else "closed"}" action="{ui.addr(PATH)}" method="get">'
           + (ui.hidden("view", view) if view else "")
           + ui.filter_box("말한 내용·날짜", "녹음", q=q, name="find", pact=True, fold="open" if q else "closed")
           + f'</form><span class="th-last">{last}</span></div>' + _failed(n["fail"], view, q))
    if only:
        bar = _only_note(len(items), only)
    reader = tidy.reader()
    pages = ui.pager(span, lambda k: ui.esc(_href(view, q, k)), label=TITLE, empty="") if span["pages"] > 1 else ""
    asked = (' data-only="' + ",".join(only) + '"' if only else "") + ("" if book else ' data-broken="1"') + _sets()
    if make and (ids := _make(make, book, states)):
        asked += f' data-make="{",".join(ids)}"'
    return root(f' data-view="{view}" data-q="{ui.esc(q)}" data-page="{page}"{asked} data-total="{span["total"]}" data-seen="{seen}" data-reader="{ui.esc(reader["key"])}"',
                f'{_note(why_not)}{_lost(book)}{bar}<div class="th-list" data-th-list data-fresh-ignore>{rows or _nothing(view, q, memos_, book)}</div>'
                f'{pages}{bar_html(reader, now, token)}')


def _num(value):
    return int(value) if value.isascii() and value.isdigit() and len(value) <= 12 else None


def page(path, q, token=""):
    """GET /thoughts?view=&q=&page=. `only`(id 앞 12자리들)는 그 녹음만 보인다. `at` 은 그 녹음이 든 쪽을 펼쳐 열고, `frag=1` 은 껍데기 없는 몸통이다.
    `make`(메모)는 이슈 글 알림이 여는 주소다 — 「정리한 것」을 보이고 창에 채울 uid 를 뿌리의 `data-make` 에 싣는다. 조각을 다시 받는 화면은 연
    때의 기준을 `seen`(「새로」)과 `stay`(보기에 안 맞게 됐거나 다음 쪽으로 밀렸어도 남길 rid, 쉼표로 잇는다)로 되돌려 준다."""
    ask = {k: (v or [""])[0].strip() for k, v in q.items()}
    view = ask.get("view", "") if ask.get("view") in dict(VIEWS) else ""
    if "find" in ask:           # 스크립트 없이 보낸 필터 폼. 칸 이름이 `q` 면 키 `/` 가 이 칸을 통합 검색으로 안다(web/keys.js)
        return 302, b"", "text/plain", (("Location", _href(view, ask["find"])),)
    make = ask.get("make", "")
    if make:
        view = "done"
    seen = _num(ask.get("seen", ""))
    only = tuple(dict.fromkeys(w for w in ask.get("only", "").split(",") if ONLY_RE.fullmatch(w)))
    body = _body(token, view, ask.get("q", ""), _num(ask.get("page", "")) or 1, ask.get("at", ""),
                 thoughts.seen_at() if seen is None else seen, frozenset(ask.get("stay", "").split(",")) - {""}, only, make)
    if ask.get("frag"):
        return 200, body, None
    style, scripts = assets()
    return 200, ui.page(TITLE, style + body + scripts, active=PATH,
                        acts=() if "data-th-list" not in body else ACTS[:1] if only else ACTS[1:] if view == "issue" else ACTS), None      # 이슈 행은 못 고른다


def sound(path, q, token=""):
    """GET /thoughts/<rid>/audio — 소리. 콘솔이 `Range` 를 본다. 글이 되기 전의 것도 다 받았으면 들린다."""
    rid, _, tail = path[len(PATH) + 1:].partition("/")
    file = None
    if tail == "audio" and thoughts.ID_RE.fullmatch(rid):
        file = thoughts.audio_file(rid)
        if file is None:
            rec = apprec.load(rid)
            if rec is not None and rec["kind"] == apprec.QUICK and rec["state"] != "receiving":
                file = apprec.audio_path(rec)
    if file is None:
        return 404, ui.not_found_page(path), None
    return 200, pathlib.Path(file), TYPES[os.path.splitext(file)[1]], SOUND_HEAD


def _json(code, obj):
    return code, json.dumps(obj, ensure_ascii=False), "application/json"


def _start(form, one):
    """`tidy.start` 를 부른 답 — 됐으면 `{"mid"}`, 거절이면 409 `{"error", "message", …}`."""
    who, once = ((form.get(key) or [""])[0] for key in ("who", "once"))
    try:
        return _json(200, {"mid": tidy.start(form.get("pick", []), who, once, one=one)})
    except tidy.NoTidy as e:
        more = {"who_html": who_html(e.extra["reader"], _now())} if "reader" in e.extra else {}
        return _json(409, {"error": e.word, "message": e.message, **e.extra, **more})


def post_tidy(path, form, token=""):
    """POST /thoughts/tidy — `pick`(여럿)·`who`(화면의 `data-reader`)·`once`. 답은 `_start`."""
    return _start(form, False)


def post_issue(path, form, token=""):
    """POST /thoughts/issue — 고른 것을 이슈 글 하나로 쓰는 세션을 띄운다(이슈 #20856). 폼과 답은 `post_tidy` 와 같다."""
    return _start(form, True)


_BY_HAND = ("지우지 않았다 — 이 단추는 사람이 화면에서 누른다. 세션은 issue-ask <이슈> --approve thoughts --ids <id,id> 로 승인을 청하고 "
            "watchdog thoughts --delete <이슈>.<순번> 으로 지운다")


def post_delete(path, form, token=""):
    """POST /thoughts/delete — 고른 녹음(`pick` 여럿)의 글과 소리를 지운다(이슈 #20838). `{"done": [없어진 것], "left": [못 지운 것]}`.
    사람의 화면만 부른다 — 세션이 `bin/console post` 로 치면 승인 카드를 건너뛴다.
    이미 없는 것도 `done` 이다 — 답을 못 받고 다시 눌러도 같은 답이다. 받는 중인 것은 지우면 폰이 이어 보낼 자리가 없어 남긴다."""
    if not tracker.by_hand_now():
        return _json(403, {"message": _BY_HAND})
    done, left, inbox = [], [], recdoor.inbox_dir()
    for rid in dict.fromkeys(form.get("pick", [])):
        try:
            rec = apprec.load(rid) if thoughts.load_meta(rid) is None else None      # 글이 됐으면 받은 자리의 표시는 안 본다
            if rec is not None and (rec["kind"] != apprec.QUICK or rec["state"] == "receiving"):
                left.append(rid)
                continue
            thoughts.delete(rid, inbox)
            done.append(rid)
        except OSError:
            left.append(rid)
    return _json(200 if done or left else 409, {"done": done, "left": left} if done or left else {"message": "고른 녹음이 없다"})


def _recorded(rid):
    """글이 된 녹음이거나 아직 글이 아닌 바로 녹음인가."""
    with contextlib.suppress(OSError):
        if thoughts.load_meta(rid) is not None:
            return True
    rec = apprec.load(rid)
    return rec is not None and rec["kind"] == apprec.QUICK


def _found(ids):
    """고른 것 가운데 있는 것 `[(id, 주제면 `went.find` 의 것 · 녹음이면 None)]`."""
    out = []
    for i in dict.fromkeys(ids):
        if memounits.split_uid(i):
            got = went.find(i)
            if got:
                out.append((i, got))
        elif thoughts.ID_RE.fullmatch(i) and _recorded(i):
            out.append((i, None))
    return out


def _mark_went(form, change):
    """고른 것을 찾아 `change(view, 찾은 것)` 으로 고치고 `{"done": [그 상태가 된 id]}` 를 답한다."""
    found = _found(form.get("pick", []))
    if not found:
        return _json(409, {"message": "고른 것이 없다"})
    try:
        conn = tracker.connect()
        try:
            view = went.view(conn)
        finally:
            conn.close()
        return _json(200, {"done": change(view, found)})
    except (went.Broken, sqlite3.Error, OSError):
        return _json(409, {"message": "기록을 읽지 못해 바꾸지 않았다"})


def _act(view, got):
    """그 주제가 간 곳(`issue`·`into`·`off`), 안 갔으면 빈 글."""
    mid, _meta, unit = got
    return (view.of(mid, unit) or {}).get("act", "")


def _off(view, found):
    done, new = [], []
    recs = {r["id"]: r for r in _collect(0)[0]} if any(got is None for _i, got in found) else {}
    for i, got in found:
        if got is None:
            if not view.off(i):
                if i not in recs or not _may_off({**recs[i], "off": False, "issues": view.issues_of(i)}):
                    continue
                new.append({"rid": i, "act": "off"})
        else:
            act = _act(view, got)
            if act in ("issue", "into"):
                continue
            if act != "off":
                new.append(went.row(*got, "off"))
        done.append(i)
    if new:
        went.add(new)
    return done


def _on(view, found):
    back = [(i, got) for i, got in found if got is None or _act(view, got) != "issue"]
    went.undo([i for i, got in back if got], [i for i, got in back if got is None])
    return [i for i, _got in back]


def post_off(path, form, token=""):
    """POST /thoughts/off — 고른 주제와 녹음(`pick` 여럿)을 「일 아님」으로 적는다. 이미 이슈가 됐거나 「묶어 정리함」인 것은
    건너뛴다 — 새 메모로 가는 이음이 남는다. 녹음은 행에 그 단추가 서는 것만 적는다(`_may_off`). 다시 눌러도 같은 답이다."""
    return _mark_went(form, _off)


def post_back(path, form, token=""):
    """POST /thoughts/back — 「일 아님」과 「묶어 정리함」을 되돌린다. 이슈 줄은 그대로다."""
    return _mark_went(form, _on)


def post_seen(path, form, token=""):
    """POST /thoughts/seen — 화면이 보일 때 스크립트가 부른다. GET 은 미리 짓기도 불러 적지 않는다. `at` 은 화면을 그린 때(`data-now`)
    다 — 그 뒤에 온 글은 아직 못 봤다."""
    now, at = int(_now()), _num((form.get("at") or [""])[0])
    thoughts.mark_seen(now if at is None else min(at, now))
    return _json(200, {"seen": thoughts.seen_at()})


def _back(form, stay=""):
    view, q, page_ = ((form.get(k) or [""])[0] for k in ("view", "q", "page"))
    return _href(view if view in dict(VIEWS) else "", q, _num(page_) or 1, stay=stay)


def handle_again(rid, form):
    """POST /thoughts/<rid>/again — 못 옮긴 것을 처음부터 다시 줄 세우고 보던 자리로 돌아간다. 그새 지운 것이면 목록일 뿐이다."""
    rec = apprec.load(rid)
    if rec is None or rec["kind"] != apprec.QUICK:
        return 302, "", _back(form)
    recdoor.handle_again(rid)
    return 302, "", _back(form, rid)


def handle_delete(rid, form):
    """POST /thoughts/<rid>/delete — 글과 소리를 지운다. 바로 녹음이 아니면 아무것도 안 한다. 사람의 화면만 부른다(`post_delete`)."""
    if not tracker.by_hand_now():
        return 403, _BY_HAND, ""
    thoughts.delete(rid, recdoor.inbox_dir())
    return 302, "", _back(form)
