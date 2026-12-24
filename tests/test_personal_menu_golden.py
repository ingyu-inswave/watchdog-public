"""개인 모드 화면 틀 골든(이슈 #1350, 스펙 #1346 5.2 측정 1) — 팀 모드 메뉴를 고쳐도 개인 모드가 서버에서 내는
메뉴·화면 틀은 자산 주소의 해시를 빼면 글자 하나까지 같다.

골든은 팀 메뉴 판의 **첫 커밋**에서, `ui.py`·`web/`·`assets/` 를 고치기 전 코드로 떴다. 대상은 스펙 5.2 측정 1 의
목록 그대로다: 같은 본문으로 그린 `ui.page()`(메뉴 경로마다, `""`, 메뉴 밖 경로 하나, 크롬 켬·끔),
`ui.manifest(base)`, `hotkeys.screens()`·`hotkeys.slots()`, `palette.items()` 의 `screens`,
`console.screen_tiles()`, `/keys` 본문. 서버 HTML 은 창 폭과 무관해 골든에 폭이 없다 — 폭과 손짓은 라이브 하네스
(`tests/live/phone-sheet.mjs`·`keys.mjs`·`layout.mjs`)가 잰다.

자산은 내용주소라(`ui._register_asset`) 공유 파일을 한 글자만 고쳐도 개인 HTML 의 자산 주소가 바뀐다. 그래서 비교 전에
`/assets/<이름>.<12자>.<확장자>` 를 `/assets/<이름>.<확장자>` 로 바꾼다(스펙 5.2 (나)).

플러그인 상태는 `test_menu_golden.py` 처럼 자식 프로세스에서 이 시험이 정한다(관제소 레인 플러그인 + 사이트 설정의
code-server 바로가기). 개인 모드 메뉴를 **일부러** 바꾸는 판(1213 판 4)은 골든을 다시 뜬다:

    PERSONAL_MENU_GOLDEN_WRITE=1 python3 -m pytest tests/test_personal_menu_golden.py -q -p no:cacheprovider
"""
import json
import os
import pathlib
import subprocess
import sys

import pytest

from pubgate import PROJECT_PLUGINS

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GOLDEN = pathlib.Path(WD) / "tests" / "fixtures" / "personal_menu_golden.json"
_CODE_LINK = '[[links]]\nid = "code"\nlabel = "code-server"\nurl = "/o"\nhotkey = "k"\n'

_CODE = r'''
import json, re
import console, hotkeys, keys_page, palette, tracker, ui, config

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


def _console_lane_plugins():
    root = os.path.join(WD, "plugins")
    return [n for n in sorted(os.listdir(root))
            if os.path.isfile(os.path.join(root, n, "plugin.py")) and n not in PROJECT_PLUGINS
            and not os.path.exists(os.path.join(root, n, "OFF_BY_DEFAULT"))]   # 기본 꺼짐의 메뉴는 그 플러그인 시험이 잰다(이슈 #20686)


def render(tmp):
    """개인 모드 자식 프로세스가 그린 골든 대상 {이름: 정규화한 글}."""
    site = tmp / "site.toml"
    site.write_text(_CODE_LINK, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("WATCHDOG_", "PYTEST_"))}
    env.update(HOME=str(tmp), WATCHDOG_SITE=str(site), WATCHDOG_PLUGIN_PATH="",
               WATCHDOG_PLUGINS=",".join(_console_lane_plugins()),
               WATCHDOG_TRACKER_DB=str(tmp / "t.db"))
    p = subprocess.run([sys.executable, "-c", _CODE], cwd=WD, env=env,
                       capture_output=True, text=True, timeout=180)
    assert p.returncode == 0, p.stderr[-3000:]
    line = [ln for ln in p.stdout.splitlines() if ln.startswith("@@GOLDEN@@")][-1]
    return json.loads(line[len("@@GOLDEN@@"):])


@pytest.fixture(scope="module")
def now(tmp_path_factory):
    got = render(tmp_path_factory.mktemp("personal-menu-golden"))
    if os.environ.get("PERSONAL_MENU_GOLDEN_WRITE") == "1":
        GOLDEN.write_text(json.dumps(got, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return got


def test_golden_keys_are_the_same(now):
    want = json.loads(GOLDEN.read_text(encoding="utf-8"))
    assert sorted(now) == sorted(want)


def test_personal_menu_is_byte_identical_after_hash_normalisation(now):
    want = json.loads(GOLDEN.read_text(encoding="utf-8"))
    bad = [k for k in sorted(want) if now.get(k) != want[k]]
    assert not bad, f"개인 모드 출력이 바뀌었다: {bad[:8]}"


def test_personal_html_has_no_team_marker_or_count(now):
    """개인 모드 HTML 에 팀 표식·개수 자리·숨은 글이 없다(스펙 2절 반목표, 5.2)."""
    for k, v in now.items():
        assert 'class="team"' not in v, k
        assert "내 몫" not in v, k
        assert "도구 모두" not in v, k
