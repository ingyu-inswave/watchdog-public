"""palette — Ctrl+K 명령 팔레트의 데이터(이슈 #780, spec 3c).

화면 목록과 열린 이슈(번호·제목·상태)만 JSON 으로 낸다. 토큰 없는 GET 이다 —
화면 쪽 GET JSON 관례(wt.js·tray.js)를 따르고, 담는 것은 이슈 화면이 이미
보여 주는 값뿐이다(spec D5). 헤더 토큰을 쓰는 /api/* 로 두면 모든 화면에
토큰을 새로 그려야 한다. DB 는 읽기만 한다. 번호 문법은 `jump.palette_patterns()` 가
준다(이슈 #835).

**0층(이슈 #1409 T9, 계획 결정 9·15).** 검색 창이 첫 글자부터 네트워크 없이 그리는 자료 — `items` 에 그 사람의
최근 연 것·최근 찾은 말·고름 사본(UX 판단 threshold-1409 결정 8)을 더한 것이다. 사람마다 다르므로
`GET /search/layer0`(`no-store`)로 따로 내고 `/palette/items` 의 꼴은 그대로 둔다(옛 팔레트가 아직 읽는다).
팀 모드는 `searchrecent` 가 그 사람 행만 묻고 옛 씨앗 표를 읽지 않는다 — 걸러 내지 않고 묻지 않는 것으로 지킨다.
"""
import json

import hotkeys
import jump
import nameindex
import searchrecent
import termopen
import tracker
import ui

# 0층의 최근 몫(UX 결정 19 — 빈 입력은 이 가운데 10 을 그린다)
LAYER0_RECENT = 50
LAYER0_QUERIES = 5

# 팔레트가 찾는 이슈의 상태 — 끝난 이슈는 `#N` 직접 열기로 닿는다(spec 3b).
STATES = ("open", "doing", "hold")


def _screens():
    """화면 목록 — 드로어 순서, 그 뒤에 메뉴 밖 화면."""
    keys = ui.hotkeys()
    fnames = ui.factory_names()

    def row(path, label, group, **more):
        """화면 줄 하나 — 내 이름이 공장 이름과 다르면 `alias` 에 공장 이름을 단다(검색이 둘 다로 찾는다, 이슈 #20485)."""
        out = {"path": path, "name": label, "group": group, "key": keys.get(path, ""), **more}
        if fnames.get(path) not in (None, label):
            out["alias"] = fnames[path]
        if path in ui.WAS_NAMES:
            out["was"] = ui.WAS_NAMES[path]          # 공장 이름이 바뀐 화면 — 옛 이름으로도 찾는다(이슈 #20838)
        return out
    if ui.folded():
        # 팀 모드(이슈 #1346 결정 7)와 개인 접힌 메뉴(#1647) — 같은 모집단을 첫 단계 표 순서로. 첫 단계·맡길 거리는
        # 꼬리 글이 없고, `first` 가 팔레트 빈 입력의 화면 묶음(첫 단계 + 새 이슈 + 검색)을 고른다.
        screens = [row(p, label, group, **({"first": True} if first else {}))
                   for p, label, group, first in ui.fold_screens()]
    else:
        screens = [row(p, label, group) for p, label, group in hotkeys.screens()]
    have = {s["path"] for s in screens}
    return screens + [{"path": p, "name": label, "group": group, "key": ""}
                      for p, label, group in hotkeys.search_only() if p not in have]    # 메뉴 밖 화면(이슈 #20436)


def items(conn, *, term=True):
    """{"screens": [...], "issues": [...], "jump": [...]} — screens 는 드로어 순서, issues 는
    /issues 목록과 같은 정렬(rank 오름차순, 빈 rank 는 뒤)이고 보관분은 뺀다.
    PC 에 붙기(이슈 #20898)가 켜져 있으면 `places` 가 더 있다(`_places`). `term` 이 거짓(손님과 보는 사람)이면 켜져 있어도 없다."""
    clause, day = tracker.archive_visible()
    rows = conn.execute(
        "SELECT id, title, state FROM issue_task WHERE state IN (?,?,?)"
        + clause + tracker._ORDER, (*STATES, day)).fetchall()
    issues = [{"id": r["id"], "title": r["title"], "state": r["state"]}
              for r in rows]
    return {"screens": _screens(), "issues": issues, "jump": jump.palette_patterns(), **(_places(conn) if term else {})}


def _places(conn):
    """`{"places": 붙을 PC 의 줄}`, 꺼져 있으면 빈 dict. 못 읽었으면 줄이 비고 `places_unknown` 이 참이다 — 꺼진 것과 다르고, 검색의 나머지는 그대로 선다."""
    got = termopen.safe(conn)
    return {} if got is None else {"places": got["rows"], **({"places_unknown": True} if got.get("unknown") else {})}


_SEED_KEY = "f:edge:"      # 코드 화면 방문 기록 씨앗·develop 파일 이름 행의 열쇠 머리(EdgeSquare)
_BRANCH_FILE_KEY = "bf:"   # 브랜치·워크트리 새 파일 이름 행의 열쇠 머리(#1722 D8 — branchsearch 의 file_key)


def _branch_recent(rows, ix):
    """최근 행을 이름 색인의 브랜치·워크트리 새 파일 항목(`bf:<경로>`, #1722 B28)에 맞춘다. 코드 화면 방문 기록 씨앗은
    ref 없이 `f:edge:<경로>`·develop 주소로 서서, develop 에 없는 브랜치 파일이면 칩 없는 develop 행(B3)이 되고 열쇠가
    달라 서버의 `bf:` 행과 두 줄로 겹쳤다(독립 확인 1회차 2·3번). 그 경로가 색인에 `bf:` 로 있고 develop 파일로는 없으면
    열쇠를 `bf:` 로, 주소를 대표 자리로 바꾼다. `bf:` 행에는 자리 목록을 달아 칩과 「브랜치·워크트리」 거르기가 서버 행과
    같게 한다 — 이름 갈래가 마감에 걸려 서버 행이 안 와도. 창에서 연 `bf:` 행의 주소는 실제로 연 곳이라(B28) 두고,
    바꾼 뒤 열쇠가 겹치면 앞(최근) 것만 남긴다. 색인이 아직 없으면 그대로 돌려준다."""
    if ix is None:
        return rows
    out, seen = [], set()
    for r in rows:
        key = str(r.get("key") or "")
        seed = key.startswith(_SEED_KEY)
        path = key[len(_SEED_KEY):] if seed else key[len(_BRANCH_FILE_KEY):] if key.startswith(_BRANCH_FILE_KEY) else ""
        it = ix.item(_BRANCH_FILE_KEY + path) if path and r.get("kind") == "file" else None
        if it is not None and not (seed and ix.item(key) is not None):
            r = dict(r, key=it.key, places=list(it.places))
            if seed:
                r["href"] = it.href
        if r["key"] in seen:
            continue
        seen.add(r["key"])
        out.append(r)
    return out


def _screen_recent(rows, screens):
    """최근 연 화면 행(`a:<경로>`)을 지금 메뉴 이름으로 고친다(이슈 #20485) — 기록에는 연 때의 이름이 적혀 있어, 이름을 바꾸거나
    공장 이름으로 되돌린 뒤에도 옛 이름 줄이 검색에 남았다. 화면 목록에 없는 경로는 적힌 이름 그대로다."""
    names = {"a:" + s["path"]: s["name"] for s in screens}
    return [dict(r, title=names[r["key"]]) if r["key"] in names else r for r in rows]


def _live_pcs(rows, have):
    """붙을 PC 의 줄(`pc:<이름>`)은 지금 목록에 있는 것만 — 끄거나 지운 뒤의 기록은 눌러도 404 다(이슈 #20898)."""
    return [r for r in rows if not str(r.get("key") or "").startswith(termopen.KEY) or r["key"] in have]


def _recent(user_id, have, screens, now=None):
    rows = _branch_recent(searchrecent.recent(user_id, LAYER0_RECENT, now=now), nameindex.current())
    return _screen_recent(_live_pcs(rows, have), screens)


def layer0(conn, user_id, *, now=None, term=True):
    """`items` + 그 사람(`auth.acting_user()`, 개인 모드 None)의 `recent`(최근 연 것 50, 최근 순)·`queries`
    (결과를 연 질의 5)·`picks`(고름 사본 — 화면이 글쇠마다 `promoted`·`picked_counts` 규칙을 적용한다)."""
    out = items(conn, term=term)
    have = termopen.names(out)
    return {**out,
            "recent": _recent(user_id, have, out["screens"], now),
            "queries": searchrecent.recent_queries(user_id, LAYER0_QUERIES, now=now),
            "picks": _live_pcs(searchrecent.picks_snapshot(user_id, now=now), have)}


def pcs_response(user_id, *, term=True):
    """(code, JSON 문자열) — `GET /search/pcs`(이슈 #20898). 검색 창이 열릴 때마다 다시 받는 작은 몫: `places` 와 `recent` 만. 꺼졌거나 손님이면 `{}` 다.
    못 읽었으면 `recent` 가 없고 `places_unknown` 이 참이다 — 화면은 들고 있던 것을 그대로 쓴다."""
    conn = tracker.connect()
    try:
        out = _places(conn) if term else {}
        if out and not out.get("places_unknown"):
            out["recent"] = _recent(user_id, termopen.names(out), _screens())
        return 200, json.dumps(out, ensure_ascii=False)
    finally:
        conn.close()


def layer0_response(user_id, *, term=True):
    """(code, JSON 문자열) — `GET /search/layer0`."""
    conn = tracker.connect()
    try:
        return 200, json.dumps(layer0(conn, user_id, term=term), ensure_ascii=False)
    finally:
        conn.close()


def response(*, term=True):
    """(code, JSON 문자열). 헤더는 console 이 붙인다."""
    conn = tracker.connect()
    try:
        return 200, json.dumps(items(conn, term=term), ensure_ascii=False)
    finally:
        conn.close()
