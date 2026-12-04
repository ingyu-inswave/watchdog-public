"""개인 모드 `/merge` HTML 골든 정규화 (이슈 #1161 P5 Task 0).

골든 `tests/fixtures/merge_page_personal.html` 은 이 함수를 거친 본이다. 이후 태스크는 같은
함수를 한 번 더 건 뒤 골든과 바이트 비교한다(「개인 모드 `/merge` 불변」). 그 골든은 사본 콘솔에서 떠서 사이트·
플러그인·DB 글자가 섞여 pytest 가 다시 못 만든다 — pytest 의 불변 그물은 같은 함수를 거쳐 테스트 안에서 뜬
`tests/fixtures/merge_page_personal_unit.html`(`tests/test_merge_page_team.py`)이다(preflight F13).

바꾸는 것(휘발 글자만 `__T__` 로):
- 쓰기 토큰: `data-token="…"`, 숨은 입력 `name="token" value="…"`, 그리고 그 토큰 값이 다른
  자리에 박힌 모든 곳(페이지가 data-token 에서 읽은 값을 전역 치환한다)
- CSP nonce: `nonce="…"`
- 사설 IP(`192.168.x.x`·`10.x.x.x`·`172.16-31.x.x`): `__IP__` — 플러그인이 박은 빌드 서비스 주소가
  발행 트리 개인 리터럴 그물(`test_personal_literals`)에 걸리지 않게 한다
- ISO 일시(`2026-10-20T09:00:00`, `2026-10-20 09:00`)와 시:분(:초) 시각
- 자산 지문(`/assets/shell.3dcfbc53e9b8.css` 의 12자 16진): `__H__` — CSS·JS 를 고칠 때마다 바뀌는 글자라 화면
  불변과 무관하다(preflight F13)
- 드로어 바로가기 주소(`target="_blank"` 로 여는 `ditem` 의 href): `__URL__` — site.toml `[[links]]` 와 플러그인
  `reg.link` 가 정하는 사이트 값이라 머신·사이트마다 갈린다(#2110: 빌드 실행 서비스 주소가 사내 IP 에서 팀
  사이트 주소로 바뀌어 골든이 깨졌다). 이름·단축키는 그대로 잰다
- 머지 진행 띠가 박는 서버 시각(`data-mpnow="1795997119"`, epoch 초)과 경과 기준(`data-mpel`): `__T__`(#2110)
"""
import re

_TOKEN_ATTR = re.compile(r'(data-token=")([^"]*)(")')
_TOKEN_INPUT = re.compile(r'(name="token" value=")([^"]*)(")')
_NONCE = re.compile(r'(nonce=")([^"]*)(")')
_ISO = re.compile(r'\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?')
_PRIV_IP = re.compile(r'\b(?:10|192\.168|172\.(?:1[6-9]|2\d|3[01]))(?:\.\d{1,3}){2,3}\b')
_CLOCK = re.compile(r'(?<![\d:.])\d{1,2}:\d{2}:\d{2}(?![\d:])')
_ASSET_HASH = re.compile(r'\.[0-9a-f]{12}\.(js|css|webmanifest)\b')
_MP_EPOCH = re.compile(r'(data-mp(?:now|el)=")[\d.]+(")')
_EXT_LINK = re.compile(r'(<a class="ditem sub(?: tfold)?" href=")([^"]*)(" target="_blank")')


def normalize(html: str) -> str:
    """휘발 글자를 `__T__` 로 바꾼 HTML 을 돌려준다(결정적 — 같은 입력은 같은 출력)."""
    tokens = {m.group(2) for m in _TOKEN_ATTR.finditer(html)}
    tokens |= {m.group(2) for m in _TOKEN_INPUT.finditer(html)}
    for t in sorted(tokens, key=len, reverse=True):
        if len(t) >= 8:  # 빈 값·짧은 값은 전역 치환하면 본문을 망친다
            html = html.replace(t, "__T__")
    html = _TOKEN_ATTR.sub(r"\1__T__\3", html)
    html = _TOKEN_INPUT.sub(r"\1__T__\3", html)
    html = _NONCE.sub(r"\1__T__\3", html)
    html = _MP_EPOCH.sub(r"\1__T__\2", html)
    html = _EXT_LINK.sub(r"\1__URL__\3", html)   # IP 가리기보다 먼저 — 주소째 가린다
    html = _PRIV_IP.sub("__IP__", html)
    html = _ISO.sub("__T__", html)
    html = _ASSET_HASH.sub(r".__H__.\1", html)
    return _CLOCK.sub("__T__", html)
