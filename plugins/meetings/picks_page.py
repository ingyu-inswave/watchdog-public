"""회의록 한 건에서 할 일을 고르는 자리(이슈 #20788) — 화면의 정본은 `specs/2026-12-29-meeting-picks-20788-mockups/decisions.md`.

서버는 자리와 판 JSON(`picks.board`)만 싣고 줄과 단추는 `web/picks.js` 가 그린다. 같은 줄을 서버와 스크립트가 따로 그리면 고른 뒤의 글이
어긋난다. 트래커나 기록을 못 읽으면 이 자리만 접고 회의록 본문은 그대로 보인다."""
import contextlib
import json
import sys
import traceback

import meetings
import pickroute
import picks
import tracker
import ui

CSS = meetings._web("picks.css")
JS = meetings._web("picks.js")
ACTS = (("seen", "확인함으로", "check_circle", "seen"),)       # 폰 ＋ 의 「이 화면」 칸


def _board(mid, meta):
    """고르는 자리에 실을 판, 고를 것이 없으면 None. 정리 중에는 항목이 바뀌므로 고르지 않는다."""
    if meta.get("status") != "완료":
        return None
    with contextlib.closing(tracker.connect()) as conn:
        got = picks.board(mid, conn)
    return got if got["items"] or got["old"] or got["draft"] else None


def asks(got):
    """이 판에 내가 정할 것(내 몫과 담당 미정)이 하나라도 있나 — 고른 것까지 센다."""
    return bool(got) and any(it["g"] != "ot" for it in got["items"])


def left(got):
    """아직 할 것이 남았나 — 안 고른 것이나 안 쓴 회신 초안."""
    return any(it["g"] != "ot" and not it["act"] and not it["done"] or it["act"] == "reply" and not it["used"] for it in got["items"])


def unread():
    """못 읽은 자리 — 고르기만 쉰다."""
    return (f'<style>{CSS}</style><div class="mtp" data-mp-off><div id="pick" class="mtp-note bad" role="alert">{ui.icon("warning")}<div>'
            '<b>무엇을 골랐는지 읽지 못했다</b><p>고르기는 잠시 쉰다. 요약과 원문은 그대로 볼 수 있다.</p>'
            '<button type="button" class="btn sm ghost mtp-out" onclick="location.reload()">다시 읽기</button></div></div></div>')


def render(mid, meta, token):
    """`(머리의 상태, 판, 자리의 글)` — 상태가 없으면 부르는 쪽의 상태가 서고, 고를 것이 없으면 판은 None 이고 글이 비었다.
    무엇이 져도 여기서 끝낸다. 못 읽은 것을 빈 판으로 치면 다시 고르게 되어 이슈가 둘 생긴다."""
    try:
        st, got = pickroute.states([{**meta, "id": mid}]).get(mid), _board(mid, meta)
        return st, got, place(got, token) if got else ""
    except Exception:  # noqa: BLE001 — 기록 값의 꼴이 틀린 것까지. 회의록은 읽혀야 한다
        traceback.print_exc(file=sys.stderr)
        return None, None, unread()


def place(got, token):
    # JSON 은 script 안의 맨 글이라 항목의 글이 그것을 닫지 못하게 한다. `<!--` 도 script 의 끝을 못 알아보게 만든다
    data = json.dumps(got, ensure_ascii=False).replace("</", "<\\/").replace("<!--", "<\\u0021--")
    return (f'<style>{CSS}</style><div class="mtp" data-mp data-token="{ui.esc(token)}"><div id="pick" class="mtp-pick"></div>'
            '<section id="reply" class="card mtp-card mtp-reply" aria-label="회신 초안" hidden></section>'
            '<div class="mtp-dock" role="group" aria-label="고르기" hidden></div><p class="mtp-vh" role="status"></p></div>'
            f'<script type="application/json" id="mp-board">{data}</script><script>{JS}</script>')
