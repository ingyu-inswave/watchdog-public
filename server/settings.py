"""팀 설정 표(이슈 #2294 판 B 3.9) — 서버가 스스로 읽는 키만 둔다(`defaults.Spec` 꼴을 줄였다).

콘솔 설정 표(`defaults.SPECS`)의 키는 세션을 띄우는 PC 가 제 콘솔에서 읽는 값이라 서버로 오지 않는다. 서버의 팀
설정은 아래 셋뿐이고, 더 필요하면 `KEYS` 에 한 줄을 더한다 — 포털 `/settings` 화면과 `GET /api/v1/settings` 가 이 표를
그대로 따른다.

| 키 | 값 | 누가 읽나 |
|---|---|---|
| `team.label` | 글, 기본 「팀」 | 포털 머리와 콘솔의 「팀」 표시 |
| `team.version_lag` | 정수 0~20, 기본 2 | 판 비교의 허용 폭 L(판 D) |
| `relay.enabled` | 참거짓, 기본 거짓 | 사외 길 전체 스위치(판 F) |

값은 `setting` 표에 글로 둔다 — 정수는 십진 글, 참거짓은 `1`·`0`. 저장된 값이 꼴 밖이면(손으로 고친 DB 등) 읽기는
기본값이다. 쓰기(`put`)는 부르는 쪽의 `tx()` 안에서 값 검사 → `setting` 쓰기 → 일지 `setting` `upsert` 한 행이다.
같은 값이면 아무것도 쓰지 않는다."""
import dataclasses

import tracker


@dataclasses.dataclass(frozen=True)
class Key:
    key: str
    kind: str              # "str" · "int" · "bool"
    default: object
    label: str
    help: str
    lo: int = 0
    hi: int = 0
    max_len: int = 0


KEYS = (
    Key("team.label", "str", "팀", "팀 이름표",
        "포털 머리와 콘솔의 「팀」 표시에 쓰는 이름이다.", max_len=40),
    Key("team.version_lag", "int", 2, "콘솔 판 허용 폭",
        "서버보다 호환 번호가 이만큼 낮은 콘솔까지 받는다(0~20). 넘으면 그 콘솔은 갱신 안내를 받는다.", lo=0, hi=20),
    Key("relay.enabled", "bool", False, "사외 길",
        "사외에서 사람 콘솔로 닿는 길 전체를 켜고 끈다."),
)
BY_KEY = {k.key: k for k in KEYS}


def spec(key):
    s = BY_KEY.get(key)
    if s is None:
        raise KeyError(f"팀 설정 키가 아니다: {key!r}")
    return s


def parse(key, raw):
    """폼·API 에서 온 값 → 저장할 글. 꼴 밖이면 ValueError(사람에게 보일 한 줄)."""
    s = spec(key)
    if isinstance(raw, bool):
        raw = "1" if raw else "0"
    text = str(raw if raw is not None else "").strip()
    if s.kind == "str":
        text = " ".join(text.split())
        if not text:
            raise ValueError(f"{s.label}이(가) 비었다")
        if s.max_len and len(text) > s.max_len:
            raise ValueError(f"{s.label}은(는) {s.max_len}자까지다")
        return text
    if s.kind == "int":
        if not (text.isdecimal() or (text.startswith("-") and text[1:].isdecimal())):
            raise ValueError(f"{s.label}은(는) 정수다 — {s.lo}~{s.hi}")
        v = int(text)
        if not s.lo <= v <= s.hi:
            raise ValueError(f"{s.label}은(는) {s.lo}~{s.hi} 사이의 정수다 — 받은 값 {v}")
        return str(v)
    if text.lower() in ("1", "true", "on", "yes"):
        return "1"
    if text.lower() in ("0", "false", "off", "no", ""):
        return "0"
    raise ValueError(f"{s.label}은(는) 켬·끔 가운데 하나다")


def _stored(conn, key):
    r = conn.execute("SELECT value FROM setting WHERE key=?", (key,)).fetchone()
    return r["value"] if r is not None else None


def text(conn, key):
    """저장된 글(꼴 밖이거나 없으면 기본값의 글)."""
    s = spec(key)
    raw = _stored(conn, key)
    if raw is not None:
        try:
            return parse(key, raw)
        except ValueError:
            pass
    return _default_text(s)


def _default_text(s):
    if s.kind == "bool":
        return "1" if s.default else "0"
    return str(s.default)


def get(conn, key):
    """그 키의 값(타입을 갖춘) — 정수는 int, 참거짓은 bool, 글은 str."""
    s = spec(key)
    t = text(conn, key)
    if s.kind == "int":
        return int(t)
    if s.kind == "bool":
        return t == "1"
    return t


def rows(conn):
    """`GET /api/v1/settings` 의 목록 — 표의 키마다 `{"key", "value"}`(값은 지금 쓰이는 글, 저장이 없으면 기본값)."""
    return [{"key": s.key, "value": text(conn, s.key)} for s in KEYS]


def put(conn, key, raw, journal):
    """`tx()` 안에서 부른다 — 값을 검사하고(ValueError) 바뀌었으면 쓰고 일지 한 행. 바뀌었으면 True."""
    value = parse(key, raw)
    if _stored(conn, key) == value:
        return False
    tracker.setting_set(conn, key, value)
    journal.add("setting", "upsert", key, fields=["value"], data={"key": key, "value": value})
    return True
