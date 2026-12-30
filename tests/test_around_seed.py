"""#20806 「이슈 둘레」 라이브 하네스의 씨앗(`tests/live/around_seed.py`)이 약속한 그림을 정말 짓는가.

하네스는 번호를 JSON 에서 읽고 그 이슈가 약속한 꼴이라고 믿는다 — 약속이 깨지면 하네스가 엉뚱한 까닭으로 지므로 여기서 먼저 잰다.
씨앗은 하네스가 부르는 그대로 자식 프로세스로 한 번 돌리고, 판정은 화면이 쓰는 `issuegraph.load`·`around` 에 묻는다."""
import datetime
import json
import pathlib
import re
import subprocess
import sys
import types

import pytest

import flow_view
import issuegraph
import issues
import tracker

SEED = pathlib.Path(__file__).parent / "live" / "around_seed.py"
pytestmark = pytest.mark.skipif(not SEED.exists(), reason="발행 트리에는 tests/live 가 없다")
KEYS = {"big_title", "big", "hub", "chain", "alone", "dep", "req", "mention", "sealed", "moves", "slow"}


def _run(root):
    return subprocess.run([sys.executable, "-B", str(SEED), str(root)], capture_output=True, text=True, timeout=60)


@pytest.fixture(scope="module")
def seeded(tmp_path_factory):
    root = tmp_path_factory.mktemp("around")
    ran = _run(root)
    assert ran.returncode == 0, ran.stderr
    printed = ran.stdout.strip().splitlines()
    assert len(printed) == 1
    ids = json.loads(printed[0])
    assert ids == json.loads((root / "around.json").read_text(encoding="utf-8"))
    conn = tracker.connect(str(root / "tracker.db"))
    rows = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM issue_live")}
    graph = issuegraph.load(conn)
    conn.close()
    return types.SimpleNamespace(ids=ids, rows=rows, root=root, around=lambda i: issuegraph.around(graph, i))


def _nodes(answer):
    return {n["id"]: n for n in answer["nodes"]}


def _below(answer, k):
    """`k` 밑에 선 것을 단마다 — `[[첫 단], [둘째 단], …]`."""
    levels, here = [], [k]
    while True:
        here = [c for p in here for c in answer["kids"].get(str(p), [])]
        if not here:
            return levels
        levels.append(here)


def _stands(answer, iid):
    """`iid` 가 접히지 않고 이름을 달고 서는가 — 온 길이거나 안 끝난 채 이어 생긴 쪽에 있다(끝난 것은 송이로 접힐 수 있다)."""
    if iid in answer["anc"]:
        return True
    return any(iid in level for level in _below(answer, answer["id"])) and _nodes(answer)[iid]["s"] != "done"


def test_keys_and_titles(seeded):
    assert set(seeded.ids) == KEYS
    titles = [r["title"] for r in seeded.rows.values()]
    assert len(set(titles)) == len(titles) and not any("#" in t for t in titles)
    assert min(map(len, titles)) == 4 and max(map(len, titles)) == 130
    assert any('"' in t for t in titles) and any("'" in t for t in titles) and any(c.isdigit() for t in titles for c in t)
    assert {r["state"] for r in seeded.rows.values()} == {"open", "doing", "hold", "done"}
    now = datetime.datetime.now().isoformat(timespec="seconds")
    assert all(r["created"] < now and (r["done_at"] or "") < now for r in seeded.rows.values())
    assert max(seeded.rows) <= 99999
    assert seeded.ids["big_title"] == seeded.rows[seeded.ids["big"]]["title"]


def test_times_count_back_from_the_run(seeded):
    """박아 둔 날짜도 「지금보다 앞」은 통과한다 — 가장 늦게 난 이슈(`alone`)가 씨앗을 돌린 때의 사흘 전인가를 잰다."""
    newest = max(datetime.datetime.fromisoformat(r["created"]) for r in seeded.rows.values())
    off = datetime.datetime.now() - newest - datetime.timedelta(days=3)
    assert abs(off) < datetime.timedelta(minutes=5)


def test_big_has_its_family(seeded):
    big, hub = seeded.ids["big"], seeded.ids["hub"]
    answer = seeded.around(big)
    nodes, levels = _nodes(answer), _below(answer, big)
    assert nodes[big]["s"] == "done" and answer["anc"] == [hub]
    assert len(levels) >= 2 and sum(map(len, levels)) == 23 and nodes[big]["all"] == 23
    unfinished = [i for level in levels for i in level if nodes[i]["s"] != "done"]
    assert len(unfinished) == 5 and nodes[big]["left"] == 5
    assert len(set(unfinished) & set(levels[1])) >= 2
    assert [q for q, word in answer["from"] if not word] and [q for q, word in answer["to"] if not word]


def test_hub_has_many_born_both_ways(seeded):
    hub = seeded.ids["hub"]
    assert tracker.is_hub(seeded.rows[hub])
    answer = seeded.around(hub)
    born = answer["kids"][str(hub)]
    assert len(born) >= 60 and _nodes(answer)[hub]["kids"] == len(born)
    assert sum(_nodes(answer)[i]["s"] != "done" for i in born) >= 3              # 하네스는 큰 창의 남은 이슈를 센다
    by_column = [i for i in born if seeded.rows[i]["parent_id"] == hub]
    by_session = [i for i in born if not (seeded.rows[i]["parent_id"] or seeded.rows[i]["from_id"])]
    assert len(by_column) >= 10 and len(by_session) >= 10
    assert all(seeded.rows[i]["src_session"] for i in by_session)


def test_chain_alone_and_named_links(seeded):
    chain, alone = seeded.ids["chain"], seeded.ids["alone"]
    assert len(chain) == 12
    answer = seeded.around(chain[-1])
    assert answer["anc"] == chain[-2::-1] and _nodes(answer)[chain[-1]]["s"] != "done"
    assert all(seeded.around(up)["kids"][str(up)][0] == down for up, down in zip(chain, chain[1:]))

    lone = seeded.around(alone)
    assert [n["id"] for n in lone["nodes"]] == [alone] and lone["nodes"][0]["n"] == 0

    before, after = seeded.ids["dep"]
    assert [before, "선행"] in seeded.around(after)["from"] and [after, "다음 차례"] in seeded.around(before)["to"]
    requirement, a, b = seeded.ids["req"]
    to = seeded.around(requirement)["to"]
    assert [a, "달린 이슈"] in to and [b, "달린 이슈"] in to
    saying, said = seeded.ids["mention"]
    assert [said, ""] in seeded.around(saying)["from"] and [saying, ""] in seeded.around(said)["to"]


def test_sealed_number_moves_to_the_new_one(seeded):
    old, new = seeded.ids["sealed"]
    answer = seeded.around(old)
    assert answer["id"] == new and old in seeded.rows and old not in _nodes(answer)
    row = seeded.rows[new]
    assert not (row["parent_id"] or row["from_id"]) and answer["anc"] == [seeded.rows[old]["parent_id"]]


def test_walk_and_slow_points_stand_in_the_picture(seeded):
    moves, slow = seeded.ids["moves"], seeded.ids["slow"]
    assert len(moves) == 4 and len(set(moves)) == 4 and moves[0] == seeded.ids["big"]
    for here, there in zip(moves, moves[1:]):
        assert _stands(seeded.around(here), there), (here, there)

    c = moves[2]
    answer = seeded.around(c)
    nodes = _nodes(answer)
    finished = [nodes[k] for k in answer["kids"][str(c)] if nodes[k]["s"] == "done" and not nodes[k]["left"]]
    assert nodes[c]["left"] >= 1 and sum(1 + n["all"] for n in finished) > 2      # 화면이 송이로 접는 조건

    a, b, other = slow
    picture = seeded.around(a)
    assert b != other and _stands(picture, b) and _stands(picture, other)


def test_moves_open_an_issue_page(seeded, monkeypatch):
    """`around-back.mjs` 는 `moves` 의 넷에서 「#번호 열기」를 누른다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(seeded.root / "tracker.db"))
    for iid in seeded.ids["moves"]:
        assert issues.render_issue_detail("TOK", iid, agents={})[0] == 200, iid


def test_second_slow_point_is_a_list_row_with_a_next_one(seeded, monkeypatch):
    """`around-back.mjs` 의 창 장면은 `slow[1]` 을 목록의 행으로 열고 머리의 ↓ 로 다음 행에 간다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(seeded.root / "tracker.db"))
    rows = [int(n) for n in re.findall(r'data-key="issue-(\d+)"', flow_view.render_list_fragment("TOK"))]
    target = seeded.ids["slow"][1]
    assert target in rows and rows.index(target) < len(rows) - 1


def test_runs_again_and_keeps_a_stranger_db(seeded, tmp_path):
    assert _run(tmp_path).returncode == 0 and _run(tmp_path).returncode == 0
    stranger = tmp_path / "stranger"
    stranger.mkdir()
    (stranger / "tracker.db").write_bytes(b"not mine")
    ran = _run(stranger)
    assert ran.returncode != 0 and (stranger / "tracker.db").read_bytes() == b"not mine"
