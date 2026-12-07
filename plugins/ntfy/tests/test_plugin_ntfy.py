"""ntfy 플러그인 — 발송처 한 자리(`ntfy`)를 등록하고, note 를 ntfy payload 로 바꿔 보낸다."""
import importlib.util
import os
import sys

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))    # 핵심(config)
import publish


def test_send_note_builds_ntfy_payload_and_publishes(monkeypatch):
    sent = []
    monkeypatch.setattr(publish, "publish", lambda p, **kw: sent.append(p) or True)
    assert publish.send_note({"kind": "other", "title": "t", "body": "b", "url": "https://x",
                              "prio": 4, "tags": ["a"]})
    assert sent[0]["title"] == "t" and sent[0]["priority"] == 4
    assert sent[0]["message"] == "b" and sent[0]["tags"] == ["a"]
    assert sent[0]["actions"][0]["url"] == "https://x"


def test_send_note_without_url_has_no_action_button(monkeypatch):
    sent = []
    monkeypatch.setattr(publish, "publish", lambda p, **kw: sent.append(p) or True)
    assert publish.send_note({"kind": "other", "title": "t", "body": "b", "url": "",
                              "prio": 3, "tags": []})
    assert "actions" not in sent[0]


def test_send_note_view_action_on_note_url_also_sets_body_tap(monkeypatch):
    """권한 요청 알림(이슈 #1992) — 단추가 note 주소를 여는 view 면 몸통 탭도 그 주소다. 주소가 다른 단추(복구 단추)만
    있으면 몸통 탭은 옛것 그대로 없다."""
    sent = []
    monkeypatch.setattr(publish, "publish", lambda p, **kw: sent.append(p) or True)
    view = [{"action": "view", "label": "열기", "url": "https://x/perm/k"}]
    assert publish.send_note({"kind": "perm_ask", "title": "t", "body": "b", "url": "https://x/perm/k",
                              "prio": 4, "tags": [], "actions": view})
    assert sent[0]["click"] == "https://x/perm/k" and sent[0]["actions"] == view
    other = [{"action": "http", "label": "복구", "url": "https://x/op/restart"}]
    assert publish.send_note({"kind": "watch_fail", "title": "t", "body": "b", "url": "https://x/infra",
                              "prio": 4, "tags": [], "actions": other})
    assert "click" not in sent[1] and sent[1]["actions"] == other


def test_send_note_keeps_body_tap_with_decision_option_buttons(monkeypatch):
    """결정 알림의 보기 단추(이슈 #2406 W5, `batch._decision_actions`) — 앞 두 보기 + 셋째 「결정 열기」(note 주소)라 몸통 탭이
    선다. 단추 셋이 ntfy 상한(3) 안이다."""
    import batch
    url = "https://x/decisions?d=7"
    acts = batch._decision_actions({"body": "b", "title": "t", "default_note": "", "default_opt": None,
                                    "options": '["가", "나"]'}, url)
    sent = []
    monkeypatch.setattr(publish, "publish", lambda p, **kw: sent.append(p) or True)
    assert publish.send_note({"title": "t", "body": "b", "url": url, "prio": 4, "tags": [], "actions": acts})
    assert sent[0]["click"] == url and sent[0]["actions"] == acts


def test_send_note_carries_sequence_id_from_note(monkeypatch):
    """표지(이슈 #2354) — note 의 `seq` 가 payload `sequence_id` 가 된다. 거두기(`clear`)가 그 값으로 가리킨다.
    `seq` 가 없으면 키도 없다(서버가 제 id 를 매긴다)."""
    sent = []
    monkeypatch.setattr(publish, "publish", lambda p, **kw: sent.append(p) or True)
    assert publish.send_note({"title": "t", "body": "b", "url": "", "prio": 3, "tags": [], "seq": "n14231"})
    assert sent[0]["sequence_id"] == "n14231"
    assert publish.send_note({"title": "t", "body": "b", "url": "", "prio": 3, "tags": []})
    assert "sequence_id" not in sent[1]


def test_send_note_returns_false_when_publish_fails(monkeypatch):
    monkeypatch.setattr(publish, "publish", lambda p, **kw: False)
    assert publish.send_note({"title": "t", "body": "", "url": "", "prio": 3, "tags": []}) is False


def test_plugin_registers_ntfy_sink():
    spec = importlib.util.spec_from_file_location("wdplugin_ntfy", os.path.join(_PLUGIN, "plugin.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    got = {}

    class Reg:
        def sink(self, name, fn):
            got[name] = fn

        def sink_clear(self, name, fn):
            got[f"{name}:clear"] = fn
    mod.register(Reg())
    assert got == {"ntfy": publish.send_note, "ntfy:clear": publish.clear}
