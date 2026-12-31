"""「전체 지도」의 배치(이슈 #20806 판 3). 설계는 `specs/2026-12-30-issue-map-20806-design.md` 5 절, 저장 꼴은 계획서의 「저장 꼴」 절이다.

`map_day` 는 하루 한 행이고 좌표(`body`)와 이름(`names`)이 칸을 따로 쓴다 — 이름 짓기가 좌표를 다시 쓰지 않는다.
자리 셈은 마지막 행에서 이어 가므로 관제소가 며칠 꺼져 있었어도 지도가 처음부터 다시 서지 않는다.
"""
import collections
import contextlib
import datetime
import json

import defaults
import issuegraph
import issuemap
import tracker

KEEP_DAYS = 14                          # 이보다 오래된 행은 자리 셈이 지운다. 하루 한 행이 100KB 안팎이라 DB 가 불지 않게 하는 막이다
clock = datetime.datetime.now           # 「오늘」은 콘솔이 도는 곳의 날이다. 시험이 바꾼다


def read(conn):
    """마지막 행 `{"day", "made_at", "body", "names"}`. `body` 와 `names` 는 풀어서 준다. 없으면 `None`."""
    row = conn.execute("SELECT day, made_at, body, names FROM map_day ORDER BY day DESC LIMIT 1").fetchone()
    if row is None:
        return None
    return {"day": row["day"], "made_at": row["made_at"], "body": json.loads(row["body"]), "names": json.loads(row["names"])}


def _pack(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def write_day(conn, day, body, words):
    """`day` 행을 적고 14일 지난 행과 `day` 보다 뒤인 행을 지운다. 적은 이름을 돌려준다.

    이름은 좌표를 이어 온 것과 같은 마지막 행에서, 쓰기 잠금을 쥔 뒤에 다시 읽는다 — 셈하는 사이에 이름 짓기가 쓴 것을 덮지
    않게. 곳마다 낱말 이름은 새로 적고 AI 이름(`t`, `n`, `on`)은 그대로 옮긴다. 없어진 곳의 이름은 따라가지 않는다. 뒤인 행을
    지우는 까닭: 시계가 한 번 앞섰던 행이 남으면 늘 그 행이 마지막이라 지도가 거기서 멈춘다."""
    oldest = (datetime.date.fromisoformat(day) - datetime.timedelta(days=KEEP_DAYS)).isoformat()
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT names FROM map_day ORDER BY day DESC LIMIT 1").fetchone()
        had = json.loads(row["names"]) if row else {}
        names = {}
        for place in body["mid"]:
            entry = {key: value for key, value in had.get(place, {}).items() if key in ("t", "n", "on")}
            if place in words:
                entry = {"w": words[place], **entry}
            names[place] = entry
        conn.execute("INSERT INTO map_day(day, made_at, body, names) VALUES (?,?,?,?) "
                     "ON CONFLICT(day) DO UPDATE SET made_at=excluded.made_at, body=excluded.body, names=excluded.names",
                     (day, clock().strftime("%Y-%m-%dT%H:%M:%S"), _pack(body), _pack(names)))
        conn.execute("DELETE FROM map_day WHERE day < ? OR day > ?", (oldest, day))
    return names


def write_names(conn, made, today):
    """AI 이름 `made`(`{곳 번호: 이름}`)를 마지막 행의 이름 칸에 적는다. 좌표는 건드리지 않는다. 적은 곳의 수를 돌려준다.

    행은 쓰기 잠금을 쥔 뒤에 고른다 — 답을 기다리는 사이에 자리 셈이 새 행을 냈으면 거기에 적고, 그 행에 없어진 곳은 건너뛴다."""
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT day, body, names FROM map_day ORDER BY day DESC LIMIT 1").fetchone()
        if row is None:
            return 0
        body, names = json.loads(row["body"]), json.loads(row["names"])
        sizes = _sizes(body)
        here = [place for place in made if place in body["mid"]]
        for place in here:
            names[place] = {**names.get(place, {}), "t": made[place], "n": sizes[int(place)], "on": today}
        conn.execute("UPDATE map_day SET names=? WHERE day=?", (_pack(names), row["day"]))
    return len(here)


def _sizes(body):
    """`{곳 번호: 그 곳의 이슈 수}`."""
    return collections.Counter(spot[0] for spot in body["at"].values())


def needing(body, names):
    """AI 이름이 필요한 곳의 번호, 큰 곳부터(같으면 번호가 작은 것부터). 이름이 서는 크기 이상이면서 AI 이름이 없거나,
    이름을 지은 뒤 이슈가 두 배가 된 곳이다."""
    least = body.get("least", issuemap.LEAST)
    sizes = _sizes(body)
    found = []
    for place in map(int, body["mid"]):
        entry = names.get(str(place), {})
        if sizes[place] >= least and ("t" not in entry or sizes[place] >= 2 * entry["n"]):
            found.append(place)
    return sorted(found, key=lambda place: (-sizes[place], place))


def _line(body, names, last, day, renamed):
    """배치 이력의 한 줄. 옮긴 거리의 최대값까지 적는 까닭 — 「하루 100 안」이라는 합격 기준을 배포한 뒤 이 줄로 읽는다."""
    dots = len(body["at"]) + len(body["lone"])
    if not dots:
        return "이슈가 없다"
    wanted = len(needing(body, names))
    if not last or last["body"].get("v") != body["v"]:
        return f"점 {dots:,}개를 처음 놓았다, 이름이 필요한 곳 {wanted:,}"
    far = issuemap.moved(last["body"], body, renamed)
    since = "어제" if last["day"] == (datetime.date.fromisoformat(day) - datetime.timedelta(days=1)).isoformat() else "앞선"
    return (f"점 {dots:,}개, {since} 자리에서 가운데값 {far['median']:,}·95% {far['p95']:,}·최대 {far['max']:,}, "
            f"곳이 바뀐 점 {far['changed']:,}개, 새 이름이 필요한 곳 {wanted:,}")


def run_layout():
    """카탈로그 진입점(`batch.RUNNERS["map_layout"]`) → (ok, 한 줄). 셈은 거래 밖에서 한다 — 처음 셈은 10초쯤 걸리고,
    그동안 콘솔의 쓰기를 세우지 않는다."""
    day = clock().strftime("%Y-%m-%d")
    with contextlib.closing(tracker.connect_ro()) as conn:
        last = read(conn)
        least = int(defaults.get(conn, "map.place_min"))
        g = issuegraph.load(conn)
    body = issuemap.settle(g, last["body"] if last else None, least)
    words = issuemap.words(g, body)
    with contextlib.closing(tracker.connect()) as conn:
        names = write_day(conn, day, body, words)
    return True, _line(body, names, last, day, g.moved)
