"""곳 읽기와 상태 자리(`ar_conf`, 이슈 #20637)."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ar_conf  # noqa: E402
import sitecfg  # noqa: E402

SECRET = "sk-THE-SECRET-0123"
WITH_ACCOUNT = "https://u:" + "p" + "@x.example/v1"      # 붙여 쓰면 커밋 때 비밀값 가림이 바꾼다


@pytest.fixture
def site(tmp_path, monkeypatch):
    """site.toml 을 쓰는 함수. `{key}` 는 권한 600 인 키 파일 경로로 바뀐다."""
    key = tmp_path / "key"
    key.write_text(SECRET + "\n")
    key.chmod(0o600)
    f = tmp_path / "site.toml"
    monkeypatch.setenv("WATCHDOG_SITE", str(f))
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path / "wd"))

    def write(text):
        f.write_text(text.replace("{key}", str(key)))
        sitecfg.reset_for_tests()
        return key
    yield write
    sitecfg.reset_for_tests()


LAB = """
[plugins.apirun.places.lab]
base_url = "https://x.example/v1/"
models = ["m1", "deep/seek"]
key_file = "{key}"
context = 200000
price = { in = 1, out = 2.5, cached = 0.1 }
efforts = ["low", "high"]
extra = { provider = { only = ["a"] } }
"""


def test_place_is_read(site):
    site(LAB)
    p, = ar_conf.places()
    assert p.why_off == ""
    assert (p.name, p.base_url, p.models, p.context) == ("lab", "https://x.example/v1", ("m1", "deep/seek"), 200000)
    assert p.price == {"in": 1.0, "out": 2.5, "cached": 0.1} and p.efforts == ("low", "high")
    assert p.extra == {"provider": {"only": ["a"]}} and p.key == SECRET


def test_model_efforts_override_the_place(site):
    head = '[plugins.apirun.places.lab]\nbase_url = "http://x/v1"\nmodels = ["a", "b/c", "d"]\n'
    site(head + 'efforts = ["low", "high"]\nmodel_efforts = { a = ["low"], "b/c" = [] }\n')
    p, = ar_conf.places()
    assert p.why_off == ""
    assert [p.efforts_of(m) for m in p.models] == [("low",), (), ("low", "high")]
    site(head)                                             # 곳이 안 적었으면 무엇이든 넘긴다
    p, = ar_conf.places()
    assert p.model_efforts == {} and p.efforts_of("a") is None


@pytest.mark.parametrize("line, word", [('model_efforts = 3', "model_efforts 는 모델마다의 글자 목록이다"),
                                        ('model_efforts = { m = "low" }', "model_efforts 는 모델마다의 글자 목록이다"),
                                        ('model_efforts = { n = ["low"] }', "model_efforts 에 models 에 없는 모델이 있다")])
def test_bad_model_efforts_turn_off_with_reason(site, line, word):
    site(f'[plugins.apirun.places.lab]\nbase_url = "http://x/v1"\nmodels = ["m"]\n{line}\n')
    p, = ar_conf.places()
    assert word in p.why_off and ar_conf.model_names() == ()


def test_no_section_means_no_places(site):
    site("")
    assert ar_conf.places() == () and ar_conf.model_names() == ()


def test_key_never_shows_in_text(site):
    site(LAB)
    p, = ar_conf.places()
    assert SECRET not in f"{p} {p!r} {[p]} {(p, 1)} {'%s' % (p,)}"


def test_no_key_file_means_no_key_but_usable(site):
    site('[plugins.apirun.places.fake]\nbase_url = "http://127.0.0.1:9/v1"\nmodels = ["m"]\n')
    p, = ar_conf.places()
    assert p.key == "" and p.why_off == ""


@pytest.mark.parametrize("mode", [0o644, 0o640, 0o660, 0o700, 0o400])
def test_loose_key_file_turns_place_off(site, mode):
    key = site(LAB)
    key.chmod(mode)
    p, = ar_conf.places()
    assert p.key == "" and "600" in p.why_off and SECRET not in p.why_off
    with pytest.raises(ar_conf.ConfError) as e:
        ar_conf.resolve("lab/m1")
    assert "API 서버 「lab」 이 꺼져 있다" in str(e.value)
    assert "600" in str(e.value) and SECRET not in str(e.value)


@pytest.mark.parametrize("body, why", [(None, "없다"), ("", "비었다"), ("a b", "한 줄"), ("a\r\nX-Evil: 1", "한 줄"),
                                       ("키", "한 줄"), ("x" * 5000, "한 줄")])
def test_bad_key_file(site, body, why):
    key = site(LAB)
    if body is None:
        key.unlink()
    else:
        key.write_bytes(body.encode())
    p, = ar_conf.places()
    assert why in p.why_off and p.key == ""


@pytest.mark.parametrize("body, mode, extra, kind", [
    (None, 0o600, "", "key"), ("", 0o600, "", "key"), (" \n", 0o600, "", "key"),
    ("k", 0o644, "", "conf"), ("a b", 0o600, "", "conf"),
    (None, 0o600, "context = -1", "conf"), ("", 0o600, "models = []", "conf"),
])
def test_off_kind_says_whether_only_the_key_is_missing(site, body, mode, extra, kind):
    key = site(LAB)
    site(f'[plugins.apirun.places.lab]\nbase_url = "http://x/v1"\nkey_file = "{{key}}"\n'
         + extra + ("" if extra.startswith("models") else '\nmodels = ["m"]') + "\n")
    if body is None:
        key.unlink()
    else:
        key.write_text(body)
        key.chmod(mode)
    p, = ar_conf.places()
    assert p.why_off and p.off_kind == kind and p.key_file == str(key)


@pytest.mark.parametrize("line, kind", [("", ""), ('key_file = ""', "conf"), ("key_file = 3", "conf"),
                                        ("models = []", "conf")])
def test_off_kind_and_key_file_without_a_path(site, line, kind):
    site('[plugins.apirun.places.lab]\nbase_url = "http://x/v1"\n'
         + line + ("" if line.startswith("models") else '\nmodels = ["m"]') + "\n")
    p, = ar_conf.places()
    assert (p.off_kind, p.key_file) == (kind, "")


def test_key_file_is_the_written_text(site):
    site('[plugins.apirun.places.lab]\nbase_url = "http://x/v1"\nmodels = ["m"]\nkey_file = " ~/no-such-key-20686 "\n'
         '[plugins.apirun.places.flat]\nplaces = 1\n')
    a, b = ar_conf.places()
    assert (a.off_kind, a.key_file) == ("key", "~/no-such-key-20686")
    assert b.off_kind == "conf"
    site("[plugins.apirun.places]\nbare = 1\n")
    p, = ar_conf.places()
    assert (p.off_kind, p.key_file) == ("conf", "") and "API 서버" in p.why_off


def test_key_file_that_is_a_fifo_does_not_hang(site):
    key = site(LAB)
    key.unlink()
    os.mkfifo(key, 0o600)
    assert "보통 파일" in ar_conf.places()[0].why_off


@pytest.mark.parametrize("url", ["", "ftp://x/v1", "x.example/v1", WITH_ACCOUNT, "https://x.example/v1?a=1",
                                 "https://x.example/v1#a", "https://", "https://x.example:bad/v1", "https://x.example/ v1"])
def test_bad_url(site, url):
    site(f'[plugins.apirun.places.lab]\nbase_url = "{url}"\nmodels = ["m"]\n')
    p, = ar_conf.places()
    assert "base_url" in p.why_off and "u:p" not in p.why_off


@pytest.mark.parametrize("line, word", [('models = []', "models"), ('models = "m"', "models"), ('models = [1]', "models"),
                                        ('models = ["m"]\ncontext = -1', "context"), ('models = ["m"]\nprice = { in = "a" }', "price"),
                                        ('models = ["m"]\nprice = { input = 1 }', "price"), ('models = ["m"]\nextra = 3', "extra"),
                                        ('models = ["m"]\nefforts = "low"', "efforts"), ('models = ["m"]\nkey_file = ""', "key_file")])
def test_bad_values_turn_off_with_reason(site, line, word):
    site(f'[plugins.apirun.places.lab]\nbase_url = "http://x/v1"\n{line}\n')
    p, = ar_conf.places()
    assert word in p.why_off
    assert ar_conf.model_names() == ()


def test_names_keep_file_order_and_skip_off_places(site):
    site('[plugins.apirun.places.zz]\nbase_url = "bad"\nmodels = ["a"]\n'
         '[plugins.apirun.places.mm]\nbase_url = "http://x/v1"\nmodels = ["b", "c/d"]\n'
         '[plugins.apirun.places.aa]\nbase_url = "http://x/v1"\nmodels = ["e"]\n'
         '[plugins.apirun.places."Bad/Name"]\nbase_url = "http://x/v1"\nmodels = ["f"]\n')
    assert [p.name for p in ar_conf.places()] == ["zz", "mm", "aa", "Bad/Name"]
    assert ar_conf.model_names() == ("mm/b", "mm/c/d", "aa/e")


def test_resolve(site):
    site(LAB)
    p, m = ar_conf.resolve("lab/deep/seek")
    assert (p.name, m) == ("lab", "deep/seek")
    for bad in ("lab/none", "none/m1", "lab", "", None):
        with pytest.raises(ar_conf.ConfError):
            ar_conf.resolve(bad)
    with pytest.raises(ar_conf.ConfError, match="API 서버 「lab」 에 모델"):
        ar_conf.resolve("lab/none")


def test_root_and_missing_opencode(site, tmp_path):
    assert ar_conf.root("box", "x") == str(tmp_path / "wd" / "apirun" / "box" / "x")
    with pytest.raises(ar_conf.ConfError) as e:
        ar_conf.opencode_bin()
    assert "apirun-opencode install" in str(e.value)


def test_opencode_bin_is_pinned_to_the_version(site, tmp_path):
    d = tmp_path / "wd" / "apirun" / "opencode"
    (d / "1.2.3").mkdir(parents=True)
    (d / "1.2.3" / "opencode").write_text("x")
    (d / "current").symlink_to("1.2.3")
    with pytest.raises(ar_conf.ConfError):      # 실행 권한이 없다
        ar_conf.opencode_bin()
    (d / "1.2.3" / "opencode").chmod(0o755)
    assert ar_conf.opencode_bin() == str(d / "1.2.3" / "opencode")
