# tests/test_talk_links.py
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent


def test_no_code_builds_a_sessionchat_hash_link():
    hits = []
    for p in list(ROOT.glob("*.py")) + list((ROOT / "web").glob("*.js")):
        for i, ln in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            s = ln.strip()
            if "#sessionchat" in s and not s.startswith(("#", "*", "/*", '"""')) and "location.hash" not in s \
                    and "querySelector" not in s and "getElementById" not in s and "#sessionchat " not in s \
                    and not (p.name == "keytable.py" and ("when=" in s or s.startswith("_GAP_DOC = "))):   # 키 표의 `when` 과 그 상수는 CSS 선택자다(이슈 #20292·#20662)
                hits.append(f"{p.name}:{i}")
    assert hits == []
