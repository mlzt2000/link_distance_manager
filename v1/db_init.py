"""
Database initialization script for SQLite.
Creates all necessary tables and views.
"""
import sqlite3
from datetime import datetime


def init_database(db_path: str = "bus_network.db"):
    """Initialize the SQLite database with all required tables and views."""
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    
    try:
        # 1. Change Requests Table (Staging)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS MASTERLIST_TEST_CHANGE_REQUESTS (
                REQUEST_ID TEXT PRIMARY KEY,
                REQUEST_TYPE TEXT NOT NULL,
                STATUS TEXT NOT NULL,
                PAYLOAD TEXT NOT NULL,
                CREATED_BY TEXT NOT NULL,
                CREATED_AT TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                EFFECTIVE_DATE DATE NOT NULL
            )
        """)
        
        # 2. Network Links Table (SCD Type 2)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS MASTERLIST_TEST_NETWORK_LINKS (
                LINK_ID TEXT PRIMARY KEY,
                START_NODE TEXT NOT NULL,
                END_NODE TEXT NOT NULL,
                DISTANCE_KM REAL NOT NULL,
                VALID_FROM TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                VALID_TO TIMESTAMP,
                VERSION_ID TEXT,
                CREATED_BY TEXT,
                CHANGE_REASON TEXT
            )
        """)
        
        # 3. Bus Stops Table (SCD Type 2)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS MASTERLIST_TEST_BUS_STOPS (
                STOP_UID TEXT PRIMARY KEY,
                STOP_CODE TEXT NOT NULL,
                ROAD_NAME TEXT,
                LATITUDE REAL,
                LONGITUDE REAL,
                DESCRIPTION TEXT,
                VALID_FROM TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                VALID_TO TIMESTAMP,
                VERSION_ID TEXT,
                CREATED_BY TEXT,
                CHANGE_REASON TEXT
            )
        """)
        
        # 4. Marker Mapping Table (for BST validation)
        # This was originally from an external Snowflake table (PLAP.PLAP_VIEW_BIS.V_Q_BUS_STOP)
        # You can populate this manually or import from Excel/CSV
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS MARKER_MAPPING (
                MARKER_ID TEXT PRIMARY KEY,
                STOP_CODE TEXT NOT NULL,
                STOP_NAME TEXT
            )
        """)
        
        # Create indexes for better performance
        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_links_start_end 
            ON MASTERLIST_TEST_NETWORK_LINKS(START_NODE, END_NODE)
        """)
        
        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_links_valid_to 
            ON MASTERLIST_TEST_NETWORK_LINKS(VALID_TO)
        """)
        
        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_stops_code 
            ON MASTERLIST_TEST_BUS_STOPS(STOP_CODE)
        """)
        
        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_stops_valid_to 
            ON MASTERLIST_TEST_BUS_STOPS(VALID_TO)
        """)
        
        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_requests_status 
            ON MASTERLIST_TEST_CHANGE_REQUESTS(STATUS)
        """)
        
        # 5. Create Views for Live Data (active records where VALID_TO IS NULL)
        
        # Drop views if they exist (SQLite doesn't support CREATE OR REPLACE VIEW)
        cursor.execute("DROP VIEW IF EXISTS V_MASTERLIST_TEST_LIVE_LINKS")
        cursor.execute("DROP VIEW IF EXISTS V_MASTERLIST_TEST_LIVE_STOPS")
        
        # Live Links View
        cursor.execute("""
            CREATE VIEW V_MASTERLIST_TEST_LIVE_LINKS AS
            SELECT 
                LINK_ID,
                START_NODE,
                END_NODE,
                DISTANCE_KM,
                VALID_FROM,
                VALID_TO,
                VERSION_ID,
                CREATED_BY,
                CHANGE_REASON
            FROM MASTERLIST_TEST_NETWORK_LINKS
            WHERE VALID_TO IS NULL
        """)
        
        # Live Stops View
        cursor.execute("""
            CREATE VIEW V_MASTERLIST_TEST_LIVE_STOPS AS
            SELECT 
                STOP_UID,
                STOP_CODE,
                ROAD_NAME,
                LATITUDE,
                LONGITUDE,
                DESCRIPTION,
                VALID_FROM,
                VALID_TO,
                VERSION_ID,
                CREATED_BY,
                CHANGE_REASON
            FROM MASTERLIST_TEST_BUS_STOPS
            WHERE VALID_TO IS NULL
        """)
        
        conn.commit()
        print(f"Database initialized successfully at {db_path}")
        
    except Exception as e:
        conn.rollback()
        raise e
    finally:
        conn.close()


if __name__ == "__main__":
    init_database()
