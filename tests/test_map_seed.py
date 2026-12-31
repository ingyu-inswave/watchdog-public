"""#20806 「전체 지도」 라이브 하네스의 씨앗(`tests/live/map_seed.py`)이 약속한 그림을 정말 짓는가.

하네스는 번호와 수를 `map.json` 에서 읽고 그대로 믿는다 — 약속이 깨지면 하네스가 엉뚱한 까닭으로 지므로 여기서 먼저 잰다. 씨앗은 하네스가 부르는
그대로 자식 프로세스로 한 번 돌리고, 판정은 화면이 받는 답(`map_page.reply`)에 묻는다. 안 끝난 수는 SQL 로 한 번 더 센다."""
import datetime as dt
import importlib.util
import json
import pathlib
import subprocess
import sys
import time
import types
from collections import Counter

import pytest

import around_page
import issuemap_job
import map_page
import tracker
import ui

SEED = pathlib.Path(__file__).parent / "live" / "map_seed.py"
pytestmark = pytest.mark.skipif(not SEED.exists(), reason="발행 트리에는 tests/live 가 없다")

DONE, OPEN, DOING, HOLD = 0, 1, 2, 3                # `n` 의 여섯째 칸(계획서 「응답 꼴」)


def _module(monkeypatch):
    """씨앗을 이 프로세스에 싣는다 — 시계를 세우려면 `build` 를 직접 불러야 한다."""
    spec = importlib.util.spec_from_file_location("map_seed", SEED)
    got = importlib.util.module_from_spec(spec)
    monkeypatch.setattr(sys, "path", [*sys.path])             # 씨앗이 `tests/live` 를 넣는다 — 다른 시험에 안 남긴다
    monkeypatch.setitem(sys.modules, spec.name, got)          # `dataclass` 가 제 모듈을 여기서 찾는다
    spec.loader.exec_module(got)
    return got


def _run(root):
    return subprocess.run([sys.executable, "-B", str(SEED), str(root)], capture_output=True, text=True, timeout=60)


def _look(mp, root, ids):
    """씨앗의 DB 를 화면의 눈으로 읽게 한다 — 「지금」은 씨앗의 `at` 이다."""
    now = dt.datetime.fromisoformat(ids["at"])
    mp.setattr(tracker, "DB_PATH", str(root / "tracker.db"))
    mp.setattr(map_page, "clock", lambda: now)
    around_page.forget()


def _rows(root):
    conn = tracker.connect(str(root / "tracker.db"))
    rows = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM issue")}
    body = json.loads(conn.execute("SELECT body FROM map_day ORDER BY day DESC LIMIT 1").fetchone()[0])
    conn.close()
    return rows, body


@pytest.fixture(scope="module")
def seeded(tmp_path_factory):
    root = tmp_path_factory.mktemp("map")
    started = time.monotonic()
    ran = _run(root)
    took = time.monotonic() - started
    assert ran.returncode == 0, ran.stderr
    printed = ran.stdout.strip().splitlines()
    assert len(printed) == 1
    ids = json.loads(printed[0])
    assert ids == json.loads((root / "map.json").read_text(encoding="utf-8"))
    with pytest.MonkeyPatch.context() as mp:
        _look(mp, root, ids)
        reply = map_page.reply()
        rows, body = _rows(root)
    around_page.forget()
    return types.SimpleNamespace(root=root, ids=ids, took=took, reply=reply, rows=rows, body=body,
                                 dots={d[0]: d for d in reply["n"]})


@pytest.fixture()
def looking(seeded, monkeypatch):
    """화면 모듈이 씨앗의 DB 를 읽는 채로 — 상세·찾기·저장소 고르기를 다시 묻는 시험이 쓴다."""
    _look(monkeypatch, seeded.root, seeded.ids)
    yield seeded
    around_page.forget()


def _unfinished(dots, place=None):
    return sorted(d[0] for d in dots if d[5] != DONE and (place is None or d[3] == place))


def _first_sentence_order(places):
    return sorted(places, key=lambda r: (-r["open"], -r["n"], r["p"]))


def test_the_seed_is_quick(seeded):
    assert seeded.took < 15


def test_about_a_life_of_issues(seeded):
    counted = len(seeded.reply["n"])
    assert 1400 <= counted <= 1600
    first = dt.date.fromisoformat(seeded.ids["first_day"])
    assert (dt.datetime.fromisoformat(seeded.ids["at"]).date() - first).days >= 200
    assert seeded.reply["day0"] == seeded.ids["first_day"]
    # 이음 없는 끝난 이슈가 셋에 하나
    linked = {i for k in ("e", "m") for i in seeded.reply[k]}
    lonely = sum(d[5] == DONE and n not in linked for n, d in enumerate(seeded.reply["n"]))
    assert 0.30 <= lonely / counted <= 0.37


def test_places_in_the_order_of_the_first_sentence(seeded):
    places, dots = seeded.ids["places"], seeded.reply["n"]
    assert len(places) == 12 and places == _first_sentence_order(places)
    assert places[0]["open"] > places[1]["open"] > places[2]["open"]     # 앞자리는 동수가 없다
    assert [r["n"] for r in places if r["n"] == 150] == [150]
    standing = {p: name for p, name, _n in seeded.reply["p"]}
    assert set(standing) == {r["p"] for r in places}
    for row in places:
        mine = [d for d in dots if d[3] == row["p"]]
        assert (row["name"], row["n"], row["open"], row["ids_open"]) == (standing[row["p"]], len(mine), len(_unfinished(mine)),
                                                                         _unfinished(mine)), row["p"]
        assert row["repo_open"] == {key: sum(f"repo:{key}" in seeded.rows[i]["tags"] for i in row["ids_open"])
                                    for key in ("garden", "house")}
    assert seeded.ids["pale"] == sum(not r["open"] for r in places) == 4


def test_names_eight_by_ai_and_four_by_words(seeded):
    places = seeded.ids["places"]
    names = [r["name"] for r in places]
    assert Counter(r["by"] for r in places) == {"ai": 8, "words": 4}
    assert len(set(names)) == 12 and not any("<" in n for n in names)
    assert max(len(r["name"]) for r in places if r["by"] == "ai") == 20
    assert all(" · " in r["name"] for r in places if r["by"] == "words")


def test_open_and_loose_add_up(seeded):
    ids, dots = seeded.ids, seeded.reply["n"]
    by_state = Counter(d[5] for d in dots)
    assert ids["open"] == {"all": len(_unfinished(dots)), "open": by_state[OPEN], "doing": by_state[DOING], "hold": by_state[HOLD]}
    assert min(by_state[OPEN], by_state[DOING], by_state[HOLD]) > 0
    assert ids["loose_ids"] == _unfinished(dots, 0) and ids["loose"] == len(ids["loose_ids"]) > 0
    assert sum(r["open"] for r in ids["places"]) + ids["loose"] == ids["open"]["all"]


def test_open_counted_by_sql(seeded):
    """화면이 세지 않는 것(큰 창·조각·대화·봉한 옛 번호)을 빼고 DB 에서 바로 센다."""
    conn = tracker.connect(str(seeded.root / "tracker.db"))
    got = dict(conn.execute(
        "SELECT state, COUNT(*) FROM issue WHERE state<>'done' AND kind NOT IN ('idea','chat') AND tags NOT LIKE '%조수%' "
        "AND tags NOT LIKE '%기술지원%' AND id NOT IN (SELECT old_id FROM migrate_map WHERE kind='seal') GROUP BY state"))
    conn.close()
    assert got == {k: seeded.ids["open"][k] for k in ("open", "doing", "hold")}


def _days_agree(ids, reply):
    """`web/map_layout.js` 의 `past` 와 같은 규칙 — 난 때가 `t` 뒤면 아직 없고, 끝난 때가 `t` 까지면 끝난 것이다."""
    dots = reply["n"]
    first = dt.date.fromisoformat(ids["first_day"])
    at = dt.datetime.fromisoformat(reply["at"])
    now = max([(at - dt.datetime.combine(first, dt.time())).total_seconds() / 86400, *(max(d[6], d[7] or 0) for d in dots)])
    days = ids["days"]
    assert len({d for d, *_rest in days}) == 10 and days[-1][0] == ids["at"][:10]
    for day, unfinished, done, yet in days:
        t = min((dt.date.fromisoformat(day) - first).days + 1, now)
        born = [d for d in dots if d[6] <= t]
        finished = sum(d[5] == DONE and max(d[6], d[7]) <= t for d in born)
        assert (unfinished, done, yet) == (len(born) - finished, finished, len(dots) - len(born)), day
    assert days[0][3] > 0 and days[-1][1] == ids["open"]["all"]


def test_days_as_the_screen_rewinds_them(seeded):
    _days_agree(seeded.ids, seeded.reply)


def _near(reply):
    """점마다의 이웃 `{번호: {번호}}` — 화면이 긋는 선(`e`, `m`) 그대로다."""
    near = {d[0]: set() for d in reply["n"]}
    for key in ("e", "m"):
        for a, b in zip(reply[key][::2], reply[key][1::2]):
            near[reply["n"][a][0]].add(reply["n"][b][0])
            near[reply["n"][b][0]].add(reply["n"][a][0])
    return near


def test_small_places_and_loose_issues(seeded):
    near = _near(seeded.reply)
    assert {bool(near[i]) for i in seeded.ids["loose_ids"]} == {True, False}      # 작은 곳의 것과 이음 없는 것
    seen, sizes = set(), []
    for dot in seeded.reply["n"]:
        if dot[3] > 0 or not near[dot[0]] or dot[0] in seen:
            continue
        group, todo = {dot[0]}, [dot[0]]
        while todo:
            more = near[todo.pop()] - group
            group |= more
            todo += more
        seen |= group
        if all(seeded.dots[i][3] <= 0 for i in group):
            sizes.append(len(group))
    assert len(sizes) >= 20 and min(sizes) >= 3 and max(sizes) <= 11


def test_one_place_is_a_chain(seeded):
    near = _near(seeded.reply)
    [chain] = [r for r in seeded.ids["places"] if r["n"] == 14]
    degrees = Counter(len(near[d[0]]) for d in seeded.reply["n"] if d[3] == chain["p"])
    assert degrees == {1: 2, 2: 12}


def test_hub_has_forty_neighbours(seeded):
    assert seeded.dots[seeded.ids["hub"]][4] == 40


def test_windows_touch_three_places_in_different_numbers(looking):
    windows = looking.ids["windows"]
    assert len(windows) == 2
    for window in windows:
        assert window["id"] not in looking.dots             # 큰 창은 점이 아니다
        got = map_page.one_reply(str(window["id"]))
        assert got["node"]["t"] == window["title"]
        reach = Counter(looking.dots[k][3] for k, *_rest in got["near"])
        named = sorted(((p, n) for p, n in reach.items() if p > 0), key=lambda t: (-t[1], t[0]))
        assert window["top"] == [list(t) for t in named[:3]]
        assert len({n for _p, n in window["top"]}) == 3 and (not named[3:] or named[3][1] < named[2][1])


def test_born_and_closed_after_the_batch(seeded):
    ids, today = seeded.ids, seeded.ids["at"][:10]
    born, closed = ids["born"], ids["closed"]
    fresh = [born["linked"], born["alone"], born["revived"], *born["extra"]]
    batch = {int(k) for k in (*seeded.body["at"], *seeded.body["lone"])}
    assert len(set(fresh)) == 5 and not batch & set(fresh)
    assert sorted(i for i, r in seeded.rows.items() if r["created"].startswith(today)) == sorted(fresh)
    places = {r["p"]: r for r in ids["places"]}
    assert seeded.dots[born["linked"]][3] in places and seeded.dots[born["linked"]][5] != DONE
    assert seeded.dots[born["alone"]][3] == 0
    revived = places[seeded.dots[born["revived"]][3]]
    assert revived["open"] == 1 and revived["ids_open"] == [born["revived"]]     # 다 끝났던 곳
    assert [seeded.dots[i][5] for i in born["extra"]] == [DONE, DONE]
    assert str(closed["id"]) in seeded.body["at"] and seeded.rows[closed["id"]]["done_at"].startswith(today)
    assert seeded.dots[closed["id"]][3] == closed["p"] and seeded.dots[closed["id"]][5] == DONE


def test_titles_with_special_letters_and_twins(seeded):
    special = seeded.ids["special"]
    assert set(special) == {"quote", "apos", "lt", "amp", "long"}
    for key, letter in (("quote", '"'), ("apos", "'"), ("lt", "<"), ("amp", "&")):
        assert letter in special[key]["title"], key
    assert len(special["long"]["title"]) > 100
    for key, one in special.items():
        # 안 끝난 것이라 첫 답에 제목이 실린다
        assert one["title"].startswith(seeded.reply["t"][str(one["id"])].removesuffix("…")), key
        assert seeded.rows[one["id"]]["title"] == one["title"] and seeded.dots[one["id"]][5] != DONE, key
    twins = seeded.ids["twins"]
    assert len(set(twins["ids"])) == 2 and [seeded.rows[i]["title"] for i in twins["ids"]] == [twins["title"]] * 2
    assert [i for i, r in seeded.rows.items() if r["title"] == twins["title"]] == twins["ids"]


def test_what_the_map_does_not_count(seeded):
    by_kind = {r["kind"]: i for i, r in seeded.rows.items() if r["kind"] in ("idea", "chat")}
    assert set(by_kind) == {"idea", "chat"} and not set(by_kind.values()) & set(seeded.dots)
    conn = tracker.connect(str(seeded.root / "tracker.db"))
    [(old, new)] = conn.execute("SELECT old_id, new_id FROM migrate_map WHERE kind='seal'").fetchall()
    conn.close()
    assert old not in seeded.dots and new in seeded.dots


def test_choosing_a_repo(looking, monkeypatch):
    ids = looking.ids
    assert set(ids["repos"]) == {"garden", "house"}
    for key, want in ids["repos"].items():
        monkeypatch.setattr(ui, "shown_scope", lambda key=key: key)
        around_page.forget()
        got = map_page.reply()
        assert got["scope"]
        lit = []
        for p, _name, _size in got["p"]:
            mine = [d for d in got["n"] if d[3] == p]
            lit.append((p, len(_unfinished(mine)), len(mine)))
        assert want == {"open": len(_unfinished(got["n"])), "loose": len(_unfinished(got["n"], 0)),
                        "places": [[p, left] for p, left, _n in sorted(lit, key=lambda r: (-r[1], -r[2], r[0])) if left],
                        "pale": sum(not left for _p, left, _n in lit),
                        "gone": sorted({r["p"] for r in ids["places"]} - {p for p, *_rest in got["p"]})}, key
        assert sum(left for _p, left in want["places"]) + want["loose"] == want["open"], key
    assert ids["repos"]["house"]["gone"]                                    # 고른 저장소에 점이 없는 곳
    assert any(r["open"] and 0 in r["repo_open"].values() and r["open"] == max(r["repo_open"].values()) for r in ids["places"])


def test_the_other_repo_hides_from_find(looking, monkeypatch):
    one = looking.ids["other_repo"]
    other = ({"garden", "house"} - {one["repo"]}).pop()
    for key, hits in ((one["repo"], [one["id"]]), (other, [])):
        monkeypatch.setattr(ui, "shown_scope", lambda key=key: key)
        around_page.forget()
        assert [h[0] for h in map_page.find_reply(one["title"])["hits"]] == hits, key


def test_runs_again_to_the_same_plan_and_keeps_a_stranger_db(seeded, tmp_path):
    for _ in range(2):
        ran = _run(tmp_path)
        assert ran.returncode == 0, ran.stderr
    again = json.loads(ran.stdout)
    assert {k: v for k, v in again.items() if k != "at"} == {k: v for k, v in seeded.ids.items() if k != "at"}
    stranger = tmp_path / "stranger"
    stranger.mkdir()
    (stranger / "tracker.db").write_bytes(b"not mine")
    ran = _run(stranger)
    assert ran.returncode != 0 and (stranger / "tracker.db").read_bytes() == b"not mine"


@pytest.mark.parametrize("clock", ["00:05:00", "23:55:00"])
def test_works_at_either_end_of_a_day(clock, tmp_path, monkeypatch):
    seed = _module(monkeypatch)
    now = dt.datetime.fromisoformat(f"2026-06-30T{clock}")
    with monkeypatch.context() as mp:
        mp.setattr(tracker, "DB_PATH", str(tmp_path / "tracker.db"))
        mp.setattr(issuemap_job, "clock", lambda: now)
        conn = tracker.connect()
        ids = seed.build(seed.around_seed.Book(tracker, conn, now=now))
        conn.close()
        _look(mp, tmp_path, ids)
        reply = map_page.reply()
        rows, _body = _rows(tmp_path)
    around_page.forget()
    stamps = [r[c] for r in rows.values() for c in ("created", "updated", "done_at") if r[c]]
    assert max(stamps) <= now.isoformat()
    born = ids["born"]
    today = [born["linked"], born["alone"], born["revived"], *born["extra"]]
    assert all(rows[i]["created"].startswith("2026-06-30") for i in today)
    assert rows[ids["closed"]["id"]]["done_at"].startswith("2026-06-30")
    _days_agree(ids, reply)
    assert ids["open"]["all"] == len(_unfinished(reply["n"]))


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
