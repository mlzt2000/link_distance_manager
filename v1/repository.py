import json
import pandas as pd
import uuid
import sqlite3
from datetime import datetime
from typing import Optional
from models import RelocationPayload, RemeasurePayload, NewLinkPayload, NewStopPayload


class SQLiteRepo:
    def __init__(self, db_path: str = "bus_network.db"):
        self.db_path = db_path
        self._init_db_if_needed()
    
    def _get_conn(self):
        """Get a database connection."""
        return sqlite3.connect(self.db_path)
    
    def _init_db_if_needed(self):
        """Initialize database if it doesn't exist or tables are missing."""
        import os
        # Always try to initialize - init_database uses CREATE TABLE IF NOT EXISTS
        # so it's safe to call multiple times
        try:
            from db_init import init_database
            init_database(self.db_path)
        except Exception as e:
            # If initialization fails, let it fail on first query
            pass

    # --- READS ---
    
    def get_live_links(self) -> pd.DataFrame:
        """Fetches currently active links."""
        conn = self._get_conn()
        try:
            df = pd.read_sql_query(
                "SELECT * FROM V_MASTERLIST_TEST_LIVE_LINKS",
                conn
            )
            return df
        finally:
            conn.close()

    def get_live_stops(self) -> pd.DataFrame:
        conn = self._get_conn()
        try:
            df = pd.read_sql_query(
                "SELECT * FROM V_MASTERLIST_TEST_LIVE_STOPS",
                conn
            )
            return df
        finally:
            conn.close()

    def get_links_connected_to(self, stop_code: str) -> pd.DataFrame:
        """Finds links where the stop is either start or end."""
        df = self.get_live_links()
        return df[(df['START_NODE'] == stop_code) | (df['END_NODE'] == stop_code)].copy()

    def get_pending_requests(self) -> pd.DataFrame:
        """Fetches pending staging rows."""
        conn = self._get_conn()
        try:
            df = pd.read_sql_query(
                "SELECT * FROM MASTERLIST_TEST_CHANGE_REQUESTS WHERE STATUS = 'PENDING'",
                conn
            )
            return df
        finally:
            conn.close()

    # --- WRITES (STAGING) ---
        
    def stage_request(self, req_type: str, payload: dict, user: str, eff_date):
        """Inserts JSON payload into staging."""
        conn = self._get_conn()
        try:
            request_id = str(uuid.uuid4())
            payload_json = json.dumps(payload)
            
            # Convert eff_date to string if it's a date object
            if hasattr(eff_date, 'strftime'):
                eff_date_str = eff_date.strftime('%Y-%m-%d')
            else:
                eff_date_str = str(eff_date)
            
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO MASTERLIST_TEST_CHANGE_REQUESTS 
                (REQUEST_ID, REQUEST_TYPE, STATUS, PAYLOAD, CREATED_BY, EFFECTIVE_DATE)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (request_id, req_type, 'PENDING', payload_json, user, eff_date_str))
            conn.commit()
        finally:
            conn.close()

    def delete_requests(self, request_ids: list):
        if not request_ids: return
        conn = self._get_conn()
        try:
            placeholders = ','.join('?' * len(request_ids))
            cursor = conn.cursor()
            cursor.execute(
                f"DELETE FROM MASTERLIST_TEST_CHANGE_REQUESTS WHERE REQUEST_ID IN ({placeholders})",
                request_ids
            )
            conn.commit()
        finally:
            conn.close()

    def update_request(self, request_id: str, payload: dict, user: str, eff_date):
        """Updates an existing staging request."""
        conn = self._get_conn()
        try:
            payload_json = json.dumps(payload)
            
            # Convert eff_date to string if it's a date object
            if hasattr(eff_date, 'strftime'):
                eff_date_str = eff_date.strftime('%Y-%m-%d')
            else:
                eff_date_str = str(eff_date)
            
            cursor = conn.cursor()
            cursor.execute("""
                UPDATE MASTERLIST_TEST_CHANGE_REQUESTS
                SET 
                    PAYLOAD = ?,
                    EFFECTIVE_DATE = ?,
                    CREATED_BY = ?,
                    CREATED_AT = CURRENT_TIMESTAMP
                WHERE REQUEST_ID = ?
            """, (payload_json, eff_date_str, user, request_id))
            conn.commit()
        finally:
            conn.close()
    
    # --- WRITES (COMMIT) ---
    
    def commit_transaction(self, new_links_df: pd.DataFrame, request_ids: list, version_id: str):
        """
        Performs the SCD Type 2 Update:
        1. 'Close' old records (Set VALID_TO = NOW)
        2. Insert new records
        3. Mark requests as COMMITTED
        """
        if new_links_df.empty: return

        conn = self._get_conn()
        cursor = conn.cursor()
        try:
            # 1. Identify IDs to close
            updates = new_links_df[new_links_df['PREV_LINK_ID'].notna()]
            if not updates.empty:
                ids_to_close = updates['PREV_LINK_ID'].tolist()
                placeholders = ','.join('?' * len(ids_to_close))
                cursor.execute(
                    f"UPDATE MASTERLIST_TEST_NETWORK_LINKS SET VALID_TO = CURRENT_TIMESTAMP WHERE LINK_ID IN ({placeholders})",
                    ids_to_close
                )

            # 2. Insert New Rows
            insert_df = new_links_df[[
                "START_NODE", "END_NODE", "DISTANCE_KM", "VERSION_ID", "CREATED_BY", "CHANGE_REASON"
            ]].copy()
            
            # Generate LINK_ID for each new row
            insert_df['LINK_ID'] = [str(uuid.uuid4()) for _ in range(len(insert_df))]
            insert_df['VALID_FROM'] = datetime.now()
            insert_df['VALID_TO'] = None
            
            # Ensure correct column order
            insert_df = insert_df[[
                'LINK_ID', 'START_NODE', 'END_NODE', 'DISTANCE_KM', 
                'VALID_FROM', 'VALID_TO', 'VERSION_ID', 'CREATED_BY', 'CHANGE_REASON'
            ]]
            
            insert_df.to_sql('MASTERLIST_TEST_NETWORK_LINKS', conn, if_exists='append', index=False)

            # 3. Update Request Status
            if request_ids:
                placeholders = ','.join('?' * len(request_ids))
                cursor.execute(
                    f"UPDATE MASTERLIST_TEST_CHANGE_REQUESTS SET STATUS = 'COMMITTED' WHERE REQUEST_ID IN ({placeholders})",
                    request_ids
                )
            
            conn.commit()
        finally:
            conn.close()
        
    def upsert_stops(self, stops_df: pd.DataFrame):
        """Simple upsert for bus stops (SCD Type 1)."""
        if stops_df.empty: return
        conn = self._get_conn()
        try:
            stops_df.to_sql('MASTERLIST_TEST_BUS_STOPS', conn, if_exists='append', index=False)
            conn.commit()
        finally:
            conn.close()

    def commit_stop_changes(self, new_stops_df: pd.DataFrame, request_ids: list, version_id: str):
        """
        SCD Type 2 Commit for Bus Stops.
        """
        if new_stops_df.empty: return

        conn = self._get_conn()
        cursor = conn.cursor()
        try:
            # 1. Close Old Records
            codes_to_update = new_stops_df['STOP_CODE'].unique().tolist()
            
            if codes_to_update:
                placeholders = ','.join('?' * len(codes_to_update))
                cursor.execute(
                    f"UPDATE MASTERLIST_TEST_BUS_STOPS SET VALID_TO = CURRENT_TIMESTAMP WHERE STOP_CODE IN ({placeholders}) AND VALID_TO IS NULL",
                    codes_to_update
                )

            # 2. Insert New Records
            insert_df = new_stops_df[[
                "STOP_CODE", "ROAD_NAME", "LATITUDE", "LONGITUDE", 
                "DESCRIPTION", "VERSION_ID", "CREATED_BY", "CHANGE_REASON"
            ]].copy()
            
            # Generate STOP_UID and set VALID_FROM
            insert_df['STOP_UID'] = [str(uuid.uuid4()) for _ in range(len(insert_df))]
            insert_df['VALID_FROM'] = datetime.now()
            insert_df['VALID_TO'] = None
            
            # Ensure correct column order
            insert_df = insert_df[[
                'STOP_UID', 'STOP_CODE', 'ROAD_NAME', 'LATITUDE', 'LONGITUDE', 
                'DESCRIPTION', 'VALID_FROM', 'VALID_TO', 'VERSION_ID', 'CREATED_BY', 'CHANGE_REASON'
            ]]
            
            insert_df.to_sql('MASTERLIST_TEST_BUS_STOPS', conn, if_exists='append', index=False)

            # 3. Update Request Status
            if request_ids:
                placeholders = ','.join('?' * len(request_ids))
                cursor.execute(
                    f"UPDATE MASTERLIST_TEST_CHANGE_REQUESTS SET STATUS = 'COMMITTED' WHERE REQUEST_ID IN ({placeholders})",
                    request_ids
                )
            
            conn.commit()
        finally:
            conn.close()
            
    # --- HISTORY / CORRECTIONS
    
    def get_committed_request(self, request_id):
        """Fetches a specific committed request by ID."""
        conn = self._get_conn()
        try:
            # Use parameterized query - pandas read_sql_query doesn't support params tuple, use cursor instead
            cursor = conn.cursor()
            cursor.execute(
                "SELECT * FROM MASTERLIST_TEST_CHANGE_REQUESTS WHERE REQUEST_ID = ?",
                (request_id,)
            )
            columns = [desc[0] for desc in cursor.description]
            rows = cursor.fetchall()
            if not rows:
                return pd.DataFrame(columns=columns)
            df = pd.DataFrame(rows, columns=columns)
            return df
        finally:
            conn.close()
    
    def get_recent_commits(self, limit=50):
        """Fetches recent committed changes for the History UI."""
        conn = self._get_conn()
        try:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT REQUEST_ID, REQUEST_TYPE, STATUS, PAYLOAD, EFFECTIVE_DATE, CREATED_BY 
                FROM MASTERLIST_TEST_CHANGE_REQUESTS 
                WHERE STATUS = 'COMMITTED' 
                ORDER BY CREATED_AT DESC 
                LIMIT ?
                """,
                (limit,)
            )
            columns = [desc[0] for desc in cursor.description]
            rows = cursor.fetchall()
            if not rows:
                return pd.DataFrame(columns=columns)
            df = pd.DataFrame(rows, columns=columns)
            return df
        finally:
            conn.close()

    def get_masterlist_snapshot(self, snapshot_date):
        """
        Returns the full Masterlist (Links) as it existed on a specific date.
        Logic: VALID_FROM <= Date AND (VALID_TO > Date OR VALID_TO IS NULL)
        """
        conn = self._get_conn()
        try:
            date_str = snapshot_date.strftime('%Y-%m-%d %H:%M:%S')
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT 
                    START_NODE, END_NODE, DISTANCE_KM, 
                    VALID_FROM, VALID_TO, VERSION_ID, CHANGE_REASON
                FROM MASTERLIST_TEST_NETWORK_LINKS
                WHERE VALID_FROM <= ? 
                AND (VALID_TO > ? OR VALID_TO IS NULL)
                ORDER BY START_NODE, END_NODE
                """,
                (date_str, date_str)
            )
            columns = [desc[0] for desc in cursor.description]
            rows = cursor.fetchall()
            if not rows:
                return pd.DataFrame(columns=columns)
            df = pd.DataFrame(rows, columns=columns)
            return df
        finally:
            conn.close()

    def get_stop_history(self, stop_code):
        """Returns full timeline for a specific bus stop."""
        conn = self._get_conn()
        try:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT 
                    STOP_CODE, ROAD_NAME, LATITUDE, LONGITUDE, DESCRIPTION,
                    VALID_FROM, VALID_TO, VERSION_ID, CHANGE_REASON, CREATED_BY
                FROM MASTERLIST_TEST_BUS_STOPS
                WHERE STOP_CODE = ?
                ORDER BY VALID_FROM DESC
                """,
                (stop_code,)
            )
            columns = [desc[0] for desc in cursor.description]
            rows = cursor.fetchall()
            if not rows:
                return pd.DataFrame(columns=columns)
            df = pd.DataFrame(rows, columns=columns)
            return df
        finally:
            conn.close()

    def get_link_history(self, start_node, end_node):
        """Returns full timeline for a specific link."""
        conn = self._get_conn()
        try:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT 
                    LINK_ID, START_NODE, END_NODE, DISTANCE_KM,
                    VALID_FROM, VALID_TO, VERSION_ID, CHANGE_REASON, CREATED_BY
                FROM MASTERLIST_TEST_NETWORK_LINKS
                WHERE START_NODE = ? AND END_NODE = ?
                ORDER BY VALID_FROM DESC
                """,
                (start_node, end_node)
            )
            columns = [desc[0] for desc in cursor.description]
            rows = cursor.fetchall()
            if not rows:
                return pd.DataFrame(columns=columns)
            df = pd.DataFrame(rows, columns=columns)
            return df
        finally:
            conn.close()
    
    # --- ADMIN / BOOTSTRAP FUNCTIONS ---

    def admin_overwrite_stops(self, df: pd.DataFrame):
        """
        Wipes BUS_STOPS and replaces it with new data.
        """       
        conn = self._get_conn()
        try:
            # 1. Prepare Data
            df = df.copy()
            
            # Generate UUIDs
            df['STOP_UID'] = [str(uuid.uuid4()) for _ in range(len(df))]

            # Set System Columns
            df['VALID_FROM'] = datetime.now()
            df['VALID_TO'] = None
            df['VERSION_ID'] = 'V1_BOOTSTRAP'
            df['CREATED_BY'] = 'ADMIN'
            df['CHANGE_REASON'] = 'Initial Bootstrap from Excel'

            # Ensure input dataframe has the content columns (fill missing with empty string/0)
            if "DESCRIPTION" not in df.columns:
                df["DESCRIPTION"] = ""
            
            # Select Columns to match Database Schema
            target_cols = [
                "STOP_UID", "STOP_CODE", "ROAD_NAME", "LATITUDE", "LONGITUDE", "DESCRIPTION",
                "VALID_FROM", "VALID_TO", "VERSION_ID", "CREATED_BY", "CHANGE_REASON"
            ]
            df_final = df[target_cols].copy()
            
            # Delete all existing records
            cursor = conn.cursor()
            cursor.execute("DELETE FROM MASTERLIST_TEST_BUS_STOPS")
            
            # Insert new records
            df_final.to_sql('MASTERLIST_TEST_BUS_STOPS', conn, if_exists='append', index=False)
            
            conn.commit()
        finally:
            conn.close()
    
    def admin_overwrite_links(self, df: pd.DataFrame, version_note: str):
        """
        Wipes NETWORK_LINKS and replaces it with new data (SCD Type 2 Reset).
        """        
        conn = self._get_conn()
        try:
            df = df.copy()
            
            # Generate UUIDs for the new links
            df['LINK_ID'] = [str(uuid.uuid4()) for _ in range(len(df))]
            
            df['VALID_FROM'] = datetime.now()
            df['VALID_TO'] = None
            df['VERSION_ID'] = 'V1_BOOTSTRAP'
            df['CREATED_BY'] = 'ADMIN'
            df['CHANGE_REASON'] = version_note
            
            # Select only the columns that match the table to avoid errors
            target_cols = [
                "LINK_ID", "START_NODE", "END_NODE", "DISTANCE_KM", 
                "VALID_FROM", "VALID_TO", "VERSION_ID", "CREATED_BY", "CHANGE_REASON"
            ]
            df_final = df[target_cols].copy()

            # Delete all existing records
            cursor = conn.cursor()
            cursor.execute("DELETE FROM MASTERLIST_TEST_NETWORK_LINKS")
            
            # Insert new records
            df_final.to_sql('MASTERLIST_TEST_NETWORK_LINKS', conn, if_exists='append', index=False)
            
            conn.commit()
        finally:
            conn.close()    

    # --- BST Validation

    def get_marker_mapping(self):
        """
        Fetches the Marker ID to Bus Stop Code mapping.
        Handles the logic for finding valid codes for -999 entries later in Python.
        
        Note: This was originally from an external Snowflake table (PLAP.PLAP_VIEW_BIS.V_Q_BUS_STOP).
        For SQLite, this uses the MARKER_MAPPING table which should be populated manually 
        or via import from Excel/CSV.
        """
        conn = self._get_conn()
        try:
            df = pd.read_sql_query(
                "SELECT MARKER_ID, STOP_CODE, STOP_NAME FROM MARKER_MAPPING",
                conn
            )
            # If empty, return empty DataFrame with correct columns
            if df.empty:
                return pd.DataFrame(columns=['MARKER_ID', 'STOP_CODE', 'STOP_NAME'])
            return df
        finally:
            conn.close()
        