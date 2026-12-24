"""이슈 목록 거르기 칸을 내 글로 넓힌다(이슈 #20525) — 칸에 친 낱말이 내가 보낸 글·결정에 친 글에 들었으면 그 글이 간 이슈도 맞는다.

**읽기만 한다 · 화면 글 없음.** 트래커를 쓰지 않고 검색 색인도 짓거나 고치지 않는다. 모집단은 보낸 글
(거두거나 보내기 전 글이 아니고, 다시 보낸 글이면 새 행만)과 사람이 친 결정 답(`myreq.typed_answer`)이다. 번호꼴 낱말은 글을 보지 않는다.
글이 가리키는 이슈는 ① 글이 간 이슈 ② 그 글(짝 값)로 만든 이슈 ③ 그 글을 짝 값으로 단 로그의 이슈 — 각각 인계 사슬의 끝까지.
그리기(이스케이프)는 부르는 쪽 몫이다."""
import re
import time
from typing import NamedTuple

import myreq
import textindex
import tracker

SAID_CUT = 90                                    # 맞은 문장 한 줄의 글자 상한(앞뒤 `…` 는 따로)
_IN_CHUNK = 500                                  # IN (...) 한 번에 싣는 수
_SPLIT = re.compile(r"(?<=[.?!])\s+|\n+")        # 문장 나눔

# 본문 층(계획이 정한 것 3·5) — 이 상수들은 부를 때마다 읽는다(시험이 바꾼다)
BODY_CAP = 20                                    # 층에 서는 이슈 수 상한
BODY_PER_KIND = 20                               # 색인 갈래마다 받는 맞음 수
BODY_MS = 250                                    # 색인 읽기 마감(밀리초)
SNIP_CUT = 120                                   # 맞은 글 한 줄의 글자 상한
BODY_KINDS = (textindex.KIND_ISSUE, textindex.KIND_LOG, textindex.KIND_REPORT, textindex.KIND_TALK)
KIND_WORD = {"issue": "본문", "log": "기록", "decision": "결정", "report": "리포트", "talk": "대화"}
_BODY_MIN = 2                                    # 이보다 짧은 낱말뿐이면 색인을 부르지 않는다


class Msg(NamedTuple):
    key: str          # `c<행 id>` · `d<결정 id>`
    text: str
    at: str
    kind: str         # "chat" · "dec"


class SaidLine(NamedTuple):
    text: str
    at: str
    kind: str


class Said(NamedTuple):
    words: dict       # {낱말(칸 글 그대로): frozenset[이슈 번호]}
    by_issue: dict    # {이슈 번호: tuple[Msg, …]} 새것부터

    def words_for(self, ids):
        """`ids` 가운데 하나라도 든 낱말."""
        want = {int(i) for i in ids if i is not None}
        return frozenset(w for w, s in self.words.items() if s & want)

    def line_for(self, q, ids, title, first=None):
        """제목만으로는 안 맞고 내 글이 있어야 맞는 행이면 그 글의 맞은 문장 하나, 아니면 None."""
        ws = said_words(q)
        t = (title or "").casefold()
        have = self.words_for(ids)
        if not ws or any(w.casefold() not in t and w not in have for w in ws):
            return None
        nums = [w for w in (q or "").split() if tracker._FILTER_NUM.fullmatch(w)]
        if nums and not tracker.filter_match(" ".join(nums), title, ids, first):
            return None                                   # 번호꼴 낱말이 안 맞는 행
        if tracker.filter_match(q, title, ids, first):
            return None                                   # 제목만으로 맞는다
        need = [w for w in ws if w.casefold() not in t]
        best, best_n = None, 0
        for m in self._msgs(ids):                         # 새것부터라 같으면 새것이 남는다
            n = sum(1 for w in need if w.casefold() in m.text.casefold())
            if n > best_n:
                best, best_n = m, n
        if best is None:
            return None
        return SaidLine(sentence(best.text, [w for w in need if w.casefold() in best.text.casefold()]), best.at, best.kind)

    def _msgs(self, ids):
        seen, out = set(), []
        for i in ids:
            for m in self.by_issue.get(i, ()):
                if m.key not in seen:
                    seen.add(m.key)
                    out.append(m)
        return sorted(out, key=lambda m: (m.at, m.key), reverse=True)


EMPTY_SAID = Said({}, {})


def said_words(q):
    """칸 글에서 번호꼴이 아닌 낱말 — 차례 그대로, 겹침 없이."""
    out = []
    for w in (q or "").split():
        if not tracker._FILTER_NUM.fullmatch(w) and w not in out:
            out.append(w)
    return out


def _like(w):
    """`tracker._filter_sql` 과 같은 이스케이프 — 낱말 속 `%`·`_` 는 글자 그대로."""
    return "%" + w.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _in(conn, sql, vals):
    """`{ids}` 자리에 `?` 들을 끼워 나눠 묻는다(번호든 짝 값이든) → 행 목록."""
    vals = sorted({v for v in vals if v is not None})
    out = []
    for k in range(0, len(vals), _IN_CHUNK):
        part = vals[k:k + _IN_CHUNK]
        out += conn.execute(sql.format(ids=",".join("?" * len(part))), part).fetchall()
    return out


def load_said(conn, q):
    """칸 글의 낱말마다 내 글이 간 이슈를 읽는다. 낱말이 없으면 `EMPTY_SAID`."""
    ws = said_words(q)
    if not ws:
        return EMPTY_SAID
    msgs = {}                                            # key → (Msg, 맞은 낱말들, 글이 간 이슈, 짝 값)
    for w in ws:
        cf = w.casefold()
        for r in conn.execute(
                "SELECT id, issue_id, mid, text, created FROM issue_session_chat"
                " WHERE state NOT IN ('withdrawn','kept','sched','stt') AND NOT (state='failed' AND voice_dur>0 AND text='')"
                " AND text LIKE ? ESCAPE '\\'"
                " AND id NOT IN (SELECT resend_of FROM issue_session_chat"
                " WHERE resend_of IS NOT NULL AND state<>'withdrawn')", (_like(w),)).fetchall():
            if cf in (r["text"] or "").casefold():
                k = f"c{r['id']}"
                m = msgs.setdefault(k, [Msg(k, r["text"] or "", r["created"], "chat"), set(), r["issue_id"], r["mid"] or ""])
                m[1].add(w)
        for r in conn.execute(
                "SELECT id, issue_id, answer, options, answered_at FROM issue_decision"
                " WHERE answered_by='user' AND answer<>'' AND answer LIKE ? ESCAPE '\\'", (_like(w),)).fetchall():
            k = f"d{r['id']}"
            if k in msgs:
                msgs[k][1].add(w)
            elif cf in (r["answer"] or "").casefold() and myreq.typed_answer(r["answer"], r["options"]):
                msgs[k] = [Msg(k, r["answer"], r["answered_at"], "dec"), {w}, r["issue_id"], f"dec-{r['id']}"]
    words = {w: set() for w in ws}
    by_issue = {}
    if not msgs:
        return Said({w: frozenset() for w in ws}, {})
    ends = _reach(conn, {k: (m[2], m[3]) for k, m in msgs.items()})
    for k, m in msgs.items():
        ids = ends[k]
        for w in m[1]:
            words[w] |= ids
        for i in ids:
            by_issue.setdefault(i, []).append(m[0])
    return Said({w: frozenset(s) for w, s in words.items()},
                {i: tuple(sorted(v, key=lambda x: (x.at, x.key), reverse=True)) for i, v in by_issue.items()})


def _reach(conn, items):
    """글 → 그 글이 가리키는 이슈들(인계 사슬 끝까지). `items` 는 {글 열쇠: (글이 간 이슈, 짝 값)} → {글 열쇠: {이슈 번호}}.
    ① 글이 간 이슈 ② 그 글(짝 값)로 만든 이슈 ③ 그 글을 짝 값으로 단 로그의 이슈, 각각 사슬 끝까지.
    `load_said`(낱말로 고른 글)와 `load_asked`(모든 글)가 같이 쓴다 — 두 모집단이 갈리지 않는 것이 요점이다."""
    if not items:
        return {}
    mids = {m for _i, m in items.values() if m}
    made, logged = {}, {}                                # 짝 값 → 그 글로 만든 이슈·로그의 이슈
    if mids:
        for r in _in(conn, "SELECT id, src_mid FROM issue_task WHERE src_mid IN ({ids})", mids):
            made.setdefault(r["src_mid"], set()).add(r["id"])
        for r in _in(conn, "SELECT issue_id, src_mid FROM issue_log WHERE src_mid IN ({ids})", mids):
            logged.setdefault(r["src_mid"], set()).add(r["issue_id"])
    targets = {k: {i} | made.get(m, set()) | logged.get(m, set()) for k, (i, m) in items.items()}
    raw = _chain_raw(conn, set().union(*targets.values()))
    out = {}
    for k, ts in targets.items():
        ids = set()
        for i in ts:
            ids |= {i, myreq.chain_path(raw, i)[-1]}
        out[k] = ids
    return out


_TYPED = {}                                              # (결정 id, 답 글) → 친 글인가 — `typed_answer` 가 2,200건에 0.25초라 기억한다
_TYPED_CAP = 8000                                        # 이보다 늘면 비운다


def _typed(did, answer, options):
    k = (did, answer)
    v = _TYPED.get(k)                                    # 다른 스레드가 그새 비울 수 있어 다시 찾지 않는다
    if v is None:
        if len(_TYPED) >= _TYPED_CAP:
            _TYPED.clear()
        v = _TYPED[k] = bool(myreq.typed_answer(answer, options))
    return v


def load_asked(conn):
    """내 글이 간 이슈 → 그 이슈로 간 내 글 가운데 가장 늦은 시각 {이슈 번호: `YYYY-MM-DDTHH:MM:SS`}(이슈 #20525 판 2).
    모집단은 `load_said` 와 같다(낱말 조건만 없다) — 보낸 글(거두거나 보내기 전 글 아님, 다시 보낸 글은 새 행만)과 사람이 친 결정 답.
    글이 가리키는 이슈는 `_reach` 가 정한다. 결정 시각은 `timeline.norm` 으로 채팅 시각과 같은 꼴로 맞춘다."""
    import timeline
    items, at = {}, {}
    for r in conn.execute(
            "SELECT id, issue_id, mid, created FROM issue_session_chat"
            " WHERE state NOT IN ('withdrawn','kept','sched','stt') AND NOT (state='failed' AND voice_dur>0 AND text='')"
            " AND id NOT IN (SELECT resend_of FROM issue_session_chat"
            " WHERE resend_of IS NOT NULL AND state<>'withdrawn')"):
        k = f"c{r['id']}"
        items[k] = (r["issue_id"], r["mid"] or "")
        at[k] = r["created"] or ""
    for r in conn.execute(
            "SELECT id, issue_id, answer, options, answered_at FROM issue_decision"
            " WHERE answered_by='user' AND answer<>''"):
        if _typed(r["id"], r["answer"], r["options"]):
            k = f"d{r['id']}"
            items[k] = (r["issue_id"], f"dec-{r['id']}")
            at[k] = timeline.norm(r["answered_at"])
    out = {}
    for k, ids in _reach(conn, items).items():
        for i in ids:
            if at[k] > out.get(i, ""):
                out[i] = at[k]
    return out


def _chain_raw(conn, ids):
    """`myreq.chain_path` 가 읽는 꼴 — `ids` 와 그 후속(`parent_id` 사슬) 이슈. 뷰(`issue_task`)로 읽는다."""
    cols = "SELECT id, state, end_kind, created, parent_id FROM issue_task WHERE "
    issues, children = {}, {}
    rows = _in(conn, cols + "id IN ({ids})", ids)
    while rows:
        fresh = [r for r in rows if r["id"] not in issues]
        for r in fresh:
            issues[r["id"]] = {"id": r["id"], "state": r["state"], "end_kind": r["end_kind"],
                               "created": r["created"], "parent_id": r["parent_id"]}
        rows = _in(conn, cols + "parent_id IN ({ids})", [r["id"] for r in fresh]) if fresh else []
    for i in issues.values():
        if i["parent_id"]:
            children.setdefault(i["parent_id"], []).append(i)
    return {"issues": issues, "children": children}


def sentence(text, words):
    """`words` 가운데 하나가 든 첫 문장 한 줄(대소문자 무시). `SAID_CUT` 를 넘으면 첫 맞은 자리 둘레로 잘라 앞뒤 `…`."""
    sents = [s for s in (myreq.clean(p) for p in _SPLIT.split(text or "")) if s]
    cfs = [w.casefold() for w in words if w]
    pick = next((s for s in sents if any(w in s.casefold() for w in cfs)), None)
    if pick is None:
        pick = myreq.clean(text or "")
    if len(pick) <= SAID_CUT:
        return pick
    idx = min((j for j in (pick.casefold().find(w) for w in cfs) if j >= 0), default=0)
    start = max(0, min(idx - SAID_CUT // 3, len(pick) - SAID_CUT))
    end = start + SAID_CUT
    return ("…" if start > 0 else "") + pick[start:end] + ("…" if end < len(pick) else "")


class BodyRow(NamedTuple):
    iid: int
    title: str
    state: str        # `tracker.STATE_LABEL` 낱말
    kind: str         # `KIND_WORD` 열쇠
    snip: str
    href: str         # 앞머리 없는 콘솔 경로


class Body(NamedTuple):
    rows: tuple
    more: bool        # 잘렸다 — 마감·상한에 닿았거나 후보가 `BODY_CAP` 보다 많다
    state: str        # "ok" · "off"(색인을 못 읽음) · "skip"(찾지 않음)


_OFF = Body((), False, "off")
_SKIP = Body((), False, "skip")


def _snip(text):
    t = " ".join((text or "").split())
    return t if len(t) <= SNIP_CUT else t[:SNIP_CUT].rstrip() + "…"


def _issue_of_key(key):
    m = re.fullmatch(r"i:(\d+)", key or "")
    return int(m.group(1)) if m else None


def _talk_issues(conn, sids):
    """대화 세션 id → 그 세션이 붙은 이슈 번호들(`claude_sid` 또는 발사 id 앞 8자가 같은 것)."""
    sids = sorted({s for s in sids if s})
    out = {}
    if not sids:
        return out
    short = {s: s[:8] for s in sids}
    rows = _in(conn, "SELECT issue_id, claude_sid, bg_id FROM issue_session WHERE claude_sid IN ({ids})", sids)
    rows += _in(conn, "SELECT issue_id, claude_sid, bg_id FROM issue_session WHERE bg_id IN ({ids})",
                set(short.values()))
    for s in sids:
        for r in rows:
            if (r["claude_sid"] and r["claude_sid"] == s) or (r["bg_id"] and r["bg_id"] == short[s]):
                out.setdefault(s, [])
                if r["issue_id"] not in out[s]:
                    out[s].append(r["issue_id"])
    return out


def _decision_cards(conn, keys):
    """기록 문서 열쇠(`l:<로그 id>`) 가운데 결정 카드 줄(`[결정 필요]` 로 시작)인 것 — 층이 갈래를 「결정」으로 부른다."""
    rows = _in(conn, "SELECT id, text FROM issue_log WHERE id IN ({ids})",
               [int(k[2:]) for k in keys if k.startswith("l:") and k[2:].isdigit()])
    return {f'l:{r["id"]}' for r in rows if (r["text"] or "").lstrip().startswith(tracker.DECISION_PREFIX)}


def body_hits(conn, q, said, *, ids=None, deadline_ms=None, hide=None):
    """본문 색인 네 갈래에서 맞은 글을 이슈 번호로 모은다 — 거르기 규칙에 맞는 이슈(목록·내 글 층에 서는 것)와
    `ids` 밖·지워진 번호는 뺀다. 번호꼴·2자 미만 낱말뿐이면 색인을 부르지 않는다(`skip`). 색인 파일이 없거나 읽기
    오류이거나 네 갈래 모두 짓는 중이면 `off`. 짓는 중인 갈래의 맞음은 버린다. `hide` 를 주면 거르기 규칙 대신 그 번호들을 뺀다 — 제목 층
    (`nearfind`)이 이미 세운 이슈다."""
    ws = said_words(q)
    if not ws or all(len(w) < _BODY_MIN for w in ws):
        return _SKIP
    ms = BODY_MS if deadline_ms is None else deadline_ms
    res = textindex.search(" ".join(ws), kinds=BODY_KINDS, limit=BODY_PER_KIND * len(BODY_KINDS),
                           per_kind=BODY_PER_KIND, deadline=time.monotonic() + ms / 1000)
    if res.missing or res.error:
        return _OFF
    building = {k for k in BODY_KINDS if not res.asof.get(k)}
    if len(building) == len(BODY_KINDS):
        return _OFF
    hits = [h for h in res.hits if h.kind in BODY_KINDS and h.kind not in building]
    talk = _talk_issues(conn, [(h.meta or {}).get("sid") for h in hits if h.kind == textindex.KIND_TALK])
    nums = [w for w in (q or "").split() if tracker._FILTER_NUM.fullmatch(w)]   # 번호꼴 낱말은 층도 좁힌다 — 그 번호의 이슈만
    cards = _decision_cards(conn, [h.key for h in hits if h.kind == textindex.KIND_LOG])
    cand = []                                            # (이슈 번호, 갈래, 맞은 글, 경로) — 첫 맞음 차례
    for h in hits:
        meta = h.meta or {}
        if h.kind == textindex.KIND_ISSUE:
            iids, kind, href = [_issue_of_key(h.key)], "issue", None
        elif h.kind == textindex.KIND_TALK:
            iids, kind, href = talk.get(meta.get("sid"), []), "talk", "talk"
        elif h.kind == textindex.KIND_LOG:
            dec = "#m-dec-" in (h.href or "")
            iids, kind, href = [meta.get("iid")], ("decision" if dec or h.key in cards else "log"), ("talk" if dec else None)
        else:
            iids, kind, href = [meta.get("iid")], "report", None
        for i in iids:
            try:
                i = int(i)
            except (TypeError, ValueError):
                continue
            if ids is not None and i not in ids:
                continue
            if nums and not tracker.filter_match(" ".join(nums), "", [i], None):
                continue
            cand.append((i, kind, h.snip, href))
    info = {}
    if cand:
        for r in _in(conn, "SELECT id, title, state FROM issue_task WHERE id IN ({ids})", {c[0] for c in cand}):
            info[r["id"]] = r
    rows, seen = [], set()
    for i, kind, snip, href in cand:
        if i in seen or i not in info:
            continue
        seen.add(i)
        r = info[i]
        # `hide` 가 있어도 제목은 본다 — 팀으로 올려 봉한 옛 번호는 제목 층의 모집단(`tracker.title_rows`)에 없어 `hide` 에도 없다(이슈 #20645)
        if (hide is not None and i in hide) or tracker.filter_match(q, r["title"], [i], None, said=said.words_for([i])):
            continue                                     # 목록이나 내 글 층에 이미 선다
        rows.append(BodyRow(i, r["title"] or "", tracker.STATE_LABEL.get(r["state"], r["state"] or ""), kind,
                            _snip(snip), f"/issues/{i}/talk" if href == "talk" else f"/issues/{i}"))
    return Body(tuple(rows[:BODY_CAP]), bool(res.cut) or len(rows) > BODY_CAP, "ok")
