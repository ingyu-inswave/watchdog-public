#!/usr/bin/env python3
"""git 변경을 자체 완결 HTML 리포트로 렌더한다 — IDE 없이 결과를 보기 위한 도구.

작업 결과를 확인하려고 IDE를 열거나 `git diff` 를 훑는 것은 느리다. 이 도구는 커밋 범위 하나를
받아 **파일 트리 · 커밋 목록 · 변경 diff**를 한 페이지로 만들고, 그 위에 세션이 쓴 요약을 얹는다.
브라우저로 열면 끝이고, 첨부·링크 어느 쪽으로도 보낼 수 있다.

  python3 diff_report.py --repo /path/to/repo --range main..my-branch \
      --title "이슈 #10 — 웹탑 개인 카탈로그" --summary summary.html --out report.html

**자체 완결이 계약이다.** CSS·JS를 인라인하고 외부 요청을 만들지 않는다
(`--code-base`·`--console` 을 준 리포트만 예외로 *누르면* 열리는 바깥 앵커를 싣는다) — 첨부로
보냈을 때 메일 클라이언트가 무엇을 막든 그대로 열려야 하기 때문이다.
"""

import argparse
import base64
import difflib
import glob
import io
import html
import itertools
import json
import os
import posixpath
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path

# 첨부 가능한 크기로 닫는다 — 리포트는 "읽는 것"이지 저장소 사본이 아니다.
MAX_FILE_LINES = 600
MAX_TOTAL_LINES = 40000
# 파일 하나의 diff 바이트 상한 — 줄 수(MAX_FILE_LINES)만 세면 한 줄에 자료가 박힌 파일(시안 HTML 의
# data: 그림, 실측 한 줄 85만 자 — #20156)이 600줄 안이라 통째로 실려 리포트가 8MB 를 넘는다. 넘으면 접는다.
MAX_FILE_DIFF_BYTES = 256 * 1024
# diff 칸을 싸는 표지 짝 — 관제소가 도메인으로 낼 때 그 속 주소를 쓴 대로 둔다. 정본은 `config.AS_WRITTEN` 이다(이 모듈은 혼자 돈다)
AS_WRITTEN = ('<!--as-written-->', '<!--/as-written-->')
# 이 확장자는 diff 를 접어 둔다(생성물·바이너리성). 목록에는 남아 변경 사실은 보인다.
FOLD_SUFFIXES = ('.min.js', '.lock', '.png', '.jpg', '.jpeg', '.gif', '.pdf', '.zip', '.jar', '.war')
FOLD_PATH_HINTS = ('/_wpack_/', '/node_modules/', '/build/')
# 판정은 한 문장이다. 문구로 부탁하면 안 지켜져서(옛 산출물은 3,000자 벽글이었다)
# 여기서 자른다 — 넘치는 내용은 --summary 상세로 간다.
VERDICT_MAX = 200
# 캡처 갤러리(--image). 이미지는 base64 로 본문에 박는다 — 콘솔 열람 경로의 CSP 가
# `img-src data:` 만 열고(console.py REPORT_CSP), 자체 완결 계약상 외부 참조도
# 안 된다. 그래서 크기를 여기서 센다: 관제소 업로드 상한이 8MB(issue_report
# MAX_REPORT_BYTES)라 이미지 몫은 그 아래로 닫고, 넘치면 조용히 자르지 않고
# 거절한다. 긴 변 1600px 축소본 + 480px 썸네일(그리드용) 두 벌을 싣는다.
MAX_IMAGES = 30
# 최종 HTML 상한 — watchdog issue_report.MAX_REPORT_BYTES(8MB)의 미러다. 이미지 몫
# (아래 6MB)만 닫으면 diff 가 큰 리포트(실측 5.66MB, 이미지 0장)에 캡처를 얹어 8MB 를
# 넘기고, 그때 issue-report 는 "diff 범위를 좁혀라"로 거절해 원인(이미지)과 다른
# 안내를 준다(독립 리뷰 I3). 그래서 도구가 먼저 센다. 저쪽 값을 바꾸면 여기도.
MAX_REPORT_BYTES = 8 * 1024 * 1024
MAX_IMAGE_BYTES = 6 * 1024 * 1024      # 인코딩 후(base64) 합계
IMAGE_FULL_MAX = 1600
IMAGE_THUMB_MAX = 480
# 증거판 캡처의 상자(#2251) — 펼친 칸이 원래 크기로 보이니 글자가 읽히게 원본을 지킨다. 폭은 갤러리와
# 같고, 높이만 세로로 긴 캡처(가이드 한 절·전체 페이지)를 위해 넓힌다.
BOARD_W_MAX = 1600
BOARD_H_MAX = 4000
IMAGE_SUFFIXES = ('.png', '.jpg', '.jpeg', '.gif', '.webp', '.bmp')


def git(repo, *args):
    # errors='replace' 인 이유: 저장소에 UTF-8 이 아닌 파일이 섞이면(실측: agent-win 의
    # NSIS 스크립트 3건, CP949) diff 를 읽다 UnicodeDecodeError 로 **리포트 생성 자체가
    # 죽는다**. 깨진 글자 몇 개를 보이는 편이 리포트가 아예 안 나오는 것보다 낫다.
    out = subprocess.run(['git', '-C', repo, *args], capture_output=True, text=True,
                         encoding='utf-8', errors='replace')
    if out.returncode != 0:
        raise SystemExit(f"git {' '.join(args)} 실패: {out.stderr.strip()}")
    return out.stdout


def diff_range(rng):
    """diff 용 범위. `A..B` 는 **공통조상 기준**(`A...B`)으로 바꾼다.

    커밋 목록은 `git log A..B` 로 B 쪽만 세는데 `git diff A..B` 는 끝점끼리
    비교라, 기준 브랜치가 그새 앞으로 가면 **남의 커밋이 내 삭제로 뒤집혀**
    실린다(실측: 커밋 1건짜리 브랜치가 파일 14 · -998 로 떴다). 두 목록이 같은
    것을 가리키게 맞춘다. 이미 `...` 이거나 단일 ref 면 손대지 않는다."""
    if '...' in rng or '..' not in rng:
        return rng
    a, _, b = rng.partition('..')
    return f'{a or "HEAD"}...{b or "HEAD"}'


def log_range(rng):
    """커밋 목록용 범위. `A...B`(대칭차집합)는 `A..B` 로 눕힌다.

    diff 만 눕히면 결함이 자리를 옮길 뿐이다 — 세 점을 직접 친 호출에서
    `git log A...B` 가 A 쪽 커밋까지 세어 이번엔 **커밋 표**가 남의 것을 먹는다.
    두 목록이 같은 것을 가리키게 하는 짝 함수다(독립 리뷰 Important 2)."""
    return rng.replace('...', '..', 1) if '...' in rng else rng


def numstat_rows(raw):
    """`--numstat -z` 출력 → (추가, 삭제, 경로).

    `-z` 를 쓰는 이유는 둘이다. 텍스트 모드의 numstat 은 **경로가 아니라 표시용
    문자열**을 낸다 — 리네임은 `sub/{a.txt => b.txt}`, 비ASCII 는 8진 이스케이프를
    큰따옴표로 감싼 `"\355\225\234..."`. 그걸 그대로 경로로 쓰면 없는 파일을
    가리킨다(2026-08-22 실측). `-z` 는 리네임을 `add\tdel\t\0old\0new\0` 로
    풀어 주고 인용도 하지 않는다. 바이너리의 '-' 는 0 으로 눕힌다."""
    fields = raw.split('\0')
    rows, i = [], 0
    while i < len(fields):
        parts = fields[i].split('\t', 2)
        if len(parts) < 3:
            i += 1
            continue
        add, dele, path = parts[0], parts[1], parts[2]
        if path == '':
            # 리네임·복사 — 다음 두 필드가 (옛 이름, 새 이름). 새 이름이 실경로다.
            path = fields[i + 2] if i + 2 < len(fields) else ''
            i += 3
        else:
            i += 1
        if not path:
            continue
        rows.append((0 if add == '-' else int(add), 0 if dele == '-' else int(dele), path))
    return rows


def parse_numstat(repo, rng):
    """파일별 (추가, 삭제, 경로).

    리네임은 **감지한 채로 둔다.** 껐다가 실측해 보니(2026-08-22) 리네임 148건짜리 실
    커밋에서 파일 245→393 · 렌더 6,829→65,170 줄로 부풀어 도구의 분량 상한(40,000)을
    163% 넘겼다 — "첨부 가능한 크기로 닫는다"는 이 파일의 첫 계약이 깨진다. 대신 본문
    쪽이 리네임을 보게 만든다(`rename_map` + `file_diff` 의 옛 경로)."""
    return numstat_rows(git(repo, 'diff', '--numstat', '-z', diff_range(rng)))


def parse_commits(repo, rng):
    fmt = '%H\x1f%h\x1f%an\x1f%ad\x1f%s\x1f%b\x1e'
    raw = git(repo, 'log', '--no-merges', f'--pretty=format:{fmt}', '--date=short',
              log_range(rng))
    out = []
    for rec in raw.split('\x1e'):
        rec = rec.strip('\n')
        if not rec:
            continue
        f = rec.split('\x1f')
        if len(f) >= 6:
            out.append({'sha': f[1], 'author': f[2], 'date': f[3], 'subject': f[4], 'body': f[5].strip()})
    return out


def commit_numstat(repo, sha):
    """한 커밋의 파일별 (추가, 삭제, 경로). parse_numstat 과 같은 규약."""
    return numstat_rows(git(repo, 'show', '--numstat', '-z', '--format=', sha))


def group_leftover(stats, seen_paths):
    """커밋 그룹 어디에도 안 잡힌 범위 변경 — 머지 커밋의 충돌 해소분이 여기 남는다."""
    return [(a, d, p) for a, d, p in stats if p not in seen_paths]


def merge_commits(repo, rng):
    raw = git(repo, 'log', '--merges', '--pretty=format:%h\x1f%s\x1e', log_range(rng))
    out = []
    for rec in raw.split('\x1e'):
        rec = rec.strip('\n')
        if not rec:
            continue
        f = rec.split('\x1f')
        if len(f) >= 2:
            out.append({'sha': f[0], 'subject': f[1]})
    return out


def parse_pairs(specs, flag):
    """'라벨=값' 목록 → [(라벨, 값)]. 첫 '=' 만 분리자다(URL 쿼리를 살린다).
    형식이 틀리면 즉시 실패한다 — 조용히 빠진 행은 '그런 게 없다'로 읽힌다."""
    out = []
    for spec in specs or []:
        label, sep, val = spec.partition('=')
        if not sep or not label.strip() or not val.strip():
            raise SystemExit(f"{flag} 형식 오류(라벨=값): {spec!r}")
        out.append((label.strip(), val.strip()))
    return out


# 시안 묶음 표기(이슈 #1216) — `--live "라벨=bundle:proto.html"`. 그 경로는 리포트와 함께
# `issue-report --assets <폴더>` 로 올린 묶음 안 상대 경로이고, 관제소가 열람 때
# `/issues/<id>/report/<rid>/a/<경로>` 로 바꾼다(rid 는 올리기 전엔 모른다). 문자열은
# watchdog `issue_report.BUNDLE_SCHEME` 과 같아야 한다.
BUNDLE_SCHEME = 'bundle:'


def parse_live(specs):
    """'라벨=URL' 목록. `bundle:` 값은 묶음 안 상대 경로라 여기서 모양을 잰다 —
    `..`·절대·빈 경로는 관제소가 어차피 404 로 내니 만들 때 거절한다."""
    out = parse_pairs(specs, '--live')
    for _label, url in out:
        if url.startswith(BUNDLE_SCHEME):
            rel = url[len(BUNDLE_SCHEME):]
            norm = posixpath.normpath(rel) if rel else ''
            if (not rel or rel.startswith('/') or norm != rel or norm == '..'
                    or norm.startswith('../') or '"' in rel):
                raise SystemExit(f'--live 묶음 경로는 폴더 안 상대 경로다: {url!r}')
    return out


def render_live_row(label, url):
    """라이브 한 줄. 묶음(`bundle:`)은 링크 글자에 경로와 「보관본」 표식을 단다 —
    href 의 `bundle:` 은 관제소 열람이 묶음 주소로 바꾼다(내려받은 파일에서는 안 열린다)."""
    if url.startswith(BUNDLE_SCHEME):
        rel = url[len(BUNDLE_SCHEME):]
        return (f'<div class="live-row"><span class="live-label">{html.escape(label)}</span>'
                f'<a href="{html.escape(url)}">{html.escape(rel)}</a>'
                '<span class="live-kept">보관본</span></div>')
    return (f'<div class="live-row"><span class="live-label">{html.escape(label)}</span>'
            f'<a href="{html.escape(url)}">{html.escape(url)}</a></div>')


def parse_images(specs):
    """--image '라벨=경로' → [(라벨, 절대경로)]. 경로가 디렉터리면 안의 이미지
    전부(이름순, 라벨 '접두/파일명'). 없는 파일·이미지 아닌 파일·빈 디렉터리는
    즉시 거절한다 — 증적이 조용히 빠지면 '캡처가 없었다'로 읽힌다."""
    out = []
    for label, path in parse_pairs(specs, '--image'):
        path = os.path.abspath(os.path.expanduser(path))
        if os.path.isdir(path):
            # 디렉터리면 안의 이미지를 이름순으로 전부 — 증적은 한 디렉터리에
            # 모이는 게 규칙이라 장마다 적게 하면 빠뜨린다. 라벨은 '접두/파일명'.
            # 비재귀 — 하위 디렉터리는 안 본다(문서화). dotfile(`.hidden.png`·
            # AppleDouble `._x.png`)은 디코드 실패로 리포트 전체를 거절시키므로 뺀다.
            names = sorted(n for n in os.listdir(path)
                           if n.lower().endswith(IMAGE_SUFFIXES) and not n.startswith('.')
                           and os.path.isfile(os.path.join(path, n)))
            if not names:
                raise SystemExit(f'--image 디렉터리에 이미지가 없다: {path}')
            # 파일명이 UTF-8 이 아니면(surrogateescape) 마지막 f.write 에서 죽는다 —
            # 라벨은 표시용이니 깨진 글자로 치환한다.
            out.extend((f'{label}/{os.path.splitext(n)[0]}'.encode('utf-8', 'replace')
                        .decode('utf-8'), os.path.join(path, n)) for n in names)
            continue
        if not os.path.isfile(path):
            raise SystemExit(f'--image 파일이 없다: {path}')
        if not path.lower().endswith(IMAGE_SUFFIXES):
            raise SystemExit(f'--image 는 이미지 파일만 받는다({", ".join(IMAGE_SUFFIXES)}): {path}')
        out.append((label, path))
    return out


def _shrink(img, longest):
    """긴 변을 longest 이하로. 이미 작으면 그대로."""
    w, h = img.size
    if max(w, h) <= longest:
        return img
    r = longest / max(w, h)
    return img.resize((max(1, round(w * r)), max(1, round(h * r))))


def _shrink_box(img, wmax, hmax):
    """폭 wmax·높이 hmax 상자 안으로(비율 유지). 이미 들어가면 그대로. 가로가 긴 캡처는
    _shrink(img, wmax) 와 같은 크기가 된다 — 갈리는 것은 세로가 긴 캡처뿐이다."""
    w, h = img.size
    r = min(1, wmax / w, hmax / h)
    if r >= 1:
        return img
    return img.resize((max(1, round(w * r)), max(1, round(h * r))))


def _encode_smallest(img):
    """PNG(무손실)·JPEG 둘 다 만들어 작은 쪽을 쓴다. 실측(2026-09-04, UI 캡처
    9장·1500~2494px)은 1600px 축소 뒤 **전부 JPEG 가 이겼다**(PNG 대비 55~65%) —
    리샘플이 평면색을 깨서 PNG 의 이점이 사라진다. 그래도 둘 다 재는 이유는
    축소가 안 걸리는 작은 캡처(단색 위주 UI 조각)는 PNG 가 2~3배 작기 때문이다.
    한쪽으로 못 박으면 그 부류가 조용히 커진다. 입력은 RGB 또는 RGBA
    (`_open_image` 가 정규화). 반환은 data: URI."""
    cands = []
    buf = io.BytesIO()
    img.save(buf, format='PNG', optimize=True)
    cands.append(('png', buf.getvalue()))
    if img.mode == 'RGBA':
        # 투명은 흰 바탕에 눕힌다 — JPEG 는 알파가 없다.
        from PIL import Image
        rgb = Image.new('RGB', img.size, (255, 255, 255))
        rgb.paste(img, mask=img.getchannel('A'))
    else:
        rgb = img
    buf = io.BytesIO()
    rgb.save(buf, format='JPEG', quality=82, optimize=True)
    cands.append(('jpeg', buf.getvalue()))
    fmt, data = min(cands, key=lambda c: len(c[1]))
    return f'data:image/{fmt};base64,' + base64.b64encode(data).decode('ascii')


def parse_compare(specs):
    """--compare '라벨=전.png|후.png' → [(라벨, 전, 후)]. 증적 룰이 before/after 를
    같은 디렉터리에 두라 하니 리포트에서도 두 장이 나란히 서야 비교가 된다."""
    out = []
    for label, val in parse_pairs(specs, '--compare'):
        a, sep, b = val.partition('|')
        if not sep or not a.strip() or not b.strip():
            raise SystemExit(f"--compare 형식 오류(라벨=전|후): {label}={val!r}")
        paths = []
        for side in (a.strip(), b.strip()):
            if os.path.isdir(os.path.expanduser(side)):
                raise SystemExit(f'--compare 는 파일 두 개만 받는다(디렉터리 불가): {side}')
            [(_, path)] = parse_images([f'{label}={side}'])
            paths.append(path)
        out.append((label, paths[0], paths[1]))
    return out


def range_end(rng):
    """범위의 끝 ref(B). `A..B`·`A...B`·`A..` 전부 B 쪽, 비면 HEAD."""
    b = rng.split('...')[-1] if '...' in rng else rng.partition('..')[2]
    return b or 'HEAD'


def range_images(repo, rng):
    """범위 diff 에서 추가·수정된 이미지 파일 → [(경로, bytes)]. 삭제분은 빠진다.

    바이트는 **범위 끝 커밋**에서 읽는다(`git show B:path`) — 작업본은 다른
    곳을 가리킬 수 있다(머지 큐가 워크트리를 지운 뒤 메인 트리에서 만드는 경우)."""
    if '..' not in rng:
        # 단일 ref 는 diff 가 작업본 대조인데 바이트는 HEAD 에서 읽게 돼 옛 장이
        # 조용히 '증적'으로 실린다(2차 리뷰 프로브). CLI 는 입구에서 막지만 함수도 막는다.
        raise SystemExit(f'--images-from-range 는 A..B 형태 범위에서만 된다: {rng!r}')
    end = range_end(rng)
    fields = git(repo, 'diff', '--name-status', '-z', diff_range(rng)).split('\0')
    paths, i = [], 0
    while i < len(fields):
        st = fields[i]
        if not st:
            i += 1
            continue
        if st.startswith(('R', 'C')) and i + 2 < len(fields):
            path, i = fields[i + 2], i + 3
        else:
            path, i = fields[i + 1] if i + 1 < len(fields) else '', i + 2
        if st.startswith('D') or not path.lower().endswith(IMAGE_SUFFIXES):
            continue
        paths.append(path)
    if len(paths) > MAX_IMAGES:
        # blob 을 다 읽은 뒤 거절하면 아이콘 500개 범위에서 git show 500번 뒤에 선다
        raise SystemExit(f'--images-from-range: 범위의 이미지가 {len(paths)}장으로 상한 '
                         f'{MAX_IMAGES}장을 넘는다 — --image 로 대표 장만 골라라.')
    out = []
    for path in paths:
        raw = subprocess.run(['git', '-C', repo, 'show', f'{end}:{path}'],
                             capture_output=True)
        if raw.returncode != 0:
            raise SystemExit(f'--images-from-range: {end}:{path} 를 못 읽었다: '
                             f'{raw.stderr.decode("utf-8", "replace").strip()}')
        out.append((path, raw.stdout))
    return out


def _open_image(src, what):
    from PIL import Image, ImageOps
    try:
        img = Image.open(io.BytesIO(src) if isinstance(src, bytes) else src)
        img.load()
        img = ImageOps.exif_transpose(img)   # 회전 JPEG 가 눕지 않게
    except Exception as ex:
        raise SystemExit(f'{what} 를 이미지로 못 읽었다: {ex}')
    # 축소 전에 RGB/RGBA 로 정규화한다 — P·1 모드는 Pillow 가 리샘플을 NEAREST 로
    # 고정해 텍스트가 계단 지고(독립 리뷰 I2), tRNS 를 가진 P 모드 PNG(pngquant
    # 류 최적화 캡처)는 convert('RGB') 에서 경고를 튀긴다(I1). 알파가 있으면 RGBA.
    has_alpha = img.mode in ('RGBA', 'LA', 'PA') or (
        img.mode == 'P' and img.info.get('transparency') is not None)
    if img.mode in ('P', 'PA') and has_alpha:
        # tRNS 바이트를 가진 P 는 먼저 RGBA 로 풀어야 경고 없이 간다
        img = img.convert('RGBA')
    target = 'RGBA' if has_alpha else 'RGB'
    if img.mode != target:
        img = img.convert(target)
    return img


def _cap_counts(board, gallery):
    """항목별 장수 조각 — 장수 상한과 바이트 상한 거절이 같이 쓴다."""
    bits = [f'증거판 {i}번 {n}장' for i, n in (board or {}).items() if n]
    if gallery:
        bits.append(f'갤러리 {gallery}장')
    return ' · '.join(bits)


def _cap_message(board, gallery, total):
    """갤러리가 증거판이 남긴 몫을 넘었을 때(encode_images). 증거판 혼자 넘는 거절은
    _board_cap_message 가 세션·확인자 몫을 갈라 쓴다."""
    return (f'캡처가 상한 {MAX_IMAGES}장을 넘는다(지금 {total}장 — {_cap_counts(board, gallery)}) — 대표 장면만 '
            '남겨라. 증거판이 먼저 자리를 잡고 갤러리가 남은 몫을 쓴다.')


def _board_shares(ev):
    """증거판 이미지를 세션 몫(files)과 확인자 몫(view)으로 가른다 → (세션 장수, 확인자 장수,
    항목별 [(id, 세션, 확인자)]). 두 몫 모두 서로 다른 경로로 센다.

    양쪽에 다 나오는 경로는 확인자 몫으로 센다 — 세션이 제 칸에서 그 장을 빼도 확인자 칸에
    남아 합계가 안 줄기 때문이다. 그래서 세션 몫은 「세션이 줄여서 덜 수 있는 장수」이고 두 몫의
    합은 증거판 전체 장수와 같다."""
    P = _proof()

    def images(cell, sides):
        return {p for s in sides for p in cell[s] if P.evidence_type(p) == 'image'}

    chk_all = set().union(*(images(it['view'], ('before', 'after')) for it in ev['items']))
    sess_all, rows = set(), []
    for it in ev['items']:
        mine = images(it['files'], ('before', 'after')) - chk_all
        sess_all |= mine
        rows.append((it['id'], len(mine), len(images(it['view'], ('before', 'after')))))
    return len(sess_all), len(chk_all), rows


def _board_cap_message(ev, total):
    """증거판 장수 상한 거절(#2006) — 세션 몫과 확인자 몫을 갈라 보이고 할 일을 고른다.
    확인자 몫만으로 상한을 넘으면 세션 캡처를 줄여서는 못 맞춘다. 어느 쪽이든 확인자의
    result.json 은 세션이 고치면 안 된다 — 출처 확인이 기록의 마지막 Write 와 대조한다."""
    s_n, c_n, rows = _board_shares(ev)
    per = ' · '.join(f'{i}번 세션 {s}장·확인자 {c}장' for i, s, c in rows if s or c)
    rnd = next((it['view'].get('round') for it in ev['items'] if it['view'].get('round')), None)
    result = f'check/{rnd}/result.json' if rnd else 'check/<회차>/result.json'
    head = (f'증거판 캡처가 상한 {MAX_IMAGES}장을 넘는다(지금 {total}장 — 세션 몫 {s_n}장 · '
            f'확인자 몫 {c_n}장 / {per})')
    if c_n > MAX_IMAGES or (c_n == MAX_IMAGES and s_n):   # 같으면 세션 캡처가 들어갈 자리가 없다
        return (f'{head} — 확인자 몫만으로 상한을 채워 세션 캡처를 줄여서는 못 맞춘다. 확인자의 '
                f'{result} 은 고치지 마라(출처 확인이 깨진다). 항목표 where 를 대표 자리 하나·폭 하나로 '
                '좁히고 새 회차를 돌려라(proof prompt 가 다음 회차를 만든다).')
    return (f'{head} — 세션 캡처를 항목마다 대표 1~2장으로 줄여라(여러 화면은 한 장으로 합쳐 찍는다). '
            f'확인자의 {result} 은 고치지 마라(출처 확인이 깨진다).')


def encode_images(pairs, compares=(), *, used=(0, 0), board=None):
    """[(라벨, 경로|bytes)] + [(라벨, 전, 후)] → 갤러리 항목 목록(입력 순서 유지,
    비교 쌍은 단독 뒤). 항목은 {label, kind:'one'|'pair', imgs:[{full,thumb,w,h}]}.
    비교 쌍은 장수 상한에 2장으로 센다. `used` 는 증거판이 먼저 쓴 (장수, 바이트) —
    상한은 둘을 합쳐 센다(spec §4.5). 넘으면 거절."""
    pairs, compares = list(pairs or []), list(compares or [])
    if not pairs and not compares:
        return []
    n_img = len(pairs) + 2 * len(compares)
    if n_img + used[0] > MAX_IMAGES:
        if board:
            raise SystemExit(_cap_message(board, n_img, n_img + used[0]))
        raise SystemExit(f'--image/--compare 합계는 {MAX_IMAGES}장까지다(지금 {n_img}장) — '
                         '대표 캡처만 남기고 나머지는 증적 디렉터리 경로를 --verify 에 적어라.')
    try:
        from PIL import Image  # noqa: F401
    except ImportError:
        raise SystemExit('--image 는 Pillow 가 필요하다: pip install pillow')
    items, total = [], used[1]

    def one(src, what):
        nonlocal total
        img = _open_image(src, what)
        full = _shrink(img, IMAGE_FULL_MAX)
        thumb = _shrink(img, IMAGE_THUMB_MAX)
        e = {'full': _encode_smallest(full), 'thumb': _encode_smallest(thumb),
             'w': full.size[0], 'h': full.size[1]}
        total += len(e['full']) + len(e['thumb'])
        if total > MAX_IMAGE_BYTES:
            counts = f' — {_cap_counts(board, n_img)}' if board else ''   # 옛 호출 글은 그대로
            raise SystemExit(
                f'캡처 합계가 상한 {MAX_IMAGE_BYTES // 1024}KB 를 넘는다'
                f'({what} 에서 {total // 1024}KB{counts}) — 장수를 줄여라. '
                '관제소 업로드 상한(8MB)에 걸리면 그쪽에서 거절된다.')
        return e

    for label, src in pairs:
        items.append({'label': label, 'kind': 'one',
                      'imgs': [one(src, src if isinstance(src, str) else label)]})
    for label, a, b in compares:
        items.append({'label': label, 'kind': 'pair', 'imgs': [one(a, a), one(b, b)]})
    return items


def encode_board(ev):
    """증거판 캡처를 한 벌씩 인코딩한다 — 썸네일 없이(전후 짝 칸 자체가 popover 다). 반환은
    (media, 장수, 바이트, 항목별 장수).

    크기는 폭 BOARD_W_MAX·높이 BOARD_H_MAX 상자다(#2251) — 펼친 칸이 원래 크기로 그리므로 세로로
    긴 캡처를 긴 변 1600 으로 줄이면 글자가 안 읽힌다. 그 대신 바이트가 는다. 그래서:

    - 원본 크기로 박은 합계를 **박히는 횟수만큼** 센다 — 칸마다 다시 박히니(세션 전·후, 확인자
      칸) 같은 경로가 여러 번 실린다. 그 합계가 MAX_IMAGE_BYTES 를 넘으면 세로 긴 캡처만 옛
      규칙(긴 변 IMAGE_FULL_MAX)으로 되물리고 stderr 에 한 줄 남긴다.
    - 거절과 반환 바이트(갤러리가 남은 몫을 셀 때 쓴다)는 옛 규칙 기준 그대로다 — 이 변경 때문에
      지금 통과하는 리포트가 새로 거절되지 않게. 최종 8MB 를 원본 크기가 넘기면 main 이 media 의
      'fb'(옛 규칙 인코딩)로 증거판을 다시 그린다(`board_fallback`)."""
    P = _proof()
    paths, per, uses = [], {}, {}
    for it in ev['items']:
        mine = [p for p in (it['files']['before'] + it['files']['after']
                            + it['view']['before'] + it['view']['after'])
                if P.evidence_type(p) == 'image']
        per[it['id']] = len(mine)
        for p in mine:
            uses[p] = uses.get(p, 0) + 1
        paths += [p for p in dict.fromkeys(mine) if p not in paths]      # 합본 한 장이 전후 칸에 함께 설 수 있다
    if len(paths) > MAX_IMAGES:
        raise SystemExit(_board_cap_message(ev, len(paths)))
    if paths:
        try:
            from PIL import Image  # noqa: F401
        except ImportError:
            raise SystemExit('--proof 의 캡처는 Pillow 가 필요하다: pip install pillow')
    media, total = {}, 0
    for p in paths:
        src = _open_image(p, p)
        old = _shrink(src, IMAGE_FULL_MAX)
        box = _shrink_box(src, BOARD_W_MAX, BOARD_H_MAX)
        fb = {'uri': _encode_smallest(old), 'w': old.size[0], 'h': old.size[1]}
        total += len(fb['uri'])
        if total > MAX_IMAGE_BYTES:
            raise SystemExit(f'증거판 캡처 합계가 상한 {MAX_IMAGE_BYTES // 1024}KB 를 넘는다'
                             f'({p} 에서 {total // 1024}KB — {_cap_counts(per, 0)}) — 대표 장면만 남겨라.')
        if box.size == old.size:
            media[p] = fb
        else:
            media[p] = {'uri': _encode_smallest(box), 'w': box.size[0], 'h': box.size[1], 'fb': fb}
    embedded = sum(len(media[p]['uri']) * uses[p] for p in paths)
    if embedded > MAX_IMAGE_BYTES:
        board_fallback(media, f'합계 {embedded // 1024}KB > 상한 {MAX_IMAGE_BYTES // 1024}KB')
    return media, len(paths), total, per


def board_fallback(media, why):
    """세로 긴 캡처를 옛 규칙(긴 변 1600) 인코딩으로 되물린다 — 되물린 장수, 0 이면 할 일이 없었다."""
    n = 0
    for p, m in media.items():
        if 'fb' in m:
            media[p] = m['fb']
            n += 1
    if n:
        print(f'세로 긴 캡처 {n}장을 {IMAGE_FULL_MAX}px 로 줄였다 — {why}', file=sys.stderr)
    return n


def stale_after(repo, rng, ref):
    """후 증거를 찍은 판(ref) 뒤로 범위 안 커밋이 몇 개 더 있나(spec §2.4 표시 1).
    ref 가 커밋으로 안 풀리면 None — 「찍은 판 모름」."""
    if not ref or ref.startswith('-'):
        return None
    r = subprocess.run(['git', '-C', repo, 'rev-parse', '--verify', '--quiet', f'{ref}^{{commit}}'],
                       capture_output=True, text=True)
    if r.returncode != 0:
        return None
    a, _, b = diff_range(rng).partition('...')
    return int(git(repo, 'rev-list', '--count', b, '--not', a, r.stdout.strip()).strip() or 0)


def _run_lines(before, after):
    """출력 두 벌 → (전 줄, 후 줄) [(종류, 글)]. 달라진 줄만 d/a — 줄 짝은 difflib."""
    a, b = before.splitlines(), after.splitlines()
    left, right = [], []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        left += [('' if tag == 'equal' else 'd', x) for x in a[i1:i2]]
        right += [('' if tag == 'equal' else 'a', x) for x in b[j1:j2]]
    return left, right


def _pre(lines):
    return '<pre class="pv-out">' + ''.join(
        f'<span class="ln{" " + c if c else ""}">{html.escape(x)}</span>' for c, x in lines) + '</pre>'


def _run_block(run, lines=None):
    head = (run.get('head') or '')[:9]
    where = html.escape(run.get('cwd') or '') + (f'@{html.escape(head)}' if head else '')
    cut = ' · 64KB 에서 잘림' if run.get('truncated') else ''
    lines = lines if lines is not None else [('', x) for x in run['output'].splitlines()]
    return (f'<p class="pv-cmd"><code>$ {html.escape(run["cmd"])}</code> · 종료 코드 {run["exit"]}'
            f'{cut} · {where}</p>{_pre(lines)}')


# 짝 출력에서 칸에 바로 보이는 바뀐 줄 상한 — 넘치면 「…외 N줄」, 전체는 접이 안에(#1070)
CHANGED_MAX = 12


def _run_facts(run):
    """접이 머리에 붙는 사실 — 종료 코드와 잘림. 칸에 바로 보이는 것이 요약과 바뀐 줄뿐이라, 이 둘이
    접이 안에만 있으면 종료 코드만 바뀐 일이 「출력 같음」 뒤로 숨는다(#1070 리뷰)."""
    return f' · 종료 코드 {run["exit"]}' + (' · 잘림' if run.get('truncated') else '')


def _fold_run(run, lead, lines=None):
    """명령 줄과 출력 전체 — 닫힌 <details> 안에. 칸에 바로 보이는 것은 요약과 바뀐 줄이다(#1070)."""
    n = len(run['output'].splitlines())
    return (f'<details class="pv-fold"><summary>{lead} {n}줄{_run_facts(run)} · 명령</summary>'
            f'{_run_block(run, lines)}</details>')


def _changed(lines, other_n, side):
    """짝 출력에서 이 칸의 바뀐 줄만 — 많으면 앞 CHANGED_MAX 줄과 「…외 N줄」.

    이 칸에 바뀐 줄이 없어도 「출력 같음」은 두 칸 모두 없을 때만 쓴다. 줄이 사라지기만 했으면
    후 칸에, 생기기만 했으면 전 칸에 바뀐 줄이 없다 — 그때 「같음」이라 하면 3→0 같은 핵심
    변화를 거짓으로 덮는다(#1070 리뷰)."""
    diff = [(c, x) for c, x in lines if c]
    if not diff:
        if not other_n:
            return '<p class="pv-same">출력 같음</p>'
        return ('<p class="pv-same">전 칸의 줄이 없어졌다</p>' if side == 'after'
                else '<p class="pv-same">이 칸엔 없던 줄이 후 칸에 생겼다</p>')
    more = len(diff) - CHANGED_MAX
    tail = f'<p class="pv-more">…외 {more}줄</p>' if more > 0 else ''
    return _pre(diff[:CHANGED_MAX]) + tail


def _pair_notice(brun, arun):
    """짝 출력의 출력 밖 차이 — 종료 코드나 명령이 다르면 칸에 보이는 한 줄로."""
    bits = []
    if brun['exit'] != arun['exit']:
        bits.append(f'종료 코드 {brun["exit"]} → {arun["exit"]}')
    if brun['cmd'] != arun['cmd']:
        bits.append('명령이 다르다')
    return f'<p class="pv-more">{" · ".join(bits)}</p>' if bits else ''


def _summary(text):
    return f'<div class="pv-sum">{html.escape(text.strip())}</div>' if text and text.strip() else ''


def _images(files, media, target, label):
    P = _proof()
    out = []
    for p in files:
        if P.evidence_type(p) == 'image' and p in media:
            m = media[p]
            out.append(f'<button type="button" class="pv-shot" popovertarget="{target}">'
                       f'<img src="{m["uri"]}" alt="{html.escape(label)}" width="{m["w"]}" '
                       f'height="{m["h"]}"></button>')
    return ''.join(out)


def _evidence(files, media, target, label, pair=None, summary=None):
    """세션 한 칸의 증거 — 요약 한 줄, 캡처(target popover 를 여는 버튼), 명령 출력.

    pair 가 있으면 짝 출력(양쪽 run 이 하나씩)이라 출력 밖 차이(종료 코드·명령)와 바뀐 줄만 보이고
    전체는 접는다. 짝이 아닌 출력은 통째로 접는다 — 읽는 사람이 먼저 볼 것은 요약이다(#1070)."""
    P = _proof()
    out = [_summary(summary), _images(files, media, target, label)]
    for p in files:
        if P.evidence_type(p) != 'run':
            continue
        run = P.load_run(p)
        if pair is not None:
            out.append(pair['notice'] + _changed(pair['lines'], pair['other_n'], pair['side'])
                       + _fold_run(run, '전체 출력', pair['lines']))
        else:
            out.append(_fold_run(run, '출력'))
    return ''.join(out)


def _stamp(who, ref, path, extra=''):
    when = datetime.fromtimestamp(os.path.getmtime(path)).strftime('%m-%d %H:%M')
    bits = [who] + ([html.escape(ref)] if ref else []) + [when]
    return f'<div class="pv-stamp">{" · ".join(bits)}{extra}</div>'


def _pair_box(target, inner, has_img, cls='pv-pair'):
    """전후 짝 칸 — 캡처가 있으면 칸 자체가 popover 다. 닫힌 상태의 display 를 CSS 가
    덮어 제자리에 보이고, 캡처를 누르면 칸이 통째로 확대된다. 닫는 길은 ESC, 닫기 버튼,
    캡처를 한 번 더 누르기다 — 칸이 뷰포트를 다 덮어 바깥이 없으니 바깥 클릭(light dismiss)은
    안 걸린다(Playwright 실측, 390·1280). popover 를 따로 두면 같은 캡처가 두 번 박혀
    이미지 바이트가 두 배가 된다."""
    if not has_img:
        return f'<div class="{cls} pv-text">{inner}</div>'
    close = (f'<button type="button" class="pv-close" popovertarget="{target}" '
             f'popovertargetaction="hide">닫기</button>')
    return f'<div class="{cls}" id="{target}" popover>{close}{inner}</div>'


def _diff_links(it):
    """diff 칸 → 하단 「변경 내용」 파일 앵커로 가는 한 줄(#1063). 경로가 그 절에 있는지는
    build 가 먼저 잰다 — 여기 오는 링크는 죽지 않는다."""
    paths = it.get('diff') or []
    if not paths:
        return ''
    links = ', '.join(f'<a href="#f-{html.escape(slug(p), quote=True)}"><code>{html.escape(p)}</code></a>'
                      for p in paths)
    lead = '문서 문구 변경 — 원문은 아래 「변경 내용」' if it['kind'] == 'text' else '코드·문서 원문은 아래 「변경 내용」'
    return f'<p class="pv-diff">{lead} — {links}</p>'


def item_body(it, media, ctx):
    """항목 본문 — 세션 전후 짝, diff 링크, 독립 확인 칸(spec §4.1 3번)."""
    P = _proof()
    iid, b, a = it['id'], it['files']['before'], it['files']['after']
    if it['kind'] == 'text' and not b and not a:
        # 문서 문구만 바뀐 항목 — 「변경 내용」 링크가 전후 칸을 대신한다(빈 칸 둘을 그리지 않는다)
        return _diff_links(it) + _checker_cell(it, media)
    bval, aval = it.get('before') or {}, it.get('after') or {}
    bruns = [p for p in b if P.evidence_type(p) == 'run']
    aruns = [p for p in a if P.evidence_type(p) == 'run']
    left = right = None
    if len(bruns) == 1 and len(aruns) == 1:
        brun, arun = P.load_run(bruns[0]), P.load_run(aruns[0])
        ll, rl = _run_lines(brun['output'], arun['output'])
        notice = _pair_notice(brun, arun)
        nb, na = sum(1 for c, _ in ll if c), sum(1 for c, _ in rl if c)
        left = {'lines': ll, 'other_n': na, 'side': 'before', 'notice': notice}
        right = {'lines': rl, 'other_n': nb, 'side': 'after', 'notice': notice}
    target = f'pv-z-{iid}'
    if b:
        bhtml = (_evidence(b, media, target, f'{iid}번 전', left, bval.get('summary'))
                 + _stamp('세션 · 전', bval.get('ref'), b[0]))
    elif it['kind'] == 'research':
        bhtml = _summary(bval.get('summary')) + '<div class="pv-none">조사라 전 상태가 없다</div>'
    elif it['kind'] == 'text':
        bhtml = (_summary(bval.get('summary'))
                 + '<div class="pv-none">문구 변경 — 전 상태는 아래 「변경 내용」</div>')
    else:
        bhtml = (_summary(bval.get('summary')) + f'<div class="pv-none">전 상태 없음 — '
                 f'{html.escape(bval.get("none_reason") or "이유 없음")}</div>')
    if a:
        ref = aval.get('ref') or (P.load_run(aruns[0]).get('head') if aruns else None)
        note = ''
        if ctx and ctx.get('rng'):
            n = stale_after(ctx['repo'], ctx['rng'], ref)
            if n is None:
                note = ' · <b class="pv-warn">찍은 판 모름</b>'
            elif n:
                note = f' · <b class="pv-warn">이 증거 뒤에 코드가 바뀜(커밋 {n}개)</b>'
        ahtml = (_evidence(a, media, target, f'{iid}번 후', right, aval.get('summary'))
                 + _stamp('세션 · 후', ref, a[0], note))
    else:
        ahtml = _summary(aval.get('summary')) + '<div class="pv-none">후 증거 없음</div>'
    inner = (f'<div class="pv-side"><div class="pv-side-h"><span class="pv-t pv-tb">전</span></div>{bhtml}</div>'
             f'<div class="pv-side"><div class="pv-side-h"><span class="pv-t pv-ta">후</span></div>{ahtml}</div>')
    return (_pair_box(target, inner, any(p in media for p in b + a)) + _diff_links(it)
            + _checker_cell(it, media))


def _checker_cell(it, media):
    """독립 확인 칸 — 확인자 판정, 무엇을 봤나, 이유, 확인자 증거."""
    P = _proof()
    v, c = it['view'], it['checker']
    if c in ('done', 'not_done'):
        chip, text = ('c-ok', '일치') if c == it['verdict'] else ('c-bad', '다름')
    else:
        chip, text = 'c-none', '못 함'
    lines = []
    if v.get('raw'):
        lines.append(f'<p>확인자 판정: {html.escape(P.VERDICTS.get(v["raw"], str(v["raw"])))}</p>')
    if v.get('saw'):
        lines.append(f'<p>본 것: {html.escape(v["saw"])}</p>')
    reason = v.get('why') or v.get('reason')
    if reason:
        lines.append(f'<p>이유: {html.escape(reason)}</p>')
    files = v['before'] + v['after']
    target = f'pv-c-{it["id"]}'
    ev_html = ''
    if files:
        label = f'{it["id"]}번 확인자'
        runs = [P.load_run(p) for p in files if P.evidence_type(p) == 'run']
        # 확인자 출력은 접는다 — 판정·본 것·이유가 칸에 보이는 몫이다(#1070)
        codes = ', '.join(str(c) for c in sorted({r['exit'] for r in runs}))
        facts = f' · 종료 코드 {codes}' + (' · 잘림' if any(r.get('truncated') for r in runs) else '')
        folded = (f'<details class="pv-fold"><summary>확인자 출력 {len(runs)}건{facts}</summary>'
                  + ''.join(_run_block(r) for r in runs) + '</details>') if runs else ''
        inner = f'<div class="pv-side">{_images(files, media, target, label)}{folded}</div>'
        ev_html = _pair_box(target, inner, any(p in media for p in files), cls='pv-pair pv-cpair')
    rnd = f' · {v["round"]}회차' if v.get('round') else ''
    return (f'<div class="pv-check"><div class="pv-check-h">독립 확인 '
            f'<span class="chip {chip}">{text}</span><span class="pv-stamp">확인자{rnd}</span></div>'
            f'{"".join(lines)}{ev_html}</div>')


def render_gallery(items):
    """캡처 절 — 썸네일 그리드 + **popover 라이트박스**. 스크립트 없음.

    앵커(:target)가 아니라 popover 인 이유: ESC·바깥 클릭으로 닫히는 light
    dismiss 가 표준 동작이고, 다른 장을 열면 현재 장이 자동으로 닫힌다 —
    JS 없이 이걸 주는 HTML 기제는 이것뿐이다(사용자 요구 2026-09-04: 확대 뒤
    클릭·ESC 로 닫힘). 이미지 자체도 닫기 버튼이다. 이전/다음은 순환하지
    않는다 — 끝에서 처음으로 넘어가면 '몇 장인지' 감각이 사라진다.

    **이전/다음은 버튼이 아니라 썸네일 버튼을 가리키는 `<label for>` 다.** popover
    안의 버튼이 연 popover 는 '중첩'이라 부모가 안 닫혀 장이 겹쳐 쌓인다(Playwright
    실측: 다음 → img-2·img-3 동시 열림, ESC 가 한 장씩만 닫음). label 활성화는
    그리드의 썸네일 버튼(popover 밖)을 누른 것이 되므로 중첩이 아니고, auto
    popover 규칙대로 현재 장이 닫힌다. 브라우저 하한: Chrome 114 · Safari 17 ·
    Firefox 125.

    **키보드의 이전/다음은 썸네일 버튼 자체다(이슈 #783).** label 은 포커스를 못 받고
    Enter 로 활성화되지도 않는다 — 스크립트 없이 키보드로 popover 밖 버튼을 누르는
    길은 그 버튼에 포커스를 두는 것뿐이다. 그래서 장 안의 버튼을 모두 탭 순서에서
    빼(`tabindex="-1"` — 닫기는 ESC, 또는 열린 장의 썸네일에서 Enter) 장을 연 썸네일
    다음 Tab 이 곧장 다음 썸네일로, Shift+Tab 이 이전 썸네일로 가게 하고, 그 포커스를
    열린 장의 › · ‹ 위 고리로 비춘다(`_gallery_ring_css`). Enter 는 popover 밖 버튼을
    누른 것이라 중첩 없이 장이 바뀐다. 장 안에 탭 가능한 것이 하나라도 남으면
    Chromium 의 popover 포커스 순서가 Tab 을 장 안으로 먼저 보내 이 짝이 깨진다."""
    if not items:
        return ''
    n = len(items)
    n_img = sum(len(it['imgs']) for it in items)
    grid, boxes = [], []
    for i, it in enumerate(items, 1):
        cap = html.escape(it['label'])
        pair = it['kind'] == 'pair'
        thumbs = ''.join(f'<img src="{im["thumb"]}" alt="{cap}">' for im in it['imgs'])
        grid.append(f'<button type="button" class="gal-it{" pair" if pair else ""}" '
                    f'id="th-{i}" popovertarget="img-{i}">'
                    f'<span class="gal-th">{thumbs}</span>'
                    f'<span class="gal-cap">{cap}{" · 전/후" if pair else ""}</span></button>')
        keys = [k for k, on in (('다음 Tab', i < n), ('이전 Shift+Tab', i > 1)) if on]
        kb = f' · {" · ".join(keys)}, 고른 뒤 Enter' if keys else ''
        prev = (f'<label class="lb-nav lb-prev" for="th-{i - 1}" '
                f'aria-label="이전">‹</label>' if i > 1 else '')
        nxt = (f'<label class="lb-nav lb-next" for="th-{i + 1}" '
               f'aria-label="다음">›</label>' if i < n else '')
        if pair:
            a, b = it['imgs']
            body = (f'<div class="lb-pair">'
                    f'<figure><figcaption>전 · {a["w"]}×{a["h"]}</figcaption>'
                    f'<img src="{a["full"]}" alt="{cap} 전"></figure>'
                    f'<figure><figcaption>후 · {b["w"]}×{b["h"]}</figcaption>'
                    f'<img src="{b["full"]}" alt="{cap} 후"></figure></div>')
            size = ''
        else:
            im = it['imgs'][0]
            body = f'<img src="{im["full"]}" alt="{cap}">'
            size = f' · {im["w"]}×{im["h"]}'
        # 오버레이 요소가 뷰포트 전체라 이미지 바깥 클릭도 popover '안'이다 — light
        # dismiss 가 안 걸린다(Playwright 실측). 바깥 전체를 투명 닫기 버튼으로 깐다.
        boxes.append(f'<div class="lb{" pair" if pair else ""}" id="img-{i}" popover>'
                     f'<button type="button" class="lb-bg" tabindex="-1" popovertarget="img-{i}" '
                     f'popovertargetaction="hide" aria-label="닫기"></button>'
                     f'<button type="button" class="lb-close" tabindex="-1" popovertarget="img-{i}" '
                     f'popovertargetaction="hide" aria-label="닫기">×</button>'
                     f'{prev}<button type="button" class="lb-body" tabindex="-1" popovertarget="img-{i}" '
                     f'popovertargetaction="hide">{body}</button>{nxt}'
                     f'<div class="lb-cap">{i}/{n} · {cap}{size} · '
                     f'누르거나 ESC 로 닫기{kb}</div></div>')
    count = f'{n}항목 · {n_img}장' if n_img != n else f'{n}장'
    return (f'<div class="gal" id="imgs"><div class="gal-head">캡처 '
            f'<span class="gal-n">{count} · 누르면 크게</span></div>'
            f'<div class="gal-grid">{"".join(grid)}</div>{"".join(boxes)}'
            f'{_gallery_ring_css(n)}</div>')


def _gallery_ring_css(n):
    """열린 장의 › · ‹ 에 '지금 Enter 를 치면 이리 간다' 고리를 그린다(이슈 #783).

    실제 포커스는 그 장 뒤에 가려진 이웃 썸네일에 있다 — 보이는 곳은 열린 장뿐이라
    고리를 그쪽으로 옮겨 그린다. 짝(썸네일 번호 ↔ 장 번호)이 장마다 달라 일반 선택자로
    못 쓰고 장마다 한 줄씩 만든다(30장 상한이라 많아야 58줄)."""
    rules = []
    for i in range(1, n + 1):
        if i < n:
            rules.append(f'#imgs:has(#th-{i + 1}:focus-visible) #img-{i}>.lb-next')
        if i > 1:
            rules.append(f'#imgs:has(#th-{i - 1}:focus-visible) #img-{i}>.lb-prev')
    if not rules:
        return ''
    return (f'<style>{",".join(rules)}'
            '{outline:2px solid #fff;outline-offset:-4px;border-radius:10px;opacity:1}</style>')


# ── 결정 흐름 절(이슈 #457) ────────────────────────────────────────────────
# 그림은 관제소가 만들고 이 도구는 받아 박기만 한다 — `tracker.db` 는 타워에만
# 있는데 이 도구는 워크트리·다른 머신에서도 돌기 때문이다(spec §3.3).
def decision_graph_url(spec, issue_url):
    """`--decision-graph` 값 → 부를 주소. `auto` 는 `--issue-url` 에서 유도한다.

    유도가 안 되면 None 이다 — 에러가 아니라 '절을 안 그린다'로 떨어진다.
    리포트 생성이 관제소 사정으로 실패하면 안 된다(spec §3.3)."""
    if not spec:
        return None
    if spec != 'auto':
        return spec
    if not issue_url:
        return None
    m = re.match(r'^(https?://[^/]+)/issues/(\d+)/?$', issue_url)
    return f'{m.group(1)}/api/issues/{m.group(2)}/decision-graph' if m else None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None          # 302 를 그대로 본다(bin/issue-answer._NoRedirect 와 같다)


def _wd_home():
    return os.environ.get("WATCHDOG_HOME") or os.path.expanduser("~/.watchdog")


def read_watchdog_token():
    """관제소 토큰 — 환경변수 먼저, 없으면 `~/.watchdog/token`.

    형제들(`bin/issue-decided`·`bin/console`·`bin/db`·`bin/issue-close`)이 전부
    이 두 자리를 본다. 환경변수만 보면 사람이 손으로 부를 때는 늘 빈 토큰이
    되고, 조각 요청이 403 으로 떨어져 **경고 한 줄 없이** 절만 사라진다
    (`fetch_decision_graph` 가 실패를 통째로 삼키는 게 계약이라 rc 는 0 이다).

    토큰을 명령줄로는 안 받는다 — argv 는 `ps` 로 새 나간다."""
    tok = os.environ.get("WATCHDOG_TOKEN", "").strip()
    if tok:
        return tok
    try:
        with open(os.path.join(_wd_home(), "token"), encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def fetch_decision_graph(url, token=''):
    """조각을 받아 온다. 못 받으면 None — 절을 안 그리고 리포트는 그대로 난다.

    관제소가 안 떠 있거나, 그 이슈에 결정·후속이 없거나(204), 응답이 깨졌거나
    전부 같은 결말이다. **여기서 예외를 밖으로 내보내지 마라** — 리포트 생성이
    관제소 사정으로 죽으면 안 된다.

    **리다이렉트는 안 따라간다.** urllib 는 `add_header` 로 붙인 헤더를 리다이렉트
    요청에 그대로 싣는다(실측: 다른 오리진의 스텁이 `X-Watchdog-Token` 을 그대로
    받았다) — 따라가면 토큰이 남의 오리진으로 함께 간다. `bin/issue-answer` 의
    `_NoRedirect` 와 같은 계약이고, 조각은 어차피 한 왕복으로 온다."""
    if not url:
        return None
    req = urllib.request.Request(url)
    if token:
        req.add_header('X-Watchdog-Token', token)
    try:
        with urllib.request.build_opener(_NoRedirect).open(req, timeout=10) as r:
            if r.status == 204:
                return None
            body = json.loads(r.read().decode('utf-8'))
    except Exception:
        return None
    # `html` 만 보면 `css` 를 읽는 자리(build)에서 KeyError 가 밖으로 새 나가
    # **리포트 생성 자체가 죽는다** — 이 함수가 존재하는 이유의 정반대다.
    # 조각은 둘이 한 벌이라(스타일 없는 그림은 글자 더미다) 한쪽만 와도 깨진
    # 응답으로 접는다. 결말은 늘 같다: 절만 안 그리고 리포트는 그대로 난다.
    if not isinstance(body, dict):
        return None
    if not all(isinstance(body.get(k), str) for k in ('html', 'css')):
        return None
    return body


# ── 시킨 말과 다르게 한 것(이슈 #20836) ────────────────────────────────────
# 검토를 시작하는 자리라 판정 카드 바로 아래에 선다. 뒤집는 자리는 관제소 화면 하나라 여기는 링크만이다.
SAID_HEAD = '시킨 말과 다르게 한 것'
SAID_UNREAD = '관제소가 답하지 않아 못 읽었다.'


def said_urls(issue_url):
    """`--issue-url` → `(읽을 주소, 관제소 오리진)`, 이슈 주소 꼴이 아니면 None — 그러면 절도 조회도 없다."""
    m = re.match(r'^(https?://[^/?#]+)/issues/(\d+)/?$', issue_url or '')
    return (f'{m.group(1)}/api/issues/{m.group(2)}/said', m.group(1)) if m else None


def fetch_said(url, token=''):
    """이 이슈가 사람 말과 다르게 한 줄들 — 없으면 [], **못 읽었으면 None**. 404 는 이 길이 없는 옛 관제소나 없는 이슈라 「없음」이다.

    `fetch_decision_graph` 와 같은 계약이다: 예외를 밖으로 내보내지 않고(리포트는 난다), 리다이렉트를 따라가지 않는다(토큰이 함께 간다)."""
    req = urllib.request.Request(url)
    if token:
        req.add_header('X-Watchdog-Token', token)
    try:
        with urllib.request.build_opener(_NoRedirect).open(req, timeout=5) as r:
            rows = json.loads(r.read().decode('utf-8'))['off']
        if not all(isinstance(row[k], str) for row in rows for k in ('title', 'why', 'state', 'href')):
            return None
        return [row for row in rows if row['href'].startswith('/') and not row['href'].startswith('//')]
    except urllib.error.HTTPError as e:
        return [] if e.code == 404 else None
    except Exception:
        return None


def render_said(rows, origin):
    """절 하나 — 줄은 제목(「<무엇을>은 <어떻게>」), 까닭과 지금 상태, 화면으로 가는 링크. `rows` 가 [] 면 절이 없고 None 이면 못 읽었다."""
    if rows == []:
        return ''
    if rows is None:
        link = html.escape(f'{origin}/decisions?f=revert', quote=True)
        return (f'<div class="card said"><div class="blk-h">{SAID_HEAD}</div>'
                f'<div class="none">{SAID_UNREAD} <a href="{link}" target="_blank" rel="noreferrer">관제소에서 보기</a></div></div>')
    items = ''.join(
        '<li><div><b>%s</b><p>%s</p></div><a href="%s" target="_blank" rel="noreferrer">%s</a></li>'
        % (html.escape(r['title']), html.escape(r['why'] + (f' — {r["state"]}' if r['state'] else '')),
           html.escape(origin + r['href'], quote=True), '열기' if r['state'] else '뒤집기')
        for r in rows)
    return f'<div class="card said"><div class="blk-h">{SAID_HEAD} {len(rows)}</div><ul>{items}</ul></div>'


# ── 세션 메타 ──────────────────────────────────────────────────────────────
# 리포트를 만든 세션의 실측(모델·구동시간·토큰·턴·도구·compact)을 세션 JSONL 에서
# 직접 뽑는다. agmon DB(~/.agmon/data.db)는 주기 스캔이라 **진행 중인 세션이 아직
# 없을 수 있어** 원본을 읽는다. 집계 규칙은 mangru claude 파서
# (~/.claude/tools/mangru/src/parsers/claude.ts)와 맞춘다:
#  - usage 는 message.id 로 dedup — 스트리밍 청크가 같은 id 로 여러 줄 기록되고
#    input/cache 토큰이 청크마다 동일해서, 전부 더하면 청크 수만큼 부풀려진다.
#    마지막 청크가 최종 output_tokens 를 갖는다(덮어쓰기).
#  - 턴 = user 기록 중 tool_result 전용·합성(system-reminder 류) 제외.
#  - 모델은 실제 모델이 하나라도 보이면 '<synthetic>' 를 버린다.
#  - compact = type 'summary' 또는 subtype 'compact'.
# 도구 호출은 **이 세션 본체만** 잡힌다 — subagent 는 별도 JSONL(agent-*.jsonl)이라
# 여기 안 실린다. 구동시간도 JSONL 마지막 기록까지라, 리포트 생성 *이후* 소비는
# 당연히 밖이다(둘 다 CLAUDE.md 에 문서화).

SYNTHETIC_USER_MARKERS = (
    '<task-notification>', '<system-reminder>', '<command-name>',
    '<command-message>', '<command-args>', '<local-command-stdout>',
    '<local-command-stderr>', '<local-command-caveat>',
    '<bash-stdout>', '<bash-stderr>', '<bash-input>')


def find_session_jsonl(sid):
    """세션 id 로 ~/.claude/projects/*/<sid>.jsonl 을 찾는다(여럿이면 최신 mtime)."""
    base = os.path.join(os.path.expanduser('~'), '.claude', 'projects')
    hits = glob.glob(os.path.join(base, '*', f'{sid}.jsonl'))
    return max(hits, key=os.path.getmtime) if hits else None


def parse_session_meta(path):
    models = []                     # 등장 순서 유지
    first_ts = last_ts = None
    usage_by_id = {}
    anon = 0
    turns = 0
    tools = {}
    compact = 0
    with open(path, encoding='utf-8', errors='replace') as f:
        for line in f:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if not isinstance(d, dict):
                continue
            ts = d.get('timestamp')
            if isinstance(ts, str) and ts:
                first_ts = first_ts or ts
                last_ts = ts
            t = d.get('type')
            if t == 'summary' or d.get('subtype') == 'compact':
                compact += 1
            msg = d.get('message')
            if not isinstance(msg, dict):
                continue
            if t in ('user', 'human'):
                content = msg.get('content')
                if isinstance(content, list):
                    blocks = [c for c in content if isinstance(c, dict)]
                    tool_result_only = bool(blocks) and all(
                        c.get('type') == 'tool_result' for c in blocks)
                    text = '\n'.join(c.get('text', '') for c in blocks
                                     if c.get('type') == 'text')
                else:
                    tool_result_only = False
                    text = content if isinstance(content, str) else ''
                synthetic = text.lstrip().startswith(SYNTHETIC_USER_MARKERS)
                if not tool_result_only and not synthetic and text.strip():
                    turns += 1
            elif t == 'assistant':
                m = msg.get('model')
                if isinstance(m, str) and m and m not in models:
                    models.append(m)
                usage = msg.get('usage')
                if isinstance(usage, dict):
                    key = msg.get('id')
                    if not key:
                        anon += 1
                        key = f'_anon_{anon}'
                    usage_by_id[key] = usage
                content = msg.get('content')
                if isinstance(content, list):
                    for c in content:
                        if (isinstance(c, dict) and c.get('type') == 'tool_use'
                                and c.get('name')):
                            tools[c['name']] = tools.get(c['name'], 0) + 1
    real = [m for m in models if m != '<synthetic>']
    tok = {'input': 0, 'output': 0, 'cache_creation': 0, 'cache_read': 0}
    for u in usage_by_id.values():
        tok['input'] += u.get('input_tokens') or 0
        tok['output'] += u.get('output_tokens') or 0
        tok['cache_creation'] += u.get('cache_creation_input_tokens') or 0
        tok['cache_read'] += u.get('cache_read_input_tokens') or 0
    return {'models': real or models, 'first_ts': first_ts, 'last_ts': last_ts,
            'tokens': tok, 'turns': turns, 'tools': tools, 'compact': compact}


def _parse_ts(ts):
    try:
        return datetime.fromisoformat(ts.replace('Z', '+00:00'))
    except (ValueError, AttributeError):
        return None


def fmt_duration(first_ts, last_ts):
    a, b = _parse_ts(first_ts), _parse_ts(last_ts)
    if not a or not b or b < a:
        return None
    sec = int((b - a).total_seconds())
    h, m = sec // 3600, sec % 3600 // 60
    if h:
        return f'{h}시간 {m}분'
    if m:
        return f'{m}분 {sec % 60}초'
    return f'{sec}초'


def render_session(meta):
    e = html.escape
    bits = []
    if meta['models']:
        bits.append(' · '.join(f'<b>{e(m)}</b>' for m in meta['models']))
    dur = fmt_duration(meta['first_ts'], meta['last_ts'])
    if dur:
        bits.append(f'구동 <b>{e(dur)}</b>')
    tok = meta['tokens']
    bits.append('토큰 입력 <b>{}</b> · 출력 <b>{}</b> · cache 생성 {} / 읽기 {}'
                .format(f"{tok['input']:,}", f"{tok['output']:,}",
                        f"{tok['cache_creation']:,}", f"{tok['cache_read']:,}"))
    bits.append(f"턴 <b>{meta['turns']}</b>")
    total = sum(meta['tools'].values())
    if total:
        top = sorted(meta['tools'].items(), key=lambda kv: (-kv[1], kv[0]))
        head = ' · '.join(f'{e(k)} {v}' for k, v in top[:3])
        rest = total - sum(v for _, v in top[:3])
        tail = f' 외 {rest}회' if rest else ''
        bits.append(f'도구 <b>{total}회</b>({head}{tail})')
    else:
        bits.append('도구 <b>0회</b>')
    if meta['compact']:
        bits.append(f"compact <b>{meta['compact']}회</b>")
    return ('<div class="sess"><span class="sess-head">세션</span>'
            + ' · '.join(bits) + '</div>')


def check_verdict(text):
    """판정 게이트. 상한을 넘거나 실질 공란이면 렌더하지 않고 거절한다 —
    굵은 빈 줄로 렌더되면 '빈칸과 없음은 다르다'는 이 카드의 계약을 도구가
    스스로 어긴다(독립 리뷰 Important 4)."""
    text = text.strip()
    if not text:
        raise SystemExit('--verdict 가 비었다 — 한 문장으로 판정을 적어라.')
    n = len(text)
    if n > VERDICT_MAX:
        raise SystemExit(
            f"--verdict 는 {VERDICT_MAX}자 이내의 한 문장이다(지금 {n}자). "
            "판정만 남기고 나머지는 --summary 상세로 옮겨라.")
    return text


# 기준선(09-23)이 센 내부 약어 — T#, D#, Task N, #N, 결정 번호(347.1). 사설 IP 나
# 판 번호(2.3.0)는 앞뒤가 숫자·점이라 걸리지 않는다. 한글이 붙어도(T3이) 잡히게
# \b 대신 둘레를 직접 본다.
INTERNAL_NO_RE = re.compile(
    r'(?<![A-Za-z0-9])[TD]\d+(?!\d)|Task\s*\d+|#\d+|(?<![\d.])\d{2,4}\.\d{1,2}(?![\d.])')


_WORD_FIELD = {'--verdict': '판정', '--title': '제목', '--subtitle': '부제', '--next': '당신이 할 일',
               '--verify': '확인방법', '--live': '라이브 라벨', '--image': '캡처 라벨',
               '--compare': '비교 캡처 라벨'}


def check_verdict_words(verdict, counts=None, others=()):
    """판정 문장 점검(spec §4.1, §4.3). 내부 번호는 경고만 한다. 「확인됨」이라는 말은
    --proof 호출에서 모든 항목이 확인됨일 때만 받고, 옛 호출에서는 경고만 한다
    (배치 프롬프트를 깨지 않으려고). 일부만 확인됨인데 받으면 「모든 요청이 확인됨」 같은
    판정이 증거 없는 요청까지 확인됐다고 말한다. 도구 인자로 주는 다른 글(others — 제목·부제·
    당신이 할 일·확인방법·라이브 라벨·캡처와 비교 캡처 라벨)도 같은 잣대로 본다(#731 C3 독립
    확인 1~3회차가 찾았다). 상세 본문과 항목표 글(요청 문장·이유·한계·단계 기재)은 보지 않는다
    — 이 기능 자체를 설명하는 자리라서다. 글자 잣대라 우회가 아니라 실수를 막는다."""
    hits = INTERNAL_NO_RE.findall(verdict)
    if hits:
        print(f'경고: 판정에 내부 번호가 있다({", ".join(hits)}) — 요청의 말로 써라.', file=sys.stderr)
    for flag, text in (('--verdict', verdict), *others):
        if '확인됨' not in (text or ''):
            continue
        if counts is None:
            print(f'경고: {_WORD_FIELD[flag]}에 「확인됨」이 있지만 항목표(--proof)가 없어 뒷받침할 '
                  f'증거가 없다.', file=sys.stderr)
        elif counts['confirmed'] == 0 or counts['confirmed'] < counts['total']:
            raise SystemExit(f'{flag} 에 「확인됨」이 있는데 확인됨 항목이 '
                             f'{counts["confirmed"]}/{counts["total"]} 이다 — 모든 항목이 확인됨일 '
                             f'때만 쓸 수 있다. {_WORD_FIELD[flag]} 칸을 고쳐라(확인됨 수는 공통 한 줄이 '
                             f'싣는다).')


# 판 밖 등록 물음(이슈 #1473) — 「이 발견을 이슈로 등록할까」는 「당신이 할 일」이 아니라 관제소 결정이다.
# 리포트 본문의 물음은 결정 대기 화면에 안 뜨고 이슈가 닫히면 다시 볼 자리가 없다(9/28 주부터 주마다
# 6~13줄이 그렇게 닫혔다). 관제소 `tracker.REGISTER_ASK_RE` 와 같은 자다 — 갈리면 여기서 막힌 물음이
# 결정으로 와도 닫기 경고가 못 알아본다(그물 `tests/test_issue1473.py`).
REGISTER_ASK_RE = re.compile(r"\[판\s*밖\s*등록\]|판\s*밖[^\n]*(?:등록\s*(?:할지|할까|여부|하시겠)|1\)[^\n]*등록)|(?:이슈|티켓|후속)[^\n]{0,6}등록\s*(?:할지|할까|여부|하시겠)")


def check_next_register_asks(nexts):
    """`--next` 에 판 밖 등록 물음이 있으면 거절한다 — 관제소 결정으로 올리는 명령을 알려 준다."""
    hits = [f'{l}={v}' for l, v in nexts if REGISTER_ASK_RE.search(f'{l} {v}')]
    if hits:
        raise SystemExit(
            '--next 에 판 밖 등록 물음이 있다 — 「당신이 할 일」의 물음은 결정 대기 화면에 안 뜨고 이슈가 '
            '닫히면 묻힌다. 판 밖 발견은 먼저 위임 처분(`watchdog issue-dispose <이슈> 이어서|등록만|기록만 …`)으로 '
            '정하고, 되돌리기 어려운 것이거나 거절된 것만 물음마다 관제소 결정으로 올리고 이 줄은 빼라'
            '(이어서 처리하는 두 보기를 앞에 둔다 — '
            '등록만 해 두면 아무도 띄우지 않아 묻힌다):\n'
            '  watchdog issue-ask <이슈번호> --register --title "<발견 요지>" [--goal "<이 이슈가 하려는 것, 한 문장>"] '
            '--bg "<어디서 봤나>" --bg "<왜 이 판 밖인가>" [--see "<라벨> => <주소|파일 절대경로>"] '
            '--size <S|M|L> --spots <고칠 자리 수> --impact "<안 하면 무엇이 얼마나 자주 생기나>" --basis <실측|추정> '
            '--opt "이 판에서 이어서 고친다 => <이 판에 더해지는 것>" '
            '--opt "후속 이슈로 등록하고 이 판 머지 뒤 바로 띄운다 => <무엇이 언제 뜬다>" '
            '--opt "후속 이슈로 등록만 해 둔다 => 사람이 띄워야 뜬다" --opt "기록만 남긴다 => <무엇이 묻힌다>" '
            '--pick 2 --why "<이유>"   (제목 머리에 [판 밖 등록] 이 붙는다)\n'
            '  「이 판에서 이어서 고친다」는 머지 큐에 등록하기 전에만 넣는다(등록한 브랜치에는 더 얹지 못한다).\n'
            + '\n'.join(f'  - {h}' for h in hits))


# 「당신이 할 일」의 처리 자리(이슈 #2154) — 줄마다 사람이 일을 끝낼 자리로 가는 주소를 함께 받는다. 꼴은
# `--next "<라벨>=<할 일> => <주소>"` 이고, 주소는 할 일 글 끝에 ` → <주소>` 로 붙어 dr-next 로 나간다(관제소
# `human_todo` 에 새 칸을 만들지 않으려고 글에 싣는다 — /todos 의 `todos.linkify` 가 그 주소를 링크로 만든다).
# 글에 이미 링크(웹 주소·관제소 경로·#이슈)가 있으면 `=>` 없이 통과한다. 처리 자리가 없는 줄은 거절한다 —
# 「주소 없음」이 「안 적음」과 갈려야 사람이 /todos 에서 어느 행이 정말 갈 자리가 없는지 안다.
NEXT_PLACE_SEP = ' => '
NEXT_NO_PLACE = '주소 없음'
# 글 안 링크 후보 — 웹 주소와 `#이슈`만 친다(todos `_URL_IN_ESC_RE`·`_REF_RE` 의 이슈 갈래와 같은 자). 글 안 `/…` 경로는
# /todos 가 관제소 화면 경로일 때만 링크로 만드는데 리포트 도구는 그 목록을 모른다 — 받아 주면 화면 경로가 아닌 줄
# (`/tmp/x`·`/admin`·`/api/…`)이 조용히 「주소 없음」 표지로 쌓이니, 경로는 ` => /경로`·` => file:` 로만 받는다(리뷰 지적:
# 잘못 거절은 꼴이 찍혀 바로 고쳐지고, 잘못 받기는 아무도 모른다). `#N` 은 이슈가 있는지 여기서 못 잰다.
_NEXT_LINK_RE = re.compile(r'https?://[^\s/?#]|(?<![\w&/])#\d+(?!\d)')


def has_text_link(val):
    """할 일 글 안에 /todos 가 링크로 만들 웹 주소나 #이슈가 있나."""
    return bool(_NEXT_LINK_RE.search(val))


_NEXT_FORMS = ('  라벨=할 일 => https://…           웹 주소\n'
               '  라벨=할 일 => /issues/<번호>      관제소 화면 경로(--console 이 있으면 절대 주소로)\n'
               '  라벨=할 일 => #<이슈번호>         관제소 이슈\n'
               '  라벨=할 일 => file:<절대경로>     이 머신의 파일 — code-server 편집 주소(--code-base 필요)\n'
               '  라벨=할 일 => gmail:<Gmail 검색어>  예 gmail:in:drafts subject:"제목" — 메일 도구가 초안 저장 때 찍는다\n'
               '  라벨=할 일 => 없음:<이유>         처리 자리 주소를 못 만드는 일(예 없음:담당자에게 전화)\n'
               '  글 안에서는 웹 주소와 #번호만 처리 자리로 친다 — 관제소 화면은 => /경로, 파일은 => file:<절대경로> 로 단다')


def gmail_account():
    """Gmail 웹 주소에 박을 계정(메일 주소). 메일 도구 설정(`~/.watchdog/google/config.json`, 옛 자리
    `~/.claude/tools/gmail/config.json`)의 `email` 칸만 읽는다 — 첫 계정(u/0)이 업무 메일이 아닌 브라우저에서도
    그 메일함이 열리게. 못 읽으면 None(u/0 으로 간다)."""
    gdir = os.environ.get('WATCHDOG_GOOGLE_DIR') or os.path.join(_wd_home(), 'google')
    for p in (os.path.join(gdir, 'config.json'), os.path.expanduser('~/.claude/tools/gmail/config.json')):
        try:
            with open(p, encoding='utf-8') as f:
                email_addr = (json.load(f) or {}).get('email')
        except (OSError, ValueError, AttributeError):
            continue
        if isinstance(email_addr, str) and '@' in email_addr:
            return email_addr.strip()
    return None


def gmail_search_url(query, account=None):
    """Gmail 웹 검색 주소 — 검색어를 통째로 인코딩해 주소 안에 따옴표·공백·한글이 안 남는다(관제소 링크화가
    따옴표·한글에서 주소를 끊는다)."""
    who = urllib.parse.quote(account, safe='@') if account else '0'
    return f'https://mail.google.com/mail/u/{who}/#search/{urllib.parse.quote(query, safe="")}'


def file_place_url(code_base, path):
    """이 머신 파일의 code-server 편집 주소 — 폴더는 그 파일의 부모다."""
    return code_url(code_base, os.path.dirname(path), os.path.basename(path), None)


def resolve_next(pairs, code_base=None, console_base=None, account=None):
    """[(라벨, 값)] → [(라벨, 할 일 글)] — 값의 `=> <주소>` 를 풀어 글 끝에 붙인다. 걸린 줄을 한 번에 모두 알리고
    거절한다(고쳐서 넣지 않는다 — 세션이 고른 주소와 다른 곳이 나가면 아무도 모른다)."""
    out, errs = [], []
    for label, val in pairs:
        text, sep, place = val.rpartition(NEXT_PLACE_SEP)
        if not sep:
            if has_text_link(val):
                out.append((label, val))
            else:
                errs.append(f'{label}={val} — 처리 자리가 없다')
            continue
        text, place = text.strip(), place.strip()
        if not text:
            errs.append(f'{label}={val} — => 앞 할 일이 비었다')
            continue
        if place.startswith('없음:'):
            why = place[len('없음:'):].strip()
            if not why:
                errs.append(f'{label}={val} — 없음: 뒤에 이유가 없다')
                continue
            out.append((label, f'{text} · {NEXT_NO_PLACE}({why})'))
            continue
        if place.startswith('file:'):
            p = place[len('file:'):].strip()
            if not code_base:
                errs.append(f'{label}={val} — file: 주소는 --code-base 가 있어야 편집 주소가 된다')
            elif not os.path.isabs(p) or '..' in p.split('/'):
                errs.append(f'{label}={val} — file: 뒤는 .. 없는 절대경로여야 한다')
            elif not os.path.isfile(p):
                errs.append(f'{label}={val} — 그 파일이 없다(디렉터리는 안 된다)')
            else:
                out.append((label, f'{text} → {file_place_url(code_base, p)}'))
            continue
        if place.startswith('gmail:'):
            q = place[len('gmail:'):].strip()
            if not q:
                errs.append(f'{label}={val} — gmail: 뒤 검색어가 비었다')
            else:
                out.append((label, f'{text} → {gmail_search_url(q, account)}'))
            continue
        if dead_loop(place):
            errs.append(f'{label}={val} — 이 PC 에서만 열리는 주소다(127.0.0.1·localhost). 관제소 화면은 => /경로, '
                        '띄워 둔 자리는 `watchdog show` 가 찍는 주소로 적어라')
        elif re.fullmatch(r'https?://\S+', place) or re.fullmatch(r'#\d+', place):
            out.append((label, f'{text} → {place}'))
        elif re.fullmatch(r'/[A-Za-z][A-Za-z0-9_\-./?=&#%]*', place):
            out.append((label, f'{text} → {console_base.rstrip("/") + place if console_base else place}'))
        else:
            errs.append(f'{label}={val} — => 뒤 주소 꼴을 모른다')
    if errs:
        raise SystemExit('--next 줄마다 처리 자리(사람이 그 일을 끝낼 자리로 가는 주소)가 있어야 한다 — '
                         '리포트를 만들지 않았다. 글에 링크가 없으면 끝에 ` => <주소>` 를 붙여라:\n'
                         + _NEXT_FORMS + '\n' + '\n'.join(f'  - {e}' for e in errs))
    return out


_NEXT_PLACE_URL_RE = re.compile(r'\s*→\s*(https?://\S+)\s*$')


def place_name(url):
    """처리 자리 링크의 짧은 이름 — 관제소 `todos._place_name` 과 같은 자다(긴 Gmail 검색·code-server 주소를 글자로
    늘어놓지 않는다)."""
    parts = urllib.parse.urlsplit(url)
    if parts.netloc == 'mail.google.com':
        return 'Gmail'
    if 'openFile' in urllib.parse.unquote(parts.query):
        return '편집기'
    return parts.netloc or '주소'


def render_next_value(val):
    """카드의 할 일 한 줄 — 글 끝 처리 자리 주소(` → <웹 주소>`)는 짧은 이름 링크로, 나머지는 `render_value`."""
    m = _NEXT_PLACE_URL_RE.search(val)
    if not m:
        return render_value(val, '--next')
    url = html.escape(m.group(1), quote=True)
    return (render_value(val[:m.start()], '--next')
            + f' → <a href="{url}" title="{url}">{html.escape(place_name(m.group(1)))}</a>')


def warn_summary_words(items):
    """전후 칸 요약(before/after.summary)의 내부 번호 경고 — 판정처럼 칸 맨 위에 크게 보이는 글이라
    같은 잣대로 경고만 한다(#1070). 거절하지 않는다 — 판정도 경고만 받는다."""
    for it in items:
        for side, label in (('before', '전'), ('after', '후')):
            text = (it.get(side) or {}).get('summary') or ''
            hits = INTERNAL_NO_RE.findall(text)
            if hits:
                print(f'경고: {it["id"]}번 {label} 요약에 내부 번호가 있다({", ".join(hits)}) — '
                      '사용자 말로 써라.', file=sys.stderr)


URL_RE = re.compile(r'https?://[^\s<>"]+')
# `--console` 의 스킴+호스트+포트 — 관제소를 루프백 주소로 쓰는 PC(혼자 쓰는 설치)에서는 그 주소만 열리는 링크다.
# `build` 가 부를 때마다 놓는다.
_CONSOLE_ORIGIN = ''


def dead_loop(url):
    """다른 기기에서 안 열리는 「내 PC」 주소인가(#20826) — 관제소 자신의 주소는 뺀다."""
    if not _proof().LOOP_URL_RE.match(url):
        return False
    u = urllib.parse.urlsplit(url)
    return not _CONSOLE_ORIGIN or f'{u.scheme}://{u.netloc}' != _CONSOLE_ORIGIN


def check_live_loop(live):
    """`--live` 의 「내 PC」 주소를 거절한다 — 사용자는 다른 기기에서 누른다."""
    bad = [f'{label}={url}' for label, url in live if dead_loop(url)]
    if bad:
        raise SystemExit('--live 주소가 이 PC 에서만 열린다(127.0.0.1·localhost) — '
                         '`watchdog show <주소나 폴더> --issue <이슈번호>` 가 찍는 주소로 바꿔라:\n'
                         + '\n'.join(f'  - {b}' for b in bad))


def linkify(escaped):
    """escape 된 텍스트 안의 URL 을 앵커로. 값이 URL 하나든, 설명이 붙었든
    링크가 살아야 한다 — 확인방법은 눌러서 가는 것이 요점이다. 「내 PC」 주소는 글자로 둔다(#20826)."""
    def rep(m):
        url, trail = m.group(0), ''
        while url and url[-1] in '.,):':
            trail, url = url[-1] + trail, url[:-1]
        if dead_loop(html.unescape(url)):
            return url + trail
        return f'<a href="{url}">{url}</a>{trail}'
    return URL_RE.sub(rep, escaped)


def render_value(val, flag='--verify'):
    """'$ ' 로 시작하면 복붙용 명령 블록('$' 는 표시일 뿐이라 뺀다), 아니면
    escape 후 URL 링크화."""
    if val == '$' or val.startswith('$ '):
        cmd = val[1:].strip()
        if not cmd:
            raise SystemExit(f"{flag} 에 명령이 없다('$ ' 뒤가 비었다).")
        return f'<code class="cmd">{html.escape(cmd)}</code>'
    return linkify(html.escape(val))


def render_place(place, console_base=None):
    """항목의 사용자 자리(`place`) → HTML. 관제소 경로는 `--console` 이 있을 때만 링크이고, 없으면(메일 사본) 경로 글자다."""
    text, addr = _proof().split_place(place)
    if not addr:
        return render_value(text, 'items.json place')
    if addr.startswith('#'):
        addr = f'/issues/{addr[1:]}'
    label = html.escape(text)
    if addr.startswith('/'):
        if not console_base:
            return f'{label} ({html.escape(addr)})'
        addr = console_base.rstrip('/') + addr
    return f'<a href="{html.escape(addr)}">{label}</a>'


def render_rows(pairs, flag):
    """[(라벨, 값)] → 카드 행 HTML. 라벨은 escape, 값은 render_value — 카드와 「다시 재 보려면」이 같이 쓴다."""
    return ''.join(
        f'<div class="row"><span class="row-l">{html.escape(label)}</span>'
        f'<span class="row-v">{render_value(val, flag)}</span></div>'
        for label, val in pairs)


# ── 그림 입구(#1004, spec 2026-10-10-report-figure-design §3.4) ─────────────
# 세션이 그린 정적 SVG 조각을 판정 카드 뒤에 싣는다. 관제소 열람 CSP 가 스크립트를 막고
# 글꼴·이미지는 data: 만 열며, 고정 색은 다크에서 깨진다(#760 SYS-D). 그래서 넣을 때
# 검사하고 **고쳐서 넣지 않고 거절한다** — 도구가 고치면 세션의 의도와 다른 그림이 나가는데
# 그 차이를 아무도 못 본다. 걸린 것은 한 번에 모두 알린다.
FIGURE_MAX_BYTES = 150 * 1024
FIGURE_MIN_FONT = 14
_FIG_BANNED = {'script', 'iframe', 'object', 'embed', 'link', 'meta', 'base', 'form',
               'foreignobject', 'image', 'style',
               # SMIL — 속성값을 바꿔 색·링크 검사를 비켜 간다(계획 검토 f3)
               'animate', 'set', 'animatemotion', 'animatetransform'}
_FIG_COLOR_ATTRS = ('fill', 'stroke', 'stop-color', 'color', 'flood-color', 'lighting-color')
_FIG_COLOR_OK = re.compile(
    r'''(var\(--[a-z0-9-]+\)|none|currentcolor|transparent|url\(\s*['"]?#[^)]*\))''', re.I)
# 태그 허용 목록 — 금지 목록은 빠뜨린 요소(img srcset 등)를 못 막는다. 목록 밖은 전부 거절.
_FIG_ALLOWED = frozenset(
    'figure figcaption b strong em i code span br small sub sup '
    'svg g defs title desc symbol use rect circle ellipse line polyline polygon path text tspan '
    'textpath marker lineargradient radialgradient stop pattern clippath mask a'.split())
_FIG_VOID = frozenset('br img hr wbr input meta link area base col embed source track param'.split())
# HTML 쪽 태그 — svg 안에 오면 브라우저가 거기서 svg 를 닫아 버린다(HTML 표준 foreign content 의
# breakout 목록). 검사기는 그 뒤를 svg 안으로 보고 브라우저는 밖으로 보니 갈린다 — 그래서 거절한다.
_FIG_HTML_ONLY = frozenset('figure figcaption b strong em i code span br small sub sup'.split())
# 속성 허용 목록 — 태그와 같은 원리다. 금지 목록은 cursor·filter 처럼 바깥을 부르는 속성을 빠뜨린다
# (리뷰 I1: cursor="u\72l(…)" 가 Chrome 에서 바깥 요청을 냈다). 목록 밖은 값과 상관없이 거절.
_FIG_ATTRS_OK = frozenset('''
    id class role lang xml:lang xmlns xmlns:xlink href xlink:href
    x y x1 y1 x2 y2 cx cy r rx ry fx fy fr width height d points pathlength transform viewbox
    preserveaspectratio
    dx dy rotate textlength lengthadjust text-anchor dominant-baseline alignment-baseline
    baseline-shift font-size font-weight font-style font-family letter-spacing word-spacing
    text-decoration writing-mode startoffset method spacing side
    fill fill-opacity fill-rule stroke stroke-width stroke-opacity stroke-dasharray stroke-dashoffset
    stroke-linecap stroke-linejoin stroke-miterlimit opacity color stop-color stop-opacity
    flood-color lighting-color paint-order vector-effect shape-rendering text-rendering visibility
    display clip-rule clip-path mask marker-start marker-mid marker-end
    refx refy markerwidth markerheight markerunits orient
    gradientunits gradienttransform spreadmethod offset patternunits patterncontentunits
    patterntransform clippathunits maskunits maskcontentunits
'''.split())
# url 을 받는 표현 속성 — 같은 그림 안 참조(none 이나 url(#…)) 하나만 된다
_FIG_URLREF_ATTRS = ('clip-path', 'mask', 'marker-start', 'marker-mid', 'marker-end')
_FIG_URLREF_OK = re.compile(r'''none|url\(\s*(['"]?)#[A-Za-z0-9_-]+\1\s*\)''')
_FIG_REF_ATTRS = ('href', 'xlink:href', 'src', 'srcset', 'poster', 'data', 'formaction',
                  'action', 'background')
_FIG_URL = re.compile(r'url\(\s*([^)]*)\)', re.I)
# viewBox — 숫자 넷, 구분은 U+0020 공백이나 쉼표 하나(앞뒤 공백 가능). 줄바꿈·탭은 폰 폭 선택자를
# 깨고(리뷰 I3) 유니코드 숫자는 float 는 받아도 브라우저가 버린다. 그래서 [0-9] 와 ' ' 만.
_FIG_NUM = r'-?(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)'
_FIG_VIEWBOX = re.compile(rf'{_FIG_NUM}(?:(?: *, *| +){_FIG_NUM}){{3}}')
_FIG_MARKUP = ('2 실행·외부 요소: 주석·선언·CDATA·처리 지시(<!…>, <?…>)는 못 넣는다 — '
               '브라우저와 검사기가 그 끝을 다르게 본다')


class _FigScan(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.problems, self.viewboxes = [], []
        self.stack = []         # figure 안에서 열린 태그 — 닫히지 않은 태그는 리포트 전체로 번진다(리뷰 I2)
        self.figures = self.captions = self.svgs = 0
        self.outside = False
        self.closed = False     # </figure> 를 지났다 — 이후 태그·글은 전부 밖

    def _attrs(self, tag, attrs):
        names = [n for n, _ in attrs]
        for name in dict.fromkeys(n for n in names if names.count(n) > 1):
            # 검사기(dict)는 마지막 값을, 브라우저는 첫 값을 쓴다 — 검사한 값과 그려지는 값이 갈린다
            self.problems.append(f'1 형식: <{tag}> 에 {name} 속성이 두 번 — 브라우저는 첫 값만 쓴다')
        for name, val in attrs:
            v = val or ''
            low = v.lower()
            if name.startswith('on'):
                self.problems.append(f'2 실행: <{tag}> 의 {name} 속성')
            if 'javascript:' in low.replace(' ', ''):
                self.problems.append(f'2 실행: <{tag}> {name} 에 javascript:')
            if name in _FIG_REF_ATTRS and not v.startswith('#'):
                self.problems.append(f'3 외부 참조: <{tag}> {name}={v!r} — #… 만 된다')
            if name == 'xml:base':
                self.problems.append(f'3 외부 참조: <{tag}> 의 xml:base 속성')
            for ref in _FIG_URL.findall(v):
                if not ref.strip().strip('\'"').strip().startswith('#'):
                    self.problems.append(f'3 외부 참조: <{tag}> {name} 의 url({ref.strip()}) — url(#…) 만 된다')
            if '\\' in v and not name.startswith('aria-'):
                self.problems.append(f'3 외부 참조: <{tag}> {name} 에 역슬래시 — CSS 이스케이프가 url( 검사를 비켜 간다')
            if name in _FIG_URLREF_ATTRS and not _FIG_URLREF_OK.fullmatch(v.strip()):
                self.problems.append(f'3 외부 참조: <{tag}> {name}={v!r} — none·url(#…) 만 된다')
            if name == 'style':
                self.problems.append(f'4 스타일: <{tag}> 의 style= 속성 — 키트 클래스와 표현 속성으로')
            if name in _FIG_COLOR_ATTRS and not _FIG_COLOR_OK.fullmatch(v.strip()):
                self.problems.append(f"5 색: <{tag}> {name}={v!r} — var(--…)·none·currentColor·"
                                     'transparent·url(#…) 만 된다')
            if name == 'class':
                for c in v.split():
                    if not c.startswith('fig-'):
                        self.problems.append(f"6 이름: class {c!r} — fig- 로 시작해야 한다")
            if name == 'id' and not v.startswith('fig-'):
                self.problems.append(f"6 이름: id {v!r} — fig- 로 시작해야 한다")
            if name == 'font-size':
                try:
                    if not (float(re.sub(r'px$', '', v.strip())) >= FIGURE_MIN_FONT):
                        raise ValueError
                except ValueError:
                    self.problems.append(f'7 크기: <{tag}> font-size={v!r} — {FIGURE_MIN_FONT} 이상')
            # 제 이름으로 이미 거절한 속성(on…·style·xml:base·바깥 src 등)엔 「허용 목록 밖」을 겹쳐 적지 않는다
            named = (name.startswith('on') or name in ('style', 'xml:base')
                     or (name in _FIG_REF_ATTRS and not v.startswith('#')))
            if not named and name not in _FIG_ATTRS_OK and not name.startswith('aria-'):
                self.problems.append(f'2 실행·외부 요소: <{tag}> 의 {name} 속성 — 허용 목록 밖')

    def handle_starttag(self, tag, attrs):
        self._open(tag, attrs, False)

    def _open(self, tag, attrs, selfclosing):
        in_svg = 'svg' in self.stack
        if self.closed or (not self.stack and tag != 'figure'):
            self.outside = True
        if tag == 'figure':
            self.figures += 1
        elif tag == 'figcaption' and self.stack and not in_svg:
            if self.stack[-1] == 'figure':
                self.captions += 1
            else:
                self.problems.append('1 형식: <figcaption> 은 <figure> 바로 아래에 둔다')
        if tag in _FIG_BANNED:
            self.problems.append(f'{"4 스타일" if tag == "style" else "2 실행·외부 요소"}: <{tag}>')
        elif tag not in _FIG_ALLOWED:
            self.problems.append(f'2 실행·외부 요소: <{tag}> — 허용 목록 밖')
        elif in_svg and tag in _FIG_HTML_ONLY:
            self.problems.append(f'1 형식: svg 안의 <{tag}> — 브라우저가 여기서 svg 를 닫는다'
                                 '(글 꾸밈은 캡션에서, svg 글은 <tspan>)')
        # svg <desc> 는 HTML integration point 다 — 브라우저는 그 속 태그를 HTML 로 읽어 <rect/> 의 / 를
        # 버리고 열어 두고, 그러면 </desc>·</figure> 가 무시되어 그림 뒤 리포트 전체가 desc 안으로
        # 사라진다(재리뷰 N1, Chromium 실측). desc 엔 글만 둔다. 같은 자리인 <title> 은 Python 이 RCDATA 로
        # 삼켜 시작 태그가 안 오니 handle_data 의 '<' 거절이 맡고, <foreignObject> 는 금지 태그다.
        if in_svg and self.stack[-1] == 'desc':
            self.problems.append(f'1 형식: <desc> 안에 <{tag}> — desc 에는 글만 둔다'
                                 '(브라우저가 속을 HTML 로 읽어 그림 뒤 리포트가 사라진다)')
        if tag == 'svg':
            self.svgs += 1
            a = dict(attrs)
            if a.get('role') != 'img':
                self.problems.append('1 형식: <svg> 에 role="img" 가 없다')
            if not (a.get('aria-label') or '').strip():
                self.problems.append('1 형식: <svg> 에 aria-label 이 없다')
            raw = a.get('viewbox') or ''
            vb = raw.strip()
            nums = vb.replace(',', ' ').split()
            if raw != vb:
                self.problems.append('1 형식: <svg> viewBox 앞뒤에 공백이 있다 — 폰 폭 선택자가 글자 그대로 맞춘다')
            elif not _FIG_VIEWBOX.fullmatch(vb) or not (float(nums[2]) > 0 and float(nums[3]) > 0):
                self.problems.append(f'1 형식: <svg> viewBox={raw!r} — 숫자 넷(0-9, 공백이나 쉼표로 구분)에 '
                                     '폭·높이는 0 보다 커야 한다. 폰 폭 크기 규칙이 이 값으로 선다')
            else:
                self.viewboxes.append(vb)
        self._attrs(tag, attrs)
        # 스스로 닫는 표시(<x/>)는 svg 안의 요소와 <svg/> 에서만 통한다. HTML 요소(<b/> 등)에선
        # 브라우저가 그 표시를 버리고 열린 채로 둔다 — 그래서 열린 태그로 쌓는다.
        honoured = selfclosing and (in_svg or tag == 'svg')
        if tag not in _FIG_VOID and not honoured and (tag == 'figure' or self.stack):
            self.stack.append(tag)

    def handle_startendtag(self, tag, attrs):
        self._open(tag, attrs, True)

    def _unclosed(self, tags, at='조각 끝'):
        for t in reversed(tags):
            self.problems.append(f'1 형식: <{t}> 가 닫히지 않았다({at} 앞에서) — '
                                 '열린 태그는 그림 밖 리포트까지 번진다')

    def handle_endtag(self, tag):
        if tag in self.stack:
            i = len(self.stack) - 1 - self.stack[::-1].index(tag)
            self._unclosed(self.stack[i + 1:], f'</{tag}>')
            del self.stack[i:]
            if tag == 'figure':
                self.closed = True
        else:
            self.problems.append(f'1 형식: </{tag}> 의 짝이 되는 여는 태그가 없다')

    def handle_data(self, data):
        if (not self.stack or self.closed) and data.strip():
            self.outside = True
        # Python 은 <title> 을 늘 RCDATA 로 삼키지만 브라우저는 svg 안의 <title> 속 태그를 SVG 요소로
        # 만든다 — <title><script> 가 검사를 지나 실행됐다(Chrome 실측). 글자 '<' 자체를 막는다.
        if self.stack and self.stack[-1] == 'title' and '<' in data:
            self.problems.append("2 실행·외부 요소: <title> 안에 '<' — 태그로 읽힐 수 있어 못 넣는다(&lt; 도)")

    def handle_comment(self, data):
        self.problems.append(_FIG_MARKUP)

    def handle_decl(self, decl):
        self.problems.append(_FIG_MARKUP)

    def unknown_decl(self, data):
        self.problems.append(_FIG_MARKUP)

    def handle_pi(self, data):
        self.problems.append(_FIG_MARKUP)


def check_figure(text):
    """--figure 조각 검사(spec §3.4 일곱 규칙). 통과하면 svg viewBox 목록을 돌려준다."""
    sc = _FigScan()
    size = len(text.encode('utf-8'))
    if size > FIGURE_MAX_BYTES:
        sc.problems.append(f'7 크기: 조각이 {size:,}바이트 — 150KB({FIGURE_MAX_BYTES:,}바이트) 이하')
    if '@import' in text.lower():
        sc.problems.append('3 외부 참조: @import')
    sc.feed(text)
    sc.close()
    sc._unclosed(sc.stack)     # 끝까지 닫히지 않은 것 — <figure> 자신도 포함
    if sc.figures != 1:
        sc.problems.append(f'1 형식: <figure> 가 {sc.figures}개 — 정확히 하나')
    if sc.captions < 1:
        sc.problems.append('1 형식: <figcaption> 이 없다 — 그림의 주장 한 문장')
    if sc.outside:
        sc.problems.append('1 형식: figure 밖에 내용이 있다 — 조각은 <figure> 하나다')
    if not sc.svgs:
        sc.problems.append('1 형식: <svg role="img" aria-label="…"> 가 하나 이상 있어야 한다')
    if sc.problems:
        seen = list(dict.fromkeys(sc.problems))
        raise SystemExit('--figure 거절:\n' + '\n'.join(f'- {p}' for p in seen))
    return sc.viewboxes


# 키트 — 세션은 이 클래스와 SVG 표현 속성만 쓴다(spec §3.3). 색은 리포트 토큰을 그대로 쓰므로
# 다크는 :root 토큰이 바꾼다(그래서 여기엔 고정 색도 다크 블록도 없다). 선은 --line(밝음 1.4:1)이
# 아니라 --muted 로 그어 3:1 을 넘긴다. 글자 기본색은 svg 에 상속값으로 준다 — text 에 규칙을 걸면
# 세션이 글자에 준 fill 표현 속성을 CSS 가 덮는다(계획 검토 f2a). 키트 클래스는 표현 속성보다 이긴다.
FIG_TEXT_TOKENS = ('--fg', '--muted', '--accent', '--ok', '--bad', '--warn')
FIG_STROKE_TOKENS = ('--muted', '--accent', '--ok', '--bad', '--warn')
FIG_MIN_SCALE = 0.86
FIG_CSS = """
.figsec{margin:0 0 18px;border:1px solid var(--line);border-radius:8px;background:var(--bg);padding:10px 14px 12px}
.figsec-note{font-size:12px;color:var(--muted);margin:0 0 6px}
.figsec-wrap figure{margin:0}
.figsec-wrap figcaption{font-size:14px;font-weight:600;margin-top:6px}
.figsec-wrap svg{display:block;width:100%;height:auto;font-family:inherit;margin:4px 0;fill:var(--fg)}
.fig-node{fill:var(--card);stroke:var(--muted);stroke-width:1.5}
.fig-edge{fill:none;stroke:var(--muted);stroke-width:1.5}
.fig-before{fill:var(--del-bg);stroke:var(--bad)}
.fig-after{fill:var(--add-bg);stroke:var(--ok)}
.fig-add{fill:var(--ok);stroke:var(--ok)}
.fig-del{fill:var(--bad);stroke:var(--bad)}
.fig-risk{fill:var(--warn-bg);stroke:var(--warn)}
.figsec-wrap text.fig-label{font-size:14px}
.figsec-wrap text.fig-muted{fill:var(--muted)}
.fig-bar{fill:var(--accent)}
/* 맨 뒤 — fig-before·fig-after·fig-risk 와 함께 달아도 강조 선 색이 이긴다 */
.fig-hot{stroke:var(--accent);stroke-width:2.5}
"""


def render_figure(fragment, viewboxes):
    """그림 절 — 판정 카드 바로 아래(spec §3.1). 조각은 check_figure 를 지난 것만 온다.
    폭 규칙(spec §3.3, 결정 흐름 G2-16 의 방식): 넓은 화면은 viewBox 폭 그대로(글자 14),
    좁은 화면은 칸에 가로 스크롤을 두고 svg 를 viewBox 폭 × FIG_MIN_SCALE 아래로 줄이지 않는다.
    CSS 가 viewBox 를 못 읽어 viewBox 값별 속성 선택자로 규칙을 낸다(조각은 손대지 않는다)."""
    wide, narrow = [], []
    for vb in dict.fromkeys(viewboxes):
        w = float(vb.replace(',', ' ').split()[2])
        sel = f'.figsec-wrap svg[viewBox="{vb}"]'
        wide.append(f'{sel}{{max-width:{round(w)}px}}')
        narrow.append(f'svg[viewBox="{vb}"]{{min-width:{round(w * FIG_MIN_SCALE)}px}}')
    size_css = ''.join(wide) + ('@media(max-width:700px){.figsec-wrap{overflow-x:auto}'
                                + ''.join(f'.figsec-wrap {r}' for r in narrow) + '}')
    return (f'<style>{FIG_CSS}{size_css}</style>'
            '<section class="figsec" id="figure">'
            '<div class="figsec-note">세션이 그린 설명입니다. 확인은 아래 요청별 확인이 맡습니다.</div>'
            f'<div class="figsec-wrap">{fragment}</div></section>')


def render_card(verdict, nexts, verifies, *, line=None, ladder='', legacy=False,
                nocheck=False, todo_auto=(), show_verify=True, cells=''):
    """상단 판정 카드 — 열고 30초 안에 '끝났나 / 믿어도 되나 / 내가 뭘 하나'."""
    body = ('<div class="pv-nocheck">독립 확인 없음 — 「확인됨」을 그리지 않았다</div>'
            if nocheck else '')
    body += f'<div class="verdict">{html.escape(verdict)}</div>'
    if line:
        esc = html.escape(line)
        m = re.search(r'확인됨 \d+/\d+', esc)
        if cells and m:
            esc = esc[:m.end()] + ' ' + cells + esc[m.end():]
        body += f'<div class="sumline">{esc}</div>'
    body += ladder
    if legacy:
        body += '<div class="pv-legacy">요청별 확인 없음(옛 형식)</div>'
    todo = ''.join(
        f'<div class="row"><span class="row-l">{html.escape(label)}</span>'
        f'<span class="row-v">{render_next_value(val)}</span></div>' for label, val in nexts) + ''.join(
        f'<div class="row"><span class="row-l">확인 필요</span>'
        f'<span class="row-v">{html.escape(t)}</span></div>' for t in todo_auto)
    body += ('<div class="blk"><div class="blk-h">당신이 할 일</div>'
             + (todo or '<div class="none">없음</div>') + '</div>')
    if show_verify:
        body += ('<div class="blk"><div class="blk-h">확인방법</div>'
                 + render_rows(verifies, '--verify') + '</div>')
    return f'<div class="card">{body}</div>'


CHIP = {'confirmed': 'c-ok', 'conflict': 'c-bad', 'session_only': 'c-warn',
        'checker_only': 'c-warn', 'not_done': 'c-bad', 'unverified': 'c-none'}
LEGEND = (('confirmed', '세션과 독립 확인자가 둘 다 증거를 남김'),
          ('conflict', '둘의 판정이 다름 — 직접 봐 주세요'),
          ('session_only', '독립 확인을 못 함(이유 표기)'),
          ('checker_only', '세션은 확인 못 했고 독립 확인자만 확인'),
          ('not_done', '안 됨(이유 표기)'),
          ('unverified', '아무도 확인 못 함(이유 표기)'))


def render_cells(items, counts):
    """확인됨 칸(spec §3.5) — 요청 하나에 칸 하나, 항목 순서대로. 색은 상태 칩과 같고
    모양도 다르다(확인됨=채운 칸, 나머지=테두리 칸) — 색만으로 상태를 가르지 않는다."""
    if not items:
        return ''
    cells = ''.join(f'<i class="cell {CHIP[it["state"]]}{" on" if it["state"] == "confirmed" else ""}"></i>'
                    for it in items)
    return (f'<span class="pv-cells" role="img" aria-label="요청 {counts["total"]}개 가운데 '
            f'확인됨 {counts["confirmed"]}개">{cells}</span>')


def render_dstat(add, dele):
    """추가·삭제 비율 막대(spec §3.5) — GitHub diffstat 처럼 다섯 칸."""
    total = add + dele
    if total == 0:
        kinds = ['zero'] * 5
    else:
        g = round(5 * add / total)
        if add > 0:
            g = max(g, 1)
        if dele > 0:
            g = min(g, 4)
        kinds = ['add'] * g + ['del'] * (5 - g)
    blocks = ''.join(f'<i class="ds {k}"></i>' for k in kinds)
    return f'<span class="dstat" role="img" aria-label="추가 {add}줄 · 삭제 {dele}줄">{blocks}</span>'


def _files_line(it):
    """증거 파일 이름만 — 본문(캡처·출력)은 item_body 가 그린다(Task 8)."""
    names = [f'{side} {os.path.basename(p)}' for side, key in (('전', 'before'), ('후', 'after'))
             for p in it['files'][key]] + [f'변경 내용 {p}' for p in it.get('diff') or []]
    return f'<div class="pv-files">{html.escape(" · ".join(names) or "세션 증거 없음")}</div>'


def diff_link_errors(repo, rng, items):
    """리포트 build 와 `proof status --range` 가 함께 쓰는 diff 칸 검사 — 범위의 변경 파일(앵커가
    붙는 경로)을 git 으로 재서 dead_diff_links 에 넘긴다. diff 칸이 없으면 git 을 부르지 않는다."""
    if not any(it.get('diff') for it in items):
        return []
    changed = {p for _, _, p in parse_numstat(repo, rng)} if rng else set()
    return dead_diff_links(items, changed, rng, rename_map(repo, rng) if rng else {})


def dead_diff_links(items, changed, rng, renames):
    """diff 칸 경로 가운데 하단 「변경 내용」에 앵커가 없을 것 → 거절 줄 목록(#1063).

    앵커는 범위 numstat 의 경로(리네임은 새 경로)마다 붙는다 — 그 집합 밖이면 링크가 죽는다."""
    old_to_new = {old: new for new, old in renames.items()}
    out = []
    for it in items:
        for p in it.get('diff') or []:
            if not rng:
                out.append(f'{it["id"]}번: diff 칸 {p} — 범위(--range)가 없어 「변경 내용」 절이 없다')
            elif p not in changed:
                hint = f' — 리네임 전 경로다, 새 경로 {old_to_new[p]} 로 적어라' if p in old_to_new else ''
                out.append(f'{it["id"]}번: diff 칸 {p} 은 이 범위의 변경 파일이 아니다{hint} — '
                           '「변경 내용」에 없는 파일이라 링크가 죽는다')
    return out


def render_board(ev, media=None, ctx=None):
    """요청별 확인 절(spec §4.1 3번) — 칩 설명, 회차 이력, 요청 순서대로 항목."""
    P = _proof()
    legend = ''.join(f'<span><span class="chip {CHIP[s]}">{P.STATE_LABEL[s]}</span> '
                     f'{html.escape(d)}</span>' for s, d in LEGEND)
    meta = [f'독립 확인 회차: {html.escape(ev["history"])}'] if ev.get('history') else []
    if ev.get('record'):
        try:
            m = parse_session_meta(ev['record'])      # 세션 절과 같은 집계(메시지 id 로 중복 거름)
            dur = fmt_duration(m['first_ts'], m['last_ts']) or '시간 모름'
            meta.append(f'확인자 {dur} · 토큰 입력 {m["tokens"]["input"]:,} · 출력 {m["tokens"]["output"]:,}')
        except Exception as ex:
            meta.append(f'확인자 비용을 못 쟀다({html.escape(repr(ex))})')
    out = [f'<h2 id="proof">요청별 확인</h2><div class="pv-legend">{legend}</div>']
    if meta:
        out.append(f'<div class="pv-meta">{" · ".join(meta)}</div>')
    for it in ev['items']:
        place = render_place(it['place'], (ctx or {}).get('console'))
        body = item_body(it, media, ctx) if media is not None else _files_line(it)
        why = f'<div class="pv-why">{html.escape(it["why"])}</div>' if it['why'] else ''
        out.append(f'<div class="pv-item" id="pv-{it["id"]}"><div class="pv-h">'
                   f'<div class="pv-q">{it["id"]}. {html.escape(it["ask"])}'
                   f'<span class="pv-kind">{html.escape(P.KINDS[it["kind"]])} · 어디서 보나: {place}</span></div>'
                   f'<span class="chip {CHIP[it["state"]]}">{P.STATE_LABEL[it["state"]]}</span></div>'
                   f'<div class="pv-b">{body}</div>{why}</div>')
    return ''.join(out)


def render_limits(rows):
    """확인 못 한 것(spec §4.1 4번) — 항상 나오고, 비면 「없음」."""
    items = ''.join(f'<li>{html.escape(r)}</li>' for r in rows)
    return ('<h2 id="limits">확인 못 한 것</h2>'
            + (f'<ul class="pv-rows">{items}</ul>' if rows else '<p class="none">없음</p>'))


def _proof():
    """proof 모듈(같은 디렉터리)을 필요할 때만 싣는다 — 관제소(codeview, gitlog)가 이
    모듈을 import 할 때 proof 까지 끌려가지 않게."""
    import proof
    return proof


def check_base(base, flag='--code-base'):
    """`--code-base`·`--console` 형식 검증. 조용히 빠진 링크는 '기능이 없다'로 읽히므로 즉시 실패한다.

    스킴+호스트[:포트] 만 받는다. 뒤에 경로·쿼리·프래그먼트가 붙으면 그게 그대로
    authority 로 쓰여 **조용히 틀린 URL** 이 되고(리버스 프록시 하위경로가 대표적),
    자격증명이 붙으면 공유·첨부되는 HTML 에 평문으로 박힌다."""
    b = (base or '').strip()
    if not b.startswith(('http://', 'https://')):
        sys.exit(f'{flag} 는 http:// 또는 https:// 로 시작해야 한다: {base!r}')
    u = urllib.parse.urlsplit(b)
    if not u.hostname or u.path.strip('/') or u.query or u.fragment or u.username:
        sys.exit(f'{flag} 는 스킴+호스트[:포트] 만 받는다(경로·쿼리·자격증명 불가): {base!r}')
    return f'{u.scheme}://{u.netloc}'


def check_code_base(base):
    return check_base(base, '--code-base')


def rename_map(repo, rng):
    """{새 경로: 옛 경로}. 리네임된 파일의 본문을 제대로 뽑기 위한 것.

    목록(범위 diff)은 리네임을 *쌍으로* 보는데 본문(경로 필터 diff)은 새 경로만 받으면
    원본을 못 봐서 **신규 파일 전체**로 렌더한다 — 타일 `+1` 에 본문 초록 200줄(실측).
    옛 경로를 함께 pathspec 으로 주면 git 이 `rename from/to` 로 정확히 낸다.
    상태 letter 로 보폭을 정한다 — `R`/`C` 는 세 필드(상태, 옛, 새)로 온다.
    """
    fields = git(repo, 'diff', '--name-status', '-z', diff_range(rng)).split('\0')
    out, i = {}, 0
    while i < len(fields):
        st = fields[i]
        if not st:
            i += 1
            continue
        if st.startswith(('R', 'C')) and i + 2 < len(fields):
            out[fields[i + 2]] = fields[i + 1]
            i += 3
        else:
            i += 2
    return out


def code_url(base, repo, path, line):
    """code-server 에서 그 파일(있으면 그 행)을 여는 URL.

    행 점프는 payload 에 gotoLineMode 가 있어야 먹는다 — 없으면 ':12' 가 파일명
    일부로 붙어 빈 파일이 열린다(2026-08-22 실측). 경로는 절대경로여야 한다.
    """
    base = base.rstrip('/')
    authority = urllib.parse.urlsplit(base).netloc
    target = os.path.join(repo, path.lstrip('/'))
    if line:
        target = f'{target}:{line}:1'
    payload = json.dumps([['gotoLineMode', 'true'],
                          ['openFile', f'vscode-remote://{authority}{target}']])
    return base + '/?' + urllib.parse.urlencode({'folder': repo, 'payload': payload})


# ── 관제소로 넘어가는 다리(--console) ─────────────────────────────────────
# 리포트는 폰에서 읽는 산출물인데 파일 링크만 code-server 로 갔다 — 그 링크는 기기에
# mkcert CA 가 있어야 webview 가 살아 폰에선 빈 화면이다. 읽는 축은 관제소 `/code`·
# `/git`(오브젝트 DB 에서 어떤 sha 든 렌더, 폰 폭)로 가르고, 고치는 축(code-server)은
# 「편집」으로 남긴다. 링크는 **sha 로 박는다** — 워크트리 브랜치는 머지 뒤 지워지고
# 기준 브랜치는 움직인다.
# 이 도구는 관제소 디렉터리 안 `diff-report/` 에 산다(이슈 #1052). 실제 자리의 부모라 저장소 옛 자리
# `tools/diff-report/` 의 파일 심링크로 불려도, 배포 사본에서 불려도 관제소 디렉터리다.
WATCHDOG_DIR = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))


def load_repo_specs():
    """{저장소 키: {path, base, push, deploy, slots}} — 관제소 config.MERGE_REPOS 에서.

    이 도구는 자체 완결이라 평소엔 관제소를 모른다. 이웃 디렉터리의 설정을 **파일로**
    읽는다(`import config` 는 이름이 흔해 다른 모듈을 집을 수 있다). 못 읽으면 None —
    사다리는 줄이고(ladder_for), --console 은 거절한다(build)."""
    import importlib.util
    path = os.path.join(WATCHDOG_DIR, 'config.py')
    if not os.path.isfile(path):
        return None
    s = importlib.util.spec_from_file_location('watchdog_config', path)
    mod = importlib.util.module_from_spec(s)
    try:
        s.loader.exec_module(mod)
        repos = mod.MERGE_REPOS
    except Exception:
        return None
    return {key: {'path': spec['path'], 'base': spec.get('base'), 'push': spec.get('push'),
                  'deploy': spec.get('deploy'), 'slots': bool(spec.get('slots'))}
            for key, spec in repos.items()}


def load_console_registry():
    """{저장소 키: 메인 체크아웃 경로} — `load_repo_specs` 의 경로만. 모양을 바꾸지 마라:
    --console 과 테스트(_build_inproc)가 이 모양으로 갈아 끼운다."""
    specs = load_repo_specs()
    return None if specs is None else {k: v['path'] for k, v in specs.items()}


def _main_repo(repo):
    """워크트리여도 메인 저장소의 realpath — `--git-common-dir` 의 부모다."""
    common = git(repo, 'rev-parse', '--path-format=absolute', '--git-common-dir').strip()
    main_repo = os.path.dirname(common) if os.path.basename(common) == '.git' else common
    return os.path.realpath(main_repo)


def find_repo_key(repo, registry):
    """등록된 저장소면 그 키, 아니면 None — 거절할지는 부르는 쪽이 정한다."""
    main_repo = _main_repo(repo)
    for key, path in registry.items():
        if os.path.realpath(os.path.expanduser(path)) == main_repo:
            return key
    return None


def console_repo_key(repo, registry):
    """`--repo`(워크트리여도 된다)가 등록된 저장소면 그 키 — 아니면 거절.
    조용히 링크를 빼지 않는다 — 빠진 링크는 '기능이 없다'로 읽힌다."""
    key = find_repo_key(repo, registry)
    if key is None:
        raise SystemExit(f'--console: 관제소에 등록되지 않은 저장소다 — {_main_repo(repo)}\n'
                         f'  아는 저장소: {", ".join(registry) or "(없음)"}')
    return key


# ── 단계 사다리(이슈 #731, spec §4.2) ─────────────────────────────────────
# 합격선의 "지금 보이는 단계" 를 칸으로 보인다. 칸은 도구에 박지 않고 관제소
# MERGE_REPOS 에서 끌어낸다. git 으로 되는 칸만 계산하고 나머지는 세션 기재다.
# 원격은 fetch 하지 않는다 — 로컬 ref 만 본다.
def ladder_cells(spec):
    """저장소 spec → [(칸 이름, 종류)]. 종류 commit·merge·push 는 git 계산, session 은 세션 기재."""
    base = spec.get('base') or 'main'
    cells = [('커밋', 'commit'), ('머지 큐', 'session'), (f'{base} 머지', 'merge')]
    if spec.get('deploy'):
        cells.append(('배포', 'session'))
    if spec.get('slots'):
        cells.append(('latest 슬롯 반영', 'session'))
    if (spec.get('push') or {}).get('how') == 'batch':
        cells.append(('origin push', 'push'))
    return cells


def _is_ancestor(repo, a, b):
    """a 가 b 의 조상인가 — True, False, b 를 모르면 None."""
    r = subprocess.run(['git', '-C', repo, 'merge-base', '--is-ancestor', a, b],
                       capture_output=True, text=True)
    return {0: True, 1: False}.get(r.returncode)


def ladder_for(repo, rng, stages=None):
    """사다리 계산. stage 는 git 으로 된 마지막 칸 + '까지' — 세션 기재 칸은 안 센다.
    앞 칸이 안 됐으면 뒤 칸은 조상 관계가 참이어도 된 것으로 치지 않는다."""
    stages = stages if isinstance(stages, dict) else {}
    specs = load_repo_specs()
    key = find_repo_key(repo, {k: v['path'] for k, v in specs.items()}) if specs else None
    spec = specs[key] if key else {}
    base = spec.get('base') or 'main'
    cells = ladder_cells(spec) if key else [('커밋', 'commit')]
    has_commits = bool(git(repo, 'rev-list', '--max-count=1', log_range(rng)).strip())
    end = git(repo, 'rev-parse', '--verify', f'{range_end(rng)}^{{commit}}').strip()
    out, stage, chain = [], None, True
    for name, how in cells:
        if how == 'session':
            text = stages.get(name)
            out.append({'name': name, 'how': how, 'state': 'session' if text else 'blank',
                        'text': text or '기재 없음'})
            continue
        if how == 'commit':
            ok, text = has_commits, (end[:9] if has_commits else '커밋 없음')
        elif how == 'merge':
            ok, text = _is_ancestor(repo, end, base), None
        else:
            ok, text = _is_ancestor(repo, end, f'origin/{base}'), None
        done = bool(ok) and chain
        chain = done
        if done:
            stage = name
        out.append({'name': name, 'how': how, 'text': text,
                    'state': 'done' if done else ('unknown' if ok is None else 'todo')})
    return {'cells': out, 'stage': f'{stage}까지' if stage else '커밋 없음',
            'keys': [n for n, h in cells if h == 'session'],
            'note': None if key else '저장소 설정을 못 읽어 사다리를 줄였다', 'key': key}


def render_ladder(lad, console_base=None):
    """사다리 한 줄(이슈 #1139 마크 1) — 커밋 칸과 **이미 된** 칸만 싣고 「이후 진행은 머지 큐·이슈 로그에서」로 맺는다.

    옛 판은 칸을 전부 그렸는데, 리포트는 머지 큐 등록 **직전**의 스냅숏이라 커밋 뒤 칸(머지 큐·머지·슬롯·push)은
    늘 「기재 없음」·미완으로 굳어 영원히 빈칸이었다. 그래서 된 칸(git 으로 확인됐거나 세션이 적은 칸)만 남긴다 —
    머지 뒤 범위로 만든 리포트라면 머지 칸이 ✓ 로 선다. 머지 큐 링크는 관제소로 가는 리포트(`--console`)에만 단다
    (메일 사본에선 죽은 링크다)."""
    steps = []
    for c in lad['cells']:
        if c['how'] == 'commit':
            mark = ' ✓' if c['state'] == 'done' else ''
            tail = f' {html.escape(c["text"])}' if c.get('text') and c['state'] == 'done' else (
                f' · {html.escape(c["text"])}' if c.get('text') else '')
            steps.append(f'<span class="step{" done" if c["state"] == "done" else ""}">'
                         f'{html.escape(c["name"])}{mark}{tail}</span>')
        elif c['state'] == 'done':
            steps.append(f'<span class="step done">{html.escape(c["name"])} ✓</span>')
        elif c['state'] == 'session':
            steps.append(f'<span class="step sess">{html.escape(c["name"])} · '
                         f'세션 기재: {html.escape(c["text"])}</span>')
    mq = (f'<a href="{html.escape(console_base.rstrip("/"))}/merge">머지 큐</a>' if console_base
          else '머지 큐')
    steps.append(f'<span class="ladder-then">이후 진행은 {mq}·이슈 로그에서</span>')
    sep = '<span class="arrow">·</span>'
    return (f'<div class="ladder">{sep.join(steps)}</div>'
            + (f'<div class="ladder-note">{html.escape(lad["note"])}</div>' if lad.get('note') else ''))


def range_endpoints(repo, rng):
    """(A sha, B sha, merge-base sha). 링크에 브랜치명 대신 박을 값이다.

    diff 는 `A...B`(공통조상 기준)로 눕히므로 파일 하나의 diff 를 관제소에서 다시 볼
    때의 `a` 는 A 가 아니라 **merge-base** 다 — 관제소 `/code …/diff` 는 끝점끼리
    비교라 A 를 주면 리포트와 다른 diff 가 뜬다. 범위 링크(`/git`)는 `...` 를 그대로
    받아 스스로 눕히니 A·B 를 준다."""
    if '..' not in rng:
        raise SystemExit(f'--console 은 A..B 형태 범위에서만 된다: {rng!r}')
    a, _, b = diff_range(rng).partition('...')
    a_sha = git(repo, 'rev-parse', '--verify', f'{a}^{{commit}}').strip()
    b_sha = git(repo, 'rev-parse', '--verify', f'{b}^{{commit}}').strip()
    mb_sha = git(repo, 'merge-base', a_sha, b_sha).strip()
    return a_sha, b_sha, mb_sha


def range_url(base, key, a_sha, b_sha):
    """관제소 범위 뷰 `/git/<key>/<A>...<B>` — diff 는 merge-base, 목록은 `..`(리포트와 같은 렌더)."""
    return f'{base}/git/{urllib.parse.quote(key, safe="")}/{a_sha}...{b_sha}'


def view_url(base, key, sha, path, line):
    """관제소 파일 보기 `/code/<key>/<sha>/blob/<path>#L<n>` — md 는 렌더돼 뜬다.
    경로 구분자는 남기고 나머지만 인코딩한다(관제소 `codeview.url` 과 같은 규칙)."""
    u = f'{base}/code/{urllib.parse.quote(key, safe="")}/{sha}/blob/{urllib.parse.quote(path)}'
    return f'{u}#L{line}' if line else u


def file_diff_url(base, key, sha, path, a_sha):
    """관제소 파일 하나 diff — 총량 상한이 없어 잘린·접힌 파일의 탈출구다."""
    return (f'{base}/code/{urllib.parse.quote(key, safe="")}/{sha}/diff/'
            f'{urllib.parse.quote(path)}?a={a_sha}&b={sha}')


def link_html(url, label):
    return (f'<a class="code-link" href="{html.escape(url, quote=True)}" '
            f'target="_blank" rel="noreferrer">{label}</a>')


def is_deletion(diff_text):
    return re.search(r'^deleted file mode', diff_text, re.M) is not None


def first_hunk_line(diff_text):
    """unified diff 의 첫 hunk 가 새 파일에서 시작하는 행. 없으면 None."""
    m = re.search(r'^@@ -\d+(?:,\d+)? \+(\d+)', diff_text, re.M)
    return int(m.group(1)) if m else None


def code_link_html(base, repo, path, line):
    """code-server 「편집」 링크 조각. --code-base 가 없으면 빈 문자열(자체 완결 유지).

    라벨이 「열기 · N행」에서 「편집」이 된 이유: 읽기는 관제소 링크(--console)가 맡고
    이 링크는 고칠 때만 누르는 축이다 — 읽을 문서면 esq-view, 고칠 파일이면 esq-open
    이라는 세 축 규칙의 리포트 판.

    삭제된 파일도 링크를 받는다. 걸러내려면 범위의 삭제 집합을 따로 조회해야 하는데,
    그 조각이 이 기능 코드의 28% 를 쓰면서 막는 실패는 '눌렀더니 빈 편집기' 한 번이고
    (빨간 줄만 있는 블록을 눌렀다면 삭제인 줄 이미 안다), 정작 그 조각이 만들어 낸
    실패는 전부 침묵이었다 — 체크아웃 상태에 묶여 링크가 통째로 0건이 되는 경로."""
    if not base:
        return ''
    return link_html(code_url(base, repo, path, line), '편집')


def should_fold(path):
    return path.endswith(FOLD_SUFFIXES) or any(h in f'/{path}' for h in FOLD_PATH_HINTS)


def file_diff(repo, rng, path, old=None):
    # ':(literal)' 이 없으면 'a*.txt' 같은 이름이 pathspec 와일드매치로 해석돼
    # **형제 파일까지** 잡는다(실측: a*.txt · ab.txt · ac.txt 가 함께 나왔다) —
    # 한 파일의 diff 블록에 남의 변경이 섞이고 행번호도 첫 파일 기준이 된다.
    # 리네임이면 옛 경로도 줘야 git 이 원본을 보고 'rename from/to' 로 낸다.
    spec = [f':(literal){path}']
    if old and old != path:
        spec.insert(0, f':(literal){old}')
    return git(repo, 'diff', diff_range(rng), '--', *spec)


def _word_marks(old, new):
    """(왼쪽 HTML, 오른쪽 HTML) — 낱말 경계로 쪼개 바뀐 조각만 표시한다.

    맨 앞 부호(`-`/`+`)는 비교에서 빼고 그대로 붙인다. 안 빼면 모든 쌍에서 부호
    자체가 늘 "바뀐 조각"이 돼 줄마다 강조가 하나씩 더 생긴다.
    강조는 **이스케이프한 뒤에** 얹는다 — 이 모듈은 줄을 `html.escape` 로 내보내니
    원문의 `<`·`&` 는 실체참조로 남고 태그는 우리가 넣은 것만 살아야 한다."""
    ow = re.findall(r'\w+|\W', old[1:])
    nw = re.findall(r'\w+|\W', new[1:])
    o, n = [html.escape(old[:1])], [html.escape(new[:1])]
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, ow, nw).get_opcodes():
        os_ = html.escape(''.join(ow[i1:i2]))
        ns_ = html.escape(''.join(nw[j1:j2]))
        if tag == 'equal':
            o.append(os_)
            n.append(ns_)
            continue
        if os_:
            o.append(f'<mark>{os_}</mark>')
        if ns_:
            n.append(f'<mark>{ns_}</mark>')
    return ''.join(o), ''.join(n)


def _run_end(rows, i, cls):
    """`rows[i]` 부터 같은 종류가 이어지는 끝 인덱스."""
    while i < len(rows) and rows[i][0] == cls:
        i += 1
    return i


def _word_pairs(dels, adds):
    """짝이 맞는 덩어리면 [(왼쪽 HTML, 오른쪽 HTML)], 아니면 None.

    **삭제 수와 추가 수가 같을 때만 짝이다.** 한쪽이 없거나(추가만·삭제만) 수가
    다르면 빈 손이 짝이 되고, 그러면 그 줄 전체가 강조돼 "무엇이 바뀌었나" 를
    하나도 못 말한다 — 그런 덩어리는 부르는 쪽이 줄 단위 그대로 둔다."""
    if not dels or len(dels) != len(adds):
        return None
    return [_word_marks(d, a)
            for d, a in itertools.zip_longest(dels, adds, fillvalue='')]


def _escape_rows(rows, words):
    """[(종류, 줄 HTML)] — `words` 면 붙어 있는 삭제/추가 덩어리를 짝지어 낱말만 표시한다."""
    out = [None] * len(rows)
    i = 0
    while i < len(rows):
        if words and rows[i][0] in ('d', 'a'):
            j = _run_end(rows, i, 'd')          # i 가 'a' 면 j == i — 삭제 0개
            k = _run_end(rows, j, 'a')
            for m in range(i, k):               # 먼저 줄 단위로 채운다(짝이 없을 때의 답)
                out[m] = (rows[m][0], html.escape(rows[m][1]))
            pairs = _word_pairs([r[1] for r in rows[i:j]], [r[1] for r in rows[j:k]])
            for m, (left, right) in enumerate(pairs or ()):
                out[i + m] = ('d', left)
                out[j + m] = ('a', right)
            i = k
            continue
        out[i] = (rows[i][0], html.escape(rows[i][1]))
        i += 1
    return out


def _diff_line(cls, h):
    return f'<div class="l {cls}">{h or "&nbsp;"}</div>'


def _side_body(cells):
    """좌우 두 칸 — 삭제는 왼쪽, 추가는 오른쪽, 맥락은 양쪽, 덩어리 머리는 통째 한 줄.

    칸 자체를 `.dl`/`.dr` 로 감싸고 줄은 그 안에 그대로 둔다(`.l` 골격 유지) —
    한 요소에 색과 칸을 겸하게 하면 CSS 가 두 뜻을 한 이름에 매달게 된다."""
    out = []
    i = 0
    while i < len(cells):
        cls, h = cells[i]
        if cls == 'h':
            out.append(_diff_line('h', h))
            i += 1
        elif cls in ('d', 'a'):
            j = _run_end(cells, i, 'd')
            k = _run_end(cells, j, 'a')
            dels, adds = cells[i:j], cells[j:k]
            for m in range(max(len(dels), len(adds))):
                left = _diff_line('d', dels[m][1]) if m < len(dels) else _diff_line('', '')
                right = _diff_line('a', adds[m][1]) if m < len(adds) else _diff_line('', '')
                out.append(f'<div class="drow"><div class="dl">{left}</div>'
                           f'<div class="dr">{right}</div></div>')
            i = k
        else:
            out.append(f'<div class="drow"><div class="dl">{_diff_line("", h)}</div>'
                       f'<div class="dr">{_diff_line("", h)}</div></div>')
            i += 1
    return '\n'.join(out)


def render_diff(diff_text, budget, *, side=False, words=False):
    """unified diff → 색칠된 HTML. budget 을 넘으면 자르고 그 사실을 표시한다.

    `side` 는 좌우 두 칸, `words` 는 짝이 맞는 줄의 바뀐 낱말만 표시한다.
    **둘 다 기본이 꺼져 있어 기존 소비자(gitlog·codeview·이 모듈 자신)의 출력은
    한 바이트도 안 바뀐다** — 그걸 지키는 그물이 `test_render_diff_default_unchanged` 다.

    자르기 판정은 예전 그대로 **줄을 훑는 순서**로 센다(머리 줄은 안 센다) —
    먼저 걸러 놓고 세면 남은 게 머리뿐인 diff 의 `truncated` 가 뒤집힌다."""
    lines = diff_text.splitlines()
    rows, shown, truncated = [], 0, False
    for ln in lines:
        if shown >= budget:
            truncated = True
            break
        if ln.startswith('diff --git') or ln.startswith('index ') \
                or ln.startswith('--- ') or ln.startswith('+++ ') \
                or ln.startswith('new file') or ln.startswith('deleted file') \
                or ln.startswith('old mode') or ln.startswith('new mode'):
            continue
        cls = ''
        if ln.startswith('@@'):
            cls = 'h'
        elif ln.startswith('+'):
            cls = 'a'
        elif ln.startswith('-'):
            cls = 'd'
        rows.append((cls, ln))
        shown += 1
    cells = _escape_rows(rows, words)
    body = _side_body(cells) if side else '\n'.join(_diff_line(c, h) for c, h in cells)
    return body, truncated, shown


def slug(path):
    return re.sub(r'[^A-Za-z0-9_.-]', '-', path)


def fold(tid, head, content, *, cls='f', fid='', open_=False, attrs=''):
    """접이 블록 한 개 — checkbox+label(CSS 전용, 위 CSS 주석이 이유의 SOT).

    `tid` 는 체크박스 id(문서 안 유일), `fid` 는 앵커용 블록 id(없으면 생략),
    `open_` 이 그 블록의 기본 펼침이다. 머리(`head`)는 label 이라 안의 앵커
    (code-link)는 눌러도 접힘을 건드리지 않는다 — 상호작용 요소는 label 의
    활성화 대상에서 빠진다(<summary> 안 앵커와 같은 동작).
    `attrs` 는 체크 칸에 더 실을 속성 글이다(관제소의 펼침 기억, 이슈 #20681) — 리포트는 안 준다."""
    fid_attr = f' id="{fid}"' if fid else ''
    return (f'<div class="{cls}"{fid_attr}>'
            f'<input type="checkbox" class="tgl" id="{tid}"'
            f'{" checked" if open_ else ""}{attrs}>'
            f'<label class="fh" for="{tid}">{head}</label>'
            f'<div class="fc">{content}</div></div>')


CSS = """
:root{color-scheme:light dark;
 --bg:#fff;--fg:#1f2328;--muted:#59636e;--line:#d1d9e0;--card:#f6f8fa;
 --add-bg:#e6ffec;--add-fg:#0a3622;--del-bg:#ffebe9;--del-fg:#5a1e1b;--hunk:#ddf4ff;--accent:#0969da;
 --ok:#1a7f37;--ok-bg:#dafbe1;--warn:#9a6700;--warn-bg:#fff8c5;--bad:#cf222e;--bad-bg:#ffebe9;--none:#59636e;--none-bg:#eaeef2}
@media(prefers-color-scheme:dark){:root{
 --bg:#0d1117;--fg:#e6edf3;--muted:#9198a1;--line:#3d444d;--card:#151b23;
 --add-bg:#12261e;--add-fg:#aff5b4;--del-bg:#25171c;--del-fg:#ffdcd7;--hunk:#121d2f;--accent:#4493f8;
 --ok:#3fb950;--ok-bg:#12261e;--warn:#d29922;--warn-bg:#272115;--bad:#f85149;--bad-bg:#25171c;--none:#9198a1;--none-bg:#212830}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);
 font:14px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI","Noto Sans KR",sans-serif}
.wrap{max-width:1200px;margin:0 auto;padding:22px 18px 60px}
h1{font-size:21px;margin:0 0 4px}
h2{font-size:16px;margin:26px 0 8px;padding-bottom:6px;border-bottom:1px solid var(--line)}
.sub{color:var(--muted);font-size:12.5px;margin:0 0 18px}
/* .sub-note 에 opacity 를 두지 마라(#760 G2-17) — 이미 흐린 .sub(6.2:1) 위에 겹쳐 3.88:1
   (AA 미달)까지 떨어졌다. 괄호만으로 부연인 게 읽힌다. */
.tiles{display:flex;gap:10px;flex-wrap:wrap;margin:0 0 18px}
.tile{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:8px 14px;min-width:96px}
.tile .k{color:var(--muted);font-size:11.5px}
.tile .v{font-size:19px;font-weight:700}
.sess{background:var(--card);border:1px solid var(--line);border-radius:8px;
 padding:8px 14px;margin:0 0 18px;font-size:12.5px;color:var(--muted);overflow-wrap:anywhere}
.sess b{color:var(--fg);font-weight:600}
.sess-head{font-weight:700;color:var(--fg);margin-right:10px}
.summary{background:var(--card);border:1px solid var(--line);border-left:3px solid var(--accent);
 border-radius:8px;padding:12px 15px;margin:0 0 18px}
.summary :first-child{margin-top:0}.summary :last-child{margin-bottom:0}
.card{background:var(--card);border:1px solid var(--line);border-left:3px solid var(--accent);
 border-radius:8px;padding:14px 16px;margin:0 0 14px}
.verdict{font-size:15.5px;font-weight:700;line-height:1.45}
.card.said{border-left-color:var(--warn)}
.card.said ul{list-style:none;margin:0;padding:0}
.card.said li{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:0 16px;align-items:center;padding:8px 0;border-top:1px solid var(--line)}
.card.said li:last-child{padding-bottom:0}
.card.said li p{margin:0;color:var(--muted);font-size:13px;overflow-wrap:anywhere}
.card.said li>a{display:inline-flex;align-items:center;min-height:44px;white-space:nowrap}
@media (max-width:640px){.card.said li{grid-template-columns:minmax(0,1fr)}}
.blk{margin-top:11px;padding-top:10px;border-top:1px solid var(--line)}
.blk-h{font-size:11.5px;font-weight:700;color:var(--muted);letter-spacing:.04em;margin:0 0 6px}
.row{display:flex;gap:10px;font-size:13.5px;padding:3px 0}
.row-l{color:var(--muted);flex:0 0 auto;min-width:88px}
.row-v{flex:1;min-width:0;overflow-wrap:anywhere}
.row-v code.cmd{display:block;background:var(--bg);border:1px solid var(--line);border-radius:6px;
 padding:5px 8px;font:12px/1.5 ui-monospace,SFMono-Regular,Menlo,monospace;
 overflow-x:auto;white-space:pre}
.none{color:var(--muted);font-size:13.5px}
.f.sum{margin-bottom:18px}
.f.sum .summary{border:0;background:transparent;border-radius:0;margin:0;padding:12px 15px}
table{border-collapse:collapse;width:100%;font-size:13px}
th,td{border:1px solid var(--line);padding:5px 9px;text-align:left}
th{background:var(--card)}
td.num{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.add{color:#1a7f37}.del{color:#cf222e}
a{color:var(--accent)}
/* 접이는 <details> 가 아니라 checkbox+label 이다(이슈 189번 1항). 콘솔의
   리포트 열람 경로는 CSP 가 스크립트를 막아(console.py REPORT_CSP) '모두
   접기/펼치기'를 JS 로 못 만든다 — 전역 상태(radio)가 형제 결합자(~)로 모든
   .f 블록에 닿으려면 접힘 자체가 CSS 로 제어돼야 한다(<details> 의 닫힘은
   CSS 로 못 연다). */
.f{border:1px solid var(--line);border-radius:8px;margin:0 0 8px;overflow:hidden;background:var(--bg)}
.f>.fh{cursor:pointer;padding:8px 12px;background:var(--card);font-size:13px;
 display:flex;gap:10px;align-items:center}
.f>.fh::before{content:"▸";color:var(--muted)}
.tgl,.xg{position:absolute;width:1px;height:1px;margin:0;opacity:0;pointer-events:none}
.tgl:focus-visible+.fh{outline:2px solid var(--accent);outline-offset:-2px}
.f>.fc{display:none}
.f>.tgl:checked~.fh::before{content:"▾"}
.f>.tgl:checked~.fc{display:block}
/* 전역 3태(기본/모두 펼침/모두 접힘) — radio 라 상호 배타가 공짜다(체크박스
   둘이면 둘 다 켜진 모순 상태가 생긴다). 입력은 .wrap 직계 첫머리에 서고
   .f 도 전부 .wrap 직계라 ~ 가 닿는다. */
#xopen:checked~.f>.fc{display:block}
#xopen:checked~.f>.fh::before{content:"▾"}
#xclose:checked~.f>.fc{display:none}
#xclose:checked~.f>.fh::before{content:"▸"}
/* 앵커 점프(변경 파일 표 → diff)는 접혀 있어도 편다 — !important 인 이유:
   전역 접힘(#xclose, id 선택자)이 특이도로 이겨 '눌렀는데 빈 화면'이 된다. */
.f:target>.fc{display:block!important}
.f:target>.fh::before{content:"▾"}
.allbar{display:flex;gap:8px;margin:0 0 14px}
.allbar label{cursor:pointer;border:1px solid var(--line);border-radius:6px;
 padding:3px 10px;font-size:12px;color:var(--muted)}
.allbar label:hover{color:var(--accent);border-color:var(--accent)}
/* 모두 펼치기 라디오는 1px 로 .allbar 바로 앞에 있다(#780 리뷰 — .wrap 첫머리였을 땐
   포커스가 맨 위로 튀는데 링은 .allbar 라벨에 그려져 화면 밖이었다) — 포커스한
   라디오의 짝 라벨에 링을 그린다(#780 3f). 리포트에는 스크립트가 없다(CSP) — Space 와
   라디오 묶음의 화살표(브라우저 기본)만 쓴다. */
#xdef:focus-visible~.allbar label[for=xdef],#xopen:focus-visible~.allbar label[for=xopen],
#xclose:focus-visible~.allbar label[for=xclose]{outline:2px solid var(--accent);outline-offset:2px}
p.back{margin:0 0 6px;font-size:13px}
.path{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;flex:1;min-width:0;
 overflow-wrap:anywhere}
.stat{color:var(--muted);white-space:nowrap;font-variant-numeric:tabular-nums}
.code{font:12px/1.45 ui-monospace,SFMono-Regular,Menlo,monospace;overflow-x:auto;padding:6px 0}
.l{padding:0 12px;white-space:pre}
.l.a{background:var(--add-bg);color:var(--add-fg)}
.l.d{background:var(--del-bg);color:var(--del-fg)}
.l.h{background:var(--hunk);color:var(--muted)}
.note{color:var(--muted);font-size:12.5px;padding:6px 12px}
.c-sub{font-weight:600}
.c-body{color:var(--muted);font-size:12.5px;white-space:pre-wrap;margin-top:3px}
a.code-link{color:var(--muted);text-decoration:none;border:1px solid var(--line);
 border-radius:4px;padding:1px 7px;font-size:11px;white-space:nowrap;flex:none}
a.code-link:hover{color:var(--accent);border-color:var(--accent)}
.note ul.rest{margin:6px 0 0;padding-left:18px}.note ul.rest li{margin:2px 0}
.note ul.rest a.code-link{margin-left:6px}
.f.g>.fh .path{font-family:inherit}
.f.g table{border-width:0;margin:0}
.live{background:var(--card);border:1px solid var(--line);border-left:3px solid #1a7f37;
 border-radius:8px;padding:12px 15px;margin:0 0 18px}
.live-head{font-weight:700;font-size:13px;margin:0 0 6px}
.live-row{font-size:13px;padding:2px 0;overflow-wrap:anywhere}
.live-label{color:var(--muted);margin-right:8px}
.live-note{color:var(--muted);font-size:12px;margin-top:6px}
.live-kept{font-size:11px;margin-left:6px;padding:1px 6px;border-radius:9px;border:1px solid var(--line);color:var(--muted)}
/* 캡처 갤러리 — 스크립트 없이 popover 라이트박스. CSP(REPORT_CSP)가 스크립트를
   막고 img-src 는 data: 만 열어, 이미지는 base64 로 박히고 확대는 popover 로 연다
   (ESC·바깥 클릭 light dismiss 가 표준 동작이라 JS 가 필요 없다). */
.gal{background:var(--card);border:1px solid var(--line);border-radius:8px;
 padding:12px 15px;margin:0 0 18px}
.gal-head{font-weight:700;font-size:13px;margin:0 0 8px}
.gal-n{color:var(--muted);font-weight:400;margin-left:6px}
.gal-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(180px,1fr));gap:10px}
.gal-it{display:block;padding:0;margin:0;border:1px solid var(--line);border-radius:6px;
 overflow:hidden;background:var(--bg);color:var(--fg);font:inherit;text-align:left;
 cursor:pointer;width:100%}
.gal-it:hover{border-color:var(--accent)}
.gal-it.pair{grid-column:span 2}
/* 상세(--summary) 안에서 특정 장을 여는 버튼 — 앵커는 popover 를 못 연다 */
button.imgref{background:none;border:0;padding:0;margin:0;font:inherit;color:var(--accent);
 text-decoration:underline;cursor:pointer}
.gal-th{display:flex;gap:2px}
.gal-th img{display:block;width:100%;min-width:0;flex:1;aspect-ratio:4/3;object-fit:cover;object-position:top}
.gal-cap{display:block;padding:5px 8px;font-size:12px;color:var(--muted);
 white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
/* display:none 을 여기서도 박는 이유: 숨김을 UA 의 [popover] 규칙에만 맡기면 popover
   미지원 브라우저(Firefox ESR 115·Safari 16·메일 내장 뷰어)에서 .lb 가 전부 fixed 블록으로
   페이지를 덮어 제목조차 못 누른다(2차 리뷰 실측). 지원 브라우저는 아래 :popover-open 이 이긴다. */
.lb{display:none;border:0;padding:44px;margin:0;inset:0;position:fixed;width:auto;height:auto;
 max-width:none;max-height:none;background:transparent;color:#e7e9ee}
.lb:popover-open{display:flex;align-items:center;justify-content:center}
.lb::backdrop{background:rgba(0,0,0,.88)}
.lb-bg{position:absolute;inset:0;background:transparent;border:0;padding:0;margin:0;cursor:zoom-out}
.lb-body{display:block;position:relative;z-index:1;background:transparent;border:0;padding:0;margin:0;
 cursor:zoom-out;max-width:100%;max-height:100%;font:inherit;color:inherit}
.lb-body>img{display:block;max-width:100%;max-height:calc(100vh - 88px);object-fit:contain;
 box-shadow:0 0 0 1px rgba(255,255,255,.15)}
.lb-pair{display:flex;gap:10px;max-width:100%;max-height:calc(100vh - 88px)}
.lb-pair figure{margin:0;min-width:0;flex:1;display:flex;flex-direction:column}
.lb-pair figcaption{font-size:12.5px;color:#c9ced8;padding:0 0 4px;text-align:center}
.lb-pair img{display:block;max-width:100%;max-height:calc(100vh - 110px);object-fit:contain;
 box-shadow:0 0 0 1px rgba(255,255,255,.15)}
.lb-cap{position:absolute;z-index:1;left:0;right:0;bottom:0;padding:8px 14px;color:#e7e9ee;
 font-size:12.5px;text-align:center;background:rgba(0,0,0,.55);overflow-wrap:anywhere}
.lb-close,.lb-nav{position:absolute;z-index:1;color:#fff;background:transparent;border:0;cursor:pointer;user-select:none;
 font-size:34px;line-height:1;padding:8px 14px;opacity:.75}
.lb-close:hover,.lb-nav:hover{opacity:1}
.lb-close{top:6px;right:10px}
.lb-nav{top:50%;transform:translateY(-50%);font-size:44px}
.lb-prev{left:6px}.lb-next{right:6px}
@media(max-width:600px){.lb{padding:36px 6px}.gal-grid{grid-template-columns:repeat(2,1fr)}
 .lb-pair{flex-direction:column}.lb-pair img{max-height:calc(50vh - 60px)}}
/* 카드의 공통 한 줄·사다리(이슈 #731, 시안 report-proof-mock 의 모양) */
.sumline{margin-top:6px;font-size:13px;color:var(--muted);overflow-wrap:anywhere}
.ladder{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin-top:10px}
.step{font-size:12.5px;border:1px solid var(--line);border-radius:999px;padding:3px 10px;
 color:var(--muted);overflow-wrap:anywhere}
.step.done{color:var(--ok);border-color:var(--ok);background:var(--ok-bg)}
.step.sess{border-style:dashed;color:var(--fg)}
.arrow{color:var(--muted);font-size:12px}
.ladder-note{font-size:12.5px;color:var(--muted);margin-top:6px}
.ladder-then{font-size:12.5px;color:var(--muted)}
.pv-legacy{margin-top:8px;font-size:12.5px;color:var(--muted)}
.pv-nocheck{margin:0 0 8px;font-size:13px;font-weight:700;color:var(--warn)}
/* 요청별 확인과 확인 못 한 것(이슈 #731) — 칩 색은 시안(report-proof-mock) 그대로 */
.chip{display:inline-block;font-size:12px;font-weight:700;border-radius:999px;padding:2px 9px;
 white-space:nowrap;vertical-align:middle}
.c-ok{color:var(--ok);background:var(--ok-bg)}.c-warn{color:var(--warn);background:var(--warn-bg)}
.c-bad{color:var(--bad);background:var(--bad-bg)}.c-none{color:var(--none);background:var(--none-bg)}
/* 숫자 그림(#1004 spec §3.5) — 칸은 칩 색을 currentColor 로 물려받는다(칩 클래스가 color 를 준다). */
.pv-cells{display:inline-flex;gap:3px;vertical-align:-2px;margin:0 2px;background:none}
.pv-cells .cell{display:inline-block;width:11px;height:11px;border-radius:2px;border:1.5px solid currentColor;background:none}
.pv-cells .cell.on{background:currentColor}
.dstat{display:inline-flex;gap:2px;vertical-align:1px}
.dstat .ds{display:inline-block;width:12px;height:12px;border-radius:2px}
.dstat .add{background:var(--ok)}.dstat .del{background:var(--bad)}.dstat .zero{background:var(--none-bg);border:1px solid var(--line)}
.pv-legend{font-size:12px;color:var(--muted);margin:0 0 8px;display:flex;flex-wrap:wrap;gap:6px 14px}
.pv-meta{font-size:12.5px;color:var(--muted);margin:0 0 12px;overflow-wrap:anywhere}
.pv-item{border:1px solid var(--line);border-radius:10px;margin:0 0 16px;overflow:hidden}
.pv-h{display:flex;gap:10px;align-items:flex-start;justify-content:space-between;padding:10px 14px;
 background:var(--card);border-bottom:1px solid var(--line)}
.pv-q{font-weight:700;line-height:1.4;min-width:0;overflow-wrap:anywhere}
.pv-kind{display:block;margin-top:2px;font-size:12px;font-weight:400;color:var(--muted)}
.pv-kind code.cmd{display:inline;padding:0 4px}
.pv-b{padding:12px 14px}
.pv-why{padding:0 14px 12px;font-size:13px;color:var(--muted);overflow-wrap:anywhere}
.pv-files{font-size:12.5px;color:var(--muted);overflow-wrap:anywhere}
.pv-rows{margin:0;padding-left:18px}.pv-rows li{margin:3px 0;overflow-wrap:anywhere}
@media(max-width:640px){.pv-h{flex-direction:column;gap:6px}}
/* 증거판 본문(이슈 #731) — 전후 짝 칸 자체가 popover 다. 닫힌 상태의 display·position 을
   덮어 제자리에 보이게 하고, 캡처를 누르면 칸이 통째로 뷰포트를 덮는다(스크립트 없음).
   닫힌 칸의 캡처는 늘리거나 자르지 않고 통째로 줄인다 — object-fit:cover 로 위만 자르면 바뀐 행이
   칸 밖으로 밀려 전후가 똑같아 보인다(시안 1차 실측). 펼친 칸은 원래 크기다(아래 #2251). */
.pv-pair{display:grid;grid-template-columns:1fr 1fr;gap:12px}
.pv-pair[popover]:not(:popover-open){position:static;inset:auto;margin:0;border:0;padding:0;
 width:auto;height:auto;overflow:visible;background:none;color:inherit}
.pv-pair:popover-open{position:fixed;inset:0;width:100vw;height:100vh;margin:0;padding:44px 16px 16px;
 border:0;background:#000;color:#e7e9ee;overflow:auto;box-sizing:border-box}
/* 펼친 칸은 원래 크기(#2251) — 맞춤은 닫힌 칸 몫이다. 화면 높이에 맞추면 세로로 긴 캡처(가이드 한 절)가
   원본의 36% 로 그려져 글자가 안 읽혔다. 칸보다 넓으면 칸 안에서 가로로, 길면 펼친 칸이 세로로 스크롤한다.
   safe center 라 넘칠 때 왼쪽이 잘려 못 닿는 일이 없다. 폰은 폭에 맞추고 높이는 묶지 않는다.
   행은 내용 높이(max-content)다 — 칸이 overflow-x 로 스크롤 상자가 되면 행이 화면 높이에 묶여 칸 혼자
   세로로 스크롤했고, 그때 옆 칸 위 휠은 펼친 칸이 아니라 뒤 리포트를 움직였다(독립 확인 실측). */
.pv-pair:popover-open{grid-auto-rows:max-content}
.pv-pair:popover-open .pv-side{overflow-x:auto}
.pv-pair:popover-open .pv-shot{overflow:visible;justify-content:safe center;cursor:zoom-out}
.pv-pair:popover-open .pv-shot img{max-width:none;max-height:none}
@media(max-width:640px){.pv-pair:popover-open .pv-shot img{max-width:100%}}
/* 펼친 전후 짝(#760 F4-d) — 바탕은 불투명이다: 88% 였을 때 뒤 리포트 글이 캡션 사이로
   비쳐 읽혔다. 좁은 폭에선 한 칸으로 쌓는다: 두 칸 그대로면 폰 390 에서 캡처가 171×120
   으로 확대 전 썸네일과 다를 바 없었다. */
@media(max-width:640px){.pv-pair:popover-open{grid-template-columns:1fr}}
.pv-pair:not(:popover-open) .pv-close{display:none}
.pv-close{position:fixed;top:8px;right:12px;z-index:1;font-size:14px;padding:4px 10px;border-radius:6px;
 border:1px solid #888;background:#222;color:#fff;cursor:pointer}
.pv-cpair{grid-template-columns:1fr;margin-top:8px}
.pv-side{min-width:0}
.pv-side-h{font-size:12.5px;font-weight:700;margin-bottom:4px}
.pv-t{display:inline-block;min-width:22px;text-align:center;border-radius:4px;padding:0 5px;margin-right:4px}
.pv-tb{background:var(--del-bg);color:var(--del-fg)}.pv-ta{background:var(--add-bg);color:var(--add-fg)}
.pv-stamp{font-size:11.5px;color:var(--muted);margin-top:4px;line-height:1.4;overflow-wrap:anywhere}
.pv-warn{color:var(--warn)}
.pv-shot{display:flex;justify-content:center;width:100%;padding:0;margin:0 0 6px;border:1px solid var(--line);
 border-radius:6px;background:var(--card);cursor:zoom-in;overflow:hidden}
.pv-shot img{display:block;width:auto;max-width:100%;height:auto;max-height:640px}
.pv-cmd{font-size:12.5px;margin:0 0 6px;overflow-wrap:anywhere}
.pv-cmd code{background:var(--card);border:1px solid var(--line);border-radius:5px;padding:1px 6px}
pre.pv-out{margin:0 0 6px;background:var(--bg);border:1px solid var(--line);border-radius:6px;padding:8px 10px;
 font:12px/1.5 ui-monospace,SFMono-Regular,Menlo,monospace;white-space:pre-wrap;overflow-wrap:anywhere;
 max-height:420px;overflow:auto}
pre.pv-out .ln{display:block;min-height:1.5em}
pre.pv-out .d{background:var(--del-bg);color:var(--del-fg)}
pre.pv-out .a{background:var(--add-bg);color:var(--add-fg)}
.pv-none{font-size:13px;color:var(--muted);padding:8px 0}
.pv-sum{font-size:15px;font-weight:700;line-height:1.4;margin:0 0 6px;overflow-wrap:anywhere}
.pv-same,.pv-more{font-size:12.5px;color:var(--muted);margin:0 0 6px}
.pv-fold{margin:0 0 6px;font-size:12.5px}
.pv-fold>summary{cursor:pointer;color:var(--muted);padding:2px 0}
.pv-fold[open]>summary{margin-bottom:4px}
.pv-diff{margin:8px 0 0;font-size:12.5px;color:var(--muted);overflow-wrap:anywhere}
.pv-diff code{background:var(--card);border:1px solid var(--line);border-radius:5px;padding:1px 6px}
.pv-check{margin-top:12px;border-top:1px dashed var(--line);padding-top:10px}
.pv-check-h{font-size:12.5px;font-weight:700;margin-bottom:3px;display:flex;gap:8px;align-items:center;
 flex-wrap:wrap}
.pv-check p{margin:2px 0;font-size:13px;overflow-wrap:anywhere}
@media(max-width:640px){.pv-pair.pv-text{grid-template-columns:1fr}}
"""


def build(args):
    repo = os.path.abspath(args.repo)
    fig = None
    if args.figure:
        try:
            fig_text = Path(args.figure).read_text(encoding='utf-8')
        except OSError as ex:
            raise SystemExit(f'--figure 파일을 못 읽었다: {args.figure} ({ex.strerror})')
        fig = {'html': fig_text, 'viewboxes': check_figure(fig_text)}
    if args.code_base is not None:
        args.code_base = check_code_base(args.code_base)
    console = None
    if args.console is not None:
        base = check_base(args.console, '--console')
        registry = load_console_registry()
        if registry is None:
            raise SystemExit('--console: 관제소 설정(tools/watchdog/config.py)을 못 읽었다 — '
                             '관제소 코드가 없는 머신이면 이 플래그를 빼라')
        key = console_repo_key(repo, registry)
        a_sha, b_sha, mb_sha = range_endpoints(repo, args.range)
        console = {'base': base, 'key': key, 'a': a_sha, 'b': b_sha, 'mb': mb_sha}
    global _CONSOLE_ORIGIN
    # diff 없는 리포트(`--range` 없음)는 `--console` 을 못 준다 — 그때 관제소 주소는 이슈 주소에서 온다(#20826)
    m = re.match(r'(https?://[^/?#]+)/issues/\d+/?$', args.issue_url or '')
    place_base = console['base'] if console else m.group(1) if m else None
    _CONSOLE_ORIGIN = place_base or ''
    # 처리 자리 풀기(이슈 #2154) — 카드와 dr-next 가 같은 글을 쓰게 한 번만 푼다
    next_pairs = resolve_next(parse_pairs(args.next, '--next'), args.code_base,
                              console['base'] if console else None,
                              gmail_account() if any('gmail:' in s for s in args.next) else None)
    if args.issue_url and not args.issue_url.startswith(('http://', 'https://')):
        # 조용히 틀린 링크는 '기능이 없다'로 읽힌다(check_code_base 와 같은 태도)
        raise SystemExit(f'--issue-url 은 http(s) URL 이어야 한다: {args.issue_url!r}')
    rng = args.range
    stats = parse_numstat(repo, rng) if rng else []
    commits = parse_commits(repo, rng) if rng else []
    merges = merge_commits(repo, rng) if rng else []
    total_add = sum(a for a, _, _ in stats)
    total_del = sum(d for _, d, _ in stats)

    P = _proof() if (args.verdict or args.proof) else None
    lad = ev = None
    pdir = os.path.abspath(os.path.expanduser(args.proof)) if args.proof else None
    try:
        if rng and args.verdict:
            lad = ladder_for(repo, rng, P.load_items(pdir).get('stages') if pdir else None)
        if pdir:
            keys = lad['keys'] if (lad and lad['note'] is None) else None
            ev = P.assess(pdir, os.environ.get('CLAUDE_CODE_SESSION_ID'), keys, P.repo_widths(repo))
    except P.ProofError as ex:
        raise SystemExit('--proof 거절 — 리포트를 만들지 않았다:\n'
                         + '\n'.join(f'  - {e}' for e in ex.errors))
    if ev is not None:
        warn_summary_words(ev['items'])
        dead = diff_link_errors(repo, rng, ev['items'])
        if dead:
            raise SystemExit('--proof 거절 — 리포트를 만들지 않았다:\n'
                             + '\n'.join(f'  - {e}' for e in dead))

    summary_html = ''
    if args.summary:
        if not os.path.isfile(args.summary):
            raise SystemExit(f'--summary 파일이 없다: {args.summary}')
        summary_html = open(args.summary, encoding='utf-8').read()

    # 세션 절 — 리포트를 만든 세션의 실측 메타. 명시(--session-id)가 없으면
    # CLAUDE_CODE_SESSION_ID(발사 세션이면 항상 있다)로 자동 감지한다.
    # 명시 지정이 안 찾아지면 하드 실패(부탁받은 증적이 조용히 빠지면 안 된다),
    # 자동 감지 실패는 경고 후 생략(리포트 자체를 막을 이유는 아니다).
    sess_html = ''
    if not args.no_session:
        spec = args.session_id or os.environ.get('CLAUDE_CODE_SESSION_ID', '')
        if spec:
            if spec.endswith('.jsonl') or os.sep in spec:
                path = spec if os.path.isfile(spec) else None
            else:
                path = find_session_jsonl(spec)
            if path:
                # best-effort 는 미발견만이 아니다 — 파일이 있어도 내용이 변칙이면
                # (usage 값이 문자열, naive/aware timestamp 혼합 — 독립 리뷰 재현 2건)
                # 여기서 죽는데, 이 파서는 기본 켜짐(자동 감지)이라 미래 harness 형식
                # 변경 하나가 모든 세션의 리포트 빌드를 막는다. 자동 경로는 경고 후
                # 생략, 명시 경로는 traceback 아닌 정돈된 거절로.
                try:
                    sess_html = render_session(parse_session_meta(path))
                except Exception as ex:
                    if args.session_id:
                        raise SystemExit(
                            f'--session-id 세션 기록 파싱 실패: {path}: {ex!r}')
                    print(f'경고: 세션 기록 파싱 실패로 세션 절을 뺐다: {path}: {ex!r}',
                          file=sys.stderr)
            elif args.session_id:
                raise SystemExit(f'--session-id 세션 기록(JSONL)을 못 찾았다: {spec!r}')
            else:
                print(f'경고: 세션 기록을 못 찾아 세션 절을 뺐다: {spec}', file=sys.stderr)

    # generator 마커는 업로드 게이트(watchdog bin/issue-report)의 판정 근거다 —
    # 이게 없는 HTML 은 손글씨 조각으로 보고 거절한다(이슈 #238: 08-27 밤부터
    # 세션들이 도구를 건너뛰고 1~5KB 조각을 올려 리포트 품질이 무너졌다).
    # 문자열을 바꾸면 게이트 쪽 상수도 함께 바꿔라.
    parts = [f'<!doctype html><html lang="ko"><head><meta charset="utf-8">',
             f'<meta name="generator" content="diff-report">',
             f'<meta name="viewport" content="width=device-width,initial-scale=1">',
             f'<title>{html.escape(args.title)}</title><style>{CSS}</style></head><body><div class="wrap">']
    # 판정 한 문장을 meta 로도 박는다(이슈 #703) — 관제소 issue_report.py 가
    # 목록 컬럼으로 뽑아 올리는 자리. quote=True 를 빼지 마라 — 판정 문장에
    # 따옴표가 들어오면 속성이 깨져 HTML 전체가 망가진다.
    if args.verdict:
        parts.append(
            '<meta name="dr-verdict" content="%s">' % html.escape(args.verdict, quote=True))
        # 「당신이 할 일」(--next)도 데이터로 박는다(이슈 #1478) — 관제소 issue_report.extract_next 가
        # 「내 할 일」(/todos) 항목으로 올린다. 값은 [라벨, 할 일] 쌍의 JSON 목록이다. 카드가 판정과 함께만
        # 그려지므로 meta 도 판정이 있을 때만 낸다. 문자열을 바꾸면 issue_report.NEXT_RE 도 함께 고쳐라.
        if ev and ev.get('asked'):          # 상자의 리포트만 — 관제소가 확인받은 항목표와 댄다(`boxreport`)
            parts.append('<meta name="dr-ask" content="%s">' % html.escape(ev['asked'], quote=True))
        if args.next:
            parts.append('<meta name="dr-next" content="%s">' % html.escape(
                json.dumps([list(p) for p in next_pairs], ensure_ascii=False),
                quote=True))
    if args.issue_url:
        # 리포트에서 온 곳(관제소 이슈)으로 돌아가는 길 — 첨부·직링크로 연
        # 사람이 맥락(이슈 본문·로그)으로 갈 유일한 손잡이다.
        parts.append(f'<p class="back"><a href="{html.escape(args.issue_url, quote=True)}">'
                     '← 관제소 이슈</a></p>')
    parts.append(f'<h1>{html.escape(args.title)}</h1>')
    if rng:
        eff = diff_range(rng)
        note = '' if eff == rng else f' <span class="sub-note">(diff 는 공통조상 기준 <code>{html.escape(eff)}</code>)</span>'
        if console:
            # 리포트와 같은 렌더(merge-base diff)를 관제소가 라이브로 낸다 — 파일 기준
            # 이력·blame 으로 이어지는 입구다.
            rurl = range_url(console['base'], console['key'], console['a'], console['b'])
            note += (f' · <a href="{html.escape(rurl, quote=True)}" target="_blank" '
                     f'rel="noreferrer">관제소에서 범위 diff</a>')
        parts.append(f'<p class="sub">범위 <code>{html.escape(rng)}</code>{note}'
                     f'{" · " + html.escape(args.subtitle) if args.subtitle else ""}</p>')
    else:
        parts.append(f'<p class="sub">코드 변경 없음'
                     f'{" · " + html.escape(args.subtitle) if args.subtitle else ""}</p>')

    # 순서가 계약이다 — 판정 카드가 통계·커밋·diff 보다 앞에 온다. 리포트를 여는
    # 사람이 먼저 알아야 하는 것은 변경 규모가 아니라 '끝났나 / 내가 뭘 하나'다.
    # 그림(--figure)은 카드 바로 뒤다 — 카드 안이면 「당신이 할 일」이 첫 화면 밖으로 밀린다(#1004 spec §3.1).
    summary = None
    board_n, board_bytes, per = 0, 0, None
    media, board_at = {}, None
    # 시킨 말과 다르게 한 것(이슈 #20836) — 판정 카드 바로 아래, 카드가 없으면 그 자리다. `--issue-url` 이 없으면 묻지도 않는다
    said_at = said_urls(args.issue_url)
    said_rows = fetch_said(said_at[0], read_watchdog_token()) if said_at else []
    said_html = render_said(said_rows, said_at[1]) if said_at else ''
    if not args.verdict:
        parts.append(said_html)
    if args.verdict:
        verdict = check_verdict(args.verdict)
        stage = lad['stage'] if lad else '코드 변경 없음'
        nexts, verifies = next_pairs, parse_pairs(args.verify, '--verify')
        check_next_register_asks(nexts)
        heads = [('--title', args.title), ('--subtitle', args.subtitle),
                 *(('--next', f'{l}={v}') for l, v in nexts),
                 *(('--verify', s) for s in args.verify), *(('--live', s) for s in args.live),
                 *(('--image', s.partition('=')[0]) for s in args.image),
                 *(('--compare', s.partition('=')[0]) for s in args.compare)]
        ladder_html = render_ladder(lad, console['base'] if console else None) if lad else ''
        if ev is None:
            check_verdict_words(verdict, others=heads)
            parts.append(render_card(verdict, nexts, verifies, line=P.tail_line(stage),
                                     ladder=ladder_html, legacy=True))
            parts.append(said_html)
            if fig:
                parts.append(render_figure(fig['html'], fig['viewboxes']))
            summary = P.summary_line(verdict, stage)
        else:
            check_verdict_words(verdict, ev['counts'], heads)
            todo = [f'{i["id"]}번을 봐 주세요 — {i["why"]}' for i in ev['items']
                    if i['state'] == 'conflict']
            parts.append(render_card(verdict, nexts, verifies,
                                     line=P.tail_line(stage, ev['counts']), ladder=ladder_html,
                                     nocheck=not ev['checked'], todo_auto=todo, show_verify=False,
                                     cells=render_cells(ev['items'], ev['counts'])))
            parts.append(said_html)
            if fig:
                parts.append(render_figure(fig['html'], fig['viewboxes']))
            media, board_n, board_bytes, per = encode_board(ev)
            board_at = len(parts)          # 최종 8MB 를 넘기면 옛 규칙으로 다시 그릴 자리(#2251)
            parts.append(render_board(ev, media, {'repo': repo, 'rng': rng, 'console': place_base}))
            parts.append(render_limits(ev['rows']))
            summary = P.summary_line(verdict, stage, ev['counts'])

    if fig and not args.verdict:
        parts.append(render_figure(fig['html'], fig['viewboxes']))
    if ev is not None and not fig:
        # 경고만 — 배치·야간 호출을 깨지 않는다(결정 1004.1 의 2). 그릴 메커니즘이 없는 판은
        # 그리지 않는 것이 맞다(FIGURE.md 「빼는 경우」).
        print('경고: 그림이 없다(--figure) — 첫 화면에 그림 한 장을 둘 판이면 '
              'tools/diff-report/FIGURE.md 를 따라 그려 넣어라', file=sys.stderr)

    live = parse_live(args.live)
    check_live_loop(live)
    if live:
        rows = ''.join(render_live_row(label, url) for label, url in live)
        # 경고는 떠 있는 자리(슬롯·임시 서버)에만 맞는 말이다. 묶음은 리포트와 함께
        # 보관되니(이슈 #1216) 묶음만 있으면 그 말 대신 보관본이라고 적는다.
        if all(url.startswith(BUNDLE_SCHEME) for _l, url in live):
            note = '시안은 이 리포트와 함께 관제소에 보관한 사본입니다 — 잡이 지워져도 열립니다.'
        else:
            note = '링크는 열람 시점 상태입니다 — 떠 있던 슬롯은 언제든 내려갈 수 있습니다.'
        parts.append('<div class="live"><div class="live-head">라이브 확인</div>'
                     f'{rows}<div class="live-note">{note}</div></div>')

    # 캡처는 확인방법의 연장이라 라이브 다음·타일 앞에 선다(렌더 순서 계약).
    # 순서: 명시(--image) → 범위 자동 수집 → 비교 쌍. 상한은 셋을 합쳐 센다.
    img_srcs = parse_images(args.image)
    if args.images_from_range:
        img_srcs += range_images(repo, rng)
    images = encode_images(img_srcs, parse_compare(args.compare), used=(board_n, board_bytes), board=per)
    if images:
        parts.append(render_gallery(images))

    # 결정 흐름은 캡처와 통계 사이다(렌더 순서 계약, spec §3.5). 판정·라이브·캡처는
    # '지금 하라는 행동'이고 이건 '왜 이렇게 됐나'라 행동 유도 뒤·세부 앞에 온다.
    dg_url = decision_graph_url(args.decision_graph, args.issue_url)
    if dg_url and said_rows:        # 위 절에 실은 결정은 흐름에서 뺀다(이슈 #20836) — 두 번 안 적는다
        dg_url += ('&' if '?' in dg_url else '?') + 'said=out'
    dg = fetch_decision_graph(dg_url, read_watchdog_token())
    if dg:
        # 조각의 escape 는 관제소가 책임진다(spec §3.6) — 여기서 다시 escape 하면
        # 그림이 문자열로 보인다. 클래스는 전부 dg- 접두라 리포트 CSS 와 안 부딪힌다.
        parts.append(f'<style>{dg["css"]}</style>{dg["html"]}')

    if rng:
        parts.append('<div class="tiles">'
                     f'<div class="tile"><div class="k">파일</div><div class="v">{len(stats)}</div></div>'
                     f'<div class="tile"><div class="k">추가</div><div class="v add">+{total_add}</div></div>'
                     f'<div class="tile"><div class="k">삭제</div><div class="v del">-{total_del}</div></div>'
                     f'<div class="tile"><div class="k">비율</div><div class="v">{render_dstat(total_add, total_del)}</div></div>'
                     f'<div class="tile"><div class="k">커밋</div><div class="v">{len(commits)}</div></div>'
                     '</div>')
    if sess_html:
        parts.append(sess_html)

    # 전역 접이 radio — **.allbar 바로 앞**(#780 리뷰: 예전 .wrap 첫머리는 포커스가
    # 맨 위로 튀는데 링은 .allbar 라벨에 그려져 화면 밖이었다). 그래도 **모든 .f
    # 보다는 앞**이어야 형제 결합자(~)가 전부 닿는다(CSS 주석이 SOT) — build() 안의
    # fold() 호출은 전부 이 아래(여기보다 뒤)에서만 일어난다(대조 완료: 갤러리·판정
    # 카드 등 이 위에서 렌더되는 절은 fold() 를 안 쓴다, .f 클래스의 유일한 생산자는
    # fold() 뿐이다).
    parts.append('<input type="radio" name="xall" id="xdef" class="xg" checked>'
                 '<input type="radio" name="xall" id="xopen" class="xg">'
                 '<input type="radio" name="xall" id="xclose" class="xg">')
    # 모두 접기/펼치기 — 기본(각 블록의 checked 상태)으로 돌아올 길도 준다.
    parts.append('<div class="allbar"><label for="xopen">모두 펼치기</label>'
                 '<label for="xclose">모두 접기</label>'
                 '<label for="xdef">기본</label></div>')

    if ev is not None and args.verify:
        rows_html = render_rows(parse_pairs(args.verify, '--verify'), '--verify')
        parts.append(fold('x-reverify', '<span class="path">다시 재 보려면</span>',
                          f'<div class="summary">{rows_html}</div>', cls='f sum'))

    # 상세는 옛 호출이면 **펼쳐서** 싣는다(이슈 189번 1항 — 열자마자 읽을 산문이다).
    # 벽글이 첫 화면을 먹는 문제는 '모두 접기'가 받는다. --proof 리포트는 접는다 —
    # 첫 화면은 증거판 몫이다(spec §4.1).
    if summary_html:
        parts.append(fold('x-sum', '<span class="path">상세</span>',
                          f'<div class="summary">{summary_html}</div>',
                          cls='f sum', open_=ev is None))

    if rng:
        # 커밋 표와 변경 파일 목록은 조각을 chunk 에 모은다 — 옛 호출은 지금 그대로 붙이고,
        # --proof 리포트는 닫힌 접이 하나로 감싼다(그때 h2 는 접이 머리가 대신한다).
        if commits or merges:
            h2 = '<h2>커밋</h2>' if ev is None else ''
            chunk = [f'{h2}<table><thead><tr><th style="width:82px">SHA</th><th>내용</th>'
                     '<th style="width:92px">날짜</th></tr></thead><tbody>']
            for c in commits:
                body = f'<div class="c-body">{html.escape(c["body"])}</div>' if (c['body'] and args.commit_body) else ''
                chunk.append(f'<tr><td><code>{c["sha"]}</code></td>'
                             f'<td><div class="c-sub">{html.escape(c["subject"])}</div>{body}</td>'
                             f'<td>{c["date"]}</td></tr>')
            for m in merges:
                chunk.append(f'<tr><td><code>{m["sha"]}</code></td>'
                             f'<td><div class="c-sub">{html.escape(m["subject"])}</div></td><td>—</td></tr>')
            chunk.append('</tbody></table>')
            if ev is None:
                parts.extend(chunk)
            else:
                parts.append(fold('x-commits', f'<span class="path">커밋 {len(commits) + len(merges)}</span>',
                                  ''.join(chunk)))

        known = {p for _, _, p in stats}

        def file_rows(rows):
            out = []
            for a, d, p in rows:
                # 범위 diff 에 없는 파일(한 커밋에서 바꾸고 다음 커밋에서 되돌린 것)은
                # 아래 '변경 내용'에 본문이 없다 — 앵커를 걸면 죽은 링크가 된다.
                name = (f'<a href="#f-{slug(p)}"><code>{html.escape(p)}</code></a>'
                        if p in known else f'<code>{html.escape(p)}</code>')
                out.append(f'<tr><td>{name}</td>'
                           f'<td class="num add">+{a}</td><td class="num del">-{d}</td></tr>')
            return ''.join(out)

        thead = ('<table><thead><tr><th>경로</th><th style="width:70px">추가</th>'
                 '<th style="width:70px">삭제</th></tr></thead><tbody>')
        chunk = []
        if len(commits) >= 2:
            # 커밋별 그룹 — 목록만 커밋 단위로 묶는다. diff 본문은 아래 '변경 내용'에
            # 범위 전체 기준 파일당 1회만 실린다(분량 유지). 여기 +/- 는 그 커밋 분량.
            chunk.append('<p class="sub">목록은 커밋별(최신 먼저), +/- 는 해당 커밋 분량 — '
                         'diff 본문은 아래에 파일당 1회.</p>')
            seen = set()
            for c in commits:
                files = commit_numstat(repo, c['sha'])
                if not files:
                    continue
                seen.update(p for _, _, p in files)
                ca = sum(a for a, _, _ in files)
                cd = sum(d for _, d, _ in files)
                chunk.append(fold(
                    f'x-g-{c["sha"]}',
                    f'<span class="path"><code>{c["sha"]}</code> '
                    f'{html.escape(c["subject"])}</span>'
                    f'<span class="stat">파일 {len(files)}</span>'
                    f'<span class="stat add">+{ca}</span>'
                    f'<span class="stat del">-{cd}</span>',
                    f'{thead}{file_rows(files)}</tbody></table>',
                    cls='f g', open_=True))
            leftover = group_leftover(stats, seen)
            if leftover:
                chunk.append(fold(
                    'x-g-rest',
                    '<span class="path">머지·기타 — 위 커밋 어디에도 안 잡힌 변경</span>'
                    f'<span class="stat">파일 {len(leftover)}</span>',
                    f'{thead}{file_rows(leftover)}</tbody></table>',
                    cls='f g', open_=True))
        else:
            chunk.append(thead
                         + file_rows(sorted(stats, key=lambda r: -(r[0] + r[1])))
                         + '</tbody></table>')
        if ev is None:
            parts.append('<h2>변경 파일</h2>')
            parts.extend(chunk)
        else:
            parts.append(fold('x-files', f'<span class="path">변경 파일 {len(stats)}</span>',
                              ''.join(chunk)))

        parts.append('<h2>변경 내용</h2>')
        budget_left = MAX_TOTAL_LINES
        code_base = args.code_base
        renames = rename_map(repo, rng)

        def console_links(path, line, *, missing=False, deleted=False):
            """관제소 링크 조각 — 「보기」는 늘, 「이 파일 diff」는 인라인 diff 를 다 못 실은
            파일에만(접힘·잘림·총량 초과). 삭제된 파일의 보기는 B 에 없으니 지우기 전
            (merge-base) blob 으로 건다 — B 로 걸면 404 다."""
            if not console:
                return ''
            base, key, b = console['base'], console['key'], console['b']
            if deleted:
                out = link_html(view_url(base, key, console['mb'], path, None), '보기 · 삭제 전')
            else:
                out = link_html(view_url(base, key, b, path, line),
                                f'보기 · {line}행' if line else '보기')
            if missing:
                out += link_html(file_diff_url(base, key, b, path, console['mb']), '이 파일 diff')
            return out

        def make_head(path, add, dele, line, *, missing=False, deleted=False):
            # 링크는 diff 바로 위에 둔다 — 바뀐 것을 보다가 '주변이 궁금한' 자리가 여기다.
            old = renames.get(path)
            shown = f'{html.escape(old)} → {html.escape(path)}' if old else html.escape(path)
            return (f'<span class="path">{shown}</span>'
                    f'{console_links(path, line, missing=missing, deleted=deleted)}'
                    f'{code_link_html(code_base, repo, path, line)}'
                    f'<span class="stat add">+{add}</span>'
                    f'<span class="stat del">-{dele}</span>')

        def overflow_links(paths):
            """총량 상한 뒤로 밀린 파일들 — 이름만 남기던 자리에 관제소 파일별 링크를 준다."""
            if not console or not paths:
                return ''
            items = ''.join(f'<li>{html.escape(q)} {console_links(q, None, missing=True)}</li>'
                            for q in paths)
            return f' 관제소에서 파일별로:<ul class="rest">{items}</ul>'

        # diff 블록은 **전부 접힘이 기본**이다(이슈 189번 1항) — 파일 수십 개의
        # 초록·빨강이 첫 화면을 먹으면 정작 볼 파일을 못 찾는다. 크기 조건부
        # 펼침(≤400줄)은 그 요구로 걷었다: 열 파일은 표에서 눌러(:target) 편다.
        # 체크박스 id 는 **순번으로 유일하게** 만든다(독립 리뷰 Minor) — slug 는
        # 충돌한다('a/b/x.py' 와 'a-b/x.py' 가 같은 slug). id 가 겹치면 label 이
        # 첫 checkbox 에만 붙어 두 번째 블록 머리가 첫 블록을 토글한다. 앵커
        # id(f-…)는 종전 계약 그대로 둔다 — 겹쳐도 표에서 첫 블록으로 갈 뿐,
        # 접이 오배선처럼 조용히 엉키지는 않는다.
        linked = {q for it in (ev['items'] if ev else []) for q in it.get('diff') or []}
        for i, (a, d, p) in enumerate(stats):
            folded = should_fold(p)
            if folded:
                # 생성물은 diff 를 안 싣는다 — 그래서 더더욱 '열기'가 필요하다(행은 모른다)
                head = make_head(p, a, d, None, missing=True)
                parts.append(fold(
                    f'x-{i}-{slug(p)}', head,
                    '<div class="note">생성물·바이너리로 판단해 diff 를 싣지 않았습니다.</div>',
                    fid=f'f-{slug(p)}'))
                continue
            raw = file_diff(repo, rng, p, renames.get(p))
            if len(raw.encode('utf-8', 'replace')) > MAX_FILE_DIFF_BYTES:
                head = make_head(p, a, d, None, missing=True)
                parts.append(fold(
                    f'x-{i}-{slug(p)}', head,
                    f'<div class="note">diff 가 {MAX_FILE_DIFF_BYTES // 1024}KB 를 넘어 커서 diff 를 싣지 않았습니다'
                    ' — 한 줄에 자료가 박힌 파일일 수 있습니다. 전체는 저장소에서 확인하십시오.</div>',
                    fid=f'f-{slug(p)}'))
                continue
            rendered, truncated, used = render_diff(raw, min(MAX_FILE_LINES, budget_left))
            budget_left -= used
            head = make_head(p, a, d, first_hunk_line(raw), missing=truncated,
                             deleted=is_deletion(raw))
            note = ''
            if truncated:
                note = '<div class="note">길어서 잘랐습니다 — 전체는 저장소에서 확인하십시오.</div>'
            parts.append(fold(f'x-{i}-{slug(p)}', head,
                              f'<div class="code">{AS_WRITTEN[0]}{rendered}{AS_WRITTEN[1]}</div>{note}',
                              fid=f'f-{slug(p)}'))
            if budget_left <= 0:
                parts.append('<div class="note">리포트 분량 상한에 도달해 이후 파일의 diff 는 생략했습니다.'
                             f'{overflow_links([q for _, _, q in stats[i + 1:]])}</div>')
                # 요청 항목의 diff 칸이 가리키는 파일은 앵커를 남긴다 — 링크가 죽지 않게(#1063)
                for j, (qa, qd, q) in enumerate(stats[i + 1:], i + 1):
                    if q in linked:
                        parts.append(fold(f'x-{j}-{slug(q)}', make_head(q, qa, qd, None, missing=True),
                                          '<div class="note">리포트 분량 상한으로 diff 를 싣지 않았습니다 — '
                                          '저장소에서 확인하십시오.</div>', fid=f'f-{slug(q)}'))
                break

    parts.append('</div></body></html>')
    out = os.path.abspath(args.out)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, 'w', encoding='utf-8') as f:
        f.write('\n'.join(parts))
    size = os.path.getsize(out)
    if size > MAX_REPORT_BYTES and board_at is not None and board_fallback(
            media, f'리포트 {size // 1024}KB > 상한 {MAX_REPORT_BYTES // 1024}KB'):
        # 원본 크기 캡처가 넘긴 것이면 옛 규칙으로 다시 그린다 — 지금 통과하던 리포트를 새로 거절하지 않게
        parts[board_at] = render_board(ev, media, {'repo': repo, 'rng': rng, 'console': place_base})
        with open(out, 'w', encoding='utf-8') as f:
            f.write('\n'.join(parts))
        size = os.path.getsize(out)
    if size > MAX_REPORT_BYTES:
        os.remove(out)   # 반쯤 쓸 만한 산출물을 남기면 '됐다'로 읽힌다
        n_gal = sum(len(it['imgs']) for it in images)
        counts = _cap_counts(per, n_gal) if per else ''              # 옛 호출 글은 그대로
        raise SystemExit(
            f'리포트가 {size // 1024}KB 로 상한 {MAX_REPORT_BYTES // 1024}KB(관제소 업로드 '
            f'상한)를 넘는다 — 캡처 {board_n + n_gal}장{f"({counts})" if counts else ""}을 줄이거나 '
            '범위를 좁혀라.')
    size_kb = size // 1024
    n_img = board_n + sum(len(it['imgs']) for it in images)
    img_note = f' · 캡처 {n_img}장' if n_img else ''
    if rng:
        print(f"{out}\n파일 {len(stats)} · +{total_add}/-{total_del} · 커밋 {len(commits)}{img_note} · {size_kb}KB")
    else:
        print(f"{out}\n코드 변경 없음{img_note} · {size_kb}KB")
    if summary:
        print(summary)


def build_parser():
    ap = argparse.ArgumentParser(description='git 변경을 자체 완결 HTML 리포트로 렌더')
    ap.add_argument('--repo', default='.', help='저장소 경로(기본 현재 디렉터리)')
    ap.add_argument('--range', help='커밋 범위 (예: main..my-branch — 기준 브랜치..작업 브랜치). --proof 가 있을 때만 생략할 수 있다(diff 없는 작업)')
    ap.add_argument('--out', required=True, help='산출 HTML 경로')
    ap.add_argument('--title', default='변경 리포트')
    ap.add_argument('--subtitle', default='')
    ap.add_argument('--summary', help='상세 절에 넣을 요약 HTML 파일(옛 호출은 펼침, --proof 는 접힘)')
    ap.add_argument('--summary-open', action='store_true',
                    help='(효력 없음 — 펼침·접힘은 --proof 유무가 정한다. '
                         '옛 호출 호환으로만 받는다)')
    ap.add_argument('--issue-url', metavar='URL',
                    help='이 작업의 관제소 이슈 URL. 주면 최상단에 '
                         "'← 관제소 이슈' 복귀 링크가 붙는다")
    ap.add_argument('--verdict', metavar='한 문장',
                    help=f'상단 판정({VERDICT_MAX}자 이내). --verify 와 짝이다')
    ap.add_argument('--next', action='append', default=[], metavar='라벨=행동',
                    help='사용자가 할 일(반복). 안 주면 「없음」으로 박힌다 — '
                         '세션이 이미 한 일은 여기 적지 않는다. 줄마다 처리 자리가 있어야 한다: 글 안 웹 주소·#번호나 '
                         '끝의 「=> 주소」(웹 주소·/경로·#번호·file:<절대경로>·gmail:<검색어>·없음:<이유>)')
    ap.add_argument('--verify', action='append', default=[], metavar='라벨=방법',
                    help="확인방법(반복). '$ 명령' 은 복붙 블록, URL 은 링크가 "
                         "된다. 확인이 불가하면 그 사유를 값으로 적는다")
    ap.add_argument('--code-base', metavar='URL',
                    help='code-server 주소(예: http://192.0.2.1:8443). 주면 각 파일 헤더에 '
                         "'코드에서 열기' 링크가 붙는다. 기본은 꺼짐 — 첨부로 보내는 리포트에 "
                         '사내 링크가 박히면 받는 쪽에서 죽은 링크가 된다.')
    ap.add_argument('--console', metavar='URL',
                    help='관제소 주소(예: https://192.0.2.1:8097). 주면 머리에 「관제소에서 범위 '
                         'diff」(/git), 파일 헤더마다 「보기 · N행」(/code blob — 폰에서 열린다), '
                         'diff 를 다 못 실은 파일엔 「이 파일 diff」(/code diff) 링크가 붙는다. '
                         '끝점은 sha 로 박고 저장소 키는 관제소 설정에서 자동 해석한다(등록 밖이면 '
                         '거절). 기본은 꺼짐 — 첨부본엔 주지 마라(--code-base 와 같은 이유)')
    ap.add_argument('--commit-body', action='store_true', help='커밋 본문까지 표에 싣는다')
    ap.add_argument('--live', action='append', default=[], metavar='라벨=URL',
                    help="상단 '라이브 확인' 절에 넣을 링크(반복 가능) — 살아있는 "
                         "슬롯·관제소 링크를 실을 때 쓴다. 'bundle:<경로>' 는 issue-report "
                         "--assets 로 함께 올린 시안 묶음 안 파일이다(관제소가 보관해 잡이 "
                         "지워져도 열린다)")
    ap.add_argument('--image', action='append', default=[], metavar='라벨=경로',
                    help=f'캡처 갤러리에 실을 이미지 또는 디렉터리(반복, {MAX_IMAGES}장·인코딩 합계 '
                         f'{MAX_IMAGE_BYTES // 1024 // 1024}MB 상한 — 넘으면 거절). '
                         '긴 변 1600px 로 줄여 base64 로 박고, 누르면 CSS 라이트박스로 '
                         '커진다(스크립트 없음). 없는 파일·이미지 아닌 파일은 거절')
    ap.add_argument('--images-from-range', action='store_true',
                    help='범위 diff 에서 추가·수정된 이미지 파일을 갤러리에 자동으로 싣는다'
                         '(삭제분 제외, 범위 끝 커밋에서 읽는다). 옵트인 — 아이콘 같은 '
                         'UI 자산이 섞일 수 있다. 상한은 --image 와 합쳐 센다')
    ap.add_argument('--compare', action='append', default=[], metavar='라벨=전|후',
                    help='before/after 비교 쌍(반복). 갤러리에서 2열 항목으로, 라이트박스에서 '
                         '두 장 나란히 열린다. 장수 상한에 2장으로 세고, 단독 장 뒤에 붙는다. '
                         "경로에 '|' 가 들면 못 쓴다")
    ap.add_argument('--decision-graph', metavar='URL|auto',
                    help='결정 흐름 조각을 받을 주소. auto 면 --issue-url 에서 '
                         '유도한다. 관제소가 안 뜨거나 그릴 게 없으면 절을 '
                         '안 그리고 리포트는 그대로 난다')
    ap.add_argument('--figure', metavar='FILE',
                    help='판정 카드 바로 아래에 실을 그림 조각(HTML, <figure> 하나 — 그 안에 '
                         'role="img"·aria-label·viewBox 를 단 <svg> 와 주장 한 문장 <figcaption>). '
                         '넣을 때 검사해서 걸리면 거절한다(스크립트·외부 참조·style·고정 색·fig- '
                         '밖 이름·150KB·글자 14 미만). 규칙은 tools/diff-report/FIGURE.md')
    ap.add_argument('--session-id', metavar='ID|JSONL',
                    help='세션 절(모델·구동시간·토큰·턴·도구·compact)에 실을 세션 — '
                         'uuid 또는 JSONL 경로. 생략하면 CLAUDE_CODE_SESSION_ID 로 '
                         '자동 감지한다(발사 세션은 늘 잡힌다). 명시 지정이 안 '
                         '찾아지면 거절, 자동 감지 실패는 경고 후 생략')
    ap.add_argument('--proof', metavar='DIR',
                    help='증거 자리(요청 항목표·세션 증거·독립 확인 회차, 이슈 #731). 주면 카드 아래 '
                         '요청별 확인과 확인 못 한 것이 붙고, 「확인됨」은 독립 확인까지 증거를 '
                         '남긴 요청에만 그려진다. --verdict 필수, --verify 는 선택(접힘). '
                         '`proof dir` 이 찍은 경로를 글자 그대로 준다 — 빈 값은 거절한다')
    ap.add_argument('--no-session', action='store_true',
                    help='세션 절을 뺀다')
    return ap


def main():
    ap = build_parser()
    args = ap.parse_args()
    # 빈 --proof 는 옛 호출로 조용히 돌아가지 않는다(C2 리뷰 I2). `P=$(proof dir …)` 로 잡은
    # 값은 다음 Bash 호출에 안 남아(도구가 호출 사이에 셸 변수를 잇지 않는다) `--proof "$P"`
    # 가 `--proof ""` 가 되는데, 그냥 두면 증거판 없는 리포트가 exit 0 으로 나거나 엉뚱한
    # 인자(--verify, --range)를 탓하며 거절한다. 다른 점검보다 먼저 본다.
    if args.proof is not None and not args.proof.strip():
        ap.error('--proof 가 비었다 — 셸 변수(예: "$P")가 도구 호출 사이에 사라진 것일 수 있다. '
                 '`proof dir --issue <이슈번호>` 가 찍은 경로를 글자 그대로 넣어라.')
    # 단일 ref 는 두 목록이 서로 다른 것을 센다 — `git diff HEAD` 는 아직 커밋도
    # 안 한 작업본을, `git log HEAD` 는 태초부터의 전부를 센다(실측: 커밋 3 +
    # 미커밋 1건 저장소에서 '파일 1 · 커밋 3'). 큰 저장소에서는 작업본 diff 때문에
    # 몇 분씩 걸리기도 한다. 문서화된 세 형식은 전부 범위이므로 입구에서 막는다.
    if not args.range and not args.proof:
        ap.error('--range 가 필요하다(커밋 범위). diff 없는 작업은 --proof 로 항목표만 준다.')
    if args.range and '..' not in args.range:
        ap.error(f'--range 는 커밋 범위여야 한다(예: main..my-branch). '
                 f'{args.range!r} 같은 단일 ref 는 파일 목록이 작업본을, '
                 f'커밋 목록이 전체 이력을 세어 둘이 서로 다른 것을 가리킨다.')
    if not args.range and (args.console or args.images_from_range):
        ap.error('--console 과 --images-from-range 는 --range 가 있어야 한다.')
    if args.proof and not args.verdict:
        ap.error('--proof 에는 --verdict 가 필요하다 — 판정 한 문장.')
    # 반쪽 카드를 막는다 — 판정만 있고 확인방법이 없으면 '진짜 됐는지'를 못 보고,
    # 확인방법만 있고 판정이 없으면 무엇을 확인하는 건지 모른다. --proof 가 있으면
    # 증거판이 확인방법을 대신하므로 --verify 는 선택이다(spec §6.1).
    if args.verdict and not args.verify and not args.proof:
        ap.error('--verdict 에는 --verify 가 최소 1건 필요하다 — 확인이 불가하면 '
                 '`--verify "확인 불가=<사유>"` 로 사유를 적어라(공란 통과 금지).')
    if args.verify and not args.verdict:
        ap.error('--verify 에는 --verdict 가 필요하다.')
    build(args)


if __name__ == '__main__':
    main()
