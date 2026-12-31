"""나뉜 녹음 합치기의 화면(이슈 #20811) — 확인, 회의록 머리의 이음 줄, 목록 맨 앞의 줄, 「폰에서 받은 녹음」 카드의 줄.

글과 꼴의 정본은 `specs/2026-12-29-merge-recordings-20811-mockups/decisions.md` 다. 판정은 `join`, 묶음은 `apprec` 이 하고 여기서는 읽어서
그리기만 한다. 권하기나 기록을 못 읽어도 목록과 회의록은 그대로 서야 하므로 `lines`·`offers`·`rec_groups`·`tails` 는 던지지 않는다."""
import contextlib
import os
import sqlite3
import sys
import time
import traceback
import urllib.parse

import apprec
import audiofind
import join
import joinfile
import meetings
import picks
import repo_state
import reply
import tracker
import ui

CSS = meetings._web("join.css")
JS = meetings._web("joinnav.js") + meetings._web("join.js")
KO = ("첫째", "둘째", "셋째", "넷째", "다섯째", "여섯째", "일곱째", "여덟째", "아홉째", "열째")
TWO, THREE = "두 녹음이", "세 녹음이"
SHOW = 3                        # 목록 맨 앞에 서는 권하는 줄의 수
OFFER_DAYS = 7                  # 목록과 카드는 올린 지 이만큼 안 된 것만 권한다
FRESH_S = 30                    # 기다리면 풀리는 까닭이 선 확인 화면을 다시 받는 간격
REC_ACT = (("join:rec", "하나로 받기", "join", "join-rec"),)       # 폰 ＋ 의 「이 화면」 칸 — 카드의 「하나로 받기」를 누른다(`rec_act`)
_DID = {"issue": ("add_task", "이슈로"), "todo": ("assignment", "내 할 일로"), "reply": ("mail", "회신 초안"),
        "drop": ("do_not_disturb_alt", "버림"), "done": ("check_circle", "끝났다"), "field": ("hourglass_top", "현장 마무리")}


# ── 글 ────────────────────────────────────────────────────────────────────

def _josa(word, a, b):
    """따옴표를 두른 이름 뒤에도 붙게 조사만."""
    return repo_state.josa(word, a, b)[len(word):].strip()


def _said(title, a, b):
    return f"「{title}」{_josa(title, a, b)}"


def _dur(sec):
    """길이의 글 — 분은 내림한 값이다."""
    n = int(sec) // 60
    if n < 60:
        return f"{n}분" if n else "1분 미만"
    return f"{n // 60}시간" + (f" {n % 60}분" if n % 60 else "")


def _clock(at, day=False):
    return time.strftime("%m-%d %H:%M" if day else "%H:%M", time.localtime(at))


def _day(at):
    return time.localtime(at)[:3]


def _mixed(rows):
    """시작을 아는 녹음들의 날이 섞였나 — 섞였으면 시각마다 날을 함께 적는다."""
    return len({_day(r["at"]) for r in rows if r["known"]}) > 1


def _start(row, many):
    return f'{_clock(row["at"], many)} 시작' if row["known"] else "시작 시각을 모른다"


def _between(prev, row):
    """확인 화면의 사이 줄 → `(글, 경고인가)`."""
    gap = row["gap"]
    if gap is None:
        return "사이를 모른다", False
    if gap < 0:
        return f"{_dur(-gap)} 겹친다. 같은 때의 다른 녹음일 수 있다", True
    if _day(prev["at"]) != _day(row["at"]):
        return ("날이 다르다. 다른 회의일 수 있다" if row["far"] else f"{_dur(gap)} 비었다. 그 사이 날이 바뀌었다"), True
    if row["far"]:
        return f"{_dur(gap)} 비었다. 다른 회의일 수 있다", True
    return ("바로 이어졌다" if gap < 60 else f"{_dur(gap)} 비었다"), False


def _border(prev, row):
    """원문 경계의 둘째 줄."""
    if not row["known"]:
        return "시작 시각을 모른다"
    head, gap = _start(row, False), row["gap"]
    if prev["known"] and _day(prev["at"]) != _day(row["at"]):
        return f"{_start(row, True)} · 앞 녹음과 날이 다르다"
    if gap is None:
        return head
    if gap < 0:
        return f"{head} · 앞 녹음과 {_dur(-gap)} 겹친다"
    return f"{head} · " + ("바로 이어졌다" if gap < 60 else f"앞 녹음이 끝나고 {_dur(gap)} 뒤")


def _total(rows):
    said, dim = sum(r["length"] for r in rows), sum(not (r["known"] and r["length"]) for r in rows)
    if dim:
        return (f"말한 시간 {_dur(said)} 넘음" if said else "말한 시간을 모른다") + f" · 시작이나 길이를 모르는 녹음 {dim}개"
    many, last = _mixed(rows), rows[-1]
    end = last["at"] + last["length"]
    return f'{_clock(rows[0]["at"], many)} ~ {_clock(end, many)} · 말한 시간 {_dur(said)}'


def _gaps(line):
    """권하는 줄의 「사이 7분, 4분」."""
    return "사이 " + ", ".join(_dur(b["at"] - a["end"]) for a, b in zip(line, line[1:]))


def _no(mid, meta=None):
    """`M43`. 번호가 없는 옛 회의록은 제목이다."""
    meta = meta or meetings.load_meta(mid) or {}
    return f'M{meta["no"]}' if isinstance(meta.get("no"), int) else meta.get("title") or "회의록"


def _title(mid, meta=None):
    meta = meta or meetings.load_meta(mid) or {}
    return meetings._subject_of(mid, meta) or meta.get("title") or "회의록"


def _call(row):
    """권하는 줄에서 부르는 이름 — 회의록이면 목록의 번호를 앞에 단다."""
    return f'{_no(row["mid"])} {row["name"]}' if row["mid"] else row["name"]


def address(mids, order=(), at=""):
    """확인 화면의 주소."""
    q = [("m", m) for m in mids] + ([("order", ",".join(order))] if order else []) + ([("at", at)] if at else [])
    return "/meetings/join?" + urllib.parse.urlencode(q, safe=",")


# ── 줄 ────────────────────────────────────────────────────────────────────

def _line(icon, bold, more, right="", cls="", href="", attrs=""):
    """이음 줄 하나 — 사정 하나에 한 줄이고 꼴은 하나다. 링크면 오른쪽에 화살표가 선다."""
    tag = f'a href="{ui.esc(ui.addr(href))}"' if href else "div"
    right = right or (ui.icon("chevron_right") if href else "")
    return (f'<{tag} class="jn-l{" " + cls if cls else ""}"{attrs}>{icon}<span><b>{ui.esc(bold)}</b>'
            f'<span class="jn-m">{ui.esc(more)}</span></span>{right}</{tag.split(" ")[0]}>')


def _form(action, token, fields, label, cls="jn-out", icon="", name="", attrs=""):
    """단추 하나짜리 폼 — 스크립트 없이 눌린다. `fields` 는 `[(이름, 값)]`."""
    hidden = "".join(ui.hidden(k, v) for k, v in fields)
    said = f' aria-label="{ui.esc(name)}"' if name else ""
    return (f'<form action="{ui.esc(ui.addr(action))}" method="post">{ui.hidden("token", token)}{hidden}'
            f'<button type="submit" class="btn sm {cls}"{said}{attrs}>{icon}{ui.esc(label)}</button></form>')


def _undo(action, token, fields, name):
    return _form(action, token, fields, "되돌리기", "jn-undo", ui.icon("undo"), name)


def _apart_line(keys, token, back, more):
    """「따로 두었다」 — 방금 둔 사람에게만 선다. `back` 은 되돌린 뒤 갈 곳의 폼 칸이다."""
    return _line(ui.icon("do_not_disturb_alt"), "따로 두었다", more,
                 _undo("/meetings/join/apart", token, [("k", k) for k in keys] + back + [("off", "1")], "따로 두기 되돌리기"), "mut")


def _these(n):
    return "이 " + {2: "둘은", 3: "셋은"}.get(n, "녹음들은") + " 다시 권하지 않는다"


def apart_keys(text):
    """주소의 `apart=` → 열쇠들. 꼴이 틀리거나 지금 따로 둔 짝이 아니면 비었다 — 옛 주소를 다시 열어도 거짓말을 하지 않는다."""
    keys = list(dict.fromkeys(k for k in (text or "").split(",") if apprec.AT_RE.fullmatch(k)))
    if len(keys) < 2:
        return []
    no = join.kept()
    return keys if all(frozenset((a, b)) in no for i, a in enumerate(keys) for b in keys[i + 1:]) else []


def _safe(fn, empty):
    """읽지 못한 것이 화면째 지지 않게 — 이 모듈의 줄만 쉰다."""
    try:
        return fn()
    except Exception:  # noqa: BLE001 — 기록 값의 꼴이 틀린 것까지. 목록과 회의록은 읽혀야 한다
        traceback.print_exc(file=sys.stderr)
        return empty


# ── 회의록 한 건 ───────────────────────────────────────────────────────────

def shut(mid):
    """손대는 자리를 걷을 회의록인가 — 합쳐졌으면 `in`, 되돌린 합친 회의록이면 `un`, 아니면 `""`."""
    return _safe(lambda: ("in" if join.parent(mid) else "un") if join.closed(mid) else "", "")


STATES = {"in": ("join", "합쳐졌다"), "un": ("undo", "합치기를 되돌렸다")}


def state(how):
    icon, word = STATES[how]
    return {"key": how, "icon": ui.icon(icon), "cls": "mt-run", "word": word}


def lines(mid, meta, token, apart=()):
    """머리 카드 안의 이음 줄들, 해당 없으면 빈 글. 차례는 지금 든 것, 빠진 것, 권함이고 빠진 것이 있으면 권하지 않는다."""
    return _safe(lambda: _lines(mid, meta, token, apart), "")


def _lines(mid, meta, token, apart):
    try:
        rec = joinfile.load(meetings.MEETINGS_DIR, mid)
    except joinfile.Broken:
        return _wrap(_line(ui.icon("warning"), "합친 기록을 읽지 못했다", "어느 녹음을 합쳤는지 모른다. 요약과 원문은 그대로 볼 수 있다", cls="bad"))
    head = join.parent(mid)
    if head:
        return _wrap(_line(ui.icon("join"), "합친 회의록에 들어 있다", f"{_no(head)} {_title(head)}", cls="mut", href=f"/meetings/{head}"))
    if rec and rec["undone"]:
        return _wrap(f'<div class="jn-b">{_parts(mid, rec)}{_again(mid, rec, token)}</div>')
    if join.waiting(mid):
        return ""                       # 기다리는 화면(`wait_box`)이 다 말한다
    out = _joined(mid, rec, token) if rec else ""
    # 줄마다 따로 감싼다 — 하나가 져도 「합치기 되돌리기」까지 사라지지 않게
    recs = _safe(apprec.all_recs, [])
    out += _safe(lambda: _held(mid, token, recs), "")
    left = _safe(lambda: join.leftover(mid, recs), [])
    out += _safe(lambda: "".join(_left(mid, rec, row, token, recs) for row in left), "")
    if apart:                           # 방금 누른 것의 되돌리기는 빠진 녹음이 있어도 선다
        out += _apart_line(apart, token, [("at", mid)], _these(len(apart)))
    elif not left:
        out += _safe(lambda: _offer(mid), "")
    return _wrap(out) if out else ""


def _wrap(body):
    return f'<div class="jn">{body}</div>'


def _rows(rec):
    """합친 기록의 녹음들을 `join.plan` 의 줄과 같은 꼴로 — 적어 둔 자리와 길이를 그대로 쓴다."""
    out = []
    for i, p in enumerate(rec["parts"]):
        meta = meetings.load_meta(p["mid"])
        known = meta is not None and join.start_of(p["mid"], meta)[1]
        prev, gap = out[-1] if out else None, None
        if prev and prev["known"] and known and prev["length"]:
            gap = p["at"] - prev["at"] - prev["length"]
        out.append({**p, "n": i + 1, "meta": meta, "known": known, "gap": gap})
    return out


def _parts(mid, rec):
    """녹음마다 한 줄 — 나뉜 회의록 링크와 원문의 그 자리. 되돌린 뒤에는 자리를 안 단다."""
    rows = _rows(rec)
    many, seat = _mixed(rows), not rec["undone"] and bool(meetings._raw_blocks(meetings.read_text(mid, "raw.txt") or ""))
    out = []
    for r in rows:
        meta = r["meta"]
        name = join._said_name(meta) if meta else ""
        said = _title(r["mid"], meta) if meta else "지워진 회의록"
        more = " · ".join(x for x in (name if name != said else "", _start(r, many), _dur(r["length"]) if r["length"] else "길이 모름") if x)
        title = f'<a class="jn-nm" href="{ui.base()}/meetings/{ui.esc(r["mid"])}">{ui.esc(said)}</a>' if meta else f"<b>{said}</b>"
        stamp = join._stamp(r["offset"])
        at = (f'<a class="jn-at" href="#part{r["n"]}" aria-label="원문의 {KO[r["n"] - 1]} 녹음 자리 {stamp}">{stamp}</a>' if seat else "")
        out.append(f'<li class="jn-p"><span class="jn-n">{r["n"]}</span><div>{title}<p class="jn-m">{ui.esc(more)}</p></div>{at}</li>')
    return f'<ol>{"".join(out)}</ol>'


def _joined(mid, rec, token):
    """합친 회의록의 줄 — 접힌 한 줄이고 펴면 녹음들과 되돌리기가 있다. `#join` 은 안쪽 자리다 — 접이에 달면 한 번 접은 기억
    (`data-keep-tab`)이 합치기를 막 누른 화면까지 접는다(`web/scroll_keep.js`)."""
    parts = rec["parts"]
    after = len(picked_after(mid, rec))
    back = len(parts)
    recs = joinfile.records(meetings.MEETINGS_DIR)[0]
    took = {m: r for m, r in recs.items() if r["into"] == mid and not r["undone"]}
    if took:                            # 여기 든 합친 회의록은 저 한 건으로 돌아간다
        inside = {p["mid"] for r in took.values() for p in r["parts"]}
        back = len([p for p in parts if p["mid"] not in inside]) + len(took)
    said = f"{back}건이 모두 목록에 돌아간다."
    if after:
        said += f" 합친 뒤에 고른 할 일 {after}건은 이 회의록에 남고, 나뉜 회의록에서는 아직 안 고른 것으로 보인다."
    form = _form(f"/meetings/{mid}/unjoin", token, [], "합치기 되돌리기", icon=ui.icon("undo"))
    return (f'<details class="jn-d" data-keep-tab="join"><summary class="jn-l mut">{ui.icon("join")}<span><b>녹음 {len(parts)}개를 합쳤다</b>'
            f'<span class="jn-m">말한 시간 {_dur(sum(p["length"] for p in parts))}</span></span></summary>'
            f'<div class="jn-b" id="join">{_parts(mid, rec)}<div class="jn-f"><p class="jn-m">{said}</p>{form}</div></div></details>')


def _again(mid, rec, token):
    """되돌린 회의록의 끝 줄 — 「다시 합치기」, 못 하면 그 자리에 까닭."""
    def no(bold, more, link=""):
        return f'<div class="jn-f"><p class="jn-m"><b>{bold}</b> {ui.esc(more)}</p>{link}</div>'

    recs = joinfile.records(meetings.MEETINGS_DIR)[0]
    took, up = join.taken_back(mid, rec, recs), joinfile.parents(recs)
    mine = [p["mid"] for p in rec["parts"]]
    if any(meetings.load_meta(m) is None for m in mine):
        return no("다시 못 합친다.", "나뉜 회의록 하나가 지워졌다. 남은 것은 목록에서 골라 합친다.")
    for m in mine:
        head = up.get(m, m)
        if head != m and head not in took:
            no_ = _no(head)
            return no("다시 못 합친다.", f'{_said(_title(m), "이", "가")} {repo_state.josa(no_, "에", "에")} 들어 있다. '
                      f'{repo_state.josa(no_, "을", "를")} 되돌리면 다시 합칠 수 있다.',
                      f'<a class="jn-go" href="{ui.base()}/meetings/{ui.esc(head)}">{ui.esc(no_)} 열기</a>')
    busy = next((m for m in (*mine, mid, *took) if reply.running(m)), "")
    if busy:
        return no("아직 다시 못 합친다.", f"「{_title(busy)}」의 회신 초안을 쓰는 중이다. 끝나면 알림이 온다.")
    form = _form(f"/meetings/{mid}/rejoin", token, [], "다시 합치기", "jn-out jn-ask", ui.icon("join"))
    return f'<div class="jn-f"><p class="jn-m">다시 합치면 이 회의록이 그대로 돌아온다.</p>{form}</div>'


def _name_of(rec):
    return join._said_name(join._rec_meta(rec))


def _held(mid, token, recs):
    """먼저 회의록이 된 뒤에 하나로 받기로 한 것 — 읽던 것은 그대로 두고 한 줄만 더한다."""
    import recdoor                      # recdoor 가 이 모듈을 부른다
    mine = join.group_of(mid, recs)[1]
    if not mine:
        return ""
    rest = sorted((r for r in mine if r["state"] != "done"), key=lambda r: r["at"])
    more = ", ".join(f"{_name_of(r)} · {recdoor._word(r)}" for r in rest)
    return _line(ui.icon("hourglass_top"), "다 되면 회의록 하나가 된다", (more + ". " if more else "") + "여기서 고른 할 일은 이어진다",
                 _undo("/meetings/join/rec", token, [("r", r["id"]) for r in mine] + [("off", "1")], "하나로 받기 되돌리기"), "mut")


def _again_form(rec, token, mid):
    """못 옮긴 녹음의 「다시」 — 누른 자리로 돌아온다. 소리 파일이 없거나 말소리가 없던 것은 다시 할 것이 없다."""
    if rec["state"] != "failed" or rec["why"] == "empty" or not apprec.audio_path(rec):
        return ""
    return _form(f'/meetings/rec/{rec["id"]}/again', token, [("at", mid)], "다시", icon=ui.icon("replay"), name=f"{_name_of(rec)} 다시 글로 옮기기")


def _left(mid, rec, row, token, recs):
    """묶음에서 빠진 녹음 하나의 줄."""
    import recdoor
    by = {r["id"]: r for r in recs}
    one = by[row["rid"]]
    group = sorted((r for r in recs if r.get("join") == one["join"]), key=lambda r: r["at"])
    which = KO[min(group.index(one), len(KO) - 1)] + " 녹음"
    name = row["name"]
    if row["state"] == "late":
        keys = [join._key(rec["parts"][-1]["at"] if rec else join.start_of(mid, meetings.load_meta(mid))[0]),
                join._key(join.start_of("", join._rec_meta(one))[0])]
        ask = _form("/meetings/join", token, [("m", mid), ("m", row["mid"]), ("at", mid)], "합치기", "jn-out jn-ask")
        no = _form("/meetings/join/apart", token, [("k", k) for k in keys] + [("at", mid)], "따로 두기", "jn-txt")
        return (_line(ui.icon("join"), f"{which}이 이제 글이 됐다", f"{name} · 하나로 받기로 했던 녹음이다. 합치면 회의록 하나가 된다")
                + f'<div class="jn-2">{ask}{no}</div>')
    if row["state"] == "wait":
        return _line(ui.icon("hourglass_top"), f"{which}은 아직 글이 안 됐다", f"{name} · {recdoor._word(one)}. 글이 되면 합칠지 여기서 묻는다", cls="mut")
    again = _again_form(one, token, mid)
    if row["why"] == "empty":
        why = "말소리가 없다. 다시 해도 같다"
    elif again:
        why = f"{apprec.TRY_MAX}번 해도 안 됐다. 「다시」는 {apprec.TRY_MAX}번 더 해 본다"
    else:
        why = "소리가 지워져 다시 해 볼 수 없다"
    return _line(ui.icon("warning"), f"{which}은 글로 못 옮겼다", f"{name} · {why}", again, "bad")


def _askable(line):
    """누를 것이 있는 묶음인가 — 모두 회의록이면 확인 화면으로, 모두 앱 녹음이면 카드에서 하나로 받는다. 섞였으면 묶을 길이 없다."""
    return all(r["mid"] for r in line) or all(r["rid"] for r in line)


def _offer(mid):
    """이 회의록과 이어진 녹음을 권하는 줄."""
    import recdoor
    line = next((x for x in join.offers() if any(r["mid"] == mid for r in x)), None)
    if line is None or not _askable(line):
        return ""
    i = next(i for i, r in enumerate(line) if r["mid"] == mid)
    side = "뒤" if i == 0 else "앞" if i == len(line) - 1 else "앞뒤"
    rest = [r for r in line if r["mid"] != mid]
    who = " · ".join(map(_call, rest)) if len(rest) < 3 else f"{_call(rest[0])} 외 {len(rest) - 1}"
    if all(r["mid"] for r in line):
        tail, href = "먼저 합치면 할 일을 한 번만 고른다", address([r["mid"] for r in line], at=mid)
    else:
        one = next(filter(None, (apprec.load(r["rid"]) for r in rest if not r["mid"])), None)
        if one is None:                 # 그새 지운 녹음이다
            return ""
        tail, href = recdoor._word(one), "/meetings#rec"
    return _line(ui.icon("join"), f"{side} 녹음과 이어진 것 같다", f"{who} · {_gaps(line)} · {tail}", href=href)


def wait_box(mid, token):
    """나머지 녹음을 기다리는 회의록의 본문 — 녹음마다의 형편, 언제까지 기다리나, 스스로 끝내거나 푸는 길."""
    return _safe(lambda: _wait_box(mid, token), f'<div class="card">{ui.empty("나머지 녹음이 오면 하나로 정리한다")}</div>')


def _wait_box(mid, token):
    import recdoor
    recs = sorted(join.group_of(mid)[1], key=lambda r: r["at"])
    done, rows = [r for r in recs if r["state"] == "done"], []
    for r in recs:
        word, icon, cls = recdoor._word(r), ui.icon("hourglass_top"), "mt-run"
        if r["state"] == "done":
            word, icon, cls = "글이 됐다" + (f' · {_dur(r["secs"])}' if r.get("secs") else ""), ui.icon("check_circle"), "mt-done"
        elif r["state"] == "failed":
            icon, cls = ui.icon("warning"), "mt-fail"
        rows.append(f'<li class="jn-l"><span class="{cls}">{icon}</span><span><b>{ui.esc(_name_of(r))}</b><span class="jn-m">{ui.esc(word)}</span></span>'
                    f'{_again_form(r, token, mid)}</li>')
    until = apprec.waiting_until([r for r in recs if apprec.open_group(r)])
    when = ("내일 " if _day(until) != _day(time.time()) else "") + _clock(until)
    now = _form(f"/meetings/{mid}/now", token, [], "지금 있는 것만으로 정리")
    off = _undo("/meetings/join/rec", token, [("r", r["id"]) for r in recs] + [("off", "1")], "하나로 받기 되돌리기").replace(
        "되돌리기</button>", "하나로 받기 되돌리기</button>")
    return (f'<section class="card jn-w"><h3>녹음 {len(recs)}개 가운데 {len(done)}개가 글이 됐다</h3><ol>{"".join(rows)}</ol>'
            f'<div class="jn-f"><p class="jn-m">{when} 까지 달라지는 것이 없으면 온 것만으로 정리한다. 그 뒤에 글이 된 녹음은 합칠지 여기서 묻는다.</p>'
            f"{now}{off}</div></section>")


# ── 합친 뒤에 고른 할 일 ────────────────────────────────────────────────────

def picked_after(mid, rec):
    """합친 뒤에 여기서 고른 것 — `[{text, act, issue}]`. 합칠 때 나뉜 것에서 온 줄은 그 녹음에도 같은 때의 같은 고름이 남아 있다. 되돌리면
    이것만 나뉜 회의록에 없다. 못 읽으면 비었다 — 고르는 자리가 따로 말한다."""
    def marks(one):
        with contextlib.suppress(picks.Broken):
            return {(r.get("at") or "", r.get("act") or "") for r in picks.load(one)["picks"]}
        return set()

    try:
        record = picks.load(mid)
        inside = [m for m, r in joinfile.records(meetings.MEETINGS_DIR)[0].items() if r["into"] == mid or m in (rec.get("took") or [])]
        old = {mark for one in [*(p["mid"] for p in rec["parts"]), *inside] for mark in marks(one)}
        out = []
        with contextlib.closing(tracker.connect()) as conn:
            for r in record["picks"]:
                act, issue = r.get("act") or "", picks._live(conn, r.get("issue"))
                if (r.get("at") or "", act) in old or not act or act in picks.ISSUE_ACTS and not issue:
                    continue
                out.append({"text": r.get("text") or "", "act": act, "issue": issue})
        return out
    except (OSError, sqlite3.Error, picks.Broken):
        return []


def kept_card(mid):
    """되돌린 회의록에 남은 할 일 — 읽기만 한다. 만든 이슈의 출처 링크가 이 주소로 온다."""
    return _safe(lambda: _kept_card(mid), "")


def _kept_card(mid):
    got = picked_after(mid, join.load(mid))
    rows = []
    for it in got:
        icon, word = _DID.get(it["act"], ("add_task", ""))
        more = word + (f' · #{it["issue"]}' if it["issue"] else "")
        href = f'/issues/{it["issue"]}' if it["issue"] else ""
        rows.append(_line(f'<span class="mt-run">{ui.icon(icon)}</span>', it["text"], more, href=href, cls="jn-k"))
    drafts = [d for d in picks.load(mid)["replies"] if d.get("state") in ("done", "kept")]
    if any(it["act"] == "reply" for it in got) and drafts:
        text = reply._read(mid, drafts[-1]["n"])
        if text:
            rows.append(f'<details class="jn-d" data-keep-tab="join-reply"><summary class="jn-l mut">{ui.icon("mail")}<span><b>쓴 회신 초안</b>'
                        f'<span class="jn-m">{ui.esc(text[0])}</span></span></summary><p class="jn-r">{ui.esc(text[1])}</p></details>')
    if not rows:
        return ""
    return (f'<section class="card jn-w"><h3>합친 뒤에 고른 할 일 <span class="jn-m">{len(got)}</span></h3>{"".join(rows)}'
            '<p class="jn-m jn-e">이슈는 그대로다. 나뉜 회의록에서는 이 할 일이 아직 안 고른 것으로 보인다.</p></section>')


# ── 원문의 경계 ────────────────────────────────────────────────────────────

def borders(mid):
    """`[(앞에 선 시각 줄의 수, 경계 줄의 HTML)]` — 그만큼의 시각 줄 뒤에 선다. 원문에는 넣지 않는다. 합친 것이 아니면 비었다. 초로 가리지 않는
    것은 앞 녹음의 마지막 줄과 뒤 녹음의 첫 줄이 같은 초일 수 있어서다(길이는 마지막 줄의 초까지 잰다)."""
    def make():
        rec = join.load(mid)
        rows, seen = _rows(rec) if rec else [], [0]
        for p in rec["parts"] if rec else []:            # 시각 줄이 없는 글에는 `shift_raw` 가 시작 줄 하나를 넣는다
            seen.append(seen[-1] + (len(meetings._raw_blocks(meetings.read_text(p["mid"], "raw.txt") or "")) or 1))
        return [(seen[b["n"] - 1], f'<div class="jn-brk" id="part{b["n"]}"><span><b>{KO[b["n"] - 1]} 녹음</b>'
                              f'<span class="jn-m">{ui.esc(_border(a, b))}</span></span></div>') for a, b in zip(rows, rows[1:])]
    return _safe(make, [])


# ── 목록 ──────────────────────────────────────────────────────────────────

def offers(token, apart=()):
    """목록 맨 앞의 줄 — 방금 따로 둔 것이 있으면 그것, 아니면 이어진 회의록들을 새것부터 셋까지. 필터를 치는 동안에는 CSS 가 감춘다."""
    return _safe(lambda: _offers(token, apart), "")


def _offers(token, apart):
    out = ""
    if apart:
        rows = [r for r in join.heads() if set(r["keys"]) & set(apart)]
        if not rows or not all(r["mid"] for r in rows):
            apart = ()                  # 글이 되기 전에 따로 둔 것은 카드가 말한다
        else:
            names = " · ".join(map(_call, sorted(rows, key=lambda r: r["at"])))
            out = _apart_line(apart, token, [("next", "list")], repo_state.josa(names, "은", "는") + " 다시 권하지 않는다")
    lines = sorted((x for x in join.offers(days=OFFER_DAYS) if all(r["mid"] for r in x)), key=lambda x: -x[-1]["at"])
    for line in lines[:SHOW]:
        who = " · ".join(map(_call, line)) if len(line) < 4 else f"{_call(line[0])} 외 {len(line) - 1}"
        out += (f'<div class="rp-2 mt-row jn-o" data-nav-item><span class="rp-ic" aria-hidden="true">{ui.icon("join")}</span>'
                f'<a class="rp-txt" data-nav-main href="{ui.esc(ui.addr(address([r["mid"] for r in line])))}"><div class="rp-t">이어진 녹음 같다</div>'
                f'<div class="rp-tail">{ui.esc(who)} · {_gaps(line)}</div></a><span class="msr rp-cue" aria-hidden="true">chevron_right</span></div>')
    return f'<div class="jn-top">{out}</div>' if out else ""


def tails(mids):
    """`{회의록: 꼬리 조각}` — 「녹음 1개 빠짐」이나 「녹음 2개」. 목록 한 장이 기록과 녹음을 한 번만 읽는다."""
    def make():
        records, recs = joinfile.records(meetings.MEETINGS_DIR)[0], apprec.all_recs()
        some, out = any(r.get("joined") for r in recs), {}
        for mid in mids:
            gone = len(join.leftover(mid, recs)) if some else 0
            if gone:
                out[mid] = f'<span class="mt-need">녹음 {gone}개 빠짐</span>'
            elif mid in records:
                out[mid] = f'녹음 {len(records[mid]["parts"])}개'
        return out
    return _safe(make, {})


# ── 「폰에서 받은 녹음」 카드 ───────────────────────────────────────────────

def rec_groups(recs, token, apart=()):
    """카드의 녹음들을 묶음마다 → `[([녹음], 그 밑의 줄)]`. 이어진 것은 녹음한 차례로 붙여 앞에 세우고, 상관없는 것은 그 뒤에 온 차례 그대로다."""
    return _safe(lambda: _rec_groups(recs, token, apart), [(recs, "")])


def _rec_groups(recs, token, apart):
    out, used = [], set()

    def take(some, line):
        some = sorted((r for r in some if r["id"] not in used), key=lambda r: r["at"])
        if some:
            used.update(r["id"] for r in some)
            out.append((some, line))

    groups = {}
    for r in recs:
        if apprec.open_group(r):
            groups.setdefault(r["join"], []).append(r)
    for line in sorted(join.offers(days=OFFER_DAYS), key=lambda x: -x[-1]["at"]):
        if len(line) < 2 or all(r["mid"] for r in line) or not _askable(line):
            continue
        rids, gids = {r["rid"] for r in line}, {r["gid"] for r in line if r["gid"]}
        take([r for r in recs if r["id"] in rids or apprec.open_group(r) in gids], rec_offer(line, token))
    for mine in groups.values():
        take(mine, _line(ui.icon("hourglass_top"), "다 되면 회의록 하나가 된다", "늦어지면 온 것부터 정리하고 나머지는 합칠지 묻는다",
                         _undo("/meetings/join/rec", token, [("r", r["id"]) for r in mine] + [("off", "1")], "하나로 받기 되돌리기"), "mut"))
    if apart:
        take([r for r in recs if r["kind"] == "meeting" and _key_of(r) in apart], _apart_line(apart, token, [], _these(len(apart))))
    rest = [r for r in recs if r["id"] not in used]
    return out + ([(rest, "")] if rest else [])


def _key_of(rec):
    return join._key(join.start_of("", join._rec_meta(rec))[0])


def rec_act(card):
    """폰 ＋ 의 「하나로 받기」 칸. 카드의 묶음이 하나면 그 단추를 대신 누른다. 둘 이상이면 어느 것인지 가를 이름이 칸에 안 들어가니
    (`ui.ACT_NAME_MAX`) 말없이 첫째를 누르지 않고, 묶음마다 이름이 선 카드로 간다."""
    n = card.count('data-pact="join-rec"')
    if not n:
        return ()
    return REC_ACT if n == 1 else tuple((*a[:3], "/meetings#rec") for a in REC_ACT)


def rec_offer(line, token):
    """이어진 녹음 밑의 「하나로 받기」와 「따로 두기」. `line` 은 `join.offers` 의 묶음 하나다."""
    keys = [k for r in line for k in r["keys"]]
    new = [i for i, r in enumerate(line) if not r["gid"]]
    if any(r["gid"] for r in line) and len(new) == 1:
        i = new[0]                      # 하나로 받기로 한 뒤에 닿은 것 — 이미 묶은 것끼리는 따로 두지 않는다
        a, b = (line[i - 1], line[i]) if i else (line[0], line[1])
        keys = [a["keys"][-1], b["keys"][0]]
        bold = f'「{line[i]["name"]}」도 이어진 것 같다'
        more = (f'하나로 받기로 한 녹음이 끝나고 {_dur(b["at"] - a["end"])} 뒤에 시작했다' if i
                else f'하나로 받기로 한 녹음이 시작하기 {_dur(b["at"] - a["end"])} 앞에 끝났다')
    elif len(line) == 2 and any(r["mid"] for r in line):
        a, b = line
        made = a if a["mid"] else b
        bold = f'「{made["name"]}」 회의록과 이어진 것 같다'
        more = f'{_no(made["mid"])} · ' + (f'{repo_state.josa(a["name"], "이", "가")} 끝나고 {_dur(b["at"] - a["end"])} 뒤에 시작했다' if a["mid"]
                                           else f'{repo_state.josa(b["name"], "이", "가")} 시작하기 {_dur(b["at"] - a["end"])} 앞에 끝났다')
    elif len(line) == 2:
        a, b = line
        bold, more = f"{TWO} 이어진 것 같다", f'{_clock(a["at"])} 시작 {_dur(a["length"])}, {_clock(b["at"])} 시작 · {_gaps(line)}'
    else:
        last = line[-1]
        bold = f"{THREE if len(line) == 3 else f'녹음 {len(line)}개가'} 이어진 것 같다"
        more = f'{_clock(line[0]["at"])} ~ ' + (_clock(last["end"]) if last["length"] else f'{_clock(last["at"])} 시작') + f" · {_gaps(line)}"
    ask = _form("/meetings/join/rec", token, [("r", r["rid"]) for r in line], "하나로 받기", "jn-out jn-ask", attrs=' data-pact="join-rec"')
    no = _form("/meetings/join/apart", token, [("k", k) for k in keys], "따로 두기", "jn-txt")
    return _line(ui.icon("join"), bold, more) + f'<div class="jn-2">{ask}{no}</div>'


# ── 확인 ──────────────────────────────────────────────────────────────────

def _stop(bold, more, link="", soon=False, code=200):
    return {"bold": bold, "more": more, "link": link, "soon": soon, "code": code}


def _go(href, label, attrs=""):
    return f'<a class="jn-go" href="{ui.esc(ui.addr(href))}"{attrs}>{ui.esc(label)}</a>'


def same(mids):
    """고른 것이 모두 한 합친 회의록에 이미 들어 있으면 그 회의록, 아니면 `""` — 화면을 세우지 않고 거기로 간다."""
    heads = {join.parent(m) or m for m in mids}
    head = heads.pop() if len(heads) == 1 else ""
    rec = join.load(head) if head else None
    return head if rec and not rec["undone"] else ""


def _look(mids, order):
    """확인 화면이 보일 것 → `(줄들, 합치는 바탕이 된 합친 기록들, 막는 까닭)`. 고쳐야 풀리는 까닭이 기다리면 풀리는 것보다 먼저다."""
    metas = {m: meetings.load_meta(m) for m in mids}
    if None in metas.values():
        return [], {}, _stop("없는 회의록이 섞였다", "지워졌거나 주소가 틀렸다.", _go("/meetings", "목록에서 다시 고르기"), code=404)
    if len(mids) < 2:
        return [], {}, _stop("하나 더 골라야 합친다", "이어진 회의록을 목록에서 고른다.", _go("/meetings", "목록에서 고르기"))
    up = {m: join.parent(m) for m in mids}
    held = next((m for m in mids if up[m]), "")
    if held:
        head, no = up[held], _no(up[held])
        rest = list(dict.fromkeys([head, *(up[m] or m for m in mids)]))
        rows = join._lay([m for m in mids if join.load(m) is None], {}, order)
        return rows, {}, _stop("이미 다른 회의록에 들어 있다",
                               f'{_said(_title(held, metas[held]), "은", "는")} {repo_state.josa(no, "에", "에")} 합쳐졌다. 나머지를 {repo_state.josa(no, "에", "에")} 합칠 수 있다.',
                               _go(address(rest), f'{repo_state.josa(no, "과", "와")} 합치기', " data-jn-swap"))
    try:
        rows = join.plan(mids, order)
        targets, joined, parts = join._gather(mids)
    except join.Refused as e:
        return [], {}, _stop("합치지 않았다", e.why + ".", code=e.code)
    if order:
        rows = _in_time(mids, rows)
    undone = next((t for t in targets if (join.load(t) or {}).get("undone")), "")
    if undone:
        return rows, joined, _stop("되돌린 합친 회의록이 섞였다", f'{_said(_title(undone), "은", "는")} 합치기를 되돌린 회의록이다. 나뉜 회의록을 골라 합친다.',
                                   _go("/meetings", "목록에서 다시 고르기"))
    return rows, joined, _block(mids, rows, joined, parts)


def _in_time(mids, rows):
    """시각을 아는 녹음끼리는 녹음한 차례로 다시 세운다 — 주소의 `order` 는 모르는 것의 자리만 정한다."""
    known = iter(sorted((r for r in rows if r["known"]), key=lambda r: (r["at"], r["mid"])))
    want = [next(known)["mid"] if r["known"] else r["mid"] for r in rows]
    return rows if want == [r["mid"] for r in rows] else join.plan(mids, want)


def _block(mids, rows, joined, parts):
    """합치지 못하는 까닭 — `join.make` 가 재는 것을 누르기 전에 말한다. 없으면 None."""
    inside = {p["mid"] for rec in joined.values() for p in rec["parts"]}
    loose = [r["length"] for r in rows if r["mid"] not in inside] if len(rows) > 2 else []
    if len(parts) > join.MAX_PARTS:
        over = len(parts) - join.MAX_PARTS
        return _stop(f"한 번에 {join.MAX_PARTS}개까지 합친다", f"녹음이 {len(parts)}개다. {over}개를 빼면 합칠 수 있다.")
    total = sum(r["length"] for r in rows)
    if total > join.MAX_SECS:
        out = ("하나를 빼면 합칠 수 있다." if loose and total - max(loose) <= join.MAX_SECS
               else "여럿을 빼야 합칠 수 있다." if len(loose) > 2 else "더 짧은 녹음끼리만 합칠 수 있다.")
        return _stop(f"{join.MAX_SECS // 3600}시간까지 합친다", f"이으면 {_dur(total)}이다. {out}")
    every = [*parts, *joined]
    for m in every:
        try:
            picks.load(m)
        except picks.Broken:
            return _stop("합치지 않았다", f"「{_title(m)}」의 고른 할 일 기록(picks.json)을 못 읽었다. 회의록은 모두 그대로다.")
    bare = next((m for m in parts if not (meetings.read_text(m, "raw.txt") or "").strip()), "")
    if bare:
        return _stop("아직 못 합친다", f'{_said(_title(bare), "은", "는")} 원문이 아직 없다.', soon=True)
    try:
        join._no_waiting(mids)
    except join.Refused as e:
        return _stop("아직 못 합친다", e.why + ".", soon=True)
    after = "끝나면 알림이 오고, 이 화면을 열어 두면 저절로 풀린다."
    busy = next((m for m in joined if join._busy(m)), "")
    if busy:
        return _stop("아직 못 합친다", f'{repo_state.josa(_no(busy), "을", "를")} 정리하는 중이다. {after}', soon=True)
    busy = next((m for m in every if reply.running(m)), "")
    if busy:
        return _stop("아직 못 합친다", f"「{_title(busy)}」의 회신 초안을 쓰는 중이다. {after}", soon=True)
    return None


def _picked(rows, joined):
    """`({녹음: 이미 고른 수}, 모두)` — 이미 합친 녹음의 것은 합친 회의록의 기록에서 그 자리로 센다. 못 읽으면 세지 않는다."""
    out, total = {}, 0
    with contextlib.suppress(OSError, sqlite3.Error, picks.Broken), contextlib.closing(tracker.connect()) as conn:
        inside = {p["mid"]: (head, p) for head, rec in joined.items() for p in rec["parts"]}
        for one in dict.fromkeys(inside[r["mid"]][0] if r["mid"] in inside else r["mid"] for r in rows):
            board = picks.board(one, conn)
            got = [it.get("sec") for it in board["items"] if it["act"]]
            total += len(got) + len(board["old"])
            if one not in joined:
                out[one] = len(got) + len(board["old"])
                continue
            for sec in (s for s in got if s is not None):
                at = [p["mid"] for p in joined[one]["parts"] if p["offset"] <= sec]
                if at:
                    out[at[-1]] = out.get(at[-1], 0) + 1
    return out, total


def _part(i, rows, many, inside, order, mids, at, picked):
    """녹음 한 줄. 셋부터 「빼기」가, 시작을 모르면 밑에 「위로」「아래로」가 선다 — 모두 이 화면의 주소를 바꾸는 링크다."""
    r, n = rows[i], len(rows)
    meta = meetings.load_meta(r["mid"]) or {}
    name, title = join._said_name(meta), _title(r["mid"], meta)
    more = " · ".join(ui.esc(x) for x in (name if name != title else "",) if x)
    start = _start(r, many)
    # 데스크톱은 시작이 제 칸에 서므로 꼬리의 것은 날이 섞였거나 모를 때만 보인다
    more += (f'<span class="{"" if many or not r["known"] else "jn-ph"}">{" · " if more else ""}{start}</span>')
    if picked.get(r["mid"]):
        more += f' · <b>고른 할 일 {picked[r["mid"]]}</b>'
    drop = ""
    if n > 2:
        rest = [m for m in mids if m != r["mid"]]
        drop = "<span></span>" if r["mid"] in inside or len(rest) == len(mids) else (
            f'<a class="jn-x" data-jn-swap href="{ui.esc(ui.addr(address(rest, [m for m in order if m != r["mid"]], at if at != r["mid"] else "")))}"'
            f' aria-label="{ui.esc(name)} 빼기">빼기</a>')
    out = (f'<li class="jn-p"><span class="jn-n">{i + 1}</span><div><b>{ui.esc(title)}</b><p class="jn-m">{more}</p></div>'
           f'<span class="jn-s">{_clock(r["at"]) if r["known"] else "모름"}</span><span class="jn-t">{_dur(r["length"]) if r["length"] else "길이 모름"}</span>{drop}</li>')
    if r["known"]:
        return out
    ids = [x["mid"] for x in rows]

    def move(j, label):
        if not 0 <= j < n:
            return f'<span class="btn sm jn-out" aria-disabled="true">{label}</span>'
        seq = list(ids)
        seq[i], seq[j] = seq[j], seq[i]
        return f'<a class="btn sm jn-out" data-jn-swap href="{ui.esc(ui.addr(address(mids, seq, at)))}" aria-label="{ui.esc(name)} {label}">{label}</a>'
    return out + f'<li class="jn-mv">{move(i - 1, "위로")}{move(i + 1, "아래로")}</li>'


def _had_sound(meta):
    """소리가 있던 글인가 — 붙여 넣었거나 글 파일로 올린 것에는 지워질 소리가 없었다."""
    return (meta.get("source") in (apprec.DOC_SOURCE, "audio")
            or os.path.splitext(meta.get("orig_name") or "")[1].lower() in audiofind.AUDIO_EXTS)


def _notes(rows, joined, base, fresh, total):
    """합치면 무엇이 바뀌나 — 해당 없는 줄은 없다."""
    n, out, same = len(rows), [], False
    if base:
        no = _no(base)
        for other in (m for m in joined if m != base):
            o = _no(other)
            out.append(f'{o} 의 녹음이 {repo_state.josa(no, "으로", "로")} 들어가고 {repo_state.josa(o, "은", "는")} 목록에서 빠진다.')
        if len(joined) == 1:
            out.append(f'{repo_state.josa(no, "이", "가")} 그대로 남고 녹음만 {fresh}개 는다.')
        out = [ui.esc(x) for x in out]
        back = f"언제든 되돌릴 수 있다. 되돌리면 녹음 {n}개가 모두 따로 나뉘고, 합친 뒤에 고른 할 일은 {ui.esc(no)} 에 남는다."
    else:
        old = join._undone_same([r["mid"] for r in rows], {})
        same = bool(old) and [p["mid"] for p in join.load(old)["parts"]] == [r["mid"] for r in rows] and (meetings.load_meta(old) or {}).get("status") == "완료"
        out.append(f'되돌렸던 {ui.esc(repo_state.josa(_no(old), "이", "가"))} 그대로 돌아오고 이 {n}건은 목록에서 빠진다.' if old
                   else f"회의록 하나가 새로 생기고 이 {n}건은 목록에서 빠진다.")
        back = "언제든 되돌릴 수 있다. 합친 뒤에 고른 할 일만 합친 회의록에 남는다."
    if total:
        out.append(f"<b>이미 고른 할 일 {total}건은 합친 회의록으로 옮긴다.</b> 만든 이슈도 그대로 쓴다. 다시 정리한 글에서 못 찾은 것만 다시 묻는다.")
    # 되돌렸던 것이 같은 차례로 돌아오면 정리해 둔 글을 그대로 쓴다 — 다시 정리하지 않고 알림도 없다
    out += [back] if same else ["요약과 할 일은 회의 전체로 다시 정리한다. 끝나면 알림이 온다.", back]
    if not all(r["known"] for r in rows):
        out.append("시작 시각을 모르는 녹음이 있다. 차례가 맞는지 보고 「위로」와 「아래로」로 바꾼다.")
    metas = [meetings.load_meta(r["mid"]) or {} for r in rows]
    if not same and any(_had_sound(m) and not audiofind.resolve_audio(*audiofind.match_names(m)) for m in metas):
        out.append("소리가 지워진 녹음이 있어 같은 사람이 둘로 나뉠 수 있다. 합친 뒤 둘에 같은 이름을 붙이면 글에 한 이름으로 나온다.")
    return out


def confirm(mids, order, token, why="", at="", soon=False):
    """확인 화면 → `(code, html)`. 스크립트 없이 GET 과 폼만으로 끝까지 된다. `why` 는 누른 뒤에 거절된 까닭이고, 화면이 스스로 아는
    까닭이면 그 글을 쓴다. `at` 은 이 화면을 연 회의록이다 — 고른 것 가운데 하나일 때만 쓴다."""
    mids = list(dict.fromkeys(mids))
    at = at if meetings.ID_RE.match(at or "") and at in mids else ""
    order = [m for m in order or () if meetings.ID_RE.match(m)]
    rows, joined, stop = _look(mids, order)
    pressed = bool(why)
    if why and stop is None:
        stop = _stop("아직 못 합친다" if soon else "합치지 않았다", why + ("" if why.endswith(".") else "."), soon=soon)
    alert = ""
    if stop:
        role = "status" if stop["soon"] else "alert"
        alert = (f'<div class="jn-note {"hold" if stop["soon"] else "bad"}" role="{role}" tabindex="-1" autofocus>'
                 f'{ui.icon("hourglass_top") if stop["soon"] else ui.icon("warning")}<div><b>{ui.esc(stop["bold"])}</b><p>{ui.esc(stop["more"])}</p>{stop["link"]}</div></div>')
    card = _card(rows, joined, mids, order, token, at, stop) if len(rows) > 1 else ""
    hold = bool(stop and stop["soon"])
    # 누른 뒤의 화면은 POST 의 답이라 그대로 다시 받으면 합치기를 또 보낸다 — 보기만 하는 주소로 옮긴다
    turn = f'<meta http-equiv="refresh" content="{FRESH_S};url={ui.esc(ui.addr(address(mids, order, at)))}">' if hold and pressed else ""
    body = f'{turn}<style>{meetings.CSS}</style><style>{CSS}</style><div class="jn-cf">{alert}{card}</div><script>{JS}</script>'
    return (stop or {}).get("code", 200), ui.page("회의록", body, active="/meetings", stage_name="합치기", recent="합치기",
                                                  refresh=FRESH_S if hold and not pressed else None)


def _card(rows, joined, mids, order, token, at, stop):
    n, many = len(rows), _mixed(rows)
    inside = {p["mid"] for rec in joined.values() for p in rec["parts"]}
    base = join._base(joined) if joined else ""
    fresh = n - len(joined[base]["parts"]) if base else n
    picked, total = _picked(rows, joined)
    head = f'{_no(base)} 에 녹음 {fresh}개를 합친다' if base else f"녹음 {n}개를 이 차례로 합친다"
    sub = (f"{_title(base)} · " if base else "") + _total(rows)
    items = []
    for i, r in enumerate(rows):
        if i:
            text, bad = _between(rows[i - 1], r)
            items.append(f'<li class="jn-gap{" w" if bad else ""}">{ui.icon("warning") if bad else ""}{text}</li>')
        items.append(_part(i, rows, many, inside, order, mids, at, picked))
    line = next((x for x in _safe(join.offers, []) if {r["mid"] for r in x} == set(mids) and len(x) == len(mids)), None)
    apart = no = ""
    if line:
        back = [("at", at)] if at else [("next", "list")]
        keys = "".join(ui.hidden(k, v) for k, v in [("k", k) for r in line for k in r["keys"]] + back)
        apart = f'<form id="jn-apart" action="{ui.base()}/meetings/join/apart" method="post">{ui.hidden("token", token)}{keys}</form>'
        no = '<button type="submit" form="jn-apart" class="btn sm jn-out">따로 두기</button>'
    fields = "".join(ui.hidden("m", m) for m in mids) + (ui.hidden("order", ",".join(r["mid"] for r in rows)) if order else "")
    fields += ui.hidden("at", at) if at else ""
    go = f'<button type="submit" class="btn jn-cta"{" disabled" if stop else " autofocus"}>이대로 합치기</button>'
    return (f'<section class="card jn-c{" x" if n > 2 else ""}"><div class="jn-h"><h2>{ui.esc(head)}</h2><p class="jn-m">{ui.esc(sub)}</p></div>'
            '<div class="jn-cols" aria-hidden="true"><span></span><span>녹음</span><span>시작</span><span>길이</span></div>'
            f'<ol>{"".join(items)}</ol><ul class="jn-u">{"".join(f"<li>{x}</li>" for x in _notes(rows, joined, base, fresh, total))}</ul>{apart}'
            f'<form class="jn-dock" action="{ui.base()}/meetings/join" method="post" data-jn-make>{ui.hidden("token", token)}{fields}'
            f'<a class="jn-x" data-jn-stop href="{ui.esc(ui.addr(f"/meetings/{at}" if at else "/meetings"))}">그만</a>{no}{go}</form></section>')
