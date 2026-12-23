"""서버만 쓰는 표(이슈 #2294 판 B 2.4) — 변경 일지·연결 토큰·같은 쓰기 기록·사외 길 허용·미리보기 공유·사내 로그인 코드·
팀 주기 작업 셋·팀 기본값과 잠금.

서버 DB 는 콘솔과 같은 `tracker` 스키마이고(`tracker.connect()` 가 만든다), 그 위에 이 열을 더한다.
`login_code` 는 사내 주소 일회용 로그인 코드다(이슈 #20219 판 2) — 코드와 state 는 sha256 만, 시각은 에포크 초.
팀 주기 작업(이슈 #20223 판 3, `server/tjobs.py`) — `tjob` 작업(저장소 키·작업 키마다 하나), `tjob_sched` 일정(`last_slot` 은
마지막으로 선점한 슬롯), `tjob_run` 실행 이력. `tjob.last_result` 는 끝난 결과(ok·fail·missed·timeout)만 들고 도는 중은
`running_since`, 그 앞 끝난 결과는 `prev_result` 다. `note` 는 저장소 선언이 단 한 줄(지금 돌리기 확인 글에 실린다). 콘솔의 빈 `batch_*` 표와는 따로다(그 표는 API 에 열지 않는다).
`tjob.disabled_by` 는 꺼짐의 주체 — `register`(저장소 선언에서 빠짐, 다시 선언되면 켜진다)·`admin`(관리자가 끔, 등록이 켜지
않는다)·빈 값(켜짐). `tjob.missed_slot` 은 마지막 놓침 기록의 끊김 첫 차례(콘솔 놓침 알림 키). `conn_token.repo_key` 는 기계
토큰이 묶인 저장소 하나다(사람 토큰은 빈 값).
`usage_day` 는 팀 사용량 합계(이슈 #20436 판 4) — 사람·날짜·모델·주/하위·팀 레포 키(빈 글 = 개인 저장소)·
팀 이슈 번호(0 = 없음)·계정 구별값마다 한 행, `usd` NULL 은 단가 모름. 일지에 싣지 않는다(`server/usage_srv.py`).
팀원 요청(이슈 #20494) 표 셋 — `ask` 는 보낸 요청(이슈와 1:1, 일지에 실린다), `ask_draft` 는 안 나간 글(일지에 안 싣고 쓴 사람만 읽는다),
`ask_file` 은 보여 주는 파일의 줄(본문은 서버 폴더). `conn_token.scope` 는 빈 값이 연결 토큰, `ask` 가 요청 토큰이다.
`console_setting`(이슈 #20575, `server/console_settings.py`)은 관리자가 거는 팀 기본값·잠금 — 키마다 한 행, `mode` 는 `default`(내 값이
없을 때 쓰는 값)·`lock`(내 값을 덮는다). 서버는 칸의 뜻을 모르고 글만 든다(`label`·`shown` 은 콘솔이 화면에 보일 이름·값 글). 일지에 실린다.
`conn_token.cs_seen` 은 그 토큰이 `GET /console-settings` 를 마지막으로(하루에 한 번만 고친다) 부른 때 — 빈 값이면 이 끝점을 모르는 옛 판 관제소다.
설치 코드(이슈 #20572) — `install_code` 는 포털이 만든 30분 일회용 코드다. 코드는 sha256 만 두고(`login_code` 와 같다) 시각은
`tracker._now()` 글이다. `used_at` 은 토큰으로 바꾼 때, `token_id` 는 그때 낸(또는 이은) 연결 토큰, `joined_at` 은 그 토큰의 첫
`GET /changes` 가 성공한 때다. 일지에 싣지 않는다(`server/install_srv.py`).
폰 앱 알림(이슈 #20594) — `app_permit` 은 사람이 폰마다 받은 허가증이다. 허가증은 sha256 만 두고(`conn_token` 과 같다) `addr` 은 폰의
Firebase 등록 주소다. 폰 주소가 죽었다고 Firebase 가 알리면(`gone`) `addr` 을 `!` 로 시작하는 해시(`fcm.dead_mark`, 앞 판은 빈 글)로 바꿔 두고 폰이 새 주소를
보낼 때까지 Firebase 를 부르지 않는다. `day`·`n` 은 오늘 보낸 수다. 일지에 싣지 않는다(`server/appapi.py`).
앱 받는 링크(이슈 #20594 판 5) — `app_link` 는 로그인하지 않는 사람에게 앱 파일을 건네는 7일짜리 링크다. 열쇠는 sha256 만 두고 시각은
`tracker._now()` 글이다. `off_at` 은 끈 때, `n`·`last_at` 은 앱 파일을 처음부터 내려받은 수와 마지막 때다. 일지에 싣지 않는다(`server/applink_srv.py`).
`relay_grant` 는 이 판에서 빈 채로 만들고 판 F 가 쓴다(나중에 표를 더하는 이전을 피한다).
스키마는 칸 더하기만 한다 — 표나 칸을 지우지 않는다."""
import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS team_change (
  seq INTEGER PRIMARY KEY AUTOINCREMENT, tx INTEGER NOT NULL, at TEXT NOT NULL,
  by_user INTEGER, by_login TEXT NOT NULL, via TEXT NOT NULL DEFAULT '',
  entity TEXT NOT NULL, op TEXT NOT NULL, entity_id TEXT NOT NULL, issue_id INTEGER,
  fields TEXT NOT NULL DEFAULT '[]', data TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_tc_issue ON team_change(issue_id);
CREATE INDEX IF NOT EXISTS idx_tc_entity ON team_change(entity, entity_id);
CREATE TABLE IF NOT EXISTS conn_token (
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, label TEXT NOT NULL DEFAULT '',
  token_hash TEXT NOT NULL UNIQUE, created TEXT NOT NULL, last_used TEXT NOT NULL DEFAULT '',
  last_version TEXT NOT NULL DEFAULT '', revoked_at TEXT NOT NULL DEFAULT '', repo_key TEXT NOT NULL DEFAULT '',
  scope TEXT NOT NULL DEFAULT '', cs_seen TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS op_seen (
  user_id INTEGER NOT NULL, op_id TEXT NOT NULL, route TEXT NOT NULL, body_sha TEXT NOT NULL,
  code INTEGER NOT NULL, response TEXT NOT NULL, at TEXT NOT NULL, PRIMARY KEY (user_id, op_id));
CREATE TABLE IF NOT EXISTS relay_grant (
  user_id INTEGER PRIMARY KEY, token_id INTEGER NOT NULL, granted_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS relay_share (
  id INTEGER PRIMARY KEY AUTOINCREMENT, owner_id INTEGER NOT NULL, show_key TEXT NOT NULL,
  path TEXT NOT NULL DEFAULT '', name TEXT NOT NULL DEFAULT '', kind TEXT NOT NULL,
  to_user INTEGER, link TEXT UNIQUE, can_write INTEGER NOT NULL DEFAULT 0,
  expires INTEGER NOT NULL, created INTEGER NOT NULL, last_opened INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS idx_rs_owner ON relay_share(owner_id, show_key);
CREATE TABLE IF NOT EXISTS login_code (
  code_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL, token_id INTEGER NOT NULL, state_hash TEXT NOT NULL,
  created INTEGER NOT NULL, used_at INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS tjob (
  id INTEGER PRIMARY KEY AUTOINCREMENT, repo_key TEXT NOT NULL, job_key TEXT NOT NULL, name TEXT NOT NULL,
  unit TEXT NOT NULL, timeout_s INTEGER NOT NULL, note TEXT NOT NULL DEFAULT '', enabled INTEGER NOT NULL DEFAULT 1,
  last_result TEXT NOT NULL DEFAULT '', last_at TEXT NOT NULL DEFAULT '', prev_result TEXT NOT NULL DEFAULT '',
  running_since TEXT NOT NULL DEFAULT '', run_now_at TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL, disabled_by TEXT NOT NULL DEFAULT '',
  missed_slot TEXT NOT NULL DEFAULT '', UNIQUE(repo_key, job_key));
CREATE TABLE IF NOT EXISTS tjob_sched (
  id INTEGER PRIMARY KEY AUTOINCREMENT, job_id INTEGER NOT NULL, dow TEXT NOT NULL DEFAULT '*',
  at TEXT NOT NULL DEFAULT '', every_min INTEGER NOT NULL DEFAULT 0, enabled INTEGER NOT NULL DEFAULT 1, last_slot TEXT);
CREATE INDEX IF NOT EXISTS idx_tjs_job ON tjob_sched(job_id);
CREATE TABLE IF NOT EXISTS tjob_run (
  id INTEGER PRIMARY KEY AUTOINCREMENT, job_id INTEGER NOT NULL, slot TEXT NOT NULL DEFAULT '', kind TEXT NOT NULL,
  started_at TEXT NOT NULL, ended_at TEXT NOT NULL DEFAULT '', result TEXT NOT NULL, exit_code INTEGER,
  tail TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS idx_tjr_job ON tjob_run(job_id, id);
CREATE TABLE IF NOT EXISTS usage_day (
  user_id INTEGER NOT NULL, date TEXT NOT NULL, model TEXT NOT NULL, sub INTEGER NOT NULL, repo TEXT NOT NULL,
  issue_id INTEGER NOT NULL, acct TEXT NOT NULL, inp INTEGER NOT NULL, cw INTEGER NOT NULL, cr INTEGER NOT NULL,
  out INTEGER NOT NULL, usd REAL, n INTEGER NOT NULL, lost INTEGER NOT NULL, sent_at TEXT NOT NULL,
  PRIMARY KEY (user_id, date, model, sub, repo, issue_id, acct));
CREATE INDEX IF NOT EXISTS idx_ud_date ON usage_day(date);
CREATE TABLE IF NOT EXISTS ask (                       -- 보낸 요청. 이슈와 1:1, 일지에 실려 관제소로 간다
  issue_id INTEGER PRIMARY KEY, from_login TEXT NOT NULL, to_login TEXT NOT NULL,
  state TEXT NOT NULL, due_at TEXT NOT NULL DEFAULT '', back_count INTEGER NOT NULL DEFAULT 0,
  items TEXT NOT NULL,                                 -- [{"seq":1,"kind":"fact|person"}]
  visible TEXT NOT NULL DEFAULT 'all',                 -- all | pair | picked (5.4)
  viewers TEXT NOT NULL DEFAULT '[]',                  -- picked 일 때 고른 로그인
  sent_at TEXT NOT NULL, turned_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS ask_draft (                 -- 안 나간 글. 일지에 안 싣는다, 쓴 사람만 읽는다
  id INTEGER PRIMARY KEY AUTOINCREMENT, owner_id INTEGER NOT NULL,
  kind TEXT NOT NULL,                                  -- request | answer
  issue_id INTEGER,                                    -- answer 일 때 그 요청
  body TEXT NOT NULL, by TEXT NOT NULL DEFAULT '',     -- JSON, 쓴 주체(agent | person)
  rev INTEGER NOT NULL DEFAULT 1, updated TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS ask_file (                  -- 보여 주는 파일(5.5). 본문은 서버 폴더에 둔다
  id INTEGER PRIMARY KEY AUTOINCREMENT, owner_id INTEGER NOT NULL,
  draft_id INTEGER, issue_id INTEGER,                  -- 보내기 전에는 초안, 보낸 뒤에는 요청
  name TEXT NOT NULL, sha256 TEXT NOT NULL, bytes INTEGER NOT NULL,
  days INTEGER NOT NULL DEFAULT 7, expires INTEGER NOT NULL DEFAULT 0);   -- 기한은 보낸 때부터 센다
CREATE TABLE IF NOT EXISTS console_setting (           -- 팀 기본값·잠금(이슈 #20575). 키마다 한 행, 일지에 실린다
  key TEXT PRIMARY KEY, value TEXT NOT NULL, mode TEXT NOT NULL,   -- mode: default | lock
  label TEXT NOT NULL DEFAULT '', shown TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '',
  by TEXT NOT NULL, updated TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS install_code (              -- 포털에서 만든 설치 코드. 평문은 두지 않는다
  code_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL, label TEXT NOT NULL, created TEXT NOT NULL,
  used_at TEXT NOT NULL DEFAULT '', token_id INTEGER, joined_at TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS idx_ic_user ON install_code(user_id);
CREATE INDEX IF NOT EXISTS idx_ic_token ON install_code(token_id);
CREATE TABLE IF NOT EXISTS app_permit (                -- 폰 앱 알림 허가증. 평문은 두지 않는다
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, hash TEXT NOT NULL UNIQUE, addr TEXT NOT NULL,
  label TEXT NOT NULL DEFAULT '', created TEXT NOT NULL, last_at TEXT NOT NULL DEFAULT '', off_at TEXT NOT NULL DEFAULT '',
  day TEXT NOT NULL DEFAULT '', n INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS idx_ap_user ON app_permit(user_id);
CREATE TABLE IF NOT EXISTS app_link (                  -- 앱 받는 링크. 평문은 두지 않는다
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, hash TEXT NOT NULL UNIQUE,
  label TEXT NOT NULL DEFAULT '', created TEXT NOT NULL, expires TEXT NOT NULL, off_at TEXT NOT NULL DEFAULT '',
  last_at TEXT NOT NULL DEFAULT '', n INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS idx_al_user ON app_link(user_id);
"""

# 있던 표에 나중에 더한 칸 — 새 DB 는 위 `CREATE` 가 들고, 옛 DB 는 `ensure` 가 `ALTER TABLE ADD COLUMN` 으로 더한다
# (`tracker._MIGRATE_COLS` 와 같은 꼴, 칸 더하기만).
ADDED_COLS = {
    "conn_token": (("repo_key", "TEXT NOT NULL DEFAULT ''"), ("scope", "TEXT NOT NULL DEFAULT ''"),
                   ("cs_seen", "TEXT NOT NULL DEFAULT ''")),
    "tjob": (("disabled_by", "TEXT NOT NULL DEFAULT ''"), ("missed_slot", "TEXT NOT NULL DEFAULT ''")),
}

TABLES = ("team_change", "conn_token", "op_seen", "relay_grant", "relay_share", "login_code",
          "tjob", "tjob_sched", "tjob_run", "usage_day", "ask", "ask_draft", "ask_file",
          "install_code", "app_permit", "app_link", "console_setting")


def ensure(conn):
    """서버 표(`TABLES`)를 만들고(있으면 그대로) 옛 표에 빠진 칸(`ADDED_COLS`)을 더한다. `executescript` 는 열린 트랜잭션을 먼저
    커밋하므로 `tx()` 밖에서 부른다. 두 접속이 같은 칸을 동시에 더하면 늦은 쪽의 `duplicate column` 은 넘긴다."""
    conn.executescript(SCHEMA)
    for table, cols in ADDED_COLS.items():
        have = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
        for col, ddl in cols:
            if col in have:
                continue
            try:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")
            except sqlite3.OperationalError as e:
                if "duplicate column" not in str(e).lower():
                    raise
        conn.commit()
