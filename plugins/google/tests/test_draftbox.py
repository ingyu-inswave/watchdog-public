"""`mail_draft` 제공자 — 받는 사람 없이 임시보관함에 넣는다(이슈 #20788). 진짜 `gmail.py` 는 돌리지 않는다."""
import importlib.util
import os
import subprocess
import sys
from unittest import mock

import pytest

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))

import draftbox
import google_gapi
import plugin_registry


@pytest.fixture
def ran(monkeypatch):
    box = {"calls": [], "res": subprocess.CompletedProcess([], 0, "임시보관함에 저장했습니다.\n", "")}

    def run(argv, **kw):
        path = argv[argv.index("--file") + 1]
        with open(path, encoding="utf-8") as f:
            box["calls"].append((argv, kw, path, f.read()))
        if isinstance(box["res"], Exception):
            raise box["res"]
        return box["res"]

    monkeypatch.setattr(draftbox, "_run", run)
    return box


def test_save_is_a_draft_without_a_recipient(ran):
    url = draftbox.save("-회신 \n 둘째 줄", "본문 첫 줄\n둘째 줄")
    ((argv, kw, path, body),) = ran["calls"]
    assert argv == ["python3", "gmail.py", "send", "--draft", "--keep-old", "--subject=-회신 둘째 줄", "--file", path]
    assert kw["cwd"] == google_gapi.GAPI_DIR and kw["timeout"] == 60
    assert body == "본문 첫 줄\n둘째 줄" and not os.path.exists(path)
    assert url.startswith("https://mail.google.com/") and " " not in url


@pytest.mark.parametrize("res, word", [
    (subprocess.CompletedProcess([], 1, "", "경고\n저장 실패: APPEND\n"), "저장 실패: APPEND"),
    (subprocess.CompletedProcess([], 1, "설정 파일이 없습니다\n", ""), "설정 파일이 없습니다"),
    (subprocess.CompletedProcess([], 2, "", ""), "2"),
    (subprocess.TimeoutExpired("gmail.py", 60), "60초"),
    (OSError("python3 이 없다"), "python3 이 없다")])
def test_save_failure(ran, res, word):
    ran["res"] = res
    with pytest.raises(RuntimeError, match=word):
        draftbox.save("제목", "본문")
    assert not os.path.exists(ran["calls"][0][2])


def test_available_looks_at_the_config_file(monkeypatch, tmp_path):
    path = tmp_path / "config.json"
    monkeypatch.setattr(draftbox, "_config_path", lambda: str(path))
    monkeypatch.setattr(draftbox, "_run", mock.Mock(side_effect=AssertionError("망에 닿았다")))
    assert draftbox.available() is False
    path.write_text("{}")
    assert draftbox.available() is True


def test_address_is_the_one_in_the_config_file(monkeypatch, tmp_path):
    path = tmp_path / "config.json"
    path.write_text('{"email": "seo@example.com"}', encoding="utf-8")
    monkeypatch.setattr(draftbox, "_config_path", lambda: str(path))
    assert draftbox.address() == "seo@example.com"


def test_registered_as_mail_draft():
    spec = importlib.util.spec_from_file_location("google_plugin", os.path.join(_PLUGIN, "plugin.py"))
    plugin = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(plugin)
    reg = mock.MagicMock()
    plugin.register(reg)
    reg.provider.assert_any_call("mail_draft", draftbox)
    assert plugin_registry.PROVIDER_SLOTS["mail_draft"] == ("available", "save")
