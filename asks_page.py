"""`/asks` 화면(이슈 #20494 판 2 Task 7) — 관제소의 팀원 요청 목록과, 세션이 올린 요청 초안을 사람이 보내는 폼.

- **목록**(`GET /asks`)은 팀 서버의 받은 것·보낸 것·보내기 전(`GET /asks?box=in|out`, `GET /asks/drafts`)을 읽어 내 차례를 맨 위에 둔다.
  서버에 못 닿으면 사본(`team_ask`)으로 받은·보낸 것만 그리고, 보내기 전 구획에는 까닭 한 줄을 둔다(초안은 서버에만 있다).
- **보내기 전**(`GET /asks/draft/<초안>`)은 받는 사람·볼 수 있는 사람·답 기한만 고친다. 파일마다 남길 날수와 제목·근거·물음은 읽기만 하고
  「포털에서 고치기」 링크를 단다 — 서버에 날수 끝점이 없고 더하면 팀 서버 재배포가 든다(계획 결정 9).
- **보내기**(`POST /asks/draft/<초안>/send`)는 사람이 화면에서 누른 폼만 받는다. 명령 출처 머리나 세션 머리가 있으면 403(서버를 부르지
  않는다). 칸을 고쳤으면 화면이 읽은 `rev` 로 먼저 저장하고(그사이 바뀌었으면 409 — 친 값과 새 초안을 나란히), 이 PC 의 비밀값 규칙으로
  훑은 뒤(`askweb.local_hits`) 보낸다. 서버에 못 닿으면 아무것도 쌓지 않고 503 — 같은 `op_id` 로 다시 누르면 서버가 한 번만 받는다.
  보냈으면 초안을 기다리던 세션 줄(`ask_wait`)에 요청 번호를 채우고 그 요청 이슈 화면으로 보낸다. 카드 첫머리에 디스코드에 붙일 한 줄이 선다."""
import hashlib
import json
import sqlite3
import sys
import time

import askcard
import askcopy
import askweb
import teamapi
import teamsync
import tracker
import ui

PATH = "/asks"
DRAFT_PREFIX = "/asks/draft/"
SEND = "send"
TITLE = "팀원 요청"
SENT_WAIT_S = 4            # 보낸 뒤 그 요청의 사본이 오기를 기다리는 상한(초) — 오기 전에 이슈 화면으로 보내면 「없는 이슈」가 선다
MAX_ID = 18                # 초안 번호 자릿수 상한(sqlite 정수 안, 포털과 같다)
CLOSED_SHOWN = 50
VISIBLE_HELP = {"all": "팀 서버에 등록된 사람 모두가 읽는다", "pair": "나와 받는 사람만 읽는다", "picked": "나와 받는 사람, 아래에서 고른 팀원이 읽는다"}
NOT_JOINED = "이 관제소는 팀 서버에 합류하지 않았다"
DOWN_LIST = "팀 서버에 닿지 않아 이 관제소가 받아 둔 사본으로 그렸다"
DOWN_DRAFTS = "팀 서버에 닿지 않아 보내기 전 초안을 읽지 못했다. 초안은 팀 서버에만 있다 — 서버가 돌아오면 이 화면을 새로 연다."
DRAFT_GONE = "없는 초안이다. 이미 보냈거나 버렸을 수 있다."
REFUSED_DRAFT = "초안을 읽지 못했다. 이 관제소의 팀 서버 접속(토큰·판)을 설정 화면에서 본다. 초안은 팀 서버에 그대로 있다."
SESSION_REFUSED = "팀원 요청은 사람이 관제소 화면에서 눌러야 나간다 — 명령이나 세션은 초안까지만 올린다."
WHY = {**askcard.WHY,
       "rev_changed": "그사이 초안이 바뀌었다. " + askcard.NOT_SENT + " 아래 「새로 온 초안」을 보고 다시 누른다.",
       "incomplete": "빈 칸이 있다(받는 사람·제목·저장소·물음). " + askcard.NOT_SENT + " 글과 물음은 포털에서 채운다.",
       "unknown_person": "받는 사람이나 볼 사람이 팀 서버에 없거나 꺼져 있다. " + askcard.NOT_SENT + " 다시 고른다.",
       "unknown_repo": "켜진 팀 저장소가 아니다. " + askcard.NOT_SENT + " 저장소는 포털에서 고친다.",
       "to_self": "자기에게는 보내지 않는다. " + askcard.NOT_SENT,
       "bad_due": "답 기한을 날짜로 읽지 못했다. " + askcard.NOT_SENT,
       "too_many_drafts": "초안이 너무 많다. 안 쓰는 것을 포털에서 버린다.",
       "file_missing": "본문이 없는 파일이 있다. " + askcard.NOT_SENT + " 포털에서 빼고 다시 단다.",
       "not_found": DRAFT_GONE,
       "op_conflict": "이 화면에서 이미 한 번 보냈다. 그 뒤에 고친 값은 나가지 않았다. 화면을 새로 연다.",
       "local_secret": "이 PC 의 비밀값으로 보이는 곳이 있다. 팀 서버에 보내지 않았다. 포털에서 그 자리를 지우고 다시 누른다. 비밀값이 아니면 「비밀값이 아니다」를 누른다.",
       "unreachable": "팀 서버에 닿지 않아 보내지 않았다. 아무것도 쌓아 두지 않았다. 고친 값은 아래에 그대로 있다. 서버가 돌아오면 같은 단추를 다시 누른다"
                      " — 이미 나갔더라도 한 번만 받는다."}


def parse_draft_path(path):
    """`/asks/draft/<초안>` → (초안, "") · `/asks/draft/<초안>/send` → (초안, "send") · 그 밖은 None."""
    if not path.startswith(DRAFT_PREFIX):
        return None
    head, _, tail = path[len(DRAFT_PREFIX):].partition("/")
    if not head.isdecimal() or len(head) > MAX_ID or tail not in ("", SEND) or (tail == "" and path.endswith("/")):
        return None
    return int(head), tail


def _portal(path):
    try:
        url = teamapi.portal_url(path)
    except Exception:  # noqa: BLE001 — 팀 주소가 없으면 링크 없이
        return ""
    return url if url.startswith(("http://", "https://")) else ""


def _out_link(url, text):
    return f'<a href="{ui.esc(ui.addr(url))}" target="_blank" rel="noopener">{ui.esc(text)}</a>' if url else ""


def _same(a, b):
    return (a or "").lower() == (b or "").lower()


def _page(body, *, code=200, title=TITLE):
    return code, ui.page(title, f"<style>{ui.ASKCARD_CSS}</style>" + body, active=PATH)


def _not_joined():
    return _page('<div class="asks">' + ui.empty(NOT_JOINED + " — 팀원 요청은 팀 서버에 합류한 관제소에서 보고 보낸다.")
                 + f'<p class="meta ak-goto"><a href="{ui.esc(ui.addr("/team"))}">팀 서버 합류 화면</a></p></div>')


# ── 목록 ───────────────────────────────────────────────────────────────────

def _mine(a, me):
    """내 차례인가(포털 `_state_pill` 과 같다) — 받은 사람은 답을 기다릴 때, 보낸 사람은 되물음·답 옴·답하지 못함일 때."""
    if _same(a["to"], me):
        return a["state"] == "waiting"
    return _same(a["from"], me) and a["state"] in ("asked_back", "answered", "declined")


def _copy_rows(conn, me):
    """사본(`team_ask`)의 받은·보낸 요청 → 서버 `box_rows` 꼴."""
    if not askcopy.has_table(conn):
        return []
    now = time.strftime("%Y-%m-%dT%H:%M:%S")
    out = []
    for r in conn.execute("SELECT a.*, i.title FROM team_ask a LEFT JOIN issue_task i ON i.id=a.issue_id"
                          " WHERE a.to_login=? COLLATE NOCASE OR a.from_login=? COLLATE NOCASE ORDER BY a.issue_id", (me, me)).fetchall():
        r = dict(zip(r.keys(), tuple(r))) if hasattr(r, "keys") else r
        out.append({"issue_id": r["issue_id"], "title": r["title"] or "", "from": r["from_login"], "to": r["to_login"], "state": r["state"],
                    "due_at": r["due_at"] or "", "turned_at": r["turned_at"] or "",
                    "overdue": bool(r["due_at"]) and r["state"] == "waiting" and r["due_at"] < now})
    return out


def _counts(conn):
    """요청 번호 → 이번에 물은 물음 수(사본의 `items` — 서버 목록에는 물음이 없다)."""
    if not askcopy.has_table(conn):
        return {}
    return {r[0]: askcard._asked({"items": askcopy._loads(r[1])}) for r in conn.execute("SELECT issue_id, items FROM team_ask")}


def _row(a, me, names, counts):
    to_me = _same(a["to"], me)
    other = f"{askcard._name(names, a['from'])} → 나" if to_me else f"나 → {askcard._name(names, a['to'])}"
    due = ""
    if a["state"] in ("waiting", "asked_back") and a.get("due_at"):
        due = f"기한 지남({askcopy._due_text(a['due_at'])})" if a.get("overdue") else askcopy._due_text(a["due_at"])
    n = counts.get(a["issue_id"])
    bits = [other] + ([f"물음 {n}개"] if n else []) + ([due] if due else [])
    word = "답 보냄" if a["state"] == "answered" and to_me else askcard.STATE_WORDS.get(a["state"], a["state"])
    pill = ui.pill("warn" if _mine(a, me) else askcard.STATE_PILL.get(a["state"], "idle"), word)
    iid = int(a["issue_id"])
    title = a["title"] or f"#{iid}"
    return (f'<a class="ak-row" href="{ui.esc(ui.addr(askcard.card_loc(iid)))}">'
            f'<span class="ak-rt">{ui.esc(title)}</span>'
            f'<span class="meta ak-rm">{ui.esc(" · ".join(bits))}</span>'
            f'<span class="ak-rs{"" if _mine(a, me) else " ak-wide"}">{pill}</span>'
            f'<span class="meta ak-wide">#{iid} · {ui.esc(askcard._at(a.get("turned_at")))}</span></a>')


def _draft_row(d, names):
    b = d.get("body") or {}
    to = (b.get("to") or "").strip()
    bits = [f"나 → {askcard._name(names, to) if to else '(받는 사람 없음)'}", f"물음 {len(b.get('items') or [])}개",
            "Claude 가 저장한 초안" if d.get("by") == "agent" else "내가 저장한 초안"]
    did = int(d["id"])
    return (f'<a class="ak-row" href="{ui.esc(ui.addr(DRAFT_PREFIX + str(did)))}">'
            f'<span class="ak-rt">{ui.esc((b.get("title") or "").strip() or "(제목 없음)")}</span>'
            f'<span class="meta ak-rm">{ui.esc(" · ".join(bits))}</span>'
            f'<span class="ak-rs ak-wide">{ui.pill("acc", "보내기 전")}</span>'
            f'<span class="meta ak-wide">{ui.esc(askcard._at(d.get("updated")))} 저장</span></a>')


def _section(title, rows, empty="", ic=""):
    if not rows and not empty:
        return ""
    inner = "".join(rows) if rows else f'<p class="meta">{ui.esc(empty)}</p>'
    return (f'<div class="card asks-sec"><div class="card-head"><span class="card-title">{ui.icon(ic) + " " if ic else ""}{ui.esc(title)}'
            f'</span>{f"<span class=meta>{len(rows)}건</span>" if rows else ""}</div><div class="ak-rows">{inner}</div></div>')


def render_list():
    """`GET /asks` → (코드, 화면)."""
    conn = tracker.connect()
    try:
        me = askcopy.me(conn)
        if not me:
            return _not_joined()
        names = askcard._names(conn)
        counts = _counts(conn)
        down, drafts = False, []
        try:
            got_in, got_out = askweb.box(conn, "in"), askweb.box(conn, "out")
            rows = got_in["asks"] + got_out["asks"]
            names.update({p["login"]: p.get("name") or p["login"] for p in got_out.get("people") or () if p.get("login")})
            drafts = [d for d in askweb.drafts(conn) if d.get("kind") == "request"]
        except askweb.Unreachable:
            down, rows = True, _copy_rows(conn, me)
    finally:
        conn.close()
    groups = {"mine": [], "in": [], "out": [], "closed": []}
    for a in rows:
        key = "closed" if a["state"] == "closed" else "mine" if _mine(a, me) else "in" if _same(a["to"], me) else "out"
        groups[key].append((a.get("turned_at") or "", _row(a, me, names, counts)))
    for g in groups.values():
        g.sort(key=lambda x: x[0], reverse=True)

    def plain(key):
        return [r for _, r in groups[key]]
    closed = plain("closed")
    new = _portal("/asks")
    head = ('<div class="card"><div class="card-head"><span class="card-title">' + ui.icon("forum") + " 팀원 요청</span></div>"
            '<p class="meta">팀원 한 명에게 묻고 답을 받는다. 세션이 초안을 올리고, 사람이 여기서 「보내기」를 눌러야 나간다. 보내기 전에는 나만 본다.</p>'
            + (f'<p class="meta ak-goto">{_out_link(new, "포털에서 새로 쓰기")}</p>' if new else "") + "</div>")
    alert = ui.alert(DOWN_LIST, "받은 것·보낸 것만 보인다. 남의 새 답은 아직 안 왔을 수 있다.", "서버가 돌아오면 이 화면을 새로 연다.") if down else ""
    pending = (f'<div class="card asks-sec"><div class="card-head"><span class="card-title">보내기 전</span></div><p class="meta">{ui.esc(DOWN_DRAFTS)}</p></div>'
               if down else _section("보내기 전", [_draft_row(d, names) for d in drafts]))
    more = f'<p class="meta">최근 {CLOSED_SHOWN}건만 보인다.</p>' if len(closed) > CLOSED_SHOWN else ""
    body = ('<div class="asks">' + head + alert
            + _section("내 차례", plain("mine"), "지금 내가 할 것이 없다.") + pending
            + _section("받은 것", plain("in")) + _section("보낸 것", plain("out"))
            + (f'<div class="card asks-sec">{askcard._fold(f"끝난 것 {len(closed)}건", "".join(closed[:CLOSED_SHOWN]) + more)}</div>' if closed else "")
            + "</div>")
    return _page(body)


# ── 보내기 전 화면 ──────────────────────────────────────────────────────────

def _fields_of(body):
    """초안 본문 → 관제소 폼이 고치는 칸의 꼴(화면에 실린 값과 같게 다듬는다)."""
    due = (body.get("due_at") or "").strip()
    return {"to": (body.get("to") or "").strip(), "visible": body.get("visible") or "all",
            "viewers": sorted(v for v in (body.get("viewers") or []) if v.strip()), "due_at": due[:16]}


def _form_fields(form):
    vis = _f(form, "visible")
    return {"to": _f(form, "to").strip(), "visible": vis if vis in askcard.VISIBLE else "all",
            "viewers": sorted(v for v in dict.fromkeys(form.get("viewers") or []) if v.strip()), "due_at": _f(form, "due_at").strip()}


def _fields_sum(fields):
    return hashlib.sha256(json.dumps(fields, ensure_ascii=False, sort_keys=True).encode("utf-8", "surrogatepass")).hexdigest()[:16]


def _f(form, key):
    v = form.get(key) or [""]
    return (v[0] if isinstance(v, list) else v) or ""


def _kind(k):
    p, label = askcard.KINDS.get(k, ("idle", "물음"))
    return ui.pill(p, label)


def _text_side(draft, portal):
    """제목·근거·물음·저장소 — 읽기만. 고치기는 포털."""
    b = draft.get("body") or {}
    items = "".join(f'<li class="ak-q">{_kind(i.get("kind"))} <span class="pre">{ui.esc(i.get("title") or "")}</span>'
                    + (f'<br><span class="meta">보기: {ui.esc(" / ".join(i.get("options") or []))}</span>' if i.get("options") else "") + "</li>"
                    for i in b.get("items") or [])
    files = []
    for x in draft.get("files") or []:
        files.append(f'<li class="ak-file"><span class="ak-fn">{ui.icon("attach_file")} {ui.esc(x.get("name") or "")}</span>'
                     f'<span class="meta">{askcard._size(x.get("bytes"))} · {int(x.get("days") or 0)}일 동안 보인다</span></li>')
    fix = f'<p class="meta ak-goto">{_out_link(portal, "포털에서 고치기")}</p>' if portal else ""
    return ('<div class="ak-side">'
            f'<div class="ak-txt"><p class="ak-lab">제목</p><h3 class="ak-title pre">{ui.esc(b.get("title") or "(제목 없음)")}</h3>'
            f'<p class="ak-lab">어느 저장소의 일인가</p><p>{ui.esc(b.get("repo") or "(비었다)")}</p>'
            + (_fold_body(b.get("body") or ""))
            + f'<p class="ak-lab">물음 {len(b.get("items") or [])}개</p><ol class="ak-items">{items}</ol>{fix}</div>'
            f'<div class="ak-filebox"><h4 class="ak-rh">파일</h4>'
            + (f'<ul class="ak-files">{"".join(files)}</ul>' if files else '<p class="meta">올린 파일이 없다.</p>')
            + '<p class="meta">날수는 보낸 때부터 센다. 날수와 파일은 포털에서 고친다.</p>' + fix + "</div></div>")


def _fold_body(text):
    if not text.strip():
        return '<p class="ak-lab">근거</p><p class="meta">(비었다)</p>'
    return askcard._fold("근거", f'<div class="pre ak-body">{ui.esc(text)}</div>', opened=len(text) < 400)


def _newer_box(fields, new, names):
    """409 `rev_changed` — 그사이 바뀐 초안을 친 값과 나란히. 친 값은 폼에 그대로 있다."""
    nf, nb = _fields_of(new.get("body") or {}), new.get("body") or {}
    rows = []
    for k, label in (("to", "받는 사람"), ("visible", "볼 수 있는 사람"), ("due_at", "답 기한")):
        if nf[k] != fields[k]:
            v = askcard.VISIBLE.get(nf[k], nf[k]) if k == "visible" else askcard._name(names, nf[k]) if k == "to" else nf[k].replace("T", " ")
            rows.append(f"<li>{label}: {ui.esc(v or '(비었다)')}</li>")
    rows.append(f"<li>제목: {ui.esc(nb.get('title') or '(제목 없음)')}</li>")
    return ('<div class="ak-new"><p class="ak-lab">새로 온 초안</p><ul>' + "".join(rows) + "</ul>"
            '<p class="meta">글과 물음은 아래가 새 초안이다. 위 칸은 내가 친 값 그대로다 — 맞으면 다시 누르고, 새 초안대로 하려면 '
            f'<a href="{ui.esc(ui.addr(DRAFT_PREFIX + str(int(new["id"]))))}">친 값을 버리고 새 초안 보기</a>.</p></div>')


def draft_html(did, *, token, op_id, draft, people, me, names, fields=None, err=None, new=None, local_sum="", down=False, was="", rev=None):
    """보내기 전 화면의 본문. `draft` 는 서버 초안(못 닿았으면 None), `fields` 는 친 값(없으면 초안 값), `new` 는 409 로 온 새 초안."""
    base = _fields_of((draft or {}).get("body") or {})
    shown = fields or base
    if rev is None:
        rev = (new or draft or {}).get("rev")
    if not was and (new or draft):
        was = _fields_sum(_fields_of((new or draft).get("body") or {}))
    portal = _portal(f"/ask/draft/{int(did)}")
    others = [(p["login"], p.get("name") or p["login"]) for p in people if not _same(p["login"], me)]
    if shown["to"] and not any(_same(shown["to"], v) for v, _t in others):
        others.append((shown["to"], f"{shown['to']} (등록 안 된 사람)"))
    to_opts = "".join(f'<option value="{ui.esc(v)}"{" selected" if _same(v, shown["to"]) else ""}>{ui.esc(t)}</option>'
                      for v, t in [("", "받는 사람을 고른다")] + others)
    vis = "".join(f'<label class="ak-opt ak-vis"><input type="radio" name="visible" value="{k}"{" checked" if shown["visible"] == k else ""}>'
                  f'<span>{ui.esc(t)}<br><span class="meta">{ui.esc(VISIBLE_HELP[k])}</span></span></label>' for k, t in askcard.VISIBLE.items())
    picked = {v.lower() for v in shown["viewers"]}
    pick_rows = [(v, t) for v, t in others if not _same(v, shown["to"])]
    pick_rows += [(v, f"{v} (등록 안 된 사람)") for v in shown["viewers"] if not any(_same(v, p) for p, _t in pick_rows) and not _same(v, shown["to"])]
    picks = "".join(f'<label class="ak-check"><input type="checkbox" name="viewers" value="{ui.esc(v)}"{" checked" if v.lower() in picked else ""}>'
                    f"<span>{ui.esc(t)}</span></label>" for v, t in pick_rows)
    to_name = askcard._name(names, shown["to"]) if shown["to"] else ""
    label = f"{to_name}에게 보내기" if to_name else "보내기"
    said = ""
    if draft:
        said = (f"글은 마지막으로 {'Claude 가' if draft.get('by') == 'agent' else '내가'} 저장했다({ui.esc(askcard._at(draft.get('updated')))}). "
                "모두 읽고 보낸다. 아직 나만 본다. 보낸 뒤에는 글과 볼 수 있는 사람을 바꾸지 못한다.")
    side = (_text_side(new or draft, portal) if (new or draft) else
            f'<div class="ak-side"><p class="meta">{ui.esc(DOWN_DRAFTS)}</p></div>')
    main = ('<div class="ak-main">'
            f'<label class="ak-field"><span class="ak-lab">받는 사람</span><select name="to">{to_opts}</select></label>'
            f'<fieldset class="ak-opts ak-col"><legend class="ak-lab">볼 수 있는 사람</legend>{vis}</fieldset>'
            + (f'<div class="ak-picks"><p class="ak-lab">고른 사람(「고른 사람」일 때만)</p>{picks}</div>' if picks else "")
            + f'<label class="ak-field"><span class="ak-lab">답 기한(없어도 된다)</span>'
            f'<input type="datetime-local" name="due_at" value="{ui.esc(shown["due_at"])}"></label></div>')
    hidden = (ui.hidden("token", token) + ui.hidden("op", op_id) + ui.hidden("was", was)
              + (ui.hidden("rev", str(rev)) if rev is not None else "") + (ui.hidden("local_sum", local_sum) if local_sum else ""))
    return (f'<div class="asks"><form class="card askcard ak-send" method="post" action="{ui.base()}{DRAFT_PREFIX}{int(did)}/{SEND}">'
            f'<div class="card-head"><span class="card-title">{ui.icon("send")} 보내기 전 · 초안 #{int(did)}</span>{ui.pill("acc", "나만 본다")}</div>'
            + (f'<p class="meta">{said}</p>' if said else "")
            + (ui.alert(askcard.DOWN.replace("답을", "요청을"), "아래 값은 친 그대로다.", "서버가 돌아오면 같은 단추를 다시 누른다.") if down else "")
            + hidden + askcard._refusal(err, False) + (_newer_box(shown, new, names) if new else "")
            + f'<div class="ak-grid">{main}{side}</div>'
            f'<div class="ak-bar"><button type="submit" class="btn sm" name="do" value="send">{ui.icon("send")} {ui.esc(label)}</button></div>'
            "</form></div>")


def _people(conn):
    """(사람 목록, 이름 표) — 서버 `GET /asks?box=out` 의 켜진 사람들. 못 닿으면 `Unreachable`."""
    got = askweb.box(conn, "out")
    people = [p for p in got.get("people") or () if p.get("login")]
    names = {**askcard._names(conn), **{p["login"]: p.get("name") or p["login"] for p in people}}
    return people, names


def render_draft(token, did):
    """`GET /asks/draft/<초안>` → (코드, 화면)."""
    conn = tracker.connect()
    try:
        me = askcopy.me(conn)
        if not me:
            return _not_joined()
        try:
            code, got = askweb.draft(conn, did)
            if code >= 500:                     # 서버 쪽 실패는 못 닿음과 같다 — 초안이 없다고 하지 않는다
                raise askweb.Unreachable(f"서버 답 {code}", code)
            if code != 404 and code != 200:     # 그 밖의 거절(401·426 …)은 코드째 말한다
                return _page('<div class="asks">' + ui.alert(f"팀 서버가 거절했다({code})", REFUSED_DRAFT) + "</div>", code=502)
            if code == 404 or (got.get("draft") or {}).get("kind") != "request":
                return _page('<div class="asks">' + ui.empty(DRAFT_GONE) + f'<p class="meta"><a href="{ui.esc(ui.addr(PATH))}">팀원 요청 목록</a></p></div>',
                             code=404)
            people, names = _people(conn)
        except askweb.Unreachable:
            return _page('<div class="asks">' + ui.alert("팀 서버에 닿지 않는다", DOWN_DRAFTS) + "</div>", code=503)
        op_id = teamsync.new_op_id(conn)
    finally:
        conn.close()
    return _page(draft_html(did, token=token, op_id=op_id, draft=got["draft"], people=people, me=me, names=names), title="보내기 전")


# ── 보내기 ─────────────────────────────────────────────────────────────────

def _parts(body, files):
    """이 PC 에서 훑을 자리 — 서버(`asks_api._draft_parts`)와 같은 이름이라 거절 글의 자리가 같다. 파일 본문은 서버만 훑는다."""
    out = [("제목", body.get("title") or ""), ("본문", body.get("body") or "")]
    for n, it in enumerate(body.get("items") or (), 1):
        out.append((f"물음 {n}", it.get("title") or ""))
        out += [(f"물음 {n} 보기 {k}", o) for k, o in enumerate(it.get("options") or (), 1)]
    out += [(f"파일 이름 {n}", f.get("name") or "") for n, f in enumerate(files or (), 1)]
    return out


def _wait_copy(conn, ask_id):
    """보낸 요청의 사본이 오기를 `SENT_WAIT_S` 초까지 기다린다 — 동기화 스레드를 깨우고 사본 행을 본다."""
    teamsync.request_sync()
    end = time.monotonic() + SENT_WAIT_S
    while time.monotonic() < end:
        if askcopy.row(conn, ask_id) is not None:
            return True
        time.sleep(0.1)
    return askcopy.row(conn, ask_id) is not None


def _refused(conn, did, code, *, token, op_id, fields, err, rev, was, new=None, local_sum="", down=False):
    """거절 → (코드, 화면, None). 친 값은 폼에 그대로 둔다. 초안·사람 목록을 다시 못 읽으면 친 값만으로 그린다."""
    me = askcopy.me(conn)
    draft, people, names = None, [], askcard._names(conn)
    if not down:
        try:
            c, got = askweb.draft(conn, did)
            draft = got.get("draft") if c == 200 else None
            people, names = _people(conn)
        except askweb.Unreachable:
            down = True
    # 새 초안(409)이면 rev·지문은 새 초안의 것, 아니면 친 값을 보낸 폼의 것(저장했으면 저장한 뒤의 것)을 그대로 든다
    html = draft_html(did, token=token, op_id=op_id, draft=None if new else draft, people=people, me=me, names=names, fields=fields, err=err,
                      new=new, local_sum=local_sum, down=down, was="" if new else was, rev=new["rev"] if new else rev)
    return code, _page(html, code=code, title="보내기 전")[1], None


def _save_op(op_id, rev, saved):
    """저장 쓰기의 `op_id` — 보내기 op·읽은 `rev`·고친 칸에서 끌어낸다(58자 이하, 서버 상한 64자).

    같은 폼을 다시 누르면(응답을 잃은 두 번 누름) 같은 op·같은 본문이라 서버가 처음 응답을 재생하고, 칸이나 `rev` 가 다르면 새 op 라
    `op_conflict`(「이미 한 번 보냈다」)가 나지 않는다 — 저장 뒤 보내기만 못 닿고 칸을 고쳐 다시 누른 경우(최종 리뷰 I-1).
    겹쳐 쓰기는 `rev` 가 막는다."""
    key = json.dumps([op_id, rev, saved], ensure_ascii=False, sort_keys=True).encode("utf-8")
    return f"{op_id[:40]}-s{hashlib.sha256(key).hexdigest()[:16]}"


def handle_send(did, form, src):
    """`POST /asks/draft/<초안>/send` → (코드, 본문, 돌아갈 곳). 토큰은 부르는 쪽(콘솔)이 쟀다. `src` 는 `console.Handler._req_src()`."""
    if askweb.from_session(src):
        return 403, ui.page(TITLE, ui.alert("보내지 않았다", SESSION_REFUSED), active=PATH), None
    token = _f(form, "token")
    local_ok, allow_do = _f(form, "local_ok"), _f(form, "allow_do")
    confirmed = local_ok.partition(":")[2] if local_ok else _f(form, "local_sum")
    rev_s = _f(form, "rev")
    rev = int(rev_s) if rev_s.isdecimal() and len(rev_s) <= 12 else None
    fields, was = _form_fields(form), _f(form, "was")
    conn = tracker.connect()
    try:
        if not askcopy.me(conn):
            return (*_not_joined(), None)
        op_id = _f(form, "op")
        if not (op_id and len(op_id) <= 60 and all(c.isalnum() or c in "-_" for c in op_id)):
            op_id = teamsync.new_op_id(conn)
        redraw = {"token": token, "fields": fields, "was": was}
        if rev is None:
            return _refused(conn, did, 400, op_id=op_id, err={"text": askcard.GENERIC}, rev=rev, **redraw)
        try:
            draft = None
            if _fields_sum(fields) != was:          # 칸을 고쳤다 — 화면이 읽은 rev 로 먼저 저장한다
                saved = {k: fields[k] for k in ("to", "visible", "viewers", "due_at")}
                code, resp = askweb.save_fields(conn, did, saved, rev=rev, op_id=_save_op(op_id, rev, saved))
                if code == 409 and resp.get("error") == "rev_changed" and isinstance(resp.get("draft"), dict):
                    return _refused(conn, did, 409, op_id=teamsync.new_op_id(conn), err={"text": WHY["rev_changed"], "do": SEND},
                                    rev=resp["draft"]["rev"], new=resp["draft"], **redraw)
                if not 200 <= code < 300:
                    why = resp.get("error") or ""      # 「이미 한 번 보냈다」는 보내기 op 의 말이다 — 저장에서 나면 일반 글
                    return _refused(conn, did, code if 400 <= code < 600 else 502, op_id=teamsync.new_op_id(conn),
                                    err={"text": askcard.GENERIC if why == "op_conflict" else WHY.get(why, askcard.GENERIC), "do": SEND},
                                    rev=rev, **redraw)
                draft = resp.get("draft") or {}
                rev = int(draft.get("rev") or rev)
                redraw["was"] = _fields_sum(fields)
            if not (draft or {}).get("body"):
                code, got = askweb.draft(conn, did)
                draft = got.get("draft") if code == 200 else None
            parts = _parts(draft["body"], draft.get("files")) if draft else []
            if parts and confirmed != askcard._sum(parts):
                try:
                    hits = askweb.local_hits(parts)
                except RuntimeError:
                    return _refused(conn, did, 500, op_id=op_id, err={"text": WHY["rules_missing"], "do": SEND}, rev=rev, **redraw)
                if hits:
                    return _refused(conn, did, 422, op_id=op_id, rev=rev, **redraw,
                                    err={"text": WHY["local_secret"], "hits": hits, "local": askcard._sum(parts), "do": SEND})
            local_sum = confirmed if parts and confirmed == askcard._sum(parts) else ""
            allow = _f(form, "allow") if allow_do else ""          # 서버가 돌려준 것만(P9) — 서버 거절 화면이 실은 숨은 칸
            code, resp = askweb.send(conn, did, rev=rev, allow=allow, op_id=op_id)
        except askweb.Unreachable:
            return _refused(conn, did, 503, op_id=op_id, err={"text": WHY["unreachable"], "do": SEND}, rev=rev, down=True, **redraw)
        if code == 201 and isinstance(resp.get("ask"), dict):
            ask_id = int(resp["ask"]["issue_id"])
            try:
                askcopy.wait_bind(conn, did, ask_id)
            except sqlite3.Error as e:                 # 기다림 표가 없는 옛 합류 — 보내기는 이미 끝났다
                print(f"[asks_page] 초안 #{did} 기다림 줄을 못 묶었다: {e}", file=sys.stderr, flush=True)
            _wait_copy(conn, ask_id)
            return 303, "", askcard.card_loc(ask_id)
        error = resp.get("error") or ""
        err = {"text": WHY.get(error, askcard.GENERIC), "do": SEND, "hits": resp.get("hits") if error == "secret_found" else None,
               "allow": resp.get("allow") if error == "secret_found" else None}
        new = resp.get("draft") if error == "rev_changed" and isinstance(resp.get("draft"), dict) else None
        return _refused(conn, did, code if 400 <= code < 600 else 502, op_id=teamsync.new_op_id(conn), err=err,
                        rev=new["rev"] if new else rev, new=new, local_sum=local_sum, **redraw)
    finally:
        conn.close()
