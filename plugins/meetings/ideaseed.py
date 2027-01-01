"""새 이슈 창이 정리한 글이나 받아쓴 글로 채우는 제공자 `issue_seed` 와 이슈가 온 곳(이슈 #20856,
`specs/2026-12-30-ideas-to-issue-20856-design.md` 4.2·4.3·4.4). 핵심은 이 모듈을 import 하지 않고 `plugin_registry.provider_method` 로
부른다. `ref` 의 꼴은 다섯이다 — 고른 주제의 uid 를 쉼표로 이은 것(정리한 글), 녹음 rid 가 든 것(uid 와 섞일 수 있다, 받아쓴 그대로),
`r-<mid>` 하나(그 메모의 재료를 받아쓴 그대로), `p-<pid>` 하나(찍은 사진의 글, 이슈 #20792), `b-<묶음>-<건>` 하나(살펴보던
이슈 글, `ideamake`, 이슈 #20897). 글은 주소에 싣지 않아 부를 때마다 지금 자료에서 다시 만들고, 로그와 예외 글에는
싣지 않는다."""
import contextlib
import re
import sys
import time

import memos
import memounits
import photos
import thoughts
import tidy
import tracker
import went

LIMIT = 50
MANY = f"한 번에 {LIMIT}건까지다 — 덜 고른다"
GONE = "고른 것 가운데 {n}건은 지웠거나 다시 써서 없다 — 고른 데서 빠지니 아이디어 화면에서 다시 누른다"
BROKEN = "아이디어의 이음 기록을 읽지 못했다 — 아무것도 만들지 않는다"
ASIDE = "「일 아님」이나 「묶어 정리함」으로 둔 것이 있다 — 되돌린 뒤 고른다"
BUNDLING = "묶어 정리하는 중인 것이 있다 — 끝난 뒤 고른다"
REWRITING = "고른 글이 든 메모를 다시 쓰는 중이거나 쓰다 멈췄다 — 그 메모가 다 된 뒤에 연다"
RAW_LINE = "받아쓴 글 그대로다. 잘못 들은 말이 있을 수 있다"
PHOTO_LINE = "찍은 사진에서 왔다"
PHOTO_GONE = "지운 사진이다"
_MEMO = "r-"        # `r-<mid>` — 그 메모의 재료. uid(`u-`)나 녹음 rid(16진)와 겹치지 않는다


def _view():
    conn = tracker.connect()
    try:
        return went.view(conn)
    finally:
        conn.close()


def _no(why, issue=None, **more):
    return {"why": why, "issue": issue, **more}


def _filed(iid, gone):
    return _no(f"이미 이슈 #{iid} 로 만든 것이 있다", iid, gone=gone)


def _settled():
    """다 써진 묶음을 먼저 「묶어 정리함」으로 적고 읽는다 — 안 그러면 끝난 묶음의 주제가 「묶는 중」이다."""
    went.settle()
    return _view()


def _memo_of(ref):
    """`r-<mid>` 의 mid, 다른 꼴이면 None."""
    return ref[len(_MEMO):] if ref.startswith(_MEMO) and "," not in ref else None


def _photo_of(ref):
    """`p-<pid>` 의 pid, 다른 꼴이면 None."""
    return ref[len(went.PHOTO):] if ref.startswith(went.PHOTO) and "," not in ref else None


def _batch_of(ref):
    """`b-<묶음>-<건>` 의 (묶음, 건), 다른 꼴이면 None."""
    got = re.fullmatch(r"b-([0-9]{8}-[0-9]{6}-[0-9a-f]{6})-([0-9]{1,3})", ref)
    return (got[1], int(got[2])) if got else None


def _fill_photo(pid):
    """사진 묶음의 글. 첫 줄이 이슈의 제목이 된다 — 글이 없으면 찍은 때와 장수다. 화이트보드 하나에서 일이 여럿 나오니 이미 담은 이슈가
    있어도 막지 않는다."""
    rec = photos.load(pid)
    if rec is None:
        return _no(PHOTO_GONE, gone=[went.PHOTO + pid])
    return {"text": photos.words_of(rec) or photos.title(rec), "line": PHOTO_LINE, "n": 1}


def _split(ref):
    """고른 것을 (전부, 주제 uid, 녹음 rid)로."""
    ids = list(dict.fromkeys(ref.split(",")))
    uids = [i for i in ids if memounits.split_uid(i) is not None]
    return ids, uids, [i for i in ids if i not in uids]


def _bundling(view, units, own=""):
    """주제 가운데 지지 않은 다른 메모(`own` 밖)가 묶는 중인 것이 있나."""
    news = {view.waiting(mid, unit) for mid, _meta, unit in units} - {"", own}
    states = (tidy.memo_state(new) for new in news)
    return any(s is not None and s["state"] != "fail" for s in states)


def _raw(recs, units):
    title, body = tidy.raw_doc(recs, units)
    return {"text": f"{_line1(title)}\n{body}".rstrip(), "line": RAW_LINE, "n": 1}


def _filed_raw(view, recs, own=""):
    """고른 녹음과 똑같은 녹음들로 쓴 이슈 글 메모가 이미 이슈가 됐으면 그 번호 — 창 둘에서 담아도 이슈가 둘 생기지 않는다. 메모
    `own` 은 빼고 본다."""
    picked = {meta["id"] for meta, _text in recs}
    for entry in recs[0][0]["memos"] if recs else ():       # 같은 녹음들의 메모면 첫 녹음에도 적혀 있다
        meta = memos.load_meta(entry["mid"]) if entry["mid"] != own else None
        if meta and meta.get("one") and set(meta.get("recs") or ()) == picked and (got := view.issues_of_memo(entry["mid"])):
            return got[-1]["id"]
    return None


def _fill_memo(mid):
    """`r-<mid>` — 쓰는 중이거나 못 쓴 메모를 받아쓴 그대로. 그새 다 써졌어도 막지 않는다."""
    ref = _MEMO + mid
    meta = memos.load_meta(mid)
    if meta is None:
        return _no(GONE.format(n=1), gone=[ref])
    try:
        view = _settled()
    except went.Broken:
        return _no(BROKEN)
    if (whole := view.whole(mid)) is not None:
        return _filed(whole["id"], [ref])
    own = [(mid, meta, u) for u in went.of_memo(mid) if u.kind != "todo"]       # 다 써지기 전에는 없다
    states = [view.of(mid, u) for _mid, _meta, u in own]
    if own and all(states):         # 남은 주제가 없다
        iid = next((s["issue"]["id"] for s in states if s["act"] == "issue"), None)
        return _no(ASIDE) if iid is None else _filed(iid, [ref])
    if _bundling(view, own, own=mid):
        return _no(BUNDLING)
    if tidy.rewriting(meta):        # 재료가 비기 전에 본다 — 「지웠다」가 아니다
        return _no(REWRITING)
    recs, units = tidy.memo_material(meta)
    if not (recs or units):
        return _no(GONE.format(n=1), gone=[ref])
    states = [s for m, _meta, u in units if (s := view.of(m, u)) is not None]
    for s in states:
        if s["act"] == "issue":
            iid = s["issue"]["id"]
            return _no(f"재료 가운데 이미 이슈 #{iid} 로 만든 것이 있다", iid, gone=[ref])
    # 녹음만의 메모는 그 녹음을 받아쓴 그대로 따로 담았을 수 있다. 제 이슈는 위에서 주제로 봤다 — 빈 주제가 있으면 연다
    if not meta.get("units") and (iid := _filed_raw(view, recs, own=mid)) is not None:
        return _filed(iid, [ref])
    mine = went.chain(mid, meta)
    if any(not (s["act"] == "into" and s["into"] in mine) for s in states):
        return _no(ASIDE)
    if _bundling(view, units, own=mid):
        return _no(BUNDLING)
    return _raw(recs, units)


def _made_memo(mid, iid):
    """메모째 담은 것. 진 메모는 받아쓴 글로 닫는다."""
    meta = memos.load_meta(mid)
    if meta is None:
        raise LookupError("못 적은 메모 1건")
    went.add([went.whole_row(mid, meta, iid)])
    try:
        tidy.close_filed(mid)
    except OSError as e:        # 이음은 적었다. 예외 글에는 경로와 글이 들 수 있다
        print(f"[meetings] 담은 메모를 못 닫았다 — {mid} ({type(e).__name__})", file=sys.stderr)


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


def text_of(iid):
    """이슈에 실제로 담긴 제목과 본문. 창은 오래 열려 있을 수 있고 사람이 고치므로, 무엇이 갔는지는 창에 준 글이 아니라 이것이 말한다."""
    with contextlib.closing(tracker.connect()) as conn:
        row = conn.execute("SELECT title, body FROM issue WHERE id=?", (tracker.forward_sealed(conn, iid),)).fetchone()
    return f"{row['title']}\n{row['body'] or ''}" if row else ""


def _row(found, iid, text):
    """주제의 이음 줄. 이슈에 간 것이 지금 글인지 모르면 `read` 가 빈 글이고, 그 녹음은 지우지 않는다."""
    mid, meta, unit = found
    row = went.row(mid, meta, unit, "issue", issue=iid)
    return row if went.surely_in(meta, unit, text) else {**row, "read": "", "sure": []}


class Door:
    @staticmethod
    def fill(ref):
        """채울 글 `{"text", "line", "n"}`, 못 채우면 `{"why", "issue"}`(`issue` 는 이미 간 번호다). `gone` 은 화면이
        고른 데서 뺄 것이다 — `issue` 가 있으면 이미 이슈가 된 것, 없으면 지웠거나 다시 써서 없는 것이다. 녹음은 그 녹음을 담은
        이슈가 있어도 막지 않는다(하나에서 일이 둘 나온다) — 똑같은 녹음들의 이슈 글이 이미 이슈가 된 것만 막는다."""
        if (mid := _memo_of(ref)) is not None:
            return _fill_memo(mid)
        if (pid := _photo_of(ref)) is not None:
            return _fill_photo(pid)
        if (one := _batch_of(ref)) is not None:
            import ideamake             # 저것이 이 모듈을 import 한다
            return ideamake.fill(ref, *one)
        ids, uids, rids = _split(ref)
        if len(ids) > LIMIT:
            return _no(MANY)
        try:
            view = _settled()
        except went.Broken:
            return _no(BROKEN)
        recs, found = tidy.material(rids, uids)
        have = {meta["id"] for meta, _text in recs}
        have |= {memounits.uid(mid, unit.key) for mid, _meta, unit in found}
        states = [(memounits.uid(f[0], f[2].key), view.of(f[0], f[2])) for f in found]
        filed = [(u, s["issue"]["id"]) for u, s in states if s and s["act"] == "issue"]
        if filed:
            return _filed(filed[0][1], [u for u, _iid in filed])
        lost = [i for i in ids if i not in have]
        if lost:
            return _no(GONE.format(n=len(lost)), gone=lost)
        if not uids and (iid := _filed_raw(view, recs)) is not None:       # 주제가 섞이면 다른 고르기다
            return _filed(iid, rids)
        if any(s for _u, s in states):
            return _no(ASIDE)
        if _bundling(view, found):
            return _no(BUNDLING)
        if recs:
            return _raw(recs, found)
        picked = _order(found)
        n = len(picked)
        return {"text": _text(view, picked), "n": n,
                "line": "정리한 것에서 왔다" if n == 1 else f"정리한 것 {n}건을 이슈 하나로"}

    @staticmethod
    def source(ref):
        """이슈와 한 거래로 적을 출처 칸 — 만든 뒤 이음을 적기 전에 죽어도 다시 찾는다. 살펴보던 건만 있다."""
        one = _batch_of(ref)
        if one is None:
            return ""
        import ideabatch                # 저것이 이 모듈을 import 한다
        return ideabatch.source(*one, window=True)

    @staticmethod
    def made(ref, iid):
        """이슈가 생긴 바로 뒤에 적는다. 녹음은 이때 다 써진 메모가 된다. 못 찾은 것이 있으면 찾은 것은 적고 올린다."""
        if (mid := _memo_of(ref)) is not None:
            return _made_memo(mid, int(iid))
        if (pid := _photo_of(ref)) is not None:
            if photos.load(pid) is None:
                raise LookupError("못 적은 사진 1건")
            went.add([{"rid": ref, "act": "issue", "issue": int(iid)}])
            return
        if (one := _batch_of(ref)) is not None:
            import ideamake
            return ideamake.made(*one, int(iid))
        ids, uids, rids = _split(ref)
        text = text_of(int(iid)) if uids else ""
        rows = [_row(found, int(iid), text) for found in filter(None, map(went.find, uids))]
        recs = tidy.material(rids, [])[0]
        missing = len(ids) - len(rows) - len(recs)
        new = failed = None
        if recs:
            try:
                new = tidy.raw_memo(recs)       # 지면 제가 만든 것은 치운다
            except Exception as e:  # noqa: BLE001 — 주제의 줄은 적고 올린다
                failed = e
        try:
            if new:
                rows.append(went.row(new, memos.load_meta(new), went.of_memo(new)[0], "issue", issue=int(iid), whole=[meta["id"] for meta, _text in recs]))
            if rows:
                went.add(rows)
        except BaseException:
            if new:
                tidy.drop_raw_memo(new, [meta["id"] for meta, _text in recs])
            raise
        if failed:
            raise failed
        if missing:
            raise LookupError(f"못 적은 것 {missing}건")

    @staticmethod
    def origin(iid):
        """그 이슈가 온 메모와 녹음, 사진 `[{"label", "href"}]`. 지운 것은 `href` 가 빈 글이다."""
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
            if (pid := _photo_of(rid)) is not None:
                rec = photos.load(pid)
                out.append({"label": photos.title(rec), "href": f"/photos/{pid}"} if rec else {"label": "지운 사진", "href": ""})
                continue
            meta = None
            with contextlib.suppress(OSError):
                meta = thoughts.load_meta(rid)
            if meta is None:
                out.append({"label": "지운 통화" if thoughts.was_call(rid) else "지운 녹음", "href": ""})
            else:
                stamp = time.strftime("%m-%d %H:%M", time.localtime(meta["at"]))
                out.append({"label": f"통화 {stamp}", "href": f"/thoughts/call/{rid}"} if thoughts.is_call(meta)
                           else {"label": f"녹음 {stamp}", "href": f"/thoughts?at={rid}#{rid}"})
        return out
