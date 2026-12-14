"""결정 카드에 쓴 내 글(이슈 #20260) — 글 가르기(`decisions.typed_text`), 대화 흐름의 내 말풍선, 대화 면 「내 글 목록」,
검색 색인의 결정 로그 도착 자리.

시각은 지금 기준 상대값이다(`talk_data.loc`) — 절대 날짜를 박지 않는다."""
import json
import sqlite3

import decisions
import indexer
import talk_data as tk
import talkflow
import talkmine
import talkview
import textindex
import tracker
import transcript_data as td
import ui
from helpers import sync_index


def _dec(conn, iid, sec, *, answer, opt=None, by="user", options=("가 고른다", "나 고른다"), title="고를 것", body=""):
    """답한 결정 한 건 → 행 dict. 답 로그(`[결정] 제목 → 답`)도 같은 시각에 남긴다(화면 답과 같은 꼴)."""
    did = tracker.add_decision(conn, iid, title=title, body=body, options=list(options), at=tk.loc(sec - 60))
    tracker.answer_decision(conn, did, answer=answer, answer_opt=opt, by=by, at=tk.loc(sec))
    tk.log(conn, iid, sec, f"[결정] {title} → {answer}", src="web")
    return dict(tracker.get_decision(conn, did))


# ── 글 가르기 ──────────────────────────────────────────────────────────────────

def test_typed_text_keeps_only_what_the_person_wrote():
    conn = tracker.connect()
    iid = tracker.create(conn, "가르기", size="S")
    assert decisions.typed_text(_dec(conn, iid, 10, answer="1) 가 고른다", opt=1)) == ""          # 보기만
    assert decisions.typed_text(_dec(conn, iid, 20, answer="가 고른다")) == ""                    # 옛 꼴(번호 없는 보기 글)
    assert decisions.typed_text(_dec(conn, iid, 30, answer="푸시수리만 미루자.", opt=1)) == "푸시수리만 미루자."   # 보기 + 덧붙인 글
    assert decisions.typed_text(_dec(conn, iid, 40, answer="너무 많아 관리가 필요해")) == "너무 많아 관리가 필요해"  # 자유 글
    # 사람이 화면에서 답한 것만 — 세션이 옮겨 적은 답·자동 확정·세션이 정한 것은 아니다
    for by in ("user-via-session", "default-auto", "session-default", "session-decided"):
        assert decisions.typed_text(_dec(conn, iid, 50, answer="세션이 적은 긴 글이다", by=by)) == ""


def test_typed_text_drops_image_tail_and_bundle_text():
    conn = tracker.connect()
    iid = tracker.create(conn, "묶음", size="S")
    tail = decisions.answer_images_suffix([("a.png", 7, "/x/a.png")])
    assert decisions.typed_text(_dec(conn, iid, 10, answer="그림 보고 고쳐 줘" + tail)) == "그림 보고 고쳐 줘"
    assert decisions.typed_text(_dec(conn, iid, 20, answer="1) 가 고른다" + tail, opt=1)) == ""
    body = ("[결정 필요] 승인 묶음 — 배경 글이다 — 1) 승인: 이대로 승인 — 넘어간다 (권장) / 고칠 곳을 적는다 — 다시 묻는다 · "
            "2) 자리: 위 — 위에 선다 (권장) / 아래 — 아래에 선다 · 기본값(답 없으면): 없음 — 기다린다")
    row = _dec(conn, iid, 30, answer="x", options=(), title="승인 묶음", body=body)
    b = decisions.parse_bundle(row)
    assert b is not None
    made = decisions.bundle_text(b, [0, 1])
    conn.execute("UPDATE issue_decision SET answer=? WHERE id=?", (made, row["id"]))
    assert decisions.typed_text(dict(tracker.get_decision(conn, row["id"]))) == ""
    conn.execute("UPDATE issue_decision SET answer=? WHERE id=?", (made + " — 아래가 더 낫다", row["id"]))
    assert decisions.typed_text(dict(tracker.get_decision(conn, row["id"]))) == "아래가 더 낫다"
    # 묶음은 보기 번호 없이 저장된다 — 말풍선 머리의 「고른 보기」는 고른 조합 요약이다(리뷰 Important 1)
    bundled = dict(tracker.get_decision(conn, row["id"]))
    want = decisions.bundle_short(b, [0, 1])
    assert want.startswith("이대로 승인") and "아래" in want and decisions.picked_label(bundled) == want
    assert ui.esc(want) in talkview.dec_mine_html(iid, bundled, "아래가 더 낫다", key="m:dec-1")


def test_typed_text_drops_image_only_and_other_people():
    conn = tracker.connect()
    iid = tracker.create(conn, "남의 답", size="S")
    tail = decisions.answer_images_suffix([("a.png", 7, "/x/a.png")])
    # 글 없이 그림만 보낸 답 — 서버가 넣은 「(그림으로 답했다)」는 사람이 쓴 글이 아니다
    assert decisions.typed_text(_dec(conn, iid, 10, answer=decisions.IMAGE_ONLY_TEXT + tail)) == ""
    # 팀 서버에서 받은 남의 답도 answered_by='user' 다 — answered_login 이 이 콘솔의 사람이 아니면 내 글이 아니다
    row = _dec(conn, iid, 20, answer="팀원이 쓴 글")
    conn.execute("UPDATE issue_decision SET answered_login='teammate' WHERE id=?", (row["id"],))
    other = dict(tracker.get_decision(conn, row["id"]))
    assert decisions.typed_text(other) == "" and decisions.typed_text(other, "me-login") == ""
    assert decisions.typed_text(other, "TEAMMATE") == "팀원이 쓴 글"              # 그 사람의 콘솔에서는 내 글
    assert decisions.typed_text(_dec(conn, iid, 30, answer="여기서 쓴 글"), "me-login") == "여기서 쓴 글"   # 빈 login = 이 콘솔
    # 내 글 목록도 같은 잣대 — 합류하지 않은 콘솔이면 login 이 남은 답은 빠진다
    assert [t for _d, t in talkmine.dec_rows(conn, iid)] == ["여기서 쓴 글"]


def test_picked_label_and_log_pairing():
    conn = tracker.connect()
    iid = tracker.create(conn, "짝", size="S")
    a = _dec(conn, iid, 10, answer="메모다", opt=2)
    b = _dec(conn, iid, 20, answer="2) 나 고른다", opt=2, title="둘째")
    assert decisions.picked_label(a) == "2) 나 고른다" and decisions.picked_label(_dec(conn, iid, 30, answer="글")) == ""
    rows = [a, b]
    assert decisions.typed_log_id("[결정] 고를 것 → 메모다", tk.loc(12), rows) == a["id"]
    assert decisions.typed_log_id("[결정] 고를 것 → 메모다", tk.loc(30), rows) is None          # 시각 밖
    assert decisions.typed_log_id("[결정] 둘째 → 2) 나 고른다", tk.loc(20), rows) is None        # 보기만 고른 답
    assert decisions.typed_log_id("[메모] 고를 것 → 메모다", tk.loc(10), rows) is None


# ── 대화 흐름의 내 말풍선 ───────────────────────────────────────────────────────

def _issue_with_round(conn, tmp_path, monkeypatch):
    iid = tracker.create(conn, "흐름", size="S")
    sid, _bg = tk.session(conn, iid, 0, n=1)
    tk.transcript(tmp_path, monkeypatch, sid, [td.turn_user("일", "p1", ts=tk.z(1)), td.answer("답", ts=tk.z(5))])
    return iid, sid


def test_flow_draws_typed_answer_as_my_bubble(tmp_path, monkeypatch):
    conn = tracker.connect()
    iid, _sid = _issue_with_round(conn, tmp_path, monkeypatch)
    typed = _dec(conn, iid, 100, answer="푸시수리만 미루자.", opt=1, title="깨울까")
    picked = _dec(conn, iid, 200, answer="2) 나 고른다", opt=2, title="고를까")
    free = _dec(conn, iid, 300, answer="늘진 않았다고 해도 너무 많아", title="띄울까")
    f = talkflow.build(conn, iid, frm=tk.loc(0))
    mine = [it for it in f["items"] if it["kind"] == "decmine"]
    assert [it["row"]["id"] for it in mine] == [typed["id"], free["id"]]
    assert [it["key"] for it in mine] == [f"m:dec-{typed['id']}", f"m:dec-{free['id']}"]
    hist = [it["ev"] for it in f["items"] if it["kind"] == "hist" and it["ev"]["kind"] == "dec_a"]
    assert [[d["id"] for d in ev["rows"]] for ev in hist] == [[picked["id"]]]               # 보기만 고른 답은 결정 줄 그대로
    logs = [it["ev"]["row"]["text"] for it in f["items"] if it["kind"] == "hist" and it["ev"]["kind"] == "log"]
    assert not [t for t in logs if t.startswith("[결정]")]                                    # 답 로그는 여전히 짝으로 빠진다
    html = "".join(talkview.render_items(iid, f, token="t"))
    assert html.count('class="ln mine decmine"') == 2
    assert f"결정 {iid}.{typed['seq']} 답 · 깨울까" in html and "고른 보기 1) 가 고른다" in html
    assert "늘진 않았다고 해도 너무 많아" in html and f"d={free['id']}\"" in html.replace("&amp;", "&")
    assert "결정 답함 · 고를까" in html and "결정 답함 · 깨울까" not in html


def test_same_minute_bundle_keeps_the_answer_line_key(tmp_path, monkeypatch):
    """같은 분에 답한 결정 둘 — 첫 결정이 말풍선으로 빠져도 남은 결정 줄의 열쇠는 묶음 첫 결정이다(`#da-<첫 id>` 도착)."""
    conn = tracker.connect()
    iid, _sid = _issue_with_round(conn, tmp_path, monkeypatch)
    # 답 줄은 분(`[:16]`)으로 묶인다. `T0` 는 분 머리가 아니라 120·121 이 분 경계를 걸치면(60번에 1번) 묶음이 갈린다 —
    # 둘을 같은 분의 머리 두 초에 둔다(이슈 #20422, 공개 발행 빨강)
    s = 120 - (tk.T0 + 120) % 60
    a = _dec(conn, iid, s, answer="이건 손으로 쓴 글이다", title="첫째")
    _dec(conn, iid, s + 1, answer="1) 가 고른다", opt=1, title="둘째")
    f = talkflow.build(conn, iid, frm=tk.loc(0))
    html = "".join(talkview.render_items(iid, f, token="t"))
    assert f'data-k="h:dec_a:{a["id"]}"' in html and f'data-k="m:dec-{a["id"]}"' in html


# ── 내 글 목록 ────────────────────────────────────────────────────────────────

def test_mine_list_has_typed_answers_in_time_order(tmp_path, monkeypatch):
    conn = tracker.connect()
    iid, sid = _issue_with_round(conn, tmp_path, monkeypatch)
    tk.chat(conn, iid, 50, sid, "c0000000a", "첫 글")
    v0, n0 = talkmine.version(conn, iid), talkmine.count(conn, iid)
    d = _dec(conn, iid, 100, answer="결정에 쓴 글", opt=1)
    _dec(conn, iid, 110, answer="1) 가 고른다", opt=1, title="보기만")
    tk.chat(conn, iid, 150, sid, "c0000000b", "둘째 글")
    got = talkmine.items(conn, iid, threads=talkflow.threads(conn, iid, agents={}, registry=[]))
    assert [x["mid"] for x in got] == ["c0000000a", f"dec-{d['id']}", "c0000000b"]
    x = got[1]
    assert x["text"] == "결정에 쓴 글" and x["key"] == f"m:dec-{d['id']}" and x["who"] == f"결정 {iid}.{d['seq']} 답"
    assert x["n"] == 1 and x["sid8"] == sid[:8] and x["round_at"] == tk.loc(0) and x["gone"] is False
    assert talkmine.count(conn, iid) == n0 + 2 and talkmine.version(conn, iid) != v0


# ── 검색 색인 ─────────────────────────────────────────────────────────────────

def test_index_sends_typed_decision_log_to_the_bubble():
    conn = tracker.connect()
    iid = tracker.create(conn, "색인", size="S")
    typed = _dec(conn, iid, 100, answer="토큰한도를 잡아먹는 문제", title="띄울까")
    _dec(conn, iid, 200, answer="1) 가 고른다", opt=1, title="고를까")
    lids = {r["text"]: r["id"] for r in conn.execute("SELECT id, text FROM issue_log WHERE issue_id=?", (iid,))}
    conn.close()
    sync_index()
    c = sqlite3.connect(textindex.db_path())
    try:
        href = dict(c.execute("SELECT key, href FROM doc WHERE kind='log'").fetchall())
    finally:
        c.close()
    assert href[f'l:{lids["[결정] 띄울까 → 토큰한도를 잡아먹는 문제"]}'] == f"/issues/{iid}/talk#m-dec-{typed['id']}"
    assert href[f'l:{lids["[결정] 고를까 → 1) 가 고른다"]}'] == f"/issues/{iid}"


def test_typed_dec_reads_each_issue_once():
    calls = []

    class Src:
        def execute(self, sql, args):
            calls.append(args)
            return []
    cache = {}
    for _ in range(3):
        indexer._typed_dec(Src(), cache, {"iid": 5, "text": "[결정] 가 → 나", "at": "2026-01-01T00:00:00"})
    # 이슈의 결정 한 번 + 이 콘솔의 사람(합류 여부) 한 번 — 둘 다 cache 에 남아 다시 읽지 않는다
    assert calls.count((5, "user")) == 1 and len(calls) == 2
    assert indexer._typed_dec(Src(), cache, {"iid": 5, "text": "보통 로그", "at": ""}) is None and len(calls) == 2


def test_hash_target_takes_dec_mid():
    import subprocess
    src = open("web/talkmine.js", encoding="utf-8").read()
    js = ("var window={};" + src + ";var H=window.WDTalkMine.hashTarget;"
          "console.log(JSON.stringify([H('#m-dec-123'),H('#m-c0000000a'),H('#m-dec-x'),H('#da-5')]))")
    out = subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout
    assert json.loads(out) == [{"kind": "m", "mid": "dec-123"}, {"kind": "m", "mid": "c0000000a"}, None,
                               {"kind": "da", "id": "5"}]
