"""proof 그물 — `python3 -m pytest tools/watchdog/diff-report/` 로 돈다(이슈 #731)."""
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
import proof as P  # noqa: E402

PNG = b'\x89PNG\r\n\x1a\n'   # 검증은 확장자와 존재만 본다 — 디코드는 diff_report 몫


def _pdir(tmp_path):
    d = tmp_path / 'proof'
    (d / 'before').mkdir(parents=True)
    (d / 'after').mkdir()
    return d


def _file(d, rel, data=PNG):
    p = d / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return rel


def _run(d, rel, output='ok\n', exit_=0, head='a' * 40):
    rec = {'cmd': 'echo ok', 'cwd': '/tmp', 'exit': exit_, 'output': output,
           'at': '2026-09-23T10:00:00+09:00', 'head': head}
    return _file(d, rel, json.dumps(rec).encode())


def _screen(d, iid=1, verdict='done', **over):
    it = {'id': iid, 'ask': '목록에서 판정 한 줄이 보인다', 'kind': 'screen',
          'place': '이슈 목록', 'where': 'http://h:8123/issues', 'verdict': verdict,
          'before': {'files': [_file(d, f'before/{iid}.png')], 'ref': '8097'},
          'after': {'files': [_file(d, f'after/{iid}.png')], 'ref': 'abc1234'}}
    it.update(over)
    return it


def _doc(items, **extra):
    return {'request': '판정 한 줄을 목록에서 보이게', 'items': items, **extra}


def _write(d, doc):
    (d / 'items.json').write_text(json.dumps(doc, ensure_ascii=False), encoding='utf-8')
    return doc


def _errors(doc, d, stage_keys=None):
    with pytest.raises(P.ProofError) as ei:
        P.validate(doc, str(d), stage_keys)
    return '\n'.join(ei.value.errors)


def test_proof_dir_joins_issue_and_branch(monkeypatch):
    monkeypatch.setattr(P, 'PROOF_ROOT', '/r')
    assert P.proof_dir(731, 'worktree/i731-x') == '/r/731-worktree-i731-x'
    assert P.proof_dir(None, 'feat') == '/r/feat'
    with pytest.raises(P.ProofError):
        P.proof_dir(1, '')


def test_valid_items_pass(tmp_path):
    d = _pdir(tmp_path)
    doc = _doc([_screen(d)], limits=['DB2 정합은 못 돌렸다'], stages={'머지 큐': '이 리포트 뒤 등록'})
    assert P.validate(doc, str(d), ['머지 큐', '배포']) is doc


def test_reject_1_done_without_after(tmp_path):
    d = _pdir(tmp_path)
    assert '거절 1' in _errors(_doc([_screen(d, after={'files': []})]), d)


def test_reject_2_screen_needs_image_after(tmp_path):
    d = _pdir(tmp_path)
    err = _errors(_doc([_screen(d, after={'files': [_run(d, 'after/1.json')]})]), d)
    assert '거절 2' in err and '거절 1' not in err


def test_reject_3_done_needs_before_or_reason(tmp_path):
    d = _pdir(tmp_path)
    assert '거절 3' in _errors(_doc([_screen(d, before=None)]), d)
    P.validate(_doc([_screen(d, before={'files': [], 'none_reason': '착수 때 못 찍었다'})]), str(d))
    research = {'id': 2, 'ask': '실측 수치', 'kind': 'research', 'place': '이슈 목록', 'where': '$ python3 x.py',
                'verdict': 'done', 'after': {'files': [_run(d, 'after/2.json')], 'summary': '2초'}}
    P.validate(_doc([research]), str(d))          # 조사는 전 증거를 면제한다


def test_reject_4_not_done_needs_reason(tmp_path):
    d = _pdir(tmp_path)
    assert '거절 4' in _errors(_doc([_screen(d, verdict='not_done', after=None)]), d)
    P.validate(_doc([_screen(d, verdict='unverified', after=None, reason='슬롯이 안 떴다')]), str(d))


def test_format_errors_are_collected_together(tmp_path):
    d = _pdir(tmp_path)
    items = [_screen(d, kind='movie'), _screen(d, iid=1),
             _screen(d, iid=3, after={'files': ['../outside.png']}),
             _screen(d, iid=4, after={'files': ['/etc/passwd']}),
             _screen(d, iid=5, after={'files': ['after/none.png']})]
    err = _errors(_doc(items), d)
    for frag in ("모르는 kind 'movie'", 'id 가 겹친다', "'../outside.png'", "'/etc/passwd'",
                 '파일이 없다 — after/none.png'):
        assert frag in err, frag


def test_symlink_escaping_the_dir_is_rejected(tmp_path):
    d = _pdir(tmp_path)
    outside = tmp_path / 'secret.png'
    outside.write_bytes(PNG)
    (d / 'after' / 'link.png').symlink_to(outside)
    assert "'after/link.png'" in _errors(_doc([_screen(d, after={'files': ['after/link.png']})]), d)


def test_run_evidence_shape_is_checked(tmp_path):
    d = _pdir(tmp_path)
    _file(d, 'after/bad.json', b'{"cmd": "x"}')
    tool = {'id': 1, 'ask': '명령이 된다', 'kind': 'tool', 'place': '이슈 목록', 'where': '$ x', 'verdict': 'done',
            'before': {'files': [_run(d, 'before/1.json')]}, 'after': {'files': ['after/bad.json']}}
    assert 'capture run 결과가 아니다' in _errors(_doc([tool]), d)


@pytest.mark.parametrize('key,value', [('output', 5), ('cmd', ['echo', 'ok']), ('head', 7)])
def test_run_value_shapes_are_checked(tmp_path, key, value):
    """키가 다 있어도 값 모양이 틀리면 capture run 이 아니다 — 렌더가 그 값을 그대로
    escape·splitlines 해서 뒤에서 터진다(세션 쪽은 validate 가, 확인자 쪽은 _abs_files 가 거른다)."""
    d = _pdir(tmp_path)
    ok = _run(d, 'after/ok.json', head=None)
    assert P.load_run(str(d / ok))['head'] is None          # 저장소 밖에서 찍으면 head 는 null 이다
    rec = json.loads((d / ok).read_text(encoding='utf-8'))
    _file(d, 'after/bad.json', json.dumps({**rec, key: value}).encode())
    with pytest.raises(P.ProofError, match=f'{key} 값의 모양이 틀렸다'):
        P.load_run(str(d / 'after' / 'bad.json'))


def test_stage_keys_checked_only_when_ladder_known(tmp_path):
    d = _pdir(tmp_path)
    doc = _doc([_screen(d)], stages={'배포 끝': 'x'})
    assert '쓸 수 있는 칸: 머지 큐, 배포' in _errors(doc, d, ['머지 큐', '배포'])
    P.validate(doc, str(d), None)                  # 사다리가 없으면 재지 않는다


def test_missing_or_broken_items_json(tmp_path):
    d = _pdir(tmp_path)
    with pytest.raises(P.ProofError, match='항목표가 없다'):
        P.load_items(str(d))
    (d / 'items.json').write_text('{', encoding='utf-8')
    with pytest.raises(P.ProofError, match='JSON 이 아니다'):
        P.load_items(str(d))


OK = {'ok': True, 'reason': None, 'late': set(), 'record': None}
CHECK_DONE = {'id': 1, 'verdict': 'done', 'before': ['b1.png'], 'after': ['a1.png'],
              'saw': '목록 첫 행에 판정이 보였다', 'reason': None}


def _round(d, n, entries=None, missing=(), raw=None):
    """check/<n>/ — prompt.json(지금 항목표의 요약)과 result.json. raw 를 주면 그 글 그대로.
    확인자 증거는 이름대로 깐다 — .json 은 capture run 이다(모양이 틀린 JSON 은 증거로 안 센다)."""
    rd = d / 'check' / str(n)
    rd.mkdir(parents=True)
    doc = json.loads((d / 'items.json').read_text(encoding='utf-8'))
    items = [{k: it.get(k) for k in ('id', 'ask', 'kind', 'where', 'where_before')}
             for it in doc['items']]
    (rd / 'prompt.json').write_text(json.dumps(
        {'template': 1, 'round': n, 'request': doc['request'], 'items': items,
         'result_dir': str(rd), 'capture': 'capture'}, ensure_ascii=False), encoding='utf-8')
    if raw is not None:
        (rd / 'result.json').write_text(raw, encoding='utf-8')
    elif entries is not None:
        for e in entries:
            for rel in (e.get('before') or []) + (e.get('after') or []):
                (_run if rel.endswith('.json') else _file)(rd, rel)
        (rd / 'result.json').write_text(json.dumps(
            {'items': entries, 'missing': list(missing)}, ensure_ascii=False), encoding='utf-8')
    return rd


def _eval(d, prov=OK):
    """evaluate 는 마지막 회차의 출처 확인만 받는다 — 회차를 안 적은 prov 는 그 회차로 찍는다."""
    doc = P.load_items(str(d))
    rounds = [P.load_round(str(d), n) for n in P.list_rounds(str(d))]
    return P.evaluate(doc, str(d), rounds, {'round': rounds[-1]['n'], **prov} if rounds else {})


@pytest.mark.parametrize('session,checker,state', [
    ('done', 'done', 'confirmed'), ('done', 'not_done', 'conflict'), ('done', None, 'session_only'),
    ('not_done', 'done', 'conflict'), ('not_done', 'not_done', 'not_done'), ('not_done', None, 'not_done'),
    ('unverified', 'done', 'checker_only'), ('unverified', 'not_done', 'not_done'),
    ('unverified', None, 'unverified'),
])
def test_state_table_nine_cells(session, checker, state):
    assert P.combine(session, checker) == state
    if checker is None:
        assert P.combine(session, 'unverified') == state     # 확인 못 함 = 확인 없음 열


def test_no_round_means_no_confirmed(tmp_path):
    d = _pdir(tmp_path)
    _write(d, _doc([_screen(d)]))
    ev = _eval(d)
    assert ev['checked'] is False and ev['items'][0]['state'] == 'session_only'
    assert ev['counts'] == {'total': 1, 'confirmed': 0, 'conflict': 0, 'unverified': 1}
    assert ev['rows'] == ['1번 세션만 확인 — 독립 확인 없음']


def test_checked_round_confirms(tmp_path):
    d = _pdir(tmp_path)
    _write(d, _doc([_screen(d)]))
    _round(d, 1, [CHECK_DONE])
    ev = _eval(d)
    it = ev['items'][0]
    assert it['state'] == 'confirmed' and ev['rows'] == [] and ev['checked'] is True
    assert it['view']['after'] == [str((d / 'check' / '1' / 'a1.png').resolve())]
    assert it['files']['after'] == [str((d / 'after' / '1.png').resolve())]


def test_checker_done_without_capture_is_not_counted(tmp_path):
    d = _pdir(tmp_path)
    _write(d, _doc([_screen(d)]))
    _round(d, 1, [{**CHECK_DONE, 'after': []}])
    it = _eval(d)['items'][0]
    assert it['state'] == 'session_only' and '후 증거가 없다' in it['why']
    d2 = _pdir(tmp_path / 'b')
    _write(d2, _doc([_screen(d2)]))
    _round(d2, 1, [{**CHECK_DONE, 'after': ['a1.json']}])
    assert '캡처가 없다' in _eval(d2)['items'][0]['why']


def test_broken_result_is_no_check_without_crash(tmp_path):
    d = _pdir(tmp_path)
    _write(d, _doc([_screen(d)]))
    _round(d, 1, raw='{not json')
    ev = _eval(d)
    assert ev['checked'] is False and '독립 확인 없음' in ev['items'][0]['why']
    d2 = _pdir(tmp_path / 'b')
    _write(d2, _doc([_screen(d2)]))
    _round(d2, 1, raw='{"items": "x"}')
    assert _eval(d2)['items'][0]['state'] == 'session_only'


_NO_VERDICT = {k: v for k, v in CHECK_DONE.items() if k != 'verdict'}


@pytest.mark.parametrize('entry,top,field,why', [
    # 뒤에서 터지거나 엉뚱한 항목에 붙을 모양 — 회차가 통째로 결과가 틀린 회차와 같은 길로 간다
    ({**CHECK_DONE, 'id': [1]}, {}, 'id', None),
    ({**CHECK_DONE, 'id': {'n': 1}}, {}, 'id', None),
    ({**CHECK_DONE, 'id': True}, {}, 'id', None),                   # True == 1 이라 1번에 붙는다
    ({**CHECK_DONE, 'verdict': ['done']}, {}, 'verdict', None),
    ({**CHECK_DONE, 'before': 'b1.png'}, {}, 'before', None),
    ({**CHECK_DONE, 'after': 5}, {}, 'after', None),
    ({**CHECK_DONE, 'saw': ['첫 행']}, {}, 'saw', None),
    ({**CHECK_DONE, 'reason': {'why': 'x'}}, {}, 'reason', None),
    (CHECK_DONE, {'missing': '폰에서도 보이게'}, 'missing', None),
    # 안 터지는 모양 — 회차는 살고 그 항목만 항목별 길로 간다
    ({**CHECK_DONE, 'verdict': None}, {}, None, '확인자 판정 None 을 모른다'),
    (_NO_VERDICT, {}, None, '확인자 판정 None 을 모른다'),
    ({**CHECK_DONE, 'id': None}, {}, None, '확인자가 이 항목을 적지 않았다'),
    ({**CHECK_DONE, 'id': '1'}, {}, None, '확인자가 이 항목을 적지 않았다'),
])
def test_result_entry_shapes_are_checked_at_load(tmp_path, entry, top, field, why):
    """뒤(출처 확인·상태 계산·렌더)에서 터질 모양만 읽을 때 거른다 — 그 회차는 결과가 틀린
    회차와 같은 길(세션만 확인, 「독립 확인 없음 — …」)로 간다. null 판정과 글·null id 는 안
    터지므로 회차를 살리고, 그 항목만 지금처럼 항목별로 다룬다."""
    d = _pdir(tmp_path)
    _write(d, _doc([_screen(d)]))
    _round(d, 1, raw=json.dumps({'items': [entry], 'missing': [], **top}, ensure_ascii=False))
    rnd = P.load_round(str(d), 1)
    ev = _eval(d)
    it = ev['items'][0]
    assert it['state'] == 'session_only'
    if field:
        assert rnd['result'] is None and rnd['error'].startswith('result.json 형식이 틀렸다(')
        assert f'{field} ' in rnd['error'], rnd['error']
        assert ev['checked'] is False and ev['history'] == '1회차 결과 없음'
        assert it['why'] == f'독립 확인 없음 — {rnd["error"]}'
    else:
        assert rnd['result'] is not None and rnd['error'] is None and ev['checked'] is True
        assert it['why'] == why


def test_result_entry_nulls_and_unknown_verdict_still_load(tmp_path):
    """거르는 것은 모양뿐이다 — null 칸과 모르는 판정 글은 지금처럼 항목별로 다룬다."""
    d = _pdir(tmp_path)
    _write(d, _doc([_screen(d)]))
    _round(d, 1, raw=json.dumps({'items': [{'id': 1, 'verdict': 'maybe', 'before': None,
                                            'after': None, 'saw': None, 'reason': None}],
                                 'missing': None}))
    rnd = P.load_round(str(d), 1)
    assert rnd['result'] is not None and rnd['error'] is None
    assert _eval(d)['items'][0]['why'] == "확인자 판정 'maybe' 을 모른다"


def test_checker_path_outside_round_is_dropped(tmp_path):
    d = _pdir(tmp_path)
    _write(d, _doc([_screen(d)]))
    _round(d, 1, [{**CHECK_DONE, 'after': ['../../after/1.png']}])
    it = _eval(d)['items'][0]
    assert it['state'] == 'session_only' and it['view']['after'] == []


def test_abs_files_drops_json_that_is_not_a_capture_run(tmp_path):
    """확인자 쪽은 validate 를 안 거친다 — capture run 모양이 아닌 JSON 은 증거로 안 센다."""
    rd = tmp_path / 'check' / '1'
    _file(rd, 'junk.json', b'{"not": "a capture run"}')
    _file(rd, 'typed.json', json.dumps({'cmd': 'x', 'cwd': '/', 'exit': 0, 'output': 5,
                                        'at': 'x', 'head': None}).encode())
    _file(rd, 'shot.png')
    _run(rd, 'out.json')
    got = P._abs_files(str(rd), ['junk.json', 'typed.json', 'shot.png', 'out.json'])
    assert [os.path.basename(p) for p in got] == ['shot.png', 'out.json']


def test_item_changed_after_round_is_not_counted(tmp_path):
    d = _pdir(tmp_path)
    _write(d, _doc([_screen(d)]))
    _round(d, 1, [CHECK_DONE])
    doc = P.load_items(str(d))
    doc['items'][0]['where'] = 'http://h:8123/other'
    _write(d, doc)
    it = _eval(d)['items'][0]
    assert it['state'] == 'session_only' and '1회차 뒤에 요청이나 자리가 바뀌었다' in it['why']


def test_last_round_without_result_does_not_fall_back(tmp_path):
    d = _pdir(tmp_path)
    _write(d, _doc([_screen(d)]))
    _round(d, 1, [CHECK_DONE])
    _round(d, 2)                                    # 발사문만 있고 결과가 없다
    ev = _eval(d)
    assert ev['last'] == 2 and ev['items'][0]['state'] == 'session_only'
    assert ev['history'] == '1회차 일치 → 2회차 결과 없음'


def test_late_evidence_and_failed_provenance_downgrade(tmp_path):
    d = _pdir(tmp_path)
    _write(d, _doc([_screen(d)]))
    _round(d, 1, [CHECK_DONE])
    late = _eval(d, {**OK, 'late': {1}})['items'][0]
    assert late['state'] == 'session_only' and '시간 밖' in late['why']
    bad = _eval(d, {'ok': False, 'reason': '출처 확인 안 됨 — 기록 없음', 'late': set(), 'record': None})
    assert bad['items'][0]['state'] == 'session_only'
    assert '출처 확인 안 됨' in bad['items'][0]['why']


def test_conflict_rows_limits_and_missing(tmp_path):
    d = _pdir(tmp_path)
    _write(d, _doc([_screen(d), _screen(d, iid=2)], limits=['DB2 는 못 돌렸다']))
    _round(d, 1, [CHECK_DONE, {'id': 2, 'verdict': 'not_done', 'before': [], 'after': ['a2.png'],
                               'saw': '목록에 판정 칸이 없었다', 'reason': '칸 없음'}],
           missing=['폰에서도 보이게'])
    ev = _eval(d)
    assert [i['state'] for i in ev['items']] == ['confirmed', 'conflict']
    assert ev['counts'] == {'total': 2, 'confirmed': 1, 'conflict': 1, 'unverified': 3}
    assert ev['rows'][0] == '2번 엇갈림 — 세션은 됨, 확인자는 안 됨 — 확인자가 본 것: 목록에 판정 칸이 없었다'
    assert ev['rows'][1] == 'DB2 는 못 돌렸다'
    assert ev['rows'][2] == '항목표에 없는 요청(확인자가 찾음) — 폰에서도 보이게'
    assert ev['history'] == '1회차 2번 다름'


def test_summary_line_shapes():
    c = {'total': 4, 'confirmed': 2, 'conflict': 1, 'unverified': 2}
    assert P.summary_line('다 됐다', '커밋까지', c) == \
        '요약: 다 됐다 — 커밋까지 · 확인됨 2/4 · 엇갈림 1 · 확인 못 한 것 2'
    assert P.summary_line('다 됐다', '커밋까지', {**c, 'conflict': 0}) == \
        '요약: 다 됐다 — 커밋까지 · 확인됨 2/4 · 확인 못 한 것 2'
    assert P.summary_line('다 됐다', 'main 머지까지') == '요약: 다 됐다 — main 머지까지'
    assert P.tail_line('커밋까지', c) == '커밋까지 · 확인됨 2/4 · 엇갈림 1 · 확인 못 한 것 2'


def _ready(tmp_path):
    d = _pdir(tmp_path)
    _write(d, _doc([_screen(d), {'id': 2, 'ask': '명령이 된다', 'kind': 'tool', 'place': '이슈 목록', 'where': '$ bin/x',
                                 'where_before': '$ git stash; bin/x', 'verdict': 'unverified',
                                 'reason': '슬롯이 안 떴다'}]))
    return d


def test_make_prompt_numbers_rounds_and_saves_prompt_json(tmp_path):
    d = _ready(tmp_path)
    n1, t1 = P.make_prompt(str(d))
    n2, t2 = P.make_prompt(str(d))
    assert (n1, n2) == (1, 2) and '(template 1)' in t1 and 'round 2' in t2
    data = json.loads((d / 'check' / '1' / 'prompt.json').read_text(encoding='utf-8'))
    assert P.render_prompt(data) == t1                     # 출처 확인이 기대는 성질
    assert data['result_dir'] == str((d / 'check' / '1').resolve())
    assert data['capture'] == P.CAPTURE_CMD


def test_prompt_carries_request_but_no_session_judgement(tmp_path):
    d = _ready(tmp_path)
    _, text = P.make_prompt(str(d))
    assert '판정 한 줄을 목록에서 보이게' in text and 'where_before: $ git stash; bin/x' in text
    # 발사문에는 capture 도구 경로와 회차 경로가 절대경로로 실린다. 저장소·워크트리·임시 폴더
    # 이름에 판정 낱말(done 등)이 들어 있으면 거짓 빨강이 나니(#1490) 경로를 지운 뒤 잰다.
    body = text.replace(P.CAPTURE_CMD, '<capture>').replace(str(tmp_path), '<tmp>')
    for leak in ('done', 'unverified', '슬롯이 안 떴다', 'after/1.png', 'abc1234', '8097'):
        assert leak not in body, leak


def test_prompt_refuses_invalid_items(tmp_path):
    d = _pdir(tmp_path)
    _write(d, _doc([_screen(d, after={'files': []})]))
    with pytest.raises(P.ProofError, match='거절 1'):
        P.make_prompt(str(d))
    assert not (d / 'check').exists()


def test_cli_dir_and_prompt(tmp_path):
    env = {**os.environ, 'SESSION_PROOF_ROOT': str(tmp_path / 'root')}
    r = subprocess.run([str(HERE / 'proof'), 'dir', '--issue', '731', '--branch', 'worktree/i731-x'],
                       capture_output=True, text=True, env=env)
    assert r.returncode == 0, r.stderr
    path = Path(r.stdout.strip())
    assert path == tmp_path / 'root' / '731-worktree-i731-x' and (path / 'before').is_dir()
    d = _ready(tmp_path)
    r = subprocess.run([str(HERE / 'proof'), 'prompt', str(d)], capture_output=True, text=True, env=env,
                       cwd=tmp_path)   # 저장소 밖 — 관제소는 두 폭을 선언해 지금 자리를 읽으면 거절 7 이 선다
    assert r.returncode == 0 and r.stdout.startswith('Independent check — round 1')
    assert 'subagent_type: watchdog:independent-checker' in r.stderr


# ── 이슈 #2006: where 가 증거 자리 안을 가리키면 경고 ────────────────────────────
def _home_root(tmp_path, monkeypatch):
    """홈을 tmp 로 옮기고 증거 자리 뿌리를 그 아래 ~/.cache/session-proof 로 — ~·$HOME 꼴을 재려고."""
    home = tmp_path / 'home'
    root = home / '.cache' / 'session-proof'
    root.mkdir(parents=True)
    monkeypatch.setenv('HOME', str(home))
    monkeypatch.setattr(P, 'PROOF_ROOT', str(root))
    return home, root


@pytest.mark.parametrize('form', ['abs', '~', '$HOME', '${HOME}'])
def test_where_inside_the_proof_root_warns_in_each_form(tmp_path, monkeypatch, capsys, form):
    home, root = _home_root(tmp_path, monkeypatch)
    rel = '.cache/session-proof/2006-x/before/repro.sh'
    path = {'abs': f'{home}/{rel}', '~': f'~/{rel}', '$HOME': f'$HOME/{rel}', '${HOME}': f'${{HOME}}/{rel}'}[form]
    d = _pdir(tmp_path)
    _write(d, _doc([_screen(d), {'id': 2, 'ask': '명령이 된다', 'kind': 'tool',
                                 'place': '이슈 목록', 'where': f'$ bash {path}.', 'verdict': 'unverified', 'reason': '안 돌렸다'}]))
    n, _ = P.make_prompt(str(d))                         # 거절이 아니다 — 회차는 그대로 만든다
    assert n == 1
    lines = [l for l in capsys.readouterr().err.splitlines() if l.startswith('경고:')]
    assert lines == [f'경고: 2번 where 가 증거 자리 안({path})을 가리킨다 — 확인자가 거기 닿으면 '
                     '출처 확인이 「독립성 깨짐」으로 읽어 그 회차 항목이 모두 확인됨 0 이 된다. '
                     '스크립트·입력 파일은 증거 자리 밖(예: ~/.cache/session-tools/<이슈>-…/)에 '
                     '복사하고 where 가 그 자리를 가리키게 고쳐라']


def test_where_outside_the_proof_root_is_silent(tmp_path, monkeypatch):
    home, root = _home_root(tmp_path, monkeypatch)
    doc = _doc([{'id': 1, 'place': '이슈 목록', 'where': '$ bash ~/.cache/session-tools/2006-x/repro.sh',
                 'where_before': f'{home}/.cache/session-proof2/x · http://h:8123/issues'}])
    assert P.where_warnings(doc) == []


def test_where_before_and_this_proof_dir_outside_the_root_are_caught(tmp_path, monkeypatch):
    # 뿌리 밖에 둔 증거 자리(pdir)도 독립성 검사는 그 자리를 잰다 — 그 자리도 경고한다
    _home_root(tmp_path, monkeypatch)
    d = _pdir(tmp_path)
    doc = _doc([{'id': 3, 'place': '이슈 목록', 'where': 'http://h/', 'where_before': f'{d}/after/in.txt 를 연다'}])
    [line] = P.where_warnings(doc, str(d))
    assert line.startswith(f'경고: 3번 where_before 가 증거 자리 안({d}/after/in.txt)을')


def test_cli_prompt_and_status_warn_without_changing_the_exit_code(tmp_path):
    home = tmp_path / 'home'
    root = home / '.cache' / 'session-proof'
    d = root / '2006-x'
    (d / 'before').mkdir(parents=True)
    (d / 'after').mkdir()
    _write(d, _doc([_screen(d, where='~/.cache/session-proof/2006-x/before/1.png 를 연다')]))
    env = {**os.environ, 'HOME': str(home), 'SESSION_PROOF_ROOT': str(root),
           'PROOF_PROJECTS_DIR': str(tmp_path / 'projects')}
    for cmd in (['prompt', str(d)], ['status', str(d), '--verdict', '판정.']):
        r = subprocess.run([str(HERE / 'proof'), *cmd], capture_output=True, text=True, env=env,
                           cwd=tmp_path)   # 저장소 밖(두 폭 선언 없음)
        assert r.returncode == 0, r.stderr
        assert r.stderr.count('경고: 1번 where 가 증거 자리 안(~/.cache/session-proof/2006-x/before/1.png)') == 1


# ── 이슈 #20292: 거절 7(두 폭 선언) ─────────────────────────────────────────
def _decl_repo(tmp_path, body='[proof]\nwidths = [1280, 390]\n'):
    repo = tmp_path / 'decl'
    (repo / '.watchdog').mkdir(parents=True)
    subprocess.run(['git', 'init', '-q', str(repo)], check=True)
    if body is not None:
        (repo / '.watchdog' / 'repo.toml').write_text('schema = 1\n' + body, encoding='utf-8')
    return repo


def test_widths_declaration_is_read_from_the_given_repo(tmp_path):
    repo = _decl_repo(tmp_path)
    assert P.repo_widths(str(repo)) == [1280, 390]
    (repo / 'sub').mkdir()
    assert P.repo_widths(str(repo / 'sub')) == [1280, 390]         # 저장소 안 아랫자리에서도 뿌리 파일
    assert P.repo_widths(str(_decl_repo(tmp_path / 'b', body=None))) is None      # 파일 없음
    assert P.repo_widths(str(_decl_repo(tmp_path / 'c', body='[repo]\nbase = "main"\n'))) is None   # 절 없음
    assert P.repo_widths(str(tmp_path / 'nogit')) is None                          # 저장소 아님
    with pytest.raises(P.ProofError, match=r'\[proof\] widths'):
        P.repo_widths(str(_decl_repo(tmp_path / 'd', body='[proof]\nwidths = []\n')))


def test_reject_7_only_when_widths_declared(tmp_path):
    d = _pdir(tmp_path)
    doc = _doc([_screen(d)])
    assert P.validate(doc, str(d)) is doc                            # 선언 없음 — 예전 그대로
    err = _errors_w(doc, d, [1280, 390])
    assert err == ('1번: 화면 항목인데 폭 1280, 390 확인이 없다 — 두 폭(widths)을 다 재거나 '
                   '한쪽만인 까닭(one_width)을 적어라(거절 7)')
    assert '폭 390 확인이 없다' in _errors_w(_doc([_screen(d, widths=[1280])]), d, [1280, 390])
    assert P.validate(_doc([_screen(d, widths=[390, 1280], after=_shots(d, 390, 1280))]), str(d), widths=[1280, 390])
    assert P.validate(_doc([_screen(d, one_width='폰 전용 단추라 데스크톱엔 없다')]), str(d), widths=[1280, 390])
    assert '거절 7' in _errors_w(_doc([_screen(d, one_width='  ')]), d, [1280, 390])   # 빈 까닭은 까닭이 아니다
    # 됨이 아닌 화면, 화면 아닌 항목은 재지 않는다
    tool = {'id': 2, 'ask': '명령이 된다', 'kind': 'tool', 'place': '이슈 목록', 'where': '$ x', 'verdict': 'done',
            'before': {'files': [_run(d, 'before/2.json')], 'summary': '전'},
            'after': {'files': [_run(d, 'after/2.json')], 'summary': '후'}}
    assert P.validate(_doc([_screen(d, verdict='unverified', reason='안 떴다'), tool]), str(d), widths=[1280, 390])
    assert 'widths 는 잰 폭' in _errors_w(_doc([_screen(d, widths=['1280'])]), d, None)


def _png(w, h=10):
    """가로 w 픽셀 PNG 머리(서명 + IHDR) — 거절 7 은 이 폭을 잰다."""
    return PNG + (13).to_bytes(4, 'big') + b'IHDR' + w.to_bytes(4, 'big') + h.to_bytes(4, 'big') + b'\x08\x02\x00\x00\x00'


def _shots(d, *ws, iid=1):
    return {'files': [_file(d, f'after/{iid}-{w}.png', _png(w)) for w in ws], 'ref': 'abc1234'}


def test_reject_7_measures_the_png_width(tmp_path):
    """거절 7 은 세션이 적은 widths 만 믿지 않는다 — 후 PNG 머리의 폭으로 선언 폭마다 한 장을 찾는다(리뷰 I3)."""
    d = _pdir(tmp_path)
    ok = _screen(d, widths=[1280, 390], after=_shots(d, 1280, 390))
    assert P.validate(_doc([ok]), str(d), widths=[1280, 390])
    # 요소만 찍은 캡처(--selector)는 창 폭보다 좁다 — 폰은 390 이하, 데스크톱은 390 넘게
    assert P.validate(_doc([_screen(d, widths=[1280, 390], after=_shots(d, 900, 360))]), str(d), widths=[1280, 390])
    err = _errors_w(_doc([_screen(d, widths=[1280, 390], after=_shots(d, 1280))]), d, [1280, 390])
    assert '후 증거에 폭 390 캡처가 없다' in err and '거절 7' in err          # 데스크톱만 찍고 두 폭이라 적었다
    err = _errors_w(_doc([_screen(d, widths=[1280, 390], after=_shots(d, 390, 380))]), d, [1280, 390])
    assert '후 증거에 폭 1280 캡처가 없다' in err                              # 폰만 두 장
    err = _errors_w(_doc([_screen(d, widths=[1280, 390])]), d, [1280, 390])    # 폭을 못 읽는 그림은 덮지 않는다
    assert '후 증거에 폭 1280, 390 캡처가 없다' in err
    assert P.validate(_doc([_screen(d, one_width='폰 전용 단추')]), str(d), widths=[1280, 390])   # 까닭이 있으면 재지 않는다


def _errors_w(doc, d, widths):
    with pytest.raises(P.ProofError) as ei:
        P.validate(doc, str(d), widths=widths)
    return '\n'.join(ei.value.errors)


def test_prompt_line_for_declared_widths_rerenders_from_prompt_json(tmp_path):
    d = _pdir(tmp_path)
    _write(d, _doc([_screen(d, one_width='폰 전용 단추')]))
    n, text = P.make_prompt(str(d), [1280, 390])
    line = 'Screen items: capture at each width {1280, 390} (--width N) unless the item says one_width.'
    lines = text.splitlines()
    assert lines[lines.index(line) - 1].startswith('Captures: ') and '   one_width: 폰 전용 단추' in lines
    data = json.loads((d / 'check' / str(n) / 'prompt.json').read_text(encoding='utf-8'))
    assert data['widths'] == [1280, 390] and P.render_prompt(data) == text
    # 선언이 없으면 줄도 키도 없다 — 예전 prompt.json 과 같은 글
    _write(d, _doc([_screen(d)]))
    n2, plain = P.make_prompt(str(d))
    data2 = json.loads((d / 'check' / str(n2) / 'prompt.json').read_text(encoding='utf-8'))
    assert 'widths' not in data2 and 'Screen items' not in plain and 'one_width' not in plain
    # 선언이 있는데 폭이 빠진 항목표로는 회차를 만들지 않는다
    _write(d, _doc([_screen(d)]))
    with pytest.raises(P.ProofError, match='거절 7'):
        P.make_prompt(str(d), [1280, 390])
    assert P.list_rounds(str(d)) == [1, 2]


def test_cli_prompt_reads_widths_from_repo(tmp_path):
    repo = _decl_repo(tmp_path)
    d = _pdir(tmp_path)
    _write(d, _doc([_screen(d)]))
    env = {**os.environ, 'SESSION_PROOF_ROOT': str(tmp_path / 'root')}
    r = subprocess.run([str(HERE / 'proof'), 'prompt', str(d)], capture_output=True, text=True, env=env, cwd=repo)
    assert r.returncode == 1 and '거절 7' in r.stderr
    _write(d, _doc([_screen(d, widths=[1280, 390], after=_shots(d, 1280, 390))]))
    r = subprocess.run([str(HERE / 'proof'), 'prompt', str(d), '--repo', str(repo)],
                       capture_output=True, text=True, env=env, cwd=tmp_path)
    assert r.returncode == 0, r.stderr
    assert 'capture at each width {1280, 390}' in r.stdout


def test_checker_definition_prescribes_instead_of_forbidding():
    """금지 문구가 아니라 처방이어야 한다(메모리 feedback_subagent_live_db_default) —
    임시 DB 지정, 라이브 콘솔(`watchdog url`)은 읽기만이고 쓰기 흐름은 사본 콘솔, 결과는 Write 로.
    정의의 원본은 세션 쪽 플러그인 `watchdog` 이다(이슈 #1107 — claude-home 의 `agents/` 자리는 호환 심링크)."""
    agent = HERE.resolve().parent / 'claude-plugin' / 'agents' / 'independent-checker.md'
    text = agent.read_text(encoding='utf-8')
    head = text.split('---')[1]
    assert 'name: independent-checker' in head and 'model: opus' in head   # 정의가 모델을 고정한다(이슈 #20339 설계 3)
    assert 'tools: ["Bash", "Read", "Write", "Glob", "Grep"]' in head
    for frag in ('WATCHDOG_TRACKER_DB=$(mktemp -d)/t.db', 'watchdog url', 'read-only', 'Write tool', 'result.json'):
        assert frag in text, frag


def _iso(t):
    return datetime.fromtimestamp(t, timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.000Z')


def _record(projects, sid, aid, first, uses, t0, t1, agent_type='independent-checker', depth=1,
            as_list=False, cwd=None):
    """가짜 subagent 기록 — 실물과 같은 자리·같은 키. cwd 를 주면 줄마다 싣는다(실물은 다 싣는다)."""
    d = projects / '-home-x' / sid / 'subagents'
    d.mkdir(parents=True, exist_ok=True)
    (d / f'agent-{aid}.meta.json').write_text(json.dumps(
        {'agentType': agent_type, 'description': 'x', 'toolUseId': 't', 'spawnDepth': depth,
         'model': 'opus'}), encoding='utf-8')
    content = [{'type': 'text', 'text': first}] if as_list else first
    recs = [{'type': 'user', 'timestamp': _iso(t0), 'agentId': aid, 'sessionId': sid,
             'isSidechain': True, 'message': {'role': 'user', 'content': content}}]
    for i, (name, inp) in enumerate(uses):
        recs.append({'type': 'assistant', 'timestamp': _iso(t0 + 1), 'agentId': aid,
                     'message': {'id': f'm{i}', 'role': 'assistant', 'model': 'claude-opus-5-5',
                                 'content': [{'type': 'tool_use', 'id': f't{i}', 'name': name,
                                              'input': inp}],
                                 'usage': {'input_tokens': 10, 'output_tokens': 5}}})
    recs.append({'type': 'assistant', 'timestamp': _iso(t1), 'agentId': aid,
                 'message': {'id': 'end', 'role': 'assistant', 'model': 'claude-opus-5-5',
                             'content': [{'type': 'text', 'text': '끝'}],
                             'usage': {'input_tokens': 1, 'output_tokens': 7}}})
    if cwd is not None:
        for r in recs:
            r['cwd'] = cwd
    path = d / f'agent-{aid}.jsonl'
    path.write_text('\n'.join(json.dumps(r, ensure_ascii=False) for r in recs), encoding='utf-8')
    return path


RESULT = {'items': [{'id': 1, 'verdict': 'done', 'before': [], 'after': ['a1.png'],
                     'saw': '목록 첫 행에 판정이 보였다', 'reason': None}], 'missing': []}


def _checked(tmp_path, monkeypatch, *, write=None, first_suffix='', extra_uses=(), mtime=None,
             sid='s1', **rec):
    """확인 한 회차를 끝낸 증거 자리와 그 확인자 기록. 기본은 전부 통과하는 모양."""
    monkeypatch.setenv('PROOF_PROJECTS_DIR', str(tmp_path / 'projects'))
    monkeypatch.setenv('CLAUDE_CODE_SESSION_ID', sid)
    d = _pdir(tmp_path)
    _write(d, _doc([_screen(d)]))
    n, text = P.make_prompt(str(d))
    rd = d / 'check' / str(n)
    now = time.time()
    shot = rd / 'a1.png'
    shot.write_bytes(PNG)
    os.utime(shot, (mtime or now, mtime or now))
    body = json.dumps(RESULT, ensure_ascii=False)
    (rd / 'result.json').write_text(body, encoding='utf-8')
    uses = [('Bash', {'command': f'{P.CAPTURE_CMD} shot --url http://h --out {rd}/a1.png'}),
            ('Write', {'file_path': str(rd / 'result.json'),
                       'content': write if write is not None else body}),
            *extra_uses]
    _record(tmp_path / 'projects', sid, 'a1', text + first_suffix, uses, now - 60, now + 60, **rec)
    return d, n


@pytest.mark.parametrize('agent_type', ['watchdog:independent-checker', 'independent-checker'])
def test_provenance_passes_for_the_real_checker(tmp_path, monkeypatch, agent_type):
    """플러그인 이름과 옛 개인 정의 이름 둘 다 확인자로 받는다(이슈 #1107)."""
    d, n = _checked(tmp_path, monkeypatch, agent_type=agent_type)
    prov = P.provenance(str(d), n, 's1')
    assert prov['ok'] and prov['late'] == set() and prov['record'].endswith('agent-a1.jsonl')
    assert P.assess(str(d), 's1')['counts']['confirmed'] == 1


@pytest.mark.parametrize('kw,why', [
    ({'agent_type': 'general-purpose'}, '기록을 못 찾았다'),
    ({'agent_type': 'other:independent-checker'}, '기록을 못 찾았다'),   # 남의 플러그인 같은 이름
    ({'depth': 2}, '기록을 못 찾았다'),
    ({'first_suffix': '.'}, '기록을 못 찾았다'),               # 발사문 한 글자 다름
    ({'write': '{"items": []}'}, '결과 파일이 확인자가 쓴 것과 다름'),
])
def test_provenance_refuses(tmp_path, monkeypatch, kw, why):
    d, n = _checked(tmp_path, monkeypatch, **kw)
    prov = P.provenance(str(d), n, 's1')
    assert not prov['ok'] and why in prov['reason']
    ev = P.assess(str(d), 's1')
    assert ev['counts']['confirmed'] == 0 and why in ev['items'][0]['why']


def test_evidence_outside_time_window_is_late(tmp_path, monkeypatch):
    d, n = _checked(tmp_path, monkeypatch, mtime=time.time() - 3600)
    assert P.provenance(str(d), n, 's1')['late'] == {1}
    assert '시간 밖' in P.assess(str(d), 's1')['items'][0]['why']


# ── 불변식 1 의 두 방향(C2 리뷰 I4) — assess() 를 거쳐 잰다 ──────────────────

def test_capture_replaced_after_the_checker_ended_is_late(tmp_path, monkeypatch):
    """확인자가 끝나고 한 시간 뒤 회차 안 캡처를 바꿔 넣는다. Write 대조는 파일 이름만 묶으므로
    시간 창의 위쪽 경계(기록 끝 + 2분)가 이 장면의 유일한 방어다 — 「시간 밖」, 확인됨이 아니다."""
    d, n = _checked(tmp_path, monkeypatch)
    rec = P.read_record(P.provenance(str(d), n, 's1')['record'])
    shot = d / 'check' / str(n) / 'a1.png'
    shot.write_bytes(PNG + b'replaced')
    later = rec['last'] + 3600
    os.utime(shot, (later, later))
    assert P.provenance(str(d), n, 's1')['late'] == {1}
    ev = P.assess(str(d), 's1')
    assert ev['counts']['confirmed'] == 0 and '시간 밖' in ev['items'][0]['why']


def test_status_uses_the_last_rounds_own_provenance(tmp_path, monkeypatch):
    """1회차는 진짜 확인자, 2회차는 세션이 손으로 쓴 result.json — 상태를 세는 2회차의 출처
    확인으로 판정해야 한다. 1회차의 통과를 2회차 결과에 붙이면 확인됨이 나온다."""
    d, n = _checked(tmp_path, monkeypatch)
    assert P.assess(str(d), 's1')['counts']['confirmed'] == 1         # 1회차만 있을 때
    n2, _ = P.make_prompt(str(d))
    rd2 = d / 'check' / str(n2)
    (rd2 / 'a1.png').write_bytes(PNG)
    (rd2 / 'result.json').write_text(json.dumps(RESULT, ensure_ascii=False), encoding='utf-8')
    ev = P.assess(str(d), 's1')
    assert ev['last'] == 2 and ev['counts']['confirmed'] == 0
    assert ev['items'][0]['why'] == '출처 확인 안 됨 — 발사문이 같은 확인자 기록을 못 찾았다'
    assert ev['record'] is None          # 1회차 확인자의 시간·토큰을 2회차 것처럼 싣지 않는다


def test_evaluate_refuses_a_provenance_of_another_round(tmp_path):
    """evaluate 는 prov 에 실린 회차가 마지막 회차일 때만 받는다 — 통과(ok)여도, 회차를 안
    실었어도 다른 회차 것이면 「출처 확인 안 됨」이고 그 기록도 싣지 않는다."""
    d = _pdir(tmp_path)
    _write(d, _doc([_screen(d)]))
    _round(d, 1, [CHECK_DONE])
    _round(d, 2, [CHECK_DONE])
    doc = P.load_items(str(d))
    rounds = [P.load_round(str(d), n) for n in (1, 2)]
    for prov in ({**OK, 'round': 1, 'record': '/r/agent-1.jsonl'}, {**OK, 'record': '/r/agent-1.jsonl'}):
        ev = P.evaluate(doc, str(d), rounds, prov)
        assert ev['counts']['confirmed'] == 0 and ev['record'] is None
        assert ev['items'][0]['why'] == '출처 확인 안 됨 — 2회차의 출처 확인이 아니다'
    assert P.evaluate(doc, str(d), rounds, {**OK, 'round': 2})['counts']['confirmed'] == 1


def test_reading_session_evidence_breaks_independence(tmp_path, monkeypatch):
    target = (tmp_path / 'proof' / 'after' / '1.png').resolve()   # 도구는 realpath 로 잰다
    d, n = _checked(tmp_path, monkeypatch, extra_uses=[('Read', {'file_path': str(target)})])
    prov = P.provenance(str(d), n, 's1')
    assert not prov['ok'] and '독립성 깨짐' in prov['reason']


def test_tilde_form_of_the_proof_dir_is_caught(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path))
    d, n = _checked(tmp_path, monkeypatch, extra_uses=[('Bash', {'command': 'ls ~/proof/after'})])
    assert '독립성 깨짐' in P.provenance(str(d), n, 's1')['reason']


def test_neighbour_round_counts_as_outside(tmp_path, monkeypatch):
    other = (tmp_path / 'proof').resolve() / 'check' / '10'
    d, n = _checked(tmp_path, monkeypatch, extra_uses=[('Bash', {'command': f'ls {other}'})])
    assert not P.provenance(str(d), n, 's1')['ok']        # check/10 은 check/1 이 아니다


def _round_paths(tmp_path):
    """_checked 가 만들 증거 자리와 1회차 — 도구 호출을 미리 적으려고."""
    root = (tmp_path / 'proof').resolve()
    return root, root / 'check' / '1'


# ── 파이썬 코드가 찍기만 하는 `..`(#20583) ──
@pytest.mark.parametrize('cmd', [
    # #2590 1회차의 원문(글자만 줄였다) — 출력 앞머리로 찍은 `'..'`
    """D={rd}; curl -s http://h/a | sed -n '/<form/,/<\\/form>/p'; curl -s http://h/b.html | python3 -I -c "\nimport sys,re\n"""
    """h=sys.stdin.read(); s=h[h.find('id=\\"approve\\"'):]; print(re.sub(r'\\n\\s*\\n+','\\n',re.sub('<[^>]+>','',s)))\n"""
    """for m in re.finditer('끝내|폐기',s): print('..',s[max(0,m.start()-70):m.end()+70].replace(chr(10),' '))\"""",
    # #20018 2회차의 원문 — 긴 값을 줄인 글, 뒤에 here-doc
    """R={rd}; copy show 1 | python3 -c "\nimport json,sys; d=json.load(sys.stdin); print({{k:(v if len(str(v))<200 else '..') """
    """for k,v in d.items()}})"\npython3 - <<'P'\nprint([r for r in (1,2)])\nP""",
    """cd {rd}; python3 -c "print('a', '..')" | head -5; ls {rd}""",
    """python3 -c 'print("..", sep=" .. ")' < {rd}/a.json 2>/dev/null | grep -v x | cat""",
    """for i in 1 2; do python3 -c "print(f'{{1}} ..', ['..'], ' .. '.join(['a']), 'x' + '..')" 2>&1; done; ls {rd}""",
    """capture run --out {rd}/a.json -- python3 -c "[print('..', x) for x in 'ab']\"""",
    """if python3 -c "print('..' if 1 else 'x', '...')"; then ls {rd}; fi""",
    """python3 -c "import sys; from sys import stdin; print('..', sys.argv, sys.version_info[0], stdin.read())" {rd} < {rd}/a.json""",
    """D_=1; N_=2; python3 -c "print('..')"; ls {rd} "$D_" "${{N_}}" x""",
    """python3 -c "import json,re; d=json.load(open('{rd}/a.json')); f_name=stdout=os=1; p=re.compile('x')
print(d['exit_code'], '..', d['stdout'][:40], d['os'], p.sub('', d['eval']))\"""",
    """D={rd}; /x/capture run --out $D/a.json -- python3 -c "print('..')" && echo ok; jq -r .output $D/a.json | head -3; ls $D""",
    """curl -s http://h/history?ps=1; ls {rd}; python3 -c "print('..')\"""",
    """cd {rd}; PYTHONUTF8=1 python3 -c "print('..')\"""",
    """N=$(ls {rd} | wc -l); timeout 9 /usr/bin/python3 -Ic "print('..')" && echo "$N\"""",
])
def test_dotdot_that_python_only_prints_keeps_independence(tmp_path, monkeypatch, cmd):
    """`python3 -c` 의 코드가 print 로 화면에 찍기만 하는 글자열은 파일 경로가 아니다(#20583)."""
    _, rd = _round_paths(tmp_path)
    d, n = _checked(tmp_path, monkeypatch, extra_uses=[('Bash', {'command': cmd.format(rd=rd)})],
                    cwd=str(tmp_path / 'wt'))
    prov = P.provenance(str(d), n, 's1')
    assert prov['ok'], prov['reason']


@pytest.mark.parametrize('cmd', [
    # 기대 결과가 이름을 댄 두 꼴 — 정말 회차 밖으로 나간다
    "cd ..",
    "D=$PWD; ls $D/../before",
    # 찍는 글자열 옆의 진짜 상위 경로
    """python3 -c "print('..')"; cat ../2/result.json""",
    """python3 -c "print('..')" ..""",
    # 혼자서는 이 검사가 못 보는 꼴 — 옆의 찍는 글자열만 풀면 함께 풀린다
    """python3 -c "print('..')"; python3 -c "import subprocess; print(subprocess.check_output(['ls','..']))\"""",
    """python3 -c "print('..')"; python3 -c "print([open(p).read() for p in ['../2/x']])\"""",
    """python3 -c "print('..')"; node -e "f(['..'])\"""",
    """python3 -c "print('..', open('../2/result.json').read())\"""",
    """python3 -c "print('..'); print(open('..'+'/2/result.json').read())\"""",
    """cd ..; python3 -c "print('..')\"""",
    # 코드가 그 글자열로 파일을 연다
    """python3 -c "import os; os.chdir('..')\"""",
    """python3 -c "import os; print(os.listdir('..'))\"""",
    """python3 -c "import os; print(*os.listdir(os.path.join(P, '..')))\"""",
    """python3 -c "p='..'; print(p); print(open(p+'/2/x').read())\"""",
    """python3 -c "print(p:='..'); print(open(p+chr(47)+'2').read())\"""",
    """python3 -c "print([open(x+chr(47)+'2') for x in ('..',)])\"""",
    """python3 -c "from os import listdir as print; print('..')\"""",
    """python3 -c "import os; print=os.listdir; print('..')\"""",
    """python3 -c "from glob import *; print('..')\"""",
    """python3 -c "
def print(x): return open(x+chr(47)+'2')
print('..')\"""",
    """python3 -c "import os; globals()['pri'+'nt']=os.listdir; print('..')\"""",
    """python3 -c "import io,contextlib; f=io.StringIO()
with contextlib.redirect_stdout(f): print('..',end='')
print(open(f.getvalue()+chr(47)+'2').read())\"""",
    """python3 -c "import sys,io; sys.stdout=f=io.StringIO(); print('..'); open(f.getvalue())\"""",
    """python3 -c "import subprocess as s; print('..', file=s.Popen('sh',stdin=-1,text=True).stdin)\"""",
    """python3 -c "f=open('l','w'); print('..', file=f)\"""",
    """python3 -c "print('\\x2e.'); open('../2/x')\"""",
    # 찍은 글을 셸이 받아 쓴다
    """cat $(python3 -c "print('..')")/2/result.json""",
    """cat `python3 -c "print('..')"`/2/result.json""",
    """python3 -c "print('..')" | xargs ls""",
    """python3 -c "print('..')" | cat "$(cat)/2/result.json\"""",
    """python3 -c "print('..')" | grep -r verdict $(cat)""",
    """python3 -c "print('..')" | head -5 | tail -1 `cat`/2/result.json""",
    """for i in 1; do python3 -c "print('..')"; done | cat $(cat)""",
    # capture 가 파일에 담은 글을 셸이 받아 쓴다
    """/x/capture run --out a.json -- python3 -c "print('..')"; jq -r .output a.json | xargs ls""",
    """/x/capture run --out a.json -- python3 -c "print('..')"; jq -r .output a.json | sh""",
    """/x/capture run --out a.json -- python3 -c "print('..')"; ls $(jq -r .output a.json)""",
    """/x/capture run --out a.json -- python3 -c "print('..')"; jq -r .output a.json | while read p; do ls $p; done""",
    """C=/x/capture; $C run --out a.json -- python3 -c "print('..')"; . ./a.json""",
    """/x/capture run --out a.json -- python3 -c "print('..')"; python3 -c "import json; print(open(json.load(open('a.json'))['output'][:2]+chr(47)+'2').read())\"""",
    """nohup python3 -c "print('ls', '..')"; sh nohup.out""",
    """python3 -c "from glob import os; print('..')\"""",
    """python3 -c "import glob; print('..'); glob.os.dup2(3,1)\"""",
    """python3 -c "print('..')" | head -1 | xargs ls""",
    """python3 -c "print('ls', '..')" | sh""",
    """python3 -c "print('ls', '..')" |& sh""",
    """python3 -c "print('ls', '..')" > a.sh; sh a.sh""",
    """python3 -c "print('ls', '..')" >> a.sh; sh a.sh""",
    """python3 -c "print('ls', '..')" &> a.sh; sh a.sh""",
    """> a.sh python3 -c "print('ls', '..')"; sh a.sh""",
    """python3 > a.sh -c "print('ls', '..')"; sh a.sh""",
    """python3 -c "print('ls', '..')" 2>/dev/null > a.sh; sh a.sh""",
    """(python3 -c "print('ls', '..')") | sh""",
    """{ python3 -c "print('ls', '..')"; } | sh""",
    """for i in 1; do python3 -c "print('ls', '..')"; done | sh""",
    """if :; then python3 -c "print('ls', '..')"; fi | sh""",
    """for i in 1; do python3 -c "print('ls', '..')"; done > a.sh""",
    """sh <(python3 -c "print('ls', '..')")""",
    """python3 -c "print('ls', '..')" > >(sh)""",
    """exec > a.sh; python3 -c "print('ls', '..')\"""",
    """f() { python3 -c "print('..')"; }; ls $(f)""",
    """python3() { ls $3; }; python3 -c "print('..')" ..""",
    """PATH=$PWD:$PATH; python3 -c "print('..')\"""",
    """python3 -c "import sys; print('..'); print(open(sys._getframe(0).f_code.co_consts[2]+chr(47)+'2').read())\"""",
    """python3 -c "import sys as s; print('..'); print(open(s.argv[0]).read())\"""",
    """python3 -c "from sys import _getframe as g; print('..')\"""",
    """python3 -c "import re; print('..'); re.sys.settrace(1)\"""",
    """python3 -c "g=(print('..') for i in 'a'); print(open(g.gi_code.co_consts[0]+chr(47)+'2').read())\"""",
    """python3 -c "print('..')"; ls ${_:7:2}""",
    """python3 -c "print('..')"; ls $_""",
    """python3 -c "print('..')"; cut -c1-9 /proc/$$/cmdline | xargs ls""",
    """PYTHONPATH=$PWD python3 -c "import json; print('..')\"""",
    """python3 -c "import sys; print('..'); print(open(sys.orig_argv[2][25:27]+chr(47)+'2').read())\"""",
    """python3 -c "print('..'); print(open(open('/proc/self/cmdline').read()[19:21]+chr(47)+'2').read())\"""",
    # 파이썬 코드가 아니거나 다 읽지 못한 글
    """python3 a.py "print('..')\"""",
    """./python3 -c "print('..')\"""",
    """bash -c "print('..')\"""",
    """python3 -c "print('..', $X)\"""",
    """python3 -c "print('..'"  """,
    """ls {'..','x'}""",
])
def test_dotdot_that_python_might_open_still_breaks(tmp_path, monkeypatch, cmd):
    """코드가 그 글자열로 파일을 열 수 있거나, 찍은 글을 셸이 받아 쓰면 그대로 잰다(#20583)."""
    _, rd = _round_paths(tmp_path)
    d, n = _checked(tmp_path, monkeypatch, extra_uses=[('Bash', {'command': f'ls {rd}; {cmd}'})],
                    cwd=str(tmp_path / 'wt'))
    prov = P.provenance(str(d), n, 's1')
    assert not prov['ok'] and prov['reason'].startswith('독립성 깨짐 — '), prov['reason']


_ESCAPES = {
    # C2 리뷰 I1 이 실측한 다섯 모양 — 글자 접두만 보던 검사를 모두 통과해 확인됨 1/1 이었다
    'read-dotdot': lambda rd, root: [('Read', {'file_path': f'{rd}/../../items.json'})],
    'cat-dotdot': lambda rd, root: [('Bash', {'command': f'cat {rd}/../../after/1.png'})],
    'cd-then-dotdot': lambda rd, root: [('Bash', {'command': f'cd {rd} && ls ../..'})],
    'glob-pattern-dotdot': lambda rd, root: [('Glob', {'path': str(rd), 'pattern': '../../after/*'})],
    'copy-session-capture': lambda rd, root: [
        ('Bash', {'command': f'cp {rd}/../../after/1.png {rd}/a1.png'})],
    # 같은 부류 둘 — 앞 호출의 cd 가 뒤 호출로 이어진다, 조상에서 뿌리 이름으로 내려간다
    'cd-persists-to-a-later-call': lambda rd, root: [('Bash', {'command': f'cd {rd}'}),
                                                     ('Bash', {'command': 'cat ../../after/1.png'})],
    'relative-from-an-ancestor': lambda rd, root: [
        ('Bash', {'command': f'cd {root.parent} && cat {root.name}/after/1.png'})],
    # 이 검사의 규칙마다 하나(규칙을 빼면 그 모양만 빨갛다) — 글롭, 명령의 자리 옵션, 변수와 ..,
    # 풀 수 없는 cd, $PWD
    'glob-over-the-root-name': lambda rd, root: [('Bash', {'command': f'ls {root.parent}/*/after'})],
    'glob-tool-recursive': lambda rd, root: [('Glob', {'path': str(root.parent.parent),
                                                       'pattern': '**/items.json'})],
    'capture-cwd-at-an-ancestor': lambda rd, root: [
        ('Bash', {'command': f'{P.CAPTURE_CMD} run --out {rd}/x.json --cwd {root.parent} '
                             f'-- cat {root.name}/after/1.png'})],
    'variable-then-dotdot': lambda rd, root: [('Bash', {'command': f'D={rd}; cat $D/../../after/1.png'})],
    'cd-into-a-variable': lambda rd, root: [('Bash', {'command': f'D=$(echo {rd}); cd "$D"'})],
    # 같은 명령에서 리터럴로 대입한 변수는 풀어서 잰다(#1851) — 다른 회차로 cd 하면 여전히 걸린다
    'cd-into-an-assigned-other-round': lambda rd, root: [
        ('Bash', {'command': f'R={root}/check/2; ls {rd}; cd $R && ls'})],
    'assigned-braced-root': lambda rd, root: [('Bash', {'command': f"B='{root}'; cat ${{B}}/items.json"})],
    'pwd-after-cd': lambda rd, root: [('Bash', {'command': f'cd {root.parent}'}),
                                      ('Bash', {'command': f'cat $PWD/{root.name}/after/1.png'})],
    # 재리뷰(수리 2회) — 셸은 붙은 따옴표 조각을 한 낱말로 잇는다(HOME 은 뿌리의 부모로 둔다)
    'home-var-quoted-copy': lambda rd, root: [
        ('Bash', {'command': f'cp "$HOME"/{root.name}/after/1.png {rd}/a1.png'})],
    'braced-home-var-quoted': lambda rd, root: [('Bash', {'command': f'cat "${{HOME}}"/{root.name}/items.json'})],
    'quoted-root-name': lambda rd, root: [('Bash', {'command': f"cat {root.parent}/'{root.name}'/items.json"})],
    'script-content-quoted': lambda rd, root: [
        ('Write', {'file_path': f'{rd}/s.sh', 'content': f'cat "$HOME"/{root.name}/after/1.png\n'})],
    # 재리뷰(수리 2회) — 단순 명령의 첫 낱말이 아닌 cd 도 자리를 옮긴다
    'bash-c-cd': lambda rd, root: [
        ('Bash', {'command': f"{P.CAPTURE_CMD} run --out {rd}/a.json -- bash -c "
                             f"'cd {root.parent} && cat {root.name}/items.json'"})],
    'if-cd-then': lambda rd, root: [
        ('Bash', {'command': f'if cd {root.parent}; then cat {root.name}/items.json; fi'})],
}


@pytest.mark.parametrize('shape', list(_ESCAPES))
def test_paths_that_leave_the_round_break_independence(tmp_path, monkeypatch, shape):
    """회차 경로에서 출발해도 풀면 회차 밖(증거 자리 안)에 닿는 모양은 모두 「독립성 깨짐」이다 —
    글자 접두가 아니라 셸이 푸는 대로(.. 접기, cd 로 옮긴 자리, 글롭) 잰다."""
    root, rd = _round_paths(tmp_path)
    monkeypatch.setenv('HOME', str(tmp_path))        # "$HOME"/<뿌리 이름> 이 뿌리를 가리키게
    d, n = _checked(tmp_path, monkeypatch, extra_uses=_ESCAPES[shape](rd, root))
    prov = P.provenance(str(d), n, 's1')
    assert not prov['ok'] and prov['reason'].startswith('독립성 깨짐 — '), prov['reason']
    ev = P.assess(str(d), 's1')
    assert ev['counts']['confirmed'] == 0 and '독립성 깨짐' in ev['items'][0]['why']


def test_cd_into_an_assigned_worktree_keeps_independence(tmp_path, monkeypatch):
    """#1850 3회차 확인자의 모양 — 같은 명령에서 리터럴로 대입한 변수로 증거 자리 밖 작업 트리에
    cd 한다. 대입을 풀면 그 자리는 증거 자리 밖이라 독립성이 깨지지 않는다(#1851)."""
    _, rd = _round_paths(tmp_path)
    wt = tmp_path / 'wt'
    uses = [('Bash', {'command': f'C={P.CAPTURE_CMD}; R={rd}; W={wt}\n'
                                 f'for n in KB kb; do $C run --out $R/a-$n.json --cwd $W -- ls $n; done\n'
                                 f'cd $W && git status --short config/'}),
            ('Bash', {'command': f'export W="{wt}"; cd "${{W}}"; ls'})]
    d, n = _checked(tmp_path, monkeypatch, extra_uses=uses)
    assert P.provenance(str(d), n, 's1')['ok']


@pytest.mark.parametrize('cmd', [
    'cd $X',                                   # 대입이 없다
    'X=$(pwd); cd $X',                         # 값이 명령 치환이다
    'X=/tmp/a$Y; cd $X',                       # 값에 변수가 섞였다
    'X=/tmp/a; X=`pwd`; cd $X',                # 뒤 대입이 풀 수 없는 꼴로 덮었다
    'X=/tmp/a cd $X',                          # 명령 앞 임시 대입 — $X 는 대입 전에 펴진다
    'X=/tmp/a; for X in a b; do cd $X; done',  # for 가 덮는다
    'X=/tmp/a; unset X; cd $X',
    'X=/tmp/a; read X; cd $X',
])
def test_unresolvable_assignments_stay_blind(tmp_path, monkeypatch, cmd):
    """풀 수 없는 대입은 지금처럼 모르는 자리다 — 증거 자리를 가리키는 입력이면 깨짐."""
    _, rd = _round_paths(tmp_path)
    d, n = _checked(tmp_path, monkeypatch, extra_uses=[('Bash', {'command': f'ls {rd}; {cmd}'})])
    prov = P.provenance(str(d), n, 's1')
    assert not prov['ok'] and '풀 수 없는 곳으로 cd' in prov['reason'], prov['reason']


_ITEM5 = ("const D=new URL('.',import.meta.url).pathname;\n"
          "await page.screenshot({{path:`${{D}}a5-phone.png`}});\n")


def _heredoc_prov(tmp_path, monkeypatch, cmd):
    root, rd = _round_paths(tmp_path)
    d, n = _checked(tmp_path, monkeypatch, cwd=str(tmp_path / 'wt'),
                    extra_uses=[('Bash', {'command': cmd.format(rd=rd, root=root, up=root.parent, name=root.name)})])
    return P.provenance(str(d), n, 's1')


@pytest.mark.parametrize('cmd', [
    *["D={rd}\ncat > $D/item5.mjs <<" + q + "\n" + _ITEM5 + "EOF\nnode $D/item5.mjs" for q in ("'EOF'", '"EOF"', '\\EOF', "-'EOF'")],
    "D={rd}\ncat <<'EOF' > $D/item5.mjs\n" + _ITEM5 + "EOF\nnode $D/item5.mjs",
    "D={rd}\ncd /tmp && node --input-type=module - <<'EOF'\n" + _ITEM5 + "EOF",
    "export D={rd}\ncat > $D/item5.mjs <<'EOF'\n" + _ITEM5 + "EOF\nnode $D/item5.mjs",
    "D={rd}\ncat > $D/item5.mjs <<'EOF'\nconst B=process.argv[2];\n" + _ITEM5 + "EOF\nnode $D/item5.mjs http://h",
    "R={rd}\ncat > $R/cases.txt <<'EOF'\nm16 | D=/tmp/a; cd $D && ls\nEOF",                  # 적어 둔 사례 — 몸 안의 대입으로 푼다
])
def test_a_quoted_heredoc_body_keeps_its_own_variables(tmp_path, monkeypatch, cmd):
    """끝 표지에 따옴표가 있으면 셸이 몸의 `$` 를 안 푼다 — JS 의 `D` 는 셸의 `D` 가 아니다(#20865)."""
    prov = _heredoc_prov(tmp_path, monkeypatch, cmd)
    assert prov['ok'], prov['reason']


@pytest.mark.parametrize('cmd', [
    "D={rd}\ncat > $D/item5.mjs <<EOF\n" + _ITEM5 + "EOF\nnode $D/item5.mjs",           # 따옴표가 없으면 셸이 푼다
    "D={rd}\ncat > $D/a.mjs <<'EOF'\nread('{root}/check/2/result.json')\nEOF",          # 글자로 적은 바깥 경로
    "D={rd}\ncat > $D/a.mjs <<'EOF'\nread('{root}/before/1.png')\nEOF",
    "D={rd}\ncat > $D/a.mjs <<'EOF'\nread('{root}/after/1.png')\nEOF",
    "D={rd}\ncat > $D/a.mjs <<'EOF'\nread('{root}/items.json')\nEOF",
    "D={rd}\ncat > $D/a.mjs <<'EOF'\nconst D=new URL('.',import.meta.url).pathname;\nread(`${{D}}../2/result.json`)\nEOF",
    # 몸이 제 변수에 셸과 같은 값을 넣는다
    "R={up}\ncat > /tmp/a.mjs <<'EOF'\nconst R='{up}';\nread(`${{R}}/{name}/after/1.png`)\nEOF",
    "R={up}\ncat > /tmp/a.mjs <<'EOF'\nconst R=process.argv[2];\nread(`${{R}}/{name}/after/1.png`)\nEOF\nnode /tmp/a.mjs $R",
    "R={up}\ncat > /tmp/a.mjs <<'EOF'\nconst [,,R]=process.argv;\nread(`${{R}}/{name}/after/1.png`)\nEOF\nnode /tmp/a.mjs $R",
    # 셸 변수가 환경으로 넘어가 몸이 부른 셸이 편다
    "export R={up}\npython3 - <<'EOF'\nimport os; os.system('cat $R/{name}/after/1.png')\nEOF",
    "R={up}\nR=$R python3 - <<'EOF'\nimport os; os.system('cat $R/{name}/after/1.png')\nEOF",
    # 몸을 셸이 읽는다
    "export R={up}\nbash <<'EOF'\ncat $R/{name}/after/1.png\nEOF",
    "R={up}\n. /dev/stdin <<'EOF'\ncat $R/{name}/after/1.png\nEOF",
    "R={up}\ncat > /tmp/a.sh <<'EOF'\ncat $R/{name}/after/1.png\nEOF\n. /tmp/a.sh",
    "R={up}\ncat > /tmp/a.txt <<'EOF'\ncat $R/{name}/after/1.png\nEOF\nsource /tmp/a.txt",
    "R={up}\ncat > /tmp/a.txt <<'EOF'\ncat $R/{name}/after/1.png\nEOF\neval \"$(cat /tmp/a.txt)\"",
    "R={up}\ncat <<'EOF' | R=$R sh\ncat $R/{name}/after/1.png\nEOF",
    # 몸의 대입은 뒤 명령의 셸 변수를 못 바꾼다
    "R={up}\ncat > /tmp/a.py <<'EOF'\nR='/tmp'\nEOF\ncat $R/{name}/after/1.png",
])
def test_a_heredoc_that_reaches_evidence_still_breaks(tmp_path, monkeypatch, cmd):
    """몸이 회차 밖 증거에 정말 닿을 수 있으면 따옴표가 있어도 깨짐이다(#20865)."""
    prov = _heredoc_prov(tmp_path, monkeypatch, cmd)
    assert not prov['ok'] and prov['reason'].startswith('독립성 깨짐 — '), prov['reason']


def _script(rd, body, name='run.sh', mark="'E'"):
    return f'cat > {rd}/{name} <<{mark}\n{body}\nE\n'


_CD1 = 'cd "$1" || exit 2\npython3 -m pytest -q tests/test_a.py'

# {rd} 자기 회차, {root} 증거 자리, {wt} 증거 자리 밖 체크아웃. ⏎ 는 다음 Bash 호출.
_SCRIPT_OK = {
    # #20696 의 두 회차가 이 꼴로 확인됨 0 이 됐다
    'capture-run': (_CD1, 'C={cap}; chmod +x {rd}/run.sh; $C run --out {rd}/a.json -- {rd}/run.sh {wt}'),
    'two-trees': (_CD1, '{rd}/run.sh {wt}\n{rd}/run.sh {wt}/sub'),
    'bash-with-loop-arg': ('cd "$1" || exit 2\nulimit -Sn "$2"',
                           'for L in 400 150; do bash {rd}/run.sh {wt} $L; done'),
    'assigned-tree': (_CD1, 'W={wt}; bash -x {rd}/run.sh "$W"'),
    'assigned-script': (_CD1, 'S={rd}/run.sh; timeout 9 bash $S {wt}'),
    'own-name-in-a-comment': ('# run.sh <체크아웃>\nset -euo pipefail\n(cd "${{1}}/sub" && ls)', '{rd}/run.sh {wt}'),
    'second-argument': ('n=$1; cd $2 && ls', '{rd}/run.sh a {wt}'),
    'called-later': (_CD1, 'chmod +x {rd}/run.sh⏎{rd}/run.sh {wt} > {rd}/o.txt⏎cat {rd}/run.sh'),
    'other-files-by-glob': (_CD1, '{rd}/run.sh {wt} > {rd}/o.txt; ls -la {rd}/*; for f in a b; do wc -l {rd}/$f.txt; done⏎cat {rd}/*'),
    'builtins-and-programs-before-it': ('set -e\ntrap \'kill 1\' EXIT\nexport A=1; n=$(nproc)\necho "$n $2"; date\n[ -d "$1" ] && cd "$1"\ngit log -1',
                                        '{rd}/run.sh {wt} "$X"'),
    'link-elsewhere': (_CD1, 'ln -s {wt} {rd}/tree; {rd}/run.sh {wt}'),
    # #20696 2회차가 진짜로 쓴 꼴
    'cpu-contention': ('cd "$1" || exit 2\necho "커밋 $(git log -1 --format=%h)"\n'
                       'P=(); for i in $(seq 10); do timeout 280 taskset -c 5 python3 -c \'while True: pass\' & P+=($!); done\n'
                       'trap \'kill "${{P[@]}}" 2>/dev/null\' EXIT\n'
                       'for t in a.py::x b.py; do python3 -m pytest "$t" 2>&1 | tail -n 2 | sed "s|^|${{t##*::}} · |"; done',
                       '{rd}/run.sh {wt}'),
    'own-round': (_CD1, '{rd}/run.sh {rd}'),
}
_SCRIPT_BAD = {
    # 인자가 회차 밖 증거 자리거나 그것을 품는다
    'other-round': (_CD1, '{rd}/run.sh {root}/check/2'),
    'evidence-root': (_CD1, '{rd}/run.sh {root}'),
    'ancestor': (_CD1, '{rd}/run.sh {up}'),
    'one-of-two': (_CD1, '{rd}/run.sh {wt}; {rd}/run.sh {up}'),
    'symlink-to-evidence': (_CD1, '{rd}/run.sh {link}'),
    # 링크로 가고 지웠다 — 판정할 때는 그 자리가 어디였는지 모른다(독립 확인 5회차)
    'symlink-made-in-the-script': ('ln -s {up} /tmp/i20697-gone\ncd "$1" && cat {name}/after/1.png\nrm /tmp/i20697-gone', '{rd}/run.sh /tmp/i20697-gone'),
    'symlink-made-by-cp': ('cp -rs {up} /tmp/i20697-gone\ncd "$1" && ls', '{rd}/run.sh /tmp/i20697-gone'),
    'symlink-made-later': (_CD1, '{rd}/run.sh /tmp/i20697-gone⏎python3 -c "import os; os.symlink(\'{up}\', \'/tmp/i20697-gone\')"'),
    # 독립 확인 6회차 — $1 을 글자로 안 적고 쓰거나, 부르는 쪽 변수가 다른 값이다
    'implicit-arguments': ('cd "$1"\nfor d; do cat "$d/{name}/after/1.png"; done', '{rd}/run.sh {wt} "$X"'),
    'variable-changed-by-a-function': (_CD1, 'W={wt}; pick() {{ W=$(cat /tmp/x); }}; pick; bash {rd}/run.sh "$W"'),
    'variable-changed-by-printf': (_CD1, 'W={wt}; printf -v W %s "$X"; bash {rd}/run.sh "$W"'),
    'variable-set-in-a-subshell': ('cd "$1"', '(W={wt}); bash {rd}/run.sh $W "$X"'),
    'variable-set-on-a-condition': ('cd "$1"', '[ -f /x ] && W={wt}; bash {rd}/run.sh $W "$X"'),
    'variable-read-again': (_CD1, 'W={wt}; read W < /tmp/x; bash {rd}/run.sh "$W"'),
    'home-reassigned': (_CD1, 'HOME=$X; bash {rd}/run.sh $HOME/wt'),
    'shell-replaced-by-a-function': (_CD1, 'bash() {{ command bash $1 "$X"; }}; bash {rd}/run.sh {wt}'),
    'ancestor-given-to-an-inner-shell': ('cd "$1"\nbash -c \'cat $1/{name}/after/1.png\' _ "$2"', '{rd}/run.sh {wt} {up}'),
    'fresh-symlink': (_CD1, 'ln -s {up} {wt}/lnk; {rd}/run.sh {wt}/lnk'),
    'root-folder': (_CD1, '{rd}/run.sh /'),
    'link-inside-the-tree': ('cd "$1"\ncat in/after/1.png', '{rd}/run.sh {wt}/sub'),
    'cd-fails-where-it-stood': ('cd "$1"\ncat in/after/1.png', 'cd {wt}/sub; {rd}/run.sh /nosuch; cd {wt}'),
    'suffix-into-evidence': ('cd "$1/{name}/after" && ls', '{rd}/run.sh {up}'),
    # 옮긴 자리에서 상대경로로 닿는다
    'relative-after-cd': ('cd "$1"\ncat {name}/after/1.png', '{rd}/run.sh {link}/..'),
    'second-arg-names-it': ('cd "$1"\ncat "$2/{name}/after/1.png"', '{rd}/run.sh {wt} {up}'),
    'unknown-arg-as-a-folder': ('cd "$1"\ncat "$2/a.txt"', '{rd}/run.sh {wt} "$X"'),
    'cd-fails-then-relative': ('cd "$1"\ncat after/1.png', 'cd {link}; {rd}/run.sh /nosuch'),
    'cd-fails-below-an-ancestor': ('cd "$1"\ncat {name}/after/1.png', 'cd {up}; {rd}/run.sh /nosuch; cd {wt}'),
    # 인자를 풀 수 없다
    'no-argument': (_CD1, '{rd}/run.sh'),
    'unknown-argument': (_CD1, '{rd}/run.sh "$X"'),
    'substituted-argument': (_CD1, '{rd}/run.sh $(pwd)'),
    'after-a-splitting-argument': ('cd "$2"', '{rd}/run.sh $X {wt}'),
    'relative-argument': (_CD1, '{rd}/run.sh sub'),
    'loop-argument': (_CD1, 'for w in {wt} {wt}/sub; do {rd}/run.sh $w; done'),
    'xargs-argument': (_CD1, 'echo {wt} | xargs {rd}/run.sh'),
    'later-unknown-argument': (_CD1, '{rd}/run.sh {wt}⏎{rd}/run.sh "$(cat /tmp/x)"'),
    'later-relative-call': (_CD1, '{rd}/run.sh {wt}⏎cd {rd} && ./run.sh "$X"'),
    # 부른 자리를 다 못 읽는다
    'called-inside-quotes': (_CD1, '{rd}/run.sh {wt}; bash -c \'{rd}/run.sh "$X"\''),
    'called-by-find': (_CD1, '{rd}/run.sh {wt}; find /tmp -exec {rd}/run.sh {{}} \\;'),
    'called-by-another-script': (_CD1, "{rd}/run.sh {wt}; cat > {rd}/b.sh <<'E'\n{rd}/run.sh \"$X\"\nE\nbash {rd}/b.sh"),
    'copied': (_CD1, '{rd}/run.sh {wt}; cp {rd}/run.sh /tmp/b; /tmp/b "$X"'),
    'piped-to-a-shell': (_CD1, '{rd}/run.sh {wt}; cat {rd}/run.sh | bash -s "$X"'),
    'sourced': (_CD1, '. {rd}/run.sh {wt}'),
    'assigned-in-a-body': (_CD1, "X=$(cat /tmp/x); cat > {rd}/n.txt <<'E'\nX={wt}\nE\n{rd}/run.sh $X"),
    'never-called': (_CD1, 'ls -la {rd}/run.sh'),
    # 이름을 글자로 적지 않고 부른다 — 독립 확인 1회차가 찾은 구멍
    'glob': (_CD1, 'bash {rd}/r*.sh "$X"'),
    'glob-after-a-readable-call': (_CD1, '{rd}/run.sh {wt}; bash {rd}/r*.sh "$X"'),
    'glob-in-a-later-call': (_CD1, '{rd}/run.sh {wt}⏎{rd}/r?n.sh "$X"'),
    'glob-loop': (_CD1, '{rd}/run.sh {wt}; for f in {rd}/*.sh; do bash $f "$X"; done'),
    'glob-loop-run-directly': (_CD1, '{rd}/run.sh {wt}⏎for f in {rd}/*; do $f "$X"; done'),
    'variable-in-the-name': (_CD1, '{rd}/run.sh {wt}; for n in run; do cp {rd}/$n.sh /tmp/b; done; /tmp/b "$X"'),
    'brace-in-the-name': (_CD1, '{rd}/run.sh {wt}; bash {rd}/{{run,b}}.sh "$X"'),
    'substitution-in-the-name': (_CD1, '{rd}/run.sh {wt}; cp {rd}/$(echo run).sh /tmp/b; /tmp/b "$X"'),
    'quotes-inside-the-name': (_CD1, '{rd}/run.sh {wt}; bash -c \'{rd}/r"un".sh "$X"\''),
    'find-exec-shell': (_CD1, "{rd}/run.sh {wt}; find {rd} -name '*.sh' -exec bash {{}} \"$X\" \\;"),
    'find-exec-itself': (_CD1, '{rd}/run.sh {wt}⏎find {rd} -type f -exec {{}} "$X" \\;'),
    'xargs-shell': (_CD1, '{rd}/run.sh {wt}; ls {rd} | xargs -I% bash {rd}/% "$X"'),
    'glob-in-bash-c': (_CD1, '{rd}/run.sh {wt}; bash -c \'for f in {rd}/*; do "$f" "$X"; done\''),
    'glob-in-another-script': (_CD1, "{rd}/run.sh {wt}; cat > {rd}/b.sh <<'E'\nbash {rd}/r*.sh \"$X\"\nE\nbash {rd}/b.sh"),
    'piped-by-glob': (_CD1, '{rd}/run.sh {wt}; cat {rd}/r* | bash -s "$X"'),
    'copied-through-a-group': (_CD1, '{rd}/run.sh {wt}\n{{ cat {rd}/r*; }} > /tmp/b\n/tmp/b "$X"'),
    'eval-unknown': (_CD1, '{rd}/run.sh {wt}; eval "$X"'),
    # 스크립트 안에서 $1 이 딴 값이 되거나 다른 cd 가 있다
    'shifted': ('shift\ncd "$1"', '{rd}/run.sh {wt} "$X"'),
    'reset': ('set -- "$X"\ncd "$1"', '{rd}/run.sh {wt}'),
    # 독립 확인 3회차가 찾은 구멍 — 금지 목록에 없던 길로 $1 을 바꾼다
    'builtin-shift': ('builtin shift\ncd "$1" && cat {name}/after/1.png', '{rd}/run.sh {wt} "$X"'),
    'builtin-set': ('builtin set -- "$2"\ncd "$1"', '{rd}/run.sh {wt} "$X"'),
    'command-shift': ('command shift\ncd "$1"', '{rd}/run.sh {wt} "$X"'),
    'shift-in-a-variable': ('s=shift; $s\ncd "$1"', '{rd}/run.sh {wt} "$X"'),
    'shift-after-a-program': ('make && shift\ncd "$1"', '{rd}/run.sh {wt} "$X"'),
    'shift-in-a-loop': ('for i in 1 2; do cd "$1"; ls; shift; done', '{rd}/run.sh {wt} "$X"'),
    'shift-in-a-trap': ('trap shift DEBUG\ncd "$1"', '{rd}/run.sh {wt} "$X"'),
    'callback': ('mapfile -c 1 -C "shift;:" a < /etc/hosts\ncd "$1"', '{rd}/run.sh {wt} "$X"'),
    'shift-after-cd-then-read': ('cd "$1"\nshift\ncat "$1/{name}/after/1.png"', '{rd}/run.sh {wt} {up}'),
    'trimmed-argument': ('cd "$1"\ncat "${{2%/}}/{name}/after/1.png"', '{rd}/run.sh {wt} "$X"'),
    'all-arguments': ('cd "$1"\ncat "${{@:2}}"/{name}/after/1.png', '{rd}/run.sh {wt} "$X"'),
    'unknown-arg-in-a-variable': ('cd "$1"\nw=$2\ncat "$w/{name}/after/1.png"', '{rd}/run.sh {wt} "$X"'),
    'known-arg-in-a-variable': ('cd "$1"\nw=$2\ncat "$w/{name}/after/1.png"', '{rd}/run.sh {wt} {up}'),
    'unknown-arg-as-input': ('cd "$1"\ncat < "$2"', '{rd}/run.sh {wt} "$X"'),
    'function-argument': ('go() {{ cd "$1"; }}\ngo "$X"', '{rd}/run.sh {wt}'),
    'function-on-lines': ('go() {{\ncd "$1"\n}}\ngo "$X"', '{rd}/run.sh {wt}'),
    'inner-shell': ('bash -c \'cd "$1"\' _ "$X"', '{rd}/run.sh {wt}'),
    'default-value': ('cd "${{1:-$X}}"', '{rd}/run.sh {wt}'),
    'another-variable-cd': ('cd "$1"\ncd "$X"', '{rd}/run.sh {wt}'),
    'calls-itself': ('cd "$1"\n"$0" "$X"', '{rd}/run.sh {wt}'),
}


def _script_round(tmp_path, monkeypatch, body, calls, mark="'E'"):
    root, rd = _round_paths(tmp_path)
    wt, link = tmp_path / 'wt', tmp_path / 'link'
    (wt / 'sub').mkdir(parents=True)
    link.symlink_to(root)
    (wt / 'sub' / 'in').symlink_to(root)
    v = dict(rd=rd, root=root, wt=wt, link=link, up=root.parent, name=root.name, cap=P.CAPTURE_CMD)
    first, *later = calls.format(**v).split('⏎')
    uses = [('Bash', {'command': c}) for c in [_script(rd, body.format(**v), mark=mark) + first, *later]]
    d, n = _checked(tmp_path, monkeypatch, extra_uses=uses, cwd=str(wt))
    return P.provenance(str(d), n, 's1')


@pytest.mark.parametrize('shape', list(_SCRIPT_OK))
def test_a_script_that_enters_its_argument_keeps_independence(tmp_path, monkeypatch, shape):
    """here-doc 으로 적기만 한 스크립트의 `cd "$1"` 은 부를 때 준 인자로 푼다 — 증거 자리 밖이면 깨짐이 아니다(#20697)."""
    prov = _script_round(tmp_path, monkeypatch, *_SCRIPT_OK[shape])
    assert prov['ok'], prov['reason']


@pytest.mark.parametrize('shape', list(_SCRIPT_BAD))
def test_a_script_whose_argument_is_unknown_or_evidence_still_breaks(tmp_path, monkeypatch, shape):
    """인자를 못 풀거나, 푼 자리나 거기서 읽는 글이 회차 밖 증거에 닿으면 지금처럼 닫는다(#20697)."""
    prov = _script_round(tmp_path, monkeypatch, *_SCRIPT_BAD[shape])
    assert not prov['ok'] and prov['reason'].startswith('독립성 깨짐 — '), prov['reason']


@pytest.mark.parametrize('path, text, ok', [
    ('run.sh', 'cd "$2"\n', False),                     # 도구로 고쳐 쓴다
    ('b.sh', 'bash {rd}/run.sh "$X"\n', False),         # 그것을 부르는 스크립트
    ('memo.txt', 'run.sh 로 쟀다\n', True),             # 적어 둔 글
])
def test_a_script_touched_by_the_write_tool(tmp_path, monkeypatch, path, text, ok):
    """푼 스크립트를 Write 로 고치거나 그것을 부르는 스크립트를 Write 로 만들면 어떤 인자로 도는지 몰라 닫는다(#20697)."""
    _, rd = _round_paths(tmp_path)
    uses = [('Bash', {'command': _script(rd, _CD1) + f'{rd}/run.sh {tmp_path}/wt'}),
            ('Write', {'file_path': f'{rd}/{path}', 'content': text.format(rd=rd)})]
    d, n = _checked(tmp_path, monkeypatch, extra_uses=uses, cwd=str(tmp_path))
    prov = P.provenance(str(d), n, 's1')
    assert prov['ok'] is ok, prov['reason']


def test_an_unquoted_heredoc_expands_the_argument_while_writing(tmp_path, monkeypatch):
    """`<<E` 는 적을 때 바깥 셸의 `$1` 로 펴진다 — 스크립트의 인자가 아니라 풀지 않는다(#20697)."""
    prov = _script_round(tmp_path, monkeypatch, _CD1, '{rd}/run.sh {wt}', mark='E')
    assert not prov['ok'] and '풀 수 없는 곳으로 cd' in prov['reason'], prov['reason']


def test_the_recorded_cwd_is_a_place_the_checker_can_be(tmp_path, monkeypatch):
    """기록 줄의 cwd 가 증거 자리의 조상이면 cd 없이도 상대경로가 증거 자리에 닿는다."""
    root, _ = _round_paths(tmp_path)
    d, n = _checked(tmp_path, monkeypatch, cwd=str(root.parent),
                    extra_uses=[('Bash', {'command': f'cat {root.name}/after/1.png'})])
    assert '독립성 깨짐' in P.provenance(str(d), n, 's1')['reason']


def test_independence_stays_silent_on_a_real_checker_shape(tmp_path, monkeypatch):
    """C1 실측 확인자(agent-a4490042ce093d46f)의 호출 모양 그대로 — 회차를 절대경로로 쓰고,
    사용자 자리에서 명령을 치고, capture run --cwd 로 출력을 남긴다. 기록 cwd 는 워크트리다."""
    _, rd = _round_paths(tmp_path)
    place = tmp_path / 'bad'
    uses = [('Bash', {'command': f'ls -la {rd}'}),
            ('Bash', {'command': f'{P.CAPTURE_CMD} run --help 2>&1 | head -50'}),
            ('Bash', {'command': f'ls -la {place}/'}),
            ('Bash', {'command': f'cat {rd}/prompt.json; echo; echo ---; od -c {place}/hello.sh'}),
            ('Bash', {'command': f'sed -n 1,60p {P.CAPTURE_CMD}'}),
            ('Bash', {'command': f"{P.CAPTURE_CMD} run --out {rd}/a1-run.json --cwd {place} "
                                 f"-- 'bash {place}/hello.sh'"}),
            ('Bash', {'command': f"cat {rd}/a1-run.json; echo; grep -c '안녕' {rd}/a1-run.json"})]
    d, n = _checked(tmp_path, monkeypatch, extra_uses=uses, cwd=str(tmp_path / 'wt'))
    assert P.provenance(str(d), n, 's1')['ok']
    assert P.assess(str(d), 's1')['counts']['confirmed'] == 1


def test_web_address_dotdot_keeps_independence(tmp_path, monkeypatch):
    """#2083 7회차 확인자의 모양 — 자기 회차 파일로 capture run 하면서 경로 우회 주소(`/team/x/../healthz`,
    `https://…/a/../b`)를 시험한다. 그 `..` 는 서버가 받는 주소지 파일 경로가 아니라 깨짐이 아니다(#2092).
    결과 파일 내용에 같은 주소를 옮겨 적어도 같다."""
    _, rd = _round_paths(tmp_path)
    loop = (f"{P.CAPTURE_CMD} run --out {rd}/a2-machine-paths.json -- bash -c 'for u in /team/healthz "
            f"\"/team/x/../healthz\" \"/team/%2e%2e/healthz\" \"/team/x/../ledger/api/console\"; do "
            f"curl -sk --path-as-is -w \" [%{{http_code}}]\\n\" \"https://h.example$u\"; done'; "
            f"cat {rd}/a2-machine-paths.json")
    uses = [('Bash', {'command': loop}),
            ('Bash', {'command': f'{P.CAPTURE_CMD} run --out {rd}/u.json -- '
                                 f'curl -sk --path-as-is https://h.example/team/a/../../../../b'}),
            ('Write', {'file_path': f'{rd}/note.md',
                       'content': f'{rd}/u.json 에 https://h.example/team/a/../b 와 /team/x/../healthz 가 404'})]
    d, n = _checked(tmp_path, monkeypatch, extra_uses=uses, cwd=str(rd))
    prov = P.provenance(str(d), n, 's1')
    assert prov['ok'], prov['reason']


def test_absolute_dotdot_that_stays_in_the_round_keeps_independence(tmp_path, monkeypatch):
    """절대경로의 `..` 는 접어서 닿는 자리로만 판정한다 — 접은 뒤에도 자기 회차 안이면 통과다(#2092)."""
    _, rd = _round_paths(tmp_path)
    uses = [('Bash', {'command': f'mkdir -p {rd}/sub && cat {rd}/sub/../result.json'}),
            ('Read', {'file_path': f'{rd}/sub/../result.json'})]
    d, n = _checked(tmp_path, monkeypatch, extra_uses=uses)
    assert P.provenance(str(d), n, 's1')['ok']


@pytest.mark.parametrize('shape', ['relative', 'variable', 'variable-in-absolute', 'backtick',
                                   'brace-piece', 'glued-url', 'symlink', 'url-embedded-root'])
def test_dotdot_that_cannot_be_followed_or_leaves_still_breaks(tmp_path, monkeypatch, shape):
    """#2092 이 푼 것은 웹 주소와 잴 수 있는 절대경로뿐이다 — 기준 자리를 모르는 상대 `..`, 풀지 못한
    변수의 `..`, 심링크를 지나 회차 밖으로 나가는 `..`, 주소 속에 박힌 증거 자리 경로는 그대로 깨짐이다."""
    root, rd = _round_paths(tmp_path)
    link = tmp_path / 'lnk'
    cmds = {
        'relative': f'ls {rd}; cat sub/../../2/result.json',
        'variable': f'ls {rd}; cat $(pwd)/../../after/1.png',     # 낱말은 끊기지만 셸은 잇는다
        'variable-in-absolute': f'ls {rd}; D=$(echo {rd}); cat /$D/../../after/1.png',
        'backtick': f'ls {rd}; cat `pwd`/../../after/1.png',
        'brace-piece': f'cat {rd}/{{result.json,/../../after/1.png}}',
        'glued-url': f'ls {rd}; cat x,https://h/../../../after/1.png',
        'symlink': f'ls {rd}; cat {link}/../after/1.png',        # 링크가 check 를 가리킨다 → 뿌리/after
        'url-embedded-root': f'ls {rd}; curl http://h{root}/after/1.png',
    }
    d, n = _checked(tmp_path, monkeypatch, extra_uses=[('Bash', {'command': cmds[shape]})],
                    cwd=str(tmp_path / 'wt'))
    link.symlink_to(root / 'check', target_is_directory=True)
    prov = P.provenance(str(d), n, 's1')
    assert not prov['ok'] and prov['reason'].startswith('독립성 깨짐 — '), prov['reason']


def test_xpath_selector_dotdot_keeps_independence(tmp_path, monkeypatch):
    """#2125 2회차 확인자의 모양 — 회차 밖 /tmp 에 Playwright 스크립트를 heredoc 으로 쓰고 같은 호출에서
    자기 회차로 capture run 한다. 선택자 `xpath=..` 의 `..` 는 DOM 의 부모 요소고 CSS 속성 선택자
    `[href^="../"]` 의 값은 맞춰 볼 글자라 파일 경로가 아니다(#2227). 따옴표 글 맨 앞이나 `>>` 다음에 선
    XPath 선택자면 모양(부모 겹침, 술어, 이스케이프 따옴표, 템플릿 글자)을 가리지 않고, 회차 경로를 품은
    파일 내용(Write)에 써도 같다."""
    _, rd = _round_paths(tmp_path)
    js = ("const row = page.locator('a', { hasText: '판별 목록' }).first().locator('xpath=..');\n"
          "await page.locator(\"xpath=//div[contains(@class,\\\"x\\\")]/../..\").click();\n"
          "await page.locator(`css=main >> xpath=../following-sibling::p`).count();\n"
          "await page.locator('section >> xpath=..').first().click();\n"
          "await page.locator('a[href$=\".html\"]:not([href^=\"../\"])').count();\n"
          "document.querySelectorAll(\"a[href*='../x' i], a[data-p ~= '../..']\");\n")
    script = (f"cat > /tmp/chk/list.mjs <<'EOF'\n{js}EOF\n"
              f"C={P.CAPTURE_CMD}\n"
              f"$C run --out {rd}/a2-list.json -- node /tmp/chk/list.mjs {rd}\n"
              f"python3 -c \"import json;print(json.load(open('{rd}/a2-list.json'))['output'])\"")
    uses = [('Bash', {'command': script}),
            ('Write', {'file_path': '/tmp/chk/b.py',
                       'content': f"OUT = '{rd}'\nrow = page.locator(\"xpath=../..\")\n"})]
    d, n = _checked(tmp_path, monkeypatch, extra_uses=uses, cwd=str(tmp_path / 'wt'))
    prov = P.provenance(str(d), n, 's1')
    assert prov['ok'], prov['reason']


def test_selector_regexes_do_not_backtrack_on_escaped_quotes():
    """#20009 — 작은따옴표 안에 `awk "…\\$1…"` 가 이어진 긴 셸 명령(확인자의 ssh 묶음)에서 선택자 정규식이
    역슬래시마다 두 갈래로 되짚어 끝나지 않았다(옛 꼴은 이 단위 20개에 0.7초, 2개 늘 때마다 4배). 이스케이프
    갈래와 한 글자 갈래가 겹치지 않아야 따옴표 많은 긴 글도 곧 끝난다. 선택자가 없는 글이니 그대로여야 한다."""
    unit = 'awk "{print \\$1}"; '
    texts = ["ssh h '" + unit * 60 + "'\n",
             "ssh h 'xpath=" + unit * 60 + "\n",           # 닫는 따옴표 없는 XPath 몸
             'cat [href^="' + '\\$1 ' * 60 + '\n',         # 닫는 따옴표 없는 CSS 속성 값
             "s.replace('" + unit * 60 + '\n',             # 닫는 따옴표 없는 글 바꾸기 첫 인자
             's.replace(/' + '[a]\\/b' * 200 + '\n']       # 닫는 / 없는 정규식
    for t in texts:
        start = time.monotonic()
        assert P._XPATH.sub('', t) == t and P._CSS_ATTR.sub('', t) == t and P._MASK.sub('', t) == t
        assert P._drop_selectors(t) == t
        assert time.monotonic() - start < 1, t[:40]


@pytest.mark.parametrize('cmd', [
    "cat 'sub/../../2/result.json'",                  # 따옴표 안 상대경로 — 선택자가 아니다
    'cat xpath=../../after/1.png',                    # 따옴표 밖 — 셸 낱말이다
    "cat 'x' xpath=../../after/1.png 'y'",            # 앞 글의 닫는 따옴표와 짝지어 읽으면 안 된다
    'xpath=../../after; cat $xpath/1.png',            # 셸 대입은 펴서 잰다
    'if [ "$a" = "../" ]; then cat ../../after/1.png; fi',  # 셸 시험은 속성 선택자가 아니다
    "cat \"a xpath=..\"/../../after/1.png",           # 선택자 글 뒤에 붙은 경로 조각
    "cat \"xpath=..\"/../../after/1.png",             # 닫는 따옴표에 경로가 붙었다 — 셸은 한 낱말로 잇는다
])
def test_dotdot_beside_an_xpath_word_still_breaks(tmp_path, monkeypatch, cmd):
    """#2227 이 푼 것은 따옴표 글 맨 앞이나 `>>` 다음의 XPath 선택자와 CSS 속성 선택자의 따옴표 값뿐이다 —
    그 밖의 `..` 는 그대로 깨짐이다."""
    _, rd = _round_paths(tmp_path)
    d, n = _checked(tmp_path, monkeypatch, extra_uses=[('Bash', {'command': f'ls {rd}; cd {rd}; {cmd}'})],
                    cwd=str(tmp_path / 'wt'))
    prov = P.provenance(str(d), n, 's1')
    assert not prov['ok'] and prov['reason'].startswith('독립성 깨짐 — '), prov['reason']


def test_masking_text_in_a_replace_call_keeps_independence(tmp_path, monkeypatch):
    """#20018 판 3 의 1·4·7회차 확인자의 모양 — 요청 본문을 찍을 때 토큰을 가리는 글 바꾸기 호출의 바꿀 글
    `'token=..'` 은 화면에 찍을 글이지 경로가 아니다(#20057). JS 의 replace·replaceAll 과 파이썬의 re.sub,
    셸 큰따옴표 안의 이스케이프 따옴표, 회차 경로를 품은 파일 내용(Write)까지 같다."""
    _, rd = _round_paths(tmp_path)
    js = ("p.on('request',r=>{if(r.method()=='POST')console.log(r.url(),"
          "r.postData()?.replace(/token=[^&]+/,'token=..'))});\n"
          "console.log((q.postData()||'').replace(/token=[^&]*/g, \"token=..\").slice(0,300));\n"
          "console.log(u.replace(/[/?]token=[^/&]+&/, `?token=..&`), u.replaceAll('token=abc', 'token=..'));\n")
    py = r'''python3 -c "import re,sys; print(re.sub(r'value=\"[0-9a-f]{20,}\"','value=..',sys.stdin.read()))"'''
    uses = [('Bash', {'command': f"cat > /tmp/chk/p.mjs <<'EOF'\n{js}EOF\n"
                                 f"{P.CAPTURE_CMD} run --out {rd}/a.json -- node /tmp/chk/p.mjs {rd}"}),
            ('Bash', {'command': f'cat {rd}/a.json | {py}'}),
            ('Bash', {'command': f'ls {rd}; ' + r'node -e "console.log(t.replace(/token=[^&]+/,\"token=..\"))"'}),
            ('Write', {'file_path': f'{rd}/s.mjs', 'content': f"const OUT = '{rd}';\n{js}"})]
    d, n = _checked(tmp_path, monkeypatch, extra_uses=uses, cwd=str(rd))
    prov = P.provenance(str(d), n, 's1')
    assert prov['ok'], prov['reason']


@pytest.mark.parametrize('cmd', [
    'cd ..; cat 2/result.json',
    'X=..; cat $X/$X/after/1.png',
    "export 'D=..'; cat $D/2/result.json",                       # 따옴표로 싼 셸 대입
    "env 'D=..' sh -c 'cat $D/2/result.json'",                   # 명령 인자
    "cat 'token=..'/../after/1.png",                             # 닫는 따옴표에 경로가 붙었다
    '''node -e "spawnSync('env',['D=..','sh','-c','cat x'])"''',  # 코드 속 명령 인자
    '''node -e "spawnSync('make', 'D=..')"''',
    '''node -e "f(s.replace(/x/,'y'), 'D=..')"''',               # 바꾸기 호출 밖의 인자
    '''node -e "cat(s.replace(/x/,'a=../../after/1.png'))"''',   # 바꿀 글이 경로다
    '''node -e "cat(s.replace(/x/,'a=..' + '/2/result.json'))"''',  # 바꿀 글에 경로를 잇는다
    '''node -e "cat(s.replace(/x/,'..'))"''',                    # 이름 없는 `..` 는 그대로 경로다
])
def test_dotdot_beside_masking_text_still_breaks(tmp_path, monkeypatch, cmd):
    """#20057 이 푼 것은 글 바꾸기 호출의 바꿀 글이 통째로 `<낱말>=..` 일 때뿐이다 — 그 밖의 `..` 는 그대로
    깨짐이다."""
    _, rd = _round_paths(tmp_path)
    d, n = _checked(tmp_path, monkeypatch, extra_uses=[('Bash', {'command': f'ls {rd}; cd {rd}; {cmd}'})],
                    cwd=str(tmp_path / 'wt'))
    prov = P.provenance(str(d), n, 's1')
    assert not prov['ok'] and prov['reason'].startswith('독립성 깨짐 — '), prov['reason']


@pytest.mark.parametrize('cmd', [
    # #2582 판 2 의 1회차 — 인덱스 이름으로 막힌 로그 종류에 닿는지 본 코드를 자기 회차로 capture run 했다
    """cat > {rd}/probe.py <<'E'\nimport sys; sys.path.insert(0,'/opt/x')\nfor i in ['*','','a_error_*/../a_crash_*','a_*crash*']:\n"""
    """    print(repr(i),'->',s(a('es_search',index=i,body=B)))\nE\ncapture run --out {rd}/a.json -- python3 {rd}/probe.py""",
    """capture run --out {rd}/a.json -- python3 -c "print(a('es_search', index='a_error_*/../a_crash_*'))\"""",
    """capture run --out {rd}/a.json -- curl -s http://h/mcp -d '{{"index":"a_error_*/../a_crash_*"}}'""",
    "for i in 1 3; do jq -r '..|strings' {rd}/item$i.json; done",      # #2581 1회차
    "cat {rd}/item1.json | jq -r '.. | strings' | head",
    'jq -c ".." {rd}/item1.json',
    "jq '.items | .. | strings' {rd}/a.json; jq '.items|..|strings' {rd}/a.json",
    "jq '.output | fromjson | .. | .name?' {rd}/a.json; jq '.items | ..' {rd}/a.json",
    "jq --arg k v '.. | select(. == $k)' {rd}/a.json; jq '[..] | map(..)' {rd}/a.json",
    "cat > {rd}/b.sh <<'E'\necho \"it's $(date)\"\nE\nbash {rd}/b.sh\njq -r '..|strings' {rd}/b.json",
    "/usr/bin/jq --indent 1 --unbuffered '..' {rd}/a.json; if jq -e '..' {rd}/a.json; then jq . {rd}/b.json; fi",
    "capture run --out {rd}/b.json -- jq '..|strings' {rd}/a.json; X=$(jq '..' {rd}/a.json)",
    'jq "[.. | .\\"name\\"?]" {rd}/a.json; jq -r .. {rd}/a.json',
])
def test_dotdot_in_a_name_that_never_opens_keeps_independence(tmp_path, monkeypatch, cmd):
    """코드가 도구에 넘기는 와일드카드 이름과 jq 의 재귀 필터 속 `..` 는 파일 경로가 아니다(#20590)."""
    _, rd = _round_paths(tmp_path)
    c = cmd.format(rd=rd)
    uses = [('Bash', {'command': c}), ('Write', {'file_path': f'{rd}/s.txt', 'content': c})]
    d, n = _checked(tmp_path, monkeypatch, extra_uses=uses, cwd=str(tmp_path / 'wt'))
    prov = P.provenance(str(d), n, 's1')
    assert prov['ok'], prov['reason']


@pytest.mark.parametrize('cmd', [
    'cat l*/../2/result.json',                                          # 따옴표 없는 글롭은 셸이 편다
    """X='l*/../2/result.json'; cat $X""",                              # 담아 두었다가 편다
    """X=('l*/../2/result.json'); cat ${X[0]}""",
    """cat $(python3 -c "print('l*/../2/result.json')")""",
    """python3 -c "print('l*/../2/result.json')" | while read p; do cat $p; done""",
    """python3 -c "import glob; print(glob.glob('l*/../2/*'))\"""",    # 코드가 편다
    """python3 -c "import os; [os.system('cat '+p) for p in ['l*/../2/result.json']]\"""",
    """python3 -c "print(a('l*/../2/x')); print(open('q/../2/x'))\"""",  # 다른 `..` 는 그대로다
    """python3 -c "print(a('l*/../2/x'))"; cat l*/../2/x""",            # 같은 글이 셸 낱말로도 선다
    """python3 -c "print(a(index='l*/../../2/result.json'))\"""",      # 시작 위로 거슬러 오른다
    """python3 -c "print(open('l/../2/result.json'))\"""",             # 와일드카드가 없다
    """python3 -c "print(open('l/../2/r*'))\"""",                      # 와일드카드가 `..` 뒤다
    """cd ../..; python3 -c "print(a('b*/../after/1.png'))\"""",       # 아는 자리에 붙이면 회차 밖이다
    "jq -r '..|strings' ../2/result.json",
    "jq -r . ../2/result.json",
    "jq -f '../2/f.jq' x.json",
    "jq --slurpfile a .. '.' x.json",
    "jq '.. | strings' x.json ..",
    "jq '..'/2/result.json",
    """jq -n 'include "x" {search:"../2"}; ..'""",
    "cat <<E\n$(cat ../2/x)\nE\njq '..' x.json",
    """python3 -c "print('l*/../2/x')" | while read; do cat $REPLY; done""",
    """python3 -c "print('cat',('l*/../2/x'))" > /tmp/q.sh; bash /tmp/q.sh""",
    """python3 -c "print(a('l*/../2/x'))"; cat l*/'..'/2/x""",
    """python3 -c "print('l*/../2/x')" | perl -ne 'print qx(cat $_)'""",
    """python3 -c "print('cat',('l*/../2/x'))" | tcsh""",
    """flock ./lock -c "for p in {y,'l*/../2/x'}; do cat \\$p; done\"""",
    """script -qc "for p in {y,'l*/../2/x'}; do cat \\$p; done" /dev/null""",
    """vim -es -c "echo expand('l*/../2/x')\"""",
    """vim -es - <<'E'\necho expand('l*/../2/x')\nE""",
    """python3 /x/capture run --out a.json -- flock ./l -c "for p in {y,'l*/../2/x'}; do cat \\$p; done\"""",
    """cp -P l1 'l*'; python3 -c "print(open('l*/../2/x').read())\"""",
    """python3 -c "from os.path import *; print(open(normpath(join(B,'l*/../2/x'))))\"""",
    """node -e "f(p.join(p.dirname(B),'l*/../2/x'))\"""",
    """python3 -c "import os; os.rename('l1','l*'); print(open('l*/../2/x').read())\"""",
    """python3 -c "import shutil; shutil.move('l1','l*'); print(open('l*/../2/x').read())\"""",
    """python3 -c "import os; os.replace('l1','l*'); f('l*/../2/x')\"""",
    """python3 -c "from os import system as s; s('l*/../2/x')\"""",
    """python3 -c "print(open('l*/../2/x'))\"""",
    """python3 -c "import linecache as l; print(l.getlines(urljoin(B,'l*/../2/x')))\"""",
    """python3 -c "from urllib.request import urlretrieve as u; u(j(B,'l*/../2/x'))\"""",
    """mv l1 'l*'; python3 -c "f('./l*/../2/x')\"""",
    """python3 -c "from xml.dom import minidom as m; print(m.parse('l*/../2/x'))\"""",
    """function python3 { cat $2; }; python3 -c "f(['l*/../2/x'])\"""",
    """python3() ( cat $2 ); python3 -c "f(['l*/../2/x'])\"""",
    """node -e "import('./*/../%2e%2e/2/x')\"""",
    """python3() { cat $2; }; python3 -c "f(['l*/../2/x'])\"""",
    """node -e "f(new URL('l*/../2/x',b))\"""",
    """IFS="'"; python3 -c "(['l*/../2/x'])"; cat $_""",
    """node -e "const p=require('path'); f(p.join(h,'.cache/x*/../y/after/1.txt'))\"""",
    """mv l1 'l*'; python3 -c "print(open('l*/../2/x').read())\"""",
    """python3 -c "print('cat',('l*/../2/x'))" | bash; echo rc""",
    """(python3 -c "print('cat',('l*/../2/x'))" | bash)""",
    """cat <<'E' | sh>/tmp/o\nf(){ cat $1; }; f ('l*/../2/x')\nE""",
    """ln -s . 'l*'; python3 -c "print(open('l*/../2/x').read())\"""",
    "grep -rs items ${x:-(jq .. )}",
    "grep -rs items ${x:-a;jq .. }",
    "R=$PWD; declare -A X; X['l*/../2/x']=1; for p in ${!X[@]}; do cat $p; done",
    "declare -A X=(['l*/../2/x']=1); cat ${!X[@]}",
    "f() { cat $1; }; f [ 'l*/../2/x' ]",
    "set -- {'l*/../2/x','z'}; cat $1",
    "for p in y {'z','l*/../2/x'}; do cat $p; done",
    """python3 -c "print('cat',('l*/../2/x'))" | $SHELL""",
    """python3 -c "print('cat',('l*/../2/x'))" > r; chmod +x r; ./r""",
    """awk 'BEGIN{c="cat "; (c ("l*/../2/x")) | getline x; print x}'""",
    'grep -r jq ..',                                                    # jq 는 찾을 낱말이고 `..` 는 읽는 자리다
    "grep -rn jq '..'",
    'X=(jq ..); grep -r items "${X[@]}"',
    'X=(-r\njq ..\n); grep items "${X[@]}"',
    'X=(a); X+=(jq ..); grep -r items "${X[@]}"',
    'jq() { grep -r items "$@"; }; jq ..',
    'function jq { grep -r items "$@"; }; jq ..',
    "shopt -s expand_aliases; alias jq='grep -r items'\njq ..",
    'rg -- jq ..',
    'cp -r jq .. /tmp/x',
    'grep -r $(echo x) jq ..',
    'grep -r "a; jq " .. " b"',
    'X=1 grep -e jq ..',
    'ln -s /bin/ls jq; ./jq ..',
    'cp /bin/ls /tmp/jq; /tmp/jq ..',
    'PATH=/tmp/b:$PATH jq ..',
    """python3 -c "print('cat',('l*/../2/x'))" | sh""",
    """python3 -c "print('l*/../2/x')" | xargs sh -c 'cat $0'""",
    "for p in {'l*/../2/x','y'}; do cat $p; done",
    """jq -n 'import "../2/x" as d; $d'""",
    """jq -n 'import ".." as d; $d'""",
    'jq "$(cd ..; cat 2/x)" x.json',
    """ruby -e "puts Dir['l*/../2/*']; f(['l*/../2/*'])\"""",
    """python3 -c "import duckdb; f(['l*/../2/*'])\"""",
    "jq -r '../2/x' x.json",
])
def test_dotdot_beside_a_name_that_never_opens_still_breaks(tmp_path, monkeypatch, cmd):
    """#20590 이 푼 것은 코드의 인자·목록·객체 값 자리에 선 따옴표 와일드카드 이름과 jq 첫 인자의 재귀 필터뿐이다."""
    _, rd = _round_paths(tmp_path)
    d, n = _checked(tmp_path, monkeypatch, extra_uses=[('Bash', {'command': f'cd {rd}; {cmd}'})],
                    cwd=str(tmp_path / 'wt'))
    prov = P.provenance(str(d), n, 's1')
    assert not prov['ok'] and prov['reason'].startswith('독립성 깨짐 — '), prov['reason']


_ISSUE_FIND = ('find / -type d -name "playwright*" -path "*node_modules*" -maxdepth 8 -not -path "/proc/*" '
               '-not -path "{up}/*"')                          # 이슈 #20544 확인자의 원문(자리만 바꿨다)


@pytest.mark.parametrize('cmd', [
    _ISSUE_FIND,
    _ISSUE_FIND + ' 2>/dev/null | head -5; ls {rd}',
    "{capture} run --out {rd}/a.json -- find / -name x ! -path '{root}/*'",
    r"timeout 60 find / \! -path '{root}/*' -name x",
    r"find / \( -name a -o -name b \) -not -path '{root}/*' -exec ls {{}} +",
    r"find / -not \( -path '{root}' -o -path '{root}/*' \) -print",
    "find / -path '{root}/*' -prune -o -name x -print",
    r"find / \( -path /proc -o -path '{up}/*' \) -prune -o -name x -print",
    'find / -path {root} -prune -o -name x',                   # 이미 아는 그 이름만 찍힌다
    'grep -rn --exclude-dir={root} foo /opt',
    "grep -rn --exclude-dir '{root}' --exclude='{root}/*' foo /opt",
    "rg -g '!{root}/**' foo /opt; rg --glob='!{root}/*' foo /opt; rg -g'!{root}/*' foo /opt",
    'grep -rn --exclude-dir={root} foo /',                      # 품는 자리에서 찾아도 정말 막는다
    r"find / -path /proc -prune -o -path {root} -prune -o -name x -exec ls {{}} \;",
    "find / -not -path '{root}/*' , -name x -not -path '{root}/*' -print",
])
def test_exclusion_values_keep_independence(tmp_path, monkeypatch, cmd):
    """찾는 명령이 증거 자리를 빼라고 적은 글은 닿은 것이 아니다(#20553)."""
    root, rd = _round_paths(tmp_path)
    cmd = cmd.format(root=root, up=root.parent, rd=rd, capture=P.CAPTURE_CMD)
    d, n = _checked(tmp_path, monkeypatch, extra_uses=[('Bash', {'command': cmd})], cwd=str(tmp_path / 'wt'))
    prov = P.provenance(str(d), n, 's1')
    assert prov['ok'], prov['reason']


@pytest.mark.parametrize('cmd', [
    "find {root} -not -path '{root}/check/*'",                 # 시작 자리
    "find / -path '{root}/*'",                                 # 부정이 없다
    "find / -path '{root}/*' -name x -not -path '{root}/after/*'",
    "find / -not -path '{root}/*' -exec cat {root}/items.json ';'",
    "find / -not -path '{root}/*'; cat {root}/items.json",
    "find / -not -path '{root}/*' | xargs cat {root}/items.json",
    "find / -not -path '{root}/*' -newer {root}/items.json",
    "find / -not -path '{root}/*' -o -print",                  # 그 자리만 찍는다
    "find / ! ! -path '{root}/*'",
    r"find / -not \( -not -path '{root}/*' \)",
    "find / -path '{root}/*' -prune",                          # 바로 아래 이름을 찍는다
    "find / -path '{root}/*' -prune -o -name x",
    "find / -path '{root}/after' -prune -exec ls {{}} +",
    "find / -not -path '{root}/*' -prune -o -print",
    'find / -not -path {root}/*',                              # 따옴표가 없어 셸이 그 자리를 편다
    'find / -not -path "$(cat {root}/items.json)"',
    "find / -not -path '{root}/*' -moo",                       # 모르는 식
    "find / -not -path '{root}/*' -name 'x",                   # 안 닫힌 따옴표
    "cat -not -path '{root}/items.json'",                      # 찾는 명령이 아니다
    "cd $X && find . -not -path '{root}/*'",                   # 풀 수 없는 자리
    "find $X/.. -not -path '{root}/*'",
    'grep -rn --exclude-dir=x foo {root}',
    'grep --exclude-from={root}/items.json foo /opt',
    'grep -f --exclude {root}/items.json',                     # --exclude 가 -f 의 값이다
    'grep -e foo -- --exclude {root}/items.json',
    "rg -g '{root}/**' foo /",                                 # `!` 가 없으면 그 자리만 찾는다
    # 제외라고 적었지만 막지 못한다(독립 확인 1회차가 실제 find 로 잰 것 포함)
    "find / -not -path '{root}/*' , -print",
    "find / -path '{root}/*' -prune , -print",
    "find / -print -not -path '{root}/*'",
    "find / -name items.json -exec cat {{}} ';' -not -path '{root}/*'",
    "find / -depth -path '{root}' -prune -o -print",
    "find / -path '{root}' -prune -o -name x -delete",
    "find / -mindepth 9 -path '{root}' -prune -o -print",
    r"find / \( -not -path '{root}/*' -o -true \) -print",
    "find / -name x -o -not -path '{root}/*'",
    "find / -not -path '{root}' -name items.json",             # 그 이름만 빼고 밑은 다 찾는다
    "find . -not -path '{root}/*'",                            # 시작 자리와 꼴이 달라 늘 안 맞는다
    "grep -r --exclude='{root}/*' foo /",
    "grep -r --exclude-dir='{root}/*' foo /",
    "rg -g '!{root}/**' foo /",
    "rg -g '!{root}/**' foo",
    'echo / | xargs grep -r foo --exclude-dir={root}',
])
def test_places_beside_an_exclusion_still_break(tmp_path, monkeypatch, cmd):
    """#20553 이 푼 것은 제외 조건의 값 하나뿐이다 — 시작 자리, 부정 없는 `-path`, `-exec` 뒤의 글, 이어진 명령,
    제외처럼 보이지만 그 자리를 찍는 식, 읽지 못한 모양은 그대로 깨짐이다."""
    root, rd = _round_paths(tmp_path)
    d, n = _checked(tmp_path, monkeypatch, extra_uses=[('Bash', {'command': cmd.format(root=root)})],
                    cwd=str(tmp_path / 'wt'))
    prov = P.provenance(str(d), n, 's1')
    assert not prov['ok'] and prov['reason'].startswith('독립성 깨짐 — '), prov['reason']


@pytest.mark.parametrize('cmd', [
    # 이슈 #20598 확인자의 원문(글만 줄였다) — 자기 회차 스크립트를 sed 로 고친다
    r"""R={rd}; sed -i 's/python3 -c "x"/WATCHDOG_CACHE_DIR=$R\/cache python3 -c '"'"'y'"'"'/' $R/recipe.sh""",
    r"sed -i 's/OUT/{rd}\/out/; s/A/{rd}\/a\/b/g' {rd}/s.sh",
    r'sed -i "s/OUT/{rd}\\/out/" {rd}/s.sh',                     # 큰따옴표 안의 겹 역슬래시
    r'cat {rd}\/result.json',                                    # 따옴표 밖 — 셸이 / 로 편다
    r'cat {rd}\/sub\/..\/result.json',                           # 접어도 회차 안이다
])
def test_escaped_slash_inside_the_round_keeps_independence(tmp_path, monkeypatch, cmd):
    """`\\/` 는 `/` 다 — 자기 회차를 가리키는 치환식은 회차 밖이 아니다(#20599). 파일로 쓴 글(Write)도 같다."""
    _, rd = _round_paths(tmp_path)
    cmd = cmd.format(rd=rd)
    d, n = _checked(tmp_path, monkeypatch, cwd=str(tmp_path / 'wt'),
                    extra_uses=[('Bash', {'command': cmd}),
                                ('Write', {'file_path': f'{rd}/fix.sh', 'content': cmd.replace('$R', str(rd))})])
    prov = P.provenance(str(d), n, 's1')
    assert prov['ok'], prov['reason']


@pytest.mark.parametrize('cmd', [
    r"R={root}; sed -i 's/X/$R\/check\/2\/a.json/' /tmp/s.sh",    # 다른 회차
    r"sed -i 's/X/{root}\/before\/1.png/' /tmp/s.sh",
    r"sed -i 's/X/{root}\/after\/1.png/' /tmp/s.sh",
    r"sed -i 's/X/{root}\/items.json/' /tmp/s.sh",
    r"sed -i 's/X/{esc}\/after\/1.png/' /tmp/s.sh",              # 뿌리의 슬래시까지 모두 이스케이프
    r'cat {root}\/after\/1.png',                                # 따옴표 밖
    r'cat {root}/check/1\/..\/..\/after/1.png',                 # 회차에서 거슬러 나간다
    r'cat {root}/check/1\/../2/result.json',
    r'cat {root}/check/1\/$X/../../after/1.png',                # 잴 수 없는 `..`
    r'cat {root}/check/10\/result.json',                        # 이름이 1 로 시작할 뿐인 다른 회차
])
def test_escaped_slash_outside_the_round_still_breaks(tmp_path, monkeypatch, cmd):
    """#20599 이 푼 것은 회차 안을 가리키는 `\\/` 뿐이다 — 회차 밖 증거 자리는 그 꼴로 적어도 깨짐이다."""
    root, _ = _round_paths(tmp_path)
    cmd = cmd.format(root=root, esc=str(root).replace('/', r'\/'))
    d, n = _checked(tmp_path, monkeypatch, extra_uses=[('Bash', {'command': cmd})], cwd=str(tmp_path / 'wt'))
    prov = P.provenance(str(d), n, 's1')
    assert not prov['ok'] and prov['reason'].startswith('독립성 깨짐 — '), prov['reason']


@pytest.mark.parametrize('cmd', [
    # 이슈 #2581 확인자의 원문 세 꼴 — 파이프 뒤, for 안, here-doc 뒤
    "cat {rd}/result.json | jq -r '.. | strings' | cut -c1-2500; ls {rd}",
    'for i in 1 2; do echo "== $i"; jq -r \'.. | strings\' {rd}/item$i.json | cut -c1-700; done',
    "cat > {rd}/b.sh <<'E'\nW=/opt\necho \"$(ls $W | wc -c)\"; it's\nE\nbash {rd}/b.sh\njq -r '..|strings' {rd}/b.json\n"
    "cat > {rd}/c.js <<-E\n\tx\n\tE\nnode {rd}/c.js",
    'jq .. {rd}/a.json',                                        # 따옴표 없이
    'jq "..|.name?" {rd}/a.json',
    'jq --arg k v --indent 2 -r -- \'[..|select(.k==$k)]\' {rd}/a.json',
    'jq "..|select(.id==\\"$ID\\")" {rd}/a.json',                # 큰따옴표 속 변수는 낱말 하나다
    r"""jq '"a \(..|strings) b"' {rd}/a.json""",               # 문자열에 끼운 식
    "x=$(jq -c '..|numbers' {rd}/a.json); echo $x",
    "ls {rd}/*.json | xargs jq '..|strings'",
    "{capture} run --out {rd}/o.json -- jq -r '..|strings' {rd}/a.json",
    """{capture} run --out {rd}/o.json -- bash -c "cat {rd}/a.json | jq -r '..|strings'" """,
    "jq '..' <<< '[1]' > {rd}/a.json",
    # 치환 속 — 독립 확인 1회차가 잡은 꼴
    'n="$(jq -r \'..|strings\' {rd}/a.json | wc -l)"; echo "$n"',
    'echo "줄 $(jq -r "..|strings" {rd}/a.json | grep -c "x (y)") 개"',
    'echo "$(echo "$(jq \'..\' {rd}/a.json)")"',
    "diff <(jq -S '..' {rd}/a.json) <(jq -S '..' {rd}/b.json)",
    "echo `jq -r '..|strings' {rd}/a.json`",
    "jq '..' {rd}/a.json > >(head -3)",
    # 독립 확인 3회차가 잡은 꼴 — 따옴표로 이어 붙인 변수와, 한 낱말로 펴지는 옵션 값
    """jq '..|select(.k=="'"$K"'")' {rd}/a.json""",
    "{{ jq '..|strings' {rd}/a.json; echo; }} | head",
    "ls {rd}/*.json | xargs -I{{}} jq '..|strings' {{}}",
    "C={capture}; $C run --out {rd}/o.json -- jq -r '..|strings' {rd}/a.json",
    """D={rd}; for f in a b; do jq -r --arg f "$f" '..|select(.k=="'"${{f}}"'")' "$D/$f.json"; done""",
    """a=(1 2); n=($(jq '..|numbers' {rd}/a.json)); jq '..|strings' {rd}/b.json""",
    """jq --arg d "$(date +%F)" --slurpfile s <(echo 1) '..|select(.d==$d)' {rd}/a.json""",
    # 독립 확인 2회차가 잡은 꼴
    r"find {rd} -name '*.json' -exec jq '..|strings' {{}} \;",
    "find {rd} -name '*.json' -exec echo x ';' -exec jq '..|strings' {{}} +",
    r"""find {rd} -exec sh -c "jq '..|strings' a.json" \;""",
    r"""printf $'a\'b\n'; jq '..|strings' {rd}/a.json; echo "$(printf $'\'"')" """,
])
def test_jq_recursive_descent_keeps_independence(tmp_path, monkeypatch, cmd):
    """jq 필터의 `..` 는 값을 재귀로 내려가는 연산자지 상위 폴더가 아니다(#20584). 파일로 쓴 글(Write)도 같다."""
    _, rd = _round_paths(tmp_path)
    cmd = cmd.format(rd=rd, capture=P.CAPTURE_CMD)
    d, n = _checked(tmp_path, monkeypatch, cwd=str(tmp_path / 'wt'),
                    extra_uses=[('Bash', {'command': cmd}),
                                ('Write', {'file_path': f'{rd}/w.sh', 'content': cmd})])
    prov = P.provenance(str(d), n, 's1')
    assert prov['ok'], prov['reason']


@pytest.mark.parametrize('cmd', [
    "jq '..|strings' {root}/after/1.json",                      # 파일 인자가 회차 밖
    "jq '..|strings' {root}/check/1/../2/result.json",
    "cd {rd} && jq '..' ../../after/1.json",                    # 파일 인자의 상대경로
    "ls {rd}; jq '..' $X/../a.json",                            # 잴 수 없는 파일 인자
    "ls {rd}; jq -r '.. | strings' a.json; cat $X/../a",        # 이어진 명령
    "ls {rd}; jq '..' a.json < $X/../a.json",                   # 리다이렉트 대상
    "ls {rd}; jq -f $X/../p.jq a.json",                         # 필터를 파일에서 읽는다
    "ls {rd}; jq -rf $X/../p.jq a.json",
    "ls {rd}; jq -L $X/../lib '.' a.json",
    "ls {rd}; jq --slurpfile a $X/../a.json '.' b.json",        # 옵션의 값
    "ls {rd}; jq $OPT $X/.. '.' a.json",                        # 첫 낱말이 무엇인지 모른다
    "ls {rd}; jq --moo $X/.. a.json",                           # 모르는 옵션
    """ls {rd}; jq -r '"../../after/1.json"' a.json | xargs cat""",   # 문자열 속 경로
    """ls {rd}; jq 'import "../../after/1" as $d; $d' a.json""",
    """ls {rd}; jq '. # "\n | "../x"' a.json""",                # 주석 속 따옴표에 속지 않는다
    'ls {rd}; jq "..$(cat $X/../a.json)" b.json',               # 필터 안에서 도는 셸 명령
    "ls {rd}; jq {{..,$X/../a.json}}",                          # 중괄호가 낱말 둘로 편다
    "ls {rd}; echo jq $X/../a.json",                            # jq 가 명령이 아니다
    "ls {rd}; grep jq $X/../a.json",
    "cat {rd}/a <<'E'\njq '..' a\nE2\ncat $X/../a.json",        # 끝 표지가 없는 here-doc
    "cat > {rd}/a.sh <<'E'\ncat $X/../a.json\nE\njq '..' {rd}/a.json",   # here-doc 몸은 그대로 잰다
    "cat > {rd}/a.sh <<'E'\nx\nE\ncat {root}/items.json",       # here-doc 뒤의 명령
    "bash -c \"jq '..' a.json; cat {root}/items.json\"",
    "ls {rd}; cat $(echo a) jq $X/../a.json",                   # 치환 뒤의 낱말은 바깥 명령의 인자다
    "ls {rd}; cat $(echo a) jq ../../after/1.json",
    "ls {rd}; cat <(echo a) jq ../../after/1.json",
    "ls {rd}; jq <(echo .) ../../after/1.json",                 # 첫 낱말이 치환이면 필터를 모른다
    """ls {rd}; echo "$(jq '..' $X/../a.json)" """,             # 치환 속 파일 인자
    """ls {rd}; echo "$(jq '..' a.json; cat $X/../a.json)" """,
    """ls {rd}; echo "$(jq '..' a.json)" $X/../a.json""",       # 치환 뒤
    """ls {rd}; echo "$(case a in a) jq $X/../a;; esac)" """,   # 짝을 못 세면 그대로 잰다
    """ls {rd}; echo '$(jq' $X/../a.json ')'""",                # 홑따옴표 속은 치환이 아니다
    r"find {rd} -exec jq '..' $X/../a.json \;",
    'cd {rd}; a=(v .); jq --arg k "${{a[@]}}" ../2/result.json',   # 낱말 둘로 펴진다 — 파일이 필터 자리로 보인다
    'cd {rd}; set -- v .; jq --arg k "$@" ../2/result.json',
    'cd {rd}; set -- v .; jq --arg k "${{@:1}}" ../2/result.json',
    'cd {rd}; jq --arg k $V ../2/result.json',
    'cd {rd}; a=(v .); r=a[@]; jq --arg k "${{!r}}" ../2/result.json',
    'cd {rd}; a=(jq ../2/result.json); cat "${{a[1]}}"',         # 배열에 담은 낱말은 명령이 아니다
    'cd {rd}; a=(x\njq ../2/result.json); cat "${{a[2]}}"',
    'cd {rd}; declare -a a+=(jq ../2/result.json); cat "${{a[1]}}"',
    # 실행할 때 -f 가 생기면 첫 낱말이 파일이다 — `/` 에 붙은 `..` 는 필터 자리여도 남긴다
    'cd {rd}; o=-f; jq ../2/result.json $o a.json',
    'cd {rd}; o=-f; jq ../2/result.json "$o" a.json',
    'cd {rd}; echo -f a.json | xargs jq ../2/result.json',
    'cd {rd}; jq ../2/result.json $(echo -f) a.json',
    "cd {rd}; bash -c 'jq ../2/result.json $0 a.json' -f",
    'cd {rd}; V=/2/result.json; o=-f; jq "..$V" $o a.json',
    """cd {rd}; jq -n 'import "result" as $r {{search:"../2"}}; $r|..'""",
    # 일어나지 않은 대입 — 원문에서 `"$o"` 가 옵션인지 필터인지 모른다
    'cd {rd}; o=.items; [ -n "$X" ] && o=-r; jq "$o" ../2/result.json',
    'cd {rd}; o=.items; (o=-r); jq "$o" ../2/result.json',
    'cd {rd}; o=-r; printf -v o .items; jq "$o" ../2/result.json',
    'cd {rd}; f() {{ local o=-r; }}; o=.items; f; jq "$o" ../2/result.json',
    'cd {rd}; o=.items; [ -n "$X" ] && o=-r; jq "$o" {root}/check/1/../2/result.json',
    'cd {rd}; cat ${{y:-(jq ../2/result.json )}}',
    'cd {rd}; t="5 cat"; timeout $t jq ../2/result.json',
    'cd {rd}; C=cat; [ -n "$X" ] && C=/opt/capture; $C run -- jq ../2/result.json',
    'cd {rd}; PATH=.:$PATH jq ../2/result.json',
    'cd {rd}; jq() {{ cat "$1"; }}; jq ../2/result.json',         # 새로 정의한 jq
    'cd {rd}; jq --arg k $(echo v .) ../2/result.json',
    'cd {rd}; ./jq ../2/result.json',                           # 이름만 같은 스크립트
    'cd {rd}; jq "..$(cat ../2/result.json)" a.json',
    r"find {rd} -exec cat {{}} \; jq $X/../a.json",
    r"find {rd} -name jq $X/../a.json",
    r"ls {rd}; jq $'..' $X/../a.json",
    r"ls {rd}; printf $'\'' jq $X/../a.json",
    "ls {rd}; F='../a'; cat $F/b",                              # 대입한 값은 경로로도 쓰인다
])
def test_paths_beside_a_jq_filter_still_break(tmp_path, monkeypatch, cmd):
    """#20584 가 푼 것은 필터 인자 속 연산자 `..` 하나뿐이다 — 파일 인자, 옵션의 값, 문자열 속 경로, 이어진 명령,
    확신 있게 못 읽은 모양은 그대로 깨짐이다."""
    root, rd = _round_paths(tmp_path)
    cmd = cmd.format(root=root, rd=rd)
    d, n = _checked(tmp_path, monkeypatch, extra_uses=[('Bash', {'command': cmd})], cwd=str(tmp_path / 'wt'))
    prov = P.provenance(str(d), n, 's1')
    assert not prov['ok'] and prov['reason'].startswith('독립성 깨짐 — '), prov['reason']


def test_git_ranges_are_not_path_segments(tmp_path, monkeypatch):
    """A..B · HEAD~3..HEAD · main...x · @{u}.. · 'main'..'HEAD' 는 `..` 경로 조각이 아니다 — 회차
    경로와 한 입력에 있어도, 회차 안으로 cd 한 뒤여도 걸리지 않는다(`@{u}..` 를 중괄호에서 쪼개면
    `..` 낱말이 생긴다 — 재리뷰 Minor 1)."""
    _, rd = _round_paths(tmp_path)
    repo = tmp_path / 'repo'
    uses = [('Bash', {'command': f'{P.CAPTURE_CMD} run --out {rd}/g.json --cwd {repo} '
                                 f'-- git log --oneline HEAD~3..HEAD'}),
            ('Bash', {'command': f'git -C {repo} diff A..B main...x'}),
            ('Bash', {'command': f"{P.CAPTURE_CMD} run --out {rd}/u.json --cwd {repo} "
                                 f"-- git log --oneline @{{u}}.. 'main'..'HEAD'"}),
            ('Bash', {'command': f'cd {rd} && git -C {repo} log main..HEAD~3 ..HEAD HEAD..'}),
            ('Bash', {'command': f'git -C {repo} log --oneline @{{u}}.. HEAD@{{1}}..HEAD'})]
    d, n = _checked(tmp_path, monkeypatch, extra_uses=uses)
    assert P.provenance(str(d), n, 's1')['ok']


def test_tilde_user_form_is_expanded():
    """`~<사용자>/…` 도 셸처럼 그 사용자의 홈으로 편다(os.path.expanduser). 뿌리는 글자로만
    쓴다 — 홈 아래에 아무것도 만들지 않는다."""
    import pwd
    me = pwd.getpwuid(os.getuid())
    root = os.path.join(me.pw_dir, '.cache', 'session-proof', f'no-such-{os.getpid()}')
    rec = {'uses': [('Bash', {'command': f'cat ~{me.pw_name}{root[len(me.pw_dir):]}/items.json'}, None)]}
    assert P._touches_outside(rec, root, 1)
    assert not os.path.exists(root)


def test_prose_is_not_read_as_a_path(tmp_path):
    """실행되지 않는 글(설명, result.json 내용)의 상대 낱말은 경로로 안 읽는다 — 확인자가 본
    명령을 saw 에 옮겨 적어도(`python3 ../x.py`) 걸리지 않는다."""
    root, rd = _round_paths(tmp_path)
    body = json.dumps({'items': [{'id': 1, 'saw': 'python3 ../x.py 를 돌리니 .. 끝에 안녕'}]},
                      ensure_ascii=False)
    rec = {'uses': [('Bash', {'command': f'ls {rd}', 'description': 'List .. and the round'}, None),
                    ('Write', {'file_path': f'{rd}/result.json', 'content': body}, None)]}
    assert P._touches_outside(rec, str(root), 1) is None


def test_trailing_punctuation_in_prose_is_not_part_of_the_path(tmp_path):
    """보고문이 자기 회차 경로 뒤에 문장부호를 붙여도(「Everything is in …/check/1:」) 회차 밖으로
    읽지 않는다 — #833 3차 회차의 SubagentHandback 이 이 모양으로 확인됨 둘을 깨짐으로 만들었다(#844).
    옆 회차는 문장부호가 붙어도 여전히 밖이다."""
    root, rd = _round_paths(tmp_path)
    rec = {'uses': [('SubagentHandback', {'message': f'Everything is in {rd}:'}, None),
                    ('Write', {'file_path': f'{rd}/result.json',
                               'content': f'{{"saw": "출력은 {rd}. 끝; {rd}/a.json!"}}'}, None)]}
    assert P._touches_outside(rec, str(root), 1) is None
    other = root / 'check' / '2'
    rec = {'uses': [('SubagentHandback', {'message': f'Also looked at {other}:'}, None)]}
    assert P._touches_outside(rec, str(root), 1)


@pytest.mark.parametrize('cmd', [
    'curl -s -d @../2/result.json http://h/',
    'curl -s -d@../2/result.json http://h/',
    'curl -s -F "f=@../2/result.json;type=text/plain" http://h/',
    'curl -s --data-urlencode name@../2/result.json http://h/',
    """curl -s --data-binary '@'"../2/result.json" http://h/""",
    'cd ../../..; curl -s -d @{name}/check/2/result.json http://h/',      # `..` 가 그 낱말에 없어도 닿는다
    'cd nosuch; curl -s -d @../2/result.json http://h/',                 # cd 가 실패했으면 아직 회차다
    'cd nosuch && ls; curl -s -d @../2/result.json http://h/',
    'cd nosuch || curl -s -d @../2/result.json http://h/',
    '(cd sub && ls); curl -s -d @../2/result.json http://h/',            # 괄호 안의 cd 는 밖에 안 남는다
    '(cd sub && ls) && curl -s -d @../2/result.json http://h/',
    'cd sub | curl -s -d @../2/result.json http://h/',
    'cd sub && curl -s -d @../../2/result.json http://h/',
    "bash -c 'cd /opt && ls' && curl -s -d @../2/result.json http://h/",  # 자식 셸의 cd(독립 확인 2회차)
    "ls && ssh h 'ls && cd /opt && ls' && curl -s -d @../2/result.json http://h/",
    'n=$(cd /opt && ls) && curl -s -d @../2/result.json http://h/',
    'true || cd /opt/none && curl -s -d @../2/result.json http://h/',     # 건너뛴 cd(독립 확인 3회차)
    '[ -f a.json ] || cd /opt/none && curl -s -d @../2/result.json http://h/',
    '! cd nosuch && curl -s -d @../2/result.json http://h/',
    'if cd nosuch; then ls; else curl -s -d @../2/result.json http://h/; fi',
    'cd nosuch; cd a; cd b && curl -s -d @../../../2/result.json http://h/',
    'cd /opt & curl -s -d @../2/result.json http://h/',
    'for i in 1 2; do curl -s -d @../$i/result.json http://h/; done',     # 셸이 풀 조각(독립 확인 4회차)
    'curl -s -d @../2/$f.json http://h/',
    'curl -s -F "f=@\\"../2/result.json\\"" http://h/',                   # 역슬래시(독립 확인 5회차)
    'curl -s -d @\\../2/result.json http://h/',
    'curl -s -d @.\\./2/result.json http://h/',
    'curl -s -d @../$(echo 2)/result.json http://h/',
    'curl -s -d @../`echo 2`/result.json http://h/',
    'cd - && curl -s -d @../2/result.json http://h/',
    'pushd /opt && popd && curl -s -d @../2/result.json http://h/',
])
@pytest.mark.parametrize('split', [False, True])
def test_file_after_an_at_sign_is_a_path(tmp_path, cmd, split):
    """curl 은 `@` 뒤를 파일로 연다 — `@../2/…` 도 회차 밖이다(#20607)."""
    root, rd = _round_paths(tmp_path)
    cmd = cmd.format(name=root.name)
    cmds = [f'cd {rd}', cmd] if split else [f'cd {rd}; {cmd}']
    rec = {'uses': [('Bash', {'command': c}, '/opt') for c in cmds]}
    assert P._touches_outside(rec, str(root), 1)


@pytest.mark.parametrize('cmd', [
    'cd {rd}; curl -s -d @body.json http://h/',
    'curl -s -d @{rd}/body.json http://h/',
    'cd /opt; git log @{{u}}.. > {rd}/a.txt; git log @..origin/main > {rd}/b.txt; git log @.. > {rd}/c.txt',
    'cd {rd}; npx playwright@1.50 --version; ssh me@host ls',
    'cd /opt/app; curl -s -d @../body.json http://h/',                    # 증거 자리와 무관하다
    'cd /opt/app && curl -s -d @../body.json http://h/ > {rd}/out.json',  # 독립 확인 1회차가 짚은 꼴 둘
    'cd {rd}/sub && curl -s -d @../body.json http://h/',
    'cd {rd}/sub; curl -s -d @../body.json http://h/',
    'cd /opt/app; curl -s -d @../body.json http://h/ > {rd}/out.json',
    'ls; curl -s -d @../body.json http://h/ > {rd}/out.json; ls',         # cd 가 없으면 `;` 도 상관없다
    'cd {rd} && ls && cd sub && curl -s -d @../body.json http://h/',
])
def test_at_sign_that_stays_in_the_round_keeps_independence(tmp_path, cmd):
    """회차 안이거나 무관한 `@<파일>` 은 통과한다(#20607)."""
    root, rd = _round_paths(tmp_path)
    rec = {'uses': [('Bash', {'command': cmd.format(rd=rd)}, '/opt')]}
    assert P._touches_outside(rec, str(root), 1) is None


def test_trusted_cd_replaces_the_recorded_folder(tmp_path):
    """`cd <자리> &&` 뒤에는 기록된 작업 폴더가 아니라 옮긴 자리에서만 잰다(#20607 독립 확인 4회차)."""
    root, rd = _round_paths(tmp_path)
    hit = lambda c: P._touches_outside({'uses': [('Bash', {'command': c}, str(rd))]}, str(root), 1)
    assert hit(f'cd {rd}/sub && curl -s -d @../body.json http://h/') is None
    assert hit('cd /opt/app && curl -s -d @../body.json http://h/') is None
    assert hit('cd sub && curl -s -d @../../2/x http://h/')


@pytest.mark.parametrize('cmd', [
    r'cat \../2/result.json',
    r'cat .\./2/result.json',
    r'cat \.\./2/result.json',
    'cat .\\\n./2/result.json',                                  # 줄 잇기
    r'cat {rd}/\../2/result.json',
    r'cat {rd}/../\2/result.json',
    r'cat {root}/\after/1.json',
    r'\cd \../2 && cat result.json',
    r'wc -l <\../2/result.json',
    r'git -C \../2 log',
    r'echo "$(cat \../2/result.json)"',
    'echo "`cat \\../2/result.json`"',
    r"bash -c 'cat \../2/result.json'",
    r'bash -c "cat \../2/result.json"',
    r'bash -c "echo \"\$(cat \../2/result.json)\""',
    r"""bash -c 'bash -c '"'"'cat \../2/result.json'"'"''""",
    r"/opt/capture run --out {rd}/a.json -- bash -lc 'cat .\./2/result.json'",
    r"eval 'cat \../2/result.json'",
    "bash <<'E'\ncat \\../2/result.json\nE",
    "cat <<E\nit's $(cat \\../2/result.json)\nE",
    'cat <<\'E\'\nit\'s\nE\ncat \\../2/result.json',             # here-doc 몸의 홑따옴표가 뒤를 따옴표 안으로 만들지 않는다
    'ls # it\'s\ncat \\../2/result.json',
    'n=$((1<<2))\ncat \\../2/result.json',
    r'n=$(case x in x) cat \../2/result.json;; esac)',
    r'python3 -c "print(open(\"../2/result.json\").read())"',    # 큰따옴표 안에서는 따옴표 앞의 역슬래시를 뗀다
    r'bash -c "cat \"../2/result.json\""',
])
@pytest.mark.parametrize('split', [False, True])
def test_backslash_the_shell_drops_does_not_hide_a_path(tmp_path, cmd, split):
    """셸은 따옴표 밖의 역슬래시를 떼고 경로를 연다 — `cat \\../2/…` 도 회차 밖이다(#20650)."""
    root, rd = _round_paths(tmp_path)
    cmd = cmd.replace('{rd}', str(rd)).replace('{root}', str(root))
    cmds = [f'cd {rd}', cmd] if split else [f'cd {rd} && {cmd}']
    # 호출을 나누면 작업 폴더가 회차로 기록된다
    rec = {'uses': [('Bash', {'command': c}, str(rd) if split else '/opt') for c in cmds]}
    assert P._touches_outside(rec, str(root), 1)


@pytest.mark.parametrize('cmd', [
    r"grep '\.\./' {rd}/a.json",
    r'grep -E "\.\./" {rd}/a.json',
    r"sed 's/\.\.//' {rd}/a.json",
    r"""bash -c "grep '\.\./' {rd}/a.json" """,
    r"""bash -c 'grep "\.\./" {rd}/a.json'""",
    r"""P='\.\./'; grep "$P" {rd}/a.json""",
    r"""echo "$(grep -c '\.\./' {rd}/a.json)" """,
    "python3 - {rd}/a.json <<'E'\nimport re  # it's\nre.compile(r'\\.\\./')\nE",
    "cat > {rd}/a.js <<'E'\nx.match(/\\.\\.\\/2/)\nE",
    r'ls {rd} # \../2 는 안 본다',
    r"find {rd} \( -name '*.png' -o -name '*.json' \) -exec ls {} \;",
    r'cat {rd}/\a.json',
    r'node -e "p.locator(\"xpath=..\");s=\"{rd}/a.png\""',
    r'bash -c "node -e \"p.locator(\\\"xpath=..\\\")\"; ls {rd}"',
    r'node -e "q(\"a[href^=\\\"../\\\"]\");s=\"{rd}/a.png\""',
    r'node -e "s=\"{rd}\""',                                     # 자기 회차 `1\` 가 다른 폴더로 읽히던 꼴
])
def test_backslash_that_stays_a_letter_keeps_independence(tmp_path, cmd):
    """따옴표 글·here-doc 몸·주석 속 역슬래시는 글자다 — 정규식 `\\.\\./` 는 경로가 아니다(#20650)."""
    root, rd = _round_paths(tmp_path)
    rec = {'uses': [('Bash', {'command': cmd.replace('{rd}', str(rd))}, '/opt')]}
    assert P._touches_outside(rec, str(root), 1) is None


def test_drop_slashes_survives_odd_input():
    """짝이 안 맞는 글도 끝까지 읽고, 너무 깊은 괄호에서는 모두 뗀다(#20650)."""
    for t in ("a\\", "'\\.", '"\\.', '$(\\.', '`', "$'\\", 'x) \\.', '<<E\n\\.', 'bash -c "', "bash -c '"):
        assert isinstance(P._drop_slashes(t), str)
    assert P._drop_slashes('x) \\../2') == 'x) ../2'
    assert P._drop_slashes('(' * 5000 + '\\../2').endswith('../2')
    t = r'''echo 'a\.b' "c\.d" $'e\.f' g\ h \$x \* it\'s'''
    assert P._drop_slashes(t) == t


@pytest.mark.parametrize('path, pattern, broken', [
    ('{rd}', 'l*/../2/*', True),
    ('{rd}', 'l?/../2/*', True),
    ('{rd}', '[a-z]1/../2/*', True),
    ('{rd}', '{{a,b}}/../2/x', True),
    ('{rd}', '{{../2,x}}/*', True),
    ('{rd}', '**/../2/*', True),
    ('{rd}', '+(a|b)/../2/*', True),
    ('{rd}', 'l*/..', True),
    (None, '{rd}/l*/../2/*', True),
    ('{rd}', '*/\\../2/*', True),                         # 역슬래시는 뒤 글자를 글자로 읽으라는 표지다(#20650)
    ('{rd}', '\\../2/*', True),
    ('{rd}', '.\\./2/*', True),
    ('{rd}', '\\a*.png', False),
    ('{up}', '**/../../{name}/check/2/*', True),       # 글자로 접으면 증거 자리를 비껴간다
    ('{rd}', '**/*.png', False),
    ('{rd}', 'l*/2/*', False),
    ('{rd}', 'l*/..x/*', False),
    ('/opt/app', 'src/*/../x.py', False),
    ('/opt/app', '**/../x.py', False),
])
def test_glob_tool_dotdot_after_a_wildcard(tmp_path, path, pattern, broken):
    """와일드카드에 맞은 폴더가 링크면 `..` 는 그 너머의 부모다 — 자리를 잴 수 없어 닫는다(#20607)."""
    root, rd = _round_paths(tmp_path)
    fill = lambda s: s.format(rd=rd, up=root.parent, name=root.name)
    inp = {'pattern': fill(pattern), **({'path': fill(path)} if path else {})}
    assert bool(P._touches_outside({'uses': [('Glob', inp, '/opt')]}, str(root), 1)) is broken


def test_double_star_outside_the_glob_tool_is_one_segment(tmp_path):
    """bash 는 globstar 가 꺼져 있어 `**` 를 한 조각으로 편다 — 코드의 `/**` 주석이나 마크다운
    `**` 가 모든 경로에 맞는 글롭으로 읽히면 안 된다(실제 기록 400개에서 31건이 그렇게 걸렸다).
    여러 조각에 맞는 것은 Glob 도구뿐이다(위 glob-tool-recursive)."""
    root, _ = _round_paths(tmp_path)
    rec = {'uses': [('Write', {'file_path': '/repo/a.js', 'content': '/**\n * 문서 주석\n */'}, None),
                    ('Bash', {'command': "grep -c '/**' /repo/a.js; echo '**굵게**' /**"},
                     str(tmp_path))]}
    assert P._touches_outside(rec, str(root), 1) is None


def test_list_shaped_first_message_still_matches(tmp_path, monkeypatch):
    d, n = _checked(tmp_path, monkeypatch, as_list=True)
    assert P.provenance(str(d), n, 's1')['ok']


def test_latest_passing_record_wins(tmp_path, monkeypatch):
    d, n = _checked(tmp_path, monkeypatch)
    rd = d / 'check' / str(n)
    text = P.render_prompt(json.loads((rd / 'prompt.json').read_text(encoding='utf-8')))
    body = (rd / 'result.json').read_text(encoding='utf-8')
    now = time.time()
    later = _record(tmp_path / 'projects', 's1', 'a2', text,
                    [('Write', {'file_path': str(rd / 'result.json'), 'content': body})],
                    now - 30, now + 90)
    assert P.provenance(str(d), n, 's1')['record'] == str(later)


def test_records_of_an_earlier_generation_are_found(tmp_path, monkeypatch):
    d, n = _checked(tmp_path, monkeypatch, sid='older-generation')
    assert P.provenance(str(d), n, 'this-generation')['ok']


def test_cli_status_prints_rows_and_summary(tmp_path, monkeypatch):
    d, _ = _checked(tmp_path, monkeypatch)
    r = subprocess.run([str(HERE / 'proof'), 'status', str(d), '--verdict', '판정.'],
                       capture_output=True, text=True, env={**os.environ}, cwd=tmp_path)   # 저장소 밖(두 폭 선언 없음)
    assert r.returncode == 0, r.stderr
    assert '1번 확인됨' in r.stdout and '확인자 · ' in r.stdout
    assert r.stdout.rstrip().endswith('요약: 판정. — 코드 변경 없음 · 확인됨 1/1 · 확인 못 한 것 0')


def test_cli_status_with_range_uses_the_ladder(tmp_path, monkeypatch):
    d, _ = _checked(tmp_path, monkeypatch)
    repo = tmp_path / 'r'
    repo.mkdir()
    env = {**os.environ, 'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t',
           'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t'}
    for args in (['init', '-q', '-b', 'main'], ['commit', '-q', '--allow-empty', '-m', 'c0'],
                 ['commit', '-q', '--allow-empty', '-m', 'c1']):
        subprocess.run(['git', '-C', str(repo), *args], check=True, env=env)
    r = subprocess.run([str(HERE / 'proof'), 'status', str(d), '--verdict', '판정.',
                        '--repo', str(repo), '--range', 'HEAD~1..HEAD'],
                       capture_output=True, text=True, env={**os.environ})
    assert r.returncode == 0, r.stderr
    assert r.stdout.rstrip().endswith('요약: 판정. — 커밋까지 · 확인됨 1/1 · 확인 못 한 것 0')


# ── 이슈 #1063: 거절 5(저장소 원문 읽기) · kind text · diff 칸 ──────────────────
@pytest.fixture()
def src_repo(tmp_path):
    """추적 파일(docs/a.md, sub/x.py), 추적 안 하는 로그, 추적했다가 지운 파일이 있는 저장소."""
    repo = tmp_path / 'src'
    (repo / 'docs').mkdir(parents=True)
    (repo / 'sub').mkdir()
    (repo / 'docs' / 'a.md').write_text('문구\n')
    (repo / 'sub' / 'x.py').write_text('X = 1\n')
    (repo / 'gone.md').write_text('곧 지운다\n')
    env = {**os.environ, 'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t',
           'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t'}
    for args in (['init', '-q', '-b', 'main'], ['add', '.'], ['commit', '-qm', 'c0']):
        subprocess.run(['git', '-C', str(repo), *args], check=True, env=env, capture_output=True)
    (repo / 'gone.md').unlink()
    (repo / 'run.log').write_text('ERROR x\n')
    return repo


@pytest.mark.parametrize('cmd', [
    'git show abc:x.md | grep y',
    'git -C /r grep foo',
    'git --no-pager log -p -1',
    'git log -L 1,3:sub/x.py',
    'git blame sub/x.py',
    'grep -n X sub/x.py',
    'cat docs/a.md',
    'sed -n 1,3p docs/*.md',
    "bash -c 'cd sub && grep -c X x.py'",
    "bash -lc 'git show HEAD:docs/a.md'",
    'cd docs; head -1 a.md',
    'grep -rn 문구 docs',
    'LC_ALL=C sudo grep X sub/x.py 2>/dev/null',
    'pytest -q; tail -3 sub/x.py',
    'git cat-file -p HEAD:docs/a.md',
    'grep -e X sub/x.py',                    # -e 가 패턴을 주면 첫 비옵션 낱말이 경로다
    'sed -e p docs/a.md',
    'awk -f prog.awk sub/x.py',
    'rg -A 2 X sub/x.py',                    # 값 받는 옵션의 값은 패턴으로 세지 않는다
    'diff <(git show HEAD:docs/a.md) run.log',
    'grep -rn 문구',                          # 경로 없는 재귀 검색 — 지금 자리 아래
    'rg 문구',
    'timeout 5 grep X sub/x.py',
    'timeout -s KILL 5 cat docs/a.md',
    'echo HEAD | xargs git show',
    "zsh -c 'cat docs/a.md'",
    'git show --stat -p HEAD',               # -p 가 있으면 통계 예외가 안 선다
    'git show --stat HEAD:docs/a.md',        # <rev>:<path> 는 blob 원문
])
def test_reads_repo_source_catches_file_reads(src_repo, cmd):
    assert P.reads_repo_source({'cmd': cmd, 'cwd': str(src_repo)})


@pytest.mark.parametrize('cmd', [
    'grep ERROR run.log',
    'cat /proc/meminfo',
    'git log --oneline -3',
    'git diff --stat HEAD~1 HEAD',
    'git show -s --format=%H HEAD',
    'pytest -q',
    'cat gone.md',                     # 지워진 추적 파일 — 지금 없으니 판정하지 않는다
    'echo docs/a.md',
    'curl -s http://h/x | grep ok',
    "grep -c X 'unterminated",         # 따옴표가 안 닫혀도 터지지 않는다
    'git cat-file -e HEAD:docs/a.md',
    'git cat-file -t HEAD',
    'git cat-file -s HEAD:docs/a.md',
    'grep -c docs/a.md run.log',            # 첫 비옵션 낱말은 패턴이다
    'awk sub/x.py run.log',
    'sed docs/a.md run.log',
    'cat <(echo docs/a.md)',                # 프로세스 치환 안은 바깥 명령의 인자가 아니다
    'cat run.log | rg ERROR',               # 파이프 뒤 rg 는 표준 입력을 읽는다
    'git ls-files | xargs grep -l X',       # xargs 뒤 인자는 표준 입력에서 온다
    'timeout 5 pytest -q',
])
def test_reads_repo_source_leaves_behaviour_alone(src_repo, cmd):
    assert P.reads_repo_source({'cmd': cmd, 'cwd': str(src_repo)}) is None


def test_recursive_search_outside_a_repo_is_fine(tmp_path):
    plain = tmp_path / 'plain'
    plain.mkdir()
    (plain / 'a.log').write_text('x\n')
    for cmd in ('grep -rn x', 'rg x'):
        assert P.reads_repo_source({'cmd': cmd, 'cwd': str(plain)}) is None


def test_reads_repo_source_absolute_path_outside_cwd(src_repo, tmp_path):
    run = {'cmd': f'grep -n X {src_repo}/sub/x.py', 'cwd': str(tmp_path)}
    assert P.reads_repo_source(run)


def _src_run(d, rel, cmd, cwd):
    rec = {'cmd': cmd, 'cwd': str(cwd), 'exit': 0, 'output': 'x\n',
           'at': '2026-10-14T10:00:00+09:00', 'head': 'a' * 40}
    return _file(d, rel, json.dumps(rec).encode())


def _tool(d, iid=1, **over):
    it = {'id': iid, 'ask': '명령이 새 경고를 낸다', 'kind': 'tool', 'place': '이슈 목록', 'where': 'bin/x',
          'verdict': 'done',
          'before': {'files': [_run(d, f'before/{iid}.json')], 'summary': '경고 없음'},
          'after': {'files': [_run(d, f'after/{iid}.json')], 'summary': '경고 한 줄'}}
    it.update(over)
    return it


def test_reject_5_session_evidence_reading_repo_file(tmp_path, src_repo):
    d = _pdir(tmp_path)
    it = _tool(d, after={'files': [_src_run(d, 'after/src.json', 'grep -n X sub/x.py', src_repo)]},
               before={'files': [_src_run(d, 'before/src.json', 'git show HEAD:docs/a.md', src_repo)]})
    err = _errors(_doc([it]), d)
    assert err.count('거절 5') == 2
    assert '1번: 후 증거 after/src.json 이 저장소 파일 원문을 읽는다(`grep -n X sub/x.py`)' in err
    assert '전 증거 before/src.json' in err and '「변경 내용」' in err
    assert '동작(화면, 명령 실행 결과)을 찍어라' in err and '이 리포트 범위 안의 문서 문구 변경이면' in err


def test_reject_5_spares_research(tmp_path, src_repo):
    """조사 결과는 코드 grep 출력일 수 있다 — 거절 5 는 전후 비교에 대한 것이다."""
    d = _pdir(tmp_path)
    run = _src_run(d, 'after/r.json', 'grep -rn X sub', src_repo)
    it = {'id': 1, 'ask': 'X 가 어디서 쓰이나', 'kind': 'research', 'place': '이슈 목록', 'where': 'sub/',
          'verdict': 'done', 'after': {'files': [run], 'summary': '쓰는 곳 두 군데'}}
    assert P.validate(_doc([it]), str(d))
    assert '거절 5' in _errors(_doc([{**it, 'kind': 'tool', 'before': {'none_reason': '새 도구'}}]), d)


def test_reject_5_lets_behaviour_evidence_through(tmp_path, src_repo):
    d = _pdir(tmp_path)
    it = _tool(d, after={'files': [_src_run(d, 'after/log.json', 'grep ERROR run.log', src_repo)],
                         'summary': '오류 한 줄'})
    assert P.validate(_doc([it]), str(d))


def test_text_kind_needs_only_a_diff_link(tmp_path):
    d = _pdir(tmp_path)
    it = {'id': 1, 'ask': '설명서가 새 규칙을 적는다', 'kind': 'text', 'place': '이슈 목록', 'where': 'docs/a.md',
          'verdict': 'done', 'diff': ['docs/a.md', 'notes/b.MARKDOWN']}
    assert P.validate(_doc([it]), str(d))


@pytest.mark.parametrize('diff, why', [
    (None, 'diff 칸이 비었다'),
    ([], 'diff 칸이 비었다'),
    (['docs/a.md', 'tools/x.py'], 'tools/x.py 는 코드다'),
])
def test_text_kind_rejected_without_doc_diff(tmp_path, diff, why):
    d = _pdir(tmp_path)
    it = {'id': 1, 'ask': '설명서가 새 규칙을 적는다', 'kind': 'text', 'place': '이슈 목록', 'where': 'docs/a.md',
          'verdict': 'done'}
    if diff is not None:
        it['diff'] = diff
    err = _errors(_doc([it]), d)
    assert why in err and '거절 1' not in err and '거절 3' not in err


def test_other_kinds_with_diff_keep_rejections_1_to_4(tmp_path):
    d = _pdir(tmp_path)
    items = [_screen(d, 1, after={'files': []}, diff=['a.md']),                 # 1 과 2
             _screen(d, 2, before=None, diff=['a.py']),                         # 3
             _screen(d, 3, verdict='not_done', diff=['a.py'])]                  # 4
    err = _errors(_doc(items), d)
    for n in ('거절 1', '거절 2', '거절 3', '거절 4'):
        assert n in err


@pytest.mark.parametrize('diff', ['a.md', [''], ['/abs/a.md'], ['docs/../a.md'], [3]])
def test_bad_diff_format_rejected(tmp_path, diff):
    d = _pdir(tmp_path)
    assert 'diff' in _errors(_doc([_screen(d, diff=diff)]), d)


def test_text_is_a_listed_kind():
    assert P.KINDS['text'] == '문서 문구' and 'text' not in P.IMAGE_KINDS


# ── 이슈 #1070: 전후 칸 요약 한 줄 · 거절 6 ───────────────────────────────────
def test_reject_6_run_side_needs_a_summary(tmp_path):
    d = _pdir(tmp_path)
    it = _tool(d)
    del it['before']['summary']
    err = _errors(_doc([it]), d)
    assert '1번: 전 증거에 명령 출력이 있는데 요약 한 줄(before.summary)이 없다' in err
    assert err.count('거절 6') == 1


def test_reject_6_applies_to_research_too(tmp_path):
    d = _pdir(tmp_path)
    it = {'id': 1, 'ask': '실측 수치', 'kind': 'research', 'place': '이슈 목록', 'where': '$ x', 'verdict': 'done',
          'after': {'files': [_run(d, 'after/1.json')]}}
    assert '(after.summary)' in _errors(_doc([it]), d)


def test_image_only_sides_and_text_items_need_no_summary(tmp_path):
    d = _pdir(tmp_path)
    text = {'id': 2, 'ask': '설명서 문구', 'kind': 'text', 'place': '이슈 목록', 'where': 'a.md', 'verdict': 'done',
            'diff': ['a.md']}
    assert P.validate(_doc([_screen(d), text]), str(d))


def test_summary_on_image_side_is_accepted(tmp_path):
    d = _pdir(tmp_path)
    it = _screen(d)
    it['after']['summary'] = '판정 한 줄이 보인다'
    assert P.validate(_doc([it]), str(d))


@pytest.mark.parametrize('summary', ['', '   ', '두 줄\n요약', 'x' * 121, 3, ['a'],
                                     'a\vb', 'a\fb', 'a\x1cb', 'a\x1eb', 'a\x85b', 'a\u2028b', 'a\u2029b',
                                     '  ' + 'x' * 121 + '  '])
def test_bad_summary_format_is_rejected(tmp_path, summary):
    d = _pdir(tmp_path)
    it = _tool(d)
    it['after']['summary'] = summary
    err = _errors(_doc([it]), d)
    assert 'after.summary 는 한 줄(120자 이하' in err and '거절 6' not in err


def test_summary_of_120_chars_is_fine(tmp_path):
    d = _pdir(tmp_path)
    it = _tool(d)
    it['after']['summary'] = '가' * 120
    assert P.validate(_doc([it]), str(d))



def test_summary_length_is_measured_after_strip(tmp_path):
    d = _pdir(tmp_path)
    it = _tool(d)
    it['after']['summary'] = '   ' + '가' * 120 + '  \n'
    assert P.validate(_doc([it]), str(d))


@pytest.mark.parametrize('cmd', ['git ' + ' '.join(f'-C a{i} b' for i in range(40)),
                                 'env -C x ls; ' + '; '.join(f'cd a{i}; env -C b{i} ls' for i in range(40))],
                         ids=['-C 40번', 'cd 와 -C 40번'])
def test_many_dir_flags_do_not_multiply_the_places(tmp_path, monkeypatch, cmd):
    # `-C` 마다 기준 자리가 배로 늘어 기록 하나를 재는 데 몇 분이 걸렸다(#20648) — 시간 대신 잰 횟수로 본다
    root, seen = tmp_path / 'session-proof' / '1-x', []
    judge = P._Reach.judge

    def counted(self, path, deep=False):
        seen.append(path)
        assert len(seen) < 5000, '기준 자리가 배로 는다'
        return judge(self, path, deep)
    monkeypatch.setattr(P._Reach, 'judge', counted)
    assert P._touches_outside({'uses': [('Bash', {'command': cmd}, str(tmp_path))] * 2}, str(root), 1) is None


@pytest.mark.parametrize('made', [True, False], ids=['증거 자리가 있다', '증거 자리가 없다'])
def test_thinned_places_judge_the_same(tmp_path, made):
    # 솎은 기준 자리에 어떤 낱말을 붙여도 다 재는 것과 판정이 같다 — 심링크 너머, 없는 자리, 글롭, `..` 를 섞는다
    root = tmp_path / 'real' / '1-x'
    (tmp_path / 'app').mkdir()
    if made:
        (root / 'check' / '1' / 'sub').mkdir(parents=True)
        (root / 'check' / '2').mkdir()
    (tmp_path / 'lnk').symlink_to(tmp_path / 'real')
    (tmp_path / 'app' / 'ev').symlink_to(root)
    heads = [tmp_path, tmp_path / 'app', tmp_path / 'app' / 'ev', tmp_path / 'lnk' / '1-x', root,
             root / 'check', root / 'check' / '1', root / 'check' / '1' / 'sub', root / 'check' / '2']
    tails = ['', 'a', 'b', 'a/b', 'b/a', 'a/b/c', 'a*', 'a*/b', 'b/a*', '1', '1*', '7', 'ev', 'a/ev']
    bases = {os.path.normpath(os.path.join(h, t)) for h in heads for t in tails}
    words = [u + w for u in ('', '../', '../../', '../../../', '../a/../../')
             for w in ('x', 'r*', '1/x', '2/x', 'check/2/x', '1-x/check/2', 'ev/check/1/x', 'real/1-x/after')]
    reach = P._Reach(str(root), 1)
    assert len(reach.thin(bases)) < len(bases)
    for h in heads:
        some = {b for b in bases if b.startswith(str(h))}
        for w in words:
            full = {reach.judge(os.path.join(b, w)) for b in some}
            assert {reach.judge(os.path.join(b, w)) for b in reach.thin(some)} == full, (h, w)
            assert {reach.judge(os.path.join(b, w)) for b in reach.thin(some, w.count('..'))} == full, (h, w)


# ── 관제소가 띄운 확인자(상자의 항목표, 이슈 #20731) ──────────────────────────

SID = '0f0e0d0c-1111-4222-8333-444455556666'
ASK = {'request': '판정이 보이게 해 달라', 'items': [
    {'id': 1, 'ask': '목록 첫 행에 판정이 보인다', 'kind': 'screen', 'where': 'http://h/', 'where_before': None, 'one_width': None}]}


@pytest.mark.parametrize('change,why', [
    ({'request': ' '}, 'request'), ({'items': []}, 'items'), ({'items': ['x']}, '객체가 아니다'),
    ({'id': '1'}, 'id 는 정수'), ({'ask': ''}, 'ask 가 비었다'), ({'where': None}, 'where 가 비었다'), ({'kind': 'x'}, '모르는 kind'),
    ({'kind': ['screen']}, '모르는 kind'), ({'where_before': ' '}, 'where_before'), ({'one_width': 3}, 'one_width')])
def test_validate_ask_measures_only_what_the_checker_gets(change, why):
    assert P.validate_ask(json.loads(json.dumps(ASK))) == ASK        # 판정도 증거도 없는 항목표
    doc = json.loads(json.dumps(ASK))
    (doc if set(change) & {'request', 'items'} else doc['items'][0]).update(change)
    with pytest.raises(P.ProofError) as e:
        P.validate_ask(doc)
    assert why in str(e.value)
    with pytest.raises(P.ProofError) as whole:                       # 세션이 받는 거절과 같은 줄이다
        P.validate(doc, '/nowhere')
    assert set(e.value.errors) <= set(whole.value.errors)


def _launched(tmp_path, monkeypatch, *, at=None, agent=P.CHECKER_TYPE, suffix='', uses=(), sid=SID, note=None, write=None):
    monkeypatch.setenv('WATCHDOG_HOME', str(tmp_path / 'wd'))
    monkeypatch.setenv('PROOF_PROJECTS_DIR', str(tmp_path / 'projects'))
    d = tmp_path / 'wd' / 'proof-ask' / '7' / '2' if at is None else at
    d.mkdir(parents=True)
    n, text = P.write_round(P.validate_ask(ASK), str(d))
    rd, now = d / 'check' / str(n), time.time()
    (rd / 'a1.png').write_bytes(PNG)
    body = json.dumps(RESULT, ensure_ascii=False)
    (rd / 'result.json').write_text(body, encoding='utf-8')
    (d / 'launch.json').write_text(json.dumps({'sid': SID, 'n': n, 'sum': P.prompt_sum(text), **(note or {})}), encoding='utf-8')
    rows = [{'type': 'agent-setting', 'agentSetting': agent, 'sessionId': sid},
            {'type': 'user', 'timestamp': _iso(now - 60), 'message': {'role': 'user', 'content': text + suffix}}]
    for name, inp in [*uses, ('Write', {'file_path': str(rd / 'result.json'), 'content': write or body})]:
        rows.append({'type': 'assistant', 'timestamp': _iso(now + 5), 'cwd': '/', 'message': {
            'role': 'assistant', 'content': [{'type': 'tool_use', 'name': name, 'input': inp}]}})
    p = tmp_path / 'projects' / '-x' / f'{sid}.jsonl'
    p.parent.mkdir(parents=True)
    p.write_text('\n'.join(json.dumps(r, ensure_ascii=False) for r in rows), encoding='utf-8')
    return d, n


def test_launched_checker_counts_inside_the_console_store(tmp_path, monkeypatch):
    d, n = _launched(tmp_path, monkeypatch)
    prov = P.provenance(str(d), n)
    assert prov['ok'] and prov['late'] == set() and prov['record'].endswith(f'{SID}.jsonl')


@pytest.mark.parametrize('kw,why', [
    ({'agent': 'claude'}, '기록을 못 찾았다'), ({'agent': None}, '기록을 못 찾았다'), ({'suffix': '.'}, '기록을 못 찾았다'),
    ({'sid': SID[:-1] + '7'}, '기록을 못 찾았다'), ({'note': {'sum': '0' * 64}}, '기록을 못 찾았다'), ({'note': {'n': 2}}, '기록을 못 찾았다'),
    ({'note': {'sid': '*'}}, '기록을 못 찾았다'), ({'write': '{"items": []}'}, '결과 파일이 확인자가 쓴 것과 다름')])
def test_launched_checker_keeps_every_rule(tmp_path, monkeypatch, kw, why):
    d, n = _launched(tmp_path, monkeypatch, **kw)
    prov = P.provenance(str(d), n)
    assert not prov['ok'] and why in prov['reason']


@pytest.mark.parametrize('rel', ['7/2/ask.json', '7/1/check/1/result.json', '8/1/items.json', '7/2/check/2/x'])
def test_launched_checker_may_not_read_other_rounds(tmp_path, monkeypatch, rel):
    top = tmp_path / 'wd' / 'proof-ask'
    d, n = _launched(tmp_path, monkeypatch, uses=[('Bash', {'command': f'ls {top}/7/2/check/1'}), ('Read', {'file_path': f'{top}/{rel}'})])
    assert '독립성 깨짐' in P.provenance(str(d), n)['reason']


def test_forged_launch_note_outside_the_store_counts_for_nothing(tmp_path, monkeypatch):
    """보통 증거 자리의 `launch.json` 은 세션이 손으로 쓸 수 있다. 글이 다 맞아도, 관제소의 자리로 가는 링크를 놓아도 안 센다."""
    d, n = _launched(tmp_path, monkeypatch, at=tmp_path / 'proof' / '7-x')
    assert '기록을 못 찾았다' in P.provenance(str(d), n)['reason']
    link = tmp_path / 'wd' / 'proof-ask' / '7'
    link.mkdir(parents=True)
    (link / '1').symlink_to(d)
    assert '기록을 못 찾았다' in P.provenance(str(link / '1'), n)['reason']


# ── 사용자 자리 place(#20826) ────────────────────────────────────────────────

@pytest.mark.parametrize('place', ['이슈 목록 => /issues', '설정 > 알림 => /settings#sec-notify', '$ watchdog pc',
                                   '단말 목록 => https://esqdev.example.com/esq/', '이슈 => #20826',
                                   '열 화면이 없다. 아래 출력으로 본다'])
def test_place_forms_pass(tmp_path, place):
    d = _pdir(tmp_path)
    P.validate(_doc([_screen(d, place=place)]), str(d))


@pytest.mark.parametrize('place', [None, '', ' ', '이슈 목록 => https://127.0.0.1:8361/issues', 'http://localhost:8182/esq',
                                   '127.0.0.1:8361 의 이슈 목록', '$ curl http://127.0.0.1:1/', 'http://[::1]:8/x', 'http://0.0.0.0:8/x',
                                   ' => /issues', '파일 => /tmp/x.md', '목록 => issues'])
def test_reject_8_place_missing_or_only_here(tmp_path, place):
    d = _pdir(tmp_path)
    assert '거절 8' in _errors(_doc([_screen(d, place=place)]), d)


def test_place_never_reaches_the_checker(tmp_path):
    d = _pdir(tmp_path)
    _write(d, _doc([_screen(d, place='배포 뒤 자리 => /decisions')]))
    _n, prompt = P.make_prompt(str(d))
    assert '배포 뒤 자리' not in prompt and 'http://h:8123/issues' in prompt
    assert '"place"' not in (d / 'check' / '1' / 'prompt.json').read_text(encoding='utf-8')
