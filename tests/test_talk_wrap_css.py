"""대화 흐름의 긴 경로·주소가 상자 안에서 꺾이는지(이슈 #20608) — 규칙이 빠지는 것만 문자열로 막는다.

`pre-wrap` 만으로는 빈칸 없는 글이 안 꺾여 폰 390 에서 글이 화면을 넘고 흐름 상자가 가로로 밀렸다."""
import re
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parent.parent / "web"
CSS = re.sub(r"/\*.*?\*/", "", "".join((WEB / n).read_text(encoding="utf-8") for n in ("shell.css", "talk.css")), flags=re.S)


@pytest.mark.parametrize("sel", [
    "#sessionchat .ln.mine .txt",
    "#sessionchat .ln.other .txt",
    "#sessionchat.talk .ln.mine :is(.who,.dec-pick)",
    "#sessionchat.talk details.more .full",
    "#sessionchat.talk .seam .ho .full",
])
def test_long_tokens_wrap_inside_the_box(sel):
    bodies = [b for heads, b in re.findall(r"([^{}]+)\{([^{}]*)\}", CSS)
              if sel in (h.strip() for h in re.split(r",(?![^(]*\))", heads))]
    assert any("overflow-wrap:anywhere" in b for b in bodies), f"{sel} 에 줄 꺾기 규칙이 없다"
