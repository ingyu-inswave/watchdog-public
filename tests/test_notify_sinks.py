import pytest

import notify
from helpers import _REAL_DISPATCH    # autouse 가 덮기 전의 진짜 함수


@pytest.fixture(autouse=True)
def _real_dispatch(monkeypatch):
    """conftest 가 막아 둔 `_dispatch` 를 이 파일 안에서만 되돌린다 — 발송처 표는 각 테스트가 가짜로 바꾼다."""
    monkeypatch.setattr(notify, "_dispatch", _REAL_DISPATCH)
    # 지연 등록(`_load_plugin_sinks`)은 기본으로 껐다 — 실 플러그인을 이 프로세스에 싣지 않는다.
    # 지연 등록을 재는 테스트가 스스로 False 로 되돌린다.
    monkeypatch.setattr(notify, "_SINKS_LOADED", True)


def test_dispatch_sends_to_every_enabled_sink_and_any_success_counts(monkeypatch):
    calls = []
    monkeypatch.setattr(notify, "_SINKS", {"a": lambda n: calls.append("a") or False,
                                           "b": lambda n: calls.append("b") or True})
    monkeypatch.setenv("WATCHDOG_NOTIFY_SINKS", "a,b")
    assert notify._dispatch({"title": "t"}) is True
    assert calls == ["a", "b"]


def test_dispatch_skips_unknown_sink_name_with_stderr(monkeypatch, capsys):
    monkeypatch.setattr(notify, "_SINKS", {})
    monkeypatch.setenv("WATCHDOG_NOTIFY_SINKS", "nope")
    assert notify._dispatch({"title": "t"}) is False
    assert "등록돼 있지 않다: nope" in capsys.readouterr().err


def test_dispatch_swallows_sink_exception(monkeypatch):
    def boom(n):
        raise RuntimeError("x")
    monkeypatch.setattr(notify, "_SINKS", {"a": boom})
    monkeypatch.setenv("WATCHDOG_NOTIFY_SINKS", "a")
    assert notify._dispatch({"title": "t"}) is False


def test_register_sink_rejects_same_name_with_other_function(monkeypatch):
    monkeypatch.setattr(notify, "_SINKS", {"ntfy": print})
    with pytest.raises(ValueError):
        notify.register_sink("ntfy", len)
    notify.register_sink("ntfy", print)          # 같은 함수는 무해


def test_register_sinks_inserts_nothing_when_a_later_pair_clashes(monkeypatch):
    table = {"ntfy": print}
    monkeypatch.setattr(notify, "_SINKS", table)
    with pytest.raises(ValueError, match="발송처 이름 겹침"):
        notify.register_sinks([("mail", len), ("ntfy", len)])
    assert table == {"ntfy": print}              # 앞 짝(mail)도 안 들어갔다


def test_register_sinks_rejects_duplicate_name_inside_the_batch(monkeypatch):
    table = {}
    monkeypatch.setattr(notify, "_SINKS", table)
    with pytest.raises(ValueError, match="발송처 이름 겹침"):
        notify.register_sinks([("mail", len), ("mail", print)])
    assert table == {}


def test_register_sinks_inserts_every_pair_when_all_pass(monkeypatch):
    table = {"ntfy": print}
    monkeypatch.setattr(notify, "_SINKS", table)
    notify.register_sinks([("mail", len), ("ntfy", print)])
    assert table == {"ntfy": print, "mail": len}


def test_emit_hands_six_key_note_to_dispatch(monkeypatch):
    got = {}
    monkeypatch.setattr(notify, "_dispatch", lambda n: got.update(n) or True)
    assert notify.emit("other", "제목", body="b", url="u", prio=4, tags=["x"]) is True
    assert set(got) == {"kind", "title", "body", "url", "prio", "tags"}


# ── 콘솔 밖 프로세스의 지연 등록(batch·merge-worker·remind·calsync·watch) ─────────────

_RECORDING_PLUGIN = (
    "CALLS = []\n"
    "def register(reg):\n"
    "    reg.sink('ntfy', lambda n: CALLS.append(n) or True)\n")


@pytest.fixture
def fake_plugin_dir(tmp_path, monkeypatch):
    import sys
    import plugin_registry
    root = tmp_path / "plugins"
    (root / "fakentfy").mkdir(parents=True)
    monkeypatch.setattr(plugin_registry, "PLUGINS_DIR", str(root))
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.setenv("WATCHDOG_PLUGINS", "fakentfy")
    monkeypatch.setenv("WATCHDOG_NOTIFY_SINKS", "ntfy")
    monkeypatch.setattr(notify, "_SINKS", {})
    monkeypatch.setattr(notify, "_SINKS_LOADED", False)
    monkeypatch.setattr(plugin_registry, "_HEADLESS", {})
    monkeypatch.setattr(plugin_registry, "_APPLIED", set())
    yield root / "fakentfy"
    sys.modules.pop("wdplugin_fakentfy", None)


def test_dispatch_lazily_loads_plugin_sink_once(fake_plugin_dir):
    import sys
    (fake_plugin_dir / "plugin.py").write_text(_RECORDING_PLUGIN, encoding="utf-8")
    assert notify._dispatch({"title": "t"}) is True
    calls = sys.modules["wdplugin_fakentfy"].CALLS
    assert calls == [{"title": "t"}]
    assert notify._SINKS_LOADED is True
    mod = sys.modules["wdplugin_fakentfy"]
    assert notify._dispatch({"title": "u"}) is True
    assert sys.modules["wdplugin_fakentfy"] is mod          # 다시 싣지 않았다
    assert [c["title"] for c in calls] == ["t", "u"]


def test_dispatch_survives_a_plugin_whose_register_raises(fake_plugin_dir, capsys):
    (fake_plugin_dir / "plugin.py").write_text(
        "def register(reg):\n    raise RuntimeError('boom')\n", encoding="utf-8")
    assert notify._dispatch({"title": "t"}) is False
    err = capsys.readouterr().err
    assert "등록 실패: fakentfy" in err and "등록돼 있지 않다: ntfy" in err
    assert notify._dispatch({"title": "u"}) is False         # 다시 시도하지 않는다
    assert "등록 실패" not in capsys.readouterr().err


def test_lazy_load_skips_plugin_the_console_already_loaded(fake_plugin_dir, monkeypatch, capsys):
    """`load_all` 이 실은 플러그인은 건너뛴다 — 같은 이름을 다른 함수로 다시 넣으면 거절되기 때문."""
    import sys
    import types
    sys.modules["wdplugin_fakentfy"] = types.ModuleType("wdplugin_fakentfy")
    (fake_plugin_dir / "plugin.py").write_text(_RECORDING_PLUGIN, encoding="utf-8")
    assert notify._dispatch({"title": "t"}) is False
    assert "등록 실패" not in capsys.readouterr().err

