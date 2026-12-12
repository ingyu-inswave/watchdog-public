"""gbrepos — 저장소 목록 규칙(설계 3절)."""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_HERE))     # plugins/gitbench
sys.path.insert(0, _HERE)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(_HERE))))     # 핵심(gbfixture → gbstore → wdhome)

import gbrepos  # noqa: E402
from gbfixture import _isolated_gbstore  # noqa: E402,F401  (저장 폴더 격리 — 자동 고정물)


def _repo_dir(p):
    (p / ".git").mkdir(parents=True)
    return p


def test_scan_registered_and_workdirs(tmp_path):
    root, reg = tmp_path / "root", tmp_path / "registered"
    reg.mkdir()
    _repo_dir(root / "a")
    (root / "b").mkdir()
    (root / "b" / ".git").write_text("gitdir: /somewhere\n")     # worktree 는 .git 이 파일
    (root / "c").mkdir()                                          # .git 없음
    repos = gbrepos.scan({"wd": {"path": str(reg), "base": "main"}}, [str(root)])
    assert [(r.key, r.kind) for r in repos] == [("r:wd", "r"), ("w:a", "w"), ("w:b", "w")]
    r = repos[0]
    assert (r.name, r.path, r.base) == ("wd", str(reg), "main")
    assert repos[1].base == "" and repos[1].path == str(root / "a")


def test_roots_skip_symlink_outside_and_dotnames(tmp_path):
    root, outside = tmp_path / "root", tmp_path / "outside"
    _repo_dir(root / "ok")
    _repo_dir(root / ".hidden")
    _repo_dir(root / "sp ace")
    _repo_dir(outside / "repo")
    os.symlink(outside / "repo", root / "out")
    assert [r.key for r in gbrepos.scan({}, [str(root)])] == ["w:ok"]


def test_root_symlink_alias_listed_once(tmp_path):
    # 심링크 별칭은 빠지고 심링크가 아닌 쪽이 남는다 — 이름 순서가 앞이든 뒤든
    root = tmp_path / "root"
    _repo_dir(root / "real")
    os.symlink(root / "real", root / "alias")          # 별칭이 이름순 앞
    assert [r.key for r in gbrepos.scan({}, [str(root)])] == ["w:real"]
    root2 = tmp_path / "root2"
    _repo_dir(root2 / "a-real")
    os.symlink(root2 / "a-real", root2 / "z-alias")    # 별칭이 이름순 뒤
    assert [r.key for r in gbrepos.scan({}, [str(root2)])] == ["w:a-real"]
    # 같은 폴더가 두 root 로 두 번 잡혀도 한 키(겹친 이름 번호도 붙지 않는다)
    assert [r.key for r in gbrepos.scan({}, [str(root2), str(root2)])] == ["w:a-real"]


def test_same_name_in_two_roots_gets_index(tmp_path):
    r1, r2 = tmp_path / "r1", tmp_path / "r2"
    _repo_dir(r1 / "x")
    _repo_dir(r2 / "x")
    _repo_dir(r2 / "y")
    keys = {r.key for r in gbrepos.scan({}, [str(r1), str(r2)])}
    assert keys == {"w:0-x", "w:1-x", "w:y"}


def test_registered_path_is_not_listed_twice(tmp_path):
    root = tmp_path / "root"
    _repo_dir(root / "main")
    _repo_dir(root / "other")
    link = tmp_path / "via-link"
    os.symlink(root / "main", link)                # 등록 경로가 심링크여도 realpath 로 같으면 뺀다
    repos = gbrepos.scan({"m": {"path": str(link), "base": "main"}}, [str(root)])
    assert [r.key for r in repos] == ["r:m", "w:other"]


def test_missing_root_and_bad_entries_are_ignored(tmp_path):
    root = tmp_path / "root"
    _repo_dir(root / "ok")
    assert [r.key for r in gbrepos.scan({}, [str(tmp_path / "nope"), str(root)])] == ["w:ok"]
    assert gbrepos.scan({"bad": {"path": "", "base": "main"}, "x": None}, []) == []


def test_sorted_by_name_per_branch(tmp_path):
    root = tmp_path / "root"
    for n in ("zeta", "alpha", "Mid"):
        _repo_dir(root / n)
    reg = tmp_path / "reg"
    reg.mkdir()
    repos = gbrepos.scan({"b": {"path": str(reg), "base": "m"}, "a": {"path": str(reg / "x"), "base": "m"}},
                         [str(root)])
    assert [r.key for r in repos if r.kind == "w"] == ["w:Mid", "w:alpha", "w:zeta"]
    assert [r.key for r in repos if r.kind == "r"] == ["r:a", "r:b"]


def test_find_unknown_is_none():
    assert gbrepos.find("w:nope", {}, []) is None and gbrepos.find("../x", {}, []) is None


def test_find_exact_key(tmp_path):
    root = tmp_path / "root"
    _repo_dir(root / "a")
    r = gbrepos.find("w:a", {}, [str(root)])
    assert r is not None and r.path == str(root / "a")
    assert gbrepos.find("w:a/", {}, [str(root)]) is None
    assert gbrepos.find("a", {}, [str(root)]) is None


def test_configured_shapes(monkeypatch, tmp_path):
    import config
    import sitecfg
    monkeypatch.setattr(config, "MERGE_REPOS", {"k": {"path": "/p", "base": "dev", "label": "x"}})
    monkeypatch.setattr(sitecfg, "section", lambda n: {"roots": ["~/foo"]} if n == "gitbench" else {})
    merge, roots = gbrepos.configured()
    assert merge == {"k": {"path": "/p", "base": "dev"}}
    assert roots == [os.path.expanduser("~/foo")]
    monkeypatch.setattr(sitecfg, "section", lambda n: {"roots": "notalist"})
    assert gbrepos.configured()[1] == []
