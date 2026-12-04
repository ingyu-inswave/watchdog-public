"""미리보기 서버(:8100) — 이슈 #380 배치 B, Task 13.

이 파일의 그물은 **거의 전부 보안 계약**이다. 지키는 것.
① CSP 네 토큰이 다 있다(실측 근거가 토큰마다 따로 있다 — spec B1).
② 콘솔(:8097)에는 `allow-same-origin` 이 절대 안 붙는다 — 포트 분리가 격리의
   유일한 원인이라 두 오리진이 합쳐지면 토큰 사슬이 통째로 열린다.
③ doc root 는 `ui/WebContent` 하나다 — 리포 루트를 열면 `config/<고객사>` 의
   크리덴셜이 무인증으로 나간다.
④ `..`·인코딩된 `..%2f`·절대경로·**루트 밖을 가리키는 심링크**가 다 막힌다.
⑤ 막힌 요청은 **404 다 — 500 이 아니다**. 500 이면 그 갈래는 설계대로 안 돈
   것이고(예외가 핸들러를 뚫고 나간 것), 그물이 "200 이 아님" 만 재면 그걸 통과시킨다.

**테스트는 진짜 8100 을 잡지 않는다.** 고정 포트를 잡으면 그 순간 기계의 밖에서
보이는 상태가 바뀌고 병렬 실행끼리 충돌한다 — 포트 0(임시 포트)으로 띄우고,
기본값은 `inspect.signature` + `config.PREVIEW_PORT` 로 따로 잰다.
"""
import hashlib
import http.client
import inspect
import os
import ssl
import sys
import typing
import urllib.parse
import urllib.request

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import codecache  # noqa: E402
import codeview  # noqa: E402
import config  # noqa: E402
import preview  # noqa: E402
import tlsserve  # noqa: E402
from helpers import LiveConsole  # noqa: E402
from test_codecache import _g, _commit  # noqa: E402

DOC = "webapp-manager/src/main/resources/ui/WebContent"
SECRET = "s3cr3t-fixture"

# 화면 호스트 HTML 은 **jar 안 서블릿**을 부른다 — 스냅샷엔 그 파일이 없다.
SCREEN_HTML = ('<html><head><meta charset="utf-8">'
               '<script src="_websquare_/javascriptLoader.wq?ts=1"></script>'
               '</head><body></body></html>\n')
CONFIG_JS_SRC = "var wq = {'img':'/cm/images/a.png', 'msg':'/lang/en.js'};\n"
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"bg-code01-fixture-pixels"

# Task 16 — 호스트 문서가 여는 화면. 질의로 오는 꼴은 doc root 기준 **절대경로**다
# (앱이 쓰는 표기 그대로 — `?w2xPath=/setting/auditLog.xml`).
HOST_SCREEN = "/setting/auditLog.xml"
SCREEN_XML_SRC = ('<?xml version="1.0" encoding="UTF-8"?>\n'
                  '<html xmlns:w2="http://www.inswave.com/websquare">'
                  '<body><w2:textbox id="t"/></body></html>\n')


def _host_url(sha, query="?w2xPath=%2Fsetting%2FauditLog.xml"):
    """호스트 문서 URL — 경로를 **글자로 못박는다**(상수로 만들면 깊이·이름을
    바꾸는 변이가 테스트 URL 까지 같이 바꿔 재는 게 없어진다)."""
    return f"/p/edge/{sha}/websquare/__preview_host__.html" + query


class Res(typing.NamedTuple):
    """(상태, 헤더, 본문 바이트). `helpers.LiveConsole.get` 과 같은 결의 반환값이다
    — 헤더까지 재야 해서 한 칸 더 있을 뿐, requests 흉내가 아니다."""
    status: int
    headers: dict
    body: bytes


class Client:
    """`http.client` 로 **경로를 손대지 않고** 보낸다.

    `urllib.request` 를 쓰면 안 되는 이유가 이 파일에 있다 — `..` 가 든 경로를
    클라이언트가 정규화해 버리면 서버는 트래버설을 구경도 못 하고, 그물은 아무것도
    안 재면서 초록이 된다. 연결은 요청마다 새로 연다(404 갈래가 연결을 닫는다).
    """

    def __init__(self, srv):
        self.host, self.port = srv.server_address[0], srv.server_address[1]

    def get(self, path):
        c = http.client.HTTPConnection(self.host, self.port, timeout=10)
        try:
            c.request("GET", path)
            r = c.getresponse()
            return Res(r.status, dict(r.getheaders()), r.read())
        finally:
            c.close()


@pytest.fixture
def snap(tmp_path, monkeypatch):
    """doc root **안팎**을 다 갖춘 진짜 스냅샷.

    밖에 두는 것: `config/SiteA/` — 실 저장소에서 고객사 접속정보가 사는 자리다
    (`application*.yml`·`env.sh` 11개가 `password:`/`secret:` 을 담는다, 실측).
    `.yml` 말고 `logback-spring-prod.xml` 도 함께 두는 이유는 **타입 표에 기대지
    않기 위해서**다 — `.yml` 은 `codeview.PREVIEW_TYPES` 에 없어 doc root 를 지워도
    타입 검사가 대신 404 를 내 그물이 거짓 초록이 된다. `.xml` 은 표 안이라
    doc root 만이 막는다.
    """
    path = tmp_path / "repo"
    path.mkdir()
    _g(path, "init", "-q", "-b", "main")
    _commit(path, "[#380] 미리보기 픽스처", **{
        f"{DOC}/websquare/app.js": "console.log('app');\n",
        f"{DOC}/index.html": "<h1>화면</h1>\n",
        f"{DOC}/cm/css/base.css": "body{margin:0}\n",
        # Task 14 — 화면 한 장이 실제로 부르는 자산의 최소 모형.
        f"{DOC}/websquare/config.js": CONFIG_JS_SRC,
        f"{DOC}/websquare/websquare.html": SCREEN_HTML,
        f"{DOC}/setting/auditLog.xml": SCREEN_XML_SRC,
        f"{DOC}/websquare/_websquare_/wbd_R1564_babel_main.js": "/* engine */\n",
        # 제외 확장자 — `.files` 엔 오르지만 스냅샷 트리엔 안 풀린다(git archive `:!*.png`).
        f"{DOC}/cm/images/bg_code01.png": PNG_BYTES,
        # **doc root 밖의 제외 확장자.** git 갈래가 봉쇄 앞으로 새면 이게 새어 나간다.
        "webapp-manager/src/main/resources/config/SiteA/topology.png":
            b"\x89PNG\r\n\x1a\n" + SECRET.encode(),
        "webapp-manager/src/main/resources/config/SiteA/application.yml":
            f"datasource:\n  password: {SECRET}\n",
        "webapp-manager/src/main/resources/config/SiteA/logback-spring-prod.xml":
            f"<configuration><property name='pw' value='{SECRET}'/></configuration>\n",
    })
    # 저장소가 루트 밖을 가리키는 심링크를 담고 있는 경우 — `git archive | tar` 가
    # 심링크를 그대로 풀고 `.files` 에도 올라온다. 즉 `.files` 멤버십 검사는
    # 이걸 통과시킨다. 막는 것은 realpath 하나뿐이다.
    os.symlink("/etc/passwd", str(path / DOC / "link.js"))
    sha = _commit(path, "[#380] 루트 밖 심링크")
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "path", str(path))
    return codecache.snapshot("edge", sha)


@pytest.fixture
def srv():
    """**포트 0** 으로 띄운다 — 진짜 8100 은 테스트가 건드리지 않는다."""
    s = preview.serve_in_thread(port=0, host="127.0.0.1")
    try:
        yield Client(s)
    finally:
        s.shutdown()
        s.server_close()


def test_csp_has_all_four_load_bearing_tokens():
    """넷 다 실측으로 근거가 있다 — 하나라도 빠지면 뚫린 것이 있다(spec B1)."""
    assert "sandbox allow-scripts allow-same-origin" in preview.CSP
    assert "default-src 'self'" in preview.CSP       # <img src=밖> GET 유출을 막는다
    assert "connect-src 'none'" in preview.CSP
    assert "allow-popups" not in preview.CSP
    assert "allow-top-navigation" not in preview.CSP


def test_console_response_never_has_allow_same_origin(snap):
    """콘솔(:8097)에는 절대 안 붙는다 — 붙으면 토큰 사슬이 열린다.

    `codeview.PREVIEW_CSP` 상수만 재면 헤더 전달 경로를 한 줄도 안 지난다 —
    라우트를 **지나가며** 잰다(`helpers.LiveConsole` docstring)."""
    codeview.get_snap("edge", snap.sha)
    with LiveConsole() as c:
        with urllib.request.urlopen(
                c.base + f"/code/edge/main/preview/{DOC}/index.html",
                timeout=10) as r:
            assert r.status == 200
            csp = dict(r.headers).get("Content-Security-Policy", "")
    assert "sandbox" in csp                      # 콘솔 미리보기는 늘 sandbox 다
    assert "allow-same-origin" not in csp
    assert "allow-same-origin" not in codeview.PREVIEW_CSP


def test_doc_root_confines_to_webcontent(snap, srv):
    """doc root 안은 열리고, 밖은 **어떤 꼴로도** 안 열린다.

    두 번째 URL(리포 루트 기준 전체 경로)이 이 그물의 심장이다 — doc root 를
    안 붙이면 그 경로가 그대로 실 파일에 닿아 크리덴셜이 200 으로 나간다."""
    for bad in (f"/p/edge/{snap.sha}/config/SiteA/application.yml",
                f"/p/edge/{snap.sha}/config/SiteA/logback-spring-prod.xml",
                f"/p/edge/{snap.sha}/webapp-manager/src/main/resources/"
                f"config/SiteA/application.yml",
                f"/p/edge/{snap.sha}/webapp-manager/src/main/resources/"
                f"config/SiteA/logback-spring-prod.xml"):
        r = srv.get(bad)
        assert SECRET.encode() not in r.body, f"크리덴셜 유출: {bad}"
        assert r.status == 404, f"{bad} → {r.status}"
    ok = srv.get(f"/p/edge/{snap.sha}/websquare/app.js")
    assert ok.status == 200
    assert b"console.log('app');" in ok.body


def test_doc_root_rejects_traversal(snap, srv):
    for p in (f"/p/edge/{snap.sha}/../../../etc/passwd",
              f"/p/edge/{snap.sha}/..%2f..%2fapplication.yml",
              f"/p/edge/{snap.sha}//etc/passwd",
              f"/p/edge/{snap.sha}/./websquare/app.js"):
        assert srv.get(p).status == 404, p


def test_traversal_is_404_not_500(snap, srv):
    """`codeview.norm_path` 는 **None 을 안 낸다 — 예외를 던진다**(codeview.py:541).

    그 예외를 안 잡으면 핸들러를 뚫고 나가 요청이 500(또는 응답 없는 연결 끊김)이
    되고, 경로 봉쇄 갈래는 설계대로 한 번도 안 돈다. "200 이 아니다" 로만 재는
    그물은 그 상태를 통과시키므로 **상태 코드를 동등 비교**한다."""
    r = srv.get(f"/p/edge/{snap.sha}/../../../etc/passwd")
    assert r.status == 404
    assert b"Traceback" not in r.body and b"root:" not in r.body


def test_symlink_out_of_root_rejected(snap, srv):
    """`.files` 검사는 이걸 통과시킨다(심링크도 ls-tree 에 오른다) — realpath 만이 막는다."""
    assert "%s/link.js" % DOC in snap.fileset          # 그물의 전제부터 잰다
    assert os.path.islink(os.path.join(snap.root, DOC, "link.js"))
    r = srv.get(f"/p/edge/{snap.sha}/link.js")
    assert r.status == 404
    assert b"root:" not in r.body


def test_sha_must_be_hex_and_full_40(snap, srv):
    """짧은 sha 는 **받지 않는다**. 스냅샷 디렉터리 이름이 40자 sha 라
    (`codecache.SHA40`) 7자로는 어차피 아무것도 못 찾는데, 받아 주면 받아들이는
    표면만 넓어진다."""
    assert preview.SHA_RE.pattern == r"^[0-9a-f]{40}$"
    assert srv.get(f"/p/edge/not-a-sha/websquare/app.js").status == 404
    assert srv.get(f"/p/edge/{snap.sha[:7]}/websquare/app.js").status == 404
    assert srv.get(f"/p/edge/{snap.sha.upper()}/websquare/app.js").status == 404


def test_unknown_repo_rejected(snap, srv):
    assert srv.get(f"/p/nope/{snap.sha}/websquare/app.js").status == 404


def test_unknown_snapshot_and_bare_paths_rejected(snap, srv):
    """없는 스냅샷·파일을 안 가리키는 요청은 전부 404 — 디렉터리도 안 연다."""
    assert srv.get("/p/edge/%s/websquare/app.js" % ("b" * 40)).status == 404
    assert srv.get(f"/p/edge/{snap.sha}/").status == 404
    assert srv.get(f"/p/edge/{snap.sha}").status == 404
    assert srv.get(f"/p/edge/{snap.sha}/websquare/").status == 404
    assert srv.get("/").status == 404
    assert srv.get(f"/q/edge/{snap.sha}/websquare/app.js").status == 404


def test_served_response_carries_the_hardened_headers(snap, srv):
    """헤더는 상수가 아니라 **응답**에 실려야 한다."""
    r = srv.get(f"/p/edge/{snap.sha}/websquare/app.js")
    assert r.status == 200
    assert r.headers["Content-Security-Policy"] == preview.CSP
    assert r.headers["Referrer-Policy"] == "no-referrer"
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["Content-Type"] == "text/javascript; charset=utf-8"
    assert r.headers["Content-Length"] == str(len(r.body))
    css = srv.get(f"/p/edge/{snap.sha}/cm/css/base.css")
    assert css.status == 200 and css.headers["Content-Type"] == "text/css; charset=utf-8"


def test_two_servers_one_process(snap, srv):
    """실측: 미리보기 221요청/21.25초 동안 부모 ping 64회 실패 0·중앙값 1ms.

    **기본 포트는 바인드해서 재지 않는다** — 시그니처 기본값과 상수로 잰다."""
    sig = inspect.signature(preview.serve_in_thread)
    assert sig.parameters["port"].default == config.PREVIEW_PORT
    assert config.PREVIEW_PORT == 8100
    assert config.PREVIEW_DOC_ROOT == DOC
    # 기본 5 는 얇다 — 화면 한 장이 112요청을 몰아친다(실측).
    assert preview.Server.request_queue_size == 64
    with LiveConsole() as c:
        assert srv.get(f"/p/edge/{snap.sha}/websquare/app.js").status == 200
        code, _body = c.get("/nope")      # 부모가 같은 프로세스에서 살아 있다
        assert code == 404
        assert srv.get(f"/p/edge/{snap.sha}/index.html").status == 200


def test_console_main_starts_the_second_server():
    """`main()` 을 **부르지 않고** 잰다 — 부르면 진짜 8097·8100 을 잡는다.

    글자 하나로는 실패 처리를 한 마디도 못 잰다(리뷰 I-8) — 그 몫은 아래 두
    그물이 진짜로 부딪혀 본다. 여기서는 배선만 본다."""
    src = open(os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "console.py"), encoding="utf-8").read()
    body = src.split("def main():")[1]
    assert "start_preview(ctx)" in body
    assert "tlsserve.context_for_bind(" in body      # 바인드 규칙(이슈 #1050) — 그 안이 load_context_or_exit
    assert "tlsserve.Server(" in body
    assert "import preview" in src


def test_console_survives_a_preview_that_cannot_bind(monkeypatch, capsys):
    """바인드 실패가 `main()` 밖으로 나가면 systemd `Restart=always`(RestartSec=5)
    가 콘솔 전체를 5초마다 되살리는 고리가 된다 — 이슈·머지 큐·달력·알림이
    미리보기 하나 때문에 같이 죽는다(리뷰 I-8).

    **조용히 삼키지도 않는다**: 저널에 한 줄 남아야 xml 단추가 왜 안 먹는지
    물었을 때 답할 자리가 생긴다. 포트는 한 번도 안 잡는다 — 스텁이 곧장 던진다."""
    import console

    def boom(*_a, **_k):
        raise OSError(98, "Address already in use")

    monkeypatch.setattr(console.preview, "serve_in_thread", boom)
    assert console.start_preview() is None          # 예외가 밖으로 안 나간다
    err = capsys.readouterr().err
    assert "preview" in err and "Address already in use" in err


def test_preview_thread_says_so_when_serve_forever_dies(capsys):
    """기동 실패는 저널에 남는데 **실행 중** 실패만 조용히 사라지면 비대칭이다 —
    데몬 스레드가 말없이 없어지면 미리보기만 죽은 상태를 프로세스 밖에서 못 본다.

    스레드를 띄우지 않고 감시 함수만 직접 부른다 — 스레드 안에서 죽으면 stderr
    를 잡을 자리가 테스트마다 갈린다."""
    class Dying:
        def serve_forever(self, poll_interval=None):
            raise OSError("gone")

    preview._serve_guard(Dying())                   # 예외가 밖으로 안 나간다
    err = capsys.readouterr().err
    assert "preview" in err and "serve_forever" in err and "gone" in err


# ── Task 14: 화면이 실제로 부르는 자산 ──────────────────────────────────
#
# 여기 그물은 **전부 1층(기계 계약)** 이다 — 합성 저장소 하나로 재현된다.
# 2층(실 저장소 성질: "번들이 4MB 를 넘는다")은 이 파일에서 못 잰다.
# `conftest._isolate_code_cache` 가 autouse 로 캐시를 `tmp_path` 로 돌리므로
# 어떤 테스트도 진짜 EdgeSquare 스냅샷에 닿지 않는다 — 그런 단언은 **늘 통과하는
# 껍데기**가 되고, 그건 그물이 없는 것보다 나쁘다. 크기는 우리 코드가 지키는
# 계약도 아니라(저장소의 성질이다) 아예 안 잰다. spec B2 의 4,947,479 B 는
# 설계 근거로만 남는다.


def test_config_runtime_is_three_substitutions():
    """`config.js`(추적) → `config_runtime.js`(gitignore). 앱 부팅과 같은 3치환."""
    src = "var x = {a:'/cm/z', b:'/lang/en.js'};"
    got = preview.config_runtime_from(src).decode()
    assert got.startswith("export default ")
    assert "{a:'../cm/z', b:'../lang/en.js'}" in got
    assert "var x =" not in got            # 첫 `{` 앞을 잘랐다


def test_config_runtime_is_synthesized_in_memory(snap, srv):
    """`config_runtime.js` 는 **git 에도 스냅샷에도 없다** — 만들어 낸다.

    전제부터 잰다(없다는 것을 안 재면, 있는 파일을 그냥 낸 것과 구별이 안 된다).
    그리고 만든 것을 **스냅샷에 쓰지 않는다** — `git archive` 산출물이라 오염되면
    그 sha 의 트리가 더는 그 sha 가 아니다."""
    rel = f"{DOC}/websquare/_websquare_/config_runtime.js"
    assert rel not in snap.fileset
    assert not os.path.exists(os.path.join(snap.root, rel))
    r = srv.get(f"/p/edge/{snap.sha}/websquare/_websquare_/config_runtime.js")
    assert r.status == 200
    assert r.headers["Content-Type"] == "text/javascript; charset=utf-8"
    assert r.body.startswith(b"export default ")
    assert b"'../cm/images/a.png'" in r.body      # `/cm/` → `../cm/`
    assert b"'../lang/en.js'" in r.body           # `/lang/` → `../lang/`
    assert b"var wq =" not in r.body
    assert not os.path.exists(os.path.join(snap.root, rel))


def test_excluded_extensions_come_from_git(snap, srv):
    """스냅샷은 png·woff 를 통째로 뺀다(`CODE_SNAPSHOT_EXCLUDE`) — `.files` 엔 있다.

    전제 둘을 먼저 잰다: `.files` 안이고 디스크엔 없다. 안 재면 그냥 파일을 연
    갈래와 구별이 안 된다."""
    rel = f"{DOC}/cm/images/bg_code01.png"
    assert rel in snap.fileset
    assert not os.path.exists(os.path.join(snap.root, rel))
    r = srv.get(f"/p/edge/{snap.sha}/cm/images/bg_code01.png")
    assert r.status == 200
    assert r.headers["Content-Type"] == "image/png"
    assert r.body == PNG_BYTES
    assert r.headers["Content-Security-Policy"] == preview.CSP


def test_git_fallback_stays_inside_the_confinement(snap, srv):
    """**git 갈래가 봉쇄를 되열면 안 된다.** 이 태스크가 Task 13 을 되돌릴 수 있는
    가장 뻔한 길이 이것이다 — 파일시스템 대신 git 에서 꺼낸다는 이유로 doc root·
    정규화·`.files` 검사를 건너뛰면, 제외 확장자인 크리덴셜급 파일이 그대로 나간다.

    `.png` 를 쓰는 이유: 타입 표 안이라(`IMAGE_TYPES`) 표가 대신 막아 주지 않고,
    제외 확장자라 **git 갈래만이 낼 수 있는** 파일이다."""
    leak = "webapp-manager/src/main/resources/config/SiteA/topology.png"
    assert leak in snap.fileset                                # git 엔 있고
    assert not os.path.exists(os.path.join(snap.root, leak))   # 디스크엔 없다
    for bad in (f"/p/edge/{snap.sha}/{leak}",
                f"/p/edge/{snap.sha}/config/SiteA/topology.png",
                f"/p/edge/{snap.sha}/../{leak}",
                f"/p/edge/{snap.sha}/..%2f..%2f..%2f..%2f{leak}",
                f"/p/edge/{snap.sha}/./cm/images/bg_code01.png"):
        r = srv.get(bad)
        assert SECRET.encode() not in r.body, f"크리덴셜 유출: {bad}"
        assert r.status == 404, f"{bad} → {r.status}"


# ── Task 16 고침: 호스트 문서는 **지어 낸다** ─────────────────
#
# 단추가 처음 가리킨 `websquare/websquare.html` 은 화면 호스트가 아니라
# **앱 셸**이다(실측 2026-09-07): `<body>` 가 비어 있고
# `../../api/site/brand/bootstrap.js` 라는 백엔드 API 를 동기로 부른다 —
# 미리보기 서버엔 그 API 가 없고 `connect-src 'none'` 이 XHR 도 닫는다. 게다가
# 그 파일은 `w2xPath` 를 읽지도 않는다 — 읽는 것은 `websquare/devicePreview.html`
# 이고, 그마저 `/websquare/websquare.html?w2xPath=…` 로 같은 셸에 iframe 을 다시 건다.
#
# 두 오리진 실측(`evidence/2026-09-07-code-preview-origin`)에서 화면이 실제로
# 그려진 구성은 **하네스가 스스로 지어 낸 문서** 하나뿐이었다. 그래서 여기서도
# 짓는다 — `config_runtime` 과 같은 계약으로 메모리에서 만들고 스냅샷엔 안 쓴다.


def test_host_page_is_synthesized_never_read_from_the_snapshot(snap, srv):
    """호스트 문서는 저장소에 **없다** — 전제부터 잰다(있는 파일을 그냥 낸 것과
    구별이 안 된다). 그리고 만든 것을 **스냅샷에 쓰지 않는다** — `git archive`
    산출물이라 오염되면 그 sha 의 트리가 더는 그 sha 가 아니다."""
    rel = f"{DOC}/websquare/__preview_host__.html"
    assert rel not in snap.fileset
    assert not os.path.exists(os.path.join(snap.root, rel))
    r = srv.get(_host_url(snap.sha))
    assert r.status == 200
    assert r.headers["Content-Type"] == "text/html; charset=utf-8"
    assert r.headers["Content-Length"] == str(len(r.body))
    assert r.headers["Content-Security-Policy"] == preview.CSP
    assert not os.path.exists(os.path.join(snap.root, rel))
    # 깊이가 계약의 일부다 — 설정 3치환(`../cm/`·`../lang/`)이 `websquare/` 깊이를
    # 요구한다. 아무 데서나 나오면 그 치환이 가리키는 자리가 틀어진다.
    assert srv.get(f"/p/edge/{snap.sha}/__preview_host__.html"
                   "?w2xPath=%2Fsetting%2FauditLog.xml").status == 404


def test_host_page_inlines_the_config_so_the_engine_never_fetches_it(snap, srv):
    """설정은 문서 안에 박힌다 — `connect-src 'none'` 이라 가지러 나갈 수가 없다."""
    body = srv.get(_host_url(snap.sha)).body.decode("utf-8")
    assert "window.__WSQ_CFG = {" in body
    assert "'../cm/images/a.png'" in body       # 3치환을 지난 본문이다
    assert "'../lang/en.js'" in body
    assert "export default" not in body         # 모듈 껍데기는 벗겨서 박는다
    assert "var wq =" not in body               # 첫 `{` 앞을 잘랐다


def test_host_page_loads_the_static_babel_bundle_and_the_app(snap, srv):
    """`javascriptLoader.wq` 는 jar 안 서블릿이라 어느 ref 에도 파일이 없다 —
    호스트 문서는 추적 파일 번들을 **직접** 부르고, 그 뒤에 앱을 싣는다."""
    body = srv.get(_host_url(snap.sha)).body.decode("utf-8")
    assert "_websquare_/wbd_R1564_babel_main.js" in body
    assert "/websquare/app.js" in body
    assert "javascriptLoader.wq" not in body
    assert body.index("wbd_R1564_babel_main") < body.index("/websquare/app.js")
    assert srv.get(f"/p/edge/{snap.sha}/websquare/_websquare_/"
                   "javascriptLoader.wq").status == 404
    assert srv.get(f"/p/edge/{snap.sha}/websquare/_websquare_/"
                   "wbd_R1564_babel_main.js").status == 200


def test_host_page_never_calls_the_backend_api(snap, srv):
    """앱 셸이 이 자리에 못 쓰이는 이유 그 자체를 잰다 — 이 문서는 백엔드를 안 부른다."""
    r = srv.get(_host_url(snap.sha))
    assert r.status == 200          # 404 본문은 비어 있어 아래가 거저 통과한다
    body = r.body.decode("utf-8")
    for bad in ("bootstrap.js", "/api/site/", "global.js", "@releaseMode@"):
        assert bad not in body, bad


def test_host_page_carries_the_screen_from_the_query(snap, srv):
    """열 화면은 `w2xPath` 질의 하나다 — 서버가 검증해서 문서에 적는다.

    없거나 규칙 밖이면 **접는다**(404). 빈 화면을 조용히 내면 "눌렀는데 안 그려졌다"
    가 엔진 탓인지 경로 탓인지 구별되지 않고, 되비추는 값의 꼴도 자유로워진다."""
    r = srv.get(_host_url(snap.sha))
    assert r.status == 200
    assert '"/setting/auditLog.xml"' in r.body.decode("utf-8")
    for bad in ("", "?w2xPath=", "?x=1",
                "?w2xPath=setting%2FauditLog.xml",        # 약속된 꼴이 아니다
                "?w2xPath=%2F%2Fsetting%2FauditLog.xml",  # 한 파일에 URL 이 여럿 생긴다
                "?w2xPath=%2Fsetting%2Fnosuch.xml",       # 그 ref 에 없다
                "?w2xPath=%2Fwebsquare%2Fapp.js",         # 화면이 아니다
                "?w2xPath=%2F..%2F..%2Fconfig%2FKBBank%2Fapplication.yml",
                "?w2xPath=%2Fwebapp-manager%2Fsrc%2Fmain%2Fresources%2F"
                "config%2FKBBank%2Flogback-spring-prod.xml"):
        r = srv.get(f"/p/edge/{snap.sha}/websquare/__preview_host__.html" + bad)
        assert r.status == 404, f"{bad} → {r.status}"
        assert SECRET.encode() not in r.body, bad


def test_host_page_context_paths_come_from_this_servers_prefix(snap, srv):
    """CTX·API 는 **이 서버의 접두사**에서 나온다 — 하네스 값이 박히면 안 된다.

    박히면 저장소·sha 가 바뀌어도 같은 자리를 가리켜 화면이 조용히 안 뜨거나
    딱 한 ref 에서만 뜨는 문서가 된다."""
    body = srv.get(_host_url(snap.sha)).body.decode("utf-8")
    assert f'"/p/edge/{snap.sha}"' in body
    assert "/preview/esq/" not in body
    assert "http://" not in body and "//127.0.0.1" not in body


def test_host_page_config_path_points_at_something_this_server_serves(snap, srv):
    """`WebSquare.configPath` 가 가리키는 자리가 **비어 있으면 안 된다**.

    설정은 인라인이라 엔진이 그 주소를 가지러 가지는 않지만, 번들은 그 값을
    `?w2Config=` 로 다른 URL 에 붙여 쓴다 — 앱 자신이 박는 주소와 같은 꼴이어야
    한다(실측: `websquare/global.js:291`). 그러니 서버도 같은 자리에 내야 한다."""
    body = srv.get(_host_url(snap.sha)).body.decode("utf-8")
    assert 'WebSquare.configPath = API + "/websquare/_websquare_/config_runtime.js"' in body
    r = srv.get(f"/p/edge/{snap.sha}/websquare/_websquare_/config_runtime.js")
    assert r.status == 200
    assert r.body.startswith(b"export default ")


def test_host_page_carries_no_security_probe(snap, srv):
    """하네스의 프로브는 격리를 **재려고** 만든 것이다 — 실려 나갈 자리가 아니다.

    아래 `not in` 목록만으로는 그물이 아니다(리뷰 I-7): 그 글자들은 이 코드에
    한 번도 없었으므로 문서를 통째로 비워도 초록이다. 그래서 **하네스에서 옮겨
    온 쪽**을 먼저 세어, 옮길 것은 옮겼고 안 옮길 것만 빠졌음을 잰다."""
    r = srv.get(_host_url(snap.sha))
    assert r.status == 200          # 404 본문은 비어 있어 아래가 거저 통과한다
    body = r.body.decode("utf-8")
    # 옮겨 온 쪽 — 하네스가 실제로 화면을 그린 그 구성 그대로다
    for kept in ("sessionStorage", "window.__WSQ_CFG", "WebSquareExternal",
                 "suffixEnable", preview.ENGINE_BUNDLE, "WebSquare.BootLoader",
                 preview.APP_JS):
        assert kept in body, kept
    # 안 옮긴 쪽 — 프로브는 격리를 재던 도구다
    for bad in ("__secProbe", "__PARENT_ORIGIN", "HIJACKED",
                "top.location", "window.open", "postMessage", "api-secret"):
        assert bad not in body, bad


def test_host_page_folds_in_what_the_shim_used_to_do(snap, srv):
    """shim 이 하던 둘이 문서 안으로 접혀 들어왔다.

    ① `allow-same-origin` 이 빠지는 날 엔진은 `sessionStorage` 에서 죽는다 — 그
    자리를 문서가 스스로 받는다. ② `@cache` 는 매 로드 바뀌는 `?postfix=<ms>` 를
    없앤다(실측 334요청 중 284건) — 열 때마다 다시 나가는 약 14MB 가 이 한 줄에 달렸다."""
    body = srv.get(_host_url(snap.sha)).body.decode("utf-8")
    assert "sessionStorage" in body and "localStorage" in body
    assert "suffixEnable" in body and "false" in body
    assert '"@cache"' in body or "'@cache'" in body
    assert "nocache" not in body
    assert f"V{preview.HOST_VERSION}" in body   # 내 수정이 반영됐나를 눈으로 본다


def test_repo_html_is_served_byte_for_byte(snap, srv):
    """저장소 HTML 은 **한 바이트도 안 고친다** — 미리보기는 소스를 보여 주는
    자리이기도 하다. 엔진 자리를 몰래 갈아 끼우면 "본 것이 저장소에 있는 것" 이
    깨지고, 그렇게 고쳐 봐야 앱 셸은 백엔드가 없어 어차피 안 뜬다."""
    shell = srv.get(f"/p/edge/{snap.sha}/websquare/websquare.html")
    assert shell.status == 200
    assert shell.body == SCREEN_HTML.encode("utf-8")
    assert b"javascriptLoader.wq" in shell.body      # 서블릿 자리를 안 갈았다
    assert b"__preview_shim__" not in shell.body     # shim 도 안 끼웠다
    plain = srv.get(f"/p/edge/{snap.sha}/index.html")
    assert plain.status == 200
    assert plain.body == "<h1>화면</h1>\n".encode("utf-8")


def test_only_one_mechanism_claims_to_boot_the_engine(snap, srv):
    """Task 14 의 shim·HTML 재작성은 **접었다** — 부팅을 주장하는 자리는 하나다.

    shim 이 하던 둘(`suffixEnable`·`@cache`)은 호스트 문서 안으로 접혔고, 서블릿
    재작성은 애초에 단추가 가리키던 문서에 한 번도 안 걸렸다 — 앱 셸은
    `javascriptLoader.wq` 를 부르지 않는다(실측 2026-09-07). 둘을 나란히 두면
    누가 엔진을 띄우는지가 두 자리로 갈려 한쪽만 고쳐진다.

    "하나" 는 **0 이 아니라 1** 이다(리뷰 I-7) — 옛 이름의 부재만 재면 부팅
    문서를 통째로 비워도 초록이라 그물이 아니다. 그러니 먼저 그 하나가 있고
    순서가 맞는지 세고, 그 다음에 저장소 HTML 이 안 고쳐졌음을 잰다."""
    body = srv.get(_host_url(snap.sha)).body.decode("utf-8")
    # ① 부팅을 주장하는 자리가 **있다** — 순서(shim → 설정 → 번들 → 패치 → 앱)가 계약이다
    order = ["sessionStorage", "window.__WSQ_CFG", "suffixEnable",
             preview.ENGINE_BUNDLE, "WebSquare.BootLoader", preview.APP_JS]
    for x in order:
        assert x in body, x                                  # 그 자리가 **있다**
    at = [body.index(x) for x in order]
    assert at == sorted(at), list(zip(order, at))
    assert body.count("WebSquare.BootLoader") == 1           # 패치는 한 자리다
    # ② 다른 자리는 **없다** — 저장소 HTML 은 한 바이트도 안 고쳐 나간다
    shell = srv.get(f"/p/edge/{snap.sha}/websquare/websquare.html")
    assert shell.status == 200 and shell.body == SCREEN_HTML.encode("utf-8")
    assert b"suffixEnable" not in shell.body and b"BootLoader" not in shell.body
    # ③ 접은 기제의 이름은 안 되살아났다 — **가드다**(이 이름들은 지금 코드에 0건이라
    #    커버리지가 아니라 후속 부활을 막는 표식이다)
    for gone in ("shim_js", "rewrite_engine_html", "_shim_src",
                 "SHIM_PATH", "SHIM_VERSION", "ENGINE_SERVLET"):
        assert not hasattr(preview, gone), gone


def test_button_targets_the_document_the_server_synthesizes():
    """단추와 서버가 **같은 문서**를 말해야 한다 — 갈리면 눌러서 404 다.

    `codeview` 는 `preview` 를 import 못 한다(순환이다) — 두 상수가 따로 사는
    구조라, 일치를 재는 자리는 둘을 다 import 하는 이 파일뿐이다."""
    assert codeview.PREVIEW_HOST_PAGE == preview.HOST_PAGE
    assert codeview.PREVIEW_SCREEN_PARAM == preview.SCREEN_PARAM
    assert preview.HOST_PAGE == "websquare/__preview_host__.html"
    assert codeview.PREVIEW_HOST_PAGE != "websquare/websquare.html"


# ── Task 15: wpack 은 늘 재생성한다 ─────────────────────────────────────
#
# 커밋본(`_wpack_/…js`)을 믿지 않는다. 628쌍 중 15개가 stale 이고, 헤더의 sha 는
# **정규화된 형태**의 것이라 신선도 판정에 못 쓴다(14/14 표본이 원본 sha 와 불일치).
# `.gitattributes` 의 `merge=ours` 때문에 머지 뒤 stale 이 오히려 정상 상태다.
#
# 픽스처 변환기는 실 변환기의 **CLI 계약만** 흉내 낸다(1층). 실 변환기를 복사해
# 오면 그 순간 이 파일이 `~/git/EdgeSquare` 의 존재에 매인다 — 이 파일의 Task 14
# 주석이 말하는 "2층은 여기서 안 잰다" 와 같은 이유다.

CONVERTER_PATH = "tools/wpack/xml2wpack_fallback.py"
SCREEN_REL = "setting/auditLog.xml"
SCREEN_XML = ('<?xml version="1.0" encoding="UTF-8"?>\n'
              '<html xmlns:w2="http://www.inswave.com/websquare">'
              '<body><w2:textbox id="t1"/></body></html>\n')
# 커밋본은 **낡았다**. 이 글자가 응답에 보이면 stale 을 진짜 화면인 척 낸 것이다.
STALE_WPACK = "/*amd /setting/auditLog.xml 1 dead */\ndefine({stale:1})\n"
CONV_STDERR = "expat: 파싱 실패 /home/누군가/절대경로.xml line 5249"

# 실 변환기와 같은 계약: argv[1]=원본, argv[2]=amd 경로, stdout 에 모듈 전문.
# 헤더의 크기·sha 는 **원본 바이트**의 것이라, 어느 파일을 변환했는지가 출력에 남는다.
CONV_OK = '''#!/usr/bin/env python3
import hashlib, sys
raw = open(sys.argv[1], "rb").read()
sys.stdout.write("/*amd %s %d %s */\\ndefine({regen:1})"
                 % (sys.argv[2], len(raw), hashlib.sha256(raw).hexdigest()))
'''
# 실측(2026-09-07): 실 저장소의 `inquiry/retrieve_index.xml` 은 실 변환기에서
# `ExpatError: mismatched tag` 로 **rc 1 + stderr 트레이스백**이 난다 — 절대경로가
# 그 안에 그대로 실린다. 즉 이 갈래는 가정이 아니라 지금 있는 상태다.
CONV_FAIL = f'''#!/usr/bin/env python3
import sys
sys.stderr.write({CONV_STDERR!r} + "\\n")
sys.exit(1)
'''


def _wpack_repo(tmp_path, monkeypatch, name, conv):
    """화면 한 장 + **stale 커밋본** + (선택) 변환기를 담은 스냅샷.

    doc root 밖에 크리덴셜을 하나 둔다 — wpack 갈래가 봉쇄를 되열면 그게 새어
    나간다(`test_git_fallback_stays_inside_the_confinement` 와 같은 논거)."""
    path = tmp_path / name
    path.mkdir()
    _g(path, "init", "-q", "-b", "main")
    files = {
        f"{DOC}/{SCREEN_REL}": SCREEN_XML,
        f"{DOC}/_wpack_/setting/auditLog.js": STALE_WPACK,
        "webapp-manager/src/main/resources/config/SiteA/secret.xml":
            f"<c><p v='{SECRET}'/></c>\n",
    }
    if conv is not None:
        files[CONVERTER_PATH] = conv
    _commit(path, "[#380] wpack 픽스처", **files)
    # 루트 밖을 가리키는 심링크 — `.files` 멤버십은 이걸 통과시킨다(ls-tree 에
    # 오른다). 변환기에 **경로를 넘기는** 갈래라 realpath 봉쇄가 없으면 그
    # 서브프로세스가 밖의 파일을 열어 내용을 헤더 해시로 실어 나른다.
    os.symlink("/etc/passwd", str(path / DOC / "setting" / "out.xml"))
    sha = _commit(path, "[#380] 루트 밖 심링크")
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "path", str(path))
    return codecache.snapshot("edge", sha)


@pytest.fixture
def wsnap(tmp_path, monkeypatch):
    return _wpack_repo(tmp_path, monkeypatch, "wrepo", CONV_OK)


@pytest.fixture
def wsnap_noconv(tmp_path, monkeypatch):
    """변환기가 그 ref 에 **없는** 스냅샷 — 커밋본으로 안 떨어지는지 재는 자리."""
    return _wpack_repo(tmp_path, monkeypatch, "wrepo-noconv", None)


@pytest.fixture
def wsnap_badconv(tmp_path, monkeypatch):
    return _wpack_repo(tmp_path, monkeypatch, "wrepo-badconv", CONV_FAIL)


def _amd_header(xml_text):
    raw = xml_text.encode("utf-8")
    return "/*amd /%s %d %s */" % (SCREEN_REL, len(raw),
                                   hashlib.sha256(raw).hexdigest())


def _tree(root):
    out = set()
    for base, dirs, names in os.walk(root):
        for n in names:
            out.add(os.path.relpath(os.path.join(base, n), root))
    return out


def test_wpack_regenerated_from_xml_at_ref(wsnap):
    """커밋본은 약 2% 가 stale 이고 헤더 해시로는 신선도를 못 잰다(14/14 표본
    불일치) — 그래서 늘 재생성한다. 커밋본이 있어도 읽지 않는다."""
    out = preview.wpack_module(wsnap, SCREEN_REL)
    assert out.startswith(b"/*amd")
    assert b"define(" in out
    # **그 ref 의 그 xml** 에서 나왔다 — 헤더의 크기·sha 가 원본의 것이다.
    assert out.startswith(_amd_header(SCREEN_XML).encode())
    assert b"stale" not in out


def test_wpack_cached_outside_snapshot(wsnap):
    """생성물은 스냅샷 밖에 둔다 — `git archive` 산출물이 오염되면 그 sha 의
    트리가 더는 그 sha 가 아니다(shim·config_runtime 과 같은 계약)."""
    before = _tree(wsnap.root)
    preview.wpack_module(wsnap, SCREEN_REL)
    cached = os.path.join(config.CODE_PREVIEW_ROOT, "edge", wsnap.sha,
                          "setting/auditLog.js")
    assert os.path.isfile(cached)
    assert open(cached, "rb").read().startswith(b"/*amd")
    # 스냅샷 트리는 파일 하나도 늘지 않았다(커밋본도 그대로다).
    assert _tree(wsnap.root) == before
    assert not os.path.exists(os.path.join(wsnap.root, "_wpack_"))
    assert open(os.path.join(wsnap.root, DOC, "_wpack_", "setting",
                             "auditLog.js")).read() == STALE_WPACK
    # 캐시 자리가 스냅샷 안이면 위 단언들이 전부 헛돈다 — 자리부터 잰다.
    assert not os.path.realpath(config.CODE_PREVIEW_ROOT).startswith(
        os.path.realpath(config.CODE_CACHE_ROOT) + os.sep)


def test_wpack_second_call_uses_cache(wsnap, monkeypatch):
    """화면 한 장이 112요청을 몰아친다 — 매 요청 서브프로세스를 띄우면 안 된다."""
    first = preview.wpack_module(wsnap, SCREEN_REL)
    monkeypatch.setattr(preview, "_run_converter",
                        lambda *a: pytest.fail("캐시가 있는데 다시 변환했다"))
    assert preview.wpack_module(wsnap, SCREEN_REL) == first


def test_wpack_served_instead_of_the_committed_file(wsnap, srv):
    """`_wpack_/…js` 요청은 **커밋본이 아니라** 재생성본이 나간다."""
    committed = open(os.path.join(wsnap.root, DOC, "_wpack_", "setting",
                                  "auditLog.js"), "rb").read()
    assert b"stale" in committed                     # 전제: 커밋본은 낡았다
    r = srv.get(f"/p/edge/{wsnap.sha}/_wpack_/setting/auditLog.js")
    assert r.status == 200
    assert r.headers["Content-Type"] == "text/javascript; charset=utf-8"
    assert r.headers["Content-Security-Policy"] == preview.CSP
    assert r.body != committed and b"stale" not in r.body
    assert r.body.startswith(_amd_header(SCREEN_XML).encode())


def test_wpack_missing_converter_is_404_not_the_committed_file(wsnap_noconv, srv):
    """변환기가 그 ref 에 없으면 **접는다** — 커밋본으로 조용히 안 떨어진다.

    stale 을 진짜 화면인 척 보이는 것이 이 태스크가 막으려는 실패 그 자체다."""
    assert CONVERTER_PATH not in wsnap_noconv.fileset          # 전제 둘을 먼저 잰다
    assert f"{DOC}/_wpack_/setting/auditLog.js" in wsnap_noconv.fileset
    with pytest.raises((codeview.NotFound, preview._NotFound)):
        preview.wpack_module(wsnap_noconv, SCREEN_REL)
    r = srv.get(f"/p/edge/{wsnap_noconv.sha}/_wpack_/setting/auditLog.js")
    assert r.status == 404
    assert b"stale" not in r.body and b"define(" not in r.body


def test_wpack_converter_failure_is_404_and_stderr_never_reaches_client(
        wsnap_badconv, srv):
    """rc≠0 은 404 다. **stderr 는 한 글자도 안 나간다** — 실 변환기의 트레이스백엔
    절대경로가 실린다(실측: `inquiry/retrieve_index.xml` 이 지금도 그렇다)."""
    with pytest.raises((codeview.NotFound, preview._NotFound)):
        preview.wpack_module(wsnap_badconv, SCREEN_REL)
    r = srv.get(f"/p/edge/{wsnap_badconv.sha}/_wpack_/setting/auditLog.js")
    assert r.status == 404
    assert CONV_STDERR.encode() not in r.body
    assert b"stale" not in r.body
    # 실패는 캐시하지 않는다 — 빈 파일이 남으면 그 sha 는 영영 빈 화면이 된다.
    assert not os.path.exists(os.path.join(config.CODE_PREVIEW_ROOT, "edge",
                                           wsnap_badconv.sha, "setting/auditLog.js"))


def test_wpack_converter_timeout_is_404(wsnap, monkeypatch, srv):
    """멈춘 변환기가 핸들러 스레드를 영영 물고 있으면 안 된다 — 상한이 있다."""
    assert preview.CONVERT_TIMEOUT_SEC <= 30

    def _hang(argv, **kw):
        raise preview.subprocess.TimeoutExpired(argv, kw.get("timeout", 0))
    monkeypatch.setattr(preview.subprocess, "run", _hang)
    with pytest.raises((codeview.NotFound, preview._NotFound)):
        preview.wpack_module(wsnap, SCREEN_REL)
    assert srv.get(f"/p/edge/{wsnap.sha}/_wpack_/setting/auditLog.js").status == 404


def test_wpack_screen_outside_doc_root_cannot_be_converted_or_served(wsnap, srv):
    """봉쇄는 wpack 갈래에도 **그대로** 선다.

    Task 13~14 를 되돌리는 가장 뻔한 길이 새 갈래다 — 변환기에 넘기는 경로가
    검증을 안 지나면 그 서브프로세스가 doc root 밖 파일을 열어 준다."""
    for bad in ("../../config/SiteA/secret.xml",
                "/etc/passwd",
                "setting/../../../../etc/passwd",
                "setting/out.xml"):          # 루트 밖을 가리키는 심링크
        with pytest.raises((codeview.NotFound, preview._NotFound)):
            preview.wpack_module(wsnap, bad)
    for bad in (f"/p/edge/{wsnap.sha}/_wpack_/../../config/SiteA/secret.js",
                f"/p/edge/{wsnap.sha}/_wpack_/..%2f..%2fconfig/SiteA/secret.js",
                f"/p/edge/{wsnap.sha}/_wpack_/setting/out.js",
                f"/p/edge/{wsnap.sha}/_wpack_/setting/nosuch.js"):
        r = srv.get(bad)
        assert r.status == 404, f"{bad} → {r.status}"
        assert SECRET.encode() not in r.body
        assert b"root:" not in r.body


def test_wpack_converter_is_run_as_subprocess_never_imported(wsnap, monkeypatch):
    """**저장소 코드를 이 프로세스 안에서 실행하지 않는다.**

    변환기는 임의 ref 의 코드고 콘솔은 머지 큐·이슈까지 함께 지는 장수
    프로세스다. 게다가 `sys.modules` 는 파일 경로가 아니라 **모듈 이름**으로
    잡혀, import 하면 두 ref 가 조용히 먼저 실린 하나를 같이 쓴다."""
    seen = {}
    real = preview.subprocess.run

    def spy(argv, **kw):
        seen["argv"] = list(argv)
        seen["kw"] = kw
        return real(argv, **kw)
    monkeypatch.setattr(preview.subprocess, "run", spy)
    preview.wpack_module(wsnap, SCREEN_REL)
    assert seen["argv"][0] == sys.executable
    assert seen["argv"][1] == os.path.join(wsnap.root, CONVERTER_PATH)
    assert seen["argv"][2] == os.path.join(wsnap.root, DOC, SCREEN_REL)
    assert seen["argv"][3] == "/" + SCREEN_REL          # 커밋본과 같은 amd 표기
    assert seen["kw"]["capture_output"] is True         # stderr 를 밖으로 안 흘린다
    assert seen["kw"]["timeout"] == preview.CONVERT_TIMEOUT_SEC
    assert "xml2wpack_fallback" not in sys.modules


def test_preview_serves_tls_and_sends_plain_to_https(snap, tls_pki):
    """미리보기(:8100)도 관제소와 같은 컨텍스트로 TLS 를 낸다 — 관제소가 https 가
    되면 `ui.SCREENPREV_JS` 가 `location.protocol` 을 따라 https 로 두드린다.
    옛 평문 링크는 같은 포트에서 308 로 온다(목적지는 바인드 주소)."""
    ctx = tlsserve.make_context(tls_pki["cert"], tls_pki["key"])
    s = preview.serve_in_thread(port=0, host="127.0.0.1", ssl_ctx=ctx)
    try:
        port = s.server_address[1]
        path = f"/p/edge/{snap.sha}/websquare/app.js"
        cctx = ssl.create_default_context(cafile=tls_pki["ca"])
        with urllib.request.urlopen(f"https://127.0.0.1:{port}{path}",
                                    timeout=10, context=cctx) as r:
            assert r.status == 200
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        c.request("GET", path)
        r = c.getresponse()
        assert r.status == 308
        assert r.getheader("Location") == f"https://127.0.0.1:{port}{path}"
        c.close()
    finally:
        s.shutdown()
        s.server_close()
