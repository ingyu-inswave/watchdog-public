"""팀 설정 표(이슈 #2294 판 B 3.9) — 서버가 읽거나 모든 콘솔이 똑같이 따르는 키만 둔다(`defaults.Spec` 꼴을 줄였다).

콘솔 설정 표(`defaults.SPECS`)의 키는 세션을 띄우는 PC 가 제 콘솔에서 읽는 값이라 서버로 오지 않는다. 서버의 팀
설정은 아래 여섯뿐이고, 더 필요하면 `KEYS` 에 한 줄을 더한다 — 포털 `/settings` 화면과 `GET /api/v1/settings` 가 이 표를
그대로 따른다.

| 키 | 값 | 누가 읽나 |
|---|---|---|
| `team.label` | 글, 기본 「팀」 | 포털 머리와 콘솔의 「팀」 표시 |
| `team.version_lag` | 정수 0~20, 기본 2 | 판 비교의 허용 폭 L(판 D) |
| `team.console_keeper` | 사람 아이디, 기본 빈 글(정하지 않음) | 콘솔의 「화면 보내기」(`screensend.keeper`, 이슈 #20110) |
| `relay.enabled` | 참거짓, 기본 거짓 | 「도메인으로 열기」 전체 스위치(판 F) |
| `usage.visibility` | 고르기(`senders`·`admins`·`totals`), 기본 `senders` | 팀 사용량 합계를 누가 보나(이슈 #20436 판 4, `server/usage_srv.py`) |
| `install.release` | 정수 0~100000, 기본 0(서버와 같은 판) | 팀원에게 먼저 열 판 — `GET /me` 의 `install`·설치 코드 답·포털 `/install`(이슈 #20572, `server/install_srv.py`) |

값은 `setting` 표에 글로 둔다 — 정수는 십진 글, 참거짓은 `1`·`0`. 저장된 값이 꼴 밖이면(손으로 고친 DB 등) 읽기는
기본값이다. 쓰기(`put`)는 부르는 쪽의 `tx()` 안에서 값 검사 → `setting` 쓰기 → 일지 `setting` `upsert` 한 행이다.
같은 값이면 아무것도 쓰지 않는다.

`person` 값은 쓸 때 켜진 사람인지 재고 사람 목록의 꼴로 둔다. 정한 뒤 그 사람을 끄거나 지워도 값은 고치지 않는다(사람 하나를
바꾸는 쓰기는 일지 한 행이다) — 콘솔이 자기 사람 사본과 대조해 켜진 사람이 아니면 없는 것으로 본다."""
import dataclasses

import people
import tracker


@dataclasses.dataclass(frozen=True)
class Key:
    key: str
    kind: str              # "str" · "int" · "bool" · "person"(켜진 사람의 아이디 — 글이다) · "choice"(`options` 가운데 하나)
    default: object
    label: str
    help: str
    lo: int = 0
    hi: int = 0
    max_len: int = 0
    allow_empty: bool = False     # 글을 비워 둘 수 있나 — 비움이 「정하지 않음」인 키만
    options: tuple = ()           # choice 꼴의 (값, 라벨) — 처음 것이 화면 첫 줄


KEYS = (
    Key("team.label", "str", "팀", "팀 이름표",
        "포털 머리와 콘솔의 「팀」 표시에 쓰는 이름이다.", max_len=40),
    Key("team.version_lag", "int", 2, "콘솔 판 허용 폭",
        "서버보다 호환 번호가 이만큼 낮은 콘솔까지 받는다(0~20). 넘으면 그 콘솔은 갱신 안내를 받는다.", lo=0, hi=20),
    Key("team.console_keeper", "person", "", "관제소 담당자",
        "팀원이 「화면 보내기」로 보낸 관제소 개선 요청을 맡는 사람이다. 켜진 사람 가운데 고르고, 비워 두면 팀원의 창에 담당자가 서지 않는다.",
        max_len=39, allow_empty=True),
    Key("relay.enabled", "bool", False, "도메인으로 열기",
        "팀원이 자기 콘솔을 팀 서버의 도메인 주소로 여는 기능을 팀 전체에서 켜고 끈다."),
    Key("usage.visibility", "choice", "senders", "팀 사용량 보기",
        "팀원이 보낸 토큰 사용량 합계를 누가 보나. 「보낸 사람끼리」는 자기 합계를 보내는 사람만, 「관리자만」은 팀 서버 관리자만, "
        "「합계만」은 보낸 사람이 사람 이름 없는 합계만 본다.",
        options=(("senders", "보낸 사람끼리"), ("admins", "관리자만"), ("totals", "합계만"))),
    Key("install.release", "int", 0, "팀원에게 먼저 열 판",
        "팀원이 새로 설치하거나 업데이트할 때 받을 발행 번호다. 0 은 서버가 도는 판과 같다. 서버보다 낮은 번호는 효과가 없다. "
        "공개 저장소에 없는 번호를 적으면 팀원의 설치와 업데이트가 멈춘다.", lo=0, hi=100000),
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
    if s.kind == "choice":
        values = [v for v, _ in s.options]
        if text not in values:
            raise ValueError(f"{s.label}은(는) {'·'.join(label for _, label in s.options)} 가운데 하나다")
        return text
    if s.kind in ("str", "person"):
        text = " ".join(text.split())
        if not text and not s.allow_empty:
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


def _live_login(conn, s, login):
    """`person` 값 → 사람 목록에 적힌 꼴의 아이디. 켜진 사람이 아니면 ValueError. 빈 글은 그대로다."""
    if not login:
        return ""
    row = people.by_login(conn, login)
    if row is None or row["disabled"]:
        raise ValueError(f"{s.label}은(는) 켜진 사람 가운데 고른다 — 받은 값 {login}")
    return row["github_login"]


def put(conn, key, raw, journal):
    """`tx()` 안에서 부른다 — 값을 검사하고(ValueError) 바뀌었으면 쓰고 일지 한 행. 바뀌었으면 True."""
    value = parse(key, raw)
    if spec(key).kind == "person":
        value = _live_login(conn, spec(key), value)
    if _stored(conn, key) == value:
        return False
    tracker.setting_set(conn, key, value)
    journal.add("setting", "upsert", key, fields=["value"], data={"key": key, "value": value})
    return True
