"""결정 알림의 보기 단추(이슈 #2406 W5) — `batch._decision_actions`, 결정 주소의 `o` 미리 고르기(`decisions.pick_option` →
대화 결정 카드 `#dec-<id>-o<n>`). ntfy 발송처가 이 단추로 몸통 탭을 지키는지는 `plugins/ntfy/tests/test_plugin_ntfy.py`."""
import json
import shutil
import subprocess
import types

import pytest

import batch
import decisions as dmod
import tracker
import ui

URL = "https://wd.example.com:8097/decisions?d=7"
_BUNDLE = ("[결정 필요] 팝업 화면 설계서 승인 — 다 썼고 승인받는다"
           " — 1) 승인: 이대로 승인 — 계획으로 넘어간다 (권장) / 고칠 곳을 적는다 — 덧붙일 글대로 고치고 다시 묻는다"
           " · 2) 상속 스위치 기본값: 꺼짐 — 물려받지 않는다 (권장) / 켜짐 — 그대로 물려받는다 · 기본값(답 없으면): 없음 — 기다린다")


@pytest.fixture()
def conn():
    c = tracker.connect()
    try:
        yield c
    finally:
        c.close()


def _row(options, body="b", title="t"):
    return {"body": body, "title": title, "default_note": "", "default_opt": None,
            "options": json.dumps(options, ensure_ascii=False)}


def test_actions_two_options_plus_open():
    acts = batch._decision_actions(_row(["A 에이전트+프로필 — 길게 설명", "현 상태 유지 — 아무것도 안 함"]), URL)
    assert acts == [{"action": "view", "label": "A 에이전트+프로필", "url": URL + "&o=1"},
                    {"action": "view", "label": "현 상태 유지", "url": URL + "&o=2"},
                    {"action": "view", "label": "결정 열기", "url": URL}]


def test_actions_three_options_take_first_two_and_cut_labels():
    acts = batch._decision_actions(_row(["가" * 50 + " => 뒤", "나 => 뒤", "다"]), URL)
    assert [a["label"] for a in acts] == ["가" * 30, "나", "결정 열기"]
    assert [a["url"] for a in acts] == [URL + "&o=1", URL + "&o=2", URL]


def test_actions_none_for_zero_one_option_or_bundle():
    assert batch._decision_actions(_row([]), URL) is None
    assert batch._decision_actions(_row(["하나"]), URL) is None
    assert batch._decision_actions(_row(["x", "y"], body="{broken"), URL) is not None
    d = tracker.parse_decision(_BUNDLE)
    # 묶음은 본문이 정한다 — 보기 칸이 둘이어도(현 상태 유지가 붙은 꼴 등) 단추를 달지 않는다
    bundle = {"body": _BUNDLE, "title": d["title"], "default_note": d["default_note"], "default_opt": None,
              "options": json.dumps(["1) 승인", tracker.STATUS_QUO_LABEL], ensure_ascii=False)}
    assert dmod.parse_bundle(bundle) is not None
    assert batch._decision_actions(bundle, URL) is None


def test_wake_emit_carries_actions(conn, monkeypatch):
    iid = tracker.create(conn, "결정 이슈", size="M")
    did = tracker.add_decision(conn, iid, title="고를 것", body="b", options=["가 — 설명", "나"])
    got = []
    monkeypatch.setattr(batch, "_decision_issue_live", lambda c, r: True)
    batch.wake_quiet_decisions(now=__import__("datetime").datetime.now().replace(hour=12).isoformat(timespec="seconds"),
                               emit_fn=lambda kind, title, **kw: got.append(kw) or (True, ""))
    mine = [kw for kw in got if kw["url"].endswith(f"/decisions?d={did}")]
    assert mine, got
    acts = mine[0]["actions"]
    assert [a["label"] for a in acts] == ["가", "나", "결정 열기"]
    assert acts[0]["url"] == mine[0]["url"] + "&o=1" and acts[-1]["url"] == mine[0]["url"]


def test_focus_redirect_carries_option(conn):
    iid = tracker.create(conn, "결정 이슈", size="M")
    did = tracker.add_decision(conn, iid, title="고를 것", body="b", options=["가", "나"])
    n = len(tracker.decision_options(tracker.get_decision(conn, did)))       # 「현 상태 유지」가 붙는다
    base = f"/issues/{iid}/talk#dec-{did}"
    assert dmod.focus_redirect({"d": [str(did)], "o": ["1"]}) == base + "-o1"
    assert dmod.focus_redirect({"d": [str(did)], "o": [str(n)]}) == base + f"-o{n}"
    for bad in ("0", str(n + 1), "x", "-1", "1e3", "9999", ""):
        assert dmod.focus_redirect({"d": [str(did)], "o": [bad]}) == base, bad
    assert dmod.focus_redirect({"d": [str(did)]}) == base
    assert dmod.focus_redirect({"o": ["1"]}) is None                         # d 없음 — 결정 화면 그대로


def test_focus_redirect_ignores_option_for_answered_and_bundle(conn):
    iid = tracker.create(conn, "결정 이슈", size="M")
    did = tracker.add_decision(conn, iid, title="고를 것", body="b", options=["가", "나"])
    tracker.answer_decision(conn, did, answer="1번", answer_opt=1, by="human")
    assert dmod.focus_redirect({"d": [str(did)], "o": ["1"]}) == f"/decisions?f=all&d={did}"
    d = tracker.parse_decision(_BUNDLE)
    bid = tracker.add_decision(conn, iid, title=d["title"], body=_BUNDLE, options=["1) 승인", "2) 상속"],
                               default_note=d["default_note"])
    assert dmod.parse_bundle(tracker.get_decision(conn, bid)) is not None
    assert dmod.focus_redirect({"d": [str(bid)], "o": ["1"]}) == f"/issues/{iid}/talk#dec-{bid}"


def test_deccard_hash_reads_option():
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — deccard.js 동작 검사를 건너뛴다")
    harness = ("var noop = function(){};"
               "var document = {addEventListener: noop, getElementById: function(){ return null; },"
               " querySelector: function(){ return null; }, querySelectorAll: function(){ return []; }, documentElement: {}};"
               "var window = {addEventListener: noop};\n")
    expr = ("['#dec', '#dec-12', '#dec-12-o2', '#dec-12-o', '#deck', '#dec-12-o2x', '']"
            ".map(function(h){ return window.esqDecCard.hashOf(h); })")
    p = subprocess.run([node, "-e", harness + str(ui.DECCARD_JS) + "\nconsole.log(JSON.stringify(" + expr + "));"],
                       capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout.strip().splitlines()[-1]) == [
        {"did": "", "o": 0}, {"did": "12", "o": 0}, {"did": "12", "o": 2}, None, None, None, None]


def _first_alert(conn, monkeypatch):
    import issues
    import notify
    iid = tracker.create(conn, "결정 이슈", size="M")
    got = []
    monkeypatch.setattr(notify, "emit_detail", lambda kind, title, **kw: got.append(kw) or (True, ""))
    issues.handle_log(iid, {"text": ["[결정 필요] 고를 것 — 왜 지금 묻는지 배경 한 문장이다 — 1) 가 — 가가 생긴다 "
                                     "2) 나 — 나가 생긴다 · 기본값(답 없으면): 1 · 가가 낫다"]})
    mine = [kw for kw in got if "/decisions?d=" in kw.get("url", "")]
    assert len(mine) == 1, got
    return mine[0]


def test_first_alert_of_a_new_decision_carries_buttons(conn, monkeypatch):
    """결정이 처음 뜰 때의 알림에도 보기 단추가 실린다 — 낮에 뜬 결정은 이 알림 하나뿐이다."""
    kw = _first_alert(conn, monkeypatch)
    assert [a["label"] for a in kw["actions"]] == ["가", "나", "결정 열기"]
    assert kw["actions"][1]["url"] == kw["url"] + "&o=2"


def test_first_alert_goes_out_when_buttons_fail(conn, monkeypatch):
    def boom(row, url):
        raise RuntimeError("단추 고장")
    monkeypatch.setattr(batch, "_decision_actions", boom)
    assert _first_alert(conn, monkeypatch)["actions"] is None


def test_team_decision_alert_carries_buttons(conn, monkeypatch):
    import notify
    import teamapply
    iid = tracker.create(conn, "팀 결정 이슈", size="M")
    did = tracker.add_decision(conn, iid, title="고를 것", body="b", options=["가 — 설명", "나"])
    got = []
    monkeypatch.setattr(notify, "emit_detail", lambda kind, title, **kw: got.append(kw) or (True, ""))
    teamapply.run_after(conn, types.SimpleNamespace(after=[("notify_decision", "제목", "본문", iid, did)]))
    assert [a["label"] for a in got[0]["actions"]] == ["가", "나", "결정 열기"]
