"""이슈가 된 녹음 가운데 지울 것을 고르는 잣대(이슈 #20897, `specs/2027-01-01-ideas-batch-20897-design.md` 4.6).

여기서 잘못 고르면 이슈가 안 된 소리가 지워지고 되살릴 길이 없다. 그래서 그 녹음의 이슈라고 확실하고, 그 녹음에서 나온 주제가
모두 갈 곳이 정해진 것만 고른다. 모르겠으면 남긴다. 어디로 갔나는 `went` 가 말한다."""
import contextlib
import dataclasses
import os
import sqlite3
import time

import apprec
import memos
import memounits
import recdoor
import thoughts
import tracker
import went


def _born(mid):
    """메모를 만든 때(초) — 번호가 시각으로 시작한다."""
    try:
        return int(time.mktime(time.strptime(mid[:15], "%Y%m%d-%H%M%S")))
    except (ValueError, OverflowError):
        return 0


@dataclasses.dataclass(frozen=True)
class Pile:
    """`ids` 는 지울 녹음(새것부터), 나머지는 이슈가 있는데 남긴 녹음의 수를 까닭마다 센 것이다."""
    ids: list
    left: int           # 갈 곳이 안 정해진 주제가 남았다
    busy: int           # 도는 정리에 들었다
    unsure: int         # 이슈가 그 녹음의 것인지, 지운 메모에 무엇이 남았는지 모른다

    @property
    def kept(self):
        return self.left + self.busy + self.unsure


class _Look:
    """한 번 재는 동안 읽는 것 — 메모마다 한 번만 맞춰 본다."""

    def __init__(self, view, states):
        self.view, self.states, self.read, self.mids = view, states, {}, {}

    def state(self, mid):
        """run·done·fail, 지운 메모면 빈 글. 폴더는 있는데 메타를 못 읽으면 정리 세션이 고쳐 쓰는 중일 수 있어 도는 것으로 본다."""
        got = self.states.get(mid)
        if got:
            return got["state"]
        return "run" if os.path.isdir(os.path.join(memos.MEMOS_DIR, mid)) else ""

    def memo(self, mid):
        """(메타, {key: (단위, 확실한 녹음, 못 가른 것이 남았나)}). 지운 메모면 (None, {}). 안 끝난 메모는 앞서 쓴 글의 단위다 — 그 자리에서
        다시 정리하다 지면 글은 그대로 있는데 화면에는 안 선다. 제목 줄뿐인 글은 아직 쓴 것이 아니다."""
        if mid not in self.read:
            meta, units = memos.load_meta(mid), went.of_memo(mid)
            if meta and meta.get("status") != "완료":
                units = [u for u in memounits.read(memos.read_text(mid, "notes.md") or "", "") if u.body or u.kind != "all"]
            self.read[mid] = meta, {u.key: (u, *pin) for u, pin in zip(units, went.pins(mid, meta, units))} if meta and units else {}
        return self.read[mid]

    def parts(self, mid, rid):
        """메모의 단위 가운데 이 녹음의 것일 수 있는 것. 할 일은 주제의 되풀이라 주제가 하나도 없을 때만 본다."""
        meta, units = self.memo(mid)
        topics = [x for x in units.values() if x[0].kind != "todo"] or list(units.values())
        apart = rid not in ((meta or {}).get("thoughts") or ())         # 주제를 따라온 메모에는 안 적혔을 수 있다
        return [unit for unit, sure, vague in topics if rid in sure or vague or apart]

    def aside(self, mid, rid):
        """남아 있는 메모에 기계가 「일 아님」으로 둔 이 녹음의 것이 있나. 못 짝지은 절이고 그 말은 받아쓴 글로 선 건에 있다(`ideabatch._adopt`) — 그 건은
        아직 이슈가 아니거나 사람이 뺐을 수 있다. 녹음이 통째로 갈 곳을 찾았을 때만(`spoken`) 정해진 것이다."""
        return not self.view.whole(mid) and any(self.view.auto(mid, unit, self.memo(mid)[0] or {}) for unit in self.parts(mid, rid))

    def spoken(self, rid):
        """녹음의 글이 통째로 이슈가 됐거나 사람이 「일 아님」으로 두었나. 통째로 정리한 다른 메모에서 나온 것이 다 정해졌어도 그렇다."""
        return self.view.all_in(rid) or any(self.full(mid, rid) for mid in {*self.mids.get(rid, ()), *self.view.past(rid)})

    def alive(self, mid, rid):
        """남아 있는 메모에서 (갈 곳이 안 정해진 것이 남았나, 이 녹음의 것일 수 있는 주제를 넘겨받은 새 메모들). 기계가 둔 것은 `aside` 가 본다."""
        view, left, to = self.view, False, []
        if view.whole(mid):
            return False, to
        if not self.memo(mid)[1]:       # 다 됐는데 글을 못 읽으면 무엇이 남았는지 모른다. 글을 못 쓰고 진 것은 남긴 것이 없다
            return self.state(mid) == "done", to
        for unit in self.parts(mid, rid):
            new, gone = view.waiting(mid, unit), view.of(mid, unit)
            if new and self.state(new) in ("run", "done"):
                to.append(new)
            elif gone is None or view.changed(mid, unit):       # 간 뒤에 글이 달라졌으면 지금 글은 아무 데도 안 갔다
                left = True
            elif gone["act"] == "into":
                to.append(gone["into"])
        return left, to

    def buried(self, mid, rid, via):
        """지운 메모에서 (`left`·`unsure`·빈 글, 넘겨받은 새 메모들). `via` 면 다른 메모의 주제가 이리로 넘어왔다."""
        view, mark = self.view, self.view.mark(mid)
        if view.whole(mid) or self.redone(rid, view.past(rid).get(mid) or _born(mid)):
            return "", []
        if mark is None:
            return "left" if view.unmade(mid, rid) else "unsure", []
        left = rid in mark["left"] and (via or rid not in mark["back"])
        if via:                         # 글이 안 된 채 지웠거나, 여기 안 적힌 녹음이라 누구 것이 남았는지 모른다
            left = left or not mark["done"] or bool(mark["left"]) and rid not in mark["rids"]
        auto = mark.get("auto", ())
        left = left or bool(rid in auto or via and auto and rid not in mark["rids"]) and not self.spoken(rid)
        return "left" if left or view.unmade(mid, rid) else "", [new for new, part in mark["into"].items() if rid in part]

    def full(self, mid, rid):
        """메모가 이 녹음의 글을 통째로 정리했고, 거기서 나온 것이 다 갈 곳을 찾았나."""
        meta, units = self.memo(mid)
        if meta is None:
            mark = self.view.mark(mid)
            return bool(mark) and rid in mark["full"] and not self.view.unmade(mid, rid)
        if self.aside(mid, rid):
            return False
        if self.state(mid) != "done" or rid not in meta.get("recs", () if meta.get("units") else meta.get("thoughts") or ()):
            return False
        return bool(self.view.whole(mid)) or not self.alive(mid, rid)[0] and any(rid in sure for _unit, sure, _vague in units.values())

    def redone(self, rid, at):
        """`at` 뒤에 그 녹음을 처음부터 다시 정리해 다 보냈나 — 그러면 그때 지운 메모에 남았던 것도 거기서 갈 곳을 찾았다."""
        return any(_born(mid) > at and self.full(mid, rid) for mid in {*self.mids.get(rid, ()), *self.view.past(rid)})

    def standing(self, item):
        """`busy` 도는 정리에 들었다, `left` 갈 곳이 안 정해진 것이 남았다, `unsure` 지운 메모에 무엇이 남았는지 모른다, 빈 글이면 다 정해졌다."""
        rid, said = item["id"], set()
        self.mids[rid] = mids = [m["mid"] for m in item["memos"]]
        queue = [(mid, False) for mid in dict.fromkeys([*mids, *(m for m in self.view.past(rid) if not self.state(m))])]
        for mid, via in queue:          # 주제를 넘겨받은 메모를 뒤에 더하며 돈다
            state = self.state(mid)
            if state == "run":
                return "busy"
            if state:
                left, to = self.alive(mid, rid)
                left = left or self.aside(mid, rid) and not self.spoken(rid)
                # 다시 쓰다 진 묶음의 주제는 앞 메모에서 안 보인다 — 그 메모에만 서 있다
                why = "left" if left or via and state == "fail" and not self.view.whole(mid) else ""
            else:
                why, to = self.buried(mid, rid, via)
            said.add(why)
            queue += [(new, True) for new in to if (new, True) not in queue]
        return next((why for why in ("left", "unsure") if why in said), "")

    def certain(self, row, rid):
        """이슈 줄이 그 녹음을 확실히 가리키나. `sure` 를 적기 전의 줄은 메모로 다시 재고, 메모가 없으면 가를 것이 없던 줄만 친다."""
        if "rid" in row:
            return True
        if "sure" in row:
            return rid in row["sure"]
        meta, units = self.memo(row["mid"])
        if meta and row["key"] == went.WHOLE:
            return rid in went.held(meta)
        if row["key"] in units:
            return rid in units[row["key"]][1]
        return (row["key"] == went.WHOLE or len(row["rids"]) == 1) and not self.view.bundled(row["mid"])


def pile(view, states, issues=None) -> Pile:
    """이슈가 있는 녹음마다 지울 것인지, 아니면 왜 남기는지 처음 걸리는 것 하나로 센다. `issues` 를 주면 그 이슈들의 녹음만 본다.
    통화가 남긴 것은 집지도 세지도 않는다 — 단추가 「녹음」이라 적어서, 함께 지우면 오간 말이 지워지는 줄 모른다. 통화는 그 행에서 지운다."""
    look, ids, kept = _Look(view, states), [], {"left": 0, "busy": 0, "unsure": 0}
    for item in thoughts.all_items():
        rid = item["id"]
        if thoughts.is_call(item):
            continue
        made = {i["id"] for i in view.issues_of(rid)}
        if not made or issues is not None and not made & set(issues):
            continue
        why = look.standing(item)
        if not why and not any(look.certain(r, rid) for r in view.rows_of(rid)):
            why = "unsure"
        if why:
            kept[why] += 1
        else:
            ids.append(rid)
    return Pile(ids, **kept)


def recorded(rid):
    """글이 된 녹음이거나 아직 글이 아닌 바로 녹음인가."""
    with contextlib.suppress(OSError):
        if thoughts.load_meta(rid) is not None:
            return True
    rec = apprec.load(rid)
    return rec is not None and rec["kind"] == apprec.QUICK


def wipe(rids, held=frozenset) -> tuple[list, list]:
    """`rids` 의 글과 소리를 지우고 (지운 것과 이미 없는 것, 남긴 것)을 준다. 부르는 쪽이 무엇을 보고 골랐든 여기서 `pile` 로 다시 재고 거기 안 든
    것은 남긴다. 재기부터 지우기까지 재료 잠금을 쥔다 — 그 사이 다시 정리하거나 고른 녹음은 지워지지 않는다. `held()` 는 잠금 안에서 부르고, 거기 든
    녹음도 남긴다. 이음 기록을 못 읽으면 `went.Broken` 이고 아무것도 안 지운다."""
    import thoughts_work                # 지우는 `memos` 를 저것이 import 한다
    done, left, inbox = [], [], recdoor.inbox_dir()
    try:
        conn = tracker.connect()
    except sqlite3.Error as e:
        raise went.Broken("이음 기록을 읽지 못했다") from e
    with contextlib.closing(conn), thoughts.material_lock():
        view = thoughts_work.book()
        if view is None:
            raise went.Broken("이음 기록을 읽지 못했다")
        may = set(pile(view, thoughts_work.States()).ids) - set(held())
        for rid in rids:
            try:
                gone = rid in may and _delete(conn, rid, [i["id"] for i in view.issues_of(rid)], inbox)
                (done if gone or not recorded(rid) else left).append(rid)
            except (OSError, sqlite3.Error):
                left.append(rid)
    return done, left


def _delete(conn, rid, issues, inbox):
    """그 녹음의 이슈가 모두 그대로 있을 때만 지우고, 지웠으면 True. 보고 지우는 사이 이슈를 못 지우게 DB 의 쓰기 잠금을 쥔다 — 이슈를 지우면 그 말은
    소리에만 남는다."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        if any(conn.execute("SELECT 1 FROM issue WHERE id=?", (i,)).fetchone() is None for i in issues):
            return False
        thoughts.delete(rid, inbox)
        return True
    finally:
        conn.rollback()


def bury(mid):
    """메모를 지우기 바로 앞에서 무엇이 남았는지를 적는다(`went.bury`) — 지운 뒤에는 글이 없어 알 길이 없다. 못 적으면 그 메모의 녹음은
    `unsure` 로 남는다."""
    import thoughts_work                # 지우는 `memos` 를 저것이 import 한다
    meta = memos.load_meta(mid) or {}
    rids = list(dict.fromkeys(meta.get("thoughts") or ()))
    view = thoughts_work.book() if rids else None
    if view is None:
        return
    look = _Look(view, thoughts_work.States())
    done = look.state(mid) == "done" or bool(view.whole(mid))
    left, into = [], {}
    # 시각을 다 못 맞춘 주제는 여기 안 적힌 녹음의 것일 수 있다 — 그런 녹음은 앞 메모에서 `into` 로 따라온다
    for rid in rids:
        held, to = look.alive(mid, rid)
        if held:
            left.append(rid)
        for new in to:
            into.setdefault(new, []).append(rid)
    before = [meta["redo_of"]] if meta.get("redo_of") else [s[0] for s in map(memounits.split_uid, meta.get("units") or ()) if s]
    srcs = [memos.load_meta(src) or view.mark(src) for src in before]
    # 하나라도 모르면(표시 없이 지웠다) 되돌아간 것을 그 메모가 말해 주지 못한다
    knows = {rid for src in srcs for rid in src.get("thoughts") or src.get("rids") or ()} if all(srcs) else set()
    fresh = () if meta.get("redo_of") else meta.get("recs") or ()       # 바로 고른 녹음의 글은 앞 메모에 없다
    went.bury(mid, {"at": int(time.time()), "done": done, "rids": rids, "left": left,
                    "back": [r for r in left if r in knows and r not in fresh], "full": [r for r in rids if look.full(mid, r)], "into": into,
                    "auto": [r for r in rids if look.aside(mid, r)]})
