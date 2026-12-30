"""곳(추론 서버)과 상태 자리(이슈 #20637, 설계서 `specs/2026-12-22-inhouse-llm-20627-design.md` 5.3).

곳은 사이트 설정에 한 절씩 적는다. 사내 장비도 바깥 서비스도 같은 꼴이다.

    [plugins.apirun.places.lab]
    base_url = "https://…/v1"            # 끝에 /chat/completions 를 붙이면 부를 수 있는 앞부분
    models = ["…"]
    key_file = "~/.watchdog-api/token-lab"  # 권한 600. 적지 않으면 Authorization 머리말을 보내지 않는다
    context = 200000                     # 64,000 보다 작게 적은 곳은 짧은 호출만 맡는다(`SESSION_MIN`)
    price = { in = 1.0, out = 4.0, cached = 0.1 }  # 100만 토큰당 달러, 0 은 무료. 청구액(`usage.cost`)을 안 줄 때만 쓴다(`ar_ledger.price`)
    efforts = ["low", "high"]
    model_efforts = { "…" = ["low"] }    # 모델마다 다를 때만. 빈 목록은 effort 를 안 받는 모델이다
    extra = {}                           # 요청마다 덧붙일 값

잘못 적은 곳은 목록에서 빠지지 않고 꺼진 채 까닭(`why_off`)을 말한다 — 빠지면 왜 모델이 안 보이는지 알 길이 없다.
`off_kind` 는 그 까닭이 키를 넣으면 끝나는 것(`key` — 키 파일이 없거나 비었다)인지 설정이나 권한을 고쳐야 하는 것(`conf`)인지
가른다(이슈 #20686). 하나라도 `key` 밖의 까닭이 있으면 `conf` 다. `key_file` 은 설정에 적은 경로 글이다.
키 값은 `Place.key` 에만 있다. `repr` 과 예외 글과 까닭에는 넣지 않는다.
"""
import os
import re
import stat
import sys
import urllib.parse
from collections import namedtuple

HERE = os.path.dirname(os.path.abspath(__file__))
_WD = os.path.dirname(os.path.dirname(HERE))
if _WD not in sys.path:
    sys.path.insert(0, _WD)

import sitecfg  # noqa: E402
import wdhome  # noqa: E402

INSTALLER = os.path.join(HERE, "bin", "apirun-opencode")
_NAME_RE = re.compile(r"[a-z0-9][a-z0-9_-]{0,39}")
_KEY_MAX = 4096
SESSION_MIN = 64_000        # 세션을 맡는 곳의 가장 작은 맥락(토큰). 규칙과 도구 설명만으로 이보다 작은 맥락은 곧 찬다
_PRICE = ("in", "out", "cached")


class ConfError(Exception):
    """곳이나 상태 자리를 쓸 수 없다. 글이 곧 까닭이고 키 값은 들지 않는다."""


class Place(namedtuple("Place", "name base_url models context price extra efforts key why_off model_efforts off_kind key_file",
                       defaults=({}, "", ""))):
    __slots__ = ()

    def efforts_of(self, model):
        """그 모델이 받는 effort. None 은 적지 않았다(구동기는 effort 를 싣지 않고, 추론 중계는 받은 값을 그대로 넘긴다), 빈 튜플은 안 받는다."""
        return self.model_efforts[model] if model in self.model_efforts else (self.efforts or None)

    def __repr__(self):
        key = "있음" if self.key else "없음"
        return f"Place({self.name!r}, {self.base_url!r}, models={self.models!r}, key=<{key}>, why_off={self.why_off!r})"

    __str__ = __repr__


def root(*parts):
    """상태 자리 아래 경로. 만들지는 않는다 — 만드는 쪽이 0700 으로 만든다."""
    return wdhome.path("apirun", *parts)


def _read_key(path):
    """(키, 까닭, 까닭의 갈래 — `off_kind`). 열고 나서 그 파일의 권한을 본다 — 보고 나서 열면 사이에 바뀔 수 있다."""
    try:
        fd = os.open(os.path.expanduser(path), os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
    except FileNotFoundError:
        return "", f"키 파일이 없다 — {path}", "key"
    except OSError as e:
        return "", f"키 파일을 못 열었다 — {path} ({e.strerror})", "conf"
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            return "", f"키 파일이 보통 파일이 아니다 — {path}", "conf"
        if st.st_uid != os.getuid():
            return "", f"키 파일의 주인이 내가 아니다 — {path}", "conf"
        if stat.S_IMODE(st.st_mode) != 0o600:
            return "", f"키 파일의 권한이 {stat.S_IMODE(st.st_mode):o} 이다. 600 이어야 한다 — chmod 600 {path}", "conf"
        raw = os.read(fd, _KEY_MAX + 1)
    except OSError as e:
        return "", f"키 파일을 못 읽었다 — {path} ({e.strerror})", "conf"
    finally:
        os.close(fd)
    raw = raw.strip()
    if not raw:
        return "", f"키 파일이 비었다 — {path}", "key"
    # 머리말 한 줄에 그대로 실리는 값이다. 줄바꿈이나 빈칸이 들면 다른 머리말을 심을 수 있다.
    if len(raw) > _KEY_MAX or not re.fullmatch(rb"[\x21-\x7e]+", raw):
        return "", f"키 파일에 한 줄짜리 키가 아닌 것이 들었다 — {path}", "conf"
    return raw.decode("ascii"), "", ""


def _url(v):
    """(끝 `/` 를 뗀 주소, 까닭)."""
    if not isinstance(v, str) or not v.strip():
        return "", "base_url 을 안 적었다"
    v = v.strip().rstrip("/")
    try:
        u = urllib.parse.urlsplit(v)
        host, _ = u.hostname, u.port
    except ValueError:
        return "", "base_url 이 주소 꼴이 아니다"
    if u.username is not None or u.password is not None:
        return "", "base_url 에 계정을 적지 않는다. 키는 key_file 에 둔다"
    if u.scheme not in ("http", "https") or not host or u.query or u.fragment or re.search(r"[\s\x00-\x1f\x7f]", v):
        return "", "base_url 이 주소 꼴이 아니다"
    return v, ""


def _strings(v):
    if not isinstance(v, list) or not all(isinstance(x, str) and x.strip() == x and x and x.isprintable() for x in v):
        return None
    return tuple(dict.fromkeys(v))


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v < float("inf")


def _place(name, d):
    off = []
    if not _NAME_RE.fullmatch(name):
        off.append("API 서버 이름은 소문자와 숫자, -, _ 로 적는다")
    if not isinstance(d, dict):
        return Place(name, "", (), 0, {}, {}, (), "", "API 서버의 설정이 표가 아니다", off_kind="conf")
    url, why = _url(d.get("base_url"))
    off.append(why)
    models = _strings(d.get("models", []))
    if not models:
        off.append("models 가 비었다" if models == () else "models 는 글자 목록이다")
    context = d.get("context", 0)
    if not isinstance(context, int) or isinstance(context, bool) or context < 0:
        off.append("context 는 0 이상의 정수다")
        context = 0
    price = d.get("price", {})
    if not isinstance(price, dict) or set(price) - set(_PRICE) or not all(_num(v) for v in price.values()):
        off.append("price 는 in, out, cached 의 수다")
        price = {}
    extra = d.get("extra", {})
    if not isinstance(extra, dict):
        off.append("extra 는 표다")
        extra = {}
    efforts = _strings(d.get("efforts", []))
    if efforts is None:
        off.append("efforts 는 글자 목록이다")
    table = d.get("model_efforts", {})
    each = {str(k): _strings(v) for k, v in table.items()} if isinstance(table, dict) else None
    if each is None or None in each.values():
        off.append("model_efforts 는 모델마다의 글자 목록이다")
        each = {}
    elif set(each) - set(models or ()):
        off.append("model_efforts 에 models 에 없는 모델이 있다")
    key, key_file, for_key = "", "", ""     # for_key: 키를 넣으면 없어지는 까닭
    if "key_file" in d:
        path = d["key_file"]
        if isinstance(path, str) and path.strip():
            key_file = path.strip()
            key, why, kind = _read_key(key_file)
            off.append(why)
            for_key = why if kind == "key" else ""
        else:
            off.append("key_file 이 비었다. 키가 없는 서버면 칸을 지운다")
    off = [x for x in off if x]
    why_off = ". ".join(off)
    off_kind = "" if not off else "key" if off == [for_key] else "conf"
    return Place(name, url, models or (), context, {k: float(v) for k, v in price.items()}, extra, efforts or (),
                 "" if why_off else key, why_off, each, off_kind, key_file)


def places():
    """적은 차례대로. 꺼진 곳도 싣는다."""
    d = sitecfg.section("apirun").get("places")
    return tuple(_place(str(k), v) for k, v in d.items()) if isinstance(d, dict) else ()


def model_names():
    """쓸 수 있는 곳의 `<곳>/<모델>`."""
    return tuple(f"{p.name}/{m}" for p in places() if not p.why_off for m in p.models)


def resolve(model_name):
    """`<곳>/<모델>` → (Place, 모델). 모델 이름에도 `/` 가 들 수 있어 첫 `/` 에서만 가른다."""
    name, _, model = str(model_name or "").partition("/")
    for p in places():
        if p.name != name:
            continue
        if p.why_off:
            raise ConfError(off(p))
        if model in p.models:
            return p, model
        raise ConfError(f"API 서버 「{name}」 에 모델 「{model}」 이 없다 — {', '.join(p.models)}")
    raise ConfError(f"모르는 모델이다 — {model_name!r}. `[plugins.apirun.places.<이름>]` 에 적은 것만 쓴다")


def off(place):
    """꺼진 곳이면 그 까닭, 켜진 곳이면 빈 글."""
    return f"API 서버 「{place.name}」 이 꺼져 있다 — {place.why_off}" if place.why_off else ""


def short_only(place):
    """이 곳이 짧은 호출만 맡는 까닭, 세션도 맡으면 빈 글. 맥락을 안 적은 곳(0)은 맡는다."""
    if not 0 < place.context < SESSION_MIN:
        return ""
    return f"API 서버 「{place.name}」 의 맥락이 {place.context:,}토큰이라 짧은 호출만 맡는다. 세션은 {SESSION_MIN:,}토큰부터다"


def for_session(model_name):
    """세션이 쓸 곳과 모델(`resolve`). 짧은 호출만 맡는 곳이면 `ConfError`."""
    place, model = resolve(model_name)
    if why := short_only(place):
        raise ConfError(why)
    return place, model


def opencode_bin():
    """지금 쓰는 판의 실행 파일. 링크를 푼 경로라 뜬 세션은 판이 바뀌어도 뜬 판으로 끝까지 간다."""
    path = os.path.realpath(root("opencode", "current", "opencode"))
    if os.path.isfile(path) and os.access(path, os.X_OK):
        return path
    raise ConfError(f"OpenCode 가 없다. 이 명령으로 받는다 — {INSTALLER} install")
