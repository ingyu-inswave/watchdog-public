"""diff_report 그물 — `python3 -m pytest tools/watchdog/diff-report/` 로 돈다.

시각 검증(스크린샷)이 주 검증이지만, 앵커 무결성·그룹 귀속 같은 구조 계약은
눈으로 매번 못 잡는다 — 여기서 기계로 잡는다.
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import diff_report as dr  # noqa: E402

# 판정 한 문장 round-trip 검증(이슈 #703) 용 — 이 브랜치의 관제소 issue_report 를
# 재도록 관제소 디렉터리를 앞에 꽂는다(위 diff_report 와 같은 이유: 배포본이
# 아니라 이 워크트리 사본을 재야 시그니처 변경이 거짓 GREEN 없이 잡힌다).
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # 관제소 디렉터리(이 도구의 부모)
import issue_report  # noqa: E402
import proof as P  # noqa: E402


def test_parse_live_label_url():
    assert dr.parse_live(['슬롯 2=http://h:8182/esq/?a=b']) == \
        [('슬롯 2', 'http://h:8182/esq/?a=b')]


def test_parse_live_url_keeps_query_equals():
    # URL 쿼리의 '=' 는 분리자가 아니다 — 첫 '=' 만 분리자다.
    [(label, url)] = dr.parse_live(['라벨=http://h/p?x=1&y=2'])
    assert url == 'http://h/p?x=1&y=2'


def test_parse_live_malformed_fails_loudly():
    # 조용히 빠진 링크는 '살아있는 게 없다'로 읽힌다 — 형식 오류는 즉시 실패.
    for bad in ['no-separator', '=http://h/', '라벨=', '  =  ']:
        with pytest.raises(SystemExit):
            dr.parse_live([bad])


def test_group_leftover_finds_unattributed():
    stats = [(1, 0, 'a.txt'), (2, 0, 'b.txt')]
    assert dr.group_leftover(stats, {'a.txt'}) == [(2, 0, 'b.txt')]


@pytest.fixture()
def mini_repo(tmp_path):
    """커밋 3개짜리 저장소 — 그룹핑이 실제로 보이는 최소 형태."""
    repo = tmp_path / 'r'
    repo.mkdir()

    def g(*args):
        subprocess.run(['git', '-C', str(repo), *args], check=True,
                       capture_output=True, text=True,
                       env={'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t',
                            'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t',
                            'HOME': str(tmp_path), 'PATH': '/usr/bin:/bin'})

    g('init', '-q', '-b', 'main')
    (repo / 'base.txt').write_text('base\n')
    g('add', '.'); g('commit', '-qm', 'c0 base')
    # tmp.txt 는 c1 에서 만들고 c2 에서 지운다 — 범위(c0..c2) 기준 net-zero 라
    # '변경 내용'에 본문이 없다. 죽은 앵커 가드가 실제로 밟히는 경로.
    (repo / 'one.txt').write_text('1\n')
    (repo / 'tmp.txt').write_text('t\n')
    g('add', '.'); g('commit', '-qm', 'c1 one')
    (repo / 'two.txt').write_text('2\n')
    (repo / 'one.txt').write_text('1\n1b\n')
    g('rm', '-q', 'tmp.txt')
    g('add', '.'); g('commit', '-qm', 'c2 two')
    return repo


def _env(extra=None):
    """테스트가 도는 셸이 Claude 세션이면 CLAUDE_CODE_SESSION_ID 가 있어 세션 절이
    자동으로 붙는다(비결정) — 걷어내고, 세션 절 테스트만 extra 로 도로 넣는다."""
    env = {k: v for k, v in os.environ.items() if k != 'CLAUDE_CODE_SESSION_ID'}
    if extra:
        env.update(extra)
    return env


def _build(repo, out, extra=(), env_extra=None):
    r = subprocess.run(
        [sys.executable, str(Path(__file__).parent / 'diff_report.py'),
         '--repo', str(repo), '--range', 'HEAD~2..HEAD',
         '--out', str(out), '--title', 't', *extra],
        check=True, capture_output=True, text=True, env=_env(env_extra))
    _build.last = r
    return out.read_text()


def test_generator_marker_present(mini_repo, tmp_path):
    """generator 마커는 watchdog bin/issue-report 업로드 게이트의 판정 근거다
    (이슈 #238) — 빠지면 도구 산출물이 손글씨 조각으로 오판돼 거절된다."""
    html_text = _build(mini_repo, tmp_path / 'r.html')
    assert '<meta name="generator" content="diff-report">' in html_text


def test_verdict_meta_round_trips_through_issue_report(mini_repo, tmp_path):
    """`--verdict` 는 관제소 issue_report.extract_verdict 가 그대로 뽑아내야
    한다(이슈 #703) — 목록 컬럼에 잘린 문장이 뜨면 사람이 리포트를 열어
    확인해야 해서 이 컬럼을 만든 이유가 없어진다.

    세션이 쓰는 판정은 `"A" 를 "B" 로 바꿨다`처럼 파일명·값을 따옴표로 묶어
    인용하는 일이 흔하다. html.escape(quote=True) 가 " · & · < · > 를 한
    호출에서 같이 이스케이프하므로 넷을 한 문장에 모아 한 번에 확인한다 —
    quote=True 를 빼면 첫 " 에서 content 속성이 조기 종료돼 뒷부분이 통째로
    잘린다(실측: task-5-report.md mutation G, 이 테스트로 재현·회귀 방지)."""
    verdict = '"<A>" 를 "B & C" 로 바꿨다'
    h = _build(mini_repo, tmp_path / 'r.html',
               extra=['--verdict', verdict, '--verify', '테스트=$ pytest -q'])
    assert issue_report.extract_verdict(h.encode('utf-8')) == verdict


def test_next_meta_round_trips_through_issue_report(mini_repo, tmp_path):
    """`--next` 쌍은 dr-next meta 로도 박혀 관제소 issue_report.extract_next 가 그대로 뽑는다(이슈 #1478) —
    「내 할 일」 화면의 항목이 이 값이다. 따옴표·꺾쇠·& 와 URL 쿼리의 `=` 가 한 줄에 섞여도 살아야 한다."""
    h = _build(mini_repo, tmp_path / 'r.html',
               extra=['--verdict', '끝났다', '--verify', '테스트=$ pytest -q',
                      '--next', '초안="메일" 보내기 & <확인> => 없음:사람 손', '--next', '반영=https://h/x?a=1&b=2'])
    assert issue_report.extract_next(h.encode('utf-8')) == [
        ('초안', '"메일" 보내기 & <확인> · 주소 없음(사람 손)'), ('반영', 'https://h/x?a=1&b=2')]


def test_no_next_meta_without_next(mini_repo, tmp_path):
    h = _build(mini_repo, tmp_path / 'r.html', extra=['--verdict', '끝났다', '--verify', '테스트=$ pytest -q'])
    assert 'dr-next' not in h and issue_report.extract_next(h.encode('utf-8')) == []


def test_multi_commit_range_groups_by_commit(mini_repo, tmp_path):
    html_text = _build(mini_repo, tmp_path / 'r.html')
    groups = re.findall(r'div class="f g"', html_text)
    assert len(groups) == 2, '커밋 2개 범위면 그룹 2개'
    # 같은 파일(one.txt)이 두 커밋에 나와도 diff 본문(id)은 1회다.
    assert html_text.count('id="f-one.txt"') == 1
    assert html_text.count('href="#f-one.txt"') == 2


def test_anchor_integrity_no_dead_links(mini_repo, tmp_path):
    html_text = _build(mini_repo, tmp_path / 'r.html')
    hrefs = set(re.findall(r'href="#(f-[^"]+)"', html_text))
    ids = set(re.findall(r'id="(f-[^"]+)"', html_text))
    assert hrefs <= ids, f'죽은 앵커: {hrefs - ids}'


def test_net_zero_file_listed_without_anchor(mini_repo, tmp_path):
    """커밋에선 바뀌었지만 범위 net-zero 인 파일(c1 생성→c2 삭제)은 diff 본문이
    없다 — 목록엔 남되 앵커를 걸면 죽은 링크가 된다(리뷰 Important 1)."""
    html_text = _build(mini_repo, tmp_path / 'r.html')
    assert html_text.count('<code>tmp.txt</code>') == 2, 'c1·c2 그룹 양쪽에 행이 있어야 한다'
    assert 'href="#f-tmp.txt"' not in html_text
    assert 'id="f-tmp.txt"' not in html_text


def test_single_commit_range_stays_flat(mini_repo, tmp_path):
    html_text = _build(mini_repo, tmp_path / 'r1.html')
    assert 'div class="f g"' in html_text
    out2 = tmp_path / 'r2.html'
    subprocess.run(
        [sys.executable, str(Path(__file__).parent / 'diff_report.py'),
         '--repo', str(mini_repo), '--range', 'HEAD~1..HEAD',
         '--out', str(out2), '--title', 't'],
        check=True, capture_output=True, text=True)
    assert 'div class="f g"' not in out2.read_text(), '커밋 1개면 평면 목록 유지'


def test_live_links_render_and_escape(mini_repo, tmp_path):
    html_text = _build(mini_repo, tmp_path / 'r.html',
                       extra=['--live', '슬롯 <2>=http://h:8182/esq/'])
    assert '라이브 확인' in html_text
    assert '슬롯 &lt;2&gt;' in html_text, '라벨은 escape 되어야 한다'
    assert 'href="http://h:8182/esq/"' in html_text


def test_no_live_flag_no_section(mini_repo, tmp_path):
    assert '라이브 확인' not in _build(mini_repo, tmp_path / 'r.html')


# ── 상단 판정 카드(판정 · 당신이 할 일 · 확인방법) ───────────────────────────
# 리포트를 열고 30초 안에 "끝났나 / 내가 뭘 하나 / 진짜 됐는지 어떻게 보나"에
# 답하게 하는 것이 이 카드의 계약이다. 길이·필수 여부를 문구가 아니라 도구가
# 지킨다 — 옛 스킬은 "판정 한 줄"이라 적어 두고도 실제 산출물은 벽글이었다.

def test_parse_pairs_first_equals_is_separator():
    assert dr.parse_pairs(['라벨=값=더'], '--next') == [('라벨', '값=더')]


def test_parse_pairs_malformed_fails_loudly():
    for bad in ['no-separator', '=값', '라벨=', '  =  ']:
        with pytest.raises(SystemExit):
            dr.parse_pairs([bad], '--next')


def test_verdict_limit_is_200_chars():
    assert dr.VERDICT_MAX == 200
    dr.check_verdict('가' * 200)          # 상한 정확히면 통과
    with pytest.raises(SystemExit):
        dr.check_verdict('가' * 201)      # 한 글자만 넘어도 거절


def _build_fail(repo, out, extra):
    """도구가 거절해야 하는 호출 — 종료코드와 메시지를 돌려준다."""
    return subprocess.run(
        [sys.executable, str(Path(__file__).parent / 'diff_report.py'),
         '--repo', str(repo), '--range', 'HEAD~2..HEAD',
         '--out', str(out), '--title', 't', *extra],
        capture_output=True, text=True, env=_env())


def test_long_verdict_rejected_at_cli(mini_repo, tmp_path):
    r = _build_fail(mini_repo, tmp_path / 'x.html',
                    ['--verdict', '가' * 201, '--verify', '테스트=$ pytest'])
    assert r.returncode != 0
    assert '200' in (r.stderr + r.stdout)


def test_verdict_without_verify_rejected(mini_repo, tmp_path):
    """확인방법 빈칸은 리포트의 존재 이유를 비운다 — 확인 불가면 사유를 적으라고
    도구가 거절한다(공란 통과 금지)."""
    r = _build_fail(mini_repo, tmp_path / 'x.html', ['--verdict', '끝났다'])
    assert r.returncode != 0
    assert '--verify' in (r.stderr + r.stdout)


def test_verify_only_without_verdict_rejected(mini_repo, tmp_path):
    """반대 방향도 막는다 — 확인방법만 있고 판정이 없으면 카드가 반쪽이다."""
    r = _build_fail(mini_repo, tmp_path / 'x.html', ['--verify', '테스트=$ pytest'])
    assert r.returncode != 0
    assert '--verdict' in (r.stderr + r.stdout)


CARD = ['--verdict', '판정 한 문장.', '--verify', '테스트=$ pytest -q']


def test_card_renders_verdict(mini_repo, tmp_path):
    h = _build(mini_repo, tmp_path / 'r.html', extra=CARD)
    assert 'class="verdict"' in h
    assert '판정 한 문장.' in h


def test_next_absent_renders_explicit_none(mini_repo, tmp_path):
    """빈칸이 아니라 '없음'이라고 박혀야 한다 — 안 적은 것과 없는 것은 다르다."""
    h = _build(mini_repo, tmp_path / 'r.html', extra=CARD)
    assert '당신이 할 일' in h
    assert '<div class="none">없음</div>' in h


def test_next_rows_render_and_escape(mini_repo, tmp_path):
    h = _build(mini_repo, tmp_path / 'r.html',
               extra=CARD + ['--next', '머지 <실행>=관제소에서 누르기 => /merge'])
    assert '머지 &lt;실행&gt;' in h
    assert '관제소에서 누르기 → /merge' in h
    assert '<div class="none">없음</div>' not in h


def test_verify_command_becomes_code_block_without_dollar(mini_repo, tmp_path):
    """'$ ' 는 명령이라는 표시일 뿐 — 복붙할 때 딸려가면 안 된다."""
    h = _build(mini_repo, tmp_path / 'r.html',
               extra=['--verdict', 'v', '--verify', '테스트=$ bin/esq-test --tests X'])
    assert 'class="cmd"' in h
    assert 'bin/esq-test --tests X' in h
    assert '$ bin/esq-test' not in h


def test_verify_url_is_linkified_inside_text(mini_repo, tmp_path):
    """URL 만 있는 값도, 설명이 붙은 값도 링크가 살아야 한다."""
    h = _build(mini_repo, tmp_path / 'r.html',
               extra=['--verdict', 'v',
                      '--verify', '눈으로=http://h:8182/esq/ 접속 → 배치관리 메뉴'])
    assert 'href="http://h:8182/esq/"' in h
    assert '접속 → 배치관리 메뉴' in h


def test_verify_plain_text_escaped_not_linked(mini_repo, tmp_path):
    h = _build(mini_repo, tmp_path / 'r.html',
               extra=['--verdict', 'v', '--verify', '확인 불가=<장비>가 없다'])
    card = h[h.index('class="card"'):h.index('class="tiles"')]
    assert '&lt;장비&gt;가 없다' in card
    assert '<a href' not in card, 'URL 이 없으면 링크를 만들지 않는다'


def test_card_comes_before_tiles_and_diff(mini_repo, tmp_path):
    """맨 위 30초 계약 — 카드가 통계 타일·커밋·diff 보다 앞이다."""
    h = _build(mini_repo, tmp_path / 'r.html', extra=CARD)
    assert h.index('class="card"') < h.index('class="tiles"') < h.index('<h2>커밋')


def test_no_verdict_no_card_backward_compatible(mini_repo, tmp_path):
    h = _build(mini_repo, tmp_path / 'r.html')
    assert 'class="card"' not in h


# ── 상세는 펼침이 기본(이슈 189번 1항), 접기는 전역 토글이 받는다 ─────────
def test_summary_open_by_default_with_global_fold(mini_repo, tmp_path):
    """벽글 걱정은 '모두 접기'가 받는다 — 상세는 열자마자 읽을 산문이라
    카드가 있어도 펼쳐서 싣는다(사용자 요구 그대로)."""
    s = tmp_path / 's.html'
    s.write_text('<p>밀도 높은 상세 3000자</p>')
    h = _build(mini_repo, tmp_path / 'r.html', extra=CARD + ['--summary', str(s)])
    assert 'class="f sum"' in h
    assert '밀도 높은 상세 3000자' in h
    assert 'id="x-sum" checked' in h
    # 전역 3태 radio + 바 — CSS 전용 접이의 손잡이다(CSP 가 JS 를 막는다)
    for frag in ('id="xopen"', 'id="xclose"', 'id="xdef"',
                 '<label for="xopen">모두 펼치기</label>',
                 '<label for="xclose">모두 접기</label>'):
        assert frag in h, frag


def test_summary_open_flag_still_accepted(mini_repo, tmp_path):
    """옛 호출(session-report 등)이 안 깨지게 플래그는 받되 효력은 없다."""
    s = tmp_path / 's.html'
    s.write_text('<p>펼쳐야 하는 상세</p>')
    h = _build(mini_repo, tmp_path / 'r.html',
               extra=CARD + ['--summary', str(s), '--summary-open'])
    assert 'id="x-sum" checked' in h


def test_live_section_follows_card(mini_repo, tmp_path):
    """라이브 링크는 확인방법의 연장이다 — 카드 바로 뒤, 상세보다 앞."""
    s = tmp_path / 's.html'
    s.write_text('<p>상세</p>')
    h = _build(mini_repo, tmp_path / 'r.html',
               extra=CARD + ['--summary', str(s),
                             '--live', '슬롯=http://h:8182/esq/'])
    assert h.index('class="card"') < h.index('class="live"') < h.index('class="f sum"')


# ── 범위: 커밋 목록과 파일 목록은 같은 것을 가리켜야 한다 ──────────────────
# `git log A..B` 는 B 쪽 커밋만 세지만 `git diff A..B` 는 끝점끼리 비교라,
# A 가 그새 앞으로 가면 A 의 새 커밋이 **삭제로 뒤집혀** 리포트에 실린다.
# 실측(2026-08-21): 커밋 1건짜리 브랜치가 파일 14 · -998 로 떴다.

def test_diff_range_two_dot_becomes_three_dot():
    assert dr.diff_range('main..feat') == 'main...feat'


def test_diff_range_leaves_other_forms_alone():
    assert dr.diff_range('main...feat') == 'main...feat'   # 이미 공통조상 기준
    assert dr.diff_range('HEAD') == 'HEAD'                 # 단일 ref
    assert dr.diff_range('abc123^..abc123') == 'abc123^...abc123'


@pytest.fixture()
def diverged_repo(tmp_path):
    """기준 브랜치가 갈라진 뒤 앞으로 간 저장소 — 실제로 겪은 형태."""
    repo = tmp_path / 'd'
    repo.mkdir()

    def g(*args):
        subprocess.run(['git', '-C', str(repo), *args], check=True,
                       capture_output=True, text=True,
                       env={'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t',
                            'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t',
                            'HOME': str(tmp_path), 'PATH': '/usr/bin:/bin'})

    g('init', '-q', '-b', 'main')
    (repo / 'base.txt').write_text('base\n')
    g('add', '.'); g('commit', '-qm', 'base')
    g('checkout', '-q', '-b', 'feat')
    (repo / 'mine.txt').write_text('mine\n')
    (repo / 'base.txt').write_text('base\nFEAT-LINE\n')     # 양쪽이 같은 파일을
    g('add', '.'); g('commit', '-qm', 'feat: 내 변경')
    g('checkout', '-q', 'main')
    (repo / 'theirs.txt').write_text('theirs\n' * 50)   # 남의 auto-sync
    (repo / 'base.txt').write_text('base\nMAIN-LINE\n')     # 서로 다르게 고친다
    g('add', '.'); g('commit', '-qm', 'main: 남의 변경')
    g('checkout', '-q', 'feat')
    return repo


def test_moved_base_does_not_leak_foreign_files(diverged_repo, tmp_path):
    out = tmp_path / 'd.html'
    subprocess.run(
        [sys.executable, str(Path(__file__).parent / 'diff_report.py'),
         '--repo', str(diverged_repo), '--range', 'main..feat',
         '--out', str(out), '--title', 't'],
        check=True, capture_output=True, text=True)
    h = out.read_text()
    assert 'mine.txt' in h
    assert 'theirs.txt' not in h, '기준이 앞서간 몫이 내 삭제로 뒤집혀 실렸다'


def test_commit_count_and_file_count_agree(diverged_repo, tmp_path):
    """타일의 커밋 수와 파일 수가 같은 범위를 가리키는지 — 옛 결함의 지문."""
    out = tmp_path / 'd2.html'
    r = subprocess.run(
        [sys.executable, str(Path(__file__).parent / 'diff_report.py'),
         '--repo', str(diverged_repo), '--range', 'main..feat',
         '--out', str(out), '--title', 't'],
        check=True, capture_output=True, text=True)
    assert '파일 2 · +2/-0 · 커밋 1' in r.stdout


def test_diff_body_excludes_moved_base_changes(diverged_repo, tmp_path):
    """파일 목록만 고치면 반쪽이다 — diff 본문도 공통조상 기준이어야 한다.
    양쪽이 같은 파일을 고쳤을 때 두 점 diff 는 남의 줄을 '내가 지운 것'으로
    본문에 그린다."""
    out = tmp_path / 'd3.html'
    subprocess.run(
        [sys.executable, str(Path(__file__).parent / 'diff_report.py'),
         '--repo', str(diverged_repo), '--range', 'main..feat',
         '--out', str(out), '--title', 't'],
        check=True, capture_output=True, text=True)
    h = out.read_text()
    assert 'FEAT-LINE' in h, '내 변경은 보여야 한다'
    assert 'MAIN-LINE' not in h, '남의 줄이 내 삭제로 본문에 그려졌다'


# ── 독립 리뷰 반영: 수리의 '반대 얼굴'들 ──────────────────────────────────
# Important 1·2·3 은 전부 고친 결함이 자리만 옮긴 것이었다. 1 은 수리가 안 닿는
# 범위 형식, 2 는 파일 목록에서 커밋 목록으로 이동, 3 은 「묻힘」이 「은닉」으로.

def test_diff_range_fills_open_ended_sides():
    """`main..` 을 git 은 `main..HEAD` 로 읽는다 — 정규화도 거기까지 가야 한다.
    안 그러면 이 브랜치가 닫으려던 결함이 그 형식에만 그대로 산다."""
    assert dr.diff_range('main..') == 'main...HEAD'
    assert dr.diff_range('..feat') == 'HEAD...feat'


def test_log_range_flattens_three_dot():
    """`git log A...B` 는 대칭차집합이라 A 쪽 커밋까지 센다 — 커밋 목록과
    파일 목록이 또 어긋난다(수리의 반대 얼굴)."""
    assert dr.log_range('main...feat') == 'main..feat'
    assert dr.log_range('main..feat') == 'main..feat'
    assert dr.log_range('HEAD') == 'HEAD'


def test_three_dot_input_does_not_leak_foreign_commits(diverged_repo, tmp_path):
    r = subprocess.run(
        [sys.executable, str(Path(__file__).parent / 'diff_report.py'),
         '--repo', str(diverged_repo), '--range', 'main...feat',
         '--out', str(tmp_path / 't.html'), '--title', 't'],
        check=True, capture_output=True, text=True)
    assert '커밋 1' in r.stdout, '남의 커밋이 커밋 표에 실렸다'
    assert 'main: 남의 변경' not in (tmp_path / 't.html').read_text()


def test_open_ended_range_does_not_leak_foreign_files(diverged_repo, tmp_path):
    r = subprocess.run(
        [sys.executable, str(Path(__file__).parent / 'diff_report.py'),
         '--repo', str(diverged_repo), '--range', 'main..',
         '--out', str(tmp_path / 'o.html'), '--title', 't'],
        check=True, capture_output=True, text=True)
    assert '파일 2 · +2/-0 · 커밋 1' in r.stdout
    assert 'theirs.txt' not in (tmp_path / 'o.html').read_text()


def test_legacy_call_without_card_keeps_summary_open(mini_repo, tmp_path):
    """카드가 없으면 요약이 그 리포트의 유일한 산문이다 — 접으면 판정이 첫
    화면에서 아예 사라진다(「묻힘」을 고치려다 「은닉」을 만드는 것)."""
    s = tmp_path / 's.html'
    s.write_text('<p>판정: 끝났다</p>')
    h = _build(mini_repo, tmp_path / 'r.html', extra=['--summary', str(s)])
    assert 'id="x-sum" checked' in h


def test_card_present_summary_still_open(mini_repo, tmp_path):
    """카드가 있어도 상세는 펼침(이슈 189번 1항) — 접기는 전역 토글의 몫."""
    s = tmp_path / 's.html'
    s.write_text('<p>상세</p>')
    h = _build(mini_repo, tmp_path / 'r.html', extra=CARD + ['--summary', str(s)])
    assert 'id="x-sum" checked' in h


def test_blank_verdict_rejected(mini_repo, tmp_path):
    """공백 200자는 길이 게이트를 지나 굵은 빈 줄로 렌더됐다 — 이 카드의 존재
    이유가 '빈칸과 없음은 다르다'인데 도구가 자기 계약을 어긴 셈."""
    r = _build_fail(mini_repo, tmp_path / 'x.html',
                    ['--verdict', ' ' * 200, '--verify', '확인=$ true'])
    assert r.returncode != 0


def test_verify_command_marker_only_rejected(mini_repo, tmp_path):
    """'$ ' 만 있고 명령이 없으면 실질 공란이다."""
    r = _build_fail(mini_repo, tmp_path / 'x.html',
                    ['--verdict', 'v', '--verify', '확인=$ '])
    assert r.returncode != 0


def test_missing_summary_file_fails_loudly(mini_repo, tmp_path):
    """조용히 무시하면 상세 절이 통째로 사라진 채 exit=0 이 난다 —
    parse_pairs 가 시끄럽게 죽는 것과 같은 도구 안에서 방침이 갈렸다."""
    r = _build_fail(mini_repo, tmp_path / 'x.html',
                    CARD + ['--summary', str(tmp_path / 'nope.html')])
    assert r.returncode != 0
    assert '--summary 파일이 없다' in (r.stderr + r.stdout), \
        '트레이스백이 아니라 사람이 읽는 사유여야 한다'


def test_range_rewrite_is_visible_in_subtitle(diverged_repo, tmp_path):
    """사용자가 친 범위와 리포트가 그린 범위가 다르다는 유일한 신호다.
    변이 11건이 정규화 동작은 덮었지만 그 가시성은 안 덮었다(리뷰 Important 5)."""
    out = tmp_path / 'v.html'
    subprocess.run(
        [sys.executable, str(Path(__file__).parent / 'diff_report.py'),
         '--repo', str(diverged_repo), '--range', 'main..feat',
         '--out', str(out), '--title', 't'],
        check=True, capture_output=True, text=True)
    h = out.read_text()
    assert '공통조상 기준' in h and '<code>main...feat</code>' in h


def test_full_render_order_contract(mini_repo, tmp_path):
    """5단 전부 — 카드 → 라이브 → 타일 → 상세 → 커밋. 옛 그물은 가운데 두
    간선(라이브<타일, 타일<상세)을 안 박아 상세를 타일 위로 올리는 변이가 샜다."""
    s = tmp_path / 's.html'
    s.write_text('<p>상세</p>')
    h = _build(mini_repo, tmp_path / 'r.html',
               extra=CARD + ['--summary', str(s), '--live', '슬롯=http://h:8182/'])
    order = [h.index(k) for k in ('class="card"', 'class="live"', 'class="tiles"',
                                  'class="f sum"', '<h2>커밋')]
    assert order == sorted(order), f'렌더 순서 계약 위반: {order}'


def test_url_tail_keeps_entity_semicolon(mini_repo, tmp_path):
    """escape 된 엔티티는 ';' 로 끝난다 — 꼬리 제거가 그걸 깨면 앵커 텍스트가
    엉뚱하게 잘린다."""
    h = _build(mini_repo, tmp_path / 'r.html',
               extra=['--verdict', 'v', '--verify', 'a=https://ok/r?x=1&y=<script>'])
    # escape 하면 …&amp;y=&lt;script&gt; — ';' 는 엔티티의 일부다.
    assert 'y=&lt;script&gt;</a>' in h, "';' 를 꼬리로 떼어 엔티티를 깼다"


@pytest.fixture()
def merge_on_base_repo(tmp_path):
    """기준 브랜치 쪽에 머지 커밋이 있는 저장소 — 머지 목록 경로가 밟히는
    유일한 형태다(옛 픽스처엔 머지 커밋이 아예 없었다)."""
    repo = tmp_path / 'm'
    repo.mkdir()

    def g(*args):
        subprocess.run(['git', '-C', str(repo), *args], check=True,
                       capture_output=True, text=True,
                       env={'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t',
                            'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t',
                            'HOME': str(tmp_path), 'PATH': '/usr/bin:/bin'})

    g('init', '-q', '-b', 'main')
    (repo / 'base.txt').write_text('base\n')
    g('add', '.'); g('commit', '-qm', 'base')
    g('checkout', '-q', '-b', 'other')
    (repo / 'other.txt').write_text('o\n')
    g('add', '.'); g('commit', '-qm', 'other work')
    g('checkout', '-q', 'main')
    g('merge', '-q', '--no-ff', 'other', '-m', 'MERGE-ON-MAIN')
    g('checkout', '-q', '-b', 'feat', 'main~1')      # base 에서 갈라진다
    (repo / 'mine.txt').write_text('m\n')
    g('add', '.'); g('commit', '-qm', 'feat: 내 변경')
    return repo


def test_three_dot_input_does_not_leak_foreign_merge(merge_on_base_repo, tmp_path):
    """머지 목록도 커밋 목록과 같은 범위를 세야 한다 — log_range 를 diff 계열에만
    물리면 기준 쪽 머지 커밋이 표에 남는다."""
    out = tmp_path / 'm.html'
    subprocess.run(
        [sys.executable, str(Path(__file__).parent / 'diff_report.py'),
         '--repo', str(merge_on_base_repo), '--range', 'main...feat',
         '--out', str(out), '--title', 't'],
        check=True, capture_output=True, text=True)
    assert 'MERGE-ON-MAIN' not in out.read_text(), '기준 쪽 머지 커밋이 실렸다'


# ── 재리뷰 반영: 단일 ref 는 두 목록이 가장 크게 어긋나는 입력이다 ──────────
# 실측(커밋 3 + 미커밋 1건 저장소): `--range HEAD` → 파일 1 · 커밋 3.
# 파일 목록은 아직 커밋도 안 한 작업본을, 커밋 목록은 태초부터 전부를 센다.
# 이 브랜치가 세운 불변식이 가장 크게 깨지는 자리라, 안전이라고 문서에 적고
# 그물로 인증할 게 아니라 입구에서 거절해야 한다(재리뷰 Important 7).

def test_single_ref_range_rejected_at_cli(mini_repo, tmp_path):
    r = subprocess.run(
        [sys.executable, str(Path(__file__).parent / 'diff_report.py'),
         '--repo', str(mini_repo), '--range', 'HEAD',
         '--out', str(tmp_path / 's.html'), '--title', 't'],
        capture_output=True, text=True)
    assert r.returncode != 0
    out = r.stderr + r.stdout
    assert '커밋 범위' in out and '작업본' in out, '왜 거절인지가 메시지에 있어야 한다'


def test_two_dot_range_still_accepted(mini_repo, tmp_path):
    """거절이 정상 경로까지 먹지 않는지 — 반대 방향 결박."""
    h = _build(mini_repo, tmp_path / 'ok.html')
    assert '<h2>커밋' in h


def test_parse_pairs_strips_surrounding_space():
    """값 앞 공백이 남으면 '$ ' 판정이 빗나가 복붙 블록이 평문으로 떨어진다 —
    `--verify "테스트= $ pytest"` 처럼 사람이 자연스럽게 치는 형태에서 밟힌다
    (재리뷰 Important 8: strip 이 계약을 떠받치는데 그물이 0이었다)."""
    assert dr.parse_pairs([' 라벨 = $ pytest -q '], '--verify') == [('라벨', '$ pytest -q')]


def test_space_before_command_marker_still_renders_code_block(mini_repo, tmp_path):
    h = _build(mini_repo, tmp_path / 'r.html',
               extra=['--verdict', 'v', '--verify', '테스트= $ pytest -q'])
    assert 'class="cmd"' in h and 'pytest -q' in h


def test_empty_command_message_names_the_right_flag(mini_repo, tmp_path):
    """render_value 는 --verify·--next 공용인데 메시지가 확인방법으로 고정이면
    --next 를 고쳐야 하는 세션이 엉뚱한 인자를 뒤진다."""
    r = _build_fail(mini_repo, tmp_path / 'x.html',
                    ['--verdict', 'v', '--verify', '확인=$ true', '--next', '머지=$ '])
    assert r.returncode != 0
    assert '--next' in (r.stderr + r.stdout)


def test_verdict_is_stripped_in_render(mini_repo, tmp_path):
    h = _build(mini_repo, tmp_path / 'r.html',
               extra=['--verdict', '  판정  ', '--verify', '확인=$ true'])
    assert '<div class="verdict">판정</div>' in h


# ── code-server 링크(--code-base) ────────────────────────────────────────
# 리포트는 "무엇이 바뀌었나"까지 닫는다. 바뀌지 않은 주변(함수 전체·호출자)이
# 궁금해지는 순간이 IDE 로 돌아가던 자리라, 거기에 다리를 놓는다.

def test_no_code_links_by_default(mini_repo, tmp_path):
    """자체 완결이 계약 — 옵션 없이는 외부 호스트 흔적이 하나도 없어야 한다.
    첨부로 보낸 리포트에 사내 링크가 박히면 받는 쪽에서 죽은 링크가 된다."""
    html = _build(mini_repo, tmp_path / 'r.html')
    assert 'vscode-remote' not in html
    assert 'gotoLineMode' not in html
    # CSS 규칙(a.code-link{...})은 늘 인라인된다 — 그건 외부 요청이 아니다.
    # 계약은 '바깥으로 나가는 앵커가 없다' 이므로 앵커로 검사한다.
    assert 'class="code-link"' not in html


def test_code_url_carries_absolute_path_and_line():
    url = dr.code_url('http://h:8443', '/repo', 'a/b.java', 12)
    # 절대경로라야 code-server 가 연다 — 상대경로면 못 찾는다
    assert '%2Frepo%2Fa%2Fb.java%3A12%3A1' in url
    # 행 점프는 이 플래그가 있어야 먹는다 — 없으면 ':12' 가 파일명에 붙어 빈 파일이 열린다.
    # 키 존재만 보면 값이 틀려도 통과한다(변이 주입 실측) — 쌍으로 검사한다.
    import urllib.parse as _u
    payload = _u.parse_qs(_u.urlparse(url).query)['payload'][0]
    assert ['gotoLineMode', 'true'] in json.loads(payload)
    assert url.startswith('http://h:8443/?')


def test_code_url_encodes_space_and_hangul():
    url = dr.code_url('http://h:8443', '/repo', '문서 모음/가 나.md', 3)
    assert ' ' not in url
    assert '%20' in url or '+' in url


def test_code_url_line_none_omits_suffix():
    url = dr.code_url('http://h:8443', '/repo', 'a.txt', None)
    # 행이 없으면 경로 뒤에 ':N:1' 이 붙지 않는다
    assert 'a.txt%22' in url


def test_first_hunk_line_reads_new_side():
    diff = ('diff --git a/x b/x\n@@ -1,3 +7,4 @@ def f():\n'
            ' ctx\n+added\n')
    assert dr.first_hunk_line(diff) == 7


def test_first_hunk_line_none_when_no_hunk():
    assert dr.first_hunk_line('diff --git a/x b/x\nBinary files differ\n') is None


def test_code_links_appear_for_changed_files(mini_repo, tmp_path):
    html = _build(mini_repo, tmp_path / 'r.html', ('--code-base', 'http://h:8443'))
    assert html.count('class="code-link"') >= 2       # one.txt, two.txt
    assert 'gotoLineMode' in html


def test_code_link_target_is_the_reports_repo(mini_repo, tmp_path):
    """리포트가 --repo 로 받은 저장소의 절대경로를 써야 한다.
    상대경로를 그대로 넘기면 code-server 가 자기 홈 기준으로 찾아 못 연다."""
    import urllib.parse
    html = _build(mini_repo, tmp_path / 'r.html', ('--code-base', 'http://h:8443'))
    assert urllib.parse.quote(str(mini_repo) + '/one.txt', safe='') in html


def test_folded_file_still_gets_code_link(tmp_path):
    """생성물은 diff 를 안 싣지만, 그래서 더더욱 '코드에서 열기'가 필요하다."""
    repo = tmp_path / 'g'
    repo.mkdir()
    env = {'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t',
           'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t',
           'HOME': str(tmp_path), 'PATH': '/usr/bin:/bin'}

    def g(*a):
        subprocess.run(['git', '-C', str(repo), *a], check=True,
                       capture_output=True, text=True, env=env)
    g('init', '-q', '-b', 'main')
    (repo / 'seed.txt').write_text('s\n')
    g('add', '.'); g('commit', '-qm', 'c0')
    (repo / 'seed.txt').write_text('s2\n')
    g('add', '.'); g('commit', '-qm', 'c1')
    (repo / 'app.min.js').write_text('var a=1\n')
    g('add', '.'); g('commit', '-qm', 'c2 build output')
    html = _build(repo, tmp_path / 'r.html', ('--code-base', 'http://h:8443'))
    assert 'app.min.js' in html
    assert 'diff 를 싣지 않았습니다' in html      # 실제로 접힌 경로를 탔다
    assert 'class="code-link"' in html


def test_huge_line_file_is_folded_by_bytes(tmp_path):
    """줄 수로만 자르면 한 줄에 자료가 박힌 시안 HTML(실측 한 줄 85만 자, 셋 합 4.8MB — #20156)이
    600줄 안이라 통째로 실려 리포트가 업로드 상한 8MB 를 넘는다. 바이트 상한을 넘는 파일 diff 는 접는다."""
    repo = tmp_path / 'g'
    repo.mkdir()
    env = {'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t',
           'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t',
           'HOME': str(tmp_path), 'PATH': '/usr/bin:/bin'}

    def g(*a):
        subprocess.run(['git', '-C', str(repo), *a], check=True,
                       capture_output=True, text=True, env=env)
    g('init', '-q', '-b', 'main')
    (repo / 'seed.txt').write_text('s\n')
    g('add', '.'); g('commit', '-qm', 'c0')
    (repo / 'seed.txt').write_text('s2\n')
    g('add', '.'); g('commit', '-qm', 'c1')
    blob = 'Q' * (dr.MAX_FILE_DIFF_BYTES + 10)
    (repo / 'mock.html').write_text(f'<p>시안</p>\n<img src="data:{blob}">\n')
    (repo / 'small.py').write_text('x = 1\n')
    g('add', '.'); g('commit', '-qm', 'c2 mockup')
    html = _build(repo, tmp_path / 'r.html')
    assert 'mock.html' in html                    # 목록에는 남는다
    assert blob not in html                       # 자료 줄은 싣지 않는다
    assert '커서 diff 를 싣지 않았습니다' in html
    assert 'x = 1' in html                         # 작은 파일은 그대로


def test_code_base_malformed_fails_loudly():
    """조용히 빠진 링크는 '기능이 없다'로 읽힌다 — 형식 오류는 즉시 실패."""
    for bad in ['', 'h:8443', 'ftp://h', '  ']:
        with pytest.raises(SystemExit):
            dr.check_code_base(bad)


# ── 리뷰 반영: 링크 대상 경로는 git 의 '표시용' 문자열이 아니라 실경로여야 한다 ──
# numstat 은 리네임을 'sub/{a.txt => b.txt}' 로, 비ASCII 를 8진 이스케이프로 낸다.
# 링크가 붙기 전에는 'diff 본문이 빈다' 로 조용히 지나갔지만, 링크가 생기면
# '눌렀는데 빈 파일' 이 되어 gotoLineMode 결함과 증상이 구분되지 않는다.

@pytest.fixture()
def rich_repo(tmp_path):
    """리네임·비ASCII·삭제가 한 커밋에 섞인 저장소."""
    repo = tmp_path / 'rich'
    repo.mkdir()
    env = {'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t',
           'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t',
           'HOME': str(tmp_path), 'PATH': '/usr/bin:/bin'}

    def g(*a):
        subprocess.run(['git', '-C', str(repo), *a], check=True,
                       capture_output=True, text=True, env=env)
    g('init', '-q', '-b', 'main')
    (repo / 'sub').mkdir()
    (repo / 'sub' / 'one.txt').write_text('1\n')
    (repo / '한글파일.md').write_text('가\n')
    (repo / 'gone.txt').write_text('g\n')
    (repo / 'keep.txt').write_text('k\n')
    g('add', '-A'); g('commit', '-qm', 'c0')
    (repo / 'keep.txt').write_text('k2\n')
    g('add', '-A'); g('commit', '-qm', 'c1')
    g('mv', 'sub/one.txt', 'sub/renamed.txt')
    (repo / '한글파일.md').write_text('가나\n')
    g('rm', '-q', 'gone.txt')
    g('add', '-A'); g('commit', '-qm', 'c2 리네임·한글·삭제')
    return repo


def test_numstat_rename_yields_real_new_path(rich_repo):
    paths = {p for _, _, p in dr.parse_numstat(str(rich_repo), 'HEAD~2..HEAD')}
    assert 'sub/renamed.txt' in paths          # 실경로
    assert not any('=>' in p for p in paths)   # 표시용 문자열이 새어나오면 안 된다
    assert not any('{' in p for p in paths)


def test_numstat_non_ascii_path_is_decoded(rich_repo):
    paths = {p for _, _, p in dr.parse_numstat(str(rich_repo), 'HEAD~2..HEAD')}
    assert '한글파일.md' in paths
    assert not any('\\3' in p for p in paths)  # 8진 이스케이프 잔재
    assert not any(p.startswith('"') for p in paths)


def test_commit_numstat_rename_yields_real_new_path(rich_repo):
    sha = dr.git(str(rich_repo), 'rev-parse', 'HEAD').strip()
    paths = {p for _, _, p in dr.commit_numstat(str(rich_repo), sha)}
    assert 'sub/renamed.txt' in paths
    assert '한글파일.md' in paths
    assert not any('=>' in p for p in paths)


def test_renamed_and_hangul_links_point_at_real_files(rich_repo, tmp_path):
    """엔드투엔드 — payload 의 경로가 디스크에 실제로 있는 파일이어야 한다."""
    import urllib.parse
    out = tmp_path / 'r.html'
    subprocess.run(
        [sys.executable, str(Path(__file__).parent / 'diff_report.py'),
         '--repo', str(rich_repo), '--range', 'HEAD~2..HEAD',
         '--out', str(out), '--title', 't', '--code-base', 'http://h:8443'],
        check=True, capture_output=True, text=True)
    html = out.read_text()
    for href in re.findall(r'href="(http://h:8443/\?[^"]*)"', html):
        q = urllib.parse.parse_qs(urllib.parse.urlparse(
            href.replace('&amp;', '&')).query)
        target = json.loads(q['payload'][0])[1][1]
        path = target.split('vscode-remote://h:8443', 1)[1].rsplit(':', 2)[0]
        # 삭제된 파일은 링크를 받되 디스크엔 없다(의도된 트레이드오프) — 그 외는 존재해야 한다
        if path.endswith('gone.txt'):
            continue
        assert Path(path).exists(), f'링크가 없는 파일을 가리킨다: {path}'


def test_deleted_file_still_gets_a_link_by_design(rich_repo, tmp_path):
    """삭제 파일도 링크를 받는다 — 걸러내는 조각(범위의 삭제 집합 조회)을 걷어낸 결과다.
    그 조각은 기능 코드의 28% 를 쓰면서 '눌렀더니 빈 편집기' 한 번을 막았고, 정작
    체크아웃 상태에 묶여 링크가 통째로 0건이 되는 침묵을 만들어 냈다(라운드 2·3 실측).
    빨간 줄만 있는 블록을 눌렀다면 사용자는 삭제인 줄 이미 안다."""
    out = tmp_path / 'r.html'
    subprocess.run(
        [sys.executable, str(Path(__file__).parent / 'diff_report.py'),
         '--repo', str(rich_repo), '--range', 'HEAD~2..HEAD',
         '--out', str(out), '--title', 't', '--code-base', 'http://h:8443'],
        check=True, capture_output=True, text=True)
    assert any('gone.txt' in t for t in _links_in(out.read_text()))


def test_folded_link_asserted_inside_the_folded_block(tmp_path):
    """접힘 블록에 한정해 본다 — 같은 리포트의 다른 파일 링크로 통과하면 안 된다."""
    repo = tmp_path / 'g2'
    repo.mkdir()
    env = {'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t',
           'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t',
           'HOME': str(tmp_path), 'PATH': '/usr/bin:/bin'}

    def g(*a):
        subprocess.run(['git', '-C', str(repo), *a], check=True,
                       capture_output=True, text=True, env=env)
    g('init', '-q', '-b', 'main')
    (repo / 'seed.txt').write_text('s\n')
    g('add', '.'); g('commit', '-qm', 'c0')
    (repo / 'seed.txt').write_text('s2\n')
    g('add', '.'); g('commit', '-qm', 'c1')
    (repo / 'app.min.js').write_text('var a=1\n')
    g('add', '.'); g('commit', '-qm', 'c2')
    html = _build(repo, tmp_path / 'r.html', ('--code-base', 'http://h:8443'))
    blk = re.search(r'<div class="f" id="[^"]*"><input[^>]*><label class="fh"[^>]*>'
                    r'<span class="path">app\.min\.js</span>.*?</label>', html, re.S)
    assert blk, '접힘 블록을 못 찾았다'
    assert 'class="code-link"' in blk.group(0)


# ── 리뷰 반영: --code-base 형식 가드 ──────────────────────────────────────

def test_empty_code_base_is_rejected_at_cli(mini_repo, tmp_path):
    """빈 문자열이 조용히 통과하면 '기능이 아직 없네' 로 읽힌다 — 가드가 막아야 한다."""
    r = subprocess.run(
        [sys.executable, str(Path(__file__).parent / 'diff_report.py'),
         '--repo', str(mini_repo), '--range', 'HEAD~2..HEAD',
         '--out', str(tmp_path / 'r.html'), '--title', 't', '--code-base', ''],
        capture_output=True, text=True)
    assert r.returncode != 0


def test_code_base_rejects_path_query_fragment_and_credentials():
    # 자격증명 케이스는 username 만 싣는다 — 'u:p@' 리터럴은 commit 시
    # secret-scrub 훅이 커밋본에서 마스킹해 버려([REDACTED…] 대괄호가
    # urlsplit 의 IPv6 파싱을 깨) 커밋된 테스트가 ValueError 로 죽는다
    # (2026-08-27 실측). check_code_base 는 username 유무로 거절하므로
    # 검증력은 같다.
    for bad in ['http://h:8443/code/', 'http://user@h:8443',
                'http://h:8443?x=1', 'http://h:8443/#frag', 'http://']:
        with pytest.raises(SystemExit):
            dr.check_code_base(bad)


def test_code_base_accepts_bare_host_forms():
    assert dr.check_code_base('http://h:8443') == 'http://h:8443'
    assert dr.check_code_base('https://dev.example/') == 'https://dev.example'


def test_code_url_ignores_leading_slash_in_path():
    """os.path.join 은 절대경로를 만나면 base 를 통째로 버린다.
    `folder=` 에도 repo 가 들어가므로 URL 전체를 보면 lstrip 이 없어도 통과한다 —
    openFile 값만 떼어 본다."""
    import urllib.parse
    url = dr.code_url('http://h:8443', '/repo', '/a.txt', 1)
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
    assert json.loads(q['payload'][0])[1][1] == 'vscode-remote://h:8443/repo/a.txt:1:1' 


def test_wildcard_named_file_does_not_pull_in_siblings(tmp_path):
    """와일드카드 문자가 든 파일명은 pathspec 으로 쓰이면 **형제 파일까지** 잡는다.
    실측: `-- 'a*.txt'` 가 a*.txt · ab.txt · ac.txt 를 모두 냈다. 그러면 한 파일의
    diff 블록에 남의 변경이 섞이고 행번호도 첫 파일 기준이 된다. ':(literal)' 이 막는다.
    대괄호도 같다 — `a[1].txt` 는 **형제 `a1.txt` 가 함께 변경돼 있을 때** 그것까지 잡는다
    (형제가 없으면 두 형태가 같은 답을 내서 차이가 안 보인다. 재리뷰 실측)."""
    repo = tmp_path / 'wc'
    repo.mkdir()
    env = {'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t',
           'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t',
           'HOME': str(tmp_path), 'PATH': '/usr/bin:/bin'}

    def g(*a):
        subprocess.run(['git', '-C', str(repo), *a], check=True,
                       capture_output=True, text=True, env=env)
    g('init', '-q', '-b', 'main')
    for n in ('a*.txt', 'ab.txt', 'ac.txt'):
        (repo / n).write_text('one\ntwo\n')
    g('add', '-A'); g('commit', '-qm', 'c0')
    (repo / 'ab.txt').write_text('one\nSIBLING\n')
    g('add', '-A'); g('commit', '-qm', 'c1')
    (repo / 'a*.txt').write_text('one\nWILD\n')
    (repo / 'ac.txt').write_text('one\nOTHER\n')
    g('add', '-A'); g('commit', '-qm', 'c2')

    raw = dr.file_diff(str(repo), 'HEAD~2..HEAD', 'a*.txt')
    assert 'WILD' in raw
    assert 'SIBLING' not in raw, 'pathspec 이 형제 파일의 diff 까지 끌어왔다'
    assert 'OTHER' not in raw


# ── 재리뷰 반영 ───────────────────────────────────────────────────────────

def _links_in(html_text):
    """리포트에서 링크가 가리키는 openFile 값들."""
    import urllib.parse
    out = []
    for href in re.findall(r'href="(https?://[^"]*payload[^"]*)"', html_text):
        q = urllib.parse.parse_qs(
            urllib.parse.urlsplit(href.replace('&amp;', '&')).query)
        out.append(json.loads(q['payload'][0])[1][1])
    return out


def test_hangul_and_renamed_files_actually_receive_links(rich_repo, tmp_path):
    """경로가 실경로로 나오는 것만으로는 부족하다 — 그 파일이 링크를 *받는지* 를 본다.
    앞선 e2e 는 '발견한 링크' 만 검사해서, 링크가 통째로 사라져도 공회전으로 통과했다."""
    out = tmp_path / 'r.html'
    subprocess.run(
        [sys.executable, str(Path(__file__).parent / 'diff_report.py'),
         '--repo', str(rich_repo), '--range', 'HEAD~2..HEAD',
         '--out', str(out), '--title', 't', '--code-base', 'http://h:8443'],
        check=True, capture_output=True, text=True)
    targets = _links_in(out.read_text())
    assert any(t.endswith('한글파일.md:1:1') for t in targets), targets
    assert any('sub/renamed.txt' in t for t in targets), targets


def test_links_do_not_depend_on_current_checkout(tmp_path):
    """다른 브랜치에 앉아 남의 범위로 리포트를 만들어도 링크는 나와야 한다.
    파일 존재로 판정하면 링크가 통째로 조용히 사라진다(재리뷰 실측) — 침묵이 신호가 된다."""
    repo = tmp_path / 'br'
    repo.mkdir()
    env = {'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t',
           'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t',
           'HOME': str(tmp_path), 'PATH': '/usr/bin:/bin'}

    def g(*a):
        subprocess.run(['git', '-C', str(repo), *a], check=True,
                       capture_output=True, text=True, env=env)
    g('init', '-q', '-b', 'main')
    (repo / 'base.txt').write_text('b\n')
    g('add', '-A'); g('commit', '-qm', 'c0')
    g('checkout', '-q', '-b', 'feat')
    (repo / 'f1.txt').write_text('1\n')
    (repo / 'f2.txt').write_text('2\n')
    g('add', '-A'); g('commit', '-qm', 'c1')
    g('checkout', '-q', 'main')          # 워크트리엔 f1/f2 가 없다
    assert not (repo / 'f1.txt').exists()

    out = tmp_path / 'r.html'
    subprocess.run(
        [sys.executable, str(Path(__file__).parent / 'diff_report.py'),
         '--repo', str(repo), '--range', 'main..feat',
         '--out', str(out), '--title', 't', '--code-base', 'http://h:8443'],
        check=True, capture_output=True, text=True)
    targets = _links_in(out.read_text())
    assert len(targets) == 2, targets


def test_rename_tile_matches_diff_body(tmp_path):
    """이동 + 1줄 수정이 '추가 1' 로 표시되는데 본문은 초록 200줄이면 서로 다른 말을 한다.
    --no-renames 로 분해해 타일과 본문이 같은 것을 가리키게 한다(재리뷰 실측)."""
    repo = tmp_path / 'mv'
    repo.mkdir()
    env = {'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t',
           'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t',
           'HOME': str(tmp_path), 'PATH': '/usr/bin:/bin'}

    def g(*a):
        subprocess.run(['git', '-C', str(repo), *a], check=True,
                       capture_output=True, text=True, env=env)
    g('init', '-q', '-b', 'main')
    (repo / 'big.txt').write_text('\n'.join(f'line{i}' for i in range(200)) + '\n')
    (repo / 'seed.txt').write_text('s\n')
    g('add', '-A'); g('commit', '-qm', 'c0')
    (repo / 'seed.txt').write_text('s2\n')
    g('add', '-A'); g('commit', '-qm', 'c1')
    g('mv', 'big.txt', 'moved.txt')
    lines = (repo / 'moved.txt').read_text().splitlines()
    lines[5] = 'CHANGED'
    (repo / 'moved.txt').write_text('\n'.join(lines) + '\n')
    g('add', '-A'); g('commit', '-qm', 'c2')

    stats = {p: (a, d) for a, d, p in dr.parse_numstat(str(repo), 'HEAD~2..HEAD')}
    assert 'moved.txt' in stats, stats
    renames = dr.rename_map(str(repo), 'HEAD~2..HEAD')
    add_tile, del_tile = stats['moved.txt']
    body = dr.file_diff(str(repo), 'HEAD~2..HEAD', 'moved.txt', renames.get('moved.txt'))
    plus = len([l for l in body.splitlines() if l.startswith('+') and not l.startswith('+++')])
    minus = len([l for l in body.splitlines() if l.startswith('-') and not l.startswith('---')])
    assert (add_tile, del_tile) == (plus, minus), (
        f'타일 +{add_tile}/-{del_tile} 인데 본문은 +{plus}/-{minus}')


def test_bracket_named_file_does_not_pull_in_siblings(tmp_path):
    """대괄호도 와일드매치다 — 형제 'a1.txt' 가 함께 변경돼 있으면 그것까지 잡는다.
    형제가 없으면 두 형태가 같은 답을 내서 차이가 안 보인다(재리뷰 실측)."""
    repo = tmp_path / 'br2'
    repo.mkdir()
    env = {'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t',
           'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t',
           'HOME': str(tmp_path), 'PATH': '/usr/bin:/bin'}

    def g(*a):
        subprocess.run(['git', '-C', str(repo), *a], check=True,
                       capture_output=True, text=True, env=env)
    g('init', '-q', '-b', 'main')
    (repo / 'a[1].txt').write_text('x\ny\n')
    (repo / 'a1.txt').write_text('x\ny\n')
    g('add', '-A'); g('commit', '-qm', 'c0')
    (repo / 'a1.txt').write_text('x\nDIGIT\n')
    g('add', '-A'); g('commit', '-qm', 'c1')
    (repo / 'a[1].txt').write_text('x\nBRACKET\n')
    g('add', '-A'); g('commit', '-qm', 'c2')

    raw = dr.file_diff(str(repo), 'HEAD~2..HEAD', 'a[1].txt')
    assert 'BRACKET' in raw
    assert 'DIGIT' not in raw, 'pathspec 이 형제 a1.txt 의 diff 까지 끌어왔다'


def test_numstat_keeps_path_with_tab():
    """-z 는 인용을 안 하므로 탭이 든 파일명은 필드가 늘어난다 — split 을 2회로 제한해야
    경로가 안 잘린다. 잘리면 '다른 파일과 충돌 가능한 그럴듯한 경로' 가 된다."""
    assert dr.numstat_rows('1\t1\ttab\there.txt\0') == [(1, 1, 'tab\there.txt')]


def test_commit_groups_and_range_stats_count_the_same_paths(tmp_path):
    """`parse_numstat`(범위)과 `commit_numstat`(커밋별)이 같은 규약이어야 한다.
    한쪽만 --no-renames 면 경로가 갈려 '머지·기타' 절에 유령 행이 뜬다(실측).
    두 목록이 같은 범위를 세야 한다는 이 파일의 기존 규율과 같은 자리다."""
    repo = tmp_path / 'grp'
    repo.mkdir()
    env = {'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t',
           'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t',
           'HOME': str(tmp_path), 'PATH': '/usr/bin:/bin'}

    def g(*a):
        subprocess.run(['git', '-C', str(repo), *a], check=True,
                       capture_output=True, text=True, env=env)
    g('init', '-q', '-b', 'main')
    (repo / 'big.txt').write_text('\n'.join(f'l{i}' for i in range(50)) + '\n')
    (repo / 'seed.txt').write_text('s\n')
    g('add', '-A'); g('commit', '-qm', 'c0')
    (repo / 'seed.txt').write_text('s2\n')
    g('add', '-A'); g('commit', '-qm', 'c1')
    g('mv', 'big.txt', 'moved.txt')
    g('add', '-A'); g('commit', '-qm', 'c2 rename')

    range_paths = {p for _, _, p in dr.parse_numstat(str(repo), 'HEAD~2..HEAD')}
    seen = set()
    for c in dr.parse_commits(str(repo), 'HEAD~2..HEAD'):
        seen.update(p for _, _, p in dr.commit_numstat(str(repo), c['sha']))
    assert not (range_paths - seen), f'커밋 그룹이 못 잡은 경로: {range_paths - seen}'

    html = _build(repo, tmp_path / 'r.html')
    assert '머지·기타' not in html, '유령 행 절이 생겼다'


# ── C안: 리네임을 리네임으로 렌더한다 ──────────────────────────────────────
# 리네임 감지를 끄면(--no-renames) 타일과 본문은 일치하지만 둘 다 "삭제하고 새로 만들었다"
# 라고 말한다. 실 커밋(리네임 148건)에서 렌더 6,829 → 65,170 줄로 부풀어 도구의 분량
# 상한(40,000)을 163% 넘겼다 — "첨부 가능한 크기로 닫는다"는 첫 계약이 깨진다. 실측.

@pytest.fixture()
def moved_repo(tmp_path):
    """200줄 파일을 옮기면서 1줄만 고친 저장소."""
    repo = tmp_path / 'mv2'
    repo.mkdir()
    env = {'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t',
           'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t',
           'HOME': str(tmp_path), 'PATH': '/usr/bin:/bin'}

    def g(*a):
        subprocess.run(['git', '-C', str(repo), *a], check=True,
                       capture_output=True, text=True, env=env)
    g('init', '-q', '-b', 'main')
    (repo / 'big.txt').write_text('\n'.join(f'line{i}' for i in range(200)) + '\n')
    (repo / 'seed.txt').write_text('s\n')
    g('add', '-A'); g('commit', '-qm', 'c0')
    (repo / 'seed.txt').write_text('s2\n')
    g('add', '-A'); g('commit', '-qm', 'c1')
    g('mv', 'big.txt', 'moved.txt')
    lines = (repo / 'moved.txt').read_text().splitlines()
    lines[5] = 'CHANGED'
    (repo / 'moved.txt').write_text('\n'.join(lines) + '\n')
    g('add', '-A'); g('commit', '-qm', 'c2')
    return repo


def test_rename_map_pairs_new_to_old(moved_repo):
    assert dr.rename_map(str(moved_repo), 'HEAD~2..HEAD') == {'moved.txt': 'big.txt'}


def test_rename_body_stays_small_and_says_it_moved(moved_repo):
    """옛 경로를 pathspec 에 함께 주면 git 이 원본을 본다 — 200줄이 아니라 실제 1줄."""
    renames = dr.rename_map(str(moved_repo), 'HEAD~2..HEAD')
    body = dr.file_diff(str(moved_repo), 'HEAD~2..HEAD', 'moved.txt', renames.get('moved.txt'))
    plus = [l for l in body.splitlines() if l.startswith('+') and not l.startswith('+++')]
    assert len(plus) == 1, f'본문 초록 {len(plus)}줄 — 이동을 신규 파일로 렌더했다'
    assert 'rename from big.txt' in body
    assert 'rename to moved.txt' in body


def test_rename_is_visible_in_the_report(moved_repo, tmp_path):
    """본문에 '이동이었다'가 남아야 한다. render_diff 가 rename 줄을 걷어내면
    타일 +1/-1 에 한 줄짜리 diff 만 남아 왜 그런지 알 수 없다."""
    html = _build(moved_repo, tmp_path / 'r.html')
    assert 'rename from big.txt' in html
    assert 'big.txt → moved.txt' in html          # 헤더에도 옛 경로가 보인다


def test_rename_does_not_blow_up_the_line_budget(moved_repo, tmp_path):
    """--no-renames 로 분해하면 같은 커밋이 두 블록 400여 줄이 된다(실측).
    렌더 분량이 파일 크기가 아니라 실제 변경에 비례해야 한다."""
    html = _build(moved_repo, tmp_path / 'r.html')
    code_lines = html.count('<div class="l ')
    assert code_lines < 60, f'렌더 {code_lines}줄 — 이동이 분해되어 분량이 부풀었다'


def test_rename_map_handles_multiple_renames_and_a_delete(rich_repo):
    """R 레코드는 세 필드(상태, 옛, 새)로 온다 — 보폭을 상태 letter 로 정하지 않으면
    정렬이 어긋나 멀쩡한 파일이 삭제로 오판된다(라운드 3 실측)."""
    m = dr.rename_map(str(rich_repo), 'HEAD~2..HEAD')
    assert m == {'sub/renamed.txt': 'sub/one.txt'}, m


def test_rename_map_stays_aligned_across_consecutive_renames(tmp_path):
    """리네임이 연달아 오면 보폭이 한 칸만 어긋나도 정렬이 무너져 **멀쩡한 파일이
    옛 경로로 오판**된다. 리네임 1건짜리 픽스처로는 i+=2 여도 우연히 통과한다(실측).
    최소 2건을 연속으로 둔다."""
    repo = tmp_path / 'mr'
    repo.mkdir()
    env = {'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t',
           'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t',
           'HOME': str(tmp_path), 'PATH': '/usr/bin:/bin'}

    def g(*a):
        subprocess.run(['git', '-C', str(repo), *a], check=True,
                       capture_output=True, text=True, env=env)
    g('init', '-q', '-b', 'main')
    for n in ('aaa.java', 'data_service.java', 'plain.txt'):
        (repo / n).write_text('\n'.join(f'c{i}' for i in range(30)) + '\n')
    g('add', '-A'); g('commit', '-qm', 'c0')
    (repo / 'plain.txt').write_text('touched\n')
    g('add', '-A'); g('commit', '-qm', 'c1')
    g('mv', 'aaa.java', 'aab.java')
    g('mv', 'data_service.java', 'data_service_v2.java')
    g('add', '-A'); g('commit', '-qm', 'c2 two renames')

    m = dr.rename_map(str(repo), 'HEAD~2..HEAD')
    assert m == {'aab.java': 'aaa.java',
                 'data_service_v2.java': 'data_service.java'}, m
    # 정렬이 어긋나면 여기서 옛 경로가 엉뚱한 짝에 붙는다
    for new, old in m.items():
        assert (repo / new).exists()
        assert not (repo / old).exists()


def test_non_utf8_file_does_not_kill_the_report(tmp_path):
    """UTF-8 이 아닌 파일이 섞이면 diff 를 읽다 리포트 생성 자체가 죽었다(실측:
    agent-win 의 NSIS 스크립트 3건). 깨진 글자를 보이는 편이 낫다."""
    repo = tmp_path / 'enc'
    repo.mkdir()
    env = {'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t',
           'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t',
           'HOME': str(tmp_path), 'PATH': '/usr/bin:/bin'}

    def g(*a):
        subprocess.run(['git', '-C', str(repo), *a], check=True,
                       capture_output=True, text=True, env=env)
    g('init', '-q', '-b', 'main')
    (repo / 'seed.txt').write_text('s\n')
    (repo / 'cp949.txt').write_bytes('가나다\n'.encode('cp949'))
    g('add', '-A'); g('commit', '-qm', 'c0')
    (repo / 'seed.txt').write_text('s2\n')
    g('add', '-A'); g('commit', '-qm', 'c1')
    (repo / 'cp949.txt').write_bytes('라마바\n'.encode('cp949'))
    g('add', '-A'); g('commit', '-qm', 'c2')

    html = _build(repo, tmp_path / 'r.html')      # 죽지 않아야 한다
    assert 'cp949.txt' in html


# ── 이슈 189번 1항 — 복귀 링크·CSS 전용 접이 ──────────────────────────────
def test_issue_url_renders_back_link(mini_repo, tmp_path):
    h = _build(mini_repo, tmp_path / 'r.html',
               extra=['--issue-url', 'https://192.0.2.8:8097/issues/207'])
    assert ('<a href="https://192.0.2.8:8097/issues/207">← 관제소 이슈</a>'
            in h)


def test_issue_url_rejects_non_http(mini_repo, tmp_path):
    r = _build_fail(mini_repo, tmp_path / 'x.html',
                    ['--issue-url', 'javascript:alert(1)'])
    assert '--issue-url' in (r.stderr + r.stdout)


def test_diff_blocks_fold_by_default_css_only(mini_repo, tmp_path):
    """파일 diff 는 전부 접힘 기본(크기 조건부 펼침 폐지) — 열 파일은 표
    앵커(:target)로 편다. <details> 가 남아 있으면 전역 접기가 닿지 않는다
    (닫힌 details 는 CSS 로 못 연다 — CSP 가 JS 를 막아 CSS 가 전부다)."""
    h = _build(mini_repo, tmp_path / 'r.html')
    # 닫는 태그로 잰다 — CSS 주석의 '<details>' 언급이 여는 꼴에 걸린다
    assert '</details>' not in h and '</summary>' not in h
    import re as _re
    # 파일 블록 체크박스(x-<slug>)는 checked 가 없다
    for m in _re.finditer(r'<input type="checkbox" class="tgl" id="(x-[^"]+)"([^>]*)>', h):
        tid, rest = m.group(1), m.group(2)
        if tid.startswith('x-g-') or tid == 'x-sum':
            continue
        assert 'checked' not in rest, f'{tid} 가 기본 펼침이다'
    # 앵커 점프 강제 펼침 — 전역 접힘(id 특이도)을 이기는 !important 가 계약
    assert '.f:target>.fc{display:block!important}' in h


def test_slug_collision_keeps_fold_toggles_independent(tmp_path):
    """slug 는 충돌한다('a/b.txt' 와 'a-b.txt' 가 같은 슬러그) — 체크박스
    id 가 겹치면 label 이 첫 checkbox 에만 붙어 두 번째 블록 머리가 첫
    블록을 토글한다(독립 리뷰 Minor, 실빌드 재현). tid 는 순번으로 유일."""
    repo = tmp_path / 'g3'
    repo.mkdir()
    env = {'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t',
           'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t',
           'HOME': str(tmp_path), 'PATH': '/usr/bin:/bin'}

    def g(*a):
        subprocess.run(['git', '-C', str(repo), *a], check=True,
                       capture_output=True, text=True, env=env)
    g('init', '-q', '-b', 'main')
    (repo / 'seed.txt').write_text('s\n')
    g('add', '.'); g('commit', '-qm', 'c0')
    (repo / 'a').mkdir()
    (repo / 'a' / 'b.txt').write_text('1\n')
    (repo / 'a-b.txt').write_text('2\n')
    g('add', '.'); g('commit', '-qm', 'c1')
    out = tmp_path / 'r.html'
    subprocess.run(
        [sys.executable, str(Path(__file__).parent / 'diff_report.py'),
         '--repo', str(repo), '--range', 'HEAD~1..HEAD',
         '--out', str(out), '--title', 't'],
        check=True, capture_output=True, text=True)
    html = out.read_text()
    tgl_ids = re.findall(r'class="tgl" id="([^"]+)"', html)
    assert len(tgl_ids) == len(set(tgl_ids)), f'중복 id: {tgl_ids}'


# ── 세션 메타 절 ──────────────────────────────────────────────────────────

def _sess_jsonl(tmp_path, name='sess.jsonl'):
    """스트리밍 dedup·합성 user·tool_result 전용·synthetic 모델·compact 가
    전부 밟히는 최소 세션 기록."""
    recs = [
        {'type': 'user', 'timestamp': '2026-08-31T01:00:00.000Z',
         'message': {'content': '작업 시작'}},
        {'type': 'user', 'timestamp': '2026-08-31T01:00:10.000Z',
         'message': {'content': '<system-reminder>합성 — 턴 아님</system-reminder>'}},
        {'type': 'user', 'timestamp': '2026-08-31T01:00:20.000Z',
         'message': {'content': [{'type': 'tool_result', 'content': 'ok'}]}},
        # 같은 message.id 청크 2줄 — input/cache 동일, output 은 마지막이 최종
        {'type': 'assistant', 'timestamp': '2026-08-31T01:01:00.000Z',
         'message': {'id': 'm1', 'model': 'claude-fable-5',
                     'usage': {'input_tokens': 100, 'output_tokens': 5,
                               'cache_creation_input_tokens': 10,
                               'cache_read_input_tokens': 1000},
                     'content': [{'type': 'tool_use', 'name': 'Bash'}]}},
        {'type': 'assistant', 'timestamp': '2026-08-31T01:01:05.000Z',
         'message': {'id': 'm1', 'model': 'claude-fable-5',
                     'usage': {'input_tokens': 100, 'output_tokens': 50,
                               'cache_creation_input_tokens': 10,
                               'cache_read_input_tokens': 1000},
                     'content': []}},
        {'type': 'assistant', 'timestamp': '2026-08-31T01:02:00.000Z',
         'message': {'id': 'm2', 'model': '<synthetic>',
                     'usage': {'input_tokens': 1, 'output_tokens': 2},
                     'content': [{'type': 'tool_use', 'name': 'Bash'},
                                 {'type': 'tool_use', 'name': 'Read'}]}},
        {'type': 'summary', 'summary': '압축'},
        {'type': 'attachment', 'timestamp': '2026-08-31T01:05:00.000Z'},
    ]
    p = tmp_path / name
    p.write_text('\n'.join(json.dumps(r, ensure_ascii=False) for r in recs),
                 encoding='utf-8')
    return p


def test_session_meta_dedups_streaming_chunks(tmp_path):
    """usage 를 message.id 없이 전부 더하면 청크 수만큼 부풀려진다 — 같은 id 는
    마지막 청크(최종 output)만 남아야 한다."""
    m = dr.parse_session_meta(_sess_jsonl(tmp_path))
    assert m['tokens'] == {'input': 101, 'output': 52,
                           'cache_creation': 10, 'cache_read': 1000}


def test_session_meta_counts_only_real_user_turns(tmp_path):
    m = dr.parse_session_meta(_sess_jsonl(tmp_path))
    assert m['turns'] == 1, 'tool_result 전용·합성(system-reminder) 은 턴이 아니다'


def test_session_meta_prefers_real_model_and_counts_tools(tmp_path):
    m = dr.parse_session_meta(_sess_jsonl(tmp_path))
    assert m['models'] == ['claude-fable-5'], '<synthetic> 은 실제 모델이 있으면 버린다'
    assert m['tools'] == {'Bash': 2, 'Read': 1}
    assert m['compact'] == 1


def test_session_meta_duration_spans_all_records(tmp_path):
    m = dr.parse_session_meta(_sess_jsonl(tmp_path))
    assert dr.fmt_duration(m['first_ts'], m['last_ts']) == '5분 0초'


def test_session_section_renders_from_explicit_jsonl(mini_repo, tmp_path):
    h = _build(mini_repo, tmp_path / 'r.html',
               extra=['--session-id', str(_sess_jsonl(tmp_path))])
    assert 'class="sess"' in h
    assert 'claude-fable-5' in h
    assert '구동 <b>5분 0초</b>' in h
    assert '입력 <b>101</b>' in h and '출력 <b>52</b>' in h
    assert '도구 <b>3회</b>(Bash 2 · Read 1)' in h
    assert 'compact <b>1회</b>' in h


def test_session_id_explicit_missing_is_rejected(mini_repo, tmp_path):
    """부탁받은 증적이 조용히 빠지면 안 된다 — 명시 지정 미발견은 하드 실패."""
    r = _build_fail(mini_repo, tmp_path / 'x.html',
                    ['--session-id', str(tmp_path / 'no-such.jsonl')])
    assert r.returncode != 0
    assert '세션 기록' in (r.stderr + r.stdout)


def test_session_autodetect_from_env(mini_repo, tmp_path):
    """발사 세션은 CLAUDE_CODE_SESSION_ID 만으로 세션 절이 실려야 한다 —
    스킬·호출부가 플래그를 잊어도 리포트에 남는 것이 이 기능의 요점."""
    sid = 'aaaabbbb-cccc-dddd-eeee-ffff00001111'
    proj = tmp_path / 'home' / '.claude' / 'projects' / 'p1'
    proj.mkdir(parents=True)
    _sess_jsonl(proj, f'{sid}.jsonl')
    h = _build(mini_repo, tmp_path / 'r.html',
               env_extra={'HOME': str(tmp_path / 'home'),
                          'CLAUDE_CODE_SESSION_ID': sid})
    assert 'class="sess"' in h and 'claude-fable-5' in h


def test_session_autodetect_miss_warns_but_builds(mini_repo, tmp_path):
    (tmp_path / 'home2' / '.claude' / 'projects').mkdir(parents=True)
    h = _build(mini_repo, tmp_path / 'r.html',
               env_extra={'HOME': str(tmp_path / 'home2'),
                          'CLAUDE_CODE_SESSION_ID': 'no-such-sid'})
    assert 'class="sess"' not in h
    assert '세션 절을 뺐다' in _build.last.stderr


def test_no_session_omits_section(mini_repo, tmp_path):
    sid = 'aaaabbbb-cccc-dddd-eeee-ffff00001111'
    proj = tmp_path / 'home' / '.claude' / 'projects' / 'p1'
    proj.mkdir(parents=True)
    _sess_jsonl(proj, f'{sid}.jsonl')
    h = _build(mini_repo, tmp_path / 'r.html', extra=['--no-session'],
               env_extra={'HOME': str(tmp_path / 'home'),
                          'CLAUDE_CODE_SESSION_ID': sid})
    assert 'class="sess"' not in h


def _broken_jsonl(dirpath, name='broken.jsonl'):
    """독립 리뷰 재현 2건 — usage 값이 문자열(TypeError), naive/aware timestamp
    혼합(fmt_duration 비교 TypeError). 미래 harness 형식 변경의 대역."""
    recs = [
        {'type': 'user', 'timestamp': '2026-08-31T01:00:00.000Z',
         'message': {'content': '작업'}},
        {'type': 'assistant', 'timestamp': '2026-08-31T01:01:00',  # naive
         'message': {'id': 'm1', 'model': 'claude-fable-5',
                     'usage': {'input_tokens': 'abc'}}},
    ]
    p = dirpath / name
    p.write_text('\n'.join(json.dumps(r) for r in recs), encoding='utf-8')
    return p


def test_session_broken_file_warns_but_builds_on_autodetect(mini_repo, tmp_path):
    """파일이 '있어도' 내용이 변칙이면 죽던 회귀 경로(독립 리뷰 Important) —
    자동 감지는 best-effort 라 리포트 생성 자체를 막으면 안 된다."""
    sid = 'aaaabbbb-cccc-dddd-eeee-ffff00002222'
    proj = tmp_path / 'home' / '.claude' / 'projects' / 'p1'
    proj.mkdir(parents=True)
    _broken_jsonl(proj, f'{sid}.jsonl')
    h = _build(mini_repo, tmp_path / 'r.html',
               env_extra={'HOME': str(tmp_path / 'home'),
                          'CLAUDE_CODE_SESSION_ID': sid})
    assert 'class="sess"' not in h
    assert '파싱 실패' in _build.last.stderr


def test_session_broken_file_explicit_rejected_cleanly(mini_repo, tmp_path):
    r = _build_fail(mini_repo, tmp_path / 'x.html',
                    ['--session-id', str(_broken_jsonl(tmp_path))])
    assert r.returncode != 0
    assert '파싱 실패' in r.stderr
    assert 'Traceback' not in r.stderr, '명시 경로도 traceback 아닌 정돈된 거절'


# ── 캡처 갤러리(--image) ────────────────────────────────────────────────────
# 증적 캡처를 리포트 안에서 갤러리로 본다. 콘솔 열람 경로의 CSP 가 스크립트를
# 막고 이미지는 data: 만 열므로(console.py REPORT_CSP) — JS 라이트박스 없이
# base64 + HTML popover 로만 그린다. 자체 완결 계약은 그대로다.

PIL = pytest.importorskip('PIL')   # 갤러리 그물은 Pillow 가 있어야 돈다


def _png(path, w=1200, h=800, color=(200, 40, 40), mode='RGB'):
    from PIL import Image
    Image.new(mode, (w, h), color).save(path)
    return path


def test_parse_images_missing_file_fails_loudly(tmp_path):
    with pytest.raises(SystemExit, match='없다'):
        dr.parse_images([f'라벨={tmp_path / "nope.png"}'])


def test_parse_images_non_image_fails_loudly(tmp_path):
    t = tmp_path / 't.txt'
    t.write_text('not an image')
    with pytest.raises(SystemExit, match='이미지'):
        dr.parse_images([f'라벨={t}'])


def test_encode_images_shrinks_and_makes_data_uris(tmp_path):
    p = _png(tmp_path / 'big.png', 3000, 2000)
    [it] = dr.encode_images([('큰 캡처', str(p))])
    assert it['label'] == '큰 캡처' and it['kind'] == 'one'
    [im] = it['imgs']
    assert im['full'].startswith('data:image/') and im['thumb'].startswith('data:image/')
    assert max(im['w'], im['h']) <= dr.IMAGE_FULL_MAX, '긴 변이 상한으로 줄어야 한다'
    assert len(im['thumb']) < len(im['full'])


def test_open_image_normalizes_palette_with_transparency_without_warning(tmp_path):
    """tRNS 를 가진 P 모드 PNG(pngquant 류 최적화 캡처) — 옛 코드는 convert('RGB')
    에서 Pillow 경고를 튀기고(I1), P 모드 축소는 NEAREST 라 텍스트가 계단졌다(I2).
    열 때 RGBA 로 풀어 둘 다 닫는다."""
    import warnings
    from PIL import Image
    p = tmp_path / 'p.png'
    im = Image.new('RGBA', (300, 200), (255, 0, 0, 128)).quantize(colors=8)
    im.save(p)   # P + transparency(bytes)
    assert Image.open(p).mode == 'P' and Image.open(p).info.get('transparency') is not None
    with warnings.catch_warnings():
        warnings.simplefilter('error')
        img = dr._open_image(str(p), 'p.png')
        assert img.mode == 'RGBA'
        [it] = dr.encode_images([('p', str(p))])
    assert it['imgs'][0]['full'].startswith('data:image/')


def test_open_image_palette_without_transparency_becomes_rgb(tmp_path):
    from PIL import Image
    p = tmp_path / 'p.png'
    Image.new('RGB', (300, 200), (0, 128, 0)).quantize(colors=4).save(p)
    assert Image.open(p).mode == 'P'
    assert dr._open_image(str(p), 'p').mode == 'RGB'


def test_open_image_applies_exif_orientation(tmp_path):
    from PIL import Image
    p = tmp_path / 'r.jpg'
    im = Image.new('RGB', (400, 200), (0, 0, 255))
    exif = im.getexif()
    exif[0x0112] = 6   # 90° 회전
    im.save(p, exif=exif)
    assert dr._open_image(str(p), 'r').size == (200, 400)


def test_parse_images_directory_skips_dotfiles(tmp_path):
    d = tmp_path / 'ev'
    d.mkdir()
    for n in ('.hidden.png', '._apple.png', 'ok.png'):
        (d / n).write_bytes(b'')
    assert [l for l, _ in dr.parse_images([f'x={d}'])] == ['x/ok']


def test_final_report_over_upload_cap_is_refused(mini_repo, tmp_path, monkeypatch):
    """이미지 몫(6MB)만 닫으면 diff 가 큰 리포트에 캡처를 얹어 8MB 를 넘긴다 —
    그때 issue-report 는 'diff 범위를 좁혀라'로 거절해 원인과 다른 안내를 준다(I3).
    도구가 최종 크기를 먼저 세고, 넘치면 산출물을 남기지 않는다."""
    monkeypatch.setattr(dr, 'MAX_REPORT_BYTES', 4 * 1024)
    a = _png(tmp_path / 'a.png', 600, 400)
    out = tmp_path / 'r.html'
    args = dr.build_parser().parse_args(
        ['--repo', str(mini_repo), '--range', 'HEAD~2..HEAD', '--out', str(out),
         '--title', 't', '--no-session', '--image', f'a={a}'])
    # '리포트가' 로 좁힌다 — '상한' 은 이미지 몫 게이트 문구에도 들어 어느 쪽이 발화했는지 못 가른다
    with pytest.raises(SystemExit, match='리포트가'):
        dr.build(args)
    assert not out.exists()


def test_encode_images_count_cap_refuses(tmp_path, monkeypatch):
    monkeypatch.setattr(dr, 'MAX_IMAGES', 2)
    ps = [(f'c{i}', str(_png(tmp_path / f'{i}.png', 100, 100))) for i in range(3)]
    with pytest.raises(SystemExit, match='장'):
        dr.encode_images(ps)


def test_encode_images_bytes_cap_refuses(tmp_path, monkeypatch):
    # 조용히 자르지 않는다 — 8MB 업로드 상한(watchdog issue_report)에 걸리면
    # 관제소가 거절하는데 그 절단은 여기서 먼저 보여야 한다.
    monkeypatch.setattr(dr, 'MAX_IMAGE_BYTES', 1000)
    p = _png(tmp_path / 'n.png', 800, 600)
    with pytest.raises(SystemExit, match='KB'):
        dr.encode_images([('c', str(p))])


def test_gallery_renders_thumbs_and_popover_lightboxes(mini_repo, tmp_path):
    """라이트박스는 앵커(:target)가 아니라 **popover** 다 — 스크립트 없이 ESC·바깥
    클릭으로 닫히고(light dismiss), 다른 장을 열면 현재 장이 자동으로 닫힌다.
    사용자 요구(2026-09-04): 확대 뒤 클릭이나 ESC 로 닫혀야 한다."""
    a = _png(tmp_path / 'a.png', color=(10, 10, 200))
    b = _png(tmp_path / 'b.png', color=(10, 200, 10))
    h = _build(mini_repo, tmp_path / 'r.html',
               extra=['--image', f'로그인 <전>={a}', '--image', f'로그인 후={b}'])
    assert 'class="gal"' in h and '캡처' in h
    assert '로그인 &lt;전&gt;' in h, '라벨은 escape 되어야 한다'
    # 썸네일(button) → popover 라이트박스
    assert h.count('class="gal-it"') == 2
    assert 'popovertarget="img-1"' in h and 'popovertarget="img-2"' in h
    assert h.count(' popover>') == 2 or h.count(' popover ') == 2
    assert re.search(r'id="img-1"[^>]*\spopover', h)
    # 라이트박스끼리 이전/다음, 이미지 자체를 누르면 닫힘(hide)
    box1 = re.search(r'<div class="lb" id="img-1".*?</div>\s*</div>', h, re.S).group(0)
    box2 = re.search(r'<div class="lb" id="img-2".*?</div>\s*</div>', h, re.S).group(0)
    # 이전/다음은 썸네일 버튼(popover 밖)을 가리키는 label — popover 안의 버튼으로
    # 열면 '중첩'이라 현재 장이 안 닫히고 겹쳐 쌓인다(Playwright 실측).
    assert 'id="th-1"' in h and 'id="th-2"' in h
    assert '<label class="lb-nav lb-next" for="th-2"' in box1 and 'lb-prev' not in box1
    assert '<label class="lb-nav lb-prev" for="th-1"' in box2 and 'lb-next' not in box2
    assert 'popovertarget="img-2"' not in box1, '라이트박스 안에서 다른 장을 직접 열지 않는다'
    assert re.search(r'popovertarget="img-1"\s+popovertargetaction="hide"[^>]*>\s*<img', box1), \
        '이미지 자체가 닫기 버튼이어야 한다'
    assert 'class="lb-bg" tabindex="-1" popovertarget="img-1" popovertargetaction="hide"' in box1, \
        '이미지 바깥(어두운 영역)도 닫기 — 오버레이가 뷰포트 전체라 light dismiss 가 안 걸린다'
    assert 'href="#img-' not in h, '앵커 라이트박스는 폐지(:target 은 ESC 로 못 닫는다)'
    # 키보드 이전/다음(이슈 #783): 장 안에 탭 가능한 것이 없어야 Tab·Shift+Tab 이 이웃
    # 썸네일로 가고, 그 포커스가 열린 장의 › · ‹ 고리로 비친다
    for box in (box1, box2):
        assert not re.search(r'<button(?![^>]*tabindex="-1")', box), '장 안 버튼은 모두 탭 순서 밖'
    assert '#imgs:has(#th-2:focus-visible) #img-1>.lb-next' in h
    assert '#imgs:has(#th-1:focus-visible) #img-2>.lb-prev' in h
    assert '#img-1>.lb-prev' not in h and '#img-2>.lb-next' not in h, '없는 ‹ › 에는 고리 규칙도 없다'
    assert '다음 Tab, 고른 뒤 Enter' in box1 and '이전 Shift+Tab, 고른 뒤 Enter' in box2
    # 자체 완결·CSP: src 는 전부 data:, 스크립트 없음
    assert all(s.startswith('data:image/') for s in re.findall(r'<img[^>]+src="([^"]+)"', h))
    assert '<script' not in h
    assert '캡처 2장' in _build.last.stdout
    # popover 미지원 브라우저 대비 — UA 의 [popover] 숨김 규칙이 없으면 .lb 가 fixed
    # 블록으로 페이지를 덮는다(2차 리뷰 실측). author CSS 가 display:none 을 가져야 한다.
    assert '.lb{display:none' in h


def test_gallery_sits_between_live_and_tiles(mini_repo, tmp_path):
    a = _png(tmp_path / 'a.png', 100, 100)
    h = _build(mini_repo, tmp_path / 'r.html',
               extra=CARD + ['--live', '슬롯=http://h:8182/', '--image', f'c={a}'])
    order = [h.index(k) for k in ('class="card"', 'class="live"', 'class="gal"',
                                  'class="tiles"')]
    assert order == sorted(order), f'렌더 순서 계약 위반: {order}'


def test_no_image_flag_no_gallery(mini_repo, tmp_path):
    h = _build(mini_repo, tmp_path / 'r.html')
    assert 'class="gal"' not in h and 'class="lb"' not in h


def test_parse_images_directory_expands_sorted_with_prefixed_labels(tmp_path):
    # 증적은 한 디렉터리에 모이는 게 규칙(CLAUDE.md 증적 2곳) — 장마다 손으로
    # 적지 않고 디렉터리 하나로 싣는다. 라벨은 '접두/파일명(확장자 없이)'.
    d = tmp_path / 'ev'
    d.mkdir()
    for n in ('02-after.png', '01-before.png', 'notes.txt', '03-x.PNG'):
        (d / n).write_bytes(b'')
    out = dr.parse_images([f'키트={d}'])
    assert [l for l, _ in out] == ['키트/01-before', '키트/02-after', '키트/03-x']
    assert all(p.startswith(str(d)) for _, p in out)


def test_parse_images_empty_directory_fails_loudly(tmp_path):
    d = tmp_path / 'empty'
    d.mkdir()
    with pytest.raises(SystemExit, match='이미지가 없다'):
        dr.parse_images([f'키트={d}'])


def test_gallery_from_directory_at_cli(mini_repo, tmp_path):
    d = tmp_path / 'ev'
    d.mkdir()
    _png(d / 'b.png', 100, 100)
    _png(d / 'a.png', 100, 100)
    h = _build(mini_repo, tmp_path / 'r.html', extra=['--image', f'증적={d}'])
    assert h.count('class="gal-it"') == 2
    assert h.index('증적/a') < h.index('증적/b')


# ── 범위 diff 의 이미지 자동 수집(--images-from-range) ─────────────────────
# 증적을 커밋한 판이면 플래그 하나로 갤러리가 된다. 옵트인이다 — 아이콘 같은
# UI 자산이 섞일 수 있어 기본으로 켜지 않는다. 삭제된 이미지는 빠진다.

@pytest.fixture()
def image_repo(mini_repo, tmp_path):
    def g(*args):
        subprocess.run(['git', '-C', str(mini_repo), *args], check=True,
                       capture_output=True, text=True,
                       env={'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t',
                            'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t',
                            'HOME': str(tmp_path), 'PATH': '/usr/bin:/bin'})
    ev = mini_repo / 'evidence'
    ev.mkdir()
    _png(ev / 'gone.png', 60, 60)
    g('add', '.'); g('commit', '-qm', 'c3 gone')
    _png(ev / 'shot-1.png', 120, 80, (0, 0, 0))
    _png(ev / 'shot-2.png', 120, 80, (255, 255, 255))
    (mini_repo / 'note.txt').write_text('n\n')
    g('rm', '-q', 'evidence/gone.png')
    g('add', '.'); g('commit', '-qm', 'c4 shots')
    return mini_repo


def test_range_images_collects_added_skips_deleted(image_repo):
    got = dr.range_images(str(image_repo), 'HEAD~1..HEAD')
    assert [l for l, _ in got] == ['evidence/shot-1.png', 'evidence/shot-2.png']
    assert all(isinstance(src, bytes) and src[:4] == b'\x89PNG' for _, src in got)


def test_range_images_reads_range_end_not_worktree(image_repo, tmp_path):
    # 범위 끝 커밋의 바이트를 읽는다 — 작업본이 다른 곳을 가리켜도(머지 큐가
    # 워크트리를 지운 뒤 메인 트리에서 만드는 경우) 같은 결과여야 한다.
    (image_repo / 'evidence' / 'shot-1.png').write_bytes(b'garbage')
    [(_, src), _] = dr.range_images(str(image_repo), 'HEAD~1..HEAD')
    assert src[:4] == b'\x89PNG'


def test_images_from_range_flag_renders_gallery(image_repo, tmp_path):
    h = _build(image_repo, tmp_path / 'r.html', extra=['--images-from-range'])
    assert h.count('class="gal-it"') == 2
    assert 'evidence/shot-1.png' in h and 'gone.png' not in h.split('class="gal"')[1].split('class="tiles"')[0]


def test_images_from_range_without_images_no_gallery(mini_repo, tmp_path):
    h = _build(mini_repo, tmp_path / 'r.html', extra=['--images-from-range'])
    assert 'class="gal"' not in h


def test_images_from_range_and_explicit_are_summed(image_repo, tmp_path):
    a = _png(tmp_path / 'x.png', 50, 50)
    h = _build(image_repo, tmp_path / 'r.html',
               extra=['--images-from-range', '--image', f'x={a}'])
    assert h.count('class="gal-it"') == 3 and '캡처 3장' in _build.last.stdout


def test_images_from_range_and_explicit_share_caps(image_repo, tmp_path, monkeypatch):
    monkeypatch.setattr(dr, 'MAX_IMAGES', 2)
    a = _png(tmp_path / 'x.png', 50, 50)
    srcs = dr.parse_images([f'x={a}']) + dr.range_images(str(image_repo), 'HEAD~1..HEAD')
    with pytest.raises(SystemExit, match='3장'):
        dr.encode_images(srcs)


def test_range_images_rejects_single_ref(image_repo):
    # 단일 ref 는 diff 가 작업본 대조라 바이트를 HEAD 에서 읽으면 옛 장이 조용히 실린다
    with pytest.raises(SystemExit, match='A..B'):
        dr.range_images(str(image_repo), 'HEAD~1')


def test_range_images_count_cap_checked_before_reading_blobs(image_repo, monkeypatch):
    monkeypatch.setattr(dr, 'MAX_IMAGES', 1)
    calls = []
    real = dr.subprocess.run
    def spy(cmd, **kw):
        if 'show' in cmd:
            calls.append(cmd)
        return real(cmd, **kw)
    monkeypatch.setattr(dr.subprocess, 'run', spy)
    with pytest.raises(SystemExit, match='상한'):
        dr.range_images(str(image_repo), 'HEAD~1..HEAD')
    assert calls == [], 'blob 을 읽기 전에 거절해야 한다'


# ── before/after 비교(--compare) ────────────────────────────────────────────
# 증적 룰은 한 주제의 before/after 를 같은 디렉터리에 두라 한다 — 리포트에서도
# 두 장이 나란히 보여야 비교가 된다. 갤러리 안에서 한 항목(2열)이고, 라이트박스도
# 두 장을 나란히 연다. 장수 상한엔 2장으로 센다.

def test_parse_compare_splits_on_pipe(tmp_path):
    a = _png(tmp_path / 'a.png', 10, 10)
    b = _png(tmp_path / 'b.png', 10, 10)
    [(label, pa, pb)] = dr.parse_compare([f'복사 팝업={a}|{b}'])
    assert label == '복사 팝업' and pa.endswith('a.png') and pb.endswith('b.png')


def test_parse_compare_malformed_fails_loudly(tmp_path):
    a = _png(tmp_path / 'a.png', 10, 10)
    for bad in [f'x={a}', f'x={a}|', f'x=|{a}', f'x={a}|{tmp_path}/nope.png']:
        with pytest.raises(SystemExit):
            dr.parse_compare([bad])


def test_compare_renders_pair_item_and_pair_lightbox(mini_repo, tmp_path):
    a = _png(tmp_path / 'a.png', 400, 300, (0, 0, 0))
    b = _png(tmp_path / 'b.png', 400, 300, (255, 255, 255))
    c = _png(tmp_path / 'c.png', 100, 100)
    h = _build(mini_repo, tmp_path / 'r.html',
               extra=['--image', f'단독={c}', '--compare', f'팝업={a}|{b}'])
    assert h.count('class="gal-it pair"') == 1 and h.count('class="gal-it"') == 1
    box = re.search(r'<div class="lb pair" id="img-2".*?</div>\s*</div>', h, re.S).group(0)
    assert box.count('<img') == 2 and '전' in box and '후' in box
    assert 'for="th-1"' in box, '이전 항목으로'
    assert '캡처 3장' in _build.last.stdout, '비교 한 쌍은 2장으로 센다'
    assert '2항목 · 3장' in h, '라이트박스 i/n 은 항목 번호라 헤더가 항목·장을 갈라 보여야 한다'


def test_compare_counts_two_toward_cap(tmp_path, monkeypatch):
    monkeypatch.setattr(dr, 'MAX_IMAGES', 2)
    a = _png(tmp_path / 'a.png', 10, 10)
    b = _png(tmp_path / 'b.png', 10, 10)
    with pytest.raises(SystemExit, match='장'):
        dr.encode_images([('c', str(a))], [('p', str(a), str(b))])


# ── 관제소 링크(--console) ────────────────────────────────────────────────
# 리포트는 폰에서 읽는 산출물인데 파일 링크만 code-server(기기에 mkcert CA 가
# 있어야 webview 가 산다)로 갔다. 읽는 축은 관제소 `/code`·`/git`(오브젝트 DB 에서
# 어떤 sha 든 렌더)로 가르고, 고치는 축(code-server)은 「편집」으로 남긴다.

_SHA = r'[0-9a-f]{40}'


def _mk_repo(tmp_path, name):
    repo = tmp_path / name
    repo.mkdir()
    env = {'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t',
           'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t',
           'HOME': str(tmp_path), 'PATH': '/usr/bin:/bin'}

    def g(*a, cwd=None):
        return subprocess.run(['git', '-C', str(cwd or repo), *a], check=True,
                              capture_output=True, text=True, env=env).stdout.strip()
    g('init', '-q', '-b', 'main')
    return repo, g


def _branch_repo(tmp_path):
    """main 이 앞으로 간 사이 feat 이 갈라진 저장소 — merge-base ≠ A 인 경우.
    (feat 은 app.min.js(접힘)·long.txt(600줄 초과)·gone.txt(삭제)·small.txt 를 만진다)"""
    repo, g = _mk_repo(tmp_path, 'b')
    (repo / 'seed.txt').write_text('s\n')
    (repo / 'gone.txt').write_text('bye\n')
    g('add', '.'); g('commit', '-qm', 'c0')
    g('checkout', '-qb', 'feat')
    (repo / 'app.min.js').write_text('var a=1\n')
    (repo / 'long.txt').write_text(''.join(f'{i}\n' for i in range(700)))
    (repo / 'small.txt').write_text('x\n')
    g('rm', '-q', 'gone.txt')
    g('add', '.'); g('commit', '-qm', 'c1 feat')
    g('checkout', '-q', 'main')
    (repo / 'seed.txt').write_text('main moved\n')
    g('add', '.'); g('commit', '-qm', 'c2 main moved')
    return repo, g


def _build_inproc(repo, out, extra, monkeypatch, registry, rng='HEAD~2..HEAD'):
    """subprocess 가 아니라 프로세스 안에서 — 관제소 레지스트리를 monkeypatch 로
    갈아 끼우기 위해서다(진짜 watchdog config 를 읽으면 tmp 저장소는 늘 미등록)."""
    monkeypatch.delenv('CLAUDE_CODE_SESSION_ID', raising=False)
    monkeypatch.setattr(dr, 'load_console_registry', lambda: registry)
    args = dr.build_parser().parse_args(
        ['--repo', str(repo), '--range', rng, '--out', str(out), '--title', 't', *extra])
    dr.build(args)
    return out.read_text()


def test_no_console_links_by_default(mini_repo, tmp_path):
    """자체 완결 계약 — 플래그 없이는 관제소 흔적이 없다(첨부본이 이 경로를 탄다)."""
    html = _build(mini_repo, tmp_path / 'r.html')
    assert '/code/' not in html and '/git/' not in html
    assert '관제소에서 범위 diff' not in html


def test_console_repo_key_resolves_main_and_worktree(tmp_path):
    """리포트는 대개 워크트리에서 만든다 — 워크트리 경로도 메인 저장소의 키로 풀려야
    한다(git-common-dir). 등록 밖은 조용히 링크를 빼지 않고 거절한다."""
    repo, g = _mk_repo(tmp_path, 'k')
    (repo / 'a.txt').write_text('a\n')
    g('add', '.'); g('commit', '-qm', 'c0')
    wt = tmp_path / 'k-wt'
    g('worktree', 'add', '-q', str(wt), '-b', 'wt')
    registry = {'other': str(tmp_path / 'nope'), 'mine': str(repo)}
    assert dr.console_repo_key(str(repo), registry) == 'mine'
    assert dr.console_repo_key(str(wt), registry) == 'mine'
    with pytest.raises(SystemExit, match='등록되지 않은'):
        dr.console_repo_key(str(repo), {'other': str(tmp_path / 'nope')})


def test_console_urls_are_pure_and_encoded():
    a, b = 'a' * 40, 'b' * 40
    assert dr.range_url('http://h:8097', 'edge', a, b) == f'http://h:8097/git/edge/{a}...{b}'
    v = dr.view_url('http://h:8097', 'edge', b, '문서 모음/가 나.md', 12)
    assert v.startswith(f'http://h:8097/code/edge/{b}/blob/') and v.endswith('#L12')
    assert ' ' not in v and '/blob/%EB%AC%B8' in v and '%2F' not in v   # 경로 구분자는 남는다
    assert dr.view_url('http://h:8097', 'edge', b, 'x.py', None).endswith('/blob/x.py')
    d = dr.file_diff_url('http://h:8097', 'edge', b, 'a/b c.py', a)
    assert d == f'http://h:8097/code/edge/{b}/diff/a/b%20c.py?a={a}&b={b}'


def test_console_links_pin_shas_not_branch_names(tmp_path, monkeypatch):
    """범위에 브랜치명을 줘도 링크는 sha 다 — 워크트리 브랜치는 머지 뒤 지워지고
    기준 브랜치는 움직인다. 범위 링크는 A...B(관제소 /git 이 merge-base 로 눕힌다),
    파일 보기는 B 의 blob + 첫 hunk 행."""
    repo, g = _branch_repo(tmp_path)
    main_sha, feat_sha = g('rev-parse', 'main'), g('rev-parse', 'feat')
    html = _build_inproc(repo, tmp_path / 'r.html', ('--console', 'http://h:8097'),
                         monkeypatch, {'mine': str(repo)}, rng='main..feat')
    assert f'href="http://h:8097/git/mine/{main_sha}...{feat_sha}"' in html
    assert '관제소에서 범위 diff' in html
    assert f'href="http://h:8097/code/mine/{feat_sha}/blob/small.txt#L1"' in html
    assert '보기 · 1행' in html
    for u in re.findall(r'href="(http://h:8097[^"]*)"', html):
        assert 'main' not in u and 'feat' not in u, u


def test_console_file_diff_link_only_where_inline_diff_is_missing(tmp_path, monkeypatch):
    """인라인 diff 가 있는 파일엔 안 붙고, 접힌(생성물)·잘린(600줄 초과) 파일엔
    「이 파일 diff」가 붙는다. a 는 A 가 아니라 **merge-base** — 관제소 diff 는 끝점끼리
    비교라 A 를 주면 리포트(공통조상 기준)와 다른 diff 가 뜬다."""
    repo, g = _branch_repo(tmp_path)
    feat_sha, mb = g('rev-parse', 'feat'), g('merge-base', 'main', 'feat')
    assert mb != g('rev-parse', 'main')
    html = _build_inproc(repo, tmp_path / 'r.html', ('--console', 'http://h:8097'),
                         monkeypatch, {'mine': str(repo)}, rng='main..feat')
    q = f'?a={mb}&amp;b={feat_sha}'          # 속성 안이라 & 는 &amp; 다(브라우저가 되돌린다)
    assert f'href="http://h:8097/code/mine/{feat_sha}/diff/app.min.js{q}"' in html
    assert f'href="http://h:8097/code/mine/{feat_sha}/diff/long.txt{q}"' in html
    assert f'/diff/small.txt{q}' not in html
    assert html.count('이 파일 diff') == 2


def test_console_deleted_file_views_before_state(tmp_path, monkeypatch):
    """삭제된 파일의 「보기」는 B 에 없어 404 가 된다 — 지운 전(merge-base) blob 으로 건다."""
    repo, g = _branch_repo(tmp_path)
    feat_sha, mb = g('rev-parse', 'feat'), g('merge-base', 'main', 'feat')
    html = _build_inproc(repo, tmp_path / 'r.html', ('--console', 'http://h:8097'),
                         monkeypatch, {'mine': str(repo)}, rng='main..feat')
    assert f'href="http://h:8097/code/mine/{mb}/blob/gone.txt"' in html
    assert '보기 · 삭제 전' in html
    assert f'/code/mine/{feat_sha}/blob/gone.txt' not in html


def test_console_budget_overflow_lists_remaining_file_diffs(tmp_path, monkeypatch):
    """총량 상한에 걸려 생략한 파일들은 이름만 남고 본문이 없었다 — 관제소 링크가
    있으면 그 파일들의 「이 파일 diff」 목록을 낸다."""
    repo, g = _branch_repo(tmp_path)
    feat_sha, mb = g('rev-parse', 'feat'), g('merge-base', 'main', 'feat')
    monkeypatch.setattr(dr, 'MAX_TOTAL_LINES', 5)
    html = _build_inproc(repo, tmp_path / 'r.html', ('--console', 'http://h:8097'),
                         monkeypatch, {'mine': str(repo)}, rng='main..feat')
    assert '분량 상한' in html
    # 상한 뒤로 밀린 파일마다 링크 — small.txt 가 그 자리다(long.txt 가 예산을 먹는다)
    assert f'href="http://h:8097/code/mine/{feat_sha}/diff/small.txt?a={mb}&amp;b={feat_sha}"' in html


def test_console_refuses_unregistered_repo_and_missing_config(mini_repo, tmp_path, monkeypatch):
    with pytest.raises(SystemExit, match='등록되지 않은'):
        _build_inproc(mini_repo, tmp_path / 'r.html', ('--console', 'http://h:8097'),
                      monkeypatch, {'edge': str(tmp_path / 'elsewhere')})
    with pytest.raises(SystemExit, match='관제소 설정'):
        _build_inproc(mini_repo, tmp_path / 'r.html', ('--console', 'http://h:8097'),
                      monkeypatch, None)


def test_console_malformed_base_fails_loudly(mini_repo, tmp_path, monkeypatch):
    for bad in ['h:8097', 'http://h:8097/sub', 'ftp://h']:
        with pytest.raises(SystemExit, match='--console'):
            _build_inproc(mini_repo, tmp_path / 'r.html', ('--console', bad),
                          monkeypatch, {'mine': str(mini_repo)})


def test_code_server_link_is_now_labeled_edit(mini_repo, tmp_path):
    """세 축 규칙 — 읽을 거면 관제소, 고칠 거면 code-server. 라벨이 그 축을 말한다."""
    html = _build(mini_repo, tmp_path / 'r.html', ('--code-base', 'http://h:8443'))
    assert '>편집<' in html
    assert '열기 ·' not in html


# ── render_diff 손잡이(이슈 #380 Task 12) ────────────────────────────────
# 이 모듈은 소비자가 여럿인 공용 모듈이라 키워드로만 넓힌다 — 기본값이 지금 동작이고,
# 그걸 지키는 그물이 아래 첫 테스트다.

def test_render_diff_default_unchanged():
    """기존 소비자(gitlog·codeview·자기 자신)가 한 줄도 안 바뀌어야 한다."""
    t = "--- a/x\n+++ b/x\n@@ -1 +1 @@\n-old\n+new\n"
    before = dr.render_diff(t, 600)
    after = dr.render_diff(t, 600, side=False, words=False)
    assert before == after


def test_render_diff_words_marks_only_changed_token():
    t = "--- a/x\n+++ b/x\n@@ -1 +1 @@\n-const timeout = 30\n+const timeout = 45\n"
    body, _, _ = dr.render_diff(t, 600, words=True)
    assert "<mark>30</mark>" in body and "<mark>45</mark>" in body
    assert "<mark>timeout</mark>" not in body


def test_render_diff_words_falls_back_on_unpaired_lines():
    """추가만 있는 덩어리는 쌍을 못 맞춘다 — 줄 단위 그대로.

    **짝이 맞는 덩어리를 같은 문서에 함께 넣는다**(리뷰 I-7): `"<mark>" not in`
    한 줄만 두면 낱말 표시를 통째로 꺼도 초록이라 그물이 아니다. 하나는 표시되고
    하나는 안 된다는 대비가 서야 이 갈래를 잰다."""
    t = ("--- a/x\n+++ b/x\n"
         "@@ -1 +1 @@\n-const timeout = 30\n+const timeout = 45\n"   # 1:1 — 낱말
         "@@ -9,0 +10,2 @@\n+one\n+two\n")                            # 0:2 — 줄 단위
    body, _, _ = dr.render_diff(t, 600, words=True)
    assert "<mark>30</mark>" in body and "<mark>45</mark>" in body
    assert "<mark>one</mark>" not in body and "<mark>two</mark>" not in body
    assert body.count("<mark>") == 2                    # 짝 없는 두 줄은 마크가 0개다
    assert "one" in body and "two" in body              # 줄 자체는 그대로 있다


def test_render_diff_words_falls_back_when_the_counts_differ():
    """삭제 2 · 추가 3 이면 짝이 아니다 — `zip_longest` 로 빈 손을 짝지으면 남는
    줄이 통째로 강조돼 "무엇이 바뀌었나" 를 하나도 못 말한다.

    문서에 짝 맞는 덩어리(1:1)를 함께 넣는 이유는 위와 같다 — `_word_pairs` 의
    이 절반은 여태 그물이 **하나도 없었다**(리뷰 I-7)."""
    t = ("--- a/x\n+++ b/x\n"
         "@@ -1 +1 @@\n-const timeout = 30\n+const timeout = 45\n"   # 1:1 — 낱말
         "@@ -20,2 +20,3 @@\n-alpha = 1\n-beta = 2\n"
         "+alpha = 7\n+beta = 8\n+gamma = 9\n")                      # 2:3 — 줄 단위
    body, _, _ = dr.render_diff(t, 600, words=True)
    assert "<mark>30</mark>" in body and "<mark>45</mark>" in body
    assert body.count("<mark>") == 2
    for token in ("<mark>7</mark>", "<mark>8</mark>", "<mark>9</mark>",
                  "<mark>gamma = 9</mark>"):
        assert token not in body, token
    assert "gamma = 9" in body                          # 줄 단위로는 그대로 있다


def test_render_diff_side_emits_two_columns():
    t = "--- a/x\n+++ b/x\n@@ -1 +1 @@\n-old\n+new\n"
    body, _, _ = dr.render_diff(t, 600, side=True)
    assert 'class="dl"' in body and 'class="dr"' in body


def test_render_diff_words_escape_before_mark():
    """마크는 **이스케이프된 조각 위에** 얹는다 — 원문의 `<`/`&` 는 그대로 실체참조다."""
    t = "--- a/x\n+++ b/x\n@@ -1 +1 @@\n-if (a < 30) {\n+if (a < 45) {\n"
    body, _, _ = dr.render_diff(t, 600, words=True)
    assert "&lt;" in body and "<mark>30</mark>" in body
    assert "a < 30" not in body


# ── 결정 흐름 절(이슈 #457) ────────────────────────────────────────────────
# 조각의 모양은 관제소가 정한다 — `decision_graph.fragment` 실측대로 **범례가
# 먼저**다(그 함수가 `_legend()` 를 앞에 놓고 `<details class="dg-fold">` 를 뒤에
# 잇는다). `<details>` 로 시작한다고 가정하면 앞머리를 잘라 먹는 코드가 통과한다.
DG = {"html": '<div class="dg-legend"><span>사용자가 골랐다</span></div>'
              '<details class="dg-fold" open><summary>결정 흐름</summary>'
              '<div class="dg-svgwrap"><svg></svg></div></details>',
      "css": '.dg-fold{border:1px solid #ddd}', "issues": 10, "decisions": 6}


@pytest.fixture()
def dg_server():
    """조각을 내는 스텁 관제소.

    `_build` 는 diff_report.py 를 **서브프로세스로** 돌린다 — monkeypatch 로
    `fetch_decision_graph` 를 갈아끼워도 그 프로세스엔 안 닿는다. 진짜 HTTP
    왕복을 재는 편이 계약에도 맞다(관제소가 조각을 내고 리포트가 받는다)."""
    import http.server
    import json as _json
    import threading

    state = {"body": DG, "code": 200, "hits": [], "said": {"off": [], "bare": 0}, "said_code": 200}

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            state["hits"].append((self.path,
                                  self.headers.get("X-Watchdog-Token")))
            if self.path.endswith("/said"):
                data = _json.dumps(state["said"]).encode()
                self.send_response(state["said_code"])
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            if state["code"] == 204:
                self.send_response(204)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if state["code"] == 302 and self.path.startswith("/api/"):
                # 따라가면 /leak 이 찍힌다 — 그 자리에서 토큰이 함께 샌다.
                self.send_response(302)
                self.send_header("Location", "/leak")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            data = _json.dumps(state["body"]).encode()
            self.send_response(200 if state["code"] == 302 else state["code"])
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):
            pass          # 테스트 출력에 요청 로그를 흘리지 않는다

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    state["port"] = srv.server_address[1]
    state["url"] = (f"http://127.0.0.1:{state['port']}"
                    "/api/issues/1/decision-graph")
    state["issue_url"] = f"http://127.0.0.1:{state['port']}/issues/1"
    yield state
    srv.shutdown()


# ── 시킨 말과 다르게 한 것(이슈 #20836) ────────────────────────────────────
SAID = {"off": [{"title": "게이트는 안 한다", "why": "<b>까닭</b> 글", "state": "", "href": "/decisions?f=revert&day=2026-01-02&row=7"},
                {"title": "야간 시험은 미룬다", "why": "자리가 없다", "state": "뒤집음 — 세션이 받음",
                 "href": "/decisions?f=revert&day=2026-01-02&row=8"}], "bare": 0}


def _with_issue(mini_repo, tmp_path, dg_server, extra=()):
    return _build(mini_repo, tmp_path / 'r.html', extra=['--issue-url', dg_server["issue_url"], *extra])


def test_다르게_한_것_절은_판정_카드_바로_아래다(mini_repo, tmp_path, dg_server):
    dg_server["said"] = SAID
    h = _with_issue(mini_repo, tmp_path, dg_server, CARD)
    origin = f"http://127.0.0.1:{dg_server['port']}"
    assert h.index('class="verdict"') < h.index('class="card said"') < h.index('class="tiles"')
    block = h[h.index('class="card said"'):h.index('class="tiles"')]
    assert '시킨 말과 다르게 한 것 2' in block and '게이트는 안 한다' in block
    assert '&lt;b&gt;까닭&lt;/b&gt; 글' in block and '<b>까닭' not in block
    assert f'href="{origin}/decisions?f=revert&amp;day=2026-01-02&amp;row=7"' in block
    assert block.index('뒤집기') < block.index('야간 시험') < block.index('뒤집음 — 세션이 받음') < block.index('열기')
    [(path, token)] = [x for x in dg_server["hits"] if x[0].endswith('/said')]
    assert path == '/api/issues/1/said'


def test_다르게_한_것이_없으면_절도_없다(mini_repo, tmp_path, dg_server):
    h = _with_issue(mini_repo, tmp_path, dg_server, CARD)
    assert '시킨 말과 다르게' not in h


def test_옛_관제소의_404_는_절이_없다(mini_repo, tmp_path, dg_server):
    dg_server["said_code"] = 404
    assert '시킨 말과 다르게' not in _with_issue(mini_repo, tmp_path, dg_server, CARD)


@pytest.mark.parametrize("code,body", [(500, {}), (403, {}), (200, {"html": "x"}), (200, {"off": [1]})])
def test_못_읽으면_못_읽었다고_적는다(mini_repo, tmp_path, dg_server, code, body):
    dg_server["said_code"], dg_server["said"] = code, body
    h = _with_issue(mini_repo, tmp_path, dg_server, CARD)
    assert '관제소가 답하지 않아 못 읽었다' in h
    assert f'href="http://127.0.0.1:{dg_server["port"]}/decisions?f=revert"' in h


def test_닿지_않아도_못_읽었다고_적고_리포트는_난다(mini_repo, tmp_path):
    h = _build(mini_repo, tmp_path / 'r.html', extra=CARD + ['--issue-url', 'http://127.0.0.1:1/issues/1'])
    assert '관제소가 답하지 않아 못 읽었다' in h


def test_issue_url_이_없으면_절도_조회도_없다(mini_repo, tmp_path, dg_server):
    dg_server["said"] = SAID
    h = _build(mini_repo, tmp_path / 'r.html', extra=CARD + ['--decision-graph', dg_server["url"]])
    assert '시킨 말과 다르게' not in h
    assert not [x for x in dg_server["hits"] if x[0].endswith('/said')]


def test_판정이_없어도_절은_선다(mini_repo, tmp_path, dg_server):
    dg_server["said"] = SAID
    assert 'class="card said"' in _with_issue(mini_repo, tmp_path, dg_server)


@pytest.mark.parametrize("said_body,told", [(SAID, True), ({"off": [], "bare": 0}, False)])
def test_절에_실은_결정은_결정_절에서_뺀다(mini_repo, tmp_path, dg_server, said_body, told):
    dg_server["said"] = said_body
    _with_issue(mini_repo, tmp_path, dg_server, CARD + ['--decision-graph', 'auto'])
    [path] = [x[0] for x in dg_server["hits"] if 'decision-graph' in x[0]]
    assert path == '/api/issues/1/decision-graph' + ('?said=out' if told else '')


def test_decision_graph_절이_박힌다(mini_repo, tmp_path, dg_server):
    h = _build(mini_repo, tmp_path / 'r.html',
               extra=CARD + ['--decision-graph', dg_server["url"]])
    assert 'class="dg-fold"' in h
    assert '.dg-fold{border:1px solid #ddd}' in h


def test_decision_graph_는_캡처와_통계_사이다(mini_repo, tmp_path, dg_server):
    """렌더 순서가 계약이다(spec §3.5) — 행동 유도 뒤, 세부 앞."""
    h = _build(mini_repo, tmp_path / 'r.html',
               extra=CARD + ['--decision-graph', dg_server["url"]])
    assert h.index('class="dg-fold"') < h.index('class="tiles"')


def test_조각을_다시_escape_하지_않는다(mini_repo, tmp_path, dg_server):
    """escape 는 관제소가 이미 했다(spec §3.6) — 여기서 또 하면 그림이 문자열로 보인다."""
    h = _build(mini_repo, tmp_path / 'r.html',
               extra=CARD + ['--decision-graph', dg_server["url"]])
    assert '&lt;details class=&quot;dg-fold&quot;' not in h
    assert '<div class="dg-svgwrap"><svg></svg></div>' in h


def test_인자가_없으면_절이_없다(mini_repo, tmp_path):
    h = _build(mini_repo, tmp_path / 'r.html', extra=CARD)
    assert 'dg-fold' not in h


def test_그릴_게_없으면_절이_없다(mini_repo, tmp_path, dg_server):
    """204 — 결정도 후속도 없는 이슈. 리포트는 그대로 난다(spec §3.3)."""
    dg_server["code"] = 204
    h = _build(mini_repo, tmp_path / 'r.html',
               extra=CARD + ['--decision-graph', dg_server["url"]])
    assert 'dg-fold' not in h
    assert '판정 한 문장.' in h


def test_관제소가_안_뜨면_리포트는_그대로_난다(mini_repo, tmp_path):
    """연결 실패도 같은 결말이다 — 리포트 생성이 관제소 사정으로 죽으면 안 된다."""
    h = _build(mini_repo, tmp_path / 'r.html',
               extra=CARD + ['--decision-graph',
                             'http://127.0.0.1:1/api/issues/1/decision-graph'])
    assert 'dg-fold' not in h
    assert '판정 한 문장.' in h


@pytest.mark.parametrize("body", [
    {"엉뚱한": "모양"},
    {"html": "<div class='dg-fold'>그림</div>"},          # css 가 없다
    {"css": ".dg-fold{}"},                                # html 이 없다
    {"html": "<div>그림</div>", "css": None},             # 문자열이 아니다
    {"html": ["조각"], "css": ".dg-fold{}"},
])
def test_깨진_응답도_리포트를_안_죽인다(mini_repo, tmp_path, dg_server, body):
    """`html` 만 보고 통과시키면 `css` 를 읽는 자리에서 KeyError 가 밖으로 새어
    **리포트 생성이 통째로 죽는다** — `fetch_decision_graph` 가 존재하는 이유의
    정반대다(그 docstring: 여기서 예외를 밖으로 내보내지 마라). 조각은 둘이 한
    벌이라 한쪽만 와도 깨진 응답으로 접는다."""
    dg_server["body"] = body
    h = _build(mini_repo, tmp_path / 'r.html',
               extra=CARD + ['--decision-graph', dg_server["url"]])
    assert 'dg-fold' not in h
    assert '판정 한 문장.' in h


def test_조각을_받아도_리다이렉트는_안_따라간다(mini_repo, tmp_path, dg_server):
    """302 를 따라가면 **토큰이 남의 오리진으로 함께 간다**(urllib 실측: 커스텀
    헤더가 리다이렉트 요청에 그대로 실린다). `bin/issue-answer:132`·
    `bin/issue-decided` 가 같은 계약(`_NoRedirect`)으로 이미 접어 둔 자리다."""
    dg_server["code"] = 302
    h = _build(mini_repo, tmp_path / 'r.html',
               extra=CARD + ['--decision-graph', dg_server["url"]],
               env_extra={'WATCHDOG_TOKEN': 'SECRET'})
    paths = [p for p, _ in dg_server["hits"]]
    assert '/api/issues/1/decision-graph' in paths
    assert '/leak' not in paths, dg_server["hits"]
    assert 'dg-fold' not in h
    assert '판정 한 문장.' in h


def test_토큰은_환경변수가_없으면_파일에서_읽는다(mini_repo, tmp_path, dg_server):
    """형제들(`bin/issue-decided`·`bin/console`·`bin/db`·`bin/issue-close`)이
    전부 환경변수 **또는** `~/.watchdog/token` 을 본다.

    환경변수만 보면 사람이 손으로 부를 때 늘 빈 토큰이 되고, 조각 요청이
    403 으로 떨어져 절만 조용히 사라진다 — `fetch_decision_graph` 가 실패를
    통째로 삼키는 게 계약이라 rc 는 0 이고 경고도 없다."""
    home = tmp_path / "home"
    (home / ".watchdog").mkdir(parents=True)
    (home / ".watchdog" / "token").write_text("FILETOK\n", encoding="utf-8")
    # `WATCHDOG_HOME` 이 있으면 토큰 자리가 그리로 간다(`_wd_home`) — PC 로 보낸 실행은 그 값을 늘 준다(이슈 #20228 판 4).
    _build(mini_repo, tmp_path / 'r.html',
           extra=CARD + ['--decision-graph', dg_server["url"]],
           env_extra={'HOME': str(home), 'WATCHDOG_TOKEN': '', 'WATCHDOG_HOME': ''})
    sent = [t for p_, t in dg_server["hits"] if p_.startswith('/api/')]
    assert sent == ['FILETOK'], dg_server["hits"]


def test_토큰은_환경변수가_파일을_이긴다(mini_repo, tmp_path, dg_server):
    """형제들과 같은 순서다 — 환경변수 먼저, 없을 때만 파일."""
    home = tmp_path / "home"
    (home / ".watchdog").mkdir(parents=True)
    (home / ".watchdog" / "token").write_text("FILETOK\n", encoding="utf-8")
    _build(mini_repo, tmp_path / 'r.html',
           extra=CARD + ['--decision-graph', dg_server["url"]],
           env_extra={'HOME': str(home), 'WATCHDOG_TOKEN': 'ENVTOK', 'WATCHDOG_HOME': ''})
    sent = [t for p_, t in dg_server["hits"] if p_.startswith('/api/')]
    assert sent == ['ENVTOK'], dg_server["hits"]


def test_auto_는_issue_url_에서_주소를_만든다(mini_repo, tmp_path, dg_server):
    """--issue-url 에서 base 와 이슈 번호를 뽑아 부른다."""
    h = _build(mini_repo, tmp_path / 'r.html',
               extra=CARD + ['--issue-url', dg_server["issue_url"],
                             '--decision-graph', 'auto'])
    assert 'class="dg-fold"' in h


def test_auto_인데_issue_url_이_없으면_건너뛴다(mini_repo, tmp_path):
    """에러가 아니다 — 절을 안 그리고 리포트는 난다."""
    h = _build(mini_repo, tmp_path / 'r.html',
               extra=CARD + ['--decision-graph', 'auto'])
    assert 'dg-fold' not in h
    assert '판정 한 문장.' in h


def test_decision_graph_url_은_순수_함수다():
    # 이 파일은 머리에서 `import diff_report as dr` 로 잡아 둔다(14줄).
    assert dr.decision_graph_url(
        'auto', 'https://192.0.2.8:8097/issues/457') == \
        'https://192.0.2.8:8097/api/issues/457/decision-graph'
    assert dr.decision_graph_url('auto', '') is None
    assert dr.decision_graph_url('auto', 'http://x/issues/abc') is None
    assert dr.decision_graph_url(None, 'http://x/issues/1') is None
    assert dr.decision_graph_url(
        'http://y/api/issues/9/decision-graph', '') == \
        'http://y/api/issues/9/decision-graph'


# ── 이슈 #731: 단계 사다리·옛 호출 카드·요약 줄 ─────────────────────────────
def _ladder_repo(tmp_path):
    repo, g = _mk_repo(tmp_path, 'l')          # main 으로 init
    (repo / 'a.txt').write_text('a\n')
    g('add', '.'); g('commit', '-qm', 'c0')
    g('checkout', '-qb', 'feat')
    (repo / 'a.txt').write_text('a\nb\n')
    g('add', '.'); g('commit', '-qm', 'c1')
    return repo, g


def _specs(repo, **over):
    spec = {'path': str(repo), 'base': 'main', 'push': {'how': 'direct', 'window': False},
            'deploy': {'cmd': ['bin/deploy-console']}, 'slots': False}
    spec.update(over)
    return {'k': spec}


def test_watchdog_dir_is_parent_of_real_dir(tmp_path):
    """관제소 자리는 이 파일의 **실제** 자리의 부모다(이슈 #1052) — 저장소 옛 자리 심링크로 불려도,
    배포 사본에서 불려도 관제소 디렉터리를 가리킨다(`load_repo_specs` 가 그 `config.py` 를 읽는다)."""
    import importlib.util
    t = Path(os.path.realpath(tmp_path))
    real = t / 'watchdog' / 'diff-report' / 'diff_report.py'
    real.parent.mkdir(parents=True)
    real.write_bytes((Path(__file__).parent / 'diff_report.py').read_bytes())
    (t / 'old').mkdir()
    (t / 'old' / 'diff_report.py').symlink_to(real)
    for i, path in enumerate((real, t / 'old' / 'diff_report.py')):
        spec = importlib.util.spec_from_file_location(f'dr_home_{i}', path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        assert mod.WATCHDOG_DIR == str(t / 'watchdog'), (path, mod.WATCHDOG_DIR)


_HOME_LIKE_MANIFEST = """schema = 1
[repo]
base = "main"
[gate]
cmd = ["bin/t"]
slots = false
[push]
how = "direct"
window = false
after_merge = true
[deploy]
cmd = ["bin/deploy-console"]
"""
_PROJ_LIKE_MANIFEST = """schema = 1
[repo]
base = "develop"
[gate]
cmd = ["bin/t"]
slots = true
[push]
how = "batch"
job = "x-push"
window = true
"""


def test_repo_specs_read_the_config_rows(tmp_path, monkeypatch):
    """관제소 설정의 머지 행을 파일로 읽어 사다리를 짓는다. 머지 행은 등록 표에서만 오므로(P2 #1155 Task 11 —
    플러그인 `merge_repos.py` 퇴역) 임시 DB 에 등록·묶기·선언 사본 행을 세운다. 두 행은 두 실제 저장소의
    성질을 본떴다(직접 push+배포, 배치 push+슬롯)."""
    import tracker
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'tests'))
    from registry_seed import seed_registry
    db = str(tmp_path / 'tracker.db')
    monkeypatch.setattr(tracker, 'DB_PATH', db)          # 경로로 실린 config 는 실린 tracker 의 값을 따른다
    monkeypatch.setenv('WATCHDOG_TRACKER_DB', db)
    monkeypatch.setenv('WATCHDOG_SITE', str(tmp_path / 'no-site.toml'))
    seed_registry(db, [
        {'key': key, 'base': base, 'path': f'/nonexistent/{key}', 'manifest': text, 'github': 'o/' + key}
        for key, base, text in (('home-like', 'main', _HOME_LIKE_MANIFEST),
                                ('proj-like', 'develop', _PROJ_LIKE_MANIFEST))])
    specs = dr.load_repo_specs()
    assert list(specs) == ['home-like', 'proj-like']
    assert [n for n, _ in dr.ladder_cells(specs['home-like'])] == ['커밋', '머지 큐', 'main 머지', '배포']
    assert [n for n, _ in dr.ladder_cells(specs['proj-like'])] == \
        ['커밋', '머지 큐', 'develop 머지', 'latest 슬롯 반영', 'origin push']


def test_console_registry_keeps_its_shape(monkeypatch):
    monkeypatch.setattr(dr, 'load_repo_specs', lambda: _specs('/p'))
    assert dr.load_console_registry() == {'k': '/p'}
    monkeypatch.setattr(dr, 'load_repo_specs', lambda: None)
    assert dr.load_console_registry() is None


def test_ladder_stage_follows_git(tmp_path, monkeypatch):
    repo, g = _ladder_repo(tmp_path)
    monkeypatch.setattr(dr, 'load_repo_specs', lambda: _specs(repo))
    lad = dr.ladder_for(str(repo), 'main..feat', {'머지 큐': '이 리포트 뒤 등록'})
    assert lad['stage'] == '커밋까지' and lad['keys'] == ['머지 큐', '배포'] and lad['note'] is None
    assert [c['state'] for c in lad['cells']] == ['done', 'session', 'todo', 'blank']
    g('checkout', '-q', 'main'); g('merge', '-q', '--ff-only', 'feat')
    assert dr.ladder_for(str(repo), 'feat~1..feat')['stage'] == 'main 머지까지'


def test_ladder_push_cell_reads_local_origin_ref(tmp_path, monkeypatch):
    repo, g = _ladder_repo(tmp_path)
    monkeypatch.setattr(dr, 'load_repo_specs', lambda: _specs(
        repo, push={'how': 'batch', 'job': 'edge-push', 'window': True}, deploy=None, slots=True))
    g('checkout', '-q', 'main'); g('merge', '-q', '--ff-only', 'feat')
    assert dr.ladder_for(str(repo), 'feat~1..feat')['stage'] == 'main 머지까지'
    g('update-ref', 'refs/remotes/origin/main', 'main')
    lad = dr.ladder_for(str(repo), 'feat~1..feat')
    assert lad['stage'] == 'origin push까지'
    assert [c['name'] for c in lad['cells']][-2:] == ['latest 슬롯 반영', 'origin push']


def test_ladder_shrinks_without_config(tmp_path, monkeypatch):
    repo, _ = _ladder_repo(tmp_path)
    monkeypatch.setattr(dr, 'load_repo_specs', lambda: None)
    lad = dr.ladder_for(str(repo), 'main..feat')
    assert [c['name'] for c in lad['cells']] == ['커밋'] and lad['stage'] == '커밋까지'
    assert lad['note'] == '저장소 설정을 못 읽어 사다리를 줄였다'


def test_ladder_falls_back_to_main_without_base(tmp_path, monkeypatch):
    """등록은 됐는데 spec 에 base 가 없는(None) 저장소 — merge/push 칸 계산이
    spec['base'] 를 그대로 쓰면 TypeError 로 죽는다(리뷰 반영). main 으로 접어야 한다."""
    repo, _ = _ladder_repo(tmp_path)
    monkeypatch.setattr(dr, 'load_repo_specs', lambda: _specs(repo, base=None))
    lad = dr.ladder_for(str(repo), 'main..feat')
    assert lad['cells'][2]['name'] == 'main 머지'
    assert lad['stage'] == '커밋까지'


def test_old_call_card_keeps_verify_and_adds_ladder(mini_repo, tmp_path):
    h = _build(mini_repo, tmp_path / 'r.html', extra=CARD)
    card = h[h.index('class="card"'):h.index('class="tiles"')]
    assert 'class="ladder"' in card and '요청별 확인 없음(옛 형식)' in card
    assert '확인방법' in card and '저장소 설정을 못 읽어 사다리를 줄였다' in card
    assert '이후 진행은 머지 큐·이슈 로그에서' in card
    assert '요약: 판정 한 문장. — 커밋까지' in _build.last.stdout


def test_verdict_internal_numbers_warn_only(mini_repo, tmp_path):
    _build(mini_repo, tmp_path / 'r.html',
           extra=['--verdict', 'T3 Task 2 를 #731 결정 347.1 대로 끝냈다. 호스트 192.0.2.8',
                  '--verify', '테스트=$ pytest'])
    err = _build.last.stderr
    for frag in ('T3', 'Task 2', '#731', '347.1'):
        assert frag in err, frag
    assert '192.0' not in err


def test_confirmed_word_in_old_call_only_warns(mini_repo, tmp_path):
    _build(mini_repo, tmp_path / 'r.html', extra=['--verdict', '전부 확인됨.', '--verify', '테스트=$ pytest'])
    assert '확인됨' in _build.last.stderr


# 옛 배치 프롬프트 둘(batch.py 의 야간 수리·매뉴얼 낡음 초안 payload)의 리포트 명령이 이 도구로
# 그대로 도는지 재던 그물은, 이 스위트가 머지 게이트 밖이던 때 관제소 게이트 안
# `tools/watchdog/tests/test_batch_nightly.py` 로 옮겼다가 #742 에서 그 payload 들과 함께 걷었다
# (두 트랙은 143 으로 옮겼다). 지금 관제소 배치 프롬프트(`batch.CATALOG`)에는 diff_report 명령이 없다.


# ── 이슈 #731: --proof ────────────────────────────────────────────────────
PROV_OK = {'ok': True, 'reason': None, 'late': set(), 'record': None}


def _proof_dir(tmp_path, items=None, **extra):
    """증거 자리 하나 — 기본은 화면 항목 하나(됨, 전후 캡처 있음)."""
    d = tmp_path / 'proof'
    (d / 'before').mkdir(parents=True)
    (d / 'after').mkdir()
    _png(d / 'before' / '1.png', 390, 700)
    _png(d / 'after' / '1.png', 390, 700, color=(40, 160, 60))
    if items is None:
        items = [{'id': 1, 'ask': '목록에서 판정 한 줄이 보인다', 'kind': 'screen',
                  'place': '이슈 목록', 'where': 'http://h:8123/issues', 'verdict': 'done',
                  'before': {'files': ['before/1.png'], 'ref': '8097'},
                  'after': {'files': ['after/1.png'], 'ref': 'HEAD'}}]
    doc = {'request': '판정 한 줄을 목록에서 보이게', 'items': items, **extra}
    (d / 'items.json').write_text(json.dumps(doc, ensure_ascii=False), encoding='utf-8')
    return d


def _check_round(d, entries, missing=()):
    """독립 확인 한 회차 — 발사문은 도구로 만들고 결과와 확인자 캡처를 깐다."""
    n, _ = P.make_prompt(str(d))
    rd = d / 'check' / str(n)
    for e in entries:
        for rel in (e.get('before') or []) + (e.get('after') or []):
            if rel.endswith('.png'):
                _png(rd / rel, 390, 700, color=(20, 20, 200))
    (rd / 'result.json').write_text(json.dumps(
        {'items': entries, 'missing': list(missing)}, ensure_ascii=False), encoding='utf-8')
    return rd


def _build_proof(repo, out, pdir, extra, monkeypatch, *, prov=None, rng='HEAD~2..HEAD'):
    """프로세스 안에서 — 출처 확인(기록 대조)을 갈아 끼우려고. main() 의 인자 점검은
    거치지 않으므로 --verdict 는 부르는 쪽이 준다."""
    monkeypatch.delenv('CLAUDE_CODE_SESSION_ID', raising=False)
    if prov is not None:                   # 부른 회차를 싣는다 — evaluate 가 회차 짝을 본다
        monkeypatch.setattr(P, 'provenance', lambda pdir, n, *a, **k: {'round': n, **prov})
    argv = ['--repo', str(repo), '--out', str(out), '--title', 't', '--proof', str(pdir), *extra]
    if rng:
        argv[:0] = ['--range', rng]
    dr.build(dr.build_parser().parse_args(argv))
    return out.read_text()


def _cli(repo, out, extra):
    """--range 를 붙이지 않는 CLI 호출."""
    return subprocess.run([sys.executable, str(Path(__file__).parent / 'diff_report.py'),
                           '--repo', str(repo), '--out', str(out), '--title', 't', *extra],
                          capture_output=True, text=True, env=_env())


CHECK_OK = {'id': 1, 'verdict': 'done', 'before': ['b1.png'], 'after': ['a1.png'],
            'saw': '목록 첫 행에 판정이 보였다', 'reason': None}


def test_proof_needs_verdict(mini_repo, tmp_path):
    r = _build_fail(mini_repo, tmp_path / 'x.html', ['--proof', str(_proof_dir(tmp_path))])
    assert r.returncode != 0 and '--verdict' in r.stderr


def test_range_is_required_without_proof(mini_repo, tmp_path):
    r = _cli(mini_repo, tmp_path / 'x.html', ['--verdict', '판정.', '--verify', '테스트=$ x'])
    assert r.returncode != 0 and '--range' in r.stderr


@pytest.mark.parametrize('value', ['', '  '])
@pytest.mark.parametrize('extra', [
    ['--range', 'HEAD~2..HEAD'],                                # ④ 예시 모양 — 옛판은 --verify 를 탓했다
    ['--range', 'HEAD~2..HEAD', '--verify', '재기=$ pytest'],   # 옛판은 옛 형식 리포트를 exit 0 으로 냈다
    [],                                                        # 옛판은 --range 를 탓했다
])
def test_empty_proof_is_refused_with_its_likely_cause(mini_repo, tmp_path, value, extra):
    """`--proof "$P"` 에서 P 가 앞 Bash 호출에서만 살았으면 빈 값이 온다(C2 리뷰 I2) — 조용히 옛
    호출로 돌아가거나 엉뚱한 인자를 탓하지 않고, 원인과 처방을 말하며 거절한다."""
    out = tmp_path / 'x.html'
    r = _cli(mini_repo, out, ['--proof', value, '--verdict', '판정.', *extra])
    assert r.returncode == 2 and not out.exists()
    assert '--proof 가 비었다' in r.stderr and '셸 변수' in r.stderr and 'proof dir' in r.stderr
    assert '--verify' not in r.stderr.split('error:')[-1] and 'diff 없는 작업' not in r.stderr


def test_proof_rejections_are_listed(mini_repo, tmp_path):
    d = _proof_dir(tmp_path)
    doc = json.loads((d / 'items.json').read_text(encoding='utf-8'))
    doc['items'][0]['after'] = {'files': []}
    (d / 'items.json').write_text(json.dumps(doc, ensure_ascii=False), encoding='utf-8')
    r = _build_fail(mini_repo, tmp_path / 'x.html', ['--proof', str(d), '--verdict', '판정.'])
    assert r.returncode != 0 and '거절 1' in r.stderr and not (tmp_path / 'x.html').exists()


def test_proof_without_check_draws_no_confirmed(mini_repo, tmp_path):
    h = _build(mini_repo, tmp_path / 'r.html', extra=['--proof', str(_proof_dir(tmp_path)),
                                                      '--verdict', '판정.'])
    card = h[h.index('class="card"'):h.index('id="proof"')]
    assert '독립 확인 없음' in card and '확인됨 0/1' in card and '확인방법' not in card
    assert '1번 세션만 확인 — 독립 확인 없음' in h[h.index('id="limits"'):]
    assert '요약: 판정. — 커밋까지 · 확인됨 0/1 · 확인 못 한 것 1' in _build.last.stdout


def test_confirmed_word_is_refused_when_nothing_confirmed(mini_repo, tmp_path):
    r = _build_fail(mini_repo, tmp_path / 'x.html',
                    ['--proof', str(_proof_dir(tmp_path)), '--verdict', '전부 확인됨.'])
    assert r.returncode != 0 and '확인됨 항목이 0' in r.stderr


def test_confirmed_word_only_warns_on_a_legacy_call(mini_repo, tmp_path):
    """항목표 없는 옛 호출은 배치 프롬프트를 깨지 않도록 경고만 하고 리포트를 낸다(spec §4.3)."""
    r = _build_fail(mini_repo, tmp_path / 'r.html',
                    ['--verdict', '모두 확인됨.', '--verify', '테스트=$ pytest'])
    assert r.returncode == 0 and '뒷받침할 증거가 없다' in r.stderr
    assert (tmp_path / 'r.html').exists()


def _two_screen_items():
    return [{'id': i, 'ask': f'요청 {i}', 'kind': 'screen', 'place': '이슈 목록', 'where': 'http://h:8123/issues',
             'verdict': 'done', 'before': {'files': ['before/1.png'], 'ref': '8097'},
             'after': {'files': ['after/1.png'], 'ref': 'HEAD'}} for i in (1, 2)]


def test_confirmed_word_is_refused_when_only_some_are_confirmed(mini_repo, tmp_path, monkeypatch):
    """일부만 확인됨이면 「모든 요청이 확인됨」 같은 판정이 증거 없는 요청까지 확인됐다고
    말한다 — #731 C3 의 독립 확인자가 이 길로 카드 제목과 요약 줄을 거짓으로 만들었다."""
    d = _proof_dir(tmp_path, items=_two_screen_items())
    _check_round(d, [CHECK_OK])                      # 확인자는 1번만 됨 — 2번은 세션만 확인
    with pytest.raises(SystemExit, match='확인됨 항목이 1/2'):
        _build_proof(mini_repo, tmp_path / 'r.html', d, ['--verdict', '모든 요청이 확인됨.'],
                     monkeypatch, prov=PROV_OK)
    assert not (tmp_path / 'r.html').exists()


def test_confirmed_word_passes_when_every_item_is_confirmed(mini_repo, tmp_path, monkeypatch):
    d = _proof_dir(tmp_path, items=_two_screen_items())
    _check_round(d, [CHECK_OK, {**CHECK_OK, 'id': 2}])
    h = _build_proof(mini_repo, tmp_path / 'r.html', d,
                     ['--verdict', '두 요청 모두 확인됨.', '--title', '두 요청 확인됨'],
                     monkeypatch, prov=PROV_OK)
    assert '확인됨 2/2' in h and '두 요청 모두 확인됨.' in h and '<h1>두 요청 확인됨</h1>' in h


@pytest.mark.parametrize('flag, value', [('--title', '모든 요청 확인됨'),
                                         ('--subtitle', '09-23 · 확인됨'),
                                         ('--next', '보기=모두 확인됨 => #1'),
                                         ('--verify', '결과=확인됨'),
                                         ('--live', '모든 요청 확인됨=http://h:8182/esq/'),
                                         ('--image', '확인됨 화면={png}'),
                                         ('--compare', '확인됨 비교={png}|{png}')])
def test_confirmed_word_in_tool_argument_text_follows_the_same_rule(mini_repo, tmp_path, flag, value):
    """도구 인자로 주는 글은 판정과 같은 잣대다 — #731 C3 독립 확인 2·3회차가 증거가 하나도
    없는데 제목과 라이브 라벨에 「모든 요청 확인됨」이 찍히는 것을 보였다."""
    d = _proof_dir(tmp_path)
    r = _build_fail(mini_repo, tmp_path / 'x.html',
                    ['--proof', str(d), '--verdict', '판정.', flag,
                     value.format(png=d / 'after' / '1.png')])
    assert r.returncode != 0 and f'{flag} 에 「확인됨」이 있는데 확인됨 항목이 0/1' in r.stderr
    assert not (tmp_path / 'x.html').exists()


def test_confirmed_word_in_title_only_warns_on_a_legacy_call(mini_repo, tmp_path):
    r = _build_fail(mini_repo, tmp_path / 'r.html',
                    ['--verdict', '판정.', '--verify', '테스트=$ pytest', '--title', '모두 확인됨'])
    assert r.returncode == 0 and '제목에 「확인됨」' in r.stderr and (tmp_path / 'r.html').exists()


def test_proof_confirmed_with_a_checked_round(mini_repo, tmp_path, monkeypatch):
    d = _proof_dir(tmp_path)
    _check_round(d, [CHECK_OK])
    h = _build_proof(mini_repo, tmp_path / 'r.html', d, ['--verdict', '판정.'], monkeypatch,
                     prov=PROV_OK)
    assert '확인됨 1/1' in h and '<span class="chip c-ok">확인됨</span>' in h
    assert '독립 확인 없음' not in h
    assert '<p class="none">없음</p>' in h[h.index('id="limits"'):]


def test_conflict_adds_a_todo_row(mini_repo, tmp_path, monkeypatch):
    d = _proof_dir(tmp_path)
    _check_round(d, [{**CHECK_OK, 'verdict': 'not_done', 'saw': '판정 칸이 없었다',
                      'reason': '칸 없음'}])
    h = _build_proof(mini_repo, tmp_path / 'r.html', d, ['--verdict', '판정.'], monkeypatch,
                     prov=PROV_OK)
    card = h[h.index('class="card"'):h.index('id="proof"')]
    assert '1번을 봐 주세요' in card and '엇갈림 1' in card


def test_proof_render_order(mini_repo, tmp_path):
    s = tmp_path / 's.html'
    s.write_text('<p>상세</p>')
    h = _build(mini_repo, tmp_path / 'r.html',
               extra=['--proof', str(_proof_dir(tmp_path)), '--verdict', '판정.',
                      '--verify', '재기=$ pytest -q', '--summary', str(s),
                      '--live', '슬롯=http://h:8182/'])
    keys = ('class="card"', 'id="proof"', 'id="limits"', 'class="live"', 'class="tiles"',
            'id="x-reverify"', 'id="x-sum"', 'id="x-commits"', 'id="x-files"', '<h2>변경 내용')
    order = [h.index(k) for k in keys]
    assert order == sorted(order), f'렌더 순서 계약 위반: {order}'


def test_proof_folds_details_but_legacy_keeps_them_open(mini_repo, tmp_path):
    s = tmp_path / 's.html'
    s.write_text('<p>상세</p>')
    h = _build(mini_repo, tmp_path / 'r.html',
               extra=['--proof', str(_proof_dir(tmp_path)), '--verdict', '판정.', '--summary', str(s)])
    assert re.search(r'id="x-sum">', h) and not re.search(r'id="x-sum" checked', h)
    legacy = _build(mini_repo, tmp_path / 'l.html', extra=CARD + ['--summary', str(s)])
    assert re.search(r'id="x-sum" checked', legacy) and 'id="x-commits"' not in legacy


def test_proof_without_range_has_no_code_sections(mini_repo, tmp_path):
    out = tmp_path / 'r.html'
    r = _cli(mini_repo, out, ['--proof', str(_proof_dir(tmp_path)), '--verdict', '판정.'])
    assert r.returncode == 0, r.stderr
    h = out.read_text()
    assert '코드 변경 없음' in h and 'class="tiles"' not in h and 'id="x-commits"' not in h
    assert 'class="ladder"' not in h and '요약: 판정. — 코드 변경 없음 · 확인됨 0/1' in r.stdout


def test_console_and_range_images_need_a_range(mini_repo, tmp_path):
    d = _proof_dir(tmp_path)          # 한 번만 — 두 번 만들면 before/ mkdir 가 FileExistsError
    for flag in (['--console', 'http://h:8097'], ['--images-from-range']):
        r = _cli(mini_repo, tmp_path / 'x.html',
                 ['--proof', str(d), '--verdict', '판정.', *flag])
        assert r.returncode != 0 and '--range' in r.stderr, flag


def test_proof_escapes_item_text(mini_repo, tmp_path, monkeypatch):
    items = [{'id': 1, 'ask': '<b>굵게</b> & "따옴표"', 'kind': 'tool', 'place': '이슈 목록', 'where': '<i>x</i>',
              'verdict': 'unverified', 'reason': '<script>x</script>'}]
    d = _proof_dir(tmp_path, items=items, limits=['<u>밑줄</u>'])
    h = _build_proof(mini_repo, tmp_path / 'r.html', d, ['--verdict', '판정.'], monkeypatch)
    for raw in ('<b>굵게', '<i>x</i>', '<script>x', '<u>밑줄'):
        assert raw not in h, raw
    assert '&lt;b&gt;굵게&lt;/b&gt; &amp; &quot;따옴표&quot;' in h and '&lt;u&gt;밑줄' in h


def test_stage_keys_are_checked_against_the_ladder(mini_repo, tmp_path, monkeypatch):
    monkeypatch.setattr(dr, 'load_repo_specs', lambda: _specs(mini_repo))
    d = _proof_dir(tmp_path, stages={'배포 끝': 'x'})
    with pytest.raises(SystemExit, match='쓸 수 있는 칸: 머지 큐, 배포'):
        _build_proof(mini_repo, tmp_path / 'r.html', d, ['--verdict', '판정.'], monkeypatch)


PW_MODULE = os.environ.get('PLAYWRIGHT_MODULE') or os.path.expanduser(
    '~/git/EdgeSquare/tests/e2e/node_modules/playwright')


def _board(h):
    return h[h.index('id="proof"'):h.index('id="limits"')]


def _run_file(path, output, cmd='bin/x', head=None, exit_=0, truncated=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    rec = {'cmd': cmd, 'cwd': '/w', 'exit': exit_, 'output': output,
           'at': '2026-09-23T10:00:00+09:00', 'head': head}
    if truncated is not None:
        rec['truncated'] = truncated
    path.write_text(json.dumps(rec), encoding='utf-8')


def test_board_embeds_each_capture_once_without_thumbs(mini_repo, tmp_path, monkeypatch):
    d = _proof_dir(tmp_path)
    _check_round(d, [CHECK_OK])
    b = _board(_build_proof(mini_repo, tmp_path / 'r.html', d, ['--verdict', '판정.'], monkeypatch,
                            prov=PROV_OK))
    assert b.count('<img src="data:image/') == 4          # 세션 전·후 + 확인자 전·후
    assert 'id="pv-z-1" popover' in b and 'id="pv-c-1" popover' in b and 'gal-th' not in b


def _pair_item(d, before_out, after_out, before_run=None, after_run=None):
    items = [{'id': 1, 'ask': '명령 출력이 바뀐다', 'kind': 'tool', 'place': '이슈 목록', 'where': '$ bin/x', 'verdict': 'done',
              'before': {'files': ['before/1.json'], 'summary': '실패 표식 3개'},
              'after': {'files': ['after/1.json'], 'summary': '실패 표식 0개'}}]
    d = _proof_dir(d, items=items)
    _run_file(d / 'before' / '1.json', before_out, **(before_run or {}))
    _run_file(d / 'after' / '1.json', after_out, **(after_run or {}))
    return d


def _cells(mini_repo, tmp_path, d, monkeypatch):
    """(전 칸, 후 칸) 의 접이 밖 글 — 칸에 바로 보이는 것."""
    b = _board(_build_proof(mini_repo, tmp_path / 'r.html', d, ['--verdict', '판정.'], monkeypatch))
    sides = b.split('<div class="pv-side">')
    return _outside_details(sides[1]), _outside_details(sides[2]), b


def _outside_details(b):
    return re.sub(r'<details.*?</details>', '', b, flags=re.S)


def test_run_pair_shows_summary_and_only_changed_lines(mini_repo, tmp_path, monkeypatch):
    """요약 줄 + 바뀐 줄만 — 같은 줄과 명령은 접힌 「전체 출력」 안에(#1070, 리포트 977 피드백)."""
    d = _pair_item(tmp_path, 'same\nold line\n', 'same\nnew line\n')
    b = _board(_build_proof(mini_repo, tmp_path / 'r.html', d, ['--verdict', '판정.'], monkeypatch))
    assert '<div class="pv-sum">실패 표식 3개</div>' in b and '<div class="pv-sum">실패 표식 0개</div>' in b
    seen = _outside_details(b)
    assert '<span class="ln d">old line</span>' in seen and '<span class="ln a">new line</span>' in seen
    assert 'same' not in seen and '$ bin/x' not in seen
    folds = re.findall(r'<details class="pv-fold"><summary>(.*?)</summary>(.*?)</details>', b, re.S)
    assert [f[0] for f in folds] == ['전체 출력 2줄 · 종료 코드 0 · 명령'] * 2
    assert all('<span class="ln">same</span>' in f[1] and '$ bin/x' in f[1] for f in folds)
    assert '<details class="pv-fold" open' not in b


def test_run_pair_with_no_change_says_so(mini_repo, tmp_path, monkeypatch):
    d = _pair_item(tmp_path, 'same\n', 'same\n')
    seen = _outside_details(_board(_build_proof(mini_repo, tmp_path / 'r.html', d, ['--verdict', '판정.'],
                                                monkeypatch)))
    assert seen.count('출력 같음') == 2 and 'pv-out' not in seen


def test_run_pair_caps_visible_changed_lines(mini_repo, tmp_path, monkeypatch):
    before = ''.join(f'b{i}\n' for i in range(15))
    after = ''.join(f'a{i}\n' for i in range(15))
    d = _pair_item(tmp_path, before, after)
    b = _board(_build_proof(mini_repo, tmp_path / 'r.html', d, ['--verdict', '판정.'], monkeypatch))
    seen = _outside_details(b)
    assert seen.count('class="ln d"') == dr.CHANGED_MAX and '…외 3줄' in seen
    assert 'b14' not in seen and 'b14' in b                     # 나머지는 접이 안에 그대로


def test_unpaired_runs_are_folded_under_the_summary(mini_repo, tmp_path, monkeypatch):
    d = _proof_dir(tmp_path, items=[
        {'id': 1, 'ask': '실측 수치', 'kind': 'research', 'place': '이슈 목록', 'where': '$ bin/x', 'verdict': 'done',
         'after': {'files': ['after/1.json', 'after/2.json'], 'summary': '평균 2초'}}])
    _run_file(d / 'after' / '1.json', 'r1\nr2\nr3\n')
    _run_file(d / 'after' / '2.json', 'q1\n')
    b = _board(_build_proof(mini_repo, tmp_path / 'r.html', d, ['--verdict', '판정.'], monkeypatch))
    seen = _outside_details(b)
    assert '<div class="pv-sum">평균 2초</div>' in seen and 'r1' not in seen and '$ bin/x' not in seen
    assert re.findall(r'<details class="pv-fold"><summary>(.*?)</summary>', b) == \
        ['출력 3줄 · 종료 코드 0 · 명령', '출력 1줄 · 종료 코드 0 · 명령']


def test_checker_outputs_are_folded_but_verdict_and_images_stay(mini_repo, tmp_path, monkeypatch):
    d = _proof_dir(tmp_path)
    rd = _check_round(d, [{**CHECK_OK, 'after': ['a1.png', 'c1.json', 'c2.json']}])
    _run_file(rd / 'c1.json', 'checker line one\n')
    _run_file(rd / 'c2.json', 'checker line two\n')
    b = _board(_build_proof(mini_repo, tmp_path / 'r.html', d, ['--verdict', '판정.'], monkeypatch,
                            prov=PROV_OK))
    check = b[b.index('class="pv-check"'):]
    seen = _outside_details(check)
    assert '본 것: 목록 첫 행에 판정이 보였다' in seen and 'pv-shot' in seen
    assert 'checker line' not in seen
    assert '<summary>확인자 출력 2건 · 종료 코드 0</summary>' in check and 'checker line two' in check


def test_stamp_warns_when_code_moved_after_the_evidence(mini_repo, tmp_path, monkeypatch):
    d = _proof_dir(tmp_path)
    doc = json.loads((d / 'items.json').read_text(encoding='utf-8'))
    doc['items'][0]['after']['ref'] = 'HEAD~1'
    (d / 'items.json').write_text(json.dumps(doc, ensure_ascii=False), encoding='utf-8')
    b = _board(_build_proof(mini_repo, tmp_path / 'r.html', d, ['--verdict', '판정.'], monkeypatch))
    assert '이 증거 뒤에 코드가 바뀜(커밋 1개)' in b
    doc['items'][0]['after']['ref'] = '슬롯 2'
    (d / 'items.json').write_text(json.dumps(doc, ensure_ascii=False), encoding='utf-8')
    b = _board(_build_proof(mini_repo, tmp_path / 's.html', d, ['--verdict', '판정.'], monkeypatch))
    assert '찍은 판 모름' in b


def test_before_none_reason_is_shown(mini_repo, tmp_path, monkeypatch):
    d = _proof_dir(tmp_path)
    doc = json.loads((d / 'items.json').read_text(encoding='utf-8'))
    doc['items'][0]['before'] = {'files': [], 'none_reason': '착수 때 못 찍었다'}
    (d / 'items.json').write_text(json.dumps(doc, ensure_ascii=False), encoding='utf-8')
    b = _board(_build_proof(mini_repo, tmp_path / 'r.html', d, ['--verdict', '판정.'], monkeypatch))
    assert '전 상태 없음 — 착수 때 못 찍었다' in b


def test_caps_are_shared_with_the_gallery(mini_repo, tmp_path, monkeypatch):
    monkeypatch.setattr(dr, 'MAX_IMAGES', 3)
    d = _proof_dir(tmp_path)
    _check_round(d, [CHECK_OK])                          # 증거판 4장
    with pytest.raises(SystemExit, match='1번 세션 2장·확인자 2장'):
        _build_proof(mini_repo, tmp_path / 'r.html', d, ['--verdict', '판정.'], monkeypatch,
                     prov=PROV_OK)
    monkeypatch.setattr(dr, 'MAX_IMAGES', 4)
    extra = _png(tmp_path / 'g.png', 100, 100)
    with pytest.raises(SystemExit, match='갤러리 1장'):
        _build_proof(mini_repo, tmp_path / 'r.html', d, ['--verdict', '판정.', '--image', f'g={extra}'],
                     monkeypatch, prov=PROV_OK)


def _board_refusal(mini_repo, tmp_path, monkeypatch, cap):
    monkeypatch.setattr(dr, 'MAX_IMAGES', cap)
    d = _proof_dir(tmp_path)
    _check_round(d, [CHECK_OK])                          # 세션 2장 + 확인자 2장
    with pytest.raises(SystemExit) as ei:
        _build_proof(mini_repo, tmp_path / 'r.html', d, ['--verdict', '판정.'], monkeypatch,
                     prov=PROV_OK)
    return str(ei.value)


def test_board_cap_splits_shares_and_asks_the_session_to_shrink(mini_repo, tmp_path, monkeypatch):
    # 확인자 몫(2장)이 상한(3장) 안이면 세션 캡처를 줄이면 맞는다 — 확인자 result.json 은 건드리지 않는다
    msg = _board_refusal(mini_repo, tmp_path, monkeypatch, 3)
    assert '지금 4장 — 세션 몫 2장 · 확인자 몫 2장 / 1번 세션 2장·확인자 2장' in msg
    assert '세션 캡처를 항목마다 대표 1~2장으로 줄여라' in msg and '한 장으로 합쳐' in msg
    assert 'check/1/result.json 은 고치지 마라' in msg
    assert '새 회차' not in msg


def test_board_cap_over_by_checker_alone_asks_for_a_new_round(mini_repo, tmp_path, monkeypatch):
    # 확인자 몫(2장)만으로 상한(1장)을 넘으면 세션을 줄여도 못 맞춘다 — where 를 좁혀 새 회차
    msg = _board_refusal(mini_repo, tmp_path, monkeypatch, 1)
    assert '세션 몫 2장 · 확인자 몫 2장' in msg
    assert '세션 캡처를 줄여서는 못 맞춘다' in msg and '대표 자리 하나·폭 하나' in msg
    assert 'proof prompt 가 다음 회차를 만든다' in msg and 'check/1/result.json 은 고치지 마라' in msg
    assert '대표 1~2장으로 줄여라' not in msg


def test_board_shares_count_a_shared_path_on_the_checker_side():
    ev = {'items': [
        {'id': 1, 'files': {'before': ['/p/before/1.png'], 'after': ['/p/x.png', '/p/r.json']},
         'view': {'before': [], 'after': ['/p/x.png', '/p/check/1/a.png']}},
        {'id': 2, 'files': {'before': [], 'after': ['/p/after/2.png']},
         'view': {'before': [], 'after': []}}]}
    s_n, c_n, rows = dr._board_shares(ev)
    assert (s_n, c_n) == (2, 2), '양쪽에 다 나온 x.png 는 확인자 몫 — 세션이 빼도 합계가 안 준다'
    assert rows == [(1, 1, 2), (2, 1, 0)]


def test_board_head_shows_checker_cost(mini_repo, tmp_path, monkeypatch):
    d = _proof_dir(tmp_path)
    _check_round(d, [CHECK_OK])
    rec = _sess_jsonl(tmp_path, 'agent-x.jsonl')          # 세션 절 그물의 가짜 기록
    b = _board(_build_proof(mini_repo, tmp_path / 'r.html', d, ['--verdict', '판정.'], monkeypatch,
                            prov={**PROV_OK, 'record': str(rec)}))
    assert '확인자 5분 0초' in b and '토큰 입력 101' in b


LAYOUT_JS = r"""
const pw = require(process.env.PLAYWRIGHT_MODULE);
(async () => {
  const browser = await pw.chromium.launch();
  const res = {};
  for (const w of [390, 1280]) {
    const page = await browser.newPage({ viewport: { width: w, height: 900 } });
    await page.goto(process.argv[1]);
    const closed = await page.evaluate(() => {
      const de = document.documentElement;
      const imgs = [...document.querySelectorAll('.pv-item .pv-shot img')].map(i => {
        const r = i.getBoundingClientRect(), box = i.closest('.pv-side').getBoundingClientRect();
        return { ratio: r.width / r.height, natural: i.naturalWidth / i.naturalHeight,
                 fit: getComputedStyle(i).objectFit, inside: r.width <= box.width + 1 };
      });
      return { over: de.scrollWidth - de.clientWidth, imgs };
    });
    await page.click('#pv-z-1 .pv-shot');
    const open = await page.evaluate(() => document.querySelector('#pv-z-1').matches(':popover-open'));
    // 펼친 칸(#2251) — 그려진 크기와 원본, 칸 폭, 뷰포트 높이
    const opened = await page.evaluate(() => {
      const i = [...document.querySelectorAll('#pv-z-1 .pv-shot img')].pop();   // 후 캡처
      const r = i.getBoundingClientRect(), box = i.closest('.pv-side').getBoundingClientRect();
      return { w: r.width, h: r.height, nw: i.naturalWidth, nh: i.naturalHeight, side: box.width,
               vh: innerHeight };
    });
    // 옆(전) 칸 위 휠은 펼친 칸을 내린다 — 칸 혼자 스크롤 상자가 되면 뒤 리포트가 움직였다(#2251 독립 확인)
    const doc0 = await page.evaluate(() => document.scrollingElement.scrollTop);
    await page.mouse.move(w * 0.25, 450);
    await page.mouse.wheel(0, 600);
    await page.waitForTimeout(300);
    opened.wheel = await page.evaluate((doc0) => ({
      pop: document.querySelector('#pv-z-1').scrollTop,
      doc: document.scrollingElement.scrollTop - doc0 }), doc0);
    res[w] = { closed, open, opened };
    await page.close();
  }
  console.log(JSON.stringify(res));
  await browser.close();
})().catch(e => { console.error(String(e)); process.exit(1); });
"""


@pytest.mark.skipif(not os.path.isdir(PW_MODULE), reason='Playwright 모듈 없음')
def test_board_layout_phone_and_desktop(mini_repo, tmp_path, monkeypatch):
    """폰 390px 과 데스크톱 1280px — 가로 넘침 0, 캡처는 잘리지 않고 비율 유지,
    누르면 전후 짝이 popover 로 열린다(spec §4.4, §6.2)."""
    d = _proof_dir(tmp_path, items=[
        {'id': 1, 'ask': '목록에서 판정 한 줄이 보인다', 'kind': 'screen', 'place': '이슈 목록', 'where': 'http://h:8123/issues',
         'verdict': 'done', 'before': {'files': ['before/1.png'], 'ref': '8097'},
         'after': {'files': ['after/1.png'], 'ref': 'HEAD'}},
        {'id': 2, 'ask': '명령이 된다', 'kind': 'tool', 'place': '이슈 목록', 'where': '$ bin/x', 'verdict': 'done',
         'before': {'files': ['before/2.json'], 'summary': '긴 줄 x'},
         'after': {'files': ['after/2.json'], 'summary': '긴 줄 y'}}])
    _png(d / 'after' / '1.png', 810, 2485, color=(40, 160, 60))      # 세로로 긴 캡처(가이드 한 절, #2251)
    _run_file(d / 'before' / '2.json', 'x' * 500 + '\n')            # 줄바꿈 없는 긴 줄
    _run_file(d / 'after' / '2.json', 'y' * 500 + '\n')
    _check_round(d, [CHECK_OK])
    out = tmp_path / 'r.html'
    _build_proof(mini_repo, out, d, ['--verdict', '판정.'], monkeypatch, prov=PROV_OK)
    r = subprocess.run(['node', '-e', LAYOUT_JS, out.as_uri()], capture_output=True, text=True,
                       env={**os.environ, 'PLAYWRIGHT_MODULE': PW_MODULE}, timeout=120)
    assert r.returncode == 0, r.stderr
    res = json.loads(r.stdout)
    for w in ('390', '1280'):
        assert res[w]['closed']['over'] <= 0, (w, res[w])
        assert res[w]['open'] is True, w
        assert res[w]['closed']['imgs'], w
        for im in res[w]['closed']['imgs']:
            assert im['fit'] != 'cover' and im['inside'], (w, im)
            assert abs(im['ratio'] - im['natural']) < 0.02, (w, im)
    o = res['1280']['opened']           # 데스크톱은 원래 크기 1:1 — 화면 높이에 맞추지 않는다
    assert (o['nw'], o['nh']) == (810, 2485), o
    assert abs(o['w'] - o['nw']) <= 1 and abs(o['h'] - o['nh']) <= 1, o
    assert o['wheel']['pop'] > 0 and o['wheel']['doc'] == 0, o     # 펼친 칸이 내려가고 뒤 리포트는 그대로
    o = res['390']['opened']            # 폰은 폭에 맞추고 높이는 묶지 않는다
    assert o['w'] <= o['side'] + 1, o
    assert abs(o['w'] / o['h'] - o['nw'] / o['nh']) < 0.02, o
    assert o['h'] > o['vh'], o


GALLERY_KEYS_JS = r"""
const pw = require(process.env.PLAYWRIGHT_MODULE);
(async () => {
  const browser = await pw.chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
  await page.goto(process.argv[1]);
  const st = () => page.evaluate(() => {
    const lb = [...document.querySelectorAll('.lb')].filter(e => e.matches(':popover-open'));
    const ring = lb.length ? [...lb[0].querySelectorAll('.lb-nav')].filter(e =>
      getComputedStyle(e).outlineStyle !== 'none').map(e => e.className) : [];
    return { open: lb.map(e => e.id), focus: document.activeElement.id, ring };
  });
  const log = [];
  await page.focus('#th-1');
  for (const k of ['Enter', 'Tab', 'Enter', 'Tab', 'Enter', 'Shift+Tab', 'Enter', 'Escape']) {
    await page.keyboard.press(k);
    log.push([k, await st()]);
  }
  console.log(JSON.stringify(log));
  await browser.close();
})().catch(e => { console.error(String(e)); process.exit(1); });
"""


@pytest.mark.skipif(not os.path.isdir(PW_MODULE), reason='Playwright 모듈 없음')
def test_gallery_prev_next_by_keyboard(mini_repo, tmp_path):
    """사진 확대 보기의 이전·다음을 키보드로(이슈 #783) — Tab 이 다음 썸네일을 고르고
    그 고리가 열린 장의 › 에 비치며, Enter 로 장이 바뀐다. 장은 늘 하나만 열린다."""
    imgs = [_png(tmp_path / f'{i}.png', 60, 40, (i * 60, 0, 0)) for i in range(1, 4)]
    out = tmp_path / 'r.html'
    _build(mini_repo, out, extra=[a for i, p in enumerate(imgs, 1) for a in ('--image', f'장{i}={p}')])
    r = subprocess.run(['node', '-e', GALLERY_KEYS_JS, out.as_uri()], capture_output=True, text=True,
                       env={**os.environ, 'PLAYWRIGHT_MODULE': PW_MODULE}, timeout=120)
    assert r.returncode == 0, r.stderr
    got = [(k, s['open'], s['focus'], s['ring']) for k, s in json.loads(r.stdout)]
    assert got == [
        ('Enter', ['img-1'], 'th-1', []),
        ('Tab', ['img-1'], 'th-2', ['lb-nav lb-next']),        # 다음을 골랐다 — › 에 고리
        ('Enter', ['img-2'], 'th-2', []),                       # 넘어갔다, 앞 장은 닫혔다
        ('Tab', ['img-2'], 'th-3', ['lb-nav lb-next']),
        ('Enter', ['img-3'], 'th-3', []),
        ('Shift+Tab', ['img-3'], 'th-2', ['lb-nav lb-prev']),  # 이전을 골랐다 — ‹ 에 고리
        ('Enter', ['img-2'], 'th-2', []),
        ('Escape', [], 'th-2', []),
    ], got


# ── 틀린 확인자 결과·항목표는 traceback 이 아니라 「확인 못 함」이나 거절로 끝난다(Review Focus 2) ──

def test_checker_json_that_is_not_a_run_is_not_evidence(mini_repo, tmp_path, monkeypatch):
    d = _proof_dir(tmp_path)
    rd = _check_round(d, [{**CHECK_OK, 'after': ['a1.json']}])
    (rd / 'a1.json').write_text('{"not": "a capture run"}', encoding='utf-8')
    h = _build_proof(mini_repo, tmp_path / 'r.html', d, ['--verdict', '판정.'], monkeypatch,
                     prov=PROV_OK)
    item = h[h.index('id="pv-1"'):h.index('id="limits"')]
    assert '<span class="chip c-warn">세션만 확인</span>' in item
    assert '<span class="chip c-ok">확인됨</span>' not in item and '확인됨 0/1' in h
    assert '1번 세션만 확인 — 확인자가 됨이라 했지만 후 증거가 없다' in h[h.index('id="limits"'):]


def test_checker_result_with_a_bad_shape_is_no_check(mini_repo, tmp_path, monkeypatch):
    d = _proof_dir(tmp_path)
    _check_round(d, [{**CHECK_OK, 'saw': ['첫 행', '둘째 행']}])
    h = _build_proof(mini_repo, tmp_path / 'r.html', d, ['--verdict', '판정.'], monkeypatch,
                     prov=PROV_OK)
    item = h[h.index('id="pv-1"'):h.index('id="limits"')]
    assert '독립 확인 없음 — result.json 형식이 틀렸다(1번 saw 가 글이 아니다)' in item
    assert '<span class="chip c-warn">세션만 확인</span>' in item and '확인됨 0/1' in h


def test_numeric_ref_is_refused_without_traceback(mini_repo, tmp_path):
    d = _proof_dir(tmp_path)
    doc = json.loads((d / 'items.json').read_text(encoding='utf-8'))
    doc['items'][0]['before']['ref'] = 8097
    (d / 'items.json').write_text(json.dumps(doc, ensure_ascii=False), encoding='utf-8')
    r = _build_fail(mini_repo, tmp_path / 'x.html', ['--proof', str(d), '--verdict', '판정.'])
    assert r.returncode != 0 and '1번: before.ref 는 문자열이어야 한다' in r.stderr
    assert 'Traceback' not in r.stderr and not (tmp_path / 'x.html').exists()


def test_board_byte_cap_names_the_byte_cap(mini_repo, tmp_path, monkeypatch):
    monkeypatch.setattr(dr, 'MAX_IMAGE_BYTES', 2048)
    d = _proof_dir(tmp_path)
    with pytest.raises(SystemExit) as ei:
        _build_proof(mini_repo, tmp_path / 'r.html', d, ['--verdict', '판정.'], monkeypatch)
    msg = str(ei.value)
    assert '상한 2KB' in msg and '증거판 1번 2장' in msg and '30장' not in msg, msg


def test_checker_cost_failure_is_escaped(mini_repo, tmp_path, monkeypatch):
    d = _proof_dir(tmp_path)
    _check_round(d, [CHECK_OK])

    def boom(path):
        raise ValueError('<b>x</b> & y')
    monkeypatch.setattr(dr, 'parse_session_meta', boom)
    b = _board(_build_proof(mini_repo, tmp_path / 'r.html', d, ['--verdict', '판정.'], monkeypatch,
                            prov={**PROV_OK, 'record': str(tmp_path / 'agent-x.jsonl')}))
    assert '확인자 비용을 못 쟀다(ValueError(&#x27;&lt;b&gt;x&lt;/b&gt; &amp; y&#x27;))' in b
    assert '<b>x</b>' not in b


def test_run_head_is_escaped(mini_repo, tmp_path, monkeypatch):
    """capture run JSON 은 세션도 확인자도 쓴다 — head 가 태그로 풀리면 뒤 절(「확인 못 한 것」까지)이
    주석이나 스크립트 글로 먹힌다(리뷰 실측, Chromium). 세션 쪽 <script>, 확인자 쪽 <!--."""
    d = _proof_dir(tmp_path, items=[
        {'id': 1, 'ask': '명령이 된다', 'kind': 'tool', 'place': '이슈 목록', 'where': '$ bin/x', 'verdict': 'done',
         'before': {'files': ['before/1.json'], 'summary': 'a'},
         'after': {'files': ['after/1.json'], 'summary': 'b'}}])
    _run_file(d / 'before' / '1.json', 'a\n', head='<script>x')
    _run_file(d / 'after' / '1.json', 'b\n')
    rd = _check_round(d, [{'id': 1, 'verdict': 'done', 'before': [], 'after': ['c1.json'],
                           'saw': '명령이 됐다', 'reason': None}])
    _run_file(rd / 'c1.json', 'c\n', head='<!-- none')
    h = _build_proof(mini_repo, tmp_path / 'r.html', d, ['--verdict', '판정.'], monkeypatch,
                     prov=PROV_OK)
    assert '<script>x' not in h and '<!-- none' not in h
    assert '/w@&lt;script&gt;x' in h and '/w@&lt;!-- none' in h


def test_null_verdict_voids_only_its_item(mini_repo, tmp_path, monkeypatch):
    """확인자가 한 항목의 판정을 비워도 회차 전체가 날아가지 않는다 — 1번은 확인됨 그대로(리뷰 실측)."""
    one = {'ask': '목록에서 판정 한 줄이 보인다', 'kind': 'screen', 'place': '이슈 목록', 'where': 'http://h:8123/issues',
           'verdict': 'done', 'before': {'files': ['before/1.png'], 'ref': '8097'},
           'after': {'files': ['after/1.png'], 'ref': 'HEAD'}}
    d = _proof_dir(tmp_path, items=[{'id': 1, **one}, {'id': 2, **one, 'ask': '상세에서도 보인다'}])
    _check_round(d, [CHECK_OK, {**CHECK_OK, 'id': 2, 'verdict': None}])
    h = _build_proof(mini_repo, tmp_path / 'r.html', d, ['--verdict', '판정.'], monkeypatch,
                     prov=PROV_OK)
    assert '확인됨 1/2' in h
    item2 = h[h.index('id="pv-2"'):h.index('id="limits"')]
    assert '<span class="chip c-ok">확인됨</span>' not in item2 and '확인자 판정 None 을 모른다' in item2


def test_non_string_none_reason_is_refused_without_traceback(mini_repo, tmp_path):
    d = _proof_dir(tmp_path)
    doc = json.loads((d / 'items.json').read_text(encoding='utf-8'))
    doc['items'][0].update(verdict='not_done', reason='판정 칸이 없다',
                           before={'files': [], 'none_reason': 5})
    (d / 'items.json').write_text(json.dumps(doc, ensure_ascii=False), encoding='utf-8')
    r = _build_fail(mini_repo, tmp_path / 'x.html', ['--proof', str(d), '--verdict', '판정.'])
    assert r.returncode != 0 and '1번: before.none_reason 은 문자열이어야 한다' in r.stderr
    assert 'Traceback' not in r.stderr and not (tmp_path / 'x.html').exists()


def test_gallery_byte_cap_names_the_board_counts(mini_repo, tmp_path, monkeypatch):
    """증거판 몫과 갤러리가 합쳐 바이트 상한을 넘기면 갤러리 쪽 거절도 항목별 장수를 적는다(spec §4.5)."""
    d = _proof_dir(tmp_path)
    _, _, board_bytes, _ = dr.encode_board(P.assess(str(d)))
    monkeypatch.setattr(dr, 'MAX_IMAGE_BYTES', board_bytes + 1)     # 증거판은 들어가고 갤러리가 넘긴다
    g = _png(tmp_path / 'g.png', 300, 300, color=(10, 10, 10))
    with pytest.raises(SystemExit) as ei:
        _build_proof(mini_repo, tmp_path / 'r.html', d, ['--verdict', '판정.', '--image', f'g={g}'],
                     monkeypatch)
    msg = str(ei.value)
    assert msg.startswith('캡처 합계가 상한') and '— 증거판 1번 2장 · 갤러리 1장)' in msg, msg


def test_upload_cap_refusal_names_board_counts_only_with_a_board(mini_repo, tmp_path, monkeypatch):
    """옛 호출의 8MB 거절 글은 증거판이 없던 때 그대로(「증거판」 없음)이고, --proof 면 항목별 장수를 적는다."""
    monkeypatch.setattr(dr, 'MAX_REPORT_BYTES', 4 * 1024)
    a = _png(tmp_path / 'a.png', 600, 400)
    legacy = dr.build_parser().parse_args(
        ['--repo', str(mini_repo), '--range', 'HEAD~2..HEAD', '--out', str(tmp_path / 'l.html'),
         '--title', 't', '--no-session', '--image', f'a={a}'])
    with pytest.raises(SystemExit) as ei:
        dr.build(legacy)
    assert '(관제소 업로드 상한)를 넘는다 — 캡처 1장을 줄이거나 범위를 좁혀라.' in str(ei.value)
    assert '증거판' not in str(ei.value)
    with pytest.raises(SystemExit) as ei:
        _build_proof(mini_repo, tmp_path / 'r.html', _proof_dir(tmp_path),
                     ['--verdict', '판정.', '--image', f'a={a}'], monkeypatch)
    assert '— 캡처 3장(증거판 1번 2장 · 갤러리 1장)을 줄이거나' in str(ei.value), str(ei.value)

# ── #1004 그림 입구(--figure) ─────────────────────────────────────────────

FIG_OK = ('<figure class="fig-x"><svg role="img" aria-label="전후" viewBox="0 0 720 200">'
          '<rect class="fig-node" x="10" y="10" width="100" height="40"/>'
          '<text class="fig-label" x="20" y="35" font-size="14" fill="var(--fg)">전</text>'
          '<path class="fig-edge fig-hot" d="M110 30 L200 30" stroke="var(--accent)"/>'
          '</svg><figcaption>바뀐 경로는 하나다.</figcaption></figure>')


def _fig_reject(text):
    with pytest.raises(SystemExit) as e:
        dr.check_figure(text)
    return str(e.value)


def test_figure_skeleton_passes():
    assert dr.check_figure(FIG_OK) == ['0 0 720 200']


@pytest.mark.parametrize('text, word', [
    # 1 형식
    (FIG_OK.replace('<figcaption>바뀐 경로는 하나다.</figcaption>', ''), 'figcaption'),
    (FIG_OK + FIG_OK, '<figure> 가 2개'),
    (FIG_OK.replace(' role="img"', ''), 'role'),
    (FIG_OK.replace(' aria-label="전후"', ''), 'aria-label'),
    (FIG_OK.replace(' viewBox="0 0 720 200"', ''), 'viewBox'),
    ('<p>밖</p>' + FIG_OK, 'figure 밖'),
    # 2 실행과 외부 요소
    (FIG_OK.replace('</svg>', '<script>x()</script></svg>'), '<script>'),
    (FIG_OK.replace('</svg>', '<SCRIPT>x()</SCRIPT></svg>'), '<script>'),
    (FIG_OK.replace('</svg>', '<foreignObject></foreignObject></svg>'), '<foreignobject>'),
    (FIG_OK.replace('</svg>', '<image href="#a"/></svg>'), '<image>'),
    (FIG_OK.replace('<rect ', '<rect onClick="x()" '), 'onclick'),
    (FIG_OK.replace('<rect ', '<a href="javascript:x()"><rect ').replace('</svg>', '</a></svg>'),
     'javascript:'),
    # 3 외부 참조
    (FIG_OK.replace('<rect ', '<use href="http://x/s.svg#a"/><rect '), 'href'),
    (FIG_OK.replace('<rect ', '<use xlink:HREF="x.svg#a"/><rect '), 'xlink:href'),
    (FIG_OK.replace('fill="var(--fg)"', 'fill="URL( http://x/a)"'), 'url('),
    (FIG_OK.replace('<figcaption>', '<figcaption>@import "x";'), '@import'),
    # 4 스타일
    (FIG_OK.replace('</svg>', '<style>.fig-x{}</style></svg>'), '<style>'),
    (FIG_OK.replace('<rect ', '<rect style="fill:red" '), 'style='),
    # 5 색
    (FIG_OK.replace('fill="var(--fg)"', 'fill="#000"'), "fill='#000'"),
    (FIG_OK.replace('stroke="var(--accent)"', 'stroke="red"'), "stroke='red'"),
    # 6 이름
    (FIG_OK.replace('class="fig-node"', 'class="node"'), "class 'node'"),
    (FIG_OK.replace('<rect ', '<rect id="row" '), "id 'row'"),
    # 7 크기
    (FIG_OK.replace('font-size="14"', 'font-size="12"'), 'font-size'),
    # 계획 검토 f3 — SMIL 과 공백 viewBox
    (FIG_OK.replace('</svg>', '<animate attributeName="fill" to="var(--ok)"/></svg>'), '<animate>'),
    (FIG_OK.replace('</svg>', '<set attributeName="href" to="#a"/></svg>'), '<set>'),
    (FIG_OK.replace('viewBox="0 0 720 200"', 'viewBox=" 0 0 720 200"'), '공백'),
    # 리뷰 반영 1 — 태그 허용 목록·외부 참조 속성
    (FIG_OK.replace('<rect ', '<img srcset="http://x/a.png 1x"/><rect '), '<img> — 허용 목록 밖'),
    (FIG_OK.replace('</svg>', '<marquee/></svg>'), '<marquee> — 허용 목록 밖'),
    (FIG_OK.replace('<rect ', '<rect xml:base="http://x/" '), 'xml:base'),
    (FIG_OK.replace('<rect ', '<rect srcset="http://x/a.png" '), "srcset='http://x/a.png'"),
    (FIG_OK.replace('<rect ', '<rect poster="http://x/a" '), 'poster='),
    (FIG_OK.replace('<rect ', '<rect formaction="http://x/a" '), 'formaction='),
    # 리뷰 반영 2 — 깊이 어긋남
    (FIG_OK.replace('바뀐', '바뀐<br>') + '<p>뒤</p>', 'figure 밖'),
    (FIG_OK.replace('<rect class="fig-node" x="10" y="10" width="100" height="40"/>',
                    '<rect class="fig-node" x="10" y="10" width="100" height="40">') + '뒤 글', 'figure 밖'),
    (FIG_OK + '<svg role="img" aria-label="a" viewBox="0 0 1 1"></svg>', 'figure 밖'),
    # 리뷰 반영 3·4·5·6
    (FIG_OK.replace('fill="var(--fg)"', 'flood-color="#000" fill="var(--fg)"'), "flood-color='#000'"),
    (FIG_OK.replace('fill="var(--fg)"', 'lighting-color="red" fill="var(--fg)"'), "lighting-color='red'"),
    (FIG_OK.replace('font-size="14"', 'font-size="nan"'), 'font-size'),
    (FIG_OK.replace('fill="var(--fg)"', 'fill="url(\'http://x/a\')"'), "url('http://x/a')"),
])
def test_figure_rejects(text, word):
    assert word in _fig_reject(text)


def test_figure_allows_safe_values():
    ok = FIG_OK.replace('fill="var(--fg)"', 'fill="url(#fig-g)"').replace(
        '<rect ', '<rect fill="none" stroke="currentColor" ').replace(
        '<path ', '<path fill="transparent" ')
    ok = ok.replace('<rect ', '<defs><linearGradient id="fig-g">'
                    '<stop offset="0" stop-color="var(--ok)"/></linearGradient></defs><rect ', 1)
    assert dr.check_figure(ok) == ['0 0 720 200']


def test_figure_reports_every_problem_at_once():
    bad = FIG_OK.replace('class="fig-node"', 'class="node"').replace(
        'fill="var(--fg)"', 'fill="#000"').replace('font-size="14"', 'font-size="9"')
    msg = _fig_reject(bad)
    assert "class 'node'" in msg and "fill='#000'" in msg and 'font-size' in msg


def test_figure_size_cap():
    big = FIG_OK.replace('</svg>', '<!--' + 'x' * (150 * 1024) + '--></svg>')
    assert '150KB' in _fig_reject(big)


def test_figure_cli_rejects_before_writing(mini_repo, tmp_path):
    f = tmp_path / 'figure.html'
    f.write_text(FIG_OK.replace('fill="var(--fg)"', 'fill="#000"'), encoding='utf-8')
    out = tmp_path / 'r.html'
    r = _build_fail(mini_repo, out, CARD + ['--figure', str(f)])
    assert r.returncode != 0 and '--figure 거절' in r.stderr and not out.exists()


def test_figure_cli_missing_file(mini_repo, tmp_path):
    r = _build_fail(mini_repo, tmp_path / 'r.html', CARD + ['--figure', str(tmp_path / 'no.html')])
    assert r.returncode != 0 and '--figure' in r.stderr


def test_figure_allows_quoted_local_url_and_br():
    ok = FIG_OK.replace('fill="var(--fg)"', 'fill="url(\'#a\')"').replace(
        '<rect ', '<rect stroke=\'url("#a")\' ').replace('바뀐', '바뀐<br>').replace(
        '</figcaption>', '<br/></figcaption>')
    assert dr.check_figure(ok) == ['0 0 720 200']


def test_figure_size_message_has_bytes():
    big = FIG_OK.replace('</svg>', '<!--' + 'x' * (150 * 1024) + '--></svg>')
    msg = _fig_reject(big)
    assert '150KB' in msg and '153,600바이트' in msg and '150KB —' not in msg


def test_figure_banned_tag_reported_once():
    msg = _fig_reject(FIG_OK.replace('</svg>', '<script>x()</script></svg>'))
    assert msg.count('<script>') == 1 and '허용 목록 밖' not in msg


# ── #1004 머지 전 리뷰 I1~I3 — 파서 차이·닫히지 않은 태그·viewBox ────────────
# 검사는 Python HTMLParser 가 본 토큰만 보고 렌더는 조각을 바이트 그대로 싣는다. 두 파서가 경계를
# 다르게 보는 구문은 검사를 지나 브라우저에서 실행된다(리뷰 I1 Chrome 실측). 그 구문은 아예 거절한다.
_FIG_CAP = '<figcaption>바뀐 경로는 하나다.</figcaption>'


def _fig_before_svg(snippet):
    return FIG_OK.replace('<svg ', snippet + '<svg ', 1)


def _fig_caption(inner):
    return FIG_OK.replace(_FIG_CAP, f'<figcaption>{inner}</figcaption>')


@pytest.mark.parametrize('text, word', [
    # I1 — 주석·선언·CDATA·처리 지시: 브라우저는 <!--> 와 HTML 문맥 CDATA 를 첫 > 에서 닫는다
    (_fig_before_svg('<!--><img src=x onerror=x()>-->'), '주석'),
    (_fig_before_svg('<!---><img src=x onerror=x()>-->'), '주석'),
    (_fig_before_svg('<![CDATA[><img src=x onerror=x()>]]>'), 'CDATA'),
    (_fig_before_svg('<!DOCTYPE x>'), '선언'),
    (_fig_before_svg('<?x "><img src=x onerror=x()>"?>'), '처리 지시'),
    (_fig_before_svg('</ x>'), '주석'),
    # I1 — CSS 이스케이프가 url( 검사를 비켜 간다(Chrome 이 바깥 요청을 냈다)
    (FIG_OK.replace('<rect ', '<rect mask="u\\72l(http://x/m.svg#m)" '), '역슬래시'),
    (FIG_OK.replace('<rect ', '<rect mask="u\\72l(http://x/m.svg#m)" '), "mask='u"),
    (FIG_OK.replace('<rect ', '<rect cursor="u\\72l(http://x/c.png), auto" '), 'cursor 속성 — 허용 목록 밖'),
    # I1 — 속성 허용 목록: 목록 밖 속성은 값과 상관없이 거절한다
    (FIG_OK.replace('<rect ', '<rect filter="url(#fig-f)" '), 'filter 속성 — 허용 목록 밖'),
    (FIG_OK.replace('<rect ', '<rect cursor="pointer" '), 'cursor 속성 — 허용 목록 밖'),
    (FIG_OK.replace('<rect ', '<a ping="http://x/p" href="#fig-a"><rect ').replace('</svg>', '</a></svg>'),
     'ping 속성 — 허용 목록 밖'),
    (FIG_OK.replace('<rect ', '<rect src="#fig-a" '), 'src 속성 — 허용 목록 밖'),
    # I1 — url 을 받는 표현 속성은 none 이나 url(#…) 만
    (FIG_OK.replace('<rect ', '<rect clip-path="inset(0) url(#fig-c)" '), "clip-path="),
    (FIG_OK.replace('<rect ', '<rect marker-end="url(#fig-a) x" '), "marker-end="),
    # I1 — 문자 참조: HTMLParser 가 속성값을 풀어서 넘기므로 검사는 브라우저와 같은 값을 본다
    (FIG_OK.replace('<rect ', '<rect transform="&#117;rl(http://x/a)" '), 'url(http://x/a)'),
    (FIG_OK.replace('<rect ', '<rect transform="&#117rl(http://x/a)" '), 'url(http://x/a)'),
    (FIG_OK.replace('fill="var(--fg)"', 'fill="&#x75;rl(http://x/a)"'), 'url(http://x/a)'),
    (FIG_OK.replace('<rect ', '<rect mask="u&#92;72l(http://x/m)" '), '역슬래시'),
    # I1 — svg 의 <title>: Python 은 RCDATA 로 삼키고 브라우저는 그 안의 태그를 SVG 로 만든다(실행된다)
    (FIG_OK.replace('<rect ', '<title><script>x()</script></title><rect '), '<title>'),
    (FIG_OK.replace('<rect ', '<title><img src=x onerror=x()></title><rect '), '<title>'),
    # I1 — svg 안의 HTML 글 꾸밈 태그: 브라우저는 거기서 svg 를 닫아 버린다
    (FIG_OK.replace('</svg>', '<b>x</b></svg>'), 'svg 안의 <b>'),
    (FIG_OK.replace('</svg>', '<text x="1" y="20" font-size="14">a<br>b</text></svg>'), 'svg 안의 <br>'),
    (FIG_OK.replace('</svg>', '<figcaption>속</figcaption></svg>'), 'svg 안의 <figcaption>'),
    # I2 — 닫히지 않은 태그는 그림 밖 리포트 전체로 번진다(Chrome 실측)
    (_fig_caption('<b>주장 <a href="#fig-x">링크'), '<b> 가 닫히지 않았다'),
    (_fig_caption('<b>주장 <a href="#fig-x">링크'), '<a> 가 닫히지 않았다'),
    (_fig_caption('<b>주장</b> <em>강조'), '<em> 가 닫히지 않았다'),
    (_fig_caption('<b><i>x</b></i>'), '</b>'),
    (_fig_caption('<b/>굵게 번진다'), '<b> 가 닫히지 않았다'),
    (FIG_OK.replace(_FIG_CAP, '</g>' + _FIG_CAP), '</g>'),
    (FIG_OK[:-len('</figure>')], '<figure> 가 닫히지 않았다'),
    # I3 — viewBox 는 숫자 넷(공백·쉼표 구분)이고 폭·높이는 0 보다 크다
    (FIG_OK.replace('0 0 720 200', '0 0 - 400'), 'viewBox'),
    (FIG_OK.replace('0 0 720 200', '0 0 . 400'), 'viewBox'),
    (FIG_OK.replace('0 0 720 200', '0 0\n720 200'), 'viewBox'),
    (FIG_OK.replace('0 0 720 200', '0 0\t720 200'), 'viewBox'),
    (FIG_OK.replace('0 0 720 200', '0 0 0 200'), 'viewBox'),
    (FIG_OK.replace('0 0 720 200', '0 0 720 0'), 'viewBox'),
    (FIG_OK.replace('0 0 720 200', '0 0 -720 200'), 'viewBox'),
    (FIG_OK.replace('0 0 720 200', '0 0 ٧٢٠ 200'), 'viewBox'),
    (FIG_OK.replace('0 0 720 200', '0,,0 720 200'), 'viewBox'),
    (FIG_OK.replace('0 0 720 200', '0 0 720 200 5'), 'viewBox'),
])
def test_figure_rejects_parser_differentials(text, word):
    assert word in _fig_reject(text)


@pytest.mark.parametrize('vb', ['0,0,720,400', '0, 0, 720, 400', '0 0 720.5 400', '-10 -10 740 420'])
def test_figure_viewbox_formats_that_pass_and_render(vb):
    frag = FIG_OK.replace('0 0 720 200', vb)
    assert dr.check_figure(frag) == [vb]
    css = dr.render_figure(frag, [vb])
    assert f'svg[viewBox="{vb}"]{{max-width:' in css


def test_figure_allows_closed_inline_tags_void_and_self_closing_svg():
    ok = _fig_caption('<b>주장</b> <a href="#fig-x">링크</a><br>다음 줄<br/><span class="fig-k">끝</span>')
    ok = ok.replace('<rect ', '<g class="fig-g"><circle cx="5" cy="5" r="3"/></g><use href="#fig-a"/><rect ')
    assert dr.check_figure(ok) == ['0 0 720 200']


def test_figure_allows_svg_title_text_and_kit_attrs():
    ok = FIG_OK.replace('<rect ', '<title>전과 후</title><desc>설명</desc><rect rx="6" ry="6" '
                        'stroke-width="2" stroke-dasharray="4 2" opacity="0.8" ').replace(
        'font-size="14"', 'font-size="14" text-anchor="middle" dominant-baseline="middle" font-weight="600"')
    ok = ok.replace('<path ', '<path marker-end="url(#fig-arrow)" clip-path="none" mask="url(\'#fig-m\')" ')
    assert dr.check_figure(ok) == ['0 0 720 200']


def test_figure_md_skeleton_passes():
    md = (Path(__file__).parent / 'FIGURE.md').read_text(encoding='utf-8')
    # 첫 ```html 이 아니라 「## 뼈대」 아래 블록이다 — 앞 절(장비 영역 등)의 조각 예시는 figure 가 아니다
    md = md[md.index('## 뼈대'):]
    block = md[md.index('```html') + len('```html'):]
    block = block[:block.index('```')]
    assert dr.check_figure(block) == ['0 0 720 220']


@pytest.mark.parametrize('text, word', [
    # 재리뷰 N1 — svg <desc> 는 HTML integration point 라 브라우저가 속을 HTML 로 읽는다. <rect/> 의 /
    # 를 버리고 열어 두어 </desc>·</figure> 가 무시되고 그림 뒤 리포트 전체가 desc 안으로 사라졌다
    (FIG_OK.replace('<rect ', '<desc>d<rect/></desc><rect ', 1), '<desc> 안에'),
    (FIG_OK.replace('<rect ', '<desc><g/></desc><rect ', 1), '<desc> 안에'),
    (FIG_OK.replace('<rect ', '<desc><tspan>d</tspan></desc><rect ', 1), '<desc> 안에'),
    # 재리뷰 Minor 1 — 같은 속성이 두 번이면 검사기는 마지막, 브라우저는 첫 값을 본다
    (FIG_OK.replace('viewBox="0 0 720 200"', 'viewBox="0 0\n720 200" viewBox="0 0 720 200"'),
     'viewbox 속성이 두 번'),
    (FIG_OK.replace(' role="img"', ' role="img" ROLE="img"'), 'role 속성이 두 번'),
    (FIG_OK.replace('<rect ', '<rect fill="var(--ok)" fill="var(--bad)" '), 'fill 속성이 두 번'),
])
def test_figure_rejects_desc_markup_and_duplicate_attrs(text, word):
    assert word in _fig_reject(text)


def test_figure_allows_desc_text_and_desc_in_caption_context():
    ok = FIG_OK.replace('<rect ', '<desc>설명 글 a &lt; b</desc><rect ', 1)
    assert dr.check_figure(ok) == ['0 0 720 200']


def test_figure_rejected_problems_all_at_once_across_new_rules():
    bad = _fig_caption('<b>열림').replace('<rect ', '<!-- c --><rect cursor="x" ').replace(
        '0 0 720 200', '0 0 - 200')
    msg = _fig_reject(bad)
    assert '주석' in msg and 'cursor 속성' in msg and '<b> 가 닫히지 않았다' in msg and 'viewBox' in msg


def test_fig_hot_wins_over_fill_kits():
    css = dr.FIG_CSS
    hot = css.index('.fig-hot{')
    for k in ('.fig-before{', '.fig-after{', '.fig-risk{', '.fig-add{', '.fig-del{', '.fig-node{', '.fig-edge{'):
        assert css.index(k) < hot, k


def _fig_file(tmp_path, text=FIG_OK):
    f = tmp_path / 'figure.html'
    f.write_text(text, encoding='utf-8')
    return f


def test_figure_sits_right_after_card_in_proof_report(mini_repo, tmp_path):
    h = _build(mini_repo, tmp_path / 'r.html',
               extra=['--proof', str(_proof_dir(tmp_path)), '--verdict', '판정.',
                      '--figure', str(_fig_file(tmp_path))])
    keys = ('class="card"', 'id="figure"', 'id="proof"', 'id="limits"', 'class="tiles"')
    order = [h.index(k) for k in keys]
    assert order == sorted(order), f'렌더 순서 계약 위반: {order}'
    assert '세션이 그린 설명입니다. 확인은 아래 요청별 확인이 맡습니다.' in h
    assert '바뀐 경로는 하나다.' in h


def test_figure_sits_right_after_card_in_legacy_report(mini_repo, tmp_path):
    h = _build(mini_repo, tmp_path / 'r.html',
               extra=CARD + ['--live', '슬롯=http://h:8182/', '--figure', str(_fig_file(tmp_path))])
    order = [h.index(k) for k in ('class="card"', 'id="figure"', 'class="live"', 'class="tiles"')]
    assert order == sorted(order), f'렌더 순서 계약 위반: {order}'


def test_figure_without_card_follows_header(mini_repo, tmp_path):
    h = _build(mini_repo, tmp_path / 'r.html', extra=['--figure', str(_fig_file(tmp_path))])
    assert h.index('<h1>') < h.index('id="figure"') < h.index('class="tiles"')


def test_figure_kit_css_only_when_figure_given(mini_repo, tmp_path):
    plain = _build(mini_repo, tmp_path / 'a.html', extra=CARD)
    with_fig = _build(mini_repo, tmp_path / 'b.html', extra=CARD + ['--figure', str(_fig_file(tmp_path))])
    assert '.fig-node' not in plain and '.fig-node' in with_fig
    # 다크는 :root 토큰이 맡는다 — 키트에 고정 색이 하나라도 있으면 다크에서 깨진다
    assert not re.search(r'#[0-9a-fA-F]{3,6}\b', dr.FIG_CSS)


def test_figure_narrow_rule_per_viewbox_once(mini_repo, tmp_path):
    two = FIG_OK.replace('</svg>', '</svg><svg role="img" aria-label="둘" viewBox="0 0 720 200"></svg>', 1)
    h = _build(mini_repo, tmp_path / 'r.html', extra=CARD + ['--figure', str(_fig_file(tmp_path, two))])
    rule = 'svg[viewBox="0 0 720 200"]{min-width:619px}'
    assert h.count(rule) == 1


def test_proof_report_without_figure_warns_but_builds(mini_repo, tmp_path):
    out = tmp_path / 'r.html'
    _build(mini_repo, out, extra=['--proof', str(_proof_dir(tmp_path)), '--verdict', '판정.'])
    assert '그림이 없다' in _build.last.stderr and out.exists() and 'id="figure"' not in out.read_text()


def test_legacy_report_without_figure_does_not_warn(mini_repo, tmp_path):
    _build(mini_repo, tmp_path / 'r.html', extra=CARD)
    assert '그림이 없다' not in _build.last.stderr


def _hexes(block):
    return dict(re.findall(r'(--[a-z-]+):(#[0-9a-fA-F]{6}|#[0-9a-fA-F]{3})\b', block))


def test_figure_kit_strokes_and_text_meet_contrast_in_both_themes():
    """spec §5 측정 기준 — 글자 4.5:1, 선 3:1(대비 계산은 tools/watchdog/tests/test_ux_r3_p2.py 와 같다)."""
    light = _hexes(dr.CSS[:dr.CSS.index('@media(prefers-color-scheme:dark)')])
    dark = {**light, **_hexes(dr.CSS[dr.CSS.index('@media(prefers-color-scheme:dark)'):])}

    def lum(h):
        if len(h) == 4:                      # 밝은 --bg 가 #fff 다(계획 검토 f1)
            h = '#' + ''.join(c * 2 for c in h[1:])
        out = []
        for i in (1, 3, 5):
            c = int(h[i:i + 2], 16) / 255
            out.append(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4)
        return 0.2126 * out[0] + 0.7152 * out[1] + 0.0722 * out[2]

    def ratio(a, b):
        x, y = sorted((lum(a), lum(b)), reverse=True)
        return (x + 0.05) / (y + 0.05)

    for toks in (light, dark):
        for t in dr.FIG_TEXT_TOKENS:
            assert ratio(toks[t], toks['--bg']) >= 4.5, t
            assert ratio(toks[t], toks['--card']) >= 4.5, t
        for t in dr.FIG_STROKE_TOKENS:
            assert ratio(toks[t], toks['--bg']) >= 3, t


# ── 이슈 #1004: 숫자 그림(확인됨 칸 · 추가·삭제 막대) ──────────────────────
def test_cells_one_per_item_shape_and_color():
    items = [{'state': 'confirmed'}, {'state': 'conflict'}, {'state': 'unverified'}]
    h = dr.render_cells(items, {'confirmed': 1, 'total': 3})
    assert h.count('<i class="cell') == 3
    assert '<i class="cell c-ok on"' in h            # 확인됨은 채운 칸
    assert '<i class="cell c-bad"' in h and '<i class="cell c-none"' in h   # 나머지는 테두리 칸
    assert 'role="img"' in h and 'aria-label="요청 3개 가운데 확인됨 1개"' in h


def test_cells_empty_items():
    assert dr.render_cells([], {'confirmed': 0, 'total': 0}) == ''


def test_cells_sit_next_to_confirmed_count_in_card(mini_repo, tmp_path, monkeypatch):
    d = _proof_dir(tmp_path)
    _check_round(d, [CHECK_OK])
    h = _build_proof(mini_repo, tmp_path / 'r.html', d, ['--verdict', '판정.'], monkeypatch,
                     prov=PROV_OK)
    line = h[h.index('class="sumline"'):h.index('</div>', h.index('class="sumline"'))]
    assert line.index('확인됨 1/1') < line.index('class="pv-cells"')


@pytest.mark.parametrize('a, d, g, r', [
    (10361, 0, 5, 0), (0, 40, 0, 5), (50, 50, 2, 3), (1, 99, 1, 4), (99, 1, 4, 1), (0, 0, 0, 0)])
def test_dstat_blocks(a, d, g, r):
    h = dr.render_dstat(a, d)
    if a + d == 0:
        assert h.count('<i class="ds zero"') == 5
    else:
        assert h.count('<i class="ds add"') == g and h.count('<i class="ds del"') == r
    assert h.count('<i class="ds') == 5
    assert f'aria-label="추가 {a}줄 · 삭제 {d}줄"' in h


def test_dstat_in_tiles(mini_repo, tmp_path):
    h = _build(mini_repo, tmp_path / 'r.html')
    tiles = h[h.index('class="tiles"'):]
    assert 'class="dstat"' in tiles[:tiles.index('커밋')]


# ── 이슈 #1063: diff 칸 → 하단 「변경 내용」 링크 ──────────────────────────────
def _text_item(diff, iid=2):
    return {'id': iid, 'ask': '설명서가 새 규칙을 적는다', 'kind': 'text', 'place': '이슈 목록', 'where': 'one.txt',
            'verdict': 'done', 'diff': diff}


def test_diff_link_points_at_the_change_anchor(mini_repo, tmp_path, monkeypatch):
    d = _proof_dir(tmp_path)
    doc = json.loads((d / 'items.json').read_text(encoding='utf-8'))
    doc['items'][0]['diff'] = ['two.txt']
    doc['items'].append(_text_item(['one.txt']))
    (d / 'items.json').write_text(json.dumps(doc, ensure_ascii=False), encoding='utf-8')
    h = _build_proof(mini_repo, tmp_path / 'r.html', d, ['--verdict', '판정.'], monkeypatch)
    board = h[h.index('id="proof"'):h.index('id="limits"')]
    one = board[board.index('id="pv-1"'):board.index('id="pv-2"')]
    two = board[board.index('id="pv-2"'):]
    assert '<a href="#f-two.txt"><code>two.txt</code></a>' in one and 'pv-pair' in one
    assert '<a href="#f-one.txt"><code>one.txt</code></a>' in two
    assert '문서 문구 변경' in two and 'pv-pair' not in two
    assert '후 증거 없음' not in two and '전 상태 없음' not in two
    for anchor in ('id="f-two.txt"', 'id="f-one.txt"'):    # 링크가 가리키는 자리가 실제로 있다
        assert anchor in h


@pytest.mark.parametrize('rng, why', [
    ('HEAD~2..HEAD', 'tmp.txt 은 이 범위의 변경 파일이 아니다'),   # 범위 안에서 만들었다 지운 파일
    (None, '범위(--range)가 없어'),
])
def test_dead_diff_link_rejects_the_report(mini_repo, tmp_path, monkeypatch, rng, why):
    d = _proof_dir(tmp_path)
    doc = json.loads((d / 'items.json').read_text(encoding='utf-8'))
    doc['items'].append(_text_item(['tmp.txt']))
    (d / 'items.json').write_text(json.dumps(doc, ensure_ascii=False), encoding='utf-8')
    out = tmp_path / 'r.html'
    with pytest.raises(SystemExit) as ei:
        _build_proof(mini_repo, out, d, ['--verdict', '판정.'], monkeypatch, rng=rng)
    msg = str(ei.value)
    assert msg.startswith('--proof 거절 — 리포트를 만들지 않았다') and '2번: diff 칸 tmp.txt' in msg
    assert why in msg and not out.exists()


def test_dead_diff_links_names_the_new_path_of_a_rename():
    rows = dr.dead_diff_links([{'id': 3, 'diff': ['old.md']}], {'new.md'}, 'a..b', {'new.md': 'old.md'})
    assert rows and '새 경로 new.md' in rows[0]
    assert dr.dead_diff_links([{'id': 3, 'diff': ['new.md']}], {'new.md'}, 'a..b', {}) == []


def test_linked_file_keeps_its_anchor_past_the_size_cap(mini_repo, tmp_path, monkeypatch):
    """분량 상한 뒤로 밀린 파일도 diff 칸이 가리키면 앵커를 남긴다 — 링크가 죽지 않게."""
    monkeypatch.setattr(dr, 'MAX_TOTAL_LINES', 1)
    d = _proof_dir(tmp_path)
    doc = json.loads((d / 'items.json').read_text(encoding='utf-8'))
    doc['items'].append(_text_item(['two.txt']))
    (d / 'items.json').write_text(json.dumps(doc, ensure_ascii=False), encoding='utf-8')
    h = _build_proof(mini_repo, tmp_path / 'r.html', d, ['--verdict', '판정.'], monkeypatch)
    assert '분량 상한에 도달' in h and 'id="f-two.txt"' in h



def test_text_item_with_after_only_says_where_the_before_is(mini_repo, tmp_path, monkeypatch):
    d = _proof_dir(tmp_path)
    doc = json.loads((d / 'items.json').read_text(encoding='utf-8'))
    doc['items'].append({**_text_item(['one.txt']), 'after': {'files': ['after/1.png']}})
    (d / 'items.json').write_text(json.dumps(doc, ensure_ascii=False), encoding='utf-8')
    h = _build_proof(mini_repo, tmp_path / 'r.html', d, ['--verdict', '판정.'], monkeypatch)
    two = h[h.index('id="pv-2"'):h.index('id="limits"')]
    assert '문구 변경 — 전 상태는 아래 「변경 내용」' in two and '전 상태 없음' not in two
    assert 'href="#f-one.txt"' in two


def test_report_reads_widths_declaration_from_the_reported_repo(mini_repo, tmp_path, monkeypatch):
    """거절 7(이슈 #20292) — 리포트는 --repo 저장소의 `[proof] widths` 를 읽는다. 선언이 없으면 예전 그대로."""
    d = _proof_dir(tmp_path)
    _build_proof(mini_repo, tmp_path / 'a.html', d, ['--verdict', '판정.'], monkeypatch)   # 선언 없음
    (mini_repo / '.watchdog').mkdir()
    (mini_repo / '.watchdog' / 'repo.toml').write_text('[proof]\nwidths = [1280, 390]\n', encoding='utf-8')
    out = tmp_path / 'b.html'
    with pytest.raises(SystemExit) as ei:
        _build_proof(mini_repo, out, d, ['--verdict', '판정.'], monkeypatch)
    assert '1번: 화면 항목인데 폭 1280, 390 확인이 없다' in str(ei.value) and not out.exists()


@pytest.mark.parametrize('diff, code', [(['tmp.txt'], 1), (['one.txt'], 0)])
def test_proof_status_with_range_checks_diff_links_like_the_report(mini_repo, tmp_path, monkeypatch,
                                                                  capsys, diff, code):
    """미리 보기와 리포트가 같은 함수로 잰다 — 리포트가 거절할 링크면 status 도 거절한다."""
    monkeypatch.delenv('CLAUDE_CODE_SESSION_ID', raising=False)
    d = _proof_dir(tmp_path)
    doc = json.loads((d / 'items.json').read_text(encoding='utf-8'))
    doc['items'].append(_text_item(diff))
    (d / 'items.json').write_text(json.dumps(doc, ensure_ascii=False), encoding='utf-8')
    rc = P.main(['status', str(d), '--repo', str(mini_repo), '--range', 'HEAD~2..HEAD'])
    err = capsys.readouterr().err
    assert rc == code
    assert ('2번: diff 칸 tmp.txt 은 이 범위의 변경 파일이 아니다' in err) is (code == 1)


def test_internal_number_in_a_summary_only_warns(mini_repo, tmp_path, monkeypatch, capsys):
    d = _pair_item(tmp_path, 'a\n', 'b\n')
    doc = json.loads((d / 'items.json').read_text(encoding='utf-8'))
    doc['items'][0]['after']['summary'] = 'T3 실패 표식 0개'
    (d / 'items.json').write_text(json.dumps(doc, ensure_ascii=False), encoding='utf-8')
    _build_proof(mini_repo, tmp_path / 'r.html', d, ['--verdict', '판정.'], monkeypatch)
    assert '1번 후 요약에 내부 번호가 있다(T3)' in capsys.readouterr().err
    assert (tmp_path / 'r.html').exists()



# ── #1070 리뷰: 한쪽만 바뀐 짝 · 출력 밖 차이 · 파일 없는 칸의 요약 ──────────────────
def test_pure_deletion_is_not_called_the_same(mini_repo, tmp_path, monkeypatch):
    """3→0: 실패 표식 줄이 후에서 사라지기만 하면 후 칸에 바뀐 줄이 없다 — 「출력 같음」이 아니다(리뷰 B)."""
    d = _pair_item(tmp_path, 'ok\nFAIL a\nFAIL b\nFAIL c\n', 'ok\n')
    before, after, _ = _cells(mini_repo, tmp_path, d, monkeypatch)
    assert '<span class="ln d">FAIL a</span>' in before and '출력 같음' not in before
    assert '전 칸의 줄이 없어졌다' in after and '출력 같음' not in after


def test_pure_insertion_is_not_called_the_same(mini_repo, tmp_path, monkeypatch):
    d = _pair_item(tmp_path, 'ok\n', 'ok\nNEW\n')                     # 리뷰 C
    before, after, _ = _cells(mini_repo, tmp_path, d, monkeypatch)
    assert '이 칸엔 없던 줄이 후 칸에 생겼다' in before and '출력 같음' not in before
    assert '<span class="ln a">NEW</span>' in after


def test_exit_code_change_is_visible_when_output_is_the_same(mini_repo, tmp_path, monkeypatch):
    d = _pair_item(tmp_path, 'same\n', 'same\n', {'exit_': 1}, {'exit_': 0})     # 리뷰 A
    before, after, b = _cells(mini_repo, tmp_path, d, monkeypatch)
    for cell in (before, after):
        assert '종료 코드 1 → 0' in cell and '출력 같음' in cell
    assert '<summary>전체 출력 1줄 · 종료 코드 1 · 명령</summary>' in b
    assert '<summary>전체 출력 1줄 · 종료 코드 0 · 명령</summary>' in b


def test_command_change_and_truncation_are_visible(mini_repo, tmp_path, monkeypatch):
    d = _pair_item(tmp_path, 'same\n', 'same\n', {'cmd': 'old'},
                   {'cmd': 'new', 'truncated': True})                             # 리뷰 D
    before, after, b = _cells(mini_repo, tmp_path, d, monkeypatch)
    assert '명령이 다르다' in before and '명령이 다르다' in after
    assert '<summary>전체 출력 1줄 · 종료 코드 0 · 잘림 · 명령</summary>' in b


def test_same_exit_and_command_draw_no_notice(mini_repo, tmp_path, monkeypatch):
    d = _pair_item(tmp_path, 'a\n', 'b\n')
    before, after, _ = _cells(mini_repo, tmp_path, d, monkeypatch)
    assert '종료 코드' not in before + after and '명령이 다르다' not in before + after


@pytest.mark.parametrize('kind, extra, empty_note', [
    ('tool', {'none_reason': '착수 때 못 찍었다'}, '전 상태 없음 — 착수 때 못 찍었다'),
    ('research', {}, '조사라 전 상태가 없다'),
])
def test_summary_without_files_is_still_drawn(mini_repo, tmp_path, monkeypatch, kind, extra, empty_note):
    d = _proof_dir(tmp_path, items=[
        {'id': 1, 'ask': '수치', 'kind': kind, 'place': '이슈 목록', 'where': '$ bin/x', 'verdict': 'done',
         'before': {'files': [], 'summary': '  평균 9초  ', **extra},
         'after': {'files': ['after/1.json'], 'summary': '평균 2초'}}])
    _run_file(d / 'after' / '1.json', 'avg=2\n')
    before, _, _ = _cells(mini_repo, tmp_path, d, monkeypatch)
    assert '<div class="pv-sum">평균 9초</div>' in before and empty_note in before


# ── 「당신이 할 일」 처리 자리(이슈 #2154) ─────────────────────────────────────

def test_next_place_forms_resolve_into_the_todo_text(tmp_path):
    """`=> <주소>` 는 할 일 글 끝 ` → <주소>` 로 풀린다 — 관제소 human_todo 에 칸을 더하지 않고 /todos 링크화가
    그 주소를 잡는다. 글에 이미 링크가 있는 줄은 그대로 지난다."""
    f = tmp_path / 'key.txt'
    f.write_text('k')
    got = dr.resolve_next([
        ('웹', '보기 => https://h/x?a=1'),
        ('이슈', '결정 답 => #2154'),
        ('경로', '머지 => /merge'),
        ('파일', f'키 전달 => file:{f}'),
        ('메일', '보내기 => gmail:in:drafts subject:"KB 반입 건"'),
        ('전화', '담당자 연락 => 없음:전화로만 된다'),
        ('글 안', 'https://h/y 에서 받기'),
        ('번호', '#12 결정에 답'),
    ], code_base='https://cs:8443', console_base='https://c:8097', account='me@example.com')
    d = dict(got)
    assert d['웹'] == '보기 → https://h/x?a=1'
    assert d['이슈'] == '결정 답 → #2154'
    assert d['경로'] == '머지 → https://c:8097/merge'
    assert d['파일'].startswith('키 전달 → https://cs:8443/?folder=') and 'key.txt' in d['파일']
    assert d['메일'] == ('보내기 → https://mail.google.com/mail/u/me@example.com/#search/'
                        'in%3Adrafts%20subject%3A%22KB%20%EB%B0%98%EC%9E%85%20%EA%B1%B4%22')
    assert d['전화'] == '담당자 연락 · 주소 없음(전화로만 된다)'
    assert d['글 안'] == 'https://h/y 에서 받기' and d['번호'] == '#12 결정에 답'


def test_next_place_console_path_stays_relative_without_console():
    assert dr.resolve_next([('경로', '머지 => /merge')]) == [('경로', '머지 → /merge')]


def test_next_place_gmail_without_account_uses_first_mailbox():
    assert dr.gmail_search_url('in:drafts') == 'https://mail.google.com/mail/u/0/#search/in%3Adrafts'


@pytest.mark.parametrize('val, why', [
    ('Gmail 임시보관함 UID 270 확인', '처리 자리가 없다'),
    ('보내기 => 없음:', '이유가 없다'),
    (' => https://h', '할 일이 비었다'),
    ('보내기 => gmail:', '검색어가 비었다'),
    ('키 => file:relative/x', '.. 없는 절대경로여야 한다'),
    ('키 => file:/etc', '디렉터리는 안 된다'),
    ('키 => file:/no/such/file-2154', '그 파일이 없다'),
    ('키 => mailto:x', '주소 꼴을 모른다'),
])
def test_next_place_rejects_with_the_forms(val, why):
    with pytest.raises(SystemExit) as ex:
        dr.resolve_next([('할 일', val)], code_base='https://cs:8443')
    msg = str(ex.value)
    assert why in msg and 'gmail:<Gmail 검색어>' in msg and '없음:<이유>' in msg


def test_next_place_file_needs_code_base(tmp_path):
    f = tmp_path / 'a.txt'
    f.write_text('a')
    with pytest.raises(SystemExit) as ex:
        dr.resolve_next([('파일', f'보기 => file:{f}')])
    assert '--code-base' in str(ex.value)


def test_next_without_place_rejects_the_whole_report(mini_repo, tmp_path):
    """처리 자리 없는 줄이 하나라도 있으면 리포트를 만들지 않는다 — 세션이 거절문의 꼴대로 고쳐 다시 낸다."""
    r = _build_fail(mini_repo, tmp_path / 'x.html',
                    ['--verdict', '판정.', '--verify', '테스트=$ pytest',
                     '--next', '메일=Gmail 임시보관함 UID 270 확인', '--next', '머지=관제소 /merge 에서 누르기'])
    assert r.returncode != 0 and '처리 자리' in r.stderr and '메일=Gmail' in r.stderr
    assert '머지=관제소 /merge' in r.stderr.split('없음:<이유>')[-1]     # 글 안 화면 경로는 => /경로 로만 받는다
    assert not (tmp_path / 'x.html').exists()


def test_next_place_reaches_card_and_meta(mini_repo, tmp_path):
    h = _build(mini_repo, tmp_path / 'r.html',
               extra=['--verdict', '끝났다', '--verify', '테스트=$ pytest -q',
                      '--next', '메일=초안 보내기 => https://mail.google.com/mail/u/0/#search/x'])
    assert issue_report.extract_next(h.encode('utf-8')) == [
        ('메일', '초안 보내기 → https://mail.google.com/mail/u/0/#search/x')]
    assert '초안 보내기 → <a href="https://mail.google.com/mail/u/0/#search/x" title="https://mail.google.com/mail/u/0/#search/x">Gmail</a>' in h


def test_next_card_value_shortens_place_links():
    assert dr.render_next_value('키 → https://cs/?folder=%2Fk&payload=%5B%22openFile%22%5D').endswith('>편집기</a>')
    assert dr.render_next_value('보기 → https://h.ex:9/a').endswith('>h.ex:9</a>')
    assert dr.render_next_value('https://h/y 에서 받기') == '<a href="https://h/y">https://h/y</a> 에서 받기'


@pytest.mark.parametrize('val', ['~/git/EdgeSquare 에서 make 실행', '/tmp/r.html 을 연다', '설정 /etc/hosts 를 본다',
                                 './run.sh 실행', '/usr/share/x 를 본다', 'EdgeSquare /admin 화면에서 확인',
                                 '/api/devices 응답을 본다', '관제소 /merge 에서 누르기'])
def test_next_paths_in_text_are_not_places(val):
    """글 안 `/…` 경로는 /todos 가 화면 경로일 때만 링크로 만든다 — 받아 주면 「주소 없음」 행이 쌓이니 거절하고
    => /경로·=> file: 꼴을 알린다(리뷰 지적)."""
    with pytest.raises(SystemExit) as ex:
        dr.resolve_next([('할 일', val)])
    assert '처리 자리가 없다' in str(ex.value) and '=> file:<절대경로> 로 단다' in str(ex.value)


@pytest.mark.parametrize('val', ['#12 결정에 답하기', '끝냈다.#12 답하기', 'https://h/y 에서 받기'])
def test_next_console_path_issue_and_url_in_text_pass(val):
    assert dr.resolve_next([('할 일', val)]) == [('할 일', val)]


def test_next_file_place_rejects_existing_relative_path(tmp_path, monkeypatch):
    """cwd 기준으로 있는 상대경로도 거절한다 — 받으면 folder= 가 상대경로인 깨진 편집 주소가 된다."""
    (tmp_path / 'a.txt').write_text('a')
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit) as ex:
        dr.resolve_next([('파일', '보기 => file:a.txt')], code_base='https://cs:8443')
    assert '.. 없는 절대경로여야 한다' in str(ex.value)


def test_next_card_value_escapes_place_url_in_href_and_title():
    out = dr.render_next_value('보기 → https://x"onmouseover="alert(1)')
    assert 'href="https://x&quot;onmouseover=&quot;alert(1)"' in out
    assert 'title="https://x&quot;onmouseover=&quot;alert(1)"' in out
    assert '"onmouseover="' not in out


# ── #2251 증거판 캡처는 원래 크기로 박고, 펼친 칸은 원래 크기로 그린다 ──

def _noise(path, w, h):
    """압축이 안 되는 캡처 — 바이트 상한을 재려면 단색이면 안 된다(몇 KB 로 접힌다)."""
    from PIL import Image
    Image.frombytes('RGB', (w, h), os.urandom(w * h * 3)).save(path)
    return path


def _board_ev(tmp_path, shapes, extra_items=()):
    """이미지 하나에 항목 하나 — shapes 는 [(파일명, 폭, 높이)]. 확인자 회차는 없다."""
    d = tmp_path / 'proof'
    (d / 'after').mkdir(parents=True)
    items = []
    for i, (name, w, h) in enumerate(shapes, 1):
        _noise(d / 'after' / name, w, h)
        items.append({'id': i, 'ask': f'{i}번 화면이 보인다', 'kind': 'screen', 'place': '이슈 목록', 'where': 'http://h:8123/x',
                      'verdict': 'done', 'before': {'files': [], 'none_reason': '새 화면'},
                      'after': {'files': [f'after/{name}'], 'ref': 'HEAD'}})
    items += list(extra_items)
    (d / 'items.json').write_text(json.dumps({'request': 'r', 'items': items}, ensure_ascii=False),
                                  encoding='utf-8')
    return d, P.assess(str(d))


def _sizes(media):
    return {os.path.basename(p): (m['w'], m['h']) for p, m in media.items()}


def test_board_keeps_native_size_inside_the_box(tmp_path):
    """폭 1600·높이 4000 상자 안은 원본 그대로, 넘으면 상자에 맞춘다. 가로로 긴 캡처는 옛 규칙과 같다."""
    _, ev = _board_ev(tmp_path, [('tall.png', 810, 2485), ('huge.png', 1600, 5000), ('wide.png', 3000, 1000)])
    media, n, _, _ = dr.encode_board(ev)
    assert n == 3
    assert _sizes(media) == {'tall.png': (810, 2485), 'huge.png': (1280, 4000), 'wide.png': (1600, 533)}


def test_board_falls_back_to_1600_when_native_total_overflows(tmp_path, monkeypatch, capsys):
    """원본 크기 합계가 상한을 넘으면 세로 긴 캡처만 긴 변 1600 으로 되물리고 stderr 에 한 줄 남긴다.
    옛 규칙 합계마저 넘으면 지금과 같은 거절."""
    _, ev = _board_ev(tmp_path, [('tall.png', 300, 2400), ('small.png', 200, 200)])
    native, _, old_total, _ = dr.encode_board(ev)
    capsys.readouterr()
    assert _sizes(native)['tall.png'] == (300, 2400)
    native_total = sum(len(m['uri']) for m in native.values())
    assert old_total < native_total
    monkeypatch.setattr(dr, 'MAX_IMAGE_BYTES', (old_total + native_total) // 2)
    media, _, total, _ = dr.encode_board(ev)
    assert _sizes(media) == {'tall.png': (200, 1600), 'small.png': (200, 200)}
    assert total == old_total                      # 갤러리가 남은 몫을 세는 값은 옛 규칙 그대로
    err = capsys.readouterr().err
    assert '세로 긴 캡처 1장을 1600px 로 줄였다' in err and '상한' in err, err
    monkeypatch.setattr(dr, 'MAX_IMAGE_BYTES', old_total - 1)
    with pytest.raises(SystemExit, match='증거판 캡처 합계가 상한'):
        dr.encode_board(ev)


def test_board_counts_bytes_per_embedding(tmp_path, monkeypatch, capsys):
    """같은 경로가 두 칸에 박히면 두 번 센다 — HTML 은 칸마다 다시 박는다."""
    shared = {'id': 2, 'ask': '같은 캡처를 다시 쓴다', 'kind': 'screen', 'place': '이슈 목록', 'where': 'http://h:8123/y',
              'verdict': 'done', 'before': {'files': [], 'none_reason': '새 화면'},
              'after': {'files': ['after/tall.png'], 'ref': 'HEAD'}}
    _, once = _board_ev(tmp_path / 'a', [('tall.png', 300, 2400)])
    _, twice = _board_ev(tmp_path / 'b', [('tall.png', 300, 2400)], [shared])
    native, _, _, _ = dr.encode_board(twice)
    size = len(next(iter(native.values()))['uri'])
    monkeypatch.setattr(dr, 'MAX_IMAGE_BYTES', int(size * 1.5))   # 한 번은 들어가고 두 번은 넘는다
    capsys.readouterr()
    assert _sizes(dr.encode_board(once)[0])['tall.png'] == (300, 2400)
    assert _sizes(dr.encode_board(twice)[0])['tall.png'] == (200, 1600)
    assert '세로 긴 캡처 1장을' in capsys.readouterr().err


def test_board_redraws_old_size_when_report_cap_overflows(mini_repo, tmp_path, monkeypatch, capsys):
    """원본 크기 캡처가 최종 8MB 를 넘기면 옛 규칙으로 다시 그려 낸다 — 지금 통과하던 리포트를 새로 거절하지 않는다."""
    d, _ = _board_ev(tmp_path, [('tall.png', 300, 2400)])
    big = _build_proof(mini_repo, tmp_path / 'big.html', d, ['--verdict', '판정.'], monkeypatch)
    assert 'width="300" height="2400"' in big
    cap = len(big.encode()) - 1
    monkeypatch.setattr(dr, 'MAX_REPORT_BYTES', cap)
    capsys.readouterr()
    out = _build_proof(mini_repo, tmp_path / 'r.html', d, ['--verdict', '판정.'], monkeypatch)
    assert 'width="200" height="1600"' in out and 'width="300"' not in out
    assert len(out.encode()) <= cap
    assert '세로 긴 캡처 1장을 1600px 로 줄였다 — 리포트' in capsys.readouterr().err


def test_board_open_css_draws_native_size():
    """펼친 칸은 화면 높이에 맞추지 않는다 — 맞춤은 닫힌 칸 몫이다."""
    assert 'calc(100vh - 120px)' not in dr.CSS
    assert '.pv-pair:popover-open .pv-shot img{max-width:none;max-height:none}' in dr.CSS
    assert '@media(max-width:640px){.pv-pair:popover-open .pv-shot img{max-width:100%}}' in dr.CSS


# ── 다른 기기에서 안 열리는 주소는 링크가 아니다(#20826) ─────────────────────

def test_linkify_leaves_loopback_as_text(monkeypatch):
    monkeypatch.setattr(dr, '_CONSOLE_ORIGIN', '')
    got = dr.linkify('https://127.0.0.1:8361/issues 와 http://localhost:8182/esq. 와 https://a.b/c')
    assert got == ('https://127.0.0.1:8361/issues 와 http://localhost:8182/esq. 와 '
                   '<a href="https://a.b/c">https://a.b/c</a>')
    assert '<a' in dr.linkify('http://localhost.example.com/x')


def test_linkify_keeps_a_console_that_lives_on_loopback(monkeypatch):
    monkeypatch.setattr(dr, '_CONSOLE_ORIGIN', 'https://127.0.0.1:8097')
    assert '<a href="https://127.0.0.1:8097/issues/1">' in dr.linkify('https://127.0.0.1:8097/issues/1')
    assert '<a' not in dr.linkify('https://127.0.0.1:8361/issues/1')


def test_place_links_only_with_a_console():
    assert dr.render_place('이슈 목록 => /issues', 'https://c:8097') == '<a href="https://c:8097/issues">이슈 목록</a>'
    assert dr.render_place('이슈 => #12', 'https://c:8097') == '<a href="https://c:8097/issues/12">이슈</a>'
    assert dr.render_place('이슈 목록 => /issues') == '이슈 목록 (/issues)'
    assert dr.render_place('$ watchdog pc') == '<code class="cmd">watchdog pc</code>'
    assert dr.render_place('<b> => https://a.b/?x=1&y=2') == '<a href="https://a.b/?x=1&amp;y=2">&lt;b&gt;</a>'


def test_live_and_next_refuse_loopback(monkeypatch):
    monkeypatch.setattr(dr, '_CONSOLE_ORIGIN', '')
    with pytest.raises(SystemExit, match='watchdog show'):
        dr.check_live_loop([('슬롯', 'http://localhost:8182/esq/')])
    dr.check_live_loop([('시안', 'bundle:a.html'), ('슬롯', 'https://c:8097/show/x/')])
    with pytest.raises(SystemExit, match='이 PC 에서만'):
        dr.resolve_next([('보기', '연다 => http://127.0.0.1:8361/issues')])
