"""비밀값 넣는 화면 `/secret/<결정 번호>` 와 그 알림(이슈 #20726) — `secret_page`. 값은 모두 `FAKE-` 로 시작하는 가짜다."""
import re
import time

import pytest

import auth
import batch
import config
import console
import retract
import secret_page
import secretask
import secretstore
import sessguard
import tracker
import ui
from helpers import LiveConsole

TOKEN = "tok"
VALUE = "FAKE-pw-1234"
WHY = "시험 DB 에 붙어 표를 센다"
FORM = 'name="value"'


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    monkeypatch.setattr(batch, "resume_on_decision", lambda *a, **kw: ("", ""))
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    monkeypatch.setattr(auth, "_shared_token", lambda: TOKEN)
    tracker.set_src("web", "POST /secret")
    yield
    tracker.clear_src()


def _card(conn, name="DB_PW"):
    iid = tracker.create(conn, "이슈", size="S")
    return iid, secretask.ask(conn, iid, name, WHY)


def _multi(**kv):
    b = "FAKEbound"
    body = b"".join(b'--%s\r\nContent-Disposition: form-data; name="%s"\r\n\r\n%s\r\n'
                    % (b.encode(), k.encode(), v if isinstance(v, bytes) else v.encode()) for k, v in kv.items())
    return {"Content-Type": f"multipart/form-data; boundary={b}"}, body + f"--{b}--\r\n".encode()


def _post(c, did, **kv):
    return c.request("POST", f"/secret/{did}", *_multi(token=TOKEN, **kv))


def test_page_states(conn):
    iid, did = _card(conn)
    with LiveConsole() as c:
        code, head, page = c.request("GET", f"/secret/{did}", {"Sec-Fetch-Mode": "navigate"})
        assert code == 200 and head["cache-control"] == "no-store"
        assert FORM in page and ">안 넣는다<" in page and "DB_PW" in page and WHY in page
        assert "넣고 8시간 뒤, 또는 이슈가 닫히면 지운다." in page

        code, head, _b = _post(c, did, do="put", value=VALUE)
        assert (code, head["location"]) == (303, f"/secret/{did}")
        slot = secretask.row(conn, did)["slot"]
        assert secretstore.take(secretask.root(), slot, "psql -c x") == VALUE
        page = c.get(f"/secret/{did}")[1]
        assert "들어 있다" in page and " 에 넣음 · " in page and re.search(r"\d\d:\d\d psql<", page)
        assert ">지금 지우기<" in page and "다른 값으로 바꾸기" in page and ">안 넣는다<" not in page and VALUE not in page

        assert _post(c, did, do="drop")[0] == 303
        page = c.get(f"/secret/{did}")[1]
        assert "지워졌다" in page and FORM in page and ">안 넣는다<" not in page

        _iid, no = _card(conn)
        assert _post(c, no, do="no")[0] == 303
        page = c.get(f"/secret/{no}")[1]
        assert "안 넣기로 했다" in page and FORM not in page

        conn.execute("DELETE FROM secret_ask WHERE did=?", (no,))
        conn.commit()
        page = c.get(f"/secret/{no}")[1]                        # 표에 줄이 없어도 안 넣기로 답한 카드는 그렇게 선다
        assert "안 넣기로 했다" in page and FORM not in page and ">안 넣는다<" not in page

        tracker.update(conn, iid, state="done")
        page = c.get(f"/secret/{did}")[1]
        assert "이슈나 카드가 닫혀 값을 받지 않는다" in page and FORM not in page

        plain = tracker.add_decision(conn, tracker.create(conn, "다른 이슈", size="S"), title="고를 것", body="b", options=["가", "나"])
        assert c.get(f"/secret/{plain}")[0] == 404 and c.get("/secret/999999")[0] == 404


@pytest.mark.parametrize("keep,note,when", [("once", "한 번 쓰거나", "한 번 쓰면 지운다"), ("1h", "넣고 1시간 뒤", " 에 지운다"),
                                            ("24h", "넣고 24시간 뒤", " 에 지운다"), ("close", "이슈가 닫히면 지운다. ", "이슈가 닫히면 지운다<")])
def test_keep_words(keep, note, when):
    now = time.time()
    info = {"keep": keep, "at": now, "until": now + 3600, "uses": []}
    st = {"kind": "in", "name": "DB_PW", "why": WHY, "issue_id": 7, "did": 9, "info": info}
    page = secret_page.render(st, TOKEN, keep=keep)
    assert note in page and when in page and "아직 쓰지 않았다" in page


def test_refusal_does_not_echo(conn):
    iid, did = _card(conn)
    with LiveConsole() as c:
        bad = {"짧다": "FKz", "길다": "FAKE-" + "q" * 9000, "NUL": "FAKE-nul\0qq", "깨진 UTF-8": b"FAKE-\xff\xfeqq"}
        for what, v in bad.items():
            code, _h, page = _post(c, did, do="put", value=v)
            text = v.decode("utf-8", "replace") if isinstance(v, bytes) else v
            assert code == 400 and 'role="alert"' in page and FORM in page, what
            assert text not in page and "FAKE-" not in page and "\ufffd" not in page, what
        assert secretask.state(conn, did)["kind"] == "wait"

        tracker.update(conn, iid, state="done")
        code, _h, page = _post(c, did, do="put", value=VALUE)
        assert code == 409 and "닫혀 값을 받지 않는다" in page and VALUE not in page

        _iid, did = _card(conn)                        # 들어 있는 값을 바꾸다 거절되면 폼이 펴진 채 까닭이 선다
        assert _post(c, did, do="put", value=VALUE)[0] == 303
        code, _h, page = _post(c, did, do="put", value="FKz")
        assert code == 400 and '<details class="sec-re" open>' in page and "FKz" not in page and VALUE not in page


def test_multiline_value_arrives_intact(conn):
    _iid, did = _card(conn)
    with LiveConsole() as c:
        assert _post(c, did, do="put", value="FAKE-line1\r\n  line 2 \r\n\r\nline4\r\n")[0] == 303
    assert secretstore.take(secretask.root(), secretask.row(conn, did)["slot"], "x") == "FAKE-line1\n  line 2 \n\nline4\n"


def test_post_needs_token_and_multipart(conn, capfd):
    _iid, did = _card(conn)
    with LiveConsole() as c:
        code, _h, page = c.request("POST", f"/secret/{did}", {"Content-Type": "application/x-www-form-urlencoded"},
                                   f"token={TOKEN}&do=put&value={VALUE}".encode())
        assert code == 415 and VALUE not in page
        for tok in ("", "틀린", b"\xff"):
            code, _h, page = c.request("POST", f"/secret/{did}", *_multi(token=tok, do="put", value=VALUE))
            assert code == 403 and VALUE not in page
        code, _h, page = _post(c, did, do="xx", value=VALUE)
        assert code == 400 and VALUE not in page
        head, body = _multi(token=TOKEN, do="put", value=VALUE)
        code, _h, page = c.request("POST", f"/secret/{did}", {**head, "X-Watchdog-Src": "cli:x"}, body)
        assert code == 403 and secretask.HAND_ONLY in page and VALUE not in page
    assert secretask.state(conn, did)["kind"] == "wait"
    out = capfd.readouterr()
    assert VALUE not in out.out + out.err


def test_elsewhere_card_can_be_closed_with_decline(conn):
    """다른 관제소에서 옮겨 온 카드는 값을 못 받지만 「안 넣는다」로는 닫는다."""
    why = "이 값은 청한 관제소에서 넣는다. 필요 없는 카드면 안 넣는다로 닫는다"
    iid = tracker.create(conn, "이슈", size="S")
    did = tracker.add_decision(conn, iid, title="비밀값 넣기: DB_PW", body="",
                               options=[tracker.SECRET_PUT_LABEL, tracker.SECRET_NO_LABEL])
    with LiveConsole() as c:
        page = c.get(f"/secret/{did}")[1]
        assert why in page and ">안 넣는다<" in page and "다른 관제소의 카드" in page and FORM not in page
        assert _post(c, did, do="put", value=VALUE)[0] == 409
        assert _post(c, did, do="no")[0] == 303
        page = c.get(f"/secret/{did}")[1]
        assert "안 넣기로 했다" in page and ">안 넣는다<" not in page and why not in page


def test_domain_road_keeps_the_value_as_typed(conn, monkeypatch):
    """도메인으로 열면 한 줄을 더 적고, 값 속 주소를 직접 주소로 되돌리지 않는다."""
    _iid, did = _card(conn)
    assert secret_page.RELAY_NOTE not in secret_page.handle_get(did, TOKEN)[1]
    monkeypatch.setattr(config, "request_is_relay", lambda: True)
    assert secret_page.RELAY_NOTE in secret_page.handle_get(did, TOKEN)[1]
    monkeypatch.setattr(config, "outside_unrewrite_body", lambda *a: pytest.fail("비밀값 본문을 고쳤다"))
    with LiveConsole() as c:
        assert _post(c, did, do="put", value=VALUE)[0] == 303


def test_fields_are_not_drafted(conn):
    """친 값을 남기거나 그림·발췌로 내보내는 손이 이 화면에는 없다. 스크립트 없이도 한 줄 값은 넣는다."""
    _iid, did = _card(conn)
    page = secret_page.handle_get(did, TOKEN)[1]
    form = re.search(r'<form[^>]*id=.sec-put.*?</form>', page, re.S).group(0)
    assert "data-draft" not in form and 'autocomplete="off"' in form.split(">", 1)[0]
    one, many = re.search(r"<input id=[^>]*>", form).group(0), re.search(r"<textarea[^>]*>", form).group(0)
    assert 'type="password"' in one and 'autocomplete="new-password"' in one and "value=" not in one and "disabled" not in one
    assert 'autocomplete="new-password"' in many and 'spellcheck="false"' in many and "disabled" in many and "hidden" in many
    for gone in ('class="topmark', 'class="topsend', "data-ss-open", ui.SCREENSEND_JS_URL, "data-ask"):
        assert gone not in page
    other = ui.page("다른 화면", "")
    assert 'class="topmark' in other and 'class="topsend' in other and ui.SCREENSEND_JS_URL in other


def test_notification_url_and_no_actions(conn, monkeypatch):
    got = []
    monkeypatch.setattr(batch.notify, "emit_detail", lambda kind, title, **kw: got.append(kw) or (True, ""))
    iid, did = _card(conn)
    batch.push_new_decision(iid, did, "제목", "본문")
    monkeypatch.setattr(batch, "_decision_issue_live", lambda c, r: True)
    conn.execute("UPDATE issue_decision SET notified_at=NULL")
    conn.commit()
    day = time.strftime("%Y-%m-%dT12:00:00")
    batch.wake_quiet_decisions(now=day, emit_fn=lambda kind, title, **kw: got.append(kw) or (True, ""))
    assert [(kw["url"], kw["actions"]) for kw in got] == [(f"{batch.OPS_SVC_BASE}/secret/{did}", None)] * 2
    # 거두기는 알림의 주소로 결정을 찾는다 — 새 주소도 읽어야 답한 뒤 폰에서 사라진다
    note = {"url": got[0]["url"], "title": ""}
    assert retract._decision(conn, note) is False
    assert secretask.decline(conn, did)[0] == 200
    assert retract._decision(conn, note) is True


def test_push_card_goes_to_the_value_page(conn):
    from plugins.webpush import wpcard
    iid, did = _card(conn)
    (g,) = wpcard._decision_groups(conn, "2000-01-01", {}).values()
    assert g["url"] == f"/secret/{did}"
    later = tracker.add_decision(conn, iid, title="고를 것", body="b", options=["가", "나"])
    (g,) = wpcard._decision_groups(conn, "2000-01-01", {}).values()
    assert g["url"] == f"/decisions?d={later}"


def test_file_button_and_nameless_input(conn):
    """「파일에서 읽기」는 스크립트가 켜야 보이고(`data-sec-js hidden`), 파일 칸에는 `name` 이 없어 폼에 실리지 않는다(이슈 #20765)."""
    _iid, did = _card(conn)
    with LiveConsole() as c:
        page = c.get(f"/secret/{did}")[1]
    form = re.search(r'<form[^>]*id="sec-put">.*?</form>', page, re.S)[0]
    button = re.search(r'<button[^>]*data-sec-pick[^>]*>파일에서 읽기</button>', form)[0]
    assert 'type="button"' in button and "data-sec-js" in button and " hidden" in button
    pick = re.search(r'<input[^>]*type="file"[^>]*>', form)[0]
    assert "name=" not in pick and " hidden" in pick and f'data-max="{secretstore.MAX_BYTES}"' in pick


def _filled(conn):
    iid, did = _card(conn)
    with LiveConsole() as c:
        assert _post(c, did, do="put", value=VALUE)[0] == 303
    return iid, did


def _idle_note(did):
    with LiveConsole() as c:
        page = c.get(f"/secret/{did}")[1]
    assert "들어 있다" in page
    return "도는 세션이 없다" in page, page


def test_idle_note_with_link_when_no_session_runs(conn, monkeypatch):
    iid, did = _filled(conn)
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **kw: [])
    said, page = _idle_note(did)
    assert said and re.search(rf'<a class="btn ghost" href="{ui.base()}/issues/{iid}">', page)


def test_no_idle_note_while_a_session_runs(conn, monkeypatch):
    iid, did = _filled(conn)
    tracker.add_session(conn, iid, "t", claude_sid="FAKE-sid", bg_id="FAKEbg01")
    row = {"sid": "FAKE-sid", "bg": "FAKEbg01", "status": "idle", "cwd": "", "sock": "", "kind": "bg", "name": ""}
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **kw: [row])
    assert not _idle_note(did)[0]


def test_no_idle_note_when_sessions_are_unknown(conn, monkeypatch):
    """목록을 못 읽거나, 어디선가 돌지 모르면 말하지 않는다 — 모름을 없음으로 말하지 않는다."""
    _iid, did = _filled(conn)

    def broken(*a, **kw):
        raise sessguard.RegistryError("등록부를 못 읽었다")
    with monkeypatch.context() as m:
        m.setattr(sessguard, "registry_rows", broken)
        assert not _idle_note(did)[0]
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **kw: [])
    for name in ("running_hold", "_broken_driver_hold"):
        with monkeypatch.context() as m:
            m.setattr(sessguard, name, lambda *a, **kw: "다른 PC 가 닿지 않아 모른다")
            assert not _idle_note(did)[0], name


def test_idle_note_only_on_the_screen_with_a_value(conn, monkeypatch):
    _iid, did = _card(conn)
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **kw: [])
    with LiveConsole() as c:
        assert "도는 세션이 없다" not in c.get(f"/secret/{did}")[1]
