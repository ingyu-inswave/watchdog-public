"""구동기 경계의 글자 그물 셋(이슈 #20632·#20644).

첫째는 모델과 노력 목록을 읽는 자리다 — 상수를 바로 읽으면 다른 구동기의 모델이 그 자리에서만 거절되거나 안 보인다.

`driver.model_ok`·`effort_ok`(받는 값)와 `model_names`·`effort_names`(보기 목록)를 지난다. 아래 `KEEP` 만 Claude 의 목록을 그대로 읽는다:
설정 「모델」 칸(`defaults`), 구동기를 모르는 팀 서버. Claude 를 바로 부르는 짧은 호출은 `SHORT_MODELS` 를 읽는다.

셋째는 모델 이름을 손으로 다시 적은 목록이다 — 한 목록(`driver.catalog`)을 안 지나면 모델을 더할 때 그 자리만 옛 목록으로 남는다.
`MODEL_TABLES` 밖의 제품 코드에 이름 둘 이상이 든 튜플·목록·집합·사전(화면 스크립트는 `[…]`)이 있으면 진다.

둘째는 Claude Code 에 묶인 글자다(`LIT`, `CLAUDE_BIN`) — 세션 기록·등록부·잡 폴더의 자리, `claude` 의 세션 명령, 실행 파일.
이 글자를 새로 쓰는 코드는 다른 구동기의 세션을 「없다」로 읽거나 그 사람에게 틀린 손을 안내하기 쉽다. 지금 쓰는 파일과 글자를
`LITERALS` 에 적어 두고 **같음**으로 견준다. 견주는 단위는 (파일, 글자)라, 이미 적힌 파일에서 같은 글자를 한 번 더 쓰는 것은
지난다. 새 자리는 구동기(`driver`)를 지나게 고치고, 그럴 수 없으면 까닭을 달아 적는다.
조각으로 지은 것(`os.path.join(home, ".claude", "jobs")`, `[claude, "--bg"]`)은 못 본다."""
import ast
import os
import pathlib
import re

import helpers

ROOT = pathlib.Path(__file__).resolve().parent.parent
LISTS = {"MODELS", "EFFORT_LEVELS"}
KEEP = {"driver.py", "defaults.py", "server/api.py"}
SKIP = {"tests", "specs", "docs", "plans", ".superpowers"}
MODEL_NAMES = {"haiku", "sonnet", "opus", "fable"}
# 모델 이름을 늘어놓아도 되는 파일 — 늘어도 줄어도 진다
MODEL_TABLES = {
    "claude_run.py",                            # 정본 — Claude 구동기가 받는 이름
    "usageprice.py",                            # 단가 — 모델마다 값이 다르다
    "usage_page.py",                            # 읽는 소리(한글 조사를 고른다)
    "claude-plugin/hooks/subagent-model.py",    # 별도 프로세스로 도는 훅 — 관제소 모듈을 싣지 않는다
    "defaults.py",                              # 설정 칸의 공장 라벨·차례 — `driver` 를 못 싣고, `claude_run.MODELS` 와 갈리면 부팅에서 터진다
}
_JS_NAME = re.compile(r"""(["'`])(haiku|sonnet|opus|fable)\1""")
_JS_LIST = re.compile(r"\[(?:[^\[\]]|\[[^\[\]]*\])*\]")
# 글자 그물이 더 빼는 자리 — 증거, 구동기를 모르는 팀 서버, 화면 자산
LIT_SKIP = {"evidence", "server", "web", "assets"}
LIT = re.compile(r"\.claude/(?:projects|sessions|jobs)\b|\bclaude (?:agents|stop|attach|--bg|--resume)\b")

# 붙여 쓴 문자열(`"claude " "agents"`)은 파이썬이 하나로 읽으므로, 파싱 전에 거르는 글도 이음매를 지우고 본다
_JOINT = re.compile(r"""["'](?:\s|\\\n)*[rRfFbB]{0,2}["']""")
# 이음매에 주석이 낀 것(`"claude "  # 까닭` 다음 줄 `"agents"`)은 지우는 식으로는 문자열 속 `#` 과 가릴 수 없어, 앞 조각이 `claude` 로
# 끝나는 그런 모양이 있으면 그냥 파싱한다. 모양을 더 넓게 잡으면 파싱이 늘어 그물이 느려진다
_NOTED = re.compile(r"""claude[ /]?["'](?:\s|\\\n)*(?:#[^\n]*\n\s*)+[rRfFbB]{0,2}["']""")

LITERALS = {
    # Claude 구동기의 몸통
    "claude_run.py": {".claude/jobs", "CLAUDE_BIN"},          # 발사 인자와 잡 `state.json`
    "config.py": {"CLAUDE_BIN"},                              # 실행 파일 자리를 정한다
    "peersock.py": {".claude/sessions"},                      # 세션 수신 소켓(머리말)
    "sessguard.py": {".claude/sessions", "claude stop"},      # Claude 등록부와 그 정지 확인
    "transcript.py": {".claude/projects"},                    # Claude 의 기록 파일
    # 사람이나 세션에게 보이는 글. `claude attach` 를 말하는 화면 셋(`console`·`permask`·`sessionchat`)은 `driver.shows` 로, CLI 둘은
    # 서버가 말한 구동기(`config.cli_driver`)로 가린다. 목록 이름 「claude agents」 는 `driver.agents_word` 가 낸다
    "batch.py": {".claude/projects", "claude agents", "claude stop"},   # 배치 지시문과 결과 줄
    "bin/issue-close": {"claude attach", "claude stop"},      # 정리 예약 안내
    "bin/issue-wait-decision": {"claude agents"},             # 세션에게 하는 안내
    "console.py": {"claude attach"},                          # 「끄기」 확인 글
    "driver.py": {"claude agents"},                           # 목록을 못 읽은 사유(`agents_word`)
    "defaults.py": {"claude agents"},                         # 설정 칸 도움말
    "issues.py": {".claude/jobs"},                            # 못 찾은 사유
    "permask.py": {"claude attach"},                          # 권한 마감 알림
    "sessionchat.py": {"claude attach"},                      # 대화 면의 지금 줄
    # 보이는 글이 아니다 — 스키마 글 안의 SQL 주석
    "tracker.py": {"claude --bg"},
    # Claude 의 기록만 다루는 도구
    "plainoutside.py": {".claude/jobs"},                      # 관제소 밖에서 띄운 Claude 대화
    "plugins/google/briefing.py": {".claude/projects"},       # Claude 프로젝트 메모리 색인을 읽는다
    "showreg.py": {".claude/jobs"},                           # 잡 폴더에 남은 산출물
    "talk.py": {".claude/projects"},                          # Claude 대화 검색
    # 판 3(짧은 호출, `handoff-relay`, 훅과 스킬)이 구동기 뒤로 옮길 자리
    "askdraft.py": {"CLAUDE_BIN"},
    "herask.py": {"CLAUDE_BIN"},                              # 「여기서 묻기」(이슈 #20628)
    "herask_run.py": {"CLAUDE_BIN"},
    "issue_summary.py": {"CLAUDE_BIN"},
    "issue_triage.py": {"CLAUDE_BIN"},
    "issuemap_names.py": {"CLAUDE_BIN"},                      # 전체 지도의 곳 이름(이슈 #20806)
    "plugins/call/call_brain.py": {"CLAUDE_BIN"},             # 통화의 빠른 대답(이슈 #20871) — 한 프로세스에 물음을 이어 넣는다
    "plugins/call/call_find.py": {"CLAUDE_BIN"},              # 아이디어 통화의 찾기(이슈 #20896) — `close` 가 끊어야 해서 프로세스를 직접 쥔다
    "proofask.py": {"CLAUDE_BIN"},                            # 상자가 청한 독립 확인은 Claude 로만 띄운다 — 실행 파일이 있는지 먼저 본다
    "siderun.py": {"CLAUDE_BIN"},                             # Claude 일꾼 — 다른 구동기의 일꾼은 `driver.work` 가 돌린다
    "claude-plugin/lib/ctx.py": {".claude/projects"},
    "claude-plugin/lib/relay.py": {".claude/jobs", ".claude/projects", "claude agents", "claude attach"},
}


def _product_files():
    out = list(helpers.tree_py(ROOT))
    for p in sorted((ROOT / "bin").iterdir()):
        if p.is_file() and not p.suffix:
            with open(p, "rb") as f:
                if b"python" in f.readline():
                    out.append(p)
    for p in out:
        parts = p.relative_to(ROOT).parts
        if parts[0] not in SKIP and "tests" not in parts:
            yield p


def reads(source):
    """`claude_run` 의 목록을 읽는 줄 번호 — `import claude_run as x`, `y = x`, `from claude_run import MODELS` 를 따라간다."""
    tree = ast.parse(source)
    aliases, hits = set(), []
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            aliases |= {a.asname or a.name for a in n.names if a.name == "claude_run"}
        elif isinstance(n, ast.ImportFrom) and n.module == "claude_run":
            hits += [n.lineno for a in n.names if a.name in LISTS or a.name == "*"]
    def is_module(node):
        """별칭 이름이거나 `dispatch.claude_run` 처럼 남의 모듈을 거친 것."""
        return (isinstance(node, ast.Name) and node.id in aliases) or (isinstance(node, ast.Attribute) and node.attr == "claude_run")

    for n in ast.walk(tree):
        if isinstance(n, ast.Assign) and is_module(n.value):
            aliases |= {t.id for t in n.targets if isinstance(t, ast.Name)}
    for n in ast.walk(tree):
        if isinstance(n, ast.Attribute) and n.attr in LISTS and is_module(n.value):
            hits.append(n.lineno)
        elif (isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "getattr" and len(n.args) > 1
              and is_module(n.args[0]) and isinstance(n.args[1], ast.Constant) and n.args[1].value in LISTS):
            hits.append(n.lineno)
    return sorted(hits)


def test_reads_follows_aliases():
    assert reads("import claude_run\nclaude_run.MODELS\n") == [2]
    assert reads("def f():\n    import claude_run as cr\n    x = cr\n    return x.EFFORT_LEVELS\n") == [4]
    assert reads("from claude_run import MODELS as M\n") == [1]
    assert reads("import claude_run\ngetattr(claude_run, 'MODELS')\n") == [2]
    assert reads("import dispatch\ndispatch.claude_run.MODELS\n") == [2]
    assert reads("import dispatch\ngetattr(dispatch.claude_run, 'EFFORT_LEVELS')\n") == [2]
    assert reads("import dispatch\nx = dispatch.claude_run\nx.MODELS\n") == [3]
    assert reads("import claude_run\nclaude_run.BG_KIND\nimport plainpage\nplainpage.MODELS\n") == []


def test_model_lists_are_read_through_driver():
    found = {}
    for p in _product_files():
        if os.path.basename(p) == "claude_run.py":
            continue
        text = p.read_text(encoding="utf-8")
        if "claude_run" not in text:                    # 읽는 모양은 모두 이 이름을 지난다 — 나머지는 파싱하지 않는다
            continue
        hit = reads(text)
        if hit:
            found[p.relative_to(ROOT).as_posix()] = hit
    assert {k: v for k, v in found.items() if k not in KEEP} == {}
    assert set(found) == KEEP           # 안 읽게 된 파일은 `KEEP` 에서 뺀다


def hits(source):
    """문서 문자열을 뺀 문자열 상수에서 `LIT` 에 걸린 글자와, `CLAUDE_BIN` 을 쓰는 자리가 있으면 `"CLAUDE_BIN"`."""
    tree = ast.parse(source)
    docs = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)}
    out = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs:
            out.update(m.group(0) for m in LIT.finditer(n.value))
        elif (isinstance(n, ast.Name) and n.id == "CLAUDE_BIN") or (isinstance(n, ast.Attribute) and n.attr == "CLAUDE_BIN"):
            out.add("CLAUDE_BIN")
    return out


def test_hits_reads_strings_not_prose():
    assert hits('"""~/.claude/jobs 와 claude stop"""\n# claude agents\ndef f():\n    "claude attach"\n') == set()
    assert hits('x = "~/.claude/projects/a"\ny = f"터미널에서 claude attach {i} 로"\n') == {".claude/projects", "claude attach"}
    assert hits('x = ("claude "\n     "--resume 로")\n') == {"claude --resume"}
    assert hits("import config\nconfig.CLAUDE_BIN\n") == {"CLAUDE_BIN"}
    assert hits("from config import CLAUDE_BIN\nrun([CLAUDE_BIN])\n") == {"CLAUDE_BIN"}
    assert hits('x = "claude agentsX .claude/jobsX claude stops"\n') == set()
    assert may_hit('x = ("claude "\n     f"--resume 로")\n') and not may_hit("import claude_run\n")
    for split in ('x = ("claude "  # 사이 주석\n     "agents")\n', 'x = ("claude "\n     # 하나\n     # 둘\n     "agents")\n',
                  'x = "claude " \\\n    "agents"\n'):
        assert hits(split) == {"claude agents"} and may_hit(split), split


def may_hit(source):
    """파싱 전에 거르는 값싼 눈 — 거짓이면 `hits` 는 비어 있다(글자를 이스케이프로 적었거나, 주석 낀 이음매가 낱말 가운데를 자른 것은 예외)."""
    return "CLAUDE_BIN" in source or _NOTED.search(source) is not None or LIT.search(_JOINT.sub("", source)) is not None


def name_lists(source):
    """모델 이름 둘 이상을 문자열로 든 튜플·목록·집합·사전의 줄 번호. 안에 겹친 것까지 세고, 부른 호출의 인자는 세지 않는다."""
    def names(node):
        if isinstance(node, ast.Constant):
            return {node.value} if isinstance(node.value, str) and node.value in MODEL_NAMES else set()
        kids = ([*node.keys, *node.values] if isinstance(node, ast.Dict) else node.elts
                if isinstance(node, (ast.Tuple, ast.List, ast.Set)) else [])
        return set().union(*(names(k) for k in kids if k is not None))
    return sorted({n.lineno for n in ast.walk(ast.parse(source))
                   if isinstance(n, (ast.Tuple, ast.List, ast.Set, ast.Dict)) and len(names(n)) > 1})


def js_name_lists(source):
    """화면 스크립트의 `[…]`(한 겹까지) 가운데 모델 이름 둘 이상을 든 것의 줄 번호."""
    return [source.count("\n", 0, m.start()) + 1 for m in _JS_LIST.finditer(source)
            if len({x.group(2) for x in _JS_NAME.finditer(m.group(0))}) > 1]


def test_name_lists_reads_containers_only():
    assert name_lists('x = ("opus", "sonnet")\n') == [1]
    assert name_lists('x = {"opus": 2, "fable": 4}\n') == [1]
    assert name_lists('x = [("opus", "Opus"),\n     ("haiku", "Haiku")]\n') == [1]
    assert name_lists('x = {"sonnet", "fable"}\n') == [1]
    assert name_lists('x = ("opus", "Opus")\ny = f("opus", "sonnet")\nz = [f("opus"), f("fable")]\n') == []
    assert js_name_lists("var a = 1;\nvar m = ['opus', \"sonnet\"];\n") == [2]
    assert js_name_lists("[['opus', 'Opus'], ['fable', 'Fable']]") == [1]
    assert js_name_lists("o['opus']; o['fable']; var m = ['opus', 'x'];") == []


def test_model_names_are_listed_in_one_place():
    found = {}
    for p in _product_files():
        text = p.read_text(encoding="utf-8")
        if sum(n in text for n in MODEL_NAMES) > 1 and (hit := name_lists(text)):
            found[p.relative_to(ROOT).as_posix()] = hit
    for p in sorted([*(ROOT / "web").rglob("*.js"), *(ROOT / "plugins").rglob("*.js")]):
        if "tests" not in p.parts and (hit := js_name_lists(p.read_text(encoding="utf-8"))):
            found[p.relative_to(ROOT).as_posix()] = hit
    assert {k: v for k, v in found.items() if k not in MODEL_TABLES} == {}
    assert set(found) == MODEL_TABLES           # 목록을 걷은 파일은 `MODEL_TABLES` 에서 뺀다


def test_claude_literals_stay_in_known_files():
    found = {}
    for p in _product_files():
        rel = p.relative_to(ROOT)
        if LIT_SKIP & set(rel.parts[:-1]):
            continue
        text = p.read_text(encoding="utf-8")
        if not may_hit(text):                           # 걸릴 것이 없는 파일은 파싱하지 않는다
            continue
        hit = hits(text)
        if hit:
            found[rel.as_posix()] = hit
    assert found == LITERALS            # 늘어도 줄어도 진다 — 걷은 자리는 목록에서도 뺀다
