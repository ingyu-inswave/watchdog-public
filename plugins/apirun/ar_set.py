"""설정 `api.*`(이슈 #20731, 설계서 5.10) — 칸의 정의, 어느 프로세스에서나 같은 값을 읽는 길, 모델을 안 고른 세션이 뜰 모델.

값은 `value(키)` 로 읽는다. 콘솔은 플러그인을 실을 때, 구동기를 싣는 프로세스(배치, 머지 워커, CLI)는 구동기와 함께 칸이 들어온다
(`plugin_registry.load_drivers`). 감독과 그 안의 중계는 여기서 처음 읽을 때 싣는다. 값은 부를 때마다 DB 에서 읽으므로 바꾼 값이 다음 세션이나 다음
확인부터 듣는다. 못 읽으면(잠긴 DB) 표준에러 한 줄을 남기고 이 프로세스가 마지막에 읽은 값, 그것도 없으면 공장값이다. 모델을 안 고른 세션은 그때 안
뜬다(`ar_driver.models`) — 고른 서버를 모르는 채 다른 서버로 보내지 않는다.
"""
import contextlib

import ar_conf
import defaults
import driver

GROUP, TITLE = "api", "API 모델"
BUSY_SEC = 1            # 잠긴 DB 를 기다리는 초. 구동기의 읽기 시한(2초) 안이어야 한다
_LAST = {}               # 이 프로세스가 마지막에 읽은 값들
UNREAD = "API 모델 설정을 못 읽었다. 잠시 뒤 다시 한다"
AGAIN = "설정 화면의 「API 모델」 카드에서 다시 고른다"


def _place_options():
    return tuple((p.name, p.name + (" (지금 못 쓴다)" if p.why_off else "")) for p in ar_conf.places())


def _model_options():
    """켜진 곳들의 모델. 곳이 여럿이면 어느 곳의 것인지 함께 적는다."""
    on, at = [p for p in ar_conf.places() if not p.why_off], {}
    for p in on:
        for m in p.models:
            at.setdefault(m, []).append(p.name)
    return tuple((m, f"{m} — {', '.join(names)}" if len(on) > 1 else m) for m, names in at.items())


def _helper_options():
    """세션이 쓸 수 있는 `<곳>/<모델>` — 다른 곳의 것도 고를 수 있어 곳까지 적는다."""
    return tuple((v, v) for p in ar_conf.places() if not (p.why_off or ar_conf.short_only(p)) for v in (f"{p.name}/{m}" for m in p.models))


def _effort_options():
    """켜진 곳들이 받는다고 적은 단계."""
    have = {e for p in ar_conf.places() if not p.why_off for v in (p.efforts, *p.model_efforts.values()) for e in v}
    return tuple((e, e) for e in driver.effort_names() if e in have)


SPECS = (
    defaults.Spec("api.place", GROUP, "기본 서버",
                  "모델을 안 고른 API 세션과 짧은 호출이 가는 API 서버. 서버는 사이트 설정에 적은 것이다",
                  "select", (("", "쓸 수 있는 첫 서버"),), "", _place_options, pick=defaults.MADE_PICK),
    defaults.Spec("api.model", GROUP, "기본 모델",
                  "모델을 안 고른 API 세션과 짧은 호출이 쓰는 모델. 기본 서버에 없는 모델이면 그런 세션은 안 뜬다",
                  "select", (("", "그 서버의 첫 모델"),), "", _model_options, pick=defaults.MADE_PICK),
    defaults.Spec("api.helper_model", GROUP, "하위 일꾼 모델",
                  "API 세션이 띄우는 하위 일꾼과, 모델을 안 정한 side-run 의 API 일꾼이 쓰는 모델. 다른 서버의 것도 된다. 지금 못 쓰면 안 고른 것처럼 돈다. 답 초안에는 쓰지 않는다",
                  "select", (("", "세션과 같음"),), "", _helper_options, pick=defaults.MADE_PICK),
    defaults.Spec("api.helper_effort", GROUP, "하위 일꾼 effort",
                  "하위 일꾼 모델을 세션과 다른 것으로 골랐을 때 그 일꾼의 effort. 그 모델이 안 받는 단계는 아래로 낮춘다. 고를 단계는 사이트 설정에 적은 서버의 efforts 에서 온다",
                  "select", (("", "세션과 같음"),), "", _effort_options, pick=defaults.MADE_PICK),
    defaults.Spec("api.slots", GROUP, "동시 세션 수",
                  "살아 있는 API 세션의 상한. 쉬는 세션도 내려갈 때까지 세고, 세션이 시킨 일꾼도 센다",
                  "int", tuple((n, f"{n}개") for n in (1, 2, 4, 8, 16, 32, 64)), 4, range(1, 65)),
    defaults.Spec("api.idle_min", GROUP, "쉬는 세션을 내리는 때",
                  "턴 없이 이만큼 지나면 세션의 서버를 내린다. 글을 보내면 이어서 다시 뜬다",
                  "int", tuple((n, f"{n}분") for n in (5, 10, 20, 30, 60, 120)), 10, range(1, 121)),
    defaults.Spec("api.daily_usd", GROUP, "하루 금액",
                  "오늘 API 모델에 이만큼 쓰면 새 세션과 짧은 호출을 막는다. 도는 세션은 지금 턴까지 한다. 0은 돈을 쓰지 않는다는 뜻이라 "
                  "단가를 0으로 적은 서버만 부른다",
                  "int", tuple((n, f"{n}달러") for n in (0, 1, 2, 5, 10, 20, 50)), 1, range(0, 51)),
    defaults.Spec("api.follow_days", GROUP, "OpenCode 옛 판 알림",
                  "OpenCode 가 가장 새 판을 이 날수보다 오래 따라가지 못하거나 새 판을 묻지 못하면 한 번 알린다. 밤의 배치 「OpenCode 새 판 받기」가 본다",
                  "int", tuple((n, f"{n}일") for n in (1, 3, 7, 14, 30)), 7, range(1, 91)),
    defaults.Spec("api.box_days", GROUP, "끝난 상자를 두는 날",
                  "API 세션이 끝나고 이만큼 지나면 그 상자를 치운다. 치운 세션에는 이어 말할 수 없고 대화 기록은 남는다. 가져오지 못한 브랜치나 "
                  "커밋하지 않은 것이 있는 상자는 둔다",
                  "int", tuple((n, f"{n}일") for n in (1, 2, 3, 7)), 1, range(1, 8)),
    defaults.Spec("api.box_gb", GROUP, "끝난 상자를 모두 더한 상한",
                  "끝난 상자를 모두 더한 크기가 이것을 넘으면 날이 덜 됐어도 오래전에 끝난 것부터 치운다. 끝난 지 6시간이 안 된 것은 둔다",
                  "int", tuple((n, f"{n}GB") for n in (5, 10, 20, 50, 100)), 20, range(1, 101)),
)
KEYS = tuple(s.key for s in SPECS)


def _load():
    """콘솔 밖 프로세스에서 칸을 싣는다. 이미 실렸으면 아무것도 하지 않는다."""
    if KEYS[0] in defaults._BY_KEY:
        return
    import plugin_registry
    plugin_registry.load_headless(("settings",), only={"apirun"})
    if KEYS[0] not in defaults._BY_KEY:
        raise LookupError(plugin_registry.HEADLESS_FAILED.get(("apirun", "settings")) or "켠 플러그인 목록에 apirun 이 없다")


def values(more=None):
    """칸들의 값 `{키: 값}`. 못 읽으면 None 이고 표준에러에 한 줄 남긴다(같은 까닭은 프로세스마다 한 번). `more(conn)` 는 같은 연결로 함께 읽을 것이고, 그것이
    져도 못 읽은 것이다."""
    global _LAST
    import tracker
    try:
        _load()
        with contextlib.closing(tracker.connect_ro(busy=BUSY_SEC)) as conn:
            got = defaults.load(conn, GROUP)
            if more:
                more(conn)
        _LAST = got
        return dict(got)
    except Exception as e:  # noqa: BLE001 — 잠긴 DB, 못 실은 플러그인
        driver.say(f"[apirun] 설정 api.* 를 못 읽었다 — {type(e).__name__}: {e}")
        return None


def factory():
    return {s.key: s.default for s in SPECS}


def last():
    """이 프로세스가 마지막에 읽은 값들, 읽은 적이 없으면 공장값."""
    return {**factory(), **_LAST}


def value(key):
    """설정 하나의 지금 값. 못 읽으면 마지막에 읽은 값이나 공장값이다(`last`)."""
    return (values() or last())[key]


def helper():
    """지금 「하위 일꾼 모델」 → `(<곳>/<모델>, 까닭)`. 안 골랐으면 둘 다 빈 글이고, 골랐는데 지금 못 쓰면 앞이 빈 글이다."""
    import ar_day           # 둘 다 이 모듈을 거쳐 설정을 읽는다
    import ar_rest
    name = value("api.helper_model")
    if not name:
        return "", ""
    try:
        place = ar_conf.for_session(name)[0]
        why = ar_rest.why(place.name) or ar_day.shut(place)
    except ar_conf.ConfError as e:
        why = str(e)
    return ("", f"하위 일꾼 모델 「{name}」 을 지금 못 쓴다 — {why}") if why else (name, "")


def choose(places, place, model, short=False):
    """기본 서버 `place` 와 기본 모델 `model`(빈 글이면 안 골랐다)로 정한 `(<곳>/<모델>, 까닭)` — 하나는 빈 글이다. 고른 것을 못 쓰면 다른 것을
    고르지 않고 까닭을 낸다. `short` 는 짧은 호출의 것이라 맥락이 작은 곳도 쓴다."""
    def why_not(p):
        return ar_conf.off(p) or ("" if short else ar_conf.short_only(p))
    at = [p for p in places if p.name == place] if place else list(places)
    if place and not at:
        return "", f"기본 서버로 고른 「{place}」 이 사이트 설정에 없다. {AGAIN}"
    if place and (why := why_not(at[0])):
        return "", f"기본 서버를 쓸 수 없다. {why}"
    have = [p for p in at if not model or model in p.models]
    if model and not have:
        return "", f"기본 모델로 고른 「{model}」 이 {f'API 서버 「{place}」 에' if place else '적어 둔 API 서버 어디에도'} 없다. {AGAIN}"
    for p in have:
        if not why_not(p):
            return f"{p.name}/{model or p.models[0]}", ""
    return "", "쓸 수 있는 곳이 없다 — " + (" / ".join(f"{p.name}: {p.why_off or ar_conf.short_only(p)}" for p in have)
                                  or "[plugins.apirun.places.<이름>] 을 적는다")
