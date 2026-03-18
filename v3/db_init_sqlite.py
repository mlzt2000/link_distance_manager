"""
Initialize SQLite database for v2 Bus Network Manager (local run).
Schema matches database_schema.txt; table names match Snowflake usage (no schema prefix).

Run once before using the app with USE_SQLITE=1, or let the app call init_database() on startup.
"""
import sqlite3
import os

# Default path; can override with SQLITE_DB_PATH
DEFAULT_DB_PATH = os.environ.get("SQLITE_DB_PATH", "bus_network_v2.db")


def init_database(db_path=None) -> None:
    """Create all tables and indexes for the v2 schema. Idempotent (IF NOT EXISTS)."""
    path = db_path or DEFAULT_DB_PATH
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA foreign_keys = ON")
    cur = conn.cursor()

    # BUS_STOPS_HISTORY
    cur.execute("""
        CREATE TABLE IF NOT EXISTS BUS_STOPS_HISTORY (
            BUS_STOP_CODE INTEGER NOT NULL,
            EFFECTIVE_DATE TEXT NOT NULL,
            REPORT_DATE TEXT NOT NULL,
            VERSION_NUM INTEGER NOT NULL,
            DESCRIPTION_OF_CHANGE TEXT,
            MARKER_ID INTEGER,
            BUS_STOP_NAME TEXT,
            ROAD_NAME TEXT,
            LATITUDE REAL,
            LONGITUDE REAL,
            HAS_PIDS INTEGER DEFAULT 0,
            HAS_INDICATOR_LIGHT INTEGER DEFAULT 0,
            UPDATED_BY TEXT,
            UPDATED_TIMESTAMP TEXT DEFAULT (datetime('now')),
            PRIMARY KEY (BUS_STOP_CODE, EFFECTIVE_DATE)
        )
    """)

    # BUS_STOP_LINKS_HISTORY
    cur.execute("""
        CREATE TABLE IF NOT EXISTS BUS_STOP_LINKS_HISTORY (
            START_BUS_STOP_CODE INTEGER NOT NULL,
            END_BUS_STOP_CODE INTEGER NOT NULL,
            EFFECTIVE_DATE TEXT NOT NULL,
            REPORT_DATE TEXT NOT NULL,
            VERSION_NUM INTEGER NOT NULL,
            DESCRIPTION_OF_CHANGE TEXT,
            FARE_DISTANCE_KM REAL,
            PHYSICAL_DISTANCE_KM REAL,
            UPDATED_BY TEXT,
            UPDATED_TIMESTAMP TEXT DEFAULT (datetime('now')),
            PRIMARY KEY (START_BUS_STOP_CODE, END_BUS_STOP_CODE, EFFECTIVE_DATE)
        )
    """)

    # BUS_SERVICES_HISTORY
    cur.execute("""
        CREATE TABLE IF NOT EXISTS BUS_SERVICES_HISTORY (
            SERVICE_INTERNAL_ID TEXT NOT NULL,
            EFFECTIVE_DATE TEXT NOT NULL,
            REPORT_DATE TEXT NOT NULL,
            VERSION_NUM INTEGER NOT NULL,
            DESCRIPTION_OF_CHANGE TEXT,
            SERVICE_NUM INTEGER,
            ACTUAL_SERVICE_NUM TEXT,
            DIRECTION INTEGER,
            VARIANT INTEGER,
            OPERATOR_ID INTEGER,
            PACKAGE_ID INTEGER,
            IS_SERVICE_ACTIVE INTEGER DEFAULT 1,
            UPDATED_BY TEXT,
            UPDATED_TIMESTAMP TEXT DEFAULT (datetime('now')),
            PRIMARY KEY (SERVICE_INTERNAL_ID, EFFECTIVE_DATE)
        )
    """)

    # SERVICE_ROUTE_HISTORY
    cur.execute("""
        CREATE TABLE IF NOT EXISTS SERVICE_ROUTE_HISTORY (
            SERVICE_INTERNAL_ID TEXT NOT NULL,
            SEQUENCE_NUM INTEGER NOT NULL,
            EFFECTIVE_DATE TEXT NOT NULL,
            REPORT_DATE TEXT,
            DESCRIPTION_OF_CHANGE TEXT,
            VERSION_NUM INTEGER,
            BUS_STOP_CODE INTEGER NOT NULL,
            FARE_STAGE REAL,
            ACTIVE_FLAG INTEGER,
            UPDATED_BY TEXT,
            UPDATED_TIMESTAMP TEXT DEFAULT (datetime('now')),
            PRIMARY KEY (SERVICE_INTERNAL_ID, SEQUENCE_NUM, EFFECTIVE_DATE)
        )
    """)

    # STAGED_RELOCATIONS
    cur.execute("""
        CREATE TABLE IF NOT EXISTS STAGED_RELOCATIONS (
            STAGE_ID TEXT NOT NULL PRIMARY KEY,
            IMPLEMENTATION_DATE TEXT,
            REPORT_DATE TEXT,
            STOP_CODE INTEGER NOT NULL,
            STOP_NAME TEXT,
            ROAD_NAME TEXT,
            STATUS TEXT,
            DISTANCE_CHANGE_RAW TEXT,
            DOWNSTREAM_M REAL,
            LATERAL_M REAL,
            NEW_LATITUDE REAL,
            NEW_LONGITUDE REAL,
            SERVICES_AFFECTED TEXT,
            CURRENT_STOP_NAME TEXT,
            CURRENT_ROAD_NAME TEXT,
            CURRENT_LATITUDE REAL,
            CURRENT_LONGITUDE REAL,
            CURRENT_HAS_PIDS INTEGER,
            CURRENT_HAS_INDICATOR_LIGHT INTEGER,
            CURRENT_MARKER_ID INTEGER,
            STAGED_BY TEXT,
            STAGED_AT TEXT DEFAULT (datetime('now')),
            STATE TEXT DEFAULT 'STAGED',
            STATE_CHANGED_AT TEXT,
            STATE_CHANGED_BY TEXT,
            STATE_NOTES TEXT,
            COMMITTED_REPORT_DATE TEXT,
            END_DATE TEXT
        )
    """)

    # Lightweight migration: ensure END_DATE exists for existing databases
    try:
        cur.execute("PRAGMA table_info(STAGED_RELOCATIONS)")
        columns = [row[1] for row in cur.fetchall()]
        if "END_DATE" not in columns:
            cur.execute("ALTER TABLE STAGED_RELOCATIONS ADD COLUMN END_DATE TEXT")
    except Exception:
        # Best-effort migration; ignore if PRAGMA or ALTER fails
        pass

    # STAGED_REMEASUREMENTS
    cur.execute("""
        CREATE TABLE IF NOT EXISTS STAGED_REMEASUREMENTS (
            STAGE_ID TEXT NOT NULL PRIMARY KEY,
            START_BUS_STOP_CODE INTEGER NOT NULL,
            END_BUS_STOP_CODE INTEGER NOT NULL,
            START_STOP_NAME TEXT,
            END_STOP_NAME TEXT,
            CURRENT_FARE_DIST REAL,
            CURRENT_PHYS_DIST REAL,
            NEW_DISTANCE REAL,
            DISTANCE_CHANGE REAL,
            EFFECTIVE_DATE TEXT,
            REPORT_DATE TEXT,
            DESCRIPTION_OF_CHANGE TEXT,
            STAGED_BY TEXT,
            STAGED_AT TEXT DEFAULT (datetime('now')),
            STATE TEXT DEFAULT 'STAGED',
            STATE_CHANGED_AT TEXT,
            STATE_CHANGED_BY TEXT,
            STATE_NOTES TEXT,
            COMMITTED_REPORT_DATE TEXT
        )
    """)
    # Migration: add DESCRIPTION_OF_CHANGE if table already existed without it
    try:
        cur.execute("ALTER TABLE STAGED_REMEASUREMENTS ADD COLUMN DESCRIPTION_OF_CHANGE TEXT")
    except sqlite3.OperationalError as e:
        if "duplicate column" not in str(e).lower():
            raise

    # STAGED_SERVICE_VARIATIONS
    cur.execute("""
        CREATE TABLE IF NOT EXISTS STAGED_SERVICE_VARIATIONS (
            STAGE_ID TEXT NOT NULL PRIMARY KEY,
            SERVICE_NUM TEXT NOT NULL,
            DIRECTION INTEGER NOT NULL,
            EFFECTIVE_DATE TEXT,
            REPORT_DATE TEXT,
            ROUTE_DATA TEXT,
            STAGED_BY TEXT,
            STAGED_AT TEXT DEFAULT (datetime('now')),
            STATE TEXT DEFAULT 'STAGED',
            STATE_CHANGED_AT TEXT,
            STATE_CHANGED_BY TEXT,
            STATE_NOTES TEXT,
            COMMITTED_REPORT_DATE TEXT
        )
    """)

    # SERVICE_TIMINGS_HISTORY
    cur.execute("""
        CREATE TABLE IF NOT EXISTS SERVICE_TIMINGS_HISTORY (
            SERVICE_INTERNAL_ID TEXT NOT NULL,
            DAY_TYPE TEXT NOT NULL,
            FIRST_BUS_TIME TEXT,
            LAST_BUS_TIME TEXT,
            AM_PEAK_HEADWAY_MIN INTEGER,
            AM_PEAK_HEADWAY_MAX INTEGER,
            AM_OFF_PEAK_HEADWAY_MIN INTEGER,
            AM_OFF_PEAK_HEADWAY_MAX INTEGER,
            PM_PEAK_HEADWAY_MIN INTEGER,
            PM_PEAK_HEADWAY_MAX INTEGER,
            PM_OFF_PEAK_HEADWAY_MIN INTEGER,
            PM_OFF_PEAK_HEADWAY_MAX INTEGER,
            EFFECTIVE_DATE TEXT NOT NULL,
            REPORT_DATE TEXT NOT NULL,
            VERSION_NUM INTEGER NOT NULL,
            DESCRIPTION_OF_CHANGE TEXT,
            UPDATED_BY TEXT,
            UPDATED_TIMESTAMP TEXT DEFAULT (datetime('now')),
            PRIMARY KEY (SERVICE_INTERNAL_ID, DAY_TYPE, EFFECTIVE_DATE, VERSION_NUM)
        )
    """)

    # APP_USERS (account management: login and roles)
    cur.execute("DROP TABLE IF EXISTS APP_USERS")
    cur.execute("""
        CREATE TABLE IF NOT EXISTS APP_USERS (
            USERNAME TEXT NOT NULL PRIMARY KEY,
            PASSWORD_HASH TEXT NOT NULL,
            ROLE TEXT NOT NULL CHECK (ROLE IN ('viewer', 'editor', 'manager', 'admin')),
            CREATED_AT TEXT DEFAULT (datetime('now')),
            CREATED_BY TEXT,
            IS_ACTIVE INTEGER DEFAULT 1
        )
    """)

    # STAGED_STOP_LOCATION_UPDATES
    cur.execute("""
        CREATE TABLE IF NOT EXISTS STAGED_STOP_LOCATION_UPDATES (
            STAGE_ID TEXT NOT NULL PRIMARY KEY,
            STOP_CODE INTEGER NOT NULL,
            CURRENT_STOP_NAME TEXT,
            CURRENT_ROAD_NAME TEXT,
            CURRENT_LATITUDE REAL,
            CURRENT_LONGITUDE REAL,
            NEW_LATITUDE REAL,
            NEW_LONGITUDE REAL,
            EFFECTIVE_DATE TEXT,
            REPORT_DATE TEXT,
            STAGED_BY TEXT,
            STAGED_AT TEXT DEFAULT (datetime('now')),
            STATE TEXT DEFAULT 'STAGED',
            STATE_CHANGED_AT TEXT,
            STATE_CHANGED_BY TEXT,
            STATE_NOTES TEXT,
            COMMITTED_REPORT_DATE TEXT
        )
    """)

    # Indexes for common filters
    for table, cols in [
        ("BUS_STOPS_HISTORY", "REPORT_DATE"),
        ("BUS_STOP_LINKS_HISTORY", "REPORT_DATE"),
        ("BUS_SERVICES_HISTORY", "REPORT_DATE"),
        ("SERVICE_ROUTE_HISTORY", "REPORT_DATE"),
        ("SERVICE_TIMINGS_HISTORY", "REPORT_DATE"),
    ]:
        cur.execute(
            f"CREATE INDEX IF NOT EXISTS idx_{table}_{cols} ON {table}({cols})"
        )

    # Seed default admin if no users exist (change default password after first login)
    cur.execute("SELECT COUNT(*) FROM APP_USERS")
    if cur.fetchone()[0] == 0:
        try:
            from auth import hash_password
            default_hash = hash_password("admin123")
            cur.execute(
                "INSERT INTO APP_USERS (USERNAME, PASSWORD_HASH, ROLE) VALUES (?, ?, ?)",
                ("admin", default_hash, "admin"),
            )
        except Exception:
            # If passlib not installed or hash fails, skip seed; admin can be added later
            pass

    conn.commit()
    conn.close()


if __name__ == "__main__":
    init_database()
    print(f"Database initialized at {DEFAULT_DB_PATH}")
