"""겹친 층 Esc 와 닫은 뒤 포커스(이슈 #20292 나1·나2) — 정본 `docs/dev-standards.md` 1절.

위 층의 Esc 가 아래 층까지 닫거나 셸의 Esc 를 뺏은 일이 8이슈, 상자·판을 닫으면 포커스가 사라진 일이 약 10이슈였다
(`specs/2026-12-11-20292-missed.md`). 화면 스크립트의 화면 전체 keydown 처리기(창·문서에 단 것 — `tests/keyscan.py`,
키 표 대조 시험과 같은 정의)를 훑어 둘을 잰다.

- L1 — 처리기 몸의 `'Escape'` 비교마다 그 비교가 고르는 갈래(`keyscan.branches` — `if` 조건과 몸, `!== 'Escape' … return` 꼴이면
  같은 묶음 끝까지)와 그 갈래까지 지나는 글에 `takeEsc`(`web/kbdbase.js` 의 `_kb0.takeEsc` — 앞 층이 받았으면 비키고 받으면 막는다)가
  있거나, `defaultPrevented`(앞 층이 받았나)와 `preventDefault`(받았다고 알린다)가 둘 다 있어야 한다. `preventDefault` 는 갈래가 부르는
  함수 한 겹 안이나, 갈래가 세운 표지(`done = …`)를 뒤에서 `if (done)` 으로 받아 막는 꼴도 된다. 한 번에 층 하나만 닫힌다.
- L2 — 그 갈래(와 갈래가 부르는 함수 세 겹)가 `giveBack`(`_kb0.giveBack` — 연 자리로 포커스를 돌린다)·`.focus(`·`focusKey`(다시 그린 뒤
  포커스 자리)·화면 옮기기(`location.href =`·`assign`·`replace`)를 부른다(닫은 뒤 포커스를 어디로 돌리는지 적는다).
- 키 층(`web/keys.js`)과 키 바탕(`web/kbdbase.js`) 자신은 L1 만 잰다.

층이 아니라 Esc 를 받아 다른 일을 하는 곳만 `EXEMPT`(파일 통째)·`EXEMPT_BRANCH`(갈래 하나, 갈래 글 조각으로 찾는다)에 까닭과 함께
둔다. 알려진 틈은 `KNOWN_GAPS` 에 맡은 이슈와 함께 둔다. 까닭이 없거나 더는 맞는 갈래가 없는 항목은 빨강이다.
"""
import re

import keyscan

ROOT = keyscan.ROOT
L1_ONLY = {keyscan.KEY_LAYER, "web/kbdbase.js"}

# {파일: 까닭} — 층이 아니라 Esc 로 다른 일을 하는 처리기. 비면 좋다.
EXEMPT = {
    "web/tip.js": "풍선(툴팁)은 층이 아니라 초점에 딸린 표시다 — 닫아도 포커스는 그 단추에 그대로고, 일부러 막지 않고 `wdTipClosed`"
                  " 표지만 단다(막으면 그 단추의 행 돌아가기·판 닫기 Esc 까지 멈춘다)",
    "plugins/google/web/caldrag.js": "Esc 는 층이 아니라 일정 끌기 취소다 — 포커스를 옮기지 않는 끌기라 돌릴 포커스가 없고, 막지 않는다",
    "web/annot.js": "Esc 는 겹친 층이 아니라 코드 줄 사이에 편 diff 조각을 접는다(L1 은 지킨다) — 코드 화면의 포커스 자리는 body"
                    "(가상 커서 `.fcur`)이고 커서는 `blame.js` close 가 소유 줄로 옮긴다",
}

# {(파일, 갈래 글 조각): 까닭} — L2 만 뺀다(L1 은 지킨다)
EXEMPT_BRANCH = {
    ("plugins/meetings/web/ideacall.js", "!K.takeEsc(e)"): "층을 닫지 않는다 — 통화의 대답을 멈춘다(#20896). 초점은 누른 자리에 그대로 있다",
    ("plugins/meetings/web/join.js", "a.click()"): "층을 닫지 않는다 — 합치기 확인 화면의 「그만」 링크를 눌러 온 화면으로 떠난다(#20811). 떠나는 문서라 돌릴"
                                                   " 포커스가 없다",
    ("plan.py", "g.pid===null){"): "층이 아니라 간트 마감 ○ 를 키로 옮기던 것의 취소다(이슈 #20799) — 초점은 그 ○ 에 그대로 있다",
    ("web/blob.js", "f.blur()"): "코드 화면 찾기 칸의 Esc — 찾기 칸을 비우고 나와 가상 커서(`setCaret`)로 돌아간다. 코드 화면의 포커스 자리는"
                                 " body 다(`web/annot.js` 와 같다)",
    ("web/blob.js", "s2.isCollapsed"): "층을 닫지 않는다 — 고른 글자 범위만 풀고 커서는 그 자리다",
    ("web/minedrag.js", "quit = {pid"): "층이 아니라 「내가 할 일」 행 끌기 취소다(#20152) — 끌기가 포커스를 옮기지 않아 돌릴 포커스가 없다"
                                       "(`plugins/google/web/caldrag.js` 와 같다)",
    ("web/settled.js", "undo(g)"): "층을 닫지 않는다 — 「세션이 정한 것」의 뒤집기를 보내기 앞에 거둔다(#20794). 함께 사라지는 단추에 섰던 초점은"
                                   " 네 겹 아래 `dress` 가 그 행으로 돌린다(`tests/live/settled.mjs` 의 `undo` 가 잰다)",
}
# {(파일, 갈래 글 조각): 맡은 자리(이슈·결정)} — 이 시험이 찾았지만 이 판 밖에서 고치는 틈. 고쳐지면 지운다(빨강이 알려 준다)
KNOWN_GAPS = {}

_ESC = re.compile(r"""(['"])Escape\1""")
_FOCUS = re.compile(r"giveBack|\.focus\(|focusKey|\blocation\s*\.\s*(?:href\s*=|assign|replace)")


def _esc_handlers():
    """[(경로, 처리기)] — 몸에 'Escape' 가 든 화면 전체 처리기."""
    return [(p, h) for p, hs in keyscan.whole_handlers().items() for h in hs if _ESC.search(h.body)]


def _branches():
    """[(경로, 처리기, 갈래)] — Esc 비교 하나에 갈래 하나."""
    return [(p, h, br) for p, h in _esc_handlers() for br in keyscan.branches(h, _ESC)]


def _flagged(p, br, table):
    return next((k for k in table if k[0] == p and k[1] in br.text), None)


def _takes(h, br):
    seen = br.prefix + br.text
    if "takeEsc" in seen:
        return True
    if "defaultPrevented" not in seen:
        return False
    if "preventDefault" in seen or "preventDefault" in keyscan.follow(br.src, br.a, br.b, depth=1):
        return True
    after = br.src.c[br.b:h.b]
    return any(re.search(rf"\bif\s*\(\s*{re.escape(v)}\s*\)[^;]*?preventDefault", after)
               for v in re.findall(r"(?<![\w$.])([\w$]+)\s*=(?![=>])", br.text))


def test_scanner_sees_esc_handlers():
    """그물이 이름값을 하나 — 알려진 Esc 처리기(키 층·Git 작업대)를 보고, 갈래를 가른다."""
    got = {p for p, _ in _esc_handlers()}
    assert keyscan.KEY_LAYER in got and "plugins/gitbench/web/gitbench.js" in got, sorted(got)
    rm = [br.text for p, _, br in _branches() if p == "web/rowmenu.js"]
    assert rm and all("Escape" in t for t in rm) and all(len(t) < 400 for t in rm), rm


def test_exempt_has_reasons_and_is_live():
    live = {p for p, _ in _esc_handlers()}
    bs = _branches()
    bad = [f"{p}: EXEMPT 에 까닭이 없다 — 까닭을 적거나 고쳐라" for p, why in EXEMPT.items() if not (why or "").strip()]
    bad += [f"{p}: 더는 Esc 처리기가 없는 EXEMPT 항목이다 — 지워라" for p in EXEMPT if p not in live]
    for name, table in (("EXEMPT_BRANCH", EXEMPT_BRANCH), ("KNOWN_GAPS", KNOWN_GAPS)):
        bad += [f"{k}: {name} 에 까닭·이슈가 없다" for k, why in table.items() if not (why or "").strip()]
        bad += [f"{k}: 맞는 Esc 갈래가 없는 {name} 항목이다 — 지워라" for k in table
                if not any(p == k[0] and k[1] in br.text for p, _, br in bs)]
    assert not bad, "\n".join(bad)


def test_l1_open_layer_takes_esc():
    """L1 — Esc 갈래마다 앞 층이 받은 Esc 를 비키고, 받으면 막는다."""
    bad = [f"{p}:{br.line} ({h.target}) — 이 Esc 갈래가 앞 층을 비키지도 받았다고 막지도 않는다. "
           f"열렸을 때만 `if (window._kb0 && _kb0.takeEsc(e))` 로 받아라(또는 defaultPrevented 비키기 + preventDefault)"
           for p, h, br in _branches() if p not in EXEMPT and not _takes(h, br)]
    assert not bad, "\n".join(bad)


def test_l2_closing_gives_focus_back():
    """L2 — Esc 로 층을 닫는 갈래는 닫은 뒤 포커스를 돌린다."""
    bad = []
    for p, _, br in _branches():
        if p in L1_ONLY or p in EXEMPT or _flagged(p, br, EXEMPT_BRANCH):
            continue
        gap = _flagged(p, br, KNOWN_GAPS)
        ok = bool(_FOCUS.search(keyscan.follow(br.src, br.a, br.b, depth=3)))
        if gap and ok:
            bad.append(f"{p}:{br.line} — 고쳐졌다. KNOWN_GAPS {gap} 을 지워라")
        elif not gap and not ok:
            bad.append(f"{p}:{br.line} — 이 Esc 갈래가 닫는데 포커스를 돌리는 자리가 없다. "
                       "닫은 뒤 `_kb0.giveBack(층, 연 자리, 대신 갈 자리)` 를 불러라")
    assert not bad, "\n".join(bad)
