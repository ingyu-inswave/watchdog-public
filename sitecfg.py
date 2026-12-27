"""사이트 설정 `site.toml` 읽기(이슈 #1050, 3단계 판 A — spec 5절).

관제소의 사이트 값(바인드 주소, 인증서 자리, code-server 주소, 바깥 플러그인 경로 …)은 한 파일
`site.toml` 에 모인다. `config.py` 의 상수는 「환경변수 → site.toml → 중립 기본값」 순으로 값을
받는다 — 환경변수 이름은 계약이라 그대로이고, site.toml 은 기본값 자리에만 들어간다. 절과 키의
정본 예시는 같은 디렉터리의 `site.example.toml` 이다. 비밀값(토큰, 웹훅, DB 비밀번호)은 여기
두지 않는다.

자리: 환경변수 `WATCHDOG_SITE` 가 있으면 그 경로, 없으면 상태 뿌리(`WATCHDOG_HOME`, 기본 `~/.watchdog`) 아래
`site.toml` — 벌마다 site.toml 이 따로다(이슈 #20204).

이 PC 에만 다른 값은 곁의 `site.local.toml` 이다(이슈 #20676 판 8) — 있으면 그 위에 칸마다 덮어 읽는다. 배포가 `site.toml` 을 개인 쪽 원본으로
덮어도 남고, 작업자에는 안 보낸다. 관제소를 옮기는 명령이 새 자리에 쓴다.

- 파일이 없으면 빈 설정이다 — 기동을 막지 않는다(팀 설치의 첫 기동은 중립 기본값으로 뜬다).
- **깨진 TOML 은 기동 거부다**(`SiteError`). 조용히 빈 설정으로 떨어지면 사용자 관제소가 중립
  기본값(루프백 평문)으로 떠서 VPN 에서 안 닿는데, 그 상태가 밖에서 안 보인다. `site.local.toml` 도 같다.

**표준 라이브러리만 쓰고 관제소 모듈을 import 하지 않는다.** `config.py` 가 이 파일을 경로로
싣는다 — diff-report 가 `config.py` 를 sys.path 없이 싣기 때문이다(`config._load_sitecfg`).
"""
import copy
import ipaddress
import json
import os
import re
import tempfile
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


def local_path(path=None):
    """그 설정 위에 덮어 읽을 파일의 자리 — `site.toml` 곁의 `site.local.toml`."""
    stem, ext = os.path.splitext(site_path() if path is None else path)
    return stem + ".local" + ext


def _over(base, top):
    """`top` 을 `base` 에 덮는다 — 표는 칸마다, 나머지(목록 포함)는 통째로."""
    for k, v in top.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _over(base[k], v)
        else:
            base[k] = v
    return base


def load(path=None):
    """그 경로의 설정에 곁의 `site.local.toml` 을 덮은 dict. 어느 쪽이든 깨졌으면 `SiteError`."""
    path = site_path() if path is None else path
    top = local_path(path)
    if not os.path.lexists(top):
        return load_one(path)
    if not os.path.isfile(top):
        raise SiteError(f"site.local.toml 을 못 읽었다 — {top}: 일반 파일이 아니다")
    return _over(load_one(path), load_one(top))


LOCAL_HEAD = "# 이 PC 에만 다른 사이트 값이다. site.toml 위에 칸마다 덮어 읽는다. 관제소를 옮기는 명령이 쓴다(이슈 #20676)."


def _toml(v):
    if isinstance(v, list):
        return "[" + ", ".join(_toml(x) for x in v) + "]"
    if type(v) not in (str, int, bool):
        raise SiteError(f"site.local.toml 에 적을 수 없는 꼴의 값이다({type(v).__name__})")
    return json.dumps(v, ensure_ascii=False).replace("\x7f", "\\u007f")      # 글과 참거짓과 정수는 JSON 의 글이 TOML 의 글이다


def _tables(data, at=()):
    """TOML 의 줄들 — 표마다 제 칸을 먼저, 아래 표를 나중에."""
    def key(k):
        return k if re.fullmatch(r"[A-Za-z0-9_-]+", k) else _toml(k)
    cells = [f"{key(k)} = {_toml(v)}" for k, v in data.items() if not isinstance(v, dict)]
    if cells:
        yield from (["", f"[{'.'.join(map(key, at))}]"] if at else [""])
        yield from cells
    for k, v in data.items():
        if isinstance(v, dict):
            yield from _tables(v, (*at, k))


def _without_none(data):
    return {k: v for k, v in ((k, _without_none(v) if isinstance(v, dict) else v) for k, v in data.items()) if v is not None and v != {}}


def write_local(values, path=None):
    """`path`(기본은 `site_path()`) 곁의 `site.local.toml` 에 `values` 를 덮어 적는다 → 바뀌었나. `values` 는 `{"console": {"bind": "127.0.0.1"}}`
    꼴이고, None 인 칸은 지운다. 남는 칸이 없으면 파일도 지운다. 적힌 다른 칸은 남고 주석은 안 남는다. 덮은 설정이 못 읽힐 것이면 `SiteError` 고
    아무것도 안 바꾼다. 비밀값은 안 적는다."""
    import wdhome        # 함수 안 — 이 파일은 관제소 모듈 없이도 실린다
    path = site_path() if path is None else path
    top = wdhome.own_in_test(local_path(path))
    if os.path.lexists(top) and not os.path.isfile(top):
        raise SiteError(f"site.local.toml 을 못 고친다 — {top}: 일반 파일이 아니다")
    old = load_one(top)
    new = _without_none(_over(copy.deepcopy(old), copy.deepcopy(values)))
    if new == old:
        return False
    if not new:
        os.unlink(top)
        return True
    text = "\n".join([LOCAL_HEAD, *_tables(new)]) + "\n"
    if tomllib.loads(text) != new:
        raise SiteError(f"site.local.toml 을 지은 글이 값과 다르다 — {top}")
    fd, tmp = tempfile.mkstemp(prefix=".site.local.toml.new.", dir=os.path.dirname(top))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, top)
    except BaseException:
        os.unlink(tmp)
        raise
    return True


def load_one(path):
    """그 파일 하나의 dict. 일반 파일이 아니면 {} 이고, 깨진 TOML 이면 `SiteError`."""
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


def console_redirect():
    """`[console] redirect` 의 글(꼴은 `config` 가 잰다), 안 쓰면 None. 환경변수로 자리를 정한 콘솔(사본, 여분 포트)은 이 값을 안 쓴다 — 평문 요청이
    운영 콘솔로 새고, 제 명령이 운영으로 간다."""
    if os.environ.get("OPS_SVC_HOST") or os.environ.get("OPS_SVC_PORT"):
        return None
    return get("console.redirect") or None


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
