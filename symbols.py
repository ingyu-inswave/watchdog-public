"""symbols — 스냅샷 심볼 색인(이슈 #346).

`ctags` 가 없는 머신이라 rg 정규식으로 뽑는다. 정확도는 선언 꼴까지다 —
정의/참조를 가르지 않고 호출 관계도 모른다(spec §5 밖).

**색인은 스냅샷 트랜잭션 안에서 만든다**(`codecache.snapshot` 의 `os.rename`
직전). 그래서 반쯤 만들어진 색인이 보일 창이 없다.

읽는 쪽은 `load()` + `Index.find()` 다 — 3단(접두 > CamelCase 약어 > 부분수열)
이고 단 번호가 순위를 지배한다(spec D3).

**rg 가 실패하면 예외를 낸다**(`SymbolsError`). 빈 레인으로 삼키면 반쪽 색인이
멀쩡한 `.symbols` 로 남아 `load()` 가 "색인 없음" 안내조차 못 내고, 색인 내용이
질의가 아니라 그때의 파일 권한에 좌우된다(spec D1 — 실패하면 스냅샷 자체가
실패한다).

**상속 레인 `E`(이슈 #749, 명세 §7.7)** — Java 선언 줄의 `extends`·`implements`
뒤 이름을 `(부모, "E", 경로, 줄)` 로 같은 파일에 둔다. `load()` 가 읽을 때 따로
떼어(`Index.inherit`) `Index.rows` 에는 안 넣는다 — 검색의 심볼 갈래·아웃라인·정의
카드는 `rows` 만 보므로 결과가 그대로다. 색인 첫 줄은 판 표지(`MARK`)이고, 표지가
없는 옛 색인은 추적이 처음 읽을 때 `ensure()` 가 한 번 다시 짓는다.
"""
import bisect
import collections
import os
import re
import subprocess
import threading

SYMBOLS_NAME = ".symbols"
SCREEN_ID_MAX_FILES = 10      # 이 수 이상 화면에 나오는 id 는 자동 생성으로 보고 뺀다
RG = "/usr/bin/rg"
TIMEOUT_SEC = 30              # 색인은 155ms(spec §1.2)·스냅샷 예산은 1~3초 — 120 은 40배였다(위생 20)


class SymbolsError(RuntimeError):
    """색인 만들기가 실패했다 — 반쪽 색인 대신 예외로 낸다(spec D1)."""


# (glob, 정규식, 종류). rg 는 이름 자리를 잡는 캡처가 하나여야 한다 —
# `-r '$N'` 대신 우리가 파싱한다(`-o` 로 잘라 오면 줄 번호가 붙는다).
_LANES = (
    ("*.java", r"^\s*(?:public|private|protected)?\s*(?:static\s+)?(?:final\s+)?"
               r"(?:abstract\s+)?(?:class|interface|enum|record)\s+([A-Z][A-Za-z0-9_]*)", "T"),
    ("*.java", r"^\s+(?:public|private|protected)\s+[\w<>\[\],\s]+?\s+([a-z]\w*)\s*\(", "M"),
    ("*.js", r"^\s*(?:export\s+)?(?:async\s+)?function\s+(\w+)", "F"),
    ("*.js", r"^\s*(?:export\s+)?(?:const|let|var)\s+(\w+)\s*=\s*(?:async\s*)?\(", "F"),
    ("*.py", r"^\s*(?:async\s+)?(?:class|def)\s+(\w+)", "D"),
)
_SCREEN_ID = r'id="([A-Za-z_][\w.-]{2,60})"'
# 화면 파일은 WebSquare 이름공간 선언으로 가린다. id 히트에서 역산하면 id 가 없는
# 화면을 놓치고(실측 672 중 46 — sha b887462794 git archive, 2026-09-05. 669 는
# 작업 트리 rg 가 .gitignore 에 가려 3건을 뺀 값이었다) 화면이 아닌 설정 XML
# (`.run/*.run.xml`, `liberty-server.xml`)이 화면으로 섞인다 — spec §3.1 은 `rg -l` 을 따로 돌린다.
_SCREEN_FILE = r"xmlns:w2="

_COMMON = ("--no-heading", "--color", "never", "--null", "--hidden",
           "-g", "!/" + SYMBOLS_NAME, "-g", "!/.files")

# 판 표지(이슈 #749) — 색인 첫 줄. **줄 칸이 숫자가 아니다** — 옛 `load` 는
# `parts[3].isdecimal()` 에서 이 줄을 건너뛰므로 배포본이 새 색인을 읽어도 표지가
# 심볼로 새지 않는다. 표지가 없거나 판이 다르면 옛 색인이다(`ensure` 가 다시 짓는다).
MARK = ("#symbols", "V", "", "v2")

# 상속 레인(E) 의 줄 고르기. 이름은 rg 캡처가 아니라 `_parents` 가 뽑는다 — 한 줄에
# 부모가 여럿(`implements A, B`)이라 캡처 하나로는 못 담는다. 선언 줄은 **T 레인과 같은
# 머리**다 — 그 줄엔 늘 T 행이 서므로 자식(그 줄 이하의 가장 가까운 T)이 그 줄의 타입이
# 된다. 머리가 다르면(`@Ann class X implements Y`) T 가 그 줄을 놓쳐 자식이 위쪽 다른
# 타입으로 잘못 붙는다 — 그래서 그런 줄은 E 도 안 낸다. 둘째 갈래는 `extends`·
# `implements` 로 시작하는 이어진 줄(여러 줄 선언)이다.
_INHERIT = (r"(?:" + _LANES[0][1] + r".*\b(?:extends|implements)\b)"
            r"|^\s*(?:extends|implements)\b")
_GENERIC = re.compile(r"<[^<>]*>")
_INHERIT_KW = re.compile(r"\b(extends|implements|permits)\b")
_DOTTED = re.compile(r"\s*([A-Za-z_$][\w$]*(?:\s*\.\s*[A-Za-z_$][\w$]*)*)\s*")


def _run(root, args, lane):
    """rg 를 돌려 stdout(bytes) 을 낸다. 실패는 전부 `SymbolsError`."""
    try:
        p = subprocess.run([RG] + args, cwd=root, capture_output=True,
                           timeout=TIMEOUT_SEC)
    except FileNotFoundError:
        raise SymbolsError(f"rg 가 없다({RG}) — 이 머신에 ripgrep 을 설치하라") from None
    except subprocess.TimeoutExpired:
        raise SymbolsError(f"rg 가 {TIMEOUT_SEC}초 안에 안 끝났다 — 레인 {lane}") from None
    if p.returncode not in (0, 1):        # 1 = 히트 없음(정상)
        # rc=2 는 정규식 오류만이 아니다 — 파일 하나가 안 읽혀도 2 다(rg 14.1.1
        # 실측: 히트를 찍고도 2). 그 레인을 통째로 버리면 색인이 환경에 좌우된다.
        err = p.stderr.decode("utf-8", "replace").strip().splitlines()
        first = (err or ["?"])[0][:160]
        raise SymbolsError(f"rg rc={p.returncode} · 레인 {lane} · {first}")
    return p.stdout


def _rg(root, glob, pattern):
    """`경로\\x00줄:본문` 을 낸다. 경로 안의 `:` 가 히트를 버리지 않게 `--null`."""
    out = _run(root, ["-n"] + list(_COMMON) + ["-g", glob, "-e", pattern, "--", "."],
               glob)
    return out.decode("utf-8", "replace").splitlines()


def _rg_files(root, glob, pattern):
    """`rg -l` — 패턴이 든 파일 경로만 낸다. `--null` 이라 NUL 로 끊는다."""
    out = _run(root, ["-l"] + list(_COMMON) + ["-g", glob, "-e", pattern, "--", "."],
               glob + " (-l)")
    paths = []
    for p in out.decode("utf-8", "replace").split("\x00"):
        p = p.strip("\n")
        if not p:
            continue
        paths.append(p[2:] if p.startswith("./") else p)
    return paths


def _split(lines):
    """`경로\\x00줄:본문` 줄들 → `(경로, 줄 번호 문자열, 본문)`. 모양이 틀린 줄은 버린다."""
    for raw in lines:
        path, sep, rest = raw.partition("\x00")
        if not sep:
            continue
        num, _s, text = rest.partition(":")
        if not num.isdecimal():
            continue
        yield (path[2:] if path.startswith("./") else path), num, text


def _parse(lines, pattern, kind):
    rx = re.compile(pattern)
    out = []
    for path, num, text in _split(lines):
        # 한 줄에 여럿이 있으면 전부 집는다 — `search` 로는 첫 개만 남아
        # 한 줄짜리 화면 XML(`<w2:grid id="a"/><w2:input id="b"/>`)의 뒤쪽
        # id 가 통째로 사라진다. 코드 레인은 `^` 로 묶여 있어 어차피 한 개다.
        for m in rx.finditer(text):
            out.append((m.group(1), kind, path, num))
    return out


def _parents(text):
    """선언 줄 한 줄 → 부모 이름들(점 뒤 단순 이름, 나온 순서, 중복 없음).

    주석을 떼고 제네릭 괄호를 안쪽부터 벗긴 뒤 `{` 앞만 본다 — `class A<T extends B>`
    의 `B` 는 부모가 아니다. `permits`(sealed) 뒤는 자식 목록이라 버린다. 목록 항목은
    이름 하나로 **꽉 차야** 한다 — 줄을 넘긴 제네릭 메서드(`extends Foo> void bar()`)
    처럼 이름 뒤에 무언가 붙은 항목은 부모가 아니다."""
    t = re.sub(r"/\*.*?\*/", " ", text.split("//", 1)[0]).split("/*", 1)[0]
    prev = None
    while prev != t:
        prev, t = t, _GENERIC.sub(" ", t)
    parts = _INHERIT_KW.split(t.split("{", 1)[0])
    out = []
    for i in range(1, len(parts) - 1, 2):
        if parts[i] == "permits":
            continue
        for item in parts[i + 1].split(","):
            m = _DOTTED.fullmatch(item)
            if m:
                name = re.sub(r"\s+", "", m.group(1)).rsplit(".", 1)[-1]
                if name not in out:
                    out.append(name)
    return out


def _inherit_rows(root):
    """상속 레인 — `(부모, "E", 경로, 줄)`. 자식은 적지 않는다: 같은 파일에서 그 줄
    이하의 가장 가까운 T 행이 자식이다(`Index._inherit_maps`, 명세 §7.7)."""
    rows = []
    for path, num, text in _split(_rg(root, "*.java", _INHERIT)):
        rows += [(name, "E", path, num) for name in _parents(text)]
    return rows


def _screen_rows(root):
    """화면 id(`S`) 와 화면 파일(`X`). id 는 파일 수 문턱으로 거른다.

    화면 파일 목록이 먼저다 — id 는 그 목록 안에서만 화면 id 로 친다.
    """
    screens = set(_rg_files(root, "*.xml", _SCREEN_FILE))
    rows = [r for r in _parse(_rg(root, "*.xml", _SCREEN_ID), _SCREEN_ID, "S")
            if r[2] in screens]
    seen = collections.defaultdict(set)
    for name, _k, path, _n in rows:
        seen[name].add(path)
    kept = [r for r in rows if len(seen[r[0]]) < SCREEN_ID_MAX_FILES]
    kept += [(os.path.basename(p), "X", p, "1") for p in sorted(screens)]
    return kept


def may_index(path, text):
    """이 파일이 색인에 오를 만한가 — 레인이 보는 확장자이거나 화면 파일이다. 저장소를 풀지 않은 화면이 아웃라인 자리를 둘지 정한다."""
    return any(path.endswith(glob[1:]) for glob, _p, _k in _LANES) or (path.endswith(".xml") and _SCREEN_FILE in text)


def build(root, out=None):
    """`root/.symbols`(또는 `out`)를 쓰고 행 수를 낸다(표지 줄은 안 센다). 레인이
    하나라도 실패하면 예외. 첫 줄은 판 표지(`MARK`)다 — 정렬 밖이라 늘 머리에 선다.
    `out` 은 `ensure` 가 옛 색인을 원자적으로 갈 때 쓰는 임시 자리다."""
    rows = []
    for glob, pattern, kind in _LANES:
        rows += _parse(_rg(root, glob, pattern), pattern, kind)
    rows += _inherit_rows(root)
    rows += _screen_rows(root)
    rows.sort(key=lambda r: (r[0].lower(), r[2], int(r[3])))
    body = "\x1f".join(MARK) + "\n" + "".join("\x1f".join(r) + "\n" for r in rows)
    with open(out or os.path.join(root, SYMBOLS_NAME), "w", encoding="utf-8") as f:
        f.write(body)
    return len(rows)


# --- 3단 매처 -----------------------------------------------------------------

# `codecache.Q_MAX` 와 같은 값(200)이다. import 로 잇지 않는 이유는 순환이라
# 그렇다 — `codecache` 가 `symbols` 를 먼저 부른다.
Q_MAX = 200
Hit = collections.namedtuple("Hit", "name kind path line tier")


# 약어 단에서 질의 글자 사이를 메울 수 있는 글자 = 옛 정규식의 `[a-z0-9_]`.
_GAP_CHARS = frozenset("abcdefghijklmnopqrstuvwxyz0123456789_")


def _abbrev_hit(name, q):
    """`CSES` 가 `ClusterSseEmitterService` 에 걸리나 — 두 손가락 선형 훑기.

    받는 말은 옛 정규식(`C[a-z0-9_]*S[a-z0-9_]*…` + `match`)과 같다: 첫 글자는
    이름 머리에 붙고, 이어지는 질의 글자 사이는 전부 `[a-z0-9_]` 여야 한다.

    **정규식으로 안 짜는 이유가 spec D3(백트래킹 방어)의 알맹이다.** 질의를
    이스케이프해 조립하는 것만으로는 방어가 이름뿐이다 — 양자(`*`)가 N 개 이어진
    꼴이고 `re` 는 메모가 없어, 질의 글자가 m 번 반복된 이름에 실패하면 2^m 갈래를
    돈다(수리 전 실측: m=16 12ms · m=18 47ms · m=20 188ms, 두 칸마다 4배. 3단은
    1·2단이 빌 때만 도는데 그런 질의가 정확히 이 꼴이라 전 행을 훑는다).

    각 질의 글자를 **닿을 수 있는 가장 이른 자리**에 놓는 게 정확하다 — 더 뒤의
    자리는 그 이른 자리에서 클래스 글자만 거쳐 닿으므로, 이른 자리를 잡아도 남은
    질의가 갈 곳이 줄지 않는다. 그래서 결과 집합은 정규식판과 같다.
    """
    if not name.startswith(q[0]):
        return False
    i = 1
    for c in q[1:]:
        while i < len(name) and name[i] != c and name[i] in _GAP_CHARS:
            i += 1
        if i >= len(name) or name[i] != c:
            return False
        i += 1
    return True


def _subseq_hit(name_low, q_low):
    """부분수열(대소문자 무시). 옛 `.*?` 정규식과 받는 말이 같고 백트래킹이 없다 —
    부분수열은 글자마다 가장 이른 자리를 집는 탐욕이 정확하다. 자리 찾기는 C 쪽
    `str.find` 라 이름 길이에 선형이다."""
    i = 0
    for c in q_low:
        i = name_low.find(c, i)
        if i < 0:
            return False
        i += 1
    return True


class Index:
    def __init__(self, rows, inherit=(), version=""):
        self.rows = rows          # [(name, kind, path, line)] — 상속 행(E)은 없다
        # 소문자 열을 한 번만 만든다 — 1단·3단이 질의마다 행 수만큼 `name.lower()`
        # 를 되풀이했다(28,061행 × 타이핑마다, 위생 25). rows 와 같은 순서·길이다.
        # 이미 소문자인 이름은 같은 객체를 쓴다(이슈 #20670).
        self.low = [n if (lo := n.lower()) == n else lo for n in (r[0] for r in rows)]
        self.inherit = list(inherit)   # [(부모, "E", 경로, 줄)] — load 가 뗀 상속 행(이슈 #749)
        self.version = version         # 판 표지의 판(`MARK[3]`) — 옛 색인은 ""
        # 추적이 처음 부를 때 한 번 짓는 표(이 객체는 `_LOADED` 가 요청 사이에 들고 있다).
        # 여러 스레드가 동시에 지어도 같은 값을 같은 자리에 쓸 뿐이라 잠그지 않는다.
        self._names = self._decl = self._maps = None

    def _by_name(self):
        """이름 → 행(정확 일치 조회용)."""
        if self._names is None:
            d = collections.defaultdict(list)
            for r in self.rows:
                d[r[0]].append(r)
            self._names = d
        return self._names

    def _decls(self):
        """경로 → (타입 선언 줄 번호들, 이름들) — T 행만, 줄 순. 둘은 같은 순서와 길이다."""
        if self._decl is None:
            by = collections.defaultdict(list)
            for n, k, p, ln in self.rows:
                if k == "T":
                    by[p].append((int(ln), n))
            for v in by.values():
                v.sort()
            self._decl = {p: ([ln for ln, _n in v], [n for _ln, n in v]) for p, v in by.items()}
        return self._decl

    def _inherit_maps(self):
        """(부모 → 자식 선언들, (경로, 줄) → 부모 이름들). E 행의 자식은 같은 파일에서
        그 줄 이하의 가장 가까운 T 행이다(명세 §7.7) — 여러 줄 선언의 이어진 줄도
        그 선언의 타입에 붙는다. 위에 T 가 없는 E 행은 버린다."""
        if self._maps is None:
            kids, ups = collections.defaultdict(list), collections.defaultdict(list)
            for parent, _k, p, ln in self.inherit:
                kid = self.decl_at(p, int(ln))
                if kid is None:
                    continue
                if kid not in kids[parent]:
                    kids[parent].append(kid)
                if parent not in ups[(p, kid.line)]:
                    ups[(p, kid.line)].append(parent)
            self._maps = (kids, ups)
        return self._maps

    def exact(self, name, kinds=None):
        """이름이 **정확히** 같은 행(대소문자 구분) — 추적(이슈 #749)의 정의·구현·상위.
        `find` 는 접두·약어·부분수열까지 내고 상한이 있어 이 일에 못 쓴다. 경로 → 줄 순."""
        keep = set(kinds) if kinds else None
        out = [Hit(n, k, p, ln, 0) for n, k, p, ln in self._by_name().get(name, ())
               if keep is None or k in keep]
        out.sort(key=lambda h: (h.path, int(h.line)))
        return out

    def types_in(self, path):
        """한 파일의 타입 선언(T) — 줄 순."""
        lines, names = self._decls().get(path, ((), ()))
        return [Hit(n, "T", path, str(ln), 0) for ln, n in zip(lines, names)]

    def decl_at(self, path, line):
        """그 줄을 품는 타입 — 같은 파일에서 그 줄 이하의 가장 가까운 T. 없으면 None."""
        lines, names = self._decls().get(path, ((), ()))
        i = bisect.bisect_right(lines, line) - 1
        return Hit(names[i], "T", path, str(lines[i]), 0) if i >= 0 else None

    def children(self, name):
        """`name` 을 `extends`·`implements` 한 타입 선언(T) — 바로 아래 한 층."""
        return list(self._inherit_maps()[0].get(name, ()))

    def parents(self, path, line):
        """(경로, 줄)에 선언된 타입의 부모 이름 — 바로 위 한 층. 저장소 밖 이름도 낸다."""
        return list(self._inherit_maps()[1].get((path, str(line)), ()))

    def find(self, q, kinds=None, limit=20):
        q = (q or "").strip()
        if not q or len(q) > Q_MAX:
            return []
        pairs = list(zip(self.rows, self.low))
        if kinds:
            keep = set(kinds)
            pairs = [(r, lo) for r, lo in pairs if r[1] in keep]
        low = q.lower()
        tiers = {}
        for r, lo in pairs:
            if lo.startswith(low):
                tiers.setdefault(r, 1)
        if q.isascii() and q.isalpha() and any(c.isupper() for c in q):
            for r, _lo in pairs:
                if r not in tiers and _abbrev_hit(r[0], q):
                    tiers[r] = 2
        if not tiers:
            for r, lo in pairs:
                if _subseq_hit(lo, low):
                    tiers[r] = 3
        out = [Hit(n, k, p, ln, t) for (n, k, p, ln), t in tiers.items()]
        # 단 → 이름 길이 → 경로 깊이 → 경로 → 줄. 전부 결정적이다.
        out.sort(key=lambda h: (h.tier, len(h.name), h.path.count("/"), h.path, int(h.line)))
        return out[:limit]

    def of_path(self, path):
        """한 파일의 심볼 전부 — `/code` 아웃라인(Task 11). 색인은 이름순이라
        여기서 줄순으로 다시 세운다. 단(tier)은 0 — 질의가 없으니 매치 등급이
        없다. 파일 자신의 행(`X`)도 그대로 낸다 — 거를지는 부르는 쪽이 정한다.
        결정적이다(같은 색인·같은 경로 → 같은 목록)."""
        out = [Hit(n, k, p, ln, 0) for n, k, p, ln in self.rows if p == path]
        out.sort(key=lambda h: (int(h.line), h.name))
        return out


_LOADED = collections.OrderedDict()   # (경로, mtime_ns, 크기) → Index. 최근 2개만 둔다.
LOADED_MAX = 2


def load(path):
    """색인을 연다. 색인이 없으면 `None` — 옛 스냅샷의 심볼 갈래가 "색인 없음"
    을 안내하려면 빈 색인과 갈라져야 한다(spec D1).

    **판 결과를 최근 2개까지 들고 있는다.** 정의 카드가 히트 조각 안에 있고 그
    조각은 타이핑마다(150ms 디바운스) 도는데, 실 색인은 5.2MB·49,915행이라 한 번
    파는 데 28ms 다(실측 2026-09-07, 5회 27~29ms). 그 자리에서 매번 파면 rg 41ms
    위에 그만큼이 그대로 얹힌다. 스냅샷 디렉터리는 sha 로 이름이 박혀 내용이 안
    바뀌므로 경로만으로도 안전하지만, 테스트가 같은 경로에 색인을 다시 만드는
    경우가 있어 **mtime(나노초)·크기까지 열쇠에 넣는다** — 같은 초에 다시 지어도
    옛 판이 안 나온다. 2개인 이유는 저장소가 둘이라 횡단 검색이 둘을 번갈아
    만지기 때문이다(하나면 서로를 계속 밀어낸다)."""
    if not path or not os.path.exists(path):
        return None
    try:
        st = os.stat(path)
        key = (path, st.st_mtime_ns, st.st_size)
    except OSError:
        key = None
    if key is not None and key in _LOADED:
        _LOADED.move_to_end(key)
        return _LOADED[key]
    rows, inherit, version = [], [], ""
    one = {}.setdefault       # 같은 글자는 한 벌만 든다(이슈 #20670) — 행마다 새로 만들면 경로가 심볼 수만큼 따로 산다
    with open(path, encoding="utf-8") as f:
        for ln in f:
            parts = ln.rstrip("\n").split("\x1f")
            if len(parts) != 4:
                continue
            parts = [one(x, x) for x in parts]
            if (parts[0], parts[1]) == MARK[:2]:
                version = parts[3]
            elif parts[3].isdecimal():
                # 상속 행(E)은 따로 둔다 — `rows` 를 보는 소비자 셋(검색의 심볼 갈래·
                # 아웃라인·정의 카드)이 E 를 「정의」로 내지 않게(명세 §7.7).
                (inherit if parts[1] == "E" else rows).append(tuple(parts))
    ix = Index(rows, inherit, version)
    if key is not None:
        _LOADED[key] = ix
        while len(_LOADED) > LOADED_MAX:
            _LOADED.popitem(last=False)
    return ix


_REBUILD = threading.Lock()


def ensure(root):
    """추적(이슈 #749)이 읽는 색인. 판 표지가 `MARK` 가 아니면(표지 없는 옛 색인,
    색인 없는 옛 스냅샷) 한 번 다시 지어 원자적으로 갈고 연다. 루트가 없으면 None.

    **`codecache.snapshot` 은 있는 스냅샷을 판 확인 없이 돌려준다** — 이 길이 없으면
    이 판 이전에 푼 스냅샷에서 구현·상위가 늘 빈 목록이다. 짓는 자리는 스냅샷 **밖**
    형제 파일(`<sha>.symbols.<pid>.<스레드>.tmp`)이다: 안에 두면 짓는 동안 내용
    검색(`codecache.grep` 은 `.files`·`.symbols` 만 뺀다)이 그 임시 파일을 때린다.
    `os.replace` 는 같은 파일시스템 안이라 원자적이다 — 읽는 쪽은 옛것이나 새것만
    본다. 한 번에 한 스레드만 짓고, 잠근 뒤 표지를 다시 본다(먼저 지은 쪽을 쓴다).
    rg 가 실패하면 `SymbolsError` 가 그대로 올라간다(옛 색인은 그대로 남는다)."""
    path = os.path.join(root, SYMBOLS_NAME)
    ix = load(path)
    if ix is not None and ix.version == MARK[3]:
        return ix
    with _REBUILD:
        ix = load(path)
        if ix is not None and ix.version == MARK[3]:
            return ix
        if not os.path.isdir(root):
            return None
        tmp = f"{os.path.normpath(root)}.symbols.{os.getpid()}.{threading.get_ident()}.tmp"
        try:
            build(root, out=tmp)
            os.replace(tmp, path)
        finally:
            try:
                os.unlink(tmp)
            except FileNotFoundError:
                pass
    return load(path)
