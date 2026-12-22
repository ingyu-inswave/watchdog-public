"""원격 브랜치 보기 판의 마무리 그물(이슈 #1374 Task 11 — spec 4절·5.8·5.9·5.11 끝 두 줄, 8절 첫 둘).

지키는 것. ① 대응표(spec 4절, `decisions.md` 11절) 34행이 구현 뒤에도 모두 화면·스크립트에 있다(빠진 기능 0).
행마다 HTML·JS 표식 하나 이상을 재고, 빠진 행 번호와 이름을 한 번에 말한다. ② spec 5.9 아이콘 표의 이름이 모두
폰트 보유 목록 안이고, 부분집합을 다시 만들 때(`bin/regen-msr-subset`) 이름 수집(`icon_scan`)이 그 이름을 본다
— 수집이 못 보는 이름은 다음 재생성에서 폰트에서 빠져 화면에 글자 그대로 뜬다. ③ 새 모듈은 표의 이름만 쓰고,
고친 기존 모듈은 표의 이름과 이 판 앞에 쓰던 이름만 쓴다. ④ 손맛 값(spec 5.8)은 `remotebranch` 머리 한 곳이고
값이 spec 표와 같다. 저장소는 임시 bare origin 과 복제본뿐이다(결정 86).
"""
import os
import re
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import codeopen  # noqa: E402
import codepick  # noqa: E402
import codeview  # noqa: E402
import config  # noqa: E402
import fetchstate  # noqa: E402
import gitlog  # noqa: E402
import helpers  # noqa: E402
import hotkeys  # noqa: E402
import icon_scan  # noqa: E402
import remotebranch  # noqa: E402
import remoteview  # noqa: E402
import ui  # noqa: E402

pytestmark = pytest.mark.usefixtures("code_server_base")

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPEC = os.path.join(HERE, "specs", "2026-10-30-remote-branch-view-1374-design.md")
git = helpers.git
KEY = "edge"

# spec 5.9 아이콘 표(자리 순서 그대로)
SPEC_ICONS = ["refresh", "swap_horiz", "open_in_new", "undo", "inventory_2", "restore", "delete", "difference", "progress_activity",
              "check_circle", "schedule", "warning", "report_problem", "arrow_right_alt", "expand_more", "folder_open",
              "description"]
NEW_MODULES = ["remoteview.py", "fetchstate.py", "codeseen.py", "remotebranch.py",
               "web/codefind.js", "web/fetchpoll.js", "web/rvjob.js"]
# 이 판이 고친 기존 화면 모듈과 그 모듈이 이 판 앞(HEAD 4f321a25a)에 쓰던 아이콘 이름 — 시험에 박는다.
# `sync`·`account_tree` 는 코드 첫 화면 폰 판의 줄 아이콘이다(이슈 #2310 시안 C 아이콘 표)
# `cloud_download` 은 「가져오기」 단추의 뜻 사전 아이콘이다(이슈 #20278 `iconwords.py`, 옛 「지금 받기」 refresh 를 바꿨다)
BEFORE_ICONS = {"codepick.py": {"sync", "cloud_download"}, "web/codepick.js": set(),
                "codeview.py": {"description", "difference", "folder_open", "history", "manage_search", "search",
                                "visibility", "account_tree", "dictionary"}}     # dictionary: 여기서 묻기(#20628)

# `decisions.md` 11절 표 순서(spec 4절 정본) — 12행은 팀 모드와 함께 걷었다
ROWS = {
    1: "저장소 탭", 2: "워크트리 줄 → code-server", 3: "본체 표식(알약 「본체」)", 4: "「기타 (detached)」 묶음",
    5: "←→ 저장소 · ↑↓ 줄 · Enter/Space 열기", 6: "1~9 바로 열기", 7: "입력칸·대화상자·g 대기 중엔 키를 비킨다",
    8: "j/k 포커스를 선택 줄이 따라옴", 9: "마지막 탭 기억(wd.codepick.tab)", 10: "고르면 같은 탭이 code-server 로",
    11: "빈 목록 안내", 13: "/o/<슬러그> 302", 14: "드로어 code-server, g k",
    15: "/ 키 → 찾기 칸", 16: "/code 단축키 g v", 17: "저장소 카드 격자", 18: "ref 칸 + 「열기」",
    19: "빈 칸 제출 → base", 20: "워크트리 브랜치 줄 + 알약 + 「이 판 N개 · 미커밋 M개」", 21: "기준 줄 → 트리 + 「변경 보기」",
    22: "다른 브랜치 5개 펼침 + 접이(칠 때 60)", 23: "최근 연 스냅샷", 24: "브랜치 목록 실패 경고", 25: "브랜치 줄 목적지 = 변경 화면",
    26: "머리 「다른 ref」(원격은 「다른 브랜치」)", 27: "변경·트리·검색 칩(파일 화면 「변경」 켜짐)",
    28: "기준(base) 칸 + 「적용」", 29: "갈라진 뒤 목록 · 300 상한 경고", 30: "변경 줄의 diff · 이력, 「← 옛 경로」",
    31: "미커밋 카드 · 관전 화면 링크", 32: "파일 머리 「편집↗」(원격은 원격 보기 단추)", 33: "트리 이름 거르기(레일)",
    34: "레일 · 탭 띠",
}


def _rc(path, *args):
    p = subprocess.run(["git", "-C", path, *args], capture_output=True, text=True)
    return p.returncode, (p.stdout or "") + (p.stderr or "")


@pytest.fixture
def world(tmp_path, monkeypatch, site_code_link):
    """EdgeSquare 자리 — 워크트리 i13-feat(커밋 둘: 새 파일과 이름 바꿈, 미커밋 하나), detached gate, 로컬 old-x,
    팀원 브랜치 for-a. 원격 보기는 for-a 끝으로 만들어 둔다."""
    p = helpers.remote_pair(tmp_path)
    helpers.use_repo(monkeypatch, KEY, str(p.mine))
    monkeypatch.setattr(ui, "_HK", {"map": hotkeys.factory(), "on": True})
    monkeypatch.setattr(remoteview, "_spawn", lambda fn: fn())
    monkeypatch.setattr(fetchstate, "age_sec", lambda *a, **k: None)
    monkeypatch.setattr(fetchstate, "kick", lambda key: None)

    def fake_fetch_now(keys):
        out = {}
        for k in keys:
            fetchstate.fetch(k, config.merge_repo(k)["path"], _rc)
            out[k] = fetchstate.state(k)["fetch_no"]
        return out
    monkeypatch.setattr(fetchstate, "fetch_now", fake_fetch_now)
    wt = p.mine / ".worktrees" / "i13-feat"
    git(p.mine, "worktree", "add", "-q", "-b", "i13-feat", str(wt))
    (wt / "src").mkdir()
    (wt / "src" / "a.txt").write_text("a\n")
    git(wt, "add", "src/a.txt")
    git(wt, "commit", "-q", "-m", "새 파일")
    (wt / "doc").mkdir()
    git(wt, "mv", "README", "doc/README.md")
    git(wt, "commit", "-q", "-m", "이름 바꿈")
    (wt / "src" / "a.txt").write_text("a\nb\n")                                   # 미커밋 하나
    git(p.mine, "worktree", "add", "-q", "--detach", str(p.mine / ".worktrees" / "gate"))
    git(p.mine, "branch", "old-x")
    sha = helpers.mate_push(p, "for-a", {"m/x.txt": "1\n", "m/y.txt": "1\n"}, "팀원 일")
    git(p.mine, "fetch", "-q", "origin")
    remotebranch.invalidate()
    codeview._BRANCH_MAP_CACHE.clear()
    n, msg = remoteview.start_switch(KEY, "origin/for-a", "", "/o")
    assert msg == "" and remoteview.load(KEY)["last_job"]["state"] == "done", remoteview.load(KEY)["last_job"]
    codeview._BRANCH_MAP_CACHE.clear()
    remotebranch.invalidate()
    return {"p": p, "wt": wt, "mate_sha": sha}


def _get(path, q=None):
    r = codeview.handle(path, {k: (v if isinstance(v, list) else [v]) for k, v in (q or {}).items()})
    assert r.code == 200, (path, r.code, str(r.body)[:300])
    return r.body


def _markup(html):
    return re.sub(r"<(style|script)\b[^>]*>.*?</\1>", "", html, flags=re.S)


def _grp(html, gid):
    i = html.index(f'data-g="{gid}"')
    j = html.find('class="pkgrp"', i + 1)
    return html[i:j if j > 0 else len(html)]


# ── 대응표 34행(spec 4절, 8절 첫째) ─────────────────────────────────────────────

def test_correspondence_rows_present(world, monkeypatch):
    o = codepick.render()
    om = _markup(o)
    js = ui.CODEPICK_JS
    empty_o = codepick.render(repos=[])
    view_url, _c = codeopen.open_url(remoteview.slug(KEY))
    drawer = ui.drawer("/")
    codeview.get_snap(KEY, git(world["p"].mine, "rev-parse", "develop"))
    land = _markup(_get("/code"))
    other = _grp(land, "other")
    held = _grp(land, "held")
    local_chg = _markup(_get(codeview.url(KEY, "i13-feat", "changes")))
    remote_chg = _markup(_get(codeview.url(KEY, "origin/for-a", "changes")))
    mb = git(world["p"].mine, "merge-base", "origin/develop", "origin/for-a")
    remote_base = _markup(_get(codeview.url(KEY, "origin/for-a", "changes"),
                               {"from": mb, "to": world["mate_sha"], "mode": "base"}))
    remote_blob = _markup(_get(codeview.url(KEY, "origin/for-a", "blob", "m/x.txt"),
                               {"from": mb, "to": world["mate_sha"], "mode": "base"}))
    local_blob = _markup(_get(codeview.url(KEY, "i13-feat", "blob", "src/a.txt")))
    tree = _markup(_get(codeview.url(KEY, "develop", "tree"), {"t": ["README"]}))
    with monkeypatch.context() as m:
        m.setattr(codeview, "CHANGES_MAX", 1)
        capped = _markup(_get(codeview.url(KEY, "i13-feat", "changes")))

    def boom(spec):
        raise gitlog.GitError("for-each-ref 실패")
    with monkeypatch.context() as m:
        m.setattr(remotebranch, "all_refs", boom)
        failed_land = _get("/code")
    # 워크트리 셈은 첫 화면 뒤 `/code/held-counts` 가 `data-lcount` 칸에 채운다(이슈 #20060 판 4)
    lc = re.search(r'data-lcount="([^"]+)"', held)
    held_count = codeview.held_counts_json({})[1].get(lc.group(1), "") if lc else ""

    checks = {
        1: 'class="pktab"' in om and 'role="tablist"' in om,
        2: 'class="row pkrow pkwt' in om and 'data-slug="i13-feat"' in om,
        3: ">본체<" in om,
        4: ">기타 (detached)<" in om and 'data-slug="gate"' in _grp(om, "other")
           and "remote-view-edge" not in _grp(om, "other") and 'data-g="view"' in om,
        5: all(k in js for k in ("k==='ArrowLeft'", "k==='ArrowRight'", "k==='ArrowUp'", "k==='ArrowDown'",
                                 "k==='Enter'||k===' '")),
        6: "/^[1-9]$/.test(k)" in js,
        7: "input,textarea,select,[contenteditable],dialog[open]" in js and "classList.contains('hk-g')" in js,
        8: "addEventListener('focusin'" in js,
        9: "wd.codepick.tab" in js and "localStorage" in js,
        10: "location.replace" in js and "location.replace" in ui.RVJOB_JS,
        11: "열 워크트리가 없다" in empty_o,
        13: bool(view_url) and "remote-view-edge" in view_url and codeopen.url("remote-view-edge") == "/o/remote-view-edge",
        14: 'href="/o" target="_blank" rel="noopener" data-hk="k" data-ext>code-server<' in drawer,
        # /o 칸은 공용 거르기 칸이라 이름이 없고 `data-wd-find` 로 `/` 가 온다(이슈 #20007 판 3)
        15: "input[name=q],input[data-wd-find]" in ui.KEYS_JS and "data-wd-find" in om and "data-wd-find" in land,
        16: ui.HOTKEY_DEFAULTS.get("/code") == "v",
        17: '<div class="cardgrid wide" id="lgrid"' in land,
        # 「열기」 단추는 뗐다 — Enter 가 같은 일(이슈 #20007 판 3 결정 이력 6)
        18: land.count('name="ref"') == 1 and 'enterkeyhint="go"' in land and 'action="/code"' in land,
        19: codeview.landing_target("", "", "1") == (KEY, "develop"),
        20: ('data-ref="i13-feat"' in held and "워크트리 i13-feat" in held and " · 이 판 " in held_count
             and "미커밋 " in held_count),
        21: 'class="row lbase"' in land and 'href="/code/edge/develop/tree"' in land and ">변경 보기</a>" in land,
        22: 'data-ref="old-x"' in other and f'data-open="{remotebranch.OPEN_ROWS}"' in other
            and f'data-find-max="{remotebranch.FIND_OTHER_MAX}"' in other,
        23: 'data-g="snaps"' in land and ">최근 연 스냅샷<" in land,
        24: "브랜치 목록 실패" in failed_land and "data-lform" in failed_land,
        25: 'href="/code/edge/old-x/changes"' in other,
        26: ">다른 ref</a>" in local_chg and ">다른 브랜치</a>" in remote_chg,
        27: all(f">{x}</a>" in local_chg for x in ("변경", "트리", "검색")) and 'class="chip on"' in local_chg
            and re.search(r'class="card rband".*?class="chip on"[^>]*>변경</a>', remote_blob, re.S) is not None,
        28: 'class="basebar"' in local_chg and ">적용</button>" in local_chg
            and 'class="basebar"' in remote_base and 'class="basebar"' not in remote_chg.split('class="seg"')[0],
        29: "갈림점" in local_chg and "목록을 잘랐다" in capped,
        30: ">diff</a> · " in local_chg and ">이력</a>" in local_chg and "← <code>README</code>" in local_chg,
        31: "미커밋 — 워크트리 i13-feat" in local_chg and "관전 화면</a>" in local_chg,
        32: "편집↗" in local_blob and ("원격 보기 바꿔 이 파일 열기" in remote_blob or "code-server 에서 열기" in remote_blob)
            and "편집↗" not in remote_blob,
        33: 'class="treefind"' in tree,
        34: 'class="coderail"' in tree and 'class="codetabs"' in tree,
    }
    # 12행(팀 모드 선택 창 `render_team`)은 팀 모드를 걷으며 빠졌다(이슈 #2294 판 B) — 번호는 표 순서 그대로 둔다.
    assert set(checks) == set(ROWS) == set(range(1, 35)) - {12}
    missing = [f"{n}. {ROWS[n]}" for n, ok in checks.items() if not ok]
    assert not missing, "대응표에서 빠진 행: " + " / ".join(missing)


# ── 아이콘(spec 5.9, 8절 아이콘 줄) ─────────────────────────────────────────────

def test_new_icons_are_in_the_subset():
    have = icon_scan.manifest_names()
    assert [n for n in SPEC_ICONS if n not in have] == []


def test_spec_icons_are_seen_by_the_subset_scan():
    """재생성 입력(`icon_scan.scan_sources`)이 표의 이름을 모두 본다. 못 보는 이름은 보유 목록에 지금 있어도 다음
    재생성에서 빠진다(`_form(…, ic=)` 처럼 정규식이 읽는 꼴로 넘겨야 한다)."""
    seen = icon_scan.scan_sources()
    assert [n for n in SPEC_ICONS if n not in seen] == []


def _names_in(rel):
    src = open(os.path.join(HERE, rel), encoding="utf-8").read()
    names = set()
    for rx in (icon_scan.RE_CALL, icon_scan.RE_KWARG, icon_scan.RE_MARKUP):
        names |= set(rx.findall(src))
    names |= set(re.findall(r'\b_status\(\s*"[a-z]+"\s*,\s*"([a-z_0-9]+)"', src))   # remoteview 상태 상자
    names |= set(re.findall(r'\bicon_name\s*=\s*"([a-z_0-9]+)"', src))
    return names


def test_new_modules_use_only_spec_icons():
    allowed = set(SPEC_ICONS)
    got = {rel: _names_in(rel) - allowed for rel in NEW_MODULES}
    got.update({rel: _names_in(rel) - allowed - before for rel, before in BEFORE_ICONS.items()})
    assert {k: sorted(v) for k, v in got.items() if v} == {}
    assert set(remoteview._STEP_ICON.values()) <= allowed


# ── 진행·보관 화면 스타일(spec 5.9 「늘 색·아이콘·글」) ─────────────────────────────

def _rv_css():
    return remoteview._STYLE + ui.CSS


def _has_rule(css, sel):
    """`sel` 로 끝나는 선택자(앞에 범위 클래스가 붙어도 된다)에 선언이 하나 이상 있다."""
    pat = re.escape(sel) + r"(?![\w-])[^{}]*\{([^}]*)\}"
    return any(m.group(1).strip() for m in re.finditer(pat, css))


def test_rv_status_box_is_colored_from_shell_tokens():
    """상태 상자는 종류마다 바탕과 아이콘 색을 셸 토큰으로 받는다 — 글자색만 있고 바탕이 없으면 5.9 를 못 맞춘다."""
    css = remoteview._STYLE
    for kind, bg, ink in (("ok", "--ok-bg", "--ok"), ("warn", "--warn-bg", "--warn"),
                          ("bad", "--danger-bg", "--danger")):
        assert re.search(rf"\.status\.{kind}\{{background:var\({bg}\)\}}", css), kind
        assert re.search(rf"\.status\.{kind}>\.msr\{{color:var\({ink}\)\}}", css), kind
        assert f"{bg}:" in ui.CSS and f"{ink}:" in ui.CSS, bg   # 토큰이 셸에 있다(라이트·다크 모두 셸 몫)
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", css), "진행·보관 화면 스타일에 색 값을 박지 않는다(셸 토큰만)"


def test_rv_classes_have_rules():
    """진행·보관 화면이 쓰는 클래스마다 규칙이 하나 이상 있다(인라인 `_STYLE` 또는 shell.css)."""
    for sel in (".status", ".status.ok", ".status.warn", ".status.bad", ".stamp", ".narrow", ".steps .el",
                ".note", ".headmeta", ".tag", ".facts", ".sect", ".sect .right", ".btn.sm.quiet",
                ".steps li.done>.msr", ".steps li.hold>.msr", ".steps li.fail>.msr"):
        assert _has_rule(_rv_css(), sel), sel
    # remoteview.py 가 문자열로 박은 클래스 낱말 전부 — 새 클래스를 더하고 규칙을 잊으면 여기서 선다
    src = open(os.path.join(HERE, "remoteview.py"), encoding="utf-8").read()
    words = set()
    for lit in re.findall(r'class="([a-z][a-z0-9 -]*)"', src):
        words |= set(lit.split())
    css = _rv_css()
    assert sorted(w for w in words if not re.search(r"\." + re.escape(w) + r"(?![\w-])", css)) == []


# ── 손맛 값 한 곳(spec 5.8) ────────────────────────────────────────────────────

# spec 5.8 표의 「값」 칸 → (remotebranch 상수, 그 값을 상수 단위로 바꾸는 수)
FEEL = {"거르기 지연": ("FIND_DELAY_MS", 1), "파일 찾기 요청 지연": ("FILE_FIND_DELAY_MS", 1),
        "파일 찾기 최소 글자": ("FILE_FIND_MIN", 1), "파일 결과 줄 수": ("FILE_FIND_ROWS", 1),
        "묶음마다 펼친 줄 수": ("OPEN_ROWS", 1), "거를 때 펼친 줄 수": ("FIND_OPEN_ROWS", 1),
        "변경 화면 커밋 줄 수": ("COMMIT_ROWS", 1), "칠 때 「다른 브랜치」 상한": ("FIND_OTHER_MAX", 1),
        "「이 목록 거르기」가 서는 파일 수": ("LIST_FILTER_MIN", 1), "끝 화면에 머무는 시간": ("DONE_HOLD_MS", 1),
        "「오래됨」 기준": ("STALE_SEC", 60), "본 기록 이력": ("SEEN_HISTORY", 1), "본 뒤 셈 캐시 상한": ("COUNTS_MAX", 1),
        "`ls-remote` 캐시": ("LSREMOTE_TTL", 1), "파일 목록 상한": ("FILES_MAX", 1),
        "진행 화면·받기 상태 다시 읽기": ("POLL_MS", 1000)}


# spec 5.8 표의 사본 — `specs/` 는 발행 트리에서 빠져 발행 pytest 가 원본을 못 읽는다(#1408, 선례 #1344).
FEEL_TABLE_COPY = os.path.join(HERE, "tests", "fixtures", "remote-branch-view-feel-table.md")


def _feel_rows(text):
    rows = {}
    for line in text.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) == 4 and cells[0] not in ("값", "---"):
            rows[cells[0]] = cells[1]
    return rows


def _spec_feel_table():
    text = open(SPEC, encoding="utf-8").read()
    return _feel_rows(text[text.index("### 5.8 "):text.index("### 5.9 ")])


def _copy_feel_table():
    return _feel_rows(open(FEEL_TABLE_COPY, encoding="utf-8").read())


@pytest.mark.skipif(not os.path.exists(SPEC), reason="발행 트리 — specs/ 없음(사본만 대조)")
def test_feel_table_copy_matches_spec():
    # spec 표를 고치고 사본을 안 고치는 드리프트를 개발 트리에서 잡는다
    assert _copy_feel_table() == _spec_feel_table()


def test_feel_values_single_place():
    table = _copy_feel_table()
    assert set(FEEL) <= set(table), sorted(set(FEEL) - set(table))
    for label, (const, mul) in FEEL.items():
        m = re.search(r"([\d,]+)", table[label])
        assert m, (label, table[label])
        assert getattr(remotebranch, const) == int(m.group(1).replace(",", "")) * mul, (label, table[label], const)
    # 값의 자리는 remotebranch 머리 하나 — 다른 모듈이 같은 이름을 새로 정의하지 않는다(별칭만)
    for rel in ("codeview.py", "codepick.py", "remoteview.py", "fetchstate.py", "codeseen.py"):
        src = open(os.path.join(HERE, rel), encoding="utf-8").read()
        for _label, (const, _m) in FEEL.items():
            assert not re.search(rf"^{const}\s*=\s*\d", src, re.M), (rel, const)
