"""#20806 「전체 지도」 화면 — `/map` 의 쪽과 `/map/data` 의 JSON.

이슈 사이의 이음은 `issuegraph` 가 읽고(읽어 둔 그림은 이슈 둘레·「최근 2주」와 나눠 쓴다 — `around_page.graph`) 자리와 곳은 날마다 도는
배치가 `map_day` 에 적어 둔 것(`issuemap_job.read`)에서 잇는다. 그림은 화면 스크립트가 그린다(설계 `specs/2026-12-30-issue-map-20806-design.md`).
여기는 주소의 인자, 보는 저장소, 답의 꼴(계획서 「응답 꼴」), 쪽의 뼈대만 맡는다. 쓰지 않는다 — DB 는 읽기 전용 연결이다.
"""
import collections
import datetime
import json
import re
import sys

import around_page
import auth
import batch
import flow_view
import issuegraph
import issuemap
import issuemap_job
import tracker
import ui

PATH = "/map"
DATA_PATH = "/map/data"
BATCH_KEY = "map-layout"

# 처음 답에 제목을 싣는 끝난 이슈의 이웃 수 — 첫 그림에서 이름이 설 만한 큰 점이다. 끝난 것의 제목까지 다 실으면 600KB 라 나머지는 다가갔을 때
# 받는다(`?titles=`). 화면의 셈(`web/map_layout.js`)이 같은 수를 바라보므로 설정이 아니다
TITLE_AT = 14
STATE = {"done": 0, "open": 1, "doing": 2, "hold": 3}

# 폰 ＋ 메뉴의 「이 화면」 — `(열쇠, 이름, 아이콘, 누를 단추)`
ACTS = (("find", "이슈 찾기", "search", "mp-find"),
        ("fit", "전체 보기", "crop_original", "mp-fit"))

clock = datetime.datetime.now           # 「오늘」은 콘솔이 도는 곳의 날이다. 시험이 바꾼다


def _number(value):
    """주소의 번호 글(`-1` 포함) → 정수, 번호가 아니면 None. 18자리까지라 sqlite 정수를 넘지 않는다."""
    text = str(value)
    return int(text) if re.fullmatch(r"-1|[0-9]{1,18}", text) else None


def _row(conn):
    """이어 그릴 마지막 행. 없거나 저장 꼴의 판이 다르면(배치가 다시 셈하기 전) None — 아직 안 셈한 것으로 낸다."""
    row = issuemap_job.read(conn)
    return None if row is None or row["body"].get("v") != issuemap.VERSION else row


def _shown(g, body, ids):
    """보는 저장소(`ids`, None 이면 전부)에 서는 점의 `(번호, x, y, 곳)`, 번호 차례. 자리와 곳은 저장소를 골라도 바뀌지 않는다."""
    return [seat for seat in issuemap.seat(g, body) if ids is None or seat[0] in ids]


def _sizes(g, body):
    """`{곳 번호: 자리를 셈한 때의 이슈 수}` — 이름이 서는 곳만. `issuemap.seat` 이 곳을 가르는 수와 같은 것이다."""
    placed = {g.moved.get(int(k), int(k)): spot[0] for k, spot in body["at"].items()}
    least = body.get("least", issuemap.LEAST)
    return {c: n for c, n in collections.Counter(placed.values()).items() if c > 0 and n >= least}


def _place_name(names, place):
    entry = names.get(str(place), {})
    return entry.get("t") or entry.get("w") or f"곳 {place}"


def _dots(g, seats, day0):
    """`n` 의 줄들 — `[번호, x, y, 곳, 이웃 수, 상태, 난 날, 끝난 날]`. 날은 `day0` 자정부터의 날 수다. 큰 창은 이웃으로도 세지 않는다."""
    midnight = datetime.datetime.combine(day0, datetime.time())

    def days(text):
        return round((datetime.datetime.fromisoformat(text[:19]) - midnight).total_seconds() / 86400, 2)

    out = []
    for i, x, y, place in seats:
        row = g.rows[i]
        done_at = row["done_at"] if row["state"] == "done" else None
        out.append([i, x, y, place, len(g.neighbours(i) - g.hubs), STATE.get(row["state"], STATE["open"]),
                    days(row["created"]), days(done_at) if done_at else None])
    return out


def _lines(g, numbers):
    """`(이어 생김·요건·선행의 짝, 언급만의 짝)` — `numbers`(번호 차례)의 자리를 둘씩 늘어놓은 것. 한 짝은 한 번만 선다."""
    at = {i: k for k, i in enumerate(numbers)}
    firm, called = [], []
    for k, i in enumerate(numbers):
        tied = g.tied(i)
        for other in sorted(g.neighbours(i)):
            if at.get(other, -1) > k:
                (firm if other in tied else called).extend((k, at[other]))
    return firm, called


def _made_run_path():
    """배포 직후에는 잡 행이 아직 없다 — 그대로 두면 사람이 지운 것처럼 말한다. 못 세워도 답은 낸다."""
    try:
        return batch.made_run_path(BATCH_KEY)
    except Exception as e:  # noqa: BLE001 — 지도는 잡 행 없이도 선다
        _said(e)
        return None


def reply():
    """지도 전체의 답(`{"ok": True, …}`). 자리를 한 번도 안 셈했으면 배치의 「지금 실행」 주소만 낸다."""
    now = clock()                       # 한 번만 읽는다 — 자정을 걸친 답이 두 날을 섞지 않게
    conn = around_page.open_db()
    try:
        name, ids = around_page.viewed(conn)
        row = _row(conn)
        path = batch.run_path(conn, BATCH_KEY) if row is None else None
    finally:
        conn.close()
    if row is None:
        path = path or _made_run_path()
        return {"ok": True, "made": None, "run": None if path is None else ui.url(path)}
    g, body = around_page.graph(), row["body"]
    seats = _shown(g, body, ids)
    numbers = [seat[0] for seat in seats]
    day0 = min((datetime.date.fromisoformat(g.rows[i]["created"][:10]) for i in numbers), default=now.date())
    dots = _dots(g, seats, day0)
    firm, called = _lines(g, numbers)
    sizes, standing = _sizes(g, body), {seat[3] for seat in seats}
    places = [[c, _place_name(row["names"], c), n] for c, n in sorted(sizes.items(), key=lambda s: (-s[1], s[0])) if c in standing]
    titles = {str(d[0]): issuegraph.title(g, d[0]) for d in dots if d[5] != STATE["done"] or d[4] >= TITLE_AT}
    return {"ok": True, "at": now.isoformat(timespec="seconds"), "made": row["made_at"], "scope": name, "day0": day0.isoformat(),
            "size": body["size"], "lone": [round(v) for v in issuemap.corner(body)],
            "n": dots, "e": firm, "m": called, "p": places, "t": titles}


def _one(g, iid):
    """카드 하나 — 점 하나와 `[번호, 제목, 상태, 이어 생김인가]` 이웃. 큰 창이 아닌 이슈의 이웃에서는 큰 창을 뺀다. 없으면 None."""
    me = g.moved.get(iid, iid)
    if me not in g.rows:
        return None
    others = g.neighbours(me)
    if me not in g.hubs:
        others -= g.hubs
    tied = g.tied(me)
    near = [[k, issuegraph.title(g, k), g.rows[k]["state"], int(k in tied)] for k in sorted(others)]
    return {"ok": True, "node": issuegraph.node(g, me), "near": near}


def one_reply(i):
    """`?i=` 의 답. 없는 이슈(번호가 아닌 것 포함)면 None."""
    number = _number(i)
    return None if number is None else around_page.from_graph(lambda g: _one(g, number), number)


def titles_reply(place):
    """`?titles=` 의 답 — 그 곳에 선 이슈의 제목. `-1` 은 이름이 서는 곳 밖의 끝난 이슈 모두다. 모르는 곳이면 None."""
    number = _number(place)
    conn = around_page.open_db()
    try:
        _name, ids = around_page.viewed(conn)
        row = _row(conn)
    finally:
        conn.close()
    if number is None or row is None:
        return None
    g, body = around_page.graph(), row["body"]
    if number not in (-1, 0) and number not in _sizes(g, body):
        return None
    return {"ok": True, "t": {str(i): issuegraph.title(g, i) for i, _x, _y, c in _shown(g, body, ids) if c == number}}


def find_reply(text):
    """찾기 — 보는 저장소의 이슈와 큰 창 전부(큰 창을 고르면 거기 닿은 이슈가 켜진다)."""
    conn = around_page.open_db()
    try:
        _name, ids = around_page.viewed(conn)
    finally:
        conn.close()
    g = around_page.graph()
    return {"ok": True, "hits": issuegraph.find(g, text, among=None if ids is None else ids | g.hubs)}


def _said(e):
    print(f"[map] 트래커를 못 읽었다: {type(e).__name__}: {e}", file=sys.stderr)


def _one_arg(q, key):
    return (q.get(key) or [None])[0]


def json_reply(q):
    """`GET /map/data` 의 `(상태 코드, 답)`. `q` 는 빈 값까지 든 `parse_qs` 다 — 빈 `find=` 도 찾기다."""
    try:
        for key, answer in (("find", find_reply), ("titles", titles_reply), ("i", one_reply)):
            text = _one_arg(q, key)
            if text is not None:
                got = answer(text)
                break
        else:
            got = reply()
        if got is None:
            return 404, {"ok": False, "why": "없는 이슈"}
        return 200, got
    except Exception as e:  # noqa: BLE001 — 화면이 「다시 읽기」를 낸다
        _said(e)
        return 500, {"ok": False, "why": "전체 지도를 못 읽었다"}


def page_reply(q):
    """`GET /map` 의 HTML. 트래커를 못 읽어도 쪽은 선다(화면이 다시 묻는다). `q` 의 `raced=` 는 배치가 돌려보낸 표지다 — 다른 데서 먼저 셈하는
    중이라 「지금 셈하기」를 다시 권하지 않는다."""
    try:
        first = reply()
    except Exception as e:  # noqa: BLE001 — 다음 요청은 될 수 있다
        _said(e)
        first = None
    return render_page(first, running="raced" in q)


def _cfg():
    """화면 스크립트가 쓰는 주소(접두 포함)와 상태 낱말. `{id}` 는 화면이 번호로 바꾼다. `data` 에는 잠시 보기(`repo=`)가 실릴 수
    있어 화면은 인자를 글로 잇지 않고 `URL` 로 더한다. `batch` 는 셈하는 배치가 없을 때 보낼 배치 화면이다. `token`·`back` 은 「지금 셈하기」가 답의 `run` 에 보내는 폼 칸이고, `back` 은
    접두 없는 앱 경로여야 한다(`batch.safe_back` — 접두는 `Location` 에 콘솔이 붙인다)."""
    return {"data": ui.with_peek(ui.url(DATA_PATH)), "issue": ui.url("/issues/{id}"),
            "around": ui.url("/issues/{id}/around"), "batch": ui.url("/batch"), "words": tracker.STATE_LABEL, "token": auth.page_token(), "back": PATH}


def _unmade(first, running):
    """자리를 한 번도 셈하지 않은 때의 몸통. 화면 스크립트가 같은 것으로 바꿔 세우고, 스크립트가 없으면 이 폼이 그대로 눌린다."""
    if first["run"] is None:
        act = f'<p class="imap-msg">배치 화면에 「전체 지도 자리 셈」이 없다. <a href="{ui.esc(ui.url("/batch"))}">배치 화면에서 다시 만든다</a></p>'
    elif running:
        act = '<p class="imap-msg">셈하는 중이다. 잠시 뒤 다시 연다</p>'
    else:
        act = (f'<form class="imap-msg" method="post" action="{ui.esc(first["run"])}">{ui.hidden("token", auth.page_token())}{ui.hidden("back", PATH)}'
               f'{ui.hidden("confirm", "1")}<button type="submit">지금 셈하기</button></form>')
    return '<p class="imap-msg">아직 자리를 셈하지 않았다</p>' + act


def render_page(first, running=False):
    """쪽 한 장. `first` 는 첫 답이고, 못 읽었으면 None(`null` 로 싣는다). `running` 은 다른 데서 이미 자리를 셈하는 중인가."""
    # `<` 를 모두 \u003c 로 — `</script>` 닫기와 `<!--<script>` 이중 이스케이프 상태 둘 다 막는다(저장소 관례 `fieldstart.py`)
    blob = json.dumps(first, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    # 화면 스크립트가 이 단추들을 그림 위의 줄로 옮긴다. 폰의 「이슈 찾기」는 ＋ 메뉴의 「이 화면」이 대신 누른다(`map.css` 가 감춘다)
    buttons = "".join(f'<button type="button" class="gk-tool" data-pact="{target}">{ui.icon(icon)}{name}</button>' for _key, name, icon, target in ACTS)
    body = (f'<link rel="stylesheet" href="{ui.addr(ui.GRAPHKIT_CSS_URL)}"><link rel="stylesheet" href="{ui.addr(ui.MAP_CSS_URL)}">'
            f'<div id="mp-root" class="imap" data-cfg="{ui.esc(json.dumps(_cfg(), ensure_ascii=False))}">'
            + (_unmade(first, running) if first and not first["made"] else f'<p class="imap-msg">{ui.icon("progress_activity")} 전체 지도를 읽는 중</p>')
            + f'{buttons}</div>'
            f'<script type="application/json" id="mp-first">{blob}</script>'
            + (ui.issuewin_tags() if ui.iwin_on() else "")          # 이슈 창 안의 키(Esc)와 따로 창의 머리 줄
            # 탭 줄은 좁은 폭에서 옆으로 밀린다 — 켜진 일곱째 탭을 보이는 자리로 옮긴다(`web/tabrow.js`)
            + f"<script>{ui.TABROW_JS}</script>"
            + "".join(f'<script src="{ui.addr(url)}" defer></script>' for url in (ui.GRAPHKIT_JS_URL, ui.MAP_LAYOUT_JS_URL, ui.MAP_JS_URL)))
    # 이슈 화면의 탭이다(최근 2주와 같다) — 제목은 「이슈」, 메뉴 칸은 없고 레일·서브탭은 이슈 자리가 켜진다(`active="/issues"`)
    return ui.page("이슈", body, active="/issues", acts=ACTS, stage_name=flow_view.MAP_NAME, head=(flow_view.MAP_NAME, None, None),
                   head_tabs=flow_view.tabs_html({}, flow_view.MAP))
