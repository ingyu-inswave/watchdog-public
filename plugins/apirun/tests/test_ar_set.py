"""설정 `api.*` 와 설정 화면의 카드(이슈 #20731) — 어느 프로세스에서나 같은 값, 모델을 안 고른 세션이 뜰 모델, 짧은 호출만 맡는 서버, 서버 줄."""
import http.server
import json
import os
import re
import sqlite3
import subprocess
import sys
import threading
import time
import types

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
WD = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path[:0] = [HERE, os.path.dirname(HERE), WD]

import ar_alive  # noqa: E402
import ar_conf  # noqa: E402
import ar_helpers  # noqa: E402
import ar_ledger  # noqa: E402
import ar_limit  # noqa: E402
import ar_page  # noqa: E402
import ar_rest  # noqa: E402
import ar_set  # noqa: E402
import ar_state  # noqa: E402
import ar_super  # noqa: E402
import cache  # noqa: E402
import defaults  # noqa: E402
import driver  # noqa: E402
import issues  # noqa: E402
import plugin_registry  # noqa: E402
import settings_page  # noqa: E402
import tracker  # noqa: E402

KEY = "sk-set-SECRET-0123456789"
SITE = """[plugins.apirun.places.lab]
base_url = "{base}/v1"
models = ["small", "big"]
key_file = "{d}/key"
[plugins.apirun.places.tiny]
base_url = "{base}/v1"
models = ["nano"]
context = 32000
price = {{ in = 0, out = 0 }}
[plugins.apirun.places.none]
base_url = "https://example.com/v1"
models = ["far"]
key_file = "{d}/nowhere"
"""


@pytest.fixture(autouse=True)
def own_home(tmp_path, monkeypatch):
    """곳의 쉼(`ar_rest`)은 상태 뿌리에 선다. 안 가르면 운영 관제소의 것을 읽고 쓴다."""
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(ar_set, "_LAST", {})


@pytest.fixture
def server():
    """`GET /v1/models` 에 `s.code` 로 답하는 서버."""
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            s.seen.append((self.path, self.headers.get("Authorization")))
            self.send_response(s.code)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *a):
            pass
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    s.code, s.seen, s.base = 200, [], f"http://127.0.0.1:{s.server_address[1]}"
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield s
    s.shutdown()
    s.server_close()


@pytest.fixture
def conn(tmp_path, monkeypatch, server):
    """서버 셋이 적힌, 플러그인을 켠 관제소."""
    monkeypatch.setattr(cache, "CACHE_DIR", str(tmp_path / "cache"))
    key = tmp_path / "key"
    key.write_text(KEY)
    key.chmod(0o600)
    site(tmp_path, monkeypatch, SITE.format(base=server.base, d=tmp_path))
    monkeypatch.setenv("WATCHDOG_PLUGINS", "apirun")
    monkeypatch.setenv("WATCHDOG_TRACKER_DB", tracker.DB_PATH)
    ar_helpers.api_specs()
    c = tracker.connect()
    c.executescript(ar_ledger.SQL)
    defaults.put(c, "driver.on", "both")
    c.commit()
    yield c
    c.close()


@pytest.fixture
def api(conn, monkeypatch, tmp_path):
    got = ar_helpers.api_driver(monkeypatch, tmp_path)
    monkeypatch.setenv("WATCHDOG_SITE", str(tmp_path / "places.toml"))
    yield got
    ar_helpers.reap()


def site(tmp_path, monkeypatch, text):
    f = tmp_path / "places.toml"
    f.write_text(text, encoding="utf-8")
    monkeypatch.setenv("WATCHDOG_SITE", str(f))


def child(code, **env):
    return subprocess.run([sys.executable, "-c", f"import sys\nsys.path[:0] = {[WD, os.path.dirname(HERE)]!r}\n{code}"], capture_output=True, text=True,
                          timeout=60, env={**os.environ, **env})


def text(html):
    html = re.sub(r"<(style|script)\b.*?</\1>", "", html, flags=re.S)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()


def rows(html):
    """서버 이름 → 그 줄의 글."""
    return {m[1]: text(m[0]) for m in re.finditer(r'<div class="am-row[^>]*data-place="(\w+)".*?(?=<div class="am-row|$)', html, re.S)}


def head(**vals):
    return ar_page.settings_card("api", "", {**ar_set.factory(), **vals})


def frag():
    code, body, _ = ar_page.fragment("/fragment/api-models", {"view": ["set"]})
    assert code == 200
    return body


# ── 어느 프로세스에서나 같은 값 ──────────────────────────

def test_the_next_session_in_another_process_takes_the_changed_value(conn):
    asks = "import driver\nprint(driver.get('api').models().default)"
    assert child(asks).stdout.strip() == "lab/small"
    defaults.put(conn, "api.model", "big")
    p = child(asks)
    assert p.stdout.strip() == "lab/big" and p.stderr == ""


@pytest.mark.parametrize("first", ["import batch", "import merge_worker", "import issues",
                                   "import plugin_registry; plugin_registry.load_headless(('batch', 'sinks', 'ticks'))"])
def test_every_process_that_launches_can_read_it(conn, first):
    """배치, 머지 워커, CLI — 무엇을 먼저 실었든 칸이 구동기와 함께 들어와, 모델을 안 고른 세션을 「설정을 못 읽었다」로 거절하지 않는다."""
    p = child(f"{first}\nimport driver\nm = driver.get('api').models()\nprint(m.default, [driver.refusal()])")
    assert p.stdout.strip() == "lab/small ['']" and ar_set.UNREAD not in p.stderr, p.stderr[-600:]


def test_the_supervisor_reads_it_without_loading_the_driver(conn):
    defaults.put(conn, "api.idle_min", "3")
    p = child("import ar_super, driver\nprint(ar_super.idle_sec(), ar_super.ar_set.value('api.slots'), driver._TABLE)")
    assert p.stdout.strip() == "180 4 {}", p.stderr


@pytest.mark.parametrize("env", [{"WATCHDOG_PLUGINS": ""}, {"WATCHDOG_TRACKER_DB": "/nowhere/t.db"}])
def test_an_unreadable_setting_is_the_factory_value_and_one_line(conn, env):
    defaults.put(conn, "api.slots", "9")
    p = child("import ar_set\nprint([ar_set.value('api.slots') for _ in range(3)])", **env)
    assert p.stdout.strip() == "[4, 4, 4]" and p.stderr.count("\n") == 1 and "설정 api.* 를 못 읽었다" in p.stderr


def test_an_unreadable_setting_is_what_this_process_read_last(conn, monkeypatch):
    defaults.put(conn, "api.slots", "9")
    defaults.put(conn, "api.daily_usd", "0")
    assert ar_set.value("api.slots") == 9
    monkeypatch.setattr(tracker, "connect_ro", lambda **kw: (_ for _ in ()).throw(sqlite3.OperationalError("database is locked")))
    assert ar_set.values() is None and ar_set.value("api.slots") == 9 and ar_set.value("api.daily_usd") == 0


def test_unreadable_settings_take_only_a_named_model(api, conn, monkeypatch):
    """어느 서버를 골랐는지 모르는데 첫 서버로 띄우면 다른 곳으로 넘긴 것이 된다."""
    defaults.put(conn, "driver.on", "api")
    monkeypatch.setattr(ar_set, "values", lambda *a: None)
    m = api.models()
    assert m.default == m.short == "" and "설정을 못 읽었다" in m.why and m.names == ("lab/small", "lab/big")
    assert "설정을 못 읽었다" in driver.refusal(conn, model="-") and driver.refusal(conn, model="lab/big") == ""
    got = api.start("안녕", "i1x1", cwd="/tmp")
    assert got.rc == 1 and "설정을 못 읽었다" in got.out and ar_state.sids() == []
    assert api.start("안녕", "i1x1", cwd="/tmp", model="lab/big").rc == 0


def test_a_resting_session_hears_the_changed_time(conn, monkeypatch):
    now = time.monotonic()
    me = types.SimpleNamespace(s={"once": False}, quiet_at=now - 200, idle_sec=600, idle_read=now - 59)
    rested = ar_super.Supervisor.rested
    defaults.put(conn, "api.idle_min", "3")
    assert not rested(me)
    me.idle_read = now - 61
    assert rested(me) and me.idle_sec == 180
    monkeypatch.setattr(ar_set, "values", lambda *a: None)      # 못 읽으면 앞에 읽은 값이다
    me.idle_read = now - 61
    assert rested(me) and me.idle_sec == 180
    monkeypatch.setattr(ar_super, "IDLE_SEC", 1000)
    me.idle_read = now - 61
    assert not rested(me)
    assert rested(types.SimpleNamespace(s={"once": True}, quiet_at=now, idle_sec=0, idle_read=0))


# ── 모델을 안 고른 세션이 뜰 모델 ────────────────────────

def place(name, *models, context=0, off=""):
    return ar_conf.Place(name, "http://x/v1", models, context, {}, {}, (), "", off)


PLACES = (place("dead", "a", off="키 파일이 없다"), place("tiny", "n", context=63_999), place("lab", "a", "b"), place("far", "c", context=64_000))


@pytest.mark.parametrize("at, model, want, why", [
    ("", "", "lab/a", ""), ("lab", "", "lab/a", ""), ("lab", "b", "lab/b", ""), ("far", "", "far/c", ""),
    ("", "c", "far/c", ""),                             # 모델만 골랐으면 그것을 가진 첫 서버다
    ("gone", "", "", "「gone」 이 사이트 설정에 없다"), ("dead", "", "", "꺼져 있다 — 키 파일이 없다"),
    ("tiny", "", "", "63,999토큰이라 짧은 호출만 맡는다"), ("lab", "c", "", "「lab」 에 없다"), ("", "z", "", "어디에도 없다"),
    ("", "n", "", "tiny: API 서버 「tiny」 의 맥락이"),
])
def test_what_an_unpicked_session_takes(at, model, want, why):
    got, said = ar_set.choose(PLACES, at, model)
    assert got == want and (why in said if why else said == "")


def test_a_place_that_left_the_site_refuses_instead_of_taking_another(api, conn):
    defaults.put(conn, "api.place", "gone")
    m = api.models()
    assert m.default == m.short == "" and "「gone」 이 사이트 설정에 없다" in m.why and m.names == ("lab/small", "lab/big")
    got = api.start("안녕", "i1x1", cwd="/tmp")
    assert got.rc == 1 and m.why in got.out and ar_state.sids() == []
    defaults.put(conn, "driver.default", "api")
    assert m.why in driver.refusal(conn, model="-") and driver.refusal(conn, model="lab/big") == ""
    assert m.why in text(head(**{"api.place": "gone"}))         # 카드도 같은 까닭을 말한다
    assert api.start("안녕", "i1x1", cwd="/tmp", model="lab/big").rc == 0


# ── 꺼진 서버와 쉬는 서버 ────────────────────────────────

def test_a_model_of_a_switched_off_place_goes_nowhere_else(api, conn):
    """키 파일이 없어진 서버의 모델을 골라 둔 이슈가 「둘 다」에서 말없이 Claude 로 뜨지 않는다."""
    defaults.put(conn, "driver.on", "both")
    m = api.models()
    assert "none/far" not in m.names and "키 파일이 없다" in m.refused["none/far"] and KEY not in str(m)
    assert driver.pick(conn, "none/far") == "api" and "키 파일이 없다" in driver.refusal(conn, model="none/far")
    assert ("none/far", "none/far (지금 못 쓰는 모델)") in issues._preset_options(driver.model_names(conn), driver.model_usable, "none/far", "모델")


def test_a_resting_place_is_refused_and_still_listed(api, conn, monkeypatch):
    defaults.put(conn, "driver.on", "api")
    assert ar_rest.start("lab", "추론 서버가 HTTP 503 으로 답했다")
    m = api.models()
    assert m.names == ("lab/small", "lab/big") and m.default == "lab/small" and set(m.refused) == {"lab/small", "lab/big", "tiny/nano", "none/far"}
    for asked in ("lab/big", "-", "opus"):              # 기본 모델도, Claude 의 이름도 다른 서버로 안 넘긴다
        assert "까지 쉰다" in driver.refusal(conn, model=asked)
    assert driver.model_names(conn) == m.names          # 모두 막혀도 고르는 칸은 Claude 의 목록으로 안 바뀐다
    monkeypatch.setattr(ar_rest, "clock", lambda: time.time() + ar_rest.REST_SEC + 1)
    assert driver.refusal(conn, model="lab/big") == ""


# ── 맥락이 작은 서버 ─────────────────────────────────────

def test_a_small_place_takes_short_calls_only(api, conn, monkeypatch, tmp_path):
    m = api.models()
    assert "tiny/nano" not in m.names and "짧은 호출만 맡는다" in m.refused["tiny/nano"]
    assert driver.pick(conn, "tiny/nano") == "api" and "짧은 호출만" in driver.refusal(conn, model="tiny/nano")
    got = api.start("안녕", "i1x1", cwd="/tmp", model="tiny/nano")
    assert got.rc == 1 and "짧은 호출만 맡는다" in got.out and ar_state.sids() == []
    defaults.put(conn, "api.place", "tiny")
    assert (api.models().default, api.models().short) == ("", "tiny/nano")
    defaults.put(conn, "driver.on", "api")
    assert driver.short_route("haiku", None, conn) == ("api", "tiny/nano", None)
    seen = []
    import ar_short
    monkeypatch.setattr(ar_short, "_Call", lambda p, body: seen.append(p.name) or 1 / 0)
    api.short("", "글", what="triage", model="tiny/nano", effort=None, timeout=5)
    assert seen == ["tiny"]                             # 곳을 거절하지 않고 부르러 갔다


def test_a_session_whose_place_got_small_is_not_resumed(api, monkeypatch, tmp_path):
    got = api.start("안녕", "i1x1", cwd="/tmp", model="lab/big", skip_perms=True)
    assert got.rc == 0, got.out
    sid = ar_state.sid_of(got.id8)
    assert api.stop(got.id8)[0]
    small = tmp_path / "small.toml"                     # 사이트 설정은 프로세스마다 한 번 읽는다. 다른 파일이라야 새로 읽는다
    small.write_text((tmp_path / "places.toml").read_text().replace('models = ["small", "big"]', 'models = ["small", "big"]\ncontext = 8000'))
    monkeypatch.setenv("WATCHDOG_SITE", str(small))
    again = api.resume(sid, "이어서", "/tmp")
    assert not again.ok and "8,000토큰이라 짧은 호출만 맡는다" in again.out and api.live() == []


# ── 설정 카드 ────────────────────────────────────────────

def test_the_page_does_not_wait_and_the_piece_measures(conn, server):
    html = head()
    assert server.seen == [] and 'data-am-first="' in html and "view=set" in html
    got = rows(html)
    assert "확인하는 중…" in got["lab"] and "맥락이 작음" in got["tiny"] and "키 없음" in got["none"]
    assert "32,000토큰이라 짧은 호출만 맡는다" in got["tiny"]
    html = frag()
    assert "응답함" in rows(html)["lab"] and "data-am-first" not in html
    assert sorted(server.seen, key=str) == sorted([("/v1/models", f"Bearer {KEY}"), ("/v1/models", None)], key=str)
    frag()
    assert len(server.seen) == 2 and "응답함" in rows(head())["lab"]      # 1분 안에는 다시 묻지 않는다


@pytest.mark.parametrize("code, word, more", [(503, "응답 없음", "HTTP 503"), (302, "응답 없음", "HTTP 302"), (401, "키 거절됨", "받아 주지 않았다"),
                                              (404, "응답함", ""), (501, "응답함", "")])
def test_what_the_answer_means(conn, server, code, word, more):
    server.code = code
    got = rows(frag())["lab"]
    assert word in got and more in got


def test_a_dead_server_and_a_resting_one(conn, server, monkeypatch):
    server.shutdown()
    server.server_close()
    assert "응답 없음" in rows(frag())["lab"] and "연결을 안 받는다" in rows(frag())["lab"]
    monkeypatch.setattr(ar_rest, "resting", lambda name, now=None: time.time() + 60 if name == "lab" else 0.0)
    got = rows(head())["lab"]
    assert "쉬는 중" in got and re.search(r"\d\d:\d\d까지 쉰다", got) and "응답 없음" not in got


def test_an_impossible_pair_is_said_on_the_card(conn):
    assert "안 뜬다" not in text(head())
    said = text(head(**{"api.place": "lab", "api.model": "nano"}))
    assert "모델을 안 고른 API 세션이 안 뜬다. 기본 모델로 고른 「nano」 이 API 서버 「lab」 에 없다" in said


def call(conn, **over):
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    row = {"at": now, "sid": "aaaaaaaa-0000", "place": "lab", "model": "small", "sec": 1.0, "code": 200, "tok_in": 1, "tok_cached": 0, "tok_out": 1,
           "usd": None, "src": "", "why": "norate", "gen": "", **over}
    with conn:
        conn.execute(ar_ledger._INSERT, row)


def test_the_daily_amount_says_what_it_cannot_stop(conn, monkeypatch):
    note = lambda: text(ar_page.settings_card("api", "api.daily_usd", ar_set.factory()))
    assert note().startswith("lab: 단가를 안 적었고") and "호출" not in note()
    call(conn)
    call(conn, why="cut")
    assert "오늘 금액을 모르는 호출 2번은 여기에 안 들어간다" in note()
    call(conn, usd=0.1, src="bill", why="")
    assert "단가를 안 적었고" not in note()               # 청구액을 준 서버다
    assert "단가를 0으로 적은 서버만" in defaults.spec("api.daily_usd").help


def test_the_settings_screen_shows_the_card_and_no_key(conn, monkeypatch, server):
    monkeypatch.setattr(plugin_registry, "FRAGMENTS", {**{s: [] for s in plugin_registry.FRAGMENT_SLOTS},
                                                       "settings.card": [("apirun", ar_page.settings_card)]})
    defaults.put(conn, "api.place", "gone")
    html = settings_page.render_page("t")
    card = html[html.index('id="sec-g-api"'):]
    for key in ar_set.KEYS:
        assert f'data-at="{key}"' in card
    assert '<option value="gone" selected>목록에 없다: gone</option>' in card and "none (지금 못 쓴다)" in card
    assert "small — lab" in card and "nano — tiny" in card and server.seen == []
    for x in (html, frag(), json.dumps([ar_alive.last(p)._asdict() for p in ar_conf.places() if not p.why_off])):
        assert KEY not in x and "SECRET" not in x
    assert not [1 for d, _, fs in os.walk(cache.CACHE_DIR) for f in fs if "SECRET" in open(os.path.join(d, f), encoding="utf-8").read()]


def test_a_claude_only_console_still_sees_its_servers(conn):
    defaults.put(conn, "driver.on", "claude")
    said = text(head())
    assert "API 모델이 꺼져 있다" in said and "꺼 둠" not in said
    assert ar_page.settings_card("launch", "", {}) == ar_page.settings_card("api", "api.slots", {}) == ""


def test_the_limit_is_read_beside_the_answer(conn, monkeypatch, tmp_path):
    site(tmp_path, monkeypatch, f'[plugins.apirun.places.or]\nbase_url = "https://openrouter.ai/api/v1"\nmodels = ["x"]\nkey_file = "{tmp_path}/key"\n')
    monkeypatch.setattr(ar_limit, "_get", lambda p: {"data": {"limit": 10, "limit_remaining": 4, "limit_reset": None}})
    monkeypatch.setattr(ar_alive, "_get", lambda p: 200)
    got = rows(frag())["or"]
    assert "응답함" in got and "$4.00" in got
    assert ar_page.settings_card("api", "api.daily_usd", {}) == ""      # 청구액을 주는 서버다


# ── 하위 일꾼의 모델과 effort ──────────────────────────────

def test_the_helper_is_the_sessions_own_until_someone_picks():
    f = ar_set.factory()
    assert (f["api.helper_model"], f["api.helper_effort"]) == ("", "")


def test_the_helper_picks_from_what_a_session_may_use(conn):
    spec = {s.key: s for s in ar_set.SPECS}
    assert [v for v, _ in spec["api.helper_model"].validate()] == ["lab/small", "lab/big"]      # 짧은 호출만 맡는 곳과 꺼진 곳은 뺀다
    assert spec["api.helper_model"].options == spec["api.helper_effort"].options == (("", "세션과 같음"),)


def test_the_helper_effort_offers_the_steps_the_places_take(conn, tmp_path, monkeypatch):
    site(tmp_path, monkeypatch, '[plugins.apirun.places.lab]\nbase_url = "http://127.0.0.1:9/v1"\nmodels = ["m"]\nefforts = ["high", "low"]\n')
    spec = {s.key: s for s in ar_set.SPECS}
    assert [v for v, _ in spec["api.helper_effort"].validate()] == ["low", "high"]


def test_a_usable_helper_model_is_given_as_is(conn):
    assert ar_set.helper() == ("", "")
    defaults.put(conn, "api.helper_model", "lab/big")
    conn.commit()
    assert ar_set.helper() == ("lab/big", "")


@pytest.mark.parametrize("name, word", [("lab/없다", "없다"), ("tiny/nano", "짧은 호출만"), ("none/far", "꺼져"), ("gone/m", "모르는")])
def test_a_helper_model_that_cannot_be_used_is_said(conn, name, word):
    conn.execute("INSERT OR REPLACE INTO setting(key, value, updated) VALUES('api.helper_model', ?, '')", (name,))
    conn.commit()
    got, why = ar_set.helper()
    assert got == "" and word in why and name in why and KEY not in why


def test_a_resting_or_spent_helper_server_is_not_used(conn, monkeypatch):
    defaults.put(conn, "api.helper_model", "lab/big")
    defaults.put(conn, "api.daily_usd", 0)
    conn.commit()
    assert "0달러" in ar_set.helper()[1]
    defaults.put(conn, "api.daily_usd", 5)
    conn.commit()
    assert ar_set.helper() == ("lab/big", "")
    monkeypatch.setattr(ar_rest, "tell", lambda *a, **k: True)
    ar_rest.start("lab", "추론 서버가 HTTP 500 으로 답했다")
    got, why = ar_set.helper()
    assert got == "" and "쉰다" in why


def test_the_box_settings_offer_days_and_a_cap():
    spec = {s.key: s for s in ar_set.SPECS}
    days, gb = spec["api.box_days"], spec["api.box_gb"]
    assert (days.default, [v for v, _ in days.options]) == (1, [1, 2, 3, 7])
    assert (gb.default, [v for v, _ in gb.options]) == (20, [5, 10, 20, 50, 100])
    assert "이어 말할 수 없고" in days.help and "대화 기록은 남는다" in days.help


def test_job_and_place_are_registered(conn):
    """배치 프로세스가 콘솔 없이 싣는 길 그대로 — 잡, 보관 자리, 잡이 부르는 함수."""
    p = child("""import plugin_registry
plugin_registry.load_headless(("batch", "retention"), only={"apirun"})
import batch, retention
item = batch.CATALOG["api-box-sweep"]
place = next(p for p in retention.places() if p["key"] == "api-boxes")
print(item["name"], item["action"], item["where"], item["seed"], item.get("seed_enabled", True))
print(place["label"], place["path"], place["disposal"], place["runner"], place["clean"])
print(batch.RUNNERS[item["run"]]())""")
    job, place, ran = p.stdout.strip().split("\n")
    assert job == "끝난 API 상자 치우기 command console [('*', '05:10')] True", p.stderr
    assert place == f"API 세션 상자 {ar_conf.root('box')} 비우기 batch:api-box-sweep None"
    assert ran == "(True, '끝난 API 상자 0개를 치워 0B 를 비웠다')"


def test_reading_the_settings_does_not_load_the_retention_table(conn):
    """감독이 설정을 읽으려고 플러그인을 실을 때 보관 대장과 화면까지 끌어오지 않는다."""
    p = child("import sys, ar_set\nar_set._load()\nprint([m for m in ('retention', 'ui') if m in sys.modules])")
    assert p.stdout.strip() == "[]", p.stderr
