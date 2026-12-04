#!/usr/bin/env python3
"""HTML → 읽을 수 있는 텍스트 근사치. 도구·세션이 함께 쓰는 단일 구현.

렌더는 안 한다 — 남이 쓴 HTML 을 콘솔에 렌더하면 그게 곧 주입면이다.
태그를 벗기고 엔티티만 되돌린다(표시 전용). script/style 은 **닫힌 짝이 있을
때** 내용째 지운다 — 태그만 벗기면 코드가 본문으로 둔갑하기 때문이다. 짝이
없으면(`<script>evil()` 처럼 미닫힘) 여는 태그만 벗겨져 내용이 본문으로 남고,
반대로 자기닫힘 뒤에 `</script>` 가 오면(`<script src=x />본문</script>`) 그
사이의 본문이 통째로 지워진다. 원본과 같은 동작이라 고치지 않았지만, 여기가
이제 공용 부품의 SOT 라 한계를 적어 둔다 — 완전한 HTML 파서가 아니다.

**정규식 사슬은 계약이다.** `watchdog/assist.py:strip_html`(지금은 `plugins/google/assist.py`) 에서 옮겨 온 것이고
그쪽 그물(`plugins/google/tests/test_mail_detail.py`)이 이 동작을 이미 재고 있다. "더 낫게"
고치지 마라 — 고칠 일이 생기면 여기와 `test_html2text.py` 를 같이 고쳐라.

CLI 로도 부른다 — 세션이 매번 `re.sub` 사슬을 즉석에서 다시 쓰던 자리가
이 진입점이다(승격 근거는 `CLAUDE.md`):

    python3 ~/.claude/tools/lib/html2text.py < page.html
    python3 ~/.claude/tools/lib/html2text.py page.html
"""
import html
import re
import sys


def html_to_text(text):
    """HTML 문자열 → 태그·엔티티를 푼 평문. 입력은 `str` 이다(None 은 계약 밖).

    순서가 의미를 만든다: ① script/style 을 내용째 → ② 줄바꿈을 만드는 블록
    끝태그를 `\\n` 으로 → ③ 남은 태그를 공백으로 → ④ 엔티티 해제 → ⑤ 공백류
    접기. ④ 를 ③ 앞에 두면 `&lt;script&gt;` 가 진짜 태그로 되살아난다.

    None 을 받아 주는 관용을 넣지 마라 — 옮겨 온 원본이 안 넣었고, 넣는 순간
    "빈 결과"와 "안 넘어온 입력"이 호출부에서 구분되지 않는다.
    """
    text = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", text)
    text = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>|</li>|</h[1-6]>", "\n", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    # NBSP(\xa0)도 공백으로 친다 — 메일·콘솔 HTML 이 들여쓰기에 이걸 쓴다.
    text = re.sub(r"[ \t\xa0]+", " ", text)
    text = re.sub(r"\s*\n\s*(\n\s*)+", "\n\n", text)
    return text.strip()


def main(argv):
    """인자 없으면 stdin, 있으면 그 파일 하나. 출력은 항상 stdout 한 덩어리."""
    args = [a for a in argv[1:] if a != "--"]
    if args and args[0] in ("-h", "--help"):
        print(__doc__.strip())
        return 0
    if len(args) > 1:
        print("usage: html2text.py [파일]   (없으면 stdin)", file=sys.stderr)
        return 2
    if args and args[0] != "-":
        with open(args[0], encoding="utf-8", errors="replace") as f:
            raw = f.read()
    else:
        # `sys.stdin.read()` 를 쓰면 안 된다 — 그건 **로케일**의 에러 핸들러를
        # 타서 `C.UTF-8` 에선 통과하고 `ko_KR.UTF-8`·`en_US.UTF-8` 에선 깨진
        # 바이트 하나에 UnicodeDecodeError 로 죽는다(실측). 긁어 온 HTML 에
        # 깨진 바이트가 섞이는 건 예외가 아니라 일상이고, systemd·cron·다른
        # 머신엔 이 세션의 LANG 보호가 없다. 파일 인자와 정책을 맞춘다.
        raw = sys.stdin.buffer.read().decode("utf-8", errors="replace")
    print(html_to_text(raw))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
