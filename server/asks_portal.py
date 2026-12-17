"""팀원 요청(이슈 #20494) 포털 화면 — 관제소도 에이전트도 없이 폰과 PC 브라우저로 묻고 답한다(설계서 6.1).

| 주소 | 하는 일 |
|---|---|
| `GET /asks` · `POST /asks/new` | 목록(내 차례가 맨 위), 빈 초안 만들기 |
| `/ask/draft/<초안>` | 보내기 전 — 고치고 저장하고 보내고 버린다. 쓴 사람만 본다 |
| `/ask/draft/<초안>/file` · `…/file/<파일>` | 파일 올리기(날 본문, `X-CSRF-Token`) · 보기와 빼기 |
| `/ask/<번호>` | 요청 하나 — 읽기, 답 보내기, 되묻기, 다시 보내기, 다시 묻기, 답하지 못함, 거두기, 끝내기 |
| `/ask/<번호>/file/<파일>` | 파일 보기, 물은 사람이 끄기 |

규칙은 여기 없다 — 누가 무엇을 할 수 있는지, 비밀값, 한 번만 나가기는 `asks_api.do_send`·`do_turn`·`do_close` 와 `asks` 가 지킨다. 이 모듈은
폼을 그 본문으로 옮기고, 거절을 **친 글을 그대로 둔 같은 화면**과 다음에 할 일로 바꾼다.

- **폼 하나.** 화면마다 폼은 `#ask-form` 하나이고 누른 단추(`do`)가 동작을 정한다. 단추가 여럿이어도 친 글이 함께 와서, 되묻거나 파일을
  빼도 쓰던 답이 안 사라진다. 첫 단추는 안 보이는 「저장」이다 — 글 칸에서 Enter 를 눌러도 보내지지 않는다.
- **한 번만.** 그린 폼마다 `op_id` 가 있고 `raw`(폼의 날 본문)로 같은 쓰기인지 가른다. 보내기는 저장과 보내기 두 번의 쓰기라, 저장의
  `op_id` 는 폼의 것과 본문에서 짓는다(`_sub_op`) — 두 번 눌러도 저장이 처음 결과를 돌려줘 자기 저장을 남의 것으로 오인하지 않는다.
  한 사람의 쓰기는 한 줄로 선다(`_lock`): 함께 눌린 둘째가 첫째의 끝을 보고 같은 화면으로 간다.
- **읽은 초안의 차례.** 폼의 `rev` 는 사람이 **본** 초안의 것이다. 거절된 화면을 다시 그릴 때도 지금 값으로 바꾸지 않는다 — 그사이 온 초안을
  못 보고 덮게 된다. 바뀐 초안을 화면에 나란히 보였거나 이 폼이 스스로 저장했을 때만 새 값이다.
- **「비밀값이 아니다」**(`allow`)는 속을 안 본다. 그 화면의 글과 묶어(`allow_for`) 한 글자라도 고치면 버린다.
- **없는 번호, 못 보는 요청, 요청이 아닌 이슈**는 같은 404 한 장이다. 볼 수만 있는 사람에게는 폼이 없다."""
import datetime as _dt
import hashlib
import json
import re
import secrets
import sqlite3
import threading
import time
import urllib.parse

import tracker

from server import api, askfile, asks, asks_api, blobs, conf, db, portal, webauth
from server.app import ApiError, json_response

WEB = {"kind": "web"}
MAX_ID = 18                                      # 번호의 자릿수 상한 — sqlite 정수 안
TEXT_MAX = api.JSON_MAX                          # 친 글 전부(UTF-8) — API 의 JSON 상한과 같다
CLOSED_SHOWN = 50
TEXT_ACTIONS = ("ask_back", "resend", "decline", "withdraw")
VISIBLE = {"all": "팀 전체", "pair": "둘만", "picked": "고른 사람"}
VISIBLE_HELP = {"all": "팀 서버에 등록된 사람 모두가 읽는다", "pair": "나와 받는 사람만 읽는다", "picked": "나와 받는 사람, 아래에서 고른 팀원이 읽는다"}
KINDS = {"fact": ("ai", "사실"), "person": ("hu", "사람")}
NOTE_NAMES = {"ask_back": "되물은 말", "resend": "보탠 설명", "decline": "답하지 못하는 까닭", "withdraw": "거둔 까닭"}
BACK_OUT = f"되묻기와 다시 묻기는 합쳐 {({3: '세'}).get(asks.MAX_BACK, asks.MAX_BACK)} 번까지다. 더 이야기할 것은 직접 만나거나 채팅으로 한다."
RULES = {"github-token": "GitHub 토큰", "anthropic-key": "Anthropic 열쇠", "openai-key": "OpenAI 열쇠", "aws-key": "AWS 열쇠",
         "atlassian-token": "Atlassian 토큰", "slack-token": "Slack 토큰", "discord-webhook": "Discord 웹훅 주소",
         "discord-token": "Discord 토큰", "wg-privkey": "WireGuard 비밀 열쇠", "cli-password": "비밀번호", "uri-password": "주소에 든 비밀번호",
         "bearer-token": "인증 토큰"}
GONE = "없는 요청이거나 볼 수 없는 요청이다."
DRAFT_GONE = "없는 초안이다. 이미 보냈거나 버렸을 수 있다."
NOT_SENT = "보내지 않았다. 친 글은 아래에 그대로 있다."

_LOCKS = {}


# `portal` 과 서로 싣는다 — 이 모듈이 먼저 다 실리므로 `portal` 의 이름은 부를 때 찾는다
def esc(v):
    return portal.esc(v)


def hidden(name, value):
    return portal.hidden(name, value)


def href(path):
    return portal.href(path)


def pill(kind, text):
    return portal.pill(kind, text)


def _lock(user_id):
    """한 사람의 쓰기를 한 줄로 세우는 잠금(`dict.setdefault` 는 스레드 사이에서 하나만 남긴다)."""
    return _LOCKS.setdefault(user_id, threading.Lock())


# ── 읽기 도우미 ───────────────────────────────────────────────────────

def turn_count(conn, login):
    """내 차례인 요청 수 — 답을 기다리는 받은 것과, 되물었거나 답이 온 보낸 것. 포털 머리가 화면마다 부른다."""
    return conn.execute("SELECT COUNT(*) FROM ask WHERE (to_login=? COLLATE NOCASE AND state='waiting')"
                        " OR (from_login=? COLLATE NOCASE AND state IN ('asked_back', 'answered', 'declined'))",
                        (login, login)).fetchone()[0]


def _ctx(conn, req, sess):
    row = conn.execute("SELECT name FROM user WHERE id=?", (sess.user_id,)).fetchone()
    return api.Ctx(conn, req, api.Caller(sess.user_id, sess.login, row["name"] if row else "", 0, "", "", ""))


def _names(conn):
    """아이디(소문자) → 화면 이름. 꺼진 사람도 든다(지난 요청에 이름이 남는다)."""
    return {r["github_login"].lower(): r["name"] or r["github_login"]
            for r in conn.execute("SELECT github_login, name FROM user WHERE github_login<>''")}


def _name(names, login):
    return names.get((login or "").lower(), login or "")


def _same(a, b):
    return (a or "").lower() == (b or "").lower()


def _asked(ask):
    """이번에 물은 물음 수 — 마지막 차수의 것이다."""
    rounds = [i.get("round", 1) for i in ask["items"]]
    return rounds.count(max(rounds, default=1))


def _time(value):
    try:
        return _dt.datetime.fromisoformat(value or "")
    except ValueError:
        return None


def _at(value, now=None):
    t, now = _time(value), now or _dt.datetime.now()
    if t is None:
        return ""
    return t.strftime("오늘 %H:%M" if t.date() == now.date() else "%m-%d %H:%M" if t.year == now.year else "%Y-%m-%d %H:%M")


def _due(value, late, now=None):
    """기한 글 — 「오늘 17:00까지」, 서버가 지났다고 하면(`late`, 응답의 `overdue`) 「기한 지남(…)」, 없으면 빈 글."""
    t = _time(value)
    if t is None:
        return ""
    return f"기한 지남({_at(value, now)})" if late else f"{_at(value, now)}까지"


def _left(expires, now):
    sec = expires - now
    if sec >= 86400:
        left = f"{-(-sec // 86400)}일 남음"
    elif sec >= 3600:
        left = f"{sec // 3600}시간 남음"
    else:
        left = "1시간 안에 지난다"
    return f"{left} · {time.strftime('%m-%d %H:%M', time.localtime(expires))}까지"


def _size(n):
    return f"{n}B" if n < 1024 else f"{n / 1024:.0f}KB" if n < 1024 * 1024 else f"{n / 1024 / 1024:.1f}MB"


def discord_line(ask, link, now=None):
    """보낸 사람이 디스코드에 붙일 한 줄 — 본문은 안 넣는다."""
    t, now = _time(ask["due_at"]), now or _dt.datetime.now()
    bits = [f"[팀원 요청 #{ask['issue_id']}] {' '.join(ask['title'].split())}", f"물음 {_asked(ask)}개"]
    if t is not None:
        bits.append(t.strftime("%H:%M까지" if t.date() == now.date() else "%m-%d %H:%M까지"))
    return f"{' · '.join(bits)} {link}"


def discord_answer(ask, link):
    return f"[팀원 요청 #{ask['issue_id']}] 답 {_asked(ask)}개 보냄 {link}"


# ── 폼 읽기 ───────────────────────────────────────────────────────────

class _Form:
    """온 폼 — 줄바꿈은 `\\n` 으로 모은다(브라우저는 CRLF 로 보낸다). `raw` 는 같은 쓰기인지 가르는 날 본문이다."""

    def __init__(self, req):
        self.raw = req.body()
        self.values = {k: [v.replace("\r\n", "\n") for v in vs] for k, vs in portal._form(req).items()}

    def __contains__(self, key):
        return key in self.values

    def one(self, key):
        return (self.values.get(key) or [""])[0]

    def number(self, key):
        return portal._number(self.one(key))

    def check_size(self):
        if sum(len(v.encode("utf-8", "replace")) for vs in self.values.values() for v in vs) > TEXT_MAX:
            raise ApiError(413, "too_large", "글이 너무 길다")


def _op():
    return secrets.token_urlsafe(16)


def _sub_op(f, what):
    """폼 하나가 여러 번 쓸 때 쓰기마다의 `op_id` — 폼의 것과 날 본문에서 짓는다. 같은 폼을 다시 보내면 같고, 고쳐 보내면 다르다."""
    return hashlib.sha256(f"{f.one('op_id')}|{what}|".encode() + f.raw).hexdigest()[:40]


def _items_of(f):
    """물음 줄들 → 물음 목록. 글도 보기도 없는 줄은 안 쓴 줄이라 뺀다."""
    out = []
    for n in range(1, asks.MAX_ITEMS + 1):
        title, options = f.one(f"t-{n}"), [o.strip() for o in f.one(f"p-{n}").split("\n") if o.strip()]
        if title.strip() or options:
            kind = f.one(f"k-{n}")
            out.append({"kind": kind if kind in KINDS else "", "title": title, "options": options})
    return out


def _draft_given(f):
    """초안 폼 → `asks.draft_save` 의 본문. 폼에 없는 칸은 안 싣는다 — 저장된 값이 남는다."""
    out = {k: f.one(k) for k in ("to", "title", "body", "repo", "due_at") if k in f}
    if f.one("visible") in VISIBLE:
        out |= {"visible": f.one("visible"), "viewers": f.values.get("viewers", [])}
    if "t-1" in f:
        out["items"] = _items_of(f)
    return out


def _answers_of(f, seqs):
    """답 폼 → 열린 물음마다 한 줄(답 초안과 같은 꼴)."""
    return [{"seq": s, "answer": f.one(f"a-{s}"), "opt": f.number(f"o-{s}"), "unsure": f.one(f"u-{s}") == "1", "basis": f.one(f"b-{s}")}
            for s in seqs]


def _print_of(given):
    """「비밀값이 아니다」를 묶을 글의 지문 — 폼이 아니라 읽어 낸 값으로 짓는다(다시 그리면 빈 줄과 칸 차례가 달라진다)."""
    return hashlib.sha256(json.dumps(given, ensure_ascii=False, sort_keys=True).encode("utf-8", "surrogatepass")).hexdigest()


def _do_of(f, given):
    """누른 단추 → (동작, 함께 낼 `allow`). 글을 고쳤으면 `allow` 를 버린다."""
    do = f.one("do") or "save"
    if not do.startswith("allow-"):
        return do, None
    return do[6:], f.one("allow") if f.one("allow_for") == _print_of(given) else None


# ── 거절의 글 ─────────────────────────────────────────────────────────

WHY = {
    "rev_changed": "그사이 초안이 바뀌었다(글이나 파일). " + NOT_SENT + " 새로 온 초안을 점선 칸에 나란히 보였다. 견주어 보고 다시 누른다.",
    "incomplete": "빈 칸이 있다. " + NOT_SENT + " 아래를 채우고 다시 누른다.",
    "secret_found": "비밀값으로 보이는 곳이 있다. " + NOT_SENT + " 그 자리를 지우고 다시 누른다. 비밀값이 아니면 「비밀값이 아니다」를 누르면 그대로 나간다.",
    "unknown_person": "고른 사람이 팀 서버에 없거나 꺼져 있다. " + NOT_SENT,
    "unknown_repo": "고른 저장소가 켜진 팀 저장소가 아니다. " + NOT_SENT + " 다시 고른다.",
    "to_self": "자기에게는 보내지 않는다. 받는 사람을 다시 고른다.",
    "bad_due": "답 기한을 읽을 수 없다. " + NOT_SENT + " 날짜와 시각을 다시 고른다.",
    "bad_option": f"「{tracker.STATUS_QUO_PREFIX}」로 시작하는 보기는 쓰지 못한다. " + NOT_SENT + " 다른 말로 고친다.",
    "back_limit": BACK_OUT + " 보내지 않은 글은 아래에 있다.",
    "bad_state": "그사이 이 요청의 차례가 바뀌었다. 보내지 않았다. 아래는 지금 모습이다.",
    "not_waiting": "그사이 이 요청의 차례가 바뀌었다. 저장하지 않았다. 아래는 지금 모습이다.",
    "op_conflict": "이 화면에서 이미 한 번 보냈다. 그 뒤에 고친 글은 나가지 않았다. 아래는 지금 모습이다.",
    "scrub_missing": "서버가 비밀값 규칙을 읽지 못해 " + NOT_SENT + " 서버를 관리하는 사람에게 알리고 나중에 다시 누른다.",
    "file_missing": "서버에 본문이 없는 파일이 있다. 보내지 않았다. 그 파일을 빼고 다시 올린다.",
    "too_large": "글이 너무 길어 저장하지 않았다. 친 글은 아래에 그대로 있다. 긴 로그나 표는 파일로 올리고 글을 줄인다.",
    "closed_item": "이미 답한 물음이 섞여 있다. 보내지 않았다. 화면을 새로 열어 남은 물음에만 답한다.",
    "unknown_seq": "이 요청에 없는 물음이 섞여 있다. 보내지 않았다. 화면을 새로 연다.",
    "bad_answer": "고른 보기와 「확인 못 했다」가 맞지 않는 답이 있다. " + NOT_SENT + " 보기를 고르거나 「확인 못 했다」 가운데 하나만 남긴다.",
    "not_yours": "이 일은 할 수 없다. 답은 받은 사람이, 나머지는 보낸 사람이 한다.",
    "not_recipient": "답은 요청을 받은 사람만 쓴다.",
    "not_sender": "파일은 요청을 보낸 사람만 끌 수 있다.",
    "too_many_drafts": f"초안은 {asks.MAX_DRAFTS}개까지 둔다. 안 쓰는 초안을 버리고 다시 누른다.",
    "too_many_files": f"한 요청에 파일은 {askfile.MAX_FILES}개까지다.",
    "db_busy": "서버가 바쁘다. " + NOT_SENT + " 잠시 뒤 다시 누른다.",
    "io_error": "서버가 디스크에 쓰지 못했다. " + NOT_SENT + " 서버를 관리하는 사람에게 알린다.",
    "id_ceiling": "서버에 새 번호를 만들 자리가 없다. " + NOT_SENT + " 서버를 관리하는 사람에게 알린다.",
    "renamed": "받는 사람이 바뀌었다. 아직 보내지 않았다. 단추에 적힌 이름을 보고 다시 누른다.",
    "other_text": "지금 누른 단추로는 나가지 않는 글이 다른 칸에 있다. " + NOT_SENT + " 그 글을 지우거나, 그 칸의 단추를 누른다.",
}


def why(e):
    """거절 → 사람이 읽을 글. 안쪽 글(`e.message`)은 안 쓴다 — 칸 이름 같은 개발자 말이 섞여 있다."""
    return WHY.get(e.error, "서버가 이 폼을 읽지 못했다. 보내지 않았다. 친 글을 복사해 두고 화면을 새로 연다.")


class _Refusal:
    """다시 그릴 화면에 실을 거절 — 글, 짚을 칸(`marks`: 칸 이름과 물음 번호), 비밀값 자리."""

    def __init__(self, e):
        self.e, self.code, self.text = e, e.code, why(e)
        self.marks = set(e.extra.get("fields") or ()) | set(e.extra.get("seqs") or ())
        self.hits = e.extra.get("hits") or []
        self.allow = e.extra.get("allow") if e.error == "secret_found" else None
        self.people = [p["name"] or p["login"] for p in e.extra.get("people") or ()]
        self.fresh = []                # 새로 온 초안이 나란히 선 물음 번호(`render_ask` 가 채운다)

    def bad(self, key):
        return " bad" if key in self.marks else ""


class _NoRefusal:
    allow, hits, people, fresh, text = None, (), (), (), ""

    @staticmethod
    def bad(key):
        return ""


_OK = _NoRefusal()
FIELD_NAMES = {"to": "받는 사람", "title": "제목", "repo": "저장소", "due_at": "답 기한", "viewers": "볼 수 있는 사람", "text": "글"}


def _spot(where, q):
    """서버가 말한 비밀값 자리 → 화면의 칸 이름(그 칸으로 가는 링크). 파일은 링크 없이 이름만."""
    plain = {"제목": ("f-title", "제목"), "본문": ("f-body", "근거"), "글": ("f-text", "글")}.get(where)
    m = re.fullmatch(r"(물음|답|근거) (\d+)( 보기 \d+)?", where)
    if m:
        plain = f"{q}{m[2]}", where if m[1] == "물음" else f"물음 {m[2]} 의 {m[1]}"
    return f'<a href="#{plain[0]}">{esc(plain[1])}</a>' if plain else esc(where)


def _refusal_card(err, do):
    """거절 한 장 — 글, 짚은 칸으로 가는 링크, 등록된 사람, 비밀값 자리와 「비밀값이 아니다」 단추."""
    if not err.text:
        return ""
    q = "n" if do == "ask_more" else "q"          # 다시 묻기의 새 물음 칸은 이미 있는 물음과 번호가 겹친다
    links = [f'<a href="#f-{k}">{n}</a>' for k, n in FIELD_NAMES.items() if k in err.marks]
    links += [f'<a href="#{q}{n}">물음 {n}</a>' for n in sorted({m for m in err.marks if isinstance(m, int)} | set(err.fresh))]
    if "items" in err.marks and not any(isinstance(m, int) for m in err.marks):
        links.append(f'<a href="#{q}1">물음(하나는 있어야 한다)</a>')
    spots = [f"<li>{_spot(h['where'], q)} {h['line']}번째 줄 · {esc(RULES.get(h['rule'].removeprefix('secret:'), '비밀값'))} 꼴</li>" for h in err.hits[:20]]
    if len(err.hits) > 20:
        spots.append(f"<li>그 밖에 {len(err.hits) - 20}곳</li>")
    allow = f'<p><button type="submit" name="do" value="allow-{esc(do)}">비밀값이 아니다</button></p>' if err.allow else ""
    return (f'<div class="card err" role="alert"><p>{esc(err.text)}</p>'
            + (f"<ul>{''.join(f'<li>{x}</li>' for x in links)}</ul>" if links else "")
            + (f"<p>등록된 사람: {esc(', '.join(err.people))}</p>" if err.people else "")
            + (f"<ul>{''.join(spots)}</ul>" if spots else "") + allow + "</div>")


def _salvage(pairs, title="보내지 못한 글"):
    """이 화면에 둘 칸이 없어진 글 — 복사해 갈 수 있게 그대로 보인다."""
    rows = "".join(f'<label class="field"><span class="flabel">{esc(k)}</span><textarea readonly rows="{_rows(v, 2)}">\n{esc(v)}</textarea></label>'
                   for k, v in pairs if v.strip())
    return f'<div class="card"><h2>{esc(title)}</h2><p class="meta">필요하면 복사해 둔다. 이 화면을 떠나면 사라진다.</p>{rows}</div>' if rows else ""


_TYPED_NAMES = {"title": "제목", "body": "근거", "text_ask_back": "되묻기", "text_resend": "보탤 설명",
                "text_decline": "답하지 못하는 까닭", "text_withdraw": "거두는 까닭"}


def _typed_pairs(f):
    """폼에 친 글 전부 → (칸 이름, 글) — 다시 그릴 칸이 없을 때 쓴다."""
    out = [(n, f.one(k)) for k, n in _TYPED_NAMES.items()]
    for k in f.values:
        m = re.fullmatch(r"([atbp])-(\d+)", k)
        if m:
            out.append(({"a": "물음 {} 의 답", "b": "물음 {} 의 근거", "t": "물음 {}", "p": "물음 {} 의 보기"}[m[1]].format(m[2]), f.one(k)))
    return out


# ── 화면 조각 ─────────────────────────────────────────────────────────

def _rows(text, low, high=24):
    return min(max(len(text.split("\n")), low), high)


def _area(name, value, *, rows=2, label="", cls="", attrs="", at=""):
    at = f' id="{at}"' if at else ""
    return (f'<label class="field{cls}"{at}><span class="flabel">{label}</span>'
            f'<textarea name="{name}" rows="{_rows(value, rows)}"{attrs}>\n{esc(value)}</textarea></label>')


def _button(do, text, *, primary=False, attrs=""):
    return f'<button type="submit" name="do" value="{do}"{" class=primary" if primary else ""}{attrs}>{esc(text)}</button>'


def _fold(title, inner, opened=False):
    return f'<details{" open" if opened else ""}><summary>{esc(title)}</summary>{inner}</details>'


def _kind_pill(kind):
    cls, text = KINDS.get(kind, ("idle", "갈래 없음"))
    return pill(cls, text)


def _form_open(path, sess, rev, st=""):
    """폼의 머리 — 확인값, 이 폼의 `op_id`, 본 초안의 `rev`, 그릴 때의 상태. 첫 단추는 Enter 가 누르는 안 보이는 「저장」이다."""
    return (f'<form id="ask-form" class="two" method="post" action="{esc(href(path))}" data-up="{esc(href(path))}/file">'
            + hidden(portal.CSRF_FIELD, sess.csrf) + hidden("op_id", _op()) + hidden("rev", "" if rev is None else rev) + hidden("st", st)
            + '<button type="submit" name="do" value="save" class="vh" tabindex="-1" aria-hidden="true"></button>')


def _allow_fields(err, given):
    return hidden("allow", err.allow) + hidden("allow_for", _print_of(given)) if err.allow else ""


def _copy_box(text, what):
    return ('<p class="flabel">디스코드에 붙일 한 줄</p>'
            f'<div class="copy"><textarea readonly rows="2" aria-label="{esc(what)}">\n{esc(text)}</textarea>'
            f'<button type="button" onclick="{esc(portal._COPY_JS)}">복사</button></div>')


def _item_editor(items, err, *, blank=True, at="q"):
    """물음 줄들의 편집 칸 — 빈 줄 하나를 더 보인다(상한까지)."""
    rows = list(items) + ([{"kind": "person", "title": "", "options": []}] if blank and len(items) < asks.MAX_ITEMS else [])
    out = []
    for n, it in enumerate(rows, 1):
        new = n > len(items)
        kinds = "".join(f'<label class="opt"><input type="radio" name="k-{n}" value="{k}"{" checked" if it["kind"] == k else ""}><span>{t}</span></label>'
                        for k, (_, t) in KINDS.items())
        options = "\n".join(" ".join(o.split("\n")) for o in it["options"])
        cut = "" if new else f'<button type="submit" name="do" value="cut-{n}">물음 {n} 빼기</button>'
        out.append(f'<div class="card q{err.bad(n)}" id="{at}{n}"><div class="qh"><span class="pre">{"새 물음" if new else f"물음 {n}"}</span>{cut}</div>'
                   + _area(f"t-{n}", it["title"], rows=2, label="물을 말")
                   + f'<fieldset><legend>누가 답할 수 있나</legend><div class="opts">{kinds}</div></fieldset>'
                   + _area(f"p-{n}", options, rows=2, label="고를 보기(한 줄에 하나, 비우면 글로 답한다)") + "</div>")
    return "".join(out)


KIND_HELP = ('<p class="meta">사실은 저장소를 읽으면 답할 수 있는 것이고, 받은 사람의 Claude 가 답 초안을 쓸 수 있다. '
             "사람은 그 사람만 알거나 정할 수 있는 것이고 본인이 직접 답한다. 승인은 늘 사람이다.</p>")


# ── 목록 ──────────────────────────────────────────────────────────────

STATE = {"waiting": "답 기다림", "asked_back": "되물음", "answered": "답 옴", "declined": "답하지 못함", "closed": "끝"}


def _state_pill(ask, me):
    """상태 알약 — 내 차례면 눈에 띄는 색. 받은 사람에게는 자기가 한 일로 읽힌다."""
    to_me = _same(ask["to"], me)
    mine = ask["state"] == "waiting" if to_me else _same(ask["from"], me) and ask["state"] in ("asked_back", "answered", "declined")
    text = "답 보냄" if ask["state"] == "answered" and to_me else STATE.get(ask["state"], "")
    return pill("turn" if mine else "idle", text), mine


def render_list(conn, sess, req, error):
    names, me = _names(conn), sess.login
    items = {r["issue_id"]: json.loads(r["items"] or "[]") for r in conn.execute(
        "SELECT issue_id, items FROM ask WHERE to_login=? COLLATE NOCASE OR from_login=? COLLATE NOCASE", (me, me))}
    groups = {"mine": [], "in": [], "out": [], "closed": []}
    for box in ("in", "out"):
        for a in asks.box_rows(conn, me, box):
            state, mine = _state_pill(a, me)
            other = f"{_name(names, a['from'])} → 나" if box == "in" else f"나 → {_name(names, a['to'])}"
            due = _due(a["due_at"], a["overdue"]) if a["state"] in ("waiting", "asked_back") else ""
            bits = [other, f"물음 {_asked({'items': items.get(a['issue_id'], [])})}개"] + ([due] if due else [])
            row = (f'<a class="ln" href="{esc(href("/ask/%d" % a["issue_id"]))}"><b>{esc(a["title"])}</b><span class="meta">{esc(" · ".join(bits))}</span>'
                   f'<span class="{"" if mine else "wideonly"}">{state}</span>'
                   f'<span class="meta wideonly">#{a["issue_id"]} · {esc(_at(a["turned_at"]))}</span></a>')
            groups["closed" if a["state"] == "closed" else "mine" if mine else box].append((a["turned_at"], row))
    for g in groups.values():
        g.sort(key=lambda x: x[0], reverse=True)
    drafts = []
    for d in asks.draft_list(conn, sess.user_id):
        if d["kind"] != "request":
            continue
        b = d["body"]
        bits = [f"나 → {_name(names, b['to']) or '(받는 사람 없음)'}", f"물음 {len(b['items'])}개",
                "Claude 가 저장한 초안" if d["by"] == "agent" else "내가 저장한 초안"]
        drafts.append(f'<a class="ln" href="{esc(href("/ask/draft/%d" % d["id"]))}"><b>{esc(b["title"].strip() or "(제목 없음)")}</b>'
                      f'<span class="meta">{esc(" · ".join(bits))}</span><span class="meta wideonly">{esc(_at(d["updated"]))} 저장</span></a>')

    def card(title, rows, empty=""):
        return f'<div class="card"><h2>{title}</h2>{"".join(rows) or empty}</div>' if rows or empty else ""

    def plain(key):
        return [r for _, r in groups[key]]
    closed = plain("closed")
    more = f'<p class="meta">최근 {CLOSED_SHOWN}건만 보인다.</p>' if len(closed) > CLOSED_SHOWN else ""
    new = portal.form("/asks/new", sess, hidden("op_id", _op()) + '<button type="submit" class="primary">새로 쓰기</button>')
    return ('<div class="ask"><div class="card"><h1>팀원 요청</h1><p class="meta">팀원 한 명에게 묻고 답을 받는다. 사람이 눌러야 나가고, '
            f'보내기 전에는 나만 본다.</p>{new}</div>{portal.error_card(error)}'
            + card("내 차례", plain("mine"), '<p class="meta">지금 내가 할 것이 없다.</p>') + card("보내기 전", drafts)
            + card("받은 것", plain("in")) + card("보낸 것", plain("out"))
            + (f'<div class="card">{_fold(f"끝난 것 {len(closed)}건", "".join(closed[:CLOSED_SHOWN]) + more)}</div>' if closed else "")
            + "</div>"), "팀원 요청"


def new_draft(conn, sess, form_):
    """빈 초안을 만들고 그리로 간다 — 두 번 눌러도 하나다. 켜진 팀 저장소가 하나뿐이면 미리 고른다."""
    ctx = asks_api._at(_ctx(conn, None, sess), "/asks/drafts")
    asks_api._tidy(ctx)
    repos = asks_api._repos(conn)
    body = {"repo": repos[0]["key"]} if len(repos) == 1 else {}
    try:
        resp = asks_api.run_draft(ctx, api.op_id_of(portal.first(form_, "op_id")), b"new",
                                  lambda cleanup, after: (201, {"draft": asks.draft_save(conn, sess.user_id, "request", body, by="person")}))
    except ApiError as e:
        raise portal.Refused(e.code, why(e)) from None
    return portal.redirect(f"/ask/draft/{json.loads(resp.body)['draft']['id']}")


# ── 보내기 전 ─────────────────────────────────────────────────────────

_FORM_JS = """
const f=document.getElementById('ask-form');let dirty=0,busy=0;if(f){
f.addEventListener('input',()=>{dirty=1});
f.addEventListener('submit',e=>{if(busy){e.preventDefault();const s=document.getElementById('upmsg');
s.textContent='파일을 올리는 중이다. 끝나면 다시 누른다.';s.scrollIntoView({block:'center'})}else dirty=0});
window.addEventListener('beforeunload',e=>{if(dirty)e.preventDefault()});
f.addEventListener('click',e=>{const b=e.target.closest('button[data-take]');if(!b)return;
for(const x of b.closest('.new').querySelectorAll('[data-for]')){const t=f.elements[x.dataset.for];if(!t)continue;
if(t.type==='checkbox')t.checked=x.dataset.on==='1';else t.value=x.dataset.value??x.textContent}dirty=1})}
"""

_UP_JS = """
const to=f.elements.to,send=document.getElementById('send');
to.addEventListener('change',()=>{const o=to.selectedOptions[0];send.textContent=to.value?o.dataset.name+'에게 보내기':'보내기';
f.elements.named.value=to.value});
const up=document.getElementById('up'),msg=document.getElementById('upmsg'),MAX=%d,ids={};let n=0;up.disabled=false;
up.addEventListener('change',async()=>{const all=[...up.files];up.value='';if(!all.length||busy)return;
const ok=all.filter(x=>x.size<=MAX),bad=all.filter(x=>x.size>MAX).map(x=>x.name+': 20MB 를 넘어 올리지 않았다');let done=0;
busy=1;up.disabled=true;
for(const [k,x] of ok.entries()){msg.textContent='올리는 중 '+(k+1)+'/'+ok.length+' · '+x.name;
const key=[x.name,x.size,x.lastModified].join('|');ids[key]=ids[key]||f.elements.op_id.value+'-f'+(++n);
try{const r=await fetch(f.dataset.up+'?'+new URLSearchParams({op_id:ids[key],name:x.name,days:%d}),{method:'POST',body:x,
headers:{'Content-Type':'application/octet-stream','X-CSRF-Token':f.elements.token.value}});
const j=await r.json().catch(()=>({}));
if(!r.ok){bad.push(x.name+': '+(j.message||'올리지 못했다('+r.status+')'));delete ids[key];continue}
if(j.rev===+f.elements.rev.value+1)f.elements.rev.value=j.rev;
const box=document.getElementById('files'),days={};for(const s of box.querySelectorAll('select'))days[s.name]=s.value;
box.innerHTML=j.files;for(const s of box.querySelectorAll('select'))if(days[s.name])s.value=days[s.name];done++}
catch(e){bad.push(x.name+': 연결이 끊겨 올렸는지 모른다. 같은 파일을 다시 고르면 한 번만 올라간다')}}
busy=0;up.disabled=false;msg.textContent=(done?done+'개를 올렸다. ':'')+bad.join('\\n')});
""" % (askfile.MAX_BYTES, askfile.DEFAULT_DAYS)


def _script(*parts):
    return f"<script>(()=>{{{''.join(parts)}}})()</script>"


def _draft_files(draft, days=None):
    """초안의 파일 줄들 — 이름(그 자리에서 연다), 크기, 보여 줄 날수, 빼기. 올리기의 응답도 이 조각이다."""
    rows = []
    for x in draft["files"]:
        path, picked = f"/ask/draft/{draft['id']}/file/{x['id']}", (days or {}).get(x["id"], x["days"])
        opts = "".join(f'<option value="{d}"{" selected" if d == picked else ""}>{d}일 동안</option>' for d in askfile.DAYS)
        rows.append(f'<div class="file"><span class="nm"><a href="{esc(href(path))}" target="_blank" rel="noopener">{esc(x["name"])}</a></span>'
                    f'<span class="meta">{_size(x["bytes"])}</span><select name="days-{x["id"]}" aria-label="{esc(x["name"])} 보여 줄 날수">{opts}</select>'
                    f'<button type="submit" name="do" value="drop" formaction="{esc(href(path))}" aria-label="{esc(x["name"])} 빼기">빼기</button></div>')
    return "".join(rows) or '<p class="meta">올린 파일이 없다.</p>'


def _picker(name, value, rows, empty, odd):
    """고르기 칸 — `rows` 는 (값, 보이는 글). 저장된 값이 목록에 없으면 말없이 바꾸지 않고 까닭을 달아 그대로 둔다."""
    known = next((v for v, _ in rows if _same(v, value)), None)
    rows = [("", empty)] + ([(value, f"{value} ({odd})")] if value and known is None else []) + list(rows)
    cur = known if known is not None else value
    return cur, "".join(f'<option value="{esc(v)}" data-name="{esc(t)}"{" selected" if v == cur else ""}>{esc(t)}</option>' for v, t in rows)


def _newer(old, new, key, label):
    """바뀐 초안의 한 칸 — 친 글과 다를 때만 나란히 세운다."""
    if new is None or (new or "").strip() == (old or "").strip():
        return ""
    return (f'<div class="new"><p class="flabel">새로 온 초안의 {esc(label)}</p><div class="pre" data-for="{key}">{esc(new) or ""}</div>'
            + ("" if new else '<p class="meta">(비었다)</p>') + '<p><button type="button" data-take>새 초안의 글로 바꾸기</button></p></div>')


def render_draft(ctx, sess, draft, *, typed=None, days=None, rev=None, new=None, err=_OK):
    """보내기 전 화면. `typed` 는 거절된 폼의 글(없으면 저장된 초안), `new` 는 그사이 바뀐 초안이다."""
    conn, b = ctx.conn, {**draft["body"], **(typed or {})}
    n = new["body"] if new else {}
    people = [(p["login"], p["name"] or p["login"]) for p in asks_api._people(conn) if not _same(p["login"], sess.login)]
    to, to_opts = _picker("to", b["to"].strip(), people, "받는 사람을 고른다", "등록 안 된 사람")
    _, repo_opts = _picker("repo", b["repo"].strip(), [(r["key"], r["label"] or r["key"]) for r in asks_api._repos(conn)], "저장소를 고른다", "켜진 팀 저장소가 아니다")
    label = f"{_name(dict((v.lower(), t) for v, t in people), to)}에게 보내기" if to else "보내기"
    due = b["due_at"].strip()
    due_ok = not due or asks_api.DUE_RE.fullmatch(due)
    viewers = {v.lower() for v in b["viewers"]}
    odd = [(v, f"{v} (등록 안 된 사람)") for v in b["viewers"] if v.strip() and not any(_same(v, p) for p, _ in people) and not _same(v, sess.login)]
    picks = "".join(f'<label class="check"><input type="checkbox" name="viewers" value="{esc(v)}"{" checked" if v.lower() in viewers else ""}><span>{esc(t)}</span></label>'
                    for v, t in people + odd)
    vis = "".join(f'<label class="opt"><input type="radio" name="visible" value="{k}"{" checked" if b["visible"] == k else ""}>'
                  f'<span>{t}<br><span class="meta">{VISIBLE_HELP[k]}</span></span></label>' for k, t in VISIBLE.items())
    said = f"글은 마지막으로 {'Claude 가' if draft['by'] == 'agent' else '내가'} 저장했다. 모두 읽고 보낸다."      # 칸마다 누가 썼는지는 안 적혀 있다
    other = []
    for k, t in (("to", "받는 사람"), ("repo", "저장소"), ("due_at", "답 기한"), ("visible", "볼 수 있는 사람")):
        if new and n.get(k, "") != b.get(k, ""):
            other.append(f"<li>{t}: {esc(VISIBLE.get(n[k], n[k]) if k == 'visible' else n[k]) or '(비었다)'}</li>")
    if new and n["items"] != b["items"]:
        other.append("<li>물음<ol>" + "".join(f"<li>{_kind_pill(i['kind'])} {esc(i['title'])}"
                     + (f"<br><span class=\"meta\">보기: {esc(' / '.join(i['options']))}</span>" if i["options"] else "") + "</li>" for i in n["items"]) + "</ol></li>")
    other = f'<div class="new"><p class="flabel">새로 온 초안에서 다른 것</p><ul>{"".join(other)}</ul></div>' if other else ""
    path = f"/ask/draft/{draft['id']}"
    title_new, body_new = _newer(b["title"], n.get("title"), "title", "제목"), _newer(b["body"], n.get("body"), "body", "근거")
    top = (f'<div class="top">{_refusal_card(err, "send")}{_allow_fields(err, b)}<div class="card"><h1>보내기 전</h1>'
           f'<p class="meta">{said} 아직 나만 본다. 보낸 뒤에는 글과 볼 수 있는 사람을 바꾸지 못한다. 마지막 저장 {esc(_at(draft["updated"]))}</p>'
           + (f'<p><a class="btn sm" href="{esc(href(path))}">친 글을 버리고 새 초안만 보기</a></p>' if new else "") + f"</div>{other}</div>")
    main = ('<div class="main"><div class="card">'
            f'<label class="field{err.bad("to")}" id="f-to"><span class="flabel">받는 사람</span><select name="to">{to_opts}</select></label>'
            + hidden("named", to)
            + f'<div class="cmp"><label class="field{err.bad("title")}" id="f-title"><span class="flabel">제목</span>'
            f'<input type="text" name="title" value="{esc(b["title"])}"></label>{title_new}</div>'
            f'<label class="field{err.bad("due_at")}" id="f-due_at"><span class="flabel">답 기한(없어도 된다)</span>'
            f'<input type="datetime-local" name="due_at" value="{esc(due[:16]) if due_ok else ""}"></label>'
            + ("" if due_ok else f'<p class="meta">초안의 기한 「{esc(due)}」을 날짜로 읽지 못했다. 다시 고른다.</p>')
            + f'<label class="field{err.bad("repo")}" id="f-repo"><span class="flabel">어느 저장소의 일인가</span><select name="repo">{repo_opts}</select></label></div>'
            + f'<div class="card"><h2>물음 {len(b["items"])}개</h2>{KIND_HELP}</div>' + _item_editor(b["items"], err)
            + (f'<p>{_button("add", "물음 더하기")}</p>' if len(b["items"]) < asks.MAX_ITEMS else f'<p class="meta">한 번에 {asks.MAX_ITEMS}개까지 묻는다.</p>') + "</div>")
    side = ('<div class="side"><div class="card"><h2>근거</h2><div class="cmp">'
            + _area("body", b["body"], rows=6, label="받는 사람이 판단할 글(커밋, SQL, 표)", at="f-body") + f"{body_new}</div></div>"
            f'<div class="card"><h2>파일</h2><div id="files">{_draft_files(draft, days)}</div>'
            '<p><label class="btn sm">파일 더하기<input type="file" id="up" class="vh" multiple disabled></label></p>'
            '<p class="meta pre" id="upmsg" role="status"></p><noscript><p class="meta">파일은 스크립트가 켜진 브라우저에서 올린다.</p></noscript>'
            f'<p class="meta">파일 하나는 20MB, 한 요청에 {askfile.MAX_FILES}개까지다. 날수는 보낸 때부터 센다.</p></div>'
            f'<div class="card vis{err.bad("viewers")}" id="f-viewers"><h2>볼 수 있는 사람</h2><fieldset><legend class="vh">볼 수 있는 사람</legend><div class="opts col">{vis}</div></fieldset>'
            f'<div class="pick">{picks}</div></div>'
            f'<div class="card">{_fold("버리기", "<p class=meta>글과 파일이 함께 지워지고 되살릴 수 없다.</p>" + _button("drop", "초안 버리기"))}</div></div>')
    bar = (f'<div class="bar"><button type="submit" name="do" value="send" id="send" class="primary">{esc(label)}</button>{_button("save", "저장")}</div>')
    return (f'<div class="ask">{_form_open(path, sess, draft["rev"] if rev is None else rev)}{top}{main}{side}{bar}</form></div>'
            + _script(_FORM_JS, _UP_JS))


def _save_draft(ctx, did, f, given):
    """폼의 글과 파일 날수를 저장한다 → 저장된 초안. 같은 폼을 다시 보내면 처음 결과다."""
    conn, uid = ctx.conn, ctx.who.user_id
    rev = f.number("rev")
    if rev is None:
        raise api.bad_request("rev", ["rev"])
    f.check_size()

    def work(cleanup, after):
        d = asks.draft_save(conn, uid, "request", given, by="person", draft_id=did, rev=rev)
        for fid, days in _days_of(f).items():
            askfile.set_days(conn, uid, did, fid, days)
        return 200, {"draft": d}
    resp = asks_api.run_draft(asks_api._at(ctx, f"/asks/drafts/{did}"), _sub_op(f, "save"), f.raw, work)
    return json.loads(resp.body)["draft"]


def _days_of(f):
    out = {}
    for k in f.values:
        fid, days = portal._number(k.removeprefix("days-")) if k.startswith("days-") else None, f.number(k)
        if fid is not None and days in askfile.DAYS:
            out[fid] = days
    return out


def _post_draft(ctx, sess, did, f, fid=None):
    """보내기 전 화면의 단추 하나. 버리기 말고는 모두 친 글을 먼저 저장한다."""
    conn, uid, path = ctx.conn, ctx.who.user_id, f"/ask/draft/{did}"
    asks_api._tidy(ctx)
    given = _draft_given(f)
    do, allow = _do_of(f, given)
    at = asks_api._at(ctx, f"/asks/drafts/{did}/drop")
    if do == "drop" and fid is None:
        try:
            asks_api.run_draft(at, _sub_op(f, "drop"), f.raw, lambda cleanup, after: (200, {"draft": asks.draft_drop(conn, uid, did, after=after)}))
        except ApiError as e:
            return _gone(ctx, sess, DRAFT_GONE, e.code)
        return portal.redirect("/asks")
    if do.startswith("cut-"):
        n = portal._number(do[4:])
        f.values.pop(f"t-{n}", None), f.values.pop(f"p-{n}", None)
        given["items"] = _items_of(f)
    typed, rev = given, f.number("rev")
    try:
        saved = _save_draft(ctx, did, f, given)
        typed, rev = None, saved["rev"]
        if fid is not None:
            asks_api.run_draft(asks_api._at(ctx, f"/asks/drafts/{did}/files/{fid}/drop"), _sub_op(f, "file"), f.raw,
                               lambda cleanup, after: (200, {"file": askfile.drop(conn, uid, did, fid, after=after)}))
        if do != "send" or fid is not None:
            return portal.redirect(path)
        if "named" in f and given.get("to", "").strip() and not _same(f.one("named"), given["to"]):
            raise ApiError(409, "renamed", "")
        resp = asks_api.do_send(ctx, did, {"op_id": f.one("op_id"), "rev": rev, "src": WEB, "allow": allow}, f.raw)
        if resp.code >= 400:
            raise _as_error(resp)
        return portal.redirect(f"/ask/{json.loads(resp.body)['ask']['issue_id']}")
    except (ApiError, db.DbBusy, db.IoError, db.IdCeiling) as e:
        err = _Refusal(_api_error(e))
    try:
        return _refused_draft(ctx, sess, did, f, given, typed, err, rev)
    except _READ_FAILS:
        return _gone(ctx, sess, err.text, err.code, _typed_pairs(f))


def _refused_draft(ctx, sess, did, f, given, typed, err, rev):
    """거절된 보내기 전 화면을 친 글과 함께 다시 그린다. `typed` 가 None 이면 친 글이 이미 저장됐다."""
    new = None
    try:
        draft = asks.draft_get(ctx.conn, ctx.who.user_id, did)
        if draft["kind"] != "request":
            raise api.not_found("초안이")
    except ApiError:
        return _gone(ctx, sess, WHY["op_conflict"] if err.e.error == "op_conflict" else DRAFT_GONE, err.code, _typed_pairs(f))
    if err.e.error == "rev_changed":
        new = err.e.extra["draft"]
        rev = new["rev"]
        typed = given
    if err.e.error == "unknown_person":
        err.text += " 받는 사람이나 볼 사람을 다시 고른다."
    return _html(ctx, sess, err.code, "보내기 전", render_draft(ctx, sess, draft, typed=typed, days=_days_of(f), rev=rev, new=new, err=err))


def _upload(ctx, sess, did):
    """`POST /ask/draft/<초안>/file?op_id=&name=&days=` — 날 본문. 성공은 `{"rev", "files": 파일 줄 HTML}`, 실패는 `{"message"}`."""
    conn, uid = ctx.conn, ctx.who.user_id
    asks_api._tidy(ctx)
    try:
        asks.draft_get(conn, uid, did)
        q = blobs._query(ctx, ("op_id", "name", "days"))
        op_id, days = api.op_id_of(q["op_id"]), portal._number(q["days"] or str(askfile.DEFAULT_DAYS))
        data = ctx.body(askfile.MAX_BYTES)
        key = blobs._body_key(data, q)
        asks_api.run_draft(asks_api._at(ctx, f"/asks/drafts/{did}/files"), op_id, key, lambda cleanup, after: (
            201, {"file": askfile.add(conn, uid, did, q["name"] or "", data, days, cleanup=cleanup)}))
    except (ApiError, db.DbBusy, db.IoError) as e:
        e = _api_error(e)
        said = {"too_large": "20MB 를 넘어 올리지 않았다", "not_found": DRAFT_GONE, "too_many_files": WHY["too_many_files"],
                "db_busy": "서버가 바쁘다. 잠시 뒤 다시 고른다"}.get(e.error) or ("빈 파일은 올리지 않는다" if e.message == "빈 파일이다" else "올리지 못했다. 파일 이름과 날수를 확인한다")
        return json_response(e.code, {"error": e.error, "message": said})
    draft = asks.draft_get(conn, uid, did)
    return json_response(201, {"rev": draft["rev"], "files": _draft_files(draft)}, (("Cache-Control", "no-store"),))


# ── 요청 하나 ─────────────────────────────────────────────────────────

def _headline(ask, names, role):
    """지금 무슨 일이 있었고 누구 차례인가 — 보낸 뒤·답한 뒤의 화면도 이 한 줄이 말한다(주소에 표를 달지 않아 새로 열어도 같다)."""
    frm, to, at, state = _name(names, ask["from"]), _name(names, ask["to"]), _at(ask["turned_at"]), ask["state"]
    withdrawn = any(x["kind"] == "withdraw" for x in ask["notes"])
    if state == "closed":
        return f"거둔 요청이다({at})." if withdrawn or not any(q["answer"] for q in ask["questions"]) else f"끝난 요청이다({at})."
    if role == "from":
        return {"waiting": f"보냈다({at}). {to} 님의 답을 기다린다.", "asked_back": f"{to} 님이 되물었다({at}). 설명을 보태 다시 보낸다.",
                "answered": f"{to} 님이 답했다({at}). 읽고 끝내거나 다시 묻는다.",
                "declined": f"{to} 님이 지금은 답하지 못한다고 했다({at})."}[state]
    if role == "to":
        return {"waiting": f"{frm} 님이 물었다({at}). 「답 보내기」를 눌러야 답이 나간다.", "asked_back": f"되물었다({at}). {frm} 님의 설명을 기다린다.",
                "answered": f"답을 보냈다({at}).", "declined": f"지금은 답하지 못한다고 알렸다({at})."}[state]
    return "읽기만 하는 요청이다. " + {"waiting": f"{to} 님의 답을 기다린다.", "asked_back": f"{to} 님이 되물어 {frm} 님의 설명을 기다린다({at}).",
                                "answered": f"{to} 님이 답했다({at}).", "declined": f"{to} 님이 지금은 답하지 못한다고 했다({at})."}[state]


def _words_key(row, options):
    return hashlib.sha256(json.dumps(asks.answer_words(row, options), ensure_ascii=False).encode("utf-8", "surrogatepass")).hexdigest()[:16]


def _untouched(rows, options, was):
    """화면이 Claude 의 글이라고 보인 그대로 온 줄의 물음 번호들 — `was` 는 폼이 들고 온 지문. 사람의 폼 값이라 속일 수 있지만, 속여도
    자기 글에 「Claude 초안」 표가 붙을 뿐이다."""
    return {r["seq"] for r in rows if was.get(r["seq"]) == _words_key(r, options.get(r["seq"], ()))}


def _answer_card(q, row, ai, new, err):
    """열린 물음 하나의 답 칸 — `row` 는 친 글이나 답 초안, `ai` 는 그것이 사람이 아직 안 고친 Claude 의 글인가, `new` 는 그사이 온 초안의 줄."""
    s, opts = q["seq"], q["options"]
    out = [f'<div class="qh">{_kind_pill(q["kind"])}<span class="pre">{s}. {esc(q["title"])}</span></div>']
    ai = ai and any(asks.answer_words(row, opts))
    mark = " " + pill("ai", "Claude 초안") if ai else ""
    if ai or new:            # 보낸 글의 지문이 이것과 같으면 사람이 안 만진 Claude 의 글이다(`_untouched`). 빈 칸은 「바꾸기」가 채운다
        out.append(hidden(f"ai-{s}", _words_key(row, opts) if ai else ""))
    if opts:
        cells = "".join(f'<label class="opt"><input type="radio" name="o-{s}" value="{k}"{" checked" if row["opt"] == k else ""}><span>{esc(o)}</span></label>'
                        for k, o in enumerate(opts, 1))
        out.append(f'<fieldset><legend>하나를 고른다{mark}</legend><div class="opts{" col" if max(map(len, opts)) > 12 else ""}">{cells}'
                   f'<label class="opt"><input type="radio" name="o-{s}" value=""><span>글로 답한다</span></label></div></fieldset>')
    out.append(_area(f"a-{s}", row["answer"], rows=2, label="덧붙일 말(없어도 된다)" if opts else "답" + mark))
    if q["kind"] == "fact":
        out.append(_area(f"b-{s}", row["basis"], rows=1, label="근거(파일과 줄, 커밋. 없어도 된다)"))
        out.append(f'<label class="check"><input type="checkbox" name="u-{s}" value="1"{" checked" if row["unsure"] else ""}>'
                   "<span>확인 못 했다(까닭을 답 칸에 적는다)</span></label>")
    if new:
        k = asks.answer_words(new, opts)[1]
        out.append('<div class="new"><p class="flabel">새로 온 초안</p>'
                   + (f'<p>고른 보기: {esc(opts[k - 1]) if k else "없음(글로 답한다)"}</p><span data-for="o-{s}" data-value="{k or ""}"></span>' if opts else "") +
                   f'<div class="pre" data-for="a-{s}">{esc(new["answer"])}</div>'
                   f'<p class="meta">근거: <span class="pre" data-for="b-{s}">{esc(new["basis"])}</span>{"" if new["basis"].strip() else "(없음)"}</p>'
                   f'<span data-for="u-{s}" data-on="{int(new["unsure"])}"></span>'
                   f'<span data-for="ai-{s}" data-value="{_words_key(new, opts) if new.get(asks.AI) else ""}"></span>' + ('<p class="meta">확인 못 했다고 적었다</p>' if new["unsure"] else "")
                   + '<p><button type="button" data-take>새 초안의 글로 바꾸기</button></p></div>')
    return f'<div class="card q{err.bad(s)}" id="q{s}">{"".join(out)}</div>'


def _shown_card(q, names):
    """읽기만 하는 물음 — 답이 있으면 답, 없으면 보기."""
    if q["answer"]:
        tail = (f'<div class="said"><div class="pre">{esc(q["answer"])}</div>'
                f'<p class="meta">{esc(_name(names, q["answered_login"]))} · {esc(_at(q["answered_at"]))}</p></div>')
    else:
        tail = (f'<p class="meta">보기: {esc(" / ".join(q["options"]))}</p>' if q["options"] else "") + (
            '<p class="meta">답 없이 닫혔다</p>' if q["state"] != "open" else '<p class="meta">아직 답이 없다</p>')
    return f'<div class="card q" id="q{q["seq"]}"><div class="qh">{_kind_pill(q["kind"])}<span class="pre">{q["seq"]}. {esc(q["title"])}</span></div>{tail}</div>'


def _blank_row(seq):
    return {"seq": seq, "answer": "", "opt": None, "unsure": False, "basis": ""}


def _answer_draft(ctx, iid):
    """내 답 초안 — 없으면 None. 남의 것은 볼 길이 없다(주인 번호로 찾는다)."""
    r = ctx.conn.execute("SELECT id FROM ask_draft WHERE owner_id=? AND kind='answer' AND issue_id=?", (ctx.who.user_id, iid)).fetchone()
    return asks.draft_get(ctx.conn, ctx.who.user_id, r["id"]) if r else None


def _draft_rows(draft, seqs):
    have = {a["seq"]: a for a in (draft["body"].get("answers", []) if draft else [])}
    return {s: have.get(s, _blank_row(s)) for s in seqs}


def _open_seqs(ask):
    return [q["seq"] for q in ask["questions"] if q["state"] == "open"]


def _stamp(ask):
    """폼이 그려질 때의 요청 모습 — 이 값이 달라졌으면 친 글을 둘 칸이 이제 다른 물음의 것이다."""
    return f"{ask['state']} {ask['turned_at']}"


def _ask_files(ask, sender):
    rows, now, iid = [], int(time.time()), ask["issue_id"]
    for x in ask["files"]:
        path, gone = f"/ask/{iid}/file/{x['id']}", askfile.expired(x, now)
        name = esc(x["name"]) if gone else f'<a href="{esc(href(path))}" target="_blank" rel="noopener">{esc(x["name"])}</a>'
        left = "기한이 지났다" if gone else _left(x["expires"], now) if x["expires"] else ""
        off = "" if gone or not sender else _fold("끄기", '<p class="meta">지금부터 아무도 못 연다. 되살릴 수 없다.</p>'
                                                  f'<button type="submit" name="do" value="off" formaction="{esc(href(path))}">파일 끄기</button>')
        rows.append(f'<div class="file"><span class="nm">{name}</span><span class="meta">{_size(x["bytes"])}{" · " + left if left else ""}</span>{off}</div>')
    return "".join(rows)


def _text_fold(do, title, label, texts, err, *, help_="", button="", opened=False, required=True):
    """접어 둔 글 칸과 그 단추 하나(되묻기, 답하지 못함, 거두기)."""
    value = texts.get(do, "")
    inner = (f'<p class="meta">{esc(help_)}</p>' if help_ else "") + _area(f"text_{do}", value, rows=2, label=esc(label), cls=err.bad("text") if opened else "",
                                                                                        at="f-text" if opened else "")
    return f'<div class="card">{_fold(title, inner + _button(do, button or title), opened or bool(value))}</div>'


def render_ask(ctx, sess, iid, *, ask=None, typed=None, texts=None, items=None, rev=None, new=None, err=_OK, do="", given=None, lost=(), was=None):
    """요청 하나. 거절된 폼을 다시 그릴 때 `typed` 는 답 줄들, `was` 는 그 폼이 Claude 초안이라고 보였던 글의 지문(물음 번호마다), `texts` 는 접어 둔 칸의 글, `items` 는 다시 물을 물음, `lost` 는 둘 칸이 없어진 글이다."""
    ask = ask or asks.view(ctx.conn, iid)
    names, me, texts = _names(ctx.conn), sess.login, texts or {}
    role = "to" if _same(ask["to"], me) else "from" if _same(ask["from"], me) else ""
    state, link = ask["state"], f"{conf.public_url()}/ask/{iid}"
    seqs, out_of_back = _open_seqs(ask), ask["back_count"] >= asks.MAX_BACK
    answering, seen = role == "to" and state == "waiting", None
    cards, acts, bar, copy = "", "", "", ""
    if answering:
        draft = _answer_draft(ctx, iid)
        seen = (draft["rev"] if draft else None) if typed is None else rev
        rows, opts = _draft_rows(draft, seqs), {q["seq"]: q["options"] for q in ask["questions"]}
        if typed is not None:
            rows = {**{s: _blank_row(s) for s in seqs}, **{r["seq"]: r for r in typed}}
            same = _untouched(rows.values(), opts, was or {})
            marks = {s: s in same for s in seqs}
        else:
            marks = {s: bool(rows[s].get(asks.AI)) for s in seqs}
        # Claude 가 다시 올린 초안에서는 Claude 의 줄만 새것이다 — 사람이 먼저 저장해 둔 답을 「새로 온 초안」이라고 하지 않는다
        fresh = {s: r for s, r in _draft_rows(new, seqs).items() if r.get(asks.AI) or new["by"] == "person"} if new else {}
        fresh = {s: r for s, r in fresh.items()
                 if any(asks.answer_words(r, opts[s])) and asks.answer_words(r, opts[s]) != asks.answer_words(rows[s], opts[s])}
        if fresh:
            err.fresh = list(fresh)
        kinds = {q["seq"]: q["kind"] for q in ask["questions"]}
        if draft is None and "fact" in [kinds[s] for s in seqs]:
            copy = f'<p class="meta">바로 적어도 되고, 내 Claude 에게 「요청 {iid} 초안」이라고 시키면 사실 물음의 답이 채워진다. 초안은 나만 본다.</p>'
        acts = ("" if out_of_back else _text_fold("ask_back", "되묻기", "무엇을 더 알아야 하나", texts, err, opened=do == "ask_back",
                                                  help_="답하기 전에 설명을 부탁한다. 쓰던 답은 저장돼 남는다."))
        acts += f'<p class="meta">{BACK_OUT}</p>' if out_of_back else ""
        acts += _text_fold("decline", "지금은 답하지 못한다", "까닭", texts, err, opened=do == "decline", help_="까닭을 알리고 넘긴다. 위에 쓴 답은 나가지 않는다.")
        bar = _button("answer", "답 보내기", primary=True) + _button("save", "저장")
    elif role == "from" and state == "asked_back":
        acts = ('<div class="card">' + _area("text_resend", texts.get("resend", ""), rows=3, label="보탤 설명", cls=err.bad("text") if do == "resend" else "",
                                          at="f-text" if do == "resend" else "") + "</div>")
        bar = _button("resend", "다시 보내기", primary=True)
    elif role == "from" and state == "answered":
        if out_of_back:
            acts = f'<p class="meta">{BACK_OUT}</p>'
        else:
            items = items or []
            inner = ('<p class="meta">새 물음을 더해 다시 보낸다. 이미 받은 답은 그대로 남는다.</p>' + KIND_HELP + _item_editor(items, err, at="n")
                     + f'<div class="acts">{_button("more", "물음 더하기")}{_button("ask_more", "다시 묻기")}</div>')
            acts = f'<div class="card">{_fold("다시 묻기", inner, bool(items) or do in ("ask_more", "more"))}</div>'
        bar = _button("close", "확인하고 끝내기", primary=True)
    elif role == "from" and state == "declined":
        acts = f'<p class="meta">다른 사람에게 물으려면 끝낸 뒤 목록에서 새로 쓴다.</p><p><a class="btn sm" href="{esc(href("/asks"))}">팀원 요청 목록</a></p>'
        bar = _button("close", "확인하고 끝내기", primary=True)
    elif role == "to" and state in ("answered", "declined") and asks._is_off(ctx.conn, ask["from"]):      # 물은 사람이 꺼졌으면 받은 사람이 끝낸다
        acts = '<p class="meta">물은 사람이 꺼져 있어 이 요청은 받은 사람이 끝낸다.</p>'
        bar = _button("close", "확인하고 끝내기", primary=True)
    if role == "from" and state in ("waiting", "asked_back"):
        acts += _text_fold("withdraw", "거두기", "까닭(없어도 된다)", texts, err, opened=do == "withdraw", help_="요청을 끝낸다. 받은 사람은 더 답하지 못한다.")
    if role == "from" and state == "waiting":
        copy = _copy_box(discord_line(ask, link), "보낸 요청 한 줄")
    if role == "to" and state == "answered":
        copy = _copy_box(discord_answer(ask, link), "답 보냄 한 줄")
    by_round = {}
    for q in ask["questions"]:
        by_round.setdefault(q["round"], []).append(q)
    for rnd in sorted(by_round, reverse=True):           # 이번에 물은 것이 위 — 답할 것이 먼저 보인다
        if len(by_round) > 1:
            cards += f"<h2>물음 {rnd}차</h2>"
        for q in by_round[rnd]:
            cards += (_answer_card(q, rows[q["seq"]], marks[q["seq"]], fresh.get(q["seq"]), err) if answering and q["state"] == "open"
                      else _shown_card(q, names))
    talk = "".join(f'<div class="row"><b>{NOTE_NAMES[x["kind"]]}</b><p class="meta">{esc(_name(names, x["by"]))} · {esc(_at(x["at"]))}</p>'
                   f'<div class="pre">{esc(x["text"]) or "(글 없음)"}</div></div>' for x in ask["notes"])
    talk = f'<div class="card"><h2>주고받은 말</h2>{talk}</div>' if talk else ""
    due = _due(ask["due_at"], ask["overdue"]) if state in ("waiting", "asked_back") else ""
    seeing = VISIBLE.get(ask["visible"], VISIBLE["pair"])
    if ask["visible"] == "picked":
        seeing += f"({', '.join(_name(names, v) for v in ask['viewers']) or '없음'})"
    top = (f'<div class="top">{_refusal_card(err, do)}{_allow_fields(err, given)}{_salvage(lost)}<div class="card"><p class="meta">팀원 요청 #{iid} {_state_pill(ask, me)[0]}</p>'
           f'<h1 class="pre">{esc(ask["title"])}</h1><p class="meta">{esc(_name(names, ask["from"]))} → {esc(_name(names, ask["to"]))}'
           f'{" · " + esc(due) if due else ""} · 볼 수 있는 사람: {esc(seeing)}</p><p>{esc(_headline(ask, names, role))}</p>{copy}</div></div>')
    long = ask["body"].count("\n") > 10 or len(ask["body"]) > 500
    ground = (f'<h2>근거</h2>' + ('<input type="checkbox" id="more" class="more vh"><label for="more" class="btn sm">근거 다 펼치기 / 접기</label>' if long else "")
              + f'<div class="pre{" long" if long else ""}">{esc(ask["body"])}</div>') if ask["body"].strip() else '<h2>근거</h2><p class="meta">적은 글이 없다.</p>'
    files = _ask_files(ask, role == "from")
    side = f'<div class="side"><div class="card">{ground}</div>' + (f'<div class="card"><h2>파일</h2>{files}</div>' if files else "") + "</div>"
    main = f'<div class="main">{talk}{cards}{acts}</div>'
    if not role:
        return f'<div class="ask"><div class="two">{top}{side}{main}</div></div>'
    return (f'<div class="ask">{_form_open(f"/ask/{iid}", sess, seen, _stamp(ask))}{top}{side}{main}'
            + (f'<div class="bar">{bar}</div>' if bar else "") + "</form></div>" + _script(_FORM_JS))


def _visible_ask(ctx, iid):
    if asks.ask_of(ctx.conn, iid) is None or not asks.can_see(ctx.conn, ctx.who.login, iid):
        raise api.not_found("요청이")
    return asks.view(ctx.conn, iid)


def _was(f):
    """폼이 들고 온 「Claude 초안」 지문 — 물음 번호: 지문."""
    return {int(k[3:]): f.one(k) for k in f.values if re.fullmatch(r"ai-\d{1,9}", k)}


def _save_answers(ctx, iid, f, rows):
    """친 답을 내 답 초안으로 둔다 → 초안의 `rev`. 본 것과 달라진 글이 없으면 안 쓴다(Claude 의 초안을 내 것으로 바꿔 적지 않는다)."""
    draft = _answer_draft(ctx, iid)
    if [{k: r[k] for k in asks.ANSWER_KEYS} for r in _draft_rows(draft, [r["seq"] for r in rows]).values()] == rows:
        return draft["rev"] if draft else None
    same = _untouched(rows, {q["seq"]: q["options"] for q in asks.questions(ctx.conn, asks.ask_of(ctx.conn, iid))}, _was(f))
    resp = asks_api.run_draft(asks_api._at(ctx, f"/asks/{iid}/draft"), _sub_op(f, "answers"), f.raw, lambda cleanup, after: (
        200, {"draft": asks.draft_save(ctx.conn, ctx.who.user_id, "answer", {"answers": rows}, by="person", issue_id=iid, rev=f.number("rev"),
                                     untouched=same)}))
    return json.loads(resp.body)["draft"]["rev"]


def _kept_text(f):
    """폼의 접어 둔 칸 글과 다시 물을 물음 → (texts, items, 쓴 글이 있나). 단추가 안 쓰는 글도 버리지 않으려고 읽는다."""
    texts, items = {k: f.one(f"text_{k}") for k in TEXT_ACTIONS if f"text_{k}" in f}, _items_of(f)
    return texts, items, bool(items) or any(t.strip() for t in texts.values())


def _turn_body(do, given):
    """누른 단추 → `do_turn` 의 본문 칸. 다른 칸에 글이 있으면 멈춘다 — 말없이 버리지 않는다."""
    if any(t.strip() for k, t in given["texts"].items() if k != do) or (given["items"] and do != "ask_more"):
        raise ApiError(422, "other_text", "")
    if do == "answer":
        return {"answers": given["answers"]}
    return {"items": given["items"]} if do == "ask_more" else {"text": given["texts"].get(do, "")}


def _post_ask(ctx, sess, iid, f):
    """요청 하나의 단추. 거절이면 같은 화면을 친 글과 함께 다시 그린다."""
    ask = _visible_ask(ctx, iid)
    asks_api._tidy(ctx)
    seqs = sorted(int(k[2:]) for k in f.values if re.fullmatch(r"a-\d{1,9}", k))
    was = _was(f)
    given = {"answers": _answers_of(f, seqs), "texts": {k: f.one(f"text_{k}") for k in TEXT_ACTIONS if f"text_{k}" in f}, "items": _items_of(f)}
    do, allow = _do_of(f, given)
    if do == "more":
        return _html(ctx, sess, 200, ask["title"], render_ask(ctx, sess, iid, items=given["items"], texts=given["texts"], do="more"))
    rev = f.number("rev")
    try:
        f.check_size()
        if do == "save":
            if given["answers"]:
                _save_answers(ctx, iid, f, given["answers"])
            if any(t.strip() for t in given["texts"].values()) or given["items"]:      # 저장은 다른 칸의 글을 안 보낸다 — 지우지 말고 그대로 다시 보인다
                return _html(ctx, sess, 200, ask["title"], render_ask(ctx, sess, iid, texts=given["texts"], items=given["items"]))
            return portal.redirect(f"/ask/{iid}")
        base = {"op_id": f.one("op_id"), "src": WEB}
        if do == "close":
            _turn_body("close", given)
            resp = asks_api.do_close(ctx, iid, base, f.raw)
        else:
            if do not in asks.TURNS:
                raise api.bad_request("do", ["do"])
            body = _turn_body(do, given)
            if do == "ask_back" and given["answers"] and ask["state"] == "waiting":
                rev = _save_answers(ctx, iid, f, given["answers"])
            if do == "answer":
                body["rev"] = rev
            resp = asks_api.do_turn(ctx, iid, {**base, "action": do, "allow": allow, **body}, f.raw)
        if resp.code >= 400:                 # 같은 op_id 로 다른 본문인 409 는 던지지 않고 이렇게 온다
            raise _as_error(resp)
        return portal.redirect(f"/ask/{iid}")
    except (ApiError, db.DbBusy, db.IoError, db.IdCeiling) as e:
        err = _Refusal(_api_error(e))
    try:
        return _refused_ask(ctx, sess, iid, f, given, do, err, rev, was)
    except _READ_FAILS:
        return _gone(ctx, sess, err.text, err.code, _typed_pairs(f))


def _refused_ask(ctx, sess, iid, f, given, do, err, rev, was):
    """거절된 요청 화면을 친 글과 함께 다시 그린다."""
    now, new = asks.view(ctx.conn, iid), None
    if err.e.error == "rev_changed":
        new = err.e.extra["draft"]
        rev = new["rev"]
    if err.e.error == "unknown_person":
        err.text += " 이 요청은 더 주고받을 수 없으니 거두거나 끝내고, 다른 사람에게 새로 쓴다."
    if err.e.error == "back_limit" or f.one("st") != _stamp(now):      # 글을 둘 칸이 없어졌다
        same = f.one("st") == _stamp(now)
        return _html(ctx, sess, err.code, now["title"], render_ask(ctx, sess, iid, ask=now, err=err, typed=given["answers"] if same else None,
                                                                   rev=rev, lost=_typed_pairs(f), was=was))
    body = render_ask(ctx, sess, iid, ask=now, typed=given["answers"], texts=given["texts"], items=given["items"], rev=rev, new=new,
                      err=err, do=do, given=given, was=was)
    return _html(ctx, sess, err.code, now["title"], body)


def _redrawn(ctx, sess, iid, f, **kw):
    """요청 화면을 쓰던 글과 함께 다시 그린다. 그사이 요청이 바뀌었으면 그 칸이 없을 수 있어 글을 따로 보인다."""
    now = asks.view(ctx.conn, iid)
    if f.one("st") != _stamp(now):
        return render_ask(ctx, sess, iid, ask=now, lost=_typed_pairs(f), **kw)
    texts, items, _ = _kept_text(f)
    return render_ask(ctx, sess, iid, ask=now, texts=texts, items=items, **kw)


def _post_file_off(ctx, sess, iid, fid, f):
    """물은 사람이 파일을 끈다 — 두 번 눌러도 같은 화면이다."""
    conn, who = ctx.conn, ctx.who
    _visible_ask(ctx, iid)
    asks_api._tidy(ctx)

    def work(j, cleanup):
        return 200, {"file": askfile.off(conn, j, who.login, iid, fid)}
    try:
        api.run_write(asks_api._at(ctx, f"/asks/{iid}/files/{fid}/off"), _sub_op(f, "off"), f.raw, api.src_of(WEB), work)
    except (ApiError, db.DbBusy, db.IoError) as e:
        err = _Refusal(_api_error(e))
        return _html(ctx, sess, err.code, "팀원 요청", _redrawn(ctx, sess, iid, f, err=err))
    if _kept_text(f)[2]:                     # 파일은 꺼졌고, 다른 칸에 쓰던 글은 그대로 다시 보인다
        return _html(ctx, sess, 200, "팀원 요청", _redrawn(ctx, sess, iid, f))
    return portal.redirect(f"/ask/{iid}")


# ── 문 ────────────────────────────────────────────────────────────────

_READ_FAILS = (db.DbBusy, db.IoError, sqlite3.OperationalError)      # 거절 뒤 화면을 다시 그릴 자료를 못 읽었다 — 친 글만이라도 보인다
ASK_RE = re.compile(r"/ask/(\d{1,%d})(?:/file/(\d{1,%d}))?" % (MAX_ID, MAX_ID))
DRAFT_RE = re.compile(r"/ask/draft/(\d{1,%d})(?:/file/(\d{1,%d}))?" % (MAX_ID, MAX_ID))
UPLOAD_RE = re.compile(r"/ask/draft/(\d{1,%d})/file" % MAX_ID)


def _ids(rx, path):
    m = rx.fullmatch(path)
    return [int(g) if g else None for g in m.groups()] if m else None


def _as_error(resp):
    body = json.loads(resp.body)
    return ApiError(resp.code, body.pop("error", ""), body.pop("message", ""), **body)


def _api_error(e):
    """뜻밖의 DB 오류도 같은 거절로 — 친 글을 잃지 않게 화면을 다시 그린다."""
    if isinstance(e, ApiError):
        return e
    code, name = {db.DbBusy: (503, "db_busy"), db.IdCeiling: (409, "id_ceiling")}.get(type(e), (500, "io_error"))
    return ApiError(code, name, "")


def _html(ctx, sess, code, title, body):
    return portal.html_response(code, portal.page(ctx.conn, title, body, sess=sess, active="/asks", wide=True))


def _gone(ctx, sess, text=GONE, code=404, pairs=()):
    back = f'<p><a class="btn sm" href="{esc(href("/asks"))}">팀원 요청 목록</a></p>'
    return _html(ctx, sess, code, "팀원 요청", f'<div class="ask"><div class="card err" role="alert"><p>{esc(text)}</p></div>{_salvage(pairs)}{back}</div>')


def get(req):
    """`GET /ask/…` — 요청 하나, 초안, 파일. 없는 것·못 보는 것·모르는 주소는 같은 404 다."""
    conn = db.connect()
    try:
        sess = webauth.session(conn, req.headers)
        if sess is None:
            return portal.login_redirect(req)
        ctx, draft, ask = _ctx(conn, req, sess), _ids(DRAFT_RE, req.path), _ids(ASK_RE, req.path)
        try:
            if draft and draft[1] is not None:
                return asks_api.get_draft_file(ctx, *draft)
            if draft:
                d = asks.draft_get(conn, sess.user_id, draft[0])
                if d["kind"] == "answer":            # 답 초안은 요청 화면 안에 있다
                    return portal.redirect(f"/ask/{d['issue_id']}")
                return _html(ctx, sess, 200, "보내기 전", render_draft(ctx, sess, d))
            if ask and ask[1] is not None:
                return asks_api.get_ask_file(ctx, *ask)
            if ask:
                return _html(ctx, sess, 200, _visible_ask(ctx, ask[0])["title"], render_ask(ctx, sess, ask[0]))
        except ApiError as e:
            if e.error == "file_expired":
                return _gone(ctx, sess, "기한이 지났다. 이 파일은 더 열 수 없다. 필요하면 보낸 사람에게 다시 올려 달라고 한다.", e.code)
            if e.error == "file_missing":
                return _gone(ctx, sess, "파일이 없다. 서버를 되돌린 뒤에는 올린 파일이 사라질 수 있다. 보낸 사람에게 다시 올려 달라고 한다.", e.code)
            if e.code != 404:
                raise
        return _gone(ctx, sess, DRAFT_GONE if draft and draft[1] is None else GONE)
    finally:
        conn.close()


def _refuse_form(conn, req, sess):
    """확인값이 안 맞는 폼 — 아무것도 안 쓰고, 친 글은 복사할 수 있게 보인다(로그인이 끝난 새 본문은 보통 폼 크기까지만 읽는다)."""
    said = "로그인이 끝났다." if sess is None else "폼 확인값이 맞지 않는다(그사이 다시 로그인했을 수 있다)."
    try:
        big = int(req.headers.get("Content-Length") or 0) > 4 * TEXT_MAX
    except ValueError:
        big = True
    pairs = () if big else _typed_pairs(_Form(req))
    back = req.path.split("/file", 1)[0]
    login = f'<p><a class="btn sm" href="{esc(href("/login?next=" + urllib.parse.quote(back, safe="")) if sess is None else href(back))}">' \
            f'{"다시 로그인" if sess is None else "화면 새로 열기"}</a></p>'
    body = f'<div class="ask"><div class="card err" role="alert"><p>{said} 보내지도 저장하지도 않았다.</p></div>{login}{_salvage(pairs)}</div>'
    return portal.html_response(403, portal.page(conn, "거절", body, sess=sess))


def post(req):
    """`POST /ask/…` — 폼 단추와 파일 올리기. 확인값(폼의 `token`, 올리기는 `X-CSRF-Token`)이 맞아야 하고, 한 사람의 쓰기는 한 줄로 선다."""
    conn = db.connect()
    try:
        sess = webauth.session(conn, req.headers)
        up, draft, ask = _ids(UPLOAD_RE, req.path), _ids(DRAFT_RE, req.path), _ids(ASK_RE, req.path)
        if up:
            if not webauth.form_ok(sess, req.headers.get("X-CSRF-Token") or ""):
                return json_response(403, {"error": "bad_form", "message": "로그인이 끝났거나 화면이 오래됐다. 친 글을 복사해 두고 화면을 새로 연다"})
            return _upload(_ctx(conn, req, sess), sess, up[0])
        if sess is None:
            return _refuse_form(conn, req, sess)
        f = _Form(req)
        if not webauth.form_ok(sess, f.one(portal.CSRF_FIELD)):
            return _refuse_form(conn, req, sess)
        ctx = _ctx(conn, req, sess)
        with _lock(sess.user_id):
            try:
                if draft:
                    return _post_draft(ctx, sess, draft[0], f, draft[1])
                if ask and ask[1] is not None:
                    return _post_file_off(ctx, sess, *ask, f)
                if ask:
                    return _post_ask(ctx, sess, ask[0], f)
            except ApiError as e:
                if e.code != 404:
                    raise
        return _gone(ctx, sess)
    finally:
        conn.close()
