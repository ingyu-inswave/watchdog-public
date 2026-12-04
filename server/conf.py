"""서버의 자리와 주소(이슈 #2294 판 B 3.1) — 사이트 파일·상태 디렉터리·바인드·포트·접두·쿠키·공개 주소.

서버는 자기 사이트 파일(`WATCHDOG_SITE`, 기본 `~/.watchdog-server/site.toml`)과 자기 상태 디렉터리
(`~/.watchdog-server/`)를 쓴다. `tracker.DB_PATH`·`issue_report.REPORTS_DIR`·`issue_file.FILES_DIR` 는 import 때
환경변수를 읽으므로 `env_defaults()` 를 **그 모듈들을 싣기 전에** 부른다(`bin/watchdog-server` 맨 앞). 유닛도 같은
값을 심는다 — 같은 호스트에 개인 콘솔이 있어도 `~/.watchdog/` 과 섞이지 않는다.

주소 칸은 콘솔의 키를 그대로 쓴다(`[console] bind`·`port`·`url`·`base_path`·`cookie_secure`) — 서버 사이트 파일
안에서 이 절은 서버 사이트의 주소를 뜻한다. 다만 기본값이 다르다: 포트 8098(콘솔 8097 과 한 호스트에 함께 뜬다),
`cookie_secure` 참(서버는 늘 역프록시 https 뒤다). `config` 의 같은 이름 값은 콘솔 몫 기본이라 서버는 읽지 않는다.

이 모듈은 `os`·`sitecfg`·`config.base_path_problem` 만 쓴다 — `env_defaults()` 앞에서 실릴 수 있어야 해서
`tracker` 를 import 하지 않는다(`config` 는 import 때 사이트를 읽으므로 함수 안에서만 싣는다)."""
import os

import sitecfg

STATE_DIR = os.path.join("~", ".watchdog-server")
DEFAULT_PORT = 8098
DEFAULT_BIND = "127.0.0.1"


def state_dir():
    return os.path.expanduser(STATE_DIR)


def env_defaults(environ=None):
    """서버 자리의 환경변수 기본을 심는다(이미 있으면 그대로) — 사이트 파일, DB, 리포트·첨부 트리."""
    env = os.environ if environ is None else environ
    base = state_dir()
    env.setdefault("WATCHDOG_SITE", os.path.join(base, "site.toml"))
    env.setdefault("WATCHDOG_TRACKER_DB", os.path.join(base, "tracker.db"))
    env.setdefault("WATCHDOG_REPORTS_DIR", os.path.join(base, "reports"))
    env.setdefault("WATCHDOG_FILES_DIR", os.path.join(base, "files"))
    return env


def bind():
    return os.environ.get("OPS_SVC_HOST") or str(sitecfg.get("console.bind") or DEFAULT_BIND)


def port():
    v = os.environ.get("OPS_SVC_PORT") or sitecfg.get("console.port") or DEFAULT_PORT
    if isinstance(v, bool):
        raise sitecfg.SiteError(f"site.toml 의 console.port 는 정수여야 한다 — {sitecfg.site_path()}: {v!r}")
    return int(v)


def base_path():
    """역프록시 접두(`/watchdog`) — 빈 값이거나 `/` 로 시작하고 `/` 로 안 끝난다. 꼴이 틀리면 SiteError."""
    import config
    v = sitecfg.get("console.base_path", "")
    why = config.base_path_problem(v)
    if why:
        raise sitecfg.SiteError(f"site.toml 의 console.base_path {why} — {sitecfg.site_path()}")
    return v


def cookie_secure():
    """로그인 쿠키에 `Secure` 를 붙이나 — 사이트에 키가 없으면 참(서버의 기본, 판 B 3.1)."""
    v = sitecfg.get("console.cookie_secure")
    if v is None:
        return True
    if not isinstance(v, bool):
        raise sitecfg.SiteError(f"site.toml 의 console.cookie_secure 는 true/false 여야 한다 — "
                                f"{sitecfg.site_path()}: {v!r}")
    return v


def public_url():
    """서버 사이트의 공개 주소(접두 포함, 끝 `/` 없음) — env `WATCHDOG_OPS` → `[console] url` → 바인드에서 짓기."""
    v = os.environ.get("WATCHDOG_OPS") or sitecfg.get("console.url")
    if v:
        return str(v).rstrip("/")
    host = bind().strip("[]")
    host = f"[{host}]" if ":" in host else host
    return f"http://{host}:{port()}{base_path()}"
