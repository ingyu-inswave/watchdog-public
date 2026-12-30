"""「아이디어」 화면(`/thoughts`, 이슈 #20744, 옛 이름 「녹음한 생각」) — 폰의 바로 녹음이 글로 쌓이는 자리다. 쌓인 것(`thoughts`)과 아직 글이 아닌 것
(`apprec`)을 녹음한 시각의 새것부터 날짜로 묶는다. 화면 판단은 `specs/2026-12-26-quick-rec-20744-mockups/decisions.md` 다.

스크립트 없이도 읽힌다 — 펼침은 `details`, 필터는 GET 폼, 다시 옮기기와 지우기는 POST 폼이다. 고르기와 「정리」, 여럿 지우기, 저절로 다시 받기는
`web/thoughts.js` 몫이다. 조각(`frag=1`)은 껍데기 없는 같은 몸통이다. 녹음 글은 로그와 예외 글에 싣지 않는다."""
import datetime
import json
import os
import pathlib
import re
import time
import urllib.parse

import acctroom
import apprec
import meetings
import memos
import recdoor
import thoughts
import tidy
import tracker
import ui

PATH = "/thoughts"
TITLE = "아이디어"
PAGE_SIZE = 50
LATE_S = 600                    # 녹음이 끝나고 이만큼 넘게 지나 온 것은 「도착」 시각을 단다
VIEWS = (("", "모두"), ("todo", "정리 안 한 것"), ("fail", "못 옮긴 것"))
ONLY_RE = re.compile(r"[0-9a-f]{12,32}")
TYPES = {".ogg": "audio/ogg", ".m4a": "audio/mp4", ".mp3": "audio/mpeg", ".wav": "audio/wav"}
# 지운 소리가 브라우저 캐시에서 다시 들리지 않게 남기지 않는다
SOUND_HEAD = (("X-Content-Type-Options", "nosniff"), ("Cache-Control", "no-store"))
CSS = meetings._web("thoughts.css")
JS = meetings._web("thoughts.js")
# 폰 ＋ 「이 화면」 — 폰 위쪽에 누르는 것을 더 두지 않는다. 목록이 있을 때만 선다
ACTS = (("pick", "여러 개 고르기", "check", "pick"), ("todo", "정리 안 한 것", "sticky_note_2", PATH + "?view=todo"), ui.FIND_ACT)
_WEEK = "월화수목금토일"
_now = time.time


def _href(view="", q="", page=1, **more):
    """이 화면의 주소(접두 없이). 기본값은 싣지 않는다. 필터 글의 꼴은 `web/filterbox.js` `enc` 와 같다(공백은 `%20`)."""
    args = {"view": view, "q": q, "page": page if page > 1 else "", **more}
    qs = "&".join(f"{k}={urllib.parse.quote(str(v), safe='').replace('~', '%7E')}" for k, v in args.items() if v)
    return PATH + (f"?{qs}" if qs else "")


# ── 시각과 길이의 말 ────────────────────────────────────────────────────────


def _day(ts, now):
    """날짜의 두 이름 `("오늘", "12월 26일 (토)")`. 오늘·어제가 아니면 앞이 빈다."""
    day, today = datetime.date.fromtimestamp(ts), datetime.date.fromtimestamp(now)
    return {0: "오늘", 1: "어제"}.get((today - day).days, ""), f"{day.month}월 {day.day}일 ({_WEEK[day.weekday()]})"


def _hm(ts):
    return time.strftime("%H:%M", time.localtime(ts))


def _when(ts, now):
    """`14:32`, 오늘이 아니면 `12/25 22:14`."""
    t = time.localtime(ts)
    return ("" if time.localtime(now)[:3] == t[:3] else f"{t.tm_mon}/{t.tm_mday} ") + _hm(ts)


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


class _Memos:
    """한 화면이 읽는 메모의 상태. 도는 세션은 안 끝난 메모가 있을 때만, 한 번만 잰다."""

    def __init__(self):
        self.got, self.live = {}, None

    def get(self, mid):
        if mid not in self.got:
            meta = memos.load_meta(mid)
            if meta is not None and meta.get("status") != "완료" and self.live is None:
                self.live = meetings._live_run_labels()
            self.got[mid] = tidy.memo_state(mid, self.live) if meta is not None else None
        return self.got[mid]


def _collect(seen):
    """(모든 건, 글로 못 옮기는 까닭). 받은 자리를 먼저 읽는다 — 거꾸로면 그 사이 글이 된 것이 어느 쪽에도 없다."""
    recs = [r for r in apprec.all_recs() if r["kind"] == apprec.QUICK and r["state"] != "done"]
    why_not, states, out = recdoor.can()["why"], _Memos(), []
    for i in thoughts.all_items():
        ms = [m for m in (states.get(m["mid"]) for m in reversed(i["memos"])) if m]        # 지운 메모는 없는 것이다
        out.append({"id": i["id"], "at": i["at"], "secs": i["secs"], "arrived": i["arrived"], "kind": "text", "word": "", "again": False,
                    "sound": True, "getting": False, "text": i["text"], "memos": ms, "new": i["made"] > seen,
                    "tidied": any(m["state"] == "done" for m in ms)})
    have = {i["id"] for i in out}
    out += [_waiting(r, why_not) for r in recs if r["id"] not in have]
    return sorted(out, key=lambda i: (i["at"], i["id"]), reverse=True), why_not


def _in_view(item, view):
    return not view or (item["kind"] == "failed" if view == "fail" else item["kind"] == "text" and not item["tidied"])


def _hit(item, words, now):
    t = time.localtime(item["at"])
    hay = " ".join((item["text"], *_day(item["at"], now), _hm(item["at"]), f"{t.tm_mon:02d}-{t.tm_mday:02d}", f"{t.tm_mon}/{t.tm_mday}",
                    *(m["title"] for m in item["memos"]))).lower()
    return all(w in hay for w in words)


def _mark(text, words):
    """글을 이스케이프하고 필터에 맞은 자리를 칠한다. 날것에서 찾고 조각마다 이스케이프한다."""
    if not words:
        return ui.esc(text)
    parts = re.split("(" + "|".join(re.escape(w) for w in sorted(words, key=len, reverse=True)) + ")", text, flags=re.I)
    return "".join(f"<mark>{ui.esc(p)}</mark>" if n % 2 else ui.esc(p) for n, p in enumerate(parts))


# ── 행 ──────────────────────────────────────────────────────────────────────


def _reads(who, kind):
    return f"{who} {'모델' if kind == 'model' else '계정'}" if who else ""


def _memo_lines(ms, words, now):
    """정리한 메모 — 접힌 행에는 첫 줄과 「외 n」만 보이고, 펼치면 모두 보인다. 가장 최근이 앞이고 도는 것이 있으면 그것이 먼저다."""
    lines = []
    for m in sorted(ms, key=lambda m: m["state"] != "run"):
        link = f'href="{ui.addr("/memos/" + m["mid"])}"'
        if m["state"] == "run":
            say = " · ".join(filter(None, ("정리 중", _reads(m["who"], m["kind"]), f'{_when(m["at"], now)} 시작' if m["at"] else "")))
            lines.append(f'<a class="th-m run" {link}>{ui.icon("hourglass_top")}<span>{ui.esc(say)}</span></a>')
        elif m["state"] == "fail":
            lines.append(f'<a class="th-m bad" {link}>{ui.icon("warning_amber")}<span>정리가 끝나지 못했다 · {_mark(m["title"], words)}</span></a>')
        else:
            lines.append(f'<a class="th-m" {link}>{ui.icon("sticky_note_2")}<span>{_mark(m["title"], words)}</span></a>')
    if len(lines) > 1:
        lines.insert(1, f'<span class="th-x">외 {len(lines) - 1}</span>')
    return f'<div class="th-ms">{"".join(lines)}</div>' if lines else ""


def _path(item, act):
    return f"{PATH}/{item['id']}/{act}"


def _form(item, act, inner, token, back, attrs=""):
    return (f'<form action="{ui.addr(_path(item, act))}" method="post"{attrs}>{ui.hidden("token", token)}'
            + "".join(ui.hidden(k, v) for k, v in back if v) + inner + "</form>")


def _end(item, name, token, back):
    """행 끝 — 「다시 옮기기」와 ⋯ 메뉴."""
    again = _form(item, "again", '<button type="submit" class="th-lk" data-do="again">다시 옮기기</button>', token, back,
                  ' class="th-again"') if item["again"] else ""
    # 「고르기」는 폰에만 보인다 — 데스크톱에는 체크 칸이 늘 있다
    copy = (f'<button type="button" class="mi th-ph" data-do="pick">{ui.icon("check")}고르기</button>') if not item["getting"] else ""
    copy += f'<button type="button" class="mi" data-do="copy">{ui.icon("content_copy")}글 복사</button>' if item["kind"] == "text" else ""
    if item["getting"]:
        drop = '<p class="th-no">다 받은 뒤에 지울 수 있다</p>'
    else:
        ask = f"{name} 녹음을 지울까요?\n글과 소리를 함께 지운다. 되돌릴 수 없다." + (" 이미 정리한 메모는 남는다." if item["memos"] else "")
        drop = _form(item, "delete", f'<button type="submit" class="mi danger" data-do="del">{ui.icon("delete")}지우기</button>', token, back,
                     f' id="del-{item["id"]}" data-ask="{ui.esc(ask)}" onsubmit="return confirm(this.dataset.ask)"')
    return (f'<div class="th-en">{again}<details class="rowmenu th-mn"><summary aria-label="더 보기"{ui.tip("더 보기")}>{ui.icon("more_horiz")}</summary>'
            f'<div class="rmenu">{copy}{drop}</div></details></div>')


def _row(item, words, now, token, back, opened):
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
    if can:                               # 펼치면 바로 보이는 지우기(이슈 #20838) — ⋯ 의 폼을 함께 써 묻는 글이 하나다
        play += f'<button type="submit" form="del-{item["id"]}" class="th-lk th-rm" data-do="drop">지우기</button>'
    off = "" if can else ' title="다 받은 뒤에 고를 수 있다"'
    late = item["arrived"] - item["at"] - (item["secs"] or 0) > LATE_S
    return (f'<article class="th-it{" tidied" if item["tidied"] else ""}" id="{item["id"]}" data-rid="{item["id"]}" data-kind="{item["kind"]}" '
            f'data-pick="{int(can)}" data-at="{item["at"]}" data-when="{_when(item["at"], now)}" data-nav-item tabindex="-1">'
            f'<label class="th-pk{"" if can else " off"}"{off}><input type="checkbox" name="pick" value="{item["id"]}" tabindex="-1" '
            f'aria-label="{_hm(item["at"])} 고르기"{"" if can else " disabled"}></label>'
            f'<div class="th-tm"><b>{_hm(item["at"])}</b>{"<span class=th-new>새로</span>" if item["new"] else ""}'
            + (f'<span class="ln">{_long(item["secs"])}</span>' if item["secs"] is not None else "")
            + (f'<span class="ln">{_when(item["arrived"], item["at"])} 도착</span>' if late else "")
            + f'</div><details class="th-op"{" open" if opened else ""} data-keep-tab="{item["id"]}"><summary aria-label="{full} 녹음"></summary><div class="th-pl">{play}</div></details>'
            f'<div class="th-bd">{body}{_memo_lines(item["memos"], words, now)}</div>{_end(item, full, token, back)}</article>')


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
    """누가 읽나 — 고른 것 줄의 가운데 칸. 「정리」가 거절된 답에도 같은 글이 실린다."""
    if reader["kind"] == "model":
        return f'{ui.icon("person")}<span><b>{ui.esc(reader["name"])}</b> 모델이 읽는다</span>'
    swap = f'<a href="{ui.addr("/infra/claude")}">계정 바꾸기</a>'
    if reader["kind"] == "none":
        return f'{ui.icon("person")}<span>글을 읽을 계정을 모른다</span>{swap}'
    used = ""
    if reader["used"] is not None:
        full = _refill(reader["name"]) if reader["tight"] else None
        used = (f'<span class="th-used{" w" if reader["tight"] else ""}">이번 주 {reader["used"]:g}% 씀'
                + (f" · {_when(full, now)}에 채워진다" if full else "") + "</span>")
    return f'{ui.icon("person")}<span><b>{ui.esc(reader["name"])}</b> 계정이 읽는다</span>{used}{swap}'


def _bar(reader, now, token):
    """고른 것 줄. 고르기는 스크립트가 해서 숨은 채 나간다. 안 보이는 단추 둘은 다른 자리가 대신 누른다 — ＋ 의 「여러 개 고르기」와 폰의
    당겨서 다시 읽기(`data-ptr-press` — 화면을 새로 싣지 않아 펼친 것과 듣던 소리가 남는다)."""
    return ('<div class="th-bar" data-th-bar data-wd-foot role="region" aria-label="고른 녹음" hidden><div class="th-err" data-th-err role="alert" hidden></div>'
            f'{ui.hidden("token", token)}<button type="button" data-pact="pick" data-do="mode" hidden>여러 개 고르기</button>'
            '<button type="button" data-ptr-press data-do="reload" hidden>다시 읽기</button>'
            '<div class="th-cnt" data-th-cnt aria-live="polite"><b>녹음을 고른다</b><span>행을 누르면 골라진다</span></div>'
            f'<div class="th-who" data-th-who>{who_html(reader, now)}</div>'
            '<button type="button" class="btn sm ghost th-stop" data-do="stop">그만</button>'
            '<button type="button" class="btn sm danger th-del" data-do="wipe" disabled>지우기</button>'
            '<button type="button" class="btn sm th-go" data-do="go" disabled>정리</button></div>')


# ── 화면 ────────────────────────────────────────────────────────────────────


def _picked(items, only):
    """`only=`(id 앞자리들)에 걸리는 것만 — 세션이 지우기를 청한 카드의 「볼 것」이 이 보기로 온다(이슈 #20838)."""
    return [i for i in items if i["id"].startswith(only)]


def _only_note(n, only):
    lost = len(only) - n
    return (f'<div class="th-only"><span>고른 녹음 <b>{n:,}건</b>만 보인다' + (f" · {lost:,}건은 이미 없다" if lost > 0 else "")
            + f'</span>{_go(PATH, "모두 보기")}</div>')


def _body(token, view, q, page, at, seen, stay, only=()):
    now = _now()
    root = lambda attrs, inner: f'<div class="th" id="th" data-th data-now="{int(now)}"{attrs}>{inner}</div>'  # noqa: E731
    try:
        items, why_not = _collect(seen)
    except OSError as e:
        return root("", '<div class="th-list">' + _blank("warning_amber", f"쌓인 녹음을 못 읽었다 · {type(e).__name__}", _go(
            _href(view, q, page), "다시 읽기", ""), "녹음과 글은 그대로 있다. 이 화면이 읽지 못한 것이다.", ' role="alert"') + "</div>")
    if not items:
        return root(' data-empty="1"', _note(why_not) + '<div class="th-list">' + _blank(
            "lightbulb", "폰에서 「바로 녹음」으로 말하면 여기에 글로 쌓인다", _go("/settings#sec-app", "폰 앱 잇기", ""),
            "폰에 앱이 없으면 먼저 잇는다. 이은 폰이면 녹음한 뒤 이 화면이 저절로 채워진다.") + "</div>")
    if only:
        items, view, q, at = _picked(items, only), "", "", ""
        if not items:
            return root(' data-empty="1"', '<div class="th-list">' + _blank("check", "이 녹음은 이미 지웠다", _go(PATH, "모두 보기")) + "</div>")
    n = {v: sum(_in_view(i, v) for i in items) for v, _name in VIEWS}
    if view == "fail" and not n["fail"] and not stay:
        view = ""
    if at in {i["id"] for i in items}:          # 다른 쪽에 있는 녹음으로 온 링크 — 보기와 필터를 풀고 그 쪽을 연다
        view, q, page = "", "", next(k for k, i in enumerate(items) if i["id"] == at) // PAGE_SIZE + 1
    words = q.lower().split()
    vis = [i for i in items if (_in_view(i, view) or i["id"] in stay) and _hit(i, words, now)]
    span = ui.page_span(len(vis), page, PAGE_SIZE)
    # 새 녹음에 밀려 다음 쪽으로 넘어간 것도 화면에 있던 것이면 남긴다 — 읽거나 듣던 것이 사라지지 않는다
    page, shown = span["n"], vis[span["start"]:span["end"]] + [i for i in vis[span["end"]:] if i["id"] in stay]
    came = max(i["arrived"] for i in items)
    last = f"마지막 도착 {_day(came, now)[0] or _day(came, now)[1]} {_hm(came)}"
    # 켜진 보기는 수가 0 이어도 선다 — 방금 다시 옮긴 것이 아직 여기 남아 있다
    segs = [(_href(v, q), name + (f" {n[v]:,}" if v else ""), v == view, f'data-keepq data-view="{v}"')
            for v, name in VIEWS if v != "fail" or n[v] or v == view]
    bar = (f'<div class="wf-bar th-tools">{ui.view_bar(segs)}'
           f'<form class="fbox-line" data-wf-fold="{"open" if q else "closed"}" action="{ui.addr(PATH)}" method="get">'
           + (ui.hidden("view", view) if view else "")
           + ui.filter_box("말한 내용·날짜", "녹음", q=q, name="find", pact=True, fold="open" if q else "closed")
           + f'</form><span class="th-last">{last}</span></div>')
    if only:
        bar = _only_note(len(items), only)
    back, out, day = (("view", view), ("q", q), ("page", page if page > 1 else "")), [], None
    for i in shown:
        names = _day(i["at"], now)
        if names != day:
            ids = [[x["id"], _when(x["at"], now), x["at"], int(x["kind"] == "text")] for x in vis
                   if not x["getting"] and _day(x["at"], now) == names]
            out.append(f'<div class="th-day"><label class="th-pk{"" if ids else " off"}"><span>모두</span><input type="checkbox" data-th-day tabindex="-1" '
                       f"data-ids='{json.dumps(ids, ensure_ascii=False)}' aria-label=\"{names[1]} 모두 고르기\"{'' if ids else ' disabled'}></label>"
                       f'<h2>{names[0] or names[1]}</h2>' + (f"<span>{names[1]}</span>" if names[0] else "")
                       + (f'<span class="r">{last}</span>' if day is None else "") + "</div>")
            day = names
        out.append(_row(i, words, now, token, back, i["id"] == at))
    if not out and q:
        out.append(_blank("filter_list_off", f"「{ui.esc(q)}」이 든 녹음을 못 찾았다", _go(_href(view), "필터 지우기")))
    elif not out:
        out.append(_blank("sticky_note_2", "쌓인 것을 모두 정리했다" if view == "todo" else "못 옮긴 것이 없다", _go(PATH, "모두 보기")))
    reader = tidy.reader()
    pages = ui.pager(span, lambda k: ui.esc(_href(view, q, k)), label=TITLE, empty="") if span["pages"] > 1 else ""
    asked = ' data-only="' + ",".join(only) + '"' if only else ""
    return root(f' data-view="{view}" data-q="{ui.esc(q)}" data-page="{page}"{asked} data-total="{len(vis)}" data-seen="{seen}" data-reader="{ui.esc(reader["key"])}"',
                f'{_note(why_not)}{bar}<div class="th-list" data-th-list data-fresh-ignore>{"".join(out)}</div>{pages}{_bar(reader, now, token)}')


def _num(value):
    return int(value) if value.isascii() and value.isdigit() and len(value) <= 12 else None


def page(path, q, token=""):
    """GET /thoughts?view=&q=&page=. `only`(id 앞 12자리들)는 그 녹음만 보인다. `at` 은 그 녹음이 든 쪽을 펼쳐 열고, `frag=1` 은 껍데기 없는 몸통이다. 조각을 다시 받는 화면은 연
    때의 기준을 `seen`(「새로」)과 `stay`(보기에 안 맞게 됐거나 다음 쪽으로 밀렸어도 남길 rid, 쉼표로 잇는다)로 되돌려 준다."""
    ask = {k: (v or [""])[0].strip() for k, v in q.items()}
    view = ask.get("view", "") if ask.get("view") in dict(VIEWS) else ""
    if "find" in ask:           # 스크립트 없이 보낸 필터 폼. 칸 이름이 `q` 면 키 `/` 가 이 칸을 통합 검색으로 안다(web/keys.js)
        return 302, b"", "text/plain", (("Location", _href(view, ask["find"])),)
    seen = _num(ask.get("seen", ""))
    only = tuple(dict.fromkeys(w for w in ask.get("only", "").split(",") if ONLY_RE.fullmatch(w)))
    body = _body(token, view, ask.get("q", ""), _num(ask.get("page", "")) or 1, ask.get("at", ""),
                 thoughts.seen_at() if seen is None else seen, frozenset(ask.get("stay", "").split(",")) - {""}, only)
    if ask.get("frag"):
        return 200, body, None
    # 행 메뉴와 필터 칸, 길게 누르기 엔진이 먼저다 — `thoughts.js` 는 서자마자 쓴다
    scripts = "".join(f"<script>{js}</script>" for js in (ui.ROWMENU_JS, ui.FILTERBOX_JS))
    scripts += f'<script src="{ui.addr(ui.SWIPE_JS_URL)}"></script><script>{JS}</script>'
    return 200, ui.page(TITLE, f"<style>{CSS}</style>{body}{scripts}", active=PATH,
                        acts=() if "data-th-list" not in body else ACTS[:1] if only else ACTS), None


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


def post_tidy(path, form, token=""):
    """POST /thoughts/tidy — `pick`(여럿)·`who`(화면의 `data-reader`)·`once`. 됐으면 `{"mid"}`, 거절이면 409 `{"error", "message", …}`."""
    try:
        return _json(200, {"mid": tidy.start(form.get("pick", []), (form.get("who") or [""])[0], (form.get("once") or [""])[0])})
    except tidy.NoTidy as e:
        more = {"who_html": who_html(e.extra["reader"], _now())} if "reader" in e.extra else {}
        return _json(409, {"error": e.word, "message": e.message, **e.extra, **more})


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
