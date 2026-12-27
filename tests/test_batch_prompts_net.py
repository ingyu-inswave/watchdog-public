"""배치가 띄우는 세션의 지시문 그물(이슈 #20676) — 지시문이 DB 파일을 바로 열거나 콘솔이 그릴 파일을 제 PC 에 쓰라고 하지 않는다.

세션이 도는 PC 는 DB 와 산출물이 있는 PC 가 아닐 수 있다. 그 일은 `bin/` 의 명령으로 콘솔에 시킨다. 코어(`batch.py`)와 `plugins/` 의 지시문
(`*PAYLOAD*` 상수와 `"payload"` 칸), 그 지시문이 읽으라고 하는 `prompts/` 의 글을 소스에서 뽑는다 — 플러그인을 싣지 않아 켜고 끄기에 안 매인다."""
import ast
import pathlib
import re

import batch

ROOT = pathlib.Path(__file__).resolve().parent.parent
# 마지막 것은 세션이 그 PC 에서 직접 돌리던 꼴이다(`briefing.py guide` 는 글만 내므로 된다)
BANNED = (r"tracker\.db", r"sqlite3", r"\.watchdog/briefing", r"briefing\.py (collect|publish|note)")
# 지시문의 2항이 세션에 읽히는 글(`briefing.py guide`)
READ = ("GUIDE_OPEN", "GUIDE_CLOSE")


def _texts(node):
    return "".join(n.value for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str))


def _prompts():
    """{자리: 글}."""
    out = {}
    files = [ROOT / "batch.py"] + [p for p in sorted((ROOT / "plugins").rglob("*.py")) if "tests" not in p.parts]
    for p in files:
        rel = str(p.relative_to(ROOT))
        for n in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            if isinstance(n, ast.Assign):
                for t in n.targets:
                    if isinstance(t, ast.Name) and ("PAYLOAD" in t.id or t.id in READ):
                        out[f"{rel}:{t.id}"] = _texts(n.value)
            elif isinstance(n, ast.Dict):
                for k, v in zip(n.keys, n.values):
                    if isinstance(k, ast.Constant) and k.value == "payload":
                        out[f"{rel}:{v.lineno}"] = _texts(v)
    for text in list(out.values()):
        for name in re.findall(r"prompts/([\w-]+\.md)", text):
            out[f"prompts/{name}"] = (ROOT / "prompts" / name).read_text(encoding="utf-8")
    return out


def test_그물이_지시문을_다_본다():
    got = _prompts()
    seen = "\n".join(got.values())
    for key, item in batch.CATALOG.items():
        if item.get("action") == "session":
            assert item["payload"].split("\n")[0] in seen, key
    assert {"plugins/google/gjobs.py:_DAY_OPEN_PAYLOAD", "batch.py:_STEWARD_PAYLOAD",
            "plugins/google/briefing.py:GUIDE_OPEN", "plugins/google/briefing.py:GUIDE_CLOSE",
            "prompts/steward.md"} <= set(got)


def _hits(prompts):
    return [(where, w) for where, text in prompts.items() for w in BANNED if re.search(w, text)]


def test_배치_세션의_지시문은_DB_도_브리핑_파일도_직접_안_연다():
    assert _hits(_prompts()) == []


def test_그물은_옛_꼴을_문다():
    for old in ("tracker.db 를 열어", "sqlite3 로", "~/.watchdog/briefing/x", "python3 /x/briefing.py collect --slot open",
                "`briefing.py publish`", "briefing.py note --slot close"):
        assert _hits({"x": old}), old
    assert _hits({"x": "`python3 /x/briefing.py guide --slot open` 과 `/x/bin/briefing collect 개시`"}) == []
