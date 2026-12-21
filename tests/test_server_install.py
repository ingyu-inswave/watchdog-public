"""설치 코드와 팀원이 받을 판(이슈 #20572 Task 1) — 코드 한 번 쓰기, 거절 다섯의 같은 답, 열 개 상한, 판 고르기, 상태 아홉.

시각은 서버가 실제로 적은 값에서 시계를 앞으로 당겨 잰다(절대 날짜를 픽스처에 박지 않는다)."""
import datetime as dt
import http.client
import json
import threading

import pytest

import release
import sitecfg
import tracker

from server import app, conf, conntoken, db, install_srv, settings
from server_api_fixture import Running

PORT_BODY = 4096
FULL = "9" * 40
STAMP = "%Y-%m-%dT%H:%M:%S"


@pytest.fixture
def run():
    r = Running()
    yield r
    r.close()


@pytest.fixture
def rel(monkeypatch):
    """서버가 발행본(r95)으로 돈다."""
    monkeypatch.setattr(release, "number", lambda *a, **k: 95)
    return 95


@pytest.fixture
def unrel(monkeypatch):
    """서버가 원본 트리(발행 번호 0)로 돈다 — 발행 트리에는 `release.json` 이 있어 못박지 않으면 그 번호가 나온다."""
    monkeypatch.setattr(release, "number", lambda *a, **k: 0)


def _uid(run, login="alice"):
    return run.conn.execute("SELECT id FROM user WHERE github_login=?", (login,)).fetchone()[0]


def _code(run, label="타워", login="alice"):
    return install_srv.create(run.conn, _uid(run, login), label)


def _redeem(run, code, **kw):
    kw.setdefault("token", "")
    return run.api.call("POST", "/install-code", {"code": code, "host": "tower"}, **kw)


def _rows(run):
    return [dict(r) for r in run.conn.execute("SELECT * FROM install_code ORDER BY rowid")]


def _later(minutes=0, hours=0):
    return dt.datetime.now() + dt.timedelta(minutes=minutes, hours=hours)


def _raw(run, body, headers=None):
    """날 응답 — (코드, Date 뺀 머리, 본문 바이트). 거절 다섯이 글자까지 같은지 잴 때 쓴다."""
    c = http.client.HTTPConnection("127.0.0.1", run.api.port, timeout=30)
    try:
        h = {"Content-Type": "application/json"}
        h.update(headers or {})
        c.request("POST", "/api/v1/install-code", body=json.dumps(body).encode(), headers=h)
        r = c.getresponse()
        data = r.read()
        return r.status, sorted((k, v) for k, v in r.getheaders() if k.lower() != "date"), data
    finally:
        c.close()


# ── 코드 ──────────────────────────────────────────────────────────────

def test_code_burns_after_one_use(run, rel):
    code = _code(run)
    assert code.startswith("wdi_")
    st, h, out = _redeem(run, code)
    assert st == 200 and set(out) == {"token", "login", "install"}, out
    assert out["login"] == "alice" and out["install"]["release"] == 95 and out["install"]["own"] == 95
    assert out["token"].startswith("wdc_") and h["Cache-Control"] == "no-store"
    tok = conntoken.lookup(run.conn, out["token"])
    assert tok["login"] == "alice" and tok["label"] == "타워"          # 이름표는 포털에서 적은 것
    row = _rows(run)[0]
    assert row["used_at"] and row["token_id"] == tok["id"] and row["joined_at"] == ""
    st2, _, out2 = _redeem(run, code)
    assert st2 == 403 and out2["error"] == "code_invalid"
    assert run.conn.execute("SELECT COUNT(*) FROM conn_token WHERE label='타워'").fetchone()[0] == 1


def test_two_requests_at_once_only_one_wins(run, rel):
    code = _code(run)
    got, gate = [], threading.Barrier(2)

    def go():
        gate.wait()
        got.append(_redeem(run, code)[0])

    ts = [threading.Thread(target=go) for _ in range(2)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sorted(got) == [200, 403]
    assert run.conn.execute("SELECT COUNT(*) FROM conn_token WHERE label='타워'").fetchone()[0] == 1


def test_code_lives_thirty_minutes(run, rel):
    code = _code(run)
    run.conn.execute("UPDATE install_code SET created=?", ((_later(minutes=-29)).strftime(STAMP),))
    run.conn.commit()
    assert _redeem(run, code)[0] == 200
    code = _code(run, "노트북")
    run.conn.execute("UPDATE install_code SET created=? WHERE used_at=''", ((_later(minutes=-31)).strftime(STAMP),))
    run.conn.commit()
    assert _redeem(run, code)[0] == 403


def test_new_code_kills_the_unused_one_and_keeps_used_rows(run, rel):
    first = _code(run, "하나")
    assert _redeem(run, first)[0] == 200
    second = _code(run, "둘")
    third = _code(run, "셋")
    assert _redeem(run, second)[0] == 403
    assert _redeem(run, third)[0] == 200
    assert [r["label"] for r in _rows(run)] == ["하나", "셋"]       # 쓴 행은 둔다, 안 쓴 둘은 지웠다
    other = _code(run, "밥", login="bob")                              # 다른 사람의 코드는 안 건드린다
    _code(run, "넷")
    assert _redeem(run, other)[0] == 200


def test_disabled_person_cannot_redeem(run, rel):
    code = _code(run)
    run.conn.execute("UPDATE user SET disabled=1 WHERE github_login='alice'")
    run.conn.commit()
    st, _, out = _redeem(run, code)
    assert st == 403 and out["error"] == "code_invalid"
    assert _rows(run)[0]["used_at"] == ""


def test_five_refusals_are_the_same_bytes(run, rel):
    used = _code(run, "쓴것")
    assert _redeem(run, used)[0] == 200
    old = _code(run, "낡은것")
    run.conn.execute("UPDATE install_code SET created=? WHERE code_hash=?",
                     ((_later(minutes=-45)).strftime(STAMP), conntoken.token_hash(old)))
    off = _code(run, "꺼진것", login="bob")
    mine = _code(run, "남의것")
    run.conn.commit()
    answers = [
        _raw(run, {"code": "wdi_nothing"}),                                                     # 없는 코드
        _raw(run, {"code": used}),                                                              # 탄 코드
        _raw(run, {"code": old}),                                                               # 낡은 코드
        _raw(run, {"code": mine}, {"Authorization": f"Bearer {run.tokens['bob']}"}),            # 주인 다른 토큰
    ]
    run.conn.execute("UPDATE user SET disabled=1 WHERE github_login='bob'")
    run.conn.commit()
    answers.append(_raw(run, {"code": off}))                                                    # 꺼진 사람
    assert all(a[0] == 403 for a in answers), [a[0] for a in answers]
    assert len({(repr(a[1]), a[2]) for a in answers}) == 1
    body = json.loads(answers[0][2])
    assert body == {"error": "code_invalid", "message": body["message"]} and ("Cache-Control", "no-store") in answers[0][1]


def test_broken_text_is_refused_like_an_unknown_code(run, rel):
    unknown = _raw(run, {"code": "wdi_nothing"})
    for bad in ("wdi_\ud800", "wdi_한글"):                # 짝 잃은 서로게이트는 JSON 으로 오지만 utf-8 로 못 바꾼다 — 500 이 아니라 같은 403
        assert _raw(run, {"code": bad}) == unknown and unknown[0] == 403


def test_broken_field_name_is_answered(run, rel):
    st, _h, data = _raw(run, {"code": "x", "\ud800": 1})        # 오류 답이 칸 이름을 되울린다 — 답 없이 끊기지 않는다
    assert st == 400 and json.loads(data)["error"] == "bad_request"


def test_changes_answers_even_when_the_join_mark_cannot_be_written(run, rel, monkeypatch):
    _, _, out = _redeem(run, _code(run))
    real = db.tx

    def busy(conn, *a, **k):
        raise db.DbBusy("바쁘다")
    monkeypatch.setattr(install_srv.db, "tx", busy)
    tid = conntoken.lookup(run.conn, out["token"])["id"]
    assert install_srv.mark_joined(run.conn, tid) is False
    monkeypatch.setattr(install_srv.db, "tx", real)
    assert install_srv.mark_joined(run.conn, tid) is True


def test_unknown_code_does_not_take_the_write_lock(run, rel):
    other = db.connect()
    try:
        with db.tx(other):                          # 다른 접속이 쓰기 잠금을 쥔 채다 — 잠금을 잡으려 하면 DbBusy 가 난다
            for bogus in ("wdi_nothing", "nope", "x" * 5000):
                with pytest.raises(install_srv.Invalid):
                    install_srv.redeem(run.conn, bogus, None)
    finally:
        other.close()


def test_plain_code_is_not_in_the_db(run, rel):
    code = _code(run)
    _redeem(run, code)
    dump = "\n".join(run.conn.iterdump())
    assert code not in dump and code[len("wdi_"):] not in dump
    assert conntoken.token_hash(code) in dump


# ── 열 개 상한 ────────────────────────────────────────────────────────

def _fill(run, upto=10, login="alice"):
    uid = _uid(run, login)
    live = run.conn.execute("SELECT COUNT(*) FROM conn_token WHERE user_id=? AND revoked_at=''", (uid,)).fetchone()[0]
    return [conntoken.issue(run.conn, uid, f"pc{i}")[0] for i in range(live, upto)]


def test_ten_tokens_refuse_create_and_redeem_409_keeps_the_code(run, rel):
    ids = _fill(run, 9)
    code = _code(run)                                  # 아홉 개일 때는 만들어 진다
    ids += _fill(run, 10)                              # 그 사이 열 개로 찼다
    st, h, out = _redeem(run, code)
    assert st == 409 and out["error"] == "token_full" and h["Cache-Control"] == "no-store"
    assert set(out) == {"error", "message"}
    assert _rows(run)[0]["used_at"] == "" and _rows(run)[0]["token_id"] is None       # 코드는 안 탔다
    with pytest.raises(conntoken.TooMany):
        _code(run, "또")
    assert conntoken.revoke(run.conn, _uid(run), ids[0])
    st, _, out = _redeem(run, code)                    # 같은 코드로 이어 간다
    assert st == 200 and out["token"].startswith("wdc_")


def test_stored_token_is_attached_without_a_new_token(run, rel):
    code = _code(run)
    before = run.conn.execute("SELECT COUNT(*) FROM conn_token").fetchone()[0]
    st, _, out = _redeem(run, code, token=run.tokens["alice"])
    assert st == 200 and set(out) == {"login", "install"}                 # `token` 칸이 없다
    assert run.conn.execute("SELECT COUNT(*) FROM conn_token").fetchone()[0] == before
    mine = conntoken.lookup(run.conn, run.tokens["alice"])
    assert _rows(run)[0]["token_id"] == mine["id"] and _rows(run)[0]["used_at"]


def test_stored_token_works_even_when_ten_are_full(run, rel):
    code = _code(run)
    _fill(run, 10)
    st, _, out = _redeem(run, code, token=run.tokens["alice"])           # 새로 안 내므로 상한에 안 걸린다
    assert st == 200 and "token" not in out


def test_token_of_someone_else_is_refused_and_the_code_stays(run, rel):
    code = _code(run)
    st, _, out = _redeem(run, code, token=run.tokens["bob"])
    assert st == 403 and out["error"] == "code_invalid"
    assert _rows(run)[0]["used_at"] == ""
    assert _redeem(run, code)[0] == 200


def test_revoked_and_ask_tokens_count_as_absent(run, rel):
    uid = _uid(run)
    tid, dead = conntoken.issue(run.conn, uid, "죽은")
    conntoken.revoke(run.conn, uid, tid)
    _, ask = conntoken.issue(run.conn, uid, "요청", conntoken.ASK)
    for bearer in (dead, ask, "wdc_garbage"):
        code = _code(run, "새PC")
        st, _, out = _redeem(run, code, token=bearer)
        assert st == 200 and out["token"].startswith("wdc_"), bearer       # 있는 토큰이 아니라 새 토큰을 낸다
    bob_code = _code(run, "밥", login="bob")
    st, _, out = _redeem(run, bob_code, token=ask)                         # 남(alice)의 요청 토큰도 주인 다름이 아니라 없는 것이다
    assert st == 200 and out["login"] == "bob" and out["token"].startswith("wdc_")


# ── 본문 ──────────────────────────────────────────────────────────────

def test_body_shape_errors(run, rel):
    st, h, out = run.api.call("POST", "/install-code", raw=b"{}", ctype="text/plain", token="")
    assert st == 415 and out["error"] == "bad_type" and h["Cache-Control"] == "no-store"
    st, h, out = run.api.call("POST", "/install-code", raw=b"{nope", ctype="application/json", token="")
    assert st == 400 and out["error"] == "bad_request" and h["Cache-Control"] == "no-store"
    assert run.api.call("POST", "/install-code", {"code": "wdi_x", "x": 1}, token="")[0] == 400
    assert run.api.call("POST", "/install-code", {"host": "t"}, token="")[0] == 400
    assert run.api.call("POST", "/install-code", {"code": 5}, token="")[0] == 400
    assert run.api.call("POST", "/install-code", {"code": "wdi_x", "host": "h" * 201}, token="")[0] == 400
    assert run.api.call("POST", "/install-code", {"code": "wdi_x", "host": 7}, token="")[0] == 400
    st, h, out = run.api.call("POST", "/install-code", {"code": "a" * (PORT_BODY + 1)}, token="")
    assert st == 413 and h["Cache-Control"] == "no-store"
    st, _, out = _redeem(run, "wdi_nothing")
    assert st == 403


def test_no_login_needed_and_no_version_gate_or_common_fields(run, rel):
    code = _code(run)
    st, h, out = run.api.call("POST", "/install-code", {"code": code}, token="",
                              headers={"X-Watchdog-Version": "0.0", "X-Watchdog-Epoch": "stale"})
    assert st == 200 and "epoch" not in out and "seq" not in out         # 판 문·세대 검사 밖, 공통 칸 없음


# ── 판 ────────────────────────────────────────────────────────────────

SHA_A, SHA_B, SHA_C = "a" * 40, "b" * 40, "c" * 40


def _git(tmp_path):
    g = tmp_path / ".git"
    (g / "refs" / "tags").mkdir(parents=True)
    (g / "refs" / "heads").mkdir(parents=True)
    return g


def test_tag_commit_loose_packed_and_head(tmp_path):
    g = _git(tmp_path)
    (g / "refs" / "tags" / "r5").write_text(SHA_A + "\n")
    assert install_srv.tag_commit(5, str(tmp_path), own=9) == SHA_A                      # 풀어 둔 태그
    (g / "packed-refs").write_text(f"# pack-refs with: peeled\n{SHA_B} refs/tags/r6\n^{SHA_C}\n{SHA_A} refs/tags/r7\n")
    assert install_srv.tag_commit(6, str(tmp_path), own=9) == SHA_C                      # 다음 줄 `^` 가 가리키는 커밋
    assert install_srv.tag_commit(7, str(tmp_path), own=9) == SHA_A
    assert install_srv.tag_commit(8, str(tmp_path), own=9) is None                       # 모르는 태그
    (g / "HEAD").write_text("ref: refs/heads/main\n")
    (g / "refs" / "heads" / "main").write_text(SHA_B + "\n")
    assert install_srv.tag_commit(9, str(tmp_path), own=9) == SHA_B                      # 서버가 도는 판은 HEAD 가 가지를 따라간다
    assert install_srv.tag_commit(8, str(tmp_path), own=9) is None                       # HEAD 는 own 일 때만
    (g / "refs" / "heads" / "main").unlink()
    (g / "packed-refs").write_text(f"{SHA_C} refs/heads/main\n")
    assert install_srv.tag_commit(9, str(tmp_path), own=9) == SHA_C                      # 가지가 packed 에만 있다
    (g / "HEAD").write_text(SHA_A + "\n")
    assert install_srv.tag_commit(9, str(tmp_path), own=9) == SHA_A                      # 떼어 낸 HEAD


def test_tag_commit_refuses_what_it_cannot_trust(tmp_path):
    g = _git(tmp_path)
    assert install_srv.tag_commit(5, str(tmp_path / "nowhere"), own=5) is None           # .git 없음
    (g / "refs" / "tags" / "r5").write_text("not a sha\n")
    assert install_srv.tag_commit(5, str(tmp_path), own=9) is None                       # 40자리 16진이 아니다
    (g / "refs" / "tags" / "r5").write_text(SHA_A.upper())
    assert install_srv.tag_commit(5, str(tmp_path), own=9) is None                       # 대문자도 아니다
    (g / "refs" / "tags" / "r5").unlink()
    (g / "refs" / "tags" / "r5").mkdir()                                                 # 파일이 아니라 못 읽는다
    assert install_srv.tag_commit(5, str(tmp_path), own=9) is None
    (g / "HEAD").write_text("ref: refs/../../etc/passwd\n")
    assert install_srv.tag_commit(5, str(tmp_path), own=5) is None                       # 밖으로 나가는 가지 이름
    plain = tmp_path / "w"
    plain.mkdir()
    (plain / ".git").write_text("gitdir: /somewhere\n")                                  # 작업나무의 .git 파일은 폴더가 아니다
    assert install_srv.tag_commit(5, str(plain), own=5) is None


def test_info_max_rule_and_unreleased_server(run, unrel, monkeypatch, tmp_path):
    assert install_srv.info(run.conn) is None                      # 발행 번호 0
    monkeypatch.setattr(release, "number", lambda *a, **k: 95)
    run_tmp = tmp_path
    git_tree = _git(run_tmp)
    (git_tree / "HEAD").write_text(SHA_A + "\n")
    assert install_srv.info(run.conn, str(run_tmp)) == {"release": 95, "commit": SHA_A, "own": 95}
    tracker.setting_set(run.conn, "install.release", "90")
    assert install_srv.info(run.conn, str(run_tmp))["release"] == 95                 # 서버보다 낮은 번호는 효과 없다
    tracker.setting_set(run.conn, "install.release", "96")
    (git_tree / "refs" / "tags" / "r96").write_text(SHA_B + "\n")
    assert install_srv.info(run.conn, str(run_tmp)) == {"release": 96, "commit": SHA_B, "own": 95}
    tracker.setting_set(run.conn, "install.release", "97")                             # 공개 저장소에 없는 번호
    assert install_srv.info(run.conn, str(run_tmp)) == {"release": 97, "commit": None, "own": 95}
    tracker.setting_set(run.conn, "install.release", "-3")                             # 손으로 고친 꼴 밖 값은 기본값
    assert settings.get(run.conn, "install.release") == 0
    assert install_srv.info(run.conn, str(run_tmp))["release"] == 95


def test_me_has_install_and_does_not_mark_joined(run, rel):
    st, _, me = run.api.get("/me")
    assert st == 200 and me["install"]["own"] == 95 and me["install"]["release"] == 95
    code = _code(run)
    _redeem(run, code, token=run.tokens["alice"])
    assert run.api.get("/me")[0] == 200
    assert _rows(run)[0]["joined_at"] == ""                           # me 로는 이어짐이 안 적힌다


def test_me_install_is_null_on_an_unreleased_server(run, unrel):
    st, _, me = run.api.get("/me")
    assert st == 200 and me["install"] is None


def test_changes_marks_joined_once_and_only_on_success(run, rel):
    code = _code(run)
    st, _, out = _redeem(run, code)
    tok = out["token"]
    assert run.api.get("/changes?after=999999", token=tok)[0] == 409              # 실패하는 길 — 안 적는다
    assert run.api.get("/changes?after=x", token=tok)[0] == 400
    assert _rows(run)[0]["joined_at"] == ""
    assert run.api.get("/changes?after=0", token=tok)[0] == 200
    first = _rows(run)[0]["joined_at"]
    assert first
    run.conn.execute("UPDATE install_code SET joined_at=?", ("2000-01-01T00:00:00",))
    run.conn.commit()
    assert run.api.get("/changes?after=0", token=tok)[0] == 200
    assert _rows(run)[0]["joined_at"] == "2000-01-01T00:00:00"                   # 처음 한 번만 적는다
    assert run.api.get("/changes?after=0", token=run.tokens["bob"])[0] == 200       # 다른 토큰은 이 행을 안 건드린다


def test_mark_joined_takes_no_lock_without_a_row(run, rel):
    other = db.connect()
    try:
        with db.tx(other):
            assert install_srv.mark_joined(run.conn, 12345) is False
    finally:
        other.close()


# ── 상태 아홉 ─────────────────────────────────────────────────────────

def _state(run, now=None, login="alice"):
    return install_srv.state(run.conn, _uid(run, login), now=now)


def test_state_first_and_full_without_a_code(run):
    out = _state(run)
    assert out["state"] == "first" and out["label"] == "" and out["version"] is None and out["pcs"] == []
    assert out["live_tokens"] == 1 and out["left"] == 9
    _fill(run, 10)
    out = _state(run)
    assert out["state"] == "full" and out["left"] == 0 and out["live_tokens"] == 10


def test_state_live_then_expired_then_first(run, rel):
    code = _code(run)
    out = _state(run)
    assert out["state"] == "live" and out["label"] == "타워" and out["left_min"] in (29, 30)
    assert out["ends"] > out["created"] and out["used_at"] == "" and out["joined_at"] == ""
    assert _state(run, _later(minutes=29))["state"] == "live"
    assert _state(run, _later(minutes=31))["state"] == "expired"
    assert _state(run, _later(minutes=31))["left_min"] == 0
    assert _state(run, _later(hours=24, minutes=29))["state"] == "expired"
    assert _state(run, _later(hours=24, minutes=31))["state"] == "first"      # 시간 지난 지 하루가 넘었다
    assert code


def test_state_livefull_and_full_override(run, rel):
    _fill(run, 9)
    _code(run)
    assert _state(run)["state"] == "live"
    _fill(run, 10)
    assert _state(run)["state"] == "livefull"
    assert _state(run, _later(minutes=40))["state"] == "full"                   # 시간 지남은 「상한에 닿음」으로 바뀐다
    assert _state(run, _later(hours=30))["state"] == "full"


def test_state_installing_pending_and_revoked(run, rel):
    code = _code(run)
    _, _, out = _redeem(run, code)
    tid = conntoken.lookup(run.conn, out["token"])["id"]
    run.conn.execute("UPDATE conn_token SET last_version=? WHERE id=?", (f"{release.compat()}.95", tid))
    run.conn.commit()
    st = _state(run, _later(minutes=5))
    assert st["state"] == "installing" and st["used_at"] and st["version"] == 95
    assert _state(run, _later(minutes=9))["state"] == "installing"
    assert _state(run, _later(minutes=11))["state"] == "pending"
    assert _state(run, _later(hours=30))["state"] == "pending"                  # 하루가 지나도 남는다
    conntoken.revoke(run.conn, _uid(run), tid)
    assert _state(run, _later(minutes=5))["state"] == "first"                   # 토큰이 폐기됐다


def test_state_joined_pcs_and_the_day_limit(run, rel):
    code = _code(run)
    _, _, out = _redeem(run, code)
    tid = conntoken.lookup(run.conn, out["token"])["id"]
    run.conn.execute("UPDATE conn_token SET last_version=? WHERE id=?", (f"{release.compat()}.95", tid))
    run.conn.commit()
    run.api.get("/changes?after=0", token=out["token"])
    st = _state(run, _later(minutes=1))
    assert st["state"] == "joined" and st["joined_at"] and st["pcs"] == [{"label": "타워", "version": 95}]
    assert _state(run, _later(hours=23))["state"] == "joined"
    assert _state(run, _later(hours=25))["state"] == "first"
    assert _state(run, _later(hours=25))["pcs"] == [{"label": "타워", "version": 95}]   # PC 목록은 하루로 안 사라진다
    conntoken.revoke(run.conn, _uid(run), tid)
    assert _state(run, _later(minutes=1))["pcs"] == []


def test_state_pcs_include_tokens_issued_on_the_token_screen_once_used(run, rel):
    uid = _uid(run)
    conntoken.issue(run.conn, uid, "노트북")
    conntoken.issue(run.conn, uid, "터미널", conntoken.ASK)
    _redeem(run, _code(run, "타워"))                                            # 설치 코드로 받았지만 아직 안 이어졌다
    run.conn.execute("UPDATE conn_token SET last_version=?", (f"{release.compat()}.94",))
    run.conn.commit()
    assert _state(run)["pcs"] == []                                              # 발급만 한 것은 이어진 PC 가 아니다
    run.conn.execute("UPDATE conn_token SET last_used=created WHERE label IN ('노트북', '타워', '터미널')")   # 웹훅에서 멈춘 설치도 토큰은 쓴다 — 그래도 타워는 안 선다
    run.conn.commit()
    assert _state(run)["pcs"] == [{"label": "노트북", "version": 94}]


def test_state_joinedleft_counts_only_same_label_left_behind_tokens(run, rel):
    uid = _uid(run)
    first = _code(run, "타워")
    _, _, a = _redeem(run, first)                                               # 답이 끊겨 PC 는 이 토큰을 못 받았다
    second = _code(run, "타워")
    _, _, b = _redeem(run, second)
    conntoken.issue(run.conn, uid, "노트북")                                    # 이름표가 다르면 다른 PC 가 쓰는 중일 수 있다
    conntoken.issue(run.conn, uid, "타워")                                      # 포털 /token 에서 만든 것은 설치가 남긴 게 아니다
    run.api.get("/changes?after=0", token=b["token"])
    stale = conntoken.lookup(run.conn, a["token"])
    assert stale is not None
    assert _state(run, _later(minutes=1))["state"] == "joinedleft"
    conntoken.revoke(run.conn, uid, stale["id"])
    assert _state(run, _later(minutes=1))["state"] == "joined"
    third = _code(run, "집")                                                    # 이름표가 다른 쪽만 남으면 세지 않는다
    _, _, c = _redeem(run, third)
    run.api.get("/changes?after=0", token=c["token"])
    assert _state(run, _later(minutes=1))["state"] == "joined"


def test_state_follows_the_latest_code_of_that_person(run, rel):
    _code(run, "앨리스", login="alice")
    bob = _code(run, "밥", login="bob")
    assert _state(run)["label"] == "앨리스" and _state(run, login="bob")["label"] == "밥"
    _redeem(run, bob)
    assert _state(run)["state"] == "live" and _state(run, login="bob")["state"] == "installing"


# ── 사이트 설정 ───────────────────────────────────────────────────────

def _site(tmp_path, monkeypatch, text):
    p = tmp_path / "server-site.toml"
    p.write_text(text, encoding="utf-8")
    monkeypatch.setenv("WATCHDOG_SITE", str(p))
    sitecfg.reset_for_tests()


@pytest.mark.parametrize("value", ["https://github.com/org/watchdog.git", "file:///tmp/x/watchdog-public",
                                   "https://example.com:8443/a_b~c/d-e.git"])
def test_public_repo_accepts_plain_addresses(tmp_path, monkeypatch, value):
    _site(tmp_path, monkeypatch, f'[server]\npublic_repo = "{value}"\n')
    assert conf.public_repo() == value
    assert app.start_problem() == ""


@pytest.mark.parametrize("bad", ['"http://github.com/o/r"', '"ftp://x/y"', '"https://"', '"https://a/b c"', '"https://a/b;rm -rf"',
                                 '"https://a/$(id)"', '"https://a/`id`"', '"https://a/b\'c"', '"https://a/b?x=1"',
                                 '"git@github.com:o/r.git"', '" https://a/b"', "7", "true"])
def test_public_repo_refuses_anything_a_shell_could_read(tmp_path, monkeypatch, bad):
    _site(tmp_path, monkeypatch, f"[server]\npublic_repo = {bad}\n")
    with pytest.raises(sitecfg.SiteError):
        conf.public_repo()
    with pytest.raises(sitecfg.SiteError):
        app.start_problem()


def test_public_repo_empty_or_missing_is_empty(tmp_path, monkeypatch):
    _site(tmp_path, monkeypatch, '[console]\nurl = "https://d.example"\n')
    assert conf.public_repo() == ""
    _site(tmp_path, monkeypatch, '[server]\npublic_repo = ""\n')
    assert conf.public_repo() == ""


def test_install_release_is_a_team_setting(run):
    assert settings.spec("install.release").kind == "int"
    assert settings.parse("install.release", "95") == "95"
    for bad in ("-1", "100001", "x"):
        with pytest.raises(ValueError):
            settings.parse("install.release", bad)
    assert {"key": "install.release", "value": "0"} in settings.rows(run.conn)
    assert "install_code" in {r[0] for r in run.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def test_issue_keeps_its_behaviour_after_the_split(run):
    uid = _uid(run)
    tid, tok = conntoken.issue(run.conn, uid, "새것")
    assert conntoken.lookup(run.conn, tok)["id"] == tid
    with pytest.raises(ValueError):
        conntoken.issue(run.conn, 99999, "없는사람")
