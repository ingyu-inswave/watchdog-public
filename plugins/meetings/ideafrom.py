"""이어 가는 통화가 무엇에 이어지나를 푼다(이슈 #20896 설계 4.6) — 통화를 걸 때 실을 글(`seed`)과 끝난 뒤 함께 정리할 것(`widen`)이 여기 하나를
쓴다. 이름(`ref`)은 녹음이나 통화의 rid, 정리한 주제의 uid 다. 통화하는 사이에 그 주제가 이슈가 되거나 다른 메모로 묶일 수 있어 정리할 때 처음부터 다시 푼다.

풀어도 아무것도 안 고친다. 앞의 것을 「묶어 정리함」으로 바꾸는 것은 새 글이 다 됐을 때의 `went.settle` 이다. 글은 로그와 예외 글에 싣지 않는다."""
import os
import re
import sqlite3
import time

import memos
import memounits
import thoughts
import thoughts_work
import tidy
import went

TEXT_MAX = 6000
GONE = "그 글이 지워졌거나 아직 글로 옮기지 않았다"
FILED = "이미 이슈가 됐다 — 그 이슈의 대화에서 전화한다"
ASIDE = "「일 아님」으로 둔 글이다 — 되돌린 뒤 건다"
STUCK = "그 글이 든 메모를 다시 쓰다 멈췄다 — 그 메모를 다시 정리한 뒤 건다"
TIDYING = "이어 갈 글을 정리하는 중이다 — 끝난 뒤에 다시 누른다"
BROKEN = "이음 기록을 읽지 못했다"
_SKIPPED = "\n…(길어서 가운데를 뺐다)…\n"


def _bare(text):
    """마크다운 표시를 걷은 글 — 통화 쪽이 그대로 보이고 통화 담당이 말로 읽는다."""
    return "\n".join(re.sub(r"^\s*(?:#{1,6}|[-*+]) +", "", re.sub(r"\*\*(.+?)\*\*|`([^`]+)`", lambda m: m[1] or m[2], ln)) for ln in text.splitlines())


class NotNow(tidy.NoTidy):
    """지금은 풀 수 없다. 기다렸다 다시 하면 된다 — 모르는 채로 정리하면 같은 생각이 두 벌로 남는다."""

    def __init__(self, say=TIDYING):
        super().__init__("busy", say)


class _Trail:
    """`ref` 에서 지금 서 있는 것까지 따라간 것. `stand` 는 합칠 것 {id: 글}, `filed` 는 이슈가 된 것 {이름: (제목, 글, 번호)} 이고 읽기만 한다."""

    def __init__(self, ref, view=None, states=None):
        self.view, self.states = thoughts_work.book() if view is None else view, states or thoughts_work.States()
        if self.view is None:
            raise NotNow(BROKEN)
        self.stand, self.filed, self.aside, self.stuck, self._seen = {}, {}, False, False, set()
        self.follow(ref)

    def follow(self, ref):
        if isinstance(ref, str) and ref not in self._seen:
            self._seen.add(ref)
            (self._rec if memounits.split_uid(ref) is None else self._topic)(ref)

    def _state(self, mid):
        """run·done·fail, 지운 메모면 빈 글. 폴더가 있는데 메타를 못 읽으면 정리 세션이 고쳐 쓰는 중일 수 있다(`thoughtclean._Look.state`)."""
        got = self.states.get(mid)
        return got["state"] if got else "run" if os.path.isdir(os.path.join(memos.MEMOS_DIR, mid)) else ""

    def _rec(self, rid):
        """정리된 녹음은 거기서 나온 주제들이다. 정리가 졌거나 메모를 지웠으면 원래 말이고, 그것이 이어 간 통화면 그 앞의 것도 함께다."""
        meta, text = thoughts.load_meta(rid), thoughts.read_text(rid)
        if meta is None or text is None:
            return
        states = {m["mid"]: self._state(m["mid"]) for m in meta["memos"]}
        if "run" in states.values():
            raise NotNow
        before = len(self.stand), len(self.filed), self.aside
        for mid in (m for m, state in states.items() if state == "done"):
            self._memo(mid, {rid})
        if (len(self.stand), len(self.filed), self.aside) != before:
            return
        if issues := self.view.issues_of(rid):
            self.filed[rid] = issues[-1]["title"], text.strip(), issues[-1]["id"]
            return
        if self.view.off(rid):          # 녹음째 「일 아님」으로 둔 것 — 주제와 같은 까닭으로 못 잇는다
            self.aside = True
            return
        self.follow(meta.get("from"))
        self.stand[rid] = text.strip()

    def _topic(self, uid):
        mid, got = memounits.split_uid(uid)[0], went.find(uid)
        if got is not None:
            return self._unit(*got, set(went.rids(got[1], got[2])))
        row = self.view.trail(uid)
        if row is not None:             # 글이 든 메모는 지웠어도 간 곳은 안다
            return self._gone(uid, row["title"], "", row, set(row.get("rids") or ()))
        state = self._state(mid)
        if state == "run":
            raise NotNow
        topics = [u for u in went.of_memo(mid) if u.kind != "todo"]
        if len(topics) == 1:            # 그 메모를 다시 써서 제목이 바뀌었다. 여럿이면 어느 것인지 모른다
            meta = memos.load_meta(mid)
            return self._unit(mid, meta, topics[0], set(went.rids(meta, topics[0])))
        self.stuck = self.stuck or state == "fail"

    def _unit(self, mid, meta, unit, rids):
        uid, gone, new = memounits.uid(mid, unit.key), self.view.of(mid, unit), self.view.waiting(mid, unit)
        if gone is not None:
            return self._gone(uid, unit.title, unit.body, {**gone, "issue": (gone["issue"] or {}).get("id")}, rids)
        if new and self._state(new) == "run":
            raise NotNow
        self.stand[uid] = "\n".join(filter(None, (unit.title, _bare(unit.body))))

    def _gone(self, uid, title, body, row, rids):
        if row["act"] == "issue":
            self.filed[uid] = title, _bare(body), row["issue"]
        elif row["act"] == "into":
            self._memo(row["into"], rids)
        else:
            self.aside = True

    def _memo(self, mid, rids):
        """메모에서 그 녹음들이 든 주제만. 할 일은 주제의 되풀이라 주제가 하나도 없을 때만 본다(`thoughtclean._Look.parts`)."""
        if mid in self._seen:
            return
        self._seen.add(mid)
        meta, units = memos.load_meta(mid), went.of_memo(mid)
        topics = [u for u in units if u.kind != "todo"] or units
        for unit in [u for u in topics if rids & set(went.rids(meta, u))] or topics:
            self._unit(mid, meta, unit, rids)
        if topics:
            return
        whole, state = self.view.whole(mid), self._state(mid)
        if whole:                       # 글이 오기 전에 메모째 이슈가 됐다
            self.filed[mid] = whole["title"], "", whole["id"]
        elif state == "run":
            raise NotNow
        elif not state:
            for new, part in ((self.view.mark(mid) or {}).get("into") or {}).items():
                if rids & set(part):
                    self._memo(new, rids)
        else:
            self.stuck = self.stuck or state == "fail"


def merge_ids(ref):
    """`ref` 를 이어 간 통화와 함께 정리할 것의 id(rid·uid). 이슈가 됐거나 지워진 것은 없고, 하나도 안 남았으면 빈 목록이다. 지금 정리하는
    중이면 `NotNow`."""
    return list(_Trail(ref).stand)


# ── 걸 때 ───────────────────────────────────────────────────────────────────


def _cut(text, room):
    """앞뒤를 남기고 가운데를 뺀다 — 통화는 끝에 정한 것이 있다. 낱말 사이에서만 자른다: 비밀값은 받는 쪽이 이 뒤에 거르니, 반 토막은 못 알아본다."""
    if len(text) <= room:
        return text
    half = (room - len(_SKIPPED)) // 2
    if half < 200:
        return ""
    return re.sub(r"\S*\Z", "", text[:half]).rstrip() + _SKIPPED + re.sub(r"\A\S*", "", text[-half:]).lstrip()


def _when(meta):
    near, far = thoughts_work.day(meta["at"], time.time())
    return f"{near or far} {thoughts_work.hm(meta['at'])} {'통화' if thoughts.is_call(meta) else '녹음'}"


def origin(ref):
    """이어 온 것을 말하는 한 줄과 그 주소 `(line, href)` — 지운 것은 주소가 없다."""
    got = memounits.split_uid(ref)
    if got is None:
        meta = thoughts.load_meta(ref)
        if meta is None:
            return "지운 통화" if thoughts.was_call(ref) else "지운 녹음", ""
        return _when(meta), f"/thoughts/call/{ref}" if thoughts.is_call(meta) else f"/thoughts#{ref}"
    mid, found = got[0], went.find(ref)
    meta = memos.load_meta(mid)
    if found is None:
        try:
            title = ((view := thoughts_work.book()) and view.trail(ref) or {}).get("title", "")
        except (sqlite3.Error, OSError):
            title = ""
    else:
        title = found[2].title
    return " · ".join(filter(None, ("정리한 글", title))), f"{memos.page_of(mid, meta)}#{ref}" if meta else ""


def _line(ref, got, rec):
    """이어 갈 것을 부르는 한 줄. 주제(`rec` 이 없다)는 묶여 갔으면 지금의 제목이다."""
    names = [t.split("\n", 1)[0] for t in got.stand.values()]
    if rec is not None or not names:
        return origin(ref)[0]
    return f"정리한 글 · {names[0]}" + (f" 외 {len(names) - 1}건" if len(names) > 1 else "")


def offer(ref, view, states):
    """화면이 「통화하기」를 세우나 — `seed(ref)` 가 `why` 없이 답할 것이면 그 `line`, 아니면 빈 글. 같은 길(`_Trail`)을 타되 화면이 이미 읽은
    `view`·`states` 를 함께 써 행마다 기록을 다시 안 읽고, 글을 자르는 일은 안 한다. `view` 가 None(기록을 못 읽었다)이면 늘 빈 글이다."""
    if view is None:
        return ""
    try:
        got = _Trail(ref, view, states)
        return _line(ref, got, thoughts.load_meta(ref)) if any(got.stand.values()) else ""
    except (NotNow, sqlite3.Error, OSError):
        return ""


def seed(ref):
    """이어 갈 글 `{"ref", "kind", "line", "text"}`, 못 이으면 `{"why": 한 줄}`. 계약은 `plugin_registry` 의 `idea_call` 에 있다."""
    if not isinstance(ref, str) or not (thoughts.ID_RE.fullmatch(ref) or memounits.split_uid(ref)):
        return {"why": GONE}
    try:
        got = _Trail(ref)
        rec = thoughts.load_meta(ref)
        line = _line(ref, got, rec)
    except NotNow as e:
        return {"why": e.message}
    except (sqlite3.Error, OSError):
        return {"why": BROKEN}
    text = "\n\n".join(filter(None, got.stand.values()))
    if not text:
        return {"why": FILED if got.filed else ASIDE if got.aside else STUCK if got.stuck else GONE}
    text = _cut(text, TEXT_MAX)
    for title, body, issue in got.filed.values():
        part = _cut(f"{title} — 이슈가 됨(#{issue})\n{body}".strip(), TEXT_MAX - len(text) - 2)
        text += f"\n\n{part}" if part else ""
    return {"ref": ref, "kind": "unit" if rec is None else "call" if thoughts.is_call(rec) else "rec", "line": line, "text": text}


# ── 정리할 때 ───────────────────────────────────────────────────────────────


def _from(rid):
    """그 통화가 이어 온 것의 이름, 아니면 빈 글."""
    meta = thoughts.load_meta(rid)
    return str(meta.get("from") or "") if meta is not None and thoughts.is_call(meta) else ""


def widen(ids):
    """`tidy.start` 의 `widen`. 이어 간 통화 하나만 골랐으면 이어 온 것을 더하고 그 통화를 `talk` 로 낸다. 사람이 그 전부를 손으로 골랐어도 같은 묶음이다.
    남은 것이 없거나 한 번에 정리할 만큼을 넘으면 그 통화만이다 — 안 그러면 영영 정리를 못 한다. 앞의 것은 제자리에 그대로 선다."""
    for rid in ids:
        ref = _from(rid)
        if not ref:
            continue
        try:
            stand = _Trail(ref).stand
        except NotNow:
            if len(ids) > 1:            # 사람이 고른 것은 고른 대로다
                continue
            raise
        whole = [*(i for i in stand if i != rid), rid]
        if len(whole) == 1:
            continue
        if len(ids) == 1:
            chars = sum(map(len, stand.values())) + len(thoughts.read_text(rid) or "")
            return (whole, rid) if len(whole) <= tidy.PICK_MAX and chars <= tidy.CHARS_MAX else (ids, "")
        if set(whole) == set(ids):
            return whole, rid
    return ids, ""


def start(ids, who, once, **more):
    """`tidy.start` — 고른 것에 이어 간 통화가 있으면 이어 온 것을 함께 푼다."""
    return tidy.start(ids, who, once, **more, **({"widen": widen} if any(map(_from, ids)) else {}))
