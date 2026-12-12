"""JDBC 드라이버 찾기·받기(이슈 #20183 설계 7절) — 표준 라이브러리만 쓴다.

jar 일곱(엔진 여섯)의 판과 sha256 을 여기 못 박는다. 설치 명령(`bin/dbbench-deps`)이 `install_jars` 로 `<자리>/jdbc/lib/` 를 갖춘다.
찾는 차례: 자기 lib → 에지 작업대 lib → Gradle 캐시 → Maven 로컬 → JetBrains 드라이버 → Maven Central.
**어느 자리든 sha256 이 맞을 때만 쓴다** — 복사도 받기도 `.part` 에 쓰고 해시를 잰 뒤 `os.replace` 한다.
파일 해시는 화면 요청마다 재지 않는다(`engine_status` 는 파일 있음만 본다 — 해시는 설치 명령이 잰다). 다른 플러그인을 import 하지 않는다.
"""
import dataclasses
import glob
import hashlib
import http.client
import json
import os
import re
import shutil
import urllib.request

import dbb_bridge
import wdhome
import dbb_sql
import dbb_store

MAVEN_BASE = "https://repo1.maven.org/maven2"
SOURCES = "SOURCES.json"
_MAX_BYTES = 100 * 1024 * 1024      # 한 jar 받기 상한 — 틀린 주소가 디스크를 채우지 않게
_CHUNK = 1 << 16


@dataclasses.dataclass(frozen=True)
class Jar:
    engine: str
    group: str
    artifact: str
    version: str
    sha256: str

    @property
    def file(self) -> str:
        return f"{self.artifact}-{self.version}.jar"

    @property
    def maven_path(self) -> str:
        return f"{self.group.replace('.', '/')}/{self.artifact}/{self.version}/{self.file}"


# 2026-12-09 Maven Central 에서 받아 `.sha1` 과 대조한 값이다. 다섯은 옛 EdgeSquare 질의기(이슈 #20190 이 걷었다)의 표와 같았다.
# orai18n 은 Oracle 이 한글 같은 비라틴 문자셋을 읽는 데 필요하다. connector-j 는 이 머신 Gradle 캐시 사본의 sha256 과도 같았다.
JARS = (
    Jar("oracle", "com.oracle.database.jdbc", "ojdbc8", "21.7.0.0",
        "bc2fc9e8e80462f5aa124c56d261d1d1e36ebadf6de86a905294baa7b72171aa"),
    Jar("oracle", "com.oracle.database.nls", "orai18n", "21.7.0.0",
        "ceca47d5a2c72395a7d7966775600a66b42d6a8093a719909d2880ba0c4353ca"),
    Jar("mariadb", "org.mariadb.jdbc", "mariadb-java-client", "3.1.4",
        "eb88b5d727d82e25117e2b6fabcec1daf734633b0a576456c73215884c189ad4"),
    Jar("mysql", "com.mysql", "mysql-connector-j", "8.4.0",
        "d77962877d010777cff997015da90ee689f0f4bb76848340e1488f2b83332af5"),
    Jar("postgresql", "org.postgresql", "postgresql", "42.7.4",
        "188976721ead8e8627eb6d8389d500dccc0c9bebd885268a3047180274a6031e"),
    Jar("mssql", "com.microsoft.sqlserver", "mssql-jdbc", "12.10.0.jre8",
        "ae261ad300e77e871bcaa092acc866f5e7ccbe9dc9b68413364dc4382cb4d804"),
    Jar("db2", "com.ibm.db2", "jcc", "11.5.9.0",
        "3d7ddbfe04b63cc349fe6cc7f5aaf92cf21a1a11dd57225298aa716f9f4ecda4"),
)


class DriverError(Exception):
    """글이 그대로 사람에게 간다."""


@dataclasses.dataclass(frozen=True)
class Roots:
    """찾는 자리 다섯 — 시험이 가짜 트리를 준다."""
    own_lib: str
    edge_lib: str
    gradle: str
    m2: str
    jetbrains: str


def jdbc_dir(env=None) -> str:
    return os.path.join(dbb_store.base_dir(env), "jdbc")


def lib_dir(env=None) -> str:
    return os.path.join(jdbc_dir(env), "lib")


def default_roots(env=None) -> Roots:
    e = os.environ if env is None else env
    edge = e.get("WATCHDOG_JDBC_DIR") or wdhome.path("jdbc")
    return Roots(own_lib=lib_dir(env), edge_lib=os.path.join(edge, "lib"),
                 gradle=os.path.expanduser("~/.gradle/caches/modules-2/files-2.1"),
                 m2=os.path.expanduser("~/.m2/repository"),
                 jetbrains=os.path.expanduser("~/.config/JetBrains"))


# ---------------------------------------------------------------- JDK

_RELEASE_RE = re.compile(r'^JAVA_VERSION="([0-9][0-9._]*)', re.M)


def release_version(text: str):
    """JDK `release` 파일의 판 튜플. 옛 표기 `1.8.0_502` 는 (8, 0, 502) 로 읽는다."""
    m = _RELEASE_RE.search(text or "")
    if not m:
        return None
    nums = tuple(int(x) for x in re.split(r"[._]", m.group(1)) if x)
    if len(nums) > 1 and nums[0] == 1:
        nums = nums[1:]
    return nums or None


def find_java(env=None, jdks_dir=None, site_java=""):
    """env `WATCHDOG_JAVA` → 사이트 설정 값 → `~/.jdks` 의 17 이상 중 가장 높은 판. 경로를 박지 않는다 — 머신마다 JDK 이름이 다르다."""
    e = os.environ if env is None else env
    if e.get("WATCHDOG_JAVA"):
        return e["WATCHDOG_JAVA"]
    if site_java:
        return site_java
    jdks_dir = jdks_dir or os.path.expanduser("~/.jdks")
    try:
        names = os.listdir(jdks_dir)
    except OSError:
        return None
    best = None
    for name in names:
        java = os.path.join(jdks_dir, name, "bin", "java")
        try:
            with open(os.path.join(jdks_dir, name, "release"), encoding="utf-8") as f:
                ver = release_version(f.read())
        except OSError:
            continue
        if ver and ver[0] >= 17 and os.access(java, os.X_OK) and (best is None or ver > best[0]):
            best = (ver, java)
    return best[1] if best else None


# ---------------------------------------------------------------- 찾기

def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(_CHUNK)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def _candidates(jar: Jar, roots: Roots):
    """(출처, 경로) 를 찾는 차례대로 — 파일이 있는 것만."""
    esc = glob.escape
    yield "dbbench", os.path.join(roots.own_lib, jar.file)
    yield "jdbc", os.path.join(roots.edge_lib, jar.file)
    pat = os.path.join(esc(roots.gradle), esc(jar.group), esc(jar.artifact), esc(jar.version), "*", esc(jar.file))
    for p in sorted(glob.glob(pat)):
        yield "gradle", p
    yield "maven", os.path.join(roots.m2, *jar.group.split("."), jar.artifact, jar.version, jar.file)
    pat = os.path.join(esc(roots.jetbrains), "*", "jdbc-drivers", "**", esc(jar.file))
    for p in sorted(glob.glob(pat, recursive=True)):
        yield "intellij", p


def find_cached(jar: Jar, roots: Roots):
    """이름과 sha256 이 다 맞는 첫 것의 (경로, 출처). 해시가 다른 것은 버린다."""
    for source, path in _candidates(jar, roots):
        try:
            if os.path.isfile(path) and sha256_file(path) == jar.sha256:
                return path, source
        except OSError:
            continue
    return None


# ---------------------------------------------------------------- 받기·복사

def _drop(path: str) -> None:
    try:
        os.unlink(path)
    except OSError:
        pass


def fetch(jar: Jar, lib: str, urlopen=urllib.request.urlopen) -> None:
    """Maven Central 에서 받는다. 해시가 맞을 때만 `.part` 를 제 이름으로 바꾼다 — 틀리면 아무것도 남기지 않는다."""
    url = f"{MAVEN_BASE}/{jar.maven_path}"
    dest = os.path.join(lib, jar.file)
    part = dest + ".part"
    h, n = hashlib.sha256(), 0
    try:
        with urlopen(url, timeout=60) as resp, open(part, "wb") as out:
            while True:
                b = resp.read(_CHUNK)
                if not b:
                    break
                n += len(b)
                if n > _MAX_BYTES:
                    raise DriverError(f"{jar.file} 이 너무 크다({_MAX_BYTES // (1024 * 1024)}MiB 초과) — {url}")
                h.update(b)
                out.write(b)
    except DriverError:
        _drop(part)
        raise
    except (OSError, http.client.HTTPException) as e:      # IncompleteRead 같은 중간 끊김도 들어온다
        _drop(part)
        raise DriverError(f"{jar.file} 을 못 받았다 — {url} ({e})") from e
    if h.hexdigest() != jar.sha256:
        _drop(part)
        raise DriverError(f"{jar.file} 의 sha256 이 다르다 — 받은 {h.hexdigest()[:16]}…, 기대 {jar.sha256[:16]}…")
    os.replace(part, dest)


def _copy(jar: Jar, src: str, lib: str) -> None:
    dest = os.path.join(lib, jar.file)
    part = dest + ".part"
    try:
        shutil.copyfile(src, part)
        if sha256_file(part) != jar.sha256:
            raise DriverError(f"{jar.file} 복사본의 sha256 이 다르다 — {src}")
        os.replace(part, dest)
    except OSError as e:
        _drop(part)
        raise DriverError(f"{jar.file} 을 복사하지 못했다 — {src} ({e})") from e
    except DriverError:
        _drop(part)
        raise


def _read_sources(lib: str) -> dict:
    try:
        with open(os.path.join(lib, SOURCES), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in data.items() if isinstance(k, str) and isinstance(v, str)} if isinstance(data, dict) else {}


def _write_sources(lib: str, data: dict) -> None:
    p = os.path.join(lib, SOURCES)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1, sort_keys=True)
    os.replace(tmp, p)


def _install_one(jar: Jar, lib: str, roots: Roots, offline: bool, urlopen):
    """(결과 글, 출처 또는 None). 실패는 `DriverError` 로 올린다."""
    dest = os.path.join(lib, jar.file)
    try:
        have = os.path.isfile(dest) and sha256_file(dest) == jar.sha256
    except OSError as e:
        raise DriverError(f"{jar.file} 을 읽지 못했다 ({e})") from e
    if have:
        return "있음", None
    hit = find_cached(jar, roots)
    if hit and os.path.abspath(hit[0]) != os.path.abspath(dest):
        _copy(jar, hit[0], lib)
        return f"복사({hit[1]})", hit[1]
    if offline:
        return "없음", None
    fetch(jar, lib, urlopen)
    return "받음", "maven-central"


def install_jars(lib: str, roots: Roots, *, offline=False, urlopen=urllib.request.urlopen):
    """`lib` 에 jar 표를 갖춘다. 결과 글은 jar 마다 「있음」·「복사(<출처>)」·「받음」·「없음」(offline 이고 못 찾음)·「실패: <사유>」다.

    한 jar 가 실패해도 뒤 jar 를 이어 하고, 성공한 것의 `lib/SOURCES.json`(`{파일: 출처}`)은 늘 쓴다. 이미 맞는 해시로 있으면 건드리지 않는다(있음은 앞 기록을 이어 간다).
    """
    os.makedirs(lib, mode=0o700, exist_ok=True)
    sources = _read_sources(lib)
    out = []
    try:
        for jar in JARS:
            try:
                result, src = _install_one(jar, lib, roots, offline, urlopen)
            except DriverError as e:
                sources.pop(jar.file, None)
                out.append((jar, f"실패: {e}"))
                continue
            if src:
                sources[jar.file] = src
            elif result != "있음":      # 없음
                sources.pop(jar.file, None)
            out.append((jar, result))
    finally:
        _write_sources(lib, {k: v for k, v in sources.items() if any(k == j.file for j in JARS)})
    return out


def verify_jars(d=None, engines=None) -> list:
    """`d`(기본 `lib_dir()`)의 jar 를 못 박힌 sha256 과 대조해, 없거나 해시가 다른 jar 의 파일 이름을 돌려준다(빈 목록 = 다 맞음).

    `engines` 를 주면 그 엔진의 jar 만 본다. 해시를 재므로 화면 요청마다 부르지 말고 다리를 띄울 때 부른다.
    """
    lib = d or lib_dir()
    bad = []
    for jar in JARS:
        if engines is not None and jar.engine not in engines:
            continue
        path = os.path.join(lib, jar.file)
        try:
            ok = os.path.isfile(path) and sha256_file(path) == jar.sha256
        except OSError:
            ok = False
        if not ok:
            bad.append(jar.file)
    return bad


# ---------------------------------------------------------------- 화면용

def deps_command() -> str:
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "bin", "dbbench-deps")


def install_hint() -> str:
    return f"드라이버·JDK 점검과 설치는 {deps_command()} 를 돌린다"


def classes_dir(env=None) -> str:
    return os.path.join(jdbc_dir(env), "classes")


def classpath(env=None) -> str:
    """다리 classpath — `classes` 가 첫 칸, 그 뒤 lib 의 jar 이름순(`os.pathsep`).

    못 박힌 jar(`JARS`)만 싣는다 — lib 에 떨어진 다른 jar 는 해시를 잴 기준이 없어 JVM 에 올리지 않는다.
    해시 대조는 `bridge_problem` 이 한다(띄우기 전에 그것을 먼저 부른다).
    """
    lib = lib_dir(env)
    pinned = {j.file for j in JARS}
    jars = sorted(f for f in pinned if os.path.isfile(os.path.join(lib, f)))
    return os.pathsep.join([classes_dir(env)] + [os.path.join(lib, f) for f in jars])


def bridge_problem(env=None, site_java="", engines=None):
    """다리를 띄울 수 있으면 None, 아니면 사람이 읽을 안내(설치 명령 안내 포함). 다리를 띄우기 직전에 부른다.

    차례: JDK → `classes/DbBridge.class` → `classes/VERSION` 이 `dbb_bridge.BRIDGE_VERSION` 인지 → jar 해시.
    jar 는 `verify_jars` 로 한 번 잰다 — lib 에 있는 못 박힌 jar 는 엔진을 가리지 않고 classpath 에 실리므로 해시가 다르면 늘 막고,
    빠진 jar 는 `engines`(기본 전부) 의 것만 막는다. 해시를 재므로 화면 요청마다 부르지 않는다.
    """
    hint = install_hint()
    java = find_java(env, site_java=site_java)
    if not java or not os.access(java, os.X_OK):
        where = f"({java} 를 실행할 수 없다)" if java else ""
        return f"JDK 17 이상을 못 찾았다{where} — ~/.jdks 에 두거나 WATCHDOG_JAVA 를 지정해라. {hint}"
    classes = classes_dir(env)
    if not os.path.isfile(os.path.join(classes, "DbBridge.class")):
        return f"다리(DbBridge)가 컴파일되지 않았다 — {classes}. {hint}"
    try:
        with open(os.path.join(classes, "VERSION"), encoding="utf-8") as f:
            stamp = f.read().strip()
    except OSError:
        return f"다리 판 도장(classes/VERSION)이 없다. {hint}"
    if stamp != dbb_bridge.BRIDGE_VERSION:
        return f"다리 판이 맞지 않는다(설치본 {stamp!r}, 필요 {dbb_bridge.BRIDGE_VERSION!r}). {hint}"
    lib = lib_dir(env)
    want = None if engines is None else set(engines)
    by_file = {j.file: j for j in JARS}
    wrong, missing = [], []
    for name in verify_jars(lib):
        if os.path.exists(os.path.join(lib, name)):
            wrong.append(name)
        elif want is None or by_file[name].engine in want:
            missing.append(name)
    if wrong:
        return f"드라이버 jar 의 sha256 이 못 박은 값과 다르다: {', '.join(wrong)}. {hint}"
    if missing:
        return f"드라이버 jar 가 없다: {', '.join(missing)}. {hint}"
    return None


def engine_status(env=None) -> dict:
    """엔진 → {ready, version, source, hint}. 파일이 있는지만 본다(해시는 설치 명령이 잰다)."""
    lib = lib_dir(env)
    sources = _read_sources(lib)
    out = {}
    for engine in dbb_sql.ENGINES:
        jars = [j for j in JARS if j.engine == engine]
        missing = [j.file for j in jars if not os.path.isfile(os.path.join(lib, j.file))]
        ready = bool(jars) and not missing
        first = jars[0] if jars else None
        out[engine] = {
            "ready": ready,
            "version": first.version if first else "",
            "source": sources.get(first.file, "") if first and ready else "",
            "hint": "" if ready else
            f"드라이버 없음 — {', '.join(missing)} 이 필요하다. {deps_command()} 를 돌리면 캐시나 Maven Central 에서 갖춘다",
        }
    return out
