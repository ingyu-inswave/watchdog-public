"""플러그인 약속 창구(이슈 #20434 판 3, API 1) — 팀원이 만든 플러그인이 기대도 되는 것의 표와 판 막이.

플러그인은 핵심 모듈을 아무거나 import 하지 않고 이 창구와 `sitecfg` 만 기댄다. 아래 표 밖은 약속이 아니라서
판을 올리지 않고 바뀔 수 있다. 표는 `tests/test_plugin_api_golden.py` 골든이 박는다.

약속(API 1)
- 등록 메서드 `PROMISED_REG` — `reg.get/post/prefix/menu/link/tick/sink/setting`. 서명은 골든이 박는다.
- 화면 조각 자리 `PROMISED_FRAGMENTS` — `dashboard.section`(`fn(now, acct_fresh)` 가 절을 돌려준다).
- import 해도 되는 모듈 `PROMISED_MODULES` — 이 모듈과 `sitecfg`.
- 이 모듈의 함수 — `Spec`(설정 항목 꼴), `setting(spec)`(저장값, 못 쓰는 값이면 공장값), `page(title, body, *, active="")`
  (관제소 셸로 감싼 화면 한 장), `section(name)`(site.toml `[plugins.<name>]` 사본), `data_dir(name)`(플러그인이 쓰는
  `~/.watchdog/plugins/<name>/` 자리 — 만들어 둔다).
- 페이지 함수 `fn(path, q, token=...)` 는 `(코드, 본문, ctype)` 셋 칸을 낸다.

판: 플러그인은 모듈 최상위에 `API = 1` 을 적는다. 줄이 없으면 옛날처럼 싣고, 있는데 `ACCEPTED` 밖이면 그 플러그인만 끈다
(`plugin_registry._check_api`). 더하기는 판을 올리지 않는다 — 빼거나 뜻을 바꿀 때만 올리고, 옛 판은 다음 판이 나온 뒤
90일 받는다.

`plugin_registry` 가 이 모듈을 import 하므로 최상위 import 는 `os`·`re`·`sitecfg`·`wdhome` 뿐이다. `defaults`·`tracker`·`ui` 는
함수 안에서 싣는다.
"""
import os
import re

import sitecfg
import wdhome

API = 1
ACCEPTED = (1,)

PROMISED_REG = ("get", "post", "prefix", "menu", "link", "tick", "sink", "setting")
PROMISED_FRAGMENTS = ("dashboard.section",)
PROMISED_MODULES = ("plugin_api", "sitecfg")

# 플러그인 이름 꼴의 정본 — `plugin_registry.NAME_RE` 가 이 값을 그대로 가리킨다
NAME_RE = re.compile(r"[a-z][a-z0-9_]*")


def __getattr__(name):
    """`Spec` 은 처음 읽힐 때 `defaults.Spec` 을 돌려준다 — `defaults` 가 무거워 최상위에서 싣지 않는다."""
    if name == "Spec":
        import defaults
        return defaults.Spec
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def api_problem(value):
    """받는 판이면 빈 글, 아니면 까닭 한 줄. `True` 도 정수로 보이지만 판이 아니다."""
    if type(value) is int and value in ACCEPTED:
        return ""
    return f"계약 판 {value!r} 을 받지 않는다 — 이 관제소가 받는 판: {', '.join(map(str, ACCEPTED))}"


def setting(spec):
    """설정 항목의 지금 값. 설정 표에 실린 항목이면 `defaults.get`, 아니면 `setting` 표의 저장 글을 `spec` 으로 재서
    못 쓰는 글이거나 행이 없으면 `spec.default` 다."""
    import defaults
    import tracker
    conn = tracker.connect()
    try:
        try:
            defaults.spec(spec.key)
        except KeyError:
            return defaults.coerce_spec(spec, tracker.setting_get(conn, spec.key, None))
        return defaults.get(conn, spec.key)
    finally:
        conn.close()


def page(title, body, *, active=""):
    """관제소 셸(머리·메뉴·글꼴)로 감싼 화면 한 장."""
    import ui
    return ui.page(title, body, active=active)


def section(name):
    """site.toml `[plugins.<name>]` 의 사본. 없으면 `{}`."""
    return sitecfg.section(name)


def data_dir(name):
    """플러그인이 파일을 둘 자리 `<WATCHDOG_HOME>/plugins/<name>` — 없으면 만든다. 이름은 플러그인 이름 꼴만 받는다."""
    if not (isinstance(name, str) and NAME_RE.fullmatch(name)):
        raise ValueError(f"플러그인 이름은 [a-z][a-z0-9_]* 꼴이어야 한다: {name!r}")
    p = wdhome.path("plugins", name)
    os.makedirs(p, exist_ok=True)
    return p
