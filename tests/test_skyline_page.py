"""이슈 스카이라인 쪽(`skyline_page.py`, 이슈 #20328 판 2) — 값 JSON 꼴·못 읽음과 지난 값·판 줄·설정 읽기·셸·라우트.

모형 판단은 `tests/test_skyline_model.py` 가 잰다. 시각은 `now` 에서 뺀 분이다."""
import datetime as dt
import html
import json
import sqlite3

import pytest

import cache
import helpers
import skyline_model as sm
import skyline_page as sp
import tracker

NOW = dt.datetime.now().replace(microsecond=0)
FMT = "%Y-%m-%dT%H:%M:%S"


def ago(m):
    return (NOW - dt.timedelta(minutes=m)).strftime(FMT)


@pytest.fixture
def c(tmp_path):
    conn = tracker.connect(str(tmp_path / "t.db"))
    yield conn
    conn.close()


def doing(c, title, stage, in_min, tags=""):
    cur = c.execute("INSERT INTO issue(title, body, state, tags, created, updated) VALUES(?,?,?,?,?,?)",
                    (title, "", "doing", tags, ago(99999), ago(99999)))
    iid = cur.lastrowid
    if stage:
        c.execute("INSERT INTO issue_stage_log(issue_id, at, from_stage, to_stage, kind, acc, by, noted) VALUES(?,?,?,?,?,?,?,?)",
                  (iid, ago(in_min), None, stage, "stage", "rec", "t", ago(in_min)))
    c.commit()
    return iid


def test_reply_ok_shape_and_rows(c):
    a = doing(c, "오래된 <b>구현</b>", "구현", 900)
    b = doing(c, "새 구현", "구현", 5)
    d = doing(c, "단계 없는", None, 0)
    got = sp.reply(NOW, live={a}, conn=c)
    assert got["ok"] is True and got["at"] == NOW.strftime(FMT) and set(got) == {"ok", "at", "model", "rows", "set", "band"}
    assert got["model"]["head"]["session"] == 1 and got["model"]["off"] == [d]
    rows = got["rows"]
    for k in ("sky-설계", "sky-구현", "sky-머지", "sky-내보내기", "sky-쓸 수 있음", "sky-p-red", "sky-p-me", "sky-p-limit",
              "sky-p-conflict", "sky-off"):
        assert f'data-key="{k}"' in rows, k
    assert rows.index(f'data-iid="{a}"') < rows.index(f'data-iid="{b}"')            # 오래된 차례
    assert "<b>구현</b>" not in rows and "&lt;b&gt;구현&lt;/b&gt;" in rows            # 제목은 가려서 싣는다
    assert f'href="/issues/{a}"' in rows
    assert "이 단계 진행 이슈 0건" not in rows and "이 단계에 진행 이슈 0건" in rows   # 빈 칸은 빈 말


def test_reply_carries_band_and_maxn_and_replay_only_when_asked(c, monkeypatch):
    import skyline_replay
    monkeypatch.setattr(skyline_replay, "_cache", {})
    a = doing(c, "하나", "구현", 5)
    got = sp.reply(NOW, live={a}, conn=c)
    assert "replay" not in got and len(got["band"]["bins"]) == 48
    assert {s["k"]: s["maxn"] for s in got["model"]["stages"]}["구현"] == 1
    full = sp.reply(NOW, live={a}, conn=c, replay=True)
    assert set(full["replay"]) == {"t0", "t1", "first", "init", "events", "maxn", "band"}
    assert str(a) in full["replay"]["init"] and full["replay"]["band"] == full["band"]
    assert "replay" not in cache.load(sp.CACHE_NAME, ttl=60)[0]                  # 사건 목록은 지난 값에 안 남긴다


def test_replay_failure_keeps_the_now_model(c, monkeypatch):
    import skyline_replay
    monkeypatch.setattr(skyline_replay, "cached", lambda *a, **kw: 1 / 0)
    doing(c, "하나", "구현", 5)
    got = sp.reply(NOW, live=set(), conn=c, replay=True)
    assert got["ok"] is True and got["replay_err"].startswith("ZeroDivisionError")
    assert "band" not in got and "replay" not in got and all("maxn" not in s for s in got["model"]["stages"])


def test_reply_saves_last_good_and_failure_returns_it(c, monkeypatch):
    doing(c, "하나", "구현", 5)
    ok = sp.reply(NOW, live=set(), conn=c)
    assert ok["ok"] and sp._last()["at"] == ok["at"]
    bad = sqlite3.connect(":memory:")            # 표가 없는 연결 — 읽기가 터진다
    got = sp.reply(NOW, live=set(), conn=bad)
    assert got["ok"] is False and got["err"] and got["last"]["at"] == ok["at"]
    assert got["last"]["model"]["head"]["total"] == 1


def test_reply_failure_without_last_good(monkeypatch):
    monkeypatch.setattr(cache, "load", lambda *a, **k: None)
    got = sp.reply(NOW, live=set(), conn=sqlite3.connect(":memory:"))
    assert got["ok"] is False and got["last"] is None


def test_settings_factory_values_and_overrides(c):
    st = sp.settings(c)
    assert st == {"base_days": 14, "base_pct": 85, "window_h": 24, "replay_s": 45, "skip_lead": True, "age_step_min": 60,
                  "wall_cycle": True, "wall_now_s": 120, "wall_replay_s": 60, "wall_night": "22-7", "wall_shift": True}
    assert list(st) == [k.split(".", 1)[1] for k in sp.SET_KEYS] and len(sp.SET_KEYS) == 11
    assert sp.settings(None) == st
    assert sp.settings(sqlite3.connect(":memory:")) == st          # 설정 표가 없는 옛 DB


def test_reply_passes_base_settings_to_the_model(c, monkeypatch):
    seen = {}
    real = sm.build

    def spy(conn, now, live, **kw):
        seen.update(kw)
        return real(conn, now, live, **kw)
    monkeypatch.setattr(sm, "build", spy)
    sp.reply(NOW, live=set(), conn=c)
    assert seen == {"base_days": 14, "base_pct": 85, "window_h": 24}


def test_reply_carries_window_h_setting_into_the_model(c, monkeypatch):
    real = sp.settings
    monkeypatch.setattr(sp, "settings", lambda conn: {**real(conn), "window_h": 6})
    assert sp.reply(NOW, live=set(), conn=c)["model"]["win_h"] == 6


def test_last_value_rows_are_rebuilt_in_this_request(c, monkeypatch):
    doing(c, "하나", "구현", 5)
    sp.reply(NOW, live=set(), conn=c)
    monkeypatch.setattr(sp, "rows_html", lambda m: "<i>NEW-ROWS</i>")
    blob = sp.render_page(conn=c).split('id="sk-last">', 1)[1].split("</script>", 1)[0]
    assert json.loads(blob)["rows"] == "<i>NEW-ROWS</i>"
    monkeypatch.setattr(sp, "rows_html", lambda m: 1 / 0)          # 꼴이 안 맞으면 그대로 둔다
    blob = sp.render_page(conn=c).split('id="sk-last">', 1)[1].split("</script>", 1)[0]
    assert "data-key=" in json.loads(blob)["rows"]


def test_new_settings_factory_values_and_shapes():
    import defaults
    want = {"stagemap.window_h": 24, "stagemap.replay_s": 45, "stagemap.skip_lead": True, "stagemap.age_step_min": 60,
            "stagemap.wall_cycle": True, "stagemap.wall_now_s": 120, "stagemap.wall_replay_s": 60}
    for k, v in want.items():
        got = defaults.coerce(k, str(defaults.spec(k).default))
        assert got == v and type(got) is type(v), k
    assert list(defaults.choices("stagemap.window_h")) == [6, 12, 24, 48]


def test_render_page_shell_has_cfg_scripts_and_last_value(c):
    shell = sp.render_page(conn=c)
    assert 'id="sky-root"' in shell and 'id="sk-stage"' in shell and "data-cfg=" in shell and "/skyline/data" in shell
    assert "data-sk-wall" in shell and "읽는 중" in shell
    # 다시 보기(판 3) — 시간 띠 자리와 설정 열하나(다시 보기 창·길이·건너뛰기·나이 계단·전광판 순환)가 쪽에 실린다
    assert 'id="sk-band"' in shell and 'aria-label="다시 보기"' in shell
    cfg = json.loads(html.unescape(shell.split('data-cfg="', 1)[1].split('"', 1)[0]))
    assert set(cfg["set"]) == {k.split(".", 1)[1] for k in sp.SET_KEYS}
    assert cfg["set"]["replay_s"] == 45 and cfg["set"]["skip_lead"] is True and cfg["set"]["wall_cycle"] is True
    assert '<script type="application/json" id="sk-last">null</script>' in shell
    doing(c, "</script><b>x", "구현", 5)
    sp.reply(NOW, live=set(), conn=c)
    blob = sp.render_page(conn=c).split('id="sk-last">', 1)[1].split("</script>", 1)[0]
    assert "</" not in blob and json.loads(blob.replace("<\\/", "</"))["ok"] is True
    # `<!--<script>` 제목(리뷰 Important 1) — `<` 가 하나도 없어야 HTML 파서가 이중 이스케이프 상태에 들지 않는다
    doing(c, "회의 <!--<script> 메모", "구현", 5)
    sp.reply(NOW, live=set(), conn=c)
    blob = sp.render_page(conn=c).split('id="sk-last">', 1)[1].split("</script>", 1)[0]
    assert "<" not in blob and "회의 <!--<script> 메모" in json.dumps(json.loads(blob), ensure_ascii=False)


def test_line_wording_with_and_without_lane():
    base = {"id": 7, "title": "T", "grp_n": "멈춤", "prob": None, "prob_n": "", "lane": "구현", "dwell": 90, "approx": True,
            "over": False, "stage": "구현", "red_n": 2, "next": "다시 띄우거나 닫기"}
    line = sp._line(base)
    assert "#7 T" in line and "(추정)" in line and "기준 안" in line and "빨강 2회" in line and "<b>다시 띄우거나 닫기</b>" in line
    assert "기준 안" not in sp._line(dict(base, over=None)) and "기준 안" not in sp._line(dict(base, over=True))  # 기준선 없음·넘음
    off = sp._line(dict(base, lane=None, dwell=None, stage="단계 없음", red_n=0))
    assert "단계 없음" in off and "이 단계" not in off


def test_the_phone_shell_calls_this_screen_by_its_tab_name():
    """껍데기의 머리와, 여기서 연 이슈의 뒤로 단추가 읽는 이름이다. 제목대로 「이슈」면 폰에 「이슈 이슈」가 서서 어느 화면인지 모른다."""
    with helpers.LiveConsole() as con:
        assert 'data-stage-name="스카이라인"' in con.get("/skyline")[1]
        slot = con.get("/skyline?wdstage=1")[1]
        assert 'data-stage-name="스카이라인"' in slot and 'data-stage-title="스카이라인"' in slot


def test_routes_serve_shell_and_data():
    with helpers.LiveConsole() as con:
        code, body = con.get(sp.PATH)
        assert code == 200 and 'id="sky-root"' in body
        code, body = con.get(sp.DATA_PATH)
        data = json.loads(body)
        assert code == 200 and "ok" in data and (data["ok"] is False or data["model"]["stages"])
        code, body = con.get(sp.DATA_PATH + "?replay=1")                          # 다시 보기에 들어갈 때 — 사건 목록 통째
        data = json.loads(body)
        assert code == 200 and (data["ok"] is False or "events" in data["replay"])


def test_wall_covers_the_whole_window():
    """전광판은 창을 다 덮는다 — 셸의 읽기 폭 상한(`--colcap`)이 남으면 1920 창에서 오른쪽 640이 빈다(#20906)."""
    from pathlib import Path
    css = (Path(__file__).resolve().parent.parent / "web" / "skyline.css").read_text(encoding="utf-8")
    rule = next(ln for ln in css.splitlines() if ln.startswith(".skyr.sk-kiosk{"))
    assert "inset:0" in rule and "max-width:none!important" in rule
