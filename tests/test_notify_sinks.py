import pytest

import notify
from helpers import _REAL_DISPATCH    # autouse 가 덮기 전의 진짜 함수
from helpers import notices_to_phone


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


# ── 거두기 함수 표(이슈 #2354) — `register_sinks` 와 같은 「전부 검사 뒤 한꺼번에」 ─────────────

def test_register_clearers_inserts_nothing_when_a_later_pair_clashes(monkeypatch):
    table = {"ntfy": print}
    monkeypatch.setattr(notify, "_CLEARERS", table)
    with pytest.raises(ValueError, match="거두기 함수 이름 겹침"):
        notify.register_clearers([("mail", len), ("ntfy", len)])
    assert table == {"ntfy": print}
    notify.register_clearers([("ntfy", print)])          # 같은 함수는 무해
    assert notify.clearer("ntfy") is print and notify.clearer("discord") is None


def test_register_clearers_rejects_duplicate_name_inside_the_batch(monkeypatch):
    table = {}
    monkeypatch.setattr(notify, "_CLEARERS", table)
    with pytest.raises(ValueError, match="거두기 함수 이름 겹침"):
        notify.register_clearers([("mail", len), ("mail", print)])
    assert table == {}


# ── 해소 판정 표(이슈 #2355) — dedup 접두 → fn(row, now). 같은 「전부 검사 뒤 한꺼번에」 ──────────────

def test_register_resolvers_inserts_nothing_when_a_later_pair_clashes(monkeypatch):
    table = {"a:": print}
    monkeypatch.setattr(notify, "_RESOLVERS", table)
    with pytest.raises(ValueError, match="해소 판정 접두 겹침"):
        notify.register_resolvers([("b:", len), ("a:", len)])
    assert table == {"a:": print}
    with pytest.raises(ValueError, match="해소 판정 접두 겹침"):
        notify.register_resolvers([("c:", len), ("c:", print)])
    assert table == {"a:": print}
    notify.register_resolvers([("a:", print)])           # 같은 함수는 무해
    assert table == {"a:": print}


def test_check_resolvers_raises_without_inserting(monkeypatch):
    table = {"a:": print}
    monkeypatch.setattr(notify, "_RESOLVERS", table)
    with pytest.raises(ValueError, match="해소 판정 접두 겹침"):
        notify.check_resolvers([("b:", len), ("a:", len)])
    notify.check_resolvers([("b:", len), ("a:", print)])
    assert table == {"a:": print}


def test_resolver_for_picks_the_longest_matching_prefix(monkeypatch):
    monkeypatch.setattr(notify, "_RESOLVERS", {})
    notify.register_resolvers([("claude-", len), ("claude-relogin:", print)])
    assert notify.resolver_for("claude-relogin:edge04:abc") is print
    assert notify.resolver_for("claude-deadline:edge04:1") is len
    assert notify.resolver_for("blocked:0a1b2c3d") is None
    assert notify.resolver_for("") is None


def test_emit_hands_six_key_note_to_dispatch(monkeypatch):
    got = {}
    monkeypatch.setattr(notify, "_dispatch", lambda n: got.update(n) or True)
    assert notify.emit("other", "제목", body="b", url="u", prio=4, tags=["x"]) is True
    assert set(got) == {"kind", "title", "body", "url", "prio", "tags", "seq", "cls", "slot",   # 갈래·표지(이슈 #20072)
                        "lane", "mode", "shaped"}                                                    # 관심사 갈래·받는 방식(#20415 판 2)


def test_emit_without_url_opens_the_issue_it_belongs_to(monkeypatch):
    """주소 없이 보낸 알림도 이슈가 걸렸으면 누를 때 그 이슈가 열린다(이슈 #2406). 준 주소는 그대로다."""
    got = []
    monkeypatch.setattr(notify, "_dispatch", lambda note: got.append(note["url"]) or True)
    monkeypatch.setattr(notify.config, "OPS_SVC_BASE", "https://tower:8097/")
    notices_to_phone()      # 주소 없는 `other` 는 기록 갈래 — 공장값 알림함만이면 안 나간다(#20415 판 2)
    notify.emit("other", "이슈만", issue_id=12)
    notify.emit("other", "주소도", issue_id=13, url="https://tower:8097/merge")
    notify.emit("other", "둘 다 없음")
    assert got[:2] == ["https://tower:8097/issues/12", "https://tower:8097/merge"]
    # 둘 다 없으면 첫 화면이 아니라 알림함 그 행이다(이슈 #20415)
    assert got[2].startswith("https://tower:8097/notifications")


# ── 표지(이슈 #2354) — 발송 note 에 원장 행 번호를 싣는다(ntfy `sequence_id` 가 된다) ─────────────

def test_send_row_marks_note_with_its_ledger_row(monkeypatch):
    import tracker
    got = []
    monkeypatch.setattr(notify, "_dispatch", lambda n: got.append(dict(n)) or True)
    notices_to_phone()      # 주소 없는 `other` 는 기록 갈래다
    assert notify.emit("other", "표지") is True
    c = tracker.connect()
    try:
        nid = c.execute("SELECT MAX(id) FROM notification").fetchone()[0]
    finally:
        c.close()
    assert got[0]["seq"] == f"n{nid}"


def test_send_row_without_row_id_carries_no_sequence(monkeypatch):
    """원장 적재가 실패해 행 번호가 없으면 표지를 싣지 않는다 — 가리킬 행이 없다."""
    got = []
    monkeypatch.setattr(notify, "_dispatch", lambda n: got.append(dict(n)) or True)
    assert notify._send_row(None, None, {"title": "t"}) is True
    assert "seq" not in got[0]


# ── 콘솔 밖 프로세스의 지연 등록(batch·merge-worker·remind·calsync·watch) ─────────────

_RECORDING_PLUGIN = (
    "CALLS = []\n"
    "def register(reg):\n"
    "    reg.sink('ntfy', lambda n: CALLS.append(n) or True)\n"
    "    reg.sink_clear('ntfy', lambda seq: CALLS.append(seq) or True)\n")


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
    monkeypatch.setattr(notify, "_CLEARERS", {})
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


def test_headless_sinks_load_also_registers_the_clearer(fake_plugin_dir):
    """콘솔 밖 프로세스(tick)가 발송처를 싣는 자리에서 거두기 함수도 함께 든다(이슈 #2354)."""
    import sys
    import plugin_registry
    (fake_plugin_dir / "plugin.py").write_text(_RECORDING_PLUGIN, encoding="utf-8")
    assert plugin_registry.load_sinks() == ["ntfy"]
    assert notify.clearer("ntfy")("n7") is True
    assert sys.modules["wdplugin_fakentfy"].CALLS == ["n7"]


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


# ── 배포 중 판 엇갈림(이슈 #2378) ─────────────────────────────────────────────
# 2026-12-04 20:19 머지 워커가 제 손으로 배포한 뒤 첫 알림을 보냈다. 지연 등록이 그제야 새 ntfy 플러그인을 읽어
# 옛 `Reg`(새 API 가 없다)에 넣다 깨졌고 알림은 「등록 안 된 발송처: ntfy」로 남았다. 여기서는 「새 판 플러그인」을
# 옛 `Reg` 에 없는 API 를 부르는 plugin.py 로 흉내 낸다.

_NEWER_PLUGIN = (
    "def register(reg):\n"
    "    reg.sink('ntfy', lambda n: True)\n"
    "    reg.api_from_a_later_deploy('ntfy')\n")


def test_lazy_load_after_a_deploy_loses_the_sink(fake_plugin_dir, capsys):
    """고치기 전 모양 — 첫 발송 전에 배포가 플러그인을 덮으면 그 프로세스는 발송처를 잃는다."""
    (fake_plugin_dir / "plugin.py").write_text(_NEWER_PLUGIN, encoding="utf-8")   # 배포가 덮은 새 판
    assert notify._dispatch({"title": "머지 훅 실패"}) is False
    assert "등록돼 있지 않다: ntfy" in capsys.readouterr().err


def test_merge_worker_entry_preloads_sinks_so_a_deploy_cannot_strip_them(fake_plugin_dir, monkeypatch):
    """머지 워커 진입점(`_preload`)이 발송처를 미리 실어 두면 배포가 플러그인을 덮어도 알림이 나간다."""
    import sys
    import merge_worker
    monkeypatch.setattr(merge_worker, "_PRELOAD", ())        # 모듈 미리 싣기는 이 시험의 몫이 아니다
    (fake_plugin_dir / "plugin.py").write_text(_RECORDING_PLUGIN, encoding="utf-8")
    merge_worker._preload()                                   # 진입
    (fake_plugin_dir / "plugin.py").write_text(_NEWER_PLUGIN, encoding="utf-8")   # 워커가 배포
    assert notify._dispatch({"title": "머지 훅 실패"}) is True
    assert sys.modules["wdplugin_fakentfy"].CALLS == [{"title": "머지 훅 실패"}]


def test_preload_sinks_does_nothing_when_every_enabled_sink_is_there(fake_plugin_dir, monkeypatch):
    """콘솔처럼 이미 다 실린 프로세스에서는 플러그인을 다시 읽지 않는다."""
    monkeypatch.setattr(notify, "_SINKS", {"ntfy": lambda n: True})
    notify.preload_sinks()
    assert notify._SINKS_LOADED is False

