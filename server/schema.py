"""서버만 쓰는 표(이슈 #2294 판 B 2.4) — 변경 일지·연결 토큰·같은 쓰기 기록·사외 길 허용·미리보기 공유·사내 로그인 코드.

서버 DB 는 콘솔과 같은 `tracker` 스키마이고(`tracker.connect()` 가 만든다), 그 위에 이 여섯을 더한다.
`login_code` 는 사내 주소 일회용 로그인 코드다(이슈 #20219 판 2) — 코드와 state 는 sha256 만, 시각은 에포크 초.
`relay_grant` 는 이 판에서 빈 채로 만들고 판 F 가 쓴다(나중에 표를 더하는 이전을 피한다).
스키마는 칸 더하기만 한다 — 표나 칸을 지우지 않는다."""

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
  last_version TEXT NOT NULL DEFAULT '', revoked_at TEXT NOT NULL DEFAULT '');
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
"""

TABLES = ("team_change", "conn_token", "op_seen", "relay_grant", "relay_share", "login_code")


def ensure(conn):
    """여섯 표를 만든다(있으면 그대로). `executescript` 는 열린 트랜잭션을 먼저 커밋하므로 `tx()` 밖에서 부른다."""
    conn.executescript(SCHEMA)
