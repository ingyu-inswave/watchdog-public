"""watchdog 점검 대상·임계·env 상수. Task 0 검증 결과를 여기 반영한다."""
import collections.abc
import copy
import errno
import http.client
import importlib.util
import os
import re
import shlex
import socket
import ssl
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request

_WD = os.path.dirname(os.path.abspath(__file__))


def _load_sibling(name):
    """같은 디렉터리의 모듈(`sitecfg`·`wdhome`)을 경로로 싣는다 — diff-report 가 이 파일을 sys.path 없이 싣는다
    (`diff_report.load_repo_specs`). 그 길에서 `import sitecfg` 는 `ModuleNotFoundError` 다.
    이미 실린 모듈이 이 디렉터리의 것이면 그것을 쓴다(캐시가 한 벌이어야 reset 이 먹는다)."""
    path = os.path.join(_WD, name + ".py")
    mod = sys.modules.get(name)
    if mod is not None and os.path.realpath(getattr(mod, "__file__", "") or "") == os.path.realpath(path):
        return mod
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    # 다른 디렉터리의 같은 모듈이 이미 실렸으면(배포 사본과 워크트리를 한 프로세스가 섞을 때) 덮지 않는다.
    sys.modules.setdefault(name, mod)
    return mod


def _load_sitecfg():
    return _load_sibling("sitecfg")


# 사이트 설정(이슈 #1050, spec 5절). 상수는 「환경변수 → site.toml → 중립 기본값」 순으로 받는다.
sitecfg = _load_sitecfg()
# 상태 뿌리(이슈 #20204) — `WATCHDOG_HOME`, 기본 `~/.watchdog`. 아래 상태 경로 기본값은 모두 여기서 끌어낸다.
wdhome = _load_sibling("wdhome")
onelook = _load_sibling("onelook")
# 이 PC 가 관제소 PC 인가(이슈 #20676). `wdhome` 뒤에 싣는다 — 그 모듈을 이름으로 부른다.
owner = _load_sibling("owner")
# 벌 이름·벌 목록(이슈 #20204 판 2) — 판정은 `instances.py` 한 곳이다.
instances = _load_sibling("instances")
# 깨진 site.toml 은 여기서 기동 거부다(`sitecfg.SiteError`) — 어느 상수가 읽기 전에 한 번 연다.
sitecfg.get("console")


def _site(dotted, default):
    """site.toml 값, 없거나 빈 값(`None`, `""`, `[]`)이면 default."""
    v = sitecfg.get(dotted)
    return default if v in (None, "", []) else v


def _site_list(dotted):
    """site.toml 목록 키. 목록이면 그대로, 문자열 하나면 원소 하나짜리 목록, 없으면 빈 목록(이슈 #1051).
    그 밖의 형(숫자, 표)은 `SiteError` — 문자열을 그대로 돌면 글자로 쪼개지고, 조용히 빈 목록으로
    눕히면 적은 값이 사라진 것이 밖에서 안 보인다."""
    v = sitecfg.get(dotted)
    if v is None:
        return []
    if isinstance(v, str):
        return [v] if v else []
    if isinstance(v, list) and all(isinstance(x, str) for x in v):
        return list(v)
    raise sitecfg.SiteError(f"site.toml 의 {dotted} 는 문자열 목록이어야 한다 — {sitecfg.site_path()}: {v!r}")


def _site_str(dotted, default):
    """site.toml 문자열 키. 없거나 빈 값이면 default, 문자열이 아니면 `SiteError`."""
    v = sitecfg.get(dotted)
    if v is None or v == "":
        return default
    if not isinstance(v, str):
        raise sitecfg.SiteError(f"site.toml 의 {dotted} 는 문자열이어야 한다 — {sitecfg.site_path()}: {v!r}")
    return v


def _site_instance():
    """site `[instance] name` — 한 계정에 관제소를 여러 벌 둘 때의 벌 이름(이슈 #20204), 빈 값은 기본 벌.
    꼴이 틀리면 `SiteError`. 환경변수 차례는 두지 않는다(새 이름을 계약으로 만들지 않는다 — `DEPLOY_DIR` 과 같다)."""
    v = _site_str("instance.name", "")
    try:
        return instances.check_name(v)
    except ValueError as e:
        raise sitecfg.SiteError(f"site.toml 의 instance.name — {sitecfg.site_path()}: {e}") from e


INSTANCE = _site_instance()


def unit_name(base):
    """이 벌의 유닛 이름 — 기본 벌은 `base` 그대로, 이름 있는 벌은 접미(`console-pub.service`)."""
    return instances.unit_name(base, INSTANCE)


# 위치(이슈 #1052, 3단계 판 C, 결정 1049.6). 코드는 자기 자리를 `__file__` 에서 계산한다.
# - `WD_DIR`: 이 파일의 디렉터리 — 저장소든 배포 사본이든 자기 자리.
# - `CLI_BIN`: 세션 프롬프트에 적는 관제소 CLI 디렉터리. site `[paths] cli_bin` 을 펴지 않은 글자
#   그대로(`~` 포함, 발사문에 그대로 나간다, 끝의 `/` 만 뗀다), 없으면 `WD_DIR/bin`. 발사문에 따옴표 없이
#   박히므로 빈칸이 든 값과 `~` 를 편 뒤에도 상대 경로인 값은 `SiteError` 다(세션 cwd 따라 다른 곳이 된다).
# - `CLI_ROOT`: `CLI_BIN` 의 부모 — 세션이 부를 관제소 트리(프롬프트·안내문의 플러그인 스크립트 경로).
# - `DEPLOY_DIR`: 상주 배포 사본 자리. site `[paths] deploy_dir` 글자 그대로, 없으면 빈 값(배포 사본
#   없이 제자리에서 돈다). 환경변수는 두지 않는다(새 이름을 계약으로 만들지 않는다).
# - `CTX_CMD`: 세션이 컨텍스트 사용량을 잴 명령 — 발사문에 글자 그대로 나간다(자리표시자 `{wd_ctx}`).
#   site `[paths] ctx_cmd`, 없으면 `ctx --json`(세션 쪽 플러그인 `watchdog` 의 bin/ 이라 세션 PATH 에 있다,
#   5단계 판 B 이슈 #1106).
WD_DIR = _WD


def _site_cli_bin():
    v = _site_str("paths.cli_bin", "")
    if not v:
        return ""
    if any(c.isspace() for c in v) or not os.path.isabs(os.path.expanduser(v)):
        raise sitecfg.SiteError(f"site.toml 의 paths.cli_bin 은 빈칸 없는 절대 경로(~ 로 시작해도 된다)여야 한다 — "
                                f"{sitecfg.site_path()}: {v!r}")
    return v.rstrip("/") or "/"


CLI_BIN = _site_cli_bin() or os.path.join(WD_DIR, "bin")
CLI_ROOT = os.path.dirname(CLI_BIN.rstrip("/"))
DEPLOY_DIR = _site_str("paths.deploy_dir", "")
CTX_CMD = _site_str("paths.ctx_cmd", "ctx --json")


def personal_src(wd_dir=None):
    """개인 묶음 자리(이슈 #2294 판 A, spec 3.3) — env `WATCHDOG_PERSONAL_SRC` → site `[paths] personal_src`
    (둘 다 `~` 를 편다) → `wd_dir`(기본 `WD_DIR`)의 형제 `watchdog-personal`(디렉터리가 있을 때만) → 빈 값.
    빈 값이면 개인 묶음이 없는 체크아웃이다 — 배포는 개인 쪽을 건너뛴다. `wd_dir` 인자는 다른 자리의 관제소
    트리(배포 스크립트의 원본)를 같은 규칙으로 잴 때 쓴다. 규칙의 정본은 `sitecfg.personal_src` 다(배포가 config 를
    싣지 않고 같은 규칙을 쓴다)."""
    return sitecfg.personal_src(wd_dir or WD_DIR)


PERSONAL_SRC = personal_src()


# 이 관제소를 쓰는 사람(site.toml `[me]`) — 브리핑의 작성자 필터, 회의록 메일의 참조처럼 「나」를
# 가리키는 값이 이것을 읽는다. 비어 있어도 뜬다.
ME_NAME = _site_str("me.name", "")
ME_EMAIL = _site_str("me.email", "")


# 드로어 바로가기(이슈 #1051, 결정 1049.11) — 칸 (id, 라벨, URL, 글자). site.toml `[[links]]` 가 먼저
# 서고 플러그인이 `reg.link` 로 낸 것이 뒤에 붙는다(`ui.add_ext_links`). 두 길이 같은 꼴 검사를 쓴다.
LINK_ID_RE = re.compile(r"[a-z][a-z0-9_-]*")


_URL_CTRL_RE = re.compile(r"[\x00-\x20\x7f]")


def link_problem(link_id, label, url, hotkey):
    """바로가기 한 줄의 꼴 문제(문자열) — 없으면 빈 값. 글자 겹침은 `ui` 가 잰다.

    사이트 줄·플러그인 줄(`reg.link`)·사람이 더한 줄이 같이 쓴다. 주소의 제어 문자와 못 읽는 꼴은 여기서 막는다 —
    `ui.addr` 가 던지면 모든 화면이 500 이 된다(이슈 #20434)."""
    if not (isinstance(link_id, str) and LINK_ID_RE.fullmatch(link_id)):
        return f"id 는 [a-z][a-z0-9_-]* 꼴이어야 한다: {link_id!r}"
    if not (isinstance(label, str) and label.strip()):
        return f"{link_id}: 라벨이 비었다"
    if not (isinstance(url, str) and url.startswith(("http://", "https://", "/"))):
        return f"{link_id}: URL 은 http://, https:// 또는 / 로 시작해야 한다"
    if _URL_CTRL_RE.search(url):
        return f"{link_id}: 주소에 쓸 수 없는 글자가 있다"
    if not url.startswith("/"):
        try:
            host = urllib.parse.urlsplit(url).hostname
        except ValueError:
            host = None
        if not host:
            return f"{link_id}: 주소 꼴이 아니다"
    if not (isinstance(hotkey, str) and len(hotkey) <= 1):
        return f"{link_id}: hotkey 는 빈 값이거나 한 글자여야 한다: {hotkey!r}"
    return ""


def _site_links():
    """`[[links]]` 에서 멀쩡한 줄만 — (줄, 파일 속 번호, 뺀 줄 `(번호, 이름, 적힌 주소, 까닭)`).

    틀린 줄만 빼고 기동은 막지 않는다(이슈 #20434). 이 모듈은 모든 CLI 가 싣는다 — 말하지 않고 까닭만 들고 있다가
    콘솔이 뜬 뒤 설정 화면과 알림이 낸다(`ui.SITE_LINK_BAD`). 목록이 아예 표 목록이 아니면 통째로 뺀다(번호 0).
    site.toml 자체가 틀린 TOML 이면 `sitecfg` 가 여기 오기 전에 기동을 거절한다."""
    rows = sitecfg.get("links")
    if rows is None:
        return (), (), ()
    if not (isinstance(rows, list) and all(isinstance(r, dict) for r in rows)):
        return (), (), ((0, "", "", "links 는 [[links]] 표 목록이어야 한다"),)
    out, nos, bad = [], [], []
    for no, r in enumerate(rows, 1):
        row = (r.get("id"), r.get("label"), r.get("url"), r.get("hotkey", ""))
        why = link_problem(*row)
        if why:
            name = next((x for x in (row[1], row[0]) if isinstance(x, str) and x.strip()), "")
            bad.append((no, name, row[2] if isinstance(row[2], str) else "", why))
            continue
        out.append(row)
        nos.append(no)
    return tuple(out), tuple(nos), tuple(bad)


SITE_LINKS, SITE_LINK_NOS, SITE_LINK_BAD = _site_links()


def site_link_notice(bad=None):
    """배포·설치가 stderr 에 찍는 「주의:」 한 줄 — 빠지는 `[[links]]` 줄이 없으면 빈 값. 막지는 않는다(이슈 #20434).
    기동 검사는 틀린 줄을 못 걸러 내므로(틀린 줄만 메뉴에서 빠진다) 사람이 모르고 지나지 않게 여기서 알린다. 주소는 싣지 않는다."""
    bad = SITE_LINK_BAD if bad is None else bad
    if not bad:
        return ""
    parts = []
    for no, name, _url, why in bad:
        who = " ".join(str(name).split())
        parts.append((f"{no}번째 줄 " if no else "") + (f"{who}: " if who else "") + " ".join(str(why).split()))
    return f"주의: 사이트 설정의 메뉴 링크 {len(bad)}줄이 틀려 메뉴에서 빠진다 — " + "; ".join(parts)


# 콘솔 바인드 주소와 포트(이슈 #1050) — env `OPS_SVC_HOST`·`OPS_SVC_PORT` → site.toml `[console]`
# → 루프백 8097. `console.HOST`·`console.PORT`·`preview.HOST` 가 이 값을 읽는다(정본은 여기 한 곳).
CONSOLE_BIND = os.environ.get("OPS_SVC_HOST") or _site("console.bind", "127.0.0.1")
CONSOLE_PORT = int(os.environ.get("OPS_SVC_PORT") or _site("console.port", 8097))


def _site_redirect():
    """site `[console] redirect` — 직접 주소를 다른 PC(앞문)가 가졌을 때의 그 주소 `https://호스트[:포트]`, 없으면 빈 값(이슈 #20676 판 8). 콘솔은
    루프백에 묶이고, 평문 요청은 묶인 자리가 아니라 여기로 돌려보낸다."""
    if sitecfg.console_redirect() is None:
        return ""
    v = _site_str("console.redirect", "").rstrip("/")
    try:
        u = urllib.parse.urlsplit(v)
        # 다시 지은 글과 같은가로 경로·질의·계정·제어 문자(urlsplit 이 말없이 뗀다)를 함께 거른다
        ok = u.scheme == "https" and u.hostname and v.isascii() and u.port != 0 and v.lower() == f"https://{_hostport(u.hostname, u.port)}"
    except ValueError:
        ok = False
    if not ok:
        raise sitecfg.SiteError(f"site.toml 의 console.redirect 는 https://호스트:포트 꼴이어야 한다 — {sitecfg.local_path()}: {v!r}")
    return v


def _hostport(host, port=None):
    return (f"[{host}]" if ":" in host else host) + (f":{port}" if port else "")


CONSOLE_REDIRECT = _site_redirect()


def redirect_origin(port=None):
    """평문 요청을 돌려보낼 origin — `port` 를 주면 같은 호스트의 그 포트(미리보기). 빈 값이면 묶인 주소다(`tlsserve.Server`)."""
    if not CONSOLE_REDIRECT or port is None:
        return CONSOLE_REDIRECT
    return f"https://{_hostport(urllib.parse.urlsplit(CONSOLE_REDIRECT).hostname, port)}"


# 유닛이 파이썬 스크립트를 부르는 인터프리터(이슈 #1165, 팀 콘솔 P7) — site.toml `[console] python`. 기본 `DEFAULT_PYTHON`
# 이라 값이 없으면 그린 유닛이 옛 파일과 글자 그대로 같다. 시스템 파이썬이 3.9 인 머신(Rocky)은 3.11 을 가리킨다.
# `units.values()` 의 `@PYTHON@` 가 읽는다. 값이 기본과 다를 때만 유닛이 PATH 줄을 싣는다(`units.path_env`).
# 빈 값·공백뿐인 값은 기본으로 떨어진다(`_site` 가 빈 값을 거르고, 공백은 아래서 뗀다).
DEFAULT_PYTHON = "/usr/bin/python3"
CONSOLE_PYTHON = str(_site("console.python", DEFAULT_PYTHON)).strip() or DEFAULT_PYTHON
# 콘솔만 갈아탈 파이썬(이슈 #20670) — site.toml `[console] serve_python`. 비면 유닛이 부른 파이썬 그대로다. 위 `python` 은 모든 유닛에
# 걸려서 따로 둔다. 읽는 곳은 `servepy.switch`(콘솔이 뜰 때)와 자체 점검이다.
SERVE_PYTHON = os.path.expanduser(str(_site("console.serve_python", "")).strip())

# 경로 접두(이슈 #1157, 팀 콘솔 P3). `BASE_PATH` 는 역프록시가 붙이는 접두(`/watchdog`) — 빈 값이거나 `/` 로 시작하고
# `/` 로 안 끝난다. 꼴이 어긋나면 콘솔이 안 뜬다(`validate_console` 이 `main()` 첫머리에서 거절 — import 때는 던지지 않아
# CLI 가 이 모듈을 그대로 읽는다). 콘솔 모드(`[console] mode`)는 팀 모드와 함께 걷었다(이슈 #2294) — 사이트가 `team` 을
# 적었으면 `validate_console` 이 거절한다. `COOKIE_SECURE` 는 요청 헤더가 아니라 설정이 정하고 기본은 False 다(판 B 3.1 —
# 콘솔 몫의 기본이고, 팀 서버의 기본 True 는 `server/app.py` 가 사이트에 그 키가 없을 때 정한다).
BASE_PATH = _site("console.base_path", "")


# 요청마다의 접두(이슈 #2294 판 F 3.8). 사외 길로 중계된 요청은 서버가 101 머리로 준 접두(`<base_path>/c/<아이디>`)가 이 스레드의
# 요청 값이다 — `Handler` 가 요청 진입에서 심고 `finally` 에서 지운다. 화면·`Location`·자산 주소는 `BASE_PATH` 가 아니라
# `base_path()` 를 읽는다. 스레드 지역이라 요청 둘이 서로의 접두를 못 본다.
_RB = threading.local()


def base_path():
    """지금 요청의 접두 — 요청 지역 값(중계 요청)이 있으면 그것, 없으면 `BASE_PATH`(부를 때 읽는다 — 시험이 갈아 끼운다)."""
    v = getattr(_RB, "value", None)
    return BASE_PATH if v is None else v


def set_request_base(value, origin="", ticket=""):
    """이 스레드의 요청 접두를 심는다(`None` 이면 지운다). `origin` 은 사외 길의 바깥 origin(`https://<서버 호스트>` —
    `tlsserve.RelayAddr.origin`)이고, `ticket` 은 표 주소로 온 요청의 표(`tlsserve.relay_ticket`, 이슈 #20059 판 1)다.
    둘 다 접두와 함께 심고 함께 지운다(사외 링크 설계 3.2)."""
    _RB.value = value
    _RB.origin = (origin or "") if value is not None else ""
    _RB.ticket = (ticket or "") if value is not None else ""


def request_ticket():
    """이 스레드 요청의 표 — 표 주소로 온 사외 길 요청이면 그 값, 아니면(사내 요청 포함) 빈 값."""
    return getattr(_RB, "ticket", "") or ""


def set_door_ticket(value):
    """직접 주소의 문(이슈 #20757)이 확인한 표를 이 스레드의 요청에 심는다. 중계의 표(`request_ticket`)와 따로 둔다 — 손님 판정과 중계 접두는
    중계의 표만 본다."""
    _RB.door = value or ""


def door_ticket():
    return getattr(_RB, "door", "") or ""


def any_ticket():
    """표로 온 요청이면 그 표(중계의 것이든 문의 것이든), 아니면 빈 값. 표는 쿠키 없이 넘어오니 격리 머리 없는 응답과 쓰기 토큰이 나가면 안 된다."""
    return request_ticket() or door_ticket()


def set_public_only(on):
    """등록하지 않고도 여는 주소라서만 문을 지난 요청이라는 표시(이슈 #20757). 그 응답에는 셸도 쓰기 토큰도 싣지 않는다 — `auth.page_token` 과
    `console.Handler._send_bytes` 가 본다."""
    _RB.public_only = bool(on)


def public_only():
    return bool(getattr(_RB, "public_only", False))


def request_is_relay():
    """이 스레드에 요청 접두가 심겨 있나 — 사외 길(중계)로 온 요청이다."""
    return getattr(_RB, "value", None) is not None


def request_outside_base():
    """사외 길 요청의 바깥 절대 주소 `<origin><접두>`(예 `https://esqdev.inswave.kr/watchdog/c/alice`). origin 을 모르면
    접두만 준다(루트 상대 주소로 떨어진다). 사외 길 요청이 아니면 빈 값 — 설정 DB 를 열지 않고 스레드 값만 읽는다."""
    if not request_is_relay():
        return ""
    return (getattr(_RB, "origin", "") or "") + base_path()


def _site_cookie_secure():
    v = sitecfg.get("console.cookie_secure")
    if v is None:
        return False
    if not isinstance(v, bool):
        raise sitecfg.SiteError(f"site.toml 의 console.cookie_secure 는 true/false 여야 한다 — "
                                f"{sitecfg.site_path()}: {v!r}")
    return v


COOKIE_SECURE = _site_cookie_secure()


def prebuild_on(env=None):
    """자주 여는 화면 미리 짓기(이슈 #20060 판 3, `prebuild.py`)를 켤지 — 환경변수 `WATCHDOG_PREBUILD=0` 이면 끈다, 그 밖은
    site.toml `[console] prebuild`(true/false, 적지 않으면 켬). 콘솔 기동(`console.main`)이 한 번 읽는다."""
    env = os.environ if env is None else env
    if env.get("WATCHDOG_PREBUILD", "").strip() == "0":
        return False
    v = sitecfg.get("console.prebuild")
    if v is None:
        return True
    if not isinstance(v, bool):
        raise sitecfg.SiteError(f"site.toml 의 console.prebuild 는 true/false 여야 한다 — {sitecfg.site_path()}: {v!r}")
    return v
# GitHub 로그인(OAuth 앱) — 서버 모듈의 포털 로그인과 파일 보기의 비밀 자리가 읽는다. 비밀값은 site.toml 이 아니라 0600 파일에 둔다.
GITHUB_LOGIN = {
    "client_id": _site_str("auth.github.client_id", ""),
    "secret_file": os.path.expanduser(
        _site_str("auth.github.secret_file", wdhome.path("github-login-secret"))),
}


def issue_id_ceiling():
    """이슈 번호 상한(이슈 #1165 A7, spec 2026-10-16-team-migration Z1) — site `[issue] id_ceiling`. 0 이면 없다(기본).
    팀 콘솔은 20000 이다: 옮긴 이슈가 번호를 그대로 쓰고 개인 콘솔 새 이슈가 20001 부터라, 팀 콘솔이 그 위로
    번호를 내면 두 콘솔의 같은 번호가 다른 이슈가 된다. 부를 때 읽는다(`sitecfg` 캐시 — 테스트가 site 를 바꾼다).
    0 이상의 정수가 아니면 `SiteError` — 조용히 0(상한 없음)으로 눕히면 적은 상한이 사라진 것이 안 보인다."""
    v = sitecfg.get("issue.id_ceiling")
    if v is None:
        return 0
    if isinstance(v, bool) or not isinstance(v, int) or v < 0:
        raise sitecfg.SiteError(f"site.toml 의 issue.id_ceiling 은 0 이상의 정수여야 한다 — "
                                f"{sitecfg.site_path()}: {v!r}")
    return v


def base_path_problem(value):
    """`BASE_PATH` 값의 꼴 문제(문자열) — 없으면 빈 값."""
    if not isinstance(value, str):
        return f"문자열이어야 한다: {value!r}"
    if value == "":
        return ""
    if not value.startswith("/") or value.endswith("/") or value.startswith("//"):
        return f"비었거나 / 로 시작하고 / 로 끝나지 않아야 한다(예: /watchdog): {value!r}"
    if any(c.isspace() or c in "?#" for c in value):
        return f"빈칸·?·# 은 못 쓴다: {value!r}"
    return ""


def github_fake_on():
    """시험용 가짜 GitHub 로그인 스위치(`WATCHDOG_GITHUB_FAKE=1`)가 켜졌는가 — 부를 때 읽는다.
    켜졌다고 곧 쓰이는 것은 아니다: `github_fake_problem()` 이 빈 값일 때만 서버 모듈의 `server/webauth.py` 가 고정 응답을 낸다."""
    return os.environ.get("WATCHDOG_GITHUB_FAKE") == "1"


def github_fake_problem():
    """가짜 GitHub 로그인을 켜면 안 되는 사유(문자열) — 괜찮으면 빈 값. 이 스위치는 로그인 확인을 통째로 건너뛰므로
    **아래 다섯을 모두 만족할 때만** 허용한다(스위치가 꺼져 있으면 빈 값):
    ① 바인드가 루프백 ② 관제소 공개 주소(`OPS_SVC_BASE`, site `[console] url`)의 호스트가 루프백 ③ 로그인 쿠키에
    `Secure` 를 붙이지 않는 설정(`COOKIE_SECURE` 가 거짓) ④ 운영 DB(`~/.watchdog/tracker.db`, 팀 서버의
    `~/.watchdog-server/tracker.db`)가 아님 ⑤ 운영 사이트 설정(`~/.watchdog/site.toml`, `~/.watchdog-server/site.toml`)이 아님. ②③ 이 역프록시 뒤 실배포를 가른다 — 그런 설치는 공개 주소와 `Secure` 쿠키를 쓴다.
    다섯은 **그 설정이 사본 콘솔처럼 보이는지**만 재고, 운영인지 아닌지를 증명하지는 않는다."""
    if not github_fake_on():
        return ""
    import urllib.parse
    # 운영 자리는 기본 뿌리와 지금 뿌리(`WATCHDOG_HOME`) 둘 다다(이슈 #20204) — 이름 있는 벌도 운영이다.
    lives = {os.path.realpath(wdhome.default_root()), os.path.realpath(wdhome.root())}
    if not sitecfg.is_loopback(CONSOLE_BIND):
        return f"루프백이 아닌 곳({CONSOLE_BIND!r})에 바인드했다"
    host = urllib.parse.urlsplit(OPS_SVC_BASE).hostname or ""
    if not sitecfg.is_loopback(host):
        return f"관제소 공개 주소({OPS_SVC_BASE!r})의 호스트가 루프백이 아니다(site.toml [console] url / WATCHDOG_OPS)"
    if COOKIE_SECURE:
        return "로그인 쿠키에 Secure 를 붙이는 설정이다(site.toml [console] cookie_secure 를 false 로)"
    db = os.environ.get("WATCHDOG_TRACKER_DB", wdhome.path("tracker.db"))
    if os.path.realpath(db) in {os.path.join(live, "tracker.db") for live in lives}:
        return "운영 DB 를 쓴다(WATCHDOG_TRACKER_DB 를 사본으로)"
    if os.path.realpath(sitecfg.site_path()) in {os.path.join(live, "site.toml") for live in lives}:
        return "운영 site.toml 을 읽는다(WATCHDOG_SITE 를 사본으로)"
    # 팀 서버의 운영 자리(이슈 #2294 판 B 3.1) — 서버는 `~/.watchdog-server/` 의 DB 와 사이트 파일을 쓴다.
    srv = os.path.realpath(os.path.expanduser("~/.watchdog-server"))
    if os.path.realpath(db) == os.path.join(srv, "tracker.db"):
        return "서버 운영 DB 를 쓴다(WATCHDOG_TRACKER_DB 를 사본으로)"
    if os.path.realpath(sitecfg.site_path()) == os.path.join(srv, "site.toml"):
        return "서버 운영 site.toml 을 읽는다(WATCHDOG_SITE 를 사본으로)"
    return ""


def team_mode_problem():
    """사이트 설정이 없어진 팀 모드를 적었으면 그 거절 글, 아니면 빈 값 — 부를 때 읽는다. `[console] mode` 는 팀 모드와 함께
    걷었다(이슈 #2294). `personal` 이나 키 없음은 통과하고, 그 밖의 값(곧 `team`)은 콘솔을 띄우지 않는다 — 팀 쪽 몫은
    서버 모듈이 맡으므로 팀 사이트 설정으로 개인 콘솔이 조용히 뜨면 어느 쪽도 아닌 콘솔이 선다."""
    mode = sitecfg.get("console.mode")
    if mode is None or mode == "personal":
        return ""
    return (f"팀 모드는 없어졌다 — 서버 모듈은 `watchdog-server` 로 깐다(bin/watchdog-server init·serve, docs/deploy.md). "
            f"개인 콘솔로 띄우려면 {sitecfg.site_path()} 의 [console] mode = {mode!r} 줄을 지워라")


def validate_console():
    """콘솔 시작 검사 — 사이트가 팀 모드를 적었거나 경로 접두 꼴이 어긋나거나 가짜 로그인이 사본 콘솔 꼴이 아닌 설정에서
    켜지면 `SystemExit`(콘솔 `main()` 첫머리)."""
    team = team_mode_problem()
    if team:
        raise SystemExit(f"console: {team}")
    why = base_path_problem(BASE_PATH)
    if why:
        raise SystemExit(f"console: base_path {why} (site.toml [console] base_path)")
    fake = github_fake_problem()
    if fake:
        raise SystemExit(f"console: WATCHDOG_GITHUB_FAKE 는 시험용 사본 콘솔에서만 켠다 — {fake}")


# 관제소(8097)·미리보기(8100)·ttyd 가 함께 싣는 TLS 인증서(이슈 #732). **키는 저장소 밖이다** —
# 폰·데스크톱이 믿는 CA 가 서명한 키라, 새면 그 신뢰가 통째로 샌다. 발급·갱신 명령은 docs/deploy.md
# 「인증서」. 자리는 env `WATCHDOG_TLS_CERT`·`_KEY` → site.toml `[tls]` → 홈 아래 `<REL>`.
# REL 은 중립 기본값이다 — 사용자 관제소는 site.toml 로 자기 인증서 자리를 적는다.
TLS_CERT_REL = ".watchdog/tls/console.crt"
TLS_KEY_REL = ".watchdog/tls/console.key"
TLS_CERT = os.environ.get("WATCHDOG_TLS_CERT") or os.path.expanduser(
    _site("tls.cert", wdhome.path("tls", "console.crt")))
TLS_KEY = os.environ.get("WATCHDOG_TLS_KEY") or os.path.expanduser(
    _site("tls.key", wdhome.path("tls", "console.key")))

# 폰 앱에 알림을 직접 보내는 Firebase 서비스 계정 키 파일(이슈 #20594 판 2) — **비밀 파일이라 내용은 어디에도 적지 않는다**.
# 자리는 env `WATCHDOG_FIREBASE_KEY` → site.toml `[firebase] key_file` → 홈 아래 `firebase-key.json`. 파일이 없으면 직접 보내기만 꺼진다.
FIREBASE_KEY = os.environ.get("WATCHDOG_FIREBASE_KEY") or os.path.expanduser(
    _site_str("firebase.key_file", wdhome.path("firebase-key.json")))
# 관제소가 스스로 만드는 웹 푸시(VAPID) 비밀 키(이슈 #20775, `wppush`) — **비밀 파일이다**. 자리는 env `WATCHDOG_APP_PUSH_KEY` → 홈 아래
# `app-push-key.pem`. 파일이 없으면 바로 보내기만 꺼진다.
APP_PUSH_KEY = os.environ.get("WATCHDOG_APP_PUSH_KEY") or wdhome.path("app-push-key.pem")


def _default_base():
    """바인드 주소로 짓는 관제소 주소. 루프백이고 인증서 파일이 없으면 평문(`tlsserve.context_for_bind`
    가 그때 평문으로 띄운다), 아니면 https — 평문은 같은 포트에서 308 로 https 에 돌려보낸다."""
    scheme = "http" if (sitecfg.is_loopback(CONSOLE_BIND)
                        and not os.path.isfile(TLS_CERT)) else "https"
    host = CONSOLE_BIND.strip("[]")
    host = f"[{host}]" if ":" in host else host
    return f"{scheme}://{host}:{CONSOLE_PORT}"


# 관제소 주소 — 링크·알림·세션 CLI 가 이 값으로 콘솔을 부른다. env `WATCHDOG_OPS` → site.toml
# `console.url` → 바인드에서 짓기. **https 가 원칙이다**(이슈 #732) — 폰 Chrome 이 발급한 설치형
# 앱(WebAPK)은 범위를 https 로 받아 http 링크를 못 잡는다. 루프백 평문은 혼자 쓰는 기본값이다.
# 부르는 주소와 보일 주소가 다른 자리(API 세션의 상자는 중계를 부른다, 이슈 #20637)는 보일 주소를 env `WATCHDOG_LINK` 로 준다.
OPS_SVC_BASE = os.environ.get("WATCHDOG_LINK") or os.environ.get("WATCHDOG_OPS") or _site("console.url", None) or CONSOLE_REDIRECT or _default_base()
# 옮기기 전 관제소 origin(site.toml `console.legacy_urls`) — DB·알림·브리핑에 쌓인 URL 이 이 모양으로
# 남는다. 허용목록(`notifications._safe_loc`·`briefing._clip_suggestions`)이 판정 전에
# `upgrade_console_url` 로 접는다. 옛 주소가 필요한 테스트도 이 상수에서 짓는다.
LEGACY_OPS_BASES = tuple(_site_list("console.legacy_urls"))

# 켤 플러그인(이슈 #929). None 이면 plugins/ 와 바깥 경로(`plugin_path`) 아래 찾은 것을 켜되 `OFF_BY_DEFAULT`(`OFF_MARK`)
# 파일이 든 것은 뺀다. 그것은 목록에 적거나 `[plugins.<이름>] enabled = true` 로 켠다(`wanted_plugins`, #20632).
# 환경변수 WATCHDOG_PLUGINS(쉼표 목록)가 있으면 그것이 이긴다 — 읽는 곳은
# plugin_registry.load_all 이다(호출 시점). 없으면 site.toml `plugins.enabled`(이슈 #1050) —
# 목록을 주면 빈 목록도 그대로다(「아무것도 안 켠다」, env 의 빈 값과 같은 뜻).
def site_plugins():
    """사이트 설정이 적은 켤 플러그인의 목록, 안 적었으면 None."""
    v = sitecfg.get("plugins.enabled")
    return [s.strip() for s in v.split(",") if s.strip()] if isinstance(v, str) else list(v) if v is not None else None


PLUGINS_ENABLED = site_plugins()


def upgrade_console_url(url):
    """옛 관제소 URL 이면 현재 `OPS_SVC_BASE` 로 접고, 아니면 그대로 돌려준다.

    origin 자신 또는 그 아래(`/`·`?`·`#` 경계)만 접는다 — 접두 비교만 하면
    `:8097` 이 `:80971` 같은 남의 포트를 삼켜 관제소 주소로 둔갑시킨다."""
    if not isinstance(url, str):
        return url
    for old in LEGACY_OPS_BASES:
        if url == old or (url.startswith(old) and url[len(old)] in "/?#"):
            return OPS_SVC_BASE.rstrip("/") + url[len(old):]
    return url


# code-server 열기 링크(`/o/<슬러그>` → 302). env `ESQ_CS_BASE` → site.toml `code.server_url`.
# **비면 링크를 안 그린다**(`codeopen.url_for` 가 None — 빈 base 로 상대 URL 을 짓지 않는다).
# **스킴은 https 가 계약이다** — 평문 http 로 주면 브라우저가 그 오리진을 보안 컨텍스트로 안 봐서
# webview 가 통째로 죽는다(마크다운 미리보기·mermaid 가 빈 화면, "crypto.subtle is not available").
# 편집만 멀쩡해서 링크가 멀쩡해 보이는 게 함정 — `bin/esq-open` 의 같은 흉터다.
CODE_SERVER_BASE = os.environ.get("ESQ_CS_BASE") or _site("code.server_url", "")
# 슬러그를 푸는 저장소. **이 목록이 곧 허용목록이다** — 여기 없는 저장소의
# 워크트리는 URL 로 안 열린다(경로를 입력에서 받지 않으려면 출처가 유한해야 한다).
# env `ESQ_CS_REPOS`(`:` 목록) → site.toml `code.repos`(목록) → 빈 목록.
_cs_repos = os.environ.get("ESQ_CS_REPOS")
CODE_OPEN_REPOS = tuple(
    os.path.expanduser(p)
    for p in (_cs_repos.split(":") if _cs_repos else _site_list("code.repos")) if p)

# 코드 탐색 `/code`(이슈 #341) — ref 스냅샷 캐시. **키는 ref 가 아니라 sha** 다:
# 브랜치가 앞으로 가면 sha 가 바뀌어 새 스냅샷이 생기고 옛것은 evict 대상이
# 된다. `git grep <ref>` 는 저장소 전체 0.9초라 타이핑마다 못 부르고,
# 스냅샷+rg 는 6~51ms 다(2026-09-04 실측). 스냅샷은 저장소 내용의 사본이라
# ~/.watchdog 밖으로 안 나가고 백업 대상도 아니다(재생성 1.3초).
CODE_CACHE_ROOT = os.environ.get("WATCHDOG_CODE_CACHE",
                                 wdhome.path("code-cache"))
# 통합검색 코드 본문 갈래(이슈 #1381 ③) — 로컬 `develop` 을 상시 따라가는 EdgeSquare 워크트리.
# 돋보기는 정확 SHA 스냅샷 대신 여기를 rg 로 훑는다(스냅샷은 `/code` 전용으로 남는다).
# env `WATCHDOG_CODE_LATEST` → site.toml `code.latest_worktree` → 빈 값. 빈 값이면 돋보기가 `edge` 저장소
# 자리 아래 `.worktrees/latest-develop`(`esq-latest.service` 가 유지하는 자리)으로 읽는다. 없으면 화면이 그렇게 말한다.
CODE_LATEST_WORKTREE = os.path.expanduser(
    os.environ.get("WATCHDOG_CODE_LATEST") or _site_str("code.latest_worktree", ""))
# 통합검색 본문 색인(이슈 #1382) — `search.db`(색인 파일)·`.lock`(색인기 단일 쓰기)·`symbols/`. 원천에서 다시
# 짓는 파생물이라 백업 대상이 아니다(`state_backup.sources()` 에 안 적는다) — 지우면 색인기가 다시 짓는다.
SEARCH_DIR = os.path.expanduser(os.environ.get("WATCHDOG_SEARCH_DIR") or wdhome.path("search"))
# 중립 작업 폴더(이슈 #20179) — 저장소 없는 세션(이슈 없는 발사·`repo:none` 이슈)이 뜨는 자리. site `[repos] neutral_dir`,
# 없으면 `~/.watchdog/no-repo`. 이 PC 에만 있고 처음 띄울 때 만든다(`repos.launch_path`). 빈 폴더라 백업 대상이 아니다.
def _neutral_dir():
    """site `[repos] neutral_dir` — 빈 값(공백뿐 포함)이거나 `~` 를 편 뒤에도 상대경로면 기본값으로 두고 stderr 에 한 줄
    남긴다. 상대경로는 부르는 쪽 cwd 에 따라 다른 곳이 되고, 빈 값은 저장소 폴더를 잘못 가리킨다."""
    default = wdhome.path("no-repo")
    raw = _site_str("repos.neutral_dir", "")
    if not raw:
        return default
    path = os.path.expanduser(raw.strip()) if raw.strip() else ""
    if not path or not os.path.isabs(path):
        print(f"[config] site.toml 의 repos.neutral_dir 는 절대경로여야 한다({raw!r}) — 기본값 {default} 를 쓴다",
              file=sys.stderr)
        return default
    return path


NEUTRAL_DIR = _neutral_dir()


def _site_places():
    """site.toml `[search.places]`(이름 = 경로) — 없으면 None. 표가 아니거나 값이 문자열이 아니면 `SiteError`."""
    v = sitecfg.get("search.places")
    if v is None:
        return None
    if not isinstance(v, dict) or not all(isinstance(k, str) and isinstance(p, str) and p
                                          for k, p in v.items()):
        raise sitecfg.SiteError(f"site.toml 의 search.places 는 「이름 = \"경로\"」 표여야 한다 — "
                                f"{sitecfg.site_path()}: {v!r}")
    return dict(v)


# 통합검색 저장소 밖 허용 자리(이슈 #1409, 설계 4.2) — 자리 이름 → 경로. `/f/<자리>/<경로>`(`fileview`)와 이름 색인의
# 밖 자리 원천이 **이 표 하나**를 읽는다. `@edge/` 로 시작하는 값은 edge 저장소 자리 아래다 — 등록 표에서 읽으니
# import 때 풀지 않는다(`fileview.places()` 가 부를 때 푼다 — `watchdog` 자리만 상태 뿌리라 import 때 정한다). site.toml `[search.places]` 가 있으면 통째로 바꾼다.
# 팀 모드는 이 표를 쓰지 않는다(설계 4.7 — 자리를 등록하지 않는다).
SEARCH_PLACES = _site_places() or {
    "watchdog": wdhome.path(),
    "documents": "~/Documents",
    "downloads": "~/Downloads",
    "esq-qa": "~/esq-qa",
    "evidence": "@edge/evidence",
    "sp-evidence": "@edge/docs/superpowers/evidence",
    "kit": "@edge/webapp-manager/build/customizing-kit",
    "built-docs": "@edge/webapp-manager/build/docs",
}
# 스냅샷에서 빼는 것 — 검색 대상이 아닌 이진. **뺀 파일도 열 수는 있다**
# (뷰어가 `git show` 로 낸다). 713MB → 340MB, 2.6초 → 1.3초(실측).
CODE_SNAPSHOT_EXCLUDE = ("*.png", "*.gif", "*.jpg", "*.jpeg", "*.ico", "*.woff",
                         "*.woff2", "*.dll", "*.exe", "*.jar", "*.zip", "*.pdf",
                         "*.docx", "*.pptx", "*.xlsx")
# 저장소별 제외 디렉터리 — EdgeSquare 의 agent-win 은 C# 이라 Java 탐색과 무관.
# claude-home 은 코드보다 기록이 크다(2026-09-04 실측 `git archive` 1.78GB):
# `projects/` 세션 전사 jsonl 1,621MB(코드 아님 — 빼지 않으면 내보내기가 60초
# 타임아웃에 걸리고 타이핑마다 1.6GB 를 훑는다) · `.local/evolving-ui-backups`
# UI 사본 더미 17MB·647 파일(검색 300줄 예산을 먹는다). 뺀 뒤 65MB·0.2초.
CODE_SNAPSHOT_EXCLUDE_DIRS = {"edge": ("agent-win",),
                              "claude": ("projects", ".local/evolving-ui-backups")}
# 워크트리 변경분 모으기(이슈 #1722 D4)가 빼는 **추적 안 된** 빌드 산출물 자리 — 경로 어느 조각이든
# `CHANGES_BUILD_DIRS` 면, 첫 조각이 아닌 조각이 `CHANGES_NESTED_BUILD_DIRS` 면(모듈 밑 `bin/` 은 IDE 산출물,
# 저장소 루트 `bin/` 은 도구 소스라 남긴다) 뺀다.
CHANGES_BUILD_DIRS = ("build", "out", "target")
CHANGES_NESTED_BUILD_DIRS = ("bin",)
# 상한이 **저장소 합산**이면 횡단 검색이 두 저장소를 번갈아 만지며 서로를
# 축출한다 — 질의마다 1.3초짜리 재생성이 돈다(실측 2026-09-07: 이미 edge 5 +
# claude 5 로 합산 10 에 붙어 있었다). 그래서 **저장소마다** 센다.
# 디스크는 edge 360MB·claude 71MB 각각 × 6 ≈ 2.6GB 이고 여유는 519GB 다.
CODE_SNAPSHOT_MAX_PER_REPO = 6   # 저장소마다, 마지막 접근 오래된 것부터 지운다
CODE_SNAPSHOT_TTL_SEC = 7 * 86400
CODE_LOCK_STALE_SEC = 600        # 죽은 프로세스의 lock — 이보다 오래면 지우고 다시
CODE_PENDING_DEADLINE_SEC = 30   # 추적 조각이 「스냅샷 준비 중」이라고만 말하는 시한 — 넘으면
                                 # 까닭과 탈출 길을 낸다(이슈 #1329). 첫 생성은 1~3초다

# 화면 미리보기 서버(이슈 #380 배치 B) — 콘솔과 **다른 포트**. WebSquare 엔진이
# `sessionStorage` 를 만져 `allow-same-origin` 이 필수인데, 그걸 콘솔과 같은
# 오리진에서 주면 `codeview` 주석의 사슬(`window.open('/notifications')` → CSP 없는
# 콘솔 DOM → 토큰 hidden → 상태 변경 POST)이 그대로 열린다. 포트를 가르면
# "same origin" 이 `:8100` 을 가리켜 콘솔에 닿지 않는다(실측: 같은 CSP 를 같은
# 오리진에서 돌린 대조군은 parent.document·localStorage 가 전부 뚫렸다).
# **환경변수로 못 바꾼다.** 이 상수가 격리의 유일한 원인이라, 밖에서 `8097` 로
# 돌릴 수 있으면 그 한 줄로 격리가 통째로 무너진다. 8095·8097(콘솔)·8098·
# 8099(ttyd)는 이미 차 있다(실측).
PREVIEW_PORT = 8100
# 미리보기가 여는 **유일한** 디렉터리. 넓히면 리포 전체 11,157 파일이 무인증으로
# 나가고, 그 안에 `config/<고객사>` 의 `application*.yml`·`env.sh` 11개가
# `password:`/`secret:` 을 담는다(실측). 이 포트엔 토큰 검사가 없다.
PREVIEW_DOC_ROOT = "webapp-manager/src/main/resources/ui/WebContent"
# 재생성한 wpack 모듈을 두는 자리. **스냅샷 밖이어야 한다** — 스냅샷은 `git archive`
# 산출물이라 한 번 오염되면 그 sha 의 트리가 더는 그 sha 가 아니다(shim·config_runtime
# 을 메모리에서 만들어 내는 것과 같은 계약). 키는 스냅샷과 같은 `<저장소>/<sha>` 라
# `codecache.evict` 가 스냅샷을 지울 때 같은 칸을 함께 지운다.
CODE_PREVIEW_ROOT = os.environ.get("WATCHDOG_CODE_PREVIEW",
                                   wdhome.path("code-preview"))


# ── 사외 길 응답 바꾸기(이슈 #2294 판 F 링크 설계 3.1·3.3) ───────────────────────────────────────────────
# 저장된 글(DB)에는 관제소 절대 주소(`OPS_SVC_BASE`·`LEGACY_OPS_BASES`)가 글자로 박혀 있어 사외 길 화면에서 직접 주소로 샌다.
# 출처를 고치지 않고 **응답이 나가는 자리**(`console.Handler._send_bytes`·`send_header` 의 Location·`_plugin_stream`)에서 사외
# 요청일 때만 바꾼다. 사내 요청은 바이트 하나 안 바뀐다. 사내 전용 주소(code-server·미리보기·터미널)는 넘기지 않고 콘솔의
# `/offsite/<호스트:포트>/…` 안내 화면으로 바꾼다. 경계는 주소 바로 뒤 글자가 호스트·포트에 이어질 수 없는 글자이거나 끝일 때만
# 이다 — `:8097` 이 `:80971` 을 삼키지 않는다(`upgrade_console_url` 은 문자열 하나 전체라 `/?#` 만 보지만 본문 속 주소는
# 따옴표·`<`·빈칸으로도 끝난다).
OUTSIDE_TEXT_TYPES = ("text/", "application/json", "application/javascript", "application/xml",
                      "application/x-ndjson", "image/svg+xml", "application/manifest+json")
OFFSITE_PATH = "/offsite/"
_HOST_TAIL = rb"(?![0-9A-Za-z._:-])"
# 사내 전용 origin 을 더 내는 자리 — config 가 console 을 import 하지 않도록 콘솔이 import 때 `console.ttyd_base` 를 건다.
_INTERNAL_ORIGIN_SOURCES = []


def register_internal_origin(fn):
    """사내 전용 origin 을 내는 인자 없는 함수를 건다(부를 때마다 읽는다 — 빈 값·예외는 목록에서 빠진다)."""
    if fn not in _INTERNAL_ORIGIN_SOURCES:
        _INTERNAL_ORIGIN_SOURCES.append(fn)


def _origin_of(url):
    """`scheme://netloc` — http·https 주소가 아니면 빈 값."""
    try:
        p = urllib.parse.urlsplit((url or "").strip())
    except ValueError:
        return ""
    if p.scheme not in ("http", "https") or not p.netloc or "@" in p.netloc:
        return ""
    return f"{p.scheme}://{p.netloc}"


def console_bases():
    """사외 주소로 바꿀 관제소 절대 주소들 — `OPS_SVC_BASE` 와 옛 주소(`LEGACY_OPS_BASES`), 끝 `/` 를 떼고 중복 없이."""
    out = []
    for b in (OPS_SVC_BASE, *LEGACY_OPS_BASES):
        b = (b or "").strip().rstrip("/")
        if _origin_of(b) and b not in out:
            out.append(b)
    return tuple(out)


def internal_only_origins():
    """사외 길로 넘기지 않는 사내 전용 origin — `CODE_SERVER_BASE`, `OPS_SVC_BASE` 호스트의 `PREVIEW_PORT`, 걸린 함수
    (`console.ttyd_base`). 빈 값과 관제소 주소 자신은 뺀다."""
    cands = [CODE_SERVER_BASE]
    ops = _origin_of(OPS_SVC_BASE)
    if ops:
        p = urllib.parse.urlsplit(ops)
        host = p.hostname or ""
        if host:
            host = f"[{host}]" if ":" in host else host
            cands.append(f"{p.scheme}://{host}:{PREVIEW_PORT}")
    for fn in list(_INTERNAL_ORIGIN_SOURCES):
        try:
            cands.append(fn() or "")
        except Exception:  # noqa: BLE001 — 제공자 결함이 응답을 죽이지 않는다
            continue
    bases = set(console_bases())
    out = []
    for c in cands:
        o = _origin_of(c)
        if o and o not in out and o not in bases:
            out.append(o)
    return tuple(out)


def offsite_origin(hostport):
    """`/offsite/<호스트:포트>` 의 호스트:포트가 사내 전용 origin 의 것이면 그 origin, 아니면 None — 목록 밖은 안 보인다
    (안내 화면이 아무 주소나 띄우는 열린 링크 자리가 되지 않게)."""
    for o in internal_only_origins():
        if o.split("://", 1)[1] == hostport:
            return o
    return None


# 「이 머신 포트」(이슈 #20059 판 3, 설계 4.3) — 관제소 주소의 호스트에 붙은, 관제소 포트도 사내 전용 origin 도 아닌
# `http(s)://호스트:포트`(세션이 띄운 미리보기 서버 등). 사외 길에서는 `/offsite/<스킴>/<호스트:포트>/…` 로 바뀌고, 그
# 안내 화면이 등록부(`showreg`)를 찾아 `/show/<열쇠>/…` 로 연다. 판정은 `port_origin` 하나 — 바꾸기·되돌리기·안내 화면·
# 알림·결정 카드가 모두 이것을 부른다.
_PORT_SCHEMES = ("http", "https")
_PORT_HOSTPORT = r"((?:[0-9A-Za-z.-]+|\[[0-9A-Fa-f:.]+\])):(\d{1,5})"


def _hostport_key(host):
    """urlsplit 의 hostname(소문자, IPv6 는 대괄호 없음) → 주소에 쓰는 꼴(IPv6 는 대괄호)."""
    return f"[{host}]" if ":" in host else host


def port_hosts():
    """「이 머신 포트」로 볼 호스트 — 관제소 주소들(`console_bases()`)의 호스트, 소문자·중복 없이(IPv6 는 대괄호)."""
    out = []
    for b in console_bases():
        try:
            h = (urllib.parse.urlsplit(b).hostname or "").lower()
        except ValueError:
            continue
        if h and _hostport_key(h) not in out:
            out.append(_hostport_key(h))
    return tuple(out)


def console_ports():
    """관제소가 듣는 포트 — `CONSOLE_PORT` 와 관제소 주소들의 포트(스킴 기본 포트 포함)."""
    out = {CONSOLE_PORT}
    for b in console_bases():
        try:
            p = urllib.parse.urlsplit(b)
            out.add(p.port or {"http": 80, "https": 443}[p.scheme])
        except (KeyError, ValueError):
            continue
    return out


def _address(host):
    """주소 글자면 그 주소, 이름이면 None. `127.1`·`0` 처럼 줄여 적은 IPv4 는 브라우저처럼 읽는다."""
    import ipaddress            # 함수 안 — 이 모듈은 짧은 명령마다 실린다
    import socket
    try:
        if re.fullmatch(r"[0-9.]+", host):
            host = socket.inet_ntoa(socket.inet_aton(host))
        ip = ipaddress.ip_address(host)
    except (OSError, ValueError):
        return None
    return getattr(ip, "ipv4_mapped", None) or ip


def says_here(host):
    """「내 PC」라는 글자(루프백 주소, `localhost`, 개발 서버가 찍는 `0.0.0.0`)인가. 쓴 PC 마다 다른 곳이다 — 머신의 이름은 푸는 PC 마다 뜻이 달라
    넣지 않는다."""
    host = (host or "").lower().strip("[]")
    if (ip := _address(host)) is None:
        return ("." + host.rstrip(".")).endswith(".localhost")
    return ip.is_loopback or ip.is_unspecified


def _two_loopbacks(a, b):
    a, b = _address(a), _address(b)
    return bool(a and b and a.is_loopback and b.is_loopback and a.version == b.version and a != b)


def is_console(scheme, host, port):
    """관제소 자신의 주소인가 — 누가 썼든 관제소의 것이다. 관제소 주소가 루프백이면 「내 PC」라는 다른 글자로 적은 것도 같다. 다만 루프백
    주소끼리는 같은 판이면 같은 주소여야 한다(`127.0.0.2` 는 `127.0.0.1` 이 아니고, `[::1]` 은 `localhost` 가 풀리는 주소다)."""
    host = (host or "").lower().strip("[]")
    for b in console_bases():
        p = urllib.parse.urlsplit(b)
        if (scheme, port) == (p.scheme, p.port or {"http": 80, "https": 443}[p.scheme]) and (
                host == p.hostname or says_here(host) and says_here(p.hostname) and not _two_loopbacks(host, p.hostname)):
            return True
    return False


def pc_port_path(scheme, host, port, pc):
    """작업자 `pc` 의 포트를 여는 관제소 안 주소의 앞부분(끝 `/` 와 접두 없음) — `/offsite/<스킴>@<PC>/<호스트:포트>`."""
    return f"{OFFSITE_PATH}{scheme}@{pc}/{_hostport_key(host)}:{port}"


def port_origin(scheme, hostport, pc=""):
    """`스킴`·`호스트:포트` 가 「이 머신 포트」면 `스킴://호스트:포트`, 아니면 None(설계 4.3). 바꾸기·되돌리기·`/offsite/` 안내
    화면·알림·결정 카드가 모두 이 판정 하나를 쓴다 — 관제소 포트와 사내 전용 origin 은 지금 규칙의 몫이라 뺀다.

    `pc` 는 그 주소를 쓴 PC 다(빈 글이면 관제소 PC). 작업자가 쓴 루프백 주소는 그 PC 의 포트이고, 누가 썼는지 모르면(None) 루프백 주소는
    None 이다 — 관제소 PC 의 같은 포트로 짐작하지 않는다. 관제소의 주소로 적은 것은 누가 썼든 관제소의 포트다."""
    if scheme not in _PORT_SCHEMES or not isinstance(hostport, str):
        return None
    m = re.fullmatch(_PORT_HOSTPORT, hostport)
    if not m:
        return None
    host, port = m.group(1).lower(), int(m.group(2))
    if pc != "" and says_here(host):
        return f"{scheme}://{host}:{port}" if pc and 0 < port <= 65535 else None
    if host not in port_hosts() or not 0 < port <= 65535 or port in console_ports():
        return None
    origin = f"{scheme}://{host}:{port}"
    return None if origin in internal_only_origins() else origin


_PORT_URL = re.compile(r"(https?)://((?:[0-9A-Za-z.-]+|\[[0-9A-Fa-f:.]+\]):\d{1,5})(?=[/?#]|$)")


def port_offsite_url(url, outside):
    """주소 하나가 「이 머신 포트」로 시작하면 `<outside>/offsite/<스킴>/<호스트:포트><나머지>`, 아니면 받은 그대로(알림 몫).
    알림은 어느 PC 가 썼는지 모른다 — 다른 PC 가 있으면 루프백 주소는 그대로 둔다."""
    if not isinstance(url, str) or not url:
        return url
    m = _PORT_URL.match(url)
    if not m or port_origin(m.group(1), m.group(2)) is None:
        return url
    if says_here(m.group(2).rpartition(":")[0]):
        import sessguard        # 늦은 import(고리)
        try:
            if sessguard.has_far():
                return url
        except sessguard.RegistryError:
            return url
    return f"{outside.rstrip('/')}{OFFSITE_PATH}{m.group(1)}/{m.group(2)}{url[m.end():]}"


_PLAN_CACHE = {}


def _rewrite_plan(bases, internals, hosts=()):
    """(정규식, 빨리 거르는 바늘, 사내 전용 origin → 호스트:포트 바이트) — 주소 묶음마다 한 번 짓는다. `hosts`(「이 머신
    포트」 호스트)가 있으면 정규식 끝에 그 갈래를 잇는다 — 관제소 주소·사내 전용 origin 대안이 **앞**이라 같은 자리에서는
    그쪽이 먼저 먹는다. 갈래 묶음 1·2·3 은 스킴·호스트·포트다(다른 대안에서는 None)."""
    key = (bases, internals, hosts)
    plan = _PLAN_CACHE.get(key)
    if plan is None:
        alts = sorted({*bases, *internals}, key=len, reverse=True)
        port_alt = (b"|(https?)://(" + b"|".join(re.escape(h.encode()) for h in hosts) + rb"):(\d{1,5})") if hosts else b""
        rx = re.compile(b"(?:(?:" + b"|".join(re.escape(a.encode()) for a in alts) + b")" + port_alt + b")" + _HOST_TAIL)
        needles = set()
        for a in alts:
            netloc = a.split("://", 1)[1].split("/", 1)[0]
            host = re.sub(r":\d*$", "", netloc) if not netloc.endswith("]") else netloc
            needles.add(host.encode())
        offs = {o.encode(): o.split("://", 1)[1].encode() for o in internals}
        plan = (rx, tuple(needles), offs)
        if len(_PLAN_CACHE) > 16:
            _PLAN_CACHE.clear()
        _PLAN_CACHE[key] = plan
    return plan


# 쓴 대로 내는 글(이슈 #20149 설계 2.3) — 사람이 읽고 복사하는 코드와 명령에 든 주소는 바꾸지 않는다. 바꾸면 복사해 돌린 명령이
# 로그인 화면을 받는다. 자리는 `<code>`·`<pre>`·고치는 칸(`<textarea>`)·`AS_WRITTEN` 표지 짝의 안쪽 글자와, 「명령 복사」 단추가 읽는
# `data-copy` 속성 값이다. 안쪽에 선 여는 태그(`<a href>` 등)는 눌러 여는 주소라 바꾼다. 링크를 담는 복사 단추에는 `data-copy` 를 쓰지 않는다.
# 표지 짝은 소스 줄·diff 처럼 `code`·`pre` 로 싸지 않는 칸이 낸다(`ui.as_written`) — 소스 글은 이스케이프돼 나오므로 같은 글자를 흉내 내지 못한다.
AS_WRITTEN = ("<!--as-written-->", "<!--/as-written-->")
# 원문 그대로 내는 형식 — 누르는 링크가 없고 사람이 읽거나 복사하거나 저장한다(게이트 로그 원문, 브리프, 저장소의 txt·csv)
OUTSIDE_AS_IS_TYPES = ("text/plain", "text/csv", "text/markdown")


def _as_written_rx(lt):
    """구간을 여닫는 태그 — 묶음 1 은 닫는 `/`(JSON 의 `<\\/` 포함), 2 는 이름, 3 은 표지의 닫는 `/`, 4 는 표지 이름. `lt` 는 `<` 의 꼴."""
    mark = re.escape(AS_WRITTEN[0][4:-3].encode())
    return re.compile(lt + rb"(?:(\\?/)?((?i:code|pre|textarea|script))(?=[\s/>\\])|!--(/)?(" + mark + rb")--)")


_AS_WRITTEN_TAG = _as_written_rx(rb"<")
_AS_WRITTEN_TAG_U = _as_written_rx(rb"(?:<|\\u003c)")       # 스크립트에 싣는 JSON 은 `<` 를 `\u003c` 로 적는다
_COPY_ATTR = re.compile(rb'data-copy=\\?"[^"]*"')
_JSON_QUOTE = re.compile(rb'(?<!\\)(?:\\\\)*"')                 # 이스케이프 안 된 따옴표 — JSON 문자열의 끝


def _as_written_spans(data, in_json):
    """쓴 대로 둘 구간 [(시작, 끝)] — 자리 순서, 겹침은 바깥 것 하나로. 닫힘이 없으면 구간이 아니고, 닫는 태그는 가장 가까운 같은 이름과
    짝이 된다. 짝은 `<script>` 를 넘지 않고(스크립트 글 속 태그 조각이 화면 글과 짝이 되지 않게) JSON 이면 문자열 하나도 넘지 않는다."""
    rx = _AS_WRITTEN_TAG_U if b"\\u003c" in data else _AS_WRITTEN_TAG
    stack, depth, spans, pos = [], {}, [], 0                     # stack 은 (이름, 시작), depth 는 이름마다 열린 수
    for m in rx.finditer(data):
        if in_json and stack and _JSON_QUOTE.search(data, pos, m.start()):
            stack, depth = [], {}
        pos = m.end()
        name = (m.group(2) or m.group(4)).lower()
        if name == b"script":
            stack, depth = [], {}
        elif not (m.group(1) or m.group(3)):
            stack.append((name, m.start()))
            depth[name] = depth.get(name, 0) + 1
        elif depth.get(name):
            while True:
                top, start = stack.pop()                         # 안에서 안 닫힌 것은 함께 버린다
                depth[top] -= 1
                if top == name:
                    break
            while spans and spans[-1][0] >= start:
                spans.pop()
            spans.append((start, m.start()))
    return spans


def _in_open_tag(data, lo, hi, was):
    """`hi` 자리가 여는 태그 안인가 — [lo, hi) 의 마지막 `<`·`>` 로 정한다. 둘 다 없으면 앞 답(`was`)이다."""
    lt, gt = data.rfind(b"<", lo, hi), data.rfind(b">", lo, hi)
    n = 1
    u = data.rfind(b"\\u003c", lo, hi)
    if u > lt:
        lt, n = u, 6
    gt = max(gt, data.rfind(b"\\u003e", lo, hi))
    return was if lt == gt else lt > gt and data[lt + n:lt + n + 1].isalpha()


def _as_written_at(data, ats, in_json):
    """자리 목록 `ats`(오름차순) 가운데 쓴 대로 둘 것의 집합."""
    keep = set()
    spans = _as_written_spans(data, in_json)
    i, lo, tag = 0, 0, False
    for at in ats:
        while i < len(spans) and spans[i][1] <= at:
            i += 1
        if i == len(spans):
            break
        start = spans[i][0]
        if at < start:
            continue
        tag = _in_open_tag(data, max(start, lo), at, tag if lo > start else False)
        lo = at
        if not tag:
            keep.add(at)
    if b"data-copy=" in data:
        i = 0
        for m in _COPY_ATTR.finditer(data):
            while i < len(ats) and ats[i] < m.start():
                i += 1
            while i < len(ats) and ats[i] < m.end():
                keep.add(ats[i])
                i += 1
    return keep


def outside_text_type(ctype):
    """바꾸기 대상 글 형식인가 — 그림·영상·내려받기 바이너리와 원문 그대로 내는 형식(`OUTSIDE_AS_IS_TYPES`)은 손대지 않는다."""
    ct = (ctype or "").split(";", 1)[0].strip().lower()
    return bool(ct) and ct.startswith(OUTSIDE_TEXT_TYPES) and ct not in OUTSIDE_AS_IS_TYPES


def _rewrite(data, outside, ctype=""):
    """`data` 속 관제소 주소를 `outside` 로. `ctype` 이 HTML·JSON 이면 쓴 대로 둘 자리(`_as_written_at`)를 건너뛴다."""
    bases, internals = console_bases(), internal_only_origins()
    if not bases and not internals:
        return data
    rx, needles, offs = _rewrite_plan(bases, internals, port_hosts())
    if not any(n in data for n in needles):
        return data
    found = list(rx.finditer(data))
    if not found:
        return data
    ct = ctype.split(";", 1)[0].strip().lower()
    in_json = "json" in ct or ct == "text/event-stream"
    keep = _as_written_at(data, [m.start() for m in found], in_json) if in_json or ct == "text/html" else ()
    ob, off = outside.encode(), OFFSITE_PATH.encode()
    out, pos = [], 0
    for m in found:
        if m.start() in keep:
            continue
        if m.group(1) is not None:                       # 「이 머신 포트」 갈래 — 판정 밖(관제소 포트·범위 밖)은 그대로
            hp = m.group(2) + b":" + m.group(3)
            if port_origin(m.group(1).decode(), hp.decode()) is None:
                continue
            new = ob + off + m.group(1) + b"/" + hp
        else:
            hp = offs.get(m.group(0))
            new = ob if hp is None else ob + off + hp
        out += (data[pos:m.start()], new)
        pos = m.end()
    out.append(data[pos:])
    return b"".join(out)


def json_as_written(text):
    """JSON 글 `text`(`json.dumps` 결과)의 문자열 속 주소가 응답 바꾸기에 걸리지 않게 `://` 를 `:\\/\\/` 로 적는다 — 푼 값은 같다. 화면이
    코드로 그리는 **맨글** 값 몫이다(소스 줄, 로그 줄). HTML 조각이 든 값에는 쓰지 않는다 — 그 속 링크까지 안 바뀐다."""
    return text.replace("://", ":\\/\\/")


def _attachment(headers):
    return any(k.lower() == "content-disposition" and v.lstrip().lower().startswith("attachment") for k, v in headers)


def outside_rewrite(data, ctype, headers=()):
    """중계로 온 요청의 응답 본문에서 관제소 절대 주소를 도메인 절대 주소(`request_outside_base()`)로, 사내 전용 origin 을
    `<도메인 주소>/offsite/<호스트:포트>` 로, 「이 머신 포트」(`port_origin`)를 `<도메인 주소>/offsite/<스킴>/<호스트:포트>` 로
    바꾼다. 코드와 명령에 든 주소는 쓴 대로 둔다(`AS_WRITTEN` 주석). 중계 요청이 아니거나 바꿀 글 형식이 아니거나 응답 머리
    (`headers`)가 내려받기면 받은 그대로 돌려준다 — 저장하는 파일은 원본이다."""
    if not request_is_relay() or not isinstance(data, (bytes, bytearray)) or not data or not outside_text_type(ctype):
        return data
    if _attachment(headers):
        return data
    return _rewrite(bytes(data), request_outside_base(), ctype)


def outside_unrewrite(text):
    """`outside_rewrite` 의 거꿀 — 사외 길 요청이 **보낸 글**(폼 값 등)에서 사외 주소(`request_outside_base()`, origin 을
    모르면 접두만)를 `OPS_SVC_BASE` 로, `<사외 주소>/offsite/<호스트:포트>` 를 원래 사내 전용 origin 으로(목록 안의
    호스트:포트만), `<사외 주소>/offsite/<스킴>/<호스트:포트>` 를 원래 「이 머신 포트」 주소로(`port_origin` 판정 안만) 되돌린다. 사외 화면의 고치기 폼은 바뀐 글을 싣고 오니, 되돌리지 않으면 저장된 글에 사외 주소가 박힌다(설계 3.5).
    경계는 같은 규칙이다. 사외 요청이 아니면 받은 그대로."""
    if not request_is_relay() or not isinstance(text, str) or not text:
        return text
    out = request_outside_base()
    if not out or out not in text:
        return text
    offs = {o.split("://", 1)[1]: o for o in internal_only_origins()}
    alt = "|".join(re.escape(h) for h in sorted(offs, key=len, reverse=True))
    lead = r"(?<![0-9A-Za-z._:/-])" if out.startswith("/") else ""
    hosts = port_hosts()
    if hosts and OFFSITE_PATH in text:
        # 「이 머신 포트」 새 꼴(`<사외 주소>/offsite/<스킴>/<호스트:포트>`)을 먼저 되돌린다 — 아래 규칙이 먼저 돌면 `<사외 주소>`
        # 만 관제소 주소로 바뀌어 `<관제소>/offsite/http/…` 가 남는다. 판정 밖이면 손대지 않고 아래 규칙에 넘긴다.
        prx = re.compile(lead + re.escape(out) + re.escape(OFFSITE_PATH) + r"(https?)/((?:"
                         + "|".join(re.escape(h) for h in hosts) + r"):\d{1,5})(?![0-9A-Za-z._:-])")
        text = prx.sub(lambda m: port_origin(m.group(1), m.group(2)) or m.group(0), text)
        if out not in text:
            return text
    rx = re.compile(lead + re.escape(out) + (f"(?:{re.escape(OFFSITE_PATH)}({alt}))?" if alt else "")
                    + r"(?![0-9A-Za-z._:-])")
    ops = OPS_SVC_BASE.rstrip("/")
    return rx.sub(lambda m: offs[m.group(1)] if alt and m.group(1) else ops, text)


_MP_BOUNDARY = re.compile(r'boundary=(?:"([^"]+)"|([^;\s]+))', re.I)


def outside_unrewrite_body(data, ctype):
    """사외 길 요청 본문 바이트에 `outside_unrewrite` 를 건다 — 폼(urlencoded)은 **푼 값**에, multipart 는 파일이 아닌 칸
    (`filename` 없는 부분)의 글에, JSON·`text/*` 는 글 전체에. 그 밖(파일·바이너리·형식 없는 본문)은 손대지 않는다. 바뀐 것이
    없으면 받은 객체 그대로다(본문 바이트를 다시 짓지 않는다)."""
    if not request_is_relay() or not data:
        return data
    ct = (ctype or "").split(";", 1)[0].strip().lower()
    if ct == "application/x-www-form-urlencoded":
        try:
            pairs = urllib.parse.parse_qsl(data.decode("utf-8"), keep_blank_values=True)
        except (UnicodeDecodeError, ValueError):
            return data
        new = [(k, outside_unrewrite(v)) for k, v in pairs]
        return data if new == pairs else urllib.parse.urlencode(new).encode()
    if ct.startswith("multipart/"):
        m = _MP_BOUNDARY.search(ctype or "")
        if not m:
            return data
        delim = b"--" + (m.group(1) or m.group(2)).encode("latin-1", "replace")
        parts = data.split(delim)
        changed = False
        for i, part in enumerate(parts):
            head, sep, body = part.partition(b"\r\n\r\n")
            if not sep or b"filename=" in head.lower():
                continue
            try:
                text = body.decode("utf-8")
            except UnicodeDecodeError:
                continue
            fixed = outside_unrewrite(text)
            if fixed != text:
                parts[i] = head + sep + fixed.encode("utf-8")
                changed = True
        return delim.join(parts) if changed else data
    if ct == "application/json" or ct.startswith("text/"):
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            return data
        fixed = outside_unrewrite(text)
        return data if fixed == text else fixed.encode("utf-8")
    return data


def outside_rewrite_url(value):
    """`outside_rewrite` 의 문자열 하나판 — `Location` 값 몫(형식 판정 없이 사외 요청이면 바꾼다)."""
    if not request_is_relay() or not isinstance(value, str) or not value:
        return value
    return _rewrite(value.encode("utf-8", "surrogateescape"), request_outside_base()).decode("utf-8", "surrogateescape")

# EdgeSquare 문서 산출 자리(`DOCS_REPO`·`DOCS_ROOT`)는 문서 제공자 `plugins/edgesquare/esq_docs.py` 가
# 갖는다(판 D #998) — 환경변수 이름(`WATCHDOG_DOCS_REPO`·`WATCHDOG_DOCS_ROOT`)은 그대로다.

# 감시 주기와 "낡음" 문턱 — **한 출처**(이슈 #558). console(/infra 배너)과
# 상태 막대 현황 칸(`statusbar._infra_old`)이 같은 `snapshot.json` 을 보는데 문턱을 따로 적어
# 두면 601~720초 창에서 한 화면은 "낡음", 다른 화면은 초록이 된다(리뷰 I1 실측).
# 같은 함정을 edgesquare 최신 슬롯 판정(`latest_slot.render_latest_slot`)이 이미 적어 뒀다: 신선도 규칙이
# 두 벌이 되면 죽은 루프가 낡은 값을 계속 보고하는 걸 잡는 장치가 무너진다.
# 화면 모듈이 console 을 import 하면 순환이라 공용 자리는 여기다.
WATCH_PERIOD_SEC = int(os.environ.get("WATCHDOG_PERIOD_SEC", "300"))
SNAPSHOT_STALE_SEC = WATCH_PERIOD_SEC * 2   # 두 주기를 놓치면 낡음

TOKEN_PATH = os.environ.get("WATCHDOG_TOKEN_FILE", wdhome.path("token"))

# 옛 실행기 자리(이슈 #1159 — 팀 모드와 함께 걷었다, #2294). 디스크에 옛 파일이 남아 있을 수 있어 파일 보기
# (`fileview`)가 비밀 자리로 가리는 데만 쓴다. 읽는 코드는 없다.
EXECUTOR_CONF_PATH = wdhome.path("executor.toml")
SESSION_TOKEN_DIR = wdhome.path("executor", "session-tokens")

def _ops_base():
    """개인 콘솔 주소 — env `WATCHDOG_OPS` 를 부를 때 다시 본다(지금 세션 CLI 들의 관례)."""
    return os.environ.get("WATCHDOG_OPS") or OPS_SVC_BASE


def cli_link(base):
    """세션 CLI 가 찍는 링크의 앞부분(끝 `/` 없음). `base` 는 `cli_token` 이 준 부르는 주소다. env `WATCHDOG_LINK` 가 있으면 그것이고
    없으면 `base` 그대로다. 요청과 「닿지 못했다」 오류는 `base` 를 쓴다."""
    return (os.environ.get("WATCHDOG_LINK") or base).rstrip("/")


cli_base = _ops_base   # 공개 이름 — 바깥 도구 문 명령(`bin/tool`)이 공유 토큰 없이 주소만 읽는다


def _read_line(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def cli_token():
    """세션 CLI 의 (토큰, 콘솔 주소). 찾는 순서:
    ① env `WATCHDOG_TOKEN` — 주소는 env `WATCHDOG_OPS` 또는 `OPS_SVC_BASE`
    ② 개인 토큰 `TOKEN_PATH` — 주소는 개인 콘솔. 아무것도 없으면 토큰은 ''."""
    tok = os.environ.get("WATCHDOG_TOKEN", "").strip()
    if tok:
        return tok, _ops_base()
    wdhome.refuse_live_in_test(TOKEN_PATH, "토큰 파일")   # 시험이 운영 토큰으로 라이브 콘솔에 붙지 않게(이슈 #20411)
    return _read_line(TOKEN_PATH), _ops_base()


CLI_HELP_FLAGS = ("-h", "--help")
_OPTION_SHAPED = re.compile(r"-{1,2}[A-Za-z][\w-]*(?:=\S*)?")


def cli_wants_help(args):
    """세션 CLI 인자에 `-h`·`--help` 가 낱말로 있나(이슈 #1734). 자유 글 위치 인자를 그대로 보내는 명령은
    이 물음을 먼저 해야 한다 — 안 하면 `issue-log 1728 --help` 가 「--help」 를 결정 로그 한 줄로 올린다."""
    return any(a in CLI_HELP_FLAGS for a in args)


def cli_option_shaped(text):
    """자유 글 위치 인자가 옵션 꼴(`--x`·`-x`·`--x=1` 한 낱말)인가(이슈 #1734). 띄어 쓴 글, `- 목록`, `-5` 처럼
    글자 아닌 것이 뒤따르는 글은 아니다 — 본문이 `-` 로 시작하는 것만으로 막으면 목록 글을 못 올린다."""
    return bool(_OPTION_SHAPED.fullmatch(text.strip()))


def console_url(base, path):
    """콘솔 주소(경로를 품을 수 있다, `https://h/watchdog`) 뒤에 끝점 경로를 잇는다 — 뿌리로 갈아 끼우지 않는다."""
    return base.rstrip("/") + "/" + path.lstrip("/")


def ssl_context(console):
    """콘솔 주소에 맞는 TLS 문맥. `https` 가 아니면 None, 아니면 시스템 CA 다."""
    if urllib.parse.urlsplit(console).scheme.lower() != "https":
        return None
    return ssl.create_default_context()


# ── 작업자 PC 에서 관제소로(이슈 #20676 판 4) ──────────────────────────────────
#
# 작업자의 명령과 훅은 다리가 넘긴 유닉스 소켓 `run/console.sock` 으로 콘솔에 닿는다. 소켓이 바꾸는 것은 잇는 자리뿐이다: `Host` 와 인증서
# 확인은 원래 주소 그대로다. 소켓이 있으면 죽었어도 그리로만 간다 — 직접 주소로 돌아가면 끊긴 것을 아무도 모른다.

def _console_sock_path():
    return wdhome.path("run", "console.sock")


def _copy_console(url):
    """관제소가 아닌 다른 콘솔(시험용 사본)의 주소인가. 소켓으로 보내면 사본에 쓸 것이 운영 콘솔에 적힌다. 포트가 관제소 주소의 것과 다르면
    사본이고(포트는 인증서에 안 들어간다), 포트가 같으면 관제소 주소가 루프백이 아닌데 루프백을 부를 때만 사본이다."""
    def at(u):
        u = urllib.parse.urlsplit(u)
        return (u.hostname or "").lower(), u.port or {"http": 80, "https": 443}.get(u.scheme)
    (host, port), (own, own_port) = at(url), at(_site("console.url", None) or _default_base())
    return port != own_port or sitecfg.is_loopback(host) and not sitecfg.is_loopback(own)


def own_console(url):
    """`url` 이 이 설정이 띄우는 관제소의 주소인가 — 콘솔 대신 DB 를 직접 고쳐도 되는지 가른다(`bin/door`). `OPS_SVC_BASE` 는 env `WATCHDOG_OPS` 를 따라가
    가르는 데 못 쓴다."""
    def at(u):
        u = urllib.parse.urlsplit(u)
        return (u.hostname or "").lower(), u.port or {"http": 80, "https": 443}.get(u.scheme)
    return at(url) in {at(u) for u in (_site("console.url", None), CONSOLE_REDIRECT, _default_base()) if u}


def _console_via(url):
    """이 주소를 부를 때 지날 소켓의 자리, 직접 부르면 빈 글. 관제소 PC 는 주인 파일의 `stat` 한 번으로 끝난다."""
    if not owner.worker() or _copy_console(url):
        return ""
    p = _console_sock_path()
    return p if os.path.lexists(p) else ""          # 가리키는 곳이 없는 링크도 「있다」다


def _self_dial(url):
    """관제소 PC 가 제 콘솔을 부를 때 이을 자리 `(주소, 포트)`, 주소 그대로 부르면 None. 콘솔이 루프백에 묶였고 직접 주소는 앞문의 것일 때만이다
    (`[console] redirect`) — 이 PC 에서 그 주소로 가는 길이 없을 수 있고, 있어도 앞문과 다리를 돌아온다."""
    if not CONSOLE_REDIRECT or not sitecfg.is_loopback(CONSOLE_BIND) or owner.worker():
        return None

    def at(u):
        u = urllib.parse.urlsplit(u)
        return (u.hostname or "").lower(), u.port or {"http": 80, "https": 443}.get(u.scheme)
    try:
        if sitecfg.is_loopback(at(url)[0]) or at(url) not in [at(u) for u in (CONSOLE_REDIRECT, *console_bases())]:
            return None
    except ValueError:
        return None
    return CONSOLE_BIND.strip().strip("[]"), CONSOLE_PORT


def console_dial(url=None):
    """콘솔 주소 `url`(기본은 `OPS_SVC_BASE`)을 부를 때 실제로 이을 자리 — None(주소 그대로) | `("unix", 길)`(작업자: 다리의 소켓) |
    `("tcp", 주소, 포트)`(직접 주소를 앞문이 가진 관제소 PC: 묶인 자리). 바뀌는 것은 잇는 자리뿐이고 `Host` 와 인증서 확인은 원래 주소다."""
    url = OPS_SVC_BASE if url is None else url
    if via := _console_via(url):
        return "unix", via
    me = _self_dial(url)
    return ("tcp", *me) if me else None


def _dial(to, timeout):
    try:
        if to[0] == "tcp":
            return socket.create_connection(to[1:], timeout)
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            if timeout is not socket._GLOBAL_DEFAULT_TIMEOUT:
                s.settimeout(timeout)
            s.connect(to[1])
        except OSError:
            s.close()
            raise
        return s
    except OSError as e:
        why = (f"관제소로 가는 소켓이 안 받는다({to[1]}) — 다리가 끊겼다" if to[0] == "unix" else
               f"이 PC 의 콘솔이 안 받는다({_hostport(*to[1:])}) — 콘솔이 안 떠 있다")
        raise OSError(e.errno or errno.ECONNREFUSED, f"{why}: {e.strerror or e}") from e


class _SockHTTP(http.client.HTTPConnection):
    def __init__(self, host, port=None, *, via, **kw):
        super().__init__(host, port, **kw)
        self._via = via

    def connect(self):
        self.sock = _dial(self._via, self.timeout)


class _SockHTTPS(http.client.HTTPSConnection):
    def __init__(self, host, port=None, *, via, context, **kw):
        super().__init__(host, port, context=context, **kw)
        self._via, self._tls = via, context

    def connect(self):
        s = _dial(self._via, self.timeout)
        try:
            self.sock = self._tls.wrap_socket(s, server_hostname=self.host)
        except (ssl.SSLEOFError, ConnectionError) as e:
            s.close()
            raise OSError(errno.ECONNRESET, f"소켓({self._via[1]}) 너머의 관제소가 답 없이 끊었다 — 콘솔이 안 떠 있거나 다리가 끊겼다") from e
        except BaseException:
            s.close()
            raise


class _SockHTTPHandler(urllib.request.HTTPHandler):
    def __init__(self, via):
        super().__init__()
        self._via = via

    def http_open(self, req):
        return self.do_open(_SockHTTP, req, via=self._via)


class _SockHTTPSHandler(urllib.request.HTTPSHandler):
    def __init__(self, via):
        self._via, self._tls = via, ssl.create_default_context()
        super().__init__(context=self._tls)

    def https_open(self, req):
        return self.do_open(_SockHTTPS, req, via=self._via, context=self._tls)


def console_opener(url, *handlers):
    """작업자 PC 에서 콘솔 주소 `url` 을 여는 opener — 넘어간 곳까지 모두 `run/console.sock` 으로 잇고 환경의 프록시는 안 본다. 직접 주소를
    앞문이 가진 관제소 PC 에서는 콘솔이 묶인 자리로 잇는다. 그 밖의 관제소 PC 이거나 소켓이 아직 없으면 None 이고, 부르는 쪽은 지금 길로 간다.
    `handlers` 는 함께 묶을 처리기(예: 302 를 안 따라가는 것)다."""
    via = console_dial(url)
    if not via:
        return None
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), _SockHTTPHandler(via), _SockHTTPSHandler(via), *handlers)


def console_conn(url, timeout):
    """`http.client` 로 부르는 쪽(`bin/console`)의 `console_opener` — 소켓으로 잇는 연결, 지금 길이면 None."""
    via = console_dial(url)
    if not via:
        return None
    u = urllib.parse.urlsplit(url)
    if u.scheme == "https":
        return _SockHTTPS(u.hostname, u.port, timeout=timeout, context=ssl_context(url), via=via)
    return _SockHTTP(u.hostname, u.port, timeout=timeout, via=via)


def curl_cmd():
    """이 PC 의 세션이 콘솔을 부를 `curl` — 관제소 PC 면 `curl`(직접 주소를 앞문이 가졌으면 묶인 자리로 잇는 꼴), 작업자면 다리의 소켓을 지나는 꼴이다. 발사문에는 `{wd_curl}` 로 적는다:
    글은 관제소가 짓고 채우기는 세션이 도는 PC 가 한다(`prompt_pieces.fill_machine`)."""
    return " ".join(["curl", *map(shlex.quote, curl_via(OPS_SVC_BASE))])


def curl_via(url, preview=False):
    """`url` 을 `console_dial` 대로 잇게 하는 `curl` 의 인자들 — 주소 그대로면 빈 목록. 인증서는 `url` 의 호스트로 확인된다. `preview` 면 묶인 자리로 이을 때
    같은 호스트의 미리보기 포트도 함께 잇는다(배포의 확인)."""
    to = console_dial(url)
    if to is None:
        return []
    if to[0] == "unix":
        return ["--noproxy", "*", "--unix-socket", to[1]]
    u = urllib.parse.urlsplit(url)
    ports = [(u.port or {"http": 80, "https": 443}[u.scheme], to[2])] + [(PREVIEW_PORT, PREVIEW_PORT)] * bool(preview)
    return ["--noproxy", "*", *(x for a, b in ports for x in ("--connect-to", f"{_hostport(u.hostname, a)}:{_hostport(to[1], b)}"))]


def console_unlinked(url):
    """직접 주소로 불렀다가 진 까닭에 붙일 글 — 관제소 PC 가 아닌데 다리의 소켓이 아직 없으면 그 말, 아니면 빈 글."""
    if not owner.worker() or _copy_console(url) or _console_via(url):
        return ""
    return f"{owner.why_not(owner.state())}. 관제소로 가는 소켓({_console_sock_path()})이 없다 — 다리가 이어지면 다시 한다"


class TokenShape(OSError):
    """토큰 파일의 꼴이 깨졌다 — 값을 담지 않는다."""


def cli_request(name, path, *, data=None, method=None, headers=None, timeout=15, opener=None, resolved=None,
                src_mid=""):
    """세션 CLI 의 콘솔 요청 한 자리. `cli_token` 의 토큰을 `X-Watchdog-Token` 에, `cli_src_headers(name)` 를
    싣고, 그 주소에 맞는 TLS 문맥으로 연다. `dict` 데이터는 폼 인코딩한다. `opener` 는 `.open` 을 가진
    opener(그대로 쓴다 — TLS 는 만든 쪽 몫) 또는 처리기 클래스·인스턴스(예: 리다이렉트를 안 따라가는
    처리기 — 도우미가 TLS 처리기와 함께 묶는다)다. HTTP 오류는 `urllib.error.HTTPError` 그대로 올라간다.

    `resolved` 는 스크립트가 이미 찾은 `cli_token()` 의 `(토큰, 주소)` 다 — 주면 다시 찾지 않는다. 한 실행 안의
    폼 본문 토큰·헤더 토큰·출력 주소가 한 출처에서 오고, 실행기 발사 중 표식 기다림도 한 번뿐이다.

    작업자 PC 에서는 `console_opener` 로 간다. `.open` 을 가진 `opener` 를 준 부르기만 그대로 그것을 쓴다.

    `src_mid` 는 이 요청을 하게 한 사람 글의 번호다(이슈 #20161 판 2) — 꼴에 맞으면 `X-Watchdog-Src-Mid` 로 싣는다.

    못 적은 이어달리기 기록이 남아 있으면 다시 보내기를 띄운다(`relaylate`, 이슈 #20676)."""
    if name != "relay-guard" and os.path.isdir(wdhome.path("run", "relay-late")):
        import relaylate        # 함수 안 — 남은 것이 있을 때만 싣는다
        relaylate.kick()
    token, base = resolved if resolved is not None else cli_token()
    if isinstance(data, dict):
        data = urllib.parse.urlencode(data).encode("utf-8")
    h = dict(cli_src_headers(name, src_mid))
    if token and not re.fullmatch(r"[\x21-\x7e]+", token):
        # 그대로 두면 `http.client` 가 값이 든 예외를 던져 세션 기록에 남는다(이슈 #20757)
        raise urllib.error.URLError(TokenShape("토큰의 꼴이 깨졌다 — 토큰 파일이 한 줄인지 본다"))
    if token:
        h["X-Watchdog-Token"] = token
    h.update(headers or {})
    req = urllib.request.Request(console_url(base, path), data=data, method=method, headers=h)
    if opener is None or not hasattr(opener, "open"):
        opener = console_opener(base, *(() if opener is None else (opener,))) or opener
    ctx = None if hasattr(opener, "open") else ssl_context(base)
    try:
        if opener is None:
            # 평문 주소(문맥 None)는 지금까지 세션 CLI 들이 부르던 꼴 그대로 부른다 — `context=None` 과 같은 뜻이다.
            if ctx is None:
                resp = urllib.request.urlopen(req, timeout=timeout)
            else:
                resp = urllib.request.urlopen(req, timeout=timeout, context=ctx)
        else:
            if not hasattr(opener, "open"):
                extra = (urllib.request.HTTPSHandler(context=ctx),) if ctx is not None else ()
                opener = urllib.request.build_opener(opener, *extra)
            resp = opener.open(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        cli_forward_note(getattr(e, "headers", None))   # 가짜 오류(시험)·헤더 없는 오류도 그대로 다시 던진다
        raise
    except urllib.error.URLError as e:
        why = console_unlinked(base)
        if why:
            raise urllib.error.URLError(f"{e.reason} — {why}") from e
        raise
    if not cli_forward_note(getattr(resp, "headers", None)):
        _cli_forward_note_url(resp)                      # 302 를 따라간 응답 — 머리는 잃고 주소의 `fwd` 만 남는다
    return resp


FORWARD_NOTE = "옛 #{old} → 팀 #{new} 로 넘겼다 — 앞으로 {new} 를 써라"
_FORWARDED = re.compile(r"(\d+)>(\d+)")
_FORWARDED_Q = re.compile(r"(\d+)-(\d+)")


def _print_forward(old, new):
    print(FORWARD_NOTE.format(old=old, new=new), file=sys.stderr)


def cli_forward_note(headers):
    """콘솔이 봉한 옛 번호로 친 쓰기를 새 팀 번호로 넘겼으면(응답 머리 `X-Watchdog-Forwarded: <옛>><새>`,
    `sealfwd.FORWARD_HEADER`, 이슈 #20080) stderr 에 안내 한 줄을 찍고 참. 머리가 없거나 꼴이 아니면 아무것도 안 하고
    거짓 — stdout 은 CLI 의 출력 계약이라 건드리지 않는다."""
    try:
        raw = (headers or {}).get("X-Watchdog-Forwarded") or ""
    except Exception:  # noqa: BLE001 — 안내는 부가 기능이다
        return False
    m = _FORWARDED.fullmatch(str(raw).strip())
    if m:
        _print_forward(m.group(1), m.group(2))
    return bool(m)


def _cli_forward_note_url(resp):
    """리다이렉트를 따라간 응답의 최종 주소에 `fwd=<옛>-<새>` 가 있으면 같은 안내 한 줄(콘솔 `_forward_location`). 참/거짓."""
    geturl = getattr(resp, "geturl", None)
    try:
        url = geturl() if callable(geturl) else ""
        vals = urllib.parse.parse_qs(urllib.parse.urlsplit(url or "").query).get("fwd") or []
    except Exception:  # noqa: BLE001 — 안내는 부가 기능이다
        return False
    m = _FORWARDED_Q.fullmatch(str(vals[0]).strip()) if vals else None
    if m:
        _print_forward(m.group(1), m.group(2))
    return bool(m)


# 인프라 감시의 상수(전이 상태·스냅숏 경로, 디스크·WG·백업·TLS 문턱, 노트북 ssh)는
# home 플러그인(개인 디렉터리)의 `homeconf.py` 가 갖는다. 환경변수 이름은 그대로다.

# claude-run(새 세션)을 띄울 곳. 2026-08-05 노트북 → 사무실타워로 옮겼다 — 타워가
# 개발 본체라 소스·빌드·슬롯이 다 여기 있고, 세션을 노트북에 띄우면 정작 일할 것이
# 없는 데서 뜬다. 콘솔은 systemd 유닛이라 로그인 셸 env(PATH·LANG·키체인)가 없고, 그 env 로
# 세션을 띄우면 사람이 손으로 띄운 세션과 환경이 갈린다(relay 와 같은 판단). 그래서 두 길이다.
# - `"local"`(기본): ssh 없이 이 머신의 로그인 셸(`bash -lc`)로 띄운다. 팀 설치는 localhost ssh
#   (sshd·키·known_hosts)를 갖추지 않는다(5단계 판 F 파일럿 실측: 「Host key verification failed」).
# - 그 밖의 값: 그 ssh 대상으로 간다(사용자 머신은 site.toml 에 `"localhost"` 를 적는다).
CLAUDE_RUN_SSH = os.environ.get("WATCHDOG_CLAUDE_RUN_SSH") or _site("claude.run_ssh", "local")
CLAUDE_RUN_LOCAL = CLAUDE_RUN_SSH == "local"

# 발사 wrapper(`bin/subexec-claude-run`) 자리. ssh 대상이면 그 머신의 `~/bin/`(사람이 깐다,
# docs/deploy.md 「launcher 설치」), 로컬이면 `CLI_BIN` 의 사본이다 — 팀 설치(`bin/install`)는
# 배포 사본에 `bin/` 을 놓지만 `~/bin/` 은 건드리지 않는다. 셸 커맨드로 join 되므로 로컬 기본값은 따옴표를 친다.
CLAUDE_WRAPPER = (os.environ.get("WATCHDOG_CLAUDE_WRAPPER") or _site("claude.wrapper", "")
                  or (shlex.quote(os.path.join(os.path.expanduser(CLI_BIN), "subexec-claude-run")) if CLAUDE_RUN_LOCAL
                      else "~/bin/subexec-claude-run"))

# 대상 머신의 claude CLI 경로. **비대화 ssh 의 PATH 엔 ~/.local/bin 이 없다**
# (2026-08-14 실측: `ssh localhost command -v claude` 가 빈 출력) — 그래서
# 이름만 부르면 조용히 "command not found" 로 떨어진다. `~` 는 ssh 가 argv 를
# 원격 셸 커맨드로 join 할 때 확장된다(WRAPPER 와 같은 관례).
CLAUDE_BIN = os.environ.get("WATCHDOG_CLAUDE_BIN") or _site("claude.bin", "~/.local/bin/claude")

# blocked·종료 전이 감지(tick.check_agents, 스펙 2026-08-17 D·이슈 #134)가 직전 주기의
# {bg_id: state} 스냅샷을 저장하는 자리. state.json·snapshot.json 과 같은
# ~/.watchdog/ 아래 — 감시기가 쓰는 모든 로컬 파일의 공통 위치.
AGENTS_STATE_PATH = wdhome.path("agents-state.json")
# 음성 메시지 소리 정리(`tick.voice_prune`, 이슈 #20346)를 마지막으로 돈 때 — 하루 한 번만 돈다.
VOICE_PRUNE_STATE_PATH = wdhome.path("voice-prune-state.json")

# 대시보드 장비 행 이름(이슈 #2386) — site `[dashboard.machines]` 의 `local`·`remote`·`laptop`. 키가 없으면 `dash_model` 의
# 중립 기본값(「이 머신」·「원격 게이트」·「노트북」)이 선다. 원격 게이트는 기록에 어느 장비인지 남지 않아 이름도 하나다.
DASH_MACHINE_KEYS = ("local", "remote", "laptop")


def dash_machine_names():
    """{키: 이름} — 적은 키만 든다. 부를 때 읽는다(`sitecfg` 캐시 — 테스트가 site 를 바꾼다). 표가 아니거나 값이
    문자열이 아니면 `SiteError` — 조용히 기본 이름으로 눕히면 적은 이름이 사라진 것이 밖에서 안 보인다."""
    v = sitecfg.get("dashboard.machines")
    if v is None:
        return {}
    if not isinstance(v, dict):
        raise sitecfg.SiteError(f"site.toml 의 dashboard.machines 는 표여야 한다 — {sitecfg.site_path()}: {v!r}")
    return {k: _site_str(f"dashboard.machines.{k}", "") for k in DASH_MACHINE_KEYS if v.get(k) not in (None, "")}

# 핵심 자체 점검(`selfcheck`, 이슈 #1051 — 백업 신선도와 TLS 만료)의 전이 상태와 마지막 결과. home 인프라
# 감시의 `state.json`·`snapshot.json` 과 따로 둔다 — 그쪽 tick 이 자기 파일을 통째로 load→save 한다.
SELFCHECK_STATE_PATH = os.environ.get("WATCHDOG_SELFCHECK_STATE",
                                      wdhome.path("selfcheck-state.json"))
SELFCHECK_SNAPSHOT_PATH = os.environ.get("WATCHDOG_SELFCHECK_SNAPSHOT",
                                         wdhome.path("selfcheck.json"))

# PC 등록부(`pcs`, 이슈 #20228)의 마지막 표본 파일과 ssh 길. 표본 파일은 표본 스레드가 PC 마다 쓰고 selfcheck·발사문이 읽는다.
# 키는 PC 쪽 `authorized_keys` 의 강제 명령(`pcagent`)에만 묶인 열쇠 하나, `PC_SSH_BIN` 은 시험이 가짜 실행 파일로 갈아 끼운다. 그 기본값 `bin/pc-ssh` 는
# 이름이 안 풀리면 마지막으로 닿은 주소로 가는 `ssh` 다(`pcaddr`, 이슈 #20797). 등록 PC 로 가는 ssh 를 새로 부를 때도 이것을 쓴다.
PCS_STATE_PATH = os.environ.get("WATCHDOG_PCS_STATE", wdhome.path("pcs.json"))
PC_SSH_KEY = os.environ.get("WATCHDOG_PC_KEY") or os.path.expanduser("~/.ssh/id_watchdog_pc")
PC_SSH_BIN = os.environ.get("WATCHDOG_PC_SSH") or os.path.join(WD_DIR, "bin", "pc-ssh")
# 무거운 실행 보내기(`pcrun`, 이슈 #20228 판 3) — 이 머신의 잠금 파일 디렉터리(`heavy.lock` — 이 머신에서 도는
# 무거운 시험이 하나씩 혼자 쥔다)와 원격 끄기 표지 파일(있으면 PC 로 안 보낸다 — 머지 워커도 본다).
PCRUN_SLOT_DIR = os.environ.get("WATCHDOG_PCRUN_SLOTS") or wdhome.path("pcrun-slots")
PCRUN_OFF = wdhome.path("pcrun-off")
# 머지 게이트 `[gate.remote] client` 중 원격으로 보내는 유일한 값(이슈 #20228 판 6) — 다른 client 는 로컬로 돈다.
PCRUN_CLIENT = "bin/pc-run"

# 보관 정책 대장(`retention`, 이슈 #2325)의 측정 기록 자리와 전이 상태. 기록(`measure.jsonl`)은 하루 한 줄씩 쌓는
# append-only 이고 지우지 않는다 — 이 디렉터리 자체가 대장의 한 자리다(「알림만」). 전이 상태는 selfcheck·home 상태
# 파일과 섞지 않는다 — 둘 다 자기 파일을 통째로 load→save 하므로 한 파일을 같이 쓰면 서로의 전이를 덮는다.
RETENTION_DIR = os.environ.get("WATCHDOG_RETENTION_DIR", wdhome.path("retention"))
RETENTION_LOG_PATH = os.path.join(RETENTION_DIR, "measure.jsonl")
RETENTION_STATE_PATH = os.environ.get("WATCHDOG_RETENTION_STATE",
                                      wdhome.path("retention-state.json"))

# 임시 폴더 정리(`tmpsweep`, 이슈 #20354)의 회차 기록과 회차 하나만 돌게 하는 잠금.
TMP_SWEEP_LOG_PATH = os.environ.get("WATCHDOG_TMP_SWEEP_LOG", wdhome.path("tmp-sweep.jsonl"))
TMP_SWEEP_LOCK = wdhome.path("tmp-sweep.lock")

# 토큰 사용량 DB(`usagescan`, 이슈 #20436 판 2) — 대화 기록에서 시간 칸 합계로 모은 것. 기록은 한 달쯤 뒤 지워져 이 DB 에만 남는 몫이 생기므로
# 상태 백업에 넣는다(파일이 사라져도 행은 지우지 않는다).
USAGE_DB_PATH = os.environ.get("WATCHDOG_USAGE_DB", wdhome.path("usage.db"))

# push 재개(이슈 #107 7항, batch.resume_on_push) — 직전 tick 의 origin/develop tip
# 박제 자리. 저장소의 push 는 이 머신의 배치 push 뿐이라 remote-tracking ref 변화가
# 곧 push 신호다(네트워크 불요). 감시 대상 저장소는 머지 저장소 기본 행의 path 다
# (`MERGE_REPO_DEFAULT` — 행은 등록 표에서만 온다).
PUSH_STATE_PATH = wdhome.path("push-state.json")

# 폰 앱 알림을 보내도 되는 콘솔 표지(이슈 #20594 최종 리뷰) — 이 PC 의 상태 뿌리에 적힌 콘솔 이름표다. 보낼 자격(허가증·열쇠)은 DB 안에 있어,
# DB 만 다른 자리·PC 에 놓이면 산 폰을 울린다. 이 파일은 DB 밖이라 DB 복사에 안 딸려 오고 `applink.set_push` 만 쓴다. 상태 백업은 담지 않고
# (`state_backup`), 콘솔을 통째로 옮길 때만 뿌리 째 따라간다.
APP_CONSOLE_ID_PATH = wdhome.path("app-console-id")

# 계정 여유 스냅숏(`acctroom`) — 개인 플러그인 tick 이 적고 콘솔·배치·머지 워커가 읽는다(이슈 #20259).
ACCT_ROOM_PATH = wdhome.path("acct-room.json")
# 계정 전환 기록(`acctroom.switches`, 이슈 #20436 판 3) — 활성 계정이 바뀐 때마다 `{"at","name"}` 한 줄을 덧붙이는 자리다.
# 사용량 화면이 「이 시간 칸에 어느 계정이었나」를 가를 때 읽는다. 덧붙이기만 하고 새로 쓰지 않는다.
ACCT_SWITCH_PATH = os.environ.get("WATCHDOG_ACCT_SWITCH", wdhome.path("acct-switch.jsonl"))
# 계정 표본 기록 — `acctroom.publish` 가 덧붙이고 `pace` 가 읽는다(이슈 #20511 설계 2.1).
ACCT_ROOM_LOG_PATH = wdhome.path("acct-room-log.jsonl")
# 처리량 단계 이력 — 판 2(이슈 #20511 설계 3.2).
PACE_LOG_PATH = wdhome.path("pace-log.jsonl")

# 한도로 선 세션 깨우기(`limitwake`)가 「누구를 어느 한도 줄로 깨웠나」를 적는 자리(이슈 #20275) — 되풀이 막이의 근거다.
LIMIT_WAKE_PATH = wdhome.path("limit-wake.json")
# 한도 알림 카드(`limitcard`)의 판 상태 — 한 판에 카드 하나, 판의 시작·차례·울린 소리(이슈 #20290). 깨운 기록 옆에 따로 둔다.
LIMIT_CARD_PATH = wdhome.path("limit-card.json")

# 관제소·스킬·훅이 사는 저장소. 머지 큐가 저장소를 1급으로 다루기 전엔 워커가
# EdgeSquare 하나만 알아서, claude-home 브랜치를 등록하면 EdgeSquare 에서 그
# 브랜치를 찾다 못 찾고 **항상** "브랜치가 없다"로 내려갔다(큐 37
# `i167-console-rail`, 2026-08-25 12:01 등록 → 즉시 실패 알림 → 12:05 손 머지).
# 그 우회의 대가가 백업 누락이다 — 손 머지는 `archive_after_merge` 를 안 탄다.
CLAUDE_HOME_PATH = os.environ.get("WATCHDOG_CLAUDE_HOME",
                                  os.path.expanduser("~/.claude"))

# 머지 큐가 다루는 저장소 명세의 모양(`repos.spec_of` 가 선언에서 이 모양으로 조립한다).
# **key 는 merge_request 행에 그대로 저장되는 값**이라
# 바꾸면 옛 행이 등록 목록 밖으로 떨어져 워커가 통째로 거절한다(fail-closed).
#   gate_marks: 게이트 출력에 **전부** 있어야 초록이다. 빈 튜플이면 종료코드만
#               본다. `edge` 의 test·warInitBuild 두 줄은 옛 gate_verdict 판정 그대로고
#               (저장소를 1급화하는 판에서 초록의 뜻까지 바꾸지 않았다), jsTest 줄은
#               2026-09-03 에 얹었다(아래 주석).
#   github:     GitHub 슬러그(`org/repo`, 선택). 커밋 카드의 GitHub 링크와 관제소 뷰 되접기
#               (`gitlog.GH_TO_KEY`)가 이 값으로 짓는다. 없으면 그 저장소는 링크가 없다(이슈 #1051).
#   slots:      `bin/dev-ls` 로 재는 dev 슬롯이 있는 저장소인가.
#               `worktree_archive.safe_to_remove` 가 이 값을 그대로 받는다.
#   quick:      머지마다 전체 시험 대신 도는 짧은 점검(`[gate.quick]`, 이슈 #20121, 선택). `gate_all`(끝까지 도는 전체 시험)과
#               `gate_rerun`(진 시험만 다시 도는 명령)이 함께 온다. 이 저장소의 빨강은 큐를 세우지 않는다.
#   push:       「지금 push」의 성질(이슈 #477 6항). **키가 없으면 `/merge` 는 그
#               저장소의 push 카드를 안 그리고 `handle_push` 는 fail-closed 로
#               거절한다** — push 는 되돌리기 어려운 바깥 행동이라, 성질을 안
#               적은 저장소를 기본값으로 눕히면 오타 하나가 남의 저장소를 민다.
#                 how    "batch"  배치 잡을 수동으로 당긴다(콘솔은 git 을 안 친다)
#                        "direct" 콘솔이 직접 `git push origin <base>` 를 친다
#                 job    how="batch" 일 때 당길 배치 카탈로그 키
#                 window `merge_queue.push_window()` 근무 창 판정을 볼 것인가
# **행은 등록 표에서만 온다**(아래 「머지 저장소 행」). 플러그인이 행을 내던 선언 파일(`merge_repos.py`)은
# 퇴역했다(하위 설계 5 의 5절 6단계 — `test_layer_boundary.py::test_plugins_ship_no_merge_repos`).


# `plugin_registry.NAME_RE` 를 그대로 옮겨 적는다 — 이 파일은 표준 라이브러리만 쓴다(아래 머리말).
_PLUGIN_NAME_RE = re.compile(r"[a-z][a-z0-9_]*")


def plugin_path(env=None):
    """바깥 플러그인 경로(이슈 #1050, 결정 1049.f2). env 에 `WATCHDOG_PLUGIN_PATH` 키가 **있으면**
    빈 값이어도 그것이 이긴다(루트 conftest 의 `WATCHDOG_TEST_PLUGIN_PATH=""` 가 「바깥 경로 없음」으로
    쓴다). 없으면 site.toml `plugins.path`(문자열 목록, 각각 `~` 를 푼다). `plugin_registry._find_enabled`
    도 이 함수를 쓴다 — 머지 워커처럼 그 env 를 받지 않는 유닛도 같은 바깥 플러그인을 본다."""
    env = os.environ if env is None else env
    if "WATCHDOG_PLUGIN_PATH" in env:
        return [p for p in env["WATCHDOG_PLUGIN_PATH"].split(os.pathsep) if p]
    raw = sitecfg.get("plugins.path")
    if isinstance(raw, str):
        raw = [raw]
    return [os.path.expanduser(p) for p in (raw or ()) if isinstance(p, str) and p]


def found_plugin_dirs(env=None, plugins_dir=None):
    """찾은 플러그인 {이름: 디렉터리} — 켰든 껐든(이슈 #20187). 핵심 `plugins/` 다음 바깥 경로 순이고 앞선 이름이 이긴다.
    `enabled_plugin_dirs` 가 이 위에서 켤 것을 고르고, `units.stale` 이 꺼진 몫의 유닛을 찾을 때 쓴다."""
    env = os.environ if env is None else env
    roots = [plugins_dir or os.path.join(_WD, "plugins")]
    roots += plugin_path(env)
    found = {}
    for root in roots:
        try:
            entries = sorted(os.listdir(root))
        except OSError:
            continue
        for e in entries:
            d = os.path.join(root, e)
            if (_PLUGIN_NAME_RE.fullmatch(e) and e not in found
                    and os.path.isfile(os.path.join(d, "plugin.py"))):
                found[e] = d
    return found


OFF_MARK = "OFF_BY_DEFAULT"     # 플러그인 디렉터리의 빈 파일 — 사람이 켜기 전에는 싣지 않는다


def wanted_plugins(found, raw, configured):
    """켤 플러그인 이름 — `found` 는 찾은 {이름: 디렉터리}, `raw` 는 환경변수 `WATCHDOG_PLUGINS`, `configured` 는 사이트 목록이다."""
    if raw is not None:
        return {s.strip() for s in raw.split(",") if s.strip()}
    marked = {n for n, d in found.items() if os.path.isfile(os.path.join(d, OFF_MARK))}
    opted = {n for n in marked if sitecfg.get(f"plugins.{n}.enabled") is True}
    if configured is None:
        return (set(found) - marked) | opted
    return set(configured) | opted


def enabled_plugin_dirs(env=None, plugins_dir=None, configured=...):
    """켤 플러그인 {이름: 디렉터리} — 규칙은 `plugin_registry._find_enabled` 와 같다(같음은
    `test_plugin_slots_d.py::test_config_and_registry_agree_on_enabled_dirs*` 가 잰다 — 이름이
    `[a-z][a-z0-9_]*` 가 아닌 디렉터리는 등록부 `discover` 처럼 버린다).
    `configured` 를 안 주면 이 모듈이 실릴 때의 목록이다 — 오래 사는 프로세스가 지금 것을 물으려면 `site_plugins()` 를 준다.
    **표준 라이브러리만 쓴다** — diff-report 가 이 파일을 경로로 싣는다(sys.path 없이)."""
    env = os.environ if env is None else env
    found = found_plugin_dirs(env, plugins_dir)
    want = wanted_plugins(found, env.get("WATCHDOG_PLUGINS"), PLUGINS_ENABLED if configured is ... else configured)
    return {n: found[n] for n in sorted(want) if n in found}


# ── 머지 저장소 행: 등록 표(팀 콘솔 P1 이슈 #1153 Task 3, 플러그인 행 퇴역 P2 #1155 Task 11) ──────────
#
# 행은 등록 표(`repo`·`executor_repo`, `repos.py`)에서만 온다 — base 에 머지된 선언(`.watchdog/repo.toml`)을
# `repos.spec_of` 로 명세 모양으로 조립한다. 등록 행의 선언이 깨졌거나 꺼졌으면 그 키는 사전에 없고
# 사유는 `repo_problem(key)` 가 준다(결정 R6: 막힌 저장소는 막힌다).
#
# **읽기는 읽기 전용이다**(`mode=ro`). 이 모듈은 화면·CLI·훅이 모두 import 하고 첫 접근이 import 때
# (`gitlog.GH_TO_KEY`·`merge_queue.PUSH_REPO`) 일어난다 — 그때 DB 를 만들거나 스키마를 돌리면 DB 없는 도구가
# 빈 DB 를 낳고, 테스트 수집이 라이브 DB 에 쓴다. 파일이나 표가 없으면 등록 0 이다. 쓰는 길은 `fresh=True`
# 하나뿐이다(`repos.probe`).
#
# `tracker`·`repos` 는 함수 안에서만 싣는다 — `tracker` 가 모듈 머리에서 이 파일을 import 한다(순환).

# 개인 모드의 실행기 id(전역 제약 — `work.LOCAL_EXECUTOR` 와 같은 값). 실행기 표는 P3 이다.
_LOCAL_EXECUTOR = "local"
# 등록 행 가운데 사전에 못 넣은 것의 사유 — `repos()` 가 조립할 때마다 새로 쓴다.
_PROBLEMS = {}
# 마지막 조립 때 등록 표에 있던 키(꺼진 것·깨진 것 포함) — `fresh=True` 가 탐침할 키다.
_REG_KEYS = set()
# 마지막 조립이 등록 표를 못 읽은 채(빈 사전으로) 만들어졌나 — `_ReposView` 가 그 조립은 꽂지 않는다.
_DEGRADED = False


def _registry_db_path():
    """등록 표가 사는 DB 자리. `tracker` 가 이미 실렸으면 그 값(테스트의 monkeypatch 를 따른다), 아니면
    `tracker.DB_PATH` 와 같은 규칙. `tracker` 를 여기서 import 하지 않는 이유: `tracker` 가 import 되는
    도중(이 모듈을 머리에서 부른 때)에 `MERGE_REPO_DEFAULT` 가 이 함수를 부를 수 있다."""
    t = sys.modules.get("tracker")
    p = getattr(t, "DB_PATH", None) if t is not None else None
    return p or os.environ.get("WATCHDOG_TRACKER_DB", wdhome.path("tracker.db"))


def _registry_ro(*, safe=False):
    """등록 DB 의 읽기 전용 연결 또는 None(파일 없음). DB 도, 곁 파일도 만들지 않는다.

    WAL DB 를 `mode=ro` 로 열면 sqlite 가 없는 `-wal`·`-shm` 을 만들고 닫을 때 남긴다(실측: `bin/install
    --dry-run` 이 HOME 에 두 파일을 남겼다). `-wal` 이 없다는 것은 연 쓰기 연결이 없고 내용이 본 파일에 다
    있다는 뜻이라 그때는 `immutable=1`(잠금·곁 파일 없이 본 파일만)로 읽는다. 연 연결이 있으면(`-wal` 이 있다)
    곁 파일도 이미 있으니 `mode=ro` 가 아무것도 만들지 않는다.

    `immutable=1` 은 쓰는 쪽이 도중에 있으면 찢어진 페이지를 읽을 수 있다(`database disk image is
    malformed`). `safe=True` 는 `-wal` 이 없어도 `mode=ro`(잠금을 지킨다)로 연다 — 재시도·단건 질의용이다."""
    import sqlite3
    import urllib.parse
    path = _registry_db_path()
    if not os.path.isfile(path):
        return None
    flags = "mode=ro" if safe or os.path.exists(path + "-wal") else "mode=ro&immutable=1"
    conn = sqlite3.connect("file:" + urllib.parse.quote(os.path.abspath(path)) + "?" + flags,
                           uri=True, timeout=5)
    conn.row_factory = sqlite3.Row
    return conn


def _read_registry(safe):
    """`[(repo 행, executor_repo 행 또는 None)]`, 표가 없거나 파일이 없으면 `[]`. sqlite 오류는 올린다."""
    import sqlite3
    conn = _registry_ro(safe=safe)
    if conn is None:
        return []
    try:
        reg = [dict(r) for r in conn.execute("SELECT * FROM repo ORDER BY rowid")]
        out = []
        for r in reg:
            er = conn.execute("SELECT * FROM executor_repo WHERE executor_id=? AND repo_key=?",
                              (_LOCAL_EXECUTOR, r["key"])).fetchone()
            out.append((r, dict(er) if er else None))
        return out
    except sqlite3.Error as e:
        if "no such table" in str(e):              # 이관 전 DB 는 조용히 등록 0
            return []
        raise
    finally:
        conn.close()


def _registry_rows():
    """`[(repo 행, 개인 실행기의 executor_repo 행 또는 None)]` — 등록 순. 표가 없으면 빈 목록, **못 읽으면 None**.

    `immutable=1` 읽기가 쓰는 쪽과 겹쳐 찢어지면(`sqlite3.Error`) `mode=ro` 로 한 번 더 읽는다. 그래도
    실패면 None — 호출부가 「등록 0」과 가른다(빈 조립을 등록 0 으로 믿고 캐시하면 쓰기가 끝난 뒤에도 남는다)."""
    import sqlite3
    try:
        return _read_registry(False)
    except sqlite3.Error as e:
        print(f"[config] 등록 표 읽기가 어긋나 한 번 더 읽는다 — {type(e).__name__}: {e}", file=sys.stderr)
    try:
        return _read_registry(True)
    except sqlite3.Error as e:
        print(f"[config] 등록 표를 못 읽었다 — {type(e).__name__}: {e}", file=sys.stderr)
        return None


def _registry_has(key):
    """등록 표에 `key` 행이 있나(읽기 전용, 없거나 못 읽으면 False)."""
    import sqlite3
    try:
        conn = _registry_ro(safe=True)
        if conn is None:
            return False
        try:
            return conn.execute("SELECT 1 FROM repo WHERE key=?", (key,)).fetchone() is not None
        finally:
            conn.close()
    except sqlite3.Error:
        return False


def _repo_overrides(key):
    """site.toml `[repos.<키>]` — 머신마다 다른 값의 덮기(`repos.spec_of` 가 받는 칸만 통과시킨다)."""
    tbl = _site("repos", {})
    return tbl.get(key) if isinstance(tbl, dict) else tbl


def _repos_mod():
    """`repos` 모듈. 경로로 실린 config(diff-report `load_repo_specs` — sys.path 없이 이 파일만 싣는다)는
    이웃 모듈을 못 찾으니 그때만 이 트리를 잠깐 sys.path 에 꽂아 싣는다."""
    try:
        import repos as m
    except ImportError:
        sys.path.insert(0, _WD)
        try:
            import repos as m
        finally:
            sys.path.remove(_WD)
    return m


def repos():
    """머지 저장소 행을 새로 조립한 사본 — `_assemble()` 의 사전만 돌려준다(공개 반환은 사전 그대로)."""
    return _assemble()[0]


def _assemble():
    """`(사전, degraded)` — 머지 저장소 행을 새로 조립한 사본과 「등록 표를 못 읽었나」.

    `_ReposView._data()` 는 이 반환값의 `degraded` 로 꽂을지 정한다 — 모듈 깃발 `_DEGRADED` 는 거울일 뿐이다
    (반환 뒤 읽으면 다른 스레드의 조립이 깃발을 뒤집어 놓았을 수 있다).

    사전은 등록 행만이다(등록 순). 등록 행 가운데 `spec_of` 가 None 인 것(선언 오류·경로 없음·꺼짐)은
    넣지 않고 `_PROBLEMS[key]` 에 사유를 둔다. git 도 DB 쓰기도 없다(저장된 선언 사본만 다시 검증한다).
    등록 행이 0 이면 `repos` 모듈도 싣지 않는다.

    등록 표를 못 읽었으면(`_registry_rows()` 가 None) 빈 사전을 주고 `_DEGRADED = True` 로 알린다.
    `_REG_KEYS` 는 앞 값을 둔다 — 비우면 `fresh=True` 가 등록 키를 탐침하지 않고 지나간다."""
    global _PROBLEMS, _REG_KEYS, _DEGRADED
    out = {}
    problems, keys = {}, set()
    reg = _registry_rows()
    if reg is None:
        _PROBLEMS = problems
        _DEGRADED = True
        return out, True
    _DEGRADED = False
    _rp = _repos_mod() if reg else None
    for row, er in reg:
        key = row["key"]
        keys.add(key)
        spec, why = _rp.spec_of(row, er, _repo_overrides(key))
        if spec is None:
            problems[key] = why
        else:
            out[key] = spec
    if len(reg) > 1:
        _rp.relabel(out, reg)                     # 이름이 겹친 것만 고친다 — 겹침은 꺼진 저장소와도 잰다(이슈 #20028 결정 10)
    # 한 번에 갈아 끼운다 — clear() 뒤 update() 전 틈에 다른 스레드(콘솔은 ThreadingHTTPServer)의
    # `merge_repo(k, fresh=True)` 가 빈 `_REG_KEYS` 를 보고 탐침 없이 사본을 돌려준다(리뷰 Important 1b).
    _PROBLEMS = problems
    _REG_KEYS = keys
    return out, False


class _ReposView(collections.abc.MutableMapping):
    """`MERGE_REPOS` 의 지연 사전. 첫 접근에 `repos()` 로 채우고 그 뒤로는 그 사전을 쓴다.

    쓰기(`monkeypatch.setitem/delitem`)도 채운 사전에 간다 — `repos_reload()` 가 버리기 전까지 남는다.
    지연인 이유: import 때 DB 를 읽으면 `config` 를 싣는 모든 도구가 등록 표를 읽는다 — 실제로 쓰는
    자리(`gitlog.GH_TO_KEY` 등)가 처음 닿을 때 한 번이면 된다."""

    def __init__(self):
        self._d = None
        self._gen = 0
        self._lock = threading.Lock()

    def _data(self):
        """채운 사전. 조립은 잠금 밖에서 하고, 조립하는 동안 `reload()` 가 끼어들었으면(세대가 바뀌었으면)
        그 결과를 이번 호출에만 쓰고 꽂지 않는다 — 꽂으면 등록 쓰기 직전 판이 다음 reload 까지 남아
        「다음 접근 때 다시 조립한다」가 깨진다(스레드 A 조립 중 B 가 커밋+reload, 리뷰 Important 1a)."""
        d = self._d
        if d is not None:
            return d
        with self._lock:
            gen = self._gen
        d, degraded = _assemble()                 # 등록 표를 못 읽은 조립은 꽂지 않는다 — 다음 접근이 다시 한다
        # (깃발은 반환값에서 받는다 — 모듈 `_DEGRADED` 를 반환 뒤에 읽으면 다른 스레드의 조립이 뒤집어 놓는다)
        with self._lock:
            if degraded:
                pass
            elif self._gen == gen and self._d is None:
                self._d = d
            elif self._gen == gen:
                d = self._d                       # 다른 스레드가 같은 세대로 먼저 꽂았다
        return d

    def reload(self):
        with self._lock:
            self._gen += 1
            self._d = None

    def __getitem__(self, key):
        return self._data()[key]

    def __setitem__(self, key, value):
        self._data()[key] = value

    def __delitem__(self, key):
        del self._data()[key]

    def __iter__(self):
        return iter(self._data())

    def __len__(self):
        return len(self._data())

    def __repr__(self):
        return f"_ReposView({self._data()!r})"


# 등록 순이다 — `/code` 첫 화면 카드와 `merge-request` 의 키 목록 순서가 이 순서를 따른다.
MERGE_REPOS = _ReposView()
# `repos_reload()` 을 부른 횟수 — 등록 판 번호. 짓기 프로세스가 콘솔의 판을 따라오는 표지다(`repos_mark`·`adopt_repos`, 이슈 #20089).
REPOS_GEN = 0


def repos_reload():
    """채운 사전을 버린다 — 다음 접근 때 다시 조립한다. 등록 쓰기 경로와 `repo_probe` 처리기가 부른다.
    `MERGE_REPOS` 를 통째로 바꿔 둔 테스트(평범한 사전)에는 할 일이 없다.

    기본 저장소 키(`MERGE_REPO_DEFAULT`)가 비었고 site `merge.default_repo` 도 없으면 켜진 등록 행의 첫 키로 다시
    채운다 — import 때 한 번 정해지는 값이라 등록 0 으로 뜬 콘솔은 첫 등록 뒤에도 재시작까지 빈 값이었다(이슈 #1267 T3).
    이미 정해진 키는 바꾸지 않는다(등록 순서가 바뀌어도 기본이 옮겨 가지 않게).

    꽂힌 `SELF_REPO` 도 버린다 — 등록이 바뀌면 관제소가 든 저장소의 키도 바뀔 수 있다(다음 읽기가 다시 잰다).
    부를 때마다 `REPOS_GEN` 이 오른다 — 다른 프로세스(짓기 프로세스)가 이 판을 따라오는 표지다(`repos_mark`·`adopt_repos`)."""
    global MERGE_REPO_DEFAULT, REPOS_GEN
    REPOS_GEN += 1
    if isinstance(MERGE_REPOS, _ReposView):
        MERGE_REPOS.reload()
    globals().pop("SELF_REPO", None)
    if not MERGE_REPO_DEFAULT and not _site("merge.default_repo", None):
        MERGE_REPO_DEFAULT = _first_registry_key()


def repos_mark():
    """이 프로세스의 등록 판 `{"gen", "default"}` — 콘솔이 미리 짓기 ctx 에 실어 짓기 프로세스가 따르게 한다(`adopt_repos`)."""
    return {"gen": REPOS_GEN, "default": MERGE_REPO_DEFAULT}


def adopt_repos(mark):
    """다른 프로세스(콘솔)의 등록 판을 따른다 — 짓기 프로세스(`prebuild_worker`) 몫이다(이슈 #20089 작업 6).

    짓기 프로세스는 뜰 때 읽은 `MERGE_REPO_DEFAULT`·채운 사전을 쥐고, 콘솔의 `repos_reload()` 는 콘솔에만 닿는다 — 등록 0 으로
    뜬 콘솔에 첫 저장소를 더해도 재시작까지 그 프로세스가 그린 이슈 상세가 「전체 기본 저장소가 없다」였다. 판 번호가 다르면 채운
    사전을 버리고(`repos_reload`), 기본 저장소 키는 콘솔 값을 그대로 쓴다(콘솔이 정본이다 — 이미 정해진 키는 옮기지 않는다)."""
    global MERGE_REPO_DEFAULT, REPOS_GEN
    if not isinstance(mark, dict):
        return
    gen = mark.get("gen")
    if gen != REPOS_GEN:
        repos_reload()
        REPOS_GEN = gen
    if isinstance(mark.get("default"), str):
        MERGE_REPO_DEFAULT = mark["default"]


def repo_problem(key):
    """등록 저장소가 막힌 이유(사전에 없는 까닭) — 없으면 ""."""
    if isinstance(MERGE_REPOS, _ReposView):
        MERGE_REPOS._data()
    return _PROBLEMS.get(key, "")


def _first_registry_key():
    """켜진 등록 행의 첫 키 — site 값이 없을 때의 기본 저장소. 순수 sqlite 로 읽는다(`repos`·`tracker`
    를 싣지 않는다 — `tracker` import 도중에 불릴 수 있다). 선언이 깨진 저장소라도 첫 키면 그 키다:
    깨졌다고 둘째 저장소로 눕히면 무인자 등록이 남의 저장소로 간다 — `merge_repo` 가 None 을 주는 쪽이 맞다.

    `immutable=1` 읽기가 쓰는 쪽과 겹쳐 찢어지면 `mode=ro`(`safe=True`)로 한 번 더 읽는다(`_registry_rows` 와
    같은 재시도) — import 때 한 번 정해지는 `MERGE_REPO_DEFAULT` 가 일시 오류 하나로 재시작까지 빈 값에 묶이지
    않게. 두 번 다 실패하면(표가 없는 옛 DB 포함) ""."""
    import sqlite3
    for safe in (False, True):
        try:
            conn = _registry_ro(safe=safe)
            if conn is None:
                return ""
            try:
                r = conn.execute("SELECT key FROM repo WHERE enabled=1 ORDER BY rowid LIMIT 1").fetchone()
            finally:
                conn.close()
        except sqlite3.Error:
            continue
        return r["key"] if r else ""
    return ""


# 무인자 등록의 기본 저장소 — site.toml `merge.default_repo` → 켜진 등록 행의 첫 키(등록 순). 둘 다 없으면
# 빈 값이고 `merge_repo("")` 가 None 이라 fail-closed 다.
# **사용자 값은 `edge` 그대로여야 한다** — `merge_worker.halt_key` 가 기본 저장소면 접미 없는 키를 쓴다.
MERGE_REPO_DEFAULT = _site("merge.default_repo", None) or _first_registry_key()


# 관제소 트리가 든 저장소(이슈 #2294 판 A, spec 3.3) — `SELF_REPO = (저장소 키, 레포 뿌리에서 관제소 디렉터리까지의
# 접두)`, 끝 `/` 없음. 지금 자리는 `("claude", "tools/watchdog")`, 전환 뒤에는 `("watchdog", "")` 다. 못 찾으면
# `("", "")` 이고 그것을 쓰는 화면은 링크를 빼고 그린다. 잣대는 `CLI_ROOT`(세션이 부를 원본 트리)다 — 배포 사본에서
# 돌아도 원본을 가리킨다. 저장소 키·접두 글자를 코드에 박지 말고 이 값을 쓴다.
# 물려받은 git 위치 변수 — 훅 안에서 불리면 `GIT_DIR` 등이 `-C` 자리를 덮는다. 잴 때는 뗀다.
_GIT_LOCATION_ENV = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY",
                     "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE", "GIT_PREFIX")


def _git_rev_parse(path, *args):
    """`git -C <path> rev-parse --path-format=absolute <args>` 의 줄 목록, 실패면 None(조용히)."""
    import subprocess
    env = {k: v for k, v in os.environ.items() if k not in _GIT_LOCATION_ENV}
    try:
        p = subprocess.run(["git", "-C", os.path.expanduser(path), "rev-parse", "--path-format=absolute", *args],
                           env=env, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    if p.returncode != 0:
        return None
    return p.stdout.split("\n")


def self_repo(cli_root, repos):
    """`(키, 접두)` — `cli_root` 의 git 공통 디렉터리를 등록 행 체크아웃의 공통 디렉터리와 대어 키를 정하고,
    접두는 `cli_root` 의 `--show-prefix`. 공통 디렉터리로 대므로 워크트리(`.claude/worktrees/<이름>/…`)에서
    돌아도 등록된 메인 체크아웃과 같은 저장소다. `repos` 는 `MERGE_REPOS` 꼴(키 → 명세, `path` 칸)이나
    `{"key", "path"}` 행 목록이다. 등록 순으로 처음 맞는 키. git 이 없거나 못 찾으면 `("", "")`."""
    if not cli_root:
        return ("", "")
    out = _git_rev_parse(cli_root, "--git-common-dir", "--show-prefix")
    if not out or len(out) < 2 or not out[0]:
        return ("", "")
    common = os.path.realpath(out[0])
    prefix = out[1].rstrip("/")
    if isinstance(repos, collections.abc.Mapping):
        rows = [(k, (v or {}).get("path")) for k, v in repos.items()]
    else:
        rows = [(r.get("key"), r.get("path")) for r in repos]
    for key, path in rows:
        if not key or not path:
            continue
        o = _git_rev_parse(path, "--git-common-dir")
        if o and o[0] and os.path.realpath(o[0]) == common:
            return (key, prefix)
    return ("", "")


def _measure_self_repo():
    """지금 `CLI_ROOT` 와 등록 행으로 잰 `SELF_REPO`. 어떤 실패든 조용히 `("", "")`."""
    try:
        return self_repo(CLI_ROOT, MERGE_REPOS)
    except Exception:
        return ("", "")


def __getattr__(name):
    """`SELF_REPO` 는 처음 읽을 때 한 번 재고 모듈 값으로 꽂는다(그 뒤로는 보통 속성이다).

    import 때 재지 않는 이유: 재려면 등록 행(`MERGE_REPOS`)을 채워야 하는데, 그 조립은 `repos`(→ `tracker`)를
    싣는다 — `tracker` 가 모듈 머리에서 이 파일을 import 하므로 import 도중에 채우면 순환이고, `config` 를 싣는
    모든 도구가 등록 표와 git 을 읽게 된다(`_ReposView` 를 지연 사전으로 둔 이유와 같다). 등록 표를 못 읽은
    조립으로 잰 값은 꽂지 않는다 — 다음 읽기가 다시 잰다. 그 판정은 모듈 깃발 `_DEGRADED` 가 아니라(다른 스레드의
    조립이 뒤집는다) 지연 사전이 그 조립을 꽂았나로 한다 — 못 읽은 조립은 꽂히지 않는다(`_ReposView._data`).
    빈 결과(`("", "")` — 맞는 행 없음·git 실패)도 꽂지 않는다: 꽂으면 재시작까지 포털 마크가 `repo:` 태그를 잃고
    `/docs` 원문 링크가 빠진다. 그 대가로 등록 밖 자리(발행 트리)는 읽을 때마다 git 을 한 번(빠른 실패) 부른다.
    꽂힌 값은 `repos_reload()` 가 버린다."""
    if name == "SELF_REPO":
        repos_view = MERGE_REPOS
        v = _measure_self_repo()
        if v[0] and not (isinstance(repos_view, _ReposView) and repos_view._d is None):
            globals()["SELF_REPO"] = v
        return v
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def _er_snapshot(er):
    if not er:
        return None
    return tuple(er.get(k) for k in ("local_path", "trusted", "manifest_sha", "manifest_ok",
                                     "manifest_text", "manifest_error"))


def _own_executor(conn, rp, key):
    """이 PC 가 잰 선언을 적는 `executor_repo` 행의 이름. 관제소 PC 는 `local` 이고, 작업자 PC(저장소의 집, 이슈 #20676)는 `pc:<이름>` 이다 — 거기서
    잰 값이 관제소의 행을 덮으면 관제소의 화면과 명령이 남의 체크아웃을 읽은 값으로 돈다. 자리는 관제소의 행을 따른다. 제 이름을 모르면 빈 글이다."""
    import owner
    if not owner.worker():
        return _LOCAL_EXECUTOR
    me = owner.pc_name()
    if not me:
        return ""
    hub = conn.execute("SELECT local_path FROM executor_repo WHERE executor_id=? AND repo_key=?", (_LOCAL_EXECUTOR, key)).fetchone()
    mine = conn.execute("SELECT local_path FROM executor_repo WHERE executor_id=? AND repo_key=?", ("pc:" + me, key)).fetchone()
    if hub and (not mine or mine["local_path"] != hub["local_path"]):
        rp.bind(conn, key, "pc:" + me, hub["local_path"])
    return "pc:" + me


def _merge_repo_fresh(key):
    """등록 행을 실행 직전에 다시 잰다(하위 설계 3 의 4.1 「쓰기 직전에 읽는다」). `repos.probe` 가
    `origin/<base>` sha 를 다시 재고 바뀌었으면 선언을 다시 읽는다. 판정이 지연 사전과 달라졌으면
    `repos_reload()`. 깨졌으면 None 이고 사유는 `repo_problem(key)`."""
    import sqlite3

    _rp = _repos_mod()
    import tracker
    try:
        conn = tracker.connect(tracker.DB_PATH)
        try:
            row = _rp.get(conn, key)
            if row is not None:
                who = _own_executor(conn, _rp, key)
                if not who:
                    _PROBLEMS[key] = "이 PC 의 이름을 아직 못 받아 선언을 잴 자리를 모른다"
                    return None
                before = conn.execute(
                    "SELECT * FROM executor_repo WHERE executor_id=? AND repo_key=?",
                    (who, key)).fetchone()
                before = dict(before) if before else None
                er = _rp.probe(conn, key, who)
                reg = _rp.pairs(conn, _LOCAL_EXECUTOR)
        finally:
            conn.close()
    except (sqlite3.Error, OSError) as e:
        _PROBLEMS[key] = f"등록 표를 못 읽었다 — {type(e).__name__}: {e}"
        return None
    if row is None:                                   # 행을 지우지 않는 규칙이라 사실상 없다 — 다시 조립
        repos_reload()
        spec = MERGE_REPOS.get(key)
        return copy.deepcopy(spec) if spec is not None else None
    spec, why = _rp.spec_of(row, er, _repo_overrides(key))
    if spec is not None:
        _rp.relabel({key: spec}, reg)             # 조립과 같은 이름 — 안 맞추면 아래 비교가 늘 어긋나 사전을 매번 버린다
    cached = MERGE_REPOS.get(key) if isinstance(MERGE_REPOS, _ReposView) else None
    if _er_snapshot(before) != _er_snapshot(er) or cached != spec:
        repos_reload()
    if spec is None:
        _PROBLEMS[key] = why
        return None
    _PROBLEMS.pop(key, None)
    return copy.deepcopy(spec)


def merge_repo(key, *, fresh=False):
    """등록된 저장소 spec 또는 None(fail-closed).

    **모르는 키를 기본값으로 눕히지 않는다.** 눕히면 오타 하나가 claude-home
    브랜치를 EdgeSquare `develop` 로 밀어 넣는다 — 큐에서 되돌릴 수 없는 쪽이
    정확히 그 방향이다. 모르면 호출부가 terminal 실패로 내리는 게 맞다.

    **사본을 준다**: spec 은 모듈 전역이고 워커는 한 프로세스에서 여러 행을
    연달아 처리한다. 호출부가 한 번 손대면(예: `spec["gate"]` 에 인자를 덧붙임)
    그 뒤 모든 행이 오염된 채 돈다. deepcopy 한 겹이면 `gate` 리스트까지
    갈라진다 — 행 하나당 한 번 부르는 자리라 비용은 따질 값이 아니다.

    **`fresh=True` 는 실행 경로만 쓴다**(머지 워커의 게이트·머지·배포·push, 화면의 `push_direct`).
    등록 행이면 반환 직전에 `repos.probe` 로 base 를 다시 재 바뀐 선언을 읽는다 — git 과 DB 쓰기가
    붙는다. 기본(`fresh=False`)은 조립해 둔 사본이다: 부르는 자리 대부분이 화면·라벨·경로 읽기라
    매번 재면 화면마다 git 과 DB 쓰기가 붙는다. 테스트가 `setitem` 으로 세운 등록 밖 행은 `fresh` 와 무관하다.
    """
    if not key:
        return None
    if fresh and isinstance(MERGE_REPOS, _ReposView):
        MERGE_REPOS._data()
        # 사전을 채운 뒤 다른 프로세스(CLI)가 등록한 키도, 빈 조립(`_REG_KEYS` 가 비었다)으로 가려진 등록 키도
        # 실행 경로는 본다 — 키를 고를 때는 사전을 다시 조립하지 않고 등록 표만 한 번 물어본다(읽기 전용
        # 질의 하나가 실행 경로에 더 붙는다). 다만 탐침 판정이 채운 사전과 다르면 `_merge_repo_fresh` 가
        # `repos_reload()` 하므로, 그때는 `setitem` 으로 세운 행도 다음 접근의 재조립과 함께 사라진다.
        if key in _REG_KEYS or _registry_has(key):
            return _merge_repo_fresh(key)
    # 한 화면을 짓는 동안은 깊은 사본 하나의 얕은 사본을 준다(`onelook`, 이슈 #20853) — 목록 한 번에 5백 번 부른다. 그리는 자리는 읽기만 한다
    spec = onelook.once(("merge_repo", key), lambda: copy.deepcopy(MERGE_REPOS.get(key)))
    return dict(spec) if spec is not None else None


def code_repo(key):
    """코드 읽기 갈래(통합검색의 심볼·파일·코드 본문과 그 색인기)가 읽을 저장소 명세 사본 또는 None — `merge_repo(key)` 그대로다."""
    return merge_repo(key)

# 끝난 세션 자동 정리(batch.sweep_finished)의 시계를 박제하는 자리 — `seen` 은 관제소가
# 띄운 세션(유예 15분), `free` 는 사람이 직접 띄운 세션(24시간, 이슈 #20055)이다. 파일이 없으면(첫 가동·손으로 지움) 그 tick 은 기준선만 잡고 아무것도
# 안 멈춘다 — 옛 done 을 소급해 쓸어가지 않는다.
SWEEP_STATE_PATH = wdhome.path("sweep-state.json")
# `bin/issue-close --keep-session` 이 "이 세션은 살려 둬" 를 남기는 자리(빈 파일
# `<id8>`). **사람이 명시한 opt-out 은 무인 정리가 덮으면 안 된다** — 그 플래그의
# 계약이 "정리를 아예 안 한다" 이기 때문이다. 세션이 사라지면 표식도 함께 지운다
# (sweep 이 매 tick 청소한다 — 안 그러면 id 재사용 때 엉뚱한 세션이 불사가 된다).
#
# **소비자가 둘이다**(이슈 #692): 배치 tick 의 자동 정리(`batch.sweep_finished`)와,
# `issue-close` 가 setsid 로 떼어 낸 120초 정지 예약. 예약은 `claude stop` 을 치기
# 직전에 이 파일을 한 번 더 읽고 있으면 그만둔다 — 그 전에는 한 번 걸린 예약을
# 끄는 길이 아예 없어서, 뒤늦게 `--keep-session` 을 불러도 세션이 조용히 죽었다.
SWEEP_KEEP_DIR = wdhome.path("sweep-keep")
# 그 정지 예약이 발화·취소된 시각을 적는 자리. **이 로그가 없으면 "세션이 왜
# 멈췄나"를 사후에 가릴 수 없다** — 예약은 떼어 낸 프로세스라 부모 출력에 아무
# 흔적도 안 남고, 사람 눈에는 "조용히 꺼졌다"와 "일이 끝났다"가 같은 그림이다
# (이슈 #692 증상 3항).
STOP_LOG_PATH = wdhome.path("issue-close-stop.log")

# 최신 develop 상시 슬롯의 상태 파일·낡음 문턱·알림 상태 자리(`LATEST_SLOT_*` 셋)는 edgesquare 플러그인
# `plugins/edgesquare/latest_slot.py` 가 갖는다(판 D #998) — 환경변수 이름은 그대로다.

# 발사 전 확인(`issues._preflight_page`)의 카드 제목 — 화면과 세션 CLI(`bin/console`·`bin/issue-launch`)가
# 이 글로 카드를 가른다(이슈 #1283·#1284). 권고 카드는 세션이 판단할 것이 없어 CLI 가 넘기고, 닿지 않는
# 자원은 넘기면 세션이 같은 벽에서 인계문을 쓴다. 제목을 바꾸면 화면과 CLI 가 같이 바뀐다.
PREFLIGHT_ADVICE = "판 짜기가 안 됐다"
PREFLIGHT_UNREACHABLE = "도달성 검사 실패"


# 짝 기록(이슈 #20161 판 2) — 세션이 사람 글 하나 때문에 이슈를 만들거나·전하거나·띄우거나·답 알림을 낼 때 그 글의 번호를
# 싣는다. 대화 글은 `c` + 16진 8자, 결정 답은 `dec-<번호>` 다. 꼴 밖이면 서버는 조용히 버리고 CLI 는 파싱에서 거절한다.
# 이름이 `--req` 가 아닌 까닭: `issue-new --req` 는 이미 요건 번호다(`REQ_FIELDS`) — 출처 칸 가족(`src_*`)으로 둔다.
SRC_MID_RE = re.compile(r"^(c[0-9a-f]{8}|dec-[0-9]{1,9})$")
SRC_MID_HEADER = "X-Watchdog-Src-Mid"
PC_HEADER = "X-Watchdog-Pc"         # 부른 작업자 PC 의 이름(이슈 #20676)


def cli_driver(text):
    """응답 글 → (부른 세션의 구동기 이름, 그 줄을 뺀 글). `driver: <이름>` 줄(`driver.reply_line`)이 없으면 「claude」 다 — 옛 콘솔과
    Claude 세션이 그렇다. CLI 가 세션에 하는 안내(끄는 법, 다시 여는 법)가 이것으로 갈린다."""
    name, rest = "claude", []
    for ln in (text or "").splitlines():
        if ln.startswith("driver: "):
            name = ln[len("driver: "):].strip() or name
        else:
            rest.append(ln)
    return name, "\n".join(rest)


def cli_get_headers(name):
    """콘솔 화면이 열리는지 재는 GET 의 머리 — 출처 머리에 토큰을 더한다. 문이 켜진 콘솔은 토큰 없는 요청을 401 로 막아(#20757) 확인이 진다."""
    token = cli_token()[0]
    return {**cli_src_headers(name), **({"X-Watchdog-Token": token} if token else {})}


def cli_src_headers(name, src_mid=""):
    """`bin/issue-*` 가 POST 에 실을 출처 헤더 둘(이슈 #619).

    CLI 와 브라우저 폼은 **같은 라우트에 같은 토큰**으로 들어온다 — 서버는
    인증으로 둘을 못 가른다. 이 헤더가 없으면 세션이 남긴 로그·이슈가 화면에서
    '사람이 폼에서 친 것' 으로 보인다(그 구분이 이 판의 목적이다).

    한 자리에 둔 이유: 헤더를 스크립트마다 손으로 적으면 새 CLI 가 늘 때
    조용히 빠진다 — 실측(2026-09-16, `git grep` 대조): `bin/issue-*` 15개와
    `bin/merge-request`·`bin/issue` 까지 **어느 것도** 이 헤더를 안 보내고
    있었다. 계획서가 센 셋(`issue-new`·`issue-followup`·`issue-merge`)이
    괜찮아 보였던 것은 헤더 때문이 아니라 `issues.py` 가 그 라우트만
    서버에서 보정하고 있었기 때문이다(`set_src("cli", "issue-merge")`).
    그물은 `tests/test_cli_src_headers.py` — 파일이 아니라 **POST 를 치는
    함수마다** 센다(헤더를 GET 에만 붙인 꼴이 파일 단위 그물을 통과했다).

    토큰과 달리 URL 에 안 실린다.

    `src_mid`(이슈 #20161 판 2)가 꼴(`SRC_MID_RE`)에 맞을 때만 셋째 열쇠 `X-Watchdog-Src-Mid` 를 싣는다.
    작업자 PC 에서는 그 PC 의 이름을 `X-Watchdog-Pc` 로 더 싣는다(이슈 #20676) — 갓 뜬 세션이 거울에 아직 없을 때 어디 것인지 알린다."""
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID", "").strip()
    h = {"X-Watchdog-Src": f"cli:{name}", "X-Watchdog-Session": sid[:8]}
    if isinstance(src_mid, str) and SRC_MID_RE.match(src_mid):
        h[SRC_MID_HEADER] = src_mid
    pc = owner.pc_name()
    if pc:
        h[PC_HEADER] = pc
    return h


def here_headers():
    """부른 PC 를 꼭 대는 명령(머지 요청, 머지를 기다리는 후속)이 `cli_src_headers` 에 더 싣는 머리(이슈 #20676). 이름 있는 작업자는 거기 이미
    실려 빈 것이고, 관제소 PC 는 `-`(`dispatch.CONSOLE_PC`), 이름을 아직 못 받은 작업자는 `?`(모른다)다."""
    return {} if owner.pc_name() else {PC_HEADER: "?" if owner.worker() else "-"}


SRC_MID_ERROR = "--src-mid 는 대화 번호(c 로 시작하는 9자) 또는 dec-<번호>다"
SRC_MID_HELP = "[--src-mid <대화 번호>]  사람 글 머리의 대화 번호 — 이슈 목록의 「내 요청」 칩과 내 글 찾기가 그 글과 이 일을 잇는다"


def split_src_mid(argv, value_opts=()):
    """(`--src-mid <값>` 한 쌍을 뗀 나머지, 값, 오류 글) — 세션 CLI 다섯(`issue-new`·`issue-followup`·`issue-log`·
    `issue-launch`, `bin/notify` 는 argparse 라 같은 정규식만 쓴다)이 같이 쓴다(이슈 #20161 판 2). 위치와 상관없이
    뗀다. `value_opts` 의 옵션 뒤 값 자리는 떼지 않는다(`--body --src-mid` 의 둘째는 본문이다). 값이 없거나 꼴
    밖이거나 두 번 주면 오류 글이 서고 나머지는 받은 그대로다."""
    rest, mid, i = [], "", 0
    args = list(argv)
    while i < len(args):
        a = args[i]
        if a == "--src-mid":
            val = args[i + 1].strip() if i + 1 < len(args) else ""
            if mid or not SRC_MID_RE.match(val):
                return args, "", SRC_MID_ERROR + (" — 한 번만 준다" if mid else "")
            mid = val
            i += 2
            continue
        if a in value_opts and i + 1 < len(args):
            rest += [a, args[i + 1]]
            i += 2
            continue
        rest.append(a)
        i += 1
    return rest, mid, ""


# 알림 발송처(spec 5절) — 쉼표 목록(문자열 계약). env `WATCHDOG_NOTIFY_SINKS` → site.toml `notify.sinks`
# (목록, 문자열이면 그대로) → discord. 유닛 env 가 없는 세션 셸 CLI(`bin/notify`)도 site.toml 로 같은
# 발송처를 받는다(이슈 #1050). `notify.enabled_sinks` 가 env 를 먼저 보고 없으면 이 값을 쓴다.
# 문자열 하나는 원소 하나로 받아 그대로 잇는다 — 쉼표 목록 글자(`"webpush, discord"`)도 그대로 산다.
NOTIFY_SINKS = os.environ.get("WATCHDOG_NOTIFY_SINKS") or (
    ",".join(_site_list("notify.sinks")) or "discord")
