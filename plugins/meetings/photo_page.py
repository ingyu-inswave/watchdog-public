"""찍은 사진의 화면(이슈 #20792) — 회의록의 사진 카드와 머리의 물음, 사진 메모 한 장, 목록의 줄, 그리고 그 단추가 부르는 동작.

글과 꼴의 정본은 `specs/2027-01-01-photo-note-20792-mockups/decisions.md` 다. 어디에 붙는지는 `photofit`, 글로 옮기기는 `photoread` 가 정하고
여기서는 읽어서 그린다. 회의록과 목록과 알림은 사진을 못 읽어도 서야 하므로 거기 끼는 것(`card`·`ask_lines`·`list_rows` 들)은 던지지 않는다.

단추의 표식은 `data-act` 이고 `data-ph`(묶음)와 `data-n`(사진 번호)이 어느 것인지 말한다. 한 번 눌러 끝나는 동작(붙이기, 아니다, 메모로 두기,
옮기기, 삭제)은 폼이라 스크립트 없이도 된다 — 폼은 `page=1` 을 실어 답을 화면으로 받는다. 스크립트(`web/photoadd.js`·`web/photos.js`)가 읽는 것은 카드의
`data-mid`(붙은 회의록)·`data-again`(글로 옮길 수 있다), 사진의 `data-read`·`data-at`·`data-edited`·`data-sum`(보이는 글의 지문), 표식째의 글 `[data-raw]` 다. 답의
주소(`go`)에는 접두가 없다."""
import datetime
import json
import pathlib
import re
import time

import apprec
import join_page
import joinfile
import meetings
import photofit
import photoread
import photos
import ui

ADD_CSS, CSS = meetings._web("photoadd.css"), meetings._web("photos.css")
ADD_JS, JS = meetings._web("photoadd.js"), meetings._web("photos.js")
CACHE = (("X-Content-Type-Options", "nosniff"), ("Cache-Control", "private, max-age=31536000, immutable"))      # 받은 사진은 안 바뀐다
BRIEF = (CACHE[0], ("Cache-Control", "private, max-age=300"))
NEAR_MAX = 50                       # 옮길 회의록의 줄. 그 밖은 찾아서 고른다
CLOSE_S = 3600                      # 찍은 때와 이만큼 안이면 얼마나 떨어졌는지 말한다 — `photos.near` 의 가장 긴 값이다
THUMBS = 3                          # 물음 줄에 서는 작은 사진
FAIL_WHY = "사진을 읽던 세션이 끝까지 못 갔다"
MARK_LEFT = "옮긴 사진의 글이 요약에 남아 있다"
_AT_FORM = "%Y-%m-%dT%H:%M:%S"
_MARK_RE = re.compile(re.escape(photos.UNREAD) + "|" + photos._GUESS_RE.pattern)
_NUM_RE = re.compile(r"[1-9][0-9]?")
_safe = join_page._safe


# ── 글 ────────────────────────────────────────────────────────────────────

def _day(at, now=None):
    """「1월 4일」, 올해가 아니면 해까지."""
    year = "" if int(at[:4]) == (now or datetime.datetime.now()).year else f"{int(at[:4])}년 "
    return f"{year}{int(at[5:7])}월 {int(at[8:10])}일"


def _long(at):
    return f"{_day(at)} {at[11:16]}"


def _mins(sec):
    return f"{max(1, round(abs(sec) / 60))}분"


def _shots(recs):
    return sum(len(r["shots"]) for r in recs)


def _name(mid):
    meta = meetings.load_meta(mid)
    return meetings._subject_of(mid, meta) or meta.get("title") or "회의록" if meta else ""


def _since(rec, row):
    """녹음을 켠 뒤 찍기까지의 초. 켜기 전이면 음수다."""
    return (datetime.datetime.strptime(rec["at"], _AT_FORM) - datetime.datetime.strptime(row["start"], _AT_FORM)).total_seconds()


def _when(rec, row):
    """그 녹음과 찍은 때의 사이 한 문장(마침표 없이) — 끝을 모르거나 멀면 빈 글. 누르기 전에 어느 회의인지 가르는 말이다."""
    gap = row["gap"]
    if not row["end"] or gap is None or abs(gap) > CLOSE_S:
        return ""
    return f"찍기 {_mins(gap)} 전에 끝났다" if gap > 0 else f"녹음을 켜기 {_mins(gap)} 전에 찍었다" if gap < 0 else "찍을 때 녹음 중이었다"


def _row_say(rec, row):
    """`M43 · 14:05 ~ 14:58 · 찍기 4분 전에 끝났다` — 찍은 날의 회의가 아니면 날짜가 선다."""
    span = ""
    if row["start"]:
        day = "" if row["start"][:10] == rec["at"][:10] else _day(row["start"]) + " "
        span = f"{day}{row['start'][11:16]}" + (f" ~ {row['end'][11:16]}" if row["end"] else " 시작")
    said = "지금 여기 붙어 있다" if row["here"] else _when(rec, row)
    return " · ".join(filter(None, (f"M{row['no']}" if isinstance(row["no"], int) else "", span, said)))


def words_html(words, pid, n):
    """옮긴 글 — 못 읽은 곳은 누르는 조각, 헷갈린 낱말은 밑줄과 물음표다. 그 밖은 글자 그대로다. `data-i` 는 그 조각이 이 글의 몇째
    못 읽은 곳인가다."""
    seen = [0]

    def mark(m):
        if m.group(1) is not None:
            return f'<span class="ph-q">{m.group(1)}(?)</span>'
        seen[0] += 1
        return (f'<button type="button" class="ph-gap" data-act="gap" data-ph="{pid}" data-n="{n}" data-i="{seen[0] - 1}"'
                ' aria-label="못 읽음, 눌러서 적기">못 읽음</button>')
    return _MARK_RE.sub(mark, ui.esc(words))


def _st(icon, word, cls="mut"):
    return f'<span class="ph-st {cls}">{icon}{ui.esc(word)}</span>'


# ── 단추 ──────────────────────────────────────────────────────────────────

def _btn(act, pid, label, icon="", n=None, cls="ph-out"):
    """스크립트가 받는 단추."""
    num = "" if n is None else f' data-n="{n}"'
    return f'<button type="button" class="btn sm {cls}" data-act="{act}" data-ph="{pid}"{num}>{icon}{ui.esc(label)}</button>'


def _form(act, verb, pid, token, label, fields=(), icon="", cls="ph-out", n=None, body=""):
    """누르면 끝나는 단추 하나짜리 폼. `fields` 는 `[(이름, 값)]`, `body` 를 주면 그것이 단추의 속이다."""
    hidden = "".join(ui.hidden(k, v) for k, v in (("token", token), ("page", "1"), *fields))
    mid = "".join(f' data-mid="{ui.esc(v)}"' for k, v in fields if k in ("to", "mid"))
    num = "" if n is None else f' data-n="{n}"'
    return (f'<form action="{ui.base()}/photos/{pid}/{verb}" method="post">{hidden}'
            f'<button type="submit" class="{"" if body else "btn sm "}{cls}" data-act="{act}" data-ph="{pid}"{num}{mid}>{body or icon + ui.esc(label)}</button></form>')


def _pick(pid, label):
    return _btn("move", pid, label)


def _again(rec, shot, token, label, icon=""):
    """그 사진을 글로 옮긴다 — Claude 를 안 쓰는 관제소에는 없다."""
    return _form("again", "again", rec["id"], token, label, [("n", shot["n"])], icon, n=shot["n"]) if photoread.can() else ""


def _line(icon, bold, more, cls="mut"):
    return join_page._line(icon, bold, more, cls=cls)


# ── 사진 카드 ─────────────────────────────────────────────────────────────

def _shot(rec, shot, i, token, first=False):
    """사진 하나와 그 글. `i` 는 카드에서 몇째인가이고 `data-n` 은 묶음의 번호다. `wait` 인 사진에는 설정과 상관없이 「글로 옮기기」가 선다 —
    받은 직후에 콘솔이 멈춘 묶음은 아무도 다시 띄우지 않는다."""
    pid, n, read = rec["id"], shot["n"], shot["read"]
    words = photos.text(pid, n) if read == "done" else ""
    write = _btn("edit", pid, "직접 적기", ui.icon("edit"), n)
    body, acts = "", ""
    if read == "run":
        state = _st(ui.icon("hourglass_top"), "글로 옮기는 중")
    elif read == "fail":
        why = str((rec.get("run") or {}).get("why") or FAIL_WHY).rstrip(". ")
        state, body = _st(ui.icon("warning"), "글로 못 옮겼다", "bad"), f'<p class="ph-tx">{ui.esc(why)}. 사진은 그대로 있다.</p>'
        acts = _again(rec, shot, token, "다시 옮기기", ui.icon("replay")) + write
    elif read == "none":
        state = _st(ui.icon("info"), "글자가 없다")
        body, acts = '<p class="ph-tx ph-m">그림만 있다고 봤다. 글이 있으면 직접 적는다.</p>', write
    elif read == "wait":
        state, acts = _st(ui.icon("info"), "아직 글로 안 옮겼다"), _again(rec, shot, token, "글로 옮기기") + write
    else:
        lost, unsure = photos.marks(words)
        said = " · ".join(filter(None, (f"못 읽은 곳 {lost}" if lost else "", f"헷갈린 곳 {unsure}" if unsure else "")))
        state = (_st(ui.icon("edit"), "사람이 고쳤다", "ok") if shot["edited"] else _st(ui.icon("priority_high"), said, "need") if said
                 else _st(ui.icon("check_circle"), "글로 옮겼다", "ok"))
        body = f'<div class="ph-tx">{words_html(words, pid, n)}</div><div data-raw hidden>{ui.esc(words)}</div>'
        acts = _btn("edit", pid, "글 고치기", ui.icon("edit"), n) + (_btn("copy", pid, "글 복사", ui.icon("content_copy"), n) if words.strip() else "")
    hint = '<span class="ph-hint"> · 누르면 크게</span>' if first else ""
    return (f'<div class="ph-one" data-ph="{pid}" data-n="{n}" data-read="{read}" data-at="{ui.esc(shot["at"][11:16])}" data-sum="{photos.sum_of(words)}"{" data-edited" if shot["edited"] else ""}>'
            f'<a class="ph-pic" href="{ui.base()}/photos/{pid}/{n}.jpg" data-act="cmp" data-ph="{pid}" data-n="{n}" aria-label="사진 {i} 크게 보고 글과 견주기">'
            f'<img src="{ui.base()}/photos/{pid}/{n}s.jpg" alt="" width="240" height="180" loading="lazy" decoding="async"></a>'
            f'<div class="ph-hd"><b>사진 {i}</b><span class="ph-m">{ui.esc(shot["at"][11:16])}{hint}</span>{state}</div>'
            f'<div class="ph-in">{body}{f"""<div class="ph-acts">{acts}</div>""" if acts else ""}</div></div>')


def _sets(recs, token, foot):
    """카드의 머리와 묶음들. `foot(rec)` 은 묶음 끝의 줄이다 — 옮기는 것은 함께 찍은 것째다."""
    out, i = [], 0
    for rec in recs:
        ones = []
        for shot in rec["shots"]:
            i += 1
            ones.append(_shot(rec, shot, i, token, first=i == 1))
        out.append(f'<div class="ph-set" data-ph="{rec["id"]}">{"".join(ones)}{foot(rec)}</div>')
    times = [r["at"][11:16] for r in recs]
    said = times[0] + (f" ~ {times[-1]}" if times[-1] != times[0] else "") + " 찍음"
    if any(s["read"] == "run" for r in recs for s in r["shots"]):
        said = "글로 옮기는 데 1~2분 걸린다. 닫아도 된다"
    notes = dict.fromkeys(str(r["run"]["note"]) for r in recs if (r.get("run") or {}).get("note"))      # 고른 모델이나 effort 를 바꿔 띄웠다
    head = " · ".join([said, *notes])
    return f'<div class="ph-top"><h3>사진 {_shots(recs)}장</h3><span class="ph-m">{ui.esc(head)}</span></div>{"".join(out)}'


def _card(body, mid=""):
    return (f'<section class="card ph-card" id="photos" tabindex="-1" data-mid="{ui.esc(mid)}"{" data-again" if photoread.can() else ""}>'
            f'{body}</section>')


def _foot(words, act):
    return f'<div class="ph-foot"><span class="ph-m">{ui.esc(words)}</span>{act}</div>'


def _summed(rec, mid, meta):
    """요약이 이 글을 읽었나의 한 줄. 정리하는 중이거나 글이 된 것이 없으면 말할 것이 없다."""
    if (meta or {}).get("status") != "완료":
        return ""
    if mid in (rec.get("sum") or ()) and not (photoread.stale(rec, mid) and photos.words_of(rec)):      # 읽은 뒤에 고친 글은 요약이 모른다
        return "요약은 이 글도 함께 읽고 썼다."
    return "요약에는 이 글이 안 들었다. 재정리하면 함께 읽는다." if photos.words_of(rec) else ""


def _left_line(mid, token):
    return (f'<div class="ph-foot"><span class="ph-m">{MARK_LEFT}</span><form action="{ui.base()}/meetings/{ui.esc(mid)}/rerun" method="post">'
            f'{ui.hidden("token", token)}<button type="submit" class="btn sm ph-out" data-act="retidy" data-mid="{ui.esc(mid)}">재정리</button></form></div>')


@joinfile.once()
def card(mid, token):
    """회의록의 사진 카드. 붙은 것도 남은 말도 없으면 `""`."""
    def make():
        recs, meta = photofit.on(mid), meetings.load_meta(mid)
        body = _sets(recs, token, lambda r: _foot(_summed(r, mid, meta), _btn("move", r["id"], "다른 곳으로 옮기기", ui.icon("move_item")))) if recs else ""
        if photofit.left_behind(mid):
            body += _left_line(mid, token)
        return _card(body, mid) if body else ""
    return _safe(make, "")


def _memo_card(rec, token):
    def foot(r):
        if all(s["read"] == "run" for s in r["shots"]):         # 채울 글이 아직 없다
            return ""
        return _foot("찍은 글을 새 이슈 창에 채운다. 사진도 함께 붙는다.", _btn("issue", r["id"], "이슈로", ui.icon("add_task")))
    return _card(_sets([rec], token, foot))


def frag(pid, token):
    """그 묶음이 지금 서는 카드 — 스크립트가 옮기는 동안과 고친 뒤에 `#photos` 를 이것으로 간다. 없는 묶음이면 `""`."""
    rec = photos.load(pid)
    if rec is None:
        return ""
    mid = photofit.home(rec)
    return card(mid, token) if mid else _memo_card(rec, token)


# ── 회의록에 끼는 것 ──────────────────────────────────────────────────────

def count(mid):
    """그 회의록에 보이는 사진의 장수."""
    return _safe(lambda: _shots(photofit.on(mid)), 0)


def _pics(rec):
    """물음 줄의 작은 사진 — 누르면 견주고, 스크립트가 없으면 사진 메모로 간다."""
    imgs = "".join(f'<img src="{ui.base()}/photos/{rec["id"]}/{s["n"]}s.jpg" alt="" width="72" height="56" loading="lazy" decoding="async">'
                   for s in rec["shots"][:THUMBS])
    more = f'<span class="ph-m">+{len(rec["shots"]) - THUMBS}</span>' if len(rec["shots"]) > THUMBS else ""
    return (f'<a class="ph-thm" href="{ui.base()}/photos/{rec["id"]}" data-act="cmp" data-ph="{rec["id"]}" data-n="{rec["shots"][0]["n"]}"'
            f' aria-label="사진 {len(rec["shots"])}장 보기">{imgs}{more}</a>')


def _doubt(rec, row, alone=True):
    """그 회의록에 묻는 까닭. 하나뿐인데(`alone`) 녹음을 막 켰을 때 찍었으면 앞 회의의 것일 수 있다고 말한다."""
    if row is None or not row["start"]:
        return ""
    since = _since(rec, row)
    if since < 0:
        return f"녹음을 켜기 {_mins(since)} 전에 찍었다."
    if since < photofit.EDGE_S:
        return f"녹음을 켠 지 {_mins(since)} 만에 찍었다." + (" 앞 회의의 것일 수 있다." if alone else "")
    if not row["end"]:
        return ""
    return f"이 녹음이 끝나고 {_mins(row['gap'])} 뒤에 찍었다." if row["gap"] else "찍을 때 녹음 중이었다."


@joinfile.once()
def ask_lines(mid, token):
    """회의록 머리의 물음 — 이 회의의 것인지 물을 묶음마다 하나. 없으면 `""`."""
    def make():
        out = ""
        for rec in photofit.asking(mid):
            rows = {r["mid"]: r for r in photofit.near_rows(rec)}
            more = len(photofit.verdict(rec)["mids"]) - 1
            say = _doubt(rec, rows.get(mid), alone=not more) + (f" 맞는 회의록이 {'하나' if more == 1 else f'{more}개'} 더 있다." if more else "")
            pid = rec["id"]
            out += (_line(ui.icon("photo_camera"), f"{rec['at'][11:16]} 에 찍은 사진 {len(rec['shots'])}장이 이 회의의 것인가", say.strip(), "ph-need")
                    + f'<div class="jn-2">{_pics(rec)}</div><div class="jn-2">' + _form("yes", "move", pid, token, "붙이기", [("to", mid)])
                    + _form("no", "no", pid, token, "아니다", [("mid", mid)]) + "</div>")
        return f'<div class="jn ph-ask">{out}</div>' if out else ""
    return _safe(make, "")


def mail_line(mid):
    """메일 공유의 한 줄. 사진이 떠났어도 요약이 그 글을 읽었으면 말한다 — 메일의 본문은 요약이다."""
    def make():
        recs = photofit.on(mid)
        read = any(mid in (r.get("sum") or ()) for r in recs) or photofit.left_behind(mid)
        return " ".join(filter(None, (f"사진 {_shots(recs)}장과 그 글은 메일에 안 싣는다." if recs else "",
                                      "요약이 사진의 글도 읽었다. 보내기 전에 훑어본다." if read else "")))
    return _safe(make, "")


def material(mid):
    """그 회의록에 붙은 사진마다 `{"at", "path", "text"}`, 찍은 차례 — 화면 밖에서 회의의 자료로 읽는 쪽에 건넨다. 글은 표식을 푼 것이고
    아직 글이 아니면 비었다. 못 읽었으면 None(없는 것과 가른다)."""
    return _safe(lambda: [{"at": s["at"], "path": photos.shot_path(r["id"], s["n"]) or "", "text": photos.plain(photos.text(r["id"], s["n"])).strip()}
                          for r in photofit.on(mid) for s in r["shots"]], None)


def tail(mid):
    """정리 알림의 끝에 잇는 말."""
    n = count(mid)
    return f" · 사진 {n}장이 붙었다" if n else ""


# ── 사진 메모 ─────────────────────────────────────────────────────────────

def _cand(rec, row, token):
    """맞는 회의록 한 줄 — 누르면 붙는다."""
    body = (f'{ui.icon("mic")}<span><b>{ui.esc(row["title"])}</b><span class="jn-m">{ui.esc(_row_say(rec, row))}</span></span>'
            f'{ui.icon("chevron_right")}')
    return _form("yes", "move", rec["id"], token, "", [("to", row["mid"])], cls="jn-l ph-cand", body=body)


def _waited(rec):
    """기다린 시간의 이름(「이틀」) — 그새 설정이 바뀌었을 수 있어 적어 둔 때로 잰다."""
    try:
        secs = rec["until"] - time.mktime(time.strptime(rec["came"], _AT_FORM))
    except (KeyError, TypeError, ValueError):
        return "그동안"
    return dict(photofit.WAIT.options)[min(photofit._WAIT_S, key=lambda k: abs(photofit._WAIT_S[k] - secs))] + " 동안"


def _hold(rec, got):
    """기다리는 까닭의 문장."""
    if got["act"] != "wait":
        until = f" {_long(photofit._say(rec['until']))} 까지 안 오면 메모로 남는다." if rec.get("until") else ""
        return f"{rec['at'][11:16]} 무렵의 녹음을 찾는다.{until}"
    at = got["at"][11:16]
    if not got["rid"]:
        return f"{at} 녹음과 하나로 받는 나머지가 오면 붙는다."
    if (apprec.load(got["rid"]) or {}).get("state") == "failed":
        return f"{at} 녹음을 글로 못 옮겼다. 회의록 화면에서 다시 옮기면 붙는다."
    return f"{at} 녹음을 글로 옮기는 중이다."


def _state(rec, token):
    """머리의 사정 — 기다리나, 골라야 하나, 왜 메모인가. 사람이 메모로 고른 것이면 말할 것이 없다."""
    pid, attach = rec["id"], _btn("move", rec["id"], "회의록에 붙이기")
    if photofit._waiting(rec):
        got = photofit.verdict(rec)
        if got["act"] == "ask":
            rows = [r for r in photofit.near_rows(rec) if r["mid"] in got["mids"]]
            rows.sort(key=lambda r: r["start"])
            if len(rows) > 1:
                return (_line(ui.icon("priority_high"), f"맞는 회의록이 {photofit.many(len(rows))}이다", "누르면 그 회의록에 붙는다.", "ph-need")
                        + "".join(_cand(rec, r, token) for r in rows)
                        + f'<div class="jn-2 ph-end">{_form("stay", "stay", pid, token, ("둘 다" if len(rows) == 2 else "모두") + " 아니다. 메모로 둔다", cls="ph-txt")}</div>')
            if rows:
                r = rows[0]
                return (_line(ui.icon("photo_camera"), "이 회의의 사진인가", _doubt(rec, r), "ph-need")
                        + join_page._line(ui.icon("mic"), r["title"], _row_say(rec, {**r, "gap": None}), cls="mut", href=f"/meetings/{r['mid']}")
                        + f'<div class="jn-2 ph-end">{_form("yes", "move", pid, token, "붙이기", [("to", r["mid"])])}'
                        + _form("stay", "stay", pid, token, "아니다. 메모로 둔다", cls="ph-txt") + "</div>")
        return (_line(ui.icon("hourglass_top"), "회의록이 되면 저절로 붙는다", _hold(rec, got))
                + f'<div class="jn-2">{_btn("move", pid, "회의록 고르기")}{_form("stay", "stay", pid, token, "기다리지 않기", cls="ph-txt")}</div>')
    if rec.get("to"):
        bold, more = "붙어 있던 회의록이 없어져 메모로 남았다", ""
    elif rec.get("why") == "over":
        bold, more = f"{_waited(rec)} 맞는 회의록이 없어 메모로 뒀다", "뒤늦게 회의록이 되면 여기서 직접 붙인다."
    elif rec.get("why") == "moved":
        name = _name(photofit.home({"to": rec.get("from_to"), "at": rec["at"]}))
        bold, more = "붙어 있던 회의록에서 떼었다", f"{name}에서 왔다." if name else ""
    else:
        return ""
    return _line(ui.icon("info"), bold, more) + f'<div class="jn-2">{attach}</div>'


def _tools(rec, token, attach):
    ask = f"이 사진 메모를 삭제할까요? 사진 {len(rec['shots'])}장과 옮긴 글을 함께 지운다. 되돌릴 수 없습니다"
    # 머리에 붙이는 길이 없는 메모(사람이 메모로 고른 것)도 나중에 붙일 수 있게
    row = (f'<div class="mt-tool"><button type="button" data-act="move" data-ph="{rec["id"]}">{ui.icon("move_item")} <span>회의록에 붙이기</span></button></div>'
           if attach else "")
    return (f'<details class="card mt-tools" id="tools" data-keep-tab="tools"><summary>메모 손질</summary>{row}'
            f'<form class="mt-tool mt-del" action="{ui.base()}/photos/{rec["id"]}/delete" method="post" onsubmit="return confirm(\'{ask}\')">'
            f'{ui.hidden("token", token)}{ui.hidden("page", "1")}<button type="submit">{ui.icon("delete")} <span>사진 메모 삭제</span></button></form></details>')


def style(parts=True):
    """이 모듈의 부품이 선 화면에만 싣는다. `parts` 가 거짓이면 「사진 붙이기」만 선 화면이다."""
    return f"<style>{ADD_CSS}</style>" + (f"<style>{CSS}</style>" if parts else "")


def script(send=False, parts=True):
    """부품의 손맛. `send` 면 사진을 올리는 자산도 싣는다(「사진 붙이기」가 선 화면). `parts` 는 `style` 과 같다 — 사진이 없는 회의록이 대부분이라
    견주기와 옮기기를 뺀다."""
    return ((f'<script src="{ui.addr(ui.PHOTOSEND_JS_URL)}" defer></script>' if send else "") + f"<script>{ADD_JS}</script>"
            + (f"<script>{JS}</script>" if parts else ""))


def add_row(mid):
    """「회의록 손질」의 「사진 붙이기」 — 파일을 골라 올리는 일이라 스크립트가 있어야 움직인다."""
    return (f'<div class="mt-tool"><button type="button" data-act="add" data-mid="{ui.esc(mid)}">{ui.icon("photo_camera")} <span>사진 붙이기</span></button></div>')


@joinfile.once()
def memo_page(pid, token):
    """`GET /photos/<pid>` → `(코드, HTML, 옮겨 갈 주소)`. 회의록에 붙은 묶음은 그 회의록의 사진 카드로 보낸다."""
    rec = photos.load(pid)
    if rec is None:
        return 404, ui.page("사진 메모", ui.empty("없는 사진 메모다"), active="/meetings"), None
    if mid := photofit.home(rec):
        return 302, None, f"/meetings/{mid}#photos"
    state = _state(rec, token)
    head = (f'<header class="card mt-head"><div><h2 class="mt-t">{ui.esc(photos.title(rec))}</h2><p class="mt-tail">사진 메모 · {ui.esc(_long(rec["at"]))}</p></div>'
            + (f'<div class="jn">{state}</div>' if state else "") + "</header>")
    return 200, ui.page("사진 메모", f"<style>{meetings.CSS}</style><style>{join_page.CSS}</style>{style()}{head}"
                        + _memo_card(rec, token) + _tools(rec, token, not state) + script(), active="/meetings"), None


# ── 목록 ──────────────────────────────────────────────────────────────────

@joinfile.once()
def attached():
    """`{회의록: 붙은 사진의 장수}` — 목록의 꼬리."""
    return _safe(lambda: {mid: _shots(recs) for mid, recs in photofit.shown().items() if mid}, {})


@joinfile.once()
def list_rows(q, sort):
    """목록에 끼울 사진 메모의 줄 `[((묶음, 때), HTML)]`, 차례대로. 묶음은 위(1)와 아래(0)이고 `sort` 가 `date` 면 모두 0 이다. 때는 회의록의
    `created` 와 같은 꼴이다. `q` 는 화면이 거른다 — 줄마다 거르는 글이 있다."""
    return _safe(lambda: sorted((_list_row(r, sort) for r in photofit.shown().get("", ())), key=lambda x: x[0], reverse=True), [])


def _list_row(rec, sort):
    pid, waits = rec["id"], photofit._waiting(rec)
    if waits and photofit.verdict(rec)["act"] == "ask":
        icon, cls, word = ui.icon("priority_high"), "mt-need", "회의록 고를 것"
    elif waits:
        icon, cls, word = ui.icon("hourglass_top"), "mt-run", "회의록을 기다린다"
    else:
        icon, cls, word = ui.icon("sticky_note_2"), "mt-run", "메모"
    at, title = rec["at"].replace("T", " ")[:16], photos.title(rec)
    when = ui.esc(at[11:]) if at[:10] == time.strftime("%Y-%m-%d") else ui.ts(rec["at"])
    moving = any(s["read"] == "run" for s in rec["shots"])
    tail_ = " · ".join((f'<span class="{cls}">{word}</span>', f"사진 {len(rec['shots'])}장", when, *(("글로 옮기는 중",) if moving else ())))
    words = "사진 메모 " + meetings.find_words({"created": at, "title": title}, title)
    # `data-jp` 없는 `data-mid` 는 합칠 것을 고르는 동안 못 고르는 줄이다(`join_pick`)
    html = (f'<div class="rp-2 mt-row" data-nav-item data-mid="p-{pid}" data-title="{ui.esc(words)}"><span class="rp-ic {cls}" aria-hidden="true">{icon}</span>'
            f'<a class="rp-txt" data-nav-main href="{ui.base()}/photos/{pid}"><div class="rp-t" data-wd-name>{ui.esc(title)}</div>'
            f'<div class="rp-tail">{tail_}</div><div class="rp-tail jp-t">{tail_}</div></a>'
            '<span class="msr rp-cue" aria-hidden="true">chevron_right</span></div>')
    return (int(waits and sort != "date"), at), html


# ── 검색 ──────────────────────────────────────────────────────────────────

def search_list():
    return [{"id": r["id"], "title": photos.title(r), "subject": "", "created": r["at"].replace("T", " ")[:16]} for r in photos.all_sets()]


def search_text(pid):
    rec = photos.load(pid)
    return photos.words_of(rec) if rec else None


# ── 라우트 ────────────────────────────────────────────────────────────────

def _json(code, obj):
    return code, json.dumps(obj, ensure_ascii=False), "application/json"


@joinfile.once()
def near(pid, q):
    """옮길 회의록의 줄(`photofit.near_rows`)에 화면이 그대로 적을 `line` 을 더한 것. 모르는 묶음이면 None."""
    rec = photos.load(pid)
    return None if rec is None else [{**r, "line": _row_say(rec, r)} for r in photofit.near_rows(rec, q)[:NEAR_MAX]]


def get(path, q, token=""):
    """`/photos/` 아래의 GET — 사진 메모, 사진 한 장, 카드 조각, 옮길 회의록의 줄."""
    rest = path[len("/photos/"):]
    if rest == "near":
        rows = near((q.get("id") or [""])[0], (q.get("q") or [""])[0])
        return _json(200, {"ok": True, "rows": rows}) if rows is not None else _json(404, {"ok": False, "why": "모르는 사진 묶음이다"})
    pid, _, more = rest.partition("/")
    name, dot, _ext = more.partition(".jpg")
    if not more:
        code, html, loc = memo_page(pid, token) if rest == pid else (404, ui.not_found_page(path), None)
        return (code, loc, "redirect") if loc else (code, html, None)
    if more == "card":
        html = frag(pid, token)
        return (200, html, None) if html else (404, "", None)
    num = name.removesuffix("s")            # `<n>s.jpg` 는 작은 판
    find = photos.small_path if num != name else photos.shot_path
    shot = find(pid, int(num)) if dot and more == name + ".jpg" and _NUM_RE.fullmatch(num) else None
    whole = shot and num != name and shot == photos.shot_path(pid, int(num))        # 작은 판을 못 만들어 원본이다 — 다음에는 만들 수 있다
    return (200, pathlib.Path(shot), "image/jpeg", BRIEF if whole else CACHE) if shot else (404, ui.not_found_page(path), None)


def _first(form, name):
    return (form.get(name) or [""])[0]


def _num(form):
    n = _first(form, "n")
    if not _NUM_RE.fullmatch(n):
        raise photos.Refused(400, "input", "사진 번호가 아니다")
    return int(n)


def _place(pid):
    """그 묶음이 지금 보이는 곳."""
    rec = photos.load(pid)
    mid = photofit.home(rec) if rec else ""
    return f"/meetings/{mid}#photos" if mid else f"/photos/{pid}"


def do_move(pid, form):
    """`line` 은 옮긴 뒤 화면이 적을 글, `back` 은 「되돌리기」가 다시 부를 `to` 다(`""` 이면 메모로)."""
    to = _first(form, "to")
    if to and not apprec.MID_RE.match(to):
        raise photofit._no_meeting()
    rec = photofit.move(pid, to)
    name = _name(photofit.home(rec)) if to else ""
    return {"ok": True, "go": _place(pid), "back": rec["from_to"],
            "line": f"「{name}」{join_page._josa(name, '으로', '로')} 옮겼다" if name else "붙어 있던 회의록에서 떼었다"}


def do_no(pid, form):
    """누른 자리가 그 회의록의 머리라 거기로 돌아간다. 남은 회의록에 붙었으면 어디로 갔는지 한 줄(`line`)과 그 자리(`there`)도 답한다."""
    mid = _first(form, "mid")
    rec = photofit.not_this(pid, mid)
    to = photofit.home(rec) if rec else ""
    got = {"ok": True, "go": f"/meetings/{mid}"}
    if to and to != mid:
        got.update(line=f"「{_name(to)}」에 붙었다", there=f"/meetings/{to}")
    return got


def do_stay(pid, form):
    photofit.stay(pid)
    return {"ok": True, "go": _place(pid)}


def do_text(pid, form):
    """빈 글은 `empty=1` 이 함께 올 때만 적는다 — 폼은 빈 값을 버려서, 글이 빠진 요청과 글을 다 지운 요청이 같아 보인다."""
    words = _first(form, "words")
    if not words and _first(form, "empty") != "1":
        raise photos.Refused(400, "input", "보낸 글이 없다")
    if len(words.encode("utf-8", "replace")) > photoread.TEXT_MAX:
        raise photos.Refused(413, "big", "글이 너무 길다")
    n = _num(form)
    if photos.save_text(pid, n, words, _first(form, "was")) is None:
        raise photofit._unknown()
    return {"ok": True, "go": _place(pid), "sum": photos.sum_of(photos.text(pid, n))}


def do_again(pid, form):
    return {**photoread.again(pid, _num(form), _first(form, "force") == "1"), "go": _place(pid)}


def do_delete(pid, form):
    if photos.load(pid) is None:
        raise photofit._unknown()
    photofit.drop(pid)
    return {"ok": True, "go": "/meetings"}


def do_read(pid, form):
    """옮기는 세션의 끝(`bin/photo-done`)."""
    return photoread.done(pid)


def post(run, pid, form):
    """동작 하나를 부르고 답을 짓는다 — `{"ok","why"?,"go"?}` 이고, 폼이 `page` 를 실었으면 그 자리로 보내거나 까닭을 화면으로 보인다."""
    code, page = 200, _first(form, "page")
    try:
        got = run(pid, form)
    except photos.Refused as e:
        code, got = e.code, {"ok": False, "word": e.word, "why": e.message}
    except OSError as e:
        code, got = 503, {"ok": False, "why": f"사진 묶음을 못 고쳤다({type(e).__name__})"}
    if not page:
        return _json(code, got)
    if got["ok"]:
        return 302, got["go"], "redirect"
    back = f'<p class="meta"><a href="{ui.base()}/photos/{ui.esc(pid)}">← 사진으로</a></p>' if photos.load(pid) else ""
    return code, ui.page("사진 메모", ui.alert("하지 못했다", got["why"]) + back, active="/meetings"), None
