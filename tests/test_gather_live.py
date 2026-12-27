"""받기의 잠금과 합침 기록은 시험 안에서 운영 자리에 못 쓴다(이슈 #20676)."""
import os

import pytest

import gather
import wdhome


@pytest.fixture
def live(monkeypatch):
    """운영 자리를 가리키는 것처럼 — 쓰려고 하면 먼저 막혀야 한다."""
    home = os.path.join(sorted(wdhome._live_homes())[0], ".watchdog")
    monkeypatch.setattr(wdhome, "path", lambda *parts: os.path.join(home, *parts))
    made = []
    monkeypatch.setattr(os, "makedirs", lambda *a, **k: made.append(a))
    return made


def test_lock_refuses_the_live_folder(live):
    with pytest.raises(wdhome.LiveStateInTest), gather._lock("시험", 0):
        pass
    assert live == []


def test_merge_notes_refuse_the_live_folder(live, monkeypatch):
    out = {"rev-list": "a" * 40, "log": f"{'a' * 40} {'b' * 40} {'c' * 40}\n1\nboth: x.md\n\0"}
    monkeypatch.setattr(gather, "_git", lambda _top, name, *_a: out[name])
    with pytest.raises(wdhome.LiveStateInTest):
        gather._count("/t", "b", "HEAD", "c" * 40, "w1")
