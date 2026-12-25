"""주인 파일 `owner.json`(이슈 #20676 판 2) — 이 PC 가 관제소 PC 인가."""
import json
import os

import pytest

import owner


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path))
    return tmp_path


def test_no_file_means_this_pc_is_the_owner(home):
    assert owner.state() == owner.Owner(True, 0, "", "")
    owner.require("시험")


def test_write_and_read_back(home):
    assert owner.write(False, 3, "tower") == owner.Owner(False, 3, "tower", "")
    row = json.loads((home / "owner.json").read_text(encoding="utf-8"))
    assert (row["gen"], row["here"], row["owner"]) == (3, False, "tower") and row["at"]
    assert owner.write(True, 4, "tower") == owner.state() == owner.Owner(True, 4, "tower", "")
    assert not [n for n in os.listdir(home) if n.startswith("owner.json.") and n != "owner.json.lock"]


def test_root_argument_picks_another_place(home, tmp_path_factory):
    other = str(tmp_path_factory.mktemp("other"))
    owner.write(False, 1, "tower", root=other)
    assert owner.state(other).here is False and owner.state().here is True


def test_smaller_number_is_refused(home):
    owner.write(False, 5, "tower")
    with pytest.raises(ValueError, match="작다"):
        owner.write(True, 4, "lg")
    assert owner.state() == owner.Owner(False, 5, "tower", "")
    assert owner.write(False, 5, "lg").owner == "lg"      # 같은 번호는 받는다


@pytest.mark.parametrize("here,gen,name", [(1, 1, "a"), (True, -1, "a"), (True, True, "a"), (True, "3", "a"), (True, 1, None)])
def test_bad_values_are_not_written(home, here, gen, name):
    with pytest.raises(ValueError):
        owner.write(here, gen, name)
    assert not (home / "owner.json").exists()


@pytest.mark.parametrize("text", ["", "{", "[]", "null", '{"gen": 3}', '{"here": 1, "gen": 3, "owner": "x"}', "[" * 100000,
                                  '{"here": true, "gen": -1, "owner": "x"}', '{"here": true, "gen": true, "owner": "x"}',
                                  '{"here": true, "gen": 1, "owner": null}'])
def test_unreadable_file_is_never_the_owner(home, text):
    """「모른다」를 「주인이다」로 읽으면 작업자가 제 DB 에 조용히 쓴다."""
    (home / "owner.json").write_text(text, encoding="utf-8")
    o = owner.state()
    assert o.here is False and "owner.json" in o.error
    with pytest.raises(ValueError, match="덮어쓰지 않는다"):
        owner.write(True, 9, "tower")
    assert (home / "owner.json").read_text(encoding="utf-8") == text


def test_places_that_cannot_be_read(home):
    p = home / "owner.json"
    p.write_bytes(b"\xff\xfe\x00")
    assert owner.state().here is False
    p.unlink()
    p.mkdir()
    assert owner.state().here is False and owner.state().error
    p.rmdir()
    p.symlink_to(home / "nothing")
    assert owner.state().here is False and "가리키는" in owner.state().error
    p.unlink()
    p.write_text('{"here": true, "gen": 1, "owner": "a"}', encoding="utf-8")
    if os.getuid():
        p.chmod(0)
        assert owner.state().here is False
        p.chmod(0o600)                       # 권한이 풀리면 곧바로 다시 읽는다
    assert owner.state() == owner.Owner(True, 1, "a", "")


def test_change_is_seen_at_once(home):
    owner.write(True, 1, "tower")
    assert owner.state().here is True
    owner.write(False, 2, "lg")              # 다른 프로세스가 바꿔 끼운 것과 같은 길이다
    assert owner.state() == owner.Owner(False, 2, "lg", "")
    (home / "owner.json").unlink()
    assert owner.state().here is True


def test_require_says_one_line_and_exits_3(home, capsys):
    owner.write(False, 7, "tower")
    with pytest.raises(SystemExit) as e:
        owner.require("콘솔")
    assert e.value.code == 3
    err = capsys.readouterr().err
    assert err.count("\n") == 1 and "[콘솔]" in err and "tower" in err and "7" in err
    (home / "owner.json").write_text("{", encoding="utf-8")
    with pytest.raises(SystemExit) as e:
        owner.require("콘솔")
    assert e.value.code == 3 and "알 수 없다" in capsys.readouterr().err


def test_the_console_pc_keeps_no_permit(home):
    """작업자이던 PC 가 관제소가 되면 아무도 새로 안 적는 허가가 남아 그 PC 의 배경 세션이 모두 선다."""
    p = os.path.join(owner.wdhome.root(), "run", owner.PERMIT)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "w").close()
    owner.write(False, 1, "tower")
    assert os.path.exists(p)
    owner.write(True, 2, "lg")
    assert not os.path.exists(p)
    owner.write(True, 2, "lg")
