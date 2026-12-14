"""권한 요청 폰 답 — 요청 표·1회용 키·답하기·만료·알림(이슈 #1992, `permask`).

지키는 것: 키 원문은 표에 없다 · 키 하나는 한 번만 답한다 · 마감 뒤 답은 실패한다 · 만료는 답을 덮지 않는다 · 만료 알림은
실제로 만료시켰을 때 한 번만 · 거절 사유는 앞뒤 공백을 걷고 200자 · 알림은 종류 `perm_ask` 이고 주소에 키가 실리며 공유
토큰은 어디에도 없다.
"""
import datetime
import hashlib
import json

import pytest

import config
import console  # noqa: F401 — 공유 토큰 원천(`auth.set_token_source`)을 묶는다
import notify
import permask
import tracker
import ui
from helpers import capture_notes

TOKEN = "permask-shared-token-xyz"
T0 = datetime.datetime(2026, 11, 22, 10, 0, 0)
CMD = "cat > /tmp/x.sh <<'EOF'\necho $$(date)\nEOF\n" + "x" * 300
FIELDS = {"session_id": "abcdef12-3456-7890-abcd-ef1234567890", "session_name": "probe1992",
          "agent_type": "general-purpose", "cwd": "/tmp/work", "tool_name": "Bash",
          "tool_input": {"command": CMD, "description": "시험"}, "watch": 1}


@pytest.fixture
def sent(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    monkeypatch.setattr(notify, "_now", lambda: T0.isoformat())     # 조용시간 밖에 고정(알림 게이트)
    return capture_notes(monkeypatch)


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _make(conn, now=T0, fields=FIELDS):
    rid, key, exp, notified = permask.open_request(conn, dict(fields), now=now)
    assert notified is True
    return rid, key, exp


def test_create_keeps_only_the_key_hash(conn, sent):
    rid, key, exp = _make(conn)
    assert exp == permask._stamp(T0 + datetime.timedelta(seconds=permask.MAX_TTL_SEC))
    row = dict(conn.execute("SELECT * FROM perm_ask WHERE id=?", (rid,)).fetchone())
    assert row["key_hash"] == hashlib.sha256(key.encode()).hexdigest()
    assert all(key not in str(v) for v in row.values())
    assert (row["state"], row["command"], row["session_name"]) == ("pending", CMD, "probe1992")
    assert json.loads(row["tool_input"])["command"] == CMD
    assert len(key) >= 32 and permask.PAGE_RE.fullmatch(f"/perm/{key}")


def test_first_notification_carries_key_url_not_token(conn, sent):
    rid, key, _ = _make(conn)
    assert len(sent) == 1
    n = sent[0]
    url = config.console_url(config.OPS_SVC_BASE, f"/perm/{key}")
    assert (n["kind"], n["title"], n["url"], n["prio"]) == ("perm_ask", "답 필요 · 권한 요청: probe1992", url, 4)
    # 꼴 손질(판 3) — 본문은 요지 60자 + 갈 곳 줄(요지 칸을 주는 것은 Task 2)
    assert n["body"] == " ".join(CMD.split())[:60] + "…\n→ 권한 요청"
    assert n["actions"] == [{"action": "view", "label": "열기", "url": url}]
    assert TOKEN not in json.dumps(n, ensure_ascii=False)
    row = conn.execute("SELECT kind, dedup, url FROM notification").fetchone()
    assert (row["kind"], row["dedup"]) == ("perm_ask", f"perm_ask:{rid}")
    assert TOKEN not in row["url"]


def test_non_bash_body_is_the_tool_name(conn, sent):
    _make(conn, fields=dict(FIELDS, tool_name="Write", tool_input={"file_path": "/x", "content": "y"}))
    assert sent[0]["body"] == "Write\n→ 권한 요청"
    assert conn.execute("SELECT command FROM perm_ask").fetchone()[0] == ""


def test_answer_once_only(conn, sent):
    rid, key, _ = _make(conn)
    assert permask.answer(conn, key, "allow", "", "UA", now=T0) == (True, "")
    assert permask.answer(conn, key, "deny", "x", "UA", now=T0) == (False, "answered")
    assert permask.answer(conn, key, "allow", "", "UA", now=T0) == (False, "answered")
    row = permask.get(conn, rid, now=T0)
    assert (row["state"], row["answered_ua"]) == ("allow", "UA")


def test_answer_after_expiry_fails(conn, sent):
    rid, key, _ = _make(conn)
    late = T0 + datetime.timedelta(seconds=permask.MAX_TTL_SEC)
    conn.execute("UPDATE perm_ask SET seen_at=?", (permask._stamp(late),))      # 훅은 아직 묻는다 — 마감만으로 닫힌다
    conn.commit()
    assert permask.answer(conn, key, "allow", now=late) == (False, "expired")
    assert permask.get(conn, rid, now=late)["state"] == "expired"
    assert permask.get(conn, rid, now=T0)["state"] == "pending"        # 표는 그대로 — 읽기는 쓰지 않는다


def test_answer_rejects_unknown_key_and_decision(conn, sent):
    _rid, key, _ = _make(conn)
    assert permask.answer(conn, "A" * 32, "allow", now=T0) == (False, "missing")
    assert permask.answer(conn, "bad key!", "allow", now=T0) == (False, "missing")
    assert permask.answer(conn, key, "yes", now=T0) == (False, "bad")
    assert permask.by_key(conn, key, now=T0)["state"] == "pending"


def test_expire_never_overwrites_an_answer(conn, sent):
    rid, key, _ = _make(conn)
    assert permask.answer(conn, key, "deny", "  위험한 명령  ", now=T0)[0]
    assert permask.expire(conn, rid, now=T0) == ("deny", "위험한 명령")
    assert [n["title"] for n in sent] == ["답 필요 · 권한 요청: probe1992"]          # 만료 알림 없음


def test_expire_notifies_once_when_it_expires(conn, sent):
    rid, key, _ = _make(conn)
    assert permask.expire(conn, rid, now=T0) == ("expired", "")
    assert permask.expire(conn, rid, now=T0) == ("expired", "")
    assert permask.answer(conn, key, "allow", now=T0) == (False, "expired")
    titles = [n["title"] for n in sent]
    assert titles == ["답 필요 · 권한 요청: probe1992", "답 필요 · 권한 요청 마감 지남: probe1992"]
    # 이제 터미널에서만 답한다 — 옛 훅은 자기 상한(12시간)에 부르므로 글에 마감 길이가 없다. 이슈가 없으면 세션 목록을 연다.
    # 8자리 세션 id 는 꼴 손질이 지운다(판 3) — 사람은 링크(세션 목록)로 간다
    assert sent[1]["body"] == "이제 터미널에서만 답한다\n→ 관제소" and sent[1]["prio"] == 4
    assert sent[1]["url"] == config.console_url(config.OPS_SVC_BASE, "/sessions?s=abcdef12")
    assert conn.execute("SELECT dedup FROM notification ORDER BY id DESC").fetchone()[0] == f"perm_ask_expired:{rid}"
    assert permask.expire(conn, 99999, now=T0) is None


def test_reason_is_trimmed_and_capped(conn, sent):
    _rid, key, _ = _make(conn)
    permask.answer(conn, key, "deny", "  " + "가" * 300 + "  ", now=T0)
    assert permask.by_key(conn, key, now=T0)["reason"] == "가" * 200
    _rid, key2, _ = _make(conn)
    permask.answer(conn, key2, "allow", "무시된다", now=T0)
    assert permask.by_key(conn, key2, now=T0)["reason"] == ""


def test_tool_input_is_capped(conn, sent):
    big = {"command": "y" * (permask.TOOL_INPUT_MAX + 50)}
    rid, _key, _ = _make(conn, fields=dict(FIELDS, tool_input=big))
    row = conn.execute("SELECT tool_input, command FROM perm_ask WHERE id=?", (rid,)).fetchone()
    assert row["tool_input"].endswith(permask.TRUNC_MARK)
    assert len(row["tool_input"]) == permask.TOOL_INPUT_MAX + len(permask.TRUNC_MARK)
    assert row["command"].endswith(permask.TRUNC_MARK)


def test_kind_is_a_demand_with_a_label():
    import notifications
    assert "perm_ask" in notify.KINDS and "perm_ask" not in notify.NOTICE_KINDS
    assert notifications.KIND_LABEL["perm_ask"] == "권한 요청"


def test_pages_never_carry_the_token(conn, sent):
    _rid, key, _ = _make(conn)
    code, page = permask.view_page(conn, key, now=T0)
    assert code == 200 and TOKEN not in page and page.count("<script") == 1       # 「보던 화면으로」 한 벌(#20043)
    assert f'action="/perm/{key}/answer"' in page
    assert "echo $$(date)" in page and "승인" in page and "거절" in page and "권한 요청: probe1992" in page
    assert "0분째 기다린다 · 11-25 10:00 에 닫힌다" in page
    code, page = permask.answer_page(conn, key, "allow", "", "UA", now=T0)
    assert code == 200 and "승인했다" in page and TOKEN not in page
    code, page = permask.view_page(conn, key, now=T0)
    assert code == 200 and "승인함" in page and "echo" not in page          # 답한 뒤엔 명령 전문이 없다
    assert permask.view_page(conn, "Z" * 32, now=T0)[0] == 404


def test_only_the_fresh_answer_carries_the_answered_mark(conn, sent):
    """알림 판(`web/noteover.js`)은 `data-answered` 표지를 보고 판을 저절로 걷는다(이슈 #20325) — 방금 받은 답의 성공 화면에만 서고,
    여는 화면·이미 답한 요청(409)·다시 연 닫힌 화면에는 없다(그때는 판이 남아 화면이 까닭을 말한다)."""
    _rid, key, _ = _make(conn)
    assert "data-answered" not in permask.view_page(conn, key, now=T0)[1]
    code, page = permask.answer_page(conn, key, "deny", "", "UA", now=T0)
    assert code == 200 and '<main data-perm data-answered="deny">' in page
    code, page = permask.answer_page(conn, key, "allow", "", "UA", now=T0)
    assert code == 409 and "data-answered" not in page and "이미 답한 요청이다" in page
    assert "data-answered" not in permask.view_page(conn, key, now=T0)[1]


def test_form_action_follows_the_base_path(conn, sent, monkeypatch):
    _rid, key, _ = _make(conn)
    monkeypatch.setattr(config, "BASE_PATH", "/watchdog")
    assert f'action="/watchdog/perm/{key}/answer"' in permask.view_page(conn, key, now=T0)[1]


def test_redact_hides_the_key():
    assert permask.redact("/perm/abcDEF_-0123456789xyz/answer") == "/perm/<key>/answer"
    assert permask.redact("/issues/7") == "/issues/7"


@pytest.mark.parametrize("gate", ["mute", "quiet", "fail"])
def test_not_notified_request_stays_open(conn, monkeypatch, gate):
    """첫 알림이 폰에 안 갔어도(음소거·조용시간·발송 실패) 권한 요청은 닫지 않는다(이슈 #20020) — 화면이 그 요청을 보이고 사람이
    거기서 답한다. `wait` 가 참이라 훅이 기다린다."""
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    calls = []

    def fake_emit(kind, title, **kw):
        calls.append(kw.get("dedup"))
        if gate == "fail":
            raise RuntimeError("ntfy down")
        return False, gate
    monkeypatch.setattr(notify, "emit_detail", fake_emit)
    monkeypatch.setattr(permask, "_now", lambda: T0)
    code, obj = permask.api_create(conn, json.dumps(FIELDS).encode())
    assert code == 200 and obj["notified"] is False and obj["wait"] is True
    assert calls == [f"perm_ask:{obj['id']}"]
    assert permask.get(conn, obj["id"], now=T0)["state"] == "pending"
    assert permask.answer(conn, obj["key"], "allow", now=T0) == (True, "")


def test_create_reports_notified(conn, sent):
    code, obj = permask.api_create(conn, json.dumps(FIELDS).encode())
    assert code == 200 and obj["notified"] is True and obj["ttl_sec"] == permask.MAX_TTL_SEC
    assert permask.get(conn, obj["id"])["state"] == "pending"


def test_page_escapes_markup_in_command_and_input(conn, sent):
    """명령·도구 입력·세션 이름에 든 `</pre><script>` 는 글자로 보일 뿐 태그가 되지 않는다."""
    evil = "</pre><script>alert(1)</script>"
    fields = dict(FIELDS, session_name=evil, cwd=evil,
                  tool_input={"command": "cat <<EOF\n" + evil + "\nEOF", "description": evil})
    _rid, key, _ = _make(conn, fields=fields)
    code, page = permask.view_page(conn, key, now=T0)
    assert code == 200
    page = page.replace(f"<script>{ui.NOTEBACK_JS}</script>", "")          # 화면 자신의 한 벌(#20043)은 뺀다
    assert "<script>" not in page and "</pre><script>" not in page
    assert "&lt;/pre&gt;&lt;script&gt;" in page
