"""「아이디어」의 「정리한 것」과 「이슈가 된 것」 — 목록과 주제 한 행의 HTML(이슈 #20856, `specs/2026-12-30-ideas-to-issue-20856-design.md` 4.5).
어디로 갔나는 `went` 가 말하고 여기는 그리기만 한다. 주제 행은 메모 상세도 쓴다(`detail`).

`web/thoughts.js` 와의 계약 — 고를 수 있는 것은 녹음이든 주제든 `.th-it` 이고 `data-rid`(주제는 `memounits.uid`)·`data-kind`·`data-pick`·`data-at`·
`data-when`(고른 것 줄에 적는 이름)을 든다. 녹음은 `data-own`(`thoughts_make.Look.code`)도 든다. 묶음은 `section.th-g[data-g]`, 머리의 체크 칸은 `[data-th-day][data-ids]` 다. 단추는 `data-do` 의
`make`(이슈 글 쓰기, 살펴보고 만들기. 담을 것이 그 행이 아니면 `data-ids`)·`issue`(메모 상세의 이슈로)·`off`(일 아님)·`on`(되돌리기)·`copy`·`raw`(받아쓴 그대로, `data-mid`)·`rerun`(다시 하기, POST 폼) 다. 도는 묶음은
`section.th-g[data-g="run"]` 의 `article.th-r[data-kind="run"]` 이고 고를 수 없다. 글은 로그와 예외 글에 싣지 않는다."""
import contextlib
import dataclasses
import datetime
import json
import re
import sqlite3
import time

import meetings
import memos
import memounits
import thoughts
import tidy
import tracker
import ui
import went
from mdrender import md_html

BROKEN = "이슈로 간 기록을 읽지 못했다 — 녹음과 정리한 글은 그대로다"
TIMES = 6               # 한 행에 적는 녹음 시각의 수. 넘으면 「외 n건」
_KINDS = ((False, "녹음"), (True, "통화"))
_WEEK = "월화수목금토일"
_BULLET = re.compile(r"\s*[-*+]\s+(?=\S)")


# ── 시각과 글의 말 ──────────────────────────────────────────────────────────


def day(ts, now):
    """날짜의 두 이름 `("오늘", "12월 26일 (토)")`. 오늘·어제가 아니면 앞이 빈다."""
    d, today = datetime.date.fromtimestamp(ts), datetime.date.fromtimestamp(now)
    return {0: "오늘", 1: "어제"}.get((today - d).days, ""), f"{d.month}월 {d.day}일 ({_WEEK[d.weekday()]})"


def hm(ts):
    return time.strftime("%H:%M", time.localtime(ts))


def when(ts, now):
    """`14:32`, 오늘이 아니면 `12/25 22:14`."""
    t = time.localtime(ts)
    return ("" if time.localtime(now)[:3] == t[:3] else f"{t.tm_mon}/{t.tm_mday} ") + hm(ts)


def day_words(ts, now):
    """날짜로 거를 때 견주는 글."""
    t = time.localtime(ts)
    return " ".join((*day(ts, now), hm(ts), f"{t.tm_mon:02d}-{t.tm_mday:02d}", f"{t.tm_mon}/{t.tm_mday}"))


def mark(text, words):
    """글을 이스케이프하고 필터에 맞은 자리를 칠한다. 날것에서 찾고 조각마다 이스케이프한다."""
    if not words:
        return ui.esc(text)
    parts = re.split("(" + "|".join(re.escape(w) for w in sorted(words, key=len, reverse=True)) + ")", text, flags=re.I)
    return "".join(f"<mark>{ui.esc(p)}</mark>" if n % 2 else ui.esc(p) for n, p in enumerate(parts))


def _hit(hay, words):
    hay = hay.lower()
    return all(w in hay for w in words)


def _body(text, words):
    """주제의 글. 목록 표시는 따로 싸서 접힌 행이 감춘다(펼치거나 복사하면 있다)."""
    out = []
    for line in text.splitlines():
        m = _BULLET.match(line)
        head = m.group(0) if m else ""
        out.append((f'<i class="th-li">{ui.esc(head)}</i>' if m else "") + mark(meetings.strip_emphasis(line[len(head):]), words))
    return "\n".join(out)


def _ats(rids):
    """`[(때, 통화인가)]`(오래된 것부터)와 지운 것의 수 `{통화인가: n}`."""
    ats, lost = [], {False: 0, True: 0}
    for rid in dict.fromkeys(rids):
        meta = None
        with contextlib.suppress(OSError):
            meta = thoughts.load_meta(rid)
        if meta is None:
            lost[thoughts.was_call(rid)] += 1
        else:
            ats.append((meta["at"], thoughts.is_call(meta)))
    return sorted(ats), lost


def _times(rids):
    """`녹음 12/29 18:52, … · 통화 1/1 18:02` — 지운 것은 지웠다고 적는다."""
    ats, lost = _ats(rids)
    out = []
    for call, name in _KINDS:
        mine = [at for at, c in ats if c == call]
        # 해가 바뀌어도 읽히게 오늘 것도 날짜를 적는다 — 묶음 머리는 메모의 날이지 녹음의 날이 아니다
        said = ", ".join(f"{t.tm_mon}/{t.tm_mday} {t.tm_hour:02d}:{t.tm_min:02d}" for t in map(time.localtime, mine[:TIMES]))
        out.append(f"{name} {said}" + (f" 외 {len(mine) - TIMES}건" if len(mine) > TIMES else "") if mine else "")
    out += [f"지운 {name}" + (f" {lost[call]}건" if lost[call] > 1 else "") if lost[call] else "" for call, name in _KINDS]
    return " · ".join(filter(None, out))


def _counts(rids, calls, unit):
    """`녹음 2건 · 통화 1건`. `calls` 는 통화가 든 메모인가 — 아니면 하나씩 읽지 않는다. `unit` 은 녹음만일 때의 꼬리다."""
    n = len(rids)
    k = sum(bool(meta and thoughts.is_call(meta)) if (meta := thoughts.load_meta(r)) is not None else thoughts.was_call(r) for r in rids) if calls else 0
    return " · ".join(filter(None, (f"녹음 {n - k}{unit}" if n > k else "", f"통화 {k}{unit}" if k else "")))


# ── 읽기 ────────────────────────────────────────────────────────────────────


def book():
    """어디로 갔나의 지금(`went.View`). 못 읽으면 None 이고, 그때 화면은 고치는 단추를 세우지 않는다. 기다리던 묶어 정리도 여기서 맞춘다."""
    with contextlib.suppress(went.Broken, OSError, ValueError):
        went.settle()
    try:
        conn = tracker.connect()
        try:
            return went.view(conn)
        finally:
            conn.close()
    except (went.Broken, sqlite3.Error):
        return None


def made_of(made):
    """`View.made()` → {녹음: [이슈, …]}. 행마다 기록을 다시 훑지 않는다."""
    out = {}
    for issue, rows in made:
        for rid in _rids_of(rows):
            out.setdefault(rid, []).append(issue)
    return out


class States:
    """한 화면이 읽는 메모의 상태(`tidy.memo_state`). 세션의 생사는 안 끝난 메모가 있을 때만, 한 번만 잰다. 지운 메모면 None."""

    def __init__(self):
        self.got, self.live = {}, None
        self.jobs = {}          # 안 끝난 묶음 → 남은 건수(`thoughts_make.Look` 이 채운다)

    def get(self, mid):
        if mid not in self.got:
            meta = memos.load_meta(mid)
            if meta is not None and meta.get("status") != "완료" and self.live is None:
                self.live = meetings._live_run_labels()
            self.got[mid] = tidy.memo_state(mid, self.live) if meta is not None else None
        return self.got[mid]


def busy_in(view, states, mid, units):
    """{key: 묶는 중인 새 메모}. 그 세션이 졌거나 메모가 지워진 주제는 보통 주제라 안 든다."""
    out = {}
    for u in units if view else ():
        new = view.waiting(mid, u)
        state = states.get(new) if new else None
        if state and state["state"] != "fail":
            out[u.key] = new
    return out


def free(view, states, mid, units):
    """`units` 의 주제 가운데 지금 담을 수 있는 것의 uid — 어디로도 안 갔고 묶는 중도 아니다. 할 일은 주제의 되풀이라 뺀다."""
    topics = [u for u in units if u.kind != "todo"]
    busy = busy_in(view, states, mid, topics)
    return [memounits.uid(mid, u.key) for u in topics if not view.of(mid, u) and u.key not in busy] if view else []


@dataclasses.dataclass
class Memo:
    """정리한 메모 하나와 그 단위들이 간 곳."""
    mid: str
    meta: dict
    units: list
    state: dict         # key → `View.of` 의 답
    busy: dict          # key → 묶는 중인 새 메모. 아직 간 것이 아니라 남은 것으로 센다

    def left(self):
        """남은 주제. 할 일은 주제의 되풀이라 안 센다."""
        return [u for u in self.units if u.kind != "todo" and not self.state.get(u.key)]

    def open(self):
        """남은 일이 있나. 할 일만 있는 메모는 할 일로 본다."""
        return bool(self.left()) or (all(u.kind == "todo" for u in self.units) and any(not self.state.get(u.key) for u in self.units))


def tidied(view, states):
    """바로 녹음에서 나온 다 된 메모 — 새것부터."""
    out = []
    for meta in memos.list_memos():
        if meta.get("source") == "quick" and meta.get("status") == "완료" and (units := went.of_memo(meta["id"])):
            out.append(Memo(meta["id"], meta, units, {u.key: view.of(meta["id"], u) for u in units} if view else {},
                            busy_in(view, states, meta["id"], units)))
    return out


def _at(mid, meta):
    """정리한 때(초). 적힌 것이 없는 옛 메모는 번호의 시각이다."""
    run = meta.get("run") if isinstance(meta.get("run"), dict) else {}
    at = run.get("at") or meta.get("at")
    if isinstance(at, (int, float)):
        return int(at)
    try:
        return int(time.mktime(time.strptime(mid[:15], "%Y%m%d-%H%M%S")))
    except (ValueError, OverflowError):
        return 0


# ── 도는 것과 못 한 것 ──────────────────────────────────────────────────────


def reads(who, kind):
    return f"{who} {'모델' if kind == 'model' else '계정'}" if who else ""


def job_href(bid):
    """묶음을 살펴보고 만드는 화면(`make_page`)의 주소 — 접두는 적는 자리에서 단다."""
    return f"/thoughts/make/{bid}"


def job_link(bid, n, cls="th-lk"):
    return f'<a class="{cls}" href="{ui.addr(job_href(bid))}">{f"{n}건 " if n > 1 else ""}살펴보고 만들기</a>'


def memo_line(m, words, now, failed="", to=""):
    """`tidy.memo_state` 한 건의 줄 — 누르면 그 메모이고, `to` 를 주면 그 주소다. 안 끝난 묶음의 글이면 둘 다 아니라 그 묶음의 화면이다. `failed` 는 못 한 정리를 다르게 말할 때다."""
    href = to or "/memos/" + m["mid"]
    text, blank = m["one"] or m["each"], "이슈는 아직 없다" if m.get("blank") and (m["one"] or m["each"]) else ""
    if m["batch"] and m["state"] != "done":
        href = job_href(m["batch"])
    link = f'href="{ui.addr(href)}" data-memo="{m["mid"]}"'
    if m["state"] == "run":
        say = " · ".join(filter(None, ("이슈 글 쓰는 중" if text else "정리 중", blank, reads(m["who"], m["kind"]),
                                       f'{when(m["at"], now)} 시작' if m["at"] else "", "보통 1~3분")))
        return f'<a class="th-m run" {link}>{ui.icon("hourglass_top")}<span>{ui.esc(say)}</span></a>'
    if m["state"] == "fail":
        say = "이슈 글을 못 썼다" + (" · " + blank if blank else "") if text else failed or f'정리가 끝나지 못했다 · {mark(m["title"], words)}'
        return f'<a class="th-m bad" {link}>{ui.icon("warning_amber")}<span>{say}</span></a>'
    return f'<a class="th-m" {link}>{ui.icon("sticky_note_2")}<span>{mark(m["title"], words)}</span></a>'


def _stale(view, states, m, meta):
    """못 한 정리인데 재료가 딴 데로 갔거나(`tidy.taken_away`) 그새 지웠다 — 남은 주제는 제 묶음에서 다시 고른다."""
    return m["state"] == "fail" and (meta is None or tidy.taken_away(view, m["mid"], meta, states.get))


def memo_acts(m, view, token, states):
    """줄 아래의 단추 — 못 한 것은 「다시 하기」, 이슈 글은 받아쓴 그대로도. 먼저 담은 것, 재료가 딴 데로 간 것, 기록을 못 읽은 때는 없다."""
    mid, out = m["mid"], ""
    if m["batch"] and m["state"] != "done":     # 「글 다시 쓰기」와 「받아쓴 그대로」는 살펴보는 화면에 있다
        return f'<div class="th-acts">{job_link(m["batch"], states.jobs[m["batch"]])}</div>' if m["batch"] in states.jobs else ""
    if m["state"] == "done" or not view or view.whole(mid) or _stale(view, states, m, memos.load_meta(mid)):
        return ""
    if m["state"] == "fail":
        out += (f'<form action="{ui.addr(f"/memos/{mid}/rerun")}" method="post">{ui.hidden("token", token)}'
                '<button type="submit" class="th-lk" data-do="rerun">다시 하기</button></form>')
    if m["one"]:
        say = "받아쓴 그대로 열기" if m["state"] == "fail" else "기다리지 않고 받아쓴 그대로 열기"
        out += f'<button type="button" class="th-lk" data-do="raw" data-mid="{mid}">{say}</button>'
    return f'<div class="th-acts">{out}</div>' if out else ""


def runs(states, view):
    """묶어 정리하는 중이거나 못 한 메모(재료에 주제가 든 것) `[(메타, 상태)]` — 새것부터. 녹음뿐인 것은 녹음 행에 선다. 못 한 것의 재료가
    딴 데로 갔으면 뺀다."""
    out = []
    for meta in memos.list_memos():
        if meta.get("source") == "quick" and meta.get("status") != "완료" and meta.get("units"):
            state = states.get(meta["id"])
            if state and state["state"] != "done" and not _stale(view, states, state, meta):
                out.append((meta, state))
    return out


def _run_hay(meta, m):
    """필터가 견주는 도는 묶음의 글 — 그 메모의 제목과 재료 주제의 제목, 그 메모 제목."""
    found = filter(None, map(went.find, meta["units"]))
    return " ".join((m["title"], *(x for src, src_meta, unit in found for x in (unit.title, went._memo_title(src, src_meta)))))


def run_group(got, words, view, now, token, states):
    """「정리한 것」 맨 위의 묶음. `got` 은 `runs`."""
    out = ""
    for meta, m in (e for e in got if not words or _hit(_run_hay(*e), words)):
        mid, recs = m["mid"], _counts(meta.get("recs") or (), meta.get("calls"), "")
        name = f'정리한 것 {len(meta["units"])}' + (f" · {recs}" if recs else "")
        to = memos.page_of(mid, meta)       # 이어 간 통화와 합치는 것이면 그 통화의 쪽이다
        out += (f'<article class="th-it th-r" id="w-{mid}" data-rid="w-{mid}" data-kind="run" data-pick="0" data-nav-item tabindex="-1">'
                f'<span class="th-pk"></span><div class="th-bd"><h3 class="th-ti"><a class="th-hit" href="{ui.addr(to)}">{name}</a></h3>'
                f'<div class="th-ms">{memo_line({**m, "blank": not (view and view.whole(mid))}, [], now, "정리하지 못했다", to)}{memo_acts(m, view, token, states)}</div></div></article>')
    return ('<section class="th-g" data-g="run"><div class="th-day th-mh"><h2>정리하는 것</h2></div>' + out + "</section>") if out else ""


# ── 행 ──────────────────────────────────────────────────────────────────────


def tag(issue):
    """이슈 번호와 열림·닫힘. 누르면 그 이슈다."""
    return f'<a class="th-is" href="{ui.addr("/issues/" + str(issue["id"]))}">{_mark_of(issue)[0]}<b>#{issue["id"]}</b><span>{_mark_of(issue)[1]}</span></a>'


def _mark_of(issue):
    done = issue["state"] == "done"
    return ui.icon("check_circle" if done else "circle"), "닫힘" if done else "열림"


def pick(rid, name, at, kind, issues=()):
    """`data-ids` 의 한 칸 — 화면 밖에 있어도 이름과 갈래(1 글이 된 녹음 · 0 글이 없는 녹음 · 2 주제 · 3 통화), 만든 이슈를 안다."""
    return [rid, name, at, kind] + ([[i["id"] for i in issues]] if issues else [])


BACK = '<button type="button" class="th-lk" data-do="on">되돌리기</button>'


def talk_lines(view, states):
    """「통화하기」에 실을 한 줄을 묻는 `(ref) -> 줄`(이슈 #20896). 빈 글이면 그 단추를 안 세운다 — 통화를 못 거는 관제소이거나 `ideafrom.seed` 가
    거절할 것이다. 화면 하나에 하나 만든다(거는 자리가 있나는 한 번만 잰다)."""
    if not ui.idea_on():
        return lambda ref: ""
    import ideafrom             # 늦게 — 그쪽이 이 파일을 싣는다
    return lambda ref: ideafrom.offer(ref, view, states)


def talk_button(ref, line, say="통화하기", cls="th-lk"):
    """남긴 아이디어로 새 통화를 거는 단추. 누름은 `web/thoughts.js` 의 `talk` 이 받는다."""
    if not line:
        return ""
    return f'<button type="button" class="{cls}" data-do="talk" data-ref="{ref}" data-line="{ui.esc(line)}">{say}</button>'


def _gone(state):
    """간 주제의 행 끝."""
    if state["act"] == "issue":
        return tag(state["issue"])
    if state["act"] == "into":
        say = f'{ui.icon("merge")}<span>묶어 정리함</span>'
        here = memos.load_meta(state["into"]) is not None
        return (f'<a class="th-is" href="{ui.addr("/memos/" + state["into"])}">{say}</a>' if here else f'<span class="th-is">{say}</span>') + BACK
    return f'<span class="th-is">{ui.icon("inventory_2")}<span>일 아님</span></span>{BACK}'


def unit_row(mid, meta, unit, went_of, words, now, *, ok=True, link=True, full=False, note="", busy="", job=(), talk=""):
    """주제(할 일) 한 행. `went_of` 는 `View.of` 의 답이다 — 어디로든 갔으면 한 줄로 물러서고 고를 수 없다. `ok` 가 거짓이면(기록을 못 읽었다)
    고르는 칸과 단추를 안 세운다. `link` 는 펼친 자리의 「메모에서 보기」다(메모 상세는 끈다). `full` 은 글을 접지 않고 markdown 으로 다
    보이는 꼴이고(메모 상세), 그때 「글 복사」는 그린 글이 아니라 적힌 글을 싣는다. `note` 는 녹음 시각이 없는 행의 끝 줄이다.
    `busy` 는 이 주제를 묶는 중인 새 메모다 — 고를 수 없고 행 끝에 그리 가는 「묶는 중」이 선다. `job` 은 이 주제가 든 안 끝난 묶음
    `(묶음, 남은 건수, 지금 줄)` 이다. 메모 상세의 「이슈로」는 새 이슈 창을, 목록의 것은 살펴보는 화면을 연다.
    `talk` 은 「통화하기」의 한 줄(`talk_lines`)이다."""
    rid, name = memounits.uid(mid, unit.key), ui.esc(unit.title)
    can = ok and not went_of and not busy
    cls = (" todo" if unit.kind == "todo" else "") + (" gone" if went_of else "") + (" full" if full else "")
    box = (f'<label class="th-pk"><input type="checkbox" name="pick" value="{rid}" tabindex="-1" aria-label="{name} 고르기"></label>'
           if can else '<span class="th-pk"></span>')
    acts = (talk_button(rid, talk) + (f'<a class="th-lk" href="{ui.addr("/memos/" + mid)}">메모에서 보기</a>' if link else "")
            + '<button type="button" class="th-lk" data-do="copy"'
            + (f' data-copy="{ui.esc(chr(10).join(filter(None, (unit.title, unit.body))))}"' if full else "") + '>글 복사</button>'
            + ('<button type="button" class="th-lk" data-do="off">일 아님</button>' if can else ""))
    said = (_times(went.rids(meta, unit)) if unit.kind != "todo" else "") or note
    if full:
        body = f'<div class="th-tx th-md">{md_html(unit.body)}</div>' if unit.body else ""
    else:
        body = f'<p class="th-tx">{_body(unit.body, words)}</p>' if unit.body else ""
    bid = (memos.load_meta(busy) or {}).get("batch") if busy else ""
    wait = f'<a class="th-is" href="{ui.addr(job_href(bid) if bid else "/memos/" + busy)}">{ui.icon("hourglass_top")}<span>묶는 중</span></a>' if busy else ""
    go = ('<button type="button" class="th-lk th-mk" data-do="issue">이슈로</button>' if full else job_link(*job[:2], "th-lk th-mk") if job
          else '<button type="button" class="th-lk th-mk" data-do="make">살펴보고 만들기</button>')
    if can and job and not full:
        body += f'<div class="th-ms">{job[2]}</div>'
    end = (go if can
           else _gone(went_of) if ok and went_of else wait)
    return (f'<article class="th-it th-u{cls}" id="{rid}" data-rid="{rid}" data-kind="unit" data-pick="{int(can)}" data-at="{_at(mid, meta)}" '
            f'data-when="{name}" data-nav-item tabindex="-1">{box}'
            f'<details class="th-op" data-keep-tab="{rid}"><summary aria-label="{name}"></summary><div class="th-pl">{acts}</div></details>'
            f'<div class="th-bd"><h3 class="th-ti">{mark(unit.title, words)}</h3>' + body
            + (f'<p class="th-sr">{said}</p>' if said else "") + f'</div><div class="th-en">{end}</div></article>')


def _before(view, meta):
    """이 메모의 글에서 이미 만든 이슈 — 같은 생각이 새 주제로 한 번 더 선다. 다시 정리한 메모면 앞 메모들의 것이고, 묶은 메모면 재료로
    적힌 바로 그 주제의 것이다(묶는 사이에 담은 것)."""
    out, seen, prev = {}, set(), meta.get("redo_of")
    while view and isinstance(prev, str) and prev and prev not in seen:
        seen.add(prev)
        out.update((i["id"], i) for i in view.issues_of_memo(prev))
        prev = (memos.load_meta(prev) or {}).get("redo_of")
    for u in (meta.get("units") or ()) if view else ():
        got = went.find(u)
        state = view.of(got[0], got[2]) if got else None
        if state and state["act"] == "issue":
            out[state["issue"]["id"]] = state["issue"]
    return list(out.values())


def _day_box(label, got):
    """머리의 「모두 고르기」 칸. `got` 이 비면 잠긴다."""
    return (f'<label class="th-pk{"" if got else " off"}"><input type="checkbox" data-th-day tabindex="-1" '
            f'data-ids="{ui.esc(json.dumps(got, ensure_ascii=False))}" aria-label="{ui.esc(label)} 모두 고르기"{"" if got else " disabled"}></label>')


def _was(before):
    """「앞 글에서 이미 이슈가 된 것 #…」 한 줄. 없으면 빈 글."""
    if not before:
        return ""
    return ('<p class="th-was" data-k="was">앞 글에서 이미 이슈가 된 것 '
            + ", ".join(f'<a href="{ui.addr("/issues/" + str(i["id"]))}">#{i["id"]}</a>' for i in before) + "</p>")


def detail(mid, meta, units, view, now):
    """메모 상세의 주제 행 — 주제(글 전부)와 할 일이 접히지 않고 선다. `view` 가 None 이면(기록을 못 읽었다) 고르는 칸과 단추가 없다."""
    ok, at = view is not None, _at(mid, meta)
    state = {u.key: view.of(mid, u) for u in units} if ok else {}
    busy = busy_in(view, States(), mid, units)
    topics, todos = [u for u in units if u.kind != "todo"], [u for u in units if u.kind == "todo"]
    talk = talk_lines(view, States())
    done = {it["idx"] for it in meetings.parse_action_items(memos.read_text(mid, "notes.md") or "") if it["done"]}
    row = lambda u: unit_row(mid, meta, u, state.get(u.key), [], now, ok=ok, link=False, full=True, busy=busy.get(u.key, ""),  # noqa: E731
                             note="메모에 완료 표시" if u.idx in done else "", talk=talk(memounits.uid(mid, u.key)))
    out = f'<section class="th-g" data-g="{mid}">'
    if topics:
        got = [pick(memounits.uid(mid, u.key), u.title, at, 2) for u in topics if ok and not state.get(u.key) and u.key not in busy]
        name = "메모 전체" if topics[0].kind == "all" else f"주제 {len(topics)}"
        out += (f'<div class="th-day th-mh">{_day_box("주제", got)}<h2>{name}</h2>'
                '<span class="th-gm">고른 것을 이슈로 만든다</span></div>')
    out += _was(_before(view, meta)) + "".join(map(row, topics))
    if todos:
        out += f'<div class="th-day th-mh" data-k="todos"><h2>할 일 {len(todos)}</h2></div>' + "".join(map(row, todos))
    return out + "</section>"


def group(mid, meta, topics, todos, state, words, now, *, ids=None, before=(), ok=True, unfold=False, link=True, busy=None, job_of=None,
          talk=lambda ref: ""):
    """메모 하나의 묶음 — 머리(남은 주제를 모두 고르는 칸, 제목, 때, 녹음 수), 주제 행, 접힌 「할 일 n줄」. `ids` 는 머리의 칸이 고를 주제이고(쪽이
    갈려도 전부), 안 주면 `topics` 가운데 고를 수 있는 것이다. `state` 는 {key: `View.of` 의 답}, `busy` 는 `busy_in`."""
    title, at, busy = went._memo_title(mid, meta), _at(mid, meta), busy or {}
    if ids is None:
        ids = [u for u in topics if not state.get(u.key) and u.key not in busy]
    got = [pick(memounits.uid(mid, u.key), u.title, at, 2) for u in ids] if ok else []
    n = _counts(meta.get("thoughts") or (), meta.get("calls"), "건")
    row = lambda u: unit_row(mid, meta, u, state.get(u.key), words, now, ok=ok, link=link, busy=busy.get(u.key, ""),  # noqa: E731
                             job=job_of(memounits.uid(mid, u.key)) if job_of else (), talk=talk(memounits.uid(mid, u.key)))
    out = (f'<section class="th-g" data-g="{mid}"><div class="th-day th-mh">{_day_box(title, got)}'
           f'<h2><a href="{ui.addr("/memos/" + mid)}">{mark(title, words)}</a></h2>'
           f'<span class="th-gm">{when(at, now)}{f" · {n}" if n else ""}</span></div>')
    out += _was(before) + "".join(map(row, topics))
    if todos:
        out += (f'<details class="th-fold" data-k="fold" data-keep-tab="td-{mid}"{" open" if unfold else ""}><summary>{ui.icon("expand_more")}'
                f'<span>할 일 {len(todos)}줄</span></summary></details>' + "".join(map(row, todos)))
    return out + "</section>"


def _notes_of(rows):
    """이슈가 온 메모 `[(mid, 지금 제목, 있나)]`. 지웠으면 적어 둔 제목이다."""
    kept = {}
    for r in rows:
        if r.get("mid"):
            kept.setdefault(r["mid"], r.get("memo", ""))
    metas = [(mid, memos.load_meta(mid), was) for mid, was in kept.items()]
    return [(mid, (went._memo_title(mid, meta) if meta else "") or was or "지운 메모", bool(meta)) for mid, meta, was in metas]


def _rids_of(rows):
    return list(dict.fromkeys(x for r in rows for x in ([r["rid"]] if "rid" in r else r.get("rids", ()))))


def _issue_row(issue, rows, words):
    n = issue["id"]
    came = [f'<a href="{ui.addr("/memos/" + mid)}">{mark(name, words)}</a>' if here else mark(name, words) for mid, name, here in _notes_of(rows)]
    said = _times(_rids_of(rows))
    ic, state = _mark_of(issue)
    return (f'<article class="th-it th-i{" gone" if issue["state"] == "done" else ""}" id="wi-{n}" data-rid="wi-{n}" data-kind="issue" data-pick="0" '
            f'data-nav-item tabindex="-1"><b class="th-nb">{mark(f"#{n}", words)}</b><div class="th-bd"><h3 class="th-ti"><a class="th-hit" '
            f'href="{ui.addr(f"/issues/{n}")}">{mark(issue["title"], words)}</a></h3>'
            f'<p class="th-sr">{" · ".join(filter(None, (", ".join(came), said)))}</p></div>'
            f'<div class="th-en"><span class="th-is">{ic}<span>{state}</span></span></div></article>')


# ── 목록 ────────────────────────────────────────────────────────────────────


def _cut(rows, page, size, keep):
    """(쪽, 이 쪽의 것). 밀려 다음 쪽으로 넘어간 것도 화면에 있던 것(`keep`)이면 남긴다."""
    span = ui.page_span(len(rows), page, size)
    return span, rows[span["start"]:span["end"]] + [r for r in rows[span["end"]:] if keep(r)]


def done_list(memos_, view, words, now, page, size, stay=frozenset(), job_of=None, talk=lambda ref: ""):
    """「정리한 것」 → `(쪽, 묶음들의 HTML)`. 쪽은 주제로 나누고 머리는 쪽마다 다시 선다. 할 일은 그 메모의 끝 주제를 따라간다."""
    flat, todos, ids = [], {}, {}
    for m in memos_:
        if not m.open() and not any(memounits.uid(m.mid, u.key) in stay for u in m.units):
            continue
        hay = went._memo_title(m.mid, m.meta) + " " + day_words(_at(m.mid, m.meta), now)
        hits = [u for u in m.units if _hit(f"{u.title} {u.body} {hay}", words)]
        topics = [u for u in hits if u.kind != "todo"]
        todos[m.mid] = [u for u in hits if u.kind == "todo"]
        ids[m.mid] = [u for u in topics if not m.state.get(u.key) and u.key not in m.busy]
        flat += [(m, u) for u in topics] or ([(m, None)] if todos[m.mid] else [])
    span, shown = _cut(flat, page, size, lambda e: e[1] is not None and memounits.uid(e[0].mid, e[1].key) in stay)
    by, out = {}, []
    for m, u in shown:
        by.setdefault(m.mid, (m, []))[1].append(u)
    ends = {m.mid: u for m, u in flat}
    for mid, (m, topics) in by.items():
        out.append(group(mid, m.meta, [u for u in topics if u], todos[mid] if ends[mid] is topics[-1] else [], m.state, words, now, ids=ids[mid],
                         before=_before(view, m.meta), ok=view is not None, unfold=bool(words), busy=m.busy, job_of=job_of,
                         talk=talk))
    return span, "".join(out)


def issue_list(made, words, now, page, size, stay=frozenset()):
    """「이슈가 된 것」 → `(쪽, HTML, 걸린 이슈 번호)`. `made` 는 `View.made()` 라 이미 열린 것이 위다. 거르는 말은 행에 보이는 것에만 걸린다.
    번호는 쪽을 가르기 전의 것 모두다."""
    def hay(issue, rows):
        return " ".join((f"#{issue['id']}", issue["title"], *(name for _mid, name, _here in _notes_of(rows)),
                         *(day_words(at, now) + (" 통화" if call else "") for at, call in _ats(_rids_of(rows))[0])))
    hits = [(i, rows) for i, rows in made if not words or _hit(hay(i, rows), words)]
    span, shown = _cut(hits, page, size, lambda e: f"wi-{e[0]['id']}" in stay)
    out = ""
    for name, done in (("열린 것", False), ("닫힌 것", True)):
        mine = [e for e in shown if (e[0]["state"] == "done") == done]
        if mine:
            n = sum((i["state"] == "done") == done for i, _rows in hits)
            out += (f'<section class="th-g" data-g="{int(done)}"><div class="th-day th-mh"><h2>{name}</h2><span class="th-gm">{n:,}건</span></div>'
                    + "".join(_issue_row(i, rows, words) for i, rows in mine) + "</section>")
    return span, out, [i["id"] for i, _rows in hits]
