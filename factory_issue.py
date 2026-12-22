"""담은 공장값을 올리는 이슈 글(이슈 #20509) — 새 이슈 창의 채운 갈래(`newissue.factory_preset`)가 이 글을 연다.

글 모양의 본보기는 `specs/2026-12-21-20509-factory-values-mockups/issue-sample.md` 다(제목만 셋까지 적는 것으로 바뀌었다).
이슈 본문은 공개될 수 있는 글이라 무엇을 받든 잠긴 칸(비밀값 포함)과 없는 칸은 싣지 않는다(`_usable`)."""
import defaults
import factory_basket
import plugin_registry
import teamset_notes

TITLE_HEAD = "공장값 바꾸기"
TITLE_ITEMS = 3          # 제목에 적는 항목 수 — 넘으면 「외 N건」
VALUE_MAX = 24           # 제목의 값 글자 수 — 넘으면 자르고 `…`

_INTRO = ("관제소 담당자가 자기 관제소에서 써 본 값을 모든 관제소의 공장값으로 올린다.\n"
          "공장값은 사람이 고르지 않았을 때 쓰는 값이고 코드에 있다. 발행에 실려 공개 설치까지 간다.")
_STEP_ASK = "코드의 값이 「지금 공장값」과 다르면 그 줄은 고치지 말고 이 이슈에 적어 묻는다."
_STEP_ONLY = "표의 값만 바꾼다. 다른 칸과 저장된 설정은 건드리지 않는다."
_STEP_SPEC = ("설정 칸: default 가 상수를 가리키면 그 상수를 쓰는 곳을 먼저 찾는다. 보기 글의 「(기본)」, 도움말과 문서의 "
              "「공장값은 …」을 함께 고친다.")
_STEP_ISSUE = " issue.* 는 tracker.create 의 기본값도 같이 바꾼다(tests/test_defaults.py 가 견준다)."
_STEP_NAME = ("메뉴와 묶음 이름: git grep -n 「옛 이름」 의 줄마다 고칠지 남길지 정한다. 화면 제목, docs, GLOSSARY.md, "
              "tests/test_menu_golden.py 를 고치고, 골든 둘은 시험 파일 머리의 *_GOLDEN_WRITE=1 로 다시 뜬다. 하단 탭 짧은 이름"
              "(tab=)이 있으면 새 이름에 맞나 본다.")
_DONE = "- 저장값이 없는 관제소가 새 값으로 뜬다. 직접 고른 관제소의 값은 그대로다."
_TEST_SPEC = "python3 -m pytest tests/test_defaults.py tests/test_teamset_notes.py -q"
_TEST_NAME = ("python3 -m pytest tests/test_menu_golden.py tests/test_my_menu_golden.py "
              "tests/test_personal_menu_golden.py -q")


def ro(word):
    """「로」·「으로」 — 마지막 글자의 받침이 없거나 ㄹ 이면 「로」."""
    ch = next((c for c in reversed(word) if c.isalnum()), "")
    if "가" <= ch <= "힣":
        n = (ord(ch) - 0xAC00) % 28
        return "으로" if n and n != 8 else "로"
    return "으로" if ch.lower() in tuple("036mnr") else "로"


def _usable(items):
    """글에 실어도 되는 항목 — 잠긴 칸(비밀값 포함)과 없는 칸·화면은 뺀다."""
    return [i for i in items
            if not factory_basket.locked_why(i["kind"], i["key"])
            and factory_basket.factory_of(i["kind"], i["key"]) is not None]


def _flat(text):
    """한 줄로 — 줄바꿈이 제목이나 표를 깨지 않게."""
    return " ".join(str(text).splitlines())


def _target(kind, key):
    """제목의 대상 이름 — 설정 칸은 라벨, 이름은 공장 이름."""
    if kind == "spec":
        return defaults.spec(key).label
    head = "메뉴 이름" if kind == "name" else "묶음 이름"
    return f"{head} 「{factory_basket.factory_of(kind, key)}」"


def _phrase(item):
    target = _target(item["kind"], item["key"])
    value = _flat(factory_basket.shown(item["kind"], item["key"], item["new"]))
    if len(value) > VALUE_MAX:
        value = value[:VALUE_MAX] + "…"
    return f"{target}{teamset_notes._josa(target, '을', '를')} 「{value}」{ro(value)}"


def title(items):
    """이슈 제목 — 담긴 차례로 셋까지, 넘으면 「외 N건」. 실을 것이 없으면 빈 글."""
    rows = _usable(items)
    if not rows:
        return ""
    head = f"{TITLE_HEAD} — " + ", ".join(_phrase(i) for i in rows[:TITLE_ITEMS])
    more = len(rows) - TITLE_ITEMS
    return head + (f" 외 {more}건" if more > 0 else "")


def place(kind, key):
    """코드에서 고칠 곳."""
    if kind == "spec":
        owner = plugin_registry.SETTING_OWNER.get(key)
        return f"plugins/{owner[0]}/ 의 Spec default" if owner else "defaults.py SPECS 의 default"
    if kind == "group":
        return "ui.py NAV 의 이름"
    owner = plugin_registry.MENU_OWNER.get(key)
    if owner:
        return f"plugins/{owner[0]}/plugin.py 의 reg.menu"
    import ui
    if any(path == key for rows in ui.DRAWER_EXTRA.values() for path, _label, _ic in rows):
        return "ui.py DRAWER_EXTRA 의 이름"
    return "ui.py SUBNAV 의 이름"


def literal(kind, key, raw):
    """표에 적는 값 — 설정 칸은 코드에 적을 글자와 사람이 읽는 값, 이름은 글 그대로."""
    if kind != "spec":
        return str(raw)
    body = str(raw) if defaults.spec(key).kind == "int" else f'"{raw}"'
    return f"{body} ({factory_basket.shown(kind, key, raw)})"


def _cell(text):
    """표 한 칸 — 한 줄로, `|` 는 `\\|`."""
    return _flat(text).replace("|", "\\|")


def _row(item):
    kind, key = item["kind"], item["key"]
    name = factory_basket.cell_name(kind, key) if kind == "spec" else "메뉴 이름" if kind == "name" else "묶음 이름"
    cells = (name, key, place(kind, key), literal(kind, key, factory_basket.factory_of(kind, key)),
             literal(kind, key, item["new"]))
    return "| " + " | ".join(_cell(c) for c in cells) + " |"


def text(conn, items):
    """이슈 글 전체 — 첫 줄이 제목이다. 실을 것이 없으면 빈 글."""
    rows = _usable(items)
    if not rows:
        return ""
    spec = any(i["kind"] == "spec" for i in rows)
    name = any(i["kind"] != "spec" for i in rows)
    steps, tests = [_STEP_ASK, _STEP_ONLY], []
    if spec:
        issue = any(i["kind"] == "spec" and i["key"].startswith("issue.") for i in rows)
        steps.append(_STEP_SPEC + (_STEP_ISSUE if issue else ""))
        tests.append(_TEST_SPEC)
    if name:
        steps.append(_STEP_NAME)
        tests.append(_TEST_NAME)
    return "\n".join(
        [title(rows), _INTRO, "", "## 바꿀 값", "| 칸 | 열쇠 | 고칠 곳 | 지금 공장값 | 새 공장값 |", "|---|---|---|---|---|"]
        + [_row(i) for i in rows]
        + ["", "## 하는 법"]
        + [f"{n}. {s}" for n, s in enumerate(steps, 1)]
        + ["", "## 다 된 모습", _DONE]
        + [f"- {t} 가 초록이다." for t in tests])
