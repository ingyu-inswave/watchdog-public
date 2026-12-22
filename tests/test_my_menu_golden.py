"""고른 상태 골든(이슈 #1647 설계 7절 3) — 시험이 `menu.mine` 을 심은 개인 모드 출력을 고정해, 판 3(고치기 화면)이
판 2 의 메뉴(레일·드로어·하단 탭·서브탭·`/keys`·화면 카드·팔레트·앱 바로가기)를 흔들지 않게 한다.

심는 값은 제안 여섯과 꺼진 플러그인 화면 하나다: `SEED`. 여섯째 `/infra/claude`(Claude 계정)는 개인 플러그인이 메뉴에
넣는 화면이라 시험 자식 프로세스엔 없다 — 바깥 경로 가짜 플러그인 `zz_acct` 가 같은 자리·글자로 세운다(계획 「설계와
코드 어긋남」 1). `/db` 는 프로젝트 플러그인 `edgesquare` 화면이고 관제소 레인에서 꺼져 있어 어느 입구에도 서지 않는다.

짜임은 `test_fold_menu.py` 와 같다(자식 프로세스, 자산 해시 정규화). 대상은 개인 골든 목록에
`page /settings/menu chrome=on` 하나를 더한 것이다. `namesrc.screen_items()` 는 넣지 않는다 — 판 3 이 「내 메뉴」 항목을
더하는 자리다. 메뉴를 **일부러** 바꾸는 판만 다시 뜬다:

    MY_MENU_GOLDEN_WRITE=1 python3 -m pytest tests/test_my_menu_golden.py -q -p no:cacheprovider
"""
import json
import os
import pathlib
import subprocess
import sys

import pytest

from test_personal_menu_golden import _console_lane_plugins

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GOLDEN = pathlib.Path(WD) / "tests" / "fixtures" / "my_menu_golden.json"
_CODE_LINK = '[[links]]\nid = "code"\nlabel = "code-server"\nurl = "/o"\nhotkey = "k"\n'
_ACCT = ('def register(reg):\n'
         '    reg.menu("/infra", "/infra/claude", "Claude 계정", "person", after="/batch", hotkey="q")\n')

# 맨 앞은 옛 「지금」(`/`) 자리였다 — 메뉴에서 빠져(#20145 판 2) 읽을 때 버리므로 「문서」로 바꿨다.
SEED = ["/docs", "/issues", "/decisions", "/infra", "/merge", "/infra/claude", "/db"]

_CODE = r'''
import json, re, sys
import console, hotkeys, keys_page, mymenu, palette, tracker, ui, config

SEED = json.loads(sys.argv[1])
c = tracker.connect()
try:
    tracker.setting_set(c, mymenu.KEY, json.dumps(SEED))
finally:
    c.close()
assert mymenu.warm()
assert ui.folded() and [p for p, *_ in ui._mine_first()] == SEED[:6], ui._mine_first()

ASSET = re.compile(r"/assets/([A-Za-z0-9_-]+)\.[0-9a-f]{12}\.([a-z]+)")
BOOT = re.compile(r'data-fresh-boot="[0-9a-f]+"')   # 기동마다 새 id(changes.BOOT, 이슈 #20004)
HOST = re.compile(r'data-app-host="[^"]+"')         # 이름표의 PC 이름은 기계마다 다르다(이슈 #20594 판 2)


def norm(s):
    return HOST.sub('data-app-host="HOST"', BOOT.sub('data-fresh-boot="BOOT"', ASSET.sub(r"/assets/\1.\2", s)))


out = {}
paths = sorted(ui.GROUP) + ["/search", "", "/nope/not-in-menu"]
for p in paths:
    for chrome in (True, False):
        key = f"page {p or '(empty)'} chrome={'on' if chrome else 'off'}"
        out[key] = norm(ui.page("제목", "<p>본문</p>", active=p, chrome=chrome))
out["page /settings/menu chrome=on"] = norm(ui.page("제목", "<p>본문</p>", active="/settings/menu"))
out["page brand title /"] = norm(ui.page(ui.BRAND, "<p>본문</p>", active="/"))
out["manifest base=''"] = json.dumps(ui.manifest(""), ensure_ascii=False, sort_keys=True)
out["manifest base=/wd"] = json.dumps(ui.manifest("/wd"), ensure_ascii=False, sort_keys=True)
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
print("@@GOLDEN@@" + json.dumps(out, ensure_ascii=False))
'''


def render(tmp):
    """내 메뉴를 심은 개인 모드 자식 프로세스가 그린 골든 대상 {이름: 정규화한 글}."""
    site = tmp / "site.toml"
    site.write_text(_CODE_LINK, encoding="utf-8")
    acct = tmp / "ext" / "zz_acct"
    acct.mkdir(parents=True)
    (acct / "plugin.py").write_text(_ACCT, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("WATCHDOG_", "PYTEST_"))}
    env.update(HOME=str(tmp), WATCHDOG_SITE=str(site), WATCHDOG_PLUGIN_PATH=str(tmp / "ext"),
               WATCHDOG_PLUGINS=",".join(_console_lane_plugins() + ["zz_acct"]),
               WATCHDOG_TRACKER_DB=str(tmp / "t.db"))
    p = subprocess.run([sys.executable, "-c", _CODE, json.dumps(SEED)], cwd=WD, env=env,
                       capture_output=True, text=True, timeout=180)
    assert p.returncode == 0, p.stderr[-3000:]
    line = [ln for ln in p.stdout.splitlines() if ln.startswith("@@GOLDEN@@")][-1]
    return json.loads(line[len("@@GOLDEN@@"):])


@pytest.fixture(scope="module")
def now(tmp_path_factory):
    got = render(tmp_path_factory.mktemp("my-menu-golden"))
    if os.environ.get("MY_MENU_GOLDEN_WRITE") == "1":
        GOLDEN.write_text(json.dumps(got, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return got


def test_my_menu_golden_keys_are_the_same(now):
    want = json.loads(GOLDEN.read_text(encoding="utf-8"))
    assert sorted(now) == sorted(want)


def test_my_menu_is_byte_identical_after_hash_normalisation(now):
    want = json.loads(GOLDEN.read_text(encoding="utf-8"))
    bad = [k for k in sorted(want) if now.get(k) != want[k]]
    assert not bad, f"고른 상태 출력이 바뀌었다: {bad[:8]}"


def test_chrome_pages_carry_mine_marker_and_team_assets(now):
    """크롬 켬 페이지는 `mine` 표식으로 서고 팀 자산 셋(`web/team.css`·`team_boot.js`·`team_menu.js` — 자산 이름은
    `team`·`teamboot`·`teammenu`)을 싣는다(설계 6.1)."""
    pages = {k: v for k, v in now.items() if k.startswith("page ") and not k.endswith("chrome=off")}
    assert pages
    for k, v in pages.items():
        assert v.startswith('<!doctype html><html lang="ko" class="mine" data-theme='), k
        for asset in ("/assets/team.css", "/assets/teamboot.js", "/assets/teammenu.js"):
            assert asset in v, (k, asset)


def test_disabled_plugin_screen_and_team_marker_never_appear(now):
    """꺼진 플러그인 화면 `/db` 는 어느 입구에도 링크로 서지 않고, 팀 표식이 섞이지 않는다(설계 7절 3·6.9)."""
    for k, v in now.items():
        assert 'href="/db"' not in v and '"/db"' not in v, k
        assert 'class="team"' not in v, k
