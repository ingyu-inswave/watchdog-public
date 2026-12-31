"""#20806 판 3 「전체 지도 자리 셈」 배치(`issuemap_job`) — `map_day` 한 행에 자리와 이름을 적고, 다음 날 그 행에서 이어 간다.

진짜 SQLite 와 진짜 `settle` 로 잰다. 이슈는 지어낸 것만 쓴다."""
import datetime
import json
import sqlite3

import pytest

import defaults
import issuegraph
import issuemap
import issuemap_job
import migrate
import tracker

DAY1 = datetime.datetime(2026, 6, 30, 4, 50, 0)
DAY2 = DAY1 + datetime.timedelta(days=1)


@pytest.fixture(autouse=True)
def today(monkeypatch):
    """시계를 `DAY1` 에 세운다. 시험은 돌려받은 함수로 날을 옮긴다."""
    def move(when):
        monkeypatch.setattr(issuemap_job, "clock", lambda: when)

    move(DAY1)
    return move


def _issue(conn, title, *, parent=None, done=True):
    iid = tracker.create(conn, title, size="S", parent_id=parent)
    if done:
        conn.execute("UPDATE issue SET state='done', done_at=created WHERE id=?", (iid,))
    conn.commit()
    return iid


def _clump(conn, word, count, *, under=None):
    """한 이슈(`under`, 없으면 첫 이슈) 밑에 모두 달린 별 꼴 덩이 — 나누기가 한 곳으로 둔다. 만든 번호들을 돌려준다."""
    ids = []
    for n in range(count):
        parent = under or (ids[0] if n else None)
        ids.append(_issue(conn, f"{word} {word}{n % 4} 손보기 {n}", parent=parent, done=n % 5 != 4))
    return ids


def _two_clumps(conn):
    return _clump(conn, "게이트", 16), _clump(conn, "달력", 13)


def _rows(conn):
    return {r["day"]: r for r in conn.execute("SELECT * FROM map_day ORDER BY day")}


def _set_names(day, names):
    """이름 짓기가 쓰는 것처럼 다른 연결로 그날 행의 이름을 바꾼다."""
    other = tracker.connect()
    try:
        other.execute("UPDATE map_day SET names=? WHERE day=?", (json.dumps(names, ensure_ascii=False), day))
        other.commit()
    finally:
        other.close()


def _named(t="게이트 손보기", n=16, on="2026-06-30"):
    return {"t": t, "n": n, "on": on}


def _place(body, iid):
    return str(body["at"][str(iid)][0])


def _dots(body):
    return len(body["at"]) + len(body["lone"])


# ── 첫 회차와 다음 날 ────────────────────────────────────────────────────────────────────────────────

def test_first_run_writes_one_row_with_places_and_word_names(conn):
    gate, calendar = _two_clumps(conn)
    assert issuemap_job.read(conn) is None

    ok, line = issuemap_job.run_layout()

    got = issuemap_job.read(conn)
    body, names = got["body"], got["names"]
    assert ok
    assert got["day"] == "2026-06-30" and got["made_at"] == "2026-06-30T04:50:00"
    assert _dots(body) == len(gate) + len(calendar) and body["least"] == 12
    assert set(names) == set(body["mid"])
    assert "게이트" in names[_place(body, gate[0])]["w"] and "달력" in names[_place(body, calendar[0])]["w"]
    assert line == "점 29개를 처음 놓았다, 이름이 필요한 곳 2"


def test_next_day_continues_from_the_row_before(conn, today):
    gate, calendar = _two_clumps(conn)
    issuemap_job.run_layout()
    before = issuemap_job.read(conn)["body"]
    _set_names("2026-06-30", {_place(before, gate[0]): _named()})
    gate += _clump(conn, "게이트", 3, under=gate[0])

    today(DAY2)
    ok, line = issuemap_job.run_layout()

    got = issuemap_job.read(conn)
    after = got["body"]
    assert ok and got["day"] == "2026-07-01" and list(_rows(conn)) == ["2026-06-30", "2026-07-01"]
    assert _place(after, gate[0]) == _place(before, gate[0])
    assert _place(after, calendar[0]) == _place(before, calendar[0])
    assert got["names"][_place(after, gate[0])] == {"w": got["names"][_place(after, gate[0])]["w"], **_named()}
    far = issuemap.moved(before, after)
    assert line == (f"점 32개, 어제 자리에서 가운데값 {far['median']}·95% {far['p95']}·최대 {far['max']}, "
                    f"곳이 바뀐 점 {far['changed']}개, 새 이름이 필요한 곳 1")


def test_the_history_line_pairs_an_issue_lifted_to_the_team_with_its_old_number(conn, today):
    gate, calendar = _two_clumps(conn)
    issuemap_job.run_layout()
    body = issuemap_job.read(conn)["body"]
    old = gate[3]
    body["at"][str(old)][0] = body["at"][str(calendar[0])][0]      # 어제는 딴 곳에 있었다 — 짝이 지어지면 「바뀐 점」에 든다
    conn.execute("UPDATE map_day SET body=? WHERE day='2026-06-30'", (json.dumps(body),))
    new = _issue(conn, "게이트 게이트3 팀에 올린 것", parent=gate[0])
    conn.execute(migrate.MAP_SCHEMA)
    conn.execute("INSERT INTO migrate_map(kind, old_id, new_id, at) VALUES ('seal', ?, ?, '2026-07-01T00:00:00')", (old, new))
    conn.commit()

    today(DAY2)
    _ok, line = issuemap_job.run_layout()

    assert "곳이 바뀐 점 1개" in line


def test_second_run_on_one_day_leaves_one_row_and_keeps_place_numbers(conn):
    gate, _calendar = _two_clumps(conn)
    issuemap_job.run_layout()
    before = issuemap_job.read(conn)["body"]

    ok, line = issuemap_job.run_layout()

    assert ok and list(_rows(conn)) == ["2026-06-30"]
    assert _place(issuemap_job.read(conn)["body"], gate[0]) == _place(before, gate[0])
    assert line.startswith("점 29개, 앞선 자리에서 가운데값 ")


def test_a_row_of_another_version_is_laid_out_afresh(conn, today):
    gate, _calendar = _two_clumps(conn)
    issuemap_job.run_layout()
    old = issuemap_job.read(conn)["body"]
    _set_names("2026-06-30", {_place(old, gate[0]): _named()})
    conn.execute("UPDATE map_day SET body=?", (json.dumps({**old, "v": 0}),))
    conn.commit()

    today(DAY2)
    ok, line = issuemap_job.run_layout()

    got = issuemap_job.read(conn)
    assert ok and line == "점 29개를 처음 놓았다, 이름이 필요한 곳 2"
    assert int(_place(got["body"], gate[0])) > old["last"]                # 곳 번호는 다시 쓰지 않는다
    assert not any("t" in entry for entry in got["names"].values())       # 옛 번호의 이름은 떨어진다


# ── 이름 짓기와 겹칠 때 ──────────────────────────────────────────────────────────────────────────────

def _name_while_computing(monkeypatch, day, names):
    """자리 셈이 읽고 셈하는 사이에 `day` 행에 이름을 쓴다. 셈이 쓰기 잠금을 쥐고 있으면 이 쓰기가 진다."""
    real = issuemap.words

    def words(g, body):
        _set_names(day, names)
        return real(g, body)

    monkeypatch.setattr(issuemap, "words", words)


def test_a_name_written_into_yesterdays_row_while_computing_survives(conn, today, monkeypatch):
    gate, _calendar = _two_clumps(conn)
    issuemap_job.run_layout()
    place = _place(issuemap_job.read(conn)["body"], gate[0])
    today(DAY2)
    _name_while_computing(monkeypatch, "2026-06-30", {place: _named()})

    issuemap_job.run_layout()

    got = issuemap_job.read(conn)
    assert got["day"] == "2026-07-01" and got["names"][place]["t"] == "게이트 손보기"


def test_a_name_written_into_todays_row_while_computing_survives(conn, monkeypatch):
    gate, _calendar = _two_clumps(conn)
    issuemap_job.run_layout()
    place = _place(issuemap_job.read(conn)["body"], gate[0])
    _name_while_computing(monkeypatch, "2026-06-30", {place: _named()})

    issuemap_job.run_layout()

    assert issuemap_job.read(conn)["names"][place]["t"] == "게이트 손보기"


# ── 이름과 행의 수명 ────────────────────────────────────────────────────────────────────────────────

def _writes_at(conn, start):
    """`conn` 이 `start` 로 시작하는 문장을 막 돌리려 할 때 다른 연결이 이름을 써 본다 → 그 결과가 담기는 목록."""
    path = conn.execute("PRAGMA database_list").fetchone()[2]
    tried = []

    def write_now(statement):
        if not statement.startswith(start):
            return
        other = sqlite3.connect(path, timeout=0.1)
        try:
            other.execute("UPDATE map_day SET names='{}'")
            other.commit()
            tried.append("wrote")
        except sqlite3.OperationalError as e:
            tried.append(str(e))
        finally:
            other.close()

    conn.set_trace_callback(write_now)
    return tried


def test_no_name_can_be_written_between_the_read_and_the_write_of_a_row(conn):
    _two_clumps(conn)
    issuemap_job.run_layout()
    body = issuemap_job.read(conn)["body"]
    tried = _writes_at(conn, "INSERT INTO map_day")

    issuemap_job.write_day(conn, "2026-06-30", body, {})

    conn.set_trace_callback(None)
    assert tried == ["database is locked"]


def test_names_go_to_the_newest_row_under_the_write_lock(conn, today):
    gate, _calendar = _two_clumps(conn)
    issuemap_job.run_layout()
    place = _place(issuemap_job.read(conn)["body"], gate[0])
    today(DAY2)
    issuemap_job.run_layout()
    tried = _writes_at(conn, "UPDATE map_day SET names")

    wrote = issuemap_job.write_names(conn, {place: "게이트 손보기", "99": "없는 곳"}, "2026-07-01")

    conn.set_trace_callback(None)
    assert wrote == 1 and tried == ["database is locked"]
    got = issuemap_job.read(conn)["names"]
    assert got[place] == {"w": got[place]["w"], **_named(on="2026-07-01")} and "99" not in got
    assert "t" not in json.loads(_rows(conn)["2026-06-30"]["names"])[place]


def test_a_clock_that_ran_ahead_does_not_freeze_the_map(conn, today):
    gate, _calendar = _two_clumps(conn)
    issuemap_job.run_layout()
    today(DAY1.replace(year=2036))
    issuemap_job.run_layout()
    ahead = issuemap_job.read(conn)["body"]
    today(DAY2)
    born = _clump(conn, "게이트", 3, under=gate[0])

    issuemap_job.run_layout()

    got = issuemap_job.read(conn)
    assert got["day"] == "2026-07-01" and list(_rows(conn)) == ["2026-07-01"]
    assert str(born[-1]) in got["body"]["at"]
    assert issuemap.moved(ahead, got["body"])["max"] <= 100


def test_a_row_from_days_ago_is_not_called_yesterday(conn, today):
    _two_clumps(conn)
    issuemap_job.run_layout()
    today(DAY1 + datetime.timedelta(days=5))

    _ok, line = issuemap_job.run_layout()

    assert "앞선 자리에서" in line and "어제" not in line


def test_a_vanished_place_loses_its_name(conn, today):
    gate, _calendar = _two_clumps(conn)
    issuemap_job.run_layout()
    place = _place(issuemap_job.read(conn)["body"], gate[0])
    _set_names("2026-06-30", {place: _named(), "99": _named("없어진 곳")})

    today(DAY2)
    issuemap_job.run_layout()

    got = issuemap_job.read(conn)
    assert set(got["names"]) == set(got["body"]["mid"]) and "99" not in got["names"]
    assert got["names"][place]["t"] == "게이트 손보기"


def test_a_place_too_small_for_words_has_an_entry_without_them(conn):
    small = _clump(conn, "창고", 3)
    _clump(conn, "게이트", 16)

    issuemap_job.run_layout()

    got = issuemap_job.read(conn)
    assert got["names"][_place(got["body"], small[1])] == {}


def test_rows_older_than_fourteen_days_are_removed(conn):
    for days in (15, 14):
        day = (DAY1.date() - datetime.timedelta(days=days)).isoformat()
        conn.execute("INSERT INTO map_day(day, made_at, body) VALUES (?,?,?)",
                     (day, f"{day}T04:50:00", json.dumps(issuemap.settle(issuegraph.load(conn)))))
    conn.commit()

    issuemap_job.run_layout()

    assert list(_rows(conn)) == ["2026-06-16", "2026-06-30"]


# ── 적거나 없는 이슈 ────────────────────────────────────────────────────────────────────────────────

def test_no_issues_succeeds(conn):
    assert issuemap_job.run_layout() == (True, "이슈가 없다")
    assert _dots(issuemap_job.read(conn)["body"]) == 0
    assert issuemap_job.run_layout() == (True, "이슈가 없다")


@pytest.mark.parametrize("count", [1, 3])
def test_only_unlinked_issues_succeed(conn, count):
    for n in range(count):
        _issue(conn, f"홀로 {n}", done=n % 2 == 0)

    assert issuemap_job.run_layout() == (True, f"점 {count}개를 처음 놓았다, 이름이 필요한 곳 0")
    assert _dots(issuemap_job.read(conn)["body"]) == count


# ── 설정 ────────────────────────────────────────────────────────────────────────────────────────────

def test_the_setting_reaches_the_body(conn):
    _clump(conn, "게이트", 9)
    defaults.put(conn, "map.place_min", "8")

    _ok, line = issuemap_job.run_layout()

    assert issuemap_job.read(conn)["body"]["least"] == 8
    assert line.endswith("이름이 필요한 곳 1")


def test_the_setting_offers_three_sizes_for_the_whole_console():
    spec = next(s for s in defaults.SPECS if s.key == "map.place_min")
    assert [value for value, _label in spec.options] == ["8", "12", "20"]
    assert (spec.default, spec.group, spec.scope) == ("12", "ui", "team")


# ── 이름이 필요한 곳 ────────────────────────────────────────────────────────────────────────────────

def _body(sizes, least=12):
    """`sizes` 는 `{곳: 이슈 수}`."""
    at, n = {}, 0
    for place, count in sizes.items():
        for _ in range(count):
            n += 1
            at[str(n)] = [place, 0, 0]
    return {"least": least, "at": at, "mid": {str(p): [0, 0] for p in sizes if p}}


def test_needing_takes_unnamed_places_biggest_first_then_by_number():
    body = _body({5: 12, 2: 30, 9: 12, 4: 11, 0: 50})          # 곳 0 은 흩은 점이라 곳이 아니다

    assert issuemap_job.needing(body, {"2": {"w": "낱말"}}) == [2, 5, 9]


def test_needing_names_again_only_after_the_place_doubles():
    body = _body({1: 23, 2: 24})
    names = {"1": _named(n=12), "2": _named(n=12)}

    assert issuemap_job.needing(body, names) == [2]


def test_needing_follows_the_size_written_in_the_body():
    assert issuemap_job.needing(_body({1: 9, 2: 7}, least=8), {}) == [1]
    old = _body({1: 11, 2: 12})
    del old["least"]
    assert issuemap_job.needing(old, {}) == [2]
