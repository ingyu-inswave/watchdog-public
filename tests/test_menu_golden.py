"""메뉴 골든(이슈 #929) — DB 조회를 플러그인으로 옮겨도 서브탭과 단축키 공장값이 한 칸도 안 바뀐다.

값은 옮기기 전 ui.py 그대로다(2026-10-06). 콘솔을 import 하면 켜진 플러그인이 메뉴를 등록한다.
일부러 메뉴를 바꾸면 여기 값도 같이 고친다.

**관제소 몫만 잰다**(4단계 판 A, 결정 1083.12). 값은 관제소 레인의 꼴 — 일반 팀 플러그인만 켜고 바깥
경로가 없는 콘솔이다. 그 꼴을 이 프로세스의 플러그인 상태와 무관하게 세우려고 자식 프로세스에서 잰다
(켤 목록·바깥 경로·사이트 설정을 이 테스트가 정한다). 프로젝트 플러그인의 메뉴 행(`/db`)은 그 플러그인
테스트가, 개인 플러그인의 행(`/infra/claude`)은 개인 쪽 테스트가 잰다.
"""
import json
import os
import re
import subprocess
import sys

import pytest

from pubgate import PROJECT_PLUGINS

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SUBNAV = {
    # 「지금」 묶음은 이슈로 합쳤다(#20145 판 2 판단 21) — 맡길 거리는 이슈 묶음 끝(플러그인 칸 뒤)이다.
    # 대화(`/talk`)는 「이슈」 바로 뒤다(#20544 판단 2) — 기술지원(`/field`)이 그 뒤다(#20243 판단 5). 둘 다 공장 글자는 없다.
    # 팀원 요청(`/asks`)은 결정 바로 뒤다(#20494 판 2, 내 요청은 #20558 로 걷음) — 공장 글자는 없다.
    '/issues': (('/issues', '이슈', 'sync'), ('/talk', '대화', 'chat_bubble'), ('/field', '기술지원', 'support_agent'), ('/plan', '일정', 'schedule'), ('/decisions', '결정', 'call_split'), ('/asks', '팀원 요청', 'forum'), ('/merge', '머지 큐', 'account_tree'), ('/code', '코드', 'difference'), ('/live', '관전', 'remove_red_eye'), ('/dbbench', 'DB', 'database'), ('/delegate', '맡길 거리', 'outbox')),
    # 아이디어(`/thoughts`, 이슈 #20744)는 회의록 바로 뒤다 — 낱글자 바로가기는 두지 않는다.
    '/docs': (('/meetings', '회의록', 'mic'), ('/thoughts', '아이디어', 'lightbulb'), ('/docs', '문서', 'description')),
    '/inbox': (('/inbox', '인박스', 'inbox'), ('/notifications', '알림', 'notifications'), ('/assist', '비서', 'support_agent'), ('/todos', '할 일', 'assignment')),
    '/infra': (('/infra', '현황', 'monitoring'), ('/dashboard', '대시보드', 'data_saver_off'), ('/batch', '배치', 'play_circle'), ('/retention', '보관 현황', 'data_usage'), ('/repos', '저장소', 'source'), ('/gitbench', 'Git', 'commit'), ('/rules', '규칙', 'rule'), ('/update', '업데이트', 'update'), ('/settings', '설정', 'build'), ('/keys', '단축키', 'keyboard')),
}

# 「지금」(`/`)의 `h` 는 놓은 글자다(`ui.HOTKEY_RETIRED`, #20145 판 2 판단 22).
HOTKEY_DEFAULTS = {'/app/rec': '', '/delegate': '2', '/issues': 'i', '/plan': 'p', '/field': '', '/talk': '', '/decisions': 'u', '/asks': '', '/secretary': '9', '/merge': 'm', '/code': 'v', '/live': 'w', '/dbbench': 'e', '/sessions': '.', '/meetings': 't', '/thoughts': '', '/docs': 'd', '/inbox': 'n', '/notifications': 'l', '/todos': '3', '/assist': 's', '/infra': 'f', '/batch': 'b', '/retention': '4', '/dashboard': '5', '/repos': '6', '/rules': '', '/update': '', '/gitbench': 'x', '/show': '0', '/settings': ',', '/keys': 'y'}
# code-server 바로가기는 사용자 site.toml `[[links]]` 줄이다(이슈 #1051) — 자식의 사이트 설정에 그 줄을 둔다.
# 세션은 서브탭 칸이 없다(이슈 #2417 판단 3·28) — 이 꼬리 세 줄이 「도구 모두」의 「조수」(이슈 #20111 판 3)·「세션」·「보여 주는 화면」(이슈 #20059)으로 선다.
# 「폰 녹음」(이슈 #20594 판 4)은 「기록」 묶음의 드로어 전용 칸이다 — 이은 폰이 있을 때만 서지만 경로·묶음·글자 표에는 늘 있다.
DRAWER_EXTRA = {'/issues': (('/secretary', '조수', 'room_service'), ('/sessions', '세션', 'hourglass_top'), ('/show', '보여 주는 화면', 'image')),
                '/docs': (('/app/rec', '폰 녹음', 'graphic_eq'),)}
EXT_HOTKEY_DEFAULTS = {'ext:code': 'k'}
# 글자 없이 서는 바로가기 칸 — 웹 푸시 플러그인의 `/webpush` 바로가기(이슈 #2406 W2, `reg.link`). `/keys` 에 미배정 칸으로 선다.
EXT_UNASSIGNED = {'ext:webpush': ''}
_CODE_LINK = '[[links]]\nid = "code"\nlabel = "code-server"\nurl = "/o"\nhotkey = "k"\n'

_CODE = (
    "import json, console, hotkeys, mymenu, ui\n"
    "print(json.dumps({'subnav': {g: [list(i) for i in items] for g, items in ui.SUBNAV.items()},"
    " 'nav': [p for p, _l, _i in ui.NAV], 'groups': [l for _p, l, _i in ui.NAV], 'screens': ui.factory_names(),"
    " 'normed': [mymenu.norm_group(l, l) for _p, l, _i in ui.NAV], 'group': ui.GROUP, 'hotkeys': ui.HOTKEY_DEFAULTS,"
    " 'ext': ui.EXT_HOTKEY_DEFAULTS, 'factory': hotkeys.factory()}))\n")


def _console_lane_plugins():
    root = os.path.join(WD, "plugins")
    return [n for n in sorted(os.listdir(root))
            if os.path.isfile(os.path.join(root, n, "plugin.py")) and n not in PROJECT_PLUGINS
            and not os.path.exists(os.path.join(root, n, "OFF_BY_DEFAULT"))]   # 기본 꺼짐의 메뉴는 그 플러그인 시험이 잰다(이슈 #20686)


@pytest.fixture(scope="module")
def menus(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("menu-golden")
    site = tmp / "site.toml"
    site.write_text(_CODE_LINK, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("WATCHDOG_", "PYTEST_"))}
    env.update(HOME=str(tmp), WATCHDOG_SITE=str(site), WATCHDOG_PLUGIN_PATH="",
               WATCHDOG_PLUGINS=",".join(_console_lane_plugins()),
               WATCHDOG_TRACKER_DB=str(tmp / "t.db"))
    p = subprocess.run([sys.executable, "-c", _CODE], cwd=WD, env=env,
                       capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr[-2000:]
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_subnav_is_unchanged(menus):
    assert {g: tuple(tuple(i) for i in items) for g, items in menus["subnav"].items()} == SUBNAV


def test_hotkey_defaults_are_unchanged(menus):
    assert menus["hotkeys"] == HOTKEY_DEFAULTS
    assert menus["ext"] == EXT_HOTKEY_DEFAULTS
    # 글자 칸(`factory`)은 지금 서는 화면이다 — 이은 폰이 없는 콘솔에는 「폰 녹음」이 안 선다(이슈 #20594)
    assert menus["factory"] == {**{p: v for p, v in HOTKEY_DEFAULTS.items() if p != "/app/rec"}, **EXT_HOTKEY_DEFAULTS, **EXT_UNASSIGNED}


def test_group_is_nav_plus_subnav(menus):
    want = {p: p for p in menus["nav"]}
    for table in (SUBNAV, DRAWER_EXTRA):
        want.update({p: g for g, items in table.items() for p, _l, _i in items})
    want["/projects"] = "/issues"      # 메뉴 칸 없는 화면의 켜짐 묶음(이슈 #2348 판 2)
    want["/customers"] = "/issues"     # 고객 하나의 화면(이슈 #20796)
    want["/usage"] = "/infra"          # 토큰 사용량(이슈 #20436)
    assert menus["group"] == want


def _avoided_groups():
    """용어집이 피하라고 적은 묶음 이름 — `_Avoid_` 줄에서 「<이름> 묶음」 꼴인 항목의 이름."""
    out = set()
    with open(os.path.join(WD, "GLOSSARY.md"), encoding="utf-8") as f:
        for line in f:
            if line.startswith("_Avoid_:"):
                body = re.sub(r"\([^)]*\)", "", line.split(":", 1)[1])
                out |= {m.group(1) for w in body.split(",") if (m := re.fullmatch(r"(\S+) 묶음", w.strip()))}
    return out


def _group_faults(names, normed, screens, avoided):
    """공장 묶음 이름이 어긴 규칙 `[(이름, 까닭)]` — 내가 지은 이름에 거는 규칙(`mymenu.group_clashes`)을 공장 이름에도 건다."""
    low = [n.casefold() for n in names]
    taken = {s.casefold() for s in screens}
    out = [(n, "화면 이름과 같다") for n in names if n.casefold() in taken]
    out += [(n, "다른 묶음과 같다") for n in names if low.count(n.casefold()) > 1]
    out += [(n, "묶음 이름 꼴이 아니다") for n, v in zip(names, normed, strict=True) if n != v]
    return out + [(n, "용어집이 피하는 말이다") for n in names if n in avoided]


def test_factory_group_names_keep_the_group_name_rules(menus):
    """공장 묶음 이름도 화면 이름과 다르고, 묶음끼리 다르고, 용어집이 피하는 말이 아니다(이슈 #20513).
    저장 검사는 공장 이름을 보지 않으니(`mymenu.group_clashes`) 여기서만 잡힌다."""
    faults = _group_faults(menus["groups"], menus["normed"], menus["screens"].values(), _avoided_groups())
    assert not faults, "공장 묶음 이름(ui.NAV)이 규칙을 어긴다: " + ", ".join(f"「{n}」 {why}" for n, why in faults)


def test_group_name_rules_catch_the_old_names(menus):
    """위 규칙이 옛 공장 이름 둘과 겹친 묶음을 실제로 잡는다 — 용어집 줄의 꼴이 바뀌어 아무것도 못 읽으면 여기서 진다."""
    old = ["작업", "기록", "인박스", "시스템", "기록"]
    assert _group_faults(old, old, menus["screens"].values(), _avoided_groups()) == [
        ("인박스", "화면 이름과 같다"), ("기록", "다른 묶음과 같다"), ("기록", "다른 묶음과 같다"),
        ("작업", "용어집이 피하는 말이다")]
