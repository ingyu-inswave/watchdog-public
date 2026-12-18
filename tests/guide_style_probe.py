#!/usr/bin/env python3
"""문체 흔적 측정 — 산출물에서 "기계가 쓴 티"를 수치로 잡는다.

사용: python3 style_probe.py <파일> [...]            확장자로 프로파일 자동 판정
      python3 style_probe.py --profile prose <파일>   강제 지정
종료코드: 0 통과 / 1 임계 초과(다시 볼 것) / 2 사용법 오류

프로파일이 둘인 이유는 장르가 다르기 때문이다. 절차 매뉴얼은 "① 누릅니다 ② 확인합니다"
처럼 짧고 고른 문장이 정상이고, 거기에 장문을 요구하면 매뉴얼을 망친다. 반대로 설명·논증
산문은 나열을 점으로 압축할수록 읽는 사람이 관계를 스스로 복원해야 한다.

  guide (.html)    가이드·매뉴얼. 대시 비율·볼드·예고문·존칭·표 비율을 본다.
  prose (.md/.txt) spec·보고서·메일·발표 원고. 가운뎃점 밀도 하나로 판정한다.

왜 수치인가. "AI 가 쓴 티가 난다"는 지적은 감으로 고치면 다음 문서에서 그대로 재발한다.
guide 축은 2026-08-11 에 실제로 그 지적을 받은 문서를 재서 얻었다(당시 수치: 대시 37% ·
볼드 문단당 1.15/최대 6 · 예고문 15 · 표+안내 30 대 문단 55). 임계는 하드 게이트가 아니라
다시 보라는 신호다 — 초과한 지점을 하나씩 열어보면 대개 줄일 수 있다.

prose 축은 2026-09-14 에 같은 지적("요즘 쓴 문서가 마음에 안 든다")을 받고 spec 200편을
재서 얻었다. 드리프트한 것은 만자당 가운뎃점으로, 3~5월 중앙 6.7 에서 6~9월 39.8 로
5.9 배 늘었다. 임계 18 은 두 시기를 가장 크게 가르는 선이다(3~5월 27% 대 6~9월 86%,
차 59%p). 재현은 evidence/2026-09-14-prose-gate/measure.py 가 한다.

판정하지 않고 수치만 내는 축이 셋 있다. 셋 다 "드리프트했으나 판정에 넣으면 해로운" 경우다.

  볼드 — 3~5월 중앙 50.7 에서 6~9월 81.4 로 늘긴 했다. 그러나 옛 문서도 이미 많이 써서
         가운뎃점 판정에 OR 로 얹으면 분리력이 59%p 에서 38~54%p 로 **떨어진다**. 늘어난
         것과 두 시기를 가르는 것은 다른 문제다.
  대시 — 3~5월에도 만자당 32 로 쓰이던 필자 고유의 리듬 장치이지 AI 흔적이 아니다.
  리듬 — 첫 측정에서는 문장 길이 표준편차가 120 에서 38 로 무너진 것처럼 보였으나, 그것은
         문장을 마침표로만 가른 탓이었다. 표와 목록이 통째로 한 문장으로 잡혀 옛 문서의
         편차가 부풀려졌던 것이고, 아래 sentences() 로 제대로 가르자 3~5월 24.8 대
         6~9월 30.4 로 오히려 뒤집혔다. 재는 방식이 결론을 만들었다.

가운뎃점도 전부 세지는 않는다. `#194 · #318` 이나 `API · MCP` 처럼 식별자를 가르는 자리는
표기이지 문체가 아니다(주간보고 실측: 만자당 208 중 161 이 이슈 번호 구분자였다). 양옆이
양옆 토큰이 둘 다 한글을 안 담을 때만 뺀다 — middot_hits() 참조.

밀도는 본문 길이로 나눈 값이라 짧은 글에서 한 글자가 임계를 넘긴다(본문 99자에 가운뎃점
하나면 만자당 101). MIN_BODY_CHARS 아래에서는 판정을 멈춘다. 임계를 유도한 코퍼스도 같은
하한으로 걸렀으니, 게이트가 그보다 넓게 판정하면 유도 근거 밖에서 말하는 셈이 된다.
"""
import re
import sys
import pathlib
import statistics

LIMIT_DASH_RATIO = 20      # 본문 단위 중 대시(—) 포함 비율 %
LIMIT_BOLD_PER_PARA = 1.0  # 문단당 평균 <b>
LIMIT_BOLD_MAX = 3         # 한 문단 최대 <b>
LIMIT_HERALD = 0           # 예고 문장

# prose 프로파일 — 설명·논증 산문(spec·보고서·메일·발표 원고)
LIMIT_MIDDOT_DENSITY = 18   # 만자당 가운뎃점. 3~5월 중앙 6.7 대 6~9월 39.8
LONG_SENT = 100             # '장문' 기준 글자 수(수치 출력용)
MIN_SENTENCES = 8           # 이 아래면 리듬 수치를 내지 않는다(표본 부족)
MIN_BODY_CHARS = 500        # 이 아래면 밀도를 판정하지 않는다(표본 부족)

# 가운뎃점은 한국어 나열을 점으로 압축할 때만 문체 문제다. `#194 · #318` 이나
# `API · MCP` 처럼 식별자를 가르는 자리는 표기이지 문체가 아니다(2026-09-14: 주간보고
# 만자당 208 중 161 이 이슈 번호 구분자였다).
#
# 판정은 **양옆 토큰이 둘 다 식별자인가**로 한다. 처음에는 "양옆이 한글일 때만" 으로
# 두었는데, 그러면 항목이 라틴 약어나 숫자로 시작하는 한국어 나열을 함께 버린다
# (리뷰 실측: spec 코퍼스의 진짜 압축 나열 중 56.9% 가 빠졌다 — `토큰 · API · 세션`,
# `1단계 · 2단계`, `수집(에이전트) · 저장(ES)` 이 전부 0건이었다). 한쪽이라도 한글을
# 담고 있으면 그것은 한국어 나열이다.
_TOKEN_LEFT = re.compile(r'([^\s·]+)\s*$')
_TOKEN_RIGHT = re.compile(r'\s*([^\s·]+)')
_HANGUL = re.compile(r'[가-힣]')


def middot_hits(body):
    """문체로 셀 가운뎃점의 위치 목록. 양옆이 모두 비한글 토큰이면 표기로 보고 뺀다."""
    hits = []
    for m in re.finditer('·', body):
        left = _TOKEN_LEFT.search(body[max(0, m.start() - 40):m.start()])
        right = _TOKEN_RIGHT.match(body[m.end():m.end() + 40])
        if not left or not right:
            continue
        if _HANGUL.search(left.group(1)) or _HANGUL.search(right.group(1)):
            hits.append(m.start())
    return hits

HERALD_PAT = re.compile(r'(아래 [두세네]|다음 [두세네]|다음과 같이|아래와 같이|다음 [가-힣]{0,4}가지)')
# 존칭 명령·요청조 — 기술 문서 기본형은 평서체 '합니다'
HONORIFIC_PAT = re.compile(r'([가-힣]십시오|[가-힣]세요|시기 바랍니다|하시면 됩니다|[가-힣]시길|받으신)')


def strip_code(h):
    """<code>/<pre> 안(경로·식별자·코드 예시)은 문체 판정 대상이 아니다."""
    return re.sub(r'<(code|pre)[^>]*>.*?</\1>', ' ', h, flags=re.S)


def strip_svg(h):
    """inline SVG 도식은 산문이 아니다 — 라벨 문구를 문체 축으로 재지 않는다.

    걷어내야 하는 이유가 하나 더 있다. SVG 의 <path>·<line> 은 아래 문단 정규식
    <p...>·<li...> 에 그대로 매치돼, 도식부터 그 뒤 첫 </p> 까지를 한 문단으로 삼킨다.
    2026-08-12 실측: 도식 4 개를 넣은 guides/developer/customizing.html 에서 4866 자
    가짜 문단이 생겨 "볼드 최대 10" 거짓 경고가 났다(SVG 를 걷어낸 실제 산문 최대는 3
    으로, 개정 전 원본과 같았다). 아래 태그 경계 정규식으로도 막지만, 도식 라벨을
    산문으로 세지 않는 것이 본래 의도다.
    """
    return re.sub(r'<svg[^>]*>.*?</svg>', ' ', h, flags=re.S)


def strip_tags(h):
    return re.sub(r'<[^>]+>', '', h)


def prose_text(raw):
    """md·txt 에서 산문만 남긴다.

    코드 블록·인라인 코드·표 행·헤딩·인용 표식은 문장이 아니다. 표를 남기면 셀이
    문장으로 잡혀 길이 분포가 무너지고(짧은 셀이 수백 개), 코드 블록을 남기면 그
    줄들이 장문으로 잡힌다 — 둘 다 리듬 판정을 정반대로 왜곡한다.
    """
    t = re.sub(r'^~~~.*?^~~~', ' ', raw, flags=re.S | re.M)
    t = re.sub(r'```.*?```', ' ', t, flags=re.S)
    t = re.sub(r'`[^`\n]+`', ' ', t)
    # md 안 raw HTML 은 산문이 아니다. 블록 태그 안을 통째로 걷어내고 남은 태그도 지운다
    # (지우지 않으면 `<p>단락 · 하나 · 둘</p>` 이 산문 밀도로 잡힌다).
    t = re.sub(r'<(script|style|svg|pre|code|table)[^>]*>.*?</\1\s*>', ' ', t,
               flags=re.S | re.I)
    t = re.sub(r'<[^>\n]{1,200}>', ' ', t)
    keep = []
    for line in t.split('\n'):
        st = line.strip()
        if not st or st.startswith(('|', '#', '>', '---', '===')):
            continue
        # 4칸(또는 탭) 들여쓰기는 md 의 코드 블록이다. 목록 항목의 이어지는 줄과
        # 헷갈리지 않게 목록 마커가 없는 줄에만 적용한다.
        if re.match(r'^(?: {4,}|\t)', line) and not re.match(r'^\s*(?:[-*+]|\d+\.)\s', line):
            continue
        if re.match(r'^\s*(?:[-*+]|\d+\.)\s+', line):
            # 목록 항목은 앞 문장에 이어붙이지 않는다. 항목은 대개 명사로 끝나 종결
            # 표지가 없어서, 빈 줄을 넣어 경계를 만들지 않으면 항목 여럿이 한 문장으로
            # 잡힌다(장문 비율이 부풀려져 리듬 판정이 뒤집힌다). 문단 안에서 줄바꿈으로
            # 이어지는 본문은 그대로 두어야 하므로, 경계는 목록 항목에만 넣는다.
            keep.append('')
        keep.append(re.sub(r'^\s*(?:[-*+]|\d+\.)\s+', '', line))
    return '\n'.join(keep)


def sentences(text):
    """한국어 종결·서양식 문장부호·줄 경계로 자른다. 10자 이하 조각은 문장으로 안 센다.

    줄 경계를 경계로 세는 이유. 마침표만 믿으면 "~있다:" 뒤에 줄로 늘어놓은 목록이
    앞 문장에 통째로 달라붙어 한 문장이 수백 자로 잡힌다(2026-09-14 실측:
    2026-04-03-es-migration-design.md 에서 목록 3줄이 장문 1개로 오인됐다). 그러면
    장문 비율이 부풀려져 리듬 판정이 정반대로 선다.
    """
    parts = re.split(r'(?<=[.!?])\s+|(?<=[다요음:])\n+|\n{2,}', text)
    return [x.strip() for x in parts if len(x.strip()) > 10]


def measure_prose(path):
    # 못 읽는 파일에서 예외를 던지면 배치가 그 자리에서 끊겨, 뒤 파일은 재지도 않은 채
    # "지적 0건"이 나온다. 읽기 실패는 결과로 보고한다 — 검사 안 됨은 통과가 아니다.
    try:
        raw = pathlib.Path(path).read_text(encoding='utf-8', errors='replace')
    except OSError as e:
        # `failed` 는 finding 과 등급이 다르다. finding 은 "재봤더니 이렇더라"라서
        # 설계상 비차단인데, 읽기 실패는 **재지 못한 것**이다. 둘을 같은 칸에 담으면
        # 못 읽은 파일이 지적 1건으로 세어지고 종료코드는 0 이 된다(검사 안 됨이 통과로
        # 찍히는 원래 증상이 그대로 돌아온다).
        return dict(path=path, profile='prose', sents=0, chars=0, rhythm_measured=False,
                    measured=False, failed=True, body_chars=0,
                    stdev=0.0, mean=0.0, long_ratio=0.0,
                    middot_d=0, bold_d=0, dash_d=0,
                    findings=[f"읽지 못했다 ({e.strerror}) — 검사 안 됨은 통과가 아니다"])
    body = prose_text(raw)
    sents = sentences(body)
    n = max(1, len(body))
    per10k = lambda c: c / (n / 10000)

    middot_d = per10k(len(middot_hits(body)))
    bold_d = per10k(len(re.findall(r'\*\*', body)) // 2)
    dash_d = per10k(body.count('—'))

    findings = []
    rhythm_measured = len(sents) >= MIN_SENTENCES
    if rhythm_measured:
        lens = [len(x) for x in sents]
        stdev = statistics.pstdev(lens)
        mean = statistics.mean(lens)
        long_ratio = 100 * sum(1 for x in lens if x >= LONG_SENT) / len(lens)
    else:
        stdev = long_ratio = 0.0
        mean = statistics.mean(len(x) for x in sents) if sents else 0.0

    # 밀도는 본문 길이로 나눈 값이라 짧은 글에서는 한 글자가 임계를 넘긴다(본문 99자에
    # 가운뎃점 하나면 만자당 101). 임계를 유도한 코퍼스도 같은 하한으로 걸렀으니,
    # 게이트도 같은 자리에서 판정을 멈춘다.
    measured = len(body) >= MIN_BODY_CHARS
    if measured and middot_d > LIMIT_MIDDOT_DENSITY:
        findings.append(f"가운뎃점 만자당 {middot_d:.0f} > {LIMIT_MIDDOT_DENSITY} — "
                        "나열을 점으로 압축하지 말고 문장으로 풀 것")

    return dict(path=path, profile='prose', sents=len(sents), chars=len(raw),
                body_chars=len(body), measured=measured, failed=False,
                rhythm_measured=rhythm_measured,
                stdev=round(stdev, 1), mean=round(mean, 1),
                long_ratio=round(long_ratio, 1), middot_d=round(middot_d),
                bold_d=round(bold_d), dash_d=round(dash_d), findings=findings)


def measure(path):
    s = pathlib.Path(path).read_text(encoding='utf-8')
    body = s.split('<article>', 1)[-1]

    # 코드·경로·예시는 문체 판정 대상이 아니다. 먼저 통째로 걷어내고 문단을 뽑는다
    # (걷어내지 않으면 여러 줄 코드 블록이 <p> 매칭을 넘어 잡혀 오검출이 난다).
    prose = strip_svg(strip_code(body))

    # 태그 경계를 박는다 — <path>·<line> 이 <p>·<li> 로 매치되지 않게(strip_svg 와 이중 방어)
    paras = re.findall(r'<p(?:\s[^>]*)?>(.*?)</p>', prose, re.S)
    lis = re.findall(r'<li(?:\s[^>]*)?>(.*?)</li>', prose, re.S)
    units = paras + lis
    heads = re.findall(r'<h[234][^>]*>(.*?)</h[234]>', prose, re.S)

    bolds = [len(re.findall(r'<b>', p)) for p in paras] or [0]
    dashed = [u for u in units if '—' in strip_tags(u)]
    herald = [u for u in units if HERALD_PAT.search(strip_tags(u))]
    # 괄호 안이 파일 경로·식별자면 부제가 아니라 대상 명시다(예: "② Entity (custom/entity/X.java)").
    def is_subtitle(h):
        if '—' in strip_tags(h).split('(')[0]:
            return True
        m = re.search(r'\(([^)]{10,})\)', h)
        return bool(m) and not re.search(r'[/.]', m.group(1))

    subtitled = [strip_tags(h).strip() for h in heads if is_subtitle(h)]

    middots = prose.count('·')
    emdashes = prose.count('—')
    honorifics = len(HONORIFIC_PAT.findall(strip_tags(prose)))

    tables = len(re.findall(r'<table', body))
    admons = len(re.findall(r'class="(?:note|warning|important)"', body))

    dash_ratio = len(dashed) * 100 // max(1, len(units))
    bold_avg = sum(bolds) / max(1, len(paras))

    findings = []
    if middots:
        findings.append(f"가운뎃점(·) {middots}개 — 나열은 쉼표로. 코드·경로 밖에서는 쓰지 않는다")
    if emdashes:
        findings.append(f"em dash(—) {emdashes}개 — 문장을 끊거나 쉼표·콜론으로. 코드 밖에서는 쓰지 않는다")
    if honorifics:
        findings.append(f"존칭 명령·요청조 {honorifics}건 — '하십시오/하세요/하시기 바랍니다'는 평서체 '합니다'로")
    if dash_ratio > LIMIT_DASH_RATIO:
        findings.append(f"대시(—) {dash_ratio}% > {LIMIT_DASH_RATIO}% — 부연을 문장으로 풀거나 지울 것")
    if bold_avg > LIMIT_BOLD_PER_PARA:
        findings.append(f"볼드 문단당 {bold_avg:.2f} > {LIMIT_BOLD_PER_PARA} — 다 강조하면 강조가 아니다")
    if max(bolds) > LIMIT_BOLD_MAX:
        findings.append(f"한 문단 볼드 최대 {max(bolds)} > {LIMIT_BOLD_MAX}")
    if len(herald) > LIMIT_HERALD:
        findings.append(f"예고 문장 {len(herald)}건 — 예고하지 말고 바로 쓸 것")
    if subtitled:
        findings.append(f"제목 부제 {len(subtitled)}건: {subtitled[:3]}")
    if tables + admons > len(paras):
        findings.append(f"표 {tables} + 안내 {admons} > 문단 {len(paras)} — 산문으로 될 것을 표로 밀지 말 것")

    return dict(path=path, paras=len(paras), units=len(units), dash_ratio=dash_ratio,
                middots=middots, emdashes=emdashes, honorifics=honorifics,
                bold_avg=round(bold_avg, 2), bold_max=max(bolds), herald=len(herald),
                tables=tables, admons=admons, findings=findings)


GUIDE_EXT = ('.html', '.htm')
PROSE_EXT = ('.md', '.txt', '.markdown')


def profile_of(path):
    """확장자로 프로파일을 고른다. 모르는 확장자는 조용히 재지 않는다.

    화이트리스트로 두는 이유. 기본을 prose 로 두면 `style_probe.py Foo.java` 가
    소스 코드를 산문으로 "측정"하고 그럴듯한 수치를 낸다. 재면 안 되는 것을 재는
    쪽이, 안 재고 말하는 쪽보다 나쁘다.
    """
    ext = pathlib.Path(path).suffix.lower()
    if ext in GUIDE_EXT:
        return 'guide'
    if ext in PROSE_EXT:
        return 'prose'
    return None


def main():
    args = sys.argv[1:]
    forced = None
    if args and args[0] == '--profile':
        if len(args) < 3 or args[1] not in ('guide', 'prose'):
            print("--profile 은 guide 또는 prose 이고 뒤에 파일이 와야 합니다.")
            return 2
        forced, args = args[1], args[2:]
    if not args:
        print(__doc__)
        return 2

    rc = 0
    for path in args:
        # `--profile` 은 프로파일을 고르는 것이지 "무엇이든 산문으로 보라"가 아니다.
        # forced 일 때 화이트리스트를 건너뛰면, 이 검사의 유일한 진입점(bin/prose-check)이
        # 항상 `--profile prose` 를 넘기므로 화이트리스트가 통째로 죽은 코드가 된다
        # (자바 소스가 산문 판정을 받고 "통과"로 찍혔다).
        prof = profile_of(path)
        if prof is not None and forced:
            prof = forced
        if prof is None:
            print(f"\n{path}")
            print(f"  건너뜀 — 모르는 확장자입니다. guide{GUIDE_EXT} 와 prose{PROSE_EXT} "
                  "만 잽니다(--profile 은 둘 중 어느 쪽으로 볼지만 고릅니다)")
            continue
        if prof == 'prose':
            r = measure_prose(path)
            print(f"\n{r['path']}")
            if not r.get('measured') and not r['findings']:
                print(f"  [prose] 본문 {r.get('body_chars', 0)}자 < {MIN_BODY_CHARS}자 "
                      "— 표본이 모자라 판정하지 않음(밀도는 짧은 글에서 한 글자로 튄다)")
                print("  판정 보류")
                continue
            if r.get('failed'):
                for f in r['findings']:
                    print(f"  ! {f}")
                rc = 2
                continue
            print(f"  [prose] {r['chars']:,}자(본문 {r['body_chars']:,}자), "
                  f"문장 {r['sents']}개, 평균 {r['mean']:.1f}자")
            if r['rhythm_measured']:
                print(f"  리듬(참고): 표준편차 {r['stdev']}, {LONG_SENT}자+ {r['long_ratio']}%")
            else:
                print(f"  리듬(참고): 문장 {r['sents']}개 < {MIN_SENTENCES}개라 내지 않음")
            print(f"  만자당 가운뎃점 {r['middot_d']}, 볼드 {r['bold_d']}, 대시 {r['dash_d']}(참고)")
        else:
            r = measure(path)
            print(f"\n{r['path']}")
            print(f"  [guide] 문단 {r['paras']}, 단위 {r['units']}, 표 {r['tables']}, 안내 {r['admons']}")
            print(f"  대시 {r['dash_ratio']}%, 볼드 평균 {r['bold_avg']}/최대 {r['bold_max']}, 예고문 {r['herald']}")
            print(f"  가운뎃점 {r['middots']}, em dash {r['emdashes']}, 존칭 {r['honorifics']}")
        if r['findings']:
            rc = max(rc, 1)
            for f in r['findings']:
                print(f"  ! {f}")
        else:
            print("  통과")
    return rc


if __name__ == '__main__':
    sys.exit(main())
