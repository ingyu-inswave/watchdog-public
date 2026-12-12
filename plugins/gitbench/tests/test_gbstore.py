"""gbstore — 즐겨찾기·지운 기록의 로컬 파일(0700·0600·원자적 쓰기), 깨진 파일의 500, 저장소 키별 분리."""
import ast
import os
import stat
import sys

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
_PLUGIN = os.path.dirname(_HERE)
_WD = os.path.dirname(os.path.dirname(_PLUGIN))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, _HERE)
sys.path.insert(0, _WD)

import gbstore  # noqa: E402
from gbfixture import api_get, api_post, page_scene, scene  # noqa: E402,F401
from gbfixture import _isolated_gbstore  # noqa: E402,F401  (저장 폴더 격리 — 자동 고정물)

SHA = "a" * 40
SHA2 = "b" * 40
R = "/gitbench/api/r:edge"
W = "/gitbench/api/w:wt"


def test_store_dir_is_under_state_root(tmp_path):
    """진짜 함수는 상태 뿌리 아래 `gitbench` — 자동 고정물이 바꾸기 전에 잡아 둔 `REAL_STORE_DIR` 로 경로만 잰다(쓰지 않는다).
    `monkeypatch.undo()` 로 되돌리면 루트 conftest 의 격리(tracker DB·사이트 설정·ssh 막기)까지 풀려서 쓰지 않는다."""
    import wdhome
    from gbfixture import REAL_STORE_DIR
    assert REAL_STORE_DIR() == wdhome.path("gitbench")
    assert gbstore.store_dir() == str(tmp_path / "gbstore")        # 이 시험 안에서는 격리된 자리


def test_every_test_file_takes_isolated_store():
    """그물 — 플러그인 tests/ 에는 conftest 가 없어서 시험 파일마다 머리에서 자동 고정물을 들여야 한다.
    빠뜨린 새 시험 파일은 실제 `~/.watchdog/gitbench` 에 쓸 수 있으니 여기서 빨강이 된다."""
    import glob
    files = sorted(glob.glob(os.path.join(_HERE, "test_*.py")))
    assert len(files) >= 15
    missing = []
    for f in files:
        tree = ast.parse(open(f, encoding="utf-8").read())
        top = [n for n in tree.body if isinstance(n, ast.ImportFrom) and n.module == "gbfixture"]
        if not any(a.name == "_isolated_gbstore" for n in top for a in n.names):
            missing.append(os.path.basename(f))
    assert not missing, f"머리에 `from gbfixture import _isolated_gbstore` 가 없다: {missing}"
    assert not os.path.exists(os.path.join(_HERE, "conftest.py"))


def test_favorites_empty_and_toggle_dedup():
    assert gbstore.favorites("r:a") == []
    assert gbstore.set_favorite("r:a", "refs/heads/x", True) == ["refs/heads/x"]
    assert gbstore.set_favorite("r:a", "refs/heads/y", True) == ["refs/heads/x", "refs/heads/y"]
    assert gbstore.set_favorite("r:a", "refs/heads/x", True) == ["refs/heads/x", "refs/heads/y"]   # 겹치면 한 번
    assert gbstore.favorites("r:a") == ["refs/heads/x", "refs/heads/y"]
    assert gbstore.set_favorite("r:a", "refs/heads/x", False) == ["refs/heads/y"]
    assert gbstore.set_favorite("r:a", "refs/heads/zz", False) == ["refs/heads/y"]                 # 없는 것 끄기는 그대로


def test_other_repo_keys_untouched():
    gbstore.set_favorite("r:a", "refs/heads/x", True)
    gbstore.set_favorite("w:b", "refs/heads/y", True)
    gbstore.set_favorite("r:a", "refs/heads/z", True)
    assert gbstore.favorites("w:b") == ["refs/heads/y"]
    gbstore.add_deleted("r:a", "n1", SHA)
    gbstore.add_deleted("w:b", "n2", SHA2)
    assert [d["name"] for d in gbstore.deleted("w:b")] == ["n2"]
    gbstore.drop_deleted("r:a", "n1", SHA)
    assert [d["name"] for d in gbstore.deleted("w:b")] == ["n2"] and gbstore.deleted("r:a") == []


def test_modes_and_atomic_write_leaves_no_temp():
    gbstore.set_favorite("r:a", "refs/heads/x", True)
    gbstore.add_deleted("r:a", "n1", SHA)
    d = gbstore.store_dir()
    assert stat.S_IMODE(os.stat(d).st_mode) == 0o700
    names = sorted(os.listdir(d))
    assert names == ["deleted.json", "favorites.json"]            # 임시 파일이 남지 않는다
    for n in names:
        assert stat.S_IMODE(os.stat(os.path.join(d, n)).st_mode) == 0o600


def test_deleted_newest_first_cut_to_50_and_drop_needs_both():
    for i in range(55):
        gbstore.add_deleted("r:a", f"b{i}", f"{i:040x}")
    rows = gbstore.deleted("r:a")
    assert len(rows) == 50
    assert [r["name"] for r in rows[:3]] == ["b54", "b53", "b52"] and rows[-1]["name"] == "b5"
    assert set(rows[0]) == {"name", "sha", "at"} and rows[0]["sha"] == f"{54:040x}"
    gbstore.drop_deleted("r:a", "b54", SHA)                        # sha 가 다르면 안 지운다
    gbstore.drop_deleted("r:a", "nope", f"{54:040x}")              # 이름이 다르면 안 지운다
    assert len(gbstore.deleted("r:a")) == 50
    gbstore.drop_deleted("r:a", "b54", f"{54:040x}")
    assert len(gbstore.deleted("r:a")) == 49 and gbstore.deleted("r:a")[0]["name"] == "b53"


def test_add_deleted_same_pair_kept_once_moved_to_front():
    gbstore.add_deleted("r:a", "n1", SHA)
    gbstore.add_deleted("r:a", "n2", SHA2)
    gbstore.add_deleted("r:a", "n1", SHA2)                         # 이름만 같고 sha 가 다르면 따로 남는다
    gbstore.add_deleted("r:a", "n1", SHA)                          # 같은 짝은 하나만 — 맨 앞으로
    assert [(d["name"], d["sha"]) for d in gbstore.deleted("r:a")] == [("n1", SHA), ("n1", SHA2), ("n2", SHA2)]


def _plant(name: str, raw: bytes) -> str:
    d = gbstore.store_dir()
    os.makedirs(d, mode=0o700, exist_ok=True)
    p = os.path.join(d, name)
    with open(p, "wb") as f:
        f.write(raw)
    return p


@pytest.mark.parametrize("raw", [b"{not json", b"[]", b'{"k": "x"}', b'{"k": [1]}', b'"s"'])
def test_corrupt_favorites_raise_store_error_untouched(raw):
    p = _plant("favorites.json", raw)
    with pytest.raises(gbstore.StoreError) as e:
        gbstore.favorites("r:a")
    assert p in str(e.value) and "즐겨찾기 파일이 깨짐" in str(e.value)
    with pytest.raises(gbstore.StoreError):
        gbstore.set_favorite("r:a", "refs/heads/x", True)
    with open(p, "rb") as f:
        assert f.read() == raw


@pytest.mark.parametrize("raw", [b"{not json", b"[]", b'{"k": "x"}', b'{"k": [{"name": "n"}]}'])
def test_corrupt_deleted_raise_store_error_untouched(raw):
    p = _plant("deleted.json", raw)
    for call in (lambda: gbstore.deleted("r:a"), lambda: gbstore.add_deleted("r:a", "n", SHA),
                 lambda: gbstore.drop_deleted("r:a", "n", SHA)):
        with pytest.raises(gbstore.StoreError):
            call()
    with open(p, "rb") as f:
        assert f.read() == raw


def test_corrupt_store_500_and_untouched(page_scene):
    """Review Focus 4 — 깨진 파일이면 읽기·쓰기 모두 500, 다른 저장소 즐겨찾기를 켜도 바이트 그대로."""
    for raw in (b"{oops", b"[]", b'{"k": "x"}'):
        p = _plant("favorites.json", raw)
        code, body = api_get(f"{R}/favorites")
        assert code == 500 and "즐겨찾기 파일이 깨짐" in body["error"] and p in body["error"]
        code, body = api_post(f"{W}/favorite", {"ref": "refs/heads/wtbranch", "on": "1"})
        assert code == 500 and "즐겨찾기 파일이 깨짐" in body["error"]
        with open(p, "rb") as f:
            assert f.read() == raw


def test_gbstore_imports_no_core_db_modules():
    src = open(os.path.join(_PLUGIN, "gbstore.py"), encoding="utf-8").read()
    mods = set()
    for n in ast.walk(ast.parse(src)):
        if isinstance(n, ast.Import):
            mods |= {a.name.split(".")[0] for a in n.names}
        elif isinstance(n, ast.ImportFrom):
            mods.add((n.module or "").split(".")[0])
    assert not mods & {"tracker", "teamsync", "teamschema", "console", "ui", "config"}, mods
