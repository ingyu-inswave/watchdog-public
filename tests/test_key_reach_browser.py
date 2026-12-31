"""키보드 길 그물 — 진짜 브라우저로 재는 쪽(이슈 #20799). 정본 `docs/dev-standards.md` 1절 첫 줄.

데스크톱 폭(1280)에서 화면 모집단(`tests/test_phone_top.py` — 메뉴 전부와 메뉴에 없는 화면 `ui.PHONE_EXTRA`)을 시험 콘솔로 열고
`tests/live/key-reach.mjs` 로 마우스로 누를 것마다 키로 닿는 길을 가른다. 화면 겉면은 길이 없거나 Tab 으로만 닿으면 빨강이다(`;` 표지나
목록의 j·k 로 못 짚으면 수십 번 Tab 해야 한다). 단추를 키로 눌러 새로 선 층은 길이 없는 것, Esc 로 안 닫히는 메뉴·대화 상자·시트,
닫은 뒤 초점이 사라지는 것이 빨강이다. 글로 잡는 쪽은 `tests/test_key_reach.py`(짧은 점검)이고, 이 시험은 main 전체 시험에서 돈다.

Playwright 는 EdgeSquare 의 설치본을 쓰고, 없으면 시험 보내는 PC 의 설치본(`~/.local/share/watchdog-pc/node`)을 쓴다 — 전체 시험이 그
PC 로 가도 건너뛰지 않는다. 시험 콘솔의 자료는 빈 트래커에 심은 몇 줄뿐이라 자료가 있어야 서는 것(간트 막대 등)은 여기서 안 잰다."""
import json
import os
import re
import shutil
import subprocess

import pytest

import desk
import ui
from test_codeview import repo  # noqa: F401 — `live` 가 쓰는 저장소 fixture
from test_decpanel_js import PW as _PW
from test_phone_top import HOME, _population, live  # noqa: F401 — 시험 콘솔과 화면 모집단

_PC_PW = os.path.join(HOME, ".local/share/watchdog-pc/node/node_modules/playwright")
PW = _PW if os.path.isdir(_PW) else _PC_PW
JS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "live", "key-reach.mjs")
pytestmark = pytest.mark.skipif(not (os.path.isdir(PW) and shutil.which("node") and os.path.isfile(JS)),
                                reason="Playwright·node 없음, 또는 tests/live/ 없는 발행 트리")
PARTS = 4                                                # 화면을 나눠 xdist 워커가 함께 돌게 한다

# 도구가 내는 자리 이름(`sig`)의 끝 → 까닭. 자료에 따라 안 서는 자리가 있어 「더는 안 걸린다」는 재지 않는다.
EXEMPT = {
    "div.sc-err.meta": "보내기 안내 줄 — 누름을 모아 듣기만 한다. 다시 걸기 단추가 서면 그것이 닿는다",
    "a.dren": "지금 메뉴 줄의 이름 바꾸기 연필 — 초점이 서면 드러난다. 키로는 설정의 내 메뉴 화면에서도 한다",
    ".sk-bd": "스카이라인의 건물(안의 조각까지) — 키로는 위 단계 칸에서 Enter 로 같은 이슈가 든 목록을 연다",
    "span.hnd": "간트 막대 끝 끌기 — 키로는 그 행의 일수 칸이다",
    "span.drag-h": "순서 끌기 — 키로는 그 행 메뉴의 「위로·아래로」다",
    "span.drag-h.wf-pin-h": "고정한 행의 차례 끌기 — 키로는 행에서 Alt+↑ ↓ 다(`web/pinsort.js`)",
    "span.mm-hdl": "내 메뉴 순서 끌기 — 키로는 그 행 「옮기기」 메뉴다",
    "div.imap-band": "전체 지도의 되감기 띠 끌기 — 키로는 그 안의 날짜 칸에서 ← → 다(셈한 지도가 있어야 선다)",
}
# 키 층(`web/keys.js`)을 싣지 않는 화면 → 까닭. 여기서는 Tab 으로 닿으면 된다.
NO_KEY_LAYER = {
    "/docs/console/console-guide-1-start.html": "읽는 글 한 장이라 화면 껍데기 없이 선다 — 링크는 읽는 차례로 Tab 이고 맨 앞 둘이 문서 허브와 관제소다",
    "/issues/1/report/1": "결과 리포트 한 장이다 — 세션이 지은 HTML 이라 화면 껍데기가 없고, 맨 앞이 관제소 이슈로 가는 링크다",
}


def _run(base, tmp_path, addrs, **more):
    f = tmp_path / "spec.json"
    f.write_text(json.dumps({"base": base, "addrs": addrs, "par": 3, **more}, ensure_ascii=False), encoding="utf-8")
    p = subprocess.run(["node", JS, str(f)], capture_output=True, text=True, timeout=900,
                       env={**os.environ, "HOME": HOME, "PLAYWRIGHT_MODULE": PW})
    assert p.returncode == 0, p.stderr[-3000:]
    return json.loads(p.stdout.strip().splitlines()[-1])


def _exempt(sig):
    """예외인가 — 자리 이름의 끝, 또는 점으로 시작하는 열쇠면 감싼 것까지 본다."""
    return sig.split(" > ")[-1] in EXEMPT or any(k[0] == "." and re.search(re.escape(k) + r"\b", sig) for k in EXEMPT)


def _bad(addr, r):
    """한 화면의 빨강 줄들."""
    out = []
    for i in r["items"]:
        if i["how"] in (("",) if addr in NO_KEY_LAYER else ("", "tab")) and not _exempt(i["sig"]):
            out.append(f"{addr} {i['sig']} {i['name']!r} — " + (f"Tab {i['tab']}번째로만 닿는다" if i["how"] else "닿는 키가 없다"))
    if r["more"]:
        out.append(f"{addr}: 눌러 볼 단추가 {r['more']}개 남았다 — 부를 때 `max` 를 늘려라")
    for ly in r["layers"]:
        if ly.get("err"):
            out.append(f"{addr} 「{ly['name']}」: 재다가 멈췄다 — {ly['err']}")
        at = f"{addr} 「{ly['name']}」을 눌러 선 것"
        out += [f"{at}: {i['sig']} {i['name']!r} — 닿는 키가 없다" for i in ly["items"]
                if not i["how"] and not _exempt(i["sig"])]
        out += [f"{at}: Esc 로 안 닫힌다"] * bool(ly.get("trap")) + [f"{at}: 닫은 뒤 초점이 사라진다"] * bool(ly.get("lost"))
    return out


@pytest.mark.parametrize("part", range(PARTS))
def test_every_screen_is_usable_by_keyboard(live, tmp_path, part):  # noqa: F811
    addrs = _population()[part::PARTS]
    got = _run(live.base, tmp_path, addrs, layers=True)
    assert sorted(got) == sorted(addrs)
    broken = {a: r.get("err") or r.get("code") for a, r in got.items() if r.get("err") or r.get("code") != 200}
    assert not broken, broken
    thin = {a: len(r["items"]) for a, r in got.items() if len(r["items"]) < 2}
    assert not thin, f"누를 것을 거의 못 셌다 — 그물이 비었다: {thin}"
    bad = [x for a, r in got.items() for x in _bad(a, r)]
    assert not bad, ("키보드로 못 쓰는 자리다(docs/dev-standards.md 1절). 정말 마우스만 되면 이 파일의 EXEMPT 에 "
                     "까닭과 함께 적어라:\n" + "\n".join(bad))


def test_a_planted_mouse_only_button_is_red(live, tmp_path):  # noqa: F811
    """일부러 심은 나쁜 단추가 잡히고, 나란히 심은 진짜 단추는 안 잡힌다."""
    plant = '<div class="zz-bad" style="cursor:pointer;width:90px;height:30px">나쁜 단추</div><button class="zz-ok">좋은 단추</button>'
    got = _run(live.base, tmp_path, ["/decisions"], plant=plant)["/decisions"]
    names = [x for x in _bad("/decisions", got) if "zz-" in x]
    assert len(names) == 1 and "zz-bad" in names[0] and "닿는 키가 없다" in names[0], names


@pytest.fixture
def shell(live):  # noqa: F811
    """같은 시험 콘솔을 데스크톱의 기본 꼴(탭 셸)로 — 루트 conftest 가 끈 것을 켠다(그쪽이 끝에 되돌린다)."""
    ui.set_desk_window("tabs")
    desk.PLAIN = False
    return live


def test_the_shell_itself_is_usable_by_keyboard(shell, tmp_path):
    """셸의 레일·탭 줄·표시줄·조수 단추 — 앞 칸에서 누른 `;` 가 셸의 것까지 짚는다."""
    got = _run(shell.base, tmp_path, ["/issues"], layers=True, wait=3000)["/issues"]
    assert any("desk" in i["sig"] for i in got["items"]), "셸이 안 섰다"
    bad = _bad("/issues(셸)", got)
    assert not bad, "셸에서 키보드로 못 쓰는 자리다:\n" + "\n".join(bad)


def test_key_paths_that_replace_the_mouse_work(shell, tmp_path):
    """끌던 것을 키로 — 간트 마감과 트리 폭. 셸의 `;` 표지는 탭을 바꾸거나 앞 칸을 닫거나 초점이 떠나면 남지 않는다."""
    js = os.path.join(os.path.dirname(JS), "key-paths.mjs")
    p = subprocess.run(["node", js, shell.base], capture_output=True, text=True, timeout=300,
                       env={**os.environ, "HOME": HOME, "PLAYWRIGHT_MODULE": PW})
    assert p.returncode == 0, p.stderr[-3000:]
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert got["due"]["esc"] == [] and len(got["due"]["enter"]) == 1 and "field=due&date=" in got["due"]["enter"][0], got["due"]
    assert got["tree"]["right"] == got["tree"]["w0"] + 32 and got["tree"]["end"] == 640 and got["tree"]["enter"] == got["tree"]["w0"], got["tree"]
    assert got["hints"]["shown"] > 10, got["hints"]
    assert {k: v for k, v in got["hints"].items() if k != "shown"} == {"tab": 0, "f6": 0, "close": 0}, got["hints"]
