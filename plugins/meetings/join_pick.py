"""회의록 목록에서 골라 합치기(이슈 #20811) — 행마다의 고르는 재료, 고른 것 줄, 여는 단추와 칸.

고르는 일은 `web/join.js` 가 화면에서 하고 둘 이상이면 확인 화면(`join_page.confirm`)의 주소로 간다. 꼴은 `web/meetings.css` 「고르는 동안」이다.
글의 정본은 `specs/2026-12-29-merge-recordings-20811-mockups/decisions.md` 다. 고르기를 못 세워도 목록은 그대로 서야 하므로 `rows` 는 던지지 않는다."""
import json
import os
import time

import apprec
import join
import join_page
import meetings
import ui

NAME = "골라서 합치기"
ACT = (("join:pick", NAME, "join", "join-pick"),)       # 폰 ＋ 의 「이 화면」 칸 — 도구 줄의 단추를 대신 누른다(폰에는 그 단추가 안 보인다)


def link(mid):
    """이 회의록이 골라진 채 열리는 날짜순 목록 — 이어진 녹음은 날짜순에서 곁에 선다. 고른 것은 주소에 남기지 않는다(`web/join.js` 가 읽고 뗀다)."""
    return f"/meetings?sort=date#pick-{mid}"


def act(mid):
    """폰 회의록 한 건의 ＋ 칸. 「다른 회의록과 합치기」는 칸 이름의 여덟 자를 넘어 목록의 것과 같은 이름을 쓴다."""
    return (("join:pick", NAME, "join", link(mid)),)


def can(mid, meta):
    """이 회의록에서 고르기를 시작할 수 있나 — 저도 고를 수 있고 고를 다른 회의록이 있다. 판정은 목록의 것과 같다(`_why`).
    못 읽으면 길을 세우지 않는다."""
    return join_page._safe(lambda: _can(mid, meta), False)


def _can(mid, meta):
    held = _held()
    if _why(mid, meta, held):
        return False
    gone = {mid, *join.hidden()}
    for m in sorted(os.listdir(meetings.MEETINGS_DIR), reverse=True):
        other = None if m in gone else meetings.load_meta(m)
        if other and not _why(m, other, held):
            return True
    return False


def _held():
    """하나로 받기로 한 녹음의 `doc` — 이미 회의록이 됐어도 나머지를 기다리면 합칠 수 없다(`join._no_waiting`)."""
    return {r["doc"] for r in apprec.all_recs() if apprec.open_group(r)}


def _why(mid, meta, held):
    """못 고르는 까닭 — 고를 수 있으면 `""`."""
    if f"meetings/{mid}" in held or meta.get("wait") is True:
        return "나머지를 기다리는 중이라 못 고른다"
    return "" if _has_text(mid) else "원문이 아직 없어 못 고른다"


def _has_text(mid):
    try:
        return os.path.getsize(os.path.join(meetings.MEETINGS_DIR, mid, "raw.txt")) > 0
    except OSError:
        return False


def when(at, known, length, now=None):
    """고르는 동안 꼬리에 서는 시작과 길이 — 「3분 전」으로는 어느 녹음이 이어졌는지 못 가른다."""
    now = time.time() if now is None else now
    days = {time.localtime(now - n * 86400)[:3]: word for n, word in ((1, "어제"), (0, "오늘"))}
    start = "시작 시각을 모른다"
    if known:
        start = f"{days.get(time.localtime(at)[:3]) or time.strftime('%m-%d', time.localtime(at))} {time.strftime('%H:%M', time.localtime(at))}"
    return f"{start} · {join_page._dur(length) if length else '길이 모름'}"


def rows(items):
    """`{회의록: (행에 다는 속성, 못 고르는 까닭, 시작과 길이)}` — 고를 둘이 없거나 못 읽으면 비고, 그때는 고르는 단추도 안 선다.

    재료는 `{no, at, len, n}` 과 시작을 알면 `s`·`e`(시작과 끝, `MM-DD HH:MM`), 합친 회의록이면 `j` 다. 시각은 관제소의 것으로 적어 보낸다 —
    다른 시간대의 브라우저에서도 확인 화면과 같은 글이 선다."""
    return join_page._safe(lambda: _rows(items), {}) if len(items) > 1 else {}


def _rows(items):
    held = _held()
    out = {}
    for m in items:
        mid = m["id"]
        at, known = join.start_of(mid, m)
        length = join._read_length(mid, m)
        why = _why(mid, m, held)
        data = ""
        if not why:
            rec = join.load(mid) if m.get("source") == join.SOURCE else None
            it = {"no": join_page._no(mid, m), "at": int(at), "len": length, "n": len(rec["parts"]) if rec else 1, **({"j": 1} if rec else {})}
            if known:
                it.update(s=join_page._clock(at, True), e=join_page._clock(at + length, True))
            data = f" data-jp='{ui.esc(json.dumps(it, ensure_ascii=False))}'"
        out[mid] = (f' data-mid="{ui.esc(mid)}"{data}', why, when(at, known, length))
    return out


def button():
    """도구 줄의 글 단추 — 폰에서는 안 보이고 ＋ 칸이 대신 누른다."""
    return (f'<button type="button" class="btn sm jp-btn" data-jp-do="mode" data-pact="join-pick" aria-pressed="false"{ui.tip(NAME + " — 행에서 Space")}>'
            f"{NAME}</button>")


def bar():
    """고른 것 줄 — 고르는 동안에만 선다. 「N건 합치기」는 링크라 폰 껍데기의 화면 넘김과 새 창으로 열기가 그대로 된다."""
    return (f'<div class="jp-bar" data-jp-bar hidden role="region" aria-label="합칠 회의록" data-max="{join.MAX_PARTS}" data-secs="{join.MAX_SECS}">'
            '<button type="button" class="btn sm jp-stop" data-jp-do="stop">그만</button>'
            '<div class="jp-w" aria-live="polite"><b></b><span></span></div>'
            '<a class="btn jp-go" data-jp-go role="link" aria-disabled="true">합치기</a></div>')
