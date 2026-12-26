"""설치의 마지막 줄 아홉이 시안 판단표·포털 도움말과 같은 글자인지(이슈 #20573).

정본은 시안 판단표 5절의 표다(`specs/2026-12-20-team-install-20569-mockups/install/decisions.md`). 앞의 셋(웹훅, 도착, systemd)은
`bin/install` 의 글이고 새 여섯은 `installjoin.LINES` 에 있다. 포털의 접힘 제목은 `실패: ` 를 뺀 앞부분이고, 포털의 성공 예시 줄은
`팀에 이어졌다` 줄과 같은 글자다. 「포털에서 명령을 새로 받는다」는 화면의 규칙이 이 글자에 걸려 있어 두 줄에만 있어야 한다."""
import os
import re
import types

import pytest

import installjoin
from server import portal  # noqa: F401  # 먼저 실어야 이 파일만 돌려도 서로 부르는 `install_portal` 이 다 실린다
from server import install_portal

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TABLE = os.path.join(WD, "specs", "2026-12-20-team-install-20569-mockups", "install", "decisions.md")
NEW_CMD = "포털에서 명령을 새로 받는다"
FAIL = "실패: "
# 표의 자리 글자 → LINES 의 자리 이름
HOLES = {"<주소>": "{url}", "<까닭>": "{why}", "<고칠 것>": "{fix}", "<아이디>": "{login}", "<번호>": "{release}"}
# 새 여섯의 표 차례 — 앞 셋은 bin/install 의 글이다
NEW_ORDER = ("unreachable", "token_full", "code_invalid", "no_token", "not_joined", "joined")
# 표를 옮긴 사본 — 발행본에는 `specs/` 가 없어 거기서도 견줄 수 있게 여기 둔다. 원본과 같은지는 작업 레포에서 첫 시험이 잰다
ROWS = (
    ("웹훅을 비웠다", "실패: 웹훅을 받지 못했다 — …"),
    ("시험 알림이 안 왔다고 답했다", "실패: 도착하지 않았다고 답했다 — …"),
    ("systemd 가 없다", "실패: systemd 사용자 서비스를 쓸 수 없다(…)"),
    ("서버에 안 닿는다", "실패: 팀 서버에 닿지 못했다 — <주소>(<까닭>)"),
    ("토큰 10개", "실패: 연결 토큰이 10개다 — 포털의 내 연결 토큰에서 하나를 폐기하고 같은 명령을 다시 친다"),
    ("코드가 안 통한다", "실패: 코드가 낡았거나 이미 썼다 — 포털에서 명령을 새로 받는다: <주소>/install"),
    ("토큰도 코드도 없다", "실패: 저장된 연결 토큰이 없다 — 포털에서 명령을 새로 받는다: <주소>/install"),
    ("합류만 실패", "실패: 깔렸지만 팀에 이어지지 않았다 — <고칠 것>"),
    ("성공", "팀에 이어졌다 — <아이디>, r<번호>"),
)


def _read(*parts):
    with open(os.path.join(WD, *parts), encoding="utf-8") as f:
        return f.read()


def spec_rows():
    """시안 5절 「터미널 마지막 줄」 표의 (때, 마지막 줄) 쌍 — 마지막 줄은 둘째 칸의 첫 백틱 글이다."""
    with open(TABLE, encoding="utf-8") as f:
        text = f.read()
    start = text.index("### 터미널 마지막 줄")
    section = text[start:text.index("\n### ", start + 1)]
    rows = []
    for line in section.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) != 3 or cells[0] in ("때",) or set(cells[0]) <= set("-"):
            continue
        m = re.search(r"`([^`]+)`", cells[1])
        assert m, f"마지막 줄 칸에 백틱 글이 없다: {line}"
        rows.append((cells[0], m.group(1)))
    return rows


def as_template(line):
    """표의 줄을 LINES 의 꼴로 — 자리 글자를 바꾼다."""
    for hole, name in HOLES.items():
        line = line.replace(hole, name)
    return line


def title_of(line):
    """포털 접힘 제목 — `실패: ` 를 뺀 앞부분을 ` — ` 나 `(` 앞에서 자른다."""
    assert line.startswith(FAIL)
    return line[len(FAIL):].split(" — ")[0].split("(")[0].strip()


def help_titles():
    html = install_portal.trouble(types.SimpleNamespace(st="pending"))
    return re.findall(r"<dt>(.*?)</dt>", html)


@pytest.mark.skipif(not os.path.exists(TABLE), reason="발행 트리 — specs/ 없음(사본만 대조)")
def test_rows_are_the_spec_table():
    assert tuple(spec_rows()) == ROWS


def test_table_has_the_nine_lines_in_order():
    assert len(ROWS) == 9
    assert [line.startswith(FAIL) for _, line in ROWS] == [True] * 8 + [False]


def test_new_six_lines_are_the_tables_lines():
    rows = ROWS[3:]
    assert len(rows) == len(NEW_ORDER)
    assert set(installjoin.LINES) == set(NEW_ORDER)
    for (when, line), key in zip(rows, NEW_ORDER):
        want = as_template(line)
        got = installjoin.LINES[key] if key == "joined" else FAIL + installjoin.LINES[key]
        assert got == want, f"{when}: 표 {want!r} ≠ 설치 {got!r}"


def test_old_three_lines_are_in_the_installer_text():
    text = _read("bin", "install")
    for when, line in ROWS[:3]:
        head = line[len(FAIL):].split("…")[0]          # 「웹훅을 받지 못했다 — 」·「… 쓸 수 없다(」
        assert head.strip() and head in text, f"{when}: bin/install 에 {head!r} 가 없다"


def test_every_failure_line_has_its_title_in_the_portal_help():
    titles = help_titles()
    assert titles
    missing = []
    for when, line in ROWS[:8]:
        title = title_of(line)
        if not any(f"「{title}」" in dt for dt in titles):
            missing.append(title)
    assert not missing, f"도움말 제목이 없는 줄: {missing}"


def test_titles_the_help_lists_for_install_lines_are_table_titles():
    """도움말이 설치 줄처럼 적은 제목은 표에 있어야 한다 — 표를 고치고 도움말을 두면 여기서 걸린다."""
    table = {title_of(line) for _, line in ROWS[:8]}
    quoted = [t for dt in help_titles() for t in re.findall(r"「([^」]+)」", dt)]
    # 도움말에는 설치 줄이 아닌 제목도 선다(관제소 화면의 말, git 의 말)
    other = {"fatal: unable to access", "팀 연결이 끊겼다"}
    assert set(quoted) - other <= table, set(quoted) - other - table


def test_portal_success_line_is_the_installers_joined_line():
    src = _read("server", "install_portal.py")
    m = re.search(r"<code>(팀에 이어졌다 — \{esc\(v\.sess\.login\)\}, r\{esc\(v\.release\)\})</code>", src)
    assert m, "포털의 성공 예시 줄을 못 찾았다"
    shown = m.group(1).replace("{esc(v.sess.login)}", "{login}").replace("{esc(v.release)}", "{release}")
    assert shown == installjoin.LINES["joined"]


def test_get_a_new_command_is_in_exactly_two_lines():
    lines = dict(installjoin.LINES)
    lines.update({f"fix:{k}": v for k, v in installjoin.FIX.items()})
    lines.update({f"table:{when}": line for when, line in ROWS})
    got = sorted(k for k, v in lines.items() if NEW_CMD in v)
    assert got == ["code_invalid", "no_token", "table:코드가 안 통한다", "table:토큰도 코드도 없다"], got
    # 설치 쪽 글자는 둘뿐이다 — 다른 줄에 번지면 포털 도움말의 「새 명령을 만드는 때는 하나다」가 거짓이 된다
    in_install = [k for k in lines if not k.startswith("table:") and NEW_CMD in lines[k]]
    assert in_install == ["code_invalid", "no_token"]


@pytest.mark.parametrize("name", ["bin/install", "bin/team", "installrec.py"])
def test_other_installer_files_never_say_get_a_new_command(name):
    assert NEW_CMD not in _read(*name.split("/")), f"{name} 에 「{NEW_CMD}」 가 있다 — installjoin.LINES 두 줄만 쓴다"
