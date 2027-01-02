"""테스트 전역 안전장치.

`tracker.DB_PATH` 를 항상 임시 파일로 돌린다. 개별 테스트가 monkeypatch 를
잊어도 라이브 `~/.watchdog/tracker.db` 에 붙지 않는다 — 렌더 함수가 DB 를 여는
경로가 늘어나면(meetings.render_detail_page 가 액션 카드를 통해 그렇게 됐다)
무관해 보이던 기존 테스트가 조용히 실 데이터를 건드린다(리뷰 Minor).
"""
import atexit
import gc
import importlib.util
import inspect
import os
import pathlib
import shutil
import socketserver
import subprocess
import sys
import tempfile
import uuid

import pytest

# 상태 뿌리 격리(이슈 #20204) — 시험은 늘 HOME 기준 기본 뿌리로 돈다. 이름 있는 벌의 머지 워커가 물려준
# `WATCHDOG_HOME` 이 남으면 시험이 그 벌의 운영 뿌리(토큰·DB·site.toml)를 읽고 쓴다. 관제소 모듈 import 보다 먼저 지운다.
os.environ.pop("WATCHDOG_HOME", None)
# 시험 안의 표본 스레드가 PC 의 최대 속도를 보내지 않게 한다 — 이 머신의 값 파일과 진짜 PC 에 닿는다(이슈 #20768). 보내기를 재는 시험만 지운다.
os.environ["WATCHDOG_NET_MAX"] = "off"
# 머지 워커를 부르는 시험이 이 머신의 진짜 세션 프로세스를 낮은 칸으로 옮기지 않게 한다(`gateroom.OFF_ENV`, 이슈 #20816)
os.environ["WATCHDOG_GATE_ROOM"] = "0"
# 콘솔 주소·토큰 자리 격리(이슈 #20296) — `config` 는 import 때 이 env 로 콘솔 주소(`OPS_SVC_BASE` — `WATCHDOG_OPS`, 없으면
# 바인드 호스트·포트와 인증서 유무로 짓는다)와 토큰 파일 자리를 정한다. 사본 콘솔을 가리키려 셸에 준 값이 시험 속 콘솔이
# 되어 평문 기본 주소를 전제한 시험이 거짓으로 진다. 같은 자리에서 지우고, 값이 필요한 시험은 제 몸에서 monkeypatch 로 준다.
# `WATCHDOG_TOKEN`·`WATCHDOG_TLS_KEY`·`WATCHDOG_TTYD_BASE` 는 줘도 시험이 안 흔들려(12-11 실측) 두었다.
for _name in ("WATCHDOG_OPS", "WATCHDOG_LINK", "OPS_SVC_HOST", "OPS_SVC_PORT", "WATCHDOG_TLS_CERT", "WATCHDOG_TOKEN_FILE"):
    os.environ.pop(_name, None)

# 말과 글꼴 격리(이슈 #20547) — 한국어 로케일에서는 git 안내가 번역돼 나오고, 사람이 `~/.config/fontconfig` 로 기본 글꼴을 바꾼 PC 에서는
# 브라우저 시험의 글자 폭이 달라진다. 일을 받는 노트북에서 코드와 무관하게 졌다(12-18 실측). 글꼴 설정이 있는 머신만 빈 설정 자리로 돌린다.
os.environ["LC_ALL"] = "C.UTF-8"
if os.path.exists(os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "fontconfig")):
    _xdg = tempfile.mkdtemp(prefix="watchdog-test-xdg-")
    os.environ["XDG_CONFIG_HOME"] = _xdg
    atexit.register(shutil.rmtree, _xdg, ignore_errors=True)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
# 진짜 systemd 유닛 막이(이슈 #20710) — 관제소 모듈 import 보다 먼저 세운다. import 도중의 발사도 막는다.
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "tests"))
import unitguard  # noqa: E402

unitguard.install()
# 시험이 띄운 파이썬들이 컴파일 결과를 나눠 쓴다(이슈 #20816, `tests/pycshare/sitecustomize.py`). 이 프로세스에는 이미 늦어 시험 파일의 몫만
# 같은 자리를 쓴다(`tests/rewriteshare.py`) — xdist 워커마다, 게이트의 새 워크트리마다 시험 파일 1,500여 개의 단언을 다시 고쳐 쓰던 몫이다.
os.environ["PYTHONPATH"] = os.pathsep.join(p for p in (os.path.join(os.path.dirname(os.path.abspath(__file__)), "tests", "pycshare"),
                                                       os.environ.get("PYTHONPATH", "")) if p)
import rewriteshare  # noqa: E402

rewriteshare.install()
# 플러그인 환경 고정(결정 947.8·947.14) — 콘솔은 프로세스에서 한 번만 import 되고 그때
# `WATCHDOG_PLUGIN_PATH` 아래 플러그인을 전부 켠다. 아래 모듈 import(console 을 끌어오는 것이
# 있다)보다 먼저 세워야 한다.
# **기본값은 바깥 경로 없음이다**(4단계 판 A, 결정 1083.12) — 관제소 스위트는 개인 플러그인 없이 돈다. 개인
# 플러그인 테스트는 형제 `watchdog-personal/conftest.py` 가 이 파일을 싣기 전에 자기 자리를 켠다.
# **물려받은 값은 쓰지 않는다.** 배포 뒤 콘솔은 개인 플러그인의 배포 사본(tests/ 가 없다)을
# 갖고, 머지 워커와 게이트가 그 값을 물려받는다 — 존중하면 격리 훅(`_plugin_isolation`)이
# isolate.py 를 못 찾아 빈손이 되고, mangru 테스트가 브랜치 대신 배포본을 잰다(판 B 머지 전 리뷰).
# 켤 목록(`WATCHDOG_PLUGINS`)도 같은 이유로 지운다 — 스위트는 기본값(찾은 것 가운데 `OFF_BY_DEFAULT` 표식이 없는 것)을 전제한다.
# 다른 값으로 돌릴 때만 이름이 다른 변수로 명시한다: `WATCHDOG_TEST_PLUGIN_PATH`(빈 값이면 바깥
# 경로 없음)·`WATCHDOG_TEST_PLUGINS`. 자식 프로세스는 고정된 값을 물려받는다.
os.environ["WATCHDOG_PLUGIN_PATH"] = os.environ.get("WATCHDOG_TEST_PLUGIN_PATH", "")
if "WATCHDOG_TEST_PLUGINS" in os.environ:
    os.environ["WATCHDOG_PLUGINS"] = os.environ["WATCHDOG_TEST_PLUGINS"]
else:
    os.environ.pop("WATCHDOG_PLUGINS", None)
# 아래 「없는 파일」 자리들 — 이름만 정하고 만들지 않지만, 시험마다의 격리가 안 닿는 길(모듈 범위 fixture 가 그리는 화면, 물려받은 자식
# 프로세스)이 `tracker.connect` 로 폴더째 만든다(12-17 실측, `/tmp/watchdog-test-importdb-*` 72개). 이름을 정한 프로세스가 끝날 때
# 지운다(이슈 #20354). `WATCHDOG_TEST_*` 로 받은 자리와 fork 한 자식은 건드리지 않는다.
_NO_PLACES = []


def _no_place(what, name):
    d = os.path.join(tempfile.gettempdir(), f"watchdog-test-{what}-{uuid.uuid4().hex}")
    _NO_PLACES.append(d)
    return os.path.join(d, name)


def _drop_no_places(owner=os.getpid()):
    for d in _NO_PLACES if os.getpid() == owner else ():
        shutil.rmtree(d, ignore_errors=True)


atexit.register(_drop_no_places)
# 사이트 설정 고정(이슈 #1050) — `config` 의 상수는 import 때 site.toml 에서 값을 받는다. 사용자의
# `~/.watchdog/site.toml` 이나 물려받은 `WATCHDOG_SITE` 를 읽으면 기본값 테스트가 머신마다 갈린다.
# 플러그인 경로와 같은 이유로 물려받은 값은 쓰지 않고 **없는 파일**로 고정한다(사이트 설정 없음).
# 다른 값으로 돌릴 때만 `WATCHDOG_TEST_SITE` 로 명시한다. 자식 프로세스는 고정된 값을 물려받는다.
os.environ["WATCHDOG_SITE"] = os.environ.get("WATCHDOG_TEST_SITE") or _no_place("nosite", "site.toml")
# 등록 DB 자리 고정(이슈 #1153 Task 3) — `config.MERGE_REPOS` 는 첫 접근에 등록 표를 읽고, 그 첫 접근이
# 수집 때(`gitlog.GH_TO_KEY`·`merge_queue.PUSH_REPO` 가 import 때 행을 읽는다) 테스트마다의
# `tracker.DB_PATH` monkeypatch 보다 먼저 온다. 그때 라이브 `~/.watchdog/tracker.db` 에 닿지 않게 **없는
# 파일**로 고정한다(읽기 전용이라 만들지 않는다). 다른 값으로 돌릴 때만 `WATCHDOG_TEST_TRACKER_DB` 로 명시한다.
os.environ["WATCHDOG_TRACKER_DB"] = os.environ.get("WATCHDOG_TEST_TRACKER_DB") or _no_place("importdb", "tracker.db")
# 이슈 낮춤 상태 자리 고정(이슈 #20451) — 시험마다의 `issuelow.STATE_PATH` 대입(`_isolate_batch_tables`)은 함수 범위라
# 모듈 범위 fixture(`test_flow_rel_js` 의 장면 짓기)와 자식 프로세스(미리 짓기 worker)에 안 닿는다. 그 자리에서 흐름 목록을
# 그리면 운영 `~/.watchdog/issueload-low.json` 으로 가 `LiveStateInTest` 로 진다. 등록 DB 와 같이 **없는 파일**로 고정하고
# 자식 프로세스는 이 값을 물려받는다. 물려받은 값은 쓰지 않는다(사본 콘솔이 준 자리를 시험이 읽지 않게).
os.environ["WATCHDOG_ISSUELOW_STATE"] = _no_place("issuelow", "issueload-low.json")
# 이 브랜치의 `diff_report` 를 재게 한다(이슈 #380 Task 12, 자리는 #1052). `codeview.DIFF_REPORT_DIR`
# ·`gitlog.DIFF_REPORT_DIR` 은 이제 관제소 트리 안 `diff-report/`(이 파일 옆)라 브랜치 사본을 싣는다.
# 맨 앞에 꽂는 것은 `codeview`·`gitlog` 보다 먼저 `import diff_report` 하는 테스트(`test_ux_r3_css.py`)를 위해서다.
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "diff-report"))
import batch  # noqa: E402
# 배치 표 넷의 핵심 기준(판 D) — 플러그인이 아무것도 넣기 전, import 직후 값이다. 아래
# `_isolate_batch_tables` 가 테스트마다 이 값의 사본으로 돌린다. 여기서 붙잡는 이유: 콘솔은
# import 될 때 `load_all` 로 플러그인 잡을 이 표에 넣는다(`_isolate_ops_log` 가 첫 테스트에서 싣는다).
_CORE_BATCH_TABLES = {n: dict(getattr(batch, n))
                      for n in ("CATALOG", "RUNNERS", "GATES", "AFTER_LAUNCH")}
# 플러그인 등록 막이(이슈 #20434)는 시한을 넘기면 프로세스를 끝낸다. 부하가 큰 날 느린 싣기 하나가 시험 프로세스째 끄지 않게,
# 콘솔을 싣기 전에 시한을 늘리고 끝내는 함수를 막는다. 끝내는 길은 자식 프로세스에서 잰다(`tests/test_plugin_guard.py`).
import plugin_registry  # noqa: E402


def _no_exit_in_tests(code):
    raise AssertionError(f"시험 프로세스를 끝내려 했다(종료 코드 {code}) — 플러그인 등록 시한")


plugin_registry.REGISTER_LIMIT_SEC = 3600
plugin_registry._die = _no_exit_in_tests
import cache  # noqa: E402
import claude_run  # noqa: E402
import config  # noqa: E402
import coord  # noqa: E402
import dispatch  # noqa: E402
import gatelog  # noqa: E402
import issue_file  # noqa: E402
import issue_report  # noqa: E402
import issue_summary  # noqa: E402
import issue_triage  # noqa: E402
import issuemap_names  # noqa: E402
import links  # noqa: E402
import mainfix  # noqa: E402
import merge_queue  # noqa: E402
import merge_rows  # noqa: E402
import merge_worker  # noqa: E402
import mirror  # noqa: E402
import notify  # noqa: E402
import pccode  # noqa: E402
import project_file  # noqa: E402
import repos  # noqa: E402
import sitecfg  # noqa: E402
import sessguard  # noqa: E402
import sessionchat  # noqa: E402
import sessionwake  # noqa: E402
import state_backup  # noqa: E402
import talk  # noqa: E402
import tracker  # noqa: E402
import voicefile  # noqa: E402
import worktree_archive  # noqa: E402

# 패치 전 진짜 구현(`_REAL_*`)은 `tests/helpers.py` 가 붙잡는다 — autouse 가 덮기 전에
# 붙잡히도록 여기서 먼저 싣는다(이 import 가 fixture 보다 앞선다).
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "tests"))
import dbquick  # noqa: E402
import frozenjson  # noqa: E402
import helpers  # noqa: E402,F401
import shortdir  # noqa: E402

frozenjson.install()
dbquick.install()

# 시험이 띄운 서버를 끄는 데 걸리는 시간(이슈 #20816) — `shutdown()` 은 `serve_forever` 가 다음에 깰 때까지 기다리고 기본 간격은 0.5초다. 서버를
# 띄웠다 끄는 시험마다 아무 일 없이 그만큼 서 있었다(12-29 표본에서 시험 시간의 10%). 간격을 스스로 주는 시험은 그 값 그대로다.
socketserver.BaseServer.serve_forever.__defaults__ = (0.02,)


# 세션 조회의 바닥 대역(이슈 #20710) — `_no_real_agents_query` 의 대역은 시험 하나가 끝나면 걷힌다. 모듈 범위로 띄운 콘솔에는 시험과
# 시험 사이에도 열린 브라우저 화면의 요청이 들어와, 그 틈에 진짜 `claude agents` 가 사용자 scope 로 떴다(12-25 실측, 브라우저 시험 11건).
# 걷힌 뒤 돌아가는 값을 대역으로 바꿔 틈을 없앤다. 진짜 구현은 위 `helpers` 가 이미 붙잡았다(`_REAL_AGENTS`).
def _no_agents_between_tests():
    raise RuntimeError("dispatch.agents stubbed — 시험과 시험 사이에도 세션 조회는 나가지 않는다")


dispatch.agents = dispatch.agents_all = _no_agents_between_tests

# 원격 실행기가 실제로 닿는 호스트(이슈 #1054) — `_isolate_remote_run` 이 설정 자리를 덮기 **전에**,
# 수집 때 한 번 진짜 설정 파일(laptop-run 기본 자리)에서 읽는다. 주소를 글자로 적지 않는다 — 설정이 없는 머신에선 비는 벌이다.
# 옛 remote-run 설정은 관제소가 더 읽지 않아(이슈 #20228 판 6) 여기서도 읽지 않는다.
_LAPTOP_RUN_CONFIGS = [os.path.join(os.path.expanduser(
    os.environ.get("LAPTOP_RUN_CONFIG_DIR") or "~/.config/laptop-run"), "config.json")]
_REAL_REMOTE_HOSTS = helpers.remote_guard_hosts(None, _LAPTOP_RUN_CONFIGS)
# 그중 노트북(laptop-run) 호스트만 — 「노트북으로 되돌아가지 않는다」는 단언이 대조한다
# (test_relay_console·test_infra). laptop-run 설정이 없는 머신에선 비어 그 단언은 공허하다.
_REAL_LAPTOP_HOSTS = helpers.remote_guard_hosts(None, _LAPTOP_RUN_CONFIGS)
# 트리 안 플러그인이 `TEAM_LITERALS` 로 선언한 팀 서버 호스트 — 설정이 없는 머신에서도 플러그인
# 코드는 그 서버로 가는 argv 를 만든다(edgesquare `dbconn.VIA_143`). 가드는 둘을 합쳐 막는다.
_TEAM_HOSTS = helpers.team_guard_hosts()
_GUARD_HOSTS = _REAL_REMOTE_HOSTS | _TEAM_HOSTS


# 옛 관제소 주소(이슈 #1050) — 사이트 설정이 없는 스위트에선 `config.LEGACY_OPS_BASES` 가 비어 있다.
# 접기(`config.upgrade_console_url`)를 재는 테스트는 이 fixture 로 문서용 대역의 옛 origin 하나를 세운다.
LEGACY_TEST_BASE = helpers.LEGACY_TEST_BASE


@pytest.fixture
def short_dir():
    """유닉스 소켓을 둘 짧은 폴더(`tests/shortdir.py`). 끝나면 지운다."""
    d = shortdir.make()
    yield pathlib.Path(d)
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture
def legacy_console_base(monkeypatch):
    monkeypatch.setattr(config, "LEGACY_OPS_BASES", (LEGACY_TEST_BASE,))
    return LEGACY_TEST_BASE


# code-server 주소(이슈 #1050) — 사이트 설정이 없으면 비어서 열기·편집 링크가 안 그려진다.
# 그 링크를 재는 테스트는 이 fixture 로 문서용 대역 주소를 세운다(파일 전체면 `pytestmark`).
TEST_CODE_SERVER_BASE = helpers.TEST_CODE_SERVER_BASE


@pytest.fixture
def code_server_base(monkeypatch):
    monkeypatch.setattr(config, "CODE_SERVER_BASE", TEST_CODE_SERVER_BASE)
    return TEST_CODE_SERVER_BASE


# https 관제소 주소(이슈 #1050) — 사이트 설정이 없으면 `OPS_SVC_BASE` 는 루프백 평문이다. 라우트
# 골든은 https 관제소에서 떴으므로 그 테스트는 이 fixture 로 https 주소를 세운다. 모듈 여럿이
# `from config import OPS_SVC_BASE` 로 이름째 들고 있어 config 만 바꾸면 안 먹는다 — 같은 값을
# 든 모듈을 모두 바꾼다.
TEST_OPS_BASE = helpers.TEST_OPS_BASE


@pytest.fixture
def relay_srv():
    """사외 길(중계) 요청을 넣을 실제 콘솔 서버 — `helpers.relay_request` 와 짝(이슈 #20059 에 test_base_path 에서 옮김)."""
    import console
    import tlsserve
    srv = tlsserve.Server(("127.0.0.1", 0), console.Handler)
    try:
        yield srv
    finally:
        srv.server_close()


@pytest.fixture
def preview_snap(tmp_path, monkeypatch):
    """화면 미리보기 스냅샷(저장소 키 `edge`) — 몸은 `helpers.make_preview_snapshot`(이슈 #20059 에 test_preview 에서 옮김)."""
    return helpers.make_preview_snapshot(tmp_path, monkeypatch)


@pytest.fixture
def https_console_base(monkeypatch):
    cur = config.OPS_SVC_BASE
    for mod in list(sys.modules.values()):
        try:
            if vars(mod).get("OPS_SVC_BASE") == cur:
                monkeypatch.setattr(mod, "OPS_SVC_BASE", TEST_OPS_BASE)
        except TypeError:       # vars() 가 안 되는 모듈 꼴
            continue
    return TEST_OPS_BASE


# code-server 바로가기(이슈 #1051) — 사이트 설정이 없으면 드로어 바로가기는 켠 플러그인의 것(edgesquare 의
# 팀 포털 PORTAL)뿐이다. site.toml `[[links]]` 의 첫 줄(`code`, `/o`, 글자 k)에 기대는
# 테스트는 이 fixture 로 그 줄을 맨 앞에 세운다.
TEST_CODE_LINK = ("code", "code-server", "/o", "k")


@pytest.fixture
def site_code_link(monkeypatch):
    import ui
    lid, label, url, hk = TEST_CODE_LINK
    key = ui.ext_key(lid)
    monkeypatch.setattr(ui, "EXT_LINKS", [(lid, label, url)]
                        + [r for r in ui.EXT_LINKS if r[0] != lid])
    monkeypatch.setattr(ui, "EXT_HOTKEY_DEFAULTS", {key: hk, **ui.EXT_HOTKEY_DEFAULTS})
    monkeypatch.setattr(ui, "_HK", {"map": {**ui._HK["map"], key: hk}, "on": ui._HK["on"]})
    return TEST_CODE_LINK


@pytest.hookimpl(wrapper=True)
def pytest_cmdline_main(config):
    """게이트 밖 전체 시험의 거절과 워커 상한(`fullslots`). wrapper 라 xdist 의 `pytest_cmdline_main`
    (`-n` 을 워커 목록으로 바꾼다)보다 반드시 먼저 돈다 — 일반 tryfirst 끼리는 순서가 등록 순이다."""
    import fullslots
    fullslots.check(config, os.path.dirname(os.path.abspath(__file__)))
    # 이 표지는 위 판정만 읽는다. 시험까지 물려받으면 발행본에서만 지는 시험이 생긴다 — 「줄의 환경이 새지 않는다」를 보는 시험 둘이 그래서
    # 졌고 공개 발행이 막혔다(이슈 #20723)
    os.environ.pop(fullslots.TURN_ENV, None)
    return (yield)


def pytest_configure(config):
    config.addinivalue_line("markers", "needs_claude_home(*parts): claude-home 자리가 있어야 도는 테스트"
                            " — helpers.needs_claude_home")
    config.addinivalue_line("markers", "needs_personal(*parts): 개인 묶음 자리가 있어야 도는 테스트"
                            " — helpers.needs_personal")
    config.addinivalue_line("markers", "real_systemd(why): 진짜 systemd-run 을 부르는 테스트(까닭 필수) — tests/unitguard.py")


def pytest_collection_modifyitems(items):
    """가상 PC 의 시험을 맨 앞에 세운다(이슈 #20676). 한 기계에 한 벌만 서는데 파일 이름으로는 맨 끝이라, 늦게 시작해 레인의 끝을 늘리고 일이
    떨어진 워커들이 훔쳐 가 서로를 기다렸다. 앞이면 xdist 의 첫 워커가 처음부터 차례로 돈다."""
    items.sort(key=lambda it: not it.path.name.startswith("test_vpc_"))


def pytest_collection_finish(session):
    """모은 시험과 시험 모듈(객체 100만 개 넘게)을 순환 gc 의 눈 밖에 둔다(이슈 #20770) — 끝까지 사는 것들이라, 도는 동안 늙은 세대의
    gc 가 그것을 훑을 까닭이 없다.

    그 앞에서 플러그인의 `isolate_session()` 을 한 번 부른다(이슈 #20900). 모듈 범위 fixture 는 시험마다 도는 `_plugin_isolation` 보다 먼저
    서서, 거기서 지은 화면이 이 PC 에 깔린 도구를 봤다. 저절로 도는 고정물을 더 두지 않으려고 훅에서 부른다(`every_test` 위의 글)."""
    for mod in _plugin_isolates():
        getattr(mod, "isolate_session", lambda: None)()
    gc.collect()
    gc.freeze()


# 안 닫은 DB 연결 거두기(이슈 #20552) — `sqlite3.Connection` 은 제 문장 캐시(`lru_cache`)와 서로 가리켜, `close()` 를 빠뜨리면 참조가 0 이
# 돼도 순환 gc 가 늙은 세대까지 돌아야 파일이 닫힌다. 객체가 많이 쌓인 워커에서는 그 gc 가 수천 시험에 한 번이라, 워커 6 으로 도는 발행본 시험이
# systemd 유닛의 소프트 한도 1024 에 닿아 뒤 시험이 줄줄이 `[Errno 24]` 로 졌다(한 워커 675 까지 실측). 셸은 한도가 높아 손으로 돌리면 안 진다.
FD_STEP = 256
_FD = {"next": FD_STEP}


def _open_files():
    try:
        return len(os.listdir("/proc/self/fd"))
    except OSError:
        return 0            # /proc 이 없는 기계


def pytest_runtest_logfinish(nodeid, location):
    """시험 하나가 픽스처까지 다 치운 뒤 — 열린 파일이 문턱을 넘었으면 순환 gc 를 한 번 돈다. 거두고도 남은 만큼 문턱을 올린다."""
    if _open_files() > _FD["next"]:
        gc.collect()
        _FD["next"] = _open_files() + FD_STEP


# 전체 시험을 DB 문으로(이슈 #20676 판 2) — `WATCHDOG_TEST_DOOR=1` 이면 이 프로세스의 `tracker.connect` 가 모두 진짜 문을 지난다. 문을 끄고 도는
# 시험의 목록은 `tests/door_direct.txt`. 물려받은 `WATCHDOG_DB_DOOR` 는 지운다 — xdist 워커와 시험이 띄운 pytest 는 제 문을 띄운다.
# 고정물이 아니라 훅인 까닭: 모듈 범위 고정물이 함수 범위 고정물보다 먼저 DB 를 연다.
os.environ.pop("WATCHDOG_DB_DOOR", None)
if os.environ.get("WATCHDOG_TEST_DOOR") == "1":
    import testdoor

    @pytest.hookimpl(wrapper=True, tryfirst=True)
    def pytest_runtest_protocol(item, nextitem):
        dead = testdoor.enter(item.nodeid)
        if dead:
            pytest.exit(dead, returncode=3)
        try:
            return (yield)
        finally:
            testdoor.leave()


# 진짜 `systemd-run` 을 부르려 한 시험을 지게 한다(이슈 #20710, `tests/unitguard.py`) — 발사 자리가 예외를 접어도 기록이 남아 여기서
# 진다. 고정물이 아니라 훅인 까닭: 모듈 범위 고정물이 띄운 것도 보고, 시험 몸에서 띄운 것은 시험의 실패(F)로 선다. 떼어 띄운 자식의 늦은
# 기록은 뒤 시험에서 나올 수 있어, 글이 부른 시험의 이름을 함께 말한다.
def _refuse_real_units():
    for guard in (unitguard, frozenjson):       # 뒤엣것은 캐시에서 읽은 값을 고치려 한 시험(이슈 #20673) — 접힌 예외도 기록으로 진다
        rows = guard.take()
        if rows:
            pytest.fail(guard.message(rows), pytrace=False)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_setup(item):
    unitguard.open_for(item.get_closest_marker("real_systemd"))
    res = yield
    _refuse_real_units()
    return res


@pytest.hookimpl(wrapper=True)
def pytest_runtest_call(item):
    res = yield                 # 시험이 스스로 졌으면 그 까닭이 먼저 선다 — 기록은 아래 치우기에서 나온다
    _refuse_real_units()
    return res


@pytest.hookimpl(wrapper=True)
def pytest_runtest_teardown(item, nextitem):
    try:
        res = yield
    finally:
        unitguard.open_for(None)
    _refuse_real_units()
    return res


# 되돌리기 막이(이슈 #20755) — 아래 격리 고정물들이 시험과 같은 `monkeypatch` 객체로 운영 자리를 가린다. 시험이 `undo()` 를 부르면 제가 건
# 것만이 아니라 그 가림까지 풀려, 그 뒤에 저장하는 줄이 운영 `~/.watchdog` 에 쓴다(12-27 실측: 시험 자료가 운영 리포트 폴더에 섰다). 그래서
# 시험이 쥔 `undo()` 는 아무것도 풀지 않고 그 시험을 지게 한다. `context()` 는 제가 건 것만 되돌리는 딴 객체를 주므로 그대로 연다.
class _MaskedPatch(pytest.MonkeyPatch):
    context = pytest.MonkeyPatch.context            # 물려받은 것은 이 갈래로 만들어, 묶음을 나올 때도 진다

    def undo(self):
        pytest.fail("monkeypatch.undo() 는 conftest 가 운영 자리를 가려 둔 것까지 푼다 — 되돌릴 것만 "
                    "`with monkeypatch.context() as mp:` 안에서 바꿔라(이슈 #20755). 시험 끝에서는 저절로 되돌아간다")


@pytest.fixture
def monkeypatch():
    """pytest 의 `monkeypatch` 와 같고 시험이 부르는 `undo()` 만 막는다."""
    mp = _MaskedPatch()
    yield mp
    pytest.MonkeyPatch.undo(mp)


# 시험마다 저절로 도는 준비(이슈 #20770) — 아래 `@every_test` 가 붙은 함수들을 고정물 `_every_test` **하나**가 차례로 돌린다. 쓰는 법은
# `@pytest.fixture(autouse=True)` 와 같다(인자는 `tmp_path`·`monkeypatch`·`request`·`_page_token_file` 과 다른 `@every_test` 함수, `yield` 뒤는 치우기).
# 저절로 도는 고정물을 이 파일에 따로 두지 않는 까닭: pytest 는 시험 함수마다 제 고정물 이름표를 따로 만들어, 고정물 84개 × 시험 5만 건이
# xdist 워커 하나에 메모리 1.2GB 와 CPU 2분이었다. 워커 8개가 6GB 상한의 PC 에서 스왑에 갇혀 전체 시험이 한 시간을 넘겼다. 그물은 `tests/test_conftest_root.py`.
_EVERY = {}


def every_test(fn):
    """`fn` 을 모든 시험 앞에 돌게 하고, 같은 이름의 고정물을 돌려준다 — 그 이름을 인자로 받는 시험은 `fn` 이 낸 값을 받는다."""
    _EVERY[fn.__name__] = fn, tuple(inspect.signature(fn).parameters), inspect.isgeneratorfunction(fn)

    def value(_every_test):
        return _every_test[fn.__name__]
    value.__doc__ = fn.__doc__
    return pytest.fixture(name=fn.__name__)(value)


@pytest.fixture(autouse=True)
def _every_test(request, tmp_path, monkeypatch, _page_token_file):
    """`@every_test` 함수들을 이름 차례로 돌린다(pytest 가 저절로 도는 고정물을 세우던 차례다) → 이름마다 낸 값. 치우기는 거꾸로 돌고, 하나가
    져도 나머지를 마저 치운다."""
    got = {"request": request, "tmp_path": tmp_path, "monkeypatch": monkeypatch, "_page_token_file": _page_token_file}
    open_ = []

    def run(name):
        if name in got:
            return got[name]
        fn, needs, gen = _EVERY[name]
        out = fn(**{n: run(n) for n in needs})
        if gen:
            open_.append(out)
            out = next(out)
        got[name] = out
        return out

    failed = []
    try:
        for name in sorted(_EVERY):
            run(name)
        yield got
    finally:
        for it in reversed(open_):
            try:
                next(it, None)
            except BaseException as e:      # noqa: BLE001 — 나머지를 마저 치운 뒤 아래에서 다시 던진다
                failed.append(e)
        if failed:
            raise failed[0] if len(failed) == 1 else BaseExceptionGroup("시험 뒤 치우기가 여럿 졌다", failed)


@every_test
def _needs_places(request):
    """`helpers.needs_claude_home(...)`·`helpers.needs_personal(...)` 표지가 붙은 테스트 — 그 자리가 없으면 작업
    체크아웃에서는 실패, 밖(공개 레포 클론)에서는 건너뛴다(이슈 #2294 판 A, spec 3.4)."""
    for mark in request.node.iter_markers("needs_claude_home"):
        helpers.skip_without_claude_home(*mark.args)
    for mark in request.node.iter_markers("needs_personal"):
        helpers.skip_without_personal(*mark.args)


# 플러그인 훅 그물(`tests/plugin_hooks/`)은 각자 독립 스크립트다 — `bin/claude-test` 의 `plugin-hooks` 레인이 자식
# 프로세스로 돌려 종료코드로 센다(이슈 #2294 판 A 작업 4). 관제소 레인의 pytest 가 그 파일을 모으면 같은 그물이 두 번
# 돌고, 환경을 고치는 스크립트(`WATCHDOG_TRACKER_DB` 등)가 이 프로세스 안에서 실린다.
collect_ignore = ["tests/plugin_hooks"]


@every_test
def _clear_issue_src():
    """테스트마다 스레드의 이슈 출처(`tracker.set_src`)를 비운다 — `set_src("cli", …)` 를 짝 없이 남긴 테스트 뒤에서
    `issues.handle_log` 를 직접 부르는 테스트가 세션 CLI 로 둔갑해 결정 글 검사(이슈 #1498)에 걸리지 않게."""
    tracker.clear_src()
    yield
    tracker.clear_src()


@every_test
def _no_session_env(monkeypatch):
    """테스트마다 `CLAUDE_CODE_SESSION_ID` 를 지운다(이슈 #1556) — 시험이 세션 안에서 돌면 이 값이 들어 있어
    `bin/issue-new` 가 「묶이지 않은 세션」으로 거절되고(`requirement.resolve_new`), 값을 읽는 시험은 머신마다
    갈린다. 값을 재는 시험은 제 몸에서 `setenv` 한다.

    `WATCHDOG_BATCH_JOB` 도 같은 까닭으로 지운다(이슈 #20276) — 전체 시험은 배치(`main-check`)로 돌아 이 값이 들어
    있고, 그러면 출처를 따로 안 심은 `tracker.create` 가 「배치가 연 이슈」(`asker='auto'`)가 되어 머신마다 갈린다."""
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    monkeypatch.delenv("WATCHDOG_BATCH_JOB", raising=False)


@every_test
def _no_real_proc_reap(tmp_path, monkeypatch):
    """지워진 워크트리 프로세스 거두기(이슈 #1635)가 이 머신의 진짜 /proc 를 훑지 않게 한다 — 머지 tick·워크트리
    제거를 부르는 시험이 사용자의 고아 프로세스를 죽인다. 자식 프로세스에도 실리게 환경변수로 돌린다.
    /proc 를 재는 시험은 `proc=` 인자로 가짜 트리를 준다."""
    monkeypatch.setenv("WATCHDOG_PROC_ROOT", str(tmp_path / "no-proc"))


@every_test
def _no_real_statusline(tmp_path, monkeypatch):
    """대화 면 statusline 줄(이슈 #2301)이 이 머신의 진짜 런타임 디렉터리를 읽지 않게 한다 — 시험의 세션 id 와 같은 파일이
    우연히 있으면 그리는 HTML 이 머신마다 갈린다. 값을 재는 시험은 이 자리에 파일을 둔다."""
    monkeypatch.setenv("WATCHDOG_STATUSLINE_DIR", str(tmp_path / "statusline"))
    sc = sys.modules.get("sessionchat")          # 안 실린 시험에 import 를 더하지 않는다
    if sc is not None:
        sc._SL_LAST.clear()


@every_test
def _plain_window():
    """테스트마다 데스크톱 창을 한 화면씩(`desk.window` = single)으로 두고 셸 판정을 끈다(`desk.PLAIN` = True, 이슈 #20436·#20445) —
    한 화면씩도 셸(칸 하나)을 세우므로 설정값만으로는 안 막힌다. 안 막으면 폭 768 이상으로 연 브라우저 시험이 화면 대신 셸(`desk.render_shell`)을
    받아 선택자가 iframe 속으로 들어간다. `tests/live/flow_copy_console.py` 의 `plain` 과 같은 약속이다.
    셸과 부트를 재는 테스트는 제 파일에서 `ui.set_desk_window(...)` 와 `desk.PLAIN = False` 를 부른다 — 이 고정물이 끝에 둘 다 되돌린다."""
    import desk
    import ui
    plain = desk.PLAIN
    ui.set_desk_window("single")
    desk.PLAIN = True
    yield
    ui.set_desk_window("tabs")
    desk.PLAIN = plain


# 설정을 저장하면 `teamset.warm`·`hotkeys.warm` 이 갈아 끼우는 `ui` 캐시 — 하나로 끝나는 값만이다(메뉴·이름은 manifest 도 함께 바뀐다)
_SETTING_CACHES = ("_POP", "_PHONE_SLOT", "_NAV_RETAP", "_NAV_FIND", "_FAB", "_HK")


@every_test
def _keep_setting_caches(monkeypatch, _isolate_batch_tables):
    """설정에 기댄 `ui` 캐시를 시험마다 앞 값으로 되돌린다(이슈 #20847). DB 는 시험마다 새것인데 이 캐시는 프로세스에 남는다 — 설정 폼을
    통째로 저장한 시험 뒤에 같은 워커에서 도는 화면 시험이 「따로 열기」가 꺼진 화면을 받았다. `_isolate_batch_tables` 를 먼저 받는 까닭은
    거기서 콘솔이 실리며 단축키 표가 서기 때문이다."""
    import ui
    for name in _SETTING_CACHES:
        monkeypatch.setattr(ui, name, getattr(ui, name))


@every_test
def _clear_halt_memo():
    """테스트마다 끝난 실패 행 정지 판정 기억(`merge_queue._HALT_MEMO`, 이슈 #20179 판 3)을 비운다 — 테스트마다 DB 가
    새라 요청 번호가 1부터 다시 서므로, 앞 테스트의 같은 번호·같은 끝난 시각 판정이 다음 테스트의 정지 줄에 새지 않게.
    「브랜치가 base 에 들었나」의 기억(`_IN_BASE_MEMO`)도 같다 — 같은 이름의 브랜치와 같은 번호가 앞 테스트의 「들었다」를 읽는다."""
    merge_queue._HALT_MEMO.clear()
    merge_queue._IN_BASE_MEMO.clear()
    yield
    merge_queue._HALT_MEMO.clear()
    merge_queue._IN_BASE_MEMO.clear()


@every_test
def _clear_lost_plans(monkeypatch):
    """안 닿는 집의 앞일 기억(`merge_rows._LOST`, 이슈 #20770)을 테스트마다 새로 둔다. 저장소 키로 몇 초를 기억해, 앞 테스트가 채운 답으로
    뒤 테스트의 줄이 「모름」 대신 「멈춤」으로 섰다. 시험이 서는 차례가 바뀔 때만 드러난다."""
    monkeypatch.setattr(merge_rows, "_LOST", {})


@every_test
def _pc_check_off():
    """등록 PC 의 점검(`pccheck.KEEPER`, 이슈 #20730)을 꺼 둔다 — 앞 시험이 켜 두면 뒤 시험의 PC 저장이 진짜 ssh 를 부른다."""
    yield
    if (mod := sys.modules.get("pccheck")) is not None:
        mod.KEEPER.on = False


@every_test
def _reset_sitecfg():
    """테스트마다 사이트 설정 캐시를 비운다 — `WATCHDOG_SITE` 를 바꾼 테스트가 다음 테스트에 새지 않게."""
    sitecfg.reset_for_tests()
    yield
    sitecfg.reset_for_tests()


@every_test
def _isolate_cli_token_sources(tmp_path, monkeypatch):
    """세션 CLI 의 토큰 찾기(`config.cli_token`, 이슈 #1159 Task 11)가 이 머신의 진짜 개인 토큰·실행기 설정·세션
    토큰 파일을 읽지 않게 세 자리를 테스트마다 없는 임시 경로로 돌린다. 세 값은 `config` import 때 HOME 으로
    정해진다 — 옛 스크립트처럼 부를 때 `~` 를 풀지 않으므로, 같은 프로세스에서 CLI 를 돌리며 HOME 만 임시로
    바꾸는 테스트가 진짜 `~/.watchdog/token` 을 줍는다(실행기 머신이면 진짜 팀 콘솔 주소와 세션 토큰까지).
    자리를 재는 테스트는 제 몸에서 다시 setattr 한다. 자식 프로세스는 제 HOME 으로 다시 정한다."""
    d = tmp_path / "cli-token-sources"
    monkeypatch.setattr(config, "TOKEN_PATH", str(d / "token"))
    monkeypatch.setattr(config, "EXECUTOR_CONF_PATH", str(d / "executor.toml"))
    monkeypatch.setattr(config, "SESSION_TOKEN_DIR", str(d / "session-tokens"))


@every_test
def _isolate_merge_push(monkeypatch):
    """머지 뒤 자동 push 를 테스트 밖으로 끊는다.

    저장소 경로는 `_isolate_merge_worker_repo_and_lock` 이 이미 없는 경로로
    돌려 두므로 이 스텁이 없어도 GitHub 에는 못 닿는다. 이 스텁이 막는 것은
    둘이다: ① push 를 재지 않는 drain 테스트(#705 배포 그물들)가 claude 행을
    머지 처리할 때마다 진짜 `git push` 를 띄워 `[push 실패]` 로그와 `blocked`
    알림을 덤으로 만드는 것 ② 어느 테스트가 claude 경로를 원격이 달린
    저장소로 돌렸을 때 실제로 밀려 나가는 것 — push 는 발행처럼 되돌릴 수
    없다. 결과를 재는 테스트는 제 몸에서 다시 setattr 하고, 진짜 push 는
    `_REAL_RUN_PUSH` 에 임시 저장소 spec 을 넘겨서만 부른다."""
    monkeypatch.setattr(merge_worker, "run_push",
                        lambda spec: (0, "테스트 격리 — 실 push 안 함"))


@every_test
def _no_low_prio_prefix(monkeypatch):
    """타워 로컬 게이트의 낮은 우선순위 접두(`merge_worker._low_prio_prefix`, 이슈 #1527 C4)를 테스트마다 빈 목록으로
    덮는다 — 안 덮으면 게이트 argv 가 `systemd-run …` 으로 시작해 `cmd == ["bin/esq-test"]` 로 가로채는 가짜들이 빗나가고,
    이 머신에서 가짜가 아닌 게이트를 돌리는 테스트는 진짜 사용자 scope 를 만든다. 접두 자체를 재는 테스트는
    `helpers._REAL_LOW_PRIO_PREFIX` 를 부르거나 이 이름을 제 몸에서 다시 setattr 한다."""
    monkeypatch.setattr(merge_worker, "_low_prio_prefix", lambda: [])


@every_test
def _mirror_disk_has_room(monkeypatch):
    """거울의 받기와 정리(이슈 #20676)가 이 머신 디스크의 남은 몫에 갈리지 않게 한다."""
    monkeypatch.setattr(mirror, "_disk_free", lambda: (1 << 50, 1 << 50))


@every_test
def _no_ssh_alias_probe(monkeypatch):
    """ssh 별칭 판별(`repos._alias_host`, 이슈 #20089)을 테스트마다 「못 쟀다」(None)로 덮는다 — 안 덮으면 별칭 꼴 주소를 다루는
    테스트가 이 머신의 `ssh -G` 와 `~/.ssh/config` 에 따라 갈린다. None 은 옛 판 읽기(점 없는 별칭은 GitHub)다. 판별을 재는
    테스트는 `resolve=` 를 직접 주거나 `repos._ssh_hostname` 을 부른다."""
    monkeypatch.setattr(repos, "_alias_host", lambda alias: None)


@every_test
def _isolate_ops_log(tmp_path, monkeypatch):
    """콘솔 감사 로그(`console.OPS_LOG`)를 항상 임시로 돌린다(이슈 #753) —
    `tracker.DB_PATH` 격리와 같은 계약. `console._log` 는 요청마다 한 줄을
    덧붙이는데, `LiveConsole` 을 지나가는 테스트 45파일 가운데 40파일이 이
    경로를 스스로 돌리지 않아 라이브 `~/.watchdog/ops.log` 에 테스트 요청 줄이
    쌓였다(09-23 실측: 테스트 전용 경로 `/ai/s/nope/nope` 만 1,099줄). 그 로그는
    열람을 재는 유일한 접근 기록이라 테스트 줄이 곧 거짓 수치가 된다.

    모듈 전역을 덮는 것으로 충분한 이유: `_log` 는 부를 때마다 `OPS_LOG` 를
    읽고, `LiveConsole` 은 콘솔을 **같은 프로세스의 스레드**로 띄운다(별
    프로세스였다면 env `OPS_SVC_LOG` 로 가야 했다). 스스로 같은 자리를 덮는
    기존 테스트는 그대로 이긴다. 격리가 걸리는지는 `test_console.py` 가 잰다."""
    import console
    monkeypatch.setattr(console, "OPS_LOG", str(tmp_path / "ops.log"))


@every_test
def _daytime_notify_clock(monkeypatch):
    """notify 의 시계를 주간(12:00)으로 고정한다 — 벽시계 flake 차단.

    quiet 게이트(기본 22:00~07:30)가 **스위트를 돌린 시각**에 따라 알림 경로
    테스트를 무더기로 깨뜨렸다(2026-08-27 22:02 실측: 같은 커밋이 21시대엔
    초록, 22시대엔 20 failed — 전부 반환값이 'quiet'). 머지 게이트가 밤에
    돌면 무관한 브랜치가 빨갛게 선다.

    quiet 로직 자체의 테스트는 안 다친다 — in_quiet/gate_of 에 분 값을 직접
    넣거나 emit_detail(now=...) 로 명시 주입하는 테스트는 이 폴백을 안 탄다."""
    monkeypatch.setattr(notify, "_now", lambda: "2026-08-27T12:00:00")


@every_test
def _no_real_agents_query(monkeypatch):
    """`dispatch.agents` 는 ssh 를 탄다 — autouse 로 막는다(독립 리뷰 I-1).

    발사 경로가 `issues._launch_agents()` 로 이 함수를 부르게 되면서(이슈
    #106 4항) 발사를 지나가는 기존 테스트 전부가 **타워의 실제 세션 목록**을
    읽었다(실측: 그 파일 하나가 13.9초, 스위트의 39%). 파일별 monkeypatch 로
    막는 방식은 "새 파일이 잊으면 뚫린다" — run_claude·publish 를 여기서
    막아 둔 것과 같은 이유로 여기 둔다.

    **fail-closed 로 던진다**: 빈 목록을 내면 '조회 성공·세션 없음'이 되어
    조회 실패 갈래(fail-open)가 영영 안 돌고, 그물이 그 계약을 못 지킨다.
    진짜 호출을 재는 파일(test_dispatch.py)은 제 몸에서 되돌린다."""
    def _stubbed():
        raise RuntimeError("dispatch.agents stubbed — 테스트는 ssh 를 안 탄다")
    monkeypatch.setattr(dispatch, "agents", _stubbed)

    def _stubbed_all():
        # 이슈 #746 P23 — 이어 띄우기의 bg id8 → sessionId 조회도 같은 급의
        # ssh 다. 파일별 monkeypatch 에 기대면 "새 파일이 잊으면 뚫린다"는
        # 위 문단의 결함이 그대로 반복된다.
        raise RuntimeError("dispatch.agents_all stubbed — 테스트는 ssh 를 안 탄다")
    monkeypatch.setattr(dispatch, "agents_all", _stubbed_all)

    def _stubbed_tmux():
        raise RuntimeError("dispatch.tmux_sessions stubbed — ssh 를 안 탄다")
    monkeypatch.setattr(dispatch, "tmux_sessions", _stubbed_tmux)

    def _stubbed_stop(bg_id):
        # **세션을 죽이는 함수는 스텁이 있어야 한다.** 지금은 agents 스텁이
        # 앞에서 던져 우연히 안 불리지만, 호출자가 늘면(자동 정리가 그 둘째다)
        # 그 우연이 깨진다 — 그날 테스트가 타워의 진짜 세션을 멈춘다.
        raise RuntimeError(f"dispatch.stop_session stubbed — {bg_id}")
    monkeypatch.setattr(dispatch, "stop_session", _stubbed_stop)


@every_test
def _short_wait_for_far_session(monkeypatch):
    """다른 PC 에 띄운 세션이 거울에 서기를 기다리는 상한(`dispatch.SHOW_SEC` 3초)을 줄인다(이슈 #20816). 거울을 안 채운 시험은 세션이 끝내 안 서
    발사마다 3초를 꼬박 섰다. 서는 것을 재는 시험은 제 몸에서 값을 준다."""
    monkeypatch.setattr(dispatch, "SHOW_SEC", 0.2)


@every_test
def _fresh_agents_cache():
    """콘솔의 살아 있는 목록 캐시(`console._agents_cache`)를 테스트마다 비운다 — 흐름 상세 패널이 60초 안의 캐시를
    먼저 쓰게 되면서(`console.PANEL_AGENTS_AGE`, 이슈 #1181 리뷰) 앞 테스트가 데운 가짜 행이 `_agents_or_none` 을 갈아
    끼운 다음 테스트의 패널로 새어 들어올 수 있다. 콘솔을 아직 안 실은 테스트에는 할 일이 없다."""
    con = sys.modules.get("console")
    if con is not None and hasattr(con, "invalidate_agents"):
        con.invalidate_agents()
    yield


@every_test
def _no_live_token_on_pages(monkeypatch):
    """상단 바 화면 마킹 토글(이슈 #1120)은 모든 화면에 ops 토큰을 `data-token` 으로 싣는다. 콘솔을 import 한
    프로세스에서는 그 값이 진짜 `~/.watchdog/token` 이라 테스트 실패 출력에 찍힐 수 있다 — 빈 값으로 막는다.
    토글을 재는 테스트는 제 몸에서 `ui._page_token` 을 다시 덮는다."""
    import ui
    monkeypatch.setattr(ui, "_page_token", lambda: "")


@pytest.fixture(scope="session")
def _page_token_file(tmp_path_factory):
    p = tmp_path_factory.mktemp("page-token") / "token"
    p.write_text("test-page-token\n", encoding="utf-8")
    return str(p)


@every_test
def _fixed_shared_token(monkeypatch, _page_token_file):
    """콘솔의 공유 토큰(`console._read_token` — 폼·fetch 에 실리고 쓰기 검사가 견준다)을 지어낸 값으로 고정한다(이슈 #2577).
    안 막으면 진짜 `~/.watchdog/token` 을 읽어, 그 파일이 없는 PC(일을 받는 노트북)에서만 폼이 빈 토큰을 싣고 쓰기가 403 이
    된다. 빈 토큰이나 다른 값을 재는 테스트는 제 몸에서 `console._read_token` 이나 `console.TOKEN_PATH` 를 다시 덮는다."""
    import console
    monkeypatch.setattr(console, "TOKEN_PATH", _page_token_file)


@every_test
def _isolate_tracker_db(tmp_path, monkeypatch):
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "tracker-test.db"))


@every_test
def _isolate_run_locks(tmp_path, monkeypatch):
    """`run/gather`(받기)와 `run/bench`(Git 작업대)의 잠금 파일은 진짜 홈에 안 만든다(이슈 #20676) — 게이트가 도는 PC 에서 운영의 잠금과
    같은 파일이 된다. 부탁을 보낸 적이 있다는 표시(`errand.used`)도 같다(이슈 #20739) — 시험 하나가 진짜 홈에 만들면 그 뒤로 운영과 다른
    시험이 모두 「보낸 적 있다」로 읽는다. 작업자의 잡이 남기는 `run/far-jobs` 는 더 나쁘다 — 거기의 「첫 목록을 냈다」 표시가 있으면 그 PC 를 처음 이은 날의
    정리 잡이 목록 없이 바로 지운다. 관제소를 옮기는 기록(`move/`, 이슈 #20676)은 설정 화면의 「구성」 줄이 읽는다. 거울을 못 읽은 기록(`mirror.miss`)은 사람이 까닭을 가리는 자료다. 제 뿌리를 둔 시험(`WATCHDOG_HOME`·`HOME`)은 그 자리 그대로다."""
    import errand
    import wdhome
    real, live = wdhome.path, wdhome.root()
    mine = ("run", "gather"), ("run", "bench"), ("run", "far-jobs"), ("run", "mirror-miss.jsonl"), ("run", errand._LOCK)

    def path(*parts):
        got = real(*parts)
        if (parts[:2] in mine or parts[:1] == ("move",)) and wdhome.root() == live:
            return os.path.join(str(tmp_path), *parts)
        return got
    monkeypatch.setattr(wdhome, "path", path)


@every_test
def _isolate_subbrake_file(tmp_path, monkeypatch):
    """설정 저장이 부르는 `subbrake.export`(이슈 #20341)가 진짜 `~/.watchdog/subagent-brake.json` 을 덮지 않게 한다 —
    그 파일은 사람 세션의 훅이 읽는다. 자리를 재는 시험은 `subbrake.FILE` 을 None 으로 되돌린다."""
    import subbrake
    monkeypatch.setattr(subbrake, "FILE", str(tmp_path / "subagent-brake.json"))


@every_test
def _isolate_neutral_dir(tmp_path, monkeypatch):
    """저장소 없는 세션의 중립 작업 폴더(`config.NEUTRAL_DIR`, 이슈 #20179)를 임시로 돌린다 — 발사 자리 판정
    (`repos.launch_path`)이 그 폴더를 만들기 때문에, 덮지 않으면 진짜 `~/.watchdog/no-repo` 가 생긴다."""
    monkeypatch.setattr(config, "NEUTRAL_DIR", str(tmp_path / "no-repo"), raising=False)


@every_test
def _isolate_jobs_dir(tmp_path, monkeypatch):
    """`claude_run.JOBS_DIR` 을 항상 임시로 돌린다 — `tracker.DB_PATH` 와 같은
    계약이고, `_isolate_dispatch_run_claude` 와 같은 이유로 **루트**에 둔다.

    기본값은 라이브 `~/.claude/jobs`(542개, **돌고 있는 세션들의 state.json —
    이 세션 자신의 것 포함**)다. `rename_session(bg, no)`·`strip_issue_tag(bg)`
    를 3번째 인자 없이 부르면 그대로 그 파일들을 갈아 끼운다.

    파일 단위로 두면 안 되는 이유는 이 클래스의 근본 결함 그대로다 — "새 파일이
    잊으면 뚫린다". 처음엔 `test_session_link.py` 안의 autouse 였는데(이미 한 번
    새어 나간 뒤에 세운 것이다: 떼기가 이름을 고치게 되자 `jobs_dir` 을 안 주던
    기존 테스트가 곧장 라이브 경로를 두드렸다), 이슈 #378 로 도달면이 **콘솔
    라우트**가 됐다 — `/issues/<N>/attach-form`·`issues._attach_core`·
    `handle_attach_form` 을 지나가는 어떤 새 테스트 파일이든 라이브로 쓴다.
    `jobs_dir=` 를 명시하는 테스트는 그대로 이긴다.

    디렉토리를 **미리 만들지 않는다** — `tmp_path` 에 아무것도 안 늘었음을 재는 그물이
    이미 있다(`test_rename_rejects_invalid_bg_id`, 호출 전후 목록 비교 — `_isolate_session_chat`
    이 만드는 빈 레지스트리 폴더는 호출 전에 이미 있으니 그 그물에 안 걸린다). 없는 경로는
    읽기 실패로 떨어지고 그게 이 함수들의 정상 갈래다."""
    monkeypatch.setattr(claude_run, "JOBS_DIR", str(tmp_path / "jobs"))
    # 보관 자리(`claude_run.jobs_archive_dir`, 이슈 #2134)는 잡 폴더 옆(`tmp_path/jobs-archive`)에서 나온다 —
    # 부르는 셸에 env 가 서 있으면 그 값이 이겨 라이브 보관 자리를 읽으므로 지운다.
    monkeypatch.delenv("WATCHDOG_CLAUDE_JOBS_ARCHIVE", raising=False)


@every_test
def _isolate_sweep_paths(tmp_path, monkeypatch):
    """tracker.DB_PATH 와 같은 이유 — 자동 정리(2026-08-24)가 쓰는 두 자리를
    라이브 `~/.watchdog/` 에서 뗀다.

    **실측으로 잡힌 오염이다**: `bin/issue-close --keep-session` 갈래를 지나가던
    기존 테스트가 진짜 `~/.watchdog/sweep-keep/bbbbbbbb` 를 남겼고, 그 표식은
    라이브 배치의 자동 정리를 그 id 에 대해 **영구히** 막는다. config 를 먼저
    패치해야 뒤이어 로드되는 `bin/issue-close`(모듈 전역 바인딩)가 임시 경로를
    든다."""
    monkeypatch.setattr(config, "SWEEP_KEEP_DIR", str(tmp_path / "sweep-keep"))
    monkeypatch.setattr(config, "SWEEP_STATE_PATH",
                        str(tmp_path / "sweep-state.json"))
    # 정지 예약 로그(이슈 #692)도 같은 이유로 뗀다 — 테스트가 셸 스크립트를
    # 실제로 돌리므로, 안 떼면 라이브 `~/.watchdog/issue-close-stop.log` 에
    # 가짜 STOP 줄이 섞여 사후 추적이 오염된다.
    monkeypatch.setattr(config, "STOP_LOG_PATH",
                        str(tmp_path / "issue-close-stop.log"))
    monkeypatch.setattr(batch, "SWEEP_KEEP_DIR", str(tmp_path / "sweep-keep"))
    monkeypatch.setattr(batch, "SWEEP_STATE_PATH",
                        str(tmp_path / "sweep-state.json"))


@every_test
def _isolate_reports_dir(tmp_path, monkeypatch):
    # 이슈 삭제가 리포트 파일 디렉터리를 통째로 지운다(issues.handle_delete →
    # issue_report.delete_all_files). 격리하지 않으면 기존 삭제 테스트가 라이브
    # ~/.watchdog/reports/<id> 를 지운다 — 조회가 아니라 **파괴**라 더 급하다.
    monkeypatch.setattr(issue_report, "REPORTS_DIR", str(tmp_path / "reports-test"))


@every_test
def _isolate_files_dir(tmp_path, monkeypatch):
    # 첨부(이슈 #70 4항)도 같은 이유 — 격리 없인 업로드 테스트가 라이브
    # ~/.watchdog/files 에 쓰고, 삭제 테스트가 그걸 지운다.
    monkeypatch.setattr(issue_file, "FILES_DIR", str(tmp_path / "files-test"))
    monkeypatch.setattr(project_file, "FILES_DIR",
                        str(tmp_path / "project-files-test"))
    # 음성 메시지 소리(이슈 #20346) — 첨부 삭제 길이 소리 폴더도 지운다. 안 막으면 라이브 ~/.watchdog/voice 를 지운다.
    monkeypatch.setattr(voicefile, "ROOT", str(tmp_path / "voice-test"))
    monkeypatch.setattr(config, "VOICE_PRUNE_STATE_PATH", str(tmp_path / "voice-prune-state-test.json"))


@every_test
def _isolate_session_chat(tmp_path, monkeypatch):
    """이슈 화면 세션 대화(이슈 #769 → #807) — 레지스트리·기록 폴더를 임시로 돌린다.

    `peersock`·`transcript` 는 `WATCHDOG_CLAUDE_SESSIONS`·`WATCHDOG_CLAUDE_PROJECTS` 를
    **호출 때마다** 읽으므로 환경변수로 돌린다. 격리 없이 대화 테스트가 조회하면 라이브
    `~/.claude` 를 읽는다. `WATCHDOG_CODE_INBOX` 는 `codesend`(/code 우편) 테스트가 기대는
    줄이라 남긴다 — test_codeinbox·test_codesend 는 파일마다 막지만 "새 파일이 잊으면
    뚫린다"(위 `_no_real_agents_query` 문단). 레지스트리 폴더는 빈 채로 만들어 둔다 —
    `sessguard` 가 폴더 없음을 "못 물어봤다"로 거절해서(이슈 #841) 안 만들면 발사를 지나는
    테스트 전부가 가드에 막힌다. 그 폴더가 `tmp_path` 안에 서므로 `tmp_path` 목록을 재는
    테스트(`test_rename_rejects_invalid_bg_id` 같은 것)는
    「비어 있다」 대신 호출 전후 목록을 비교한다.

    이어 깨우기 자리(`sessionchat._waking`, 최종 리뷰 I-3)도 테스트마다 비운다 — 모듈 전역이라
    한 테스트의 성공이 남긴 60초 유예가 같은 sid 를 쓰는 다음 테스트(다른 파일 포함)의 이어
    깨우기를 409 로 막는다."""
    monkeypatch.setenv("WATCHDOG_CODE_INBOX", str(tmp_path / "code-inbox"))
    monkeypatch.setenv("WATCHDOG_CLAUDE_SESSIONS", str(tmp_path / "sessions"))
    # 빈 레지스트리 폴더를 만든다(이슈 #841) — `sessguard` 는 폴더가 없으면 "못
    # 물어봤다"로 거절한다(fail-closed). 없는 채로 두면 발사를 지나는 테스트 전부가
    # 가드에 막힌다. 산 세션이 필요한 테스트는 이 폴더에 파일을 쓴다(helpers.write_session).
    (tmp_path / "sessions").mkdir(exist_ok=True)
    monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(tmp_path / "projects"))
    # 멈춤 표식·cap 자리(이슈 #2112 판 2) — 격리 없이 SessionStart 훅 시험이 라이브 session-ctl 에 cap 을 쓴다.
    monkeypatch.setenv("WATCHDOG_SESSION_CTL", str(tmp_path / "session-ctl"))
    # 잡 폴더(`claude_run.jobs_dir`) — env 가 계정 문맥(`claudedirs`)보다 먼저라 계정 문맥 안에서 부르는 길도 라이브 잡 폴더를 안 읽는다.
    monkeypatch.setenv("WATCHDOG_CLAUDE_JOBS", str(tmp_path / "jobs"))
    monkeypatch.setattr(sessionchat, "_waking", {})


# 시험이 상태 뿌리를 돌리기 전의 거울 자리 — 운영의 것이다
_LIVE_MIRROR = mirror.root()


@every_test
def _isolate_mirror(tmp_path, monkeypatch):
    """다른 PC 의 거울(이슈 #20676) — `sessguard`·`transcript`·`dispatch.agents` 가 부를 때마다 읽는다. 안 막으면 이 PC 에 거울이 선 날부터
    그 세션들이 시험의 산 목록에 섞인다. `WATCHDOG_HOME` 이나 `HOME` 을 돌린 시험은 그 자리의 거울을 본다."""
    real = mirror.root
    monkeypatch.setattr(mirror, "root", lambda: r if (r := real()) != _LIVE_MIRROR else str(tmp_path / "no-mirror"))


@every_test
def _isolate_secret_dir(tmp_path, monkeypatch):
    """비밀값 폴더(이슈 #20726, `secretstore.root`)를 임시로 돌린다 — 안 돌리면 그 자리를 찾는 시험이 진다.
    env 라 자식 프로세스(`bin/secret-run`)에도 닿는다."""
    monkeypatch.setenv("WATCHDOG_SECRET_DIR", str(tmp_path / "secret-in"))


@every_test
def _isolate_rules(tmp_path, monkeypatch):
    """규칙 화면(이슈 #20293) — 가짜 홈과 배포 자리를 없는 임시 경로로 돌린다. 안 돌리면 `/rules` 를 지나는 시험(화면 그물·폰 위쪽
    그물)이 라이브 `~/.claude` 와 배포 사본을 읽는다. `rules.paths()` 가 부를 때마다 읽으므로 env 로 돌린다."""
    monkeypatch.setenv("WATCHDOG_RULES_HOME", str(tmp_path / "rules-home"))
    monkeypatch.setenv("WATCHDOG_RULES_DEPLOY", str(tmp_path / "rules-deploy"))


@every_test
def _isolate_sessionwake(monkeypatch):
    """깨우기 일(이슈 #2112 설계 5.8, `sessionwake`) — 일 목록을 테스트마다 비우고, 기본 spawn(데몬 스레드)을 기록만 하는
    가짜로 바꾼다(F3). 진짜 스레드는 30분 상한까지 0.5초마다 레지스트리·DB 를 두드리며 다음 테스트의 임시 DB 를 잡는다.
    돌려주는 목록에 spawn 이 받은 함수가 쌓인다 — 일 몸통을 재는 테스트는 그것을 부르거나 `spawn=` 을 명시한다."""
    spawned = []
    monkeypatch.setattr(sessionwake, "_jobs", {})
    monkeypatch.setattr(sessionwake, "_spawn", spawned.append)
    return spawned


@every_test
def _isolate_coord_console_flag(monkeypatch):
    """조정자 호출은 콘솔 프로세스에서만 돈다(이슈 #841, `coord.IN_CONSOLE` — 콘솔 `main()` 이 켠다).
    기동 그물(test_console 이 `console.main()` 을 부른다)이 켠 표지가 뒤 테스트로 새면, 콘솔 밖
    갈래를 재는 테스트가 조정자를 부른다 — 테스트마다 꺼진 값에서 시작한다. 콘솔 갈래를 재는
    테스트는 제 몸에서 다시 켠다."""
    import coord
    monkeypatch.setattr(coord, "IN_CONSOLE", False)


@every_test
def _isolate_cache_dir(tmp_path, monkeypatch):
    # tracker 와 같은 이유 — fragment 렌더가 캐시를 읽는 경로가 생겨(2026-08-14),
    # 격리 없인 테스트가 라이브 ~/.watchdog/cache 를 읽고 쓴다.
    monkeypatch.setattr(cache, "CACHE_DIR", str(tmp_path / "cache-test"))
    # 폴더만 바꾸면 테스트 경계를 넘는 길이 둘 남는다(이슈 #2135). ① 백그라운드 갱신(`cache._refresh_async`)은 저장할 때
    # `CACHE_DIR` 을 다시 읽어서, 테스트가 끝난 뒤 끝난 스레드는 **다음 테스트의** 폴더에 앞 테스트의 값을 쓴다 — 이슈 상세를
    # 그린 테스트 뒤에 오는 테스트가 세션 목록을 「모으는 중」이 아니라 「안다」로 읽어 머리 줄에 「1회차 … 종료됨」이 섰다.
    # 그래서 테스트 끝에 그 테스트가 건 갱신 스레드를 기다린다(폴더가 아직 그 테스트 것일 때 — 이 픽스처의 뒷정리는
    # monkeypatch 되돌림보다 먼저 돈다). ② 갱신 중 표지·실패 수·세대(`_INFLIGHT`·`_FAILS`·`_GEN`)는 프로세스 기억이라
    # 앞 테스트의 「갱신 중」이 뒤 테스트의 갱신을 막고 실패 수가 「모으지 못했다」로 번진다 — 테스트마다 새로 둔다.
    monkeypatch.setattr(cache, "_INFLIGHT", set())
    monkeypatch.setattr(cache, "_FAILS", {})
    monkeypatch.setattr(cache, "_GEN", {})
    monkeypatch.setattr(cache, "_START", {})
    yield
    _join_cache_refreshes()


def _join_cache_refreshes(timeout=10.0):
    """살아 있는 백그라운드 캐시 갱신 스레드(`cache-swr-<키>`)와 코드 판 풀기·지우기 스레드(`code-snap-…`, 이슈 #20668)를 합쳐 `timeout` 초까지 기다린다. 넘으면 그대로 둔다 —
    일부러 막힌 갱신을 재는 테스트를 스위트 전체가 기다리게 하지 않는다."""
    import threading
    import time
    end = time.monotonic() + timeout
    for t in threading.enumerate():
        if t.name.startswith(("cache-swr-", "code-snap-")) and t is not threading.current_thread():
            t.join(max(0.0, end - time.monotonic()))


@every_test
def _isolate_sinks(monkeypatch):
    """실 발송처(Discord·웹 푸시 등)로 나가는 길을 끊는다 — 테스트가 폰을 울리면 안 된다.

    tracker.DB_PATH 와 같은 이유이자 더 나쁜 쪽이다: DB 오염은 파일에 남아
    나중에 발견되지만, 발행은 **되돌릴 수 없다**. 2026-08-19 저녁 실측 —
    `test_batch.py` 가 발송을 안 막은 채 실패 시나리오를 돌려
    "배치 실패" 알림 20 건(4 회 × 5 건)이 진짜 폰으로 갔고, 본문이
    가짜 시각(목 09:00)으로 돈 잡이라 08:30 잡이 20:35 에 실패한 것처럼
    읽혔다. 발송을 관찰하려는 테스트는 `helpers.capture_notes` 로 제 몸에서
    다시 setattr 하면 된다(테스트 안 monkeypatch 가 이 autouse 보다 나중에
    걸려 이긴다).

    막는 자리는 `notify._dispatch` 다(이슈 #949) — 켠 발송처 모두가 그 뒤에 있다."""
    monkeypatch.setattr(notify, "_dispatch", lambda note: True)
    # 발송처 지연 등록도 「이미 했다」로 둔다 — 머지 워커 진입점이 미리 싣는다(`notify.preload_sinks`, 이슈 #2378). 안 막으면
    # `merge_worker.main` 을 부르는 테스트가 이 머신의 진짜 플러그인을 테스트 프로세스 표에 싣는다. 재는 테스트는 제 몸에서 되돌린다.
    monkeypatch.setattr(notify, "_SINKS_LOADED", True)
    # 거두기(이슈 #2354)도 되돌릴 수 없는 발신이다 — 거두기 함수 표를 테스트마다 비운다. 콘솔 적재가
    # 플러그인의 진짜 거두기 함수(웹 푸시 `wpsend.clear`)를 이 표에 넣을 수 있으므로
    # 모듈 속성을 막아서는 안 덮인다. 거두기를 재는 테스트는 제 몸에서 채운다.
    monkeypatch.setattr(notify, "_CLEARERS", {})
    # 해소 판정 표(이슈 #2355)도 테스트마다 비운다 — 콘솔 적재가 넣은 개인 플러그인 판정이 이 머신의 계정 상태 파일을
    # 읽어 거두기 판정 시험이 머신에 따라 갈리지 않게. 판정을 재는 테스트는 제 몸에서 넣는다.
    monkeypatch.setattr(notify, "_RESOLVERS", {})
    # 화면 머리 경고 띠(이슈 #1108)의 판정도 막는다 — 진짜 `sink_health` 는 이 머신의 웹훅 파일과
    # site.toml 발송처를 읽고 플러그인 발송처를 지연 등록한다. 기본은 「정상」(띠 없음)이라 화면
    # 테스트가 머신에 따라 갈리지 않는다. 띠를 재는 테스트는 `helpers._REAL_SINK_HEALTH` 로 되돌린다.
    monkeypatch.setattr(notify, "sink_health", lambda conn, now=None: None)


@every_test
def _isolate_instance_peers(monkeypatch):
    """다른 관제소 벌 원장 읽기(`instowner.foreign_owned`, 이슈 #20204 판 3)를 빈 집합으로 막는다.

    진짜 함수는 진짜 HOME 의 벌 목록(`~/.config/watchdog/instances.toml`)과 기본 뿌리 site.toml, 다른 벌 `tracker.db` 를
    읽는다 — 읽기 전용이어도 벌 목록을 둔 머신에서는 하루 정리·세션 목록 시험의 결과가 머신에 따라 갈린다. 벌 가르기를
    재는 시험은 임시 HOME 을 두고 `helpers._REAL_FOREIGN_OWNED` 로 되돌린다."""
    import instowner
    monkeypatch.setattr(instowner, "foreign_owned", lambda days=7, home=None: set())


@every_test
def _isolate_dispatch_run_claude(monkeypatch):
    """실 세션 발사(ssh)로 나가는 길을 항상 끊는다 — fail closed 스텁.

    `_isolate_sinks` 와 같은 급의 위험이다: 발행은 되돌릴 수 없고, 세션 발사는
    그보다 더하다(떠 버린 에이전트가 도구를 쥐고 스스로 움직인다). 2026-08-20
    실측 사고 — merge_worker.launch_repair 를 실 구현으로 채운 뒤, 이 안전장치
    없이 `test_merge_queue.py` 한 파일만 개별 monkeypatch 로 막았더니 "바로 옆"
    `test_merge_worker.py` 는 막았지만 그 계열 테스트가 늘어나는 걸 막을 방법이
    없었다 — 결국 새 테스트 파일 하나가 실제로 `localhost` 로 ssh 발사를 태워
    진짜 백그라운드 Claude 세션(`merge-feature`)이 떴다. 개별 파일 단위 안전장치는
    "새 파일이 잊으면 뚫린다"는 이 클래스의 근본 결함을 못 막는다 — `_isolate_sinks`
    가 이미 말하는 그 이유("개별 테스트가 monkeypatch 를 잊어도") 그대로 루트에
    있어야 한다.

    기본값은 **호출을 기록하고 조용히 성공한 것처럼 보이는 무해한 튜플**을
    돌려주는 스텁이다 — 진짜 함수로 통과시키지 않는다(fail closed). 발사
    자체를 검증하려는 테스트(예: test_dispatch.py 의 run_claude 단위 테스트)는
    이 스텁을 자기 파일에서 진짜 함수로 되돌리면 된다(`_REAL_RUN_CLAUDE`
    참조) — 그 파일들은 `dispatch.subprocess.run` 을 따로 막으므로 실 ssh
    위험이 없다.

    `resume_claude`(이슈 #746 P23)도 같은 급이다 — `claude --bg --resume` 도
    실 세션을 깨우는 ssh 다. 반환 모양은 run_claude 와 다르다((ok, 출력)
    2-튜플)라 별도 스텁을 쓴다."""
    calls = []

    def _stub(*args, **kwargs):
        calls.append((args, kwargs))
        return ("stub", 0, "backgrounded · deadbeef · stub")

    def _stub_resume(*args, **kwargs):
        calls.append((args, kwargs))
        return (True, "stub")

    monkeypatch.setattr(dispatch, "run_claude", _stub)
    monkeypatch.setattr(dispatch, "resume_claude", _stub_resume)
    return calls


@every_test
def _isolate_launch_lock(tmp_path, monkeypatch):
    """띄우기 잠금(`sessguard._launch_lock`, 이슈 #20910)을 시험마다 제 자리로 — 모든 띄우기가 이 파일을 연다. 절대경로라 `WATCHDOG_HOME` 을 돌린 시험에서도 이긴다."""
    monkeypatch.setattr(sessguard, "LAUNCH_LOCK", str(tmp_path / "launch.lock"))


@every_test
def _isolate_issue_summary(monkeypatch):
    """요약설명(이슈 #552)의 실 호출과 스레드 발사를 끊는다 — fail closed.

    `_run` 은 ssh 로 진짜 `claude -p` 를 부른다(계정 사용량·비용). `_spawn` 은 그걸
    부를 데몬 스레드를 띄운다. `_isolate_dispatch_run_claude` 와 같은 급이라
    루트에 둔다 — 파일마다 막으면 "새 파일이 잊으면 뚫린다".

    `_spawn` 스텁은 호출만 기록한다(스레드 없음) — 발사를 재는 테스트가 이
    fixture 를 인자로 받아 목록을 본다. `_run` 스텁은 `pytest.fail` 이다:
    `run_job` 의 마지막 그물(`except Exception`)이 RuntimeError 를 error 행으로
    흡수해 테스트가 초록으로 지나가기 때문이다(google 플러그인 `tests/isolate.py` 의
    calsync 격리와 같은 이유). 진짜 스레드를 재는 테스트는 `_REAL_SUMMARY_SPAWN` 을 쓴다."""
    calls = []
    monkeypatch.setattr(issue_summary, "_spawn",
                        lambda sid, iid, model: calls.append((sid, iid, model)))

    def _refuse(argv, stdin_text):
        pytest.fail("issue_summary._run 이 주입 없이 불렸다 — 테스트는 claude 를 "
                    "안 탄다. run_job(..., run=...) 을 넘겨라.")
    monkeypatch.setattr(issue_summary, "_run", _refuse)
    return calls


@every_test
def _isolate_issue_triage(tmp_path, monkeypatch):
    """이슈 분류기(이슈 #703)의 실 호출과 자식 유닛 발사를 끊는다 —
    fail closed. `_isolate_issue_summary`·`_isolate_merge_worker_spawn` 과
    같은 급이라 루트에 둔다 — 파일마다 막으면 "새 파일이 잊으면 뚫린다".

    `LOG_PATH` 도 임시 경로로 돌린다(`_isolate_gatelog_dir` 와 같은 계약) —
    `_spawn` 의 진짜 구현을 직접 재는 테스트(`_REAL_ISSUE_TRIAGE_SPAWN` 사용)
    가 `os.makedirs(os.path.dirname(LOG_PATH), ...)` 를 실행하는데, 이걸
    안 막으면 라이브 `~/.watchdog/` 에 디렉터리를 만든다.

    `issue_triage._spawn` 은 `systemd-run --user --collect` 로 **진짜 자식
    유닛**을 detach 해서 띄운다(스레드도 setsid+Popen 도 아닌 이유는
    issue_triage.py 모듈 머리말) — 스텁 없이 두면 `batch.run_due` 를 돌리는
    테스트가 08:10 격자를 지날 때마다(그 격자는 day-open 과 같아 이미 다른
    테스트가 지나간다) 진짜 `systemd-run --user --unit=watchdog-issue-triage
    … python3 issue_triage.py --ids …` 를 띄워 라이브 DB 를 만지고 진짜
    `claude -p` 를 부를 수 있다. `_spawn` 스텁은 넘어온 id 목록만 기록하고
    `(True, "스텁")` 을 돌려준다(진짜 유닛은 안 뜬다) — `run_batch` 가
    `_spawn` 의 반환값을 `(ok, detail)` 로 그대로 풀어 쓰므로 스텁도 같은
    모양을 맞춘다. `_run` 스텁은 `pytest.fail` 이다 — `run_job` 의 마지막
    그물(`except Exception`)이 흡수해 테스트가 초록으로 지나가는 것을 막는다
    (`_isolate_issue_summary` 와 같은 이유). 자식 프로세스의 진입점
    (`_main`/`_run_all`)을 직접 재는 테스트는 이 스텁을 자기 파일에서
    되돌리면 된다."""
    monkeypatch.setattr(issue_triage, "LOG_PATH",
                        str(tmp_path / "issue-triage-test.log"))
    calls = []

    def _stub(ids):
        calls.append(list(ids))
        return True, "스텁"
    monkeypatch.setattr(issue_triage, "_spawn", _stub)

    def _refuse(argv, stdin_text):
        pytest.fail("issue_triage._run 이 주입 없이 불렸다 — 테스트는 claude 를 "
                    "안 탄다. run_job(iid, run=...) 을 넘겨라.")
    monkeypatch.setattr(issue_triage, "_run", _refuse)
    return calls


@every_test
def _isolate_issuemap_names(tmp_path, monkeypatch):
    """「전체 지도 이름 짓기」(이슈 #20806)의 실 호출과 자식 유닛을 끊는다 — fail closed. 까닭은 `_isolate_issue_triage` 와 같다:
    `batch.run_due` 를 돌리는 시험이 05:10 을 지나면 진짜 자식이 뜨고 진짜 `claude -p` 를 부를 수 있다. `_spawn` 대역은 불린
    횟수만 적는다."""
    monkeypatch.setattr(issuemap_names, "LOG_PATH", str(tmp_path / "map-names-test.log"))
    monkeypatch.setattr(issuemap_names, "LOCK_PATH", str(tmp_path / "map-names-test.lock"))
    calls = []

    def _stub():
        calls.append("spawn")
        return True, "스텁"
    monkeypatch.setattr(issuemap_names, "_spawn", _stub)

    def _refuse(argv, stdin_text, limit=None):
        pytest.fail("issuemap_names._run 이 주입 없이 불렸다 — 시험은 claude 를 안 탄다. name_places(run=...) 을 넘겨라.")
    monkeypatch.setattr(issuemap_names, "_run", _refuse)
    return calls


@every_test
def _isolate_worktree_archive(tmp_path, monkeypatch):
    # 격리 없이 두면 prune 이 라이브 ~/.watchdog/worktree-archive 를 지운다 —
    # 조회가 아니라 파괴다(_isolate_reports_dir 과 같은 논거).
    monkeypatch.setattr(worktree_archive, "ARCHIVE_DIR",
                        str(tmp_path / "worktree-archive-test"))


@every_test
def _isolate_state_backup(tmp_path, monkeypatch):
    """상태 백업이 담고 **지우는** 자리를 라이브에서 뗀다(이슈 #531).

    `_isolate_worktree_archive` 와 같은 논거 그대로다 — `state_backup.prune` 이
    하는 일은 오직 `shutil.rmtree` 라, 격리를 잊은 테스트가 한 번 지나가면
    라이브 `~/.watchdog/backup` 의 스냅샷이 사라진다. 조회가 아니라 파괴다.

    담는 쪽도 격리가 필요하다: `backup()` 은 `tracker.DB_PATH`·
    `issue_file.FILES_DIR` 을 **호출 시점에** 읽으므로(그 모듈의 `sources()`)
    위의 `_isolate_tracker_db`·`_isolate_files_dir` 이 이미 원본을 임시로
    돌려놓지만, **목적지와 얼어붙은 이력 트리는 이 픽스처 말고는 아무도 안
    막는다.**"""
    monkeypatch.setattr(state_backup, "BACKUP_DIR",
                        str(tmp_path / "backup-test"))
    # 얼어붙은 이력 트리(이슈 #1096) — 쓰던 잡이 143 으로 가 이 경로를 든 다른 모듈이
    # 없으니, 안 막으면 시드가 라이브 `~/.watchdog/nightly`·`docs-stale` 에 파일을 떨군다.
    monkeypatch.setattr(state_backup, "NIGHTLY_DIR", str(tmp_path / "nightly-test"))
    monkeypatch.setattr(state_backup, "DOCS_STALE_DIR", str(tmp_path / "docs-stale-test"))


@every_test
def _isolate_selfcheck(tmp_path, monkeypatch):
    """핵심 자체 점검(`selfcheck`, 이슈 #1051)의 상태·결과 파일을 라이브에서 떼고, 사용자 매니저에 묻는
    `systemctl --user show` 를 「못 읽음」(None) 스텁으로 덮는다. `tick.main` 을 지나가는 테스트가 라이브
    `~/.watchdog/selfcheck*.json` 을 덮거나 진짜 백업 유닛 상태로 판정하면 결과가 머신 상태에 매인다.
    그 함수 자체를 재는 `tests/test_selfcheck.py` 는 수집 시점의 진짜 구현을 붙잡아 쓴다."""
    import selfcheck
    monkeypatch.setattr(config, "SELFCHECK_STATE_PATH", str(tmp_path / "selfcheck-state-test.json"))
    monkeypatch.setattr(config, "SELFCHECK_SNAPSHOT_PATH", str(tmp_path / "selfcheck-test.json"))
    monkeypatch.setattr(selfcheck, "unit_status", lambda unit: None)
    monkeypatch.setattr(selfcheck, "OPS_LOG", str(tmp_path / "ops.log"))      # 느려짐 점검이 읽는 이동 기록(이슈 #20671)


@every_test
def _isolate_pcs_state(tmp_path, monkeypatch):
    """PC 등록부(`pcs`, 이슈 #20228)의 표본 파일을 라이브 `~/.watchdog/pcs.json` 에서 뗀다. ssh 키·실행 파일도 없는 임시 자리로
    돌린다 — 키 파일이 없으면 `pcs.call` 이 ssh 를 안 띄우고(`nokey`), 키를 만들어 준 시험도 없는 실행 파일이라 진짜 ssh 에 못 닿는다.
    무거운 실행 보내기(`pcrun`, 판 3)의 이 머신 잠금과 원격 끄기 표지도 임시 자리로 — 라이브 잠금을 쥐지 않는다."""
    monkeypatch.setattr(config, "PCS_STATE_PATH", str(tmp_path / "pcs-test.json"))
    monkeypatch.setattr(config, "PC_SSH_KEY", str(tmp_path / "no-pc-key"))
    monkeypatch.setattr(config, "PC_SSH_BIN", str(tmp_path / "no-pc-ssh"))
    monkeypatch.setenv("WATCHDOG_PC_ADDR", str(tmp_path / "pc-addr-test.json"))
    monkeypatch.setattr(config, "PCRUN_SLOT_DIR", str(tmp_path / "pcrun-slots-test"))
    monkeypatch.setenv("WATCHDOG_PCRUN_SLOTS", str(tmp_path / "pcrun-slots-test"))      # 시험이 띄운 자식도 라이브 `heavy.lock` 을 안 기다린다
    monkeypatch.setattr(config, "PCRUN_OFF", str(tmp_path / "pcrun-off-test"))


@every_test
def _isolate_retention(tmp_path, monkeypatch):
    """보관 정책 대장(`retention`, 이슈 #2325)의 측정 기록·전이 상태를 라이브에서 떼고, 유닛 마지막 실행 시각(서비스 종료·타이머 발동)을 묻는
    `systemctl --user show` 를 「못 읽음」(None) 스텁으로 덮는다. `selfcheck.gather` 를 지나가는 테스트가 라이브
    `~/.watchdog/retention/measure.jsonl` 을 읽으면 결과가 머신 상태에 매인다."""
    import retention
    d = tmp_path / "retention-test"
    monkeypatch.setattr(config, "RETENTION_DIR", str(d))
    monkeypatch.setattr(config, "RETENTION_LOG_PATH", str(d / "measure.jsonl"))
    monkeypatch.setattr(config, "RETENTION_STATE_PATH", str(tmp_path / "retention-state-test.json"))
    monkeypatch.setattr(retention, "unit_timestamp", lambda unit, prop, run=None: None)
    import retention_clean
    monkeypatch.setattr(retention_clean, "SPAWN", lambda argv, unit: (True, ""))
    monkeypatch.setattr(retention_clean, "unit_alive", lambda unit: False)


@every_test
def _isolate_tmpsweep(tmp_path, monkeypatch):
    """임시 폴더 정리(`tmpsweep`, 이슈 #20354)의 뿌리·기록·잠금을 진짜 `/tmp` 와 라이브에서 떼고(뿌리는 만들지 않는다), 자리는 늘 넉넉하게,
    docker 는 없는 것으로 둔다 — 시험 결과가 이 머신의 빈 자리와 컨테이너에 매이지 않게."""
    import tmpsweep
    monkeypatch.setattr(tmpsweep, "ROOT", str(tmp_path / "tmpsweep-root"))
    monkeypatch.setattr(config, "TMP_SWEEP_LOG_PATH", str(tmp_path / "tmp-sweep-test.jsonl"))
    monkeypatch.setattr(config, "TMP_SWEEP_LOCK", str(tmp_path / "tmp-sweep-test.lock"))
    monkeypatch.setattr(tmpsweep, "room", lambda path: (1 << 40, 1 << 40))
    monkeypatch.setattr(tmpsweep, "_docker_bin", lambda: None)


@every_test
def _isolate_usage_db(tmp_path, monkeypatch):
    """토큰 사용량 DB(`usagescan`, 이슈 #20436)를 라이브 `~/.watchdog/usage.db` 에서 뗀다."""
    monkeypatch.setattr(config, "USAGE_DB_PATH", str(tmp_path / "usage-test.db"))


@every_test
def _isolate_app_console_id(tmp_path, monkeypatch):
    """폰 앱 콘솔 표지 파일(`applink`, 이슈 #20594)을 라이브 `~/.watchdog/app-console-id` 에서 뗀다 — `set_push` 를 부르는 시험이 운영 표지를
    덮어 산 콘솔의 알림이 끊기지 않게."""
    monkeypatch.setattr(config, "APP_CONSOLE_ID_PATH", str(tmp_path / "app-console-id-test"))


@every_test
def _isolate_firebase_key(tmp_path, monkeypatch):
    """폰 앱 직접 보내기 키(`config.FIREBASE_KEY`, 이슈 #20594 판 2)를 라이브 `~/.watchdog/firebase-key.json` 에서 뗀다 — 이 PC 에 진짜 키가
    있어도 시험이 그것을 읽거나 그 키로 진짜 폰에 보내지 않게. 키가 있는 쪽을 재는 시험은 `applink.SENDER` 를 대역으로 갈아 끼운다."""
    path = str(tmp_path / "firebase-key-test.json")                  # 없는 파일 — 직접 보내기는 꺼진 채로 시작한다
    monkeypatch.setattr(config, "FIREBASE_KEY", path)
    monkeypatch.setenv("WATCHDOG_FIREBASE_KEY", path)                # 새로 import 하거나 reload 하거나 자식 프로세스를 띄워도 라이브 키로 풀리지 않게
    applink = sys.modules.get("applink")
    if applink is not None:                                           # 이미 실렸으면 모듈에 하나인 보내개를 갈아 끼운다
        import fcm
        monkeypatch.setattr(applink, "SENDER", fcm.Sender(path))


@every_test
def _isolate_app_push_key(tmp_path, monkeypatch):
    """관제소의 웹 푸시 키(`config.APP_PUSH_KEY`, 이슈 #20775)를 라이브 `~/.watchdog/app-push-key.pem` 에서 뗀다 — 시험이 운영 키를 읽거나
    바꾸거나 그 키로 진짜 폰에 보내지 않게."""
    path = str(tmp_path / "app-push-key-test.pem")                   # 없는 파일 — 꺼진 채로 시작한다
    monkeypatch.setattr(config, "APP_PUSH_KEY", path)
    monkeypatch.delenv("WATCHDOG_APP_PUSH_KEY", raising=False)
    applink = sys.modules.get("applink")
    if applink is not None:                                           # 이미 실렸으면 모듈에 하나인 보내개를 갈아 끼운다
        import wppush
        monkeypatch.setattr(applink, "WP_SENDER", wppush.Sender(path))


@every_test
def _isolate_acct_room(tmp_path, monkeypatch):
    """계정 여유 스냅숏(`acctroom`, 이슈 #20259)을 라이브 `~/.watchdog/acct-room.json` 에서 뗀다 —
    라이브 스냅숏이 기준을 넘으면 자동 발사 시험이 막힌다."""
    monkeypatch.setattr(config, "ACCT_ROOM_PATH", str(tmp_path / "acct-room-test.json"))
    monkeypatch.setattr(config, "ACCT_SWITCH_PATH", str(tmp_path / "acct-switch-test.jsonl"))   # 계정 전환 기록(이슈 #20436)
    monkeypatch.setattr(config, "ACCT_ROOM_LOG_PATH", str(tmp_path / "acct-room-log-test.jsonl"))   # 계정 표본 기록(이슈 #20511)
    monkeypatch.setattr(config, "PACE_LOG_PATH", str(tmp_path / "pace-log-test.jsonl"))            # 처리량 단계 이력(이슈 #20511 판 2)
    monkeypatch.setattr(config, "LIMIT_WAKE_PATH", str(tmp_path / "limit-wake-test.json"))   # 깨운 기록(이슈 #20275)
    monkeypatch.setattr(config, "LIMIT_CARD_PATH", str(tmp_path / "limit-card-test.json"))   # 한도 알림 카드 판(이슈 #20290)


@every_test
def _isolate_merge_worker_spawn(monkeypatch):
    """`merge_queue.spawn_worker` 로 나가는 실 프로세스 발사를 항상 끊는다 —
    fail closed 스텁.

    `_isolate_dispatch_run_claude` 와 같은 급의 위험이자 같은 이유다: 자동
    모드 기본값(이슈 #113 태스크 9) 때문에 `merge_queue.handle_request_api` 를
    부르는 거의 모든 등록 테스트가 이제 `spawn_worker()` 를 탄다 — 개별 파일이
    monkeypatch 를 잊으면 `systemd-run` 으로 진짜 `merge_worker.py --drain`
    이 떠 메인 체크아웃의 git 을 만진다(등록 API 가 detach 로 띄우는 게 이
    함수의 목적 그 자체라 개별 테스트가 빠뜨리기 쉽다). 발사 자체를
    검증하려는 테스트는 이 스텁을 자기 파일에서 진짜 함수로 되돌리면 된다."""
    calls = []

    def _stub(repo=None):
        calls.append(1)
        return True

    monkeypatch.setattr(merge_queue, "spawn_worker", _stub)
    return calls


@every_test
def _isolate_repo_job_spawn(monkeypatch):
    """`batch._spawn_repo_job` 의 실 `systemd-run` 발사를 항상 끊는다 — `_isolate_merge_worker_spawn` 과 같은
    급이다(이슈 #1155). 띄운 유닛은 `batch.py --repo-job` 으로 **라이브 DB** 를 연다 — 테스트의 임시 DB 는
    monkeypatch 라 자식에게 안 넘어간다. 발사를 재는 테스트는 제 몸에서 다시 덮거나 진짜 함수를 붙잡아 둔다
    (`tests/test_repo_jobs.py` 의 `_REAL_SPAWN_REPO_JOB`)."""
    calls = []
    monkeypatch.setattr(batch, "_spawn_repo_job",
                        lambda job, slot, sched_id, tip="", **kw: calls.append((job, slot, sched_id)) or True)
    return calls


@every_test
def _fake_launch_cwd(monkeypatch):
    """발사 자리(`repos.launch_cwd`)를 대역으로 세운다(이슈 #1155 Task 10). 진짜 판정은 등록 저장소를 못 풀면
    `NoLaunchRepo` 로 거절하는데, 테스트의 임시 DB 는 등록 행이 0 이다 — 발사를 지나가는 수백 테스트가 모두
    거절 갈래로 빠진다. 등록을 autouse 로 세우면 등록 표가 머지 행 조립(`config.repos`)까지 바꾸므로 판정
    함수만 덮는다(`launch_cwd_open` 도 이것을 부른다). 판정·거절 갈래를 재는 테스트는
    `helpers.launch_from_registry`(진짜 판정 + 등록·묶기)나 `helpers._REAL_LAUNCH_CWD` 로 되돌린다."""
    monkeypatch.setattr(repos, "launch_cwd",
                        lambda conn, issue_id=None, *, repo=None, executor_id="local", claude_json=None:
                        helpers.FAKE_LAUNCH_CWD)


@every_test
def _fake_merge_repos(monkeypatch):
    """머지 저장소 행을 테스트 쪽 가짜 두 행(`helpers.FAKE_MERGE_REPOS`)으로 세운다(4단계 판 A, 이슈 #1084).

    머지 행은 등록 표에서만 오고(P2 #1155 Task 11 — 플러그인 `merge_repos.py` 퇴역) 테스트마다 등록 표는
    빈 임시 DB 다(`_isolate_tracker_db`). 그래서 모든 레인(관제소·프로젝트 플러그인·개인 쪽)의 테스트가 **그 두
    가짜 행만** 본다. 등록 행을 재는 테스트는 자기 임시 DB 에 등록하고 `config.repos_reload()` 로 다시
    조립한다(이 fixture 가 세운 `setitem` 은 그 재조립과 함께 사라진다). 기본 저장소(`MERGE_REPO_DEFAULT`)와 GitHub 슬러그
    표(`gitlog.GH_TO_KEY`·`KEY_TO_GH`)는 import 때 행에서 값을 받으므로 같은 행으로 다시 세운다.
    경로·원격 자리를 덮는 아래 두 격리가 이 fixture 를 인자로 받아 순서를 고정한다."""
    import copy
    import gitlog
    # 앞 테스트가 채운 지연 사전을 버린다 — 등록 행은 테스트마다 다른 임시 DB(`_isolate_tracker_db`)에 있다.
    config.repos_reload()
    rows = copy.deepcopy(helpers.FAKE_MERGE_REPOS)
    for key in list(config.MERGE_REPOS):
        monkeypatch.delitem(config.MERGE_REPOS, key)
    for key, row in rows.items():
        monkeypatch.setitem(config.MERGE_REPOS, key, row)
    default = helpers.FAKE_MERGE_REPO_DEFAULT
    monkeypatch.setattr(config, "MERGE_REPO_DEFAULT", default)
    monkeypatch.setattr(merge_queue, "PUSH_REPO", default)
    gh = {row["github"]: key for key, row in rows.items() if row.get("github")}
    monkeypatch.setattr(gitlog, "GH_TO_KEY", gh)
    monkeypatch.setattr(gitlog, "KEY_TO_GH", {v: k for k, v in gh.items()})
    # 관제소가 든 저장소(이슈 #2294 판 A) — 진짜 값은 등록 행 체크아웃을 git 으로 재는데 가짜 행의 경로는 없는
    # 자리라 늘 `("", "")` 다. 지금 자리의 값으로 세운다. 다른 값을 재는 테스트는 자기가 덮는다. `setattr` 로 세우면 되돌릴 옛 값을
    # 읽다가 `config.__getattr__` 이 시험마다 git 을 세 번 띄운다(이슈 #20770) — 모듈 사전에 바로 놓는다.
    monkeypatch.setitem(vars(config), "SELF_REPO", ("claude", "tools/watchdog"))


@every_test
def _isolate_merge_worker_repo_and_lock(tmp_path, monkeypatch, _fake_merge_repos):
    """`merge_worker` 가 **실 EdgeSquare 메인 체크아웃**과 **실 락 파일**로
    나가는 길을 항상 끊는다 — fail closed.

    `_isolate_dispatch_run_claude`·`_isolate_merge_worker_spawn` 과 같은 급의
    위험이자 같은 논거다(2026-08-20 Task 6 사고의 판정: "파일마다 기억해야
    하면 process 를 타는 세 번째 파일에서 또 터진다"). 저장소 경로를 안 막고
    `process()`/`drain()`/`precheck()` 를 부르는 테스트는 **진짜 develop 에
    `git merge --no-ff`** 를 걸고, 진짜 `bin/esq-test`(수 분짜리 자바 빌드)를
    돌리고, 진짜 워크트리를 `worktree remove --force` 한다. `LOCK_PATH`·`LOCK_DIR` 은
    라이브 워커와 같은 파일을 잡아 진짜 머지 중인 워커를 막거나 그 반대다.
    지금까지는 파일마다 개별 monkeypatch 14곳으로 버텼는데, 그건 새 파일이
    잊으면 그대로 뚫리는 구조다.

    막는 자리는 **`config.MERGE_REPOS` 의 `path` 전부**다(이슈 #170) —
    `merge_worker.REPO` 상수가 있던 자리이자, 이제 워커가 저장소 경로를
    얻는 유일한 곳이다. 등록된 저장소를 하나만 막으면 그 다음에 늘어나는
    저장소가 그대로 뚫린다(이 fixture 가 처음부터 막으려던 실패 모드가
    "파일마다 기억해야 하면 다음 하나에서 또 터진다" 였다). 지금 목록엔
    claude-home 도 있는데, 그건 **이 저장소 자신**이라 안 막으면 테스트가
    자기 체크아웃에 `git merge --no-ff` 를 건다.

    경로는 **없는 곳**을 가리킨다 — 안 막은 테스트가 조용히 뭔가를
    하는 대신 git 실패로 시끄럽게 깨지도록. 진짜 저장소를 쓰려는 테스트는
    자기 파일에서 임시 저장소로 다시 setitem 하면 된다(기존 `repo` 픽스처가
    이미 그렇게 한다 — 그 setitem 이 이 autouse 보다 나중에 걸려 이긴다)."""
    for key in config.MERGE_REPOS:
        monkeypatch.setitem(config.MERGE_REPOS[key], "path",
                            str(tmp_path / f"no-such-repo-fail-closed-{key}"))
    monkeypatch.setattr(merge_worker, "LOCK_PATH",
                        str(tmp_path / "merge-worker-test.lock"))
    # 저장소마다 락·배포 락·세대 표식(이슈 #1538)이 사는 자리 — 옛 단일 락(`LOCK_PATH`, 이행 가드가 들여다본다)과
    # 함께 돌린다. 하나만 돌리면 다른 하나로 라이브 워커와 같은 파일을 잡는다.
    monkeypatch.setattr(merge_worker, "LOCK_DIR", str(tmp_path / "merge-locks-test"))
    # 다리와 받기는 머지 워커를 안 싣고 배포 락의 자리를 스스로 안다(이슈 #20676). 위의 자리를 따라가게 묶는다 — 안 묶으면 타워에서
    # 진짜 배포가 도는 동안 그 시험들이 진다.
    monkeypatch.setattr(pccode, "deploy_lock_path", lambda: merge_worker.deploy_lock_path())
    # 관제소 배포가 끝날 때마다 워커가 읽고 쓰는 수리 기록(이슈 #20121) — 라이브 파일이면 시험이 진짜 수리 칸을 비운다.
    monkeypatch.setattr(mainfix, "DEFAULT_STATE", str(tmp_path / "main-check-test.json"))
    # `main` 이 적는 진입 표식은 모듈 전역이다 — 앞 시험의 값이 다음 시험의 drain 으로 새지 않게.
    monkeypatch.setattr(merge_worker, "_ENTRY_STAMP", None)


@every_test
def _isolate_remote_run(tmp_path, monkeypatch, _fake_merge_repos):
    """실제 원격 호스트에 닿는 Popen 을 막는다. 막는 호스트는 덮기 전의 진짜 설정(노트북 laptop-run)에서 읽은
    `_REAL_REMOTE_HOSTS` 와 트리 안 플러그인의 팀 서버 호스트 `_TEAM_HOSTS` 를 합친 `_GUARD_HOSTS` 다(이슈 #1054).
    선례는 #178 — 테스트가 실제 143 에 실행기를 띄웠다. 원격 게이트(#803)의 설정·킬 스위치·세마포어 자리는 판 6 에서 걷었다 —
    덮을 상수가 없다(킬 스위치 `config.PCRUN_OFF`·잠금 자리 `config.PCRUN_SLOT_DIR` 은 다른 fixture 가 덮는다)."""
    base = tmp_path / "no-remote-run"
    # 세션 안에서 돈 이 스위트가 claude-test 의 main() 을 불러도 타워 설정을 보고 진짜
    # 노트북으로 exec 하지 않게 한다.
    monkeypatch.setenv("LAPTOP_RUN_CONFIG_DIR", str(base / "no-laptop-run"))
    monkeypatch.setattr(subprocess, "Popen", helpers.guard_popen(subprocess.Popen, _GUARD_HOSTS))


@every_test
def _isolate_talk_and_sessions(tmp_path, monkeypatch):
    """브리핑 산출물 격리(google 플러그인 `tests/isolate.py`)와 같은 이유(이슈 #619) — 대화 갈래가 읽는
    **라이브** 자원 셋을 뗀다. `/search` 는 `find_all` 에서 `talk` 을 무조건
    부르므로, 격리가 없으면 돋보기를 지나가는 모든 테스트가 실 전사 캐시에
    `rg` 를, 실 mangru DB(수 GB)에 FTS 를 친다 — 느린 것보다 나쁜 것은
    **이 머신에 그때 무슨 대화가 있었나에 단언이 매인다**는 점이다(프로브
    낱말이 실 전사에 걸리면 빨개진다). 없는 경로라 기본은 빈 결과다."""
    monkeypatch.setattr(talk, "TALK_DIR", str(tmp_path / "no-such-talk"))
    monkeypatch.setattr(talk, "PROJECTS_DIR", str(tmp_path / "no-such-projects"))
    # 셋째(mangru 색인 `ai_sessions.AGMON_DB`)는 mangru 플러그인이 갖는다 —
    # `watchdog-personal/mangru/tests/isolate.py`, 아래 `_plugin_isolation` 이 부른다.


@every_test
def _isolate_search_dir(tmp_path, monkeypatch):
    """본문 색인 자리(이슈 #1382) — `config.SEARCH_DIR` 를 **없는** 임시 경로로 돌린다. 격리 없이
    색인기를 지나가는 테스트는 라이브 `~/.watchdog/search/search.db` 를 지우고 다시 짓는다(판이 다르면
    파일을 지운다 — 조회가 아니라 파괴다). 질의 모듈은 파일이 없으면 만들지 않고 `missing` 을 낸다 —
    미리 만들지 않아야 그 갈래가 기본이다."""
    monkeypatch.setattr(config, "SEARCH_DIR", str(tmp_path / "search-index"))


@every_test
def _isolate_docs_source(tmp_path, monkeypatch):
    """본문 색인기의 관제소 문서 자리(이슈 #2203) — `docs_page.INDEX_ROOT` 를 빈 임시 폴더로 돌린다. 격리 없이
    `sync_index()` 를 지나는 시험 19곳이 실제 `docs/` 900행(절 876, 문서 23)을 회차마다 새 색인에 넣는다. 문서를
    재는 시험은 제 폴더로 되덮는다. 폴더 이름은 `console-docs`(허브 시험이 `CONSOLE_DIR` 로 직접 만든다)와 갈라 둔다."""
    import docs_page
    d = tmp_path / "index-docs"
    d.mkdir()
    monkeypatch.setattr(docs_page, "INDEX_ROOT", str(d))


@every_test
def _isolate_name_index(monkeypatch):
    """이름 색인(이슈 #1409 T4) — 저장소 밖 허용 자리(`config.SEARCH_PLACES`)를 비우고, 내건 색인과 색인기의 원천
    기억을 테스트마다 비운다. 격리 없이 색인기 회차(`sync_index()`)를 지나가는 테스트는 실 `~/Documents`·
    `~/Downloads` 를 걷고, 앞 테스트가 내건 색인이 다음 테스트의 `/search/stream` 에 실린다. 자리가 필요한 테스트는
    제 몸에서 다시 setattr 한다(이 autouse 보다 나중이라 이긴다)."""
    import findlist
    import indexer
    import nameindex
    import namesrc
    monkeypatch.setattr(config, "SEARCH_PLACES", {})
    monkeypatch.setattr(nameindex, "_CURRENT", None)
    monkeypatch.setattr(indexer, "_NAMES", namesrc.Memo())
    monkeypatch.setattr(findlist, "_TABLE", None)              # 화면 목록 표도(이슈 #20485 6-1)
    monkeypatch.setattr(findlist, "_MARKED", 0)
    monkeypatch.setattr(findlist, "_BUILT", 0)
    monkeypatch.setattr(indexer, "_LISTS", {})
    monkeypatch.setattr(indexer, "GC_FREEZE", False)           # 시험 프로세스는 얼리지 않는다(`indexer._gc_park`)
    monkeypatch.setattr(indexer, "_GC_FULL_AT", None)


@every_test
def _isolate_branch_changes(monkeypatch):
    """브랜치·워크트리 변경분(이슈 #1722) — 색인기 원천 `changes` 의 회차 기억(잰 브랜치·워크트리, 순회)과 검색 쪽의
    목록 기억을 테스트마다 비운다. 안 비우면 앞 테스트가 잰 슬롯을 다음 테스트의 회차가 다시 쓴다."""
    import branchsearch
    import changesrc
    monkeypatch.setattr(changesrc, "_MEMO", {})
    monkeypatch.setattr(changesrc, "_WT_MEMO", {})
    monkeypatch.setattr(changesrc, "_WT_CYCLE", set())
    monkeypatch.setattr(branchsearch, "_LOADED", [None])


@every_test
def _isolate_batch_tables(monkeypatch, tmp_path):
    """배치 표 넷과 지연 등록 상태를 테스트마다 핵심 기준으로 돌린다(판 D, Task 1+2 리뷰).

    표는 모듈 전역이고 플러그인 잡은 두 길로 들어온다 — 콘솔 import 때의 `load_all` 과
    `run_due`·`render_page` 의 `_ensure_plugin_jobs`(프로세스당 한 번). 그대로 두면 스위트에서
    처음 그 길을 탄 테스트가 표를 영구히 채워, 카탈로그를 세는 테스트가 실행 순서에 따라
    갈린다. 그래서 ① 콘솔을 먼저 싣고(그 `load_all` 이 넣는 것은 진짜 표로 간다) ② 표 넷을
    import 직후 기준의 사본으로 덮고 ③ 지연 등록을 「이미 했다」로 둔다 — 테스트는 등록부의
    프로세스 상태에 기대지 않는다. 플러그인 잡이 필요한 테스트는 그 잡을 스스로 넣는다
    (edgesquare 는 `esq_jobs.JOBS` 를 `batch.check_jobs`·`add_jobs` 로). 지연 등록 자체는
    새 프로세스에서 잰다(`tests/test_plugin_slots_d.py` 의 `test_run_due_loads_plugin_jobs_…`·
    `test_render_page_loads_plugin_jobs_…`) — 이 프로세스에서는 콘솔이 이미 플러그인을 실어 깃발을
    되돌려도 지연 등록이 할 일이 없다. 등록부의 `_HEADLESS`·
    `_APPLIED`·`_FAILED`·`HEADLESS_FAILED` 는 사본으로 덮어 테스트가 더한 것만 버린다.

    tick(`tick.TICKS`)과 화면 조각(`plugin_registry.FRAGMENTS`)도 같은 이유로 사본으로 덮는다(판 D
    Task 5). 화면 보기(`SCREEN_VIEWS`)도 같다(이슈 #2348 판 3). 기준은 핵심 빈 표가 아니라 **콘솔이 실은 그대로**다 — 홈과 `/infra` 가 조각 경유로
    그리는 카드를 재는 테스트가 그 등록을 전제하고, 조각을 비운 화면은 테스트가 스스로 비운다.
    테스트가 더하거나 비운 것은 다음 테스트로 새지 않는다. 동작 목록(`ops.CATALOG`, ⑧)과 프롬프트
    조각(`prompt_pieces.PIECES`, ⑨)도 같은 꼴로 덮는다(판 C). 검색 출처(`SEARCH_SOURCES`)와 백업
    대상(`BACKUPS`)과 보관 대장 자리(`RETENTIONS`, 이슈 #2325)도 같다(판 E). 판 G 의 표·이슈 삭제 훅·설정 셋도 같다."""
    import console  # noqa: F401 — import 때의 load_all 을 덮기 전에 끝낸다
    import plugin_registry
    import ui
    ui.set_voice(False)     # 콘솔 import 는 이 PC 에 받아쓰기 도구가 있으면 음성을 켠다(#20347) — 시험은 PC 를 가리지 않고 끈 채로 잰다
    import chatstt
    for kept in (chatstt._EARLY, chatstt._BURIED):      # 지운 녹음의 열쇠 — 시험들이 같은 열쇠를 쓴다
        kept.clear()
    for name, base in _CORE_BATCH_TABLES.items():
        monkeypatch.setattr(batch, name, dict(base))
    monkeypatch.setattr(batch, "_PLUGIN_JOBS_LOADED", True)
    # 효과 측정 잡(#536)의 4주 게이트는 실제 달력을 읽는다. 그 잡을 일반 세션 잡 예시로 쓰는
    # 테스트가 회차 주에만 초록이 되지 않게 늘 회차 주로 고정한다 — 게이트 자체는
    # `tests/test_batch_effect_cadence.py` 가 날짜를 인자로 줘서 잰다.
    monkeypatch.setattr(batch, "_effect_today", lambda: batch._EFFECT_ANCHOR)
    monkeypatch.setattr(plugin_registry, "_HEADLESS", dict(plugin_registry._HEADLESS))
    monkeypatch.setattr(plugin_registry, "_APPLIED", set(plugin_registry._APPLIED))
    monkeypatch.setattr(plugin_registry, "_FAILED", set(plugin_registry._FAILED))
    monkeypatch.setattr(plugin_registry, "HEADLESS_FAILED", dict(plugin_registry.HEADLESS_FAILED))
    # 「켤 때 빠진 것」 카드와 설정 칩이 읽는 값(이슈 #20434) — 실패 플러그인을 싣는 시험이 뒤 시험의 `/settings` 에 새지 않게 한다
    import ui
    monkeypatch.setattr(plugin_registry, "LAST_RESULTS", list(plugin_registry.LAST_RESULTS))
    monkeypatch.setattr(plugin_registry, "_RELEASED", set(plugin_registry._RELEASED))
    monkeypatch.setattr(ui, "SITE_LINK_BAD", list(ui.SITE_LINK_BAD))
    import tick
    monkeypatch.setattr(tick, "TICKS", list(tick.TICKS))
    monkeypatch.setattr(plugin_registry, "FRAGMENTS",
                        {k: list(v) for k, v in plugin_registry.FRAGMENTS.items()})
    monkeypatch.setattr(plugin_registry, "SCREEN_VIEWS",
                        {k: list(v) for k, v in plugin_registry.SCREEN_VIEWS.items()})
    import ops
    import prompt_pieces
    monkeypatch.setattr(ops, "CATALOG", dict(ops.CATALOG))
    monkeypatch.setattr(prompt_pieces, "PIECES", dict(prompt_pieces.PIECES))
    monkeypatch.setattr(plugin_registry, "SEARCH_SOURCES", dict(plugin_registry.SEARCH_SOURCES))
    monkeypatch.setattr(plugin_registry, "BACKUPS", list(plugin_registry.BACKUPS))
    # 보관 대장 자리(이슈 #2325)도 백업 대상과 같은 꼴로 덮는다.
    monkeypatch.setattr(plugin_registry, "RETENTIONS", list(plugin_registry.RETENTIONS))
    # 타이머 자리(이슈 #20223 판 2)도 같은 꼴로 덮는다.
    monkeypatch.setattr(plugin_registry, "TIMERS", list(plugin_registry.TIMERS))
    # 타이머 캐시·끈 기록(이슈 #20426) — 덮지 않으면 `/batch` 시험이 이 기계의 운영 캐시(실제 타이머 실패)로 그려진다.
    import timers
    monkeypatch.setattr(timers, "CACHE_PATH", str(tmp_path / "timers-cache.json"))
    monkeypatch.setattr(timers, "OFF_PATH", str(tmp_path / "timers-off.json"))
    # 이슈 낮춤 상태(이슈 #20268) — 덮지 않으면 흐름 목록 시험이 이 기계의 운영 낮춤 상태로 「되돌리기」를 그린다.
    import issuelow
    monkeypatch.setattr(issuelow, "STATE_PATH", str(tmp_path / "issueload-low.json"))
    # 판 G: 표 자리(④)·설정 자리(⑥). 설정 셋은 `defaults.add_specs` 가 갈아 끼우는 값이라
    # setattr 로 원래 값을 붙잡아 테스트 뒤 되돌린다. 채팅 프롬프트 조각의 지연 적재는
    # `batch._PLUGIN_JOBS_LOADED` 와 같은 이유로 「이미 했다」로 둔다.
    monkeypatch.setattr(tracker, "PLUGIN_SCHEMA", list(tracker.PLUGIN_SCHEMA))
    monkeypatch.setattr(tracker, "ISSUE_DELETE_HOOKS", list(tracker.ISSUE_DELETE_HOOKS))
    import defaults
    monkeypatch.setattr(defaults, "SPECS", defaults.SPECS)
    monkeypatch.setattr(defaults, "_BY_KEY", dict(defaults._BY_KEY))
    monkeypatch.setattr(defaults, "GROUPS", defaults.GROUPS)
    monkeypatch.setattr(prompt_pieces, "_LAZY_LOADED", True)


def _plugin_isolates():
    """켜진 플러그인의 `tests/isolate.py` 모듈들. 루트 conftest 가 플러그인 모듈을 import 하지 않게 하는 자리다(경계 그물)."""
    import plugin_registry
    for d in plugin_registry.prepare_paths():
        p = os.path.join(d, "tests", "isolate.py")
        if not os.path.isfile(p):
            continue
        spec = importlib.util.spec_from_file_location(f"wdisolate_{os.path.basename(d)}", p)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        yield mod


@every_test
def _plugin_isolation(tmp_path, monkeypatch):
    """켜진 플러그인의 `tests/isolate.py::isolate(monkeypatch, tmp_path)` 를 모두 부른다."""
    for mod in _plugin_isolates():
        mod.isolate(monkeypatch, tmp_path)


@every_test
def _fresh_drivers(monkeypatch):
    """구동기 표(`driver._TABLE`, 이슈 #20632)를 테스트마다 비우고 콘솔 밖 싣기는 「이미 했다」로 둔다 — 구동기가 필요한 테스트는
    스스로 넣는다(`helpers.fake_driver`). 가짜 구동기가 이 프로세스에서 띄운 `sleep` 은 테스트가 져도 여기서 거둔다."""
    import driver
    monkeypatch.setattr(driver, "_TABLE", {})
    monkeypatch.setattr(driver, "_OWNER", {})
    monkeypatch.setattr(driver, "_ready", True)
    yield
    core = sys.modules.get("fakedrv_core")
    if core is not None:
        core.reap()


@every_test
def _isolate_merge_push_probes(monkeypatch):
    """「지금 push」 카드(이슈 #240 B2)가 `/merge` 렌더마다 두 subprocess 를
    탄다 — `git fetch origin`(실 저장소·네트워크)과 `holiday_guard.py`(휴일
    판정). 렌더를 지나가는 기존 테스트 전부가 그 둘을 실제로 부르면 안 된다
    (`_isolate_merge_worker_repo_and_lock` 이 저장소 경로를 없는 곳으로 돌려
    git 은 실패하지만, 휴일 가드는 진짜로 돌아 실 yaml 을 읽는다).

    둘 다 **fail-open 갈래**로 접는다 — git 은 실패(대기 수 None, "확인 못
    함"), 휴일은 평일(rc 0). 판정 자체를 재는 테스트(`test_merge_push.py`)는
    제 몸에서 되덮는다."""
    monkeypatch.setattr(merge_queue, "_git",
                        lambda *a, **k: (1, "stubbed — 테스트는 git 을 안 탄다"))
    monkeypatch.setattr(merge_queue, "_holiday_rc", lambda: 0)


@every_test
def _fresh_fetchstate():
    """받기 번호·상태(`fetchstate`, 이슈 #1374)는 모듈 메모리다 — `/merge` 렌더를 지나는 앞 테스트가 센 번호와
    실패 기록이 다음 테스트의 상태 글·결과 문장으로 새지 않게 테스트마다 콘솔 재시작처럼 비운다."""
    import fetchstate
    fetchstate._reset()
    yield
    fetchstate._reset()


@every_test
def _fresh_code_memos():
    """`/code` 첫 화면의 기억(이슈 #20060 판 4) — 브랜치 줄(`codeview._ROW_MEMO`)·커밋 메타(`_META_MEMO`)·`user.name`·git
    common dir(`remotebranch.reset_memos`)도 모듈 메모리다. 같은 경로·같은 키를 쓰는 테스트끼리 앞 값이 새지 않게 비운다
    (FETCH_HEAD 자리는 `fetchstate._reset` 이 함께 비운다)."""
    import codeview
    import remotebranch

    def clear():
        codeview._ROW_MEMO.clear()
        codeview._META_MEMO.clear()
        remotebranch.reset_memos()
    clear()
    yield
    clear()


@every_test
def _fresh_codeseen():
    """본 뒤 셈 캐시(`codeseen._COUNTS`, 이슈 #1374)도 모듈 메모리다 — 키가 (저장소 키, sha, sha) 라 임시 저장소를
    갈아 쓰는 테스트끼리 같은 키 `edge` 의 앞 값이 새지 않게 비운다."""
    import codeseen
    codeseen._reset()
    yield
    codeseen._reset()


@every_test
def _isolate_code_cache(tmp_path, monkeypatch):
    """코드 스냅샷 캐시(이슈 #341)는 실 디스크 `~/.watchdog/code-cache` 에 340MB
    를 푼다 — 테스트가 그 자리를 건드리면 안 된다."""
    import codecache
    monkeypatch.setattr(config, "CODE_CACHE_ROOT", str(tmp_path / "code-cache"))
    monkeypatch.setattr(codecache, "_BUILDING", set())      # 뒤쪽 풀기의 표지와 까닭은 프로세스 기억이다(이슈 #20668)
    monkeypatch.setattr(codecache, "_FAILED", {})
    # 파일 화면을 열면 뒤에서 풀기가 시작된다 — 이어서 검색·추적을 부르는 시험이 그 풀기와 겹쳐 「준비 중」을 받지 않게, 다 푼 뒤에 답한다.
    view = sys.modules.get("codeview")
    if view is not None:
        import threading
        real = view.get_snap

        def settled(*a):
            for t in threading.enumerate():
                if t.name.startswith("code-snap-build") and t is not threading.current_thread():
                    t.join(30)
            return real(*a)
        monkeypatch.setattr(view, "get_snap", settled)
    # 통합검색 코드 본문(이슈 #1381 ③)은 라이브 latest-develop 워크트리를 rg 로 훑는다 — 없는 자리로 뗀다.
    monkeypatch.setattr(config, "CODE_LATEST_WORKTREE", str(tmp_path / "no-latest-develop"))


@every_test
def _isolate_code_preview_cache(tmp_path, monkeypatch):
    """재생성한 wpack 모듈 캐시(이슈 #380 Task 15)도 같은 이유로 뗀다.

    `_isolate_code_cache` 와 **따로 두는 이유**는 지우는 주체가 다르기 때문이다 —
    `codecache.evict` 가 스냅샷을 지울 때 같은 키의 이 디렉터리를 통째로
    `rmtree` 한다(조회가 아니라 **파괴**다, `_isolate_reports_dir` 과 같은 논거).
    격리를 잊으면 evict 를 지나가는 아무 테스트나 라이브
    `~/.watchdog/code-preview` 를 지운다."""
    monkeypatch.setattr(config, "CODE_PREVIEW_ROOT", str(tmp_path / "code-preview"))


@every_test
def _isolate_gatelog_dir(tmp_path, monkeypatch):
    # 격리 없이 두면 prune 이 라이브 ~/.watchdog/merge-gate 를 지운다 — 조회가 아니라
    # 파괴다(_isolate_worktree_archive 와 같은 논거).
    monkeypatch.setattr(gatelog, "DIR", str(tmp_path / "merge-gate-test"))


@every_test
def _no_live_worktree_probe(monkeypatch):
    """화면 입구 빌더(이슈 #715)가 **살아 있는 저장소의 git 을 치는 길**을 막는다.

    `links.branch_map_for` 는 `git worktree list --porcelain` 을 띄운다. 머지 큐와
    이슈 상세가 그 길을 타면서, 그 두 화면을 렌더하는 기존 테스트 전부가 이
    머신의 실제 워크트리 목록을 읽게 됐다 — 관전 링크의 유무가 "지금 어떤
    워크트리가 열려 있나" 에 매이면 같은 커밋이 머신마다 다른 색으로 선다.
    `_no_real_agents_query` 와 같은 급의 외부 상태 의존이라 같은 자리에 둔다.

    **길이 셋이라 셋 다 막는다**: 브랜치 맵(`branch_map_for`), 워크트리
    허용목록(`worktree_index`), 폴더 맵(`folder_map_for`, 이슈 #1119)이 각각 git 을 띄운다. `livediff.worktrees` 를
    직접 덮지 않는 이유는 그게 **livediff 모듈 전역**이라, 그 함수 자체를 재는
    파일(`test_livediff`·`test_codeview`)까지 빈 목록을 받게 되기 때문이다 —
    막는 자리는 소비자(`links`) 쪽이다.

    **빈 맵으로 둔다**(fail-open 아님): 맵이 비면 관전 항목이 안 나올 뿐
    「코드」는 그대로라, 링크 배선을 재는 테스트는 그대로 돈다. 워크트리가
    있는 상태를 재는 테스트는 제 몸에서 **둘 다** 되돌린다(`_hold` 헬퍼가 그
    모양이다) — 하나만 되돌리면 맵에 경로가 있어도 허용목록이 비어 항목이 안
    붙거나 그 반대다. 실제 git 호출 수를 세는 테스트는 `_REAL_WORKTREE_INDEX`
    를 되돌려 놓고 `livediff.worktrees` 에 계수기를 건다."""
    monkeypatch.setattr(links, "branch_map_for", lambda repo: {})
    monkeypatch.setattr(links, "worktree_index", lambda: {})
    # 셋째 길(이슈 #1119) — `branch_of_issue` 의 폴더 근거가 세는 슬러그 맵. 막지 않으면 이슈 번호가 작은
    # 테스트 이슈(#7 등)가 이 머신의 `i7-…` 워크트리를 제 것으로 집는다.
    monkeypatch.setattr(links, "folder_map_for", lambda repo: {})
    # 넷째·다섯째 길(이슈 #20145) — 단계 판정의 작업 폴더 읽기와 머지 요청이 담은 파일. 둘 다 이 머신의 저장소 git 을 친다
    monkeypatch.setattr(links, "folder_state", lambda repo, path: "none")
    monkeypatch.setattr(links, "req_paths", lambda req: None)


@pytest.fixture
def conn():
    """임시 DB 연결 하나(이슈 #703). autouse 인 `_isolate_tracker_db` 가
    이미 `tracker.DB_PATH` 를 tmp 로 돌려 놨으므로 여기서는 열고 닫기만 한다.

    **autouse 가 아니다** — 인자로 받는 테스트에만 주입되므로 기존
    테스트 5,590건은 이 픽스처를 보지도 않는다."""
    import tracker
    c = tracker.connect()
    try:
        yield c
    finally:
        c.close()


@pytest.fixture
def origin_bound(conn):
    """위임 처분(이슈 #1963)의 발견처 이슈 하나와, 거기 `origin='launch'` 로 붙어 지금 일하는 세션 하나.

    속성 `iid`(발견처)·`sid`(세션 id8)·`agents`(그 세션이 `working` 인 산 세션 표). 검사·효과 시험이 함께 쓴다."""
    import types

    import tracker
    from helpers import new_issue
    bg = "aaaa1111"
    # `repo:` 태그 — 「등록만」의 새 이슈가 이 태그를 잇는다(이슈 #2005). 없으면 저장소 둘 아래서 400 이다.
    iid = new_issue(conn, "발견처 이슈", tags="repo:claude")
    tracker.attach_session(conn, iid, bg, {"sid": bg + "-2222-3333", "name": "x",
                                           "started": "2026-11-19T08:00:00"}, origin="launch")
    return types.SimpleNamespace(iid=iid, sid=bg, agents={bg: {"state": "working", "pid": "1"}})


@pytest.fixture(scope="session")
def tls_pki(tmp_path_factory):
    """테스트 전용 CA + leaf(SAN 127.0.0.1·localhost, 이틀짜리) — 이슈 #732.
    키는 이 임시 디렉터리에만 산다(저장소·증적에 안 들어간다)."""
    from helpers import make_test_pki
    return make_test_pki(tmp_path_factory.mktemp("pki"))


@every_test
def _no_temp_give_thread(monkeypatch):
    """임시 조수 넘기기 스레드(`tempsec._spawn`, 이슈 #20111 판 3)를 띄우지 않고 받은 글 행 번호만 쌓는다. 진짜 스레드는 시험이
    끝난 뒤에도 돌 수 있고 그때는 발사 대역이 풀려 진짜 세션을 띄운다. 넘기기를 재는 시험은 `tempsec.give` 를 직접 부르거나
    제 몸에서 이 자리를 다시 덮는다."""
    import tempsec                  # 늦은 import — tempsec 은 issues 를 싣는다(수집 비용을 이 픽스처를 쓰는 때로 미룬다)
    import work
    got = []
    monkeypatch.setattr(tempsec, "_spawn", got.append)
    # 대기 일 고리(`work.run_queued`)로 도는 넘기기도 막는다 — 처리기를 그대로 두면 진짜 발사 알맹이에 닿는다
    monkeypatch.setitem(work._HANDLERS, tempsec.GIVE_KIND, lambda p: ((False, "시험이 막았다"), "done", {}))
    return got


@every_test
def _no_chat_hold_thread(monkeypatch):
    """들고 있던 글을 넘기는 타이머(`chathold._spawn`, 이슈 #20705)를 띄우지 않고 받은 몸통만 쌓는다 — 진짜 스레드는 다음 시험의 임시
    DB 를 열고 진짜 소켓에 보낸다. 넘기기를 재는 시험은 `chathold.tick` 을 직접 부른다. 타이머의 기억도 시험마다 비운다."""
    import chathold                 # 늦은 import — `_no_temp_give_thread` 와 같은 까닭
    got = []
    monkeypatch.setattr(chathold, "_spawn", got.append)
    for name, value in (("_alarm", None), ("_on", False), ("_watching", {}), ("_locks", {}), ("_until", {}), ("_giving", set()),
                        ("_owed", {}), ("_pinned", {}), ("DEPS", None)):
        monkeypatch.setattr(chathold, name, value)
    return got


@every_test
def _no_phone_answer_thread(monkeypatch):
    """폰 알림에서 누른 답을 넘기는 타이머(`phoneanswer._spawn`, 이슈 #20790)를 띄우지 않고 받은 몸통만 쌓는다 — 진짜 스레드는 다음 시험의
    임시 DB 에 답을 저장한다. 넘기기를 재는 시험은 `phoneanswer.flush` 를 직접 부른다. 타이머의 기억도 시험마다 비운다."""
    import phoneanswer              # 늦은 import — `_no_temp_give_thread` 와 같은 까닭
    got = []
    monkeypatch.setattr(phoneanswer, "_spawn", got.append)
    for name, value in (("_alarm", None), ("_on", False)):
        monkeypatch.setattr(phoneanswer, name, value)
    return got


@every_test
def _no_force_relay_thread(monkeypatch):
    """새 세션으로 넘어가기 스레드(`forcerelay._spawn`, 이슈 #20300)를 띄우지 않고 받은 relay 행 번호만 쌓는다. 진짜 스레드는
    시험이 끝난 뒤에도 돌 수 있고 그때는 대역이 풀려 진짜 세션을 끄고 띄운다. 넘기기를 재는 시험은 `forcerelay.run` 을 직접
    부른다."""
    import forcerelay               # 늦은 import — forcerelay 는 issues 를 싣는다
    got = []
    monkeypatch.setattr(forcerelay, "_spawn", got.append)
    return got


@every_test
def _no_force_relay_deliver(monkeypatch):
    """받아 둔 글 넘기기 스레드(`forcerelay._spawn_deliver`, 발사 길의 `adopt`)를 띄우지 않고 받은 (이슈, bg) 만 쌓는다 — 진짜
    스레드는 등록부를 60초 기다리고 진짜 소켓에 보낸다. 넘기기를 재는 시험은 `forcerelay.deliver_when_up` 을 직접 부른다."""
    import forcerelay
    got = []
    monkeypatch.setattr(forcerelay, "_spawn_deliver", lambda iid, bg: got.append((iid, bg)))
    return got


@every_test
def _no_force_relay_kill(monkeypatch):
    """넘기기의 프로세스 끝내기 신호(`forcerelay._kill`)는 시험에서 늘 실패다 — 진짜 pid 에 SIGTERM·SIGKILL 이 가지 않게.
    `os.kill` 자체를 덮지 않는 까닭은 그 이름이 모든 모듈이 함께 쓰는 하나라서다(subprocess 의 끝내기까지 막는다)."""
    import forcerelay

    def _boom(pid, sig):
        raise AssertionError(f"시험이 진짜 프로세스에 신호를 보내려 했다 — pid {pid}, {sig}")
    monkeypatch.setattr(forcerelay, "_kill", _boom)


@every_test
def _no_coord_poke(monkeypatch):
    """조각 사건 찌르기(이슈 #841)는 운영 콘솔로 HTTP 를 보낸다 — 테스트는 부른 횟수만 센다."""
    pokes = []
    monkeypatch.setattr(coord, "poke", lambda: pokes.append(1) or True)
    return pokes


@every_test
def _no_stuck_ask(monkeypatch):
    """아침 알림의 막힌 이슈 물음(이슈 #20795, `tick.stuck_now`)도 콘솔로 HTTP 를 보낸다 — 시험에서는 「못 물었다」다. 진짜 함수는
    `tests/test_tick_stuck.py` 가 모을 때 붙잡아 잰다."""
    import tick
    monkeypatch.setattr(tick, "stuck_now", lambda: None)


@every_test
def _no_coord_call_via_console(monkeypatch):
    """콘솔 밖 조정자 호출(이슈 #841, `coord.call_via_console`)도 `coord.poke` 처럼 운영 콘솔
    (`OPS_SVC_BASE`)에 진짜 토큰(`config.TOKEN_PATH`)으로 HTTP 를 보낸다 — 안 막으면 콘솔 밖 갈래를
    지나는 테스트가 운영 콘솔의 조정자를 부른다(되돌릴 수 없다). 부른 인자를 모으고 실패 줄을
    돌려준다. 콘솔이 받아 준 갈래를 재는 테스트는 제 몸에서 다시 덮는다."""
    calls = []

    def _stub(conn, iid, **kw):
        calls.append((iid, kw))
        return False, "launch-failed: 콘솔에 못 물어봄 — 테스트는 운영 콘솔에 안 닿는다"
    monkeypatch.setattr(coord, "call_via_console", _stub)
    return calls


@every_test
def _no_coord_deliver_thread(monkeypatch):
    """배달 스레드(`coord.deliver_async`, 이슈 #841)를 띄우지 않고 부른 횟수만 센다. 진짜 스레드는
    테스트가 끝난 뒤에도 돌 수 있다 — 그때는 monkeypatch 가 풀려 `tracker.DB_PATH` 가 라이브 DB 라,
    라이브 우편을 라이브 조정자에게 보낸다. 스레드를 재는 테스트는 `_REAL_COORD_DELIVER_ASYNC` 로
    되돌리고 `coord.deliver_all` 을 덮는다."""
    started = []
    monkeypatch.setattr(coord, "deliver_async", lambda: started.append(1))
    return started


@every_test
def _no_console_threads(monkeypatch):
    """콘솔이 뜰 때 띄우는 데몬 스레드들 — 대기 일 고리(`console._local_queue`, 15초)·본문 색인기
    (`console._search_indexer`, 이슈 #1382)·화면 신선도 감시기(`console._fresh_watcher`, 이슈 #20004)·타워 수집기
    (`console._box_stat`, 이슈 #20109)·미리 짓기(`console._prebuild_start`, 이슈 #20060) 등 — 를 띄우지 않고
    부른 이름만 센다(이슈 #1159). `console.main()` 을 부르는 시험이
    진짜 스레드를 띄우면 그 시험이 끝난 뒤에도 남아 뒤 시험의 임시 DB 를 처리한다(때 지난 `stop` 일이면 진짜
    `claude stop` 까지 간다). 고리를 재는 시험은 `helpers._REAL_LOCAL_QUEUE` 로 되돌린다."""
    import console
    started = []
    monkeypatch.setattr(console, "_local_queue", lambda: started.append("local-queue"))
    # 팀 사본 동기화 스레드(이슈 #2294 판 C) — 진짜 스레드가 남으면 뒤 시험의 임시 DB 로 보내기·받기를 돈다.
    monkeypatch.setattr(console, "_team_sync", lambda: started.append("team-sync"))
    # 본문 색인기(이슈 #1382) — 두 모드 모두 뜬다. 진짜 스레드가 남으면 뒤 시험의 임시 색인 자리를 짓는다.
    monkeypatch.setattr(console, "_search_indexer", lambda: started.append("search-indexer"))
    # 화면 신선도 감시기(이슈 #20004) — 진짜 스레드가 남으면 끝난 시험의 임시 DB 를 0.5초마다 계속 연다.
    monkeypatch.setattr(console, "_fresh_watcher", lambda: started.append("fresh-watcher"))
    # 타워 수집기(이슈 #20109) — 진짜 스레드가 남으면 뒤 시험 내내 이 기계의 `/proc` 을 5초마다 읽는다.
    monkeypatch.setattr(console, "_box_stat", lambda: started.append("box-stat"))
    # 단계 바뀜 기록 일꾼(이슈 #20328) — 진짜 스레드가 남으면 뒤 시험의 임시 DB 에 60초마다 단계 줄을 쓴다.
    monkeypatch.setattr(console, "_stage_log", lambda: started.append("stage-log"))
    # 이 일 지켜보기(이슈 #20791) — 진짜 스레드가 남으면 뒤 시험의 임시 DB 에서 지켜보는 행을 고치고 폰으로 보낸다.
    monkeypatch.setattr(console, "_live_watch", lambda: started.append("live-watch"))
    # 한눈 알림(이슈 #20886) — 진짜 스레드가 남으면 뒤 시험의 임시 DB 에서 켠 폰에 보내고 보낸 때를 고친다.
    monkeypatch.setattr(console, "_glance_note", lambda: started.append("glance"))
    # PC 표본 스레드(이슈 #20228) — 진짜 스레드가 남으면 뒤 시험의 임시 DB 를 읽고 라이브 `pcs.json` 을 쓰고 진짜 PC 에 ssh 를 건다.
    monkeypatch.setattr(console, "_pc_sampler", lambda: started.append("pc-sampler"))
    # 무거운 시험 줄의 펌프(이슈 #20701) — 진짜 스레드가 남으면 뒤 시험의 임시 DB 에서 자리를 부르고 머지 워커와 배치 작업을 띄운다.
    monkeypatch.setattr(console, "_line_pump", lambda: started.append("line-pump"))
    # 줄 선 답 초안 띄우기(이슈 #20494 판 3) — 진짜 스레드가 남으면 뒤 시험의 임시 DB 에서 줄 선 행을 30초마다 집어 run_job 을 돌린다.
    monkeypatch.setattr(console, "_ask_draft", lambda: started.append("ask-draft"))
    # 보낼 마크 묶음(이슈 #20442) — 진짜 스레드가 남으면 뒤 시험과 `markbatch._WAKE`·`tick` 을 함께 써, 그 고리를 재는 시험이 깨우기를 빼앗겨 진다(이슈 #20552).
    monkeypatch.setattr(console, "_mark_batch", lambda: started.append("mark-batch"))
    # 팀 포털 마크 가져오기(이슈 #20442) — 진짜 스레드가 남으면 뒤 시험의 임시 DB 를 읽고, 담당자 콘솔로 꾸민 시험에서는 팀 서버를 부른다.
    monkeypatch.setattr(console, "_team_marks", lambda: started.append("team-marks"))
    # 낮춘 이슈 지키기(이슈 #20268) — 진짜 스레드가 남으면 뒤 시험의 임시 DB 에 적힌 이슈를 따라 이 기계의 진짜 프로세스를 낮은 칸으로 옮긴다.
    monkeypatch.setattr(console, "_issue_low", lambda: started.append("issue-low"))
    # 사외 길 나가는 연결(이슈 #2294 판 F) — 진짜 스레드가 남으면 뒤 시험의 임시 DB 에서 스위치를 읽고, 켜져 있으면 중계에 잇는다.
    monkeypatch.setattr(console, "_relay_client", lambda srv: started.append("relay-client"))
    # 터미널(이슈 #20898) — 진짜 스레드가 남으면 뒤 시험의 임시 DB 에서 연 기록을 닫고 산 셸에 설정을 알린다.
    monkeypatch.setattr(console, "_term_boot", lambda: started.append("term-boot"))
    # 미리 짓기(이슈 #20060 판 3) — 진짜로 부르면 관리 스레드가 짓기 프로세스(파이썬 하나, 콘솔 모듈을 싣는다)를 띄운다.
    monkeypatch.setattr(console, "_prebuild_start", lambda: started.append("prebuild"))
    # 메뉴 숫자(이슈 #20115) — 진짜 스레드가 남으면 뒤 시험의 임시 DB 를 5초마다 센다.
    monkeypatch.setattr(console, "_menu_count", lambda: started.append("menu-count"))
    # systemd 없는 자리의 주기 일(이슈 #20097) — 매니저 소켓이 없는 시험 자리에서 진짜로 띄우면 렌더한 진짜 명령
    # (`batch.py`·`merge_worker.py --tick` 등)을 시험 도중에 돌린다.
    monkeypatch.setattr(console, "_timerless", lambda: started.append("timerless"))
    # 물러서기 재기(이슈 #20219 판 3) — 진짜 스레드가 남으면 뒤 시험의 임시 DB 에 칸 `relay.reach` 를 30초마다 쓰고, 스위치가
    # 켜진 시험에서는 진짜 팀 서버 주소로 health 를 묻는다.
    monkeypatch.setattr(console, "_relay_reach", lambda: started.append("relay-reach"))
    # 기동 뒤 GC 조정(`console._gc_tune`, 이슈 #1382) — 스레드는 아니지만 진짜로 부르면 pytest 프로세스의 객체를
    # 통째로 얼린다. 부른 이름만 센다.
    monkeypatch.setattr(console, "_gc_tune", lambda: started.append("gc-tune"))
    # 콘솔이 제 자리를 적는 것(`pccode.tell_console`, 이슈 #20912) — 스레드는 아니지만 진짜로 부르면 운영 자리(`~/.watchdog/run`)에 적으려다
    # `LiveStateInTest` 로 진다(이슈 #20919). 적는 것을 재는 시험은 `helpers._REAL_TELL_CONSOLE` 로 되돌린다.
    monkeypatch.setattr(console.pccode, "tell_console", lambda: started.append("tell-console"))
    return started


@every_test
def _menu_caches(monkeypatch):
    """내 메뉴·첫 화면·「도구 모두」 차례와 묶음(`_TOOLS`, 이슈 #20514) 캐시와 그것에서 파생한 manifest 를 시험마다 되돌린다(이슈 #20203). `console.main()` 을 부르는 시험은
    빈 DB 로 `mymenu.warm` 을 돌아 기본 메뉴(행 없음 → `mymenu.DEFAULT_MENU`)를 캐시에 남기는데, 안 되돌리면 같은 일꾼의
    뒤 시험이 접힌 메뉴와 그 manifest 를 본다. 코드 기본값을 시험에서 끄는 손잡이를 두지 않은 까닭: 시험이 기동의 진짜 꼴을
    재야 하고, 캐시가 새는 길(기동, `mymenu.save`·`warm` 직접 호출)은 이 되돌림이 다 덮는다. 숨긴 화면(`NAV`·`SUBNAV`·
    `HIDDEN`)은 되돌리지 않는다 — `[menu] hide` 를 싣는 시험이 스스로 되돌린다(`tests/test_site_menu.py`)."""
    import ui
    for name in ("_MINE", "_HOME", "_NAMES", "_TABS", "_TOOLS", "_APP_PHONE", "MANIFEST", "MANIFEST_URL"):
        monkeypatch.setattr(ui, name, getattr(ui, name))
    import mymenu
    monkeypatch.setattr(mymenu, "_TEAM", mymenu._TEAM)      # 팀 이름 자리(이슈 #20622) — `warm`·`save` 가 갈아 끼운다
    # 내 링크(이슈 #20434) — 목록은 제자리에서 바뀌므로 사본을 물린다. 콘솔을 먼저 싣는다(플러그인 링크가 사본에만 들어가지 않게)
    import console  # noqa: F401
    monkeypatch.setattr(ui, "EXT_LINKS", list(ui.EXT_LINKS))
    monkeypatch.setattr(ui, "_MY_LINKS", ui._MY_LINKS)


@every_test
def _fresh_commit_memo(monkeypatch):
    """커밋 발견분 메모(`commits.remember`, 이슈 #2245 설계 6.6)는 콘솔(시험 프로세스) 메모리이고 이슈 번호가 열쇠라, 한 시험의
    정보 면·대화 면 GET 이 남긴 값이 같은 번호를 쓰는 다른 시험의 `talkflow.build` 로 새지 않게 시험마다 비운다."""
    import commits
    monkeypatch.setattr(commits, "_remembered", type(commits._remembered)())
