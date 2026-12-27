"""플러그인이 창구에 내는 읽기와 부탁의 몸통(이슈 #20676 판 5) — 콘솔 밖의 창구 프로세스가 표식이 든 켠 플러그인만 싣나, 꺼진 것과 못 실은 것을 가르나."""
import json

import pytest

import errand
import farside
import plugin_registry

PLUGIN = """
def read(a):
    return {"status": 200}, str(a["act"]).encode()


def register(reg):
    reg.far_read("bench", read)
"""


@pytest.fixture
def ext(tmp_path, monkeypatch):
    """바깥 플러그인 폴더와, 아무것도 안 실은 등록부."""
    for name in ("_HEADLESS", "HEADLESS_FAILED", "FAR_READS", "FAR_DOS"):
        monkeypatch.setattr(plugin_registry, name, {})
    for name in ("_APPLIED", "_FAILED"):
        monkeypatch.setattr(plugin_registry, name, set())
    monkeypatch.setenv("WATCHDOG_PLUGIN_PATH", str(tmp_path / "ext"))
    monkeypatch.setattr(plugin_registry, "PLUGINS_DIR", str(tmp_path / "none"))
    (tmp_path / "ext").mkdir()
    (tmp_path / "none").mkdir()

    def add(name, code, mark=True):
        d = tmp_path / "ext" / name
        d.mkdir()
        (d / "plugin.py").write_text(code, encoding="utf-8")
        if mark:
            (d / plugin_registry.FAR_READ_MARK).write_text("")
        return d
    yield add
    import sys
    for name in [m for m in sys.modules if m.startswith("wdplugin_far")]:
        del sys.modules[name]


def ask(**a):
    verb = farside.VERBS["bench"]
    return verb.body(verb.check(a))


def test_the_window_answers_with_the_reader_of_a_plugin_that_is_on(ext, monkeypatch):
    monkeypatch.setenv("WATCHDOG_PLUGINS", "far_one")
    ext("far_one", PLUGIN)
    ext("far_two", "raise RuntimeError('켜지도 않은 것을 실었다')\n")
    assert ask(act="refs") == ({"status": 200}, b"refs")


def test_only_marked_plugins_are_run_in_the_window(ext, monkeypatch, tmp_path):
    """창구의 프로세스가 켠 플러그인을 모두 실행하지 않는다."""
    monkeypatch.setenv("WATCHDOG_PLUGINS", "far_one,far_other")
    ext("far_one", PLUGIN)
    ext("far_other", f"open({str(tmp_path / 'ran')!r}, 'w').close()\ndef register(reg):\n    pass\n", mark=False)
    assert ask(act="refs")[1] == b"refs" and not (tmp_path / "ran").exists()


def test_a_plugin_that_is_off_is_refused_in_words(ext, monkeypatch):
    monkeypatch.setenv("WATCHDOG_PLUGINS", "")
    ext("far_one", PLUGIN)
    with pytest.raises(farside.Refused, match="꺼져 있다"):
        ask(act="refs")


def test_a_plugin_that_could_not_load_is_a_failure_and_not_off(ext, monkeypatch):
    monkeypatch.setenv("WATCHDOG_PLUGINS", "far_one")
    ext("far_one", "raise RuntimeError('부서짐')\n")
    with pytest.raises(farside.Failed, match="부서짐") as e:
        ask(act="refs")
    assert e.value.code == "failed"


def test_registering_without_the_mark_turns_the_plugin_off(ext, monkeypatch):
    """콘솔에서는 되고 창구에서는 없는 읽기가 되지 않게."""
    d = ext("far_one", PLUGIN, mark=False)
    reg, why = plugin_registry._exec_register("far_one", str(d))
    assert reg is None and plugin_registry.FAR_READ_MARK in why


@pytest.mark.parametrize("name,fn", [("Bench", len), ("", len), ("bench", None)])
def test_a_bad_registration_is_refused(name, fn):
    with pytest.raises(ValueError):
        plugin_registry.Reg("p").far_read(name, fn)


def test_the_same_name_twice_is_refused(ext, monkeypatch):
    reg = plugin_registry.Reg("p")
    reg.far_read("bench", len)
    with pytest.raises(ValueError, match="겹친다"):
        reg.far_read("bench", len)
    monkeypatch.setenv("WATCHDOG_PLUGINS", "far_one,far_two")
    ext("far_one", PLUGIN)
    ext("far_two", PLUGIN)
    assert ask(act="refs")[1] == b"refs"            # 먼저 실은 것이 이기고 뒤의 것은 진 것으로 남는다
    assert "겹친다" in plugin_registry.HEADLESS_FAILED[("far_two", "far_reads")]
    assert json.dumps(sorted(plugin_registry.FAR_READS)) == '["bench"]'


# ── 부탁의 몸통 ─────────────────────────────────────────────────────────────

DOER = """
import work


def do(a):
    if a["act"] == "no":
        raise work.Refused("하지 않았다")
    if a["act"] == "boom":
        raise OSError("부서짐")
    return {"did": a["act"], "form": a["form"]}


def register(reg):
    reg.far_do("bench", do)
"""


def told(act="push", **more):
    row = errand.TABLE["bench"]
    return errand._outcome(row, row.check({"act": act, "key": "r:edge", "form": {"branch": ["refs/heads/x"]}, **more}))


def test_an_errand_runs_the_body_of_a_plugin_that_is_on(ext, monkeypatch):
    monkeypatch.setenv("WATCHDOG_PLUGINS", "far_one,far_other")
    d = ext("far_one", DOER, mark=False)
    (d / plugin_registry.FAR_DO_MARK).write_text("")
    ext("far_other", "raise RuntimeError('표식이 다른 것을 실었다')\n")
    assert told() == ("done", {"did": "push", "form": {"branch": ["refs/heads/x"]}})
    assert told("no") == ("refused", {"code": "refused", "reason": "하지 않았다"})
    state, got = told("boom")
    assert (state, got["code"]) == ("failed", "unsure")         # 어디까지 했는지 모른다


@pytest.mark.parametrize("on,code,word", [("", DOER, "꺼져 있다"), ("far_one", "raise RuntimeError('부서짐')\n", "부서짐")])
def test_an_errand_without_its_plugin_was_not_done(ext, monkeypatch, on, code, word):
    monkeypatch.setenv("WATCHDOG_PLUGINS", on)
    (ext("far_one", code, mark=False) / plugin_registry.FAR_DO_MARK).write_text("")
    state, got = told()
    assert (state, got["code"]) == ("refused", "refused") and word in got["reason"]


def test_a_body_without_the_mark_turns_the_plugin_off(ext):
    reg, why = plugin_registry._exec_register("far_one", str(ext("far_one", DOER)))
    assert reg is None and plugin_registry.FAR_DO_MARK in why


@pytest.mark.parametrize("bad", [{"act": "Push"}, {"key": 3}, {"form": {"branch": "x"}}, {"form": {"branch": [1]}}, {"form": []}, {"recorded": 1},
                                 {"argv": []}, {"act": None}])
def test_values_of_a_bad_shape_are_refused(bad):
    good = {"act": "restore-branch", "key": "w:x", "form": {"name": ["x"]}, "recorded": True}
    assert errand.TABLE["bench"].check(good) is good
    with pytest.raises(errand.Refused):
        errand.TABLE["bench"].check({**good, **bad})


@pytest.mark.parametrize("bad", [{"op": "place", "name": "a"}, {"op": "who", "name": "a"}, {"op": "switch", "name": "a"}, {"op": "switch", "name": "../a", "approve": True},
                                 {"op": "switch", "name": "a b", "approve": True}, {"op": "switch", "name": "a", "approve": True, "creds": "x"}])
def test_the_account_errand_takes_only_a_name(bad):
    check = errand.TABLE["acct"].check
    table = {"at": 1.5, "shared": ["0123456789abcdef"]} if bad["op"] == "switch" else {}
    assert check({"op": "who"}) and check({"op": "switch", "name": "edge-03", "approve": False, "at": 1.5, "shared": []})
    with pytest.raises(errand.Refused):
        check({**bad, **table})
