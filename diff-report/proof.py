"""세션 증거와 독립 확인을 합쳐 요청별 상태를 계산한다(이슈 #731).

리포트(`diff_report.py --proof`)와 `proof status` 가 이 모듈 하나로 계산한다 —
미리 본 결과와 리포트가 달라지지 않게 하려는 것이다(spec §5.3). 렌더는 diff_report
몫이고, 여기는 항목표 검증, 상태 표, 발사문 틀, 출처 확인만 둔다.

증거 자리(spec §2.1):
  ~/.cache/session-proof/<이슈번호>-<브랜치>/
    items.json          세션이 쓰는 요청 항목표
    before/  after/     세션 증거
    check/<회차>/        독립 확인자 몫 — prompt.json, result.json, 증거

이 모듈은 모듈 머리에서 diff_report 를 import 하지 않는다 — diff_report 가 build()
안에서 이 모듈을 싣기 때문에 순환이 된다. 사다리와 세션 집계가 필요한 `proof
status` 만 함수 안에서 diff_report 를 부른다.
"""
import argparse
import ast
import fnmatch
import glob
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import warnings
from datetime import datetime

# 테스트가 홈을 안 건드리게 뿌리를 환경변수로 옮길 수 있다.
PROOF_ROOT = os.environ.get('SESSION_PROOF_ROOT') or os.path.join(
    os.path.expanduser('~'), '.cache', 'session-proof')
KINDS = {'screen': '화면', 'guide': '고객 가이드', 'tool': '도구·스크립트',
         'bugfix': '버그 수리', 'ops': '운영 조치', 'research': '조사', 'text': '문서 문구'}
VERDICTS = {'done': '됨', 'not_done': '안 됨', 'unverified': '확인 못 함'}
# 거절 2 — 후 증거에 이미지가 있어야 하는 종류. 09-21 "게이트 3종 통과" 보고 뒤
# 사용자가 "내보내기 버튼 동작안함" 을 찾은 일을 막는 규칙이다.
IMAGE_KINDS = ('screen', 'guide')
# kind text — 돌려 볼 동작이 없는 문서 문구 변경. 하단 「변경 내용」 링크(diff 칸)가 전후 증거를
# 대신하므로 이 확장자만 받는다 — 코드는 동작으로 보여야 한다(#1063).
TEXT_SUFFIXES = ('.md', '.markdown', '.txt', '.rst', '.adoc')
# diff_report.IMAGE_SUFFIXES 와 같다(순환을 피하려고 복사했다) — 바꾸면 함께.
IMAGE_SUFFIXES = ('.png', '.jpg', '.jpeg', '.gif', '.webp', '.bmp')
# 「내 PC」를 가리키는 주소(#20826) — 다른 기기에서는 안 열린다. 관제소는 `config.says_here` 로 잰다.
LOOP_URL_RE = re.compile(r'https?://(?:127(?:\.\d{1,3}){3}|(?:[\w-]+\.)*localhost|0\.0\.0\.0|\[::1?\])(?![\w.-])', re.I)
# 스킴 없이 포트만 붙인 꼴(`127.0.0.1:8123/x`)까지 — place 글에서만 잰다
_LOOP_PORT_RE = re.compile(r'(?<![\w.-])(?:127(?:\.\d{1,3}){3}|localhost|0\.0\.0\.0|\[::1?\]):\d', re.I)
# 전후 칸 요약 한 줄(#1070) — 리포트가 칸 맨 위에 크게 그린다
SUMMARY_MAX = 120
RUN_KEYS = ('cmd', 'cwd', 'exit', 'output', 'at', 'head')
# capture run 이 쓰는 값의 모양. 렌더가 이 값을 그대로 escape·splitlines 하므로 모양이 틀린
# 파일은 읽을 때 거절한다 — 뒤에서 traceback 으로 터지지 않게. head 는 저장소 밖이면 null 이다.
RUN_TYPES = {'cmd': str, 'cwd': str, 'exit': int, 'output': str, 'at': str,
             'head': (str, type(None)), 'truncated': bool}


class ProofError(Exception):
    """리포트를 만들지 않는 거절. `errors` 는 사람이 읽을 줄 목록이다 — 걸린 것을
    한 번에 다 알려 준다(하나씩 알려 주면 세션이 고칠 때마다 다시 돈다)."""

    def __init__(self, errors):
        self.errors = list(errors)
        super().__init__('\n'.join(self.errors))


def proof_dir(issue, branch):
    """증거 자리 경로. 이슈가 없으면 브랜치만 쓰고, 브랜치의 / 는 - 로 바꾼다."""
    b = (branch or '').replace('/', '-').strip('-')
    if not b:
        raise ProofError(['브랜치 이름이 비었다 — 증거 자리를 정할 수 없다'])
    return os.path.join(PROOF_ROOT, f'{issue}-{b}' if issue else b)


def inside(base, rel):
    """base 기준 상대 경로를 절대경로로. 밖을 가리키면(.., 절대경로, 밖으로 가는
    심링크) None — realpath 로 재야 심링크 탈출도 잡힌다."""
    if not isinstance(rel, str) or not rel.strip() or os.path.isabs(rel):
        return None
    root = os.path.realpath(base)
    full = os.path.realpath(os.path.join(root, rel))
    return full if full.startswith(root + os.sep) else None


def evidence_type(path):
    """'image', 'run'(capture run 이 남긴 JSON), 그 밖은 None."""
    low = path.lower()
    if low.endswith(IMAGE_SUFFIXES):
        return 'image'
    return 'run' if low.endswith('.json') else None


def load_run(path):
    """capture run 결과를 읽는다. JSON 이 아니거나 키가 모자라거나 값 모양이 틀리면 ProofError."""
    try:
        with open(path, encoding='utf-8') as f:
            d = json.load(f)
    except (OSError, ValueError) as ex:
        raise ProofError([f'{path}: capture run 결과를 못 읽었다({ex})'])
    if not isinstance(d, dict) or any(k not in d for k in RUN_KEYS):
        raise ProofError([f'{path}: capture run 결과가 아니다 — 키 {", ".join(RUN_KEYS)} 가 모두 있어야 한다'])
    bad = [k for k, t in RUN_TYPES.items() if k in d and not isinstance(d[k], t)]
    if bad:
        raise ProofError([f'{path}: capture run 결과가 아니다 — {", ".join(bad)} 값의 모양이 틀렸다'])
    return d


def load_items(pdir):
    path = os.path.join(pdir, 'items.json')
    try:
        with open(path, encoding='utf-8') as f:
            doc = json.load(f)
    except FileNotFoundError:
        raise ProofError([f'항목표가 없다 — {path}'])
    except ValueError as ex:
        raise ProofError([f'항목표가 JSON 이 아니다 — {path}: {ex}'])
    if not isinstance(doc, dict):
        raise ProofError([f'항목표 맨 바깥은 객체여야 한다 — {path}'])
    return doc


def _text(v):
    return isinstance(v, str) and bool(v.strip())


def _side_files(pdir, it, side, tag, errs):
    """before/after 칸의 증거 → [(상대 경로, 종류)]. 틀린 것은 errs 에 적고 뺀다."""
    val = it.get(side)
    if val is None:
        return []
    if not isinstance(val, dict):
        errs.append(f'{tag}: {side} 는 객체여야 한다')
        return []
    # 찍은 판(ref)과 전 상태가 없는 이유(none_reason)는 도장과 「전 상태 없음 — …」이 글로 읽는다
    if val.get('ref') is not None and not isinstance(val['ref'], str):
        errs.append(f'{tag}: {side}.ref 는 문자열이어야 한다')
    if val.get('none_reason') is not None and not isinstance(val['none_reason'], str):
        errs.append(f'{tag}: {side}.none_reason 은 문자열이어야 한다')
    summ = val.get('summary')
    # 렌더가 앞뒤 공백을 뗀 글을 그리므로 같은 글로 잰다. 줄 경계는 splitlines 가 보는 것 전부
    # (\v \f \x1c-\x1e \x85 \u2028 \u2029 포함)로 센다.
    if summ is not None and not (_text(summ) and len(summ.strip().splitlines()) == 1
                                 and len(summ.strip()) <= SUMMARY_MAX):
        errs.append(f'{tag}: {side}.summary 는 한 줄({SUMMARY_MAX}자 이하, 줄바꿈 없음)의 비지 않은 글이어야 한다')
    files = val.get('files', [])
    if not isinstance(files, list):
        errs.append(f'{tag}: {side}.files 는 목록이어야 한다')
        return []
    out = []
    for rel in files:
        full = inside(pdir, rel)
        if full is None:
            errs.append(f'{tag}: {side} 증거 {rel!r} — 증거 자리 안의 상대 경로여야 한다')
            continue
        if not os.path.isfile(full):
            errs.append(f'{tag}: {side} 증거 파일이 없다 — {rel}')
            continue
        typ = evidence_type(full)
        if typ is None:
            errs.append(f'{tag}: {side} 증거 {rel} — 이미지나 capture run JSON 만 받는다')
            continue
        if typ == 'run':
            try:
                load_run(full)
            except ProofError as ex:
                errs.extend(f'{tag}: {e}' for e in ex.errors)
                continue
        out.append((rel, typ))
    return out


# 거절 5 — 세션 전후 증거가 저장소 파일 원문을 읽는 명령이면 거절한다(#1063). 「상수 순서가
# 32~36 으로 바뀌었다」처럼 항목을 코드 모양으로 쓰면 증거가 바뀐 파일의 grep 이 되고, 사용자는
# 전후 칸에서 무엇이 바뀌었는지 못 읽는다. 원문은 하단 「변경 내용」 몫이다.
_GIT_READS = ('show', 'grep', 'diff', 'blame', 'cat-file')
# show·diff 가 내용 없이 이름·통계만 내는 모양 — 원문을 안 보여 주니 걸지 않는다. 단 -p·-u 가
# 같이 있으면 본문도 나오고, show 의 <rev>:<path> 는 blob 원문을 늘 찍는다.
_GIT_NO_BODY = ('--stat', '--shortstat', '--numstat', '--name-only', '--name-status',
                '--quiet', '-s', '--no-patch')
_GIT_PATCH = ('-p', '-u', '--patch')
_CAT_FILE_META = ('-e', '-t', '-s')                  # 있나·종류·크기만 — 원문이 아니다
_GIT_VALUE_OPTS = ('-C', '-c', '--git-dir', '--work-tree', '--namespace', '--exec-path')
_FILE_READERS = ('cat', 'grep', 'egrep', 'fgrep', 'rg', 'sed', 'awk', 'head', 'tail', 'nl',
                 'less', 'more', 'diff', 'bat')
_GREPS = ('grep', 'egrep', 'fgrep', 'rg')            # 디렉터리를 주면 그 아래 원문을 읽는다
# 첫 비옵션 낱말이 경로가 아니라 패턴·스크립트인 명령 — 그 낱말을 주는 옵션과, 값을 받는 옵션
_PATTERN_FIRST = {
    'grep': (('-e', '--regexp', '-f', '--file'),
             ('-A', '-B', '-C', '-m', '-d', '-D', '--max-count', '--context', '--after-context',
              '--before-context', '--label', '--include', '--exclude', '--exclude-dir')),
    'rg': (('-e', '--regexp', '-f', '--file'),
           ('-A', '-B', '-C', '-m', '-g', '-t', '-T', '-j', '-M', '-r', '-E', '-d', '--max-count',
            '--glob', '--iglob', '--type', '--type-not', '--threads', '--max-columns', '--replace',
            '--encoding', '--context', '--after-context', '--before-context', '--max-depth')),
    'sed': (('-e', '--expression', '-f', '--file'), ('-l', '--line-length')),
    'awk': (('-f', '--file'), ('-v', '-F', '--assign', '--field-separator')),
}
_PATTERN_FIRST['egrep'] = _PATTERN_FIRST['fgrep'] = _PATTERN_FIRST['grep']
_WRAPPERS = ('sudo', 'env', 'command', 'time', 'nice', 'nohup', 'exec', 'timeout', 'xargs')
_WRAPPER_VALUE_OPTS = {'nice': ('-n',), 'sudo': ('-u', '-g'), 'timeout': ('-s', '-k'),
                       'xargs': ('-I', '-n', '-P', '-d', '-L', '-s', '-E', '-a')}
_SHELLS = ('bash', 'sh', 'zsh')
_KEYWORDS = ('if', 'then', 'else', 'elif', 'do', 'while', 'until', '!', '{', '}')
_ASSIGN = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*=')
_PUNCT = '();<>|&\n'
_REDIRS = ('&>>', '<<<', '&>', '>>', '>&', '<&', '>|', '<>', '<<', '>', '<')
_SEPS = ('||', '&&', '|&', '|', '&', ';', '\n')


def _shell_words(cmd):
    """셸 한 줄 → 낱말 목록(연산자는 따로 낱말). 따옴표가 안 닫혀 shlex 가 못 읽으면 공백과
    연산자로만 가른다."""
    try:
        lex = shlex.shlex(cmd, posix=True, punctuation_chars=_PUNCT)
        lex.whitespace = ' \t\r'
        lex.whitespace_split = True
        return list(lex)
    except ValueError:
        return [w for w in re.split(r'[ \t\r]+|(\|\||&&|<\(|>\(|[;|&\n()<>])', cmd) if w]


def _atoms(tok):
    """연산자 낱말(shlex 는 붙은 연산자를 한 낱말로 묶는다, `)|`) → 낱개 연산자들."""
    out, i = [], 0
    while i < len(tok):
        if tok[i:i + 2] in ('<(', '>('):
            out.append('(')                    # 프로세스 치환 — 안은 따로 도는 명령이다
            i += 2
            continue
        if tok[i] in '()':
            out.append(tok[i])
            i += 1
            continue
        op = next(o for o in _REDIRS + _SEPS + (tok[i],) if tok.startswith(o, i))
        out.append(op)
        i += len(op)
    return out


def _segments(cmd):
    """단순 명령 단위 → [(낱말 목록, 파이프 뒤인가)]. 연산자(| || && ; & 줄바꿈)에서 끊고, 괄호
    (서브셸, $( ), <( ), >( ))의 안은 따로 단순 명령으로 뺀 뒤 바깥 명령을 이어 간다. 리다이렉트는
    대상과 함께 떼되, 입력 리다이렉트(`< 파일`)의 대상은 읽는 파일이라 낱말로 남긴다."""
    segs, stack, cur, piped, skip = [], [], [], False, False

    def flush():
        if cur:
            segs.append((list(cur), piped))
        cur.clear()

    for w in _shell_words(cmd):
        if skip:
            skip = False
            continue
        if not (w and all(c in _PUNCT for c in w)):
            cur.append(w)
            continue
        for op in _atoms(w):
            if op == '(':
                stack.append((list(cur), piped))
                cur.clear()
                piped = False
            elif op == ')':
                flush()
                if stack:
                    outer, piped = stack.pop()
                    cur.extend(outer)
            elif op in ('<', '<>'):
                pass                           # `< 파일` — 파일 낱말은 남긴다
            elif op in _REDIRS:
                if cur and cur[-1].isdigit() and '>' in op:
                    cur.pop()                  # 2>&1 의 2
                skip = True                    # 출력 대상, here-doc 구분자
            else:
                flush()
                piped = op in ('|', '|&')
    flush()
    return segs


def _strip_head(words):
    """앞쪽 VAR=값, 감싸는 명령(sudo, env, timeout, xargs …), 셸 예약어를 떼고 (남은 낱말,
    xargs 를 거쳤나). xargs 뒤 명령의 인자는 표준 입력에서 오므로 부르는 쪽이 파일 인자를 안 잰다."""
    i, n, via_xargs = 0, len(words), False
    while i < n:
        w = words[i]
        name = os.path.basename(w)
        if _ASSIGN.match(w) or w in _KEYWORDS:
            i += 1
        elif name in _WRAPPERS:
            i += 1
            vals = _WRAPPER_VALUE_OPTS.get(name, ())
            while i < n and (words[i].startswith('-') or (name == 'env' and _ASSIGN.match(words[i]))):
                i += 2 if words[i] in vals else 1
            if name == 'timeout' and i < n:
                i += 1                         # 시간 값
            via_xargs = via_xargs or name == 'xargs'
        else:
            break
    return words[i:], via_xargs


def _git_reads(args):
    """git 다음 낱말들 → 원문을 읽는 하위 명령인가."""
    i = 0
    while i < len(args) and args[i].startswith('-'):
        i += 2 if args[i] in _GIT_VALUE_OPTS else 1
    if i >= len(args):
        return False
    sub, rest = args[i], args[i + 1:]
    if sub == 'cat-file' and any(a in _CAT_FILE_META for a in rest):
        return False
    if sub in ('show', 'diff') and any(a in _GIT_NO_BODY for a in rest) \
            and not any(a in _GIT_PATCH for a in rest) \
            and not (sub == 'show' and any(':' in a for a in rest if not a.startswith('-'))):
        return False
    if sub in _GIT_READS:
        return True
    return sub == 'log' and any(a in _GIT_PATCH or a.startswith('-L') for a in rest)


def _git_tracks(path, tree=False):
    """git 이 이 파일(tree 면 이 디렉터리 아래 무엇이든)을 추적하나. git 이 없거나 저장소
    밖이면 False — 판정할 수 없는 것은 거절하지 않는다."""
    try:
        if tree:
            r = subprocess.run(['git', '-C', path, 'ls-files', '--', '.'],
                               capture_output=True, text=True, timeout=20)
            return r.returncode == 0 and bool(r.stdout.strip())
        r = subprocess.run(['git', '-C', os.path.dirname(path) or '.', 'ls-files',
                            '--error-unmatch', '--', os.path.basename(path)],
                           capture_output=True, text=True, timeout=20)
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _operands(verb, args):
    """읽기 명령의 인자 → 경로일 수 있는 낱말들. 패턴·스크립트가 첫 비옵션 낱말인 명령(grep·rg·
    sed·awk)은 -e·-f 가 그것을 주지 않았으면 첫 비옵션 낱말을 뺀다. 값을 받는 옵션의 값도 뺀다."""
    supply, valued = _PATTERN_FIRST.get(verb, ((), ()))
    out, i, given = [], 0, False
    while i < len(args):
        a = args[i]
        if a == '--':
            out.extend(args[i + 1:])
            break
        if a.startswith('-') and len(a) > 1:
            key = a.split('=', 1)[0]
            short = key[:2] if not key.startswith('--') else key
            if short in supply or key in supply:
                given = True
            if (key in supply or key in valued) and '=' not in a and len(a) == len(key):
                i += 2                         # 값이 다음 낱말
                continue
            i += 1
            continue
        out.append(a)
        i += 1
    if supply and not given and out:
        out = out[1:]
    return out


def _recursive(verb, args):
    if verb == 'rg':
        return True
    return any(a in ('-r', '-R', '--recursive', '--dereference-recursive')
               or re.fullmatch(r'-[a-zA-Z]*[rR][a-zA-Z]*', a) for a in args)


def _reads_tracked(verb, args, base, piped):
    paths = _operands(verb, args)
    if verb in _GREPS and not paths and base and _recursive(verb, args) \
            and not (verb == 'rg' and piped):
        return _git_tracks(base, tree=True)    # 경로 없는 재귀 검색 — 지금 자리 아래를 읽는다
    for a in paths:
        if not a or a.startswith('-') or '$' in a or '`' in a:
            continue
        p = os.path.expanduser(a)
        if not os.path.isabs(p):
            if base is None:
                continue
            p = os.path.join(base, p)
        cands = glob.glob(p)[:20] if re.search(r'[*?[]', p) else [p]
        for c in cands:
            if os.path.isfile(c) and _git_tracks(c):
                return True
            if verb in _GREPS and os.path.isdir(c) and _git_tracks(c, tree=True):
                return True
    return False


def reads_repo_source(run, _depth=0):
    """capture run 결과(cmd, cwd) → 저장소 파일 원문을 읽는 단순 명령 글, 아니면 None.

    거는 것: git show·grep·diff·blame·cat-file 과 -p·-L 이 붙은 git log(이름·통계만 내는 모양과
    cat-file -e·-t·-s 는 뺀다), 그리고 cat·grep·sed·awk·head·tail 같은 읽기 명령이 git 이 추적하는
    파일(grep·rg 는 추적 파일이 든 디렉터리도, 경로 없는 재귀 검색이면 지금 자리도)을 읽는 것.
    상대 인자는 run 의 cwd 와 같은 줄 앞의 cd 로 푼다. bash·sh·zsh -c '…' 와 괄호·프로세스 치환
    안은 따로 잰다. 파일이 지금 없거나 git 이 못 재면 걸지 않는다 — 로그·증거 파일·/proc 같은
    추적 밖 파일을 읽는 것은 정상 증거다."""
    cmd = run.get('cmd') if isinstance(run, dict) else None
    if not isinstance(cmd, str) or _depth > 3:
        return None
    cwd = run.get('cwd')
    base = cwd if isinstance(cwd, str) and os.path.isabs(cwd) else None
    for seg, piped in _segments(cmd):
        words, via_xargs = _strip_head(seg)
        if not words:
            continue
        verb, args = os.path.basename(words[0]), words[1:]
        if verb == 'cd':
            dest = next((a for a in args if not a.startswith('-')), '~')
            if '$' in dest or '`' in dest:
                base = None
            else:
                dest = os.path.expanduser(dest)
                if os.path.isabs(dest):
                    base = os.path.normpath(dest)
                elif base is not None:
                    base = os.path.normpath(os.path.join(base, dest))
            continue
        if verb in _SHELLS:
            # bash -c · -lc · -ec '<명령>' — 안 명령을 다시 잰다
            k = next((i for i, a in enumerate(args) if re.fullmatch(r'-[a-z]*c[a-z]*', a)), None)
            if k is not None and k + 1 < len(args):
                hit = reads_repo_source({'cmd': args[k + 1], 'cwd': base or ''}, _depth + 1)
                if hit:
                    return hit
            continue
        if verb == 'git' and _git_reads(args):
            return ' '.join(words)
        if verb in _FILE_READERS and not via_xargs and _reads_tracked(verb, args, base, piped):
            return ' '.join(words)
    return None


def _diff_paths(it, tag, errs):
    """diff 칸(하단 「변경 내용」 으로 가는 저장소 상대 경로 목록) → 목록. 틀리면 errs 에 적고 []."""
    val = it.get('diff')
    if val is None:
        return []
    if not isinstance(val, list) or not all(_text(p) for p in val):
        errs.append(f'{tag}: diff 는 저장소 상대 경로(비지 않은 글)의 목록이어야 한다')
        return []
    bad = [p for p in val if p.startswith('/') or '..' in p.replace('\\', '/').split('/')]
    if bad:
        errs.append(f'{tag}: diff 경로는 저장소 상대 경로여야 한다(/ 로 시작하거나 .. 조각 불가) — '
                    + ', '.join(bad))
        return []
    return val


# 거절 5 의 처방 — capture run 의 경고도 같은 말을 쓴다
SOURCE_READ_ADVICE = ('원문 비교로는 무엇이 바뀌었는지 안 보인다. 동작(화면, 명령 실행 결과)을 찍어라. '
                      '이 리포트 범위 안의 문서 문구 변경이면 kind "text" 와 diff 칸으로 하단 「변경 내용」에 '
                      '링크한다')


def _head(s, width=60):
    s = ' '.join(s.split())
    return s if len(s) <= width else s[:width] + '…'


def _source_reads(pdir, it, tag, errs):
    """거절 5 — 세션 전후 증거(capture run)가 저장소 파일 원문을 읽으면 errs 에 적는다.
    조사(research)는 뺀다 — 조사 결과는 코드 grep 출력일 수 있고, 피드백은 전후 비교에 대한 것이다."""
    if it.get('kind') == 'research':
        return
    for side, label in (('before', '전'), ('after', '후')):
        val = it.get(side)
        files = val.get('files') if isinstance(val, dict) else None
        for rel in files if isinstance(files, list) else []:
            full = inside(pdir, rel)
            if not full or not os.path.isfile(full) or evidence_type(full) != 'run':
                continue
            try:
                hit = reads_repo_source(load_run(full))
            except ProofError:
                continue                       # 모양 오류는 _side_files 가 이미 적었다
            if hit:
                errs.append(f'{tag}: {label} 증거 {rel} 이 저장소 파일 원문을 읽는다(`{_head(hit)}`) — '
                            + SOURCE_READ_ADVICE + '(거절 5)')


# 거절 7 — 저장소가 「두 폭」을 선언했으면(`.watchdog/repo.toml` 의 `[proof] widths`, 이슈 #20292) 화면 항목은
# 선언한 폭을 모두 재야 한다. 데스크톱만 재고 「됨」이라 적은 화면이 폰에서 깨진 채 나간 일을 막는다.
MANIFEST = '.watchdog/repo.toml'   # 저장소 안 상대 경로(상태 뿌리 아님) — repos.DEFAULT_MANIFEST 와 같다


def _png_width(path):
    """PNG 머리(IHDR)의 가로 픽셀 — PNG 가 아니거나 머리가 깨졌으면 None."""
    try:
        with open(path, 'rb') as f:
            head = f.read(24)
    except OSError:
        return None
    if len(head) < 24 or head[:8] != b'\x89PNG\r\n\x1a\n' or head[12:16] != b'IHDR':
        return None
    return int.from_bytes(head[16:20], 'big')


def _shot_widths(pdir, rels, widths):
    """후 이미지들이 덮는 선언 폭 집합. 캡처는 DPR 1 이라 PNG 폭이 곧 창 폭이다 — 요소만 찍으면(`--selector`) 더 좁아지니
    선언 폭을 작은 쪽부터 놓고 「바로 아래 선언 폭보다 넓고 이 폭 이하」를 그 폭 캡처로 친다(가장 넓은 폭은 위로 열려 있다).
    폭을 못 읽는 그림(PNG 아님)은 어느 폭도 덮지 않는다."""
    ws = sorted(set(widths))
    got = set()
    for rel in rels:
        iw = _png_width(os.path.join(pdir, rel))
        if iw is None:
            continue
        low = 0
        for w in ws:
            if low < iw <= w or (w == ws[-1] and iw > low):
                got.add(w)
                break
            low = w
    return got


def _pos_int(v):
    return isinstance(v, int) and not isinstance(v, bool) and v > 0


def widths_ok(w):
    return isinstance(w, list) and bool(w) and all(_pos_int(x) for x in w)


def repo_widths(repo):
    """저장소 선언 `[proof] widths` → 화면 항목이 잴 폭 목록. 선언이 없으면 None(이슈 #20292).

    리포트를 만드는 저장소(`--repo`, 워크트리면 그 작업본)의 파일을 읽는다 — 이 도구가 놓인 관제소가 아니다.
    파일이나 `[proof]` 절이 없으면 선언 없음이다. 있는데 틀렸으면 거절한다 — 조용히 넘기면 두 폭 규칙이
    없는 것으로 읽힌다."""
    try:
        r = subprocess.run(['git', '-C', repo, 'rev-parse', '--show-toplevel'], capture_output=True, text=True)
        root = r.stdout.strip() if r.returncode == 0 else ''
    except OSError:
        root = ''
    path = os.path.join(root or repo, MANIFEST)
    if not os.path.isfile(path):
        return None
    import tomllib
    try:
        with open(path, 'rb') as f:
            m = tomllib.load(f)
    except (OSError, tomllib.TOMLDecodeError) as ex:
        raise ProofError([f'{path}: 저장소 선언을 못 읽었다 — {ex}'])
    sec = m.get('proof')
    if sec is None:
        return None
    w = sec.get('widths') if isinstance(sec, dict) else None
    if not widths_ok(w):
        raise ProofError([f'{path}: [proof] widths 는 비지 않은 양의 정수 목록이어야 한다'])
    return list(w)


def _ask_items(doc, errs):
    """요청 원문과 항목 목록의 겉모양 → 항목 목록(틀렸으면 빈 목록)."""
    if not _text(doc.get('request')):
        errs.append('request: 사용자 원문이 비었다')
    items = doc.get('items')
    if not isinstance(items, list) or not items:
        errs.append('items: 항목이 하나도 없다')
        return []
    return items


def _ask_item(it, pos, seen, errs):
    """항목 하나에서 확인자에게 가는 칸(`_ITEM_KEYS`)을 잰다(`one_width` 는 `_one_width`) → 오류 줄 머리, 객체가 아니면 None."""
    if not isinstance(it, dict):
        errs.append(f'items[{pos}]: 객체가 아니다')
        return None
    iid = it.get('id')
    if not isinstance(iid, int) or isinstance(iid, bool):
        tag = f'items[{pos}]'
        errs.append(f'{tag}: id 는 정수여야 한다')
    else:
        tag = f'{iid}번'
        if iid in seen:
            errs.append(f'{tag}: id 가 겹친다')
        seen.add(iid)
    for key in ('ask', 'where'):
        if not _text(it.get(key)):
            errs.append(f'{tag}: {key} 가 비었다')
    wb = it.get('where_before')
    if wb is not None and not _text(wb):
        errs.append(f'{tag}: where_before 는 비울 거면 null 로 둬라')
    kind = it.get('kind')
    if not isinstance(kind, str) or kind not in KINDS:
        errs.append(f'{tag}: 모르는 kind {kind!r} — {", ".join(KINDS)} 중 하나')
    return tag


def _one_width(it, tag, errs):
    one_w = it.get('one_width')
    if one_w is not None and not isinstance(one_w, str):
        errs.append(f'{tag}: one_width 는 한쪽 폭만 잰 까닭(문자열)이어야 한다')
        return None
    return one_w


def validate_ask(doc):
    """확인자에게 가는 것(요청 원문과 `_ITEM_KEYS`)만 `validate` 와 같은 규칙으로 잰다 — 세션의 판정과 증거가 없는 항목표가 받는 검사다."""
    errs, seen = [], set()
    for pos, it in enumerate(_ask_items(doc, errs), 1):
        tag = _ask_item(it, pos, seen, errs)
        if tag is not None:
            _one_width(it, tag, errs)
    if errs:
        raise ProofError(errs)
    return doc


def validate(doc, pdir, stage_keys=None, widths=None):
    """형식 오류와 거절 일곱(spec §2.4, 거절 7 은 이슈 #20292)을 모아 한 번에 거절한다(ProofError).

    `stage_keys` 는 이 저장소 사다리에서 세션이 적는 칸 이름들이다. None 이면
    (사다리가 없거나 줄어든 리포트) stages 키를 재지 않는다. `widths` 는 저장소가 선언한
    화면 폭(`repo_widths`)이다. None 이면 거절 7 을 재지 않는다."""
    errs = []
    items = _ask_items(doc, errs)
    seen = set()
    for pos, it in enumerate(items, 1):
        tag = _ask_item(it, pos, seen, errs)
        if tag is None:
            continue
        _place_errors(it, tag, errs)
        kind, verdict = it.get('kind'), it.get('verdict')
        if verdict not in VERDICTS:
            errs.append(f'{tag}: 모르는 verdict {verdict!r} — {", ".join(VERDICTS)} 중 하나')
        before = _side_files(pdir, it, 'before', tag, errs)
        after = _side_files(pdir, it, 'after', tag, errs)
        bval = it.get('before') if isinstance(it.get('before'), dict) else {}
        diff = _diff_paths(it, tag, errs)
        _source_reads(pdir, it, tag, errs)
        if kind == 'text':
            # 문서 문구 — 하단 「변경 내용」 링크가 전후 증거를 대신한다(거절 1·3 대신 이 규칙)
            if it.get('diff') in (None, []):
                errs.append(f'{tag}: 문서 문구 항목인데 diff 칸이 비었다 — 바뀐 문서 경로를 적어라')
            code = [p for p in diff if not p.lower().endswith(TEXT_SUFFIXES)]
            if code:
                errs.append(f'{tag}: kind "text" 는 문서 문구 변경에만 쓴다({", ".join(TEXT_SUFFIXES)}) — '
                            f'{", ".join(code)} 는 코드다. 코드 변경은 동작으로 보여라')
        elif verdict == 'done' and not after:
            errs.append(f'{tag}: 됨인데 후 증거 파일이 없다(거절 1)')
        if kind in IMAGE_KINDS and (verdict == 'done' or after) \
                and not any(t == 'image' for _, t in after):
            errs.append(f'{tag}: {KINDS[kind]} 항목인데 후 증거에 이미지가 없다(거절 2)')
        if verdict == 'done' and kind not in ('research', 'text') and not before \
                and not _text(bval.get('none_reason')):
            errs.append(f'{tag}: 됨인데 전 증거도, 없는 이유(before.none_reason)도 없다(거절 3)')
        if verdict in ('not_done', 'unverified') and not _text(it.get('reason')):
            errs.append(f'{tag}: {VERDICTS[verdict]}인데 이유(reason)가 없다(거절 4)')
        got_w = it.get('widths')
        if got_w is not None and not (isinstance(got_w, list) and all(_pos_int(x) for x in got_w)):
            errs.append(f'{tag}: widths 는 잰 폭(양의 정수) 목록이어야 한다')
            got_w = []
        one_w = _one_width(it, tag, errs)
        if widths and kind == 'screen' and verdict == 'done' and not _text(one_w):
            missing = [w for w in widths if w not in (got_w or [])]
            if missing:
                errs.append(f'{tag}: 화면 항목인데 폭 {", ".join(map(str, missing))} 확인이 없다 — '
                            f'두 폭(widths)을 다 재거나 한쪽만인 까닭(one_width)을 적어라(거절 7)')
            else:
                shot = _shot_widths(pdir, [r for r, t in after if t == 'image'], widths)
                lack = [w for w in widths if w not in shot]
                if lack:
                    errs.append(f'{tag}: 화면 항목인데 후 증거에 폭 {", ".join(map(str, lack))} 캡처가 없다 — '
                                f'widths 에 적은 폭마다 그 폭으로 찍은 PNG 를 after 에 둬라(capture --width N, '
                                f'폭은 PNG 머리에서 잰다)(거절 7)')
        for side, label, got in (('before', '전', before), ('after', '후', after)):
            sval = it.get(side) if isinstance(it.get(side), dict) else {}
            if any(t == 'run' for _, t in got) and sval.get('summary') is None:
                errs.append(f'{tag}: {label} 증거에 명령 출력이 있는데 요약 한 줄({side}.summary)이 없다 — '
                            f'읽는 사람이 무엇을 봐야 하는지 사용자 말로 적어라(예: 「실패 표식 3개」)(거절 6)')
    limits = doc.get('limits', [])
    if not isinstance(limits, list) or not all(_text(x) for x in limits):
        errs.append('limits: 비지 않은 문자열 목록이어야 한다')
    stages = doc.get('stages', {})
    if not isinstance(stages, dict) or not all(_text(v) for v in stages.values()):
        errs.append('stages: {칸 이름: 적을 말} 객체여야 한다')
    elif stage_keys is not None:
        bad = [k for k in stages if k not in stage_keys]
        if bad:
            errs.append(f'stages: 이 저장소 사다리에서 세션이 적는 칸이 아니다 — {", ".join(bad)}'
                        f' (쓸 수 있는 칸: {", ".join(stage_keys) or "없음"})')
    if errs:
        raise ProofError(errs)
    return doc


# 사용자 자리 `place`(#20826) — 리포트의 「어디서 보나」에 서는 글이다. `where` 는 확인자에게 주는 자리(작업하는 동안만 뜨는
# 사본의 주소, 인증서와 캡처 지시)라 리포트에 싣지 않는다. 발사문에도 `place` 는 안 실린다(`_ITEM_KEYS`).
PLACE_SEP = ' => '
PLACE_FORMS = ('"이슈 목록 => /issues"(관제소 화면), "단말 목록 => https://…"(웹 주소), "이슈 => #<번호>", '
               '"$ watchdog pc"(칠 명령), "설정 > 알림"(글만). 사용자가 열 자리가 없으면 그렇게 적는다: '
               '"열 화면이 없다. 아래 출력으로 본다"')


def split_place(place):
    """`<글> => <주소>` → (글, 주소). 주소가 없으면 (글, '')."""
    text, sep, addr = place.rpartition(PLACE_SEP)
    return (text.strip(), addr.strip()) if sep else (place.strip(), '')


def _place_errors(it, tag, errs):
    place = it.get('place')
    if not _text(place):
        errs.append(f'{tag}: place 가 비었다 — 배포 뒤 사용자가 이 결과를 볼 자리를 적어라(where 는 확인자 몫이라 '
                    f'리포트에 안 나온다). 꼴: {PLACE_FORMS}(거절 8)')
        return
    if LOOP_URL_RE.search(place) or _LOOP_PORT_RE.search(place):
        errs.append(f'{tag}: place 에 이 PC 에서만 열리는 주소(127.0.0.1·localhost)가 있다 — 사용자는 다른 기기에서 본다. '
                    f'운영 관제소의 같은 화면이면 "<화면 이름> => /<경로>", 사본에만 있는 자리면 주소 없이 글로 적어라(거절 8)')
        return
    text, addr = split_place(place)
    if not text:
        errs.append(f'{tag}: place 의 => 앞 글이 비었다(거절 8)')
    if addr and not (re.fullmatch(r'https?://\S+|#\d+', addr)
                     or re.fullmatch(r'/(?!(?:home|tmp|var|etc|usr|opt|root|mnt)/)[A-Za-z][A-Za-z0-9_\-./?=&#%]*', addr)):
        errs.append(f'{tag}: place 의 => 뒤 주소 꼴을 모른다({addr}) — 꼴: {PLACE_FORMS}(거절 8)')


STATE_LABEL = {'confirmed': '확인됨', 'conflict': '엇갈림', 'session_only': '세션만 확인',
               'checker_only': '독립 확인만', 'not_done': '안 됨', 'unverified': '확인 못 함'}
# 행 = 세션 판정, 열 = 확인자 판정(spec §2.3). 확인자의 '확인 못 함'과 '확인 없음'
# (None)은 같은 열이다.
_TABLE = {'done': {'done': 'confirmed', 'not_done': 'conflict', None: 'session_only'},
          'not_done': {'done': 'conflict', 'not_done': 'not_done', None: 'not_done'},
          'unverified': {'done': 'checker_only', 'not_done': 'not_done', None: 'unverified'}}
_ITEM_KEYS = ('id', 'ask', 'kind', 'where', 'where_before', 'one_width')


def combine(session, checker):
    return _TABLE[session][checker if checker in ('done', 'not_done') else None]


def list_rounds(pdir):
    base = os.path.join(pdir, 'check')
    if not os.path.isdir(base):
        return []
    return sorted(int(n) for n in os.listdir(base)
                  if n.isdigit() and os.path.isdir(os.path.join(base, n)))


def _read_json(path):
    """(값, 오류 글). 파일이 없으면 (None, None)."""
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f), None
    except FileNotFoundError:
        return None, None
    except (OSError, ValueError) as ex:
        return None, f'{os.path.basename(path)} 를 못 읽었다({ex})'


# result.json 항목의 값 모양. 뒤(출처 확인·상태 계산·렌더)는 이 모양을 믿고 쓰므로 읽을 때
# 한 번에 거른다 — 모르는 판정 글은 모양이 맞으니 여기서 안 걸리고 항목별로 다룬다.
_RESULT_FIELDS = (('before', list, 'before 가 목록이 아니다'), ('after', list, 'after 가 목록이 아니다'),
                  ('saw', str, 'saw 가 글이 아니다'), ('reason', str, 'reason 이 글이 아니다'))


def _result_error(result):
    """result.json 모양의 첫 위반을 사람 말로 — 없으면 None. null 칸은 없는 칸과 같다.

    id 는 참거짓(True == 1 이라 1번에 붙는다)과 목록·객체(해시가 안 돼 뒤에서 터진다)만 거른다.
    글이나 null id 는 아무 항목에도 안 붙을 뿐이고, null 판정은 항목별 「을 모른다」로 간다."""
    for pos, e in enumerate(result['items'], 1):
        iid = e.get('id')
        if isinstance(iid, (bool, list, dict)):
            return f'items[{pos}] id 가 정수가 아니다'
        tag = f'{iid}번' if isinstance(iid, int) else f'items[{pos}]'
        if e.get('verdict') is not None and not isinstance(e['verdict'], str):
            return f'{tag} verdict 가 글이 아니다'
        for key, typ, what in _RESULT_FIELDS:
            if e.get(key) is not None and not isinstance(e[key], typ):
                return f'{tag} {what}'
    if result.get('missing') is not None and not isinstance(result['missing'], list):
        return 'missing 이 목록이 아니다'
    return None


def load_round(pdir, n):
    d = os.path.join(pdir, 'check', str(n))
    prompt, perr = _read_json(os.path.join(d, 'prompt.json'))
    result, rerr = _read_json(os.path.join(d, 'result.json'))
    if result is not None and not (isinstance(result, dict) and isinstance(result.get('items'), list)
                                   and all(isinstance(e, dict) for e in result['items'])):
        result, rerr = None, 'result.json 형식이 틀렸다(items 목록이 없다)'
    bad = _result_error(result) if result is not None else None
    if bad:
        result, rerr = None, f'result.json 형식이 틀렸다({bad})'
    if prompt is not None and not isinstance(prompt, dict):
        prompt, perr = None, 'prompt.json 형식이 틀렸다'
    return {'n': n, 'dir': d, 'prompt': prompt, 'result': result, 'error': rerr or perr}


def _abs_files(base, rels):
    """상대 경로 목록 → base 안에 실제로 있는 증거 파일의 절대경로. 밖은 버리고, capture run
    모양이 아닌 JSON 도 버린다 — 확인자 쪽은 validate 를 안 거치니 그런 파일을 증거로 세거나
    렌더가 읽다 터지지 않게 여기서 거른다(세션 쪽은 validate 가 이미 거절했다)."""
    out = []
    for rel in rels or []:
        full = inside(base, rel)
        typ = evidence_type(full) if full and os.path.isfile(full) else None
        if typ is None:
            continue
        if typ == 'run':
            try:
                load_run(full)
            except ProofError:
                continue
        out.append(full)
    return out


def _checker_view(it, rnd, prov):
    """이 항목에 대한 확인자 판정(유효분)과 보여 줄 칸.

    판정은 'done', 'not_done', 'unverified', None(확인 없음). 확인자 증거가 규칙을
    못 채우거나(spec §2.3) 출처 확인에 걸리면(§3.6) 'unverified' 로 센다 — 어느
    쪽이든 「확인됨」은 안 나온다."""
    view = {'raw': None, 'saw': None, 'reason': None, 'why': None,
            'before': [], 'after': [], 'round': rnd['n'] if rnd else None}
    if rnd is None or rnd['result'] is None:
        view['why'] = '독립 확인 없음' + (f' — {rnd["error"]}' if rnd and rnd['error'] else '')
        return None, view
    if not prov.get('ok'):
        view['why'] = prov.get('reason') or '출처 확인 안 됨'
        return 'unverified', view
    asked = {p.get('id'): p for p in (rnd['prompt'] or {}).get('items') or []
             if isinstance(p, dict)}
    judged = rnd.get('judged')      # 상자 밖의 관제소가 출처와 증거를 이미 쟀다(`proof_box`)
    if not judged and any(asked.get(it['id'], {}).get(k) != it.get(k) for k in _ITEM_KEYS):
        view['why'] = f'{rnd["n"]}회차 뒤에 요청이나 자리가 바뀌었다'
        return 'unverified', view
    entry = next((e for e in rnd['result']['items'] if e.get('id') == it['id']), None)
    if entry is None:
        view['why'] = '확인자가 이 항목을 적지 않았다'
        return 'unverified', view
    raw = entry.get('verdict')
    view.update(raw=raw, saw=entry.get('saw'), reason=entry.get('reason'),
                before=_abs_files(rnd['dir'], entry.get('before')),
                after=_abs_files(rnd['dir'], entry.get('after')))
    if judged:
        view['why'] = entry.get('why')
        return raw if raw in VERDICTS else 'unverified', view
    if raw not in VERDICTS:
        view['why'] = f'확인자 판정 {raw!r} 을 모른다'
        return 'unverified', view
    if raw == 'done':
        if not view['after']:
            view['why'] = '확인자가 됨이라 했지만 후 증거가 없다'
            return 'unverified', view
        if it['kind'] in IMAGE_KINDS and not any(evidence_type(p) == 'image' for p in view['after']):
            view['why'] = '확인자가 됨이라 했지만 캡처가 없다'
            return 'unverified', view
    if it['id'] in prov.get('late', set()):
        view['why'] = '확인자 증거가 확인 시간 밖에 생겼다(시간 밖)'
        return 'unverified', view
    return raw, view


def _why(it, state, view):
    """「확인 못 한 것」 칸에 올릴 이유 한 줄."""
    saw = f' — 확인자가 본 것: {view["saw"]}' if view.get('saw') else ''
    if state == 'conflict':
        who = '세션은 됨, 확인자는 안 됨' if it['verdict'] == 'done' else '세션은 안 됨, 확인자는 됨'
        return who + saw
    if state == 'session_only':
        return view.get('why') or f'독립 확인 못 함 — {view.get("reason") or "이유 없음"}'
    if state == 'checker_only':
        return f'세션은 확인 못 함({it.get("reason")}), 확인자는 됨' + saw
    if state == 'not_done' and it['verdict'] == 'unverified':
        return f'세션은 확인 못 함({it.get("reason")}), 확인자는 안 됨' + saw
    return it.get('reason') or view.get('why') or '이유 없음'


def round_history(doc, rounds):
    """'1회차 3번 다름 → 2회차 일치' — 회차마다 확인자 판정을 지금 세션 판정에 댄다."""
    mine = {it['id']: it['verdict'] for it in doc['items']}
    parts = []
    for r in rounds:
        if r['result'] is None:
            parts.append(f'{r["n"]}회차 결과 없음')
            continue
        diff = [e.get('id') for e in r['result']['items']
                if e.get('id') in mine and e.get('verdict') in ('done', 'not_done')
                and e.get('verdict') != mine[e['id']]]
        parts.append(f'{r["n"]}회차 ' + (', '.join(f'{i}번' for i in diff) + ' 다름' if diff else '일치'))
    return ' → '.join(parts) or None


def evaluate(doc, pdir, rounds, prov):
    """항목별 상태와 「확인 못 한 것」 줄. 출처 확인 결과(prov)는 받아 쓴다 — 기록을
    읽는 일은 provenance() 몫이다.

    상태는 마지막 회차로 센다(spec §3.5). 마지막 회차가 결과를 못 남겼으면 앞
    회차로 내려가지 않는다 — 앞 회차는 수리 전 상태를 본 것일 수 있다.

    prov 는 그 마지막 회차의 출처 확인이어야 한다(prov['round']). 다른 회차 것이면
    받지 않고 「출처 확인 안 됨」으로 센다 — 1회차 진짜 확인자의 통과를 2회차에 손으로
    쓴 result.json 에 붙이면 확인됨이 나온다(C2 리뷰 I4, 불변식 1)."""
    prov = prov or {}
    last = rounds[-1] if rounds else None
    if last is not None and prov.get('round') != last['n']:
        prov = {'ok': False, 'late': set(), 'record': None, 'round': last['n'],
                'reason': f'출처 확인 안 됨 — {last["n"]}회차의 출처 확인이 아니다'}
    items, rows = [], []
    for it in doc['items']:
        c, view = _checker_view(it, last, prov)
        state = combine(it['verdict'], c)
        why = None if state == 'confirmed' else _why(it, state, view)
        files = {side: _abs_files(pdir, (it.get(side) or {}).get('files'))
                 for side in ('before', 'after')}
        items.append({**it, 'state': state, 'checker': c, 'view': view, 'why': why, 'files': files})
        if why:
            rows.append(f'{it["id"]}번 {STATE_LABEL[state]} — {why}')
    rows += list(doc.get('limits') or [])
    missing = []
    if last and last['result'] is not None and prov.get('ok'):
        missing = [m for m in last['result'].get('missing') or [] if _text(m)]
        rows += [f'항목표에 없는 요청(확인자가 찾음) — {m}' for m in missing]
    counts = {'total': len(items),
              'confirmed': sum(i['state'] == 'confirmed' for i in items),
              'conflict': sum(i['state'] == 'conflict' for i in items),
              'unverified': len(rows)}
    return {'items': items, 'rows': rows, 'missing': missing,
            'checked': bool(last and last['result'] is not None),
            'last': last['n'] if last else None, 'history': round_history(doc, rounds),
            'record': prov.get('record'), 'counts': counts}


def tail_line(stage, counts=None):
    """카드에서 판정 아래 붙는 줄 — 공통 한 줄에서 '요약: <판정> — ' 을 뺀 부분."""
    if counts is None:
        return stage
    bits = [stage, f'확인됨 {counts["confirmed"]}/{counts["total"]}']
    if counts['conflict']:
        bits.append(f'엇갈림 {counts["conflict"]}')
    bits.append(f'확인 못 한 것 {counts["unverified"]}')
    return ' · '.join(bits)


def summary_line(verdict, stage, counts=None):
    """공통 한 줄(spec §4.3) — 리포트 stdout, 대화 마무리, 폰 알림이 같은 줄을 쓴다.
    counts 가 None 이면 옛 호출(항목표 없음)이라 개수를 붙이지 않는다."""
    return f'요약: {verdict} — {tail_line(stage, counts)}'


# 확인자 에이전트 이름(이슈 #1107) — 플러그인 `watchdog` 이 싣는 이름이 정본이고 안내는 그것을 찍는다.
# 기록 대조는 옛 개인 정의(`agents/independent-checker.md`)로 띄운 회차도 받는다.
CHECKER_TYPE = 'watchdog:independent-checker'
CHECKER_TYPES = (CHECKER_TYPE, 'independent-checker')
PROMPT_TEMPLATE_VERSION = 1
CAPTURE_CMD = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'capture')


def ask_doc(doc):
    """항목표에서 확인자에게 가는 것만 — 요청 원문과 `_ITEM_KEYS`. 세션의 판정과 증거는 없다."""
    return {'request': doc['request'], 'items': [{k: it.get(k) for k in _ITEM_KEYS} for it in doc['items']]}


def ask_sum(doc):
    """`ask_doc` 의 sha256 — 상자(API 세션)가 확인받은 항목표와 리포트의 항목표가 같은지 댄다."""
    return prompt_sum(json.dumps(ask_doc(doc), ensure_ascii=False, sort_keys=True))


def prompt_data(doc, pdir, n, widths=None):
    """발사문을 다시 그릴 재료. capture 경로까지 담는다 — 리포트를 머지 뒤 다른
    자리의 도구로 다시 만들어도 같은 글이 나와야 출처 확인이 선다. 저장소가 화면 폭을
    선언했으면(`repo_widths`) `widths` 도 싣는다 — 선언이 없으면 키가 없고 글은 예전 그대로다."""
    data = {'template': PROMPT_TEMPLATE_VERSION, 'round': n, **ask_doc(doc),
            'result_dir': os.path.join(os.path.realpath(pdir), 'check', str(n)),
            'capture': CAPTURE_CMD}
    if widths:
        data['widths'] = list(widths)
    return data


def render_prompt(data):
    """발사문. prompt.json 만으로 다시 그릴 수 있어야 한다 — 출처 확인이 기록의 첫
    메시지와 글자 그대로 댄다(spec §3.6). 세션 판정, 증거, diff 는 싣지 않는다(§3.2)."""
    rd = data['result_dir']
    lines = [f'Independent check — round {data["round"]} (template {data["template"]}).',
             'Follow your agent definition. Check every item below the way the user would, '
             'at the place it names, and record what you saw.',
             '',
             "The user's request, verbatim:",
             '<<<', data['request'], '>>>',
             '',
             'Items:']
    for it in data['items']:
        lines.append(f'{it["id"]}. [{it["kind"]}] {it["ask"]}')
        lines.append(f'   where: {it["where"]}')
        if it.get('where_before'):
            lines.append(f'   where_before: {it["where_before"]}')
        if it.get('one_width'):
            lines.append(f'   one_width: {it["one_width"]}')
    lines += ['',
              f'Round directory (keep every file you make inside it): {rd}',
              f'Captures: {data["capture"]} shot --url URL --out {rd}/<name>.png '
              '[--width 1280] [--selector CSS] [--wait-for CSS] [--full-page]',
              *([f'Screen items: capture at each width {{{", ".join(map(str, data["widths"]))}}} (--width N) '
                 'unless the item says one_width.'] if data.get('widths') else []),
              f'Command output: {data["capture"]} run --out {rd}/<name>.json [--cwd DIR] -- <command>',
              f'Verdicts: write {rd}/result.json with the Write tool.']
    return '\n'.join(lines)


# 항목표 where 가 증거 자리 안을 가리키는지(#2006). 확인자는 where 대로 밟으므로 그 경로에 닿고,
# 출처 확인(_touches_outside)은 자기 회차 밖의 증거 자리에 닿은 호출을 where 가 시킨 것이어도
# 「독립성 깨짐」으로 센다 — 한 번 닿으면 그 회차 항목이 모두 확인됨 0 이다. 거절하지 않고 경고만 한다.
_WHERE_KEYS = ('where', 'where_before')


def _root_forms(pdir=None):
    """증거 자리 뿌리(PROOF_ROOT)와 이 증거 자리(pdir — 뿌리 밖에 둔 자리도 독립성 검사는 이 자리를
    잰다)를 글에 적을 수 있는 모양들 — 절대경로(받은 모양·실경로), 홈 아래면 `~`·`$HOME`·`${HOME}` 꼴."""
    roots = {f(r) for r in (PROOF_ROOT, pdir) if r for f in (os.path.abspath, os.path.realpath)}
    forms = set(roots)
    home = os.path.expanduser('~')
    for h in {home, os.path.realpath(home)}:
        for r in roots:
            if r.startswith(h + os.sep):
                rest = r[len(h):]
                forms |= {'~' + rest, '$HOME' + rest, '${HOME}' + rest}
    return forms


def where_warnings(doc, pdir=None):
    """항목표 → 경고 줄 목록. 항목의 where·where_before 글에서 증거 자리 안 경로를 찾아 걸린
    경로마다 한 줄. 모양이 틀린 항목표는 건너뛴다(그 거절은 validate 몫이다)."""
    forms = sorted(_root_forms(pdir), key=len, reverse=True)
    pat = re.compile('(?:' + '|'.join(map(re.escape, forms))
                     + f')(?=$|[{_SEP}/])[^{_SEP}]*')
    items = doc.get('items') if isinstance(doc, dict) else None
    out = []
    for pos, it in enumerate(items if isinstance(items, list) else [], 1):
        if not isinstance(it, dict):
            continue
        iid = it.get('id')
        tag = f'{iid}번' if isinstance(iid, int) and not isinstance(iid, bool) else f'items[{pos}]'
        for key in _WHERE_KEYS:
            text = it.get(key)
            if not isinstance(text, str):
                continue
            seen = []
            for m in pat.finditer(text):
                path = _TRAIL_PUNCT.sub('', m.group())
                if path in seen:
                    continue
                seen.append(path)
                out.append(f'경고: {tag} {key} 가 증거 자리 안({path})을 가리킨다 — 확인자가 거기 닿으면 '
                           f'출처 확인이 「독립성 깨짐」으로 읽어 그 회차 항목이 모두 확인됨 0 이 된다. '
                           f'스크립트·입력 파일은 증거 자리 밖(예: ~/.cache/session-tools/<이슈>-…/)에 '
                           f'복사하고 {key} 가 그 자리를 가리키게 고쳐라')
    return out


def _warn_where(doc, pdir):
    for line in where_warnings(doc, pdir):
        print(line, file=sys.stderr)


def make_prompt(pdir, widths=None):
    """다음 회차 check/<N>/ 를 만들고 prompt.json 을 남긴 뒤 (N, 발사문)을 돌려준다.
    틀린 항목표로는 확인자를 부르지 않는다 — 먼저 검증한다. where 가 증거 자리 안을
    가리키면 검증 전에 stderr 로 경고한다(거절은 아니다). `widths` 는 저장소 선언 폭이다
    (CLI 는 `--repo` 에서 `repo_widths` 로 읽는다)."""
    doc = load_items(pdir)
    _warn_where(doc, pdir)
    doc = validate(doc, pdir, widths=widths)
    return write_round(doc, pdir, widths)


def write_round(doc, pdir, widths=None):
    """잰 항목표로 다음 회차 폴더와 prompt.json 을 만든다 → (N, 발사문)."""
    rounds = list_rounds(pdir)
    n = rounds[-1] + 1 if rounds else 1
    d = os.path.join(pdir, 'check', str(n))
    os.makedirs(d)
    data = prompt_data(doc, pdir, n, widths)
    with open(os.path.join(d, 'prompt.json'), 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    return n, render_prompt(data)


def _current_branch():
    r = subprocess.run(['git', 'rev-parse', '--abbrev-ref', 'HEAD'], capture_output=True, text=True)
    b = r.stdout.strip()
    if r.returncode != 0 or not b or b == 'HEAD':
        raise ProofError(['지금 브랜치를 모른다(저장소 밖이거나 detached) — --branch 로 줘라'])
    return b


TIME_SLACK = 120   # 초 — 기록 끝에 두는 여유(spec §3.6 4)


def projects_dir():
    return os.environ.get('PROOF_PROJECTS_DIR') or os.path.join(
        os.path.expanduser('~'), '.claude', 'projects')


def _epoch(ts):
    try:
        return datetime.fromisoformat(ts.replace('Z', '+00:00')).timestamp()
    except (AttributeError, ValueError):
        return None


def read_record(jsonl):
    """subagent 기록 → 첫 메시지 글, 첫/끝 시각(epoch), 도구 호출 [(이름, 입력, cwd)].

    cwd 는 그 호출을 담은 줄에 기록이 적은 작업 자리다 — 상대경로를 풀 때 쓴다(없으면 None). agent 는 `claude --agent` 로 뜬
    세션의 기록에만 있는 에이전트 이름이다."""
    rec = {'path': jsonl, 'first_text': None, 'first': None, 'last': None, 'uses': [], 'agent': None}
    with open(jsonl, encoding='utf-8', errors='replace') as f:
        for line in f:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if not isinstance(d, dict):
                continue
            t = _epoch(d.get('timestamp'))
            if t is not None:
                rec['first'] = t if rec['first'] is None else rec['first']
                rec['last'] = t
            if d.get('type') == 'agent-setting':
                rec['agent'] = d.get('agentSetting')
            msg = d.get('message')
            if not isinstance(msg, dict):
                continue
            content = msg.get('content')
            if rec['first_text'] is None and d.get('type') == 'user':
                if isinstance(content, str):
                    rec['first_text'] = content
                elif isinstance(content, list):
                    rec['first_text'] = '\n'.join(
                        c.get('text', '') for c in content
                        if isinstance(c, dict) and c.get('type') == 'text')
            if d.get('type') == 'assistant' and isinstance(content, list):
                rec['uses'] += [(c.get('name'), c.get('input') or {}, d.get('cwd')) for c in content
                                if isinstance(c, dict) and c.get('type') == 'tool_use']
    return rec


def find_records(prompt_text, session_id=None):
    """발사문과 첫 메시지가 같은 전용 정의 기록들 — 늦은 것부터.

    지금 세션의 기록부터 보고, 없으면 전부 본다(이어달리기에서 앞 세대가 확인한
    경우 — spec §3.6 1)."""
    want = prompt_text.strip()
    base = projects_dir()
    pats = ([os.path.join(base, '*', session_id, 'subagents', 'agent-*.meta.json')]
            if session_id else [])
    pats.append(os.path.join(base, '*', '*', 'subagents', 'agent-*.meta.json'))
    for pat in pats:
        hits = []
        for meta in glob.glob(pat):
            try:
                with open(meta, encoding='utf-8') as f:
                    m = json.load(f)
            except (OSError, ValueError):
                continue
            if not isinstance(m, dict) or m.get('agentType') not in CHECKER_TYPES \
                    or m.get('spawnDepth') != 1:
                continue
            jsonl = meta[:-len('.meta.json')] + '.jsonl'
            if not os.path.isfile(jsonl):
                continue
            rec = read_record(jsonl)
            if (rec['first_text'] or '').strip() == want:
                hits.append(rec)
        if hits:
            return sorted(hits, key=lambda r: r['last'] or 0, reverse=True)
    return []


# 관제소가 상자(API 세션)에서 받은 항목표를 두는 자리(`proofask`) — `<뿌리>/<이슈>/<회차>/` 하나가 증거 자리 하나다. 그 확인자는
# subagent 가 아니라 관제소가 `claude --agent` 로 띄운 세션이고, 어느 세션인지는 관제소가 `launch.json` 에 적는다.
ASK_DIR, LAUNCH = 'proof-ask', 'launch.json'
_SID = re.compile(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}')


def ask_root():
    return os.path.join(os.environ.get('WATCHDOG_HOME') or os.path.expanduser('~/.watchdog'), ASK_DIR)


def is_asked(pdir):
    """관제소가 만든 증거 자리인가. `launch.json` 은 여기서만 믿는다 — 다른 증거 자리의 것은 세션이 손으로 쓸 수 있다."""
    rel = os.path.relpath(os.path.realpath(pdir), os.path.realpath(ask_root())).split(os.sep)
    return len(rel) == 2 and all(p.isdigit() for p in rel)


def prompt_sum(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def launched_records(pdir, n, prompt_text):
    """`launch.json` 이 가리키는 세션의 기록 — 이 회차의 이 발사문으로, 확인자 정의로 떴고 첫 메시지가 발사문과 같을 때만."""
    d, _err = _read_json(os.path.join(pdir, LAUNCH))
    if not isinstance(d, dict) or d.get('n') != n or d.get('sum') != prompt_sum(prompt_text) \
            or not isinstance(d.get('sid'), str) or not _SID.fullmatch(d['sid']):
        return []
    recs = [read_record(p) for p in glob.glob(os.path.join(projects_dir(), '*', d['sid'] + '.jsonl'))]
    return [r for r in recs if r['agent'] in CHECKER_TYPES and (r['first_text'] or '').strip() == prompt_text.strip()]


def _written(rec, result_path):
    """기록 속 Write 호출 가운데 result.json 을 쓴 마지막 호출의 content. 없으면 None."""
    want = os.path.realpath(result_path)
    content = None
    for name, inp, _ in rec['uses']:
        if name == 'Write' and isinstance(inp.get('file_path'), str) \
                and os.path.realpath(inp['file_path']) == want:
            content = inp.get('content')
    return content


# ── 독립성(spec §3.6 3) ──────────────────────────────────────────────────
# 글자 접두만 보면 `<회차>/../../after/1.png` 가 회차 안으로 읽힌다(C2 리뷰 I1). 그래서 입력의
# 경로 낱말을 셸처럼 풀어 어디에 닿는지 재고, 풀 수 없는 모양은 실패로 닫는다.

# 낱말 경계 — 공백·셸 연산자와 = , { } (`..` 조각과 증거 자리 이름의 앞뒤를 가를 때 쓴다).
_SEP = r'''\s'"`;&|()<>{}=,'''
# 낱말 가르기는 중괄호에서 끊지 않는다 — `@{u}..`·`HEAD@{1}` 를 쪼개면 `..` 낱말이 생겨 회차
# 안에서 친 git 범위가 회차 밖으로 읽힌다. `{a,b}` 는 , 에서 끊겨 앞머리(`<자리>/{a`)가 재진다.
# 따옴표는 가르기 전에 뗀다(_unquote) — 셸이 붙은 따옴표 조각을 한 낱말로 잇기 때문이다.
_WORDS = re.compile(r'''[\s'"`;&|()<>=,]+''')
# 단순 명령 가르기 — cd 가 뒤 낱말의 기준 자리를 바꾸는 단위다. 따옴표 안까지는 안 가린다.
_SIMPLE = re.compile(r'\|\||&&|[;|&\n()]')
# `..` 경로 조각. A..B · HEAD~3..HEAD · main...x · @{u}.. 같은 git 범위는 조각이 아니라 안 걸린다
# (그래서 앞 글자 모음에서만 } 를 뺀다 — `}..` 는 @{u} 같은 git 이름의 끝이다).
# curl 의 `@../x` 도 여기 안 든다 — @ 뒤는 _Reach.places 가 붙여 닿는 자리로 재고, 자리가 의심스러울 때만 _AT_UP 으로 닫는다(#20607).
_DOTDOT = re.compile(f'(?:^|[{_SEP.replace("}", "")}/])\\.\\.(?=$|[{_SEP}/])')
# 웹 주소 낱말 — 그 안의 `..` 는 파일 경로가 아니라 서버가 받는 주소다(경로 우회 404 시험, #2092).
# 상대경로로 붙여 풀지 않는다. 낱말 속에 증거 자리 절대경로가 박혀 있으면 그 몫은 여전히 잰다.
_URL = re.compile(r'https?://', re.I)
# Playwright 의 XPath 선택자 — 따옴표 글 맨 앞이나 `>>` 다음에 `xpath=` 로 선다(`locator('xpath=..')`).
# 그 안의 `..` 는 DOM 의 부모 요소지 파일 경로가 아니라, 그 따옴표 글의 끝까지를 지우고 잰다(#2227).
# 따옴표 밖의 `xpath=..` 는 셸 낱말(대입·경로)이고, 닫는 따옴표에 글이 붙으면 셸이 한 낱말로 이으므로
# 둘 다 지우지 않는다. 따옴표 짝은 줄을 넘지 않고 역슬래시로 이스케이프한 따옴표는 건넌다.
# 한 글자 갈래는 역슬래시를 받지 않는다 — `.` 가 역슬래시도 받으면 `\\.` 갈래와 겹쳐, 역슬래시가 이은
# 따옴표 많은 긴 명령에서 지수 되짚기로 끝나지 않는다(#20009). _CSS_ATTR 도 같다.
# 따옴표는 셸 큰따옴표 안의 `\"`(겹치면 `\\\"`)도 받는다(`node -e "…locator(\"xpath=..\")"`, #20650).
_XPATH = re.compile(r"""(?P<q>\\*['"`])(?P<pre>(?:(?:(?!(?P=q))(?:\\.|[^\\\n]))*?>>\s*)?)xpath="""
                    r"""(?:(?!(?P=q))(?:\\.|[^\\\n]))*(?P=q)(?![\w/.~$'"`-])""")


# CSS 속성 선택자 `[href^="../"]` 의 값은 맞춰 볼 글자지 경로가 아니다 — 따옴표 속 값만 지운다(#2227).
# 이름 바로 뒤에 비교 연산자가 와야 하니 셸의 `[ "$a" = "../" ]` 시험은 닮지 않는다.
_CSS_ATTR = re.compile(r"""(?P<head>\[\s*[A-Za-z_][\w-]*\s*[~|^$*]?=\s*)(?P<q>\\*['"])(?:(?!(?P=q))(?:\\.|[^\\\n]))*(?P=q)""")


# 값을 가리는 글 — 글 바꾸기 호출(JS `.replace`·`.replaceAll`, 파이썬 `re.sub`)의 바꿀 글이 통째로
# `<낱말>=..` 이면(`.replace(/token=[^&]+/,'token=..')`) 찍을 글이지 경로가 아니다(#20057). 첫 인자(정규식·
# 따옴표 글·이름)를 끝까지 읽어 그 호출의 둘째 인자만 지운다 — 따옴표 글 `'D=..'` 는 셸 대입이나 명령 인자
# (`env 'D=..' …`, `spawn('make','D=..')`)일 수도 있어 자리로 가린다. 따옴표는 셸 큰따옴표 안의 `\"` 도 받는다.
_MASK = re.compile(r"""(?P<head>\.(?:replace(?:All)?|sub)\(\s*(?:"""
                   r"""/(?:\\.|\[(?:\\.|[^\]\\\n])*\]|[^/\\\[\n])+/[a-z]*"""
                   r"""|[rbuf]*(?P<p>\\?['"`])(?:(?!(?P=p))(?:\\.|[^\\\n]))*(?P=p)"""
                   r"""|[\w.]+)\s*,\s*)"""
                   r"""(?P<q>\\?['"`])[?&]?\w[\w-]*=\.\.&?(?P=q)(?=\s*[,)])""")


def _drop_selectors(t):
    """경로가 아닌 `..` 를 지운 글 — XPath 선택자의 몸, CSS 속성 선택자의 값, 글 바꾸기 호출의 가리는 글.
    `..` 규칙과 경로 낱말이 DOM 선택자와 찍을 글을 파일 경로로 읽지 않게 한다."""
    if 'xpath=' in t:
        t = _XPATH.sub(lambda m: m['q'] + m['pre'] + 'xpath=' + m['q'], t)
    t = _MASK.sub(lambda m: m['head'] + m['q'] * 2, t)
    return _CSS_ATTR.sub(lambda m: m['head'] + m['q'] * 2, t)


_WORD = re.compile(r'''[^\s'"`;&|()<>=,]+''')     # _WORDS 가 가른 낱말 하나
# 낱말 가르기가 끊었지만 셸은 앞뒤와 한 낱말로 잇는 자리 — `$(pwd)/../x` · `` `pwd`/../x `` ·
# `<자리>{,/../../after}` 의 가운데 조각. 이렇게 붙은 낱말은 혼자서는 절대경로처럼 보여도 아니다.
_GLUE_BEFORE, _GLUE_AFTER = ')`,', '`(,'


def _glued(text):
    """text 의 낱말 가운데 앞이나 뒤가 다른 조각에 붙은 것(같은 글자의 낱말이 하나라도 붙었으면 넣는다)."""
    return {m.group() for m in _WORD.finditer(text)
            if (m.start() and text[m.start() - 1] in _GLUE_BEFORE)
            or (m.end() < len(text) and text[m.end()] in _GLUE_AFTER)}


# 코드가 도구에 넘기는 와일드카드 이름 — `a('es_search', index='logs_a_*/../logs_b_*')`, `['x', 'a_*/../b_*']`,
# `"index":"a_*/../b_*"`(#20590). 따옴표 글 하나가 통째로 한 이름이고, 함수 인자·목록 원소·객체 값 자리에 선다.
# 따옴표 안의 `*` 는 셸도 open() 도 펴지 않으니 `a_*` 라는 폴더가 없는 한 파일로 열리지 않는다. 셸 배열
# (`X=('a*/../b')`)은 나중에 펴질 수 있어 뺀다.
_CODE_NAME = re.compile(r"""(?:(?<!=)\(|\[|,|\{|(?<=['"])\s*:)\s*(?:\w+\s*=\s*)?(?P<q>\\?['"])"""
                        r"""(?P<name>[^\s'"`;&|()<>=,$\\{}~/][^\s'"`;&|()<>=,$\\{}]*)(?P=q)(?=\s*[,)\]}])(?!\]\+?=(?!=))""")
# 이름을 펴거나 셸에 넘길 수 있는 글 — 하나라도 있으면 와일드카드 이름도 경로로 본다.
# `popen-gw0` 은 pytest -n 의 임시 폴더 이름이라 여기와 _OPENS 에서 뺀다.
_EXPANDS = re.compile(
    r'normpath|urljoin|abspath|realpath|resolve|dirname|pathlib|rename|glob|symlink|\bln\b|subprocess|popen(?!-gw\d)|spawn|exec|eval|system\s*\(|\$\(|`|<\('
    r'|\bread\b(?!\s*\()|\b(?:mapfile|readarray|xargs|parallel|chmod|[gm]?awk|perl|ruby)\b|\$\{?(?:SHELL|_|BASH_\w+)\b|\bIFS=|\w\s*\(\)\s*[({]|\bfunction\s+[\w.-]+\s*(?:\(\)\s*)?[({]|\balias\b|\bnew URL\b|%2e'
    r'|(?:^|[\s;|&(/])(?:(?:ba|z|da|k|c|tc|fi)?sh|source)(?=[\s;|&()<>]|$)'
    r"""|(?:^|\s)\{\s*(?:'[^':\n]*'|"[^":\n]*")\s*,"""                # 셸의 중괄호 목록 `{'a','b'}`
    r'|\b(?:read|scan)_\w|polars|duckdb', re.I)


# here-doc 하나를 통째로 — 몸에 적은 코드를 꺼낼 때 쓴다(명령을 읽는 것은 _lex 의 몫이다).
_HEREDOC_BODY = re.compile(r"""(?<!<)<<-?[ \t]*(?P<q>['"]?)(?P<end>\w+)(?P=q)(?=[^\n]*\n)(?P<rest>[^\n]*)"""
                      r"""(?P<body>\n(?:(?![ \t]*(?P=end)(?:\n|$))[^\n]*\n)*[ \t]*(?P=end)(?=\n|$))""")
# 파일을 열거나 옮기는 글 — 이름이 든 코드에 이것이 없으면 그 코드는 그 이름으로 파일을 읽을 수 없다.
_OPENS = re.compile(r'open(?!-gw\d)|(?<!sys\.)\bpath\.\w|\b(?:os|fs|shutil|io|Path|posix\w*|import_module|__import__)\b|readFile|readdir|Stream|require'
                    r'|\bload\w*\s*\(|fromfile|getattr|homedir|urllib|urlretrieve|linecache|fileinput|tokenize|runpy|mmap'
                    r'|parse\w*\s*\(|\.read\s*\(|\bimport\s*\(')
# 받은 글을 셸에 넘기지 않는 명령 — 여기 넘긴 글 속 와일드카드 이름만 뺀다.
_CODE_TAKERS = re.compile(r'python[\d.]*|node|curl')
_CODE_FLAG = {'p': re.compile(r'-[A-Za-z]*c'), 'n': re.compile(r'-p?e|-p|--eval|--print')}


def _code_args(name, args):
    """명령에 코드나 자료로 넘긴 글의 _Tok 들 — python·node 는 `-c`·`-e` 바로 뒤 하나, curl 은 인자 모두다.
    python 이 스크립트를 부르면(`python3 …/capture run … -- flock -c "…"`) 그 뒤의 글은 무엇이 받을지 모른다."""
    name = os.path.basename(name)
    if not _CODE_TAKERS.fullmatch(name):
        return []
    if name == 'curl':
        return args
    for i, k in enumerate(args[:-1]):
        if not k.text.startswith('-'):
            break
        if _CODE_FLAG[name[0]].fullmatch(k.text):
            return [args[i + 1]]
    return []


def _plain_names(t, shell=False):
    """따옴표를 떼기 전 글 t 에서, `..` 가 들었지만 파일로 열리지 않는 와일드카드 이름들(#20590).

    `..` 앞 조각에 와일드카드가 있고, `..` 가 이름의 시작 위로 거슬러 오르지 않고, 그 글이 t 에 다른 꼴로는
    안 나올 때만이다. 셸 명령(shell)이면 셸 낱말 하나 안에 따옴표째 든 코드(`python3 -c "…"`)와 here-doc 의 몸만
    보고, 그 글을 받는 명령도 _CODE_TAKERS 뿐이다(`flock -c`·`script -c` 처럼 셸에 넘기는 실행기는 많다). 파일을 여는 글이 든 코드는 안 본다. 셸 문법에 바로 선 따옴표 글은 배열·중괄호·연관 배열의 키로 담겼다가 나중에 펴질 수 있다. 닿는 자리를 잴 수 없다는 이유(_loose_dotdot)만 거둔다 — 아는 자리에 붙여 재는 것은
    그대로라, 증거 자리에서 부른 이름이 회차 밖에 닿으면 여전히 걸린다."""
    if '..' not in t or _EXPANDS.search(t):
        return set()
    codes, others = [t], []
    if shell:
        try:
            words = {(k.start, k.end): k for toks in _lex(t) for k in toks}
            taken = [k for name, args, _ in _commands(t) for k in _code_args(name, args)]
        except _Unsure:
            return set()
        codes = [k.text for k in taken]
        others = [k.text for at, k in words.items() if at not in {(c.start, c.end) for c in taken}]
        for m in _HEREDOC_BODY.finditer(t):    # `cat > x.py <<'E'` · `python3 - <<'E'`
            head = re.split(r'[\n;|&]', t[:m.start()])[-1].split()
            if head and re.fullmatch(_CODE_TAKERS.pattern + '|cat|tee', os.path.basename(head[0])):
                codes.append(m['body'])
    seen = [m['name'] for c in codes if not _OPENS.search(c) for m in _CODE_NAME.finditer(c)]
    flat, out = _unquote(t), set()           # `l*/'..'/2` 처럼 쪼갠 글도 셸에는 같은 낱말이다
    for name in set(seen):
        parts, depth, low = name.split('/'), 0, 0
        for x in parts:
            depth += -1 if x == '..' else x not in ('', '.')
            low = min(low, depth)
        head = '/'.join(parts[:parts.index('..')]) if '..' in parts else ''
        # 셸 쪽에 그 앞 조각이 글자 그대로 서면(`mv l1 'l*'`) 그런 이름의 폴더가 있을 수 있다
        bare = re.sub(r'^(?:\./+)+', '', head)
        if bare and low == 0 and _GLOB.search(head) and not any(bare in o for o in others) \
                and flat.count(name) == seen.count(name):
            out.add(name)
    return out


def _loose_dotdot(word, glued, names=()):
    """`..` 조각이 든 낱말 가운데 judge 로 닿는 자리를 잴 수 없는 것 — 실패로 닫을 몫(#2092).

    웹 주소는 파일 경로가 아니다. 혼자 선 절대경로(~ 를 편 뒤)에 변수·명령 치환·중괄호가 없으면 judge 가
    접고 심링크를 풀어 닿는 자리를 이미 쟀다 — 회차 밖 증거 자리면 거기서 걸렸고, 아니면 통과다.
    남는 것(상대경로, 변수가 든 낱말, 앞뒤 조각에 붙은 낱말, -o<경로> 같은 붙은 꼴)은 기준 자리나 값을
    확신할 수 없어 닫는다. names 는 파일로 열리지 않는 와일드카드 이름이라(_plain_names)
    지우고 잰다 — 낱말에는 `{index:<이름>}` 처럼 괄호가 붙어 온다."""
    for name in names:
        word = word.replace(name, '')
    if not _DOTDOT.search(word):
        return False
    if word in glued:
        return True
    if _URL.match(word):
        return False
    w = os.path.expanduser(word) if word.startswith('~') else word
    return not (os.path.isabs(w) and not any(c in w for c in '$`{}'))
_GLOB = re.compile(r'[*?[]')
# Glob 도구의 pattern 에서 와일드카드(중괄호 목록과 `+(a|b)` 도) 뒤에 선 `..` 조각 — 맞은 폴더가 링크면 `..` 는 그 너머의
# 부모라, 글자로 접은 자리가 진짜 자리라는 보장이 없다(#20607).
_WILD_DOTDOT = re.compile(r'(?:[*?[{(].*?[/{,]|\{)\.\.(?=$|[/,}])')
_HOME_VAR = re.compile(r'\$\{HOME\}|\$HOME(?![A-Za-z0-9_])')
# $PWD 는 지금 자리다 — '.' 로 바꿔 두면 확인자가 옮겨 간 자리에 그대로 붙는다.
_PWD_VAR = re.compile(r'\$\{PWD\}|\$PWD(?![A-Za-z0-9_])')
# 뒤 낱말이 가리키는 자리에서 명령이 돈다(capture run --cwd, git·make·tar -C, env --chdir).
_DIR_FLAGS = ('--cwd', '-C', '--chdir', '--directory')
# 값 전체가 경로 하나인 칸 — 쪼개지 않고 통째로 푼다(공백이 든 경로도 한 경로다).
_PATH_KEYS = {'Read': ('file_path',), 'Write': ('file_path',), 'Edit': ('file_path',),
              'NotebookEdit': ('notebook_path',), 'Glob': ('path',), 'Grep': ('path',)}


class _Reach:
    """증거 자리 뿌리와 자기 회차 — 경로가 뿌리 안이면서 회차 밖(닿으면 안 되는 곳)인지 잰다.

    뿌리는 받은 모양과 실경로 두 벌로 잰다 — 조상에 심링크가 끼면 둘이 다르다. 관제소가 만든 증거 자리는 회차마다 폴더가 따로라
    그 묶음(`ask_root`) 전체를 뿌리로 본다 — 앞 회차의 결과도 읽으면 안 된다."""

    def __init__(self, pdir, n):
        self.home = os.path.expanduser('~')
        roots, self.own = {os.path.abspath(pdir), os.path.realpath(pdir)}, ['check', str(n)]
        if is_asked(pdir):
            self.own = os.path.realpath(pdir).split(os.sep)[-2:] + self.own
            roots = {os.path.abspath(ask_root()), os.path.realpath(ask_root())}
        self.roots = sorted(roots)
        self.pairs = [(r, os.path.join(r, *self.own)) for r in self.roots]
        self.tails = {}                         # thin 이 이미 잰 자리
        forms = set(self.roots)
        for h in {self.home, os.path.realpath(self.home)}:
            forms |= {'~' + r[len(h):] for r in self.roots if r.startswith(h + os.sep)}
        # 증거 자리를 가리키는 글 — 뒤가 끝이거나 / 거나 낱말 경계여야 한다(proof2 는 아니다)
        self.named = re.compile('(?:' + '|'.join(map(re.escape, sorted(forms))) + f')(?=$|[{_SEP}/])')

    def places(self, word, bases, relative=True):
        """낱말 하나가 가리킬 수 있는 절대경로들. 변수·명령 치환처럼 셸이 풀어야 아는 낱말은
        빈 집합이다(그 몫은 부르는 쪽의 실패 규칙이 진다). relative 가 거짓이면 상대 낱말은
        안 푼다 — 실행되지 않는 글(설명, 파일 내용)의 낱말을 경로로 읽지 않으려고."""
        out = {word[i:] for i in (word.find(r, 1) for r in self.roots) if i > 0}   # -o<뿌리>/x
        if word.startswith('~'):                 # ~ · ~/x · ~user/x — 셸처럼(없는 사용자는 그대로)
            word = os.path.expanduser(word)
        if '$' in word or '`' in word:
            return out
        if os.path.isabs(word):
            out.add(word)
        elif relative and not word.startswith('-'):
            out |= {os.path.join(b, word) for b in bases}
        if '@' in word:                          # curl 의 `@<파일>`·`이름@<파일>`·`-d@<파일>` — @ 뒤가 경로다(#20607)
            rest = word.split('@', 1)[1]
            if os.path.isabs(rest):
                out.add(rest)
            elif relative and rest and not _URL.match(word):
                out |= {os.path.join(b, rest) for b in bases}
        return out

    def thin(self, bases, ups=None):
        """앞으로 어떤 낱말을 붙여도 판정이 같을 기준 자리를 하나씩만 남긴다(#20648). `-C` 마다 기준 자리가 배로 늘고
        `cd` 로 옮긴 자리는 다음 호출까지 이어져, 안 솎으면 기록 하나를 재는 데 몇 분이 걸린다.
        디스크에 없고 증거 자리와의 관계도 이미 정해진 꼬리(_tail)는 이름이 무엇이든 단 수만 남는다. ups 는 이번에 붙일
        낱말이 거스를 수 있는 단 수다 — 그보다 깊은 꼬리는 그 낱말에는 모두 같다."""
        if len(bases) < 2 or any(_GLOB.search(r) for r in self.roots):
            return bases
        kept = {}
        for b in bases:
            if b not in self.tails:
                self.tails[b] = self._tail(b)
            key = self.tails[b]
            if ups is not None and not isinstance(key, str) and key[1] > ups:
                key = (key[0], ups + 1, *key[2:])
            kept.setdefault(key, b)
        return set(kept.values())

    def _tail(self, base):
        """접은 절대경로 → 같은 값이면 판정도 같은 열쇠: (꼬리 앞 자리, 꼬리의 단 수, 증거 자리와의
        관계 둘 — 글자로 잰 것과 실경로로 잰 것). 꼬리가 없으면 경로 그대로."""
        if '\0' in base or '**' in base:          # 실경로를 못 푸는 글자, 여러 단에 맞는 글롭 — 합치지 않는다
            return base
        ps = base.split(os.sep)
        for i in range(1, len(ps)):
            head = os.sep.join(ps[:i])
            lex = self._settled(ps[:i + 1])
            if lex is None or os.path.lexists(head + os.sep + ps[i]):
                continue
            real = self._settled(os.path.realpath(head or os.sep).rstrip(os.sep).split(os.sep) + [ps[i]])
            if real is None:
                continue
            # 글롭이 든 경로는 글자로만 재고 아닌 것은 실경로로도 잰다 — 둘이 갈리는 자리의 글롭은 합치지 않는다
            if any(r and not x for r, x in zip(real, lex)) and _GLOB.search(os.sep.join(ps[i:])):
                return base
            return head, len(ps) - i, lex, real
        return base

    def _settled(self, parts):
        """경로 조각들 아래 어디든 judge 가 같으면 그 값(증거 자리에 닿나, 회차 밖에 닿나), 더 내려가 봐야 알면 None."""
        touch = out = False
        for r in self.roots:
            rs = r.split(os.sep)
            if not all(fnmatch.fnmatchcase(a, p) for a, p in zip(rs, parts)):
                continue                        # 갈라졌다 — 이 뿌리에는 안 닿는다
            rest = parts[len(rs):]
            if len(rest) < len(self.own) and rest == self.own[:len(rest)]:
                return None
            touch, out = True, out or rest[:len(self.own)] != self.own
        return touch, out

    def judge(self, path, deep=False):
        """절대경로 하나(글롭 가능) → (증거 자리에 닿나, 회차 밖에 닿나). 정규화(.. 접기)와
        실경로(심링크 풀기) 둘 다로 잰다 — 셸은 .. 를 심링크를 푼 뒤에 따른다.

        `**` 가 여러 조각에 맞는 것은 deep 일 때(Glob 도구)뿐이다 — bash 는 globstar 가 꺼져 있어
        `**` 를 `*` 처럼 한 조각으로 편다. 이걸 가리지 않으면 코드의 `/**` 주석과 마크다운 `**`
        가 모든 경로에 맞는 글롭이 된다(실제 기록 400개에서 31건이 그렇게 걸렸다)."""
        p = os.path.normpath(path)
        if _GLOB.search(p):
            got = [self._glob(p, r, deep) for r in self.roots]
            return any(g is not None for g in got), any(got)
        try:
            real = os.path.realpath(path)  # 접기 전 모양으로 — 접고 풀면 `<링크>/..` 가 링크의 부모로 읽힌다
        except (ValueError, OSError):      # NUL 이 든 낱말 — 실제 기록에서 만났다. 글자대로만 잰다
            real = p
        touch = out = False
        for q in {p, real}:
            for r, own in self.pairs:
                if q == r or q.startswith(r + os.sep):
                    touch = True
                    out = out or not (q == own or q.startswith(own + os.sep))
        return touch, out

    def _glob(self, pat, root, deep):
        """글롭이 뿌리 안에 닿을 수 있으면 회차 밖에도 닿나(참/거짓), 못 닿으면 None.
        deep 이면 `**` 는 조각 여럿에 맞는다. 뿌리 뒤가 곧게 check/<n> 으로 내려갈 때만 회차 안이다."""
        ps, rs, memo = pat.split(os.sep), root.split(os.sep), {}
        if not deep:
            ps = ['*' if s == '**' else s for s in ps]

        def walk(i, j):
            if (i, j) not in memo:
                if j == len(rs):
                    rest = ps[i:]
                    res = rest[:len(self.own)] != self.own
                elif i == len(ps):
                    res = None                  # 뿌리의 조상에서 끝났다 — 뿌리 안에 안 닿는다
                elif ps[i] == '**':
                    got = [walk(i + 1, j), walk(i, j + 1)]
                    res = None if got == [None, None] else any(got)
                else:
                    res = walk(i + 1, j + 1) if fnmatch.fnmatchcase(rs[j], ps[i]) else None
                memo[i, j] = res
            return memo[i, j]
        return walk(0, 0)


def _strings(v, key=''):
    """입력 안의 글 값을 모두 (칸 이름, 글) 로 — 중첩된 목록·객체도 훑는다."""
    if isinstance(v, str):
        yield key, v
    elif isinstance(v, dict):
        for k, x in v.items():
            yield from _strings(x, str(k))
    elif isinstance(v, list):
        for x in v:
            yield from _strings(x, key)


_MIXED_DOTDOT = ' — 증거 자리를 가리키는 입력에 .. 가 섞였다'


_ESC_SLASH = re.compile(r'\\+/')


def _unquote(t):
    """따옴표를 뗀다 — 셸은 붙은 따옴표 조각을 한 낱말로 잇는다(`"$HOME"/x`, `a/'b'/c`).
    낱말 경계는 조금 넓게 잡히지만(따옴표 속 공백도 가른다) 놓치는 쪽이 아니다.
    `\\/` 는 `/` 로 편다 — 따옴표 밖에서는 셸이, `sed 's/…/$R\\/cache/'` 의 치환식에서는 sed 가 그렇게
    읽는다(#20599). 안 펴면 자기 회차 `1\\/cache` 가 `1\\` 라는 다른 폴더로 읽히고, 회차 밖 `after\\/1.png` 는
    놓친다. 정규식 리터럴의 `\\/` 를 보는 _drop_selectors 뒤에 불러야 한다."""
    return _ESC_SLASH.sub('/', t.replace('"', '').replace("'", ''))


def _snip(s, width=60):
    s = ' '.join(s.split())
    return s if len(s) <= width else '…' + s[-width:]


def _snip_at(text, word):
    """걸린 낱말로 끝나는 앞 글 — 낱말이 `..` 하나뿐이어도 어느 자리인지 읽힌다."""
    end = next((m.end() for m in _WORD.finditer(text) if m.group() == word), None)
    if end is None:                       # 글 속 낱말은 끝 문장부호를 뗀 꼴이다
        i = text.find(word)
        end = i + len(word) if i >= 0 else None
    return _snip(text[:end] if end is not None else word)


def _touches_outside(rec, pdir, n):
    """확인자의 도구 호출이 자기 회차(check/<n>) 밖의 증거 자리에 닿는가 — 닿으면 걸린 호출을
    사람 말로(「독립성 깨짐 — …」 이유에 붙는다), 아니면 None.

    푸는 것: 따옴표를 떼고(붙은 조각은 한 낱말), ~·~user·$HOME·$PWD 와 같은 Bash 명령의 리터럴 대입
    (`NAME=<값>`, #1851)을 편다. 상대경로는 확인자가
    있을 수 있는 자리 모두 — 기록 줄의 cwd, 단순 명령 어디에 있든 cd·pushd·popd 로 옮긴 자리(Bash
    의 자리는 호출 사이에 이어진다고 본다), --cwd·-C 가 가리킨 자리 — 에 붙여 정규화와 실경로로
    잰다. `@` 가 든 낱말은 그 뒤도 경로로 잰다(curl 의 `@<파일>`, #20607). Glob 은 path 에 pattern 을 붙이고, 글롭은
    맞을 수 있는 경로로 잰다. pattern 의 와일드카드 뒤에 `..` 가 서면 증거 자리에 닿는 것만으로 닫는다(#20607). 풀 수 없는 모양 둘은
    실패로 닫는다: 증거 자리를 가리키는 입력에 닿는 자리를 잴 수 없는 `..` 조각이 섞였거나(웹 주소와
    혼자 선 절대경로의 `..` 는 잴 수 있다 — _loose_dotdot, #2092. DOM 선택자와 가리는 글 속 `..` 는 읽기 전에
    지운다 — _drop_selectors, #2227·#20057. jq 필터의 `..` 도 그렇다 — _drop_jq, #20584.
    코드 속 와일드카드 이름은 뺀다 — _plain_names, #20590. 찾는 명령의 제외 조건 값은 닿은 경로로 안 센다 — _drop_excludes,
    #20553), 그런 입력에서 풀 수 없는 곳
    (변수·명령 치환)으로 cd 했으면 깨짐이다. here-doc 으로 적은 스크립트의 `cd "$1"` 은 부를 때 준 인자로 푼다 — _read_scripts, #20697.

    이 검사 밖(경로가 입력에 풀린 모양으로 나타나지 않는다 — 에이전트 정의의 처방이 진다): 중괄호
    확장(`{a,b}`), HOME·PWD·리터럴 대입 밖의 셸 변수와 명령 치환으로 만든 경로(위 실패 규칙에 걸리는 모양만
    잡힌다), 스크립트 파일을 거친 실행, 계산해서 만든 경로(`python3 -c` 속 문자열 잇기 등), 증거
    자리를 품은 조상 디렉터리에서 재귀로 찾는 명령(`grep -r ~`, `find ~`)."""
    reach = _Reach(pdir, n)
    here, prev = set(), set()               # Bash 가 옮겨 간 자리(모르면 빈 집합)
    scripts = _Scripts()                    # here-doc 으로 적은 스크립트 — 뒤 호출이 어떤 인자로 부르나까지 본다(#20697)
    for name, inp, rcwd in rec['uses']:
        at = {rcwd} if isinstance(rcwd, str) and os.path.isabs(rcwd) else set()
        for key, text in _strings(inp):
            if name == 'Bash' and key == 'command':
                why, here, prev = _shell_hit(reach, text, at, here, prev, scripts)
            elif key in _PATH_KEYS.get(name, ()):
                why = _path_hit(reach, text, at | here)
            elif name == 'Glob' and key == 'pattern':
                gp = inp.get('path') if isinstance(inp, dict) else None
                base = at | here
                if isinstance(gp, str) and gp:
                    base = {os.path.normpath(p) for p in reach.places(_HOME_VAR.sub(reach.home, gp), base)}
                why = _path_hit(reach, text, base, deep=True)
            else:
                why = _text_hit(reach, text)
            if why:
                return f'{name} 「{why[0]}」{why[1]}'
    unseen = sorted(set(scripts.bodies) - scripts.ran)
    if unseen:
        return f'Bash 「{_snip(unseen[0])}」 — cd 할 곳을 인자로 받는 스크립트인데 부른 자리를 못 읽었다'
    # 링크로 간 자리는 링크가 남아 있을 때만 안다 — 링크를 만든 기록이면 간 곳이 지금 진짜 폴더여야 한다
    gone = sorted(p for p in scripts.went if not os.path.isdir(p) or os.path.realpath(p) != os.path.normpath(p))
    if gone and any(_MAKES_LINK.search(t) for _, inp, _ in rec['uses'] for _, t in _strings(inp)):
        return f'Bash 「{_snip(gone[0])}」 — 만든 스크립트가 cd 한 곳이 확인자가 만든 링크였는지 알 수 없다'
    for name, inp, _ in rec['uses'] if scripts.bodies else ():
        path = str(inp.get('file_path') or '')
        text = '' if name not in ('Write', 'Edit') or path.endswith(('.json', '.md', '.txt')) else '\n'.join(t for _, t in _strings(inp))
        if any(os.path.basename(p) in text for p in scripts.bodies):      # 고쳤거나, 그것을 부르는 스크립트를 만들었다
            return f'{name} 「{_snip(path)}」 — cd 할 곳을 인자로 받는 스크립트를 고치거나 부르는 글이다'
    return None


def _path_hit(reach, text, bases, deep=False):
    """값 전체가 경로 하나인 칸. deep 은 Glob 도구의 pattern — `**` 가 여러 조각에 맞는다.
    걸리면 (조각, 덧붙일 말), 아니면 None — 아래 둘도 같다."""
    t = _PWD_VAR.sub('.', _HOME_VAR.sub(reach.home, text))
    if deep:
        t = t.replace('\\', '')                    # Glob 의 역슬래시는 뒤 글자를 글자로 읽으라는 표지다(#20650)
    got = reach.places(t, bases)
    if any(reach.judge(p, deep)[1] for p in got):
        return _snip(t), ''
    if deep and _WILD_DOTDOT.search(t):
        # `**` 뒤의 `..` 는 몇 단을 거스르는지도 모른다 — `**` 부터는 그 아래 어디든으로 본다
        far = {p.split('**', 1)[0] + '**' if '**' in p else p for p in got}
        if not os.path.isabs(os.path.expanduser(t)):
            far |= set(bases)
        if any(reach.judge(p, deep)[0] for p in far):
            return _snip(t), _MIXED_DOTDOT
    return None


# 글 속 경로 낱말 끝의 문장부호 — 「…/check/1:」 「…/check/1.」 은 문장이 붙은 것이지 다른 자리가
# 아니다(#844). `..`·`/.` 의 점은 경로 조각이라 안 뗀다. 셸 명령에는 안 쓴다(`check/1?` 는 글롭이다).
_TRAIL_PUNCT = re.compile(r'(?<![./])[.:;!?]+$')


def _text_hit(reach, text):
    """실행되지 않는 글(설명, Write 내용, 보고문, 모르는 칸) — 절대경로 낱말과 `..` 규칙만 본다.
    낱말 끝 문장부호는 떼고 잰다."""
    t = _drop_jq(_drop_selectors(_HOME_VAR.sub(reach.home, text)))
    names, t = _plain_names(t), _unquote(t)
    named, loose, glued = bool(reach.named.search(t)), None, _glued(t)
    for raw in filter(None, _WORDS.split(t)):
        w = _TRAIL_PUNCT.sub('', raw)
        if not w:
            continue
        for p in reach.places(w, set(), relative=False):
            touch, out = reach.judge(p)
            if out:
                return _snip(w), ''
            named = named or touch
        loose = loose or (w if _loose_dotdot(w, glued | ({w} if raw in glued else set()), names) else None)
    if named and loose:
        return _snip_at(t, loose), _MIXED_DOTDOT
    return None


_VAR_USE = re.compile(r'\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)')
_NAME = re.compile(r'[A-Za-z_][A-Za-z0-9_]*$')
_DECLARE = ('export', 'readonly', 'local', 'declare', 'typeset')


# 셸이 떼는 역슬래시(#20650) — 뒤 글자에 셸 뜻이 있으면(빈칸·따옴표·변수·글롭·연산자) 떼는 순간 다르게 읽히니 그대로 둔다.
_SLASHED = re.compile(r"""\\[^\s'"\\$`*?\[\]{}~;|&()<>]""")
# 뒤에 선 따옴표 글이 다시 셸 명령이 되는 자리 — `bash -c '…'`, `eval '…'`.
_RUNS_SHELL = re.compile(r"""(?:(?:^|[\s;|&(/'"])(?:(?:ba|z|da|k)?sh|su|script|flock|runuser)(?:\s[^;|&\n]*)?\s-\w*c"""
                         r"""|(?:^|[\s;|&(])eval(?:\s[^;|&\n]*)?)\s+$""")
_TO_SHELL = re.compile(r'(?:^|[\s;|&(/])(?:ba|z|da|k)?sh(?=[\s;|&)<]|$)')     # here-doc 을 연 줄에 셸이 섰다
# `bash -c "…"` 를 풀어 읽는 동안 바깥 셸이 안 펴는 `\$`·`` \` `` 를 맡아 두는 글자 — 안 셸에는 `$`·`` ` `` 다.
_HELD = {chr(0xe000 + k): '$`'[k % 2] for k in range(64)}
_SQ_IN_SQ = re.compile(r"""'(?:\\'|"'")'""")                # 홑따옴표 글에 홑따옴표를 넣는 두 꼴
_ESC_QUOTE = re.compile(r"""\\+(?=['"])""")


def _drop_slashes(t):
    """셸이 떼는 역슬래시를 뗀 명령 글(#20650) — `cat \\../2/x`·`cat .\\./2/x` 는 `../2/x` 를 연다. 따옴표 밖과 그 안의 명령
    치환, 다시 셸이 읽는 글(`bash -c '…'`, 셸에 주는 here-doc)에서만 뗀다. 그 밖의 따옴표 글과 here-doc 몸, 주석의
    역슬래시는 글자다(`grep '\\.\\./'`). 따옴표는 그대로 남겨 뒤의 읽기가 같은 뜻의 셸 글을 받는다."""
    if '\\' not in t:
        return t
    out, i = [], 0
    try:
        while i < len(t):                      # 짝 없이 닫는 괄호는 글자로 두고 이어 읽는다
            got, i = _slash_walk(t, i, '')
            out.append(got)
    except RecursionError:                     # 괄호가 너무 깊다 — 어디가 따옴표 안인지 몰라 모두 뗀다
        return _SLASHED.sub(lambda m: m.group()[1], t)
    return ''.join(out)


def _slash_walk(t, i, close):
    """t 를 i 부터 close(`)`·`` ` ``·`"`)가 나오는 자리까지 읽어 (역슬래시를 뗀 글, 그 자리). `"` 와 `doc`(따옴표 없이 연
    here-doc 의 몸)에서는 역슬래시가 글자고 명령 치환만 푼다. `doc` 과 빈 close 는 끝까지 읽는다."""
    out, n, start, docs, quoted = [], len(t), i, [], close in ('"', 'doc')
    while i < n:
        c = _HELD.get(t[i], t[i])
        if c == '\\':
            if t[i + 1:i + 2] == '\n':
                pass                           # 줄 잇기 — 둘 다 없어진다
            elif not quoted and _SLASHED.match(t, i):
                out.append(t[i + 1])
            else:
                out.append(t[i:i + 2])
            i += 2
        elif c == close and not (c == ')' and re.search(r'\bcase\b(?!.*\besac\b)', t[start:i], re.S)):     # case 의 `x)`
            return ''.join(out), i
        elif c == '`' or (c == '$' and t[i + 1:i + 2] == '(') or (c == '(' and not quoted):
            at = i + (2 if c == '$' else 1)
            got, end = _slash_walk(t, at, '`' if c == '`' else ')')
            out += [t[i:at], got, t[end:end + 1]]
            i = end + 1
        elif quoted:
            out.append(t[i])
            i += 1
        elif c in '\'"':
            again = _RUNS_SHELL.search(t[max(start, i - 300):i])
            if c == '"':
                body, end = _slash_walk(t, i + 1, '"')
                body = _slash_again(t[i + 1:end]) if again else body
            else:
                end = t.find("'", i + 1)
                while again and end >= 0 and _SQ_IN_SQ.match(t, end):
                    end = t.find("'", _SQ_IN_SQ.match(t, end).end())
                end = n if end < 0 else end
                body = t[i + 1:end]
                if again:
                    body = _drop_slashes(_SQ_IN_SQ.sub("'", body)).replace("'", "'\\''")
            out += [c, body, t[end:end + 1]]
            i = end + 1
        elif t.startswith("$'", i):
            try:
                end = _ansi_end(t, i)
            except _Unsure:
                end = n
            out.append(t[i:end + 1])
            i = end + 1
        elif c == '#' and (i == start or t[i - 1] in ' \t\n;|&('):
            end = t.find('\n', i)
            end = n if end < 0 else end
            out.append(t[i:end])
            i = end
        elif t.startswith('<<<', i):
            out.append('<<<')
            i += 3
        elif t.startswith('<<', i) and _HEREDOC.match(t, i):
            m = _HEREDOC.match(t, i)
            docs.append((m['word'], bool(m['q'])))
            out.append(m.group())
            i = m.end()
        elif c == '\n' and docs:
            line = re.split(r'(?<!\\)\n', t[start:i])[-1]
            out.append(c)
            i += 1
            for word, raw in docs:
                m = re.compile(r'^[ \t]*' + re.escape(word) + r'$', re.M).search(t, i)
                if not m:                      # here-doc 이 아니었다(`$((1<<2))`)
                    continue
                body = t[i:m.start()]
                if _TO_SHELL.search(line):
                    body = _drop_slashes(body)
                elif not raw:
                    body = _slash_walk(body, 0, 'doc')[0]
                out += [body, m.group()]
                i = m.end()
            docs = []
        else:
            out.append(t[i])
            i += 1
    return ''.join(out), n


def _slash_again(raw):
    """`bash -c "…"` 의 큰따옴표 속 글 — 바깥 셸이 `\\"`·`\\\\` 를 푼 글을 안 셸이 다시 읽는다. 뗀 뒤 큰따옴표 글로 되돌린다."""
    dollar, tick = (next((c for c in _HELD if _HELD[c] == k and c not in raw), '') for k in '$`')     # 겹마다 다른 글자를 쓴다
    if not (dollar and tick):
        return _SLASHED.sub(lambda m: m.group()[1], raw)
    plain = {'$': dollar, '`': tick, '"': '"', '\\': '\\'}
    got = _drop_slashes(re.sub(r'\\([$`"\\\ue000-\ue03f])', lambda m: plain[_HELD.get(m[1], m[1])], raw))
    return re.sub(r'["\\]', r'\\\g<0>', got).replace(dollar, '\\$').replace(tick, '\\`')


# ── 따옴표 친 here-doc 의 몸(#20865) ──
# `<<'E'` 의 몸은 셸이 안 푼다. 다만 그 글을 나중에 셸이 읽거나 값이 환경·인자로 넘어가면 셸 변수가 정말 닿으니, 셸이 아닌 것이
# 읽는 게 확실한 몸(아래 이름의 파일로 적는 cat, python·node 의 표준 입력)만 가리고 나머지는 지금처럼 푼다.
_CODE_FILE = r"""(?:"[^"\n]+|'[^'\n]+|[^\s"'<>|&;()`]+)\.(?:[cm]?[jt]s|[jt]sx|py|html?|css|json|md|txt|csv|ya?ml|toml|svg)["']?"""
_TO_CODE_FILE = re.compile(rf"""\s*cat\s*(?:>>?\s*(?P<a>{_CODE_FILE})\s*<<\S+|<<\S+\s*>>?\s*(?P<b>{_CODE_FILE}))\s*""")
_TO_CODE = re.compile(r"""\s*(?:[^\s"'`$|()]+\s+|"[^"`|()]*"\s+|'[^'|()]*'\s+|[\w./-]*\$\w+[\w./-]*\s+)*?(?:[\w./-]*/)?(?:python3?(?:\.\d+)?|node|deno|bun)\s[^|()`]*""")
_SHELL_WORD = r"""(?:(?<![\w.-])(?:ba|z|da|k|a|rba)?sh|(?<![\w.-])(?:source|eval|envsubst|xargs|exec)|(?<![^\s;|&(])\.)(?![\w./-])"""
_SHELL_WORDS = re.compile(_SHELL_WORD)
_TAKES_OUTSIDE = re.compile(r'argv|environ|getenv|expandvars|process\.env|\benv\b')           # 몸이 인자나 환경에서 값을 받는다
_SPAWNS = re.compile(r'child_process|\bexec|spawn|subprocess|\bsystem\b|popen|pty\b|expandvars')
_EXPORTS = re.compile(r'\b(?:export|declare|typeset|allexport)\b|\bset\s+-\w*a')
_BODY_AT = re.compile('\ue100(\\d+)\ue101')


def _code_bodies(t):
    """명령 글 → (셸이 안 읽는 따옴표 친 here-doc 몸을 자리표로 바꾼 글, 그 몸들). 확신 있게 못 읽으면 그대로다."""
    spans = []
    try:
        if '<<' not in t or '\ue100' in t:
            return t, []
        _lex(t, spans)
    except (_Unsure, RecursionError):
        return t, []
    outside, last = [], 0
    for at, end in spans:
        outside.append(t[last:at])
        last = end
    outside = ''.join(outside + [t[last:]])
    out, bodies, last = [], [], 0
    for at, end in spans:
        line = t[t.rfind('\n', 0, at - 1) + 1:at - 1]
        opens = [*_HEREDOC.finditer(line)]
        body = t[at:at + t[at:end].rstrip('\n').rfind('\n') + 1]
        if len(opens) != 1 or not opens[0]['q'] or not body or re.match(r'#!.*sh\b', body):
            continue
        seg = next(s for s in re.split(r'&&|;', line) if '<<' in s)
        m = _TO_CODE_FILE.fullmatch(seg)
        if m:                                          # 적은 파일을 셸이 읽나 — `. a.txt`, `cat a.txt | sh`, `eval "$(cat a.txt)"`
            name = re.escape(os.path.basename((m['a'] or m['b']).strip('"\'')))
            if re.search(rf'{_SHELL_WORD}(?![^\n;|&]*\s-\w*c\b)[^\n;|&]*{name}|{name}[^\n;&]*\|[^\n;&]*{_SHELL_WORD}', outside):
                continue
        elif not _TO_CODE.fullmatch(seg) or _SHELL_WORDS.search(seg):
            continue
        out += [t[last:at], f'\ue100{len(bodies)}\ue101\n']
        bodies.append(body)
        last = at + len(body)
    return ''.join(out + [t[last:]]), bodies


def _body_env(body, env, outside):
    """따옴표 친 here-doc 의 몸에서 `$NAME`·`${NAME}` 가 가질 수 있는 값 {이름: 값}. 몸이 글자로 대입한 이름은 그 값이고,
    셸의 값은 환경이나 인자로 몸에 닿을 수 있을 때만 쓴다."""
    out, takes, spawns = {}, bool(_TAKES_OUTSIDE.search(body)), bool(_SPAWNS.search(body))
    for name in {a or b for a, b in _VAR_USE.findall(body)}:
        said = re.findall(rf'(?<![\w$.]){name}\s*=(?![=>])[ \t]*([^\n;]*)', body)
        own = bool(said) and all(s and not _TAKES_OUTSIDE.search(s) for s in said)
        lit = re.fullmatch(r"""(['"`])([^'"`$\\]*)\1\s*""", said[0]) if len(said) == 1 else None
        bare = re.search(rf'(?m)^[ \t]*{name}\s*=(?!=)', body)        # Python 의 `D = sys.argv[1]` — `$D` 는 그 값이 아니다
        passed = _EXPORTS.search(outside) or re.search(rf'(?<![\w$./-]){name}=\S*[ \t]+(?!\w+=)[^\s;&|#]', outside)
        if name in env and (takes and not (own or bare) or passed and (spawns or not own)):
            out[name] = env[name]
        elif lit:
            out[name] = lit[2]
    return out


def _expand_assigned(t, skip=(), given=None):
    """같은 명령 안의 단순 대입 `NAME=<리터럴>` 을 기억해 뒤 단순 명령의 `$NAME`·`${NAME}` 를 그 값으로
    바꾼다(#1851). 값에 `$`·`` ` `` 가 있으면(변수·명령 치환) 풀지 않고, 그 이름을 덮는 것(풀 수 없는
    재대입, 명령 앞 임시 대입, for·read·unset)은 이름을 잊는다 — 잊은 이름은 그대로 남아 지금처럼
    blind 로 잰다. skip 의 이름은 풀지 않는다. 대입은 앞에서 뒤로만 효력이 있고, 대입이 든 단순 명령 자신의 `$NAME` 는 옛 값이다.
    따옴표 친 here-doc 의 몸은 셸이 안 푸니 몸의 값으로만 편다(given 은
    그 몸이 처음부터 가진 값) — _body_env, #20865."""
    env, out, pos = dict(given or {}), [], 0
    t, bodies = _code_bodies(t)
    for m in [*_SIMPLE.finditer(t), None]:
        end = m.start() if m else len(t)
        seg = t[pos:end]
        doc = _BODY_AT.fullmatch(seg) if bodies else None
        if doc:                                    # 몸은 제 줄바꿈으로 끝나고, 몸의 대입은 바깥 셸에 안 남는다
            body = bodies[int(doc[1])]
            got = _expand_assigned(body, skip, _body_env(body, env, t))
            # `${D}../2` — 코드의 폴더 변수는 빗금으로 끝나곤 한다. 못 푼 `..` 로 재게 띄운다
            out.append(re.sub(r'(\$\{\w+\})(?=\.\./)', r'\1/', got))
            pos = m.end()
            continue
        out.append(_VAR_USE.sub(lambda v: v.group() if (v.group(1) or v.group(2)) in skip else env.get(v.group(1) or v.group(2), v.group()), seg))
        if m:
            out.append(m.group())
            pos = m.end()
        try:
            words = shlex.split(seg)
        except ValueError:                 # 따옴표가 단순 명령 경계(; | 등)에 걸려 잘렸다
            words = seg.split()
            for w in words:
                env.pop(w.split('=', 1)[0], None)
            continue
        if words[:1] and words[0] in _DECLARE:
            words = [w for w in words[1:] if not w.startswith('-')]
            pure = True
        else:
            pure = None
        names = []
        for i, w in enumerate(words):
            name, eq, val = w.partition('=')
            if not (eq and _NAME.match(name)):
                break
            names.append((name, val))
        if pure is None:
            pure = len(names) == len(words)
        for name, val in names:
            if pure and '$' not in val and '`' not in val:
                env[name] = val
            elif val not in (f'${name}', f'${{{name}}}'):      # `D=$D node …` 는 값을 안 바꾼다
                env.pop(name, None)
        if words and not names:
            if words[0] in ('for', 'select') and len(words) > 1:
                env.pop(words[1], None)
            elif words[0] in ('read', 'unset', 'mapfile', 'readarray', 'getopts'):
                for w in words[1:]:
                    env.pop(w, None)
    return ''.join(out)


# ── 제외 조건의 값(#20553) ──
# `find … -not -path '<자리>/*'`, `grep --exclude-dir=<자리>` 의 값은 빼라고 적은 글이지 닿은 경로가 아니다.
_FIND_PATHS = ('-path', '-wholename', '-ipath', '-iwholename')
_FIND_ARG = _FIND_PATHS + (
    '-name', '-iname', '-lname', '-ilname', '-regex', '-iregex', '-regextype', '-type', '-xtype', '-maxdepth',
    '-mindepth', '-size', '-perm', '-user', '-group', '-uid', '-gid', '-links', '-inum', '-fstype', '-newer',
    '-anewer', '-cnewer', '-samefile', '-mtime', '-atime', '-ctime', '-mmin', '-amin', '-cmin', '-used')
_FIND_BARE = ('-prune', '-quit', '-true', '-false', '-empty', '-readable', '-writable', '-executable', '-nouser',
              '-nogroup', '-depth', '-d', '-xdev', '-mount', '-noleaf', '-daystart', '-follow', '-warn', '-nowarn',
              '-ignore_readdir_race', '-noignore_readdir_race')
_FIND_ACTS = {'-print': 0, '-print0': 0, '-ls': 0, '-delete': 0, '-printf': 1, '-fprint': 1, '-fprint0': 1,
              '-fls': 1, '-fprintf': 2}
_FIND_EXECS = ('-exec', '-execdir', '-ok', '-okdir')
# 제외 옵션. rg 의 글롭은 `!` 로 시작할 때만 제외다.
_GREP_OPTS = ('--exclude', '--exclude-dir')
_EXCLUDE_OPTS = {'grep': _GREP_OPTS, 'egrep': _GREP_OPTS, 'fgrep': _GREP_OPTS, 'rg': ('--glob', '--iglob', '-g')}


# here-doc 의 시작 — 끝 표지가 통째로 따옴표에 든 꼴(`<<'EOF'`), 역슬래시로 시작한 꼴(`<<\EOF`), 맨 낱말만 읽는다.
_HEREDOC = re.compile(r"""<<(?P<dash>-?)[ \t]*(?P<q>['"]|(?P<bs>\\)?)(?P<word>[\w.-]+)(?(bs)|(?P=q))(?=[\s;|&)<>]|$)""")


# 큰따옴표 안에서도 낱말 여럿으로 펴지는 변수 — `$@`, `${@:2}`, `${a[@]}`, `${!r}`(r 이 `a[@]` 일 수 있다).
_MANY = re.compile(r'\$@|\$\{(?:!|[^}]*@)')
# 읽을 수 있는 `${…}` — 따옴표·괄호·빈칸·치환이 든 것(`${y:-(jq x)}`)은 짝을 못 세니 _Unsure 다.
_BRACED = re.compile(r"""\$\{[^{}()<>`'"\\\s;|&$]*\}""")
_ARRAY = re.compile(r'[A-Za-z_]\w*(?:\[.*\])?\+?=$')          # `a=(` 의 앞 낱말


class _Unsure(Exception):
    """셸이나 find 식을 확신 있게 못 읽었다 — 아무것도 빼지 않고 지금처럼 글자대로 잰다."""


class _Tok:
    """셸 낱말 하나 — 따옴표를 푼 글, 원문 자리, 셸이 더 펴는 글(따옴표 밖 글롭·중괄호, 변수, 명령 치환)이 들었나(live).
    live 가운데 split 은 낱말 여럿이나 0개로 펴질 수 있는 것(따옴표 밖 변수, `"${a[@]}"`), opaque 는 글로 다 못
    읽은 것(명령·프로세스 치환, `$'…'`)이다."""
    __slots__ = ('text', 'start', 'end', 'live', 'split', 'opaque')

    def __init__(self, text, start, end, live, split=False, opaque=False):
        self.text, self.start, self.end, self.live, self.split, self.opaque = text, start, end, live, split, opaque


def _ansi_end(t, i):
    """i 의 `$'` 를 닫는 홑따옴표 자리 — 이 꼴 안에서는 역슬래시가 따옴표를 건넌다."""
    i += 2
    while i < len(t):
        if t[i] == "'":
            return i
        i += 2 if t[i] == '\\' else 1
    raise _Unsure


def _tick_end(t, i):
    """i 의 백틱을 닫는 백틱 자리. 안에 역슬래시가 있으면 한 겹 더 풀어야 해서 _Unsure."""
    end = t.find('`', i + 1)
    if end < 0 or '\\' in t[i:end]:
        raise _Unsure
    return end


def _paren_end(t, i):
    """명령 글 i 부터 읽어 이 겹을 닫는 `)` 자리 — `$(` 나 `<(` 바로 뒤에서 부른다. 짝을 셀 수 없으면 _Unsure."""
    depth, n, start = 0, len(t), i
    quoted = False
    stack = []                                 # 큰따옴표 안에서 연 `$(` 마다 바깥의 depth
    while i < n:
        c = t[i]
        if c == '\\':
            i += 2
            continue
        if t.startswith('${', i) and not _BRACED.match(t, i):
            raise _Unsure
        if c == '`':
            i = _tick_end(t, i)
        elif c == '"':
            quoted = not quoted
        elif quoted:
            if t.startswith('$(', i):
                stack.append(depth)
                depth, quoted = 0, False
                i += 1
        elif t.startswith("$'", i):
            i = _ansi_end(t, i)
        elif c == "'":
            i = t.find("'", i + 1)
            if i < 0:
                raise _Unsure
        elif c == '#' and t[i - 1] in ' \t\n;|&(':
            end = t.find('\n', i)
            i = n if end < 0 else end
            continue
        elif t.startswith('<<<', i):
            i += 2
        elif t.startswith('<<', i):
            raise _Unsure
        elif c == '(':
            depth += 1
        elif c == ')':
            if depth:
                depth -= 1
            elif stack:
                depth, quoted = stack.pop(), True
            elif re.search(r'\bcase\b', t[start:i]):     # `x)` 갈래가 짝을 어긋나게 한다
                raise _Unsure
            else:
                return i
        i += 1
    raise _Unsure


def _lex(t, bodies=None):
    """명령 글 → 단순 명령마다 _Tok 목록. 리다이렉트와 그 대상, here-doc 몸은 뺀다(몸은 명령의 낱말이 아니라
    글이다 — 지울 것이 없으니 그대로 남아 지금처럼 재진다). 명령 치환(`$(…)`·`` `…` ``)과 프로세스 치환은 바깥
    낱말의 한 조각(live)이고, 안 명령은 따로 목록에 넣는다. 안 닫힌 따옴표, 끝 표지를 못 찾은 here-doc 은 _Unsure — 낱말의 짝이 어긋난 채로 빼면 진짜 경로를 지울 수 있다.
    bodies 를 주면 here-doc 몸마다 (시작, 끝)을 담는다."""
    cmds, cur, i, n, skip, docs = [], [], 0, len(t), False, []
    array = None                               # `a=(…)` 안이면 여는 괄호 때의 낱말 수
    while i < n:
        c = t[i]
        if t.startswith('\\\n', i):
            i += 2
        elif c in ' \t\r' or (c == '\n' and array is not None):
            i += 1
        elif c == '(' and array is None and cur and cur[-1].end == i and _ARRAY.match(cur[-1].text):
            array, i = len(cur), i + 1
        elif c == ')' and array is not None:   # 배열에 담은 낱말은 명령도 인자도 아니다 — 읽지 않는다
            del cur[array:]
            array, i = None, i + 1
        elif c == '#':
            while i < n and t[i] != '\n':
                i += 1
        elif t.startswith('<<', i) and not t.startswith('<<<', i):
            m = _HEREDOC.match(t, i)
            if not m:
                raise _Unsure
            docs.append((m['word'], bool(m['dash'])))
            i = m.end()
        elif (c in '<>' and t[i + 1:i + 2] != '(') or t.startswith('&>', i):
            if cur and cur[-1].end == i and cur[-1].text.isdigit():
                cur.pop()                          # 2>… 의 2
            while i < n and t[i] in '<>&|':
                i += 1
            skip = True
        elif c in ';|&()\n':
            if cur:
                cmds.append(cur)
            cur, skip = [], False
            i += 1
            while c == '\n' and docs:              # 이 줄이 연 here-doc 몸을 차례로 건넌다
                (word, dash), body = docs.pop(0), i
                while True:
                    if i >= n:
                        raise _Unsure
                    end = t.find('\n', i)
                    end = n if end < 0 else end
                    line, i = t[i:end], min(end + 1, n)
                    if (line.lstrip('\t') if dash else line) == word:
                        break
                if bodies is not None:
                    bodies.append((body, i))
        else:
            s, buf, live, split, opaque, q = i, [], False, False, False, None
            while i < n:
                c = t[i]
                if c == '\\' and q != "'" and i + 1 < n:
                    if q and t[i + 1] not in '"\\$`\n':
                        buf.append(c)
                    if t[i + 1] != '\n':
                        buf.append(t[i + 1])
                    i += 2
                    continue
                if not q and t.startswith("$'", i):    # 값은 안 푼다 — live 라 이 낱말은 아무도 안 지운다
                    end = _ansi_end(t, i)
                    buf.append(t[i:end + 1])
                    live, opaque, i = True, True, end + 1
                    continue
                if q != "'" and t.startswith('${', i):
                    m = _BRACED.match(t, i)
                    if not m:
                        raise _Unsure
                    split = split or not q or bool(_MANY.match(t, i))
                    buf.append(m.group())
                    live, i = True, m.end()
                    continue
                if q != "'" and (c == '`' or t.startswith('$(', i)
                                 or (not q and t.startswith(('<(', '>('), i))):
                    at = i + (1 if c == '`' else 2)
                    end = _tick_end(t, i) if c == '`' else _paren_end(t, at)
                    for toks in _lex(t[at:end]):       # 안 명령 — 자리는 바깥 글 기준으로 옮긴다
                        cmds.append([_Tok(k.text, k.start + at, k.end + at, k.live, k.split, k.opaque) for k in toks])
                    split = split or not (q or c in '<>')
                    buf.append(t[i:end + 1])
                    live, opaque, i = True, True, end + 1
                    continue
                if q:
                    if c == q:
                        q = None
                    else:
                        live = live or (q == '"' and c in '$`')
                        split = split or (q == '"' and bool(_MANY.match(t, i)))
                        buf.append(c)
                elif c in '\'"':
                    q = c
                elif c in ' \t\r\n;|&()<>':
                    break
                else:
                    live = live or c in '$`*?[{'
                    split = split or c in '$`*?[' or (c == '{' and t[i + 1:i + 2] not in ('}', ' ', '\n', ''))
                    buf.append(c)
                i += 1
            if q or (docs and '\n' in t[s:i]):     # 여러 줄 따옴표가 here-doc 을 연 줄에 걸치면 몸의 시작을 모른다
                raise _Unsure
            if not skip:
                cur.append(_Tok(''.join(buf), s, i, live, split, opaque))
            skip = False
    if docs or array is not None:
        raise _Unsure
    if cur:
        cmds.append(cur)
    return cmds


def _is_capture(word, t):
    """단순 명령의 첫 낱말이 capture 인가 — `C=<…>/capture; $C run …` 처럼 글에서 한 번만 대입한 변수도 본다."""
    m = _VAR_USE.fullmatch(word)
    if m:
        got = re.findall(r'(?<![\w$])' + (m[1] or m[2]) + r'=([^\s;|&]*)', t)
        word = got[0].strip('\'"') if len(got) == 1 else ''
    return os.path.basename(word) == 'capture'


def _commands(t, strict=False):
    """명령 글 → 단순 명령마다 (친 그대로의 이름, 인자의 _Tok 들, xargs 를 거쳤나). `capture run … --` 와 감싸는 명령,
    예약어는 뗀다. 뗀 것에 몇 낱말인지 모르는 것이 있으면 그 명령은 건너뛴다(strict 면 _Unsure). 확신 있게 못 읽으면 _Unsure."""
    for toks in _lex(t):
        words = [k.text for k in toks]
        if '--' in words and _is_capture(words[0], t):     # capture run … -- <명령>
            toks = toks[words.index('--') + 1:]
            words = [k.text for k in toks]
        rest, via_xargs = _strip_head(words)
        if rest and not any(k.split and not _ASSIGN.match(k.text) for k in toks[:len(toks) - len(rest)]):
            yield rest[0], toks[len(toks) - len(rest) + 1:], via_xargs
        elif rest and strict:
            raise _Unsure


def _find_excluded(toks):
    """find 의 인자 → 제외 조건 값의 _Tok 들.

    부정(`-not`·`!`)이나 `-prune` 이 걸린 `-path` 값 가운데 정말로 막는 것만 낸다. 글자 짝만 보면
    `-not -path X -o -print`(X 만 찍는다)나 `-exec cat {} + -not -path X`(먼저 읽는다)를 제외로 잘못
    읽으므로, 값이 맞는다고 놓고 식을 참·거짓·모름으로 풀어 어느 동작에도 이르지 않음이 확실한지 본다."""
    i, n = 0, len(toks)
    while i < n and not (toks[i].text in ('(', '!') or
                         (toks[i].text.startswith('-') and toks[i].text not in ('-H', '-L', '-P'))):
        i += 1
    starts = [k for k in toks[:i] if k.text not in ('-H', '-L', '-P')]
    absolute = bool(starts) and all(k.text.startswith('/') for k in starts)
    pos, leaves = i, []                        # leaves: [값, 제외 꼴인가]
    # -depth(-delete 가 켠다)면 -prune 이 안 듣고, -mindepth 위에서는 시험하지 않는다
    words = {k.text for k in toks}
    prunes = not words & {'-depth', '-d', '-delete', '-mindepth'}

    def peek():
        return toks[pos].text if pos < n else None

    def take():
        nonlocal pos
        if pos >= n:
            raise _Unsure
        pos += 1
        return toks[pos - 1]

    def listing():
        kids = [either()]
        while peek() == ',':
            take()
            kids.append(either())
        return ('list', kids)

    def either():
        kids = [both()]
        while peek() in ('-o', '-or'):
            take()
            kids.append(both())
        return ('or', kids)

    def both():
        kids = [one()]
        while peek() not in (None, ')', ',', '-o', '-or'):
            if peek() in ('-a', '-and'):
                take()
            kids.append(one())
        return ('and', kids)

    def one():
        tok = take()
        w = tok.text
        if tok.live:
            raise _Unsure
        if w in ('!', '-not'):
            return ('not', [one()])
        if w == '(':
            got = listing()
            if take().text != ')':
                raise _Unsure
            return got
        if w in _FIND_PATHS:
            leaves.append([take(), False])
            return ('path', len(leaves) - 1)
        if w in _FIND_ARG or (w.startswith('-newer') and len(w) == 8):
            take()
            return ('test', w)
        if w in _FIND_BARE:
            return ('test', w)
        if w in _FIND_ACTS:
            for _ in range(_FIND_ACTS[w]):
                take()
            return ('act', w)
        if w in _FIND_EXECS:
            prev = None
            while True:
                x = take().text
                if x == ';' or (x == '+' and prev == '{}'):
                    return ('act', w)
                prev = x
        raise _Unsure

    if pos >= n:
        return []
    tree = listing()
    if pos < n:
        raise _Unsure

    def run(node, k, reach, other, seen, excl=False):
        """값 k 가 맞을 때 node 의 값(참·거짓, 모르면 None). reach 는 node 가 도는가, other 는 다른 `-path` 의 값.
        seen 에 동작과 -prune 이 도는가를 모으고, 부정·-prune 이 걸린 잎에 제외 꼴 표시를 한다."""
        kind, body = node
        if kind == 'path':
            leaves[body][1] = leaves[body][1] or excl
            return True if leaves[body][0].text == leaves[k][0].text else other
        if kind == 'act':
            seen['act'].append(reach)
            return None if body in _FIND_EXECS or body == '-delete' else True
        if kind == 'test':
            if body == '-prune':
                seen['prune'].append(reach)
            return {'-prune': True, '-true': True, '-false': False}.get(body)
        if kind == 'not':
            got = run(body[0], k, reach, other, seen, True)
            return None if got is None else not got
        value = kind != 'or'
        for at, kid in enumerate(body):
            pruned = kind == 'and' and ('test', '-prune') in body[at + 1:]
            if kind == 'list':
                value = run(kid, k, reach, other, seen, excl)
                continue
            stop = kind == 'or'                    # 이 값이면 뒤가 안 돈다
            go = False if value is stop else None if value is None else True
            go = False if reach is False or go is False else None if None in (reach, go) else True
            got = run(kid, k, go, other, seen, excl or pruned)
            if value is not stop:
                value = got if got is stop or value is not None else None
        return value

    out, bare = [], []                         # bare: 밑을 안 덮는 부정 — 짝 `X/*` 이 덮으면 함께 낸다
    for k, (tok, _) in enumerate(leaves):
        seen = {'act': [], 'prune': []}
        whole = run(tree, k, True, None, seen)
        alone = {'act': [], 'prune': []}
        run(tree, k, True, False, alone)
        cut = prunes and True in alone['prune']    # 이 자리 밑으로 내려가지 않는다
        literal = not _GLOB.search(tok.text)
        # 값이 그 밑까지 덮나 — `X/*` 는 find 에서 `/` 도 넘는다. 글자 그대로의 이름은 -prune 이 있어야 덮는다
        covers = tok.text.endswith('*') or (cut and not tok.text.endswith('/'))
        same = tok.text.startswith('*') or tok.text.startswith('/') == absolute    # 시작 자리와 꼴이 같아야 맞는다
        # 동작이 없으면 식이 참인 것을 찍는다. 이미 아는 글자 그대로의 이름 하나가 찍히는 것은 괜찮다
        quiet = all(a is False for a in seen['act']) if seen['act'] else whole is False or (literal and cut)
        if leaves[k][1] and not tok.live and same and quiet:
            (out if covers else bare).append(tok)
    covered = {k.text for k in out}
    return out + [k for k in bare if k.text + '/*' in covered]


def _opt_excluded(name, toks, roots):
    """grep·rg 의 제외 옵션 값의 _Tok 들(`--옵션=값` 이면 그 낱말 통째).

    찾는 자리가 모두 절대경로일 때만 잰다. 증거 자리를 품지 않는 자리에서 찾으면 제외 값은 아무 데도 안 닿고,
    품는 자리에서 찾으면 정말로 막는 꼴(`--exclude-dir=<글자 그대로의 자리>`)만 뺀다 — grep 의 `--exclude=X/*` 와
    rg 의 `!/절대경로/**` 는 막지 못한다(실측)."""
    opts, out, k = _EXCLUDE_OPTS[name], [], 0
    places = _operands(name, [t.text for t in toks])
    if not places or not all(p.startswith('/') for p in places) or any(t.live and t.text in places for t in toks):
        raise _Unsure
    real = {f(p).rstrip('/') + '/' for p in places for f in (os.path.normpath, os.path.realpath)}
    apart = not any((r + '/').startswith(p) for r in roots for p in real)
    while k < len(toks):
        w, val, opt = toks[k].text, None, None
        if w == '--':
            break
        if w in opts:
            opt, k = w, k + 1
            if k < len(toks):
                val, text = toks[k], toks[k].text
        elif w.startswith(tuple(o + '=' for o in opts if o.startswith('--'))):
            val, (opt, text) = toks[k], w.split('=', 1)
        elif name == 'rg' and w.startswith('-g'):
            val, text = toks[k], w[2:]
        elif w in ('--file', '--regexp') or re.match(r'-[A-Za-z]*[efmABC]$', w):
            k += 1                             # 다음 낱말은 옵션이 아니라 이 옵션의 값이다
        if val and not val.live and (name != 'rg' or re.match(r'!(?!!)', text)):
            if apart or (opt == '--exclude-dir' and not _GLOB.search(text) and not text.endswith('/')):
                out.append(val)
        k += 1
    return out


def _drop_excludes(t, roots=()):
    """찾는 명령의 제외 조건 값을 지운 글(#20553). 값 하나만 지우고 시작 자리, 부정 없는 `-path`, `-exec` 뒤의
    글, 이어진 명령은 그대로 둔다. 셸이 먼저 펴는 값(따옴표 없는 글롭)은 셸이 그 자리를 읽으므로 안 지운다.
    확신 있게 못 읽은 명령도 그대로다."""
    try:
        cmds = list(_commands(t))
    except _Unsure:
        return t
    spans = []
    for name, args, via_xargs in cmds:
        if via_xargs:                      # xargs 는 찾을 자리를 표준 입력에서 받는다
            continue
        name = os.path.basename(name)
        try:
            if name == 'find':
                got = _find_excluded(args)
            elif name in _EXCLUDE_OPTS:
                got = _opt_excluded(name, args, roots)
            else:
                continue
        except _Unsure:
            continue
        spans += [(k.start, k.end) for k in got]
    for s, e in sorted(spans, reverse=True):
        t = t[:s] + "''" + t[e:]
    return t


# ── jq 필터의 `..`(#20584) ──
# jq 의 `..` 는 값 전체를 재귀로 내려가는 연산자다. 필터 인자 하나만 가려내 그 안의 연산자를 지운다.
_JQ_VALUES = {'--arg': 2, '--argjson': 2, '--slurpfile': 2, '--rawfile': 2, '--indent': 1}
_JQ_BARE = re.compile(r'-[rjanRscCMSeb]+$|--(?:raw-output0?|join-output|ascii-output|null-input|raw-input|slurp|'
                      r'compact-output|color-output|monochrome-output|sort-keys|exit-status|binary|tab|unbuffered|'
                      r'stream|stream-errors|seq|args|jsonargs)$')
_JQ_FILE = re.compile(r'-[A-Za-z]*[fL]|--(?:from-file|library-path)')
# 이름이 jq 인 다른 스크립트(`./jq`)는 첫 낱말도 파일로 읽을 수 있다.
_JQ_NAMES = ('jq', '/usr/bin/jq', '/bin/jq', '/usr/local/bin/jq')


def _jq_filter(args):
    """jq 의 인자 → 필터 _Tok. 필터를 파일에서 읽거나(`-f`), 모르는 옵션이나 몇 낱말인지 모르는 것이 앞서면 None —
    첫 낱말이 파일일 수 있다."""
    if any(_JQ_FILE.match(k.text) for k in args):
        return None
    i = 0
    while i < len(args) and not args[i].split:
        w = args[i].text
        if w == '--':
            i += 1
            break
        if args[i].live and w.startswith('$'):     # `"$o"` — 옵션일지 필터일지 값을 봐야 안다
            return None
        if not w.startswith('-'):
            break
        if w not in _JQ_VALUES and not _JQ_BARE.match(w):
            return None
        for k in args[i + 1:i + 1 + _JQ_VALUES.get(w, 0)]:
            if k.split:
                return None
        i += 1 + _JQ_VALUES.get(w, 0)
    # `--` 뒤의 `"$o"` 는 무엇이든 필터다 — 지울 것이 글에 없을 뿐이다
    # import·include 는 다른 파일을 읽는 프로그램이라 손대지 않는다
    return args[i] if i < len(args) and not (args[i].split or args[i].opaque or
                                             re.search(r'\b(?:import|include)\b', args[i].text)) else None


def _jq_no_descent(prog):
    """jq 프로그램에서 연산자 `..` 를 지운 글. 문자열 속 `..` 는 남긴다 — `"../x"` 는 찍어서 다른 명령에 넘기거나
    `import` 가 읽는 경로일 수 있다. 문자열에 끼운 식(`"\\(..)"`)은 다시 프로그램이다.
    `/`·`$`·역슬래시에 붙은 `..`(`../2/a.json`)도 남긴다 — jq 식으로는 뜻이 없는 경로 모양이라, 셸이 실행할 때 편
    `-f` 처럼 필터 자리를 잘못 짚게 하는 꼴이 있어도 파일 경로를 지우지 않는다."""
    out, i, stack = [], 0, []                  # stack: '"' 는 문자열 속, 수는 끼운 식의 열린 괄호 수
    while i < len(prog):
        c, step = prog[i], 1
        if stack and stack[-1] == '"':
            if c == '\\':
                step = 2
                if prog.startswith('\\(', i):
                    stack.append(0)
            elif c == '"':
                stack.pop()
        elif c == '"':
            stack.append('"')
        elif c == '#':                         # 주석 — 줄 끝까지 따옴표를 세지 않는다
            step = len(prog[i:].split('\n', 1)[0])
        elif prog.startswith('..', i) and prog[i + 2:i + 3] not in ('/', '$', '\\') and prog[i - 1:i] not in ('/', '\\'):
            i += 2
            continue
        elif c in '()' and stack:
            stack[-1] += 1 if c == '(' else -1
            if stack[-1] < 0:
                stack.pop()
        out.append(prog[i:i + step])
        i += step
    return ''.join(out)


def _drop_jq(t, depth=0):
    """jq 필터의 재귀 내려가기 `..` 를 지운 글(#20584). 필터 인자 하나만 고치고 파일 인자, 이어진 명령은 그대로
    둔다. `bash -c '<명령>'` 은 안 명령을 다시 읽는다. 확신 있게 못 읽은 명령은 그대로다. 변수를 값으로 펴기 전의
    글에 부른다 — _expand_assigned 는 조건 뒤의 대입(`… && o=-r`)도 믿어서, 편 글로는 필터 자리를 잘못 짚는다."""
    if not re.search(r'\bjq\b', t) or re.search(r'\bjq\s*\(\s*\)|\b(?:function|alias)\s+jq\b|\bPATH=', t):   # 다른 jq 일 수 있다
        return t
    try:
        cmds = list(_commands(t))
    except _Unsure:
        return t
    spans, todo = [], [(name, args) for name, args, _ in cmds]
    while todo:
        name, args = todo.pop()
        tok, new = None, None
        if os.path.basename(name) == 'find':   # -exec <명령> ';' — 끝 표지까지가 한 명령이다
            at = next((i for i, a in enumerate(args) if a.text in _FIND_EXECS), None)
            if at is not None and not any(a.split for a in args[:at]):
                end = next((i for i in range(at + 1, len(args)) if args[i].text == ';' or
                            (args[i].text == '+' and args[i - 1].text == '{}')), len(args))
                rest, _ = _strip_head([a.text for a in args[at + 1:end]])
                if rest:
                    todo.append((rest[0], args[end - len(rest) + 1:end]))
                todo.append(('find', args[end + 1:]))
            continue
        if name in _JQ_NAMES:
            tok = _jq_filter(args)
            new = _jq_no_descent(tok.text) if tok else None
        elif os.path.basename(name) in _SHELLS and depth < 3:
            k = next((i for i, a in enumerate(args) if re.fullmatch(r'-[a-z]*c[a-z]*', a.text)), None)
            tok = args[k + 1] if k is not None and k + 1 < len(args) else None
            tok = None if tok and (tok.split or tok.opaque) else tok
            new = _drop_jq(tok.text, depth + 1) if tok else None
        if tok and new != tok.text:
            spans.append((tok.start, tok.end, new))
    for s, e, new in sorted(spans, reverse=True):
        t = t[:s] + "'" + new.replace("'", "'\\''") + "'" + t[e:]
    return t


# ── 파이썬 코드가 찍기만 하는 `..`(#20583) ──
# `python3 -c "print('..', x)"` 의 `..` 는 화면에 찍는 글이지 경로가 아니다. 막을 것을 세지 않고 풀 것을 적는다 —
# 문법 나무로 읽어 `..` 가 모두 print 로만 흘러가고, 찍은 글을 셸이 받아 쓰지 않을 때만 푼다.
_PY = re.compile(r'(?:/usr/bin/)?python(?:3(?:\.\d+)?)?')
_PY_FLAGS, _PY_CODE = re.compile(r'-[IEsSBuOqb]+'), re.compile(r'-[IEsSBuOqb]*c')
# 표준 출력을 가로채거나 print 를 바꿔 끼우는 데 쓰이지 않는 모듈. 아래 이름과 속성은 그 길이거나 코드 글 자체를 되읽는다
_PY_MODULES = {'json', 're', 'sys', 'html', 'math', 'datetime', 'time', 'collections', 'itertools', 'textwrap', 'string',
               'base64', 'hashlib', 'unicodedata', 'difflib', 'statistics', 'csv', 'urllib', 'ssl', 'sqlite3', 'glob'}
_PY_NAMES = {'exec', 'eval', 'compile', 'globals', 'locals', 'vars', 'getattr', 'setattr', 'delattr', 'breakpoint'}
_PY_ATTRS = re.compile(r'_*(?:stdout|sys|os|modules|builtins|inspect|traceback|linecache)_*|(?:gi|cr|ag)_(?:code|frame)|tb_frame|co_\w+'
                       r'|f_(?:code|back|locals|globals|builtins)')
_PY_SYS = {'stdin', 'stderr', 'argv', 'exit', 'version', 'version_info', 'maxsize'}      # sys 에서 쓸 수 있는 것
# 자기 명령 글을 되읽는 셸 자리(앞 명령의 마지막 인자 `$_`, `$BASH_COMMAND`)와 다른 파이썬이 돌게 하는 대입
_SH_REREADS = re.compile(r'\$\{?[!#]?(?:_(?!\w)|BASH)|/proc\b'
                         r'|\b(?:PATH|PYTHON(?!(?:UTF8|IOENCODING|UNBUFFERED|DONTWRITEBYTECODE)=)\w*|BASH_ENV)=')
# 값을 그대로 담아 위로 넘기는 식 (노드, 칸) — 여기 없는 자리(함수 인자, 대입, 반복할 목록)에 선 글은 안 푼다
_PY_CARRIES = {(ast.IfExp, 'body'), (ast.IfExp, 'orelse'), (ast.BinOp, 'left'), (ast.BinOp, 'right'), (ast.BoolOp, 'values'),
               (ast.JoinedStr, 'values'), (ast.FormattedValue, 'value'), (ast.List, 'elts'), (ast.Tuple, 'elts'),
               (ast.Set, 'elts'), (ast.Dict, 'keys'), (ast.Dict, 'values'), (ast.ListComp, 'elt'), (ast.SetComp, 'elt'),
               (ast.GeneratorExp, 'elt'), (ast.DictComp, 'key'), (ast.DictComp, 'value'), (ast.Starred, 'value')}
# 단순 명령 사이나 뒤에 와도 찍은 글을 딴 데로 안 보내는 것 — 표준 입력을 여는 `<`, 표준 오류를 버리는 `2>`
_QUIET = r"""(?:[ \t]|\\\n|2>&1|2>[ \t]*/dev/null(?![^\s;|&<>()])|<[ \t]*(?:"[^"`()\\]*"|'[^']*'|[^\s;|&<>()'"`\\]+))*"""
_QUIET_GAP, _QUIET_END = re.compile(_QUIET), re.compile(_QUIET + r'(?P<end>$|[;\n]|&&|\|\||\|(?!&)|&(?!>))')
_PASSERS = ('head', 'tail', 'cat', 'cut', 'grep')              # 표준 입력을 글로만 읽어 화면에 내는 명령
# 출력을 묶어 돌리거나 이름을 바꾸거나 자기 명령 글을 되읽는 낱말
_REWIRES = {'{', '}', 'function', 'coproc', 'exec', 'alias', 'nohup', 'ps', 'pgrep', 'history', 'fc'}
# `capture run --out` 은 찍은 글을 파일에 담는다 — 같은 명령의 나머지가 이것뿐일 때만 셸이 그 글을 받아 쓰지 않는다
_LOOKERS = {'cd', 'ls', 'cat', 'head', 'tail', 'cut', 'grep', 'wc', 'jq', 'echo', 'printf', 'mkdir', 'sleep', 'true',
            'for', 'done', 'fi'}
_BARE_DOTDOT = re.compile(r'(?<![./\w])\.\.(?![./\w])')
_ANY_DOTDOT = re.compile(r'(?<![.\w])\.\.(?![.\w])')


def _is_print(node):
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == 'print'


def _only_prints(code):
    """파이썬 코드에 선 `..` 가 모두, print 로 찍히기만 하는 글자열에 들었나."""
    if re.search(r'/\\*\.\.|\.\.\\*/', code) or re.search(r'/proc\b|\b__\w+', code):
        return False
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('ignore')            # 코드 속 '\d' 의 경고가 우리 출력에 섞이지 않게
            tree = ast.parse(code)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return False
    nodes = list(ast.walk(tree))
    up = {kid: (node, field) for node in nodes for field, val in ast.iter_fields(node)
          for kid in (val if isinstance(val, list) else [val]) if isinstance(kid, ast.AST)}

    def printed(node):
        at = up.get(node)
        while at:
            parent, field = at
            if (type(parent), field) in _PY_CARRIES:
                at = up.get(parent)
            elif isinstance(parent, ast.Attribute) and parent.attr in ('join', 'format') and up[parent][1] == 'func':
                at = up.get(up[parent][0])             # `' .. '.join(…)` 의 값도 글이다
            else:
                if isinstance(parent, ast.keyword) and parent.arg in ('sep', 'end'):
                    parent, field = up[parent][0], 'args'
                return field == 'args' and _is_print(parent) and all(k.arg in ('sep', 'end', 'flush') for k in parent.keywords)
        return False

    total = shown = 0
    for node in nodes:
        if isinstance(node, ast.ClassDef):             # 연산자를 바꾼 객체가 글을 받을 수 있다
            return False
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names = [node.module or ''] if isinstance(node, ast.ImportFrom) else [a.name for a in node.names]
            if any(a.name == '*' for a in node.names) or not {x.split('.')[0] for x in names} <= _PY_MODULES:
                return False
            if names == ['sys'] and isinstance(node, ast.ImportFrom) and not {a.name for a in node.names} <= _PY_SYS \
                    or any(a.name == 'sys' and a.asname for a in node.names):
                return False
            if isinstance(node, ast.ImportFrom) and names != ['sys'] and any(_PY_ATTRS.fullmatch(a.name) for a in node.names):
                return False
        if isinstance(node, ast.Attribute) and _PY_ATTRS.fullmatch(node.attr):      # `re.sys` 로 돌아 들어가는 것도
            return False
        if isinstance(node, ast.Name) and node.id in _PY_NAMES:
            return False
        if isinstance(node, ast.Name) and node.id == 'sys' and \
                not (isinstance(up[node][0], ast.Attribute) and up[node][0].attr in _PY_SYS):
            return False
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            n = len(_DOTDOT.findall(node.value))
            total += n
            shown += n if n and printed(node) else 0
    # print 라는 이름이 부르는 자리에만 나와야 한다 — 대입·정의·import 로 다른 것이 되지 않았다
    return shown == total == len(_DOTDOT.findall(code)) and \
        sum(map(_is_print, nodes)) == len(re.findall(r'\bprint\b', code))


def _on_screen(t, cmds, toks):
    """단순 명령 toks 의 표준 출력이 화면으로만 나가나 — 파일로 돌리거나 모르는 명령이 이어받으면 거짓."""
    before = re.split(r'[;|&\n]', t[:toks[0].start])[-1]       # `> a.sh python3 …`
    if before.strip() or not all(_QUIET_GAP.fullmatch(t, a.end, b.start) for a, b in zip(toks, toks[1:])):
        return False
    m = _QUIET_END.match(t, toks[-1].end)
    if not m or m['end'] != '|':
        return bool(m)
    after = min((c for c in cmds if c[0].start >= m.end()), key=lambda c: c[0].start, default=None)
    # 이어받는 명령의 인자에 든 명령 치환(`| cat "$(cat)"`)은 찍은 글을 먼저 읽는다
    return bool(after) and not t[m.end():after[0].start].strip() and after[0].text in _PASSERS \
        and not any(k.opaque for k in after) and _on_screen(t, cmds, after)


def _drop_printed(t):
    """`python3 -c` 의 코드가 화면에 찍기만 하는 `..` 를 지운 글(#20583). 코드 인자 하나만 고친다. 명령 치환·괄호·
    중괄호로 묶은 명령처럼 찍은 글이 어디로 갈지 모르는 꼴과 확신 있게 못 읽은 명령은 그대로다."""
    if 'python' not in t or not _BARE_DOTDOT.search(t) or _SH_REREADS.search(t):
        return t
    bodies = []
    try:
        cmds, named = _lex(t, bodies), list(_commands(t))
    except _Unsure:
        return t
    toks = [k for c in cmds for k in c]
    top = [k for k in toks if not any(o.start < k.start and k.end <= o.end for o in toks)]
    gaps, at = [], 0                                   # 낱말도 here-doc 몸도 아닌 글
    for s, e in sorted([(k.start, k.end) for k in top] + bodies):
        gaps.append(t[at:s])
        at = max(at, e)
    if re.search(r'[()]', ''.join(gaps) + t[at:]) or _REWIRES & {k.text for k in toks}:
        return t
    spans = []
    for name, args, via_xargs in named:
        if via_xargs or not _PY.fullmatch(name):
            continue
        i = 0
        while i < len(args) and _PY_FLAGS.fullmatch(args[i].text):
            i += 1
        if i + 1 >= len(args) or not _PY_CODE.fullmatch(args[i].text):
            continue
        tok = args[i + 1]
        own = next((c for c in cmds if any(k.start == tok.start for k in c)), None)
        if '--' in [k.text for k in own or ()] and _is_capture(own[0].text, t):
            heads = [_strip_head([k.text for k in c]) for c in cmds if c is not own]
            if any(k.opaque for k in toks) or any(via or (rest and rest[0] not in _LOOKERS) for rest, via in heads):
                continue
        ends = [c for c in cmds if c[0].start > tok.start and c[0].text in ('done', 'fi')]     # 고리째 넘기는 `done | sh`
        if any(k.start == tok.start for k in top) and not tok.live and _only_prints(tok.text) \
                and all(_on_screen(t, cmds, c) for c in [own] + ends):
            spans.append((tok.start, tok.end))
    new = t
    for s, e in sorted(spans, reverse=True):
        new = new[:s] + _BARE_DOTDOT.sub('', new[s:e]) + new[e:]
    # 다른 `..` 이 하나라도 남으면 안 푼다 — `['ls','..']` 처럼 `..` 규칙이 혼자서는 못 보는 꼴이 옆에 섰을 수 있다
    return t if _ANY_DOTDOT.search(new) else new


_AT_UP = re.compile(r'@\.\./')
_AT_WORD = re.compile(r'@[^\s;|&()<>=,`$]*')
_CD = re.compile(r'\b(?:cd|pushd|popd)\b')
_QUOTED = re.compile(r"""'[^']*'|"(?:\\.|[^"\\])*\"""", re.S)


def _cd_stays(t):
    """따옴표를 떼기 전 명령 t 의 cd 가 모두 이 셸에서 도나 — `bash -c 'cd …'`·`(cd …)`·`$(cd …)` 의 cd 는 끝나면 제자리다."""
    bare = _QUOTED.sub('', t)
    return len(_CD.findall(bare)) == len(_CD.findall(t)) and not re.search(r'[(`]', bare)


# ── 확인자가 적은 스크립트의 `cd "$1"`(#20697) ──
# `cat > <파일> <<'E'` 로 적기만 한 글의 cd 는 확인자가 옮겨 간 것이 아니고, 갈 곳은 그 파일을 부를 때 준 인자가 정한다.
# 아래 꼴 하나만 풀고 나머지는 풀지 않은 `cd $1` 로 두어 지금처럼 닫는다.
_POS_CD = re.compile(r'\bcd\b[^\n;&|]*\$\{?[1-9]')
_SCRIPT_PATH = r"""(?:"[^"\s\\]+"|[^\s"'<>|&;()`\\]+)"""
_SCRIPT_OPEN = re.compile(rf"""cat[ \t]*(?:>[ \t]*(?P<a>{_SCRIPT_PATH})[ \t]*<<[ \t]*(?P<q>['"])[\w.-]+(?P=q)"""
                          rf"""|<<[ \t]*(?P<r>['"])[\w.-]+(?P=r)[ \t]*>[ \t]*(?P<b>{_SCRIPT_PATH}))[ \t]*\n""")
_SCRIPT_CD = re.compile(r'\$(?:([1-9])|\{([1-9])\})((?:/[\w.+@:,=-]+)*/?)')
_SCRIPT_ARG = re.compile(r'[\w.+@:,=/-]+')              # 어디서 펴도 한 낱말 그대로인 인자
_SCRIPT_MARK = ':wd-script:'
_POSITION = re.compile(r'\$(?:([1-9])|\{([1-9])\})')
_POSITION_DIR = re.compile(_POSITION.pattern + r'[\'"]*/')
# 바깥 프로그램은 셸의 $1 을 못 바꾼다. 셸 내장 명령 가운데 못 바꾸는 것만 적고 나머지(shift, builtin, eval, source, mapfile …)가
# 스크립트에 있으면 풀지 않는다 — 바꾸는 것을 적어 막으면 `builtin shift` 가 샌다. `set -e` 와 `trap … EXIT` 는 따로 본다.
_BUILTINS = frozenset('''. : [ alias bg bind break builtin caller cd command compgen complete compopt continue coproc declare dirs
    disown echo enable eval exec exit export false fc fg function getopts hash help history jobs kill let local logout mapfile popd
    printf pushd pwd read readarray readonly return set shift shopt source suspend test times trap true type typeset ulimit umask
    unalias unset wait'''.split())
_KEEPS_ARGS = frozenset('''[ : break cd continue declare echo exit export false hash jobs kill let local printf pwd read readonly
    return test times true type typeset ulimit umask wait'''.split())
_PLAIN_USES = ('echo', 'ulimit', 'test', '[', 'sleep')       # 못 푼 인자를 받아도 파일을 열지 않는다
_POSITION_ODD = re.compile(r'\$[@*]|\$\{(?:[!#]?[@*]|!?[0-9]+[^0-9}]|![0-9]|[0-9]{2})'
                           r'|\b(?:for|select)\s+\w+\s*(?:[;\n]|do\b)')   # "${2%/}" · "$@" · `for d; do` — 값을 못 넣는다
# 함수 안의 $1 은 함수의 인자고, $0 은 자기를 다시 부를 수 있다
_COMMENT = re.compile(r'(?m)^[ \t]*#.*$')
_SCRIPT_SELF = re.compile(r'\$\{?0|BASH_SOURCE|BASH_ARGV')
_SCRIPT_FUNC = re.compile(r'(?:^|[;&|{(\n]|\b(?:do|then|else)\b)\s*[\w.:-]+\s*\(\s*\)')
_SET_OPTS = re.compile(r'[-+][A-Za-z]+|pipefail|errexit|nounset|xtrace')
_SCRIPT_VIEWS = ('ls', 'stat', 'wc', 'cat', 'head', 'tail', 'nl', 'grep')   # 파일을 보기만 한다 — 이어받는 것이 없을 때만


# 셸이 무엇으로 펼지 모르는 조각 — `*` 로 바꿔 만든 스크립트의 이름에 맞을 수 있나 본다. 낱말이 괄호에서 끊겨 `$(` 는 끝의 `$` 로 온다.
_ANY_PIECE = re.compile(r'\$\{[^{}]*\}?|\$\w+|\$[@*#?!-]|\$$|\{[^{}]*\}?')
# 묶음의 출력을 통째로 넘긴다 — `{ cat a; } > b`, `done | sh`, `exec > b`. 묶음 속 보기 명령의 글이 어디로 가는지 모른다.
_GROUP_OUT = re.compile(r'(?:[})]|\b(?:done|fi|esac|exec))\s*\d?[|>](?!\|)')
_ALL_SHELLS = _SHELLS + ('dash', 'ksh', 'ash', 'rbash')
_MAKES_LINK = re.compile(r'\bln\b|symlink|symbolic|\bcp\b[^\n;&|]*\s-[A-Za-z]*s')
_SHELL_RUNS = _ALL_SHELLS + ('.', 'source')


# 부르는 명령에 있으면 이름이나 낱말의 뜻이 바뀌는 글 — $HOME·낱말 가르기·셸이 먼저 읽는 파일, 스크립트로 넘어가는 함수
_SHELL_TURNS = re.compile(r'\b(?:HOME|PWD|IFS|BASH_ENV|ENV)=|\b(?:export|declare|typeset)\s+-\w*f')
_FUNC_NAME = re.compile(r'(?:\bfunction\s+([\w.:+/-]+)|([\w.:+/-]+)\s*\(\s*\))')
_OPENERS = (('(', ')'), ('{', '}'), (r'\bdo\b', r'\bdone\b'), (r'\bif\b', r'\bfi\b'), (r'\bcase\b', r'\besac\b'))


def _doubtful(t):
    """명령 글에서 값을 믿을 수 없는 변수 이름들 — 맨 바깥에서 한 번만 `NAME=…` 으로 대입한 것이 아닌 것. 함수나 `printf -v` 가
    바꾸거나, 괄호 안이나 `&&` 뒤에서 대입해 빈 값일 수 있다."""
    out = set()
    for name in {a or b for a, b in _VAR_USE.findall(t)}:
        said = [*re.finditer(rf'(?<![\w$./-])(?<!\$\{{){name}(?![\w./-])', t)]
        head = _QUOTED.sub('', t[:said[0].start()]) if said else ''
        if len(said) != 1 or not re.search(r'(?:^|[;\n])[ \t]*(?:export[ \t]+)?(?:\w+=[^\s;|&]*[ \t]+)*$', head) or \
                not re.match(r'''=(?:"[^"]*"|'[^']*'|[^\s;|&"'])*[ \t]*(?:$|[;\n]|\w+=)''', t[said[0].end():]) or \
                any(len(re.findall(re.escape(a) if len(a) == 1 else a, head)) !=
                    len(re.findall(re.escape(b) if len(b) == 1 else b, head)) for a, b in _OPENERS):
            out.add(name)
    return out


def _names_above(reach, t):
    """증거 자리를 품은 폴더(`~/.cache`)가 글에 낱말로 나오나 — 거기서는 이름 하나로 남의 회차에 닿는다."""
    for w in filter(None, _WORDS.split(_unquote(t))):
        for p in reach.places(w, set(), relative=False):
            for q in {os.path.normpath(p), os.path.realpath(p) if '\0' not in p else p} - {os.sep}:
                if any(r.startswith(q + os.sep) for r in reach.roots):
                    return True
    return False


class _Scripts:
    """확인자가 적은, `cd "$N"` 을 푼 스크립트들 — bodies{파일: [(글, cd 들)]}, ran 은 부른 자리를 읽은 파일,
    went 는 인자로 받아 cd 한 폴더."""

    def __init__(self):
        self.bodies, self.ran, self.went = {}, set(), set()


def _may_name(text, paths):
    """글에 paths 가운데 하나로 펴질 수 있는 글롭·변수·중괄호 낱말이 있나 — `r*.sh`, `<자리>/$n.sh`, `<자리>/{run,b}.sh`."""
    for w in filter(None, _WORDS.split(_unquote(text))):
        pat = _ANY_PIECE.sub('*', w)
        if not _GLOB.search(pat) or not re.search(r'[^*?./\[\]]', pat):   # 글자가 없는 `*`·`$f` 는 실행하는 자리에서 막는다
            continue
        pat = pat if pat.startswith('/') else '*/' + re.sub(r'^(?:\./)+', '', pat)
        if any(fnmatch.fnmatchcase(p, pat) for p in paths):
            return True
    return False


def _read_runs(t, scripts):
    """명령 글이 부르는 것을 모두 읽는다 — 하나라도 무엇을 실행하는지 모르면 _Unsure. `$f`, `r*.sh`, `bash $f`, `| bash`,
    `eval "$x"`, `find … -exec bash {} \\;`, `xargs bash` 처럼 부르면 만든 스크립트가 어떤 인자로 도는지 모른다."""
    for name, args, via_xargs in _commands(t, strict=True):
        base = os.path.basename(name)
        if name not in ('[', '[[') and re.search(r'[$`*?\[{%]', name) or base == 'eval' and any(k.live for k in args) or \
                name in ('builtin', 'coproc', 'mapfile', 'readarray', 'alias', 'enable', 'trap', 'hash'):
            raise _Unsure
        if base in _SHELL_RUNS:
            while args and re.fullmatch(r'-[eux]+', args[0].text):
                args = args[1:]
            if not args or args[0].live:
                raise _Unsure
            if args[0].text in ('-c', '-lc', '-ec'):
                if len(args) < 2 or args[1].opaque:
                    raise _Unsure
                _read_runs(args[1].text, ())
            elif args[0].text.startswith('-') or via_xargs and args[0].text not in scripts:
                raise _Unsure
        else:                                          # 다른 명령이 셸이나 찾은 파일을 부른다(find -exec, parallel, flock)
            words = [k.text for k in args]
            if any(os.path.basename(w) in _ALL_SHELLS for w in words) or \
                    any(a in _FIND_EXECS and '{' in b for a, b in zip(words, words[1:])):
                raise _Unsure


def _script_cds(body):
    """스크립트 글 → 인자로 풀 수 있는 `cd "$N"` 들 [(시작, 끝, N, 뒤에 붙은 경로)]. 첫 낱말로 선 `cd` 에 인자가 하나인 것만 낸다."""
    code = _COMMENT.sub('', body)
    if not _POS_CD.search(body) or any(x.search(code) for x in (_SCRIPT_SELF, _SCRIPT_FUNC, _POSITION_ODD)):
        return []
    try:
        cmds = _lex(body)
        if not all(_keeps_args(name, args) for name, args, _ in _commands(body, strict=True)):
            return []
    except _Unsure:
        return []
    out = []
    for toks in cmds:
        m = _SCRIPT_CD.fullmatch(toks[1].text) if len(toks) == 2 and toks[0].text == 'cd' and toks[1].live else None
        if m and '..' not in m[3].split('/'):
            out.append((toks[0].start, toks[1].end, int(m[1] or m[2]), m[3]))
    return sorted(out)


def _keeps_args(name, args):
    """스크립트의 명령 하나가 그 셸의 $1, $2 … 를 못 바꾸는 것이 확실한가."""
    words = [k.text for k in args]
    if name == 'set':
        return bool(words) and all(_SET_OPTS.fullmatch(w) for w in words)
    if name == 'trap':
        return len(words) == 2 and words[1] in ('EXIT', '0') and not _POSITION.search(words[0])
    if name == 'printf' and words[:1] == ['-v']:
        return False
    return name in _KEEPS_ARGS or name == '[[' or bool(re.match(r'[A-Za-z_]\w*\+=', name)) or bool(re.fullmatch(r'[\w./+-]+', name)) and name not in _BUILTINS


def _loose_arg(body, val):
    """못 푼 인자를 파일을 열 수 있는 자리에 쓰나 — `cat "$2"`, `w=$2`, `< $2`. val(N) 은 N 번째 인자의 글이나 None."""
    rest = body
    for name, args, _ in _commands(body, strict=True):
        if name in _PLAIN_USES and not any(k.opaque for k in args):
            rest = _blank(rest, args)
    return any(not val(int(m[1] or m[2])) for x in (_POSITION.finditer(_COMMENT.sub('', rest)), _POSITION_DIR.finditer(body)) for m in x)


def _with_cds(body, cds, to):
    """cd 자리마다 to(N, 뒤 경로) 의 글로 바꾼 스크립트 글."""
    for start, end, num, tail in reversed(cds):
        body = body[:start] + to(num, tail) + body[end:]
    return body


def _blank(t, toks):
    """낱말들이 있던 자리를 같은 길이의 빈칸으로."""
    for k in toks:
        t = t[:k.start] + ' ' * (k.end - k.start) + t[k.end:]
    return t


def _read_scripts(reach, t, known):
    """명령 글 t 와 앞 호출이 적은 스크립트 known{파일: [(글, cd 들)]} → (스크립트의 cd 를 뺀 명령 글, 부른 자리마다
    인자를 넣은 스크립트 글, 이번에 적은 스크립트, 부른 파일들, cd 로 간 폴더들). 무엇을 실행하는지 못 읽는 명령이 있거나, 파일 이름이 나온 자리를 하나라도 못 읽거나, cd 가 갈 곳을 못 풀거나,
    그곳이 회차 밖 증거 자리거나 증거 자리를 품으면 _Unsure."""
    spans = []
    cmds = _lex(t, spans)
    starts = {toks[0].start for toks in cmds if [k.text for k in toks] == ['cat']}
    flat, bare, asides, bodies = t, t, [], []          # flat: here-doc 글을 뺀 명령, bare: 스크립트의 cd 만 뺀 명령
    for at, end in reversed(spans):
        seg = t[at:end]
        body = seg[:seg.rstrip('\n').rfind('\n') + 1]
        line = t.rfind('\n', 0, at - 1) + 1
        m = next((m for s in starts if line <= s < at and (m := _SCRIPT_OPEN.match(t, s)) and m.end() == at), None)
        cds = _script_cds(body) if m else []
        asides.append(_COMMENT.sub('', body))
        if cds:
            flat = f'{flat[:m.start()]}{_SCRIPT_MARK}{len(bodies)} {m["a"] or m["b"]}\n{flat[end:]}'
            bare = bare[:at] + _with_cds(body, cds, lambda *_: ':') + bare[at + len(body):]
            bodies.append((body, cds))
        else:
            flat = flat[:at] + flat[at + len(body):]
    if _SHELL_TURNS.search(flat) or any((a or b) in _ALL_SHELLS + _WRAPPERS + ('capture', '.', 'source')
                                        or '/' in (a or b) for a, b in _FUNC_NAME.findall(flat)):
        raise _Unsure
    flat = _expand_assigned(flat, _doubtful(flat))
    toks_of = _lex(flat)
    fresh = {}
    for toks in toks_of:
        if toks[0].text.startswith(_SCRIPT_MARK):
            path = toks[1].text
            if toks[1].live or not os.path.isabs(path) or not _SCRIPT_ARG.fullmatch(path) or path != os.path.normpath(path):
                raise _Unsure
            fresh.setdefault(path, []).append(bodies[int(toks[0].text[len(_SCRIPT_MARK):])])
    if sum(map(len, fresh.values())) != len(bodies):
        raise _Unsure
    scripts = {p: known.get(p, []) + fresh.get(p, []) for p in {*known, *fresh}}
    names = '|'.join(sorted({re.escape(os.path.basename(p)) for p in scripts}))
    said = re.compile(rf'(?<![\w.-])(?:{names})(?![\w-])')
    if _names_above(reach, flat) or any(_names_above(reach, b) for p in scripts for b, _ in scripts[p]):
        raise _Unsure
    if any(said.search(a) or _may_name(a, scripts) for a in asides):   # 다른 글 속에서 부른다 — 인자를 모른다
        raise _Unsure
    _read_runs(flat, scripts)
    rest = flat                                        # 보기만 하는 명령을 뺀 글
    left, runs = len(said.findall(flat)), []           # 아직 못 읽은, 파일 이름이 나온 자리
    for toks in toks_of:
        texts = [k.text for k in toks]
        if texts[0].startswith(_SCRIPT_MARK):
            left -= 1
            rest = _blank(rest, toks)
        elif all(_ASSIGN.match(w) for w in texts):     # S=<파일> — 뒤의 $S 가 다 풀렸을 때만
            for name, _, val in (w.partition('=') for w in texts):
                if val in scripts:
                    if re.search(rf'\$\{{?{name}\b', flat):
                        raise _Unsure
                    left -= 1
    grouped = _GROUP_OUT.search(flat)
    for name, args, _ in _commands(flat):
        base = os.path.basename(name)
        if base in _ALL_SHELLS:
            while args and re.fullmatch(r'-[eux]+', args[0].text):
                args = args[1:]
            if args and args[0].text in scripts:
                name, args = args[0].text, args[1:]
        if name in scripts:
            left -= 1
            runs.append((name, args))
            continue
        hits = [k for k in args if k.text in scripts]
        if args and base in _SCRIPT_VIEWS:
            head = max(flat.rfind(c, 0, args[0].start) for c in ';&\n') + 1
            tail = re.compile(r'[;&\n]|$').search(flat, args[-1].end).start()
            if grouped or re.search(r'[|<>`(]', flat[head:tail]):
                continue
        if base in _SCRIPT_VIEWS + ('chmod', 'rm'):
            left -= len(hits)
            rest = _blank(rest, args)
    if left or len(said.findall(_unquote(flat))) != len(said.findall(flat)) or _may_name(rest, scripts):
        raise _Unsure
    texts, went = [], set()
    for name, args in runs:
        vals = []
        for k in args:
            if k.split:                                # 몇 낱말로 펴질지 몰라 그 뒤는 몇 번째인지 모른다
                break
            vals.append(k.text if not k.live and _SCRIPT_ARG.fullmatch(k.text) else None)

        def val(num):
            return vals[num - 1] if num <= len(vals) else None

        def enter(num, tail):
            to = (val(num) or '') + tail
            if not val(num) or not os.path.isabs(to) or '..' in to.split('/'):   # 회차 밖 증거 자리인지는 다시 잴 때 걸린다
                raise _Unsure
            for q in (os.path.normpath(to), os.path.realpath(to)):
                if any((r + os.sep).startswith(q.rstrip(os.sep) + os.sep) for r in reach.roots):
                    raise _Unsure
            went.add(to)
            return 'cd ' + to
        for body, cds in scripts[name]:
            moved = _with_cds(body, cds, enter)
            if _loose_arg(moved, val):
                raise _Unsure
            texts += [moved, _POSITION.sub(lambda m: val(int(m[1] or m[2])) or m[0], moved)]
    return bare, texts, fresh, {name for name, _ in runs}, went


def _shell_hit(reach, text, at, here, prev, scripts=None):
    """Bash 명령 하나 → (걸린 조각 또는 None, 옮겨 간 자리, 그 앞 자리). scripts 는 기록 하나를 도는 동안 이어 주는
    _Scripts 다 — `cd "$1"` 을 푼 스크립트가 있으면, 뒤 호출이 그것을 어떻게 부르는지 못 읽을 때도 깨짐이다."""
    scripts = scripts or _Scripts()
    if scripts.bodies or '<<' in text and _POS_CD.search(text):
        try:
            bare, runs, fresh, ran, went = _read_scripts(
                reach, _PWD_VAR.sub('.', _HOME_VAR.sub(reach.home, text)), scripts.bodies)
        except _Unsure:
            if scripts.bodies:
                return (_snip(text), ' — 앞에서 만든 스크립트를 어떤 인자로 부르는지 읽을 수 없다'), here, prev
        else:
            seen = set()
            why, now, was = _shell_text(reach, bare, at, here, prev, seen=seen)
            for t in [] if why else runs:              # cd 가 안 됐을 수도 있어 확인자가 있던 자리에도 붙여 잰다
                why = why or _shell_text(reach, t, at | here | seen, set(), set(), named=True)[0]
            for p, got in fresh.items():
                scripts.bodies.setdefault(p, []).extend(got)
            scripts.ran |= ran
            scripts.went |= went
            return why, now, was
    return _shell_text(reach, text, at, here, prev)


def _shell_text(reach, text, at, here, prev, named=False, seen=None):
    """셸 글 하나 → (걸린 조각 또는 None, 옮겨 간 자리, 그 앞 자리). named 는 증거 자리를 가리키는 입력으로 보고
    시작할지, seen 은 이 글이 거친 자리를 담을 집합이다."""
    t = _drop_printed(_drop_jq(_PWD_VAR.sub('.', _HOME_VAR.sub(reach.home, text))))
    t = _drop_selectors(_expand_assigned(_drop_slashes(t)))
    # 제외 조건의 값도 「증거 자리를 가리키는 입력」에는 든다 — 잴 수 없는 `..`·cd 가 섞이면 지금처럼 닫는다
    named = named or bool(reach.named.search(_unquote(t)))
    stays = _cd_stays(t)
    names, t = _plain_names(t, True), _drop_excludes(t, reach.roots)
    t = _unquote(_ESC_QUOTE.sub('', t))            # `open(\"../2/x\")` 의 역슬래시도 셸이 뗀다(#20650)
    t = _AT_WORD.sub(lambda m: m.group().replace('\\', ''), t)      # `-F "f=@\"../2/x\""` · `@\../2/x` — 셸과 curl 이 뗀다
    blind, extra, loose, glued = None, set(), None, _glued(t)
    # `@../x` 는 닿는 자리로만 판정하니 옮겨 간 자리가 틀리면 놓친다. cd 가 됐다고 믿는 꼴은 하나뿐이다 — `;` 뒤로 `&&` 만으로
    # 이어진 줄에서 첫 낱말로 선 `cd <자리>`(trust)이고, 그때는 옮긴 자리에만 붙인다. 못 믿어도 cd 가 한 번이면 처음 자리(start)와 옮긴 자리 둘에 붙여 재고,
    # 두 번 이상이면 어느 자리에 있을지 몰라 `@../` 도 닫는다. `@../$i/x` 처럼 셸이 풀 조각이 붙은 것도 닫는다.
    chain, trust, moves, start = True, True, 0, at | here
    seps = [''] + _SIMPLE.findall(t)
    for sep, simple in zip(seps, _SIMPLE.split(t)):
        if sep != '&&':
            chain, trust = sep in ('', ';', '\n'), trust and not moves
        words = [w for w in _WORDS.split(simple) if w]
        if not words:
            continue
        base = at | here | extra
        for k, w in enumerate(words):
            spots = base if '@' not in w else here | extra if trust and moves else base | start
            for p in reach.places(w, reach.thin(spots, w.count('..')), relative=w in glued or not _URL.match(w)):
                touch, out = reach.judge(p)
                if out:
                    return (_snip(w), ''), here, prev
                named = named or touch
            loose = loose or (w if _loose_dotdot(w, glued, names) or _AT_UP.search(w) and (
                '$' in w or w in glued or not trust and moves > 1) else None)
            if w in _DIR_FLAGS and k + 1 < len(words):
                new = {os.path.normpath(p) for p in reach.places(words[k + 1], base)}
                extra, base = reach.thin(extra | new), reach.thin(base | new)
        if seen is not None:
            seen |= base
        # cd 가 단순 명령의 첫 낱말이 아니어도 따라간다 — `if cd <자리>; then …`,
        # `bash -c "cd <자리> && …"` 의 cd 도 뒤 낱말의 기준을 바꾼다.
        k = next((i for i, w in enumerate(words) if w in ('cd', 'pushd', 'popd')), None)
        if k is None:
            continue
        rest = [w for w in words[k + 1:] if w not in ('-P', '-L', '-e', '-@', '--')]
        plain = stays and chain and words[0] == 'cd' and len(rest) == 1 and rest[0][0] not in '-+'
        trust = plain and (trust or rest[0][0] in '/~')
        moves += 2 if words[k] != 'cd' or rest[:1] == ['-'] else 1      # 되돌아가는 자리는 앞 호출까지 알아야 한다
        if words[k] == 'popd' or rest[:1] == ['-']:
            here, prev = prev, here
        elif not rest:
            here, prev = {reach.home}, here
        elif '$' in rest[0] or '`' in rest[0]:
            blind, here, prev = simple.strip(), set(), here   # 풀 수 없는 자리 — 모르는 자리로 둔다
        else:
            here, prev = reach.thin({os.path.normpath(p) for p in reach.places(rest[0], base)}), here
        if seen is not None:
            seen |= here
    if named and blind:
        return (_snip(blind), ' — 증거 자리를 가리키는 입력에서 풀 수 없는 곳으로 cd'), here, prev
    if named and loose:
        return (_snip_at(t, loose), _MIXED_DOTDOT), here, prev
    return None, here, prev


def provenance(pdir, n, session_id=None):
    """출처 확인(spec §3.6 1~4). 1~3에 걸리면 ok=False(그 회차 판정 전체가 「확인
    못 함」), 4(시간)는 항목별로 late 에 모은다. 결과에 회차 번호(round)를 싣는다 —
    evaluate 가 상태를 세는 회차와 짝이 맞는지 본다."""
    def fail(why):
        return {'ok': False, 'reason': why, 'late': set(), 'record': None, 'round': n}

    rnd = load_round(pdir, n)
    if rnd['prompt'] is None:
        return fail('출처 확인 안 됨 — prompt.json 이 없다')
    if rnd['result'] is None:
        return fail('독립 확인 없음 — ' + (rnd['error'] or '결과 파일이 없다'))
    text = render_prompt(rnd['prompt'])
    recs = launched_records(pdir, n, text) if is_asked(pdir) else find_records(text, session_id)
    if not recs:
        return fail('출처 확인 안 됨 — 발사문이 같은 확인자 기록을 못 찾았다')
    result_path = os.path.join(rnd['dir'], 'result.json')
    for rec in recs:                         # 늦은 것부터 — 2를 통과하는 첫 기록을 쓴다
        written = _written(rec, result_path)
        try:
            same = written is not None and json.loads(written) == rnd['result']
        except ValueError:
            same = False
        if not same:
            continue
        hit = _touches_outside(rec, pdir, n)
        if hit:
            return {'ok': False, 'reason': f'독립성 깨짐 — 확인자가 자기 회차 밖의 증거 자리를 건드렸다({hit})',
                    'late': set(), 'record': rec['path'], 'round': n}
        late = set()
        if rec['first'] is not None and rec['last'] is not None:
            lo, hi = rec['first'], rec['last'] + TIME_SLACK
            for e in rnd['result']['items']:
                for p in _abs_files(rnd['dir'], (e.get('before') or []) + (e.get('after') or [])):
                    if not lo <= os.path.getmtime(p) <= hi:
                        late.add(e.get('id'))
        return {'ok': True, 'reason': None, 'late': late, 'record': rec['path'], 'round': n}
    return fail('출처 확인 안 됨 — 결과 파일이 확인자가 쓴 것과 다름')


def assess(pdir, session_id=None, stage_keys=None, widths=None):
    """증거 자리 하나 → evaluate 결과. 리포트와 `proof status` 가 이것 하나를 부른다.
    `widths` 는 저장소 선언 폭(`repo_widths`) — 거절 7 을 잰다."""
    doc = validate(load_items(pdir), pdir, stage_keys, widths)
    import proof_box
    if proof_box.here():
        rounds, prov, asked = proof_box.round_of(pdir, doc)
        return {**evaluate(doc, pdir, rounds, prov), 'asked': asked}
    rounds = [load_round(pdir, n) for n in list_rounds(pdir)]
    prov = provenance(pdir, rounds[-1]['n'], session_id) if rounds else {}
    return evaluate(doc, pdir, rounds, prov)


def _status(a):
    pdir = os.path.expanduser(a.dir)
    doc = load_items(pdir)
    _warn_where(doc, pdir)
    stage, keys = '코드 변경 없음', None
    if a.range:
        import diff_report as dr            # 사다리는 리포트와 같은 함수로
        lad = dr.ladder_for(os.path.abspath(a.repo), a.range, doc.get('stages'))
        stage, keys = lad['stage'], (lad['keys'] if lad['note'] is None else None)
    ev = assess(pdir, os.environ.get('CLAUDE_CODE_SESSION_ID'), keys, repo_widths(os.path.abspath(a.repo)))
    if a.range:
        import diff_report as dr            # diff 칸 링크도 리포트와 같은 함수로
        dead = dr.diff_link_errors(os.path.abspath(a.repo), a.range, ev['items'])
        if dead:
            raise ProofError(dead)
    elif any(it.get('diff') for it in ev['items']):
        print('참고: diff 칸 링크는 --range 를 줘야 잰다(리포트는 범위 밖 경로를 거절한다)', file=sys.stderr)
    for it in ev['items']:
        tail = f' — {it["why"]}' if it['why'] else ''
        print(f'{it["id"]}번 {STATE_LABEL[it["state"]]} · {it["ask"]}{tail}')
    for extra in ev['rows'][sum(1 for i in ev['items'] if i['why']):]:
        print(f'확인 못 한 것 · {extra}')
    if ev['history']:
        print(f'회차 · {ev["history"]}')
    if ev['record']:
        import diff_report as dr            # 세션 절과 같은 집계(메시지 id 로 중복 거름)
        meta = dr.parse_session_meta(ev['record'])
        tok = meta['tokens']
        print(f'확인자 · {dr.fmt_duration(meta["first_ts"], meta["last_ts"]) or "시간 모름"}'
              f' · 토큰 입력 {tok["input"]:,} · 출력 {tok["output"]:,} · {ev["record"]}')
    print(summary_line(a.verdict, stage, ev['counts']))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog='proof', description='증거 자리 — 독립 확인 발사문과 상태 미리 보기(이슈 #731)')
    sub = ap.add_subparsers(dest='cmd', required=True)
    sd = sub.add_parser('dir', help='증거 자리를 만들고(before/, after/) 경로를 찍는다')
    sd.add_argument('--issue', help='관제소 이슈 번호(없으면 브랜치만)')
    sd.add_argument('--branch', help='브랜치 이름(기본: 지금 저장소의 브랜치)')
    sp = sub.add_parser('prompt', help='다음 회차를 만들고 독립 확인자 발사문을 찍는다')
    sp.add_argument('dir')
    sp.add_argument('--repo', default='.', help='화면 폭 선언([proof] widths)을 읽을 저장소')
    sp.add_argument('--issue', help='API 세션의 상자에서만: 청할 이슈 번호(기본: 증거 자리의 이름)')
    sw = sub.add_parser('wait', help='API 세션의 상자에서만: 관제소에 청한 독립 확인의 답을 받는다')
    sw.add_argument('dir')
    sw.add_argument('--sec', type=int, default=600, help='기다릴 초(기본 600, 1800 까지)')
    sw.add_argument('--issue', help='이슈 번호(기본: 증거 자리의 이름)')
    ss = sub.add_parser('status', help='상태 표, 출처 확인, 공통 한 줄을 리포트 없이 본다')
    ss.add_argument('dir')
    ss.add_argument('--verdict', default='(판정 미기재)', help='공통 한 줄에 넣을 판정 문장')
    ss.add_argument('--repo', default='.', help='사다리를 잴 저장소(--range 와 함께), 화면 폭 선언도 여기서 읽는다')
    ss.add_argument('--range', help='리포트와 같은 커밋 범위 — 주면 단계를 사다리로 잰다')
    a = ap.parse_args(argv)
    try:
        if a.cmd == 'dir':
            path = proof_dir(a.issue, a.branch or _current_branch())
            for side in ('before', 'after'):
                os.makedirs(os.path.join(path, side), exist_ok=True)
            print(path)
        elif a.cmd == 'wait':
            import proof_box
            return proof_box.wait(os.path.expanduser(a.dir), a.sec, a.issue)
        elif a.cmd == 'prompt':
            import proof_box
            if proof_box.here():
                return proof_box.ask(os.path.expanduser(a.dir), repo_widths(os.path.abspath(a.repo)), a.issue)
            n, text = make_prompt(os.path.expanduser(a.dir), repo_widths(os.path.abspath(a.repo)))
            print(text)
            print(f'(회차 {n}) 위 글을 한 글자도 고치지 말고 Agent 도구 prompt 로 넘겨라 — '
                  f'subagent_type: {CHECKER_TYPE}', file=sys.stderr)
        elif a.cmd == 'status':
            return _status(a)
    except ProofError as ex:
        print('\n'.join(ex.errors), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.modules['proof'] = sys.modules['__main__']      # `proof_box` 가 이 모듈을 다시 싣지 않게(두 벌이면 `ProofError` 를 못 받는다)
    sys.exit(main())
