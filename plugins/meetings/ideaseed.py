"""새 이슈 창이 정리한 글로 채우는 제공자 `issue_seed` 와 이슈가 온 곳(이슈 #20856, `specs/2026-12-30-ideas-to-issue-20856-design.md`
4.2·4.3). 핵심은 이 모듈을 import 하지 않고 `plugin_registry.provider_method` 로 부른다. `ref` 는 고른 주제의 uid 를 쉼표로 이은
글이다. 글은 주소에 싣지 않아 부를 때마다 지금 메모에서 다시 만들고, 로그와 예외 글에는 싣지 않는다."""
import contextlib
import time

import memos
import thoughts
import tracker
import went

LIMIT = 50
MANY = f"한 번에 {LIMIT}건까지다 — 덜 고른다"
GONE = "고른 것 가운데 {n}건은 지웠거나 다시 써서 없다 — 고른 데서 빠지니 아이디어 화면에서 다시 누른다"
BROKEN = "아이디어의 이음 기록을 읽지 못했다 — 아무것도 만들지 않는다"
ASIDE = "「일 아님」이나 「묶어 정리함」으로 둔 것이 있다 — 되돌린 뒤 고른다"


def _view():
    conn = tracker.connect()
    try:
        return went.view(conn)
    finally:
        conn.close()


def _no(why, issue=None, **more):
    return {"why": why, "issue": issue, **more}


def _order(found):
    """메모의 새것부터(번호가 시각으로 시작한다), 메모 안에서는 글의 차례."""
    found = sorted(found, key=lambda f: went.of_memo(f[0]).index(f[2]))
    return sorted(found, key=lambda f: f[0], reverse=True)


def _line1(text):
    """제목 한 줄 — 줄바꿈이 섞이면 뒤가 본문으로 새어, 본문에 안 싣는 메모 제목이 담긴다."""
    return " ".join(text.split())


def _title(view, picked, topics, first):
    """한 메모의 남은 주제(할 일 빼고)를 다 골랐으면 메모 제목, 아니면 「<첫 주제> 외 n건」."""
    mid, meta, _unit = picked[0]
    if topics and all(f[0] == mid for f in picked):
        rest = {u.key for u in went.of_memo(mid) if u.kind != "todo" and view.of(mid, u) is None}
        if rest <= {u.key for u in topics} and (name := _line1(went._memo_title(mid, meta))):
            return name
    return f"{first.title} 외 {len(picked) - 1}건"


def _text(view, picked):
    units = [f[2] for f in picked]
    if len(units) == 1:
        return f"{_line1(units[0].title)}\n{units[0].body}".rstrip()
    topics = [u for u in units if u.kind != "todo"]
    todos = [u for u in units if u.kind == "todo"]
    # 절 없는 메모(kind "all")도 제목을 머리로 세운다 — 그 단위의 주제 제목이고 사람이 창에서 보고 담는다
    blocks = [f"## {u.title}\n{u.body}".rstrip() for u in topics]
    if todos:
        blocks.append("\n".join(f"- {u.title}" for u in todos))
    return _title(view, picked, topics, (topics or todos)[0]) + "\n" + "\n\n".join(blocks)


class Door:
    @staticmethod
    def fill(ref):
        """채울 글 `{"text", "line", "n"}`, 못 채우면 `{"why", "issue"}`(`issue` 는 이미 간 번호다). `gone` 은 화면이
        고른 데서 뺄 uid 다 — `issue` 가 있으면 이미 이슈가 된 것, 없으면 지웠거나 다시 써서 없는 것이다."""
        uids = list(dict.fromkeys(ref.split(",")))
        if len(uids) > LIMIT:
            return _no(MANY)
        try:
            view = _view()
        except went.Broken:
            return _no(BROKEN)
        found = [went.find(u) for u in uids]
        states = [f and view.of(f[0], f[2]) for f in found]
        filed = [(u, s["issue"]["id"]) for u, s in zip(uids, states) if s and s["act"] == "issue"]
        if filed:
            return _no(f"이미 이슈 #{filed[0][1]} 로 만든 것이 있다", filed[0][1], gone=[u for u, _iid in filed])
        lost = [u for u, f in zip(uids, found) if not f]
        if lost:
            return _no(GONE.format(n=len(lost)), gone=lost)
        if any(states):
            return _no(ASIDE)
        picked = _order(found)
        n = len(picked)
        return {"text": _text(view, picked), "n": n,
                "line": "정리한 것에서 왔다" if n == 1 else f"정리한 것 {n}건을 이슈 하나로"}

    @staticmethod
    def made(ref, iid):
        """이슈가 생긴 바로 뒤에 적는다. 못 찾은 주제가 있으면 찾은 것은 적고 올린다."""
        uids = list(dict.fromkeys(ref.split(",")))
        rows = [went.row(mid, meta, unit, "issue", issue=int(iid)) for mid, meta, unit in filter(None, map(went.find, uids))]
        if rows:
            went.add(rows)
        if len(rows) < len(uids):
            raise LookupError(f"못 적은 주제 {len(uids) - len(rows)}건")

    @staticmethod
    def origin(iid):
        """그 이슈가 온 메모와 녹음 `[{"label", "href"}]`. 지운 것은 `href` 가 빈 글이다."""
        rows = _view().from_issue(iid)
        notes, recs = {}, {}
        for r in rows:
            if r.get("mid"):
                notes.setdefault(r["mid"], r.get("memo", ""))
            recs.update(dict.fromkeys([r["rid"]] if "rid" in r else r.get("rids", ())))
        out = []
        for mid, kept in notes.items():
            meta = memos.load_meta(mid)
            if meta is None:
                out.append({"label": kept or "지운 메모", "href": ""})
            else:
                out.append({"label": went._memo_title(mid, meta) or kept or "메모", "href": f"/memos/{mid}"})
        for rid in recs:
            meta = None
            with contextlib.suppress(OSError):
                meta = thoughts.load_meta(rid)
            if meta is None:
                out.append({"label": "지운 녹음", "href": ""})
            else:
                stamp = time.strftime("%m-%d %H:%M", time.localtime(meta["at"]))
                out.append({"label": f"녹음 {stamp}", "href": f"/thoughts?at={rid}#{rid}"})
        return out
