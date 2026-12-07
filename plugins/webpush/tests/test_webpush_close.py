"""웹 푸시 거두기(이슈 #2406 W4) — 대기열(더하기·중복·상한·잠금), 다음 발송이 싣고 성공 때만 지움, 앱 열 때 거둔 표지 돌려주기."""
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
    wpfake.env(monkeypatch, tmp_path, "http://192.0.2.1/push", token="")
    assert wpsend.clear("n1") is True
    assert wpsend.queued() == []


def test_clear_adds_once_and_caps(monkeypatch, tmp_path):
    wpfake.env(monkeypatch, tmp_path, "http://192.0.2.1/push")
    assert wpsend.clear("n1") and wpsend.clear("n1") and wpsend.clear("n2")
    assert wpsend.queued() == ["n1", "n2"]
    assert wpsend.clear("bad tag") is False and wpsend.clear(None) is False
    for i in range(3, 130):
        wpsend.clear(f"n{i}")
    q = wpsend.queued()
    assert len(q) == wpsend.QUEUE_MAX and q[0] == "n30" and q[-1] == "n129"


def test_queue_lock_two_threads(monkeypatch, tmp_path):
    wpfake.env(monkeypatch, tmp_path, "http://192.0.2.1/push")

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
    wpfake.env(monkeypatch, tmp_path, "http://192.0.2.1/push")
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


def test_flush_sends_one_status_card_with_the_queue(monkeypatch, tmp_path):
    """거둘 것이 있을 때만 고정 표지 카드 한 장을 보낸다 — 건수는 열린 결정 수, 실패면 대기열이 남는다(이슈 #2428)."""
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        wpsend.flush()
        assert f.seen == []                                    # 거둘 것이 없으면 안 보낸다
        assert wpsend.clear("n1") and wpsend.clear("n2")
        f.answers[("POST", "/send")] = (503, {"code": "X"})
        wpsend.flush()
        assert wpsend.queued() == ["n1", "n2"]
        f.answers[("POST", "/send")] = (200, {"eventId": "1", "candidateCount": 1})
        wpsend.flush()
        b = f.seen[-1]["body"]
        assert b["closeTags"] == ["n1", "n2"] and wpsend.queued() == []
        assert b["notification"]["tag"] == wpsend.STATUS_TAG and b["notification"]["title"] == "답할 결정 없음"
        assert b["notification"]["url"].endswith("/decisions")
        _decision()
        wpsend.clear("n3")
        wpsend.flush()
        assert f.seen[-1]["body"]["notification"]["title"] == "답할 결정 1건"
        assert len(f.seen) == 3


def test_status_tag_is_not_a_push_service_topic():
    """서버는 `[A-Za-z0-9_-]{1,32}` 표지를 `Topic` 으로도 싣는다 — 카드가 그 꼴이면 폰이 꺼진 사이 앞 카드의 거두기가 사라진다."""
    import re
    assert wpsend.TAG_RE.fullmatch(wpsend.STATUS_TAG) and not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", wpsend.STATUS_TAG)


def test_new_decision_note_closes_the_status_card(monkeypatch, tmp_path):
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("POST", "/send")] = (200, {"eventId": "1", "candidateCount": 1})
        for i in range(25):
            wpsend.clear(f"n{i}")
        assert wpsend.send_note(dict(NOTE, kind="decision")) is True
        assert f.seen[-1]["body"]["closeTags"] == [wpsend.STATUS_TAG] + [f"n{i}" for i in range(19)]
        assert wpsend.queued() == [f"n{i}" for i in range(19, 25)]      # 못 실은 표지는 남는다


def test_resolved_returns_status_card_only_without_open_decisions():
    assert wpsend.resolved_tags([wpsend.STATUS_TAG]) == [wpsend.STATUS_TAG]
    _decision()
    assert wpsend.resolved_tags([wpsend.STATUS_TAG]) == []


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
const doc = {hidden: false, getElementById: () => null, querySelector: () => ({getAttribute: () => 'tok'}),
             addEventListener: (k, f) => { on[k] = f; }};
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
