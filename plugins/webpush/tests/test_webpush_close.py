"""웹 푸시 거두기(이슈 #2406 W4) — 대기열(더하기·중복·상한·잠금), 다음 발송이 싣고 성공 때만 지움, 앱 열 때 거둔 표지 돌려주기.
맨 위 카드 쓰기·답 카드 닫기·본 때(이슈 #20072 Task 5)."""
import datetime
import json
import os
import sys
import threading

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))    # 핵심
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # wpfake
import pytest  # noqa: E402
import tracker  # noqa: E402
import wpfake  # noqa: E402
import wppage  # noqa: E402
import wpsend  # noqa: E402

NOTE = {"title": "t", "body": "b", "url": "https://wd.example.com/", "prio": 3, "tags": [], "seq": "n900"}


def test_clear_without_config_or_token_has_nothing_to_do(monkeypatch, tmp_path):
    """설정·토큰이 없으면 나간 웹 푸시도 없다 — True 이고 대기열은 안 만진다(False 면 ntfy 가 거둔 행이 안 닫힌다)."""
    wpfake.no_env(monkeypatch)
    monkeypatch.setenv("WATCHDOG_WEBPUSH_QUEUE", str(tmp_path / "q.json"))
    assert wpsend.clear("n1") is True
    assert not (tmp_path / "q.json").exists()
    wpfake.env(monkeypatch, tmp_path, "http://127.0.0.1:9/push", token="")
    assert wpsend.clear("n1") is True
    assert wpsend.queued() == []


def test_clear_adds_once_and_caps(monkeypatch, tmp_path):
    wpfake.env(monkeypatch, tmp_path, "http://127.0.0.1:9/push")
    assert wpsend.clear("n1") and wpsend.clear("n1") and wpsend.clear("n2")
    assert wpsend.queued() == ["n1", "n2"]
    assert wpsend.clear("bad tag") is False and wpsend.clear(None) is False
    for i in range(3, 130):
        wpsend.clear(f"n{i}")
    q = wpsend.queued()
    assert len(q) == wpsend.QUEUE_MAX and q[0] == "n30" and q[-1] == "n129"


def test_queue_lock_two_threads(monkeypatch, tmp_path):
    wpfake.env(monkeypatch, tmp_path, "http://127.0.0.1:9/push")

    def add(prefix):
        for i in range(40):
            wpsend.clear(f"{prefix}{i}")
    ts = [threading.Thread(target=add, args=(p,)) for p in ("a", "b")]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    q = wpsend.queued()
    assert len(q) == 80 and len(set(q)) == 80          # 잃은 쓰기 없음


def test_broken_queue_file_reads_empty(monkeypatch, tmp_path):
    wpfake.env(monkeypatch, tmp_path, "http://127.0.0.1:9/push")
    (tmp_path / "webpush-close.json").write_text("{not json", encoding="utf-8")
    assert wpsend.queued() == []
    assert wpsend.clear("n5") and wpsend.queued() == ["n5"]


def test_send_carries_close_tags_and_drops_only_on_success(monkeypatch, tmp_path):
    """가짜 서버로 구독 → 발송 → 거두기 흐름 한 번."""
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("PUT", "/subscriptions")] = (200, {"created": True})
        sub = {"endpoint": "https://fcm.googleapis.com/fcm/send/x", "keys": {"p256dh": "p", "auth": "a"}}
        assert json.loads(wppage.subscribe("", {"device": ["abcd1234"], "sub": [json.dumps(sub)]})[1])["ok"]
        for i in range(25):
            assert wpsend.clear(f"n{i}")
        f.answers[("POST", "/send")] = (503, {"code": "MESSAGING_EVENT_ID_UNAVAILABLE"})
        assert wpsend.send_note(NOTE) is False
        assert f.seen[-1]["body"]["closeTags"] == [f"n{i}" for i in range(20)]
        assert len(wpsend.queued()) == 25                      # 실패면 남는다
        f.answers[("POST", "/send")] = (200, {"eventId": "1", "candidateCount": 1})
        assert wpsend.send_note(NOTE) is True
        assert wpsend.queued() == [f"n{i}" for i in range(20, 25)]
        assert wpsend.send_note(NOTE) is True
        assert f.seen[-1]["body"]["closeTags"] == [f"n{i}" for i in range(20, 25)]
        assert wpsend.queued() == []
        assert wpsend.send_note(NOTE) is True
        assert "closeTags" not in f.seen[-1]["body"]


def _decision():
    """열린 결정 하나 — (이슈 번호, 결정 번호)."""
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "결정 있는 이슈", size="S")
        return iid, tracker.add_decision(conn, iid, title="t", body="b", options=["가", "나"])
    finally:
        conn.close()


def test_flush_sends_the_status_card_with_the_queue(monkeypatch, tmp_path):
    """쓸기 끝의 `flush` 는 맨 위 카드를 쓴다(이슈 #20072 판단 11) — 거둘 표지를 싣고, 실패하면 대기열이 남는다. 카드는 늘 서고
    글은 열린 결정을 할 일로 센다(옛 「답할 결정 N건」 카드를 갈음)."""
    conn = tracker.connect()
    try:      # 조용시간 없음 — 조용시간 앞 tick 이 「바뀐 것 없음」을 뒤집지 않게(시험이 도는 시각과 무관하게)
        tracker.setting_set(conn, "notify.quiet_from", "00:00")
        tracker.setting_set(conn, "notify.quiet_to", "00:00")
    finally:
        conn.close()
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        assert wpsend.clear("n1") and wpsend.clear("n2")
        f.answers[("POST", "/send")] = (503, {"code": "X"})
        wpsend.flush()
        assert wpsend.queued() == ["n1", "n2"]
        f.answers[("POST", "/send")] = (200, {"eventId": "1", "candidateCount": 1})
        wpsend.flush()
        b = f.seen[-1]["body"]
        assert b["closeTags"] == ["n1", "n2"] and wpsend.queued() == []
        assert b["notification"]["tag"] == wpsend.STATUS_TAG and b["notification"]["title"] == "할 일 없음"
        assert "/notifications?wdc=calm" in b["notification"]["url"]
        n = len(f.seen)
        wpsend.flush()
        assert len(f.seen) == n                                # 바뀐 것이 없고 한 시간 안이면 안 보낸다
        _decision()
        wpsend.flush()
        assert f.seen[-1]["body"]["notification"]["title"] == "할 일 1건 · 결정 1"


def test_status_tag_is_not_a_push_service_topic():
    """서버는 `[A-Za-z0-9_-]{1,32}` 표지를 `Topic` 으로도 싣는다 — 카드가 그 꼴이면 폰이 꺼진 사이 앞 카드의 거두기가 사라진다."""
    import re
    assert wpsend.TAG_RE.fullmatch(wpsend.STATUS_TAG) and not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", wpsend.STATUS_TAG)


def test_decision_note_no_longer_closes_the_status_card(monkeypatch, tmp_path):
    """카드는 늘 선다(판단 11) — 결정 알림이 카드를 닫지 않는다. 갱신은 tick 이 한다."""
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("POST", "/send")] = (200, {"eventId": "1", "candidateCount": 1})
        for i in range(25):
            wpsend.clear(f"n{i}")
        assert wpsend.send_note(dict(NOTE, kind="decision")) is True
        assert f.seen[-1]["body"]["closeTags"] == [f"n{i}" for i in range(20)]
        assert wpsend.queued() == [f"n{i}" for i in range(20, 25)]


def test_resolved_never_returns_the_card_or_non_ledger_tags():
    """맨 위 카드는 늘 선다 — 돌려주지 않는다. `i<id>`·`wd.talk.<이슈>` 표지는 원장 거둠 대상이 아니다."""
    assert wpsend.resolved_tags([wpsend.STATUS_TAG]) == []
    _decision()
    assert wpsend.resolved_tags([wpsend.STATUS_TAG, "i3", "wd.talk.7"]) == []


def _chat(iid, at):
    conn = tracker.connect()
    try:
        conn.execute("INSERT INTO issue_session_chat(issue_id,sid,mid,mode,text,created,state,updated)"
                     " VALUES(?,?,?,?,?,?,?,?)", (iid, "s", "m", "say", "글", at, "sent", at))
        conn.commit()
    finally:
        conn.close()


def _talk_note(iid):
    return dict(NOTE, kind="other", title=f"#{iid} 세션: 고쳤다", seq="n901", cls="reply", slot=f"wd.talk.{iid}")


def _card_state(tmp_path):
    return json.loads((tmp_path / "webpush-card.json").read_text(encoding="utf-8"))


def _later(minutes):
    return (datetime.datetime.now() + datetime.timedelta(minutes=minutes)).replace(microsecond=0).isoformat()


def test_flush_clears_talk_after_chat(monkeypatch, tmp_path):
    """판단 22 — 답 카드는 그 이슈에 글을 보내거나 그 이슈(대화 화면)를 열면 닫힌다. 관제소를 연 것만으로는 안 닫힌다."""
    iid, _ = _decision()
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("POST", "/send")] = (200, {"eventId": "1", "candidateCount": 1})
        assert wpsend.send_note(_talk_note(iid))
        wpsend.flush()
        assert f"wd.talk.{iid}" in _card_state(tmp_path)["talk"]
        assert f"wd.talk.{iid}" not in f.seen[-1]["body"].get("closeTags", [])
        _chat(iid, _later(1))
        wpsend.flush()
        assert f.seen[-1]["body"]["closeTags"] == [f"wd.talk.{iid}"]
        assert _card_state(tmp_path)["talk"] == {} and wpsend.queued() == []


def test_flush_clears_talk_after_issue_view(monkeypatch, tmp_path):
    iid, _ = _decision()
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("POST", "/send")] = (200, {"eventId": "1", "candidateCount": 1})
        assert wpsend.send_note(_talk_note(iid))
        conn = tracker.connect()
        try:
            tracker.seen_set(conn, iid, 1, _later(1))
        finally:
            conn.close()
        wpsend.flush()
        assert f.seen[-1]["body"]["closeTags"] == [f"wd.talk.{iid}"]


def test_seen_route_sets_seen_at(monkeypatch, tmp_path):
    """`POST /webpush/seen` — 본 때를 적고, 안 본 할 일이 있던 카드면 바로 회색(본 할 일)으로 바꿔 쓴다. `talk=<n>` 은 그 답 카드를 닫는다."""
    iid, _ = _decision()
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("POST", "/send")] = (200, {"eventId": "1", "candidateCount": 1})
        assert wpsend.push_card(force=True)
        assert "wdc=new" in f.seen[-1]["body"]["notification"]["url"]
        assert wpsend.send_note(_talk_note(iid))
        n = len(f.seen)
        code, body, _ = wppage.seen("/webpush/seen", {"talk": [str(iid)]})
        assert (code, json.loads(body)) == (200, {"ok": True})
        st = _card_state(tmp_path)
        assert st["seen_at"] and st["talk"] == {} and st["last_state"] == "calm"
        assert len(f.seen) == n + 1
        b = f.seen[-1]["body"]
        assert b["notification"]["title"] == "본 할 일 1건 남음" and "wdc=calm" in b["notification"]["url"]
        assert b["closeTags"] == [f"wd.talk.{iid}"]
        wppage.seen("/webpush/seen", {})                    # 이미 회색이면 다시 보내지 않는다
        assert len(f.seen) == n + 1


def test_seen_route_without_config_is_ok(monkeypatch, tmp_path):
    wpfake.no_env(monkeypatch)
    monkeypatch.setenv("WATCHDOG_WEBPUSH_CARD", str(tmp_path / "card.json"))
    code, body, _ = wppage.seen("/webpush/seen", {})
    assert (code, json.loads(body)) == (200, {"ok": True}) and not (tmp_path / "card.json").exists()


def test_resolved_returns_only_cleared_rows():
    conn = tracker.connect()
    try:
        ids = []
        for cleared in (None, "2026-12-06T10:00:00", None):
            cur = conn.execute("INSERT INTO notification(at,kind,title,sent,cleared_at) VALUES(?,?,?,?,?)",
                               ("2026-12-06T09:00:00", "decision", "x", 1, cleared))
            ids.append(cur.lastrowid)
        conn.commit()
    finally:
        conn.close()
    tags = [f"n{i}" for i in ids] + ["x1", "n", "n99999999"]
    assert wpsend.resolved_tags(tags) == [f"n{ids[1]}"]
    code, body, _ = wppage.resolved("", {"tags": [",".join(tags)]})
    assert (code, json.loads(body)) == (200, {"ok": True, "tags": [f"n{ids[1]}"]})
    assert wpsend.resolved_tags([]) == []


_OPEN_JS = r"""
const fs = require('fs'), vm = require('vm');
let shown = ['n1', 'n2'], on = {}, posts = [];
const note = t => ({tag: t, close: () => { shown = shown.filter(x => x !== t); }});
const reg = {active: null, getNotifications: async () => shown.map(note)};
const doc = {hidden: false, getElementById: () => null, querySelector: s => s.indexOf('data-token') >= 0 ? ({getAttribute: () => 'tok'}) : null,
             addEventListener: (k, f) => { on[k] = f; }, removeEventListener: () => {}};
const win = {isSecureContext: true, PushManager: 1, Notification: 1};
const box = {window: win, document: doc, localStorage: {getItem: () => null}, URLSearchParams, Date, Promise,
  Notification: {permission: 'granted'}, navigator: {serviceWorker: {getRegistration: async () => reg}},
  fetch: async (u, o) => { if (o && o.method === 'POST') posts.push(u); return {json: async () => ({ok: true, tags: ['n1', 'n3']})}; }};
vm.runInNewContext(fs.readFileSync(process.argv[1], 'utf8'), box);
const tick = () => new Promise(r => setTimeout(r, 20));
(async () => {
  const out = [];
  await tick(); out.push(shown.join());
  shown.push('n3'); doc.hidden = true; on.visibilitychange(); await tick(); out.push(shown.join());
  doc.hidden = false; on.visibilitychange(); await tick(); out.push(shown.join());
  console.log(JSON.stringify(out));
})();
"""


def test_앱을_열_때와_뒤에_있던_앱이_앞으로_올_때_거둔_알림을_닫는다():
    import shutil
    import subprocess
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — webpush.js 동작 검사를 건너뛴다")
    js = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web", "webpush.js")
    p = subprocess.run([node, "-e", _OPEN_JS, js], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    # 로드 때 n1 을 닫는다 · 가려질 때는 안 닫는다 · 다시 보일 때 n3 을 닫는다
    assert json.loads(p.stdout) == ["n2", "n2,n3", "n2"]


def test_flush_keeps_talk_after_a_scheduled_send(monkeypatch, tmp_path):
    """예약 발송(이슈 #20289, `via='sched'`)은 사람이 답을 본 증거가 아니다 — 답 카드를 닫지 않는다."""
    iid, _ = _decision()
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("POST", "/send")] = (200, {"eventId": "1", "candidateCount": 1})
        assert wpsend.send_note(_talk_note(iid))
        wpsend.flush()
        conn = tracker.connect()
        try:
            conn.execute("INSERT INTO issue_session_chat(issue_id,sid,mid,mode,text,created,state,updated,via)"
                         " VALUES(?,?,?,?,?,?,?,?,?)", (iid, "s", "m", "socket", "글", _later(1), "sent", _later(1), "sched"))
            conn.commit()
        finally:
            conn.close()
        wpsend.flush()
        assert f"wd.talk.{iid}" in _card_state(tmp_path)["talk"]
