"""글 칸은 모두 쓰던 글을 남긴다(이슈 #20683) — 새 글 칸이 빠지면 여기서 진다.

관제소가 그리는 글 칸(`<textarea`)과 한 줄 칸(`<input` 가운데 글을 치는 것 — `_lines`)마다 셋 가운데 하나여야 한다.
  1. 둘레 폼에 `data-draft` 가 있다 — `web/keep.js` 가 기기에 적고 되살린다.
  2. 스크립트가 그리는 칸이고, 그 파일이 `wdKeep` 으로 스스로 남긴다(`SCRIPTS`).
  3. 예외 표(`EXCUSED`)에 까닭과 함께 있다.
칸만 그리는 도우미(`askcard._area` 같은 것)는 부르는 자리의 폼을 본다. 폼을 다른 함수가 두르면 `WRAPPED` 에 적는다.
한 줄 칸의 표는 `LINE_` 으로 시작한다. 찾기(`type=search`), 날짜, 수, 비밀번호, 숨은 칸, 읽기만 하는 칸은 세지 않는다.
칸의 수까지 재므로, 이미 있는 함수나 파일에 글 칸을 하나 더 그려도 진다.
"""
import ast
import collections
import pathlib
import re

import pytest

from tests import helpers

ROOT = pathlib.Path(__file__).resolve().parent.parent
# 스크립트는 `el('textarea')` 와 `el(여러 줄 ? 'textarea' : 'input')` 둘 다 — 표를 만드는 도우미의 첫 인자에 든 것만 센다(고르개 글은 아니다)
AREA = re.compile(r"<textarea|\b(?:el|mk|h|createElement)\((?:[^,()]|\([^()]*\))*?['\"]textarea['\"]")
FORM = re.compile(r"<form\b[^>]*")
OUT = ("server", "specs", "evidence", "tests", "plans", "docs")      # 팀 서버(다른 셸)와 시안, 증거, 시험

# (파일, 함수) → (칸 수, 까닭). 까닭 없이 더하지 않는다
EXCUSED = {
    ("talkview.py", "_form_html"): (1, "대화 글은 web/sessionchat.js 가 대화마다 기기에 남긴다"),
    ("plainpage.py", "_new"): (1, "새 대화의 첫 글은 web/plainchat.js 가 기기에 남긴다"),
    ("newissue.py", "sheet"): (1, "새 이슈 창의 글은 web/newissue.js 가 `wdNewDraft`(web/newdraft.js)로 기기에 남긴다"),
    ("decision_panel.py", "_block"): (1, "결정의 답은 결정 화면의 스크립트가 결정마다 남긴다"),
    ("decision_panel.py", "_note"): (1, "결정에 덧붙일 글도 결정 화면의 스크립트가 남긴다"),
    ("decision_panel.py", "_card_ans"): (1, "결정 카드의 답은 web/deccard.js 가 남긴다"),
    ("settled_page.py", "_note"): (1, "글로 적어 뒤집기의 글은 web/settled.js 가 행마다 wdKeep(`flip:`)으로 남긴다"),
    ("secret_page.py", "_put_form"): (1, "비밀값은 이 기기에도 남기지 않는다(이슈 #20726)"),
    ("askcard.py", "copy_line"): (1, "읽기만 하는 칸 — 베껴 갈 한 줄이다"),
    ("console.py", "render_relay"): (1, "이 화면을 그리는 라우트가 없다(`/relay` 는 옮겨졌다)"),
    ("console.py", "claude_run_form"): (1, "이 폼을 그리는 라우트가 없다(`/claude-run` 은 옮겨졌다)"),
    ("verdict.py", "_relay_wait_cards"): (1, "접은 화면이다"),
}

# 칸은 이 함수가 그리고 폼은 다른 데서 두른다 — (파일, 함수) → (칸 수, 폼을 그리는 (파일, 함수), 그 폼 표의 표지)
WRAPPED = {
    ("askcard.py", "card"): (5, ("askcard.py", "card"), 'class="ak-form"'),
    ("askcard.py", "_rounds"): (1, ("askcard.py", "card"), 'class="ak-form"'),
    ("resv_view.py", "_book"): (1, ("resv_view.py", "_form"), 'class="rsv-f"'),
}

# 스크립트가 그리는 칸 — 파일 → (칸 수, 초안 이름). 이름과 `wdKeep` 이 그 파일에 있어야 한다
SCRIPTS = {
    "web/secretary.js": (1, "sec-temp"),
    "web/minememo.js": (2, "minememo:"),
    "web/plainops.js": (1, "plain-send:"),
    "web/screensend.js": (1, "wd-ss-draft"),
    "web/talkcall.js": (1, "call-fix:"),
    "plugins/meetings/web/make.js": (1, "idea-make:"),
    "plugins/meetings/web/photos.js": (1, "photo:"),
}

# 스크립트가 그리지만 `wdKeep` 의 몫이 아닌 칸 — 파일 → (칸 수, 까닭)
SCRIPTS_EXCUSED = {
    "web/term.js": (2, "터미널로 보낼 글은 비밀번호일 수 있어 기기에 남기지 않는다(이슈 #20898 시안 2.2절), 나머지 하나는 화면 밖의 복사 도우미다"),
    "web/vendor/xterm.js": (1, "xterm 이 글쇠를 받는 숨은 칸이다 — 친 것은 곧바로 PC 로 간다"),
    "web/newissue.js": (1, "읽기만 하는 칸 — 양식을 못 받았을 때 남겨 둔 글을 보이고 베껴 가게 한다"),
    "web/tray.js": (1, "마크 묶음의 전체 메모는 이 파일이 묶음과 함께 남긴다"),
    "web/mark.js": (2, "마크의 메모와 자리 한 줄은 이 파일이 치는 대로 마크 묶음에 남긴다"),
    "web/herask.js": (1, "화면 밖에 잠깐 세우는 복사 도우미다"),
    "web/update.js": (1, "화면 밖에 잠깐 세우는 복사 도우미다"),
    "plugins/meetings/web/thoughts.js": (1, "화면 밖에 잠깐 세우는 복사 도우미다"),
    "plugins/dbbench/web/dbbench.js": (4, "표의 칸 고치기 둘은 그 자리에서 저장하고, SQL 편집기는 이번에 뺐고(설계의 안 할 것), 연결 옵션은 연결 창이 "
                                          "wdKeep(`dbconn:`)으로 남긴다"),
}


Kind = collections.namedtuple("Kind", "word stub find name")      # 소스에서 찾을 낱말, 도우미를 부른 자리에 놓을 글자, 칸을 찾는 함수, 사람이 읽을 이름
INPUT = re.compile(r"<input\b[^>]*")
MADE = re.compile(r"\b(?:el|mk|h|createElement)\((?:[^,()]|\([^()]*\))*?['\"]input['\"](?:\s*,\s*\{[^}]*\}|[^)]*\)[^\n]{0,80})?")
TYPE = re.compile(r"""\btype\s*[=:]\s*\\?["']?([\w-]*)""")
TEXTY = ("", "text", "url", "email", "tel")      # 빈 글은 `type` 이 없거나 실행할 때 정해지는 칸이다 — 글 칸으로 본다


def _lines(text):
    """글을 치는 한 줄 칸의 자리 — 태그로 그린 것과 스크립트가 만든 것(`createElement('input')`, `el('input', {type: …})`)."""
    out = []
    for m in [*INPUT.finditer(text), *MADE.finditer(text)]:
        t = TYPE.search(m.group(0))
        if (t.group(1) if t else "") in TEXTY and "readonly" not in m.group(0):
            out.append(m.start())
    return sorted(out)


AREAS = Kind("textarea", "<textarea>", lambda text: [m.start() for m in AREA.finditer(text)], "글 칸")
LINES = Kind("input", '<input type="text">', _lines, "한 줄 칸")


# 한 줄 칸의 표 — 꼴은 위의 표와 같다
LINE_EXCUSED = {
    ("termset_view.py", "_allow_form"): (2, "여섯 자리는 한 번 쓰는 값이라 어디에도 안 남기고, 그 곁의 기기 이름은 숫자를 받은 기기마다 새로 선다(이슈 #20898)"),
    ("secretgate.py", "page_html"): (1, "넘길 이름은 서버가 채운다. 비밀값이 막힌 화면이라 친 것을 이 기기에 남기지 않는다(이슈 #20765)"),
    ("codeview.py", "_diff_form"): (2, "견줄 두 자리를 골라 그 화면으로 가는 GET 이다 — 고른 것은 주소에 남는다"),
    ("codeview.py", "_remote_changes"): (1, "견줄 기준을 골라 그 화면으로 가는 GET 이다"),
    ("codeview.py", "render_changes"): (1, "견줄 기준을 골라 그 화면으로 가는 GET 이다"),
    ("codeview.py", "render_search"): (2, "코드 찾기의 범위 칸이다 — GET 이라 주소에 남는다"),
    ("customer_page.py", "_find"): (1, "고객 화면의 판에서 고객 이름이나 회의록을 찾는 칸이다 — 담는 것이 없다(이슈 #20796)"),
    ("decisions.py", "_bundle_block"): (1, "결정의 덧붙일 글은 web/decide.js 가 결정마다 남긴다"),
    ("decisions.py", "_tail"): (1, "결정의 선택지 밖 답은 web/decide.js 가 결정마다 남긴다"),
    ("door_page.py", "page"): (2, "셸이 없는 기기 등록 화면이라 web/keep.js 가 없다(이슈 #20757) — 등록 코드는 5분 동안 한 번 쓰는 값이라 남기지 않고, 기기 이름은 기본값이 다시 선다"),
    ("issue_file_view.py", "NOTE_JS"): (1, "파일마다의 설명은 이 스크립트가 파일 이름마다 wdKeep(`file-notes:`)으로 남긴다"),
    ("issue_vals.py", "_find"): (1, "판 안의 찾기 칸이다"),
    ("issue_vals.py", "_input"): (1, "값 판의 글과 날짜는 web/idvals.js 가 wdKeep(`issue-val:`)으로 남긴다"),
    ("mine_view.py", "_ol_input"): (1, "한 줄 담기의 글은 web/mineline.js 가 wdKeep(`mine-line`)으로 남긴다"),
    ("permask.py", "render_pending"): (1, "셸이 없는 승인 화면이라 web/keep.js 가 없다 — 몇 분 안에 닫히는 요청에 다는 한마디다"),
    ("plugins/google/calendar_page.py", "_ISSUE_POP"): (1, "달력 창의 이슈 제목은 그 화면의 스크립트가 wdKeep(`cal-issue`)으로 남긴다"),
    ("repos_steps.py", "find_html"): (1, "폴더를 찾기만 하는 칸이다 — 담는 것이 없다"),
    ("repos_steps.py", "_key_field"): (1, "확인 걸음의 칸이다 — 도는 일 목록을 다시 보고 확인해야 해서 걸음째 되살리지 않고, 키는 제안이 다시 선다"),
    ("sessionchat.py", "_card_html"): (3, "질문 카드의 답은 web/sessionchat.js 가 wdKeep(`card:`)으로 남긴다(셋은 한 칸을 그리는 갈래다)"),
    ("settings_page.py", "_field"): (1, "설정 화면의 값은 web/settings.js 가 남긴다"),
}
LINE_WRAPPED = {
    ("termset_view.py", "card"): (1, ("termset_view.py", "_link_form"), 'data-draft="term-pc:'),
    ("askcard.py", "_q_answer"): (1, ("askcard.py", "card"), 'class="ak-form"'),
    ("issues.py", "_side_settings"): (1, ("issues.py", "_side_settings"), 'class="kvform"'),
    ("keys_page.py", "render_page"): (1, ("keys_page.py", "render_page"), "/keys/save"),
    ("mylinks_view.py", "_field"): (1, ("mylinks_view.py", "_form"), 'class="lk-form"'),
    ("notifications.py", "_pref_form"): (1, ("notifications.py", "_pref_form"), "/notifications/pref"),
    ("pc_view.py", "_text_input"): (1, ("pc_view.py", "_form"), 'class="pc-form"'),
    ("plugins/meetings/share.py", "render_card"): (3, ("plugins/meetings/share.py", "render_card"), "/share"),
    ("projects.py", "_edit_fields"): (4, ("projects.py", "_brief_card"), "/edit"),
    ("recheck_view.py", "_set_form"): (1, ("recheck_view.py", "_form"), 'class="rsv-f"'),
    ("req_card.py", "_num_field"): (1, ("req_card.py", "_form"), "data-rq"),
    ("req_card.py", "_who_block"): (2, ("req_card.py", "_form"), "data-rq"),
    ("resv_view.py", "_when"): (1, ("resv_view.py", "_form"), 'class="rsv-f"'),
    ("resv_view.py", "_early"): (1, ("resv_view.py", "_form"), 'class="rsv-f"'),
    ("rules_page.py", "_add_form"): (1, ("rules_page.py", "_fix_form"), 'class="ru-form"'),
}
LINE_SCRIPTS = {
    "plugins/meetings/web/make.js": (1, "idea-make:"),
    "web/newissue.js": (1, "KN = KF + ':notes'"),
    "web/plainops.js": (1, "plain-name:"),
    "web/teamnames.js": (1, "keep:'team-name:'"),
    "web/teamset.js": (1, "keep:'team-set:'"),
}
LINE_SCRIPTS_EXCUSED = {
    "web/graphkit.js": (1, "이슈 그림의 찾기 칸 — 고르면 닫히는 찾는 말이다(이슈 #20806)"),
    "web/secretgate.js": (1, "넘길 이름은 서버가 채운다. 비밀값이 막힌 알림이라 친 것을 이 기기에 남기지 않는다(이슈 #20765)"),
    "web/sentact.js": (1, "옮길 대화를 찾기만 하는 칸이다"),
    "web/flow.js": (1, "숨은 칸이다"),
    "web/fresh.js": (1, "숨은 칸이다"),
    "web/herask.js": (2, "하나는 웹에서 찾을 말이고, 물음 칸은 이 파일이 wdKeep(`ask-here:`)으로 남긴다"),
    "web/mymenu.js": (2, "이름은 칸을 떠나면 고치던 메뉴에 들고, 그 메뉴는 이 파일이 남긴다"),
    "web/tray.js": (1, "담은 줄마다의 메모는 이 파일이 묶음과 함께 남긴다"),
    "plugins/dbbench/web/dbbench.js": (2, "표의 칸은 그 자리에서 저장하고, 연결 창의 칸은 wdKeep(`dbconn:`)으로 남긴다"),
    "plugins/gitbench/web/gitbench.js": (5, "브랜치·메시지·작성자 필터다"),
}


def _docs(tree):
    """docstring 노드 — 설명 글의 `<textarea` 는 칸이 아니다."""
    out = set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.body:
            first = n.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                out.add(id(first.value))
    return out


def _units(tree):
    """(이름, 노드) — 모듈의 함수와 메서드, 그 밖의 문장. 안쪽 함수는 바깥 함수에 든다."""
    for n in tree.body:
        if isinstance(n, ast.ClassDef):
            for m in n.body:
                yield (f"{n.name}.{m.name}" if hasattr(m, "name") else n.name), m
        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            yield n.name, n
        else:
            t = n.targets[0] if isinstance(n, ast.Assign) else getattr(n, "target", None)
            yield getattr(t, "id", "<모듈>"), n


def _imports(tree):
    """이 파일이 부르는 이름 → (모듈, 원래 이름). `import m as mm` 은 (m, "") 다."""
    out = {}
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                out[a.asname or a.name.split(".")[0]] = ((a.name if a.asname else a.name.split(".")[0]).split(".")[-1], "")
        elif isinstance(n, ast.ImportFrom):
            for a in n.names:
                out[a.asname or a.name] = ((n.module or "").split(".")[-1], a.name)
    return out


def _callee(call, stem, names):
    """부른 함수의 (모듈, 이름). 어느 모듈의 것인지 못 맞추면 ("?", 이름)."""
    f = call.func
    if isinstance(f, ast.Name):
        return names.get(f.id) or (stem, f.id)
    if not isinstance(f, ast.Attribute):
        return None
    if isinstance(f.value, ast.Name) and f.value.id in names:
        mod, sub = names[f.value.id]
        return sub or mod, f.attr      # `from pkg import m` 의 m 은 모듈이다
    return "?", f.attr


def _tokens(node, docs, stem, names):
    """함수가 이어 붙이는 글자와 부르는 함수를 쓴 차례로 — 글자는 str, 부름은 (모듈, 이름)."""
    out = []

    def walk(n):
        if isinstance(n, ast.Constant):
            if isinstance(n.value, str) and id(n) not in docs:
                out.append(n.value)
            return
        if isinstance(n, ast.Call):
            out.append(_callee(n, stem, names))
        for c in ast.iter_child_nodes(n):
            walk(c)
    walk(node)
    return [t for t in out if t]


def _parsed(rel, src):
    tree = ast.parse(src)
    docs, stem, names = _docs(tree), pathlib.PurePath(rel).stem, _imports(tree)
    return [((rel, name), _tokens(node, docs, stem, names)) for name, node in _units(tree)]


def _around(text, kind):
    """칸마다 둘레 폼의 여는 표 — 없으면 None."""
    out = []
    for i in kind.find(text):
        at = text.rfind("<form", 0, i)
        out.append(FORM.match(text, at).group(0) if at >= 0 and "</form>" not in text[at:i] else None)
    return out


def _places(files, stop=(), kind=AREAS):
    """{(파일, 함수): [칸마다 둘레 폼의 여는 표 | None]} — files: [(상대 경로, 소스)]. 칸만 그리는 도우미를 부른 자리에는 칸이 하나 선
    것으로 치고, 부른 자리를 모두 맞춘 도우미만 뺀다 — 아무도 안 부르거나 누구의 것인지 모르는 부름(`self.ui.area(…)`)이 있으면 도우미가
    그대로 남아 진다. `stop` 은 표가 이미 아는 자리라 부르는 쪽으로 올라가지 않는다. 도우미의 도우미까지만 올라간다 — 끝없이 올라가면
    잘못이 엉뚱한 화면의 이름으로 나온다."""
    units, carriers = {}, set()
    for turn in range(3):
        names = [n for _s, n in carriers]
        for rel, src in files:      # 다 파싱하면 1분이 넘는다 — 칸이 있거나 도우미의 이름이 나오는 파일만
            if rel not in units and (kind.word in src or any(n in src for n in names)):
                units[rel] = _parsed(rel, src)
        found, bare = {}, set()
        for key, toks in (u for l in units.values() for u in l):
            text = "".join(t if isinstance(t, str) else kind.stub if t in carriers else "" for t in toks)
            forms = _around(text, kind)
            if forms:
                found[key] = forms
                if None in forms and key not in stop:
                    bare.add((pathlib.PurePath(key[0]).stem, key[1]))
        if turn == 2 or not bare - carriers:
            break
        carriers |= bare
    calls = {t for l in units.values() for (rel, name), toks in l for t in toks
             if not isinstance(t, str) and t != (pathlib.PurePath(rel).stem, name)}      # 저를 부르는 것은 부른 자리가 아니다
    placed = {c for c in carriers if c in calls and ("?", c[1]) not in calls}
    return {k: v for k, v in found.items() if (pathlib.PurePath(k[0]).stem, k[1]) not in placed}


def _python():
    out = []
    for p in helpers.tree_py(ROOT):
        rel = p.relative_to(ROOT)
        if rel.parts[0] in OUT or rel.parts[0].startswith(".") or rel.name.startswith("test_") or "tests" in rel.parts or rel.name == "conftest.py":
            continue
        out.append((rel.as_posix(), p.read_text(encoding="utf-8")))
    return out


def _forms_of(files, where, mark):
    """`where`(파일, 함수) 가 그리는 폼 가운데 표지 `mark` 가 든 여는 표들."""
    return [f for rel, src in files if rel == where[0] for key, toks in _parsed(rel, src) if key == where
            for f in FORM.findall("".join(t for t in toks if isinstance(t, str))) if mark in f]


def _missing(files, excused, wrapped, kind=AREAS):
    out = []
    for (rel, name), forms in sorted(_places(files, {*excused, *wrapped}, kind).items()):
        key = (rel, name)
        if key in excused:
            if len(forms) != excused[key][0]:
                out.append(f"{rel} {name}: 예외 표에는 {kind.name} {excused[key][0]}개인데 {len(forms)}개다")
        elif key in wrapped:
            n, where, mark = wrapped[key]
            around = _forms_of(files, where, mark)
            if len(forms) != n:
                out.append(f"{rel} {name}: {kind.name} 수가 {n}개에서 {len(forms)}개로 바뀌었다")
            if not around or not all("data-draft=" in f for f in around):
                out.append(f"{rel} {name}: 둘레 폼({where[1]})에 data-draft 가 없다")
        else:
            out += [f"{rel} {name}: 둘레 폼에 data-draft 가 없다" if f else f"{rel} {name}: 둘레 폼을 못 찾았다"
                    for f in forms if not f or "data-draft=" not in f]
    return out


def _scripts(kind=AREAS):
    out = {}
    for d in [ROOT / "web", *sorted(ROOT.glob("plugins/*/web"))]:
        for p in sorted(d.rglob("*.js")):
            n = len(kind.find(p.read_text(encoding="utf-8")))
            if n:
                out[p.relative_to(ROOT).as_posix()] = n
    return out


def _unkept(files, scripts, excused, wrapped, kept, kept_excused, kind):
    out = _missing(files, excused, wrapped, kind)
    for rel, n in scripts.items():
        if rel in kept_excused:
            if n != kept_excused[rel][0]:
                out.append(f"{rel}: 예외 표에는 {kind.name} {kept_excused[rel][0]}개인데 {n}개다")
        elif rel not in kept:
            out.append(f"{rel}: 표에 없는 {kind.name} {n}개다")
        else:
            want, name = kept[rel]
            src = (ROOT / rel).read_text(encoding="utf-8")
            if n != want:
                out.append(f"{rel}: {kind.name} 수가 {want}개에서 {n}개로 바뀌었다")
            if name not in src or not ("wdKeep" in src or "wdNewDraft" in src or "wdTeamPanel" in src):
                out.append(f"{rel}: 쓰던 글({name})을 wdKeep 으로 남기지 않는다")
    return out


TABLES = {AREAS: (EXCUSED, WRAPPED, SCRIPTS, SCRIPTS_EXCUSED), LINES: (LINE_EXCUSED, LINE_WRAPPED, LINE_SCRIPTS, LINE_SCRIPTS_EXCUSED)}


@pytest.mark.parametrize("kind", TABLES, ids=lambda k: k.word)
def test_every_field_is_kept_or_excused(kind):
    out = _unkept(_python(), _scripts(kind), *TABLES[kind], kind)
    assert not out, f"쓰던 글을 남기지 않는 {kind.name}:\n" + "\n".join(out)


@pytest.mark.parametrize("kind", TABLES, ids=lambda k: k.word)
def test_excuses_are_alive(kind):
    """표에 적은 자리가 실제로 있고 까닭이 있다 — 옮기거나 걷은 자리의 줄이 남아 새 칸을 덮지 않게."""
    excused, wrapped, kept, kept_excused = TABLES[kind]
    places, scripts = _places(_python(), {*excused, *wrapped}, kind), _scripts(kind)
    assert [k for k in [*excused, *wrapped] if k not in places] == []
    assert [k for k in [*kept, *kept_excused] if k not in scripts] == []
    assert all(str(why).strip() for _n, why in [*excused.values(), *kept_excused.values()])


def test_the_net_catches_a_new_one():
    """그물 자체 — 표식 없는 폼, 도우미를 거친 칸, 폼 밖의 칸을 잡고 설명 글은 세지 않는다."""
    src = '''
def kept(x):
    """설명 글의 <textarea 는 칸이 아니다"""
    return f'<form action="/a" data-draft="a:{x}">' + '<textarea name="t"></textarea></form>'
def bare(x):
    return f'<form action="/{x}" method="post"><textarea name="t"></textarea></form>'
def after(x):
    return '<form data-draft="a"><input></form><textarea name="t"></textarea>'
def area(x):
    return '<textarea name="t"></textarea>'
def by_kept(x):
    return '<form data-draft="b">' + area(x) + '</form>'
def by_bare(x):
    return '<form>' + area(x) + '</form>'
'''
    got = _missing([("m.py", src)], {}, {})
    assert got == ["m.py after: 둘레 폼을 못 찾았다", "m.py bare: 둘레 폼에 data-draft 가 없다",
                   "m.py by_bare: 둘레 폼에 data-draft 가 없다"], got


def test_the_net_follows_a_helper_however_it_is_called():
    """다른 파일의 도우미를 이름으로, 별명으로, 물건의 속성으로 불러도 잡는다. 누구의 것인지 모르는 부름이면 도우미가 남는다."""
    helper = ("m.py", "def area(x):\n    return '<textarea name=\"t\"></textarea>'\n")
    for src in ("from m import area\ndef page(x):\n    return '<form>' + area(x) + '</form>'\n",
                "from m import area as a\ndef page(x):\n    return '<form>' + a(x) + '</form>'\n",
                "import m as mm\ndef page(x):\n    return '<form>' + mm.area(x) + '</form>'\n",
                "from pkg import m\ndef page(x):\n    return '<form>' + m.area(x) + '</form>'\n"):
        assert _missing([helper, ("n.py", src)], {}, {}) == ["n.py page: 둘레 폼에 data-draft 가 없다"], src
        assert _missing([helper, ("n.py", src.replace("<form>", '<form data-draft="n">'))], {}, {}) == [], src
    method = "class P:\n    def page(self):\n        return '<form>' + self.ui.area(1) + '</form>'\n"
    kept = "from m import area\ndef page(x):\n    return '<form data-draft=\"n\">' + area(x) + '</form>'\n"
    assert _missing([helper, ("n.py", method)], {}, {}) == ["m.py area: 둘레 폼을 못 찾았다"]
    assert _missing([helper, ("n.py", method), ("k.py", kept)], {}, {}) == ["m.py area: 둘레 폼을 못 찾았다"]
    assert _missing([helper], {}, {}) == ["m.py area: 둘레 폼을 못 찾았다"]


def test_the_net_reads_a_script_that_picks_the_tag():
    """`여러 줄 ? 'textarea' : 'input'` 처럼 골라 만드는 칸도 세고, 고르개 글은 세지 않는다."""
    for js in ("el('textarea', a)", "el(multi ? 'textarea' : 'input', a)", "el(one(x) ? 'input' : 'textarea', a)", "document.createElement(m?'textarea':'input')"):
        assert len(AREA.findall(js)) == 1, js
    for js in ("f.querySelector('textarea')", "el('p', 'textarea')", "t.closest('input,textarea')"):
        assert not AREA.findall(js), js


def test_the_net_catches_a_new_one_line_field():
    """한 줄 칸도 같은 규칙이다 — `type` 이 없거나 실행할 때 정해지는 칸까지 잡고, 찾기·날짜·수·비밀번호·읽기만 하는 칸은 세지 않는다."""
    src = '''
def kept(x):
    return f'<form data-draft="a:{x}"><input type="text" name="t"></form>'
def bare(x):
    return f'<form action="/{x}" method="post"><input name="t"><input type="date" name="d"></form>'
def link(x):
    return '<form><input type="url" name="t"></form>'
def field(kind):
    return f'<input type="{kind}" name="t">'
def by_bare(x):
    return '<form>' + field("text") + '</form>'
def quiet(x):
    return '<form><input type="search" name="q"><input type="number"><input type="password"><input type="hidden"><input type="text" readonly></form>'
'''
    got = _missing([("m.py", src)], {}, {}, LINES)
    assert got == [f"m.py {n}: 둘레 폼에 data-draft 가 없다" for n in ("bare", "by_bare", "link")], got
    assert _unkept([], {"web/new.js": 1}, {}, {}, {}, {}, LINES) == ["web/new.js: 표에 없는 한 줄 칸 1개다"]


@pytest.mark.parametrize("rel, old, new, says", [
    ("batch.py", ' data-draft="batch-new"', "", "batch.py _new_job_card"),
    ("mylinks_view.py", ' data-draft="link:{slot}"', "", "mylinks_view.py _field"),
    ("connect_view.py", "</form>", '<input name="more"></form>', ""),
    ("project_file.py", '<input type="text" name="note"', '<input name="who"></form><form><input type="text" name="note"', "project_file.py render_card"),
])
def test_the_net_bites_on_the_real_code(rel, old, new, says):
    """실제 파일에서 표식을 빼거나 표식 없는 폼에 칸을 하나 더하면 진다. 표식이 있는 폼에 더한 칸은 저절로 남는다."""
    src = (ROOT / rel).read_text(encoding="utf-8")
    assert old in src
    files = [(rel, src.replace(old, new))]
    got = [x for x in _missing(files, LINE_EXCUSED, LINE_WRAPPED, LINES) if "data-draft 가 없다" in x]
    assert (got and all(x.startswith(says) for x in got)) if says else got == [], got


def test_the_net_reads_one_line_fields_in_scripts():
    for js in ("el('input', {type: 'text', name: 'q'})", "h('input', {'class': 'a'})", "document.createElement('input');t.type='text'", "'<input type=\"text\" value=\"'+v+'\">'",
               "'<input class=\"n\">'", "el('input', a)"):
        assert len(_lines(js)) == 1, js
    for js in ("el('input', {type: 'checkbox'})", "document.createElement('input');i.type='hidden'", "'<input type=\"search\">'", "f.querySelector('input')", "D.addEventListener('input', on)"):
        assert not _lines(js), js
