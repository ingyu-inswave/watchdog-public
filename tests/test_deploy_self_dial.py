"""배포 뒤의 확인이 직접 주소를 안 가진 관제소 PC 에서도 된다(이슈 #20676 판 8) — `bin/deploy-console` 의 self-dial 블록을 떼어, 루프백에만 묶인 진짜
`tlsserve.Server` 둘(콘솔과 미리보기)에 진짜 curl 로 돌린다. 직접 주소 198.51.100.7 은 문서용 대역이라 어디에도 없다."""
import contextlib
import http.server
import os
import shutil
import subprocess
import threading

import pytest

import tlsserve
from test_console_sock import needs_openssl, pki  # noqa: F401 — 고정구
from test_deploy_rollback import _block

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = "https://198.51.100.7:8097"
pytestmark = [needs_openssl, pytest.mark.skipif(not shutil.which("curl"), reason="curl 이 없다")]

CHECKS = r"""
x="$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$base/infra" || true)"; echo "infra $x"
"""


def _tail():
    """⑤·⑥ — 옛 링크 308 과 미리보기 TLS 의 확인 줄 그대로."""
    with open(os.path.join(ROOT, "bin", "deploy-console"), encoding="utf-8") as f:
        s = f.read()
    a = s.index('    case "$base" in\n        https://*) ;;')
    return s[a:s.index('\nfi\n\nscreen_note=', a)]


@contextlib.contextmanager
def serving(pki, code, redirect, cert="console"):  # noqa: F811
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(code)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *a):
            pass
    srv = tlsserve.Server(("127.0.0.1", 0), H, ssl_ctx=tlsserve.make_context(pki[cert], pki["key"]), redirect=redirect)
    t = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
    t.start()
    try:
        yield srv.server_address[1]
    finally:
        srv.shutdown()
        srv.server_close()
        t.join(5)


def run(tmp_path, pki, port, preview, base=BASE, redirect=BASE, bind="127.0.0.1", local=True):  # noqa: F811
    root = tmp_path / "wd"
    root.mkdir(exist_ok=True)
    (root / "site.toml").write_text(f'[console]\nurl = "{base}"\nport = {port}\nbind = "198.51.100.7"\n', encoding="utf-8")
    if local:
        (root / "site.local.toml").write_text(f'[console]\nbind = "{bind}"\nredirect = "{redirect}"\n', encoding="utf-8")
    # 미리보기 포트는 상수라 시험에서만 얹는다 — 8100 은 이 기계의 다른 콘솔이 쥐고 있을 수 있다
    shim = tmp_path / "shim"
    shim.mkdir(exist_ok=True)
    (shim / "sitecustomize.py").write_text(
        "import sys\nsys.path.insert(0, %r)\nimport config\nvia = config.curl_via\n"
        "config.curl_via = lambda *a, **k: [x.replace('127.0.0.1:8100', '127.0.0.1:%d') for x in via(*a, **k)]\n" % (ROOT, preview), encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("WATCHDOG_", "OPS_SVC_"))}
    env.update(WATCHDOG_HOME=str(root), PYTHONPATH=str(shim), CURL_CA_BUNDLE=pki["ca"], https_proxy="http://127.0.0.1:9", HOME=str(tmp_path))
    script = f"set -euo pipefail\nbase={base}\nWD_SFX=\n" + _block("self-dial") + CHECKS + _tail() + "\necho 끝까지"
    return subprocess.run(["bash", "-c", script], cwd=ROOT, env=env, capture_output=True, text=True, timeout=90)


def test_every_check_reaches_the_bound_console(tmp_path, pki):  # noqa: F811
    with serving(pki, 200, BASE) as port, serving(pki, 404, "https://198.51.100.7:8100") as pv:
        r = run(tmp_path, pki, port, pv)
    assert r.returncode == 0 and "infra 200" in r.stdout and "끝까지" in r.stdout, r.stdout + r.stderr


def test_the_console_name_may_differ_from_the_direct_address(tmp_path, pki):  # noqa: F811
    """`[console] url` 이 이름이고 `redirect` 가 주소여도 308 이 직접 주소로 가면 맞다."""
    with serving(pki, 200, BASE) as port, serving(pki, 404, "") as pv:
        r = run(tmp_path, pki, port, pv, base="https://console.test:8097")
    assert r.returncode == 0 and "끝까지" in r.stdout, r.stdout + r.stderr


def test_the_checks_still_fail_what_is_wrong(tmp_path, pki):  # noqa: F811
    """308 이 묶인 자리로 가거나 인증서가 직접 주소의 것이 아니면 진다."""
    with serving(pki, 200, "") as port, serving(pki, 404, "") as pv:
        r = run(tmp_path, pki, port, pv)
        assert r.returncode == 1 and "평문 /infra" in r.stderr
    with serving(pki, 200, BASE, cert="cert") as port, serving(pki, 404, "", cert="cert") as pv:
        r = run(tmp_path, pki, port, pv)
        assert "infra 000" in r.stdout and r.returncode == 1 and "미리보기" in r.stderr


def test_without_redirect_curl_is_plain_curl(tmp_path, pki):  # noqa: F811
    r = run(tmp_path, pki, 1, 1, local=False)
    assert "infra 000" in r.stdout and "바로 잇는다" not in r.stdout and r.returncode == 1
