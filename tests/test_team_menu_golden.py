"""팀 모드 화면 틀 골든(이슈 #1647 설계 7절 2) — 개인 「내 메뉴」 판이 공유 파일(`ui.py`·`web/`)을 고쳐도 팀 모드가
서버에서 내는 메뉴·화면 틀은 자산 주소의 해시를 빼면 글자 하나까지 같다.

골든은 판 2 의 **첫 커밋**에서 `ui.py`·`web/`·`assets/` 를 고치기 전 코드로 떴다. 대상은 개인 골든
(`test_personal_menu_golden.py`)과 같은 목록의 팀 판이다: `ui.page()`(`sorted(ui.GROUP)` 경로마다, `/search`, `""`, 메뉴 밖 경로
하나, 크롬 켬·끔), `ui.manifest(base, True)`, `hotkeys.screens()`·`hotkeys.slots()`, `palette.items()` 의 `screens`,
`console.screen_tiles()`, `/keys` 본문, `namesrc.screen_items()`. 플러그인은 팀 허용 목록(`plugin_registry.TEAM_PLUGINS`) 가운데 관제소 발행 트리에 드는 것(프로젝트 플러그인
`pubgate.PROJECT_PLUGINS` 를 뺀 것 — 형제 골든의 `_console_lane_plugins` 와 같은 자리)과 사이트 설정의 code-server 바로가기다.
프로젝트 플러그인은 발행 트리에 없어(`bin/publish`) 싣고 뜨면 원본과 발행 트리에서 결과가 갈린다(이슈 #2288). 요청한 사람이 없어 팀 개수와 아이디 줄은 빈 값으로 뜬다 — 그 몫은 `test_team_menu.py` 가 잰다.

다시 뜨는 것은 판 2 첫 커밋 한 번뿐이다. 그 뒤로 이 고정 파일을 다시 뜨면 「원래 무엇이었나」가 사라진다. 예외는 이슈 #2288 —
프로젝트 플러그인을 빼고 뜨도록 바꾸며 한 번 다시 떴다. 그 직전 코드가 옛 골든(플러그인 실음)과 글자 하나까지 같았고, 차이는
그 플러그인이 더한 메뉴 한 칸(`/db`)뿐이다.
#2345 — 키 표 하나(판단 18)로 `/keys` 고정 키 차례가 바뀜. 다시 뜬 차이는 `/keys` 본문의 고정 키 표뿐이다.
#2345 — 레일 바닥 「이 화면 단축키」 줄(판단 20). 다시 뜬 차이는 드로어가 서는 쪽마다 `</aside>` 앞 `a.drfoot` 한 줄뿐이다.
#2345 — `/keys` 본문(판단 19·41·42·49). 다시 뜬 차이는 `/keys` 의 `<form>` 안과 그 뒤 화면 스크립트 한 줄뿐이다(드로어·머리 그대로).

    TEAM_MENU_GOLDEN_WRITE=1 python3 -m pytest tests/test_team_menu_golden.py -q -p no:cacheprovider
"""
import json
import os
import pathlib
import subprocess
import sys

import pytest

from pubgate import PROJECT_PLUGINS, team_plugin_names

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GOLDEN = pathlib.Path(WD) / "tests" / "fixtures" / "team_menu_golden.json"
_CODE_LINK = '[[links]]\nid = "code"\nlabel = "code-server"\nurl = "/o"\nhotkey = "k"\n'

_CODE = r'''
import json, re
import console, hotkeys, keys_page, namesrc, palette, tracker, ui, config

assert config.is_team()
ASSET = re.compile(r"/assets/([A-Za-z0-9_-]+)\.[0-9a-f]{12}\.([a-z]+)")


def norm(s):
    return ASSET.sub(r"/assets/\1.\2", s)


out = {}
paths = sorted(ui.GROUP) + ["/search", "", "/nope/not-in-menu"]
for p in paths:
    for chrome in (True, False):
        key = f"page {p or '(empty)'} chrome={'on' if chrome else 'off'}"
        out[key] = norm(ui.page("제목", "<p>본문</p>", active=p, chrome=chrome))
out["page brand title /"] = norm(ui.page(ui.BRAND, "<p>본문</p>", active="/"))
out["manifest base=''"] = json.dumps(ui.manifest("", True), ensure_ascii=False, sort_keys=True)
out["manifest base=/wd"] = json.dumps(ui.manifest("/wd", True), ensure_ascii=False, sort_keys=True)
out["hotkeys.screens"] = json.dumps(hotkeys.screens(), ensure_ascii=False)
out["hotkeys.slots"] = json.dumps(hotkeys.slots(), ensure_ascii=False)
conn = tracker.connect()
try:
    out["palette.items screens"] = json.dumps(palette.items(conn)["screens"], ensure_ascii=False)
finally:
    conn.close()
out["console.screen_tiles"] = norm(console.screen_tiles())
# 「새」·「바뀜」 표시(#2345 판단 44)는 오늘에 따라 30일만 선다 — 오늘을 그 창 밖에 박아 골든이 날짜에 흔들리지 않게 한다
out["/keys"] = norm(keys_page.render_page("TOKEN", today=__import__("datetime").date(2000, 1, 1)))
out["namesrc.screen_items"] = json.dumps([list(x) for x in namesrc.screen_items()], ensure_ascii=False, default=str)
print("@@GOLDEN@@" + json.dumps(out, ensure_ascii=False))
'''


def _team_tree_plugins():
    """팀 허용 목록 가운데 관제소 발행 트리에 드는 플러그인 — 원본과 발행 트리에서 같은 목록이다."""
    return [n for n in team_plugin_names() if n not in PROJECT_PLUGINS]


def render(tmp):
    """팀 모드 자식 프로세스가 그린 골든 대상 {이름: 정규화한 글}."""
    site = tmp / "site.toml"
    site.write_text(_CODE_LINK, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("WATCHDOG_", "PYTEST_"))}
    env.update(HOME=str(tmp), WATCHDOG_SITE=str(site), WATCHDOG_PLUGIN_PATH="",
               WATCHDOG_PLUGINS=",".join(_team_tree_plugins()),
               WATCHDOG_TRACKER_DB=str(tmp / "t.db"), WATCHDOG_MODE="team")
    p = subprocess.run([sys.executable, "-c", _CODE], cwd=WD, env=env,
                       capture_output=True, text=True, timeout=180)
    assert p.returncode == 0, p.stderr[-3000:]
    line = [ln for ln in p.stdout.splitlines() if ln.startswith("@@GOLDEN@@")][-1]
    return json.loads(line[len("@@GOLDEN@@"):])


@pytest.fixture(scope="module")
def now(tmp_path_factory):
    got = render(tmp_path_factory.mktemp("team-menu-golden"))
    if os.environ.get("TEAM_MENU_GOLDEN_WRITE") == "1":
        GOLDEN.write_text(json.dumps(got, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return got


def test_team_golden_keys_are_the_same(now):
    want = json.loads(GOLDEN.read_text(encoding="utf-8"))
    assert sorted(now) == sorted(want)


def test_team_menu_is_byte_identical_after_hash_normalisation(now):
    want = json.loads(GOLDEN.read_text(encoding="utf-8"))
    bad = [k for k in sorted(want) if now.get(k) != want[k]]
    assert not bad, f"팀 모드 출력이 바뀌었다: {bad[:8]}"


def test_team_html_keeps_team_marker_and_never_mine(now):
    """팀 화면은 팀 표식 그대로이고 개인 표식(`mine`)이 섞이지 않는다(설계 6.1·6.9)."""
    for k, v in now.items():
        if k.startswith("page "):
            assert v.startswith('<!doctype html><html lang="ko" class="team">'), k
        assert 'class="mine"' not in v and "내 메뉴" not in v, k
