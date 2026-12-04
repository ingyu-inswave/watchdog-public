"""이슈 #1779 판 1 Task 2 — `bin/issue-pan`: 판 상태 값을 raw 본문으로 `POST /issues/<N>/pan?k=<판>` 에 보내는 CLI.

가짜 관제소로만 잰다(`test_issue_split_cli.py` 꼴) — 라이브 콘솔에 닿지 않는다."""
import email.message
import importlib.machinery
import importlib.util
import io
import os
import urllib.error
import urllib.request

import pytest


def _load_cli():
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", "issue-pan")
    loader = importlib.machinery.SourceFileLoader("issue_pan_cli", path)
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def _fake_resp(text):
    class _R:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self, *a):
            return text.encode("utf-8")
    return _R()


@pytest.fixture
def cli():
    return _load_cli()


def _fake_console(monkeypatch, fail=None):
    sent = []

    def fake(req, timeout=None, context=None):
        sent.append(req)
        if fail is not None:
            code, body = fail
            raise urllib.error.HTTPError(req.full_url, code, "x", email.message.Message(),
                                         io.BytesIO(body.encode("utf-8")))
        return _fake_resp("pan #7 판 2: 기다림 2026-12-09 — 조건 문장\n- 판 1/2 — 손대지 않음")

    # `urlopen` 을 갈아 끼운다 — `build_opener` 를 갈면 urllib 이 그 가짜를 전역 `_opener` 에 붙잡아 뒤 시험으로 샌다.
    monkeypatch.setattr(urllib.request, "urlopen", fake)
    monkeypatch.setenv("WATCHDOG_TOKEN", "tok")
    monkeypatch.setenv("WATCHDOG_OPS", "http://ops.example")
    return sent


def test_posts_raw_value_with_cli_headers(cli, monkeypatch, capsys):
    sent = _fake_console(monkeypatch)
    cli.main(["issue-pan", "7", "2", "기다림", "2026-12-09", "—", "조건", "문장"])
    req, = sent
    assert req.get_method() == "POST"
    assert req.full_url == "http://ops.example/issues/7/pan?k=2"
    assert req.data.decode("utf-8") == "기다림 2026-12-09 — 조건 문장"
    assert req.get_header("X-watchdog-src") == "cli:issue-pan"
    assert req.get_header("X-watchdog-token") == "tok"
    assert "pan #7 판 2: 기다림 2026-12-09 — 조건 문장" in capsys.readouterr().out


def test_http_error_exits_nonzero_with_body(cli, monkeypatch):
    sent = _fake_console(monkeypatch, fail=(409, "판 2 가 진행이다 — 그 판의 상태를 먼저 바꿔라"))
    with pytest.raises(SystemExit) as e:
        cli.main(["issue-pan", "7", "3", "진행"])
    assert len(sent) == 1
    assert e.value.code == "바꾸지 못했다 409: 판 2 가 진행이다 — 그 판의 상태를 먼저 바꿔라"


def test_help_prints_usage_and_exits_zero(cli, monkeypatch, capsys):
    sent = _fake_console(monkeypatch)
    assert cli.main(["issue-pan", "7", "2", "--help"]) in (0, None)
    assert sent == []
    assert "issue-pan <이슈> <판> <상태 값" in capsys.readouterr().out


@pytest.mark.parametrize("argv", [["issue-pan"], ["issue-pan", "7"], ["issue-pan", "7", "2"],
                                  ["issue-pan", "x", "2", "진행"], ["issue-pan", "7", "y", "진행"]])
def test_bad_args_exit_with_usage_and_send_nothing(cli, monkeypatch, argv):
    sent = _fake_console(monkeypatch)
    with pytest.raises(SystemExit) as e:
        cli.main(argv)
    assert e.value.code not in (0, None) and sent == []
