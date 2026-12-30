"""#20806 「최근 2주」 라이브 하네스의 씨앗(`tests/live/river_seed.py`)이 약속한 그림을 정말 짓는가.

하네스는 번호와 수를 `river.json` 에서 읽고 그대로 믿는다 — 약속이 깨지면 하네스가 엉뚱한 까닭으로 지므로 여기서 먼저 잰다. 씨앗은 하네스가
부르는 그대로 자식 프로세스로 한 번 돌리고, 판정은 화면이 받는 답(`river_page.reply`)에 묻는다. 날마다의 수와 양쪽은 SQL 로 한 번 더 센다."""
import datetime as dt
import importlib.util
import json
import pathlib
import subprocess
import sys
import types
from collections import Counter

import pytest

import around_page
import repos
import river_page
import tracker
import ui

SEED = pathlib.Path(__file__).parent / "live" / "river_seed.py"
pytestmark = pytest.mark.skipif(not SEED.exists(), reason="발행 트리에는 tests/live 가 없다")


def _module(monkeypatch):
    """씨앗을 이 프로세스에 싣는다 — 시계를 세우려면 `build` 를 직접 불러야 한다."""
    spec = importlib.util.spec_from_file_location("river_seed", SEED)
    got = importlib.util.module_from_spec(spec)
    monkeypatch.setattr(sys, "path", [*sys.path])             # 씨앗이 `tests/live` 를 넣는다 — 다른 시험에 안 남긴다
    monkeypatch.setitem(sys.modules, spec.name, got)          # `dataclass` 가 제 모듈을 여기서 찾는다
    spec.loader.exec_module(got)
    return got


def _run(root):
    return subprocess.run([sys.executable, "-B", str(SEED), str(root)], capture_output=True, text=True, timeout=60)


def _measure(mp, root, ids):
    """씨앗의 DB 를 화면의 눈으로 읽는다 — 「지금」은 씨앗의 `at` 이다."""
    now = dt.datetime.fromisoformat(ids["at"])
    mp.setattr(tracker, "DB_PATH", str(root / "tracker.db"))
    mp.setattr(river_page, "clock", lambda: now)
    around_page.forget()
    replies = [river_page.reply(None if w["from"] == "now" else w["from"]) for w in ids["windows"]]
    conn = tracker.connect(str(root / "tracker.db"))
    rows = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM issue")}
    bound = list(conn.execute("SELECT * FROM executor_repo"))
    conn.close()
    return types.SimpleNamespace(ids=ids, now=now, root=root, replies=replies, rows=rows, bound=bound)


@pytest.fixture(scope="module")
def seeded(tmp_path_factory):
    root = tmp_path_factory.mktemp("river")
    ran = _run(root)
    assert ran.returncode == 0, ran.stderr
    printed = ran.stdout.strip().splitlines()
    assert len(printed) == 1
    ids = json.loads(printed[0])
    assert ids == json.loads((root / "river.json").read_text(encoding="utf-8"))
    with pytest.MonkeyPatch.context() as mp:
        got = _measure(mp, root, ids)
    around_page.forget()
    return got


def _issues(reply):
    """창을 뺀 이슈 `{번호: 점}`."""
    return {n["id"]: n for n in reply["nodes"] if n["id"] not in reply["rooms"]}


def _root_of(nodes, i):
    """`i` 의 갈래 처음과 거기까지의 단 수 — 나온 이슈가 같은 그림에 있고 창이 아니면 이어진 것이다."""
    depth = 0
    while nodes[i]["up"] and nodes[i]["up"][0] in nodes and not nodes[nodes[i]["up"][0]]["hub"]:
        i, depth = nodes[i]["up"][0], depth + 1
    return i, depth


def _families(reply):
    """`[[처음 이슈, 크기], …]` — 둘 넘는 것만, 화면의 차례(큰 것부터, 같으면 먼저 난 것)."""
    nodes = _issues(reply)
    sizes = Counter(_root_of(nodes, i)[0] for i in nodes)
    return [[r, n] for r, n in sorted(sizes.items(), key=lambda f: (-f[1], nodes[f[0]]["b"], f[0])) if n > 1]


def _sql(root, first, last):
    """`{날: (전체, 조수에게서, 안 끝난 수)}` — `issuegraph` 를 안 거치고 센다. 봉해 새로 선 행은 옛 행이 난 날에 센다."""
    conn = tracker.connect(str(root / "tracker.db"))
    window = "(',' || tags || ',' LIKE '%,조수,%' OR ',' || tags || ',' LIKE '%,임시조수,%')"
    got = conn.execute(f"""
        WITH RECURSIVE josu(id) AS (
            SELECT id FROM issue WHERE {window}
            UNION
            SELECT i.id FROM issue i JOIN josu j ON COALESCE(i.parent_id, i.from_id) = j.id
            UNION
            SELECT i.id FROM josu j JOIN issue_session s ON s.issue_id = j.id
              JOIN issue i ON i.src_session = s.claude_sid AND i.parent_id IS NULL AND i.from_id IS NULL)
        , born(id, state, day) AS (
            SELECT i.id, i.state, substr(MIN(i.created, COALESCE(o.created, i.created)), 1, 10) FROM issue i
            LEFT JOIN migrate_map m ON m.kind = 'seal' AND m.new_id = i.id LEFT JOIN issue o ON o.id = m.old_id
            WHERE i.kind NOT IN ('idea', 'chat') AND NOT (',' || i.tags || ',' LIKE '%,조수,%' OR ',' || i.tags || ',' LIKE '%,임시조수,%')
              AND i.id NOT IN (SELECT old_id FROM migrate_map WHERE kind = 'seal'))
        SELECT day, COUNT(*), SUM(id IN (SELECT id FROM josu)), SUM(state <> 'done') FROM born WHERE day BETWEEN ? AND ?
        GROUP BY 1""", (first, last)).fetchall()
    conn.close()
    return {r[0]: tuple(r[1:]) for r in got}


def _peak_agrees(window, reply, sql):
    """가장 많은 날의 수와 조수 수는 SQL 과, 그날 갈라진 갈래는 화면의 답과 견준다."""
    if not sql:
        assert window["peak"] is None
        return
    day = max(sql, key=lambda d: (sql[d][0], d))
    peak = window["peak"]
    assert (peak["day"], peak["n"], peak["josu"]) == (day, sql[day][0], sql[day][1])
    nodes = _issues(reply)
    roots = {i: _root_of(nodes, i)[0] for i in nodes}
    size = Counter(roots.values())
    grown = Counter(roots[i] for i in nodes if nodes[i]["b"][:10] == day)
    two = sorted((r for r, n in grown.items() if n > 1), key=lambda r: (-grown[r], -size[r], r))[:2]
    assert peak["families"] == [[r, grown[r], nodes[r]["t"]] for r in two]


def _opens(reply):
    """`[날, 나온 이슈|None, [번호…]]` — 화면의 답에서 다시 센 목록의 차례."""
    nodes = _issues(reply)
    unfinished = sorted((n for n in nodes.values() if n["s"] != "done"), key=lambda n: (n["b"], n["id"]))
    hubs = {n["id"] for n in reply["nodes"] if n["hub"]}
    days = {}
    for n in unfinished:
        up = n["up"][0] if n["up"] and n["up"][0] not in hubs else None
        days.setdefault(n["b"][:10], []).append((up, n["id"]))
    rows = []
    for day, pairs in sorted(days.items()):
        born = Counter(up for up, _i in pairs)
        groups = {}
        for up, i in pairs:
            groups.setdefault(up if born[up] > 1 else None, []).append(i)
        rows += [[day, up, groups[up]] for up in sorted(groups, key=lambda u: -1 if u is None else u)]
    return rows


def _counts_agree(got):
    """`river.json` 의 수 = 화면의 답 = SQL."""
    today = got.now.date()
    for k, (window, reply) in enumerate(zip(got.ids["windows"], got.replies)):
        assert (reply["from"], reply["to"]) == (window["first"], window["last"])
        assert window["first"] == (today - dt.timedelta(days=14 * (k + 1))).isoformat()
        assert window["from"] == ("now" if k == 0 else window["first"])
        assert [[d, talk + outside] for d, talk, outside, _open in reply["days"]] == window["days"]
        sql = _sql(got.root, window["first"], window["last"])
        assert [[d, sql.get(d, (0,))[0]] for d, _n in window["days"]] == window["days"]
        for key, column, at in (("josu", 1, 1), ("open", 2, 3)):
            assert window[key] == sum(d[at] for d in reply["days"]) == sum(v[column] for v in sql.values()), (k, key)
        assert window["out"] == sum(d[2] for d in reply["days"]) == sum(v[0] - v[1] for v in sql.values())
        assert window["families"] == _families(reply), k
        _peak_agrees(window, reply, sql)
        assert window["opens"] == _opens(reply), k
        assert reply["cut"] == 0


def test_numbers_agree_with_the_screen_and_with_sql(seeded):
    assert len(seeded.ids["windows"]) == 5
    _counts_agree(seeded)
    assert [r["prev"] for r in seeded.replies] == [w["first"] for w in seeded.ids["windows"][1:]] + [None]


def test_the_current_window_holds_what_the_table_says(seeded):
    ids, reply = seeded.ids, seeded.replies[0]
    w, nodes = ids["windows"][0], _issues(reply)
    days = [n for _d, n in w["days"]]
    total = sum(days)
    assert len(days) == 15 and 170 <= total <= 200 and 0.52 <= w["josu"] / total <= 0.58
    busiest = max(days)
    assert busiest >= 40 and sorted(days)[-2] * 2 <= busiest and days.count(0) == 1 and days[0] == days[-1] == 1

    sizes = [n for _root, n in w["families"]]
    large, middle = [n for n in sizes if n >= 12], [n for n in sizes if 5 <= n < 12]
    assert len(large) == 4 == len(set(large)) and large[0] >= 25 and len(middle) == 5
    deepest = ids["windows"][0]["families"][0][0]
    assert max(depth for root, depth in (_root_of(nodes, i) for i in nodes) if root == deepest) >= 3

    left = [i for i, n in nodes.items() if n["s"] != "done"]
    busy_day = w["days"][days.index(busiest)][0]
    assert 22 <= len(left) <= 30 and {nodes[i]["s"] for i in left} == {"open", "doing", "hold"}
    assert sum(nodes[i]["b"][:10] == busy_day for i in left) >= 8
    roots = {root for root, n in w["families"] if n >= 12}
    assert sum(_root_of(nodes, i)[0] in roots for i in left) >= 8


def test_named_issues_of_the_current_window(seeded):
    ids, reply = seeded.ids, seeded.replies[0]
    w, nodes = ids["windows"][0], _issues(reply)
    busy_day = max(w["days"], key=lambda d: d[1])[0]
    for key, day in (("today", w["last"]), ("first_day", w["first"]), ("busy_open", busy_day)):
        assert nodes[ids[key]]["b"][:10] == day and nodes[ids[key]]["s"] != "done", key
    same = nodes[ids["same_day"]]
    assert same["s"] == "done" and same["b"][:10] == busy_day == same["d"][:10] and same["b"] < same["d"]

    deep = ids["deep"]
    assert deep[0] == w["families"][0][0] and len(deep) == 4
    assert all(nodes[down]["up"][0] == up for up, down in zip(deep, deep[1:]))

    josu, temp = ids["josu"], ids["temp"]
    assert reply["rooms"] == [josu, temp] and reply["main"] == josu
    assert sum(n["room"] == temp for n in nodes.values()) >= 3
    team = ids["team"]
    assert team["id"] < team["parent"] == josu
    assert (nodes[team["id"]]["side"], nodes[team["id"]]["room"], nodes[team["id"]]["up"][0]) == (1, josu, josu)

    for key, mark in (("quote", '"'), ("apos", "'"), ("lt", "<"), ("amp", "&")):
        assert mark in nodes[ids["special"][key]]["t"], key
    titles = [r["title"] for r in seeded.rows.values()]
    assert len(set(titles)) == len(titles) and not any("#" in t for t in titles)
    assert len(seeded.rows[ids["short"]]["title"]) == min(map(len, titles)) == 4
    assert len(seeded.rows[ids["long"]]["title"]) == max(map(len, titles)) == 130
    assert {ids["short"], ids["long"]} <= set(nodes)


def test_things_that_are_not_counted(seeded):
    ids = seeded.ids
    old, new = ids["sealed"]
    gone = {ids["piece"], ids["chat"], old}
    assert not gone & {n["id"] for reply in seeded.replies for n in reply["nodes"]}
    assert seeded.rows[old]["created"] < seeded.rows[new]["created"]
    first = ids["windows"][0]["first"]
    for i in (*gone, ids["temp"]):
        assert seeded.rows[i]["created"][:10] >= first, i          # 빠지는 까닭이 날짜가 아니다
    piece = seeded.rows[ids["piece"]]
    assert piece["kind"] == "idea" and (piece["parent_id"] or piece["from_id"]) == ids["deep"][0]       # 큰 일의 한 조각
    assert tracker.is_chat(seeded.rows[ids["chat"]])
    for key in ("piece", "chat"):
        assert ids[f"{key}_title"] == seeded.rows[ids[key]]["title"]
    assert new in _issues(seeded.replies[0])


def test_earlier_windows(seeded):
    ids = seeded.ids
    _w0, w1, w2, w3, w4 = ids["windows"]
    totals = [sum(n for _d, n in w["days"]) for w in ids["windows"]]
    assert 110 <= totals[1] <= 130 and 50 <= totals[2] <= 70 and totals[3] == 0 and 8 <= totals[4] <= 12

    assert seeded.rows[ids["josu"]]["created"][:10] == w1["first"]
    assert sum(n >= 12 for _r, n in w1["families"]) == 1 and w1["open"] >= 3 and w1["josu"] > 0

    assert w2["josu"] == 0 == w2["open"] and seeded.replies[2]["rooms"] == []
    assert all(n < 12 for _r, n in w2["families"]) and 3 <= sum(5 <= n <= 9 for _r, n in w2["families"]) <= 4
    assert w3["families"] == [] and seeded.replies[3]["nodes"] == []

    oldest = ids["oldest"]
    assert oldest in _issues(seeded.replies[4]) and seeded.replies[4]["prev"] is None
    counted = {n["id"]: n["b"] for reply in seeded.replies for n in _issues(reply).values()}
    assert min(counted, key=counted.get) == oldest


def test_lone_title_and_the_family_that_goes_on(seeded, monkeypatch):
    ids = seeded.ids
    w0, w1 = _issues(seeded.replies[0]), _issues(seeded.replies[1])
    lone = ids["lone"]
    assert w1[lone["id"]]["t"] == lone["title"] and lone["id"] not in w0

    first, member = ids["bridge"]
    assert first not in w0 and w0[member]["up"][0] == first and first in w1
    assert first in [root for root, _n in ids["windows"][1]["families"]]

    with monkeypatch.context() as mp:
        _measure(mp, seeded.root, ids)
        assert [h[:2] for h in river_page.find_reply(lone["title"])["hits"]] == [[lone["id"], lone["title"]]]
        assert river_page.reply(holding=str(lone["id"]))["from"] == ids["windows"][1]["first"]
    around_page.forget()


def test_repos_can_be_chosen_on_the_screen(seeded):
    bound = {r["repo_key"]: dict(r) for r in seeded.bound}
    assert set(bound) == {"garden", "house"}
    for row in bound.values():
        assert repos.manifest_absent(row), row      # 고르개에 서는 저장소의 꼴(선언 파일 없는 폴더)


def test_choosing_a_repo(seeded, monkeypatch):
    repos_json = seeded.ids["repos"]
    total = sum(n for _d, n in seeded.ids["windows"][0]["days"])
    assert set(repos_json) == {"garden", "house"} and 0.28 <= repos_json["garden"] / total <= 0.40
    with monkeypatch.context() as mp:
        _measure(mp, seeded.root, seeded.ids)
        for key, count in repos_json.items():
            mp.setattr(ui, "shown_scope", lambda key=key: key)
            around_page.forget()
            got = river_page.reply()
            assert len(_issues(got)) == count and got["scope"], key
        for key in ("garden", "house"):
            mp.setattr(ui, "shown_scope", lambda key=key: key)
            around_page.forget()
            for w, span in enumerate(seeded.ids["windows"]):
                got = river_page.reply(None if w == 0 else span["first"])
                assert len(_issues(got)) == seeded.ids["repo_windows"][w][key], (key, w)
        mp.setattr(ui, "shown_scope", lambda: "garden")
        assert river_page.reply(seeded.ids["windows"][4]["first"])["nodes"] == []
    around_page.forget()


@pytest.mark.parametrize("clock", ["00:03:00", "23:59:00"])
def test_works_at_either_end_of_a_day(clock, tmp_path, monkeypatch):
    seed = _module(monkeypatch)
    now = dt.datetime.fromisoformat(f"2026-06-30T{clock}")
    with monkeypatch.context() as mp:
        mp.setattr(tracker, "DB_PATH", str(tmp_path / "tracker.db"))
        conn = tracker.connect()
        ids = seed.build(seed.around_seed.Book(tracker, conn, now=now))
        conn.close()
        got = _measure(mp, tmp_path, ids)
        _counts_agree(got)
    around_page.forget()
    stamps = [r[c] for r in got.rows.values() for c in ("created", "updated", "done_at") if r[c]]
    # 조각·대화는 사흘 전 것이고 지금보다 뒤가 될 수 없다. 오늘의 것은 0시와 지금 사이다
    assert max(stamps) <= now.isoformat()
    assert got.rows[ids["today"]]["created"][:10] == "2026-06-30"
    assert ids["windows"][0]["days"][-1] == ["2026-06-30", 1]


def test_refuses_live_places(tmp_path, monkeypatch):
    """진짜 홈 대신 가짜 홈으로 잰다 — 막이가 깨져도 진짜 트래커에 손대지 않는다."""
    seed = _module(monkeypatch)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(seed.around_seed, "pwd", types.SimpleNamespace(getpwuid=lambda _uid: types.SimpleNamespace(pw_dir=str(home))))
    for place in (home, home / ".watchdog", home / ".claude" / "x", tmp_path):
        with pytest.raises(SystemExit):
            seed.main([str(place)])
    assert not list(tmp_path.rglob("tracker.db"))


def test_runs_again_and_keeps_a_stranger_db(seeded, tmp_path):
    assert _run(tmp_path).returncode == 0 and _run(tmp_path).returncode == 0
    stranger = tmp_path / "stranger"
    stranger.mkdir()
    (stranger / "tracker.db").write_bytes(b"not mine")
    ran = _run(stranger)
    assert ran.returncode != 0 and (stranger / "tracker.db").read_bytes() == b"not mine"
