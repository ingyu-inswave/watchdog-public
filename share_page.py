"""`/app/share` 「어디에 넣을까」(이슈 #20652) — 폰의 「공유」로 관제소 앱에 온 파일과 글을 어느 작성 칸에 넣을지 고르는 화면의 서버 몫.

- 서버는 목록만 그린다. 파일은 폰 안에 있고(앱이 웹뷰의 요청을 가로채 답한다) 고르는 것만으로는 아무것도 안 나간다. 미리보기, 붙이기, 되돌리기는
  `web/share.js` 가 한다. 글과 차례의 정본은 `specs/2026-12-23-share-image-20652-mockups/decisions.md` 다(맨 위 2회차 상자가 이긴다).
- 몸이 여럿이다(`data-sh`): `noapp`(앱이 아니다 — 스크립트가 없어도 보이는 것), `pick`(고르는 화면), `refused`(넣을 것이 없다), `gone`(들고
  있는 것이 없다), `done`(새 이슈를 담았다 — 글과 주소는 `web/share.js` 가 채운다). 스크립트가 하나만 남긴다.
- 묶음의 차례는 자주 공유한 곳(`often`), 진행 중인 기술지원(`fields`), 최근 대화(`recent`), 답 기다리는 결정(`decisions`), 새로 시작이고, 조수
  (`secretary`)는 바닥 단추다. 같은 대화는 앞선 묶음에만 선다.
- 사진을 받는 제공자가 있으면(`photo`) 「새 메모」가 숨은 채 서고 사진 올리기 스크립트가 함께 실린다. 「회의」 묶음과 찾기의 회의록(자리 `meet:…`)은
  들고 있는 것이 모두 그림일 때만 `web/share.js` 가 청해 보인다. 제공자가 없으면 그 어느 것도 없다(이슈 #20792).
- 「내가 글을 보낸 때」는 이 PC 의 `issue_session_chat` 이다(팀 서버로 안 가는 표라 모두 내 글이다). 보내지 않은 예약·임시저장은 안 센다.
- 자리의 글자(`data-to`·`data-att`): 대화 `<번호>`, 결정 `<번호>.<차례>`, `newtalk`, `newissue`, 자료 `file:<번호>`·`file:p:<프로젝트 키>`.
- 보낸 기록은 `share_log`(이슈, 때) 하나고 90일이 지난 행은 쓸 때 지운다. 파일 이름과 공유한 글은 여기 오지 않는다.
"""
import collections
import datetime as dt
import json
import re
import sqlite3
import traceback

import askcopy
import auth
import config
import defaults
import donefacts
import fieldstart
import secretary as secretary_mod
import secretary_ledger
import tracker
import ui
import view

PATH = "/app/share"
LIST_PATH = PATH + "/list"
OK_PATH = PATH + "/ok"
SENT_PATH = PATH + "/sent"
FILE_PREFIX = PATH + "/file/"          # 앱이 가로채는 주소 — 서버에는 없다(404). 열쇠가 들어 있어 로그에는 가려 적는다(`redact`)

OFTEN_DAYS = 14                        # 자주 공유한 곳이 세는 날
HALF_DAYS = 3                          # 이만큼 지나면 한 번이 반 번이다
KEEP_DAYS = 90                         # 보낸 기록을 두는 날
DECS = 3                               # 처음에 보이는 결정 줄
FIND_MAX = 30                          # 찾은 줄의 상한
FIND_FIRST = 10                        # 찾기를 열고 아직 안 친 때의 최근 대화 줄

ICON = {"sec": "room_service", "talk": "chat", "field": "support_agent", "dec": "call_split"}
DEC_SHUT = "방금 답이 나갔다. 다른 곳을 고른다"
TALK_SHUT = "끝난 대화라 글을 받지 않는다. 다른 곳을 고른다"
FILE_SHUT = "없어진 자리다. 다른 곳을 고른다"

_HEAD_RE = re.compile(r"^\[(?:조수|기술지원)\] ")
_NUM = r"[1-9][0-9]{0,8}"
_TALK_RE = re.compile(_NUM)
_DEC_RE = re.compile(rf"({_NUM})\.({_NUM})")
_FILE_RE = re.compile(rf"file:({_NUM})")
_PRJ_RE = re.compile(r"file:p:(.{1,200})")
_ADDR_RE = re.compile(rf"#?({_NUM}(?:\.{_NUM})?)")


# ── 자료 ────────────────────────────────────────────────────────────────────


def _issues(conn):
    """`{번호: 대화 하나}` — 이슈와 일반 대화 전부. `at` 은 내가 마지막으로 글을 보낸 때(기술지원과 대화는 만든 때도 친다), 없으면 빈 글이다.
    임시 조수는 뺀다. 팀으로 올려 봉한 옛 번호는 새 번호 하나로 접는다 — 내 글은 옛 번호에 남아 있어 그때를 새 번호가 잇는다."""
    sent = dict(conn.execute("SELECT issue_id, MAX(created) FROM issue_session_chat"
                             f" WHERE {tracker.CHAT_MINE} AND state<>'withdrawn' GROUP BY issue_id").fetchall())
    out = {}
    for iid, title, state, tags, kind, created, updated, plain, arch in conn.execute(
            "SELECT i.id, i.title, i.state, i.tags, i.kind, i.created, i.updated, p.issue_id IS NOT NULL, COALESCE(p.archived_at,'')"
            " FROM issue_live i LEFT JOIN plain_chat p ON p.issue_id=i.id"):
        tag = {"tags": tags}
        if secretary_ledger.is_temp(tag):
            continue
        k = "sec" if secretary_ledger.is_secretary(tag) else "field" if fieldstart.is_field(tag) else "talk"
        at = max(sent.get(iid) or "", created if k == "field" or plain else "")
        out[iid] = {"id": iid, "title": title, "k": k, "chat": kind == tracker.CHAT_KIND, "done": state == "done", "arch": bool(arch),
                    "at": at, "updated": updated or "", "olds": ()}
    for old, new in donefacts.promoted(conn).items():
        was = out.pop(old, None)
        if new in out:
            out[new]["olds"] += (old,)
            out[new]["at"] = max(out[new]["at"], was["at"] if was else "")
    return out


def _name(r):
    return _HEAD_RE.sub("", r["title"]) + (" 조수" if r["k"] == "sec" else "")


def _go(r, tail=""):
    """그 대화를 여는 주소(접두 없음). `tail` 은 결정 카드의 조각이다."""
    n = int(r["id"])
    return (f"/secretary/{n}" if r["k"] == "sec" else f"/talk/{n}" if r["chat"] else f"/issues/{n}/talk") + tail


def _talk(r, *, found=False):
    """대화 하나 → 그릴 줄. 찾은 줄(`found`)은 조수에도 번호를 달고 보관을 말한다."""
    num = f"#{r['id']}"
    if r["k"] == "sec":
        sub = f"조수 · {num}" if found else "조수"
    else:
        sub = f"기술지원 · {num}" if r["k"] == "field" else "대화" if r["chat"] else num
    if r["done"] and (found or r["k"] != "sec"):
        sub += " · 끝남"
    if r["arch"]:
        sub += " · 보관"
    return {"to": str(r["id"]), "k": r["k"], "t": _name(r), "sub": sub, "at": r["at"] or r["updated"], "go": _go(r), "id": r["id"],
            "file": not r["chat"]}


def _recent_first(rows):
    return sorted(rows, key=lambda r: (r["at"], r["id"]), reverse=True)


def often(conn, now, n, issues=None):
    """자주 공유한 곳 — 공유로 넣고 실제로 보낸 대화를 최근 14일의 횟수(사흘마다 반)로 더해 큰 것부터 `n` 줄. 조수는 바닥 단추와 겹쳐 빼고,
    글을 안 받는 대화(임시 조수, 없어진 이슈)와 보관한 대화도 뺀다."""
    if n <= 0:
        return []
    issues = _issues(conn) if issues is None else issues
    moved = {old: r["id"] for r in issues.values() for old in r["olds"]}
    score, last = collections.Counter(), {}
    for iid, at in conn.execute("SELECT issue_id, at FROM share_log WHERE at>=?",
                                ((now - dt.timedelta(days=OFTEN_DAYS)).isoformat(timespec="seconds"),)):
        iid = moved.get(iid, iid)
        r = issues.get(iid)
        if r is None or r["k"] == "sec" or r["arch"]:
            continue
        days = max(0.0, (now - dt.datetime.fromisoformat(at)).total_seconds() / 86400)
        score[iid] += 0.5 ** (days / HALF_DAYS)
        last[iid] = max(last.get(iid, ""), at)
    return [_talk(issues[i]) for i in sorted(score, key=lambda i: (score[i], last[i], i), reverse=True)[:n]]


def fields(conn, issues=None):
    """진행 중인 기술지원 — 안 끝난 것 모두, 마지막으로 움직인 것부터."""
    issues = _issues(conn) if issues is None else issues
    return [_talk(r) for r in _recent_first(r for r in issues.values() if r["k"] == "field" and not r["done"])]


def recent(conn, n, issues=None, skip=()):
    """최근 대화 — 내가 마지막으로 글을 보낸 때 새것부터 `n` 줄. 끝난 이슈도 남고 보관한 대화는 뺀다. `skip` 은 앞선 묶음에 선 번호다."""
    issues = _issues(conn) if issues is None else issues
    return [_talk(r) for r in _recent_first(r for r in issues.values() if r["at"] and not r["arch"] and r["id"] not in skip)[:max(0, n)]]


def secretary(conn, issues=None):
    """바닥 단추의 조수 — 열린 조수 가운데 내가 마지막으로 글을 보낸 하나(보낸 적이 없으면 `secretary.open_all` 의 첫 조수), 없으면 None.
    `label` 은 단추의 글이다. 조수가 하나뿐이면 저장소를 안 적는다."""
    issues = _issues(conn) if issues is None else issues
    rows = [r for r in issues.values() if r["k"] == "sec" and not r["done"]]
    if not rows:
        return None
    r = _recent_first(rows)[0]
    if not r["at"]:
        r = next((issues[x["id"]] for x in secretary_mod.open_all(conn) if x["id"] in issues), r)
    return {**_talk(r), "label": ("조수" if len(rows) == 1 else _name(r)) + "에 넣기"}


def decisions(conn, issues=None, deferred=False):
    """답 기다리는 결정 — 새로 물은 것부터. 미룬 결정은 찾을 때만(`deferred`) 싣는다. 남의 요청의 물음은 내가 답할 것이 아니고, 요청의 물음은
    결정 카드가 아니라 요청 카드에서 답해 파일이 갈 칸이 없으니 둘 다 뺀다."""
    issues = _issues(conn) if issues is None else issues
    rows = [r for r in tracker.decisions(conn, state="open") if r["issue_id"] in issues and (deferred or not r["deferred_at"])]
    skip = askcopy.not_to_answer(conn) | askcopy.ask_ids(conn, {r["issue_id"] for r in rows})
    out = []
    for d in sorted(rows, key=lambda d: (d["created"], d["id"]), reverse=True):
        if d["issue_id"] in skip:
            continue
        r, addr = issues[d["issue_id"]], f"{int(d['issue_id'])}.{int(d['seq'])}"
        out.append({"to": addr, "k": "dec", "t": d["title"], "sub": f"{addr} · {_HEAD_RE.sub('', r['title'])}", "at": d["created"],
                    "go": _go(r, f"#dec-{int(d['id'])}"), "id": r["id"], "did": int(d["id"]), "file": False})
    return out


def first(conn, now):
    """첫 목록 한 벌 — 묶음마다 줄, 바닥의 조수. 같은 대화는 앞선 묶음에만 선다. 최근 대화는 자주 공유한 곳과 합쳐 설정보다 한 줄 많은 데까지다."""
    issues, who = _issues(conn), auth.acting_user()
    size = defaults.get(conn, "share.recent", who)
    oft = often(conn, now, defaults.get(conn, "share.often", who), issues)
    skip = {r["id"] for r in oft}
    fld = [r for r in fields(conn, issues) if r["id"] not in skip]
    sec = secretary(conn, issues)
    skip |= {r["id"] for r in fld} | ({sec["id"]} if sec else set())
    return {"often": oft, "fields": fld, "talks": recent(conn, min(size, size + 1 - len(oft)), issues, skip),
            "decs": decisions(conn, issues), "sec": sec}


def find(conn, q, meets=()):
    """찾은 줄 — 이름이 맞는 프로젝트, 번호가 꼭 맞는 것, 회의록(`meets`, 부른 쪽이 찾아 준 줄), 결정(미룬 것도), 내가 글을 보낸 대화, 열린 이슈, 끝난 이슈 차례로 `FIND_MAX` 줄. 맞춤은
    이슈 거르기 칸과 같은 규칙(`tracker.filter_match`)이다. 올린 이슈의 옛 번호를 치면 새 번호의 줄이 선다. `q` 가 비면 최근 대화 열 줄이다."""
    issues = _issues(conn)
    if not q.strip():
        sec = secretary(conn, issues)
        return [{**r, "sub": _talk(issues[r["id"]], found=True)["sub"]}
                for r in recent(conn, FIND_FIRST, issues, {sec["id"]} if sec else ())]
    prj = [_project(p, n) for p, n in _projects(conn) if tracker.filter_match(q, p["name"])]
    m = _ADDR_RE.fullmatch(q.strip())
    num = m[1] if m else ""
    exact, mine, live, done = [], [], [], []
    for r in _recent_first(r for r in issues.values() if tracker.filter_match(q, r["title"], ids=(r["id"], *r["olds"]))):
        (exact if num and num in map(str, (r["id"], *r["olds"])) else mine if r["at"] else done if r["done"] else live).append(r)
    for rows in (live, done):
        rows.sort(key=lambda r: (r["updated"], r["id"]), reverse=True)
    decs = [d for d in decisions(conn, issues, deferred=True) if tracker.filter_match(q, f"{d['sub']} {d['t']}", ids=(d["id"],))]
    decs.sort(key=lambda d: d["to"] != num)          # 안정 정렬 — 주소가 꼭 맞는 결정만 앞으로
    return (prj + [_talk(r, found=True) for r in exact] + [{**r, "k": "meet"} for r in meets] + decs
            + [_talk(r, found=True) for r in mine + live + done])[:FIND_MAX]


def _projects(conn):
    n = dict(conn.execute("SELECT project_id, COUNT(*) FROM project_file GROUP BY project_id").fetchall())
    return [(p, n.get(p["id"], 0)) for p in tracker.project_list(conn)]


def _project(p, n):
    return {"k": "prj", "t": p["name"], "key": p["key"], "sub": "프로젝트" + (f" · 첨부 {n}개" if n else "")}


# ── 누를 때와 보낸 뒤 ─────────────────────────────────────────────────────────


def check(conn, to):
    """고른 자리가 아직 받나 → `(코드, {"ok": …, "why": …})`. 모르는 꼴이면 400 이다. 대화는 끝난 임시 조수(`talkview.closed_temp`)와 없어졌거나
    팀으로 올려 봉한 번호만 안 받는다."""
    if to in ("newtalk", "newissue"):
        return 200, {"ok": True}
    if m := _DEC_RE.fullmatch(to):
        d = tracker.decision_by_addr(conn, int(m[1]), int(m[2]))
        ok, why = d is not None and d["state"] == "open", DEC_SHUT
    elif _TALK_RE.fullmatch(to):
        import talkview              # 함수 안 — 대화 면 모듈을 끌고 온다
        r = tracker.get(conn, int(to))
        ok, why = _is_live(r) and not talkview.closed_temp(r) and int(to) not in donefacts.promoted(conn), TALK_SHUT
    elif m := _FILE_RE.fullmatch(to):
        r = tracker.get(conn, int(m[1]))
        ok, why = _is_live(r) and r["kind"] != tracker.CHAT_KIND, FILE_SHUT
    elif m := _PRJ_RE.fullmatch(to):
        ok, why = any(p["key"] == m[1] for p in tracker.project_list(conn)), FILE_SHUT
    else:
        return 400, {"ok": False, "error": "모르는 자리다"}
    return 200, {"ok": True} if ok else {"ok": False, "why": why}


def _is_live(row):
    """이슈나 일반 대화인가 — 없는 번호와 인박스 조각은 아니다."""
    return row is not None and row["kind"] != "idea"


def sent(conn, body):
    """공유로 넣은 글이 실제로 나간 대화를 적는다 → `(코드, 답)`. 90일이 지난 행은 이때 지운다."""
    try:
        obj = json.loads(body or b"")
    except ValueError:
        obj = None
    to = obj.get("to") if isinstance(obj, dict) else None
    if not isinstance(to, str) or not _TALK_RE.fullmatch(to) or not _is_live(tracker.get(conn, int(to))):
        return 400, {"error": "모르는 자리다"}
    now = dt.datetime.now()
    conn.execute("DELETE FROM share_log WHERE at<?", ((now - dt.timedelta(days=KEEP_DAYS)).isoformat(timespec="seconds"),))
    conn.execute("INSERT INTO share_log(issue_id, at) VALUES(?,?)", (int(to), now.isoformat(timespec="seconds")))
    conn.commit()
    return 200, {"ok": True}


# ── 그리기 ──────────────────────────────────────────────────────────────────


def _hl(text, q):
    """친 낱말마다 `<mark>`."""
    words = sorted(set((q or "").split()), key=len, reverse=True)
    if not words:
        return ui.esc(text)
    cut = re.split("(" + "|".join(map(re.escape, words)) + ")", text, flags=re.I)
    return "".join(f"<mark>{ui.esc(s)}</mark>" if i % 2 else ui.esc(s) for i, s in enumerate(cut))


def _when(at, now):
    """오늘이면 시각, 아니면 날짜."""
    if at[:10] == now.date().isoformat():
        return at[11:16]
    return at[5:10] if at[:4] == str(now.year) else at[:10]


def _texts(r, q, tm=""):
    return (f'<span><span class="sh-t">{_hl(r["t"], q)}</span><span class="sh-u"><span class="sh-s">{_hl(r["sub"], q)}</span>'
            + (f'<span class="sh-tm">{ui.esc(tm)}</span>' if tm else "") + "</span></span>")


def _row(r, now, q="", late=False):
    did = f' data-did="{r["did"]}"' if "did" in r else ""
    return (f'<button type="button" class="sh-row" data-to="{ui.esc(r["to"])}" data-k="{r["k"]}"{did} data-go="{ui.esc(ui.addr(r["go"]))}"'
            f'{" data-late hidden" if late else ""}>{ui.icon(ICON[r["k"]])}{_texts(r, q, _when(r["at"], now))}</button>')


def _att(to, go, name):
    return (f'<button type="button" class="sh-att" data-att="{ui.esc(to)}" data-go="{ui.esc(ui.addr(go))}"'
            f' aria-label="{ui.esc(name)} 에 자료로 붙이기">{ui.icon("attach_file")}자료로</button>')


def _meet_row(r, q=""):
    """회의 줄 — 누르면 바로 보내 `data-go` 가 없다(갈 곳은 보낸 답이 말한다)."""
    return (f'<button type="button" class="sh-row" data-to="{ui.esc(r["to"])}" data-k="meet">{ui.icon(r["ic"])}'
            f'{_texts(r, q, r["tm"])}</button>')


def _found(r, now, q):
    """찾은 줄 — 이슈와 프로젝트 끝에 「자료로」가 하나 더 선다. 프로젝트는 대화가 없어 「자료로」뿐이고, 결정과 일반 대화, 회의록에는 첨부 칸이 없다."""
    if r["k"] == "meet":
        return _meet_row(r, q)
    if r["k"] == "prj":
        return (f'<div class="sh-two prj">{ui.icon("folder_open")}{_texts(r, q)}'
                + _att(f"file:p:{r['key']}", f"/projects/{r['key']}", r["t"]) + "</div>")
    if not r["file"]:
        return _row(r, now, q)
    return f'<div class="sh-two">{_row(r, now, q)}' + _att(f"file:{r['id']}", f"/issues/{r['id']}#files", r["t"]) + "</div>"


def _head(text):
    return f'<h2 class="sh-gh">{text}</h2>'


def _pair(photo=False):
    memo = (f'<button type="button" class="sh-btn" data-to="memo" data-k="memo" hidden>{ui.icon("sticky_note_2")}새 메모</button>'
            if photo else "")
    return (_head("새로 시작") + '<div class="sh-new">' + memo +
            f'<button type="button" class="sh-btn" data-to="newtalk" data-go="{ui.addr("/talk")}#new">{ui.icon("add_comment")}새 대화</button>'
            f'<button type="button" class="sh-btn" data-to="newissue">{ui.icon("note_add")}새 이슈</button></div>')


def _group(name, rows, now):
    return _head(name) + "".join(_row(r, now) for r in rows) if rows else ""


def meet_group(rows):
    """「회의」 묶음 — `photo_note` 의 줄(`to`·`ic`·`t`·`sub`·`tm`)을 다른 묶음과 같은 줄 마크업으로. 줄이 없으면 빈 글."""
    if not rows:
        return ""
    return _head("회의") + "".join(map(_meet_row, rows))


def first_html(got, now, photo=False):
    out = (_group("자주 공유한 곳", got["often"], now) + _group("진행 중인 기술지원", got["fields"], now) + _group("최근 대화", got["talks"], now)
           + f'<button type="button" class="sh-row go" data-act="find">{ui.icon("search")}'
           f'<span>{"다른 대화 찾기" if got["talks"] else "대화 찾기"}</span></button>')
    if got["decs"]:
        left = len(got["decs"]) - DECS
        out += _head("답 기다리는 결정") + "".join(_row(r, now, late=i >= DECS) for i, r in enumerate(got["decs"]))
        if left > 0:
            out += f'<button type="button" class="sh-row go" data-act="more">{ui.icon("expand_more")}<span>{left}건 더 보기</span></button>'
    return out + _pair(photo)


def find_html(rows, q, now, photo=False, meet=False):
    """`meet` 는 회의록도 함께 찾은 것이다 — 없다는 말이 그것을 따른다."""
    q = q.strip()
    if not rows and q:
        return (f'<p class="sh-zero" role="status">「{ui.esc(q)}」에 맞는 대화나 {"회의록" if meet else "결정"}이 없다</p>'
                + _pair(photo))
    if not rows:
        return _pair(photo)
    return ("" if q else _head("최근 대화")) + "".join(_found(r, now, q) for r in rows)


def bad_html(photo=False):
    """목록을 못 읽은 때의 목록 자리. 새로 시작하는 것은 된다."""
    return (f'<div class="sh-bad" role="alert">{ui.icon("warning")}<div><b>목록을 읽지 못했다</b>'
            '<p>파일은 그대로 있다. 새로 시작하는 것은 된다.</p>'
            f'<button type="button" class="sh-btn" data-act="reload" data-keep-label="next">{ui.icon("refresh")}다시 받기</button></div></div>' + _pair(photo))


def _dock(sec):
    pri = (f'<button type="button" class="sh-btn pri" data-to="{sec["to"]}" data-k="sec" data-go="{ui.esc(ui.addr(sec["go"]))}">'
           f'{ui.icon("room_service")}{ui.esc(sec["label"])}</button>' if sec else "")
    return (f'<div class="sh-dock" data-dock-at="list"><button type="button" class="sh-btn" data-act="close">닫기</button>{pri}</div>'
            '<div class="sh-dock" data-dock-at="find" hidden>'
            f'<button type="button" class="sh-ic" data-act="unfind" aria-label="찾기 그만" title="찾기 그만">{ui.icon("arrow_back")}</button>'
            f'<label class="sh-find">{ui.icon("search")}<input type="search" enterkeyhint="search" autocomplete="off"'
            ' aria-label="대화와 결정 찾기" placeholder="이름이나 번호">'
            f'<button type="button" class="sh-ic" data-act="wipe" aria-label="지우기" title="지우기" hidden>{ui.icon("filter_list_off")}</button>'
            '</label></div>')


def _none(at, ic, title, text, end, hidden=True):
    return (f'<main class="sh" data-sh="{at}"{" hidden" if hidden else ""}><div class="sh-none" role="status">{ic}<b>{title}</b>'
            f'<p data-why>{text}</p></div><div class="sh-dock">{end}</div></main>')


def _bodies(inner, sec):
    shut = '<button type="button" class="sh-btn" data-act="close">닫기</button>'
    return (
        _none("noapp", ui.icon("info"), "관제소 앱에서 여는 화면이다",
              "폰에서 사진이나 파일의 「공유」를 누르고 「관제소」를 고르면 이 화면이 그것을 들고 열린다.",
              f'<a class="sh-btn" href="{ui.addr("/")}">첫 화면으로</a>', hidden=False)
        + '<main class="sh" data-sh="pick" hidden><header class="sh-top"><h1>어디에 넣을까</h1><div class="sh-got">'
        '<ul class="sh-pics" aria-hidden="true"></ul><p class="sh-say" role="status"><b></b><small></small></p></div>'
        f'<p class="sh-line" role="status" hidden>{ui.icon("warning")}<span></span></p></header>'
        f'<div class="sh-list">{inner}</div>{_dock(sec)}</main>'
        + _none("refused", ui.icon("image"), "넣을 수 있는 파일이 없다", "", shut)
        + _none("gone", ui.icon("image"), "들고 있는 파일이 없다", "이미 보냈거나 닫았다. 파일을 다시 공유한다.", shut)
        + _none("sending", ui.icon("progress_activity"), "새 이슈를 보내는 중", "끝나면 여기서 말한다.",
                '<button type="button" class="sh-btn" data-act="resume">보내던 창 열기</button>')
        + _none("done", ui.icon("check_circle"), "", "", shut + f'<a class="sh-btn pri" href="{ui.addr("/issues")}">열기</a>'))


def _read(fn, empty):
    """DB 를 열어 `fn(conn)` — 못 읽으면 까닭을 로그에 남기고 `empty`."""
    try:
        conn = tracker.connect()
        try:
            return fn(conn)
        finally:
            conn.close()
    except (sqlite3.Error, OSError):
        traceback.print_exc()
        return empty


def render_page(token, now=None, photo=False):
    """GET /app/share — 위 탭과 하단 메뉴가 없는 문서. `ui.page` 를 안 쓰는 까닭은 크롬 끈 문서의 `web/panel.js` 가 안의 모든 링크에
    `chrome=0` 을 이어, 여기서 간 화면에 메뉴가 없어지기 때문이다. 새 이슈 창(`web/secwin.js`)은 이 문서 위에 열린다 — `body.nochrome` 이면
    조수 창은 안 서고 새 이슈 창만 선다. `photo` 는 사진을 받는 제공자가 있다는 것이다."""
    now = now or dt.datetime.now()
    got = _read(lambda conn: first(conn, now), None)
    sec = got["sec"] if got else _read(secretary, None)
    vst = ui.request_view()
    cred = ui.manifest_cred(config.request_is_relay())
    return (f'<!doctype html><html lang="ko"{ui.relay_doc_attrs()}{view.root_attrs(vst)}><meta charset="utf-8">'
            # 자판이 문서 높이를 줄이게 한다 — 찾기 칸이 자판 바로 위에 선다
            '<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover,interactive-widget=resizes-content">'
            f'{view.boot_script()}{ui.base_head()}<title>{ui.esc(ui.brand())} · 어디에 넣을까</title>'
            f'<link rel="manifest" href="{ui.addr(ui.manifest_url())}"{cred}><link rel="icon" href="{ui.addr(ui.icons()[0])}">'
            f'{view.theme_color(vst, ui.THEME_COLORS)}'
            f'<link rel="stylesheet" href="{ui.addr(ui.shell_css_url())}"><link rel="stylesheet" href="{ui.addr(ui.SHARE_CSS_URL)}">'
            f'<script src="{ui.addr(ui.FEEL_JS_URL)}"></script><script src="{ui.addr(ui.MOTION_JS_URL)}" defer></script>'
            f'<body class="nochrome sh-doc"><div id="share" data-token="{ui.esc(token)}"{" data-photo" if photo else ""}>'
            f'{_bodies(first_html(got, now, photo) if got else bad_html(photo), sec)}<template data-sh-bad>{bad_html(photo)}</template></div>'
            # 몸 바로 뒤다 — 앱 안에서 첫 그림이 안내로 번쩍이지 않게 먼저 고른다
            f'<script src="{ui.addr(ui.KEEP_JS_URL)}"></script>'            # 새 이슈 창의 쓰던 글이 사는 자리(이슈 #20683)
            f'<script src="{ui.addr(ui.TYPING_JS_URL)}"></script>'          # 새 이슈 창에서 글 쓰는 중 신호(이슈 #20877)
            + (f'<script src="{ui.addr(ui.PHOTOSEND_JS_URL)}"></script>' if photo else "") +
            f'<script src="{ui.addr(ui.SHARE_JS_URL)}"></script><script src="{ui.addr(ui.VIEW_JS_URL)}"></script>'
            f'<script src="{ui.addr(ui.SECRETARY_JS_URL)}"></script>'
            f'<script src="{ui.addr(ui.SECWIN_JS_URL)}"></script><script src="{ui.addr(ui.APPBRIDGE_JS_URL)}"></script></body></html>')


def render_list(q, now=None, photo=False, meets=None):
    """GET /app/share/list — `q` 가 None 이면 첫 목록(「다시 받기」), 글이면 찾은 줄(빈 글은 최근 대화 열) → `(코드, 목록 자리의 HTML)`.
    `meets(q)` 를 주면 그 회의록 줄을 섞는다. 못 읽으면 500 과 「다시 받기」다."""
    now = now or dt.datetime.now()

    def make(conn):
        if q is None:
            return first_html(first(conn, now), now, photo)
        return find_html(find(conn, q, meets(q) if meets else ()), q, now, photo, meets is not None)
    html = _read(make, None)
    return (500, bad_html(photo)) if html is None else (200, html)


def redact(path):
    """로그에 적을 주소 — 파일 주소의 열쇠와 찾기 글은 적지 않는다."""
    if path.startswith(FILE_PREFIX):
        return FILE_PREFIX + "<key>"
    head = path.partition("?")[0]
    return head if head == PATH or head.startswith(PATH + "/") else path
