"""색인기 원천 `changes`(이슈 #1722 Task 3, spec D1 목록·D5·D6·D11) — 60초 회차, 목록 걸기, 못 모은 곳·빠진 슬롯 10분.

대역 저장소는 `changes_fixture` 가 tmp 안에 짓고, 검색 자리는 conftest 가 테스트마다 임시 경로로 돌린다(라이브 무관).
"""
import json
import os
import time

import pytest

import branchsearch
import changesrc
import config
import indexer
from changes_fixture import KEEP, add_type_change_branch, add_worktrees, make_edge
from helpers import sync_index

ALL = [("branch", "for-big"), ("branch", "for-site"), ("branch", "origin/remote-only"), ("branch", "wt-a"),
       ("worktree", "wt-a"), ("worktree", "wt-det")]


def _edge(tmp_path, monkeypatch):
    e = make_edge(tmp_path, monkeypatch)
    add_worktrees(e)
    return e


def _by_label(m, kind="branch"):
    return {s["label"]: s for s in m.slots if s["kind"] == kind}


def _slot_dir(name):
    return os.path.join(branchsearch.changes_dir(), name)


def _advance(e, branch, push=True):
    """브랜치를 빈 커밋 하나 앞으로 — 원격이 있는 브랜치(for-site)는 `push` 면 원격도 같이 간다(별칭이 함께 움직인다)."""
    e.run("checkout", "-q", branch)
    e.run("commit", "-q", "--allow-empty", "-m", f"{branch} 앞으로")
    e.run("checkout", "-q", "develop")
    if push and branch == "for-site":
        e.run("push", "-q", "origin", branch)


def test_changes_source_is_personal_60s_before_symbols(monkeypatch):
    src = {s.name: s for s in indexer.sources()}["changes"]
    assert (src.kinds, src.interval_sec, src.personal_only) == ((), 60, True)
    names = [s.name for s in indexer.sources()]
    assert names.index("changes") < names.index("symbols") and names[-2:] == ["symbols", "names"]
    assert "changes" not in indexer.CONSOLE_ONLY
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    assert "changes" not in [s.name for s in indexer.sources()]


def test_one_round_writes_manifest(tmp_path, monkeypatch):
    e = _edge(tmp_path, monkeypatch)
    res = sync_index(["changes"])
    assert res["sources"]["changes"]["error"] is None and res["sources"]["changes"]["more"] is False
    m = branchsearch.load_manifest()
    assert sorted((s["kind"], s["label"]) for s in m.slots) == ALL
    assert [o["label"] for o in m.over] == ["origin/main"] and m.over[0]["reason"] == "no-base"
    assert m.pending == () and m.retired == ()
    assert all(os.path.isdir(_slot_dir(s["slot"])) for s in m.slots)
    assert set(m.files) == {s["slot"] for s in m.slots}
    site = _by_label(m)["for-site"]
    assert m.files[site["slot"]]["webapp-manager/src/main/java/a/Keep.java"]["kept"] == 1
    note = json.loads(indexer.connect_rw().execute(
        "SELECT note FROM source_state WHERE name = 'changes'").fetchone()[0])
    assert note == {"slots": 6, "over": 1, "pending": 0, "develop": e.develop}


def test_budget_spreads_rounds_and_lists_pending(tmp_path, monkeypatch):
    _edge(tmp_path, monkeypatch)
    res = indexer.sync_once(["changes"], budget=0.0)            # 예산이 처음부터 다 됐다 — 한 곳만 잰다
    assert res["sources"]["changes"]["more"] is True and res["sources"]["changes"]["error"] is None
    m = branchsearch.load_manifest()                             # 목록은 이미 걸렸다
    assert [(s["kind"], s["label"]) for s in m.slots] == [("branch", "for-big")]
    assert ({"kind": "branch", "label": "for-site"} in m.pending
            and {"kind": "worktree", "label": "wt-det"} in m.pending)
    sizes = [len(m.pending)]
    for _ in range(12):
        if not changesrc.sync(over=lambda: True)["more"]:
            break
        sizes.append(len(branchsearch.load_manifest().pending))
    m = branchsearch.load_manifest()
    assert m.pending == () and sorted((s["kind"], s["label"]) for s in m.slots) == ALL
    assert sizes == sorted(sizes, reverse=True) and len(sizes) > 3


def test_failed_place_is_pending_and_round_is_not_an_error(tmp_path, monkeypatch):
    _edge(tmp_path, monkeypatch)
    real = changesrc.plan_branch

    def flaky(repo, develop, group):
        if group.label == "for-site":
            raise changesrc.GitFailure("그 사이 지워진 브랜치")
        return real(repo, develop, group)
    monkeypatch.setattr(changesrc, "plan_branch", flaky)
    res = sync_index(["changes"])
    assert res["sources"]["changes"]["error"] is None
    m = branchsearch.load_manifest()
    assert m.pending == ({"kind": "branch", "label": "for-site"},)
    assert sorted((s["kind"], s["label"]) for s in m.slots) == [x for x in ALL if x != ("branch", "for-site")]


def test_round_failure_is_source_error(tmp_path, monkeypatch):
    _edge(tmp_path, monkeypatch)
    sync_index(["changes"])
    before = open(branchsearch.manifest_path(), "rb").read()

    def broken(*a, **kw):
        raise changesrc.GitFailure("for-each-ref 실패")
    monkeypatch.setattr(changesrc, "list_refs", broken)
    res = sync_index(["changes"])
    assert "GitFailure" in res["sources"]["changes"]["error"]
    assert open(branchsearch.manifest_path(), "rb").read() == before


def test_missing_repo_is_source_error(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "code_repo", lambda key: None)
    res = sync_index(["changes"])
    assert "LookupError" in res["sources"]["changes"]["error"]
    assert branchsearch.load_manifest() is None


def test_moved_branch_retires_old_slot_for_ten_minutes(tmp_path, monkeypatch):
    e = _edge(tmp_path, monkeypatch)
    t = [1000.0]
    changesrc.sync(now=lambda: t[0])
    old = {s["label"]: s["slot"] for s in branchsearch.load_manifest().slots if s["kind"] == "branch"}
    _advance(e, "for-site")
    t[0] = 1100.0
    changesrc.sync(now=lambda: t[0])
    m = branchsearch.load_manifest()
    assert {"slot": old["for-site"], "at": 1100.0} in m.retired and os.path.isdir(_slot_dir(old["for-site"]))
    assert _by_label(m)["for-site"]["slot"] != old["for-site"]
    t[0] = 1100.0 + changesrc.RETIRE_SEC - 1
    changesrc.sync(now=lambda: t[0])
    assert os.path.isdir(_slot_dir(old["for-site"]))
    t[0] = 1100.0 + changesrc.RETIRE_SEC
    changesrc.sync(now=lambda: t[0])
    assert not os.path.isdir(_slot_dir(old["for-site"]))
    assert all(r["slot"] != old["for-site"] for r in branchsearch.load_manifest().retired)


def test_merged_branch_leaves_the_list(tmp_path, monkeypatch):
    e = _edge(tmp_path, monkeypatch)
    changesrc.sync()
    e.run("merge", "-q", "--no-edit", "for-big")
    changesrc.sync()
    m = branchsearch.load_manifest()
    assert "for-big" not in _by_label(m) and len(m.retired) == 1


def test_changed_signature_keeps_old_slot_until_new_one_is_built(tmp_path, monkeypatch):
    """develop 이 for-site 의 경로를 바꿔 서명이 바뀌었는데 예산이 막아 못 지은 회차 — 옛 슬롯이 남고 pending 이 아니다."""
    e = _edge(tmp_path, monkeypatch)
    changesrc.sync()
    old = _by_label(branchsearch.load_manifest())["for-site"]["slot"]
    with open(os.path.join(e.path, "webapp-manager/src/main/java/a/Keep.java"), "a") as f:
        f.write("// develop\n")
    e.run("commit", "-q", "-am", "develop Keep")
    res = changesrc.sync(over=lambda: True)                      # for-big 이 한 걸음을 쓴다
    m = branchsearch.load_manifest()
    assert res["more"] is True and _by_label(m)["for-site"]["slot"] == old
    assert {"kind": "branch", "label": "for-site"} not in m.pending
    changesrc.sync()
    assert _by_label(branchsearch.load_manifest())["for-site"]["slot"] != old


def test_advanced_branch_keeps_old_slot_while_budget_is_out(tmp_path, monkeypatch):
    """F1 — 브랜치가 앞으로 갔는데(sha 가 바뀜) 예산이 막은 회차에도 옛 슬롯을 ref 이름으로 찾아 남긴다."""
    e = _edge(tmp_path, monkeypatch)
    changesrc.sync()
    old = _by_label(branchsearch.load_manifest())
    _advance(e, "for-big")                                       # 이름순으로 앞 — 이 회차의 한 걸음을 쓴다
    _advance(e, "for-site")
    changesrc.sync(over=lambda: True)
    m = branchsearch.load_manifest()
    now = _by_label(m)
    assert now["for-site"]["slot"] == old["for-site"]["slot"] and now["for-big"]["slot"] != old["for-big"]["slot"]
    assert {"kind": "branch", "label": "for-site"} not in m.pending
    assert [r["slot"] for r in m.retired] == [old["for-big"]["slot"]]


def test_local_only_advance_keeps_one_owner_of_the_old_slot(tmp_path, monkeypatch):
    """로컬만 앞으로 간 브랜치 — 원격(별칭이던 것)이 옛 슬롯을 갖고, 못 잰 로컬은 같은 슬롯을 두 번 걸지 않는다."""
    e = _edge(tmp_path, monkeypatch)
    changesrc.sync()
    old = _by_label(branchsearch.load_manifest())["for-site"]["slot"]
    _advance(e, "for-big")
    _advance(e, "for-site", push=False)
    changesrc.sync(over=lambda: True)
    m = branchsearch.load_manifest()
    names = [s["slot"] for s in m.slots]
    assert len(names) == len(set(names))
    assert {"kind": "branch", "label": "for-site"} in m.pending and _by_label(m)["origin/for-site"]["slot"] == old
    changesrc.sync()
    m = branchsearch.load_manifest()
    assert _by_label(m)["origin/for-site"]["slot"] == old and _by_label(m)["for-site"]["slot"] != old


def test_memo_hit_rebuilds_a_vanished_slot_dir(tmp_path, monkeypatch):
    """F3 — 기억에 있는 슬롯의 디렉터리가 없어졌으면 다시 짓는다(rg 에 없는 자리를 넘기지 않는다)."""
    _edge(tmp_path, monkeypatch)
    changesrc.sync()
    site = _by_label(branchsearch.load_manifest())["for-site"]["slot"]
    changesrc._rm(_slot_dir(site))
    changesrc.sync()
    assert os.path.isdir(_slot_dir(site))


def test_slot_live_again_leaves_retired(tmp_path, monkeypatch):
    """F3 — 빠졌던 슬롯 이름이 다시 걸리면 retired 에서 빠지고, 지우기가 그 디렉터리를 건드리지 않는다."""
    e = _edge(tmp_path, monkeypatch)
    t = [1000.0]
    changesrc.sync(now=lambda: t[0])
    site = _by_label(branchsearch.load_manifest())["for-site"]
    _advance(e, "for-site")
    t[0] = 1100.0
    changesrc.sync(now=lambda: t[0])
    assert any(r["slot"] == site["slot"] for r in branchsearch.load_manifest().retired)
    e.run("branch", "-f", "for-site", site["sha"])
    t[0] = 1100.0 + changesrc.RETIRE_SEC
    changesrc.sync(now=lambda: t[0])
    m = branchsearch.load_manifest()
    assert _by_label(m)["for-site"]["slot"] == site["slot"] and os.path.isdir(_slot_dir(site["slot"]))
    assert all(r["slot"] != site["slot"] for r in m.retired)


def test_dead_tmp_and_orphan_dirs_are_pruned(tmp_path, monkeypatch):
    _edge(tmp_path, monkeypatch)
    changesrc.sync()
    root = branchsearch.changes_dir()
    live = branchsearch.load_manifest().slots[0]["slot"]
    old_t = time.time() - changesrc.RETIRE_SEC - 5
    made = {}
    for name, is_dir in ((".tmp-x.1", True), ("b-x-000000000000", True), (".manifest.json.9.tmp", False),
                         (".tmp-y.2", True), ("w-y-111111111111", True), ("keep-me", True)):
        p = os.path.join(root, name)
        os.makedirs(p) if is_dir else open(p, "w").close()
        made[name] = p
    for name in (".tmp-x.1", "b-x-000000000000", ".manifest.json.9.tmp", "keep-me"):
        os.utime(made[name], (old_t, old_t))
    os.utime(_slot_dir(live), (old_t, old_t))                    # 목록에 있는 슬롯은 오래돼도 남는다
    changesrc.sync()
    left = set(os.listdir(root))
    assert not left & {".tmp-x.1", "b-x-000000000000", ".manifest.json.9.tmp"}
    assert {".tmp-y.2", "w-y-111111111111", "keep-me", live, branchsearch.MANIFEST} <= left


def test_manifest_is_replaced_atomically_and_memoized(tmp_path, monkeypatch):
    e = _edge(tmp_path, monkeypatch)
    changesrc.sync(now=lambda: 1000.0)
    a = branchsearch.load_manifest()
    assert branchsearch.load_manifest() is a and a.built == 1000.0
    _advance(e, "for-site")
    changesrc.sync(now=lambda: 1001.0)                           # 내용이 바뀌는 회차
    b = branchsearch.load_manifest()
    assert b is not a and b.built == 1001.0
    assert not [n for n in os.listdir(branchsearch.changes_dir()) if n.endswith(".tmp")]


def test_broken_or_missing_manifest_reads_as_none(tmp_path, monkeypatch):
    assert branchsearch.load_manifest() is None
    os.makedirs(branchsearch.changes_dir())
    with open(branchsearch.manifest_path(), "w") as f:
        f.write("{깨진")
    assert branchsearch.load_manifest() is None


def test_type_change_branch_is_collected_not_pending(tmp_path, monkeypatch):
    """fix round 1 — 파일을 심링크로 바꾼 브랜치도 한 회차에 슬롯이 되고 pending 에 머물지 않는다."""
    e = _edge(tmp_path, monkeypatch)
    add_type_change_branch(e)
    res = sync_index(["changes"])
    assert res["sources"]["changes"]["error"] is None
    m = branchsearch.load_manifest()
    assert m.pending == () and "for-link" in _by_label(m)
    link = _by_label(m)["for-link"]
    assert m.files[link["slot"]][KEEP]["kept"] == 1
    with open(os.path.join(_slot_dir(link["slot"]), KEEP), "rb") as f:
        assert b"  int linkBranch = 5;" in f.read().split(b"\n")


def _set_retired(entries):
    """걸린 목록의 `retired` 를 손으로 바꿔 건다 — 손상·악의 있는 목록을 흉내 낸다."""
    path = branchsearch.manifest_path()
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    raw["retired"] = entries
    with open(path, "w", encoding="utf-8") as f:
        json.dump(raw, f, ensure_ascii=False)


def test_expired_retired_slot_outside_changes_dir_is_not_removed(tmp_path, monkeypatch):
    """M3 — 지울 retired 이름은 슬롯 이름 꼴(`[bw]-` + 안전한 글자)만 받는다. `b-/../…` 가 changes/ 밖을 지우지 않는다."""
    _edge(tmp_path, monkeypatch)
    changesrc.sync()
    root = branchsearch.changes_dir()
    os.makedirs(os.path.join(root, "b-"))                       # `b-/..` 가 풀리게 — 없으면 경로가 안 풀려 시험이 안 문다
    inside = os.path.join(root, "outside")
    outside = os.path.join(os.path.dirname(root), "outside")
    os.makedirs(inside)
    os.makedirs(outside)
    _set_retired([{"slot": "b-/../outside", "at": 0}, {"slot": "b-/../../outside", "at": 0}])
    res = sync_index(["changes"])
    assert res["sources"]["changes"]["error"] is None
    assert os.path.isdir(inside) and os.path.isdir(outside)


def test_broken_retired_entries_are_dropped_not_a_round_failure(tmp_path, monkeypatch):
    """M4 — `at` 이 없거나 수가 아닌 retired 항목 하나가 회차를 매번 실패시키지 않는다(목록이 다시 걸리고 그 항목은 빠진다)."""
    _edge(tmp_path, monkeypatch)
    changesrc.sync()
    good = {"slot": "b-good-000000000000", "at": time.time()}
    _set_retired([{"slot": "b-noat-000000000000"}, {"slot": "b-str-000000000000", "at": "어제"}, "b-plain",
                  {"at": 1.0}, good])
    res = sync_index(["changes"])
    assert res["sources"]["changes"]["error"] is None
    assert [r["slot"] for r in branchsearch.load_manifest().retired] == [good["slot"]]


def _set_list(key, fn):
    """걸린 목록의 한 칸(`slots`·`over`)을 `fn(지금 값)` 으로 바꿔 건다 — 손상된 목록을 흉내 낸다."""
    path = branchsearch.manifest_path()
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    raw[key] = fn(raw[key])
    with open(path, "w", encoding="utf-8") as f:
        json.dump(raw, f, ensure_ascii=False)


def _first(items, **kv):
    return next(x for x in items if all(x.get(k) == v for k, v in kv.items()))


@pytest.mark.parametrize("key, fn", [
    ("slots", lambda s: [{**_first(s, label="for-site"), "slot": 5}, *s]),             # 슬롯 이름이 수 — 경로로 잇다 실패
    ("slots", lambda s: [{**_first(s, label="for-site"), "slot": None}, *s]),
    ("slots", lambda s: [{**_first(s, kind="worktree"), "slot": 5}, *s]),
    ("slots", lambda s: [*s, {"slot": "b-x-000000000000", "label": ["a"]}]),            # 열쇠 칸이 목록 — dict 열쇠 실패
    ("slots", lambda s: [*s, {"slot": "b-x-000000000000", "label": "x", "aliases": 5}]),
    ("over", lambda o: [*o, "b-plain"]),                                                # dict 아님
    ("over", lambda o: [*o, {"label": ["a"], "reason": "cap"}]),
], ids=["slot-int", "slot-none", "wt-slot-int", "label-list", "aliases-int", "over-str", "over-label-list"])
def test_broken_old_slot_or_over_entries_are_skipped_not_a_round_failure(tmp_path, monkeypatch, key, fn):
    """누적 정리 — 지난 목록의 `slots`·`over` 항목 하나가 깨져 있어도(dict 아님·열쇠 칸이 글자 아님·슬롯 이름이 슬롯 꼴
    아님) 새 프로세스(`indexer.py once`)의 회차가 매번 실패하지 않는다 — 그 항목은 버리고 그곳을 다시 잰다(retired 거르기 M4
    와 같은 꼴). 깨진 항목은 `load_manifest` 를 지나 `_old_index`(열쇠)·`_alive`(경로)에서 터졌다."""
    _edge(tmp_path, monkeypatch)
    changesrc.sync()
    _set_list(key, fn)
    for _ in range(2):                                           # 둘째 회차도 — 목록이 다시 걸렸는지
        changesrc._MEMO.clear()                                  # 새 프로세스 — 메모 없이 지난 목록으로 맞춘다
        changesrc._WT_MEMO.clear()
        changesrc._WT_CYCLE.clear()
        res = sync_index(["changes"])
        assert res["sources"]["changes"]["error"] is None
    m = branchsearch.load_manifest()
    assert sorted((s["kind"], s["label"]) for s in m.slots) == ALL
    assert all(isinstance(s["slot"], str) and isinstance(s["label"], str) for s in m.slots)
    assert all(isinstance(o, dict) and isinstance(o.get("label"), str) for o in m.over)


def test_truncated_cat_file_output_keeps_only_that_place_pending(tmp_path, monkeypatch):
    """M5 — 한 곳의 `cat-file --batch` 출력이 잘려 와도 그곳만 `pending` 이고 회차는 성공한다."""
    e = _edge(tmp_path, monkeypatch)
    site = e.run("rev-parse", "for-site").strip()
    real = changesrc.git

    def cut(repo, *args, data=None, ok=(0,)):
        out = real(repo, *args, data=data, ok=ok)
        if args[:2] == ("cat-file", "--batch") and data and data.startswith(site.encode()):
            return out[:out.index(b"\n") + 1]                   # 머리 한 줄만 — 본문과 뒤 항목이 잘렸다
        return out
    monkeypatch.setattr(changesrc, "git", cut)
    res = sync_index(["changes"])
    assert res["sources"]["changes"]["error"] is None
    m = branchsearch.load_manifest()
    assert m.pending == ({"kind": "branch", "label": "for-site"},)
    assert sorted((s["kind"], s["label"]) for s in m.slots) == [x for x in ALL if x != ("branch", "for-site")]


def test_read_blobs_raises_git_failure_on_truncated_output(monkeypatch):
    """M5 — 머리 줄이 없거나 본문이 머리의 크기보다 짧으면 ValueError·짧은 본문이 아니라 GitFailure."""
    for raw in (b"", b"a" * 40 + b" blob 10\nshort\n"):
        monkeypatch.setattr(changesrc, "git", lambda *a, raw=raw, **k: raw)
        with pytest.raises(changesrc.GitFailure):
            changesrc.read_blobs("/x", ["r:a"])
