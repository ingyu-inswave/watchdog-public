"""상태 저장소 야간 백업(이슈 #531) — `state_backup.py` + `bin/backup-state`.

라이브 자리는 `conftest.py` 의 autouse `_isolate_state_backup` 이 뗀다(목적지 +
얼어붙은 이력 트리). 원본 쪽은 이미 있던 `_isolate_tracker_db`·`_isolate_files_dir`
이 뗀다 — **이 파일은 라이브 `~/.watchdog` 를 읽지도 쓰지도 않는다.**

재는 것은 다섯이다:
1. 뜬 사본이 **진짜 복원 가능한가** — 열리고, `integrity_check` 가 ok 고, 행 수가
   원본과 같고, 사이드카 없이 한 파일로 닫혀 있다.
2. **두 번 돌려도 첫 백업이 멀쩡한가** — 덮어쓰기가 안전망을 자기 손으로 부수는
   실패 모드(`worktree_archive` 가 이미 겪은 것)를 막는다.
3. **검증이 실제로 빨개지는가**(변이 주입) — 찢어진 사본·손상된 원본에서 조용히
   초록이 나오면 그물이 없는 것과 같다.
4. **prune 이 fail-safe 인가** — 판정 근거가 없으면 보존한다. 이 함수가 하는 일은
   오직 삭제라 기본값이 곧 사고 크기다.
5. **퇴화가 초록으로 나가지 않는가** — *이 설치가 이미 담아 본 것*보다 못 담은 밤은
   울고 정리를 멈춘다. 동시에 **갓 깐 머신은 조용해야** 한다: 매일 밤 빨간 타이머는
   곧 아무도 안 보는 타이머라 경보가 없는 것보다 나쁘다.
"""
import datetime as dt
import importlib.machinery
import importlib.util
import io
import json
import os
import re
import shutil
import sqlite3
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config  # noqa: E402
import gatelog  # noqa: E402
import issue_file  # noqa: E402
import issue_report  # noqa: E402
import plugin_registry  # noqa: E402
import project_file  # noqa: E402
import state_backup  # noqa: E402
import tracker  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
WD = os.path.dirname(HERE)

# **수집 시점**의 값 — autouse 격리는 테스트 함수가 돌 때 걸리므로 여기선 아직
# 진짜 기본값이다. 목적지가 `$HOME` 밖으로 나간 뒤(2026-09-13) "콘솔이 서빙하는
# 자리가 아니다" 를 재려면 **진짜 기본값끼리** 비교해야 한다 — 픽스처가 돌려놓은
# tmp 경로끼리 비교하면 무엇을 넣어도 통과하는 vacuous 검사가 된다. 그 전제
# 자체를 `test_captured_defaults_are_the_real_ones` 가 직접 잰다.
_DEFAULTS = {
    "backup": state_backup.BACKUP_DIR,      # 스위트는 사이트 설정이 없다 — 빈 값(백업 꺼짐, 이슈 #1051)
    "files": issue_file.FILES_DIR,
    "reports": issue_report.REPORTS_DIR,
    "project-files": project_file.FILES_DIR,
    "code-cache": config.CODE_CACHE_ROOT,
    "code-preview": config.CODE_PREVIEW_ROOT,
    "merge-gate": gatelog.DIR,
}

# 서빙 루트 대조에 쓰는 목적지 — 자리가 site.toml 로 간 뒤(이슈 #1051) 스위트의 기본값은 비어 있으므로,
# 운영 문서(`docs/deploy.md` 「백업 유닛」)가 드는 원본과 다른 디스크의 자리로 잰다.
EXAMPLE_BACKUP_DIR = "/srv/watchdog-backup"


def tmp_here():
    """이 저장소 안의 확실히 존재하는 경로 — `_same_device` 판정용."""
    return WD


def _under(path, root):
    """`path` 가 `root` 안(또는 같은 자리)인가."""
    path = os.path.normpath(os.path.expanduser(path))
    root = os.path.normpath(os.path.expanduser(root))
    return path == root or path.startswith(root + os.sep)


def _seed_db(n_issue=3, n_log=5):
    """임시 tracker.db 에 실제 스키마와 행을 만든다 — 빈 DB 로는 행 수 대조가
    아무것도 안 잰다(빈 사본도 `integrity_check` 는 ok 다)."""
    conn = tracker.connect()
    try:
        ids = [tracker.create(conn, f"이슈 {i}", size="M") for i in range(n_issue)]
        for i in range(n_log):
            tracker.add_log(conn, ids[i % len(ids)], f"로그 {i}")
        conn.commit()
    finally:
        conn.close()
    return ids


def _seed_files(*names):
    """첨부 본문 자리를 채운다 — `issue_file.FILES_DIR` 은 conftest 가 임시로 돌렸다."""
    root = issue_file.FILES_DIR
    for i, name in enumerate(names):
        d = os.path.join(root, str(100 + i))
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, name), "wb") as f:
            f.write(b"\x00\xff\xfe attachment " + name.encode() * 4)
    return root


def _seed_trees():
    """본문 트리 **일곱 전부**를 채운다 — `sources()` 가 든 것과 짝이다.

    경로는 `sources()` 에서 되읽는다(여기에 다시 나열하지 않는다): 트리를 하나
    더 담기로 한 날 시드가 자동으로 따라오고, 따라오지 않으면 그건 `sources()`
    가 이 헬퍼가 모르는 자리를 가리킨다는 뜻이라 그 자체가 신호다."""
    made = {}
    for kind, name, path, _t in state_backup.sources():
        if kind != "tree":
            continue
        # 격리가 빠졌으면 시드가 라이브 이력 디렉터리에 떨어진다 — 쓰기 **전에** 멈춘다(#1096 변이 실측).
        assert path not in _FROZEN_DEFAULTS.values(), f"{name} 이 라이브 경로다: {path}"
        d = os.path.join(path, "seed")
        os.makedirs(d, exist_ok=True)
        blob = b"\x00\xff\xfe " + name.encode() * 8
        with open(os.path.join(d, f"{name}.bin"), "wb") as f:
            f.write(blob)
        made[name] = (path, len(blob))
    return made


# ── 1. 뜬 사본이 진짜 복원 가능한가 ────────────────────────────────────────

def test_backup_copy_opens_and_matches_source_row_counts():
    """백업의 최소 정의 — 열리고, 성하고, 원본과 같은 것이 들어 있다."""
    _seed_db(n_issue=4, n_log=7)
    out = state_backup.backup()

    copy = os.path.join(out, "tracker.db")
    assert os.path.isfile(copy)
    conn = sqlite3.connect(f"file:{copy}?mode=ro", uri=True)
    try:
        assert [r[0] for r in conn.execute("PRAGMA integrity_check")] == ["ok"]
        assert conn.execute("SELECT COUNT(*) FROM issue").fetchone()[0] == 4
        assert conn.execute("SELECT COUNT(*) FROM issue_log").fetchone()[0] == 7
        # 본문까지 살아 있나 — 행 수만 맞고 내용이 비는 사고를 배제한다.
        titles = {r[0] for r in conn.execute("SELECT title FROM issue")}
        assert "이슈 0" in titles
    finally:
        conn.close()


def test_backup_db_copy_is_a_single_self_contained_file():
    """`journal_mode=DELETE` 계약 — `-wal`·`-shm` 이 스냅샷에 남으면 안 된다.

    남겨 두면 사람이 `cp tracker.db` 한 줄로 복원했을 때 사이드카를 빠뜨려
    최신 쓰기를 잃는다. 손으로 사이드카를 지우는 것도 답이 아니다(커밋된
    페이지가 거기 있을 수 있다) — 그래서 DELETE 전환으로 한 파일에 닫는다."""
    _seed_db()
    out = state_backup.backup()
    assert not os.path.exists(os.path.join(out, "tracker.db-wal"))
    assert not os.path.exists(os.path.join(out, "tracker.db-shm"))


# 핵심 트리 셋 뒤에 켠 플러그인의 트리가 등록 순으로 선다(판 E, `reg.backup`). 스위트는 meetings
# 플러그인이 켜진 상태를 전제한다 — 그 트리의 경로 소유는 그 플러그인의 `test_core_slots.py` 가 잰다.
CORE_TREES = ("files", "reports", "project-files", "nightly", "docs-stale")
EXPECTED_TREES = CORE_TREES + ("meetings", "memos", "quick", "photos")


def test_sources_covers_every_body_tree_the_db_points_at():
    """**기대 목록과 대조한다** — 없는 것은 세어지지 않는다.

    이 저장소는 전부 "메타는 DB, 본문은 파일" 구조라, 트리 하나가 `sources()`
    에서 빠지면 복원한 DB 에 **열리지 않는 행**이 남는다. 그 결손은 백업이
    초록으로 끝나는 동안엔 아무 데도 안 나타나므로 목록을 못박아 둔다."""
    trees = tuple(n for k, n, _p, _t in state_backup.sources() if k == "tree")
    assert trees == EXPECTED_TREES
    dbs = tuple(n for k, n, _p, _t in state_backup.sources() if k == "db")
    assert dbs == ("tracker.db",)


def test_each_tree_reads_its_path_from_the_module_that_owns_it():
    """이름만 재면 **오배선을 못 잡는다.** `_seed_trees` 는 경로를 `sources()`
    에서 되읽으므로, `reports` 가 실수로 `issue_file.FILES_DIR` 을 가리키면
    시드도 검증도 그 틀린 자리에서 사이좋게 돌아 전부 초록이 된다(2026-09-13
    변이 주입에서 실제로 살아남았다). 순환을 끊으려면 **기대 경로를 여기서
    이름으로 못박아야** 한다.

    일곱이 서로 다른 자리라는 것도 함께 잰다 — 둘이 같은 곳을 가리키면 한
    트리는 담기지도 않은 채 다른 트리의 사본이 두 번 들어간다. 플러그인 트리는
    그 플러그인이 등록한 경로 함수에서 읽는다(판 E)."""
    want = {
        "files": issue_file.FILES_DIR,
        "reports": issue_report.REPORTS_DIR,
        "project-files": project_file.FILES_DIR,
        "nightly": state_backup.NIGHTLY_DIR,
        "docs-stale": state_backup.DOCS_STALE_DIR,
    }
    want.update({n: fn() for _p, _k, n, fn in plugin_registry.BACKUPS})
    got = {n: p for k, n, p, _t in state_backup.sources() if k == "tree"}
    assert got == want
    assert len(set(got.values())) == len(got)


def test_backup_includes_every_body_tree_byte_for_byte():
    """DB 만 담으면 첨부·리포트·회의록 행이 전부 빈 껍데기가 된다 — 본문이
    바이트째 와야 한다. 일곱 트리를 **하나도 빼지 않고** 본다."""
    _seed_db()
    made = _seed_trees()
    assert set(made) == set(EXPECTED_TREES)
    out = state_backup.backup()

    for name, (src_root, _n) in made.items():
        copied = os.path.join(out, name)
        found = 0
        for root, _d, names in os.walk(src_root):
            for n in names:
                sp = os.path.join(root, n)
                dp = os.path.join(copied, os.path.relpath(sp, src_root))
                assert os.path.isfile(dp), f"{name}: {dp} 가 없다"
                assert io.open(sp, "rb").read() == io.open(dp, "rb").read()
                found += 1
        assert found > 0, f"{name}: 비교한 파일이 0개다(시드가 안 됐다)"


def test_parts_of_a_photo_set_still_being_written_are_left_out():
    """복사하는 사이에 크기가 바뀌는 것은 담지 않는다 — 하나가 찢어지면 그날 백업이 통째로 버려진다."""
    _seed_db()
    top = _tree_path("photos")
    for name in ("a/photo.json", "a/1.jpg", "a/1.md", "a/read/1.md", "a/small/1.jpg", "a/photo.json.tmp", ".in-a/1.jpg", ".del-b/1.jpg"):
        os.makedirs(os.path.dirname(os.path.join(top, name)), exist_ok=True)
        with open(os.path.join(top, name), "w", encoding="utf-8") as f:
            f.write("x")
    out = os.path.join(state_backup.backup(), "photos")
    assert sorted(os.path.relpath(os.path.join(d, n), out) for d, _s, names in os.walk(out) for n in names) == ["a/1.jpg", "a/1.md", "a/photo.json"]


def test_every_tree_is_actually_verified_not_just_copied():
    """**새로 담는 것마다 게이트가 따라붙어야 한다** — 아무도 안 재는 원본은
    조용한 구멍이고, 그게 이번 판이 잡으려는 실패 모양 그대로다."""
    _seed_db()
    _seed_trees()
    meta = state_backup.meta_of(state_backup.backup())
    for name in EXPECTED_TREES:
        r = meta["sources"][name]
        assert r is not None, f"{name} 보고가 없다"
        assert r["ok"] is True
        assert r["files"] >= 1 and r["bytes"] > 0
        assert r["size_mismatch"] == []


def test_a_torn_copy_in_any_tree_fails_the_backup(monkeypatch):
    """게이트가 `files/` 한 트리에만 걸려 있는 회귀를 막는다 — 마지막 트리에서
    찢어져도 백업은 실패해야 한다."""
    _seed_db()
    _seed_trees()
    real = shutil.copytree
    target = EXPECTED_TREES[-1]

    def _torn(src, dst, *a, **kw):
        real(src, dst, *a, **kw)
        if os.path.basename(dst) != target:
            return dst
        for root, _d, names in os.walk(dst):
            for n in names:
                q = os.path.join(root, n)
                with open(q, "r+b") as f:
                    f.truncate(max(0, os.path.getsize(q) - 1))
        return dst

    monkeypatch.setattr(shutil, "copytree", _torn)
    with pytest.raises(RuntimeError) as e:
        state_backup.backup()
    assert target in str(e.value)


def test_tracker_db_is_verified_against_its_tables():
    """표 목록이 비면 그 DB 는 행 수 대조를 아예 안 받는다 — 빈 사본이 `integrity_check` 만으로 통과한다."""
    _seed_db()
    out = state_backup.backup()
    meta = json.load(io.open(os.path.join(out, "meta.json"), encoding="utf-8"))
    assert set(meta["sources"]["tracker.db"]["rows"]) == set(
        state_backup.VERIFY_TABLES)


def test_a_missing_expected_table_fails_the_backup(tmp_path):
    """**없는 것은 세어지지 않는다** — 기대한 표가 사라지면 행 수 대조가 조용히
    0건이 되어 그 DB 는 구조 검사만 받는 상태로 되돌아간다. 결손 자체가 결함이다."""
    _seed_db()
    rep = state_backup._copy_db(tracker.DB_PATH, str(tmp_path / "c.db"),
                                ("issue", "그런표없음"))
    assert rep["integrity"] == ["ok"]
    assert rep["row_mismatch"] == {}
    assert rep["missing_tables"] == ["그런표없음"]
    assert rep["ok"] is False


def test_backup_reports_missing_optional_sources_as_absent_not_as_success():
    """첨부가 아직 없는 머신(갓 깐 관제소)에서도 백업은 성공해야 하고,
    **없는 것을 담았다고 말하면 안 된다** — meta 는 실제로 담은 것만 말한다."""
    _seed_db()
    out = state_backup.backup()
    meta = json.load(io.open(os.path.join(out, "meta.json"), encoding="utf-8"))
    for name in EXPECTED_TREES:
        assert meta["sources"][name] is None, name
        assert not os.path.exists(os.path.join(out, name))
    assert meta["sources"]["tracker.db"]["ok"] is True


def test_restore_md_carries_a_command_for_every_thing_it_took():
    """사고 직후에 이 파일을 여는 사람은 문서를 찾을 여유가 없다.

    그리고 레시피는 **`meta` 에서 파생돼야 한다** — 손으로 나열하면 트리를
    하나 더 담은 날 그것만 레시피에서 빠지고, 복원한 사람은 빠졌다는 사실조차
    모른다. 담은 것 전부에 명령이 한 줄씩 있어야 한다."""
    _seed_db()
    made = _seed_trees()
    out = state_backup.backup()
    text = io.open(os.path.join(out, "RESTORE.md"), encoding="utf-8").read()

    assert "systemctl --user stop console.service" in text
    assert f"cp {os.path.join(out, 'tracker.db')} " in text
    for name, (src_root, _n) in made.items():
        assert f"cp -rn {os.path.join(out, name)}/. {src_root}/" in text, name
    assert "담지 않은 것" in text
    assert state_backup.BACKUP_DIR in text


# ── 2. 두 번 돌려도 안전한가 ───────────────────────────────────────────────

def test_second_run_same_day_makes_a_sibling_and_never_touches_the_first():
    """덮어쓰기 설계면 **재시도가 안전망을 부순다** — worktree_archive 가 이미
    겪은 실패 모드다. 두 번째 실행은 첫 스냅샷을 읽지도 쓰지도 않는다."""
    _seed_db(n_issue=2)
    first = state_backup.backup()
    before = os.path.getmtime(os.path.join(first, "tracker.db"))
    first_rows = sqlite3.connect(
        f"file:{os.path.join(first, 'tracker.db')}?mode=ro",
        uri=True).execute("SELECT COUNT(*) FROM issue").fetchone()[0]

    _seed_db(n_issue=3)                       # 그 사이 원본이 늘었다
    second = state_backup.backup()

    assert second != first
    assert os.path.basename(second).endswith("-2")
    assert os.path.isdir(first)
    assert os.path.getmtime(os.path.join(first, "tracker.db")) == before
    assert first_rows == 2                    # 첫 스냅샷은 그 시점 그대로다
    assert sqlite3.connect(
        f"file:{os.path.join(second, 'tracker.db')}?mode=ro",
        uri=True).execute("SELECT COUNT(*) FROM issue").fetchone()[0] == 5


def test_third_run_same_day_keeps_counting_up():
    _seed_db()
    names = [os.path.basename(state_backup.backup()) for _ in range(3)]
    day = dt.date.today().isoformat()
    assert names == [day, f"{day}-2", f"{day}-3"]


# ── 3. 검증이 실제로 빨개지는가(변이 주입) ────────────────────────────────

def test_torn_attachment_copy_fails_the_backup_and_leaves_nothing_behind(
        monkeypatch):
    """사본 크기가 원본과 다르면 **찢어진 복사**다 — 조용히 통과하면 안 된다.

    복사 자체를 바꿔치기해 현실적인 고장(마지막 바이트가 안 넘어감)을 만든다."""
    _seed_db()
    _seed_files("a.bin")
    real = shutil.copytree

    def _torn(src, dst, *a, **kw):
        real(src, dst, *a, **kw)
        for root, _d, names in os.walk(dst):
            for n in names:
                p = os.path.join(root, n)
                with open(p, "r+b") as f:
                    f.truncate(max(0, os.path.getsize(p) - 1))
        return dst

    monkeypatch.setattr(shutil, "copytree", _torn)
    with pytest.raises(RuntimeError) as e:
        state_backup.backup()
    assert "검증 실패" in str(e.value)
    # 반쯤 담긴 디렉토리가 남으면 목록엔 백업이 있는데 열면 없다 — 최악이다.
    assert os.listdir(state_backup.BACKUP_DIR) == []


def test_row_count_check_is_what_catches_a_structurally_valid_short_copy(
        tmp_path, monkeypatch):
    """**`integrity_check` 만으로는 못 잡는 고장이 있다.** 행이 덜 넘어온 사본은
    구조가 멀쩡해서 ok 를 받는다 — 원본과 행 수를 맞춰 봐야 보인다.

    `sqlite3.Connection` 이 불변 타입이라 `backup` 메서드를 직접 못 바꾼다
    (실측). 그래서 `state_backup._sqlite_backup` seam 을 흔든다 — 이 seam 이
    없으면 행 수 대조는 지워도 스위트가 초록인 검사가 된다(2026-09-13 변이
    주입에서 실제로 살아남았다)."""
    _seed_db(n_issue=4, n_log=6)

    def _lossy(src, dst):
        src.backup(dst)
        dst.execute("DELETE FROM issue_log")     # 구조는 그대로, 내용만 비운다
        dst.commit()

    monkeypatch.setattr(state_backup, "_sqlite_backup", _lossy)

    rep = state_backup._copy_db(tracker.DB_PATH, str(tmp_path / "short.db"),
                                state_backup.VERIFY_TABLES)
    assert rep["integrity"] == ["ok"]            # 구조 검사는 통과한다
    assert rep["rows"]["issue"] == 4             # 다른 표는 멀쩡하다
    assert rep["row_mismatch"]["issue_log"] == [6, 0]
    assert rep["ok"] is False                    # 대조가 잡아낸다

    with pytest.raises(RuntimeError) as e:
        state_backup.backup()
    assert "검증 실패" in str(e.value)
    assert os.listdir(state_backup.BACKUP_DIR) == []


def test_integrity_check_catches_corruption_that_row_counts_cannot(
        tmp_path, monkeypatch):
    """행 수 대조와 `integrity_check` 는 **서로 다른 것을 본다** — 둘 중 하나만
    `ok` 판정에 실리면 나머지 절반이 조용히 통과한다.

    여기서 만드는 고장은 실제로 흔한 축이다(인덱스 불일치): b-tree 는 그대로라
    `SELECT COUNT(*)` 는 전부 맞는 값을 내는데, `integrity_check` 는 `row N
    missing from index …` 를 줄줄이 낸다. 예외로 죽지도 않아서 **판정에 안
    실리면 그냥 초록이다.**"""
    _seed_db(n_issue=3, n_log=4)
    conn = tracker.connect()
    try:
        conn.execute("CREATE TABLE netcheck (id INTEGER PRIMARY KEY, "
                     "a TEXT, b TEXT)")
        conn.execute("CREATE INDEX idx_netcheck ON netcheck(a)")
        conn.executemany("INSERT INTO netcheck(a,b) VALUES(?,?)",
                         [(f"a{i}", f"b{i}") for i in range(20)])
        conn.commit()
    finally:
        conn.close()

    def _broken_index(src, dst):
        src.backup(dst)
        # 인덱스 **정의만** 다른 컬럼으로 바꾼다 — b-tree 는 다시 안 만든다.
        dst.execute("PRAGMA writable_schema=ON")
        dst.execute("UPDATE sqlite_master SET sql=? WHERE name=?",
                    ("CREATE INDEX idx_netcheck ON netcheck(b)", "idx_netcheck"))
        dst.commit()

    monkeypatch.setattr(state_backup, "_sqlite_backup", _broken_index)

    rep = state_backup._copy_db(tracker.DB_PATH, str(tmp_path / "bad.db"),
                                state_backup.VERIFY_TABLES)
    assert rep["row_mismatch"] == {}             # 행 수는 하나도 안 어긋난다
    assert rep["rows"]["issue"] == 3
    assert rep["integrity"] != ["ok"]            # 구조 검사만 본다
    assert rep["ok"] is False

    with pytest.raises(RuntimeError) as e:
        state_backup.backup()
    assert "검증 실패" in str(e.value)


def test_corrupt_source_db_never_produces_a_green_backup():
    """원본이 깨졌으면 백업도 실패여야 한다. 손상된 사본을 성공으로 남기면
    그 스냅샷이 '있는데 못 쓰는 백업'이 되어 보존 기간 내내 사람을 속인다."""
    _seed_db()
    with open(tracker.DB_PATH, "r+b") as f:
        f.seek(1024)
        f.write(b"\x00" * 4096)               # 페이지 한 장을 뭉갠다
    with pytest.raises(Exception):
        state_backup.backup()
    assert os.listdir(state_backup.BACKUP_DIR) == []


def test_missing_tracker_db_is_a_hard_failure():
    """`tracker.db` 는 선택 항목이 아니다 — 없으면 스냅샷 자체가 무의미하다."""
    assert not os.path.exists(tracker.DB_PATH)
    with pytest.raises(RuntimeError) as e:
        state_backup.backup()
    assert "tracker.db" in str(e.value)
    assert os.listdir(state_backup.BACKUP_DIR) == []


def test_verification_gate_is_wired_to_every_source_not_just_the_db(monkeypatch):
    """게이트가 원본 한 종류만 보는 회귀를 막는다 — 트리 쪽 보고가 ok=False 면
    백업은 실패해야 한다."""
    _seed_db()
    _seed_trees()
    real = state_backup._copy_tree

    def _not_ok(a, b, *_skip):
        # 원본이 없는 트리는 그대로 `None` 을 흘린다 — 없는 것을 실패로 세면
        # 재는 성질("ok=False 가 게이트를 울리나")이 아닌 다른 게 걸린다.
        r = real(a, b)
        return r if r is None else dict(r, ok=False)

    monkeypatch.setattr(state_backup, "_copy_tree", _not_ok)
    with pytest.raises(RuntimeError):
        state_backup.backup()


# ── 4. prune 은 fail-safe 인가 ─────────────────────────────────────────────

def test_prune_removes_expired_and_keeps_fresh():
    _seed_db()
    old = state_backup.backup(now=dt.datetime.now() - dt.timedelta(days=40))
    new = state_backup.backup()
    assert state_backup.prune(days=14) == 1
    assert not os.path.isdir(old)
    assert os.path.isdir(new)


def test_prune_uses_meta_timestamp_not_directory_mtime():
    """디렉토리 mtime 은 안의 파일을 나중에 건드리면 갱신된다 — RESTORE.md 옆에
    메모 한 줄을 남긴 것만으로 보존 기간이 조용히 늘어나면 안 된다."""
    _seed_db()
    old = state_backup.backup(now=dt.datetime.now() - dt.timedelta(days=40))
    with open(os.path.join(old, "사람메모.txt"), "w", encoding="utf-8") as f:
        f.write("확인함")                      # mtime 을 지금으로 민다
    assert state_backup.prune(days=14) == 1
    assert not os.path.isdir(old)


def test_prune_keeps_directories_it_cannot_judge():
    """판정 근거가 없으면 보존한다 — 삭제는 되돌릴 수 없다.

    **`meta.json` 이 있는데 못 읽는 자리는 나이로도 안 가른다.** 사람이 손으로
    둔 것일 수도, 메타를 반쯤 쓰다 죽은 것일 수도 있어 가를 근거가 아예 없다 —
    아무리 늙어도 남긴다. meta 가 *아예 없는* 자리만 아래 '버려진 회차' 규칙이
    나이로 본다."""
    _seed_db()
    state_backup.backup()
    d = os.path.join(state_backup.BACKUP_DIR, "meta-깨짐")
    os.makedirs(d)
    with open(os.path.join(d, "meta.json"), "w", encoding="utf-8") as f:
        f.write("{ 이건 json 이 아니다")
    os.utime(d, (0, 0))                        # 1970년이어도 안 지운다
    assert state_backup.prune(days=0) == 1     # 판정 가능한 것만 지운다
    assert os.listdir(state_backup.BACKUP_DIR) == ["meta-깨짐"]


def test_prune_removes_an_abandoned_run_but_never_one_in_progress():
    """`meta.json` 없는 자리를 **영영** 보존하면 한 장 147MiB 가 그대로 쌓인다 —
    SIGKILL·정전으로 죽은 회차가 그 모양이다(실측 2026-09-13: 셋을 심고
    `prune(days=0)` 이 0건을 지웠다).

    **위험한 쪽은 반대 방향이다.** 나이를 안 보고 지우면 *지금 담는 중인* 백업을
    먹는다 — `backup()` 은 다 담은 뒤에야 `meta.json` 을 쓰므로 담는 중인
    디렉토리는 meta 없이 서 있다. 보존 창이 둘을 가르는 유일한 선이라 둘 다
    여기서 못박는다."""
    _seed_db()
    fresh = os.path.join(state_backup.BACKUP_DIR, "지금-담는-중")
    dead = os.path.join(state_backup.BACKUP_DIR, "죽은-회차")
    for d in (fresh, dead):
        os.makedirs(d)
        with open(os.path.join(d, "tracker.db"), "wb") as f:
            f.write("반쯤 담다 말았다".encode())
    aged = time.time() - 40 * 86400
    os.utime(dead, (aged, aged))

    assert state_backup.prune(days=14) == 1
    assert not os.path.isdir(dead), "버려진 회차는 걷어 간다"
    assert os.path.isdir(fresh), "담는 중인 회차를 먹으면 안 된다"


def test_prune_on_missing_dir_is_a_no_op():
    assert not os.path.isdir(state_backup.BACKUP_DIR)
    assert state_backup.prune() == 0


def test_prune_on_an_empty_destination_is_a_no_op():
    """목적지를 옮긴 첫 밤(2026-09-13)이 정확히 이 상태다 — 새 자리는 비어 있고
    옛 자리(`~/.watchdog/backup`)는 운영자가 따로 치운다. 빈 디렉토리에서
    예외가 나면 그날 타이머가 통째로 빨개진다."""
    os.makedirs(state_backup.BACKUP_DIR)
    assert os.listdir(state_backup.BACKUP_DIR) == []
    assert state_backup.prune() == 0
    assert state_backup.prune(days=0) == 0


def test_prune_never_reaches_outside_the_destination(tmp_path):
    """옛 자리를 지우는 것은 이 함수의 일이 아니다 — `BACKUP_DIR` 밖은 안 본다.

    목적지를 옮긴 뒤에도 옛 스냅샷은 디스크에 남아 있는데, prune 이 형제
    디렉토리까지 훑기 시작하면 **운영자가 확인하기 전에** 사라진다. 삭제는
    되돌릴 수 없으니 범위가 곧 계약이다."""
    _seed_db()
    state_backup.backup(now=dt.datetime.now() - dt.timedelta(days=99))
    legacy = tmp_path / "backup"                 # 옛 자리 대역(형제 디렉토리)
    legacy.mkdir()
    (legacy / "2026-01-01").mkdir()
    with open(legacy / "2026-01-01" / "meta.json", "w", encoding="utf-8") as f:
        f.write('{"backed_up_at": "2026-01-01T00:00:00"}')

    assert state_backup.prune(days=14) == 1      # 목적지 안의 것만 지운다
    assert (legacy / "2026-01-01").is_dir()      # 옛 자리는 그대로다


# ── 4-2. 바쁜 밤 — 지우다 멈춰도 다음 밤이 잇는가(이슈 #20872) ─────────────────

def _old(days=40):
    return state_backup.backup(now=dt.datetime.now() - dt.timedelta(days=days))


def test_prune_stops_at_the_deadline_and_the_next_run_finishes():
    _seed_db()
    old, new = _old(), state_backup.backup()
    assert state_backup.prune(days=14, stop=time.monotonic()) == 0      # 이미 시간이 다 됐다
    assert not os.path.isdir(old), "만료분은 이름부터 바뀐다 — 스냅샷으로 보이면 안 된다"
    assert state_backup.leftovers() == 1
    assert state_backup.latest()["dir"] == new and state_backup._snapshot_dirs(state_backup.BACKUP_DIR) == [new]
    assert state_backup.prune(days=14) == 1
    assert os.listdir(state_backup.BACKUP_DIR) == [os.path.basename(new)] and state_backup.leftovers() == 0


def test_a_snapshot_half_deleted_by_an_older_version_is_neither_newest_nor_kept():
    """2026-12-31 의 모양 — `meta.json` 이 먼저 지워지고 죽어 폴더 시각이 방금이다. 이름의 날짜로 본다."""
    _seed_db()
    new, half = state_backup.backup(), _old()
    os.unlink(os.path.join(half, "meta.json"))
    later = time.time() + 60
    os.utime(half, (later, later))
    assert state_backup.latest()["dir"] == new
    assert state_backup.prune(days=14) == 1 and not os.path.exists(half)


def test_prune_does_not_follow_links_out_of_the_snapshot(tmp_path):
    _seed_db()
    keep = tmp_path / "밖"
    keep.mkdir()
    (keep / "a").write_text("x")
    old = _old()
    os.symlink(keep, os.path.join(old, "link"))
    assert state_backup.prune(days=14) == 1
    assert (keep / "a").read_text() == "x"


def test_cli_running_out_of_time_is_not_a_failure(monkeypatch, capsys):
    """다 뜬 회차가 지우다 시간이 다 된 것은 실패가 아니다 — 실패로 서면 스냅샷을 못 뜬 밤과 안 갈린다."""
    _seed_db()
    _old()
    monkeypatch.setattr(state_backup, "PRUNE_STOP_SEC", 0)
    assert _load_cli().main([]) == 0
    assert "만료 0건 삭제 · 1건은 시간이 다 돼 다음 회차가 잇는다" in capsys.readouterr().out


def test_unit_waits_longer_than_the_prune_stop():
    unit = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "systemd",
                             "backup-state.service.in"), encoding="utf-8").read()
    [mins] = [int(x[len("TimeoutStartSec="):-len("min")]) for x in unit.splitlines() if x.startswith("TimeoutStartSec=")]
    assert mins * 60 >= state_backup.PRUNE_STOP_SEC + 600


def test_run_word_tells_a_taken_snapshot_from_a_missing_one():
    now = time.time()
    assert state_backup.run_word(now) == "스냅샷을 못 떴다(온전한 것이 한 장도 없다)"
    _seed_db()
    out = state_backup.backup(now=dt.datetime(2026, 12, 30, 4, 0))
    assert state_backup.run_word(now - 5) == "스냅샷은 떴다"
    assert state_backup.run_word(time.time() + 60) == "스냅샷을 못 떴다(마지막 온전한 것 12-30 04:00)"
    os.makedirs(os.path.join(state_backup.BACKUP_DIR, "2026-12-31"))      # 뜨다 죽은 반쪽은 세지 않는다
    assert state_backup.run_word(time.time() + 60) == "스냅샷을 못 떴다(마지막 온전한 것 12-30 04:00)"
    meta = state_backup.meta_of(out)
    meta["degraded"] = ["reports"]
    with open(os.path.join(out, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f)
    assert state_backup.run_word(now - 5) == "스냅샷은 떴는데 빠진 것이 있다"
    assert state_backup.run_word(None) == ""


# ── 5. 퇴화가 초록으로 나가지 않는가 ───────────────────────────────────────
#
# "담기는 담았는데 반쪽" 이 종료코드 0 으로 나가는 것이 이 절이 막는 사고다.
# 판정은 **절대 기대치가 아니라 회귀**라, 여기서 재는 성질은 둘이다: 퇴화는
# 우는가, 그리고 **갓 깐 머신은 조용한가**(양치기 소년이 된 경보는 없는 것보다
# 나쁘다 — 매일 밤 빨간 타이머는 곧 아무도 안 보는 타이머다).

def _drop_tree(name):
    """본문 트리 하나를 원본에서 통째로 없앤다 — 다음 백업이 그걸 못 담게 한다."""
    path = {n: p for k, n, p, _t in state_backup.sources() if k == "tree"}[name]
    shutil.rmtree(path)
    return path


def test_a_fresh_machine_with_no_prior_snapshot_is_quiet():
    """**양치기 소년 방지 — 이 그물이 없으면 판정을 절대 기대치로 되돌리게 된다.**

    갓 깐 관제소에는 `memos/` 도 `reports/` 도 없다. 그걸 결함으로 세면
    매일 밤 타이머가 빨개지고, 몇 주 뒤엔 사람이 그 빨강을 배경음으로 듣는다 —
    진짜 소실이 왔을 때 울릴 종이 그때 이미 없다. 견줄 기준선이 없으면 조용한
    것이 옳다."""
    _seed_db()
    out = state_backup.backup()
    meta = state_backup.meta_of(out)
    assert [n for n, r in meta["sources"].items() if r is None]  # 없는 게 실재한다
    assert state_backup.degradations(out) == []
    assert meta["degraded"] == []

    shutil.rmtree(state_backup.BACKUP_DIR)       # 정말 처음인 상태로 되돌린다
    assert _load_cli().main([]) == 0


def test_a_tree_held_before_and_missing_now_is_a_regression_that_blocks_prune(
        capsys):
    """어제 담은 `reports/` 를 오늘 못 담았으면 **그날 밤에 말해야 한다.**

    말하지 않으면 14일 뒤 prune 이 본문을 아직 든 마지막 스냅샷을 걷어 가고,
    그때는 복원할 것 자체가 없다. 그래서 퇴화한 회차는 종료코드 1 이면서
    **정리를 통째로 건너뛴다** — 경보를 울린 밤에 증거를 지우면 안 된다."""
    _seed_db()
    _seed_trees()
    held = state_backup.backup(now=dt.datetime.now() - dt.timedelta(days=40))
    _drop_tree("reports")

    # 보존 0일 — 정리가 돌기만 하면 위 스냅샷은 반드시 사라진다.
    assert _load_cli().main(["--keep-days", "0"]) == 1
    err = capsys.readouterr().err
    assert "퇴화" in err and "reports" in err
    assert "정리 생략" in err
    assert os.path.isdir(held), "퇴화한 밤은 성한 사본을 지워선 안 된다"


def test_the_complaint_survives_the_night_after():
    """**기준선이 형제 전부의 합집합인 이유가 이 테스트다.**

    최신 한 장만 기준선으로 삼으면 내일의 기준선이 오늘의 *이미 퇴화한*
    스냅샷이라 경보가 저절로 꺼진다. 그러고 나면 아무도 안 보는 사이 보존
    기간이 성한 마지막 사본을 걷어 간다 — 경보는 상태가 낫기 전엔 안 꺼져야
    한다."""
    _seed_db()
    _seed_trees()
    state_backup.backup(now=dt.datetime.now() - dt.timedelta(days=2))
    _drop_tree("reports")
    second = state_backup.backup(now=dt.datetime.now() - dt.timedelta(days=1))
    third = state_backup.backup()

    assert state_backup.degradations(second)
    assert state_backup.degradations(third), "이틀째에도 같은 결손이면 계속 울어라"
    assert state_backup.meta_of(third)["degraded"] == \
        state_backup.degradations(third)          # 기록과 판정이 한 함수에서 난다


def test_a_source_retired_from_sources_stops_the_alarm_by_itself(monkeypatch):
    """경보를 끄는 정상 경로가 **없으면 사람이 백업을 끈다.**

    트리를 일부러 그만 담기로 한 날(`sources()` 에서 뺀 날)까지 계속 울면,
    끄는 방법이 타이머를 끄는 것밖에 안 남는다. 은퇴는 퇴화가 아니다."""
    _seed_db()
    _seed_trees()
    state_backup.backup()
    _drop_tree("reports")
    assert state_backup.degradations(state_backup.backup())   # 아직은 결손이다

    real = state_backup.sources()
    monkeypatch.setattr(state_backup, "sources",
                        lambda: [e for e in real if e[1] != "reports"])
    out = state_backup.backup()
    assert "reports" not in state_backup.meta_of(out)["sources"]
    assert state_backup.degradations(out) == []


def _tree_path(name):
    """본문 트리 하나의 **원본** 경로 — `sources()` 에서 되읽는다."""
    return {n: p for k, n, p, _t in state_backup.sources() if k == "tree"}[name]


def test_a_tree_emptied_in_place_is_a_regression_too():
    """**`rm -rf ~/.watchdog/reports/*`** — 자리는 남고 속만 비었다.

    이 모양은 트리가 통째로 사라진 경우보다 조용하다: `_copy_tree` 가
    `files 0 · ok True` 를 내므로 "보고가 있으면 담은 것" 으로 세는 판정에는
    **영영** 안 걸린다. 그런데 복원하러 온 사람이 여는 것은 `meta.json` 이
    아니라 본문이라, 빈 트리는 트리가 없는 것과 같은 값이다 — 리포트 422행이
    안 열리는 그 상태다(머리말)."""
    _seed_db()
    _seed_trees()
    state_backup.backup(now=dt.datetime.now() - dt.timedelta(days=1))
    for name in os.listdir(_tree_path("reports")):
        shutil.rmtree(os.path.join(_tree_path("reports"), name))

    out = state_backup.backup()
    rep = state_backup.meta_of(out)["sources"]["reports"]
    assert rep and rep["files"] == 0 and rep["ok"] is True   # 보고는 성하다
    why = state_backup.degradations(out)
    assert why and "reports" in why[0] and "빈 채로" in why[0], why
    assert state_backup.meta_of(out)["degraded"] == why


def test_a_tree_that_has_never_held_anything_stays_quiet():
    """**양치기 소년 방지 — 위 판정의 반대쪽이다.**

    갓 깐 관제소의 `reports/` 는 자리만 있고 비어 있다. 그걸 매일 밤 빨갛게
    만들면 진짜 소실이 왔을 때 울릴 종이 이미 없다. 빈 것은 담은 것이 아니고
    (`_held`), **담은 적 없는 것은 못 담아도 회귀가 아니다** — 트리가 아예
    사라져도 마찬가지다."""
    _seed_db()
    for kind, _n, path, _t in state_backup.sources():
        if kind == "tree":
            os.makedirs(path, exist_ok=True)     # 자리는 있는데 비었다
    first = state_backup.backup(now=dt.datetime.now() - dt.timedelta(days=1))
    assert state_backup.meta_of(first)["sources"]["reports"]["files"] == 0

    assert state_backup.degradations(state_backup.backup()) == []
    shutil.rmtree(_tree_path("reports"))
    assert state_backup.degradations(state_backup.backup()) == []


def test_a_db_is_a_baseline_only_once_it_has_rows():
    """빈 DB 도 `integrity_check` 는 ok 를 낸다(`VERIFY_TABLES` 주석) — 그래서
    행 0 을 "담았다" 로 세면 **행이 전부 지워진 밤**이 조용히 지나간다.

    두 상태를 같이 잰다: 갓 깐 관제소(표만 있고 행 0)는 조용해야 하고, 행이
    한 번 생긴 뒤에 비면 그때부터는 회귀다."""
    tracker.connect().close()                    # 표만 있고 행이 없다
    state_backup.backup(now=dt.datetime.now() - dt.timedelta(days=3))
    quiet = state_backup.backup(now=dt.datetime.now() - dt.timedelta(days=2))
    assert state_backup.meta_of(quiet)["sources"]["tracker.db"]["rows"]["issue"] == 0
    assert state_backup.degradations(quiet) == [], "갓 깐 관제소는 조용하다"

    _seed_db()                                   # 행이 생겼다 — 이제 기준선이다
    state_backup.backup(now=dt.datetime.now() - dt.timedelta(days=1))
    conn = tracker.connect()                     # 그리고 잘려 나갔다
    try:
        for t in state_backup.VERIFY_TABLES:
            conn.execute(f'DELETE FROM "{t}"')
        conn.commit()
    finally:
        conn.close()

    out = state_backup.backup()
    assert state_backup.meta_of(out)["sources"]["tracker.db"]["ok"] is True
    why = state_backup.degradations(out)
    assert why and "tracker.db" in why[0] and "빈 채로" in why[0], why


def test_a_destination_that_falls_back_onto_the_source_disk_is_a_regression(
        monkeypatch):
    """디스크 분리는 **이 백업이 무엇을 막는가**를 정하는 성질이다 — 되돌아가면
    막는 것이 *실수로 지움* 뿐인 물건으로 조용히 강등된다.

    첫 백업에서 같은 디스크인 것은 회귀가 아니다(견줄 어제가 없다). 그 자리의
    신호는 CLI 경고 한 줄뿐이고, 그게 의도다."""
    _seed_db()
    monkeypatch.setattr(state_backup, "_same_device", lambda a, b: False)
    state_backup.backup(now=dt.datetime.now() - dt.timedelta(days=2))
    monkeypatch.setattr(state_backup, "_same_device", lambda a, b: True)
    second = state_backup.backup(now=dt.datetime.now() - dt.timedelta(days=1))
    why = state_backup.degradations(second)
    assert why and "디스크" in why[0]

    # **세 번째 밤이 이 그물의 무게중심이다.** 두 장만 두면 기준선이 어제 한
    # 장뿐이라 `held` 처럼 합집합이 아니라 *최신 우선*으로 적어도 똑같이
    # 빨개진다 — 실제로 `separate_disk = … is False`(최신 우선) 변이가 45개를
    # 통과했다. 셋째 밤의 기준선에는 **분리됐던 첫 밤과 같아진 둘째 밤이 같이**
    # 들어가므로, 합집합이라야 계속 운다. 안 울면 목적지가 원본 디스크로
    # 되돌아간 설치가 하룻밤 만에 조용해진다 — 백업의 첫 용도가 빠진 채로.
    assert state_backup.degradations(state_backup.backup()), \
        "분리됐던 적이 있으면 그 뒤로 계속 울어야 한다(합집합)"

    # 같은 디스크라도 **첫 백업**이면 조용하다 — 기준선이 없다.
    shutil.rmtree(state_backup.BACKUP_DIR)
    assert state_backup.degradations(state_backup.backup()) == []


def test_a_night_that_could_not_measure_the_disk_is_a_regression_too(
        monkeypatch):
    """**못 잰 밤은 초록이 아니다.**

    `_same_device` 가 `None` 이면 목적지든 원본이든 `stat` 이 실패했다는 뜻이라
    그 밤의 사본이 디스크 분리를 지키는지는 **아무도 모른다.** 모르는 것을
    초록으로 내보내면 목적지가 원본 디스크로 되돌아간 밤이 그 틈으로 같이
    나간다 — `is not False` 가 그래서 안전 기본값이고, `is True` 로 좁히는
    변이는 스위트에서 이 그물 하나만 빨갛게 만든다."""
    _seed_db()
    monkeypatch.setattr(state_backup, "_same_device", lambda a, b: False)
    state_backup.backup(now=dt.datetime.now() - dt.timedelta(days=1))
    monkeypatch.setattr(state_backup, "_same_device", lambda a, b: None)

    out = state_backup.backup()
    assert state_backup.meta_of(out)["same_device_as_source"] is None
    why = state_backup.degradations(out)
    assert why and "디스크" in why[0], why


def test_a_snapshot_that_cannot_be_judged_is_not_a_baseline():
    """기준선은 **meta 를 읽을 수 있는 스냅샷**뿐이다 — 반쯤 쓰다 죽은 디렉토리를
    기준선으로 세면 그 순간 "어제는 담았다" 가 근거 없는 주장이 된다."""
    _seed_db()
    junk = os.path.join(state_backup.BACKUP_DIR, "2026-01-01")
    os.makedirs(junk)
    with open(os.path.join(junk, "meta.json"), "w", encoding="utf-8") as f:
        f.write("{ 이건 json 이 아니다")
    assert state_backup.degradations(state_backup.backup()) == []


# ── 6. 복사 도중 원본이 움직여도 스냅샷이 살아남는가 ──────────────────────

def _race_copytree(monkeypatch, victim, error=None):
    """`copytree` 가 목록을 훑은 **뒤**, 그 파일을 복사하기 **직전**에 사건을 낸다.

    이게 실제 경합의 모양이다: `copytree` 는 `scandir` 로 목록을 먼저 잡고 한
    장씩 옮기므로, 그 사이에 지워진 파일은 목록엔 있는데 열 때 없다. 복사
    함수만 갈아 끼워 그 창을 결정론적으로 재현한다."""
    real = shutil.copytree

    def copy_fn(src, dst):
        if os.path.basename(src) == victim:
            if error is not None:
                raise error
            os.remove(src)                  # 목록에는 있었는데 이제 없다
        return shutil.copy2(src, dst)

    def racing(src, dst, *a, **kw):
        # `copytree` 는 하위 디렉토리로 **모듈 전역 이름**을 통해 재귀하므로
        # 이 래퍼가 다시 불린다 — 그때는 copy_function 을 이미 달고 온다.
        if a or "copy_function" in kw:
            return real(src, dst, *a, **kw)
        return real(src, dst, copy_function=copy_fn, **kw)

    monkeypatch.setattr(state_backup.shutil, "copytree", racing)


def test_a_file_that_vanishes_mid_copy_does_not_throw_away_the_whole_snapshot(
        monkeypatch):
    """04:00 에 누가 리포트 한 장을 지웠다고 **`tracker.db` 사본까지 버리면** 안 된다.

    `copytree` 는 통째 성공 아니면 통째 실패라, 고치지 않으면 파일 하나가
    `backup()` 의 `rmtree` 를 불러 그날 백업이 0장이 된다. 스냅샷이 한 시점이라는
    건 이미 이 모듈의 전제고(`_copy_tree` 머리말), 사라진 항목은 버릴 이유가
    아니라 **적어 둘 것**이다 — 복원하는 사람이 "원래 없었나 못 담았나" 를 meta
    로 가를 수 있어야 한다."""
    _seed_db(n_issue=2, n_log=3)
    made = _seed_trees()
    reports_dir = made["reports"][0]
    doomed = os.path.join(reports_dir, "seed", "사라질리포트.bin")
    with open(doomed, "wb") as f:
        f.write(b"\x00\xff" * 64)
    _race_copytree(monkeypatch, "사라질리포트.bin")

    out = state_backup.backup()              # 던지지 않는다

    db = os.path.join(out, "tracker.db")
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:                                     # 성한 사본이 그대로 살아 있다
        assert conn.execute("SELECT COUNT(*) FROM issue").fetchone()[0] == 2
    finally:
        conn.close()

    rep = state_backup.meta_of(out)["sources"]["reports"]
    assert rep["ok"] is True
    assert rep["vanished"] == [os.path.join("seed", "사라질리포트.bin")]
    assert "사라짐 1개" in state_backup.summary(out)   # journal 에도 나온다
    assert not os.path.exists(os.path.join(out, "reports", "seed",
                                           "사라질리포트.bin"))


def _race_whole_tree_rmtree(monkeypatch, name):
    """`copytree` 가 목록을 훑은 **뒤** 그 트리가 통째로 사라진다 — `rm -rf` 의 모양.

    `_race_copytree` 와 같은 창을 쓰되 없어지는 것이 한 장이 아니라 트리 전체다.
    방아쇠를 **그 트리 안의 파일로 한정**하는 게 이 헬퍼의 핵심이다: 아무 파일
    이나 방아쇠로 삼으면 앞 순서인 `files/` 를 복사하는 동안 `reports/` 가
    사라져, 정작 재려는 `isdir` **이후** 창이 아니라 그 이전 창(이미 `None` 을
    내던 갈래)이 걸린다 — 그러면 고치기 전 코드에서도 초록이 나온다."""
    path = _tree_path(name)
    real = shutil.copytree

    def copy_fn(src, dst):
        if _under(src, path):
            shutil.rmtree(path, ignore_errors=True)   # 목록엔 있었는데 트리가 없다
        return shutil.copy2(src, dst)

    def racing(src, dst, *a, **kw):
        if a or "copy_function" in kw:
            return real(src, dst, *a, **kw)
        return real(src, dst, copy_function=copy_fn, **kw)

    monkeypatch.setattr(state_backup.shutil, "copytree", racing)


def test_a_tree_that_vanishes_after_the_listing_is_not_a_green_run(
        monkeypatch, capsys):
    """**경보의 사거리가 초 단위 타이밍에 갈리면 그게 결함이다.**

    `copytree` 는 `scandir` 이 먼저라 트리가 사라지는 순간이 둘인데, 고치기
    전에는 그 둘이 다르게 떨어졌다: `isdir` 전이면 `None` → 퇴화 → 1, 목록을
    잡은 **뒤**면 `files 0 · ok True` → 퇴화 없음 → 0. 뒤쪽은 스냅샷 안에
    **빈 `reports/`** 를 세우고(머리말의 "목록엔 있는데 열면 없는") 정리까지
    돌려, 본문을 아직 든 마지막 사본이 14일 뒤 걷힌다. 그 갈래에 그물이 아예
    없어서 "빈 트리 보고" 로 바꾸는 변이(M12)가 45개를 전부 통과했다.

    한 장이 사라지는 관용(`…does_not_throw_away_the_whole_snapshot`)은 그대로
    둔다 — 여기서 재는 건 **뿌리**가 사라진 경우다. 그래서 같은 회차의
    `tracker.db` 사본이 살아 있는지도 함께 잰다."""
    _seed_db()
    _seed_trees()
    held = state_backup.backup(now=dt.datetime.now() - dt.timedelta(days=40))
    _race_whole_tree_rmtree(monkeypatch, "reports")

    # 보존 0일 — 정리가 돌기만 하면 위 스냅샷은 반드시 사라진다.
    assert _load_cli().main(["--keep-days", "0"]) == 1
    cap = capsys.readouterr()
    assert "퇴화" in cap.err and "reports" in cap.err
    assert "정리 생략" in cap.err
    assert os.path.isdir(held), "퇴화한 밤은 성한 사본을 지워선 안 된다"

    out = cap.out.split("백업: ", 1)[1].splitlines()[0]
    assert state_backup.meta_of(out)["sources"]["reports"] is None
    assert not os.path.exists(os.path.join(out, "reports")), \
        "빈 껍데기 디렉토리가 남으면 목록엔 백업인데 열면 없는 그 상태다"
    assert "reports=없음" in state_backup.summary(out)
    assert os.path.isfile(os.path.join(out, "tracker.db")), \
        "트리 하나 때문에 성한 DB 사본까지 버리면 관용의 방향이 거꾸로다"


def test_a_dangling_symlink_is_recorded_not_silently_skipped():
    """스냅샷은 **못 담은 것을 스스로 말한다**(`_copy_tree` 의 계약).

    끊어진 링크를 `ignore_dangling_symlinks` 로 조용히 건너뛰면 `vanished` 에
    한 줄도 안 남아, 복원하는 사람은 그 자리가 *원래 없었나 못 담겼나* 를 가를
    근거를 잃는다. 사라진 파일과 **같은 갈래로 관용하되 기록은 남긴다.**"""
    _seed_db()
    _seed_trees()
    link = os.path.join(_tree_path("reports"), "seed", "끊어진링크.bin")
    os.symlink(os.path.join(_tree_path("reports"), "없는파일.bin"), link)

    out = state_backup.backup()
    rep = state_backup.meta_of(out)["sources"]["reports"]
    assert rep["ok"] is True                      # 치명은 아니다
    assert rep["files"] == 1                      # 성한 파일은 그대로 담겼다
    assert os.path.join("seed", "끊어진링크.bin") in rep["vanished"], rep
    assert "사라짐" in state_backup.summary(out)   # journal 에도 나온다


def test_a_source_that_is_still_there_but_unreadable_is_still_fatal(monkeypatch):
    """**관용의 경계** — 사라진 것만 봐준다.

    권한 오류·I/O 오류처럼 원본이 멀쩡한데 못 담은 것은 종전대로 스냅샷을 통째
    버리고 던진다. 여기가 무너지면 위 완화가 "무슨 오류든 초록" 으로 번져,
    반쯤 담긴 스냅샷이 목록에 백업으로 선다."""
    _seed_db()
    _seed_trees()
    _race_copytree(monkeypatch, "reports.bin",
                   error=PermissionError(13, "Permission denied"))
    before = sorted(os.listdir(state_backup.BACKUP_DIR)) \
        if os.path.isdir(state_backup.BACKUP_DIR) else []
    with pytest.raises(shutil.Error):
        state_backup.backup()
    after = sorted(os.listdir(state_backup.BACKUP_DIR)) \
        if os.path.isdir(state_backup.BACKUP_DIR) else []
    assert after == before, "반쯤 담긴 디렉토리를 남기면 안 된다"


# ── 경로·상수 드리프트 그물 ────────────────────────────────────────────────

# 얼어붙은 이력 트리(이슈 #1096)의 **수집 시점** 경로 — 위 `_DEFAULTS` 와 같은 이유로 여기서 잡는다.
# 서빙 루트 대조(`_DEFAULTS` 순회)에는 넣지 않는다: 그 대조가 재는 것은 백업 목적지 쪽이다.
_FROZEN_DEFAULTS = {"nightly": state_backup.NIGHTLY_DIR,
                    "docs-stale": state_backup.DOCS_STALE_DIR}


def test_frozen_history_trees_point_at_live_dirs_and_tests_never_touch_them():
    """기본값은 라이브 `~/.watchdog/nightly`·`docs-stale` 이고, 테스트 안에서는 격리된 tmp 다.

    이 두 경로는 쓰는 모듈이 타워에 없어(143 컷오버) 다른 autouse 격리가 하나도 안 걸린다 —
    `_isolate_state_backup` 이 빠지면 `_seed_trees` 가 라이브 이력 디렉터리에 시드를 떨군다."""
    assert _FROZEN_DEFAULTS["nightly"].endswith("/.watchdog/nightly")
    assert _FROZEN_DEFAULTS["docs-stale"].endswith("/.watchdog/docs-stale")
    assert state_backup.NIGHTLY_DIR != _FROZEN_DEFAULTS["nightly"]
    assert state_backup.DOCS_STALE_DIR != _FROZEN_DEFAULTS["docs-stale"]


def test_restore_recipe_brings_back_frozen_history_trees():
    """RESTORE.md 가 두 이력 트리를 되살리는 줄을 싣고, 「담지 않은 것」에는 더는 안 적는다."""
    _seed_db()
    _seed_trees()
    out = state_backup.backup()
    with io.open(os.path.join(out, "RESTORE.md"), encoding="utf-8") as f:
        recipe = f.read()
    for name in ("nightly", "docs-stale"):
        assert f"cp -rn {os.path.join(out, name)}/. " in recipe
    skipped = recipe.split("## 담지 않은 것", 1)[1]
    assert "캐시 전부" in skipped
    assert "`docs-stale`·`cache`" not in skipped


def test_captured_defaults_are_the_real_ones_not_the_test_fixtures():
    """아래 서빙 루트 대조의 **전제를 직접 잰다.**

    `_DEFAULTS` 가 수집 시점 값이 아니게 되면(예: 누가 autouse 픽스처를 모듈
    스코프로 바꾸면) 대조가 tmp 경로끼리 이뤄져 **무엇을 넣어도 통과**한다.
    목적지가 `$HOME` 밖으로 나간 지금은 "`~/.watchdog` 아래가 아니다" 류의
    검사가 저절로 참이라 더더욱, 전제가 살아 있는지를 따로 봐야 한다."""
    # 자리는 site.toml `[backup] dir` 이다(이슈 #1051) — 사이트 설정 없는 스위트에선 비어 백업이 꺼진다.
    assert _DEFAULTS["backup"] == ""
    assert _DEFAULTS["reports"].endswith("/.watchdog/reports")
    assert _DEFAULTS["project-files"].endswith("/project-files")
    # 그리고 지금 이 테스트 안의 값은 격리된 tmp 여야 한다 — 둘이 같으면
    # 격리가 안 걸린 것이고, 그건 라이브를 건드리는 그물이라는 뜻이다.
    assert state_backup.BACKUP_DIR != _DEFAULTS["backup"]
    assert issue_report.REPORTS_DIR != _DEFAULTS["reports"]


def test_backup_destination_cannot_be_reached_through_the_console():
    """백업엔 DB 가 통째로 들어 있고 그 안엔 로그 본문이 있다 — 서빙되는 자리에
    두면 토큰·자격증명 문자열이 URL 하나로 나간다.

    **양방향으로 잰다.** 목적지가 서빙 루트 *아래*인지만 보면, 목적지를 상위
    디렉토리로 올리는 실수(`/` 나 `~/.watchdog` 자체)를 못 잡는다 — 그 경우엔
    서빙 루트가 목적지 *아래*가 되어 같은 사고가 반대 방향으로 난다.

    콘솔이 이 경로를 **알 길 자체**도 끊는다: 라우트는 경로 허용목록으로만
    분기하므로(`console.Handler.do_GET`), 새 라우트가 이 자리를 가리키려면
    리터럴을 적거나 `state_backup` 을 import 하는 수밖에 없다."""
    bk = EXAMPLE_BACKUP_DIR
    for name, root in _DEFAULTS.items():
        if name == "backup":
            continue
        assert not _under(bk, root), f"목적지가 {name}({root}) 아래다"
        assert not _under(root, bk), f"{name}({root}) 이 목적지 아래다"

    console_src = io.open(os.path.join(WD, "console.py"), encoding="utf-8").read()
    assert bk not in console_src
    assert not re.search(r"^import state_backup", console_src, re.M)


def test_destination_sits_on_a_different_device_check_is_measured_not_assumed():
    """디스크 분리는 **경로만 보고 알 수 없다** — 글자가 아무리 달라도 같은
    디스크일 수 있다. 그래서 `st_dev` 를 실제로 잰다.

    여기서 재는 것은 이 머신의 배치가 아니라(그러면 그물이 머신에 매인다)
    **판정 함수가 옳게 동작하는가**다: 같은 자리 둘은 True, 못 재는 자리는 None."""
    assert state_backup._same_device(str(tmp_here()), str(tmp_here())) is True
    assert state_backup._same_device("/그런경로없음/a", "/그런경로없음/b") is None


def test_meta_records_whether_the_destination_shares_a_disk_with_the_source():
    """조용히 같은 디스크로 되돌아가는 것이 이 판에서 막으려던 바로 그 퇴행이다 —
    스냅샷마다 그 사실이 기록돼 있어야 나중에 확인할 수 있다."""
    _seed_db()
    out = state_backup.backup()
    meta = state_backup.meta_of(out)
    assert meta["dest_root"] == state_backup.BACKUP_DIR
    # 테스트에선 목적지·원본이 같은 tmp 라 True 가 정상이다 — **필드가 실제로
    # 채워지는가**를 재는 것이지 이 머신의 배치를 재는 게 아니다.
    assert meta["same_device_as_source"] is True
    assert "⚠ **원본과 같은 물리 디스크에 있다**" in io.open(
        os.path.join(out, "RESTORE.md"), encoding="utf-8").read()


# ── bin/backup-state ──────────────────────────────────────────────────────

def _load_cli():
    """`test_bin_db.py`·`test_claude_test_gate.py` 와 같은 관용구 — 확장자 없는
    진입점도 pytest 가 그대로 잡는다."""
    path = os.path.join(WD, "bin", "backup-state")
    loader = importlib.machinery.SourceFileLoader("bin_backup_state_cli", path)
    spec = importlib.util.spec_from_loader("bin_backup_state_cli", loader)
    m = importlib.util.module_from_spec(spec)
    loader.exec_module(m)
    return m


def test_cli_runs_backup_then_prune_and_reports_what_it_took(capsys):
    _seed_db(n_issue=2, n_log=3)
    _seed_files("a.bin")
    assert _load_cli().main([]) == 0
    out = capsys.readouterr().out
    assert "백업:" in out and "issue 2" in out and "issue_log 3" in out
    assert f"보존 {state_backup.KEEP_DAYS}일" in out
    assert len(os.listdir(state_backup.BACKUP_DIR)) == 1


def test_cli_no_prune_deletes_nothing(capsys):
    """`--no-prune` 은 **아무것도 안 지운다** — 운영 자리에서 처음 손으로 돌릴 때
    쓰는 길이라, 여기서 새는 순간 검증이 곧 사고가 된다."""
    _seed_db()
    old = state_backup.backup(now=dt.datetime.now() - dt.timedelta(days=99))
    assert _load_cli().main(["--no-prune"]) == 0
    assert "정리 생략" in capsys.readouterr().out
    assert os.path.isdir(old)


def test_no_prune_still_says_the_night_was_degraded(capsys):
    """`--no-prune` 은 "아무것도 **지우지** 마라" 지 "아무것도 **말하지** 마라" 가
    아니다.

    손으로 돌려 보는 자리가 곧 퇴화를 처음 만나는 자리다. 여기서 0 이 나가면
    사람이 그 밤을 이미 한 번 초록으로 본 셈이 되고, 다음 날 타이머가 내는 1 을
    "오늘만 이상한 것" 으로 읽는다. 판정을 `--no-prune` 뒤로 옮기는 변이는
    스위트에서 이 그물 하나만 빨갛게 만든다 — 주석이 "먼저 본다" 를 load-bearing
    이라고 적어 두고도 그걸 재는 그물이 없었다."""
    _seed_db()
    _seed_trees()
    state_backup.backup(now=dt.datetime.now() - dt.timedelta(days=1))
    _drop_tree("reports")

    assert _load_cli().main(["--no-prune"]) == 1
    cap = capsys.readouterr()
    assert "퇴화" in cap.err and "reports" in cap.err
    assert "정리 생략(--no-prune)" not in cap.out, \
        "퇴화 갈래에서 이미 멈춰야 한다 — 지우지 않은 이유가 둘이면 안 된다"


def test_cli_dir_option_redirects_the_destination(tmp_path, capsys):
    _seed_db()
    dest = tmp_path / "다른자리"
    cli = _load_cli()
    # `--dir` 은 모듈 전역을 갈아 끼운다. autouse 격리가 매 테스트 다시 걸어
    # 주므로 새지는 않지만, 이 테스트가 무엇을 바꾸는지는 여기 적어 둔다.
    assert cli.main(["--dir", str(dest), "--no-prune"]) == 0
    assert os.path.isfile(os.path.join(str(dest), dt.date.today().isoformat(),
                                       "tracker.db"))
    assert str(dest) in capsys.readouterr().out


def test_cli_returns_nonzero_when_the_backup_fails(capsys):
    """oneshot 유닛이 사람에게 말하는 유일한 길이 종료코드다 — 실패를 0 으로
    내면 백업 없는 몇 달이 초록으로 지나간다."""
    assert not os.path.exists(tracker.DB_PATH)   # 원본이 없다
    assert _load_cli().main([]) == 1
    assert "백업 실패" in capsys.readouterr().err


def test_a_failed_run_never_prunes_what_the_last_good_one_left(monkeypatch):
    """실패한 밤은 **아무것도 지워선 안 된다.**

    뜨는 데 실패했다는 건 오늘 사본이 없다는 뜻이다. 그 밤에 만료분을 걷어 가면
    남은 마지막 사본이 사라진다 — 안전망이 제가 지키던 것을 치우는 모양이고,
    삭제라 되돌릴 수도 없다.

    순서(`backup()` 이 던지면 정리에 닿지 못한다)는 지금 옳지만 **종료코드만
    재는 그물은 그 순서를 지워도 초록이다** — 실패 갈래에 `prune` 을 옮겨 넣는
    변이가 35/35 를 통과했다(2026-09-13). 그래서 여기서는 코드가 아니라 *남아
    있는 스냅샷* 을 센다."""
    _seed_db()
    kept = state_backup.backup(now=dt.datetime.now() - dt.timedelta(days=99))
    calls = []
    real_prune = state_backup.prune

    def spy(*a, **kw):
        calls.append((a, kw))
        return real_prune(*a, **kw)      # 진짜로 지운다 — 불리면 kept 가 없어진다

    def boom(*_a, **_kw):
        raise RuntimeError("담다 죽었다")

    monkeypatch.setattr(state_backup, "prune", spy)
    monkeypatch.setattr(state_backup, "backup", boom)

    assert _load_cli().main([]) != 0
    assert calls == [], "실패한 밤에 정리가 돌면 마지막 사본이 사라진다"
    assert os.path.isdir(kept), "보존 기간이 지난 사본이라도 실패한 밤엔 남아야 한다"


# ── 6. `latest()` — 아무것도 안 떨어지는 밤을 잴 수 있나(이슈 #534) ────────────
#
# A(마지막 실행 실패)·B(타이머 안 뜸)를 다 통과하고도 백업이 **비어 있을** 수
# 있다. 그 마지막 구멍을 막는 것이 스냅샷 실물의 나이다 — 유닛 속성이 아니라
# 결과물을 재는 쪽이 끝단까지 정직하다. 이 함수는 **읽기 전용**이다.

def _plant(name, at=None, meta=True):
    """`BACKUP_DIR` 안에 스냅샷 흉내 디렉토리 하나. `at` 은 datetime."""
    d = os.path.join(state_backup.BACKUP_DIR, name)
    os.makedirs(d, exist_ok=True)
    if meta and at is not None:
        with open(os.path.join(d, "meta.json"), "w", encoding="utf-8") as f:
            json.dump({"backed_up_at": at.isoformat(timespec="seconds")}, f)
    elif at is not None:
        os.utime(d, (at.timestamp(), at.timestamp()))
    return d


def _tree_fingerprint(root):
    """`root` 아래 모든 경로 + 크기 + mtime — 읽기 전용임을 재는 자."""
    out = []
    for base, dirs, files in os.walk(root):
        for n in sorted(dirs) + sorted(files):
            p = os.path.join(base, n)
            st = os.stat(p)
            out.append((p, st.st_size, st.st_mtime))
    return sorted(out)


def test_latest_is_none_when_the_destination_does_not_exist_yet():
    """목적지를 막 옮긴 첫 밤이 이 상태다 — 예외가 나면 감시 한 바퀴가 통째로
    죽는다(`prune` 이 같은 이유로 같은 방어를 한다)."""
    assert not os.path.isdir(state_backup.BACKUP_DIR)
    assert state_backup.latest() is None


def test_latest_is_none_when_there_are_zero_snapshots():
    os.makedirs(state_backup.BACKUP_DIR)
    assert state_backup.latest() is None


def test_latest_picks_the_newest_by_timestamp_not_by_name():
    """이름은 `YYYY-MM-DD[-N]` 이라 **사전순이 시간순과 우연히 같을 뿐**이다.
    같은 날 두 번 돈 밤의 `-2` 형제(`_alloc_dir`)나 손으로 옮겨 둔 자리가 섞이면
    바로 갈린다 — 이름으로 고르면 **가장 낡은 스냅샷을 최신이라 보고**하고,
    그 순간 신선도 경보가 통째로 눈이 먼다."""
    old = _plant("2026-09-30", dt.datetime(2026, 9, 1, 4, 0, 0))
    new = _plant("2026-09-02", dt.datetime(2026, 9, 2, 4, 0, 0))
    got = state_backup.latest()
    assert got["dir"] == new, f"사전순으론 {os.path.basename(old)} 이 뒤다"
    assert got["at"] == dt.datetime(2026, 9, 2, 4, 0, 0).timestamp()


def test_latest_falls_back_to_directory_mtime_when_meta_is_missing():
    """`meta.json` 을 못 남기고 죽은 회차(SIGKILL·정전)도 **뜬 것은 뜬 것**이다 —
    빼고 세면 백업이 도는 밤에 "스냅샷이 없다"가 발행된다."""
    at = dt.datetime.now() - dt.timedelta(hours=3)
    d = _plant("반쯤-담다-죽은-회차", at, meta=False)
    got = state_backup.latest()
    assert got["dir"] == d
    assert abs(got["at"] - at.timestamp()) < 2


def test_latest_falls_back_to_mtime_when_meta_is_unreadable():
    at = dt.datetime.now() - dt.timedelta(hours=5)
    d = _plant("메타-깨짐", at, meta=False)
    with open(os.path.join(d, "meta.json"), "w", encoding="utf-8") as f:
        f.write("{ 이건 json 이 아니다")
    os.utime(d, (at.timestamp(), at.timestamp()))
    got = state_backup.latest()
    assert got["dir"] == d and abs(got["at"] - at.timestamp()) < 2


def test_latest_ignores_loose_files_next_to_the_snapshots():
    _plant("2026-09-02", dt.datetime(2026, 9, 2, 4, 0, 0))
    with open(os.path.join(state_backup.BACKUP_DIR, "메모.txt"), "w",
              encoding="utf-8") as f:
        f.write("사람이 둔 파일")
    assert os.path.basename(state_backup.latest()["dir"]) == "2026-09-02"


def test_latest_finds_a_real_snapshot_that_backup_just_made():
    """흉내 디렉토리가 아니라 **진짜 `backup()` 산출물**에 걸리는지 — 두 쪽이
    같은 `meta.json` 계약을 본다는 사실이 이 함수의 전제다."""
    _seed_db()
    out = state_backup.backup()
    got = state_backup.latest()
    assert got["dir"] == out
    assert abs(got["at"] - time.time()) < 120


def test_latest_never_writes_creates_or_deletes_anything():
    """감시는 5분마다 돈다 — 이 함수가 무엇 하나라도 만들거나 건드리면 그 부작용이
    하루 288번 쌓인다. 더 나쁜 것은 `prune` 과 같은 디렉토리를 보는 함수가 쓰기를
    한다는 사실 자체다."""
    _seed_db()
    state_backup.backup()
    _plant("메타-없음", dt.datetime.now() - dt.timedelta(days=1), meta=False)
    before = _tree_fingerprint(state_backup.BACKUP_DIR)
    for _ in range(3):
        state_backup.latest()
    assert _tree_fingerprint(state_backup.BACKUP_DIR) == before


# ── `[backup] dir` 의 꼴 — 깨진 값은 기동 거부다(이슈 #1051 리뷰) ──────────────────────────────────
#
# 문자열이 아니면 `expanduser` 의 TypeError 가 아니라 site.toml 오류(`SiteError`)여야 하고, 상대 경로는 실행
# 위치마다 다른 자리라 백업(타이머의 작업 디렉터리)과 점검(tick 의 작업 디렉터리)이 서로 다른 곳을 본다.

@pytest.mark.parametrize("site_text", ['[backup]\ndir = 5\n', '[backup]\ndir = "bk"\n'],
                         ids=["not-a-string", "relative"])
def test_backup_dir_refuses_broken_value(tmp_path, site_text):
    import subprocess
    home = tmp_path / "home"
    home.mkdir()
    site = tmp_path / "site.toml"
    site.write_text(site_text, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("WATCHDOG_", "PYTEST_"))}
    env.update(HOME=str(home), WATCHDOG_SITE=str(site), WATCHDOG_TRACKER_DB=str(tmp_path / "t.db"))
    code = "import sys; sys.path.insert(0, sys.argv[1]); import state_backup"
    p = subprocess.run([sys.executable, "-c", code, WD], env=env, capture_output=True, text=True,
                       timeout=120, cwd=str(tmp_path))
    assert p.returncode != 0, p.stdout
    assert "SiteError" in p.stderr and str(site) in p.stderr, p.stderr[-2000:]
    assert "backup.dir" in p.stderr, p.stderr[-2000:]
