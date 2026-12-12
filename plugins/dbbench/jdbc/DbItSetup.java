import java.io.BufferedReader;
import java.io.FileDescriptor;
import java.io.FileOutputStream;
import java.io.InputStreamReader;
import java.io.OutputStreamWriter;
import java.io.Writer;
import java.nio.charset.StandardCharsets;
import java.sql.Connection;
import java.sql.SQLException;
import java.sql.Statement;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * 엔진 통합 시험(이슈 #20183 Task 10)의 준비 문장을 돌린다 — 콘솔은 부르지 않는다.
 *
 * stdin 한 줄 `{"conn": {...}, "sql": ["…", …]}` 을 읽어 autocommit 을 켠 연결로 차례로 실행하고
 * `{"ok": true}` 또는 `{"ok": false, "message": "…"}` 한 줄을 찍는다. JSON·연결 열기는 같은 classpath 의 DbBridge 것을 쓴다.
 */
public final class DbItSetup {
    static final long LOGIN_MS = 30_000;
    static final int STATEMENT_S = 120;

    private DbItSetup() {
    }

    public static void main(String[] args) throws Exception {
        Writer w = new OutputStreamWriter(new FileOutputStream(FileDescriptor.out), StandardCharsets.UTF_8);
        Map<String, Object> r = new LinkedHashMap<>();
        try {
            BufferedReader in = new BufferedReader(new InputStreamReader(System.in, StandardCharsets.UTF_8));
            String line = in.readLine();
            Object v = line == null ? null : DbBridge.Json.parse(line);
            if (!(v instanceof Map)) {
                throw new DbBridge.Bad("요청 줄을 못 읽었다");
            }
            @SuppressWarnings("unchecked")
            Map<String, Object> req = (Map<String, Object>) v;
            Object sql = req.get("sql");
            if (!(sql instanceof List)) {
                throw new DbBridge.Bad("sql 이 없다");
            }
            DbBridge.loadDrivers();
            try (Connection c = DbBridge.open(DbBridge.map(req, "conn"), LOGIN_MS)) {
                c.setAutoCommit(true);
                int k = 0;
                for (Object one : (List<?>) sql) {
                    k++;
                    if (!(one instanceof String)) {
                        throw new DbBridge.Bad(k + "번째 sql 이 글이 아니다");
                    }
                    try (Statement st = c.createStatement()) {
                        st.setQueryTimeout(STATEMENT_S);
                        st.execute((String) one);
                    } catch (SQLException e) {
                        throw new DbBridge.Bad(k + "번째 문장 실패: " + e.getMessage());
                    }
                }
            }
            r.put("ok", true);
        } catch (DbBridge.Bad e) {
            r.put("ok", false);
            r.put("message", e.getMessage());
        } catch (Exception e) {
            r.put("ok", false);
            r.put("message", e.getClass().getName() + ": " + e.getMessage());
        }
        w.write(DbBridge.Json.write(r));
        w.write('\n');
        w.flush();
        System.exit(Boolean.TRUE.equals(r.get("ok")) ? 0 : 1);
    }
}
