"""화면 목록 원천(이슈 #20485 6-1 판단 9·16·45) — 맞춤 규칙·짓기·내걸기·찾기."""
import html
import json

import pytest

import defaults
import findlist
import keytable
import mylinks_view
import settings_page
import tracker
import wtread
from helpers import sync_index


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _src(key, items, version=lambda c: "v1", setting="search.find.settings"):
    return findlist.Source(key, setting, "시험", "/settings", "설정", items, version, lambda c: len(items(c)))


def _entry(name):
    return findlist.Entry(name, name, "s", (findlist.norm(name), "", "", "", ""))


def test_norm_and_rank_follow_design():
    assert findlist.norm("Launch.CTX_max-a/b") == "launch ctx max a b"
    f = tuple(map(findlist.norm, ("세션 모델", "launch.model", "세션 발사 기본값", "opus sonnet", "발사할 때 쓰는 모델")))
    assert findlist.match_rank(findlist.words("모델"), f) == 0
    assert findlist.match_rank(findlist.words("sonnet"), f) == 3
    assert findlist.match_rank(findlist.words("모델 발사"), f) == 2      # 낱말마다 가장 앞 칸, 그중 가장 뒤
    assert findlist.match_rank(findlist.words("모델 없음"), f) is None
    assert findlist.match_rank([], f) == 0


def test_settings_source_has_fields_cards_and_skips_phone_card(conn):
    got = {e.at: e for e in findlist.SOURCES["settings"].items(conn)}
    e = got["launch.model"]
    assert e.title == defaults.spec("launch.model").label and e.sub.startswith("설정 · ")
    assert "sonnet" in e.fields[3]
    assert "sec-merge" in got and got["sec-merge"].sub == "설정 · 카드"
    assert "sec-stage" not in got and "sec-desk" not in got
    assert not [k for k in got if k.startswith("mark.")]           # 사본 콘솔은 팀 밖
    assert findlist.count(conn, "settings") == len(got)


def test_skipped_card_is_listed_only_while_it_stands(conn, monkeypatch):
    src = findlist.SOURCES["settings"]
    before = src.version(conn)
    assert "sec-skipped" not in {e.at for e in src.items(conn)} and not mylinks_view.skipped_card("TOK")
    monkeypatch.setattr(findlist, "_skipped", lambda: True)
    assert "sec-skipped" in {e.at for e in src.items(conn)} and src.version(conn) != before


def test_keys_and_batch_sources_use_landing_keys(conn):
    jid = tracker.batch_job_create(conn, "j1", "", "아침 점검")
    keys = findlist.SOURCES["keys"].items(conn)
    batch = findlist.SOURCES["batch"].items(conn)
    assert [e.at for e in keys] == [k for k, _r, _f in keytable.row_keys()]
    assert findlist.count(conn, "keys") == len(keys)
    assert all(e.at.startswith("job-") and e.sub == "배치" for e in batch)
    assert [e.title for e in batch if e.at == f"job-{jid}"] == ["아침 점검"]


def test_sync_rebuilds_only_on_version_change_and_search_counts():
    calls = []
    src = findlist.Source("t1", "search.find.settings", "시험", "/settings", "설정",
                          lambda c: calls.append(1) or [findlist.Entry(str(i), f"모델 {i}", "s", (f"모델 {i}", "", "", "", ""))
                                                        for i in range(12)],
                          lambda c: "v1", lambda c: 12)
    old = dict(findlist.SOURCES)
    try:
        findlist.SOURCES.clear()
        findlist.register(src)
        conn = tracker.connect()
        try:
            memo = {}
            assert findlist.sync(memo, conn) is True and findlist.sync(memo, conn) is False and len(calls) == 1
        finally:
            conn.close()
        (key, rows, n), = findlist.search("모델")
        assert key == "t1" and n == 12 and len(rows) == 8 and rows[0][0].at == "0"
        assert findlist.stale() is False
        findlist.mark_stale()
        assert findlist.stale() is True
    finally:
        findlist.SOURCES.clear()
        findlist.SOURCES.update(old)


def test_search_orders_by_rank_then_original():
    a, b, c = (findlist.Entry(k, k, "", f) for k, f in
               (("a", ("x", "", "", "", "모델")), ("b", ("모델", "", "", "", "")), ("c", ("모델", "", "", "", ""))))
    t = findlist.Table(0.0, {"k": (a, b, c), "none": (_entry("딴것"),)}, None)
    assert findlist.search("모델", table=t) == [("k", [(b, 0), (c, 0), (a, 4)], 3)]
    assert findlist.search("모델") == []                          # 내건 표가 없다


def test_register_refuses_the_same_key():
    with pytest.raises(ValueError):
        findlist.register(findlist.SOURCES["keys"])


def test_turning_a_source_off_drops_it(conn):
    memo = {}
    assert findlist.sync(memo, conn) is True
    assert tuple(findlist.current().entries) == findlist.enabled(conn) == ("customers", "settings", "keys", "batch")
    tracker.setting_set(conn, "search.find.keys", "0")
    assert findlist.sync(memo, conn) is True
    assert tuple(findlist.current().entries) == ("customers", "settings", "batch")


def test_one_failing_source_keeps_its_old_entries_and_is_retried(conn, monkeypatch):
    ver, boom = [1], [False]

    def items(_c):
        if boom[0]:
            raise RuntimeError("깨짐")
        return [_entry(f"가{ver[0]}")]
    monkeypatch.setattr(findlist, "SOURCES", {})
    findlist.register(_src("settings", items, lambda c: ver[0]))
    findlist.register(_src("keys", lambda c: [_entry(f"나{ver[0]}")], lambda c: ver[0]))
    memo = {}
    findlist.sync(memo, conn)
    findlist.publish(findlist.current()._replace(built_at=1.0))
    first = findlist.current().built_at
    ver[0], boom[0] = 2, True
    assert findlist.sync(memo, conn) is True
    t = findlist.current()
    assert [e.at for es in t.entries.values() for e in es] == ["가1", "나2"]
    assert t.error == "settings: RuntimeError: 깨짐"
    assert t.built_at == first                                   # 묵은 원천이 남아 있으니 시각도 지난 것이다(판단 51)
    boom[0] = False                                              # 버전이 그대로여도 진 회차는 다시 해 본다
    assert findlist.sync(memo, conn) is True and findlist.current().error is None
    assert findlist.current().entries["settings"][0].at == "가2"


def test_stale_clears_without_a_change_but_not_when_marked_midway(conn, monkeypatch):
    memo = {}
    findlist.sync(memo, conn)
    findlist.mark_stale()                                        # 같은 값을 다시 저장했다 — 지을 것이 없어도 알림은 걷힌다
    assert findlist.sync(memo, conn) is False and findlist.stale() is False
    monkeypatch.setattr(findlist, "SOURCES", {})
    findlist.register(_src("settings", lambda c: findlist.mark_stale() or []))
    findlist.sync(memo, conn)                                    # 짓는 도중에 온 알림은 다음 회차 몫이다
    assert findlist.stale() is True


def test_indexer_round_builds_the_table_over_the_read_only_connection(conn):
    """색인기의 연결(`namesrc._tracker_ro`)은 행이 튜플이다 — `tracker.batch_jobs` 의 `dict(r)` 가 여기서만 졌다(P19)."""
    jid = tracker.batch_job_create(conn, "j1", "", "읽기 전용 점검")
    sync_index(["names"])
    t = findlist.current()
    assert t is not None and t.error is None
    assert tuple(t.entries) == ("customers", "settings", "keys", "batch")
    assert f"job-{jid}" in {e.at for e in t.entries["batch"]}
    (key, rows, n), = findlist.search("읽기 전용 점검")
    assert key == "batch" and n == 1


def test_cards_match_the_rendered_cards():
    """`CARDS` 는 화면의 폼 밖 카드 그대로다 — 제목이 카드에 서고, 머리 글이 늘 같은 카드는 그 글도 그대로 선다."""
    page = settings_page.render_page("TOK")
    for cid, title, lead in settings_page.CARDS:
        if cid in ("sec-skipped", "sec-factory", "sec-door"):
            continue                                             # 할 말이 있을 때만, 발행하는 관제소에만, 문이 설 수 있는 곳에만 선다(`test_door_view`)
        card = page[page.index(f'id="{cid}"'):][:3000]
        assert html.escape(title) in card, cid
        if cid not in ("sec-menu", "sec-links", "relay-card"):
            assert html.escape(lead) in card, cid


def test_norm_strips_backticks_and_js_twin_agrees():
    """도움말의 코드 조각(백틱)은 빈칸이다 — 화면 스크립트(`NORM_JS`)가 질의를 같은 규칙으로 정규화한다(한 규칙)."""
    assert findlist.norm("`wait:slot` 으로 기다린다") == "wait:slot 으로 기다린다"
    from test_sessionchat_js import _node
    samples = ["Launch.CTX_max-a/b", "`wait:slot` 으로  기다린다", "  Opus(기본) ", "", "SONNET_4", "a`b`c", "세션 발사/기본값"]
    got = _node(f"var n = {findlist.NORM_JS}; console.log(JSON.stringify({json.dumps(samples, ensure_ascii=False)}.map(n)));")
    assert got == [findlist.norm(s) for s in samples]


def test_failing_version_does_not_stop_the_round(conn, monkeypatch):
    """버전 재기가 던져도 나머지 원천은 새것이고 「다시 짓는 중」은 걷힌다 — 그대로면 검색 창이 그 말을 영영 한다."""
    ver, boom, built = [1], [True], []

    def version(_c):
        if boom[0]:
            raise OSError("저장소 없음")
        return ver[0]
    monkeypatch.setattr(findlist, "SOURCES", {})
    findlist.register(_src("settings", lambda c: [_entry("가")], version))
    findlist.register(_src("keys", lambda c: built.append(1) or [_entry(f"나{ver[0]}")], lambda c: ver[0]))
    memo = {}
    findlist.mark_stale()
    assert findlist.sync(memo, conn) is True and findlist.stale() is False
    t = findlist.current()
    assert t.error == "settings: OSError: 저장소 없음" and t.entries["settings"] == ()
    assert [e.at for e in t.entries["keys"]] == ["나1"]
    findlist.mark_stale()
    assert findlist.sync(memo, conn) is False and findlist.stale() is False     # 같은 까닭으로 또 졌다
    assert len(built) == 1                                       # 진 원천 탓에 멀쩡한 원천을 회차마다 다시 짓지 않는다
    ver[0] = 2
    assert findlist.sync(memo, conn) is True and findlist.current().entries["keys"][0].at == "나2"
    boom[0] = False
    assert findlist.sync(memo, conn) is True
    assert findlist.current().error is None and findlist.current().entries["settings"][0].at == "가"


def test_failing_source_is_told_in_the_search_window(conn, monkeypatch):
    import searchstream

    def boom(_c):
        raise RuntimeError("깨짐")
    monkeypatch.setattr(findlist, "SOURCES", {})
    findlist.register(_src("settings", lambda c: [], boom))
    findlist.register(_src("keys", lambda c: [_entry("모델")]))
    findlist.mark_stale()
    findlist.sync({}, conn)
    c = next(c for c in map(json.loads, filter(bytes.strip, searchstream.response("모델", "act"))) if c["contrib"] == "list")
    assert [r["src"] for r in c["items"]] == ["keys"]
    assert c["error"].startswith("색인을 다시 짓지 못했다")


def test_only_changed_source_is_rebuilt(conn, monkeypatch):
    ver, built = {"settings": 1, "keys": 1}, []
    monkeypatch.setattr(findlist, "SOURCES", {})
    for k in ver:
        findlist.register(_src(k, lambda c, k=k: built.append(k) or [_entry(k)], lambda c, k=k: ver[k]))
    memo = {}
    findlist.sync(memo, conn)
    ver["keys"] = 2
    assert findlist.sync(memo, conn) is True and built == ["settings", "keys", "keys"]


def _seed_lists(conn):
    iid = tracker.create(conn, "원천 이슈", size="M")
    assert tracker.add_todos(conn, iid, 1, [("메일 발송", "고객에게 보낸다"), ("", "가" * 60)]) == 2
    mid = tracker.merge_req_create(conn, iid, "feat/rowfind_x", "시험 초록", repo="claude")
    return iid, mid


def test_list_sources_are_off_by_default_and_land(conn):
    import searchstream
    iid, mid = _seed_lists(conn)
    assert not {"todos", "merge", "live"} & set(findlist.enabled(conn))
    for k in ("todos", "merge"):
        tracker.setting_set(conn, f"search.find.{k}", "1")
    assert findlist.enabled(conn) == ("customers", "settings", "keys", "batch", "todos", "merge")
    todos = findlist.SOURCES["todos"].items(conn)
    ids = [r["id"] for r in tracker.open_todos(conn)]
    assert [e.at for e in todos] == [f"todo-{i}" for i in ids] and findlist.count(conn, "todos") == 2
    assert (todos[0].title, todos[0].sub) == ("메일 발송", f"할 일 · #{iid} · 고객에게 보낸다")
    assert todos[0].fields == ("메일 발송", f"#{iid}", "", "", "고객에게 보낸다")
    assert todos[1].title == "가" * 40                           # 사유가 없으면 글 앞 40자
    (m,) = findlist.SOURCES["merge"].items(conn)
    assert (m.at, m.title, m.sub) == (str(mid), "feat/rowfind_x", f"머지 큐 · #{iid} · claude")
    assert m.fields == ("feat rowfind x", f"#{iid} {iid}", "claude", "", "") and findlist.count(conn, "merge") == 1
    r, = [r for r in searchstream.list_rows("rowfind", findlist.Table(0.0, {"merge": (m,)}, None))]
    assert r["href"] == f"/merge?all=1&q=rowfind&at={mid}" and r["src"] == "merge"


def test_list_source_versions_follow_the_tables(conn):
    iid, mid = _seed_lists(conn)
    todos, merge = (findlist.SOURCES[k].version for k in ("todos", "merge"))
    a, b = todos(conn), merge(conn)
    assert (a, b) == (todos(conn), merge(conn))
    one, two = [r["id"] for r in tracker.open_todos(conn)]
    tracker.todo_done(conn, one)
    tracker.merge_req_create(conn, iid, "feat/two", "시험 초록", repo="claude")
    assert todos(conn) != a and merge(conn) != b
    tracker.todo_done(conn, two)
    conn.execute("UPDATE human_todo SET done_at='2026-12-18 09:00:00'")          # 같은 초에 둘 — 되돌려도 MAX(done_at) 은 그대로다
    both = todos(conn)
    conn.execute("UPDATE human_todo SET done_at=NULL WHERE id=?", (one,))
    assert todos(conn) != both


def test_list_sources_build_over_the_read_only_connection(conn):
    """색인기 회차의 읽기 전용 연결로 짓는다(P19) — 저장소가 없는 콘솔에서 관전을 켜도 빈 목록이지 실패가 아니다."""
    iid, mid = _seed_lists(conn)
    for k in ("todos", "merge", "live"):
        tracker.setting_set(conn, f"search.find.{k}", "1")
    sync_index(["names"])
    t = findlist.current()
    assert t is not None and t.error is None
    assert len(t.entries["todos"]) == 2 and [e.at for e in t.entries["merge"]] == [str(mid)]


def test_live_source_lists_worktrees_and_tolerates_a_missing_repo(conn, tmp_path, monkeypatch):
    import subprocess

    import config
    import livediff
    repo, gone = tmp_path / "repo", tmp_path / "gone"

    def git(*a):
        subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *a], check=True, capture_output=True)
    repo.mkdir()
    git("init", "-b", "main")
    git("commit", "--allow-empty", "-m", "x")
    monkeypatch.setattr(config, "CODE_OPEN_REPOS", (str(gone), str(repo)))
    src = findlist.SOURCES["live"]
    v0 = src.version(conn)
    assert v0 == ((str(gone), None), (str(repo), None))
    git("worktree", "add", "-b", "feat/나무", str(tmp_path / "i1-tree"))
    git("worktree", "add", "--detach", str(tmp_path / "i2-loose"))
    assert src.version(conn) != v0
    monkeypatch.setattr(livediff, "probe_all", lambda wts: pytest.fail("변경 수까지 세는 조회를 5초 회차에 태우지 않는다"))
    got = {e.at: e for e in src.items(conn)}
    assert set(got) == {"repo", "i1-tree", "i2-loose"} and findlist.count(conn, "live") == 3
    e = got["i1-tree"]
    assert e.title == "i1-tree" and e.sub == "관전 · feat/나무" and e.fields == ("i1 tree", "feat 나무", "repo", "", "")
    assert got["i2-loose"].sub == "관전 · detached"


def test_live_source_lists_the_worktrees_of_other_pcs(conn, monkeypatch):
    """관전 화면이 세우는 것과 같은 이름이고, 그 PC 의 목록이 바뀌면 다시 짓는다."""
    src, trees = findlist.SOURCES["live"], {}
    monkeypatch.setattr(wtread, "far_trees", lambda: wtread.Far(trees, {}))
    n, v = findlist.count(conn, "live"), src.version(conn)
    trees["w1:i7"] = wtread.WT("w1:i7", "/srv/x/i7", "/r/edge", "develop", "w1", "edge", "feat", "a" * 40)
    e, = [e for e in src.items(conn) if e.at == "w1:i7"]
    assert e.sub == "관전 · feat" and e.fields[:3] == (findlist.norm("w1:i7"), "feat", "edge")
    assert findlist.count(conn, "live") == n + 1 and src.version(conn) != v


def test_customers_match_name_and_alias_and_version_follows_renames():
    import customer
    conn = tracker.connect()
    try:
        cid = customer.save(conn, 0, "가온물산", ["한들상사"])
        src = findlist.SOURCES["customers"]
        entries = src.items(conn)
        assert [(e.at, e.title, e.sub) for e in entries] == [(str(cid), "가온물산", "고객")]
        table = findlist.Table(0.0, {"customers": tuple(entries)}, None)
        for q in ("가온", "한들"):
            assert [(k, hits[0][1]) for k, hits, _n in findlist.search(q, table=table)] == [("customers", 0)]
        assert src.open(str(cid)) == f"/customers/{cid}" and src.count(conn) == 1
        was = src.version(conn)
        assert src.version(conn) == was
        customer.save(conn, cid, "가온물산", ["가온"])
        assert src.version(conn) != was
    finally:
        conn.close()
    assert findlist.ORDER[0] == "customers"
