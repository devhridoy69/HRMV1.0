import hashlib
import json
import os
import sqlite3
import sys
import threading
import time
import uuid
import webbrowser
from datetime import datetime, date
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

if getattr(sys, "frozen", False):
    APP_DIR = os.path.dirname(sys.executable)
    STATIC_DIR = sys._MEIPASS
else:
    APP_DIR = os.path.dirname(os.path.abspath(__file__))
    STATIC_DIR = APP_DIR

DB_PATH = os.path.join(APP_DIR, "hrm_local.db")
PORT = 8765


def get_db():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db():
    conn = get_db()
    cur = conn.cursor()
    cur.executescript(
        """
        CREATE TABLE IF NOT EXISTS departments (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL UNIQUE
        );

        CREATE TABLE IF NOT EXISTS employees (
            id TEXT PRIMARY KEY,
            full_name TEXT NOT NULL,
            fingerprint_id TEXT NOT NULL UNIQUE,
            department_id TEXT REFERENCES departments(id) ON DELETE SET NULL,
            designation TEXT DEFAULT '',
            phone TEXT DEFAULT '',
            join_date TEXT NOT NULL,
            monthly_salary REAL DEFAULT 0,
            status TEXT DEFAULT 'Active'
        );

        CREATE TABLE IF NOT EXISTS attendance (
            id TEXT PRIMARY KEY,
            employee_id TEXT NOT NULL REFERENCES employees(id) ON DELETE CASCADE,
            log_date TEXT NOT NULL,
            check_in TEXT,
            check_out TEXT,
            worked_minutes INTEGER,
            status TEXT DEFAULT 'Present',
            source TEXT DEFAULT 'device',
            UNIQUE(employee_id, log_date)
        );

        CREATE TABLE IF NOT EXISTS roster (
            id TEXT PRIMARY KEY,
            employee_id TEXT NOT NULL REFERENCES employees(id) ON DELETE CASCADE,
            day_of_week INTEGER NOT NULL,
            shift_type TEXT DEFAULT 'Day',
            start_time TEXT,
            end_time TEXT,
            overnight INTEGER DEFAULT 0,
            UNIQUE(employee_id, day_of_week)
        );

        CREATE TABLE IF NOT EXISTS payroll (
            id TEXT PRIMARY KEY,
            employee_id TEXT NOT NULL REFERENCES employees(id) ON DELETE CASCADE,
            period_month INTEGER NOT NULL,
            period_year INTEGER NOT NULL,
            base_salary REAL DEFAULT 0,
            present_days INTEGER DEFAULT 0,
            absent_days INTEGER DEFAULT 0,
            deduction REAL DEFAULT 0,
            advance_deduction REAL DEFAULT 0,
            meal_deduction REAL DEFAULT 0,
            medical_deduction REAL DEFAULT 0,
            net_pay REAL DEFAULT 0,
            status TEXT DEFAULT 'Pending',
            UNIQUE(employee_id, period_month, period_year)
        );

        CREATE TABLE IF NOT EXISTS leave_requests (
            id TEXT PRIMARY KEY,
            employee_id TEXT NOT NULL REFERENCES employees(id) ON DELETE CASCADE,
            leave_type TEXT NOT NULL,
            from_date TEXT NOT NULL,
            to_date TEXT NOT NULL,
            days INTEGER NOT NULL,
            status TEXT DEFAULT 'Pending',
            reason TEXT DEFAULT ''
        );

        CREATE TABLE IF NOT EXISTS holidays (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            holiday_date TEXT NOT NULL UNIQUE,
            holiday_type TEXT DEFAULT 'National',
            description TEXT DEFAULT ''
        );

        CREATE TABLE IF NOT EXISTS advances (
            id TEXT PRIMARY KEY,
            employee_id TEXT NOT NULL REFERENCES employees(id) ON DELETE CASCADE,
            amount REAL NOT NULL,
            date_given TEXT NOT NULL,
            reason TEXT DEFAULT '',
            status TEXT DEFAULT 'Pending',
            deduct_from_month INTEGER,
            deduct_from_year INTEGER
        );

        CREATE TABLE IF NOT EXISTS meal_bills (
            id TEXT PRIMARY KEY,
            employee_id TEXT NOT NULL REFERENCES employees(id) ON DELETE CASCADE,
            amount REAL NOT NULL,
            bill_date TEXT NOT NULL,
            description TEXT DEFAULT '',
            status TEXT DEFAULT 'Unpaid'
        );

        CREATE TABLE IF NOT EXISTS medical_bills (
            id TEXT PRIMARY KEY,
            employee_id TEXT NOT NULL REFERENCES employees(id) ON DELETE CASCADE,
            amount REAL NOT NULL,
            bill_date TEXT NOT NULL,
            description TEXT DEFAULT '',
            status TEXT DEFAULT 'Unpaid'
        );

        CREATE TABLE IF NOT EXISTS settings (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            device_ip TEXT DEFAULT '',
            device_port INTEGER DEFAULT 4370,
            device_model TEXT DEFAULT '',
            office_start_time TEXT DEFAULT '09:00',
            late_grace_minutes INTEGER DEFAULT 15,
            working_days_per_month INTEGER DEFAULT 26,
            github_repo TEXT DEFAULT ''
        );

        CREATE TABLE IF NOT EXISTS sync_log (
            id TEXT PRIMARY KEY,
            created_at TEXT NOT NULL,
            status TEXT NOT NULL,
            records INTEGER DEFAULT 0,
            message TEXT DEFAULT ''
        );

        CREATE TABLE IF NOT EXISTS users (
            id TEXT PRIMARY KEY,
            email TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            role TEXT DEFAULT 'admin'
        );

        INSERT OR IGNORE INTO settings (id, device_ip, device_port, office_start_time, late_grace_minutes, working_days_per_month)
        VALUES (1, '', 4370, '09:00', 15, 26);
        """
    )
    conn.commit()
    try:
        conn.execute("ALTER TABLE settings ADD COLUMN github_repo TEXT DEFAULT ''")
        conn.commit()
    except Exception:
        pass
    default_hash = hashlib.sha256("admin".encode("utf-8")).hexdigest()
    conn.execute(
        "INSERT OR IGNORE INTO users (id, email, password_hash, role) VALUES (?, ?, ?, ?)",
        ("default-admin", "admin", default_hash, "admin"),
    )
    conn.execute(
        "UPDATE users SET email = 'admin', password_hash = ? WHERE id = 'default-admin' AND email = 'admin@local'",
        (default_hash,),
    )
    conn.commit()
    conn.close()


def sync_zkteco_device():
    now_str = datetime.now().strftime("%H:%M:%S")
    conn = get_db()
    cur = conn.cursor()
    settings = cur.execute("SELECT * FROM settings WHERE id = 1").fetchone()
    if not settings or not settings["device_ip"]:
        print(f"[{now_str}] [SYNC] Skipped — Device IP not configured in Settings.", flush=True)
        conn.close()
        return {"ok": False, "message": "Device IP not configured in Settings."}

    ip = settings["device_ip"].strip()
    port = int(settings["device_port"] or 4370)
    office_start = (settings["office_start_time"] or "09:00")[:5]
    grace_mins = int(settings["late_grace_minutes"] or 15)
    print(f"[{now_str}] [SYNC] Connecting to ZKTeco {ip}:{port}...", flush=True)

    try:
        from zk import ZK
    except ImportError:
        msg = "pyzk is not installed. Run: pip install pyzk"
        cur.execute(
            "INSERT INTO sync_log (id, created_at, status, records, message) VALUES (?, ?, ?, ?, ?)",
            (str(uuid.uuid4()), datetime.now().isoformat(), "error", 0, msg),
        )
        conn.commit()
        conn.close()
        return {"ok": False, "message": msg}

    zk = ZK(ip, port=port, timeout=10, password=0, force_udp=False, ommit_ping=False)
    zk_conn = None
    try:
        zk_conn = zk.connect()
        zk_conn.disable_device()
        attendances = zk_conn.get_attendance() or []
        zk_conn.enable_device()

        emps = cur.execute("SELECT id, full_name, fingerprint_id FROM employees").fetchall()
        emp_by_fp = {str(e["fingerprint_id"]).strip(): (e["id"], e["full_name"]) for e in emps}

        # Group punches by (employee_id, log_date)
        grouped = {}
        emp_names = {}
        for att in attendances:
            uid = str(att.user_id).strip()
            match = emp_by_fp.get(uid)
            if not match:
                continue
            emp_id, emp_name = match
            emp_names[emp_id] = emp_name
            ts = att.timestamp
            log_date = ts.strftime("%Y-%m-%d")
            grouped.setdefault((emp_id, log_date), []).append(ts)

        synced_count = 0
        for (emp_id, log_date), punches in grouped.items():
            punches.sort()
            first_in = punches[0]
            last_out = punches[-1] if len(punches) > 1 else None
            worked_mins = int((last_out - first_in).total_seconds() // 60) if last_out else None

            # Determine Present vs Late
            sh, sm = map(int, office_start.split(":"))
            start_dt = first_in.replace(hour=sh, minute=sm, second=0, microsecond=0)
            late_cutoff_mins = (first_in - start_dt).total_seconds() / 60
            status = "Late" if late_cutoff_mins > grace_mins else "Present"

            existing = cur.execute(
                "SELECT id, source FROM attendance WHERE employee_id = ? AND log_date = ?",
                (emp_id, log_date),
            ).fetchone()
            if existing and existing["source"] == "manual":
                continue

            cur.execute(
                """
                INSERT INTO attendance (id, employee_id, log_date, check_in, check_out, worked_minutes, status, source)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'device')
                ON CONFLICT(employee_id, log_date) DO UPDATE SET
                    check_in = excluded.check_in,
                    check_out = excluded.check_out,
                    worked_minutes = excluded.worked_minutes,
                    status = excluded.status,
                    source = 'device'
                """,
                (
                    str(uuid.uuid4()),
                    emp_id,
                    log_date,
                    first_in.isoformat(),
                    last_out.isoformat() if last_out else None,
                    worked_mins,
                    status,
                ),
            )
            in_t = first_in.strftime("%I:%M %p")
            out_t = last_out.strftime("%I:%M %p") if last_out else "—"
            print(f"    -> {emp_names.get(emp_id, emp_id)} | {log_date} | In: {in_t} | Out: {out_t} | {status}", flush=True)
            synced_count += 1

        print(f"[{datetime.now().strftime('%H:%M:%S')}] [SYNC] Done: {synced_count} record(s) synced from {ip}.", flush=True)

        cur.execute(
            "INSERT INTO sync_log (id, created_at, status, records, message) VALUES (?, ?, ?, ?, ?)",
            (str(uuid.uuid4()), datetime.now().isoformat(), "success", synced_count, f"Synced {synced_count} record(s) from {ip}"),
        )
        conn.commit()
        conn.close()
        return {"ok": True, "records": synced_count, "message": f"Synced {synced_count} record(s) from {ip}"}
    except Exception as exc:
        msg = str(exc)
        print(f"[{datetime.now().strftime('%H:%M:%S')}] [SYNC] Error: {msg}", flush=True)
        cur.execute(
            "INSERT INTO sync_log (id, created_at, status, records, message) VALUES (?, ?, ?, ?, ?)",
            (str(uuid.uuid4()), datetime.now().isoformat(), "error", 0, msg),
        )
        conn.commit()
        conn.close()
        return {"ok": False, "message": msg}
    finally:
        if zk_conn:
            try:
                zk_conn.disconnect()
            except Exception:
                pass


def background_sync_loop():
    while True:
        time.sleep(120)
        try:
            sync_zkteco_device()
        except Exception:
            pass


def enrich_rows(conn, table, rows):
    if not rows:
        return rows
    # Attach joined department / employee objects to match Supabase select('*, departments(name)') etc.
    if table == "employees":
        depts = {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM departments").fetchall()}
        for r in rows:
            did = r.get("department_id")
            r["departments"] = {"name": depts[did]} if did in depts else None
    elif table in ("attendance", "payroll", "leave_requests"):
        emps = {
            r["id"]: r
            for r in conn.execute("SELECT id, full_name, department_id FROM employees").fetchall()
        }
        depts = {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM departments").fetchall()}
        for r in rows:
            emp = emps.get(r.get("employee_id"))
            if emp:
                did = emp["department_id"]
                r["employees"] = {
                    "full_name": emp["full_name"],
                    "department_id": did,
                    "departments": {"name": depts[did]} if did in depts else None,
                }
            else:
                r["employees"] = None
    return rows


def handle_query(payload):
    table = payload.get("table")
    action = payload.get("action", "select")
    filters = payload.get("filters", [])
    orders = payload.get("orders", [])
    limit = payload.get("limit")
    single = payload.get("single", False)
    data = payload.get("data")
    on_conflict = payload.get("onConflict")

    allowed_tables = {
        "departments", "employees", "attendance", "roster", "payroll",
        "leave_requests", "holidays", "advances", "meal_bills",
        "medical_bills", "settings", "sync_log",
    }
    if table not in allowed_tables:
        return {"data": None, "error": {"message": f"Unknown table: {table}"}}

    conn = get_db()
    cur = conn.cursor()

    def build_where():
        clauses = []
        params = []
        for f in filters:
            col = f["col"]
            op = f["op"]
            val = f.get("val")
            if op == "eq":
                clauses.append(f"{col} = ?")
                params.append(val)
            elif op == "neq":
                clauses.append(f"({col} IS NULL OR {col} != ?)")
                params.append(val)
            elif op == "gte":
                clauses.append(f"{col} >= ?")
                params.append(val)
            elif op == "lte":
                clauses.append(f"{col} <= ?")
                params.append(val)
            elif op == "in":
                vals = val or []
                if not vals:
                    clauses.append("1 = 0")
                else:
                    placeholders = ",".join("?" for _ in vals)
                    clauses.append(f"{col} IN ({placeholders})")
                    params.extend(vals)
            elif op == "is":
                if val is None:
                    clauses.append(f"{col} IS NULL")
                else:
                    clauses.append(f"{col} IS ?")
                    params.append(val)
            elif op == "not":
                if f.get("subOp") == "is" and val is None:
                    clauses.append(f"{col} IS NOT NULL")
        where_sql = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        return where_sql, params

    try:
        if action == "select":
            where_sql, params = build_where()
            order_sql = ""
            if orders:
                order_parts = [f"{o['col']} {'ASC' if o.get('ascending', True) else 'DESC'}" for o in orders]
                order_sql = " ORDER BY " + ", ".join(order_parts)
            limit_sql = f" LIMIT {int(limit)}" if limit else ""
            sql = f"SELECT * FROM {table}{where_sql}{order_sql}{limit_sql}"
            rows = [dict(r) for r in cur.execute(sql, params).fetchall()]
            rows = enrich_rows(conn, table, rows)
            conn.close()
            if single:
                return {"data": rows[0] if rows else None, "error": None}
            return {"data": rows, "error": None}

        elif action in ("insert", "upsert"):
            rows_in = data if isinstance(data, list) else [data]
            inserted = []
            for row in rows_in:
                row = dict(row)
                if table != "settings" and not row.get("id"):
                    row["id"] = str(uuid.uuid4())
                cols = list(row.keys())
                placeholders = ",".join("?" for _ in cols)
                vals = [row[c] for c in cols]
                if action == "upsert" and on_conflict:
                    conflict_cols = [c.strip() for c in on_conflict.split(",")]
                    update_cols = [c for c in cols if c not in conflict_cols and c != "id"]
                    update_sql = ", ".join(f"{c} = excluded.{c}" for c in update_cols)
                    sql = f"INSERT INTO {table} ({','.join(cols)}) VALUES ({placeholders}) ON CONFLICT({','.join(conflict_cols)}) DO UPDATE SET {update_sql}"
                else:
                    sql = f"INSERT INTO {table} ({','.join(cols)}) VALUES ({placeholders})"
                cur.execute(sql, vals)
                inserted.append(row)
            conn.commit()
            conn.close()
            return {"data": inserted[0] if single and inserted else inserted, "error": None}

        elif action == "update":
            where_sql, params = build_where()
            sets = [f"{k} = ?" for k in data.keys()]
            vals = list(data.values()) + params
            sql = f"UPDATE {table} SET {', '.join(sets)}{where_sql}"
            cur.execute(sql, vals)
            conn.commit()
            if single:
                rows = [dict(r) for r in cur.execute(f"SELECT * FROM {table}{where_sql}", params).fetchall()]
                conn.close()
                return {"data": rows[0] if rows else None, "error": None}
            conn.close()
            return {"data": [], "error": None}

        elif action == "delete":
            where_sql, params = build_where()
            cur.execute(f"DELETE FROM {table}{where_sql}", params)
            conn.commit()
            conn.close()
            return {"data": [], "error": None}

        conn.close()
        return {"data": None, "error": {"message": f"Unsupported action: {action}"}}
    except Exception as exc:
        conn.close()
        return {"data": None, "error": {"message": str(exc)}}


def get_local_version():
    for folder in (APP_DIR, STATIC_DIR):
        vp = os.path.join(folder, "version.json")
        if os.path.exists(vp):
            try:
                with open(vp, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                pass
    return {"version": "1.0.0", "notes": ""}


def get_github_repo():
    conn = get_db()
    row = conn.execute("SELECT github_repo FROM settings WHERE id = 1").fetchone()
    conn.close()
    return (row["github_repo"] or "").strip() if row else ""


def check_github_update():
    repo = get_github_repo()
    local = get_local_version()
    if not repo or "/" not in repo:
        return {"update_available": False, "local_version": local.get("version", "1.0.0"), "configured": False}
    import urllib.request
    url = f"https://raw.githubusercontent.com/{repo}/main/version.json"
    try:
        req = urllib.request.Request(url, headers={"Cache-Control": "no-cache"})
        with urllib.request.urlopen(req, timeout=6) as resp:
            remote = json.loads(resp.read().decode("utf-8"))
        local_v = str(local.get("version", "1.0.0")).strip()
        remote_v = str(remote.get("version", local_v)).strip()
        return {
            "update_available": remote_v != local_v,
            "local_version": local_v,
            "remote_version": remote_v,
            "notes": remote.get("notes", ""),
            "configured": True,
        }
    except Exception as exc:
        return {"update_available": False, "local_version": local.get("version", "1.0.0"), "error": str(exc), "configured": True}


def apply_github_update():
    repo = get_github_repo()
    if not repo or "/" not in repo:
        return {"ok": False, "message": "GitHub repository not configured in Settings."}
    import urllib.request
    try:
        for fname in ("index.html", "version.json"):
            url = f"https://raw.githubusercontent.com/{repo}/main/{fname}"
            req = urllib.request.Request(url, headers={"Cache-Control": "no-cache"})
            with urllib.request.urlopen(req, timeout=15) as resp:
                content = resp.read()
            target = os.path.join(APP_DIR, fname)
            with open(target, "wb") as f:
                f.write(content)
        new_ver = get_local_version().get("version", "latest")
        return {"ok": True, "version": new_ver, "message": f"Updated to v{new_ver}. Reloading..."}
    except Exception as exc:
        return {"ok": False, "message": str(exc)}


class HRMHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=STATIC_DIR, **kwargs)

    def translate_path(self, path):
        clean = urlparse(path).path.lstrip("/") or "index.html"
        override = os.path.join(APP_DIR, clean)
        if os.path.isfile(override):
            return override
        return super().translate_path(path)

    def _send_json(self, obj, code=200):
        body = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path == "/api/check-update":
            self._send_json(check_github_update())
            return
        return super().do_GET()

    def do_POST(self):
        parsed = urlparse(self.path)
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            payload = json.loads(raw.decode("utf-8"))
        except Exception:
            payload = {}

        if parsed.path == "/api/query":
            self._send_json(handle_query(payload))
            return

        if parsed.path == "/api/sync-zkteco":
            self._send_json(sync_zkteco_device())
            return

        if parsed.path == "/api/apply-update":
            self._send_json(apply_github_update())
            return

        if parsed.path == "/api/auth/login":
            email = (payload.get("email") or "").strip().lower()
            pw = payload.get("password") or ""
            pw_hash = hashlib.sha256(pw.encode("utf-8")).hexdigest()
            conn = get_db()
            row = conn.execute("SELECT id, email, role FROM users WHERE lower(email) = ? AND password_hash = ?", (email, pw_hash)).fetchone()
            conn.close()
            if row:
                self._send_json({"ok": True, "user": {"id": row["id"], "email": row["email"], "role": row["role"]}})
            else:
                self._send_json({"ok": False, "message": "Incorrect email or password."})
            return

        if parsed.path == "/api/auth/change-password":
            email = (payload.get("email") or "admin").strip().lower()
            new_email = (payload.get("new_email") or email).strip()
            current_pw = payload.get("current_password") or ""
            new_pw = payload.get("new_password") or ""
            if not new_email:
                self._send_json({"ok": False, "message": "Username cannot be empty."})
                return
            if new_pw and len(new_pw) < 4:
                self._send_json({"ok": False, "message": "New password must be at least 4 characters."})
                return
            cur_hash = hashlib.sha256(current_pw.encode("utf-8")).hexdigest()
            conn = get_db()
            row = conn.execute("SELECT id, password_hash FROM users WHERE lower(email) = ? AND password_hash = ?", (email, cur_hash)).fetchone()
            if not row:
                conn.close()
                self._send_json({"ok": False, "message": "Current password is incorrect."})
                return
            final_hash = hashlib.sha256(new_pw.encode("utf-8")).hexdigest() if new_pw else row["password_hash"]
            conn.execute("UPDATE users SET email = ?, password_hash = ? WHERE id = ?", (new_email, final_hash, row["id"]))
            conn.commit()
            conn.close()
            self._send_json({"ok": True, "email": new_email, "message": "Account credentials updated."})
            return

        self._send_json({"error": "Not found"}, code=404)


def get_lan_ip():
    import socket
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


if __name__ == "__main__":
    init_db()
    t = threading.Thread(target=background_sync_loop, daemon=True)
    t.start()
    lan_ip = get_lan_ip()
    local_url = f"http://localhost:{PORT}/index.html"
    lan_url = f"http://{lan_ip}:{PORT}/index.html"
    print(f"HR Management Server running!")
    print(f"  This PC : {local_url}")
    print(f"  Other PCs (same office network): {lan_url}")
    print(f"  SQLite database: {DB_PATH}")
    print(f"  Auto-sync: Every 2 minutes")
    threading.Timer(0.8, lambda: webbrowser.open(local_url)).start()
    ThreadingHTTPServer(("0.0.0.0", PORT), HRMHandler).serve_forever()
