"""계정 확인 창에 걸린 세션(관제소 이슈 #20450) — 계정 전환 뒤 옛 계정으로 연 bg 세션이 「This session belongs to another
account」 창에서 사람 답을 기다리며 서면 세션 목록이 「물음」이 아니라 「계정 확인 창」으로 보인다."""
import json

import sessionlist as sl
import transcript

OWNER = {"type": "session-owner", "accountUuid": "u-edge03", "organizationUuid": "o-1", "via": "login"}
SAID = {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": "subagent 둘을 띄웠다."}]}}
QUEUED = {"type": "queue-operation", "operation": "enqueue", "content": "<task-notification>…failed: This session belongs "
          "to another account, so nothing was sent.</task-notification>"}
ROWS = [OWNER, SAID, QUEUED]       # 2.1.347 에서 걸린 세션 넷의 기록 끝 모양(주인 행 · 마지막 말 · 실패 알림 줄 서기)


FIN = {"uuid": "u-fin03", "org": "o-9", "moves": frozenset()}
APPROVED = dict(FIN, moves=frozenset({"login:u-edge03:o-1>login:u-fin03:o-9"}))


def _block(rows=ROWS, status="waiting", waiting_for="dialog open", login=FIN):
    return transcript.block(rows, live=True, status=status, state="blocked", asked=True, waiting_for=waiting_for, login=login)


def test_전환_뒤_창을_연_세션은_계정_확인_창이다():
    assert _block() == "acct"


def test_어느_하나라도_다르면_계정_확인_창이_아니다():
    assert _block(login=dict(FIN, uuid="u-edge03")) == "ask"   # 주인과 지금 로그인이 같다 — 다른 창이다
    assert _block(login=APPROVED) == "ask"                     # 이 이동은 승인됐다 — 계정 창은 안 뜨니 다른 창이다
    assert _block(login=None) == "ask"                         # 지금 로그인을 모른다(옛 호출부)
    assert _block(rows=[SAID, QUEUED]) == "ask"                # 주인 행이 없다
    assert _block(waiting_for="permission prompt") == "perm"    # 권한 요청 창
    assert _block(status="busy") == "busy"                     # 창에서 골라 다시 돈다


def test_login_now_는_claude_json_의_로그인과_승인(tmp_path):
    p = tmp_path / ".claude.json"
    p.write_text(json.dumps({"oauthAccount": {"accountUuid": "u-fin03", "organizationUuid": "o-9"}, "projects": {}}))
    assert transcript.login_now(str(p)) == FIN
    p.write_text(json.dumps({"oauthAccount": {"accountUuid": "u-fin03", "organizationUuid": "o-9"},
                             "approvedAccountMoves": {"login:u-edge03:o-1>login:u-fin03:o-9": True, "x": False}}))
    assert transcript.login_now(str(p)) == APPROVED                       # 크기가 달라 다시 읽는다, 참 키만
    assert transcript.login_now(str(tmp_path / "없음.json"))["uuid"] == ""
    p.write_text("{깨짐")
    assert transcript.login_now(str(p))["uuid"] == ""


def test_세션_목록_판정은_dialog_일_때_지금_로그인을_넘긴다(monkeypatch, tmp_path):
    p = tmp_path / "s.jsonl"
    p.write_text("\n".join(json.dumps(r) for r in ROWS) + "\n")
    monkeypatch.setattr(transcript, "path_for", lambda sid: str(p))
    monkeypatch.setattr(transcript, "login_now", lambda: FIN)
    import datetime as dt
    kind, _ = sl._block_of("s", status="waiting", tempo="blocked", now=dt.datetime(2026, 12, 15, 22, 0), waiting_for="dialog open")
    assert kind == "acct"


def test_기다림_종류는_이슈_행과_흐름에도_낱말이_있다():
    import flow
    import issuestage
    for k in sl.BLOCK_WAIT:
        assert k in issuestage._ASK or k in issuestage._PROBLEM_WAIT, k
        assert k in flow._WAIT_TEXT, k
    assert flow._WAIT_TEXT["acct"] == "계정 확인 창"


def _sig(**kw):
    base = dict(live=True, open_decisions=(), block="acct", block_min=250, tempo="blocked", detail="",
                relaunch=False, sub_wait=False, quiet_min=1, machine_wait="")
    base.update(kw)
    return sl.Signals(**base)


def test_세션_목록은_나를_기다림에_계정_확인_창으로_선다():
    s = _sig()
    v = sl.verdict(s)
    assert tuple(v) == ("wait", "acct")
    assert sl.status_line(v, s, {}) == "계정 확인 창 · 답 기다림 4시간 10분 — 세션 터미널에서 계정을 고른다"
    assert sl._wait_min(v, s, {}) == 250
