import java.io.BufferedReader;
import java.io.BufferedWriter;
import java.io.FileDescriptor;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStreamReader;
import java.io.OutputStreamWriter;
import java.io.PrintStream;
import java.io.StringReader;
import java.io.Writer;
import java.lang.reflect.Method;
import java.lang.reflect.Proxy;
import java.math.BigDecimal;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.sql.Blob;
import java.sql.Clob;
import java.sql.Connection;
import java.sql.DatabaseMetaData;
import java.sql.DriverManager;
import java.sql.JDBCType;
import java.sql.PreparedStatement;
import java.sql.ResultSet;
import java.sql.ResultSetMetaData;
import java.sql.SQLException;
import java.sql.SQLFeatureNotSupportedException;
import java.sql.SQLTransactionRollbackException;
import java.sql.SQLWarning;
import java.sql.Savepoint;
import java.sql.Statement;
import java.sql.Time;
import java.sql.Timestamp;
import java.sql.Types;
import java.time.LocalDate;
import java.time.LocalDateTime;
import java.time.LocalTime;
import java.time.format.DateTimeParseException;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Properties;
import java.util.Set;
import java.util.TreeMap;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.RejectedExecutionException;
import java.util.concurrent.ThreadFactory;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicInteger;

/**
 * DB 작업대 다리(이슈 #20183 설계 4절) — 콘솔 하나에 오래 사는 JVM 하나.
 *
 * stdin 의 요청 한 줄(JSON)마다 stdout 에 응답 한 줄(JSON)을 쓴다. 연결 id 마다 칸 하나(Connection·단일 스레드 큐)를 두어
 * 같은 연결은 들어온 차례로, 다른 연결은 서로 막지 않고 돈다. ping·cancel 은 큐를 거치지 않는다.
 * 연결은 늘 autocommit 을 끄고 열고(규칙 1), 반영 대기가 없으면 읽은 뒤 rollback 해 스냅샷·잠금을 놓는다.
 * 쓰기(판 2): 칸이 반영 대기(`Slot.pending`)를 쥐고 모든 응답의 `tx_pending` 에 싣는다. 쓰기를 거를지는 파이썬 판정 몫이다.
 * `update_row` 는 칸마다 savepoint 로 감싸 1행이 아니면 그 칸만 되돌린다(규칙 6). `commit`·`rollback`·`tx_state` 는 연결을 새로 열지 않는다.
 * stdin EOF 와 JVM 종료 훅 두 길 모두 연결마다 rollback(실패하면 abort) 뒤 닫는다.
 *
 * 비밀번호는 stdin 으로만 온다(argv 금지). stderr 에는 수명 줄과 op 이름·예외 클래스 이름만 쓴다 — 메시지·접속 정보·SQL 은 쓰지 않는다.
 * VERSION 은 dbb_bridge.BRIDGE_VERSION 과 같아야 한다.
 */
public final class DbBridge {
    static final String VERSION = "2";
    /** 응답 한 줄 상한 32MiB 에서 머리·꼬리 몫을 뺀 행 바이트 상한. */
    static final long ROW_BYTES_CAP = 32L * 1024 * 1024 - 65536;
    static final int BYTES_HEAD = 64;
    static final int CLOB_HEAD = 4096;
    /** 데이터 보기의 CLOB 머리 — 셀 고치기가 64KB 까지라서(설계 9.1). 쿼리는 CLOB_HEAD 그대로. */
    static final int DATA_CLOB_HEAD = 65536;
    static final int WARN_MAX = 5;
    /** 쓰기 문장은 됐는데 뒤따른 autocommit 탐침이 던졌다(MySQL 계열, 08xxx 밖) — 성공으로 답하고 반영 대기로 둔다. */
    static final String AUTOCOMMIT_PROBE_FAILED = "쓰기는 실행됐다 — autocommit 확인이 실패해 반영 대기로 둔다";
    static final String[] DRIVERS = {
        "oracle.jdbc.OracleDriver", "org.mariadb.jdbc.Driver", "com.mysql.cj.jdbc.Driver",
        "org.postgresql.Driver", "com.microsoft.sqlserver.jdbc.SQLServerDriver", "com.ibm.db2.jcc.DB2Driver",
    };
    /** 시스템 표·뷰도 — MySQL·MariaDB·PostgreSQL 드라이버는 mysql·information_schema·pg_catalog 를 이 종류로만 낸다. */
    static final String[] TABLE_TYPES = {"TABLE", "VIEW", "SYSTEM TABLE", "SYSTEM VIEW"};
    /** EOF 뒤 이미 받은 요청에 답할 여유 — 넘으면 도는 문장을 끊고 정리한다. */
    static final long EOF_DRAIN_MS = 5000;
    /** 끝낼 때 연결 정리(끊기·rollback·close)를 모두 함께 돌려 기다리는 상한 — 파이썬 STOP_WAIT_SEC 가 이 둘 + 5초를 기다린다. */
    static final long SHUTDOWN_MS = 5000;

    static final Map<String, Slot> SLOTS = new HashMap<>();     // REG 아래서만 만진다
    static final Object REG = new Object();
    static final AtomicBoolean SHUT = new AtomicBoolean();
    /** 네트워크 시한·abort·취소용 — 칸 큐는 그 문장이 쥐고 있어 abort 를 못 돌린다. */
    static final ExecutorService AUX = Executors.newCachedThreadPool(daemon("dbbench-aux"));
    static Out out;

    private DbBridge() {
    }

    // ------------------------------------------------------------ 시작·끝

    public static void main(String[] args) throws IOException {
        if (args.length == 1 && "--version".equals(args[0])) {
            System.out.println(VERSION);
            return;
        }
        if (args.length == 1 && "--selftest".equals(args[0])) {
            selftest();
            System.out.println("selftest ok");
            return;
        }
        out = Out.stdout();
        System.setOut(System.err);          // 드라이버가 stdout 에 무엇을 찍어도 프로토콜 줄과 섞이지 않게
        loadDrivers();
        Runtime.getRuntime().addShutdownHook(new Thread(DbBridge::shutdownAll, "dbbench-shutdown"));
        log("시작 판 " + VERSION + " (java " + System.getProperty("java.version") + ")");
        BufferedReader in = new BufferedReader(new InputStreamReader(System.in, StandardCharsets.UTF_8));
        String line;
        while ((line = in.readLine()) != null) {
            if (!line.isBlank()) {
                dispatch(line);
            }
        }
        log("stdin 이 닫혔다 — 줄 선 요청을 끝내고 연결을 정리한다");
        drain(EOF_DRAIN_MS);
        shutdownAll();
        System.exit(0);
    }

    static void loadDrivers() {
        for (String name : DRIVERS) {
            try {
                Class.forName(name);
            } catch (Throwable t) {
                // 그 엔진의 jar 가 없으면 그 엔진 연결만 「suitable driver 없음」으로 실패한다
            }
        }
    }

    /** 칸 큐를 닫고 이미 받은 요청이 끝나기를 `ms` 까지 기다린다(EOF 길만). */
    static void drain(long ms) {
        List<Slot> slots;
        synchronized (REG) {
            slots = new ArrayList<>(SLOTS.values());
            for (Slot s : slots) {
                s.exec.shutdown();
            }
        }
        long until = System.currentTimeMillis() + ms;
        for (Slot s : slots) {
            try {
                s.exec.awaitTermination(Math.max(0, until - System.currentTimeMillis()), TimeUnit.MILLISECONDS);
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
                return;
            }
        }
    }

    /** EOF 와 종료 훅이 함께 부른다 — 한 번만 돈다. 연결마다 정리를 보조 풀에서 함께 돌리고 SHUTDOWN_MS 까지 기다린다. */
    static void shutdownAll() {
        if (!SHUT.compareAndSet(false, true)) {
            return;
        }
        List<Slot> slots;
        synchronized (REG) {
            slots = new ArrayList<>(SLOTS.values());
        }
        CountDownLatch left = new CountDownLatch(slots.size());
        AtomicInteger n = new AtomicInteger();
        for (Slot s : slots) {
            Runnable job = () -> {
                try {
                    Statement st = s.running;
                    if (st != null) {
                        try {
                            st.cancel();
                        } catch (Throwable t) {
                            // 끊는 중이다
                        }
                    }
                    Connection c = s.conn;
                    if (c != null) {
                        discard(c, 3000);
                        n.incrementAndGet();
                    }
                } finally {
                    left.countDown();
                }
            };
            try {
                AUX.execute(job);
            } catch (RejectedExecutionException e) {
                job.run();
            }
        }
        boolean done;
        try {
            done = left.await(SHUTDOWN_MS, TimeUnit.MILLISECONDS);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            done = false;
        }
        log("연결 " + n.get() + "개를 롤백·정리했다" + (done ? "" : " — " + SHUTDOWN_MS + "ms 안에 끝나지 않은 정리는 두고 끝낸다"));
    }

    /** 버리기 = 짧은 네트워크 시한으로 rollback → 실패하면 abort → close(규칙 8). */
    static void discard(Connection c, int netMs) {
        try {
            c.setNetworkTimeout(AUX, netMs);
        } catch (Throwable t) {
            // 지원하지 않는 드라이버
        }
        try {
            c.rollback();
        } catch (Throwable t) {
            try {
                c.abort(AUX);
            } catch (Throwable t2) {
                // 더 할 일이 없다
            }
        }
        try {
            c.close();
        } catch (Throwable t) {
            // 이미 끊겼다
        }
    }

    // ------------------------------------------------------------ 요청 나누기

    static final class Bad extends Exception {
        private static final long serialVersionUID = 1L;

        Bad(String m) {
            super(m);
        }
    }

    static final class Expired extends Exception {
        private static final long serialVersionUID = 1L;

        Expired() {
            super("기한이 지나 실행하지 않았다");
        }
    }

    /** 엔진에 닿은 뒤 거절한 답 — 오류 칸에 `extra`(`undone`·`count` 등)를 더해 낸다. 반영 대기는 던지기 전에 칸에 적는다. */
    static final class Refused extends Exception {
        private static final long serialVersionUID = 1L;
        final transient Map<String, Object> extra;
        final String sqlState;
        final long vendor;
        final boolean rolledBack;

        Refused(String m, String sqlState, long vendor, boolean rolledBack, Map<String, Object> extra) {
            super(m);
            this.sqlState = sqlState;
            this.vendor = vendor;
            this.rolledBack = rolledBack;
            this.extra = extra;
        }
    }

    /** 연결 id 마다 칸 하나. */
    static final class Slot {
        final String id;
        final ExecutorService exec;
        final Set<Long> queued = ConcurrentHashMap.newKeySet();
        final Set<Long> cancelled = ConcurrentHashMap.newKeySet();
        volatile Connection conn;
        String print;
        volatile long runningId = -1;
        volatile Statement running;
        volatile boolean pending;           // 반영 대기 — 칸 큐 스레드가 바꾸고 모든 응답이 싣는다
        boolean closed;

        Slot(String id) {
            this.id = id;
            this.exec = Executors.newSingleThreadExecutor(daemon("dbbench-conn"));
        }
    }

    static void dispatch(String line) {
        Map<String, Object> req;
        long id;
        String op;
        try {
            Object v = Json.parse(line);
            if (!(v instanceof Map)) {
                throw new Bad("객체가 아니다");
            }
            @SuppressWarnings("unchecked")
            Map<String, Object> m = (Map<String, Object>) v;
            req = m;
            if (!(req.get("id") instanceof Long) || !(req.get("op") instanceof String)) {
                throw new Bad("id·op 가 없다");
            }
            id = (Long) req.get("id");
            op = (String) req.get("op");
        } catch (Exception e) {
            Map<String, Object> err = new LinkedHashMap<>();
            err.put("message", "요청 줄을 못 읽었다");
            Map<String, Object> r = new LinkedHashMap<>();
            r.put("id", -1L);
            r.put("ok", false);
            r.put("error", err);
            out.line(r);
            return;
        }
        switch (op) {
            case "ping": {
                Map<String, Object> r = new LinkedHashMap<>();
                r.put("version", VERSION);
                r.put("java", System.getProperty("java.version"));
                out.line(ok(id, r, false));
                return;
            }
            case "cancel":
                out.line(cancel(id, req));
                return;
            case "close":
            case "test":
            case "schemas":
            case "tables":
            case "columns":
            case "select":
            case "query":
            case "update_row":
            case "commit":
            case "rollback":
            case "tx_state":
                submit(id, op, req);
                return;
            default:
                out.line(fail(id, "다리가 모르는 동작이다: " + op, false));
        }
    }

    static Map<String, Object> cancel(long id, Map<String, Object> req) {
        Object rid = req.get("req_id");
        String state = "none";
        Statement toCancel = null;
        if (rid instanceof Long) {
            long target = (Long) rid;
            List<Slot> slots;
            synchronized (REG) {
                slots = new ArrayList<>(SLOTS.values());
            }
            for (Slot s : slots) {
                synchronized (s) {
                    if (s.runningId == target) {
                        state = "running";
                        s.cancelled.add(target);         // 문장을 아직 안 만들었으면 만들 때 끊는다
                        toCancel = s.running;
                        break;
                    }
                    if (s.queued.contains(target)) {
                        state = "queued";
                        s.cancelled.add(target);         // 꺼낼 때 expired 로 답한다
                        break;
                    }
                }
            }
        }
        if (toCancel != null) {
            Statement st = toCancel;
            AUX.execute(() -> {
                try {
                    st.cancel();
                } catch (Throwable t) {
                    log("cancel 실패: " + t.getClass().getName());
                }
            });
        }
        Map<String, Object> r = new LinkedHashMap<>();
        r.put("state", state);
        return ok(id, r, false);
    }

    static void submit(long id, String op, Map<String, Object> req) {
        Object cid = req.get("conn_id");
        if (!(cid instanceof String) || ((String) cid).isEmpty()) {
            out.line(fail(id, "conn_id 가 없다", false));
            return;
        }
        String connId = (String) cid;
        synchronized (REG) {
            Slot s = SLOTS.get(connId);
            if (s == null) {
                Map<String, Object> none = noSlot(op);
                if (none != null) {
                    out.line(ok(id, none, false));       // 칸이 없으면 연결도 트랜잭션도 없다 — 칸을 만들지 않고 답한다
                    return;
                }
            }
            if (s == null) {
                s = new Slot(connId);
                SLOTS.put(connId, s);
            }
            Slot slot = s;
            slot.queued.add(id);
            try {
                slot.exec.execute(() -> run(slot, id, op, req));
            } catch (RejectedExecutionException e) {
                slot.queued.remove(id);
                out.line(fail(id, "다리가 끝나는 중이다", false));
            }
        }
    }

    /** 칸이 없을 때 바로 답하는 동작의 결과 — 그 밖이면 null(칸을 만들어 줄 세운다). */
    static Map<String, Object> noSlot(String op) {
        Map<String, Object> r = new LinkedHashMap<>();
        switch (op) {
            case "close":
                r.put("closed", false);
                return r;
            case "commit":
                r.put("was_pending", false);
                r.put("committed", false);
                return r;
            case "rollback":
                r.put("was_pending", false);
                r.put("rolled_back", false);
                return r;
            case "tx_state":
                r.put("pending", false);
                return r;
            default:
                return null;
        }
    }

    static void run(Slot s, long id, String op, Map<String, Object> req) {
        long deadline = req.get("deadline") instanceof Long ? (Long) req.get("deadline") : System.currentTimeMillis() + 30_000;
        synchronized (s) {
            s.queued.remove(id);
            if (s.cancelled.remove(id) || System.currentTimeMillis() > deadline) {
                out.line(expired(id, s.pending));
                return;
            }
            s.runningId = id;
        }
        boolean had = s.pending;               // 실행 전 반영 대기 — 오류 뒤 정리가 쓴다
        boolean touched = false;
        try {
            Object result;
            if ("close".equals(op)) {
                result = close(s);
            } else if ("commit".equals(op)) {
                result = commit(s, deadline);
            } else if ("rollback".equals(op)) {
                result = rollback(s, deadline);
            } else if ("tx_state".equals(op)) {
                Map<String, Object> r = new LinkedHashMap<>();
                r.put("pending", s.pending);   // 큐 끝에서 답한다 — 앞 요청이 끝난 뒤의 사실
                result = r;
            } else {
                Connection c = connect(s, req, deadline);
                touched = true;
                netTimeout(c, deadline);
                result = handle(s, id, op, c, req, deadline);
            }
            out.line(ok(id, result, s.pending));
        } catch (Expired e) {
            out.line(expired(id, s.pending));
        } catch (Bad e) {
            out.line(fail(id, e.getMessage(), s.pending));
        } catch (Refused e) {
            Map<String, Object> r = error(id, e.getMessage(), e.sqlState, e.vendor, false, e.rolledBack, s.pending);
            @SuppressWarnings("unchecked")
            Map<String, Object> err = (Map<String, Object>) r.get("error");
            err.putAll(e.extra);
            out.line(r);
        } catch (SQLException e) {
            log(op + " 실패: " + e.getClass().getName());
            String engine = conn(req).get("engine") instanceof String ? (String) conn(req).get("engine") : "";
            Map<String, Object> after = afterError(s, s.conn, engine, "query".equals(op) ? optStr(req, "kind") : null, had, e);
            out.line(sqlFail(id, e, s.pending, after));
        } catch (Throwable t) {
            log(op + " 실패: " + t.getClass().getName());
            out.line(fail(id, "다리 내부 오류: " + t.getClass().getName(), s.pending));
        } finally {
            if (touched && !s.pending) {
                Connection c = s.conn;
                if (c != null) {
                    try {
                        c.rollback();          // 읽기 뒤 스냅샷·잠금을 놓는다(규칙 1)
                    } catch (Throwable t) {
                        // 다음 요청이 연결 상태를 다시 본다
                    }
                }
            }
            synchronized (s) {
                s.runningId = -1;
                s.running = null;
                s.cancelled.remove(id);
            }
        }
    }

    /** 그 연결 큐 끝에서 rollback(실패하면 abort) 뒤 닫고 칸을 지운다. 뒤에 줄 선 요청이 있으면 칸은 남겨 그 요청이 새로 연다. */
    static Map<String, Object> close(Slot s) {
        Connection c = s.conn;
        s.conn = null;
        s.print = null;
        s.pending = false;
        if (c != null) {
            discard(c, 3000);
        }
        synchronized (REG) {
            if (s.queued.isEmpty() && SLOTS.get(s.id) == s) {
                SLOTS.remove(s.id);
                s.closed = true;
                s.exec.shutdown();
            }
        }
        Map<String, Object> r = new LinkedHashMap<>();
        r.put("closed", c != null);
        return r;
    }

    static void dropConn(Slot s) {
        Connection c = s.conn;
        s.conn = null;
        s.print = null;
        if (c != null) {
            try {
                c.close();
            } catch (Throwable t) {
                // 이미 끊겼다
            }
        }
    }

    /** 커밋 — 연결을 새로 열지 않는다. 던지면 롤백(그것도 던지면 버리기)하고 `rolled_back` 오류로 답한다. */
    static Map<String, Object> commit(Slot s, long deadline) throws Refused {
        Connection c = s.conn;
        boolean was = s.pending;
        if (c == null && was) {
            s.pending = false;                      // 연결 없이 반영 대기 — 커밋할 것이 없다(끊긴 세션은 엔진이 롤백한다)
            throw new Refused("연결이 없어 커밋하지 못했다 — 반영 안 된 변경은 연결과 함께 롤백됐다", null, 0, true,
                new LinkedHashMap<>());
        }
        if (c != null) {
            netTimeout(c, deadline);
            try {
                c.commit();
            } catch (SQLException e) {
                log("commit 실패: " + e.getClass().getName());
                try {
                    c.rollback();
                } catch (Throwable t) {
                    s.conn = null;
                    s.print = null;
                    discard(c, 3000);
                }
                s.pending = false;
                String msg = e.getMessage() == null ? e.getClass().getName() : e.getMessage();
                throw new Refused("커밋하지 못했다 — 반영 안 된 변경은 롤백했다: " + msg, e.getSQLState(), e.getErrorCode(),
                    true, new LinkedHashMap<>());
            }
        }
        s.pending = false;
        Map<String, Object> r = new LinkedHashMap<>();
        r.put("was_pending", was);
        r.put("committed", was);
        return r;
    }

    /** 롤백 — 연결을 새로 열지 않는다. 던지면 버리고 연결을 비운다(DB 가 끊긴 세션을 롤백한다). */
    static Map<String, Object> rollback(Slot s, long deadline) {
        Connection c = s.conn;
        boolean was = s.pending;                    // 연결이 없어도 반영 대기였으면 그 변경은 연결과 함께 롤백됐다
        if (c != null) {
            netTimeout(c, deadline);
            try {
                c.rollback();
            } catch (SQLException e) {
                log("rollback 실패: " + e.getClass().getName());
                s.conn = null;
                s.print = null;
                discard(c, 3000);              // 버린 연결은 엔진이 롤백한다 — rolled_back 은 그대로 was
            }
        }
        boolean rolledBack = was;
        s.pending = false;
        Map<String, Object> r = new LinkedHashMap<>();
        r.put("was_pending", was);
        r.put("rolled_back", rolledBack);
        return r;
    }

    // ------------------------------------------------------------ 연결

    /**
     * 칸의 연결을 쓰거나 새로 연다. 옛 연결이 닫혔거나 접속 정보가 바뀌었으면 옛 연결을 rollback 뒤 닫는다 —
     * 그때 반영 대기였으면 그 변경을 잃은 것이라 조용히 새로 열지 않고 08xxx 끊김과 같은 꼴(`rolled_back`, 반영 대기 거짓)로 거절한다.
     * 다음 요청이 새로 연다.
     */
    static Connection connect(Slot s, Map<String, Object> req, long deadline) throws Bad, SQLException, Expired, Refused {
        Map<String, Object> conn = map(req, "conn");
        String fp = fingerprint(conn);
        Connection c = s.conn;
        boolean sameConn = c != null && fp.equals(s.print);
        if (sameConn) {
            boolean closed;
            try {
                closed = c.isClosed();
            } catch (SQLException e) {
                closed = true;
            }
            if (!closed) {
                return c;
            }
        }
        if (c != null) {
            boolean lost = s.pending;
            s.conn = null;
            s.print = null;
            s.pending = false;
            discard(c, 3000);              // 닫혔거나 접속 정보가 바뀌었다 — 옛 연결을 rollback 뒤 닫는다
            if (lost) {
                throw new Refused(sameConn ? "연결이 끊겨 반영 안 된 변경은 연결과 함께 롤백됐다 — 다시 보내면 새 연결로 연다"
                    : "접속 정보가 바뀌어 옛 연결의 반영 안 된 변경을 롤백했다 — 다시 보내면 새 연결로 연다",
                    null, 0, true, new LinkedHashMap<>());
            }
        }
        c = open(conn, remaining(deadline));
        s.conn = c;
        s.print = fp;
        return c;
    }

    /** 연결을 연다 — autocommit 은 끈다(규칙 1). DbItSetup 도 쓴다. */
    static Connection open(Map<String, Object> conn, long remainingMs) throws Bad, SQLException {
        String url = str(conn, "url");
        Object user = conn.get("user");
        Object secret = conn.get("secret");
        Properties p = new Properties();
        Object props = conn.get("props");
        if (props instanceof Map) {
            for (Map.Entry<?, ?> e : ((Map<?, ?>) props).entrySet()) {
                if (e.getKey() instanceof String && e.getValue() != null) {
                    p.setProperty((String) e.getKey(), String.valueOf(e.getValue()));
                }
            }
        }
        if (user instanceof String && !((String) user).isEmpty()) {
            p.setProperty("user", (String) user);
        }
        if (secret instanceof String && !((String) secret).isEmpty()) {
            p.setProperty("password", (String) secret);
        }
        DriverManager.setLoginTimeout((int) Math.max(1, Math.min(Integer.MAX_VALUE, remainingMs / 1000)));
        Connection c = DriverManager.getConnection(url, p);
        try {
            c.setAutoCommit(false);
        } catch (SQLException e) {
            try {
                c.close();
            } catch (Throwable t) {
                // 닫는 중이다
            }
            throw e;
        }
        return c;
    }

    /** SHA-256(url \0 user \0 secret \0 정렬한 props \0 engine) — 밖으로 내지 않는다. */
    static String fingerprint(Map<String, Object> conn) {
        StringBuilder b = new StringBuilder();
        b.append(String.valueOf(conn.get("url"))).append('\0');
        b.append(String.valueOf(conn.get("user"))).append('\0');
        b.append(String.valueOf(conn.get("secret"))).append('\0');
        Object props = conn.get("props");
        if (props instanceof Map) {
            TreeMap<String, String> sorted = new TreeMap<>();
            for (Map.Entry<?, ?> e : ((Map<?, ?>) props).entrySet()) {
                sorted.put(String.valueOf(e.getKey()), String.valueOf(e.getValue()));
            }
            for (Map.Entry<String, String> e : sorted.entrySet()) {
                b.append(e.getKey().length()).append(':').append(e.getKey()).append('=')
                    .append(e.getValue().length()).append(':').append(e.getValue()).append(';');
            }
        }
        b.append('\0').append(String.valueOf(conn.get("engine")));
        try {
            byte[] d = MessageDigest.getInstance("SHA-256").digest(b.toString().getBytes(StandardCharsets.UTF_8));
            return hex(d, d.length);
        } catch (NoSuchAlgorithmException e) {
            throw new IllegalStateException(e);
        }
    }

    static long remaining(long deadline) throws Expired {
        long r = deadline - System.currentTimeMillis();
        if (r <= 0) {
            throw new Expired();
        }
        return r;
    }

    static void netTimeout(Connection c, long deadline) {
        long r = Math.max(0, deadline - System.currentTimeMillis()) + 5000;
        try {
            c.setNetworkTimeout(AUX, (int) Math.min(Integer.MAX_VALUE, r));
        } catch (Throwable t) {
            // 지원하지 않는 드라이버 — 문장 시한만 건다
        }
    }

    static void queryTimeout(Statement st, long deadline) throws SQLException, Expired {
        long r = remaining(deadline);
        st.setQueryTimeout((int) Math.max(1, Math.min(Integer.MAX_VALUE, (r + 999) / 1000)));
    }

    /** 문장을 칸에 걸어 cancel 이 닿게 한다. 이미 취소가 왔으면 바로 끊는다. */
    static void track(Slot s, long id, Statement st) throws SQLException {
        boolean now;
        synchronized (s) {
            s.running = st;
            now = s.cancelled.contains(id);
        }
        if (now) {
            st.cancel();
        }
    }

    // ------------------------------------------------------------ 동작

    static Object handle(Slot s, long id, String op, Connection c, Map<String, Object> req, long deadline)
            throws Bad, SQLException, Expired, Refused {
        String engine = conn(req).get("engine") instanceof String ? (String) conn(req).get("engine") : "";
        boolean byCatalog = "mysql".equals(engine) || "mariadb".equals(engine);
        switch (op) {
            case "test":
                return test(c);
            case "schemas":
                return schemas(c, byCatalog);
            case "tables":
                return tables(c, byCatalog, optStr(req, "schema"));
            case "columns":
                return columns(c, byCatalog, optStr(req, "schema"), str(req, "table"));
            case "select":
                return select(s, id, c, byCatalog, optStr(req, "schema"), str(req, "table"),
                    (int) clamp(num(req, "limit", 200), 1, 100_000), num(req, "offset", 0), deadline);
            case "query":
                return query(s, id, c, req, engine, deadline);
            case "update_row":
                return updateRow(s, id, c, byCatalog, optStr(req, "schema"), str(req, "table"), map(req, "pk"),
                    map(req, "set"), deadline);
            default:
                throw new Bad("다리가 모르는 동작이다: " + op);
        }
    }

    static Map<String, Object> test(Connection c) throws SQLException {
        long t0 = System.nanoTime();
        DatabaseMetaData md = c.getMetaData();
        Map<String, Object> r = new LinkedHashMap<>();
        r.put("product", md.getDatabaseProductName());
        r.put("version", md.getDatabaseProductVersion());
        r.put("driver", md.getDriverName());
        r.put("driver_version", md.getDriverVersion());
        r.put("ms", (System.nanoTime() - t0) / 1_000_000L);
        return r;
    }

    static Map<String, Object> schemas(Connection c, boolean byCatalog) throws SQLException {
        DatabaseMetaData md = c.getMetaData();
        List<Object> names = new ArrayList<>();
        try (ResultSet rs = byCatalog ? md.getCatalogs() : md.getSchemas()) {
            while (rs.next()) {
                names.add(rs.getString(byCatalog ? "TABLE_CAT" : "TABLE_SCHEM"));
            }
        }
        String current = null;
        try {
            current = byCatalog ? c.getCatalog() : c.getSchema();
        } catch (Throwable t) {
            // 옛 드라이버는 getSchema 가 없다
        }
        Map<String, Object> r = new LinkedHashMap<>();
        r.put("schemas", names);
        r.put("current", current);
        return r;
    }

    /** 메타데이터의 이름 칸은 패턴이다 — `_`·`%` 를 이스케이프해 이름 그대로 찾는다. */
    static String pattern(DatabaseMetaData md, String name) throws SQLException {
        if (name == null) {
            return null;
        }
        String esc = md.getSearchStringEscape();
        if (esc == null || esc.isEmpty()) {
            return name;
        }
        StringBuilder b = new StringBuilder();
        for (int i = 0; i < name.length(); i++) {
            char ch = name.charAt(i);
            if (ch == '_' || ch == '%' || esc.indexOf(ch) >= 0) {
                b.append(esc);
            }
            b.append(ch);
        }
        return b.toString();
    }

    static Map<String, Object> tables(Connection c, boolean byCatalog, String schema) throws SQLException {
        DatabaseMetaData md = c.getMetaData();
        List<Object> list = new ArrayList<>();
        try (ResultSet rs = byCatalog ? md.getTables(schema, null, "%", TABLE_TYPES)
                : md.getTables(null, pattern(md, schema), "%", TABLE_TYPES)) {
            while (rs.next()) {
                if (!byCatalog && schema != null && !schema.equals(rs.getString("TABLE_SCHEM"))) {
                    continue;
                }
                Map<String, Object> t = new LinkedHashMap<>();
                t.put("name", rs.getString("TABLE_NAME"));
                t.put("type", rs.getString("TABLE_TYPE"));
                list.add(t);
            }
        }
        Map<String, Object> r = new LinkedHashMap<>();
        r.put("tables", list);
        return r;
    }

    /** PK 열 이름을 PK 안 순번대로. */
    static List<String> primaryKey(DatabaseMetaData md, boolean byCatalog, String schema, String table) throws SQLException {
        TreeMap<Integer, String> byOrder = new TreeMap<>();
        try (ResultSet rs = byCatalog ? md.getPrimaryKeys(schema, null, table) : md.getPrimaryKeys(null, schema, table)) {
            while (rs.next()) {
                byOrder.put(rs.getInt("KEY_SEQ"), rs.getString("COLUMN_NAME"));
            }
        }
        return new ArrayList<>(byOrder.values());
    }

    static Map<String, Object> columns(Connection c, boolean byCatalog, String schema, String table) throws SQLException {
        DatabaseMetaData md = c.getMetaData();
        List<String> pk = primaryKey(md, byCatalog, schema, table);
        List<Object> list = new ArrayList<>();
        try (ResultSet rs = byCatalog ? md.getColumns(schema, null, pattern(md, table), "%")
                : md.getColumns(null, pattern(md, schema), pattern(md, table), "%")) {
            while (rs.next()) {
                if (!table.equals(rs.getString("TABLE_NAME"))) {
                    continue;
                }
                if (!byCatalog && schema != null && !schema.equals(rs.getString("TABLE_SCHEM"))) {
                    continue;
                }
                String name = rs.getString("COLUMN_NAME");
                Map<String, Object> col = new LinkedHashMap<>();
                col.put("name", name);
                col.put("type", rs.getString("TYPE_NAME"));
                long size = rs.getLong("COLUMN_SIZE");
                col.put("size", rs.wasNull() ? null : size);
                String isNull = rs.getString("IS_NULLABLE");
                col.put("nullable", isNull != null && !isNull.isEmpty() ? "YES".equalsIgnoreCase(isNull)
                    : rs.getInt("NULLABLE") == DatabaseMetaData.columnNullable);
                col.put("default", rs.getString("COLUMN_DEF"));
                col.put("pk", (long) (pk.indexOf(name) + 1));
                list.add(col);
            }
        }
        Map<String, Object> r = new LinkedHashMap<>();
        r.put("columns", list);
        return r;
    }

    /** 식별자 인용 — 안의 따옴표는 두 번 쓴다. 인용 글자가 공백 하나(지원 안 함)면 감싸지 않는다(규칙 9). */
    static String quote(String q, String name) {
        if (q == null || q.isBlank()) {
            return name;
        }
        return q + name.replace(q, q + q) + q;
    }

    static Map<String, Object> select(Slot s, long id, Connection c, boolean byCatalog, String schema, String table,
                                      int limit, long offset, long deadline) throws SQLException, Expired {
        DatabaseMetaData md = c.getMetaData();
        String q = md.getIdentifierQuoteString();
        List<String> pk = primaryKey(md, byCatalog, schema, table);
        StringBuilder sql = new StringBuilder("SELECT * FROM ");
        if (schema != null && !schema.isEmpty()) {
            sql.append(quote(q, schema)).append('.');
        }
        sql.append(quote(q, table));
        if (!pk.isEmpty()) {
            sql.append(" ORDER BY ");
            for (int i = 0; i < pk.size(); i++) {
                sql.append(i == 0 ? "" : ", ").append(quote(q, pk.get(i)));
            }
        }
        long skip = Math.max(0, offset);
        try (Statement st = c.createStatement()) {
            track(s, id, st);
            queryTimeout(st, deadline);
            st.setMaxRows((int) Math.min(Integer.MAX_VALUE - 1, skip + limit + 1));
            try (ResultSet rs = st.executeQuery(sql.toString())) {
                for (long i = 0; i < skip && rs.next(); i++) {
                    // offset 행은 건너뛴다 — 엔진별 쪽 문법을 쓰지 않는다
                }
                Map<String, Object> r = rows(rs, limit, DATA_CLOB_HEAD);
                r.put("order", pk.isEmpty() ? "none" : "pk");
                r.put("pk", new ArrayList<Object>(pk));
                return r;
            }
        }
    }

    /**
     * 쿼리 하나 — 쓰기를 거를지는 파이썬 판정(`kind`)이 이미 정했다. 성공하면 `kind` 로 반영 대기를 정한 뒤 엔진 사실로 바로잡는다:
     * tx-end 이고 `ask_engine` 이면 엔진에 묻고(`tx_open`, 규칙 5), `read` 밖이면 autocommit 이 켜졌는지 보고 다시 끈다
     * (`autocommit_reset`·`committed_before`, 규칙 4). PG `session` 은 반영 대기가 아니면 커밋한다 — PG 의 `SET` 은 트랜잭션을 따라
     * 읽기 뒤 rollback 에 지워진다.
     */
    static Map<String, Object> query(Slot s, long id, Connection c, Map<String, Object> req, String engine, long deadline)
            throws Bad, SQLException, Expired {
        String sql = str(req, "sql");
        String kind = optStr(req, "kind");
        boolean block = Boolean.TRUE.equals(req.get("block"));
        boolean askEngine = Boolean.TRUE.equals(req.get("ask_engine"));
        boolean had = s.pending;
        int maxRows = (int) clamp(num(req, "max_rows", 500), 1, 100_000);
        try (Statement st = c.createStatement()) {
            track(s, id, st);
            queryTimeout(st, deadline);
            st.setMaxRows(maxRows + 1);
            boolean hasRs = st.execute(sql);
            Map<String, Object> r;
            boolean counted = false;
            if (hasRs) {
                try (ResultSet rs = st.getResultSet()) {
                    r = rows(rs, maxRows, CLOB_HEAD);
                }
            } else {
                r = new LinkedHashMap<>();
                long n = st.getUpdateCount();
                counted = n >= 0;
                r.put("count", n);
            }
            List<Object> warns = warnings(st);
            r.put("warnings", warns);
            s.pending = pendingAfter(kind, block, had, counted);
            if ("tx-end".equals(kind) && askEngine) {
                Boolean open = txOpen(c, engine);
                r.put("tx_open", open);
                // 모름이면 MSSQL 은 반영 대기(중첩 COMMIT TRAN 은 @@TRANCOUNT 1), UNLOCK 은 실행 전 값
                s.pending = open != null ? open : ("mssql".equals(engine) || had);
            }
            boolean reset = false;
            if (!"read".equals(kind)) {
                try {
                    reset = autocommitReset(s, c, engine);
                } catch (SQLException e) {
                    // 문장은 이미 됐다 — MySQL 계열 취소의 KILL QUERY 가 뒤따른 탐침을 끊을 수 있다. 끊긴 연결(08xxx)만 오류 길로 보낸다
                    String state = e.getSQLState();
                    boolean mysqlish = "mysql".equals(engine) || "mariadb".equals(engine);
                    if (!mysqlish || (state != null && state.startsWith("08"))) {
                        throw e;
                    }
                    s.pending = true;
                    warns.add(AUTOCOMMIT_PROBE_FAILED);
                }
            }
            if (reset) {
                r.put("autocommit_reset", true);
                if (had && !s.pending) {
                    r.put("committed_before", true);
                }
            }
            if ("postgresql".equals(engine) && "session".equals(kind) && !s.pending) {
                c.commit();
            }
            r.put("was_pending", had);
            return r;
        }
    }

    /** 첫 행 첫 칸 — 문장 시한 5초. 행이 없으면 던진다. */
    static Object scalar(Connection c, String sql) throws SQLException {
        try (Statement st = c.createStatement()) {
            st.setQueryTimeout(5);
            try (ResultSet rs = st.executeQuery(sql)) {
                if (!rs.next()) {
                    throw new SQLException("행이 없다: " + sql);
                }
                return rs.getObject(1);
            }
        }
    }

    static long asLong(Object v) throws SQLException {
        if (v instanceof Number) {
            return ((Number) v).longValue();
        }
        if (v instanceof Boolean) {
            return ((Boolean) v) ? 1 : 0;
        }
        if (v instanceof String) {
            try {
                return Long.parseLong(((String) v).trim());
            } catch (NumberFormatException e) {
                throw new SQLException("수가 아니다: " + v);
            }
        }
        throw new SQLException("수가 아니다: " + v);
    }

    static void exec(Connection c, String sql) throws SQLException {
        try (Statement st = c.createStatement()) {
            st.setQueryTimeout(5);
            st.execute(sql);
        }
    }

    /**
     * 엔진에 트랜잭션이 열려 있는지 묻는다 — null 은 모름(묻지 않는 엔진·물음이 던짐). 문장 시한 5초.
     * MySQL 은 `information_schema.innodb_trx` 가 갓 한 INSERT 를 놓칠 수 있어 쓰지 않고, `SELECT 1` 로 서버 상태를 새로 받은 뒤
     * connector-j 의 공개 메서드 사슬을 `getMethod` 로 부른다(`setAccessible` 없이 — 컴파일은 jar 없이 한다).
     */
    static Boolean txOpen(Connection c, String engine) {
        try {
            switch (engine == null ? "" : engine) {
                case "oracle":
                    return scalar(c, "SELECT DBMS_TRANSACTION.LOCAL_TRANSACTION_ID FROM DUAL") != null;
                case "mariadb":
                    return asLong(scalar(c, "SELECT @@in_transaction")) > 0;
                case "mssql":
                    return asLong(scalar(c, "SELECT @@TRANCOUNT")) > 0;
                case "mysql":
                    scalar(c, "SELECT 1");
                    return mysqlInTx(c);
                default:
                    return null;                // PostgreSQL·DB2 — 묻지 않는다
            }
        } catch (Throwable t) {
            return null;
        }
    }

    /** connector-j `JdbcConnection.getSession().getServerSession().inTransactionOnServer()` — 앞 메서드의 선언 반환형(공개 형)에서 다음을 찾는다. */
    static Boolean mysqlInTx(Connection c) throws Exception {
        Class<?> k = Class.forName("com.mysql.cj.jdbc.JdbcConnection");
        Object jc = c.unwrap(k);
        Method getSession = k.getMethod("getSession");
        Object session = getSession.invoke(jc);
        Method getServer = getSession.getReturnType().getMethod("getServerSession");
        Object server = getServer.invoke(session);
        Object v = getServer.getReturnType().getMethod("inTransactionOnServer").invoke(server);
        return v instanceof Boolean ? (Boolean) v : null;
    }

    /**
     * `read` 밖 쿼리 뒤 autocommit 이 켜졌는지 보고 켜졌으면 다시 끈다(규칙 4) — `CALL` 안의 `SET autocommit=1` 처럼 판정이 못 보는 것까지.
     * 켜짐: `getAutoCommit()` 참, MySQL 계열 `@@autocommit` = 1, MSSQL `@@OPTIONS & 2`(IMPLICIT_TRANSACTIONS) = 0.
     * 반영 대기: 켜는 순간 커밋됐으니 거짓. MSSQL 은 `SET IMPLICIT_TRANSACTIONS OFF` 가 열린 트랜잭션을 커밋하지 않으므로
     * 엔진이 열린 트랜잭션이 없다고 답할 때만 거짓.
     */
    static boolean autocommitReset(Slot s, Connection c, String engine) throws SQLException {
        boolean my = "mysql".equals(engine) || "mariadb".equals(engine);
        boolean ms = "mssql".equals(engine);
        boolean driverOn = c.getAutoCommit();
        boolean on = driverOn;
        if (!on && my) {
            on = asLong(scalar(c, "SELECT @@autocommit")) == 1;
        }
        if (!on && ms) {
            on = asLong(scalar(c, "SELECT @@OPTIONS & 2")) == 0;
        }
        if (!on) {
            return false;
        }
        if (ms) {
            Boolean open = txOpen(c, engine);
            exec(c, "SET IMPLICIT_TRANSACTIONS ON");
            if (driverOn) {
                c.setAutoCommit(false);
            }
            if (Boolean.FALSE.equals(open)) {
                s.pending = false;
            }
            return true;
        }
        if (my) {
            exec(c, "SET autocommit = 0");      // 드라이버가 꺼졌다고 믿으면 setAutoCommit(false) 는 서버에 말하지 않는다
        }
        c.setAutoCommit(false);
        s.pending = false;
        return true;
    }

    /**
     * 엔진 오류 뒤 정리(규칙 8) — 오류 칸에 더할 `rolled_back`(늘)·`committed_before`·`maybe_committed` 를 돌려주고 반영 대기를 바로잡는다.
     * Oracle 교착 희생자(ORA-00060, SQLSTATE 61000)는 문장만 되돌리므로 그대로 둔다(드라이버가 SQLTransactionRollbackException 으로 내도).
     * MySQL 계열 잠금 대기 시한(오류 1205)도 문장만이라 그대로 둔다(connector-j 가 40001 로 내도). MSSQL 의 1205 는 교착 희생자라 아래 40xxx 길이다.
     * 40xxx·SQLTransactionRollbackException 은 엔진이 트랜잭션 전체를 롤백했다. 08xxx 는 연결을 비운다(끊긴 세션은 엔진이 롤백한다).
     * PostgreSQL 은 오류 난 트랜잭션을 버려야 다음 문장이 돈다. DDL 실패는 엔진에 묻는다(앞선 변경이 커밋됐을 수 있다).
     */
    static Map<String, Object> afterError(Slot s, Connection c, String engine, String kind, boolean had, SQLException e) {
        Map<String, Object> r = new LinkedHashMap<>();
        String state = e.getSQLState() == null ? "" : e.getSQLState();
        boolean rolledBack = false;
        boolean oracle = "oracle".equals(engine);
        boolean mysqlish = "mysql".equals(engine) || "mariadb".equals(engine);
        if (oracle && (e.getErrorCode() == 60 || "61000".equals(state))) {
            // 문장만 되돌렸다 — 반영 대기 그대로
        } else if (mysqlish && e.getErrorCode() == 1205) {
            // 잠금 대기 시한 — connector-j 는 40001·SQLTransactionRollbackException 으로 내지만 엔진은 문장만 되돌린다
            // (innodb_rollback_on_timeout 기본 OFF). 켜져 있으면 엔진이 전부 되돌려 거짓 반영 대기가 남는다 — 안전 쪽이다
        } else if (state.startsWith("40") || (!oracle && e instanceof SQLTransactionRollbackException)) {
            // Oracle 은 이 예외 형을 ORA-08177 처럼 문장만 되돌리는 오류에도 쓴다 — 거기서 rollback 하면 남은 변경을 우리가 지운다
            rollbackOrDrop(s, c);
            s.pending = false;
            rolledBack = true;
        } else if (state.startsWith("08")) {
            dropConn(s);
            s.pending = false;
            rolledBack = had;
        } else if ("postgresql".equals(engine)) {
            rollbackOrDrop(s, c);
            s.pending = false;
            rolledBack = had;
        } else if ("ddl-autocommit".equals(kind) && had) {
            Boolean open = c == null ? null : txOpen(c, engine);
            if (Boolean.FALSE.equals(open)) {
                s.pending = false;
                r.put("committed_before", true);
            } else if (open == null) {
                r.put("maybe_committed", true);
            }
        }
        r.put("rolled_back", rolledBack);
        return r;
    }

    /** rollback — 던지면 버리고 칸 연결을 비운다(다음 요청이 새로 연다). */
    static void rollbackOrDrop(Slot s, Connection c) {
        if (c == null) {
            return;
        }
        try {
            c.rollback();
        } catch (Throwable t) {
            if (s.conn == c) {
                s.conn = null;
                s.print = null;
            }
            discard(c, 3000);
        }
    }

    /**
     * 성공한 쿼리 뒤의 반영 대기. tx-end·ddl-autocommit 거짓 · session 그대로 · read 는 그대로(결과 집합 없이 갱신 수가 나오면 참) ·
     * 그 밖(write·블록) 참 — 애매하면 반영 대기(설계 5.3).
     */
    static boolean pendingAfter(String kind, boolean block, boolean had, boolean counted) {
        if ("tx-end".equals(kind) || "ddl-autocommit".equals(kind)) {
            return false;
        }
        if ("session".equals(kind)) {
            return had;
        }
        if ("read".equals(kind) && !block) {
            return had || counted;
        }
        return true;
    }

    // ------------------------------------------------------------ 셀 고치기(규칙 6·9)

    /** 셀 고치기 문장 하나 — 갱신 행 수를 돌려준다. */
    interface SqlCount {
        int run() throws SQLException;
    }

    /** 셀 고치기 결과. `undone`: null(그대로 둠)·"savepoint"(이 칸만 되돌림)·"all"(트랜잭션 전체 롤백). */
    static final class Cell {
        final int count;
        final String undone;
        final SQLException error;

        Cell(int count, String undone, SQLException error) {
            this.count = count;
            this.undone = undone;
            this.error = error;
        }
    }

    /** 40xxx(엔진이 트랜잭션 전체를 롤백)·08xxx(연결 끊김) — savepoint 로 되돌릴 것이 없다. */
    static boolean txFatal(SQLException e) {
        String state = e.getSQLState();
        return state != null && (state.startsWith("40") || state.startsWith("08"));
    }

    /**
     * savepoint 로 감싸 `run` 한다(규칙 6). 1행이면 savepoint 를 놓고(못 놓아도 삼킨다 — Oracle), 0행·여러 행·오류면 savepoint 로 되돌린다.
     * savepoint 를 못 쓰면 전체 롤백("all"). 40xxx·08xxx 는 되돌리지 않고 그대로 던진다.
     * 되돌리는 rollback 마저 던지면 그 예외가 나간다.
     */
    static Cell cellUpdate(Connection c, SqlCount run) throws SQLException {
        Savepoint sp;
        try {
            sp = c.setSavepoint();
        } catch (SQLException e) {
            sp = null;
        }
        int n;
        try {
            n = run.run();
        } catch (SQLException e) {
            if (txFatal(e)) {
                throw e;
            }
            return new Cell(0, undo(c, sp), e);
        }
        if (n != 1) {
            return new Cell(n, undo(c, sp), null);
        }
        if (sp != null) {
            try {
                c.releaseSavepoint(sp);
            } catch (SQLException e) {
                // Oracle 은 releaseSavepoint 를 지원하지 않는다 — 커밋·롤백이 놓는다
            }
        }
        return new Cell(1, null, null);
    }

    /** savepoint 가 있으면 그리로("savepoint"), 없거나 그것도 던지면 전체 롤백("all"). */
    static String undo(Connection c, Savepoint sp) throws SQLException {
        if (sp != null) {
            try {
                c.rollback(sp);
                return "savepoint";
            } catch (SQLException e) {
                // savepoint 로 못 되돌린다 — 전체 롤백으로
            }
        }
        c.rollback();
        return "all";
    }

    static boolean binary(int type) {
        return type == Types.BINARY || type == Types.VARBINARY || type == Types.LONGVARBINARY || type == Types.BLOB;
    }

    /** 표의 열 이름 → JDBC 타입(`getColumns` 의 `DATA_TYPE`). 거르기는 `columns` 와 같다. */
    static Map<String, Integer> columnTypes(DatabaseMetaData md, boolean byCatalog, String schema, String table)
            throws SQLException {
        Map<String, Integer> types = new LinkedHashMap<>();
        try (ResultSet rs = byCatalog ? md.getColumns(schema, null, pattern(md, table), "%")
                : md.getColumns(null, pattern(md, schema), pattern(md, table), "%")) {
            while (rs.next()) {
                if (!table.equals(rs.getString("TABLE_NAME"))) {
                    continue;
                }
                if (!byCatalog && schema != null && !schema.equals(rs.getString("TABLE_SCHEM"))) {
                    continue;
                }
                types.put(rs.getString("COLUMN_NAME"), rs.getInt("DATA_TYPE"));
            }
        }
        return types;
    }

    /** 칸 하나 고치기 — PK 로 한 행을 집어 `?` 바인딩 UPDATE 를 savepoint 안에서 돌린다. 1행이면 `{count:1, sql}`·반영 대기 참. */
    static Map<String, Object> updateRow(Slot s, long id, Connection c, boolean byCatalog, String schema, String table,
                                         Map<String, Object> pk, Map<String, Object> set, long deadline)
            throws Bad, SQLException, Expired, Refused {
        DatabaseMetaData md = c.getMetaData();
        List<String> pkCols = primaryKey(md, byCatalog, schema, table);
        if (pkCols.isEmpty() || !new HashSet<>(pkCols).equals(pk.keySet())) {
            throw new Bad("PK 열이 표와 맞지 않는다");
        }
        if (set.size() != 1) {
            throw new Bad("고칠 칸은 하나다");
        }
        String col = set.keySet().iterator().next();
        if (pk.containsKey(col)) {
            throw new Bad("PK 열은 고칠 수 없다");
        }
        Map<String, Integer> types = columnTypes(md, byCatalog, schema, table);
        Integer colType = types.get(col);
        if (colType == null) {
            throw new Bad("표에 없는 열이다: " + col);
        }
        if (binary(colType)) {
            throw new Bad("이진 값은 보기만 한다 — 고칠 수 없다");
        }
        String q = md.getIdentifierQuoteString();
        StringBuilder sql = new StringBuilder("UPDATE ");
        if (schema != null && !schema.isEmpty()) {
            sql.append(quote(q, schema)).append('.');
        }
        sql.append(quote(q, table)).append(" SET ").append(quote(q, col)).append(" = ? WHERE ");
        for (int i = 0; i < pkCols.size(); i++) {
            sql.append(i == 0 ? "" : " AND ").append(quote(q, pkCols.get(i))).append(" = ?");
        }
        Cell cell;
        try (PreparedStatement ps = c.prepareStatement(sql.toString())) {
            track(s, id, ps);
            queryTimeout(ps, deadline);
            bindNamed(ps, 1, col, colType, set.get(col));
            for (int i = 0; i < pkCols.size(); i++) {
                String k = pkCols.get(i);
                bindNamed(ps, i + 2, k, types.getOrDefault(k, Types.VARCHAR), pk.get(k));
            }
            try {
                cell = cellUpdate(c, ps::executeUpdate);
            } catch (SQLException e) {
                if (!txFatal(e)) {
                    s.pending = true;           // 되돌리기마저 실패했다 — 바뀌었을지 모른다(애매하면 반영 대기)
                }
                throw e;
            }
        }
        if (cell.undone == null) {
            s.pending = true;
            Map<String, Object> r = new LinkedHashMap<>();
            r.put("count", (long) cell.count);
            r.put("sql", sql.toString());
            return r;
        }
        Map<String, Object> extra = new LinkedHashMap<>();
        extra.put("undone", cell.undone);
        extra.put("count", (long) cell.count);
        String state = cell.error == null ? null : cell.error.getSQLState();
        long vendor = cell.error == null ? 0 : cell.error.getErrorCode();
        if ("all".equals(cell.undone)) {
            s.pending = false;
            throw new Refused("savepoint 를 못 써 반영 안 된 변경을 모두 롤백했다", state, vendor, true, extra);
        }
        String msg;
        if (cell.error != null) {
            msg = cell.error.getMessage() == null ? cell.error.getClass().getName() : cell.error.getMessage();
        } else if (cell.count == 0) {
            msg = "고칠 행을 찾지 못해(0행) 이 칸만 되돌렸다";
        } else {
            msg = "바뀐 행이 " + cell.count + "개라 이 칸만 되돌렸다";
        }
        throw new Refused(msg, state, vendor, false, extra);
    }

    static void bindNamed(PreparedStatement ps, int i, String col, int jdbcType, Object v) throws SQLException, Bad {
        try {
            bind(ps, i, jdbcType, v);
        } catch (Bad e) {
            throw new Bad(col + " " + e.getMessage());
        }
    }

    /** 값(글)을 열 타입대로 바인딩한다(설계 9.1). 풀이 실패는 「값이 <타입> 꼴이 아니다: <앞 40자>」 — 열 이름은 부른 쪽이 앞에 붙인다. */
    static void bind(PreparedStatement ps, int i, int jdbcType, Object v) throws SQLException, Bad {
        if (v == null) {
            ps.setNull(i, jdbcType);
            return;
        }
        String t = v instanceof String ? (String) v : String.valueOf(v);
        try {
            switch (jdbcType) {
                case Types.BIT:
                case Types.BOOLEAN: {
                    String b = t.trim().toLowerCase(Locale.ROOT);
                    if ("true".equals(b) || "1".equals(b) || "t".equals(b)) {
                        ps.setBoolean(i, true);
                    } else if ("false".equals(b) || "0".equals(b) || "f".equals(b)) {
                        ps.setBoolean(i, false);
                    } else {
                        throw new NumberFormatException(t);
                    }
                    return;
                }
                case Types.TINYINT:
                case Types.SMALLINT:
                case Types.INTEGER:
                case Types.BIGINT:
                    ps.setLong(i, Long.parseLong(t.trim()));
                    return;
                case Types.REAL:
                case Types.FLOAT:
                case Types.DOUBLE:
                    ps.setDouble(i, Double.parseDouble(t.trim()));
                    return;
                case Types.NUMERIC:
                case Types.DECIMAL:
                    ps.setBigDecimal(i, new BigDecimal(t.trim()));
                    return;
                case Types.DATE:
                    ps.setDate(i, java.sql.Date.valueOf(LocalDate.parse(t)));
                    return;
                case Types.TIME: {
                    // `Time.valueOf` 는 시·분·초만 담는다 — 소수 초가 있으면 LocalTime 그대로 넘겨 나노초를 지킨다(이슈 #20250)
                    LocalTime lt = LocalTime.parse(t);
                    if (lt.getNano() == 0) {
                        ps.setTime(i, Time.valueOf(lt));
                    } else {
                        ps.setObject(i, lt);
                    }
                    return;
                }
                case Types.TIMESTAMP:
                    // 10자면 그날 00:00 — Oracle DATE 는 TIMESTAMP 로 와 `2026-12-10T00:00` 꼴로 보인다
                    ps.setTimestamp(i, Timestamp.valueOf(t.length() == 10 ? LocalDate.parse(t).atStartOfDay()
                        : LocalDateTime.parse(t.replace(' ', 'T'))));
                    return;
                case Types.CLOB:
                case Types.NCLOB:
                case Types.LONGVARCHAR:
                case Types.LONGNVARCHAR:
                    ps.setCharacterStream(i, new StringReader(t), t.length());
                    return;
                default:
                    ps.setString(i, t);
            }
        } catch (NumberFormatException | DateTimeParseException e) {
            throw new Bad("값이 " + typeName(jdbcType) + " 꼴이 아니다: " + (t.length() > 40 ? t.substring(0, 40) : t));
        }
    }

    static String typeName(int jdbcType) {
        try {
            return JDBCType.valueOf(jdbcType).getName();
        } catch (IllegalArgumentException e) {
            return String.valueOf(jdbcType);
        }
    }

    static List<Object> warnings(Statement st) {
        List<Object> list = new ArrayList<>();
        try {
            for (SQLWarning w = st.getWarnings(); w != null && list.size() < WARN_MAX; w = w.getNextWarning()) {
                list.add(String.valueOf(w.getMessage()));
            }
        } catch (Throwable t) {
            // 경고를 못 읽어도 결과는 낸다
        }
        return list;
    }

    static boolean numeric(int type) {
        switch (type) {
            case Types.TINYINT:
            case Types.SMALLINT:
            case Types.INTEGER:
            case Types.BIGINT:
            case Types.FLOAT:
            case Types.REAL:
            case Types.DOUBLE:
            case Types.NUMERIC:
            case Types.DECIMAL:
                return true;
            default:
                return false;
        }
    }

    /** 화면이 값 종류를 가르는 표지 — 이진은 보기만, CLOB 는 머리 길이까지 고치기, 날짜·시각은 ISO 글(설계 9.1). */
    static String vkind(int type) {
        switch (type) {
            case Types.BINARY:
            case Types.VARBINARY:
            case Types.LONGVARBINARY:
            case Types.BLOB:
                return "bytes";
            case Types.CLOB:
            case Types.NCLOB:
                return "clob";
            case Types.DATE:
            case Types.TIME:
            case Types.TIMESTAMP:
            case Types.TIME_WITH_TIMEZONE:
            case Types.TIMESTAMP_WITH_TIMEZONE:
                return "date";
            default:
                return "";
        }
    }

    /** 결과 집합을 `limit` 행까지 담는다. 행 바이트가 상한을 넘으면 거기서 멈춘다. CLOB 는 `clobHead` 자까지. */
    static Map<String, Object> rows(ResultSet rs, int limit, int clobHead) throws SQLException {
        ResultSetMetaData m = rs.getMetaData();
        int n = m.getColumnCount();
        int[] types = new int[n];
        List<Object> cols = new ArrayList<>();
        for (int i = 1; i <= n; i++) {
            types[i - 1] = m.getColumnType(i);
            Map<String, Object> col = new LinkedHashMap<>();
            col.put("name", m.getColumnLabel(i));
            col.put("type", m.getColumnTypeName(i));
            col.put("numeric", numeric(types[i - 1]));
            col.put("vkind", vkind(types[i - 1]));
            cols.add(col);
        }
        List<Object> rows = new ArrayList<>();
        long bytes = 0;
        String reason = null;
        while (rs.next()) {
            if (rows.size() >= limit) {
                reason = "rows";
                break;
            }
            List<Object> row = new ArrayList<>(n);
            for (int i = 1; i <= n; i++) {
                row.add(cell(rs, i, types[i - 1], clobHead));
            }
            String raw = Json.write(row);
            bytes += utf8Len(raw) + 1;
            if (bytes > ROW_BYTES_CAP) {
                reason = "bytes";
                break;
            }
            rows.add(new Json.Raw(raw));
        }
        Map<String, Object> r = new LinkedHashMap<>();
        r.put("columns", cols);
        r.put("rows", rows);
        r.put("truncated", reason != null);
        r.put("truncated_reason", reason);
        return r;
    }

    static Object cell(ResultSet rs, int i, int type, int clobHead) throws SQLException {
        switch (type) {
            case Types.BINARY:
            case Types.VARBINARY:
            case Types.LONGVARBINARY: {
                byte[] v = rs.getBytes(i);
                return v == null ? null : bytesCell(v, v.length);
            }
            case Types.BLOB: {
                Blob b = rs.getBlob(i);
                if (b == null) {
                    return null;
                }
                try {
                    long len = b.length();
                    byte[] head = len == 0 ? new byte[0] : b.getBytes(1, (int) Math.min(BYTES_HEAD, len));
                    return bytesCell(head, len);
                } finally {
                    free(b);
                }
            }
            case Types.CLOB:
            case Types.NCLOB: {
                Clob cl = type == Types.NCLOB ? rs.getNClob(i) : rs.getClob(i);
                if (cl == null) {
                    return null;
                }
                try {
                    long len = cl.length();
                    Map<String, Object> v = new LinkedHashMap<>();
                    v.put("$clob", len == 0 ? "" : cl.getSubString(1, (int) Math.min(clobHead, len)));
                    v.put("len", len);
                    v.put("cut", len > clobHead);
                    return v;
                } finally {
                    free(cl);
                }
            }
            case Types.DATE: {
                try {
                    java.sql.Date d = rs.getDate(i);
                    return d == null ? null : d.toLocalDate().toString();
                } catch (SQLException e) {
                    return rs.getString(i);
                }
            }
            case Types.TIME: {
                // `Time.toLocalTime` 은 소수 초를 버린다 — LocalTime 으로 먼저 읽는다(이슈 #20250)
                try {
                    LocalTime t = rs.getObject(i, LocalTime.class);
                    return t == null ? null : t.toString();
                } catch (SQLException e) {
                    try {
                        java.sql.Time t = rs.getTime(i);
                        return t == null ? null : t.toLocalTime().toString();
                    } catch (SQLException e2) {
                        return rs.getString(i);
                    }
                }
            }
            case Types.TIMESTAMP: {
                try {
                    java.sql.Timestamp t = rs.getTimestamp(i);
                    return t == null ? null : t.toLocalDateTime().toString();
                } catch (SQLException e) {
                    return rs.getString(i);
                }
            }
            default:
                return rs.getString(i);      // 시간대가 있는 시각(TIMESTAMP WITH TIME ZONE 등)도 여기 — 엔진 글 그대로
        }
    }

    static Map<String, Object> bytesCell(byte[] v, long len) {
        Map<String, Object> m = new LinkedHashMap<>();
        m.put("$bytes", hex(v, Math.min(BYTES_HEAD, v.length)));
        m.put("len", len);
        return m;
    }

    static void free(Object lob) {
        try {
            if (lob instanceof Blob) {
                ((Blob) lob).free();
            } else if (lob instanceof Clob) {
                ((Clob) lob).free();
            }
        } catch (Throwable t) {
            // 옛 드라이버
        }
    }

    // ------------------------------------------------------------ 응답 꼴

    static Map<String, Object> ok(long id, Object result, boolean pending) {
        Map<String, Object> r = new LinkedHashMap<>();
        r.put("id", id);
        r.put("ok", true);
        r.put("result", result);
        r.put("tx_pending", pending);
        return r;
    }

    static Map<String, Object> error(long id, String message, String sqlState, long vendor, boolean expired,
                                     boolean rolledBack, boolean pending) {
        Map<String, Object> e = new LinkedHashMap<>();
        e.put("message", message);
        e.put("sql_state", sqlState);
        e.put("vendor_code", vendor);
        e.put("expired", expired);
        e.put("rolled_back", rolledBack);
        Map<String, Object> r = new LinkedHashMap<>();
        r.put("id", id);
        r.put("ok", false);
        r.put("error", e);
        r.put("tx_pending", pending);
        return r;
    }

    static Map<String, Object> fail(long id, String message, boolean pending) {
        return error(id, message, null, 0, false, false, pending);
    }

    static Map<String, Object> expired(long id, boolean pending) {
        return error(id, "기한이 지나 실행하지 않았다", null, 0, true, false, pending);
    }

    /** 엔진 오류 답 — `after` 는 `afterError` 가 지은 칸(`rolled_back`·`committed_before`·`maybe_committed`). */
    static Map<String, Object> sqlFail(long id, SQLException e, boolean pending, Map<String, Object> after) {
        String msg = e.getMessage();
        Map<String, Object> r = error(id, msg == null ? e.getClass().getName() : msg, e.getSQLState(), e.getErrorCode(), false,
            false, pending);
        @SuppressWarnings("unchecked")
        Map<String, Object> err = (Map<String, Object>) r.get("error");
        err.putAll(after);
        return r;
    }

    // ------------------------------------------------------------ 요청 칸 읽기

    @SuppressWarnings("unchecked")
    static Map<String, Object> map(Map<String, Object> req, String key) throws Bad {
        Object v = req.get(key);
        if (!(v instanceof Map)) {
            throw new Bad(key + " 가 없다");
        }
        return (Map<String, Object>) v;
    }

    @SuppressWarnings("unchecked")
    static Map<String, Object> conn(Map<String, Object> req) {
        Object v = req.get("conn");
        return v instanceof Map ? (Map<String, Object>) v : new HashMap<>();
    }

    static String str(Map<String, Object> req, String key) throws Bad {
        Object v = req.get(key);
        if (!(v instanceof String) || ((String) v).isEmpty()) {
            throw new Bad(key + " 가 없다");
        }
        return (String) v;
    }

    static String optStr(Map<String, Object> req, String key) {
        Object v = req.get(key);
        return v instanceof String && !((String) v).isEmpty() ? (String) v : null;
    }

    static long num(Map<String, Object> req, String key, long dflt) {
        Object v = req.get(key);
        return v instanceof Long ? (Long) v : dflt;
    }

    static long clamp(long v, long lo, long hi) {
        return Math.max(lo, Math.min(hi, v));
    }

    static String hex(byte[] v, int n) {
        StringBuilder b = new StringBuilder(n * 2);
        for (int i = 0; i < n; i++) {
            b.append(Character.forDigit((v[i] >> 4) & 0xf, 16)).append(Character.forDigit(v[i] & 0xf, 16));
        }
        return b.toString();
    }

    static long utf8Len(String s) {
        long n = 0;
        for (int i = 0; i < s.length(); i++) {
            char ch = s.charAt(i);
            if (ch < 0x80) {
                n += 1;
            } else if (ch < 0x800) {
                n += 2;
            } else if (Character.isHighSurrogate(ch) && i + 1 < s.length() && Character.isLowSurrogate(s.charAt(i + 1))) {
                n += 4;
                i++;
            } else {
                n += 3;
            }
        }
        return n;
    }

    static ThreadFactory daemon(String name) {
        AtomicInteger n = new AtomicInteger();
        return r -> {
            Thread t = new Thread(r, name + "-" + n.incrementAndGet());
            t.setDaemon(true);
            return t;
        };
    }

    static void log(String msg) {
        synchronized (System.err) {
            System.err.println("[dbbench] " + msg);
            System.err.flush();
        }
    }

    // ------------------------------------------------------------ 출력

    /** 응답 줄 쓰기 하나 — synchronized, 줄마다 flush. */
    static final class Out {
        private final Writer w;

        Out(Writer w) {
            this.w = w;
        }

        static Out stdout() {
            return new Out(new BufferedWriter(new OutputStreamWriter(
                new FileOutputStream(FileDescriptor.out), StandardCharsets.UTF_8), 1 << 16));
        }

        synchronized void line(Object v) {
            try {
                w.write(Json.write(v));
                w.write('\n');
                w.flush();
            } catch (IOException e) {
                log("stdout 쓰기 실패: " + e.getClass().getName());
            }
        }
    }

    // ------------------------------------------------------------ JSON

    /** 작은 JSON 읽기·쓰기 — Map·List·String·Long·Double·Boolean·null. 바깥 라이브러리를 쓰지 않는다. */
    static final class Json {
        static final int MAX_DEPTH = 64;
        private final String s;
        private int i;

        private Json(String s) {
            this.s = s;
        }

        /** 이미 JSON 으로 쓴 조각 — 행을 담으며 바이트를 잴 때 쓴다. */
        static final class Raw {
            final String json;

            Raw(String json) {
                this.json = json;
            }
        }

        static Object parse(String text) {
            Json p = new Json(text);
            p.ws();
            Object v = p.value(0);
            p.ws();
            if (p.i != p.s.length()) {
                throw new IllegalArgumentException("JSON 뒤에 글이 있다");
            }
            return v;
        }

        private IllegalArgumentException bad() {
            return new IllegalArgumentException("JSON 을 못 읽었다(" + i + ")");
        }

        private void ws() {
            while (i < s.length()) {
                char ch = s.charAt(i);
                if (ch == ' ' || ch == '\t' || ch == '\n' || ch == '\r') {
                    i++;
                } else {
                    break;
                }
            }
        }

        private Object value(int depth) {
            if (depth > MAX_DEPTH) {
                throw bad();
            }
            if (i >= s.length()) {
                throw bad();
            }
            char ch = s.charAt(i);
            switch (ch) {
                case '{':
                    return object(depth);
                case '[':
                    return array(depth);
                case '"':
                    return string();
                case 't':
                    return word("true", Boolean.TRUE);
                case 'f':
                    return word("false", Boolean.FALSE);
                case 'n':
                    return word("null", null);
                default:
                    if (ch == '-' || (ch >= '0' && ch <= '9')) {
                        return number();
                    }
                    throw bad();
            }
        }

        private Object word(String w, Object v) {
            if (!s.startsWith(w, i)) {
                throw bad();
            }
            i += w.length();
            return v;
        }

        private Map<String, Object> object(int depth) {
            Map<String, Object> m = new LinkedHashMap<>();
            i++;
            ws();
            if (i < s.length() && s.charAt(i) == '}') {
                i++;
                return m;
            }
            while (true) {
                ws();
                if (i >= s.length() || s.charAt(i) != '"') {
                    throw bad();
                }
                String k = string();
                ws();
                if (i >= s.length() || s.charAt(i) != ':') {
                    throw bad();
                }
                i++;
                ws();
                m.put(k, value(depth + 1));
                ws();
                if (i >= s.length()) {
                    throw bad();
                }
                char ch = s.charAt(i++);
                if (ch == '}') {
                    return m;
                }
                if (ch != ',') {
                    throw bad();
                }
            }
        }

        private List<Object> array(int depth) {
            List<Object> l = new ArrayList<>();
            i++;
            ws();
            if (i < s.length() && s.charAt(i) == ']') {
                i++;
                return l;
            }
            while (true) {
                ws();
                l.add(value(depth + 1));
                ws();
                if (i >= s.length()) {
                    throw bad();
                }
                char ch = s.charAt(i++);
                if (ch == ']') {
                    return l;
                }
                if (ch != ',') {
                    throw bad();
                }
            }
        }

        private String string() {
            i++;
            StringBuilder b = new StringBuilder();
            while (true) {
                if (i >= s.length()) {
                    throw bad();
                }
                char ch = s.charAt(i++);
                if (ch == '"') {
                    return b.toString();
                }
                if (ch < 0x20) {
                    throw bad();
                }
                if (ch != '\\') {
                    b.append(ch);
                    continue;
                }
                if (i >= s.length()) {
                    throw bad();
                }
                char e = s.charAt(i++);
                switch (e) {
                    case '"':
                    case '\\':
                    case '/':
                        b.append(e);
                        break;
                    case 'b':
                        b.append('\b');
                        break;
                    case 'f':
                        b.append('\f');
                        break;
                    case 'n':
                        b.append('\n');
                        break;
                    case 'r':
                        b.append('\r');
                        break;
                    case 't':
                        b.append('\t');
                        break;
                    case 'u':
                        if (i + 4 > s.length()) {
                            throw bad();
                        }
                        try {
                            b.append((char) Integer.parseInt(s.substring(i, i + 4), 16));
                        } catch (NumberFormatException x) {
                            throw bad();
                        }
                        i += 4;
                        break;
                    default:
                        throw bad();
                }
            }
        }

        private Object number() {
            int start = i;
            if (s.charAt(i) == '-') {
                i++;
            }
            boolean frac = false;
            while (i < s.length()) {
                char ch = s.charAt(i);
                if (ch >= '0' && ch <= '9') {
                    i++;
                } else if (ch == '.' || ch == 'e' || ch == 'E' || ch == '+' || ch == '-') {
                    frac = true;
                    i++;
                } else {
                    break;
                }
            }
            String t = s.substring(start, i);
            try {
                if (!frac) {
                    try {
                        return Long.parseLong(t);
                    } catch (NumberFormatException big) {
                        return Double.parseDouble(t);
                    }
                }
                double d = Double.parseDouble(t);
                if (Double.isNaN(d) || Double.isInfinite(d)) {
                    throw bad();
                }
                return d;
            } catch (NumberFormatException x) {
                throw bad();
            }
        }

        static String write(Object v) {
            StringBuilder b = new StringBuilder();
            write(b, v);
            return b.toString();
        }

        static void write(StringBuilder b, Object v) {
            if (v == null) {
                b.append("null");
            } else if (v instanceof Raw) {
                b.append(((Raw) v).json);
            } else if (v instanceof String) {
                str(b, (String) v);
            } else if (v instanceof Boolean) {
                b.append(((Boolean) v) ? "true" : "false");
            } else if (v instanceof Double || v instanceof Float) {
                double d = ((Number) v).doubleValue();
                if (Double.isNaN(d) || Double.isInfinite(d)) {
                    b.append("null");
                } else {
                    b.append(d);
                }
            } else if (v instanceof Number) {
                b.append(((Number) v).longValue());
            } else if (v instanceof Map) {
                b.append('{');
                boolean first = true;
                for (Map.Entry<?, ?> e : ((Map<?, ?>) v).entrySet()) {
                    if (!first) {
                        b.append(',');
                    }
                    first = false;
                    str(b, String.valueOf(e.getKey()));
                    b.append(':');
                    write(b, e.getValue());
                }
                b.append('}');
            } else if (v instanceof List) {
                b.append('[');
                boolean first = true;
                for (Object o : (List<?>) v) {
                    if (!first) {
                        b.append(',');
                    }
                    first = false;
                    write(b, o);
                }
                b.append(']');
            } else {
                str(b, String.valueOf(v));
            }
        }

        static void str(StringBuilder b, String s) {
            b.append('"');
            for (int i = 0; i < s.length(); i++) {
                char ch = s.charAt(i);
                switch (ch) {
                    case '"':
                        b.append("\\\"");
                        break;
                    case '\\':
                        b.append("\\\\");
                        break;
                    case '\n':
                        b.append("\\n");
                        break;
                    case '\r':
                        b.append("\\r");
                        break;
                    case '\t':
                        b.append("\\t");
                        break;
                    default:
                        boolean pairedHigh = Character.isHighSurrogate(ch) && i + 1 < s.length()
                            && Character.isLowSurrogate(s.charAt(i + 1));
                        if (pairedHigh) {
                            b.append(ch).append(s.charAt(++i));
                        } else if (ch < 0x20 || ch == 0x2028 || ch == 0x2029 || Character.isSurrogate(ch)) {
                            b.append(String.format("\\u%04x", (int) ch));      // 짝 없는 서로게이트는 UTF-8 로 못 쓴다
                        } else {
                            b.append(ch);
                        }
                }
            }
            b.append('"');
        }
    }

    // ------------------------------------------------------------ 자기 시험(DB 없음)

    static void check(boolean cond, String what) {
        if (!cond) {
            System.out.println("selftest 실패: " + what);
            System.exit(1);
        }
    }

    static void selftest() {
        String src = "{\"s\":\"a\\\"b\\\\c\\/d\\n\\t\\u0001\",\"ko\":\"한글 \\ud55c\",\"emoji\":\"\\ud83d\\ude00😀\","
            + "\"lone\":\"\\ud800\",\"n\":[0,-7,9223372036854775807,1.5,-2.5e3,1E2],\"z\":null,\"t\":true,\"f\":false,"
            + "\"deep\":{\"a\":[{\"b\":[[]]},{}]}}";
        Object v = Json.parse(src);
        check(v instanceof Map, "객체");
        @SuppressWarnings("unchecked")
        Map<String, Object> m = (Map<String, Object>) v;
        check("a\"b\\c/d\n\t\u0001".equals(m.get("s")), "이스케이프");
        check("한글 한".equals(m.get("ko")), "한글");
        check("\ud83d\ude00\ud83d\ude00".equals(m.get("emoji")), "이모지");
        check("\ud800".equals(m.get("lone")), "짝 없는 서로게이트");
        List<?> n = (List<?>) m.get("n");
        check(Long.valueOf(0).equals(n.get(0)) && Long.valueOf(-7).equals(n.get(1))
            && Long.valueOf(Long.MAX_VALUE).equals(n.get(2)), "정수");
        check(Double.valueOf(1.5).equals(n.get(3)) && Double.valueOf(-2500.0).equals(n.get(4))
            && Double.valueOf(100.0).equals(n.get(5)), "실수");
        check(m.containsKey("z") && m.get("z") == null, "null");
        check(Boolean.TRUE.equals(m.get("t")) && Boolean.FALSE.equals(m.get("f")), "참거짓");
        String again = Json.write(v);
        check(Json.parse(again).equals(v), "왕복");
        check(again.contains("한글") && again.contains("\ud83d\ude00") && again.contains("\\ud800"), "유니코드 쓰기");
        check(Json.write(Double.NaN).equals("null"), "NaN");
        for (String badLine : new String[] {"", "{", "{\"id\":1,}", "[1 2]", "\"abc", "{\"a\":01x}", "nul", "{} x"}) {
            boolean threw = false;
            try {
                Json.parse(badLine);
            } catch (IllegalArgumentException e) {
                threw = true;
            }
            check(threw, "깨진 JSON 거절: " + badLine);
        }
        StringBuilder deep = new StringBuilder();
        for (int k = 0; k < 200; k++) {
            deep.append('[');
        }
        boolean threw = false;
        try {
            Json.parse(deep.toString());
        } catch (IllegalArgumentException e) {
            threw = true;
        }
        check(threw, "깊이 상한");
        // 요청 줄 판독 — 출력 하나를 갈아 끼워 dispatch 의 답을 본다
        java.io.StringWriter sw = new java.io.StringWriter();
        Out saved = out;
        out = new Out(sw);
        dispatch("{\"id\":7,\"op\":\"ping\"}");
        dispatch("not json");
        dispatch("{\"id\":\"x\",\"op\":\"ping\"}");
        dispatch("{\"id\":8,\"op\":\"commit\",\"conn_id\":\"c1\"}");
        dispatch("{\"id\":9,\"op\":\"cancel\",\"req_id\":42}");
        dispatch("{\"id\":10,\"op\":\"select\"}");
        dispatch("{\"id\":11,\"op\":\"close\",\"conn_id\":\"nope\"}");
        dispatch("{\"id\":12,\"op\":\"update_row\"}");
        dispatch("{\"id\":13,\"op\":\"commit\"}");
        dispatch("{\"id\":14,\"op\":\"rollback\"}");
        dispatch("{\"id\":15,\"op\":\"tx_state\"}");
        dispatch("{\"id\":16,\"op\":\"nope\"}");
        dispatch("{\"id\":17,\"op\":\"rollback\",\"conn_id\":\"c1\"}");
        dispatch("{\"id\":18,\"op\":\"tx_state\",\"conn_id\":\"c1\"}");
        out = saved;
        String[] lines = sw.toString().split("\n");
        check(lines.length == 14, "응답 줄 수");
        Map<?, ?> ping = (Map<?, ?>) Json.parse(lines[0]);
        check(Long.valueOf(7).equals(ping.get("id")) && Boolean.TRUE.equals(ping.get("ok"))
            && VERSION.equals(((Map<?, ?>) ping.get("result")).get("version"))
            && Boolean.FALSE.equals(ping.get("tx_pending")), "ping");
        for (int k = 1; k <= 2; k++) {
            Map<?, ?> r = (Map<?, ?>) Json.parse(lines[k]);
            check(Long.valueOf(-1).equals(r.get("id")) && Boolean.FALSE.equals(r.get("ok"))
                && "요청 줄을 못 읽었다".equals(((Map<?, ?>) r.get("error")).get("message")), "못 읽은 줄 " + k);
        }
        Map<?, ?> commit = (Map<?, ?>) Json.parse(lines[3]);
        check(Boolean.TRUE.equals(commit.get("ok")) && Boolean.FALSE.equals(commit.get("tx_pending"))
            && Boolean.FALSE.equals(((Map<?, ?>) commit.get("result")).get("was_pending"))
            && Boolean.FALSE.equals(((Map<?, ?>) commit.get("result")).get("committed")), "칸 없는 commit");
        check(SLOTS.isEmpty(), "칸 없는 commit·rollback·tx_state 는 칸을 만들지 않는다");
        Map<?, ?> cancel = (Map<?, ?>) Json.parse(lines[4]);
        check("none".equals(((Map<?, ?>) cancel.get("result")).get("state")), "cancel none");
        Map<?, ?> noConn = (Map<?, ?>) Json.parse(lines[5]);
        check(Boolean.FALSE.equals(noConn.get("ok")), "conn_id 없음");
        Map<?, ?> close = (Map<?, ?>) Json.parse(lines[6]);
        check(Boolean.FALSE.equals(((Map<?, ?>) close.get("result")).get("closed")), "없는 칸 닫기");
        for (int k = 7; k <= 10; k++) {
            Map<?, ?> r = (Map<?, ?>) Json.parse(lines[k]);
            check(Boolean.FALSE.equals(r.get("ok"))
                && "conn_id 가 없다".equals(((Map<?, ?>) r.get("error")).get("message")), "conn_id 없음 " + k);
        }
        Map<?, ?> nope = (Map<?, ?>) Json.parse(lines[11]);
        check("다리가 모르는 동작이다: nope".equals(((Map<?, ?>) nope.get("error")).get("message")), "모르는 동작");
        Map<?, ?> rb = (Map<?, ?>) ((Map<?, ?>) Json.parse(lines[12])).get("result");
        check(rb != null && Boolean.FALSE.equals(rb.get("was_pending")) && Boolean.FALSE.equals(rb.get("rolled_back")),
            "칸 없는 rollback");
        Map<?, ?> ts = (Map<?, ?>) ((Map<?, ?>) Json.parse(lines[13])).get("result");
        check(ts != null && Boolean.FALSE.equals(ts.get("pending")), "칸 없는 tx_state");
        selftestCell();
        selftestEngine();
        check("\"a\"\"b\"".equals(quote("\"", "a\"b")) && "x".equals(quote(" ", "x")), "식별자 인용");
        Map<String, Object> c1 = new LinkedHashMap<>();
        c1.put("url", "jdbc:x");
        c1.put("user", "u");
        c1.put("secret", "s");
        c1.put("engine", "postgresql");
        Map<String, Object> p1 = new LinkedHashMap<>();
        p1.put("b", "2");
        p1.put("a", "1");
        c1.put("props", p1);
        Map<String, Object> c2 = new LinkedHashMap<>(c1);
        Map<String, Object> p2 = new LinkedHashMap<>();
        p2.put("a", "1");
        p2.put("b", "2");
        c2.put("props", p2);
        check(fingerprint(c1).equals(fingerprint(c2)), "지문은 props 차례를 안 본다");
        c2.put("secret", "t");
        check(!fingerprint(c1).equals(fingerprint(c2)), "지문은 비밀을 본다");
        check(utf8Len("a한\ud83d\ude00") == 1 + 3 + 4, "UTF-8 길이");
    }

    /** 가짜 Connection — 부른 메서드 이름·인자 수를 센다. `savepoints` 가 거짓이면 setSavepoint 가 지원 안 함으로 던진다. */
    static Connection fakeConn(boolean savepoints, Map<String, Integer> calls) {
        return fakeConn(savepoints, calls, new HashMap<>());
    }

    /**
     * 가짜 Connection(답 있음) — `answers` 의 「이름+인자 수」(예 `getAutoCommit0`) 값을 돌려주고, 값이 Throwable 이면 던진다.
     * `createStatement` 는 가짜 Statement 를 낸다: `executeQuery(sql)` 은 `answers` 의 `"sql:" + sql` 값 한 칸짜리 결과(없으면 던진다),
     * `execute(sql)` 은 결과 집합 없음. 문장도 `calls` 에 `"sql:" + sql` 로 센다.
     */
    static Connection fakeConn(boolean savepoints, Map<String, Integer> calls, Map<String, Object> answers) {
        ClassLoader cl = DbBridge.class.getClassLoader();
        Savepoint sp = (Savepoint) Proxy.newProxyInstance(cl, new Class<?>[] {Savepoint.class},
            (p, m, a) -> fakeDefault(m.getReturnType()));
        return (Connection) Proxy.newProxyInstance(cl, new Class<?>[] {Connection.class},
            (p, m, a) -> {
                String key = m.getName() + (a == null ? 0 : a.length);
                calls.merge(key, 1, Integer::sum);
                if ("setSavepoint".equals(m.getName())) {
                    if (!savepoints) {
                        throw new SQLFeatureNotSupportedException("no savepoint");
                    }
                    return sp;
                }
                if (answers.containsKey(key)) {
                    Object v = answers.get(key);
                    if (v instanceof Throwable) {
                        throw (Throwable) v;
                    }
                    return v;
                }
                if ("createStatement".equals(m.getName())) {
                    return fakeStatement(calls, answers);
                }
                return fakeDefault(m.getReturnType());
            });
    }

    static Statement fakeStatement(Map<String, Integer> calls, Map<String, Object> answers) {
        return (Statement) Proxy.newProxyInstance(DbBridge.class.getClassLoader(), new Class<?>[] {Statement.class},
            (p, m, a) -> {
                if (("executeQuery".equals(m.getName()) || "execute".equals(m.getName())) && a != null && a.length == 1) {
                    String sql = (String) a[0];
                    calls.merge("sql:" + sql, 1, Integer::sum);
                    if ("execute".equals(m.getName())) {
                        return false;
                    }
                    if (!answers.containsKey("sql:" + sql)) {
                        throw new SQLException("가짜에 답이 없다: " + sql, "42000");
                    }
                    Object v = answers.get("sql:" + sql);
                    if (v instanceof Throwable) {
                        throw (Throwable) v;
                    }
                    return fakeResult(v);
                }
                return fakeDefault(m.getReturnType());
            });
    }

    /** 한 행 한 칸짜리 가짜 결과 집합. */
    static ResultSet fakeResult(Object value) {
        boolean[] seen = {false};
        return (ResultSet) Proxy.newProxyInstance(DbBridge.class.getClassLoader(), new Class<?>[] {ResultSet.class},
            (p, m, a) -> {
                switch (m.getName()) {
                    case "next":
                        if (seen[0]) {
                            return false;
                        }
                        seen[0] = true;
                        return true;
                    case "getObject":
                        return value;
                    case "wasNull":
                        return value == null;
                    default:
                        return fakeDefault(m.getReturnType());
                }
            });
    }

    static Map<String, Object> answers(Object... kv) {
        Map<String, Object> m = new HashMap<>();
        for (int i = 0; i + 1 < kv.length; i += 2) {
            m.put((String) kv[i], kv[i + 1]);
        }
        return m;
    }

    /** 엔진 물음·autocommit 되끄기·오류 뒤 정리·연결 잃음(규칙 4·5·8) — Proxy 가짜로. */
    static void selftestEngine() {
        for (String eng : new String[] {"postgresql", "db2"}) {
            Map<String, Integer> k = new HashMap<>();
            check(txOpen(fakeConn(true, k), eng) == null && k.getOrDefault("createStatement0", 0) == 0,
                "txOpen " + eng + " 은 묻지 않고 모름");
        }
        check(Boolean.TRUE.equals(txOpen(fakeConn(true, new HashMap<>(), answers("sql:SELECT @@TRANCOUNT", 1)), "mssql"))
            && Boolean.FALSE.equals(txOpen(fakeConn(true, new HashMap<>(), answers("sql:SELECT @@TRANCOUNT", 0L)), "mssql")),
            "txOpen mssql @@TRANCOUNT");
        check(Boolean.TRUE.equals(txOpen(fakeConn(true, new HashMap<>(), answers("sql:SELECT @@in_transaction", 1L)), "mariadb")),
            "txOpen mariadb");
        String ora = "sql:SELECT DBMS_TRANSACTION.LOCAL_TRANSACTION_ID FROM DUAL";
        check(Boolean.TRUE.equals(txOpen(fakeConn(true, new HashMap<>(), answers(ora, "3.12.456")), "oracle"))
            && Boolean.FALSE.equals(txOpen(fakeConn(true, new HashMap<>(), answers(ora, null)), "oracle")), "txOpen oracle");
        check(txOpen(fakeConn(true, new HashMap<>()), "mssql") == null, "txOpen 물음이 던지면 모름");
        Map<String, Integer> km = new HashMap<>();
        check(txOpen(fakeConn(true, km, answers("sql:SELECT 1", 1L)), "mysql") == null && km.getOrDefault("sql:SELECT 1", 0) == 1,
            "txOpen mysql 은 SELECT 1 뒤 connector-j 사슬 — 프록시면 모름");
        try {
            Slot s = new Slot("st1");
            s.pending = true;
            Map<String, Integer> k1 = new HashMap<>();
            boolean reset = autocommitReset(s, fakeConn(true, k1, answers("getAutoCommit0", true)), "postgresql");
            check(reset && k1.getOrDefault("setAutoCommit1", 0) == 1 && !s.pending, "autocommit 되끄기 postgresql");
            s.pending = true;
            Map<String, Integer> k2 = new HashMap<>();
            check(!autocommitReset(s, fakeConn(true, k2), "postgresql") && s.pending
                && k2.getOrDefault("setAutoCommit1", 0) == 0, "autocommit 꺼져 있으면 그대로");
            Map<String, Integer> k3 = new HashMap<>();
            check(autocommitReset(s, fakeConn(true, k3, answers("sql:SELECT @@autocommit", 1L)), "mysql") && !s.pending
                && k3.getOrDefault("sql:SET autocommit = 0", 0) == 1 && k3.getOrDefault("setAutoCommit1", 0) == 1,
                "autocommit 되끄기 mysql — 켜는 순간 커밋됐다");
            s.pending = true;
            Map<String, Integer> k4 = new HashMap<>();
            check(autocommitReset(s, fakeConn(true, k4, answers("sql:SELECT @@OPTIONS & 2", 0, "sql:SELECT @@TRANCOUNT", 1)),
                "mssql") && s.pending && k4.getOrDefault("sql:SET IMPLICIT_TRANSACTIONS ON", 0) == 1,
                "autocommit 되끄기 mssql — 트랜잭션이 열려 있으면 반영 대기 그대로");
            check(autocommitReset(s, fakeConn(true, new HashMap<>(), answers("sql:SELECT @@OPTIONS & 2", 0,
                "sql:SELECT @@TRANCOUNT", 0)), "mssql") && !s.pending, "autocommit 되끄기 mssql — 열린 트랜잭션 없음");
            s.pending = true;
            check(!autocommitReset(s, fakeConn(true, new HashMap<>(), answers("sql:SELECT @@OPTIONS & 2", 2)), "mssql")
                && s.pending, "mssql IMPLICIT_TRANSACTIONS 켜져 있으면 그대로");
            s.exec.shutdown();
        } catch (SQLException e) {
            check(false, "autocommitReset 이 던졌다: " + e);
        }
        // 오류 뒤 정리
        Slot s = new Slot("st2");
        Map<String, Integer> e1 = new HashMap<>();
        s.pending = true;
        s.conn = fakeConn(true, e1);
        Map<String, Object> r1 = afterError(s, s.conn, "mysql", "write", true, new SQLException("deadlock", "40001"));
        check(Boolean.TRUE.equals(r1.get("rolled_back")) && e1.getOrDefault("rollback0", 0) == 1 && !s.pending,
            "40001 은 rollback·rolled_back");
        for (String eng : new String[] {"mysql", "mariadb"}) {
            Map<String, Integer> e1b = new HashMap<>();
            s.pending = true;
            s.conn = fakeConn(true, e1b);
            Map<String, Object> r1b = afterError(s, s.conn, eng, "write", true,
                new SQLTransactionRollbackException("Lock wait timeout exceeded", "40001", 1205));
            check(Boolean.FALSE.equals(r1b.get("rolled_back")) && e1b.getOrDefault("rollback0", 0) == 0 && s.pending
                && s.conn != null, eng + " 1205(잠금 대기 시한)는 40001 이어도 문장만 — 그대로");
        }
        Map<String, Integer> e1c = new HashMap<>();
        s.pending = true;
        s.conn = fakeConn(true, e1c);
        Map<String, Object> r1c = afterError(s, s.conn, "mssql", "write", true,
            new SQLTransactionRollbackException("deadlock victim", "40001", 1205));
        check(Boolean.TRUE.equals(r1c.get("rolled_back")) && e1c.getOrDefault("rollback0", 0) == 1 && !s.pending,
            "mssql 1205(교착 희생자)는 그대로 40xxx 길 — rollback·rolled_back");
        Map<String, Integer> e2 = new HashMap<>();
        s.pending = true;
        s.conn = fakeConn(true, e2);
        Map<String, Object> r2 = afterError(s, s.conn, "oracle", "write", true, new SQLException("ORA-00060", "61000", 60));
        Map<String, Object> r2b = afterError(s, s.conn, "oracle", "write", true,
            new SQLTransactionRollbackException("ORA-00060", "61000", 60));
        Map<String, Object> r2c = afterError(s, s.conn, "oracle", "write", true,
            new SQLTransactionRollbackException("ORA-08177", "72000", 8177));
        check(Boolean.FALSE.equals(r2.get("rolled_back")) && Boolean.FALSE.equals(r2b.get("rolled_back"))
            && Boolean.FALSE.equals(r2c.get("rolled_back")) && s.pending
            && e2.getOrDefault("rollback0", 0) == 0 && s.conn != null, "oracle 61000(ORA-00060)·ORA-08177 은 문장만 — 그대로");
        Map<String, Integer> e2d = new HashMap<>();
        s.conn = fakeConn(true, e2d);
        Map<String, Object> r2d = afterError(s, s.conn, "db2", "write", true, new SQLTransactionRollbackException("deadlock"));
        check(Boolean.TRUE.equals(r2d.get("rolled_back")) && e2d.getOrDefault("rollback0", 0) == 1 && !s.pending,
            "SQLSTATE 없는 SQLTransactionRollbackException 도 rollback(Oracle 밖)");
        Map<String, Integer> e3 = new HashMap<>();
        s.pending = true;
        s.conn = fakeConn(true, e3);
        Map<String, Object> r3 = afterError(s, s.conn, "postgresql", "read", true, new SQLException("no table", "42P01"));
        check(Boolean.TRUE.equals(r3.get("rolled_back")) && e3.getOrDefault("rollback0", 0) == 1 && !s.pending,
            "postgresql 오류는 트랜잭션 전체 rollback");
        s.pending = false;
        s.conn = fakeConn(true, new HashMap<>());
        check(Boolean.FALSE.equals(afterError(s, s.conn, "postgresql", "read", false, new SQLException("x", "25P02"))
            .get("rolled_back")), "postgresql 반영 대기 없으면 rolled_back 거짓");
        s.conn = null;
        check(Boolean.FALSE.equals(afterError(s, null, "postgresql", null, false, new SQLException("x", "28P01"))
            .get("rolled_back")), "postgresql 연결 없음");
        s.pending = true;
        s.conn = fakeConn(true, new HashMap<>());
        s.print = "p";
        Map<String, Object> r4 = afterError(s, s.conn, "mssql", "write", true, new SQLException("gone", "08006"));
        check(s.conn == null && s.print == null && !s.pending && Boolean.TRUE.equals(r4.get("rolled_back")),
            "08006 은 칸 연결 비움·rolled_back = 반영 대기");
        s.pending = true;
        s.conn = fakeConn(true, new HashMap<>(), answers(ora, null));
        Map<String, Object> r5 = afterError(s, s.conn, "oracle", "ddl-autocommit", true, new SQLException("ORA-00955", "42000", 955));
        check(Boolean.TRUE.equals(r5.get("committed_before")) && !s.pending && !r5.containsKey("maybe_committed"),
            "DDL 실패 — 엔진이 앞선 변경을 커밋했다");
        s.pending = true;
        s.conn = fakeConn(true, new HashMap<>());
        Map<String, Object> r6 = afterError(s, s.conn, "oracle", "ddl-autocommit", true, new SQLException("x", "42000"));
        check(Boolean.TRUE.equals(r6.get("maybe_committed")) && s.pending && !r6.containsKey("committed_before"),
            "DDL 실패 — 엔진이 답하지 않으면 반영 대기 그대로");
        s.conn = fakeConn(true, new HashMap<>(), answers(ora, "1.2.3"));
        Map<String, Object> r7 = afterError(s, s.conn, "oracle", "ddl-autocommit", true, new SQLException("x", "42000"));
        check(s.pending && !r7.containsKey("maybe_committed") && !r7.containsKey("committed_before"),
            "DDL 실패 — 트랜잭션이 열려 있으면 그대로");
        // 쿼리 뒤 엔진 물음(규칙 4·5)과 PG session
        try {
            long dl = System.currentTimeMillis() + 30_000;
            s.pending = true;
            Map<String, Object> q1 = new LinkedHashMap<>();
            q1.put("sql", "COMMIT TRAN t1");
            q1.put("kind", "tx-end");
            q1.put("ask_engine", true);
            Map<String, Object> a1 = query(s, 1, fakeConn(true, new HashMap<>(), answers("sql:SELECT @@TRANCOUNT", 1,
                "sql:SELECT @@OPTIONS & 2", 2)), q1, "mssql", dl);
            check(Boolean.TRUE.equals(a1.get("tx_open")) && s.pending && !a1.containsKey("autocommit_reset"),
                "mssql 중첩 COMMIT TRAN — @@TRANCOUNT 1 이면 반영 대기");
            s.pending = false;
            Map<String, Object> a2 = query(s, 2, fakeConn(true, new HashMap<>(), answers("sql:SELECT @@OPTIONS & 2", 2)), q1,
                "mssql", dl);
            check(a2.containsKey("tx_open") && a2.get("tx_open") == null && s.pending,
                "mssql tx-end 모름이면 실행 전 값과 상관없이 반영 대기");
            s.pending = true;
            Map<String, Object> q2 = new LinkedHashMap<>();
            q2.put("sql", "UNLOCK TABLES");
            q2.put("kind", "tx-end");
            q2.put("ask_engine", true);
            Map<String, Object> a3 = query(s, 3, fakeConn(true, new HashMap<>(), answers("sql:SELECT @@autocommit", 0L)), q2,
                "mysql", dl);
            check(a3.get("tx_open") == null && s.pending, "UNLOCK 모름이면 실행 전 값");
            s.pending = false;
            check(query(s, 4, fakeConn(true, new HashMap<>(), answers("sql:SELECT @@autocommit", 0L)), q2, "mysql", dl)
                .containsKey("tx_open") && !s.pending, "UNLOCK 모름 — 실행 전 거짓");
            s.pending = true;
            Map<String, Object> q3 = new LinkedHashMap<>();
            q3.put("sql", "CALL p()");
            q3.put("kind", "write");
            Map<String, Object> a5 = query(s, 5, fakeConn(true, new HashMap<>(), answers("sql:SELECT @@autocommit", 1L)), q3,
                "mariadb", dl);
            check(Boolean.TRUE.equals(a5.get("autocommit_reset")) && Boolean.TRUE.equals(a5.get("committed_before"))
                && Boolean.TRUE.equals(a5.get("was_pending")) && !s.pending, "CALL 안 SET autocommit=1 — 다시 끔·앞선 변경 커밋됨");
            Map<String, Integer> kr = new HashMap<>();
            Map<String, Object> q4 = new LinkedHashMap<>();
            q4.put("sql", "SELECT 1");
            q4.put("kind", "read");
            s.pending = false;
            query(s, 6, fakeConn(true, kr, answers("getAutoCommit0", true)), q4, "postgresql", dl);
            check(kr.getOrDefault("getAutoCommit0", 0) == 0, "read 는 autocommit 을 보지 않는다");
            Map<String, Integer> kp = new HashMap<>();
            Map<String, Object> q5 = new LinkedHashMap<>();
            q5.put("sql", "SET search_path = x");
            q5.put("kind", "session");
            s.pending = false;
            query(s, 7, fakeConn(true, kp), q5, "postgresql", dl);
            check(kp.getOrDefault("commit0", 0) == 1 && !s.pending, "PG session 은 반영 대기 없으면 commit");
            Map<String, Integer> kp2 = new HashMap<>();
            s.pending = true;
            query(s, 8, fakeConn(true, kp2), q5, "postgresql", dl);
            check(kp2.getOrDefault("commit0", 0) == 0 && s.pending, "PG session 은 반영 대기면 commit 하지 않는다");
            // 쓰기는 됐는데 autocommit 탐침이 던진다(취소의 KILL QUERY 가 탐침을 끊음, MySQL 계열) — 성공·반영 대기·경고
            Map<String, Object> q6 = new LinkedHashMap<>();
            q6.put("sql", "UPDATE t SET a = 1");
            q6.put("kind", "write");
            s.pending = false;
            Map<String, Object> a9 = query(s, 9, fakeConn(true, new HashMap<>(), answers("sql:SELECT @@autocommit",
                new SQLException("Query execution was interrupted", "70100", 1317))), q6, "mysql", dl);
            check(s.pending && a9.containsKey("count") && !a9.containsKey("autocommit_reset")
                && ((List<?>) a9.get("warnings")).contains(AUTOCOMMIT_PROBE_FAILED),
                "mysql autocommit 탐침 실패 — 쓰기 성공·반영 대기·경고");
            s.pending = false;
            boolean threw08 = false;
            try {
                query(s, 10, fakeConn(true, new HashMap<>(), answers("sql:SELECT @@autocommit",
                    new SQLException("Communications link failure", "08S01"))), q6, "mariadb", dl);
            } catch (SQLException e) {
                threw08 = "08S01".equals(e.getSQLState());
            }
            check(threw08, "mariadb autocommit 탐침 08xxx 는 그대로 던진다");
        } catch (Exception e) {
            check(false, "query 가 던졌다: " + e);
        }
        // 연결 잃음·commit·rollback 답(Task 2 리뷰 고침)
        Map<String, Object> conn = new LinkedHashMap<>();
        conn.put("url", "jdbc:x");
        conn.put("engine", "postgresql");
        Map<String, Object> req = new LinkedHashMap<>();
        req.put("conn", conn);
        s.pending = true;
        s.conn = fakeConn(true, new HashMap<>(), answers("isClosed0", true));
        s.print = fingerprint(conn);
        boolean lost = false;
        try {
            connect(s, req, System.currentTimeMillis() + 30_000);
        } catch (Refused e) {
            lost = e.rolledBack;
        } catch (Exception e) {
            lost = false;
        }
        check(lost && s.conn == null && !s.pending, "끊긴 연결의 반영 대기는 rolled_back 오류로 알린다");
        s.pending = false;
        Map<String, Object> rb1 = rollback(s, System.currentTimeMillis() + 30_000);
        s.pending = true;
        Map<String, Object> rb2 = rollback(s, System.currentTimeMillis() + 30_000);
        check(Boolean.FALSE.equals(rb1.get("rolled_back")) && Boolean.TRUE.equals(rb2.get("was_pending"))
            && Boolean.TRUE.equals(rb2.get("rolled_back")) && !s.pending, "연결 없는 rollback 은 반영 대기를 숨기지 않는다");
        s.pending = false;
        s.conn = fakeConn(true, new HashMap<>(), answers("rollback0", new SQLException("x", "08006")));
        Map<String, Object> rb3 = rollback(s, System.currentTimeMillis() + 30_000);
        check(Boolean.FALSE.equals(rb3.get("rolled_back")) && s.conn == null, "rollback 실패 — 반영 대기가 없었으면 rolled_back 거짓");
        s.pending = true;
        boolean refused = false;
        try {
            commit(s, System.currentTimeMillis() + 30_000);
        } catch (Refused e) {
            refused = e.rolledBack;
        }
        check(refused && !s.pending, "연결 없는 반영 대기 commit 은 커밋했다고 하지 않는다");
        s.exec.shutdown();
    }

    static Object fakeDefault(Class<?> t) {
        if (t == boolean.class) {
            return false;
        }
        if (t == int.class) {
            return 0;
        }
        if (t == long.class) {
            return 0L;
        }
        return t == String.class ? "fake" : null;
    }

    static void selftestCell() {
        try {
            Map<String, Integer> k1 = new HashMap<>();
            Cell c1 = cellUpdate(fakeConn(true, k1), () -> 1);
            check(c1.count == 1 && c1.undone == null && c1.error == null && k1.getOrDefault("releaseSavepoint1", 0) == 1
                && k1.getOrDefault("rollback0", 0) == 0 && k1.getOrDefault("rollback1", 0) == 0, "셀 1행");
            Map<String, Integer> k2 = new HashMap<>();
            Cell c2 = cellUpdate(fakeConn(true, k2), () -> 0);
            check(c2.count == 0 && "savepoint".equals(c2.undone) && k2.getOrDefault("rollback1", 0) == 1
                && k2.getOrDefault("rollback0", 0) == 0, "셀 0행은 savepoint 로");
            Map<String, Integer> k3 = new HashMap<>();
            Cell c3 = cellUpdate(fakeConn(false, k3), () -> 0);
            check(c3.count == 0 && "all".equals(c3.undone) && k3.getOrDefault("rollback0", 0) == 1
                && k3.getOrDefault("rollback1", 0) == 0, "savepoint 없으면 전체 롤백");
            Map<String, Integer> k4 = new HashMap<>();
            Cell c4 = cellUpdate(fakeConn(true, k4), () -> {
                throw new SQLException("x", "22001");
            });
            check("savepoint".equals(c4.undone) && c4.error != null && "22001".equals(c4.error.getSQLState())
                && k4.getOrDefault("rollback1", 0) == 1 && k4.getOrDefault("rollback0", 0) == 0, "셀 오류는 savepoint 로");
            Map<String, Integer> k5 = new HashMap<>();
            Cell c5 = cellUpdate(fakeConn(true, k5), () -> 3);
            check(c5.count == 3 && "savepoint".equals(c5.undone), "셀 여러 행");
            for (String state : new String[] {"40001", "08006"}) {
                Map<String, Integer> k6 = new HashMap<>();
                boolean threw = false;
                try {
                    cellUpdate(fakeConn(true, k6), () -> {
                        throw new SQLException("y", state);
                    });
                } catch (SQLException e) {
                    threw = state.equals(e.getSQLState());
                }
                check(threw && k6.getOrDefault("rollback1", 0) == 0 && k6.getOrDefault("rollback0", 0) == 0,
                    "셀 " + state + " 은 그대로 던진다");
            }
        } catch (SQLException e) {
            check(false, "cellUpdate 가 던졌다: " + e);
        }
        Map<String, Integer> pc = new HashMap<>();
        PreparedStatement ps = (PreparedStatement) Proxy.newProxyInstance(DbBridge.class.getClassLoader(),
            new Class<?>[] {PreparedStatement.class}, (p, m, a) -> {
                pc.merge(m.getName(), 1, Integer::sum);
                if ("setTimestamp".equals(m.getName())) {
                    check(Timestamp.valueOf("2026-12-10 00:00:00").equals(a[1]), "10자 시각은 그날 00:00");
                }
                if ("setObject".equals(m.getName())) {
                    check(LocalTime.of(12, 34, 56, 789_000_000).equals(a[1]), "소수 초 TIME 은 나노초를 지닌 LocalTime");
                }
                if ("setTime".equals(m.getName())) {
                    check(Time.valueOf("08:30:15").equals(a[1]), "소수 초 없는 TIME 은 전과 같은 setTime");
                }
                return fakeDefault(m.getReturnType());
            });
        boolean bad = false;
        try {
            bind(ps, 1, Types.DATE, "2026-1-2");
        } catch (Bad e) {
            bad = e.getMessage().contains("DATE") && e.getMessage().contains("2026-1-2");
        } catch (SQLException e) {
            bad = false;
        }
        check(bad, "DATE 꼴이 아니면 Bad");
        try {
            bind(ps, 1, Types.TIMESTAMP, "2026-12-10");
            bind(ps, 2, Types.INTEGER, null);
            bind(ps, 3, Types.BOOLEAN, "t");
            bind(ps, 4, Types.CLOB, "긴 글");
            bind(ps, 5, Types.TIME, "12:34:56.789");
            bind(ps, 6, Types.TIME, "08:30:15");
        } catch (Bad | SQLException e) {
            check(false, "bind 가 던졌다: " + e);
        }
        check(pc.getOrDefault("setTimestamp", 0) == 1 && pc.getOrDefault("setNull", 0) == 1
            && pc.getOrDefault("setBoolean", 0) == 1 && pc.getOrDefault("setCharacterStream", 0) == 1
            && pc.getOrDefault("setObject", 0) == 1 && pc.getOrDefault("setTime", 0) == 1, "bind 갈래");
        boolean badBool = false;
        try {
            bind(ps, 1, Types.BIT, "yes");
        } catch (Bad e) {
            badBool = true;
        } catch (SQLException e) {
            badBool = false;
        }
        check(badBool, "참거짓 꼴이 아니면 Bad");
    }
}
