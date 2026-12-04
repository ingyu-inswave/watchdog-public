# 그림 — 완료 리포트 첫 화면의 그림 한 장

완료 리포트의 첫 화면은 판정 카드와 그 바로 아래 그림 한 장이다. 그림은 리포트를 만드는 세션(controller)이
그리고 `diff_report.py --figure <증거 자리>/figure.html` 로 넣는다. 도구는 넣을 때 검사만 하고 고치지 않는다.
설계 근거는 `docs/superpowers/specs/2026-10-10-report-figure-design.md`(#1004).

## 언제 그리나

- ②-2 독립 확인 결과를 받은 뒤, ④ 리포트를 만들기 전. ③ 상세와 함께 쓴다. 엇갈림을 고치면 그림도 다시 본다.
- 구현 subagent 에게 맡기지 않는다. 판정을 쓰는 자리가 그림도 쓴다.
- 빼는 경우: 그릴 메커니즘이 없는 판(문구만, 값 하나 바꾼 판). 화면 변경은 캡처 전후(`--compare`)가 이미
  그림이라, 그림이 캡처를 되풀이할 뿐이면 뺀다. 빼면 도구가 stderr 경고를 내지만 리포트는 난다.

## 그리는 규칙

1. 그림 하나에 주장 하나. `<figcaption>` 이 그 주장을 한 문장으로 말한다.
2. 이름이 아니라 메커니즘을 그린다. 화살표마다 동사를 붙인다.
3. 전후는 같은 그림 두 벌(`fig-before`, `fig-after`)로 그리고, 바뀐 선과 상자만 강조한다(`fig-hot`).
4. 상태는 모양과 색 둘 다로 나타낸다(채움과 테두리, 실선과 점선).
5. 판정 문장 속 숫자(「라벨 113개 → 0」)는 그림 안에 막대나 칸으로 그린다. 확인됨 a/n 과 추가·삭제는
   도구가 이미 그리니 되풀이하지 않는다.
6. 경우가 여럿이면 같은 작은 그림을 경우마다 되풀이한다.
7. 상자들이 여러 장비, 프로세스, 저장소에 걸쳐 돌면 상자 뒤에 장비 영역 띠를 깐다(아래 「장비 영역」).
   변경이 어느 장비에서 일어났는지가 첫눈에 보여야 「어디를 고쳤나」에 답한다. 한 프로세스 안의 흐름에는 깔지 않는다.

## 넣을 때 검사(걸리면 거절)

| 규칙 | 걸리는 것 |
|---|---|
| 1 형식 | `<figure>` 가 하나가 아님, `<figcaption>` 없음이나 `<figure>` 바로 아래가 아님, `<svg>` 에 `role="img"`·`aria-label`·`viewBox` 없음, figure 밖 내용, 닫히지 않은 태그와 짝 없는 끝 태그, svg 안의 HTML 글 꾸밈 태그(`<b>` `<br>` `<span>` 등), svg `<desc>` 안의 태그, 한 요소에 같은 속성 두 번 |
| 2 실행·외부 요소 | `<script>` `<iframe>` `<object>` `<embed>` `<link>` `<meta>` `<base>` `<form>` `<foreignObject>` `<image>`, SMIL 애니메이션(`<animate>` `<set>` `<animateMotion>` `<animateTransform>`), `on…=` 속성, `javascript:`, 허용 목록 밖의 태그와 속성, 주석·선언·CDATA·처리 지시(`<!-- -->` `<!DOCTYPE>` `<![CDATA[ ]]>` `<? ?>`), svg `<title>` 안의 `<` |
| 3 외부 참조 | `href` `xlink:href` `src` `srcset` `poster` `data` `formaction` `action` `background` 가 `#…` 가 아님, `xml:base` 속성, `url(` 이 `url(#…)` 가 아님, `clip-path` `mask` `marker-start` `marker-mid` `marker-end` 가 `none`·`url(#…)` 밖, 속성값 안의 역슬래시(`aria-…` 는 된다), `@import` |
| 4 스타일 | `<style>` 요소, `style=` 속성 |
| 5 색 | `fill` `stroke` `stop-color` `color` `flood-color` `lighting-color` 값이 `var(--…)` `none` `currentColor` `transparent` `url(#…)` 밖 |
| 6 이름 | `class`·`id` 가 `fig-` 로 시작하지 않음 |
| 7 크기 | 조각 150KB(UTF-8 바이트) 초과, `font-size` 14 미만이거나 숫자가 아님 |

고정 색을 막는 까닭: 다크에서 깨진다(#760 SYS-D 가 같은 사고였다). 스크립트를 막는 까닭: 관제소 열람 CSP 가
막아서 리포트 안에서 죽는다. 걸린 것은 첫 하나에서 멈추지 않고 한 번에 모두 알린다.

검사는 Python 파서로 하고 리포트는 조각을 글자 그대로 싣는다. 두 파서가 끝을 다르게 보는 구문은 검사를 지나
브라우저에서 실행될 수 있어서(`<!-->`, HTML 안의 CDATA, svg `<title>` 속 태그를 Chrome 에서 실측했다) 그런 구문은
뜻과 상관없이 거절한다. 주석이 필요하면 조각 밖에 적는다.

- viewBox 는 숫자 넷이다. 숫자는 `0-9` 와 소수점, 앞의 `-` 만 쓰고 구분은 공백(U+0020)이나 쉼표 하나다.
  줄바꿈·탭·앞뒤 공백은 안 된다(폰 폭 크기 규칙이 이 값을 글자 그대로 선택자로 쓴다). 폭과 높이는 0 보다 크다.
- 열린 태그는 모두 닫는다. 캡션에서 `</b>` 하나를 빠뜨리면 그림 아래 리포트 전체가 굵은 글이 된다.
  `<br>` 은 닫지 않는다.
- `<rect/>` 처럼 스스로 닫는 표시는 svg 도형 자리에서만 통한다. 캡션의 `<b/>` 는 브라우저가 열린 채로 둔다.
- svg `<title>`·`<desc>` 에는 글만 쓴다. 브라우저가 두 요소의 속을 HTML 로 읽어서, 그 안의 `<rect/>` 는 열린
  채로 남고 그림 뒤 리포트 전체가 desc 안으로 사라진다. 그래서 둘 다 안에 태그를 두면 거절하고, `<title>` 은
  `<` 자체를 거절한다(`&lt;` 도 거절된다).

### 허용 태그와 속성

금지 목록은 빠뜨린 것(`<img srcset>`, `cursor="url(…)"` 같은 것)을 못 막아서, 검사는 태그도 속성도 허용 목록
방식이다. 목록 밖은 모두 규칙 2 로 거절한다. 허용 태그는 다음과 같다(`diff_report.py` 의 `_FIG_ALLOWED`).

- 감싸개와 글: `figure` `figcaption`, 그리고 캡션 안의 인라인 `b` `strong` `em` `i` `code` `span` `br` `small` `sub` `sup`
- SVG 구조: `svg` `g` `defs` `title` `desc` `symbol` `use` `marker` `pattern` `clipPath` `mask` `a`
- SVG 도형: `rect` `circle` `ellipse` `line` `polyline` `polygon` `path`
- SVG 글자: `text` `tspan` `textPath`
- SVG 그라디언트: `linearGradient` `radialGradient` `stop`

허용 속성(`_FIG_ATTRS_OK`)은 `id` `class` `role` `aria-…` `href`, 좌표와 크기(`x` `y` `width` `height` `d`
`points` `transform` `viewBox` 등), 글자(`font-size` `font-weight` `text-anchor` `dominant-baseline` 등), 칠과 선
(`fill` `stroke` `stroke-width` `stroke-dasharray` `opacity` 등), 마커·그라디언트·패턴 속성(`refX` `refY`
`markerWidth` `orient` `offset` `gradientUnits` 등)이다. `cursor` `filter` `ping` `src` 는 목록 밖이다.

목록에 없는 요소나 속성(예: `filter` 요소와 속성)을 쓰고 싶으면 거절당한다. 그때는 그림을 그것 없이 바꾸거나,
그것이 스크립트·외부 참조·색 우회 길이 아님을 따져 본 뒤 `_FIG_ALLOWED`·`_FIG_ATTRS_OK` 에 더한다.
세션이 도구를 우회해 조각을 고치지 않는다.

## 키트

| 클래스 | 모양 |
|---|---|
| `fig-node` | 상자(카드 바탕, 흐린 선) |
| `fig-edge` | 선(흐린 선, 채움 없음) |
| `fig-hot` | 바뀐 경로(강조색, 굵게) — `fig-edge` 와 함께 |
| `fig-before` / `fig-after` | 전 판(빨강 옅은 바탕) / 후 판(초록 옅은 바탕) |
| `fig-add` / `fig-del` | 생긴 것 / 없어진 것(채움) |
| `fig-risk` | 위험(노랑 옅은 바탕) |
| `fig-label` / `fig-muted` | 글자 / 흐린 글자 |
| `fig-bar` | 막대(강조색) |

표현 속성으로 색을 줄 때는 토큰만: `var(--fg)` `var(--muted)` `var(--accent)` `var(--ok)` `var(--bad)`
`var(--warn)` `var(--add-bg)` `var(--del-bg)` `var(--warn-bg)` `var(--card)` `var(--bg)` `var(--line)`.
선 색으로 `var(--line)` 은 쓰지 마라 — 밝은 바탕에서 1.4:1 이라 안 보인다. 단색으로 채운 키트 도형(`fig-add`
`fig-del` `fig-bar`) 위에는 글자를 얹지 마라 — 글자 대비가 2.15~3.11:1 로 4.5:1 에 못 미친다. 글자는 도형
옆에 둔다. 키트 클래스의 색은 표현 속성보다 이긴다(CSS 가 표현 속성을 덮는다) — 색을 직접 줄 요소엔 색을 가진
키트 클래스를 달지 마라.

크기: viewBox 폭은 720 이하(권고 — 검사는 안 한다), 글자는 14 이상. 넓은 화면에선 viewBox 폭 그대로(글자
14px), 폭 700px 이하에선 칸이 가로로 밀리고 svg 는 viewBox 폭 × 0.86 아래로 줄지 않는다(글자 12px 이상).

## 장비 영역

영역 하나에 띠 하나를 상자보다 먼저 그린다. 옅은 바탕, 점선 테두리, 왼쪽 위에 영역 색의 이름표다. 영역은 요청이
가는 방향대로 왼쪽에서 오른쪽에 둔다(클라이언트 먼저, DB 끝). 저장소는 DB 영역 안에 원통으로 그린다. 각 상자가
어느 영역에서 도는지는 설계 문서나 코드로 확인한다. 규칙 4·5 때문에 키트 클래스 없이 표현 속성과 토큰으로 칠한다
(`<style>` 도 `color-mix()` 도 못 쓴다). 같은 규칙의 HTML 페이지판은 `~/.claude/skills/visual-explainer/zones.md`
다 — 영역 이름과 순서는 같고, 토큰만 이 리포트의 것이다.

| 영역 | `fill` | `stroke`·이름표 `fill` |
|---|---|---|
| 클라이언트(단말 PC, 브라우저) | `var(--hunk)` | `var(--accent)` |
| 네트워크 장비(LB, 프록시) | `var(--warn-bg)` | `var(--warn)` |
| 서버 노드(WAS) | `var(--card)` | `var(--muted)` |
| 클러스터·그리드 | `var(--ok-bg)` | `var(--ok)` |
| DB·저장소 | `var(--none-bg)`, 원통 모양 | `var(--muted)` |

```html
<rect x="8" y="8" width="150" height="184" rx="6" fill="var(--hunk)" stroke="var(--accent)" stroke-width="1.25" stroke-dasharray="5 4"/>
<text x="18" y="30" font-size="14" font-weight="600" fill="var(--accent)">클라이언트</text>
<path class="fig-node" d="M596 80 V128 A46 8 0 0 0 688 128 V80"/><ellipse class="fig-node" cx="642" cy="80" rx="46" ry="8"/>
```

띠에는 키트 클래스를 달지 않는다(키트 클래스의 색이 표현 속성을 이긴다). 바뀐 경로의 `fig-hot` 이 강조색을 쓰니,
클라이언트 띠의 `var(--accent)` 와 겹쳐 보이면 그 그림에서는 클라이언트 테두리를 `var(--muted)` 로 낮춘다.

## 뼈대

```html
<figure>
  <svg role="img" aria-label="전과 후 경로" viewBox="0 0 720 220">
    <defs><marker id="fig-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto">
      <path d="M0 0 L10 5 L0 10 z" fill="var(--muted)"/></marker></defs>
    <text class="fig-label" x="10" y="24" font-size="14">전</text>
    <rect class="fig-node fig-before" x="10" y="36" width="150" height="44" rx="6"/>
    <text class="fig-label" x="24" y="64" font-size="14">요청</text>
    <path class="fig-edge" d="M160 58 L300 58" marker-end="url(#fig-arrow)"/>
    <text class="fig-muted" x="180" y="50" font-size="14">넘긴다</text>
    <text class="fig-label" x="10" y="134" font-size="14">후</text>
    <rect class="fig-node fig-after" x="10" y="146" width="150" height="44" rx="6"/>
    <path class="fig-edge fig-hot" d="M160 168 L300 168" marker-end="url(#fig-arrow)"/>
  </svg>
  <figcaption>요청이 거치는 길이 하나 줄었다.</figcaption>
</figure>
```

## 그린 뒤

리포트 첫 화면을 1280px 과 390px, 밝은 모드와 어두운 모드로 찍어 눈으로 본다. 검사기는 글자 겹침을 못 잡는다.
