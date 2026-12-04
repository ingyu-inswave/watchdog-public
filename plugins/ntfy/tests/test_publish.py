import os, sys
_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))    # 핵심(config) — 플러그인→핵심 import 는 허용
import publish


def test_no_ntfy_dependent_fallback_channel():
    """ntfy 불통 시의 '대체 경로'는 없다 — 있는 척하면 그게 더 위험하다.

    옛 `fallback_tts` 는 노트북에 ssh 해 `phone-say <텍스트>` 를 불렀는데, ①
    2026-07-31 TTS 폐지 후 phone-say 는 `--link`/`--alert` 없는 인자를 usage 로
    떨어뜨려 항상 rc=1 이고, ② 살아 있었어도 phone-say 자신이 같은 ntfy 를 거치므로
    ntfy 가 죽으면 함께 죽는다. 되살리려면 ntfy 를 안 타는 채널이어야 한다."""
    assert not hasattr(publish, "fallback_tts")
    assert "subprocess" not in dir(publish)


# ── 서버 주소는 site.toml 플러그인 절(이슈 #1051, 판 B Task 2) ─────────────────

_CORE = os.path.dirname(os.path.dirname(_PLUGIN))
_BASE_CODE = ("import sys; sys.path[:0] = [sys.argv[1], sys.argv[2]]; import publish; "
              "print(repr(publish.NTFY_BASE))")


def _base_in_child(tmp_path, site_text, **extra):
    import subprocess
    site = tmp_path / "site.toml"
    if site_text is None:
        site = tmp_path / "none.toml"
    else:
        site.write_text(site_text, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith("WATCHDOG_")}
    env.update(HOME=str(tmp_path), WATCHDOG_SITE=str(site), **extra)
    p = subprocess.run([sys.executable, "-c", _BASE_CODE, _PLUGIN, _CORE], cwd=str(tmp_path),
                       env=env, capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr[-2000:]
    return p.stdout.strip().splitlines()[-1]


def test_ntfy_server_from_section(tmp_path):
    """env 가 없으면 site.toml `[plugins.ntfy] server`, 절이 없으면 빈 값 — 기본 주소를 글자로 두지 않는다."""
    site = '[plugins.ntfy]\nserver = "http://192.0.2.5:24680"\n'
    assert _base_in_child(tmp_path, site) == repr("http://192.0.2.5:24680")
    assert _base_in_child(tmp_path, None) == repr("")
    assert _base_in_child(tmp_path, "[plugins]\npath = []\n") == repr("")
    # env 가 이긴다(이름은 계약).
    assert _base_in_child(tmp_path, site, WATCHDOG_NTFY="http://192.0.2.6:1") == repr("http://192.0.2.6:1")


def _fresh_publish():
    """`publish` 의 새 사본 — 루트 conftest 가 모듈의 `publish.publish` 를 늘 막아 두므로(실발송 차단)
    막히지 않은 함수를 재려면 따로 싣는다."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("ntfy_publish_fresh", os.path.join(_PLUGIN, "publish.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_send_note_without_server_is_false(monkeypatch, capsys):
    """서버 주소가 없으면 보내지 않는다 — urlopen 을 부르지 않고 False, stderr 에 한 줄."""
    import urllib.request
    pub = _fresh_publish()
    called = []
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: called.append(a) or None)
    monkeypatch.setattr(pub, "NTFY_BASE", "")
    assert pub.send_note({"title": "t", "body": "b", "url": "", "prio": 3, "tags": []}) is False
    assert called == []
    assert "[plugins.ntfy] server" in capsys.readouterr().err
    # 주소가 있으면 부를 때 모듈 값을 읽는다(기본 인자에 import 때 값이 굳지 않는다).
    class _Resp:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(urllib.request, "urlopen", lambda req, **k: called.append(req.full_url) or _Resp())
    monkeypatch.setattr(pub, "NTFY_BASE", "http://192.0.2.7:1")
    assert pub.send_note({"title": "t", "body": "b"}) is True
    assert called == ["http://192.0.2.7:1"]


# ── 거두기(이슈 #2354) — `PUT <서버>/<토픽>/<표지>/clear` ─────────────────────────────

class _Status:
    def __init__(self, status):
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_clear_puts_to_topic_sequence_clear(monkeypatch):
    import urllib.request
    pub = _fresh_publish()
    seen = []
    monkeypatch.setattr(urllib.request, "urlopen",
                        lambda req, **k: seen.append((req.get_method(), req.full_url, k.get("timeout"))) or _Status(200))
    assert pub.clear("n14231", ntfy_base="http://192.0.2.7:1/") is True
    assert seen == [("PUT", "http://192.0.2.7:1/claude-watch/n14231/clear", 5)]


def test_clear_is_false_unless_200_and_on_error(monkeypatch):
    import urllib.request
    pub = _fresh_publish()
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, **k: _Status(404))
    assert pub.clear("n1", ntfy_base="http://192.0.2.7:1") is False

    def boom(req, **k):
        raise OSError("닿지 않음")
    monkeypatch.setattr(urllib.request, "urlopen", boom)
    assert pub.clear("n1", ntfy_base="http://192.0.2.7:1") is False


def test_clear_without_server_does_not_call(monkeypatch):
    import urllib.request
    pub = _fresh_publish()
    called = []
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: called.append(a))
    monkeypatch.setattr(pub, "NTFY_BASE", "")
    assert pub.clear("n1") is False and called == []
