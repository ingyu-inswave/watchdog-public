"""경로 규칙 — 저장소 안 상대 경로의 정규형 검사와 내어 줄 수 있는 파일 타입 표(이슈 #2294 판 B 3.1).

`codeview` 가 들고 있던 규칙을 화면이 없는 이 모듈로 내렸다. 리포트 묶음(`issue_report.bundle_rel`·`read_asset`)이
같은 규칙을 쓰는데, `codeview` 를 import 하면 화면(`ui`)까지 딸려 와 팀 서버(`server/`)가 저장 몫만 싣지 못한다.
`codeview` 는 여기 이름을 그대로 다시 내보낸다(`codeview.norm_path` 등을 부르는 곳은 그대로 산다).

`NotFound` 는 `gitlog.NotFound` 와 같은 클래스다 — `gitlog` 가 이것을 가져다 쓴다. 표준 라이브러리만 쓴다."""
import posixpath


class NotFound(Exception):
    """repo 키·rev·경로가 해석되지 않는다 — 404 갈래."""


IMAGE_TYPES = {"png": "image/png", "gif": "image/gif", "jpg": "image/jpeg",
               "jpeg": "image/jpeg", "svg": "image/svg+xml", "ico": "image/x-icon",
               "webp": "image/webp"}

# 미리보기(`…/preview/<path>`, 이슈 #368)가 내는 content-type. HTML 본체만이 아니라
# **그 문서가 부르는 옆 파일**(css·js·폰트·이미지)도 같은 라우트로 나가므로 여기
# 한 표로 모은다 — **표에 없으면 미리보기 자체를 안 낸다**(`codeview.render_preview` 가 404).
# 표 안이라도 `nosniff` 가 함께 나가 타입 추측을 막는다. 리포트 묶음도 이 표 밖은 받지도 내지도 않는다.
PREVIEW_TYPES = dict(IMAGE_TYPES,
                     html="text/html; charset=utf-8", htm="text/html; charset=utf-8",
                     css="text/css; charset=utf-8",
                     js="text/javascript; charset=utf-8",
                     mjs="text/javascript; charset=utf-8",
                     json="application/json; charset=utf-8",
                     map="application/json; charset=utf-8",
                     xml="application/xml; charset=utf-8",
                     txt="text/plain; charset=utf-8",
                     csv="text/csv; charset=utf-8",
                     woff="font/woff", woff2="font/woff2",
                     ttf="font/ttf", otf="font/otf", eot="application/vnd.ms-fontobject")


def norm_path(sub):
    """`a/./b`·`a//b`·`./a` 처럼 정규화하면 달라지는 경로는 **일부러 404** 다
    (fail-closed, 위생 9) — 받아서 고쳐 주면 같은 파일에 URL 이 여럿 생기고 그
    다름이 검증을 우회하는 길이 된다. 뷰어 링크는 전부 `codeview.url()` 이 만드니 정규형이다.
    끝 `/` 하나만은 받아 준다(`rstrip("/")` 비교) — 디렉터리 링크 관행이라 우회 길이 아니다."""
    sub = sub or ""
    if not sub:
        return ""
    if "\0" in sub or sub.startswith("/"):
        raise NotFound("허용되지 않는 경로")
    p = posixpath.normpath(sub)
    if p != sub.rstrip("/") or p == ".." or p.startswith("../") or p == ".":
        raise NotFound("허용되지 않는 경로: " + sub[:60])
    return p


def _ext(path):
    base = path.rsplit("/", 1)[-1]
    return base.rsplit(".", 1)[-1].lower() if "." in base else ""
