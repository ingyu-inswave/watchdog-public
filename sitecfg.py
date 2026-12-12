"""사이트 설정 `site.toml` 읽기(이슈 #1050, 3단계 판 A — spec 5절).

관제소의 사이트 값(바인드 주소, 인증서 자리, code-server 주소, 바깥 플러그인 경로 …)은 한 파일
`site.toml` 에 모인다. `config.py` 의 상수는 「환경변수 → site.toml → 중립 기본값」 순으로 값을
받는다 — 환경변수 이름은 계약이라 그대로이고, site.toml 은 기본값 자리에만 들어간다. 절과 키의
정본 예시는 같은 디렉터리의 `site.example.toml` 이다. 비밀값(토큰, 웹훅, DB 비밀번호)은 여기
두지 않는다.

자리: 환경변수 `WATCHDOG_SITE` 가 있으면 그 경로, 없으면 상태 뿌리(`WATCHDOG_HOME`, 기본 `~/.watchdog`) 아래
`site.toml` — 벌마다 site.toml 이 따로다(이슈 #20204).

- 파일이 없으면 빈 설정이다 — 기동을 막지 않는다(팀 설치의 첫 기동은 중립 기본값으로 뜬다).
- **깨진 TOML 은 기동 거부다**(`SiteError`). 조용히 빈 설정으로 떨어지면 사용자 관제소가 중립
  기본값(루프백 평문)으로 떠서 VPN 에서 안 닿는데, 그 상태가 밖에서 안 보인다.

**표준 라이브러리만 쓰고 관제소 모듈을 import 하지 않는다.** `config.py` 가 이 파일을 경로로
싣는다 — diff-report 가 `config.py` 를 sys.path 없이 싣기 때문이다(`config._load_sitecfg`).
"""
import copy
import ipaddress
import os
import re
import tomllib


class SiteError(ValueError):
    """site.toml 이 깨졌다 — 기동을 거부한다(조용한 폴백 금지). 메시지에 경로와 tomllib 사유."""


def _wd_home():
    """상태 뿌리 — `wdhome.root()` 와 같은 규칙. 이 파일은 관제소 모듈을 싣지 않아 한 줄로 둔다."""
    v = os.environ.get("WATCHDOG_HOME") or os.path.expanduser("~/.watchdog")
    if not os.path.isabs(v):
        raise SiteError(f"WATCHDOG_HOME 은 절대경로여야 한다 — {v!r}")
    return v.rstrip("/") or "/"


def site_path():
    """부를 때마다 env 를 읽는다(테스트가 바꾼다)."""
    return os.environ.get("WATCHDOG_SITE") or os.path.join(_wd_home(), "site.toml")


def load(path=None):
    """그 경로의 설정 dict. 일반 파일이 아니면 {} 이고, 깨진 TOML 이면 `SiteError`."""
    path = site_path() if path is None else path
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, "rb") as f:
            return tomllib.load(f)
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as e:
        raise SiteError(f"site.toml 이 깨졌다 — {path}: {e}") from e
    except OSError as e:
        # 있는데 못 읽는 파일(권한)도 거부다 — 빈 설정으로 눕히면 위의 조용한 폴백과 같다.
        raise SiteError(f"site.toml 을 못 읽었다 — {path}: {e}") from e


# (경로, 설정) 한 벌. 경로가 바뀌면 다시 읽는다 — 테스트가 `WATCHDOG_SITE` 를 바꿔 가며 부른다.
_cache = None


def _data():
    global _cache
    path = site_path()
    if _cache is None or _cache[0] != path:
        _cache = (path, load(path))
    return _cache[1]


def get(dotted, default=None):
    """`"console.bind"` 꼴. 첫 호출에 한 번 읽어 캐시한다. 없는 키는 default."""
    cur = _data()
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return default
        cur = cur[part]
    return cur


_SECTION_RE = re.compile(r"[a-z][a-z0-9_]*")


def section(name):
    """플러그인 절 `[plugins.<name>]` 의 사본(이슈 #1051, 판 B). 없거나 표가 아니면 {}.

    name 은 `[a-z][a-z0-9_]*` 만 받는다 — 점 경로로 남의 키를 집지 못하게. `plugins.path`,
    `plugins.enabled` 는 표가 아니라서 {} 로 떨어진다. 사본이라 고쳐도 캐시가 안 바뀐다."""
    if not isinstance(name, str) or not _SECTION_RE.fullmatch(name):
        return {}
    v = get("plugins." + name)
    return copy.deepcopy(v) if isinstance(v, dict) else {}


def personal_src(wd_dir, use_site=True):
    """개인 묶음 자리(이슈 #2294 판 A, spec 3.3) — env `WATCHDOG_PERSONAL_SRC` → site `[paths] personal_src`
    (둘 다 `~` 를 편다) → `wd_dir` 의 형제 `watchdog-personal`(디렉터리가 있을 때만) → 빈 값. 빈 env 값은 다음
    순으로 떨어진다. site 값이 문자열이 아니면 `SiteError`. `config.personal_src` 가 이것을 부른다.

    규칙이 이 파일에 있는 까닭: 배포(`bin/deploy-console`)는 사이트 설정을 깔기 **전에** 이 자리를 찾는데, 그때 깔린
    설정이 config 의 값 검사에 걸리면(옛 꼴 값) config 를 싣지 못한다 — 그래도 개인 쪽 성한 설정으로 덮고 가야 한다.
    이 함수는 `paths.personal_src` 하나만 읽는다. `use_site=False` 는 깔린 설정을 아예 못 읽을 때(깨진 TOML)의 길이다."""
    v = os.environ.get("WATCHDOG_PERSONAL_SRC")
    if not v and use_site:
        s = get("paths.personal_src")
        if s not in (None, "") and not isinstance(s, str):
            raise SiteError(f"site.toml 의 paths.personal_src 는 문자열이어야 한다 — {site_path()}: {s!r}")
        v = s
    if v:
        return os.path.expanduser(v)
    sib = os.path.join(os.path.dirname(os.path.abspath(wd_dir)), "watchdog-personal")
    return sib if os.path.isdir(sib) else ""


def reset_for_tests():
    """캐시를 비운다 — 루트 conftest 가 테스트마다 부른다."""
    global _cache
    _cache = None


def is_loopback(host):
    """루프백 바인드인가 — `127.0.0.0/8`, `::1`, `localhost`. 빈 값과 `0.0.0.0` 은 아니다
    (모든 인터페이스라 밖에서 닿는다)."""
    if not host or not isinstance(host, str):
        return False
    h = host.strip()
    if h.startswith("[") and h.endswith("]"):
        h = h[1:-1]
    if h.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(h).is_loopback
    except ValueError:
        return False
