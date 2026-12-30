"""플러그인 설정이 콘솔 밖에서도 읽히는 길, 보기를 함수가 내는 칸, 설정 카드의 조각 자리, 구동기가 세션을 못 띄운다고 한 모델(이슈 #20731)."""
import os
import subprocess
import sys

import pytest

import defaults
import driver
import plugin_registry
import settings_page
import tracker

HERE = os.path.dirname(os.path.abspath(__file__))
WD = os.path.dirname(HERE)
PLUGIN = '''import defaults


def register(reg):
    reg.setting(defaults.Spec("zz.n", "zz", "수", "", "int", ((1, "1개"),), 4, range(1, 65)), group=("zz", "가짜"))
'''
BOTH = PLUGIN + '''    import sys
    sys.path.insert(0, %r)
    import fakedrv_core
    reg.driver(fakedrv_core.FakeDriver())
'''


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def plugin(tmp_path, body, *marks):
    d = tmp_path / "plugins" / "zz"
    d.mkdir(parents=True)
    (d / "plugin.py").write_text(body, encoding="utf-8")
    for m in marks:
        (d / m).write_text("")
    return str(d.parent)


def child(code, plugins, on="zz"):
    p = subprocess.run([sys.executable, "-c", "import sys\nsys.path.insert(0, sys.argv[1])\n" + code, WD, plugins], capture_output=True, text=True, timeout=60,
                       env={**os.environ, "WATCHDOG_PLUGINS": on, "WATCHDOG_TRACKER_DB": tracker.DB_PATH})
    assert p.returncode == 0, p.stderr
    return p


# ── 콘솔 밖에서 읽기 ─────────────────────────────────────

READ = """import contextlib, defaults, plugin_registry, tracker
plugin_registry.load_headless(("settings",), plugins_dir=sys.argv[2])
with contextlib.closing(tracker.connect()) as c:
    print(defaults.get(c, "zz.n") if "zz.n" in defaults._BY_KEY else "없다")
"""


def test_another_process_reads_the_stored_value(conn, tmp_path):
    d = plugin(tmp_path, PLUGIN)
    assert child(READ, d).stdout.strip() == "4"
    defaults.add_specs([(defaults.Spec("zz.n", "zz", "수", "", "int", ((1, "1개"),), 4, range(1, 65)), ("zz", "가짜"))])
    defaults.put(conn, "zz.n", "7")
    assert child(READ, d).stdout.strip() == "7"
    assert child(READ, d, on="").stdout.strip() == "없다"


def test_a_clashing_setting_is_said_once_and_leaves_the_rest(tmp_path):
    d = plugin(tmp_path, PLUGIN.replace('"zz.n"', '"merge.auto"'))
    p = child('import plugin_registry, defaults\n'
              'print(plugin_registry.load_headless(("settings", "schema"), plugins_dir=sys.argv[2]), len(defaults.keys("ui")) > 0)', d)
    assert p.stdout.strip() == "[('zz', 'schema')] True"
    assert p.stderr.count("\n") == 1 and "settings 등록 실패" in p.stderr


def test_loading_the_drivers_brings_their_settings(tmp_path):
    d = plugin(tmp_path, BOTH % os.path.join(HERE, "fake_driver", "fakedrv"), "DRIVER")
    p = child('import plugin_registry, defaults\n'
              'print(plugin_registry.load_drivers(plugins_dir=sys.argv[2]), "zz.n" in defaults._BY_KEY)', d)
    assert p.stdout.strip() == "['zz'] True", p.stderr


# ── 보기를 함수가 내는 칸 ────────────────────────────────

def made(fn, **over):
    return defaults.Spec(**{**dict(key="zz.at", group="zz", label="자리", help="", kind="select", options=(("", "첫 자리"),), default="",
                                   validate=fn, pick=defaults.MADE_PICK), **over})


def test_made_options_and_a_value_that_left_the_list(conn):
    s = made(lambda: (("a", "가"), ("b", "나")))
    defaults.add_specs([(s, ("zz", "가짜"))])
    assert defaults.options_of(s) == (("", "첫 자리"), ("a", "가"), ("b", "나")) == defaults.session_options(conn)["zz.at"]
    defaults.put(conn, "zz.at", "gone/x")
    assert defaults.get(conn, "zz.at") == "gone/x"          # 「없음」으로 읽으면 다른 것을 말없이 고른다
    assert defaults.with_value(s, defaults.options_of(s), "gone/x")[-1] == ("gone/x", "목록에 없다: gone/x")
    assert defaults.accepts("zz.at", "") and not defaults.accepts("zz.at", "a\nb") and not defaults.accepts("zz.at", "x" * 201)
    assert defaults.per_console(s)
    row = settings_page.row_html(conn, "zz.at")
    assert '<option value="gone/x" selected>목록에 없다: gone/x</option>' in row and '<option value="a">가</option>' in row


def test_a_broken_maker_leaves_the_fixed_options(capsys):
    assert defaults.options_of(made(lambda: 1 / 0)) == (("", "첫 자리"),)
    assert "zz.at" in capsys.readouterr().err


@pytest.mark.parametrize("over", [{"validate": None}, {"kind": "text"}])
def test_a_made_field_needs_a_function_and_a_select(over):
    with pytest.raises(ValueError, match="zz.at"):
        defaults.check_specs([(made(lambda: ())._replace(**over), ("zz", "가짜"))])


# ── 설정 카드의 조각 자리 ────────────────────────────────

def test_card_slot_puts_a_head_and_a_note(conn, monkeypatch, capsys):
    monkeypatch.setattr(plugin_registry, "FRAGMENTS", {s: [] for s in plugin_registry.FRAGMENT_SLOTS})
    plain = settings_page.render_page("t")
    plugin_registry.FRAGMENTS["settings.card"].append(("zz", lambda group, key, vals: ""))
    assert settings_page.render_page("t") == plain

    def piece(group, key, vals):
        return f"<i>{group}|{key}|{vals['launch.queue_cap']}</i>" if group == "launch" and key in ("", "launch.queue_cap") else ""
    plugin_registry.FRAGMENTS["settings.card"][:] = [("zz", piece), ("bad", lambda **kw: 1 / 0)]
    html = settings_page.render_page("t")
    n = defaults.get(conn, "launch.queue_cap")
    head, note = f"<i>launch||{n}</i>", f"<i>launch|launch.queue_cap|{n}</i>"
    assert html.count(head) == html.count(note) == 1
    assert html.index('id="sec-g-launch"') < html.index(head) < html.index(note)
    assert html.replace(head, "").replace(note, "") == plain
    assert note in settings_page.row_html(conn, "launch.queue_cap")
    assert "조각 실패: bad settings.card" in capsys.readouterr().err


# ── 세션을 못 띄우는 모델 ────────────────────────────────

class Drv:
    NAME, FEATURES = driver.API, frozenset()
    MODELS = driver.Models(("lab/big",), ("low", "high"), "lab/big", refused={"lab/tiny": "맥락이 작다"})

    def models(self):
        return self.MODELS

    def __getattr__(self, name):
        if name in driver.METHODS:
            return lambda *a, **k: pytest.fail(name)
        raise AttributeError(name)


@pytest.fixture
def drv(conn):
    d = Drv()
    driver.add([("zz", d)])
    defaults.put(conn, "driver.on", "both")
    return d


def test_a_refused_model_goes_to_no_other_driver(drv, conn):
    assert driver.pick(conn, "lab/tiny") == driver.API and "lab/tiny" not in driver.model_names(conn)
    with pytest.raises(driver.Refused, match="맥락이 작다"):
        driver.fit(driver.API, "lab/tiny", None)
    assert "맥락이 작다" in driver.refusal(conn, model="lab/tiny") and driver.refusal(conn, model="lab/big") == ""
    assert driver.model_ok("lab/tiny") and not driver.model_ok("lab/none") and not driver.model_ok("")
    assert driver.fit(driver.API, "opus", None)[0] == "lab/big"


def test_a_listed_model_that_is_shut_now_is_refused_too(drv, conn):
    """쉬는 곳의 모델은 `names` 와 `refused` 에 함께 있다 — 고르는 칸에는 서고 띄우면 까닭을 말한다. 기본 모델이어도 다른 것으로 안 넘긴다."""
    drv.MODELS = driver.Models(("lab/big", "far/any"), ("low",), "lab/big", refused={"lab/big": "10:20까지 쉰다"})
    assert "lab/big" in driver.model_names(conn)
    for asked in ("lab/big", "opus", None, "-"):
        with pytest.raises(driver.Refused, match="10:20까지 쉰다"):
            driver.fit(driver.API, asked, None)
    assert driver.fit(driver.API, "far/any", None)[0] == "far/any"
    assert "10:20까지 쉰다" in driver.refusal(conn, model="lab/big") and driver.refusal(conn, model="far/any") == ""
    assert driver.refusal(conn, model="-") == ""                      # 안 고른 것은 driver.default(claude) 다
    defaults.put(conn, "driver.default", "api")
    assert "10:20까지 쉰다" in driver.refusal(conn, model="-")
    assert driver.model_ok("lab/big") and not driver.model_usable("lab/big") and driver.model_usable("far/any") and driver.model_usable("opus")


def test_a_stored_model_that_is_shut_says_so_where_it_is_picked(drv, conn):
    import batch
    import issues
    drv.MODELS = driver.Models(("lab/big", "far/any"), ("low",), "lab/big", refused={"lab/big": "쉰다", "off/x": "키가 없다"})
    for name in ("lab/big", "off/x"):
        want = (name, f"{name} (지금 못 쓰는 모델)")
        assert want in issues._preset_options(driver.model_names(conn), driver.model_usable, name, "모델")
        assert want in batch._job_picks({"model": name})[0][0]
        assert f">{name} (지금 못 쓰는 모델)</option>" in issues._launch_selects(name, "")[0]
    assert ("far/any", "far/any") in issues._preset_options(driver.model_names(conn), driver.model_usable, "far/any", "모델")
    assert "지금 못 쓰는" not in "".join(issues._launch_selects("-", "-"))


def test_without_a_default_only_a_named_model_goes(drv, conn):
    drv.MODELS = driver.Models(("lab/big",), ("low",), "", why="고른 서버가 없다")
    defaults.put(conn, "driver.default", "api")
    for model in ("-", None):
        assert "고른 서버가 없다" in driver.refusal(conn, model=model)
    assert driver.refusal(conn, model="lab/big") == "" and driver.fit(driver.API, "lab/big", "low") == ("lab/big", "low")
    defaults.put(conn, "driver.on", "api")
    assert driver.refusal(conn, model="lab/big") == "" and "고른 서버가 없다" in driver.refusal(conn, model="opus")
    with pytest.raises(driver.Refused, match="고른 서버가 없다"):
        driver.short_route("haiku", "low", conn)


def test_short_calls_go_to_the_model_that_takes_only_them(drv, conn):
    defaults.put(conn, "driver.on", "api")
    drv.MODELS = driver.Models((), ("low", "high"), "", {"lab/tiny": ("low",)}, refused={"lab/tiny": "맥락이 작다"}, why="맥락이 작다", short="lab/tiny")
    assert driver.short_route("haiku", "high", conn) == (driver.API, "lab/tiny", "low")
    with pytest.raises(driver.Refused, match="맥락이 작다"):
        driver.fit(driver.API, None, None)
