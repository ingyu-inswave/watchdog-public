"""이슈 #20676 판 8 — 관제소가 다른 PC 로 옮겨 갈 때 DB 의 관점. 이름이 드는 칸이 모두 표에 있나, 두 뜻의 빈 글을 가르나, 되돌리면 처음과 같나."""
import json
import re

import pytest

import hubturn
import mirror
import teamschema
import tracker

T0, T1, T2 = "2026-12-20T10:00:00", "2026-12-20T11:00:00", "2026-12-20T12:00:00"
SSH = "me@tw"


@pytest.fixture
def db(tmp_path):
    c = tracker.connect(str(tmp_path / "t.db"))
    yield c
    c.close()


@pytest.fixture
def conn(db):
    """관제소 PC `tw` 와 작업자 둘. `w1` 이 새 관제소가 된다."""
    pc(db, "tw", "local", slots=2, jobs="run", rank=3)
    pc(db, "w1", "me@w1", jobs="session", session_slots=4, rank=1, only_on_power=1, wd_dir="/srv/wd")
    pc(db, "w2", "me@w2", jobs="session", session_slots=3, rank=2)
    return db


def put(c, table, **cells):
    """행 하나 → 그 번호. 값을 꼭 받는 칸은 빈 글이나 0 으로 채운다."""
    for r in c.execute(f"PRAGMA table_info({table})").fetchall():
        if r["notnull"] and r["dflt_value"] is None and not r["pk"] and r["name"] not in cells:
            cells[r["name"]] = 0 if r["type"].upper().startswith("INT") else T0 if r["name"] in ("created", "updated", "at", "queued") else ""
    n = c.execute(f"INSERT INTO {table}({', '.join(cells)}) VALUES ({', '.join('?' * len(cells))})", tuple(cells.values())).lastrowid
    c.commit()
    return n


def pc(c, name, ssh, **cells):
    put(c, "pc", name=name, ssh=ssh, **cells)


def setting(c, key, value):
    c.execute("INSERT OR REPLACE INTO setting(key, value, updated) VALUES (?,?,?)", (key, value if isinstance(value, str) else json.dumps(value, ensure_ascii=False), T0))
    c.commit()


def got(c, sql, *args):
    """행들 — 한 칸이면 값, 여럿이면 튜플."""
    rows = [tuple(r) for r in c.execute(sql, args)]
    return [r[0] for r in rows] if rows and len(rows[0]) == 1 else rows


def go(c, old="tw", new="w1", **kw):
    return hubturn.turn(c, old, new, **{"ssh_old": SSH, **kw})


def dump(c):
    """모든 표의 모든 행. 일의 값은 칸의 차례가 바뀔 수 있어 푼 뒤에 견준다."""
    out = {}
    for t in got(c, "SELECT name FROM sqlite_master WHERE type='table'"):
        if t.startswith("search_"):          # 검색이 따라잡을 쪽지. 고친 만큼 는다
            continue
        rows = []
        for r in c.execute(f'SELECT * FROM "{t}"'):
            d = dict(r)
            for k in ("payload", "result", "detail", "more", "value"):
                if isinstance(d.get(k), str) and d[k][:1] in ("{", "["):
                    d[k] = json.dumps(json.loads(d[k]), sort_keys=True)
            rows.append(repr(sorted(d.items())))
        out[t] = sorted(rows)
    return out


# ── 칸의 표 ─────────────────────────────────────────────────────────────────

def test_PC_이름이_드는_칸은_모두_표에_있다(db):
    """새 칸을 더하고 `tracker.PC_CELLS` 에 안 적으면 관제소를 옮길 때 그 칸만 옛 뜻으로 남는다.
    정수 칸은 이름이 들 수 없어 안 본다 — `glance_phone.pc` 는 그 폰이 PC 부하를 보이나(0·1)다(이슈 #20895)."""
    for f in (v for k, v in vars(teamschema).items() if k.startswith("ensure_")):         # 팀에 들 때 서는 표도 본다
        f(db)
    named = re.compile(r"pc|\w+_pc|pc_\w+|home|\w+_home|moved_to")
    have = {(t, r["name"]) for t in got(db, "SELECT name FROM sqlite_master WHERE type='table'") for r in db.execute(f'PRAGMA table_info("{t}")')
            if named.fullmatch(r["name"]) and "INT" not in r["type"].upper()}
    assert have == set(tracker.PC_CELLS)


# ── 맞바꾸기 ────────────────────────────────────────────────────────────────

PLAIN = [k for k, v in tracker.PC_CELLS.items() if v == "hub"]


@pytest.mark.parametrize("table,cell", PLAIN, ids=".".join)
def test_관제소와_새_관제소가_한번에_맞바뀌고_셋째는_그대로다(conn, table, cell):
    keys = {"repo": "key", "bg_launch": "bg_id", "launch_ask": "did", "show": "key"}
    key = keys.get(table, "id")
    for i, name in enumerate(("", "w1", "w2", "", "w1")):
        put(conn, table, **{key: i + 1 if key in ("id", "did") else f"k{i}", cell: name, **({"target": f"/srv/{i}"} if table == "show" else {}),
                            **({"issue_id": i + 1} if table == "pc_move" else {})})
    out = go(conn)
    assert got(conn, f"SELECT {cell} FROM {table} ORDER BY {key}") == ["tw", "", "w2", "tw", ""]
    assert out["cells"][f"{table}.{cell}"] == 4


def test_안_옮긴_회차의_갈_곳은_빈_글_그대로다(conn):
    for at, to in (("", ""), (T1, ""), (T1, "w1"), (T1, "w2")):
        put(conn, "issue_session", issue_id=1, tmux="t", moved_at=at, moved_to=to)
    go(conn)
    assert got(conn, "SELECT moved_to FROM issue_session ORDER BY id") == ["", "tw", "", "w2"]


def test_갈_곳을_안_정한_옮김은_안_정한_채다(conn):
    first = json.dumps({"first": True})
    for i, (done, to, more) in enumerate((("", "", ""), (T1, "", ""), (T1, "w1", "{}"), (T1, "w2", "{}"), (T1, "", first), (T1, "", "깨진 글"))):
        put(conn, "pc_move", pc="w2", issue_id=i, done_at=done, to_pc=to, more=more)
    for i in (1, 4):                    # 1 은 관제소 PC 로 옮긴 것, 4 는 거두고 안 정한 것
        put(conn, "issue_session", issue_id=i, tmux="t", pc="w2", moved_at=T1, moved_to="")
    go(conn)
    assert got(conn, "SELECT to_pc FROM pc_move ORDER BY issue_id") == ["", "tw", "", "w2", "", "tw"]
    assert got(conn, "SELECT moved_to FROM issue_session ORDER BY issue_id") == ["tw", ""]


def test_옮긴_장부의_글에_든_PC_도_뒤집힌다(conn):
    """`more.src` 는 하던 워크트리가 있는 PC(`pcmove._source`), `more.skip` 은 거듭 답이 없던 PC 다. 틀리면 엉뚱한 PC 에서 가져온다."""
    for i, more in enumerate(({"src": "", "path": "/srv/a"}, {"src": "w1"}, {"src": "w2"}, {"path": "/srv/b"}, {"skip": ["", "w1", "w2"], "n": 2})):
        put(conn, "pc_move", pc="w2", issue_id=i, done_at=T1 if i < 4 else "", to_pc="w2", more=json.dumps(more))
    put(conn, "pc_move", pc="w2", issue_id=9, more="깨진 글")
    go(conn)
    rows = got(conn, "SELECT more FROM pc_move ORDER BY issue_id")
    assert [json.loads(r) for r in rows[:4]] == [{"src": "tw", "path": "/srv/a"}, {"src": ""}, {"src": "w2"}, {"path": "/srv/b"}]
    assert set(json.loads(rows[4])["skip"]) == {"tw", "", "w2"} and rows[5] == "깨진 글"


def test_자리를_기다리는_무거운_실행의_빈_칸은_그대로다(conn):
    for name in ("", "tw", "w1", "w2"):
        put(conn, "pc_run", pc=name, repo="aa", kind="test", caller="c")
    go(conn)
    assert got(conn, "SELECT pc FROM pc_run ORDER BY id") == ["", "tw", "w1", "w2"], "이 표의 빈 칸은 「아직 못 받았다」이고 관제소 PC 도 이름이다"


def test_결과를_기다리는_배치_줄은_부탁을_받은_장부를_따라간다(conn):
    for name, far, detail in (("", "", "됐다"), ("w1", "f1", "됐다"), ("w1", "f2", tracker.FAR_WAIT), ("w2", "f3", tracker.FAR_WAIT)):
        put(conn, "batch_run", job_id="j", pc=name, far_id=far, detail=detail)
    go(conn)
    assert got(conn, "SELECT pc FROM batch_run ORDER BY id") == ["tw", "", mirror.LOOP, "w2"], "빈 글이면 기다리는 줄로 안 읽혀 영영 「도는 중」이다"
    go(conn, "w1", "tw", ssh_old="")
    assert got(conn, "SELECT pc FROM batch_run ORDER BY id") == ["", "w1", "w1", "w2"]


# ── 유일 칸 ─────────────────────────────────────────────────────────────────

def test_같은_대상의_링크는_부딪치지_않고_맞바뀐다(conn):
    for key, name in (("a", ""), ("b", "w1"), ("c", "w2")):
        put(conn, "show", key=key, pc=name, target="/srv/x")
    out = go(conn)
    assert got(conn, "SELECT key, pc FROM show ORDER BY key") == [("a", "tw"), ("b", ""), ("c", "w2")] and out["dropped"] == []


def test_옛_이름으로_적힌_같은_링크는_하나만_남는다(conn):
    put(conn, "show", key="now", pc="", target="/srv/x")
    put(conn, "show", key="stale", pc="tw", target="/srv/x")
    put(conn, "show", key="alone", pc="tw", target="/srv/y")
    out = go(conn)
    assert got(conn, "SELECT key, pc FROM show ORDER BY key") == [("alone", "tw"), ("now", "tw")] and out["dropped"] == ["show stale"]


def test_지금의_옮김은_PC_와_이슈마다_하나로_남는다(conn):
    for name, back in (("", ""), ("w1", ""), ("tw", ""), ("tw", T2)):
        put(conn, "pc_move", pc=name, issue_id=7, back_at=back)
    go(conn)
    assert got(conn, "SELECT pc FROM pc_move WHERE back_at='' ORDER BY id") == ["tw", ""]
    assert len(got(conn, "SELECT id FROM pc_move")) == 4


# ── 저장소의 자리 ───────────────────────────────────────────────────────────

def repo(c, who, key, path, **cells):
    put(c, "executor_repo", executor_id=who, repo_key=key, local_path=path, **cells)


def places(c):
    return {(e, k): p for e, k, p in got(c, "SELECT executor_id, repo_key, local_path FROM executor_repo")}


def test_저장소마다_잰_선언은_그_PC_를_따라간다(conn):
    repo(conn, "local", "aa", "/srv/aa", trusted=1, manifest_text="hub")
    repo(conn, "pc:w1", "aa", "/srv/aa", trusted=1, manifest_text="w1")
    repo(conn, "pc:w2", "aa", "/srv/aa", manifest_text="w2")
    before = dump(conn)["executor_repo"]
    out = go(conn)
    assert dict(got(conn, "SELECT executor_id, manifest_text FROM executor_repo")) == {"local": "w1", "pc:tw": "hub", "pc:w2": "w2"} and out["repos"] == []
    go(conn, "w1", "tw", ssh_old="")
    assert dump(conn)["executor_repo"] == before


def test_옛_자리로_남은_선언의_자리는_관제소의_것을_따른다(conn):
    """작업자의 선언 행은 다음에 잴 때 관제소의 자리로 다시 묶인다(`config._own_executor`) — 그 앞에 옮겨도 옛 자리가 되살아나지 않는다."""
    repo(conn, "local", "aa", "/srv/aa", trusted=1)
    repo(conn, "pc:w1", "aa", "/srv/gone", trusted=1, manifest_sha="s1")
    go(conn)
    assert got(conn, "SELECT executor_id, local_path, manifest_sha FROM executor_repo ORDER BY executor_id") == [("local", "/srv/aa", ""), ("pc:tw", "/srv/aa", "")]


def test_새_관제소에_자리가_안_적힌_저장소도_사라지지_않는다(conn):
    """`local` 행이 없으면 그 저장소가 화면과 명령에서 사라진다."""
    repo(conn, "local", "aa", "/srv/aa", trusted=1, manifest_ok=1)
    before = got(conn, "SELECT * FROM executor_repo")
    out = go(conn)
    assert places(conn)[("local", "aa")] == "/srv/aa" and out["repos"] == ["aa"]
    go(conn, "w1", "tw", ssh_old="")
    assert got(conn, "SELECT * FROM executor_repo") == before


def test_그_PC_에만_따로_묶은_자리가_이긴다(conn):
    repo(conn, "local", "aa", "/srv/tw/aa", trusted=1)
    repo(conn, "w1", "aa", "/srv/w1/own")
    before = got(conn, "SELECT * FROM executor_repo ORDER BY executor_id")
    go(conn)
    assert places(conn)[("local", "aa")] == "/srv/w1/own" and places(conn)[("tw", "aa")] == "/srv/tw/aa"
    go(conn, "w1", "tw", ssh_old="")
    assert got(conn, "SELECT * FROM executor_repo ORDER BY executor_id") == before


def test_새_관제소에만_있던_저장소도_자리를_얻는다(conn):
    repo(conn, "pc:w1", "bb", "/srv/w1/bb")
    go(conn)
    assert places(conn) == {("local", "bb"): "/srv/w1/bb"}


# ── 등록 표 ─────────────────────────────────────────────────────────────────

def reg(c, name):
    r = got(c, "SELECT ssh, jobs, session_slots FROM pc WHERE name=?", name)
    return r[0] if r else None


def test_두_행이_자리를_바꾸고_나머지_칸은_그_PC_의_것이다(conn):
    conn.execute("UPDATE pc SET off_until=-1, off_by='me', off_at=? WHERE name='tw'", (T0,))
    pc(conn, "w3", "me@w3", jobs="session", session_slots=1, leaving='{"at": 1}')
    keep = "SELECT name, slots, on_mode, rank, only_on_power, only_on_net, wd_dir, off_until, off_by, off_at, leaving FROM pc ORDER BY name"
    before, whole = got(conn, keep), dump(conn)["pc"]
    go(conn, seats=9)
    assert (reg(conn, "tw"), reg(conn, "w1"), reg(conn, "w2")) == ((SSH, "session", 9), ("local", "run", 0), ("me@w2", "session", 3))
    assert got(conn, keep) == before and hubturn.hub_name(conn) == "w1"
    go(conn, "w1", "tw", ssh_old="")
    assert dump(conn)["pc"] == whole


def test_자리를_안_주면_관제소의_동시_상한에서_받는다(conn):
    import defaults
    go(conn)
    n = reg(conn, "tw")[2]
    assert n >= defaults.get(conn, "launch.queue_cap") + defaults.get(conn, "launch.spawn_cap") > 0, "작업자의 0 은 안 받는다라 옮긴 날부터 아무것도 안 뜬다"


def test_새_관제소가_세션도_받게_할_수_있다(conn):
    go(conn, sessions=True)
    assert reg(conn, "w1") == ("local", "session", 4)


def test_새_관제소의_무거운_실행만은_고른_것이다(conn):
    import pcpick
    go(conn)
    assert tracker.setting_get(conn, pcpick.PLANTED), "표지가 없으면 처음 값으로 읽혀 거기에 세션이 뜬다"


def test_관제소의_행이_없으면_심고_돌아오면_걷는다(conn):
    conn.execute("DELETE FROM pc WHERE name='tw'")
    conn.commit()
    before = dump(conn)
    go(conn)
    assert reg(conn, "tw")[:2] == (SSH, "session")
    go(conn, "w1", "tw", ssh_old="")
    assert dump(conn) == before


def test_손으로_더한_PC_와_같은_이름이면_안_심는다(conn):
    conn.execute("DELETE FROM pc WHERE name='tw'")
    put(conn, "pc_link", name="tw", kind="linux", host="h", port=22, user="", memo="", rank=1, created=T1, updated=T1)
    conn.commit()
    before = dump(conn)
    with pytest.raises(hubturn.Refused, match="PC 에 붙기"):
        go(conn)
    assert dump(conn) == before


def test_사본_PC_가_새_관제소면_옛_관제소로_바뀐다(conn):
    setting(conn, "copy.pc", "w1")
    assert go(conn)["copy_pc"] == "tw" and tracker.setting_get(conn, "copy.pc") == "tw"
    go(conn, "w1", "tw", ssh_old="")
    assert tracker.setting_get(conn, "copy.pc") == "w1"


def test_사본_PC_가_셋째면_그대로다(conn):
    setting(conn, "copy.pc", "w2")
    assert go(conn)["copy_pc"] == "" and tracker.setting_get(conn, "copy.pc") == "w2"


@pytest.mark.parametrize("old,new,kw,word", [
    ("tw", "tw", {}, "이미"), ("tw", "w9", {}, "등록 안 된"), ("w2", "w1", {}, "tw"), ("tw", "", {}, "이름이 아니다"), ("tw", mirror.LOOP, {}, "이름이 아니다"),
    ("tw", "w1", {"ssh_old": ""}, "ssh"), ("tw", "w1", {"ssh_old": "local"}, "ssh"), ("tw", "w1", {"ssh_old": "me@w2"}, "w2")])
def test_못_뒤집으면_말하고_그대로다(conn, old, new, kw, word):
    before = dump(conn)
    with pytest.raises(hubturn.Refused, match=word):
        go(conn, old, new, **kw)
    assert dump(conn) == before and not conn.in_transaction


@pytest.mark.parametrize("who", ["tw", "w1"])
def test_세션을_정리하는_중인_PC_는_안_뒤집는다(conn, who):
    conn.execute("UPDATE pc SET leaving='{\"at\": 1}' WHERE name=?", (who,))
    conn.commit()
    assert who in hubturn.why_not(conn, "tw", "w1")
    with pytest.raises(hubturn.Refused):
        go(conn)


@pytest.mark.parametrize("name", ["hub", "origin"])
def test_작업자가_못_쓰는_이름의_관제소는_안_뒤집는다(conn, name):
    """등록은 다른 PC 에 이 이름을 안 준다(`pcs.validate`) — 저장소 합치기가 그 이름을 관제소와 GitHub 으로 읽는다."""
    conn.execute("UPDATE pc SET name=? WHERE name='tw'", (name,))
    conn.commit()
    assert name in hubturn.why_not(conn, name, "w1")


def test_열린_트랜잭션_안에서는_안_뒤집는다(conn):
    conn.execute("INSERT INTO setting(key, value, updated) VALUES ('x', '1', '')")
    with pytest.raises(hubturn.Refused):
        go(conn)
    assert conn.in_transaction, "부르는 쪽의 쓰기를 버리지 않는다"
    conn.commit()
    assert hubturn.hub_name(conn) == "tw" and tracker.setting_get(conn, "x") == "1"


@pytest.mark.parametrize("step", ["registry", "cells", "moves", "repos", "work", "waits", "settings", "keep"])
def test_도중에_지면_아무것도_안_바뀐다(conn, monkeypatch, step):
    fill(conn)
    before = dump(conn)
    real = getattr(hubturn._Turn, step)

    def dies(self, *a):
        real(self, *a)
        raise OSError("디스크")
    monkeypatch.setattr(hubturn._Turn, step, dies)
    with pytest.raises(OSError):
        go(conn)
    assert dump(conn) == before and not conn.in_transaction


# ── 일 ──────────────────────────────────────────────────────────────────────

def job(c, kind, state, payload, created=T1, result="{}", **kw):
    return put(c, "work", kind=kind, state=state, executor_id="local", created=created, updated=created, payload=json.dumps(payload, ensure_ascii=False),
               result=result if isinstance(result, str) else json.dumps(result), **kw)


def load(c, n, cell="payload"):
    return json.loads(got(c, f"SELECT {cell} FROM work WHERE id=?", n)[0])


def test_부탁으로_보낸_일은_장부가_있는_PC_를_따라간다(conn):
    ids = [job(conn, "launch", st, {"pc": name, "ask": "a" * 32}) for st in ("uncertain", "done") for name in ("w1", mirror.LOOP, "w2")]
    go(conn)
    assert [load(conn, n)["pc"] for n in ids] == [mirror.LOOP, "tw", "w2"] * 2, "빈 글이면 정산이 그 행을 영영 건너뛴다"
    assert all(load(conn, n)["ask"] == "a" * 32 for n in ids), "번호가 바뀌면 그 PC 가 모르는 일이 된다"


def test_결과에_적힌_PC_도_뒤집힌다(conn):
    far = job(conn, "launch", "done", {"pc": "w1", "ask": "a"}, result={"id8": "1" * 8, "pc": "w1"})
    other = job(conn, "launch", "done", {"pc": "w2", "ask": "a"}, result={"id8": "2" * 8, "pc": "w2"})
    go(conn)
    assert load(conn, far, "result")["pc"] == "" and load(conn, other, "result")["pc"] == "w2"


def test_관제소가_스스로_띄우던_것은_옛_관제소에서_찾는다(conn):
    mine = job(conn, "launch", "started", {"display": "#1 1회 일"})
    stop, done, waits = job(conn, "stop", "started", {"bg_id": "1" * 8}), job(conn, "launch", "done", {"display": "x"}), job(conn, "launch", "queued", {"display": "y"})
    stale = job(conn, "launch", "started", {"display": "z"}, created="2026-08-01T00:00:00")
    out = go(conn)
    assert load(conn, mine)["pc"] == "tw" and load(conn, mine)["ask"]
    assert out["work"] == [mine] and not any("pc" in load(conn, n) for n in (stop, done, waits, stale)), "묵은 행에 PC 를 적으면 정산과 빼기가 산 일로 읽는다"


@pytest.mark.parametrize("kind", ["launch", "resume"])
def test_관제소가_스스로_하던_일은_장부에_없다고_안_한_것이_아니다(conn, monkeypatch, kind):
    """그 PC 는 이 일을 부탁받은 적이 없어 늘 「모르는 번호」라 한다. 뜨자마자 끝난 세션이면 산 목록에도 없다."""
    import errand
    import sessguard
    import work
    n = job(conn, kind, "uncertain", {"display": "#1 1회 일", "session_id": "s"}, created=work._now(-7200), issue_id=None)
    go(conn)
    row = next(r for r in work.unsure_asks(conn, errand.KINDS, work._now(-errand.KEEP_SEC)) if r["id"] == n)
    monkeypatch.setattr(errand, "ask_what", lambda pc, ask: ("none", {}))
    monkeypatch.setattr(errand, "_no_road", lambda c, pc: ("", False))
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: [])
    told, undone = [], []
    said = errand._settle_one(conn, row, lambda r, g: None, lambda r, pc, why: told.append(why), lambda r, pc, why: undone.append(pc), set())
    assert "모른다" in said and told and undone == []


def test_옛_집에서_착지한_머지를_옛_집의_이름으로_찾는다(conn):
    import merge_worker
    w = job(conn, "merge_local", "done", {"repo": "aa", "mr": 1})
    put(conn, "merge_request", issue_id=1, repo="aa", branch="b", state="merged", work_id=w)
    there = job(conn, "merge_local", "done", {"repo": "aa", "mr": 2, "home": "w1"})
    go(conn)
    assert [r["work_id"] for r in merge_worker.landed_by(conn, "aa", "tw")] == [w] and "home" not in load(conn, there)


# ── 기다림과 설정 ────────────────────────────────────────────────────────────

def wait(c, iid, **detail):
    return put(c, "session_event", at=T1, kind=tracker.PC_WAIT_EV, issue_id=iid, detail=json.dumps({"round": {"at": T1}, **detail}, ensure_ascii=False))


def test_기다리던_PC_도_뒤집힌다(conn):
    import farwait
    for iid, d in ((1, {"pc": "w1"}), (2, {"pc": "w2"}), (3, {}), (4, {})):
        wait(conn, iid, **d)
    put(conn, "pc_move", pc="w2", issue_id=4, done_at=T1, to_pc="", more='{"src": "w2"}')
    go(conn)
    assert [farwait.read(conn, i).pc for i in (1, 2, 3, 4)] == ["", "w2", "", "tw"], "3 은 모르는 채, 4 는 관제소 PC 로 옮긴 이슈다"
    assert all(farwait.read(conn, i).round for i in (1, 2, 3, 4))


def test_값에_집이_든_설정이_뒤집힌다(conn):
    setting(conn, "merge.unpushed.7", {"repo": "aa", "home": ""})
    setting(conn, "repo.home_taken.aa", {"from": ["w1", "w2"], "to": "", "at": 1, "base": "b"})
    setting(conn, "repo.home_found.aa", {"from": [""], "to": "w1", "at": 1, "apart": None, "lost": [3]})
    setting(conn, "repo.home_stuck.aa", {"pc": "w2", "tie": "t", "why": "", "whys": {"": "꽉 찼다", "w1": "안 닿는다"}})
    go(conn)
    val = lambda k: json.loads(tracker.setting_get(conn, k))  # noqa: E731
    assert val("merge.unpushed.7") == {"repo": "aa", "home": "tw"}
    assert val("repo.home_taken.aa") == {"from": ["", "w2"], "to": "tw", "at": 1, "base": "b"}
    assert (val("repo.home_found.aa")["from"], val("repo.home_found.aa")["to"]) == (["tw"], "")
    assert val("repo.home_stuck.aa")["whys"] == {"tw": "꽉 찼다", "": "안 닿는다"} and val("repo.home_stuck.aa")["pc"] == "w2"


def test_이름으로_적힌_설정은_그대로고_못_읽는_것은_말한다(conn):
    names = {"farwait.told": {"w1": T1}, "farwait.lacks": {"w1": {"aa/takes": {"at": 1, "told": True}}}, "pc.left.w2": T1, "repo.home_left.w2.aa": {"at": 1}}
    for k, v in names.items():
        setting(conn, k, v)
    setting(conn, "repo.home_taken.bb", "깨진 글")
    setting(conn, "repo.home_left.w1.cc", {"at": 1})
    out = go(conn)
    assert {k: tracker.setting_get(conn, k) for k in names} == {k: v if isinstance(v, str) else json.dumps(v, ensure_ascii=False) for k, v in names.items()}
    assert tracker.setting_get(conn, "repo.home_taken.bb") == "깨진 글"
    assert any("repo.home_taken.bb" in x for x in out["notes"]) and any("cc" in x for x in out["notes"])


# ── 갔다가 돌아오기 ──────────────────────────────────────────────────────────

def fill(c):
    """운영 DB 의 모양 — 거의 모두 관제소의 것이고, 셋째와 새 관제소의 것이 조금 섞인다."""
    from collections import Counter
    n = Counter()
    for name in ("", "", "", "w1", "w2"):
        n["i"] += 1
        i = n["i"]
        put(c, "issue_session", issue_id=i, tmux=f"#{i} 1회 일", bg_id=f"{i:08x}", claude_sid=f"s{i}", pc=name, created=T0)
        put(c, "issue_session", issue_id=i, tmux="t", pc=name, moved_at=T1, moved_to={"": "w2", "w1": "", "w2": "w1"}[name], created=T0)
        put(c, "bg_launch", bg_id=f"{i:08x}", at=T0, pc=name)
        put(c, "launch_sched", issue_id=i, at=T2, pc=name)
        put(c, "launch_ask", did=i, issue_id=i, pc=name)
        put(c, "merge_request", issue_id=i, repo="aa", branch=f"b{i}", pc=name, state="merged", work_id=job(c, "merge_local", "done", {"mr": i, **({"home": name} if name else {})}))
        put(c, "repo", key=f"r{i}", base="main", home=name)
        put(c, "show", key=f"k{i}", kind="file", target="/srv/same" if i > 2 else f"/srv/{i}", pc=name)
        put(c, "batch_run", job_id="j", at=T0, pc=name, far_id=f"f{i}" if name else "", detail=tracker.FAR_WAIT if i > 3 else "됐다")
        put(c, "pc_run", pc=name, src_pc=name, repo="aa", kind="test", caller="c")
        put(c, "pc_move", pc=name, issue_id=i, to_pc={"": "w2", "w1": "", "w2": "w1"}[name], done_at=T1 if i > 1 else "", more=json.dumps({"src": name, "skip": ["", "w2"]}))
        repo(c, "local", f"r{i}", f"/srv/r{i}", trusted=1)
        for kind, st in (("launch", "uncertain"), ("resume", "done"), ("chat", "uncertain")):
            job(c, kind, st, {"pc": name, "ask": f"a{i}"} if name else {"display": f"d{i}"}, result={"pc": name} if name and st == "done" else "{}")
        wait(c, i, **({"pc": name} if name else {}))
        put(c, "term_log", pc=name, opened=T0)
    put(c, "pc_move", pc="w2", issue_id=99, done_at=T1, more='{"first": true, "src": "w2"}')
    put(c, "issue_session", issue_id=99, tmux="t", pc="w2", moved_at=T1)
    repo(c, "pc:w1", "r1", "/srv/r1", manifest_text="w1")
    repo(c, "pc:w2", "r2", "/srv/r2")
    repo(c, "w1", "r3", "/srv/w1/r3")
    job(c, "launch", "started", {"display": "#1 1회 일"})
    job(c, "launch", "started", {"display": "묵었다"}, created="2026-08-01T00:00:00")
    job(c, "launch", "uncertain", {"pc": mirror.LOOP, "ask": "b"})
    setting(c, "merge.unpushed.7", {"repo": "aa", "home": ""})
    setting(c, "repo.home_taken.aa", {"from": ["w1", ""], "to": "w2", "at": 1})
    setting(c, "copy.pc", "w1")
    c.commit()


def test_갔다가_돌아오면_처음과_같다(conn):
    fill(conn)
    before = dump(conn)
    go(conn, seats=7)
    there = dump(conn)
    # 이름으로만 적는 표(`term_log` — 터미널 연 기록, 이슈 #20898)는 붙은 PC 의 이름 그대로라 옮겨도 안 바뀐다
    turned = {t for (t, _c), v in tracker.PC_CELLS.items() if v != "name"}
    assert {t for t in before if before[t] != there[t]} >= turned
    assert before["term_log"] == there["term_log"]
    assert json.loads(tracker.setting_get(conn, hubturn.KEPT))["to"] == "w1"
    out = go(conn, "w1", "tw", ssh_old="", sessions=None)
    now = dump(conn)
    assert {t: (set(before[t]) ^ set(now[t])) for t in before if before[t] != now[t]} == {}
    assert out["back"] and not tracker.setting_get(conn, hubturn.KEPT)


def test_옮긴_동안_생긴_행은_거기서_생긴_것이_된다(conn):
    fill(conn)
    before = dump(conn)
    go(conn)
    put(conn, "issue_session", issue_id=50, tmux="t", bg_id="5" * 8, pc="", created="2099-01-01T00:00:00")
    put(conn, "issue_session", issue_id=51, tmux="t", bg_id="6" * 8, pc="tw", created="2099-01-01T00:00:00")
    put(conn, "repo", key="new", base="main", home="")
    repo(conn, "local", "new", "/srv/new", trusted=1)
    far, own = job(conn, "launch", "uncertain", {"pc": "tw", "ask": "c"}), job(conn, "launch", "started", {"display": "#50 1회 일"})
    out = go(conn, "w1", "tw", ssh_old="")
    assert got(conn, "SELECT pc FROM issue_session WHERE issue_id IN (50, 51) ORDER BY issue_id") == ["w1", ""]
    assert got(conn, "SELECT home FROM repo WHERE key='new'") == ["w1"] and places(conn)[("local", "new")] == "/srv/new" and out["repos"] == ["new"]
    assert load(conn, far)["pc"] == mirror.LOOP and load(conn, own)["pc"] == "w1"
    assert reg(conn, "w1")[:2] == ("me@w1", "session"), "거기서 뜬 세션을 이으려면 세션 PC 여야 한다"
    now = dump(conn)
    assert all(set(before[t]) <= set(now[t]) for t in before if t not in ("sqlite_sequence", "setting")), "앞의 행은 모두 처음대로다"


def test_무거운_실행만_맡던_PC_에서_관제소가_세션을_띄웠으면_세션_PC_로_남는다(conn):
    conn.execute("UPDATE pc SET jobs='run', session_slots=0 WHERE name='w1'")
    conn.commit()
    go(conn, sessions=True)
    put(conn, "issue_session", issue_id=50, tmux="t", bg_id="5" * 8, pc="", created="2099-01-01T00:00:00")
    go(conn, "w1", "tw", ssh_old="")
    ssh, jobs, seats = reg(conn, "w1")
    assert (ssh, jobs) == ("me@w1", "session") and seats > 0


def test_셋째로_옮겨_가도_이어진다(conn):
    fill(conn)
    go(conn)
    go(conn, "w1", "w2", ssh_old="")
    assert (reg(conn, "tw")[0], reg(conn, "w1")[0], reg(conn, "w2")[0]) == (SSH, "me@w1", "local")
    assert got(conn, "SELECT pc FROM issue_session WHERE issue_id=? AND moved_at=''", 1) == ["tw"]
    assert got(conn, "SELECT pc FROM issue_session WHERE issue_id=? AND moved_at=''", 4) == ["w1"]
    assert got(conn, "SELECT pc FROM issue_session WHERE issue_id=? AND moved_at=''", 5) == [""]


# ── 격리 ────────────────────────────────────────────────────────────────────

def moved(c, iid, name, back="", done=T1, bg=""):
    if bg:
        put(c, "issue_session", issue_id=iid, tmux="t", bg_id=bg, claude_sid=f"s-{bg}", pc=name, moved_at=done)
    put(c, "pc_move", pc=name, issue_id=iid, done_at=done, back_at=back)


def test_아직_못_돌아온_PC_의_옮긴_세션만_격리한다(conn):
    moved(conn, 1, "w2", bg="1" * 8)
    put(conn, "issue_session", issue_id=1, tmux="t", bg_id="9" * 8, pc="w2")       # 옮긴 표시가 없는 것
    moved(conn, 2, "w1", back=T2, bg="2" * 8)                                       # 돌아왔다. 세션 행의 표시는 남는다
    moved(conn, 3, "gone", bg="3" * 8)                                              # 등록에서 지웠다
    put(conn, "pc_move", pc="w1", issue_id=4, choice="wait")                        # 고르기만 했다
    want = {"w2": [{"sid": "", "bg": "", "issue": 1}, {"sid": "s-" + "1" * 8, "bg": "1" * 8, "issue": 1}]}
    assert hubturn.quarantined(conn) == want
    go(conn)
    assert hubturn.quarantined(conn) == want


def test_떴는지_모르는_띄우기도_이슈로_찾게_격리한다(conn):
    """세션 행이 없어도 그 PC 에 떠 있을 수 있다 — 번호 없는 줄이 없으면 돌아온 PC 에서 새 회차와 함께 돈다."""
    moved(conn, 5, "w2")
    assert hubturn.quarantined(conn) == {"w2": [{"sid": "", "bg": "", "issue": 5}]}


def test_비우고_뺀_PC_는_격리하지_않는다(conn):
    moved(conn, 1, "w2", bg="1" * 8)
    setting(conn, "pc.left.w2", T2)
    assert hubturn.quarantined(conn) == {}
    moved(conn, 2, "w2", done="2026-12-20T13:00:00", bg="2" * 8)                    # 다시 더한 뒤에 끊겨 옮긴 것
    assert [s["issue"] for s in hubturn.quarantined(conn)["w2"]] == [2, 2]


def test_집만_넘겨주고_끊긴_PC_도_격리한다(conn):
    setting(conn, "repo.home_left.w2.aa", {"at": 1})
    assert hubturn.quarantined(conn) == {"w2": []}


def test_격리의_재료를_그대로_적을_수_있다(conn, tmp_path, monkeypatch):
    import quarantine
    import wdhome
    monkeypatch.setenv(wdhome.ENV, str(tmp_path / "wd"))
    moved(conn, 1, "w2", bg="1" * 8)
    for name, rows in hubturn.quarantined(conn).items():
        quarantine.add(name, rows, target="me@w2")
    assert len(quarantine.read("w2")["sids"]) == 2


# ── 번호 건너뛰기 ────────────────────────────────────────────────────────────

def test_번호를_내는_표를_모두_건너뛴다(db):
    teamschema.ensure_tables(db)
    iid = tracker.create(db, "일", size="M")
    out = hubturn.skip(db, 10)
    auto = got(db, "SELECT name FROM sqlite_master WHERE type='table' AND sql LIKE '%AUTOINCREMENT%'")
    assert set(out["tables"]) == set(auto) and {"sync_outbox", "issue", "issue_log", "issue_decision", "work"} <= set(auto)
    assert out["step"] == 1000 and tracker.create(db, "다음", size="M") >= iid + 1000
    seqs = dict(got(db, "SELECT name, seq FROM sqlite_sequence"))
    assert all(seqs[t] >= 1000 for t in auto), "행이 없던 표에도 사라진 10분에 첫 행이 섰을 수 있다"


@pytest.mark.parametrize("minutes,step", [(0, 1000), (30, 1000), (60, 4000), (-5, 1000)])
def test_사본이_묵은_만큼_더_건너뛴다(db, minutes, step):
    assert hubturn.skip(db, minutes)["step"] == step


def test_팀에_든_관제소의_번호는_팀_번호대에_안_든다(db):
    import teamrange
    setting(db, teamrange.RANGES_KEY, {t: [1, n] for t, n in teamrange.CEILINGS.items()})
    out = hubturn.skip(db, 10)
    assert all(out["tables"][t] > n for t, n in teamrange.CEILINGS.items()), "번호 자리가 안 올라 있어도 서버가 매기는 번호를 스스로 내지 않는다"


def test_이슈_상한이_있는_사이트에서도_새_이슈를_만들_수_있다(db, monkeypatch):
    import config
    monkeypatch.setattr(config, "issue_id_ceiling", lambda: 500)
    tracker.create(db, "일", size="M")
    assert hubturn.skip(db, 10)["short"] == ["issue"]
    assert tracker.create(db, "다음", size="M") <= 500


def ask(c, iid):
    did = tracker.add_decision(c, iid, title="물음", body="")
    return got(c, "SELECT seq FROM issue_decision WHERE id=?", did)[0]


def test_결정의_보이는_번호도_사라졌을_것을_건너뛴다(db):
    one, none = tracker.create(db, "일", size="M"), tracker.create(db, "결정이 없던 일", size="M")
    last = [ask(db, one) for _ in range(3)][-1]
    out = hubturn.skip(db, 10)
    assert out["floors"] == 2 and ask(db, one) == last + hubturn.SEQ_STEP + 1 and ask(db, one) == last + hubturn.SEQ_STEP + 2
    assert ask(db, none) > hubturn.SEQ_STEP, "처음 것이 사라졌을 수 있다"
    new = tracker.create(db, "뒤에 만든 일", size="M")
    assert ask(db, new) == 1


def test_팀_이슈의_임시_결정도_바닥을_넘는다(db):
    """서버에 못 닿을 때의 임시 결정은 1001 부터 센다(`tracker.add_decision`)."""
    import teamrange
    iid = tracker.create(db, "팀 일", size="M")
    setting(db, teamrange.RANGES_KEY, {t: [1, n] for t, n in teamrange.CEILINGS.items()})
    hubturn.skip(db, 10)
    assert int(tracker.setting_get(db, f"{tracker.SEQ_FLOOR}{iid}")) == 1000 + hubturn.SEQ_STEP


def test_오래전에_닫은_이슈에는_바닥을_안_적는다(db):
    old, fresh, now = (tracker.create(db, t, size="M") for t in ("옛", "갓 닫은", "열린"))
    db.execute("UPDATE issue SET state='done', updated='2026-01-01T00:00:00' WHERE id=?", (old,))
    db.execute("UPDATE issue SET state='done' WHERE id=?", (fresh,))
    db.commit()
    hubturn.skip(db, 10)
    assert {k for k in (old, fresh, now) if tracker.setting_get(db, f"{tracker.SEQ_FLOOR}{k}")} == {fresh, now}


def test_두_번_부르면_또_건너뛸_뿐_내려가지_않는다(db):
    iid = tracker.create(db, "일", size="M")
    a, b = hubturn.skip(db, 10), hubturn.skip(db, 10)
    assert all(b["tables"][t] > n for t, n in a["tables"].items()) and ask(db, iid) == 2 * hubturn.SEQ_STEP + 1


def test_건너뛰다_지면_아무것도_안_올랐다(db, monkeypatch):
    tracker.create(db, "일", size="M")
    before = dump(db)
    monkeypatch.setattr(hubturn, "_ago", lambda *a: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        hubturn.skip(db, 10)
    assert dump(db) == before and not db.in_transaction


# ── 산 목록에서 되살리기 ──────────────────────────────────────────────────────

def alive(n, name, **more):
    bg = f"{n:08x}"
    return {"sid": f"{bg}-0000-4000-8000-000000000000", "bg": bg, "kind": "bg", "spare": False, "started_at": 1766188800000 + n, "name": name, **more}


def rounds(c, iid):
    return got(c, "SELECT bg_id, pc, origin FROM issue_session WHERE issue_id=? ORDER BY id", iid)


def test_행이_없는_산_세션을_그_이슈의_회차로_적는다(conn):
    iid = tracker.create(conn, "일", size="M")
    tracker.add_session(conn, iid, "t", "s0", "0" * 8, auto_next=1, ctx_max=55, model="opus", effort="high", pc="w2")
    done, left = hubturn.adopt(conn, "w2", [alive(1, f"#{iid} 2회 일"), alive(2, f"#{iid}")])
    assert [d["bg"] for d in done] == ["00000001", "00000002"] and left == []
    assert rounds(conn, iid)[1:] == [("00000001", "w2", "launch"), ("00000002", "w2", "launch")]
    r = dict(conn.execute("SELECT * FROM issue_session WHERE id=?", (done[0]["row"],)).fetchone())
    assert (r["ctx_max"], r["model"], r["effort"], r["claude_sid"][:8]) == (55, "opus", "high", "00000001") and r["created"][:4] == "2025"
    assert got(conn, "SELECT pc FROM bg_launch WHERE bg_id='00000001'") == ["w2"], "원장에 없으면 끄는 자리가 남의 세션으로 본다"


def test_두_번_불러도_한_번이다(conn):
    iid = tracker.create(conn, "일", size="M")
    rows = [alive(1, f"#{iid} 1회 일")]
    hubturn.adopt(conn, "w2", rows)
    assert hubturn.adopt(conn, "w2", rows) == ([], []) and len(rounds(conn, iid)) == 1


@pytest.mark.parametrize("cell", ["sid", "bg"])
def test_어느_이슈에든_벌써_묶인_세션은_안_건드린다(conn, cell):
    iid, other = tracker.create(conn, "일", size="M"), tracker.create(conn, "딴 일", size="M")
    r = alive(1, f"#{iid} 1회 일")
    put(conn, "issue_session", issue_id=other, tmux="t", moved_at=T1, moved_to="w1", pc="w2", **{"claude_sid" if cell == "sid" else "bg_id": r[cell]})      # 끝나고 옮긴 회차여도
    assert hubturn.adopt(conn, "w2", [r]) == ([], []) and rounds(conn, iid) == []


@pytest.mark.parametrize("name", ["#{0}.3 답 보기", "#{0}번 이야기", "x #{0} 일", "#{0}-2 일", "{0} 일", "", "#" + "9" * 5000 + " 일", "#99999 1회 일"],
                         ids=["결정", "번", "가운데", "가지", "글자만", "이름없음", "긴수", "없는이슈"])
def test_이슈를_모르는_세션은_안_묶고_말한다(conn, name):
    iid = tracker.create(conn, "일", size="M")
    done, left = hubturn.adopt(conn, "w2", [alive(1, name.format(iid))])
    assert done == [] and [(x["bg"], bool(x["why"])) for x in left] == [("00000001", True)] and rounds(conn, iid) == []


def test_사람의_터미널과_예비와_배치_세션은_말하지_않는다(conn):
    iid = tracker.create(conn, "일", size="M")
    tracker.bg_launch_add(conn, "00000003", via="batch-x", pc="w2")
    rows = [alive(1, f"#{iid} 일", kind="interactive"), alive(2, "", spare=True), alive(3, "batch-x")]
    assert hubturn.adopt(conn, "w2", rows) == ([], [])


def test_닫힌_이슈에도_적고_상태는_그대로다(conn):
    iid = tracker.create(conn, "일", size="M")
    conn.execute("UPDATE issue SET state='done' WHERE id=?", (iid,))
    conn.commit()
    done, _ = hubturn.adopt(conn, "w2", [alive(1, f"#{iid} 1회 일")])
    assert len(done) == 1 and tracker.get(conn, iid)["state"] == "done"


def test_팀으로_올린_이슈의_세션은_새_번호에_묶인다(conn):
    import migrate
    old, new = tracker.create(conn, "일", size="M"), tracker.create(conn, "일", size="M")
    migrate.seal_one(conn, old, new, f"/issues/{new}")
    done, _ = hubturn.adopt(conn, "w2", [alive(1, f"#{old} 1회 일")])
    assert [d["issue"] for d in done] == [new] and rounds(conn, old) == [] and len(rounds(conn, new)) == 1


@pytest.mark.parametrize("name", ["", "tw"])
def test_관제소_PC_의_세션은_빈_글로_적는다(conn, name):
    iid = tracker.create(conn, "일", size="M")
    hubturn.adopt(conn, name, [alive(1, f"#{iid} 1회 일")])
    assert rounds(conn, iid) == [("00000001", "", "launch")]


def test_못_읽은_목록과_모르는_PC_는_거절한다(conn):
    for name, rows in (("w2", None), ("w9", [])):
        with pytest.raises(hubturn.Refused):
            hubturn.adopt(conn, name, rows)
