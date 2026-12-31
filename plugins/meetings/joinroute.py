"""나뉜 녹음 합치기의 라우트, 이어진 녹음 알림, 5분 일(이슈 #20811). 판정과 바꾸기는 `join`, 묶음은 `apprec` 가 든다.

5분 일(`sweep`)은 끝난 묶음의 열쇠를 콘솔에 넘기기만 한다 — 합치기와 정리 발사가 한 프로세스에 모인다(`reply._hand_over` 와 같은 길)."""
import contextlib
import http.client
import sys
import threading
import time

import apprec
import audiofind
import config
import defaults
import join
import join_page
import meetings
import notify
import tracker
import ui

LIST = "/meetings"
CARD = "/meetings#rec"          # 「폰에서 받은 녹음」
DEDUP = "meetjoin:"
HAND_S = 120                    # 콘솔이 소리를 재고 글을 이어 정리를 띄우고 답할 때까지
MEASURE_LATE_S = 60             # 콘솔이 길이를 재는 중일 수 있는 동안은 5분 일이 겹쳐 재지 않는다
_TELL = threading.Lock()        # 잇달아 닿은 녹음 둘이 같은 알림을 함께 보내지 않게


# ── 길이 재기와 알림 ───────────────────────────────────────────────────────

def arrived(rid):
    """다 받은 앱 녹음의 길이를 재 적고, 다른 녹음과 이어지면 한 번 알린다. 폰의 답과 따로 뒤에서 돈다 — 던지지 않는다. 알릴지를 끝까지
    본 것만 `told` 를 적는다 — 길이만 재고 끊긴 것은 5분 일이 다시 본다."""
    try:
        rec = apprec.load(rid)
        if rec is None or rec["kind"] == apprec.QUICK or rec["state"] == "receiving":
            return
        if "secs" not in rec:
            path = apprec.audio_path(rec)
            apprec.update(rid, secs=audiofind.seconds(path) if path else 0.0)
        _tell(rid)
        apprec.update(rid, told=True)
    except Exception as e:  # noqa: BLE001 — 예외 글에 녹음 이름이 섞일 수 있어 갈래만 적는다
        print(f"[joinroute] 이어진 녹음을 못 봄 {type(e).__name__}", file=sys.stderr)


def _tell(rid):
    """앞뒤 어느 쪽이 먼저 닿았든 같은 짝이면 알림은 하나다. 묶을 수 없는 짝(앱으로 오지 않은 회의록)은 알리지 않는다 — 카드에서 누를 것이 없다."""
    with _TELL, contextlib.closing(tracker.connect()) as conn:
        if not defaults.resolve_spec(conn, join.NOTIFY).value:
            return
        line = next((x for x in join.offers(days=7) if any(r["rid"] == rid and not r["mid"] for r in x)), None)
        if line is None:
            return
        i = next(i for i, r in enumerate(line) if r["rid"] == rid)
        a, b = line[max(i - 1, 0)], line[max(i, 1)]
        if not (a["rid"] and b["rid"]) or a["gid"] and a["gid"] == b["gid"]:
            return
        names = f"{line[0]['name']} · {line[1]['name']}" if len(line) == 2 else f"{line[0]['name']} 외 {len(line) - 1}"
        title, body = f"이어진 녹음 같다 — {names}", "하나로 받으면 회의록이 하나가 된다. 안 눌러도 된다"
        notify.emit_detail("other", title, body=body, url=config.OPS_SVC_BASE + CARD, about=title, gist=body, lane="result",
                           dedup=f"{DEDUP}{a['keys'][-1]}:{b['keys'][0]}")


# ── 화면과 단추 ────────────────────────────────────────────────────────────

def _many(form, name):
    return [v.strip() for v in form.get(name) or [] if v.strip()]


def _one(form, name):
    return (_many(form, name) or [""])[0]


def _order(form):
    return [m for m in _one(form, "order").split(",") if meetings.ID_RE.match(m)] or None


def _refused(title, why, code=409):
    """거절 화면. `title` 은 누른 일이 안 됐다는 말이다."""
    return code, ui.page("회의록", ui.alert(title, why), active=LIST), None


def page(path, q, token=""):
    """GET /meetings/join?m=…&m=…[&order=…][&at=…] — 고른 것이 모두 한 합친 회의록에 들어 있으면 그 회의록으로 간다."""
    mids = list(dict.fromkeys(_many(q, "m")))
    head = join_page.same(mids)
    if head:
        return 302, f"/meetings/{head}", "redirect"
    return (*join_page.confirm(mids, _order(q), token, at=_one(q, "at")), None)


def post_join(form, token):
    """POST /meetings/join — `m` 여럿, `order` 는 나뉜 회의록의 차례(쉼표)."""
    mids, order = _many(form, "m"), _order(form)
    try:
        return 302, "", f"/meetings/{join.make(mids, order)}#join"
    except join.Refused as e:
        return e.code, join_page.confirm(mids, order, token, e.why, _one(form, "at"), e.soon)[1], None


def post_undo(mid, form):
    return _turn(join.undo, mid, "되돌리지 않았다")


def post_redo(mid, form):
    return _turn(join.redo, mid, "다시 합치지 않았다")


def _turn(fn, mid, title):
    try:
        fn(mid)
    except join.Refused as e:
        return _refused(title, e.why, e.code)
    return 302, "", f"/meetings/{mid}"


def post_now(mid, form):
    """POST /meetings/<id>/now — 「지금 있는 것만으로 정리」. 끝난 묶음이면(그 사이에 다 됐다) 그 회의록으로 간다."""
    gid = join.group_of(mid)[0]
    try:
        if gid:
            join.settle(gid, force=True)
    except join.Refused as e:
        return _refused("정리하지 않았다", e.why, e.code)
    got = join.parent(mid) or mid           # 한도에 걸려 따로 정리했으면 누른 회의록에 남는다
    return 302, "", f"/meetings/{got}" + ("#join" if join.load(got) else "")


def post_apart(form):
    """POST /meetings/join/apart — `k` 여럿을 서로 다시 권하지 않는다(`off` 면 다시 권한다). 방금 둔 열쇠를 주소에 달아 그 화면만 되돌리기를
    세운다. 돌아갈 곳은 `at`(회의록)이나 낱말 `next=list` 로만 받는다 — 주소를 받으면 열린 되돌리기가 된다."""
    keys = list(dict.fromkeys(k for k in _many(form, "k") if apprec.AT_RE.fullmatch(k)))
    off, at = bool(_one(form, "off")), _one(form, "at")
    if len(keys) < 2:
        return _refused("따로 둔 것을 되돌리지 않았다" if off else "따로 두지 않았다", "따로 둘 녹음이 둘이 아니다", 400)
    join.keep_apart(keys, off=off)
    mark = "" if off else f"?apart={','.join(keys)}"
    if meetings.ID_RE.match(at):
        return 302, "", f"/meetings/{at}{mark}"
    return 302, "", LIST + mark + ("" if _one(form, "next") == "list" else "#rec")


def post_rec(form):
    """POST /meetings/join/rec — `r` 여럿을 하나로 받는다. `off` 면 그 녹음들의 묶음을 푼다."""
    rids, off = _many(form, "r"), bool(_one(form, "off"))
    try:
        if off:
            for gid in dict.fromkeys(apprec.open_group(apprec.load(rid) or {}) for rid in rids):
                if gid:
                    join.release(gid)
        else:
            join.receive(rids)
    except apprec.Refused as e:
        return _refused("하나로 받기를 되돌리지 않았다" if off else "하나로 받지 않았다", e.message, e.code)
    return 302, "", CARD


def post_settle(form):
    """POST /meetings/join/settle — 5분 일이 부른다. `g` 는 끝낼 묶음, `m` 은 묶음 없이 정리가 밀린 회의록이다. 끝낼 때인지는 여기서 다시 잰다."""
    if _one(form, "m"):
        join.pay(_one(form, "m"))
    return 200, {"ok": True, "mid": join.settle(_one(form, "g"))}


# ── 5분 일 ─────────────────────────────────────────────────────────────────

def _hand_over(**what):
    """못 닿으면 그대로 두고 다음 5분 일이 다시 부른다."""
    token, base = config.cli_token()
    if not token:
        return
    try:
        with config.cli_request("meeting-join", "/meetings/join/settle", data={"token": token, **what}, method="POST",
                                timeout=HAND_S, resolved=(token, base)) as r:
            r.read()
    except (OSError, http.client.HTTPException) as e:        # URLError·HTTPError 도 OSError 다
        print(f"[joinroute] 묶음을 관제소에 못 넘겼다: {type(e).__name__}", file=sys.stderr)


def sweep(now):
    """5분 일 — 끝났거나 때가 지난 묶음과 정리가 밀린 회의록을 콘솔에 넘기고, 콘솔이 다시 뜨느라 못 재거나 못 알린 녹음을 마저 본다.
    `now` 는 epoch 초."""
    for gid in join.due(now):
        _hand_over(g=gid)
    for mid in join.owing():
        _hand_over(m=mid)
    for rec in apprec.all_recs():
        if rec["state"] in ("queued", "text") and "told" not in rec and time.time() - rec["updated"] > MEASURE_LATE_S:
            arrived(rec["id"])
