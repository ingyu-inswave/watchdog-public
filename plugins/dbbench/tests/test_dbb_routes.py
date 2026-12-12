"""DB 작업대 토큰 POST API(이슈 #20183 설계 3.3·6·8) — 라우트 함수와 콘솔 라우트 표를 다리 대역(`dbb_fake.FakeProc`)으로 잰다. JVM 을 띄우지 않는다."""
import importlib.util
import json
import os
import subprocess
import sys
import threading
import time
import urllib.parse

import pytest

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))    # 핵심
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # dbb_fake
import config  # noqa: E402
import console  # noqa: E402 — 플러그인이 실린다(평면 이름이라 아래 import 가 같은 모듈 객체다)
import dbb_api  # noqa: E402
import dbb_bridge  # noqa: E402
import dbb_drivers  # noqa: E402
import dbb_sql  # noqa: E402
import dbb_store  # noqa: E402
import dbb_tunnel  # noqa: E402
import dbb_tx  # noqa: E402
import helpers  # noqa: E402
import plugin_registry  # noqa: E402
import sitecfg  # noqa: E402
from dbb_fake import FakeProc, FakeTunnels, default_handler, fail, ok  # noqa: E402

TOKEN = "tok-dbbench-routes"
SECRET = "s3" + "cret-qq7"
ORIGIN = "https://out.example"
FORM_CT = {"Content-Type": "application/x-dbbench-form"}
PATHS = [p for p, _fn, _cap in dbb_api.ROUTES]
REAL_ENGINE_STATUS = dbb_drivers.engine_status
REAL_GET_BRIDGE = dbb_api.get_bridge
GLOBAL_TABLE = {"oracle": ("Oracle", 1521), "mariadb": ("MariaDB", 3306), "mysql": ("MySQL", 3306),
                "postgresql": ("PostgreSQL", 5432), "mssql": ("MSSQL", 1433), "db2": ("DB2", 50000)}


class Rig:
    """다리 대역 묶음 — `handler(fake, req)` 는 부를 때마다 읽는다(시험 도중 바꿔 끼울 수 있다)."""

    def __init__(self):
        self.handler = None
        self.fakes = []
        self.grace_ms = dbb_bridge.GRACE_MS
        self.bridge = None
        self.tunnels = FakeTunnels()

    def spawn(self):
        def answer(req):
            return self.handler(fake, req) if self.handler else default_handler(req)
        fake = FakeProc(answer)
        self.fakes.append(fake)
        return fake

    def get_bridge(self):
        if self.bridge is None:
            self.bridge = dbb_bridge.Bridge(self.spawn, grace_ms=self.grace_ms, idle_every=0,
                                            hold=lambda: bool(dbb_api.get_tx().held()),
                                            on_late=lambda r: dbb_api.get_tx().on_late(r),
                                            on_dead=lambda: dbb_api.get_tx().on_dead())
        return self.bridge

    def restart(self, **kw):
        """다리를 바꾼다 — 트랜잭션 상태도 함께 버린다(새 다리의 요청 id 는 1 부터다)."""
        if self.bridge is not None:
            self.bridge.stop()
        self.bridge = None
        dbb_api.reset_bridge()
        for k, v in kw.items():
            setattr(self, k, v)

    def requests(self, op=None):
        return [r for f in self.fakes for r in f.requests if op is None or r.get("op") == op]


class Db:
    """연결마다 반영 대기를 쥐는 가짜 다리 답(판정 14) — `query` 는 `kind` 로 가른다: `read`·`tx-end`·`ddl-autocommit` 은 거짓,
    `session` 은 그대로, 그 밖은 참. `update_row` 참, `commit`·`rollback` 은 `was_pending` 을 답하고 거짓, `tx_state` 는 지금 값.
    `make[op]` 는 그 op 의 다음 답 하나를 바꿔 끼운다(`fake, req → [(지연, 답)]`). `seen` 에 받은 요청이 쌓인다.
    """

    def __init__(self):
        self.pending = {}
        self.make = {}
        self.seen = []

    def __call__(self, fake, req):
        op, cid = req["op"], req.get("conn_id")
        self.seen.append(req)
        if op in self.make:
            return self.make.pop(op)(fake, req)
        if op == "query":
            kind = req.get("kind")
            if kind in ("read", "tx-end", "ddl-autocommit"):
                self.pending[cid] = False
            elif kind != "session":
                self.pending[cid] = True
            resp = ok(req, count=1, warnings=[]) if kind != "read" else ok(
                req, columns=[], rows=[], truncated=False, truncated_reason=None, warnings=[])
        elif op == "update_row":
            self.pending[cid] = True
            resp = ok(req, count=1, sql='UPDATE "s"."t" SET "NAME" = ? WHERE "ID" = ?')
        elif op in ("commit", "rollback"):
            was = self.pending.get(cid, False)
            self.pending[cid] = False
            resp = ok(req, was_pending=was, **{("committed" if op == "commit" else "rolled_back"): was})
        elif op == "tx_state":
            resp = ok(req, pending=self.pending.get(cid, False))
        elif op == "close":
            self.pending.pop(cid, None)
            resp = ok(req, closed=True)
        else:
            resp = ok(req)
        resp["tx_pending"] = self.pending.get(cid, False)
        return [(0, resp)]

    def ops(self):
        return [r["op"] for r in self.seen]


def with_pending(resp, value=True):
    resp["tx_pending"] = value
    return resp


def _ready_all(env=None):
    return {e: {"ready": True, "version": "x", "source": "", "hint": ""} for e in dbb_sql.ENGINES}


@pytest.fixture(autouse=True)
def rig(tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHDOG_DBBENCH_DIR", str(tmp_path / "dbb"))
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    dbb_api.reset_bridge()
    r = Rig()
    monkeypatch.setattr(dbb_api, "get_bridge", r.get_bridge)
    monkeypatch.setattr(dbb_api, "get_tunnels", lambda: r.tunnels)   # 시험이 실제 ssh 를 못 띄우게 늘 막는다
    monkeypatch.setattr(dbb_drivers, "engine_status", _ready_all)
    monkeypatch.setattr(dbb_drivers, "bridge_problem", lambda env=None, site_java="", engines=None: None)
    yield r
    r.restart()
    dbb_api.reset_bridge()


def call(fn, **fields):
    code, body, ctype = fn("/dbbench/api/x", {k: [v] for k, v in fields.items() if v != ""}, token=TOKEN)
    assert ctype == dbb_api.CTYPE
    return code, json.loads(body)


def save(**kw):
    fields = {"name": "pg1", "engine": "postgresql", "host": "db.example", "user": "u", "secret": SECRET}
    fields.update(kw)
    code, body = call(dbb_api.conn_save, **fields)
    assert code == 200, body
    return body["conn"]["id"]


def _until(pred, timeout=3.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(0.01)
    return pred()


# ---------------------------------------------------------------- 콘솔 라우트 표를 지나서


def test_post_without_token_is_403_json():
    assert len(PATHS) == 16
    with helpers.LiveConsole() as c:
        for path in PATHS:
            status, _loc, body = c.post(path, {})
            assert status == 403, path
            json.loads(body)


def test_shell_get_has_no_connection_data(rig):
    save(name="숨을-이름", host="secret-host.example")
    with helpers.LiveConsole() as c:
        status, body = c.get("/dbbench")
    assert status == 200
    assert "숨을-이름" not in body and "secret-host.example" not in body
    assert rig.fakes == []                   # 셸은 다리를 띄우지 않는다


def test_script_get_through_console_is_js_no_cache():
    with helpers.LiveConsole() as c:
        st, headers, body = c.request("GET", "/dbbench/dbbench.js?v=x")
    assert st == 200
    assert headers["content-type"] == "text/javascript; charset=utf-8"
    assert headers.get("cache-control") == "no-cache"
    assert headers.get("x-content-type-options") == "nosniff"
    assert "application/x-dbbench-form" in body


def test_size_limits():
    with helpers.LiveConsole() as c:
        st, _h, body = c.request("POST", "/dbbench/api/conn-save",
                                 {"Content-Length": str(64 * 1024 + 1), **FORM_CT})
        assert st == 413
        json.loads(body)
        st, _h, body = c.request("POST", "/dbbench/api/query",
                                 {"Content-Length": str(1024 * 1024 + 1), **FORM_CT})
        assert st == 413
        json.loads(body)
        big = b"sql=" + b"a" * (512 * 1024)
        st, _h, body = c.request("POST", "/dbbench/api/query", {**FORM_CT, "Content-Length": str(len(big))}, big)
        assert st == 403                     # 상한을 지나 토큰 검사까지 왔다
        json.loads(body)
        st, _h, body = c.request("POST", "/dbbench/api/update-row",
                                 {"Content-Length": str(1024 * 1024 + 1), **FORM_CT})
        assert st == 413
        json.loads(body)
        big = b"set=" + b"a" * (512 * 1024)
        st, _h, body = c.request("POST", "/dbbench/api/update-row", {**FORM_CT, "Content-Length": str(len(big))}, big)
        assert st == 403
        json.loads(body)
        st, _h, body = c.request("POST", "/dbbench/api/commit", {"Content-Length": str(64 * 1024 + 1), **FORM_CT})
        assert st == 413                     # 쓰기 라우트라도 나머지는 64KiB
        json.loads(body)


def test_relay_sql_and_values_pass_unchanged(rig, relay_srv, https_console_base):
    def handler(fake, req):
        if req["op"] == "query":
            return [(0, ok(req, columns=[{"name": "a", "type": "text", "numeric": False}], rows=[[req["sql"]]],
                           truncated=False, truncated_reason=None, warnings=[]))]
        return [(0, ok(req))]

    rig.handler = handler
    cid = save()
    outside = ORIGIN + helpers.RELAY_PREFIX
    sql = f"SELECT '{outside}/x', '{config.OPS_SVC_BASE}/y', '한글 😀'"
    body = urllib.parse.urlencode({"token": TOKEN, "id": cid, "sql": sql}).encode()
    status, hdrs, data = helpers.relay_request(relay_srv, "POST", "/dbbench/api/query", FORM_CT, body, origin=ORIGIN)
    assert status == 200, data[:300]
    assert rig.requests("query")[-1]["sql"] == sql
    assert json.loads(data)["rows"][0][0] == sql
    assert hdrs["content-type"] == dbb_api.CTYPE
    assert config.outside_text_type(dbb_api.CTYPE) is False
    # 대조군 — 보통 폼 형식이면 되돌리기가 SQL 을 바꾼다(그물이 헛돌지 않는다)
    status, _h, _d = helpers.relay_request(relay_srv, "POST", "/dbbench/api/query",
                                           {"Content-Type": "application/x-www-form-urlencoded"}, body, origin=ORIGIN)
    assert status == 200
    assert rig.requests("query")[-1]["sql"] != sql


def test_registration_is_side_effect_free(rig, tmp_path, monkeypatch):
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: pytest.fail(f"등록이 프로세스를 띄웠다: {a!r}"))
    spec = importlib.util.spec_from_file_location("wdplugin_dbbench_r", os.path.join(_PLUGIN, "plugin.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    reg = plugin_registry.Reg("dbbench")
    mod.register(reg)
    posts = {p.path: p for p in reg.pages if p.method == "POST"}
    assert sorted(posts) == sorted(PATHS)
    assert all(p.resp == "json" for p in posts.values())
    assert posts["/dbbench/api/query"].max_bytes == dbb_api.QUERY_MAX_BYTES == 1024 * 1024
    assert posts["/dbbench/api/update-row"].max_bytes == dbb_api.UPDATE_MAX_BYTES == 1024 * 1024
    assert posts["/dbbench/api/read"].max_bytes == dbb_api.QUERY_MAX_BYTES
    big = ("/dbbench/api/query", "/dbbench/api/read", "/dbbench/api/update-row")
    assert all(p.max_bytes is None for path, p in posts.items() if path not in big)
    assert not (tmp_path / "dbb").exists()
    assert rig.fakes == []
    assert reg.backups == [] and reg.schemas == [] and reg.settings == []


# ---------------------------------------------------------------- 엔진·설치 문제


def test_bridge_install_problem_is_409(rig, monkeypatch):
    msg = "다리 판이 다르다(설치본 '0', 필요 '1'). 설치 명령을 돌린다"
    monkeypatch.setattr(dbb_drivers, "bridge_problem", lambda env=None, site_java="", engines=None: msg)
    cid = save()
    code, body = call(dbb_api.schemas, id=cid)
    assert code == 409
    assert body["ok"] is False and body["error"] == msg
    assert rig.fakes == []


def test_engines_reports_driver_state_and_hint(monkeypatch):
    monkeypatch.setattr(dbb_drivers, "engine_status", REAL_ENGINE_STATUS)
    code, body = call(dbb_api.engines)
    assert code == 200 and body["ok"] is True
    rows = body["engines"]
    assert [r["key"] for r in rows] == list(dbb_sql.ENGINES)
    for r in rows:
        assert (r["label"], r["port"]) == GLOBAL_TABLE[r["key"]]
        assert r["ready"] is False
        assert "dbbench-deps" in r["hint"]
        assert set(r) == {"key", "label", "port", "ready", "version", "source", "hint"}
    assert body["bridge"]["ready"] is False
    assert "dbbench-deps" in body["bridge"]["hint"]


def test_unready_engine_is_409_without_bridge(rig, monkeypatch):
    def status(env=None):
        out = _ready_all()
        out["mysql"] = {"ready": False, "version": "x", "source": "", "hint": "드라이버 없음 — mysql.jar 이 필요하다"}
        return out

    monkeypatch.setattr(dbb_drivers, "engine_status", status)
    cid = save(engine="mysql", name="my1")
    code, body = call(dbb_api.test, id=cid)
    assert code == 409
    assert "mysql.jar" in body["error"]
    assert rig.fakes == []


def test_get_bridge_is_one_and_lazy(monkeypatch):
    seen = []
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: pytest.fail(f"다리를 띄웠다: {a!r}"))
    monkeypatch.setattr(sitecfg, "section", lambda name: {"java": "/opt/jdk-x/bin/java"} if name == "dbbench" else {})

    def problem(env=None, site_java="", engines=None):
        seen.append((site_java, engines))
        return "막혔다"

    monkeypatch.setattr(dbb_drivers, "bridge_problem", problem)
    dbb_api.reset_bridge()
    b1 = REAL_GET_BRIDGE()
    assert REAL_GET_BRIDGE() is b1 and isinstance(b1, dbb_bridge.Bridge) and not b1.alive()
    with pytest.raises(dbb_bridge.BridgeUnavailable):
        b1.call("schemas", conn_id="c1", conn={"engine": "postgresql"})
    assert seen == [("/opt/jdk-x/bin/java", ("postgresql",))]
    dbb_api.reset_bridge()
    assert REAL_GET_BRIDGE() is not b1
    dbb_api.reset_bridge()


# ---------------------------------------------------------------- query


def test_query_write_now_runs_and_marks_pending(rig):
    rig.handler = Db()
    cid = save()
    code, body = call(dbb_api.query, id=cid, sql="SELECT 1; SELECT 2")
    assert code == 400 and "한 문장" in body["error"]
    assert rig.requests() == []
    code, body = call(dbb_api.query, id=cid, sql="UPDATE t SET a = 1")
    assert code == 200, body
    assert body["kind"] == "write" and body["count"] == 1
    req = rig.requests("query")[-1]
    assert req["kind"] == "write" and req["block"] is False and req["ask_engine"] is False
    assert body["tx"]["pending"] is True
    assert body["tx"]["changes"][0]["sql"] == "UPDATE t SET a = 1"
    assert body["tx"]["changes"][0]["kind"] == "query"
    assert "notice" not in body
    assert not hasattr(dbb_api, "READ_ONLY_MSG")
    # 변경 목록 줄은 문장 앞 500자
    long_sql = "UPDATE t SET a = '" + "가" * 600 + "'"
    code, body = call(dbb_api.query, id=cid, sql=long_sql)
    assert code == 200
    assert body["tx"]["changes"][-1]["sql"] == long_sql[:500]
    assert rig.requests("query")[-1]["sql"] == long_sql


def test_query_passes_kind_limits_and_deadline(rig):
    def handler(fake, req):
        if req["op"] == "query":
            return [(0, ok(req, columns=[], rows=[], truncated=False, truncated_reason=None, warnings=[]))]
        return [(0, ok(req))]

    rig.handler = handler
    cid = save()
    now = time.time() * 1000
    code, body = call(dbb_api.query, id=cid, sql="SELECT 1")
    assert code == 200 and body["ok"] is True and body["kind"] == "read"
    assert set(body) >= {"columns", "rows", "truncated", "truncated_reason", "warnings"}
    req = rig.requests("query")[-1]
    assert (req["op"], req["kind"], req["max_rows"], req["conn_id"]) == ("query", "read", 500, cid)
    assert abs(req["deadline"] - now - 30_000) <= 2000
    assert req["conn"]["secret"] == SECRET
    call(dbb_api.query, id=cid, sql="SELECT 1", max_rows="20000", timeout_s="5")
    req = rig.requests("query")[-1]
    assert req["max_rows"] == 10_000
    assert abs(req["deadline"] - time.time() * 1000 - 5000) <= 2000
    code, body = call(dbb_api.query, id=cid, sql="SELECT 1", max_rows="많이")
    assert code == 400


def test_meta_requests_carry_30s_deadline_and_504_when_silent(rig, monkeypatch):
    def handler(fake, req):
        if req["op"] == "schemas":
            return [(0, ok(req, schemas=["public"], current="public"))]
        return [(0, ok(req))]

    rig.handler = handler
    cid = save()
    now = time.time() * 1000
    code, body = call(dbb_api.schemas, id=cid)
    assert code == 200 and body["schemas"] == ["public"] and body["current"] == "public"
    assert abs(rig.requests("schemas")[-1]["deadline"] - now - 30_000) <= 2000
    rig.restart(grace_ms=100, handler=lambda fake, req: [])
    monkeypatch.setattr(dbb_api, "META_MS", 100)
    code, body = call(dbb_api.schemas, id=cid)
    assert code == 504
    assert body["ok"] is False and body["timeout"] is True


def test_bridge_error_text_is_scrubbed_of_secret(rig):
    def handler(fake, req):
        if req["op"] == "schemas":
            return [(0, fail(req, f"login failed: {SECRET}", sql_state="28000"))]
        return [(0, ok(req))]

    rig.handler = handler
    cid = save()
    code, body = call(dbb_api.schemas, id=cid)
    assert code == 400
    assert SECRET not in json.dumps(body, ensure_ascii=False)
    assert "***" in body["error"]
    assert body["sql_state"] == "28000"


def test_vendor_code_zero_is_not_sent(rig):
    """다리의 `Bad`·기한 지남 오류는 vendor_code 가 늘 0 이다 — 화면 오류 줄에 「코드 0」이 붙지 않게 응답에서 뺀다(최종 리뷰 Minor)."""
    def handler(fake, req):
        if req["op"] == "schemas":
            return [(0, fail(req, "나쁜 요청", vendor_code=0))]
        if req["op"] == "tables":
            return [(0, fail(req, "권한 없음", sql_state="42501", vendor_code=1031))]
        return [(0, ok(req))]

    rig.handler = handler
    cid = save()
    code, body = call(dbb_api.schemas, id=cid)
    assert code == 400 and "vendor_code" not in body
    code, body = call(dbb_api.tables, id=cid, schema="public")
    assert code == 400 and body["vendor_code"] == 1031 and body["sql_state"] == "42501"


def test_expired_answer_is_504_and_dead_bridge_is_502(rig):
    def handler(fake, req):
        if req["op"] == "tables":
            return [(0, fail(req, "기한이 지나 실행하지 않았다", expired=True))]
        if req["op"] == "columns":
            fake.stderr_lines([f"죽기 전 줄 {SECRET}"])
            fake.die()
            return []
        return [(0, ok(req))]

    rig.handler = handler
    cid = save()
    code, body = call(dbb_api.tables, id=cid, schema="public")
    assert code == 504 and body["expired"] is True
    code, body = call(dbb_api.columns, id=cid, schema="public", table="t")
    assert code == 502 and body["ok"] is False
    assert SECRET not in body["error"]
    assert "unknown" not in body                     # 읽기는 결과를 모르는 쓰기가 아니다


def test_missing_connection_is_404_and_bad_input_400(rig):
    code, body = call(dbb_api.schemas, id="cnope")
    assert code == 404 and body["ok"] is False
    code, body = call(dbb_api.conn_save, name="", engine="postgresql", host="h")
    assert code == 400 and body["ok"] is False
    code, body = call(dbb_api.data, id=save(), table="t", offset="-1")
    assert code == 400
    assert rig.requests("select") == []


def test_data_passes_select_result_and_limits(rig):
    def handler(fake, req):
        if req["op"] == "select":
            return [(0, ok(req, columns=[], rows=[[1]], truncated=False, truncated_reason=None, order="pk"))]
        return [(0, ok(req))]

    rig.handler = handler
    cid = save()
    code, body = call(dbb_api.data, id=cid, schema="public", table="t", offset="400")
    assert code == 200 and body["rows"] == [[1]] and body["order"] == "pk"
    req = rig.requests("select")[-1]
    assert (req["schema"], req["table"], req["limit"], req["offset"]) == ("public", "t", 200, 400)


# ---------------------------------------------------------------- 연결 목록


def test_conns_filter_by_repo_and_shared(rig):
    save(name="에지", repo="edge")
    save(name="공용")
    counts = {repo: len(call(dbb_api.conns, repo=repo)[1]["conns"]) for repo in ("edge", "@shared", "", "*")}
    assert counts == {"edge": 2, "@shared": 1, "": 2, "*": 2}
    code, body = call(dbb_api.conns)
    assert code == 200
    assert {"key": "edge", "label": config.MERGE_REPOS["edge"].get("label") or "edge"} in body["repos"]
    assert body["unknown_repos"] == []
    for row in body["conns"]:
        assert row["has_secret"] is True
        assert SECRET not in json.dumps(row, ensure_ascii=False)


def test_conns_keeps_unregistered_repo_rows(rig, monkeypatch):
    save(name="에지", repo="edge")
    monkeypatch.delitem(config.MERGE_REPOS, "edge")
    code, body = call(dbb_api.conns)
    assert code == 200
    assert [r["name"] for r in body["conns"]] == ["에지"]
    assert body["unknown_repos"] == ["edge"]


# ---------------------------------------------------------------- 취소·지우기·연결 시험


def test_cancel_by_cid(rig):
    held = []

    def handler(fake, req):
        if req["op"] == "query":
            held.append(req)
            return []
        if req["op"] == "cancel":
            return [(0, ok(req, state="running")), (0, fail(held[0], "취소됐다", sql_state="57014"))]
        return [(0, ok(req))]

    rig.handler = handler
    cid = save()
    box = {}
    t = threading.Thread(target=lambda: box.update(r=call(dbb_api.query, id=cid, sql="SELECT 1", cid="q1")), daemon=True)
    t.start()
    assert _until(lambda: held)
    code, body = call(dbb_api.cancel, cid="q1")
    assert code == 200 and body["state"] == "running"
    assert rig.requests("cancel")[-1]["req_id"] == held[0]["id"]
    t.join(3)
    assert box["r"][0] == 400 and box["r"][1]["sql_state"] == "57014"
    code, body = call(dbb_api.cancel, cid="q1")          # 끝난 요청의 cid 는 지워졌다
    assert code == 200 and body["state"] == "none"
    code, body = call(dbb_api.query, id=cid, sql="SELECT 1", cid="../bad")
    assert code == 400


def test_delete_closes_bridge_connection_first(rig):
    seen = []

    def handler(fake, req):
        if req["op"] == "close":
            seen.append((req["conn_id"], dbb_store.get_conn(req["conn_id"]) is not None))
            return [(0, ok(req, closed=True))]
        return [(0, ok(req, schemas=[], current=None))]

    rig.handler = handler
    cid = save()
    assert call(dbb_api.schemas, id=cid)[0] == 200
    code, body = call(dbb_api.conn_delete, id=cid)
    assert code == 200 and body["deleted"] is True
    assert seen == [(cid, True)]
    assert dbb_store.get_conn(cid) is None
    # 다리가 안 떠 있으면 띄우지 않고 지운다
    rig.restart()
    n = len(rig.fakes)
    other = save(name="pg2")
    assert call(dbb_api.conn_delete, id=other) == (200, {"ok": True, "deleted": True})
    assert len(rig.fakes) == n


def _test_handler(fake, req):
    if req["op"] == "test":
        return [(0, ok(req, product="PostgreSQL", version="16.1", driver="PgJDBC", driver_version="42", ms=3))]
    return [(0, ok(req))]


def test_unsaved_dialog_test_uses_temp_id_and_stored_secret(rig):
    rig.handler = _test_handler
    cid = save()
    code, body = call(dbb_api.test, id=cid, name="pg1", engine="postgresql", host="db2.example", user="u", secret="")
    assert code == 200, body
    assert body["product"] == "PostgreSQL" and body["ms"] == 3
    treq = rig.requests("test")[-1]
    assert treq["conn"]["secret"] == SECRET
    assert "db2.example" in treq["conn"]["url"]
    assert treq["conn_id"].startswith("t") and treq["conn_id"] != cid
    closes = rig.requests("close")
    assert closes and closes[-1]["conn_id"] == treq["conn_id"] and closes[-1]["id"] > treq["id"]


def test_saved_id_test_also_uses_temp_id_and_closes(rig):
    rig.handler = _test_handler
    cid = save()
    code, body = call(dbb_api.test, id=cid)
    assert code == 200 and body["driver"] == "PgJDBC"
    treq = rig.requests("test")[-1]
    assert treq["conn_id"].startswith("t") and len(treq["conn_id"]) == 9 and treq["conn_id"] != cid
    assert "db.example" in treq["conn"]["url"] and treq["conn"]["secret"] == SECRET
    closes = rig.requests("close")
    assert closes and closes[-1]["conn_id"] == treq["conn_id"] and closes[-1]["id"] > treq["id"]
    assert [r for r in rig.requests() if r.get("conn_id") == cid] == []     # 저장된 연결 칸은 건드리지 않는다


# ---------------------------------------------------------------- 판 2 쓰기(update-row·commit·rollback·tx)

UPD = "UPDATE t SET a = 1"


def up(cid, **kw):
    fields = {"id": cid, "schema": "s", "table": "t", "pk": json.dumps({"ID": "7"}),
              "set": json.dumps({"NAME": "new"}), "before": "old"}
    fields.update(kw)
    return call(dbb_api.update_row, **fields)


def snap(cid=None):
    code, body = call(dbb_api.tx, **({"id": cid} if cid else {}))
    assert code == 200 and body["ok"] is True
    return body["conns"]


def _die(fake, req):
    fake.die()
    return []


def test_update_row_checks_before_bridge(rig):
    rig.handler = Db()
    cid = save()
    shape = "pk·set 은 JSON 객체(열 → 글)여야 한다"
    cases = [
        ({"pk": "[1]"}, shape),
        ({"pk": ""}, shape),
        ({"set": "nope"}, shape),
        ({"set": json.dumps({"NAME": 1})}, shape),
        ({"pk": json.dumps({"ID": 7})}, shape),
        ({"set": json.dumps({"A": "1", "B": "2"})}, "한 번에 한 칸만 고친다"),
        ({"set": "{}"}, "한 번에 한 칸만 고친다"),
        ({"set": json.dumps({"ID": "8"})}, "PK 열은 고치지 않는다 — 고칠 행을 찾는 기준이다"),
        ({"pk": "{}"}, "PK 가 없는 표는 고칠 수 없다"),
        ({"set": json.dumps({"NAME": "가" * 21846}, ensure_ascii=False)},
         "64KB 가 넘는 글은 여기서 고치지 않는다 — 쿼리 탭에서 UPDATE 로"),
        ({"table": ""}, "표 이름이 없다"),
    ]
    for kw, msg in cases:
        code, body = up(cid, **kw)
        assert (code, body["ok"], body["error"]) == (400, False, msg), kw
    assert len(("가" * 21846).encode("utf-8")) == 65538
    assert rig.requests() == []
    value = "가" * 21845                                         # 65535바이트 — 상한 안
    code, body = up(cid, set=json.dumps({"NAME": value}, ensure_ascii=False))
    assert code == 200, body
    assert rig.requests("update_row")[-1]["set"] == {"NAME": value}


def test_update_row_passes_maps_and_returns_tx(rig):
    rig.handler = Db()
    cid = save()
    now = time.time() * 1000
    code, body = up(cid, set=json.dumps({"NAME": None}))
    assert code == 200, body
    assert set(body) == {"ok", "count", "tx"} and body["count"] == 1
    req = rig.requests("update_row")[-1]
    assert req["op"] == "update_row" and req["conn_id"] == cid
    assert (req["schema"], req["table"]) == ("s", "t")
    assert req["pk"] == {"ID": "7"} and req["set"] == {"NAME": None}
    assert abs(req["deadline"] - now - 30_000) <= 2000
    assert req["conn"]["secret"] == SECRET
    tx = body["tx"]
    assert tx["pending"] is True and tx["changes_total"] == 1
    c = tx["changes"][0]
    assert (c["kind"], c["schema"], c["table"], c["pk"]) == ("cell", "s", "t", {"ID": "7"})
    assert (c["column"], c["before"], c["after"]) == ("NAME", "old", None)
    assert c["sql"] == 'UPDATE "s"."t" SET "NAME" = ? WHERE "ID" = ?'       # 다리 결과로 채웠다
    # 변경 보기용 값은 200자에서 자르고, 다리에는 새 값 전부가 간다
    code, body = up(cid, before="x" * 300, set=json.dumps({"NAME": "y" * 300}))
    assert code == 200
    c = body["tx"]["changes"][-1]
    assert c["before"] == "x" * 200 and c["after"] == "y" * 200
    assert rig.requests("update_row")[-1]["set"] == {"NAME": "y" * 300}


def test_update_row_reads_tx_ms_when_called(rig, monkeypatch):
    rig.handler = Db()
    cid = save()
    monkeypatch.setattr(dbb_tx, "TX_MS", 5000)
    now = time.time() * 1000
    assert up(cid)[0] == 200
    assert abs(rig.requests("update_row")[-1]["deadline"] - now - 5000) <= 2000


def test_update_row_error_carries_undone_and_count(rig):
    db = Db()
    rig.handler = db
    cid = save()
    assert up(cid)[0] == 200
    db.make["update_row"] = lambda fake, req: [(0, with_pending(fail(
        req, "2행이 바뀌어 그 칸만 되돌렸다", undone="savepoint", count=0, sql_state="21000")))]
    code, body = up(cid, set=json.dumps({"NAME": "again"}))
    assert code == 400
    assert body["ok"] is False and body["error"] == "2행이 바뀌어 그 칸만 되돌렸다"
    assert body["undone"] == "savepoint" and body["count"] == 0 and body["sql_state"] == "21000"
    assert body["tx_pending"] is True
    assert "notice" not in body and "unknown" not in body
    state = snap(cid)[cid]
    assert state["pending"] is True and state["changes_total"] == 1        # 실패한 칸은 변경 목록에 붙지 않는다


def test_write_timeout_is_504_unknown_and_read_timeout_is_not(rig, monkeypatch):
    rig.restart(grace_ms=100)
    db = Db()
    rig.handler = db
    cid = save()
    monkeypatch.setattr(dbb_tx, "TX_MS", 100)
    monkeypatch.setattr(dbb_api, "META_MS", 100)
    db.make["update_row"] = lambda fake, req: []
    db.make["tx_state"] = lambda fake, req: []                  # 다시 맞추기도 답이 없다 — 모름이 그대로 남는다
    code, body = up(cid)
    assert code == 504
    assert body["ok"] is False and body["timeout"] is True and body["unknown"] is True
    assert snap(cid)[cid]["unknown"] is True
    db.make["schemas"] = lambda fake, req: []
    code, body = call(dbb_api.schemas, id=cid)
    assert code == 504 and body["timeout"] is True
    assert "unknown" not in body


def test_dead_bridge_write_is_502_unknown(rig):
    db = Db()
    rig.handler = db
    cid = save()
    db.make["update_row"] = _die
    code, body = up(cid)
    assert code == 502
    assert body["ok"] is False and body["unknown"] is True
    assert SECRET not in json.dumps(body, ensure_ascii=False)
    code, body = up(cid)                                        # 다음 요청은 새 다리에서 성공한다
    assert code == 200 and body["tx"]["pending"] is True
    assert len(rig.fakes) == 2


def test_commit_rollback_tx_routes_shape(rig):
    db = Db()
    rig.handler = db
    cid = save()
    other = save(name="pg2")
    assert snap() == {}
    assert call(dbb_api.query, id=cid, sql=UPD)[0] == 200
    conns = snap(cid)
    assert conns[cid]["pending"] is True and conns[cid]["changes_total"] == 1
    assert set(snap()) == {cid}                                   # id 없으면 잡힌 연결 전부
    assert call(dbb_api.query, id=other, sql=UPD)[0] == 200
    assert set(snap()) == {cid, other}
    code, body = call(dbb_api.commit, id=cid)
    assert code == 200, body
    assert body["committed"] is True and body["was_pending"] is True and body["reason"] is None
    assert body["tx"]["pending"] is False and body["tx"]["changes"] == []
    assert abs(rig.requests("commit")[-1]["deadline"] - time.time() * 1000 - 30_000) <= 2000
    code, body = call(dbb_api.commit, id=cid)
    assert code == 200
    assert body["committed"] is False and body["was_pending"] is False and body["reason"] == "nothing"
    code, body = call(dbb_api.rollback, id=other)
    assert code == 200
    assert body["rolled_back"] is True and body["was_pending"] is True and body["reason"] is None
    assert body["tx"]["pending"] is False
    assert snap() == {}
    code, body = call(dbb_api.commit)
    assert code == 400 and body["error"] == "연결 id 가 없다"


def test_commit_errors_follow_the_bridge_call_table(rig):
    db = Db()
    rig.handler = db
    cid = save()
    assert call(dbb_api.query, id=cid, sql=UPD)[0] == 200
    db.make["commit"] = lambda fake, req: [(0, fail(req, "직렬화 실패", sql_state="40001", vendor_code=0,
                                                         rolled_back=True))]
    code, body = call(dbb_api.commit, id=cid)
    assert code == 400
    assert body["rolled_back"] is True and body["sql_state"] == "40001" and body["tx_pending"] is False
    assert "reason" not in body and "vendor_code" not in body
    assert snap(cid)[cid]["notices"][0]["kind"] == "engine"
    assert call(dbb_api.query, id=cid, sql=UPD)[0] == 200
    db.make["commit"] = _die
    code, body = call(dbb_api.commit, id=cid)
    assert code == 502 and body["unknown"] is True and "reason" not in body


def test_query_tx_end_notice(rig):
    rig.handler = Db()
    cid = save(name="ora", engine="oracle", host="ora.example", database="FREEPDB1")
    assert call(dbb_api.query, id=cid, sql=UPD)[0] == 200
    code, body = call(dbb_api.query, id=cid, sql="COMMIT")
    assert code == 200, body
    assert body["kind"] == "tx-end" and body["notice"] == "앞선 변경 커밋됨"
    req = rig.requests("query")[-1]
    assert req["kind"] == "tx-end" and req["tx_end"] == "commit"
    assert body["tx"]["pending"] is False
    code, body = call(dbb_api.query, id=cid, sql="COMMIT")       # 잡혀 있지 않았으면 한 줄이 없다
    assert code == 200 and "notice" not in body


def test_query_error_carries_notice_and_markers(rig):
    """판정 1 — DDL 실패 뒤 사실도 오류 본문의 `notice` 로 간다."""
    db = Db()
    rig.handler = db
    cid = save(name="ora", engine="oracle", host="ora.example")
    assert call(dbb_api.query, id=cid, sql=UPD)[0] == 200
    db.make["query"] = lambda fake, req: [(0, fail(req, "ORA-00955: 이미 있는 이름", committed_before=True,
                                                        warnings=["w1"]))]
    code, body = call(dbb_api.query, id=cid, sql="CREATE TABLE t2 (a INT)")
    assert code == 400
    assert body["committed_before"] is True and body["warnings"] == ["w1"]
    assert body["notice"] == "DDL 은 실패했지만 엔진이 앞선 변경을 이미 커밋했다"
    assert body["tx_pending"] is False
    db.make["query"] = lambda fake, req: [(0, with_pending(fail(req, "애매", maybe_committed=True)))]
    code, body = call(dbb_api.query, id=cid, sql="CREATE TABLE t3 (a INT)")
    assert code == 400 and body["maybe_committed"] is True and body["tx_pending"] is True
    assert body["notice"] == "DDL 이 실패했다 — 앞선 변경이 커밋됐는지 엔진이 알려 주지 않아 반영 대기로 둔다"


def test_query_and_meta_are_activity_through_tx(rig):
    """읽기·메타·데이터 보기도 `Tx.call` 을 지난다(활동). 연결 시험은 임시 칸이라 상태에 남지 않는다."""
    rig.handler = Db()
    cid = save()
    seen = []
    real = dbb_api.get_tx()
    orig = real.call

    def spy(conn_id, op, **kw):
        seen.append((conn_id, op, kw["write"]))
        return orig(conn_id, op, **kw)

    real.call = spy
    try:
        assert call(dbb_api.query, id=cid, sql="SELECT 1")[0] == 200
        assert call(dbb_api.schemas, id=cid)[0] == 200
        assert call(dbb_api.data, id=cid, schema="s", table="t")[0] == 200
        assert call(dbb_api.test, id=cid)[0] == 200
    finally:
        del real.call
    assert seen == [(cid, "query", False), (cid, "schemas", False), (cid, "select", False)]
    assert all(not k.startswith("t") for k in real._conns)


def test_conn_save_with_pending_needs_confirm_then_rolls_back(rig):
    db = Db()
    rig.handler = db
    cid = save()
    assert call(dbb_api.query, id=cid, sql=UPD)[0] == 200
    seen = []

    def rb(fake, req):
        seen.append(dbb_store.get_conn(cid)["host"])
        return db(fake, req)

    db.make["rollback"] = rb
    fields = {"id": cid, "name": "pg1", "engine": "postgresql", "host": "db9.example", "user": "u"}
    code, body = call(dbb_api.conn_save, **fields)
    assert code == 409
    assert body == {"ok": False, "error": dbb_api.PENDING_EDIT_MSG, "need_confirm": True, "tx_pending": True}
    assert dbb_store.get_conn(cid)["host"] == "db.example"
    assert "rollback" not in db.ops()
    code, body = call(dbb_api.conn_save, **fields, confirm_rollback="1")
    assert code == 200, body
    assert seen == ["db.example"]                               # 롤백이 저장보다 먼저다
    assert dbb_store.get_conn(cid)["host"] == "db9.example"
    assert snap(cid)[cid]["pending"] is False
    # 이름·저장소만 바꾸면(지문이 그대로) 묻지 않고 롤백하지 않는다 — 빈 포트와 기본 포트는 같다
    assert call(dbb_api.query, id=cid, sql=UPD)[0] == 200
    n = db.ops().count("rollback")
    same = {**fields, "name": "새 이름", "repo": "edge"}
    assert call(dbb_api.conn_save, **same)[0] == 200
    assert call(dbb_api.conn_save, **same, port="5432")[0] == 200
    assert db.ops().count("rollback") == n
    assert snap(cid)[cid]["pending"] is True
    # 비밀번호 칸을 채우거나 지우거나 다른 칸을 바꾸면 다리에 닿는다
    assert call(dbb_api.conn_save, **same, secret=SECRET)[0] == 409
    assert call(dbb_api.conn_save, **same, clear_secret="1")[0] == 409
    assert call(dbb_api.conn_save, **{**same, "options": "ssl=true"})[0] == 409
    assert call(dbb_api.conn_save, **{**same, "user": "u2"})[0] == 409
    # 롤백이 안 되면 저장하지 않는다
    db.make["rollback"] = lambda fake, req: [(0, with_pending(fail(req, "롤백 실패")))]
    code, body = call(dbb_api.conn_save, **{**same, "host": "db10.example"}, confirm_rollback="1")
    assert code == 502 and body["error"] == "롤백하지 못해 저장하지 않았다"
    assert dbb_store.get_conn(cid)["host"] == "db9.example"


def test_conn_save_without_pending_does_not_ask(rig):
    db = Db()
    rig.handler = db
    cid = save()
    assert call(dbb_api.schemas, id=cid)[0] == 200
    code, body = call(dbb_api.conn_save, id=cid, name="pg1", engine="postgresql", host="db9.example", user="u")
    assert code == 200 and body["conn"]["host"] == "db9.example"
    assert "rollback" not in db.ops()


def test_conn_delete_with_pending_needs_confirm_then_rolls_back(rig):
    db = Db()
    rig.handler = db
    cid = save()
    assert call(dbb_api.query, id=cid, sql=UPD)[0] == 200
    code, body = call(dbb_api.conn_delete, id=cid)
    assert code == 409
    assert body == {"ok": False, "error": dbb_api.PENDING_DELETE_MSG, "need_confirm": True, "tx_pending": True}
    assert dbb_store.get_conn(cid) is not None
    assert "rollback" not in db.ops() and "close" not in db.ops()
    code, body = call(dbb_api.conn_delete, id=cid, confirm_rollback="1")
    assert code == 200 and body["deleted"] is True
    assert db.ops()[-2:] == ["rollback", "close"]
    assert dbb_store.get_conn(cid) is None
    assert cid not in snap() and cid not in dbb_api.get_tx()._conns
    # 롤백이 안 되면 지우지 않는다
    other = save(name="pg2")
    assert call(dbb_api.query, id=other, sql=UPD)[0] == 200
    db.make["rollback"] = lambda fake, req: [(0, with_pending(fail(req, "롤백 실패")))]
    code, body = call(dbb_api.conn_delete, id=other, confirm_rollback="1")
    assert code == 502 and body["error"] == "롤백하지 못해 지우지 않았다"
    assert dbb_store.get_conn(other) is not None and db.ops()[-1] == "rollback"


def test_relay_cell_values_pass_unchanged(rig, relay_srv, https_console_base):
    rig.handler = Db()
    cid = save()
    outside = ORIGIN + helpers.RELAY_PREFIX
    value = f"{outside}/x {config.OPS_SVC_BASE}/y 한글 😀"
    form = {"token": TOKEN, "id": cid, "schema": "s", "table": "t", "pk": json.dumps({"ID": "7"}),
            "set": json.dumps({"NAME": value}, ensure_ascii=False), "before": value}
    body = urllib.parse.urlencode(form).encode()
    status, hdrs, data = helpers.relay_request(relay_srv, "POST", "/dbbench/api/update-row", FORM_CT, body,
                                               origin=ORIGIN)
    assert status == 200, data[:300]
    assert rig.requests("update_row")[-1]["set"] == {"NAME": value}
    change = json.loads(data)["tx"]["changes"][-1]
    assert change["after"] == value[:200] and change["before"] == value[:200]
    assert hdrs["content-type"] == dbb_api.CTYPE
    # 대조군 — 보통 폼 형식이면 되돌리기가 값을 바꾼다(그물이 헛돌지 않는다)
    status, _h, _d = helpers.relay_request(relay_srv, "POST", "/dbbench/api/update-row",
                                           {"Content-Type": "application/x-www-form-urlencoded"}, body, origin=ORIGIN)
    assert status == 200
    assert rig.requests("update_row")[-1]["set"] != {"NAME": value}


def test_get_bridge_reads_grace_at_creation(monkeypatch):
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: pytest.fail(f"다리를 띄웠다: {a!r}"))
    monkeypatch.setattr(sitecfg, "section", lambda name: {})
    monkeypatch.setattr(dbb_bridge, "GRACE_MS", 123)
    dbb_api.reset_bridge()
    assert REAL_GET_BRIDGE()._grace_ms == 123
    dbb_api.reset_bridge()


def test_reset_bridge_rebuilds_tx_with_the_bridge(rig, monkeypatch):
    """새 다리는 요청 id 를 1 부터 센다 — `Tx` 를 함께 버리지 않으면 새 다리의 쓰기 답을 옛 답으로 보고 버려 「깨끗함」이 된다."""
    rig.handler = Db()
    monkeypatch.setattr(dbb_api, "get_bridge", REAL_GET_BRIDGE)
    monkeypatch.setattr(sitecfg, "section", lambda name: {})
    monkeypatch.setattr(dbb_drivers, "find_java", lambda env=None, jdks_dir=None, site_java="": "/fake/java")
    monkeypatch.setattr(dbb_drivers, "classpath", lambda env=None: "fake")
    monkeypatch.setattr(dbb_bridge, "spawn_jvm", lambda java, cp: rig.spawn())
    cid = save()
    for _ in range(3):
        assert call(dbb_api.query, id=cid, sql=UPD)[1]["tx"]["pending"] is True
    assert call(dbb_api.commit, id=cid)[1]["tx"]["pending"] is False
    old_tx, old_bridge = dbb_api.get_tx(), dbb_api.get_bridge()
    dbb_api.reset_bridge()
    assert dbb_api.get_tx() is not old_tx and dbb_api.get_bridge() is not old_bridge
    code, body = call(dbb_api.query, id=cid, sql=UPD)
    assert code == 200
    assert body["tx"]["pending"] is True
    assert snap()[cid]["pending"] is True
    assert len(rig.fakes) == 2


def test_old_bridge_hooks_do_not_reach_the_new_tx(rig, monkeypatch):
    """내린 옛 다리의 고리는 새 `Tx` 에 닿지 않는다(요청 id 가 겹친다)."""
    monkeypatch.setattr(sitecfg, "section", lambda name: {})
    dbb_api.reset_bridge()
    old = REAL_GET_BRIDGE()
    dbb_api.reset_bridge()
    new_tx = dbb_api.get_tx()
    seen = []
    monkeypatch.setattr(new_tx, "on_late", lambda r: seen.append(("late", r)))
    monkeypatch.setattr(new_tx, "on_dead", lambda: seen.append(("dead",)))
    monkeypatch.setattr(new_tx, "held", lambda: {"c1"})
    old._on_late({"id": 1})
    old._on_dead()
    assert old._hold() is False and seen == []
    cur = REAL_GET_BRIDGE()
    cur._on_dead()
    assert cur._hold() is True and seen == [("dead",)]


def test_ssh_change_touches_bridge():
    old = {"engine": "postgresql", "host": "db.example", "port": 5432, "database": "", "user": "u", "options": "",
           "url_mode": False, "url": "", "ssh": ""}
    fields = {k: "" for k in dbb_api._SAVE_FIELDS}
    fields.update(name="pg1", engine="postgresql", host="db.example", user="u", ssh="esq@jump.example")
    assert dbb_api._touches_bridge(old, fields) is True
    fields["ssh"] = ""
    assert dbb_api._touches_bridge(old, fields) is False


def test_conns_route_carries_ssh(rig):
    save(ssh="esq@jump.example", host="127.0.0.1")
    code, body = call(dbb_api.conns)
    assert code == 200 and body["conns"][0]["ssh"] == "esq@jump.example"


# ---------------------------------------------------------------- SSH 터널(이슈 #20190)

def test_ssh_conn_sends_local_port_url(rig):
    cid = save(ssh="esq@jump.example", host="127.0.0.1", port="5433")
    code, body = call(dbb_api.schemas, id=cid)
    assert code == 200, body
    url = rig.requests("schemas")[-1]["conn"]["url"]
    assert "127.0.0.1:41234" in url and "5433" not in url
    assert rig.tunnels.calls == [("esq@jump.example", "127.0.0.1", 5433)]


def test_direct_conn_never_touches_tunnels(rig):
    cid = save()
    call(dbb_api.schemas, id=cid)
    assert rig.tunnels.calls == []


def test_tunnel_failure_is_502_without_bridge(rig):
    rig.tunnels.error = dbb_tunnel.TunnelError("SSH 터널이 안 열렸다(esq@jump.example): rc=255 Permission denied (publickey).")
    cid = save(ssh="esq@jump.example", host="127.0.0.1")
    code, body = call(dbb_api.schemas, id=cid)
    assert code == 502 and body["error"].startswith("SSH 터널이 안 열렸다(esq@jump.example)")
    assert rig.fakes == []


def test_unsaved_dialog_test_also_tunnels(rig):
    rig.handler = _test_handler
    code, body = call(dbb_api.test, name="pg1", engine="postgresql", host="127.0.0.1", port="5433", user="u",
                      ssh="esq@jump.example", secret=SECRET)
    assert code == 200, body
    assert "127.0.0.1:41234" in rig.requests("test")[-1]["conn"]["url"]


def test_get_bridge_on_down_closes_only_when_bridge_down(monkeypatch):
    made = []

    class Rec:
        def __init__(self, spawn, **kw):
            self.kw, self.up = kw, False
            made.append(self)

        def alive(self):
            return self.up

        def stop(self):
            pass

    monkeypatch.setattr(dbb_bridge, "Bridge", Rec)
    dbb_api.reset_bridge()
    tun = FakeTunnels()
    b = REAL_GET_BRIDGE()
    monkeypatch.setattr(dbb_api, "_TUNNELS", tun)
    b.up = True
    b.kw["on_down"]()
    assert tun.closed == 0                     # 새 다리가 떠 있으면 내리지 않는다(늦게 온 옛 고리)
    b.up = False
    b.kw["on_down"]()
    assert tun.closed == 1
    monkeypatch.setattr(dbb_api, "_TUNNELS", None)
    b.kw["on_down"]()                          # 터널을 쓴 적이 없으면 만들지 않는다
    assert dbb_api._TUNNELS is None
    dbb_api.reset_bridge()


# ---------------------------------------------------------------- 읽기 길(이슈 #20190)

READ_CASES = [("query", {"sql": "SELECT 1"}), ("schemas", {}), ("tables", {"schema": "public"}),
              ("columns", {"schema": "public", "table": "t"})]


def _read_handler(fake, req):
    if req["op"] == "query":
        return [(0, ok(req, columns=[{"name": "a", "type": "int"}], rows=[[1]], truncated=False,
                       truncated_reason=None, warnings=[]))]
    return [(0, ok(req, schemas=[], current=None, tables=[], columns=[]))]


@pytest.mark.parametrize("sql, kind", [("DELETE FROM t", "write"), ("SET search_path TO x", "session"),
                                       ("COMMIT", "tx-end")])
def test_read_refuses_non_read_before_bridge(rig, sql, kind):
    cid = save()
    code, body = call(dbb_api.read, id=cid, op="query", sql=sql)
    assert code == 400 and body["error"] == f"읽기 길은 읽기만 받는다(판정: {kind})"
    assert rig.fakes == []


def test_read_unknown_op_and_missing_table(rig):
    cid = save()
    assert call(dbb_api.read, id=cid, op="data")[0] == 400
    assert call(dbb_api.read, id=cid, op="columns", schema="public")[1]["error"] == "표 이름이 없다"
    assert call(dbb_api.read, id="cnone", op="schemas")[0] == 404


@pytest.mark.parametrize("op, extra", READ_CASES)
def test_read_ops_use_temp_slot_and_close(rig, op, extra):
    rig.handler = _read_handler
    cid = save()
    code, body = call(dbb_api.read, id=cid, op=op, **extra)
    assert code == 200, body
    assert body["op"] == op and isinstance(body["elapsed_ms"], int) and body["elapsed_ms"] >= 0
    req = rig.requests(op)[-1]
    assert req["conn_id"].startswith("r") and len(req["conn_id"]) == 9 and req["conn_id"] != cid
    closes = rig.requests("close")
    assert closes and closes[-1]["conn_id"] == req["conn_id"] and closes[-1]["id"] > req["id"]
    assert [r for r in rig.requests() if r.get("conn_id") == cid] == []


def test_read_query_passes_kind_read_limits_and_deadline(rig):
    rig.handler = _read_handler
    cid = save()
    now = time.time() * 1000
    code, body = call(dbb_api.read, id=cid, op="query", sql="SELECT 1", max_rows="20000", timeout_s="5")
    assert code == 200 and body["rows"] == [[1]] and body["columns"][0]["name"] == "a"
    req = rig.requests("query")[-1]
    assert (req["kind"], req["max_rows"], req["ask_engine"]) == ("read", 10_000, False)
    assert abs(req["deadline"] - now - 5000) <= 2000


def test_read_leaves_screen_tx_alone(rig):
    db = Db()
    rig.handler = db
    cid = save()
    assert call(dbb_api.query, id=cid, sql="UPDATE t SET a = 1")[0] == 200
    before = dbb_api.get_tx().state(cid)
    time.sleep(0.05)
    code, body = call(dbb_api.read, id=cid, op="query", sql="SELECT 1")
    assert code == 200, body
    after = dbb_api.get_tx().state(cid)
    assert after["pending"] is True and after["changes_total"] == before["changes_total"]
    assert after["idle_ms_left"] <= before["idle_ms_left"]          # 자동 롤백 시계를 다시 걸지 않았다


def test_read_through_tunnel_uses_local_port(rig):
    rig.handler = _read_handler
    cid = save(ssh="esq@jump.example", host="127.0.0.1", port="5433")
    assert call(dbb_api.read, id=cid, op="schemas")[0] == 200
    assert "127.0.0.1:41234" in rig.requests("schemas")[-1]["conn"]["url"]
