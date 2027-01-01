"""살펴보고 만들기 `/thoughts/make/<묶음>`(이슈 #20897 판 2, `specs/2027-01-01-ideas-batch-20897-design.md` 4절) — 고른 아이디어의 이슈 글을 사람이 읽고,
고치고, 빼고, 이슈로 만드는 화면의 서버 몫. 기록은 `ideabatch`, 만들기와 지우기는 `ideamake` 가 한다. 손맛은 `web/make.js` 다.

이슈는 사람이 여기서 눌러야 생긴다. 그래서 `POST /thoughts/make/<묶음>` 은 모두 사람 손만 받고, 만들기는 화면에 떠 있던 글의 요약값(`data-see`)이 지금
기록과 같을 때만 한다. 녹음의 글은 로그와 예외 글에 싣지 않는다."""
import contextlib
import datetime
import hashlib
import json
import sqlite3
import sys
import threading
import time

import ideabatch
import ideamake
import manylaunch
import meetings
import newissue
import repo_pick
import repos
import thoughts_page
import tidy
import tracker
import ui
import went

PATH = thoughts_page.PATH + "/make"
TITLE = "살펴보고 만들기"
MAX_BYTES = 1024 * 1024         # 글 한 건. 폼 글자로는 한글 한 자가 9바이트라 보통 상한(64KB)은 7천 자에서 막힌다
ROOM_S = 10.0                   # 세션 자리를 다시 재는 간격 — 글을 고칠 때마다 재지 않는다
DAYS = "월화수목금토일"
CSS = meetings._web("make.css")
JS = meetings._web("make.js")

BY_HAND = "하지 않았다. 이 단추는 사람이 화면에서 누른다"
MISSING = "없는 묶음이다. 다 만든 묶음은 14일 뒤 지워진다"
BROKEN = "기록을 읽지 못했다"
CHANGED = "화면을 연 뒤에 글이 바뀌었다. 다시 읽고 누른다"
OTHER = "다른 창에서 이 글을 고쳤다. 덮어쓰지 않았다"
UNSAID = "어느 글을 고친 것인지 알 수 없어 저장하지 않았다"
BLANK = "글이 비었다. 제목만으로 만든다"
MAKING = "만드는 중이라 고칠 수 없다"
RAW = "이 건은 받아쓴 그대로다"
ONWARD = "이어 온 글을 함께 담았다"
TEAM = "팀 이슈가 된다. 팀 기록은 지우지 못한다"
NOTHING = "이슈로 만들 것이 없다"


# ── 세션의 말 ───────────────────────────────────────────────────────────────


def words(room, n, first, norepo):
    """누르기 전의 말 `{"seg": 고른 것 줄의 칸, "foot": 아래 줄}`. `room` 은 `manylaunch.Seats` 나 그 꼴의 사전이고 `until` 은 이미 말로 지은 때다. `n` 은
    생길 이슈, `first` 는 처음 묶음의 건수, `norepo` 는 그 가운데 저장소를 안 고른 건. `web/make.js` 의 `seatWords` 와 같은 글을 낸다."""
    if not n:
        return {"seg": NOTHING, "foot": NOTHING}
    room = manylaunch.Seats(**room) if isinstance(room, dict) else room
    m = n - norepo
    now, later, never = manylaunch.split(room, m, first)
    head, made = f"이슈 {n}건 · ", f"이슈 {n}건이 생긴다. "
    if never or not m and first != 1 and room.state == "off":
        return {"seg": head + "세션은 안 뜬다", "foot": made + "이 관제소는 세션을 저절로 띄우지 않는다. 만들기만 된다"}
    if not m:
        return {"seg": head + "세션은 안 뜬다", "foot": made + "저장소를 골라야 세션이 뜬다"}
    if not later:
        seg, foot = f"세션 {m}", f"세션 {m}개가 지금 뜬다"
    elif room.state == "acct":
        seg = f"세션 {m} · 여유가 돌아오면"
        foot = f"세션 {m}개는 계정 여유가 " + (f"돌아오는 {room.until} 뒤에 뜬다" if room.until else "돌아오면 뜬다")
    elif room.state == "unknown":
        seg, foot = f"세션 {m} · 차례대로", f"세션 {m}개가 차례대로 뜬다. 지금 몇 개가 뜨는지는 알 수 없다"
    else:
        seg = f"세션 지금 {now}, 나중 {later}"
        if room.state == "stop":
            foot = f"세션은 지금 {now}개가 뜬다. 나머지 {later}개는 처리량 단계를 풀면 뜬다" if now else f"세션 {m}개는 처리량 단계를 풀면 뜬다"
        else:
            foot = f"세션은 지금 {now}개, {later}개는 자리가 나면 뜬다" if now else f"세션 {m}개는 자리가 나면 뜬다"
    return {"seg": head + seg, "foot": made + foot + (f". {norepo}건은 저장소가 없어 안 뜬다" if norepo else "")}


def _when(iso, now):
    """때를 말로 — 「오늘 18:05」·「월요일 09:00」·「1월 20일 09:00」. 모르거나 지났으면 빈 글. 서버가 지어 브라우저의 시간대와 상관없이 글이 같다."""
    try:
        at = datetime.datetime.fromisoformat(iso).astimezone()
    except (TypeError, ValueError):
        return ""
    today = datetime.datetime.fromtimestamp(now).astimezone()
    if at <= today:
        return ""
    days = (at.date() - today.date()).days
    return ("오늘" if not days else f"{DAYS[at.weekday()]}요일" if days < 7 else f"{at.month}월 {at.day}일") + f" {at:%H:%M}"


_ROOM = {"at": 0.0, "val": None}
_ROOM_LOCK = threading.Lock()


def _seats():
    """지금 세션이 몇 뜰 수 있나 `{"state", "free", "until"}`. 못 재면 「모른다」다."""
    with _ROOM_LOCK:
        if _ROOM["val"] is None or time.monotonic() - _ROOM["at"] >= ROOM_S:
            try:
                with contextlib.closing(tracker.connect()) as conn:
                    got = manylaunch.seats(conn)._asdict()
            except (sqlite3.Error, OSError) as e:
                print(f"[make] 세션 자리를 못 쟀다({type(e).__name__})", file=sys.stderr)
                got = {"state": "unknown", "free": None, "until": ""}
            _ROOM.update(at=time.monotonic(), val={**got, "until": _when(got["until"], time.time())})
        return dict(_ROOM["val"])


# ── 지금 어디까지 왔나 ──────────────────────────────────────────────────────


def _record(bid):
    """(지금 기록, 만드는 중인가). 없으면 `LookupError`, 못 읽으면 `ideabatch.Broken`."""
    if not ideabatch._known(bid) or ideabatch._read(bid) is None:
        raise LookupError("없는 묶음이다")
    run = ideabatch.running(bid)        # 기록보다 먼저 본다 — 뒤에 보면 그새 끝난 회차가 끊긴 것으로 보인다
    b = (None if run else ideabatch.refresh(bid)) or ideabatch._read(bid)
    if b is not None and not run and _torn(b):      # 둘 사이에 시작했을 수 있다
        run = ideabatch.running(bid)
        b = ideabatch._read(bid)
    if b is None:
        raise LookupError("없는 묶음이다")
    return b, run


def _torn(b):
    return any(not r["end"] for r in b["rounds"])


def _silent(b):
    """이슈는 생겼는데 세션을 띄우다 끊겨 말이 없는 건. 닫힌 회차는 `made` 로 본다 — 새 이슈 창에서 만든 건은 세션의 말이 없는 것이 맞다."""
    nos = {no for r in b["rounds"] if r["launch"] for no in (r["made"] if r["end"] else r["nos"])}
    return [it for it in b["items"] if it["no"] in nos and it["issue"] and it["ses"] in ideamake.UNSAID]


def _phase(b, run):
    left = ideabatch.left(b)
    if run:
        return "making"
    if any(it["state"] == "write" for it in left):
        return "writing"
    silent, last = _silent(b), b["rounds"][-1] if b["rounds"] else None
    if last and (last["cut"] or not last["end"]) and (left or silent):
        return "cut"
    if silent or last and any(it["why"] for it in left):       # 회차를 적기도 전에 멈췄으면 어느 단추였는지 몰라 다시 고르게 한다
        return "part"
    if left:
        return "ready"
    return "done" if any(it["issue"] for it in b["items"]) else "empty"


def _see(b):
    """화면에 떠 있는 것의 요약값 — 만들 글과 저장소, 마저 띄울 건. 누를 때 이것이 지금과 달라졌으면 사람이 못 읽은 것이 있다."""
    shown = [[it["no"], it["title"], it["body"], it["repo"]] for it in ideabatch.left(b)], [it["no"] for it in _silent(b)]
    return hashlib.sha256(json.dumps(shown).encode()).hexdigest()[:16]


# ── 그리기 ──────────────────────────────────────────────────────────────────


def _btn(label, attrs, fill=False, tag="button"):
    """큰 단추 하나. 화면에 채운 것은 하나뿐이고 부르는 쪽이 고른다."""
    kind = ' type="button"' if tag == "button" else ""
    return f'<{tag}{kind} class="btn{"" if fill else " ghost"}" {attrs}>{label}</{tag}>'


def _link(label, attrs):
    return f'<button type="button" class="im-lk" {attrs}>{label}</button>'


def _list_link(fill=False):
    return _btn("목록으로", f'href="{ui.addr(thoughts_page.PATH)}" data-do="list"', fill, "a")


def _issue(n):
    return f'<a href="{ui.addr(f"/issues/{n}")}">#{n}</a>'


def _text(body):
    """글을 줄마다 — `- ` 는 목록의 점, `(녹음 확인)` 은 칠한다."""
    out = ""
    for line in ui.esc(body).replace("(녹음 확인)", "<mark>(녹음 확인)</mark>").split("\n"):
        out += f'<span class="im-li">{line[2:]}</span>' if line.startswith("- ") else f'<span class="im-ln">{line}</span>'
    return out


def _line(icon, said, bad=False):
    return f'<p class="im-st{" im-bad" if bad else ""}">{ui.icon(icon)}<span>{said}</span></p>'


_SES = {"live": ("play_circle", "세션 뜸"), "wait": ("schedule", "자리를 기다림"), "acct": ("schedule", "계정 여유를 기다림"),
        "stop": ("schedule", "처리량 단계를 풀 때까지 기다림"), "none": ("circle", "세션 없이 만듦"), "norepo": ("circle", "저장소가 없어 세션은 안 뜸"),
        "fail": ("warning_amber", "세션이 아직 안 떴다")}


def _ses_line(b, it, run):
    """만든 건의 세션은 어떻게 됐나."""
    if it["why"] == manylaunch.UNKNOWN:
        return _line("warning_amber", it["why"], True)
    if it["ses"] in _SES:
        icon, said = _SES[it["ses"]]
        return _line(icon, said + (f'. {ui.esc(it["why"])}' if it["why"] else ""), it["ses"] == "fail")
    if it in _silent(b):
        return _line("schedule", "세션이 뜰 차례를 기다림") if run else _line("warning_amber", "세션을 띄우다 끊겼다", True)
    return _line("circle", "세션 없이 만듦" if any(it["no"] in r["nos"] for r in b["rounds"]) else "다른 자리에서 만들었다")


class _Shown:
    """한 번 그릴 때 건마다 함께 쓰는 것."""

    def __init__(self, b, run):
        self.b, self.run, self.phase, self.left = b, run, _phase(b, run), ideabatch.left(b)
        judged, self.team = newissue._pick_parts() or ((), {})
        self.names = {repos.NO_REPO: repos.NO_REPO_NAME, **{j["key"]: j["name"] for j in judged}}
        self.raw = [it for it in self.left if it["raw"]]
        self.quiet = bool(b["said"]) and len(self.raw) == len(self.left)        # 첫 줄이 이미 모두 받아쓴 그대로라고 했다
        # 지금 만드는 건 — 이 회차의 아직 안 된 첫 건
        nos = b["rounds"][-1]["nos"] if b["rounds"] and not b["rounds"][-1]["end"] else []
        self.queue = [it["no"] for it in self.left if not it["why"] and (it["no"] in nos or not nos)] if run else []
        self.now = self.queue[0] if nos and self.queue else 0
        self.view = None
        if self.left and not run:
            with contextlib.suppress(went.Broken, sqlite3.Error, OSError):      # 못 읽으면 「에도 들었다」만 빠진다
                self.view = ideabatch._view()

    def also(self, it):
        """이 건의 녹음이 이미 든 이슈들."""
        return list(dict.fromkeys(i["id"] for rid in it["rids"] for i in self.view.issues_of(rid))) if self.view else []


def _row(s, it):
    no, title = it["no"], ui.esc(it["title"])
    head = f'<article data-no="{no}" tabindex="0" class="im-it'
    if it["issue"]:
        return f'{head} im-made"><p class="im-no">{_issue(it["issue"])}</p><div class="im-tx"><h3>{title}</h3>{_ses_line(s.b, it, s.run)}</div></article>'
    if it["out"]:
        back = "" if s.run else _link("되돌리기", 'data-do="back"')
        return f'{head} im-out"><p><b>뺐다</b> {title}</p>{back}</article>'
    write = it["state"] == "write"
    say = ""
    if it["why"]:
        say = _line("warning_amber", f'못 만들었다. {ui.esc(it["why"])}', True)
    elif no == s.now:
        say = _line(ui.SPIN_ICON, "만드는 중")
    elif no in s.queue:
        say = _line("schedule", "차례를 기다림")
    elif write:
        say = _line("hourglass_top", "글 쓰는 중")
    said = [] if " ".join(it["body"].split()).startswith(it["title"]) else [it["title"]]        # 받아쓴 글의 제목은 그 글의 첫머리다 — 두 번 안 적는다
    body = (f'<p class="im-raw">{ui.esc(chr(10).join(filter(None, [*said, it["body"]])))}</p>' if write else
            f'<h3>{title}</h3><p class="im-body">{_text(it["body"])}</p>')
    notes = f'<p class="im-sub">{RAW}</p>' if it["raw"] and not write and not s.quiet else ""
    if not write and not it["body"].strip():
        notes += f'<p class="im-sub">{BLANK}</p>'
    if it.get("talk") and not write:        # 안 고른 녹음도 이 이슈로 간 것이 되어 함께 지워진다
        notes += f'<p class="im-sub">{ONWARD}</p>'
    if also := s.also(it):
        notes += f'<p class="im-sub">{", ".join(map(_issue, also))} 에도 들었다</p>'
    name = s.names.get(it["repo"], it["repo"]) if it["repo"] else "저장소 고르기"
    repo = (f'<button type="button" class="im-rb{"" if it["repo"] else " im-need"}" data-do="repo" data-repo="{ui.esc(it["repo"])}"{" disabled" if s.run else ""}>'
            f'{ui.icon("source")}<span>{ui.esc(name)}</span>{ui.icon("expand_more")}</button>'
            + (f'<p class="im-sub">{TEAM}</p>' if it["repo"] in s.team else ""))
    acts = "" if s.run else ("" if write else _link("고치기", 'data-do="edit"')) + _link("빼기", 'data-do="out"')
    edit = "" if s.run or write else (f' data-sum="{ideabatch.mark(it)}" data-seed="b-{s.b["id"]}-{no}" data-title="{title}" data-body="{ui.esc(it["body"])}"')
    return (f'{head}{" im-err" if it["why"] else ""}{" im-write" if write else ""}"{edit}>{say}<div class="im-tx">{body}{notes}</div>'
            f'<div class="im-rp">{repo}</div><div class="im-ac">{acts}</div></article>')


def _lead(s):
    b, n = s.b, len(s.left)
    made, silent = sum(bool(it["issue"]) for it in b["items"]), len(_silent(b))
    icon, acts, bad = "sticky_note_2", "", s.phase in ("cut", "part")
    if s.phase == "making":
        icon, said = ui.SPIN_ICON, "이슈를 만드는 중이다. 화면을 떠나도 끝까지 만든다."
    elif s.phase == "writing":
        icon, said = "hourglass_top", "글을 쓰는 중이다. 보통 1~3분 걸린다. <b>이슈는 아직 없다.</b> 이 화면을 떠나도 계속 쓴다."
        acts = _link("기다리지 않고 받아쓴 그대로", 'data-do="raw"')
    elif s.phase == "cut":
        said = "<b>만들다 끊겼다.</b> " + ("안 된 것만 다시 만든다." if n else "이슈는 모두 생겼고 안 뜬 세션만 띄운다.")
    elif s.phase == "part" and n:
        said = (f"<b>{made}건은 만들었고 {n}건은 못 만들었다.</b>" if made else f"<b>{n}건을 못 만들었다.</b>") + " 다시 해도 만든 것이 또 생기지 않는다."
    elif s.phase == "part":
        said = f"<b>이슈는 모두 생겼고 세션 {silent}개를 못 띄웠다.</b> 다시 해도 이슈가 또 생기지 않는다."
    elif s.phase == "done":
        icon, said = "check", f"<b>이슈 {made}건을 만들었다.</b>"
    elif s.phase == "empty":
        said = "<b>모두 뺐다.</b> 되돌리면 다시 만들 수 있다. 녹음은 그대로 있다."
    else:
        bad = bool(b["said"])
        said = (f'<b>{"글을 못 썼다." if s.quiet else "글을 다 쓰지 못했다."}</b> {ui.esc(b["said"])}. 이대로 만들어도 된다.' if bad else
                f"<b>{made}건은 이미 이슈다.</b> 나머지는 읽고 아래 단추를 누르면 생긴다." if made else
                "<b>이슈는 아직 없다.</b> 읽고 아래 단추를 누르면 생긴다.")
        if bad or s.raw:
            edited = sum(it["edited"] for it in s.left)
            acts = _link("글 다시 쓰기", f'data-do="rewrite" data-reader="{ui.esc(tidy.reader()["key"])}"' + (f' data-edited="{edited}"' if edited else ""))
    gone = f'<p class="im-sub">고른 것 가운데 {b["gone"]}건은 이미 이슈이거나 글이 없어 빠졌다</p>' if b["gone"] else ""
    return (f'<p class="im-ld{" im-bad" if bad else ""}">{ui.icon("warning_amber" if bad else icon)}<span>{said}</span></p>{gone}'
            + (f'<div class="im-acts">{acts}</div>' if acts else ""))


def _done_words(b):
    """만든 뒤 아래 줄 — 세션이 몇 떴고 몇이 무엇을 기다리나."""
    got = [it["ses"] for it in b["items"] if it["issue"]]
    said = [f"{'세션 ' if not k else ''}{n}개{rest}" for k, (n, rest) in enumerate(
        (got.count(key), rest) for key, rest in (("live", "가 떴다"), ("wait", "는 자리를 기다린다"), ("acct", "는 계정 여유를 기다린다"),
                                                ("stop", "는 처리량 단계를 풀면 뜬다"), ("fail", "는 아직 안 떴다")) if key in got)]
    return ". ".join(said) or "세션은 띄우지 않았다"


def _foot(s):
    b, n = s.b, len(s.left)
    made, many = sum(bool(it["issue"]) for it in b["items"]), f"{n}건 " if n > 1 else ""
    if s.phase == "making":
        return f"만드는 중 {made}/{made + n}", _list_link() + _btn("만드는 중", 'aria-busy="true" disabled', True)
    if s.phase == "writing":
        return "다 써지면 아래에서 만든다", _list_link() + _btn(f"{many}만들고 세션 시작", "disabled", True)
    if s.phase == "done":
        return _done_words(b), _list_link(True)

    def go(label, nos, launch, fill, on=True):
        return _btn(label, f'data-do="go" data-nos="{",".join(map(str, nos))}" data-launch="{int(launch)}"' + ("" if on else " disabled"), fill)
    nos = [it["no"] for it in s.left]
    if s.phase in ("cut", "part"):
        silent = [it["no"] for it in _silent(b)]
        label = f"안 된 {n}건 다시 만들기" if n else f"안 뜬 세션 {len(silent)}개 띄우기"
        return (f"만든 {made}건은 그대로 둔다" if made else "이미 생긴 이슈가 있으면 그것을 쓴다",
                _list_link() + go(label, sorted(nos + silent), bool(silent) or b["rounds"][-1]["launch"], True))
    norepo = sum(not it["repo"] for it in s.left)
    room = _seats() if n else {"state": "ok", "free": 0, "until": ""}
    up = n > norepo and (b["n"] == 1 or room["state"] != "off")       # 하나라도 뜨거나 줄에 선다
    first = up and newissue._person_settings()["newissue.primary"] == "launch"
    return words(room, n, b["n"], norepo)["foot"], (go("만들기만", nos, False, not first, bool(n)) + go(f"{many}만들고 세션 시작", nos, True, first, up))


def strip(batches, now):
    """녹음을 지우기까지의 줄 — 묶음마다 하나. 셀 것이 없는 묶음은 줄이 없다. 아직 못 본 것(`new`)은 숨은 줄이다 — 설정이 「눌러야 지운다」일 수 있어
    「본 것」을 적기 전에는 지운다고 말하지 않는다."""
    out = ""
    for b in batches:
        got = ideamake.countdown(b, now) if b else None
        if got is None:
            continue
        state, n, left, act, more = got["state"], got["n"], got["left"], "", ""
        if state == "new":
            said, more = "", " hidden"
        elif state == "count":
            said = (f'<b>녹음 {n}건을 ' + (f"<span data-sec>{left}</span>초 뒤" if left else "곧") + " 지운다.</b> 이슈는 남는다")
            act, more = ("keep", "남겨 두기"), f' data-left="{left}" data-all="{max(ideamake._secs() or 0, left)}"'
        elif state == "kept":
            said, act = f"녹음 {n}건을 남겨 두었다", ("wipe", "지금 지우기")
        else:
            said = ". ".join(([f"녹음 {n}건을 지웠다"] if n else []) + ([f'녹음 {got["stay"]}건은 남겼다'] if got["stay"] else [])) + ". 이슈는 그대로다"
        out += (f'<div class="im-soon" data-soon="{state}" data-bid="{b["id"]}"{more}><p>{said}</p>'
                + (f'<button type="button" class="btn sm ghost" data-do="{act[0]}">{act[1]}</button>' if act else "") + "</div>")
    return out


def _body(b, run):
    """`frag=1` 과 모든 누름이 받는 몸통. `data-part` 넷으로 나뉜다."""
    s, now = _Shown(b, run), time.time()
    got = ideamake.countdown(b, now)
    seen = ' data-seen="1"' if not run and (_torn(b) or got and got["state"] == "new") else ""
    said, acts = _foot(s)
    cols = '<div class="im-hd" aria-hidden="true"><span>제목</span><span>글</span><span>저장소</span></div>' if s.left else ""      # 넓은 화면에서만 보인다
    parts = {"lead": _lead(s), "list": cols + "".join(_row(s, it) for it in b["items"]), "strip": strip([b], now),
             "foot": f'<p>{ui.esc(said)}</p><div class="im-b2">{acts}</div>'}
    lead, rows, soon, foot = (f'<div class="im-{name}" data-part="{name}"' + (' role="region" aria-label="만들기" tabindex="-1"' if name == "foot" else "")
                              + f">{html}<!--/{name}--></div>" for name, html in parts.items())
    return (f'<div class="im-b" data-phase="{s.phase}" data-bid="{b["id"]}" data-see="{_see(b)}"{seen}>{lead}{rows}'
            f'<div class="im-dock">{soon}{foot}</div></div>')


def _sheet():
    """저장소를 고르는 판 — 건마다 같은 것 하나를 쓴다. 고른 표시와 「안 고른 나머지도」의 켜짐은 스크립트가 맞춘다."""
    judged, team = newissue._pick_parts() or ([], {})
    return ('<dialog class="im-sheet" data-im-repos aria-label="저장소"><h2>저장소</h2>'
            '<label class="im-also" data-also><input type="checkbox" checked><span>안 고른 나머지도 같은 곳으로</span></label>'
            + repo_pick.options(judged, None, tails=team, name="im-repo") + "</dialog>")


# ── 주소 ────────────────────────────────────────────────────────────────────


def get(path, q, token=""):
    """GET `/thoughts/…` — 이 화면과 세션 자리를 가르고 나머지는 녹음의 소리(`thoughts_page.sound`)다. 접두는 겹쳐 등록하지 못한다."""
    if not path.startswith(PATH + "/"):
        return thoughts_page.sound(path, q, token)
    bid = path[len(PATH) + 1:]
    if bid == "room":
        return thoughts_page._json(200, _seats())
    try:
        b, run = _record(bid)
    except LookupError:
        return 404, ui.not_found_page(path), None
    except ideabatch.Broken:
        said = ui.alert(BROKEN, "녹음은 그대로 있다. 아이디어에서 다시 고르면 새로 만들 수 있다")
        return 500, said if q.get("frag") else ui.page(TITLE, said, active=thoughts_page.PATH), None
    body = _body(b, run)
    if q.get("frag"):
        return 200, body, None
    return 200, ui.page(TITLE, f'<style>{ui.REPOPICK_CSS}{CSS}</style><div class="im" id="im" data-url="{ui.addr(f"{PATH}/{bid}")}">{ui.hidden("token", token)}'
                        f'<div data-im-body>{body}</div>{_sheet()}</div><script>{JS}</script>', active=thoughts_page.PATH), None


def post_start(path, form, token=""):
    """POST /thoughts/make — `pick`(여럿, 목록 차례)·`many`(each·one)·`who`(화면의 `data-reader`) → `{"id", "href"}`. 거절이면 409
    `{"error", "message", …}`, 계정이 바뀌었으면 `who_html` 도. 이슈는 안 생긴다. 처음 저장소는 보는 저장소다."""
    many, who = ((form.get(key) or [""])[0] for key in ("many", "who"))
    if many not in ideabatch.MANY:
        return thoughts_page._json(400, {"error": "many", "message": "몇 건으로 만들지 고르지 않았다"})
    judged, _team = newissue._pick_parts() or ((), {})
    try:
        bid = ideabatch.start(form.get("pick", []), many, who, newissue.scope_pick(judged, ui.shown_scope()))
    except tidy.NoTidy as e:
        return thoughts_page._json(409, _refused(e))
    return thoughts_page._json(200, {"id": bid, "href": ui.addr(f"{PATH}/{bid}")})


def _refused(e):
    more = {"who_html": thoughts_page.who_html(e.extra["reader"], thoughts_page._now())} if "reader" in e.extra else {}
    return {"error": e.word, "message": e.message, **e.extra, **more}


def _no(form):
    """건의 번호, 없거나 수가 아니면 0."""
    return thoughts_page._num((form.get("no") or [""])[0]) or 0


def _edit(b, form):
    """(코드, 더할 답). `sum` 은 고치기 시작한 글의 `data-sum` 이고, 그것이 오면 제목과 글을 함께 저장하는 것이다 — 콘솔은 빈 칸을 안 넘겨서
    다 지운 글이 「안 고침」으로 읽힌다. `sum` 없이 온 글은 다른 창의 글을 말없이 덮으니 안 받는다. 저장소만 바꿀 때는 `sum` 이 없어도 된다."""
    got = {key: form[key][0].replace("\r\n", "\n") for key in ("title", "body", "repo", "sum") if form.get(key)}
    was = got.pop("sum", "")
    if was:
        got = {"title": "", "body": "", **got}
    no, bare = _no(form), not was and ("title" in got or "body" in got or "repo" not in got)        # 글을 고치면서 무엇을 고친 것인지 안 적었다
    if not bare and ideabatch.edit(b["id"], no, fill=bool(form.get("fill")), was=was, **got):
        return 200, {}
    now, text = ideabatch.load(b["id"]) or b, bare or "title" in got or "body" in got
    it = ideamake._item(now, no)
    if it is None:
        return 409, {"message": "없는 건이다"}
    if it["issue"]:
        return 409, {"message": f'이미 이슈 #{it["issue"]} 가 됐다. 이슈에서 고친다'}
    if ideabatch.running(b["id"]):
        return 409, {"message": MAKING}
    if text and it["state"] == "write":
        return 409, {"message": "글을 쓰는 중이라 고칠 수 없다"}
    if "title" in got and not got["title"].strip():
        return 409, {"message": "제목이 비었다. 저장하지 않았다"}
    if bare or was and was != ideabatch.mark(it):
        return 409, {"message": UNSAID if bare else OTHER, "now": {"title": it["title"], "body": it["body"], "sum": ideabatch.mark(it)}}
    return 409, {"message": "고치지 못했다. 다시 눌러 본다"}


def _put(out):
    def run(b, form):
        if ideabatch.edit(b["id"], _no(form), out=out):
            return 200, {}
        return 409, {"message": MAKING if ideabatch.running(b["id"]) else "이미 이슈가 됐거나 없는 건이다"}
    return run


def _go(b, form):
    """만들기. 도는 중이거나 이미 다 된 것이면 200 으로 지금을 준다 — 답을 잃고 다시 누른 것이다. 화면에 떠 있던 것과 다르면 안 만든다."""
    launch = (form.get("launch") or [""])[0] == "1"
    nos = {n for v in form.get("no", []) for n in map(thoughts_page._num, v.split(",")) if n}
    asked = [it for it in b["items"] if it["no"] in nos]
    if not asked:
        return 409, {"message": NOTHING}
    silent = [it["no"] for it in _silent(b)] if launch else []
    if ideabatch.running(b["id"]) or all(it["issue"] and it["no"] not in silent for it in asked):
        return 200, {}
    see = (form.get("see") or [""])[0]
    if see != _see(b):
        return 409, {"message": CHANGED}
    todo = [it["no"] for it in asked if it["no"] in silent or not (it["issue"] or it["out"] or it["state"] == "write")]
    if not todo:
        return 409, {"message": NOTHING}
    if ideamake.go(b["id"], todo, launch, lambda now: see == _see(now)) is None:
        return 409, {"message": CHANGED}
    with _ROOM_LOCK:
        _ROOM["val"] = None
    return 200, {}


def _raw(b, form):
    return (409, {"message": BROKEN}) if ideabatch.raw(b["id"]) is None else (200, {})


def _rewrite(b, form):
    """글 다시 쓰기. 지금 글이 새 글로 바뀌니, 화면에 떠 있던 것과 다르면 안 쓴다 — 그새 다른 창에서 고친 글은 이 창이 묻지 않았다."""
    see = (form.get("see") or [""])[0]
    try:
        fine = ideabatch.rewrite(b["id"], (form.get("who") or [""])[0], lambda now: see == _see(now))
    except tidy.NoTidy as e:
        return 409, _refused(e)
    return (200, {}) if fine else (409, {"message": CHANGED})


def _seen(b, form):
    return (409, {"message": BROKEN}) if ideamake.seen(b["id"]) is None else (200, {})


def _keep(b, form):
    return (200, {}) if ideamake.keep(b["id"]) else (409, {"message": "이미 지웠거나 남겨 둘 녹음이 없다"})


def _wipe(b, form):
    why = ideamake.wipe_now(b["id"]).get("why", "")
    return 409 if why == ideamake.NOT_READ else 200, {"message": why} if why else {}


_DO = {"edit": _edit, "out": _put(True), "back": _put(False), "go": _go, "raw": _raw, "rewrite": _rewrite, "seen": _seen, "keep": _keep, "wipe": _wipe}


def takes(path):
    """`POST /thoughts/make/<묶음>` 의 주소인가. 녹음의 동작(`/thoughts/<녹음>/text` 등)과 겹치는 이름은 뺀다 — 묶음 번호가 아니다."""
    bid = path[len(PATH) + 1:] if path.startswith(PATH + "/") else ""
    return bool(bid) and "/" not in bid and bid not in ("text", "again", "delete")


def post(path, form, token=""):
    """POST /thoughts/make/<묶음> — `do` 와 그 몫의 칸. 답은 `{"ok", "message"?, "html": 몸통, "strip"}` 이고 됐든 안 됐든 지금 몸통을 싣는다. 사람의
    화면만 부른다 — 세션이 치면 이슈를 만들거나 녹음을 지우는 데 사람이 빠진다."""
    def say(code, more):
        return thoughts_page._json(code, {"ok": code == 200, **more})
    if not tracker.by_hand_now():
        return say(403, {"message": BY_HAND})
    bid, do = path[len(PATH) + 1:], _DO.get((form.get("do") or [""])[0])
    if do is None:
        return say(400, {"message": "모르는 동작이다"})
    try:
        b, _run = _record(bid)
        code, more = do(b, form)
        b, run = _record(bid)
    except LookupError:
        return say(404, {"message": MISSING})
    except ideabatch.Broken:
        return say(409, {"message": BROKEN})
    return say(code, {**more, "html": _body(b, run), "strip": strip([b], time.time())})
