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


def test_continued_text_leaves_the_icon_column():
    """아이콘을 숨긴 이어 쓴 세션 글(`.cont`)은 글 칸에 선다(이슈 #20741) — 빠지면 폭 768 이상 터치 창(가로로 돌린 폰)에서 글이 16px 아이콘 칸에
    들어가 한 글자씩 꺾인다."""
    assert "#sessionchat.talk>.sc-body .ln.say.cont>div{grid-column:2/-1}" in CSS
