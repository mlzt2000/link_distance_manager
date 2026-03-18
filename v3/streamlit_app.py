import streamlit as st

import base64
import io
import json
import math
import pandas as pd
import re
import uuid
from datetime import date, timedelta

# Database backend: Snowflake (Streamlit in Snowflake) or SQLite (local)
from db_backend import (
    session,
    SCHEMA_PATH,
    use_sqlite,
    get_sqlite_path,
    get_max_version_bus_stop,
    get_max_version_link,
)

# -----------------------------------------------------------------------------
# 1. CONFIGURATION & SETUP
# -----------------------------------------------------------------------------
st.set_page_config(layout="wide", page_title="Bus Network Manager")

# Ensure SQLite DB exists when running locally
if use_sqlite():
    from db_init_sqlite import init_database
    init_database(get_sqlite_path())

# -----------------------------------------------------------------------------
# 2. LOGIN GATE
# -----------------------------------------------------------------------------
from auth import authenticate

if "user" not in st.session_state:
    st.title("Bus Network Manager — Sign in")
    with st.form("login_form"):
        un = st.text_input("Username")
        pw = st.text_input("Password", type="password")
        submitted = st.form_submit_button("Sign in")
    if submitted and un and pw:
        user = authenticate(session, un.strip(), pw)
        if user:
            st.session_state.user = user
            st.rerun()
        else:
            st.error("Invalid username or password.")
    st.stop()

# -----------------------------------------------------------------------------
# 3. CONSTANTS & MAPPINGS
# -----------------------------------------------------------------------------

OPERATOR_MAP = {16: "SBST", 17: "SMRT", 26: "TTS", 27: "GAS"}

STOPS_COLUMNS = {
    "BUS_STOP_CODE": "Stop Code", "MARKER_ID": "Marker ID", "BUS_STOP_NAME": "Name",
    "ROAD_NAME": "Road", "LATITUDE": "Latitude", "LONGITUDE": "Longitude",
    "HAS_PIDS": "Has PIDS", "HAS_INDICATOR_LIGHT": "Has Light",
    "EFFECTIVE_DATE": "Effective Date", "REPORT_DATE": "Report Date",
    "VERSION_NUM": "Version", "DESCRIPTION_OF_CHANGE": "Change Description", "IS_OPERATIONAL": "Active"
}

STOPS_EXPLORER_COLUMNS = {
    "BUS_STOP_CODE": "Stop Code", "BUS_STOP_NAME": "Name", "ROAD_NAME": "Road",
    "LATITUDE": "Latitude", "LONGITUDE": "Longitude",
    "EFFECTIVE_DATE": "Effective Date", "DESCRIPTION_OF_CHANGE": "Change Description"
}

LINKS_COLUMNS = {
    "START_BUS_STOP_CODE": "From Stop", "END_BUS_STOP_CODE": "To Stop",
    "START_STOP_NAME": "From Name", "END_STOP_NAME": "To Name",
    "FARE_DISTANCE_KM": "Fare Dist (km)", "PHYSICAL_DISTANCE_KM": "Physical Dist (km)",
    "DESCRIPTION_OF_CHANGE": "Brief Description of Changes",
    "EFFECTIVE_DATE": "Effective Date", "REPORT_DATE": "Report Date",
    "VERSION_NUM": "Version", "IS_ACTIVE": "Active"
}

RELOCATION_END_WARNING_DEFAULT_DAYS = 14

CHANGE_STATES = {
    'STAGED': {'icon': '📝', 'label': 'Staged', 'color': 'blue'},
    'COMMITTED': {'icon': '✅', 'label': 'Committed', 'color': 'green'},
    'CANCELLED': {'icon': '❌', 'label': 'Cancelled', 'color': 'red'},
    'POSTPONED': {'icon': '⏸️', 'label': 'Postponed', 'color': 'orange'}
}

DAY_TYPES = {
    'WEEKDAY': 'Weekdays (Mon-Fri)',
    'SATURDAY': 'Saturdays',
    'SUNDAY_PH': 'Sundays & Public Holidays'
}

def rename_columns(df, mapping):
    return df.rename(columns={k: v for k, v in mapping.items() if k in df.columns})

def format_operator(operator_id):
    if pd.isna(operator_id):
        return "Unknown"
    return OPERATOR_MAP.get(int(operator_id), f"Op {int(operator_id)}")

class SVY21:
    """
    SVY21 to WGS84 Coordinate Converter.
    Reference: Singapore Land Authority (SLA)
    """
    # SVY21 Constants
    a = 6378137.0
    f = 1 / 298.257223563
    oLat = 1.366666     # Origin Latitude (degrees)
    oLon = 103.833333   # Origin Longitude (degrees)
    oN = 38744.572      # False Northing
    oE = 28001.642      # False Easting
    k = 1.0             # Scale Factor

    def __init__(self):
        self.b = self.a * (1 - self.f)
        self.e2 = (2 * self.f) - (self.f * self.f)
        self.e4 = self.e2 * self.e2
        self.e6 = self.e4 * self.e2
        self.A0 = 1 - (self.e2 / 4) - (3 * self.e4 / 64) - (5 * self.e6 / 256)
        self.A2 = (3.0 / 8.0) * (self.e2 + (self.e4 / 4) + (15 * self.e6 / 128))
        self.A4 = (15.0 / 256.0) * (self.e4 + (3 * self.e6 / 4))
        self.A6 = 35.0 * self.e6 / 3072.0

    def compute_meridional_distance(self, lat):
        lat_rad = math.radians(lat)
        m = self.a * (
            (self.A0 * lat_rad) - 
            (self.A2 * math.sin(2 * lat_rad)) + 
            (self.A4 * math.sin(4 * lat_rad)) - 
            (self.A6 * math.sin(6 * lat_rad))
        )
        return m

    def to_wgs84(self, easting, northing):
        """
        Converts SVY21 (Northing, Easting) to WGS84 (Lat, Lon).
        Returns: (Latitude, Longitude)
        """
        N = float(northing)
        E = float(easting)
        
        Nprime = N - self.oN
        Mo = self.compute_meridional_distance(self.oLat)
        Mprime = Mo + (Nprime / self.k)
        n = (self.a - self.b) / (self.a + self.b)
        n2 = n * n
        n3 = n2 * n
        n4 = n2 * n2
        G = self.a * (1 - n) * (1 - n2) * (1 + (9 * n2 / 4) + (225 * n4 / 64)) * (math.pi / 180)
        sigma = (Mprime * math.pi) / (180.0 * G)
        
        lat_prime_rad = (
            sigma + 
            ((3 * n / 2) - (27 * n3 / 32)) * math.sin(2 * sigma) + 
            ((21 * n2 / 16) - (55 * n4 / 32)) * math.sin(4 * sigma) + 
            (151 * n3 / 96) * math.sin(6 * sigma) + 
            (1097 * n4 / 512) * math.sin(8 * sigma)
        )

        sin_lat_prime = math.sin(lat_prime_rad)
        cos_lat_prime = math.cos(lat_prime_rad)
        tan_lat_prime = math.tan(lat_prime_rad)
        
        rho_prime = (self.a * (1 - self.e2)) / math.pow((1 - (self.e2 * sin_lat_prime * sin_lat_prime)), 1.5)
        nu_prime = self.a / math.sqrt(1 - (self.e2 * sin_lat_prime * sin_lat_prime))
        psi_prime = nu_prime / rho_prime
        t_prime = tan_lat_prime * tan_lat_prime
        Eprime = E - self.oE
        x = Eprime / (self.k * nu_prime)
        x2 = x * x
        x3 = x2 * x
        x4 = x2 * x2
        x5 = x4 * x
        x6 = x4 * x2
        
        # Compute Latitude
        lat_factor = (tan_lat_prime * Eprime * x) / (2 * self.k * rho_prime)
        lat_term1 = lat_factor * (
            1 - (x2 / 12) * (5 + (3 * t_prime) + (10 * psi_prime) - (4 * psi_prime * psi_prime) - (9 * self.e2))
        )
        lat_term2 = (
            (61 + (90 * t_prime) + (298 * psi_prime) + (45 * t_prime * t_prime) - (252 * self.e2) - (3 * psi_prime * psi_prime)) * x6
        ) / 720.0
        lat_rad = lat_prime_rad - lat_term1 + lat_term2
        lat = math.degrees(lat_rad)

        # Compute Longitude
        sec_lat_prime = 1.0 / cos_lat_prime
        lon_term1 = x * sec_lat_prime
        lon_term2 = (x3 * sec_lat_prime / 6) * (1 + (2 * t_prime) + psi_prime)
        lon_term3 = (x5 * sec_lat_prime / 120) * (
            5 + (28 * t_prime) + (24 * t_prime * t_prime) + (6 * psi_prime) + (8 * psi_prime * psi_prime)
        )
        lon_rad = math.radians(self.oLon) + lon_term1 - lon_term2 + lon_term3
        lon = math.degrees(lon_rad)

        return lat, lon


def svy21_to_wgs84(easting, northing):
    """Convert SVY21 coordinates to WGS84."""
    converter = SVY21()
    return converter.to_wgs84(easting, northing)


def parse_coordinate_string(raw_str):
    """
    Parses a coordinate string into (Lat, Lon) or converts from SVY21.
    
    Handles:
    - WGS84: "1.35, 103.82" or "103.82, 1.35" (auto-detects order)
    - SVY21: "28001.642, 38744.572" or "N 38744 E 28001"
    - Labeled: "Lat: 1.35 Long: 103.82" or "E: 28001 N: 38744"
    
    Returns: (latitude, longitude) or (None, None) if parsing fails
    """
    if pd.isna(raw_str) or str(raw_str).strip() == "":
        return None, None

    raw_str = str(raw_str).strip()
    raw_upper = raw_str.upper()
    
    # Extract all numbers from the string
    numbers = re.findall(r"[-+]?\d*\.?\d+", raw_str)
    
    floats = []
    for n in numbers:
        try:
            floats.append(float(n))
        except ValueError:
            continue
    
    if len(floats) < 2:
        return None, None
    
    val1, val2 = floats[0], floats[1]
    
    # --- Heuristics for Singapore ---
    
    # WGS84 Ranges
    def is_wgs84_lat(v):
        return 1.1 <= v <= 1.5
    
    def is_wgs84_lon(v):
        return 103.5 <= v <= 104.5
    
    # SVY21 Ranges (approximate bounding box for Singapore)
    def is_svy21_coord(v):
        return 10000 <= v <= 60000
    
    # Case 1: Standard WGS84 (Lat, Lon)
    if is_wgs84_lat(val1) and is_wgs84_lon(val2):
        return val1, val2
    
    # Case 2: Reversed WGS84 (Lon, Lat)
    if is_wgs84_lon(val1) and is_wgs84_lat(val2):
        return val2, val1
    
    # Case 3: SVY21 coordinates
    if is_svy21_coord(val1) and is_svy21_coord(val2):
        northing, easting = val1, val2
        
        # Check for explicit labels
        n_match = re.search(r'N\s*[:\s]*(\d+\.?\d*)', raw_upper)
        e_match = re.search(r'E\s*[:\s]*(\d+\.?\d*)', raw_upper)
        
        if n_match and e_match:
            northing = float(n_match.group(1))
            easting = float(e_match.group(1))
        else:
            # Check for suffix labels (e.g., "38000N 28000E")
            n_suffix = re.search(r'(\d+\.?\d*)\s*N', raw_upper)
            e_suffix = re.search(r'(\d+\.?\d*)\s*E', raw_upper)
            
            if n_suffix and e_suffix:
                northing = float(n_suffix.group(1))
                easting = float(e_suffix.group(1))
            else:
                # Heuristic: Northing is typically larger (30000-50000) than Easting (20000-40000) in central SG
                # But this isn't always reliable, so we assume (N, E) order by default
                pass
        
        return svy21_to_wgs84(northing, easting)
    
    return None, None


def is_valid_wgs84_singapore(lat, lon):
    """Check if coordinates are valid WGS84 within Singapore bounds."""
    return (1.1 <= lat <= 1.5) and (103.5 <= lon <= 104.5)

# -----------------------------------------------------------------------------
# 3. HELPER FUNCTIONS
# -----------------------------------------------------------------------------

def calculate_report_date(effective_date):
    if isinstance(effective_date, str):
        effective_date = pd.to_datetime(effective_date).date()
    weekday = effective_date.weekday()
    return effective_date if weekday == 6 else effective_date + timedelta(days=(6 - weekday))

def get_next_sunday():
    today = date.today()
    days_ahead = 6 - today.weekday()
    if days_ahead <= 0:
        days_ahead += 7
    return today + timedelta(days=days_ahead)

def get_2nd_sunday(year, month):
    """Get the 2nd Sunday of a given month."""
    first_day = date(year, month, 1)
    # Find first Sunday
    days_until_sunday = (6 - first_day.weekday()) % 7
    first_sunday = first_day + timedelta(days=days_until_sunday)
    # 2nd Sunday is 7 days later
    return first_sunday + timedelta(days=7)

def get_4th_sunday(year, month):
    """Get the 4th Sunday of a given month."""
    first_day = date(year, month, 1)
    days_until_sunday = (6 - first_day.weekday()) % 7
    first_sunday = first_day + timedelta(days=days_until_sunday)
    # 4th Sunday is 21 days later
    return first_sunday + timedelta(days=21)

def get_next_report_date(from_date=None):
    """Get the next standard report date (2nd or 4th Sunday) from a given date."""
    if from_date is None:
        from_date = date.today()
    
    year, month = from_date.year, from_date.month
    
    # Check 2nd Sunday of current month
    second_sunday = get_2nd_sunday(year, month)
    if second_sunday >= from_date:
        return second_sunday
    
    # Check 4th Sunday of current month
    fourth_sunday = get_4th_sunday(year, month)
    if fourth_sunday >= from_date:
        return fourth_sunday
    
    # Move to next month
    if month == 12:
        year += 1
        month = 1
    else:
        month += 1
    
    return get_2nd_sunday(year, month)

def get_upcoming_report_dates(count=6):
    """Get list of upcoming report dates for selection."""
    dates = []
    current = date.today()
    
    for _ in range(count):
        next_date = get_next_report_date(current)
        dates.append(next_date)
        current = next_date + timedelta(days=1)
    
    return dates

def get_last_committed_report_date():
    """Get the most recent report date from committed data."""
    query = f"""
    SELECT MAX(REPORT_DATE) AS LAST_REPORT_DATE
    FROM (
        SELECT REPORT_DATE FROM {SCHEMA_PATH}.BUS_STOPS_HISTORY
        UNION
        SELECT REPORT_DATE FROM {SCHEMA_PATH}.BUS_STOP_LINKS_HISTORY
        UNION
        SELECT REPORT_DATE FROM {SCHEMA_PATH}.BUS_SERVICES_HISTORY
        UNION
        SELECT REPORT_DATE FROM {SCHEMA_PATH}.SERVICE_ROUTE_HISTORY
    )
    """
    try:
        result = session.sql(query).collect()
        if result and result[0]['LAST_REPORT_DATE']:
            return result[0]['LAST_REPORT_DATE']
        return None
    except Exception as e:
        st.error(f"Error getting last report date: {e}")
        return None

def get_previous_report_date_from_db(before_date):
    """Get the most recent report date before a given date."""
    query = f"""
    SELECT MAX(REPORT_DATE) AS PREV_REPORT_DATE
    FROM (
        SELECT DISTINCT REPORT_DATE FROM {SCHEMA_PATH}.BUS_STOPS_HISTORY WHERE REPORT_DATE < '{before_date}'
        UNION
        SELECT DISTINCT REPORT_DATE FROM {SCHEMA_PATH}.BUS_STOP_LINKS_HISTORY WHERE REPORT_DATE < '{before_date}'
        UNION
        SELECT DISTINCT REPORT_DATE FROM {SCHEMA_PATH}.BUS_SERVICES_HISTORY WHERE REPORT_DATE < '{before_date}'
        UNION
        SELECT DISTINCT REPORT_DATE FROM {SCHEMA_PATH}.SERVICE_ROUTE_HISTORY WHERE REPORT_DATE < '{before_date}'
    )
    """
    try:
        result = session.sql(query).collect()
        if result and result[0]['PREV_REPORT_DATE']:
            return result[0]['PREV_REPORT_DATE']
        return None
    except Exception as e:
        st.error(f"Error getting previous report date: {e}")
        return None

def safe_string(value):
    if pd.isna(value) or value is None:
        return ""
    return str(value).replace("'", "''")

def execute_sql(sql_statement):
    try:
        session.sql(sql_statement).collect()
        return True, None
    except Exception as e:
        return False, str(e)

def parse_link_code(link_str):
    """Parse link string like '64601-64611' into (start_code, end_code)."""
    if pd.isna(link_str) or not link_str:
        return None, None
    
    # Clean the string first
    link_str = clean_input_string(str(link_str))
    
    # Try different separators
    for sep in ['-', '–', '—', '>', '→', ' to ', ' TO ', 'to']:
        if sep in link_str:
            parts = link_str.split(sep)
            if len(parts) == 2:
                try:
                    return int(parts[0].strip()), int(parts[1].strip())
                except ValueError:
                    continue
    
    return None, None

def parse_distance_change(change_str):
    """Parse distance change string like '68m Downstream, 23m Lateral'"""
    result = {'downstream_m': 0.0, 'lateral_m': 0.0}
    
    if pd.isna(change_str) or not change_str:
        return result
    
    # Clean the string first
    change_str = clean_input_string(str(change_str)).lower()
    
    # Match downstream/upstream
    downstream_match = re.search(r'(\d+(?:\.\d+)?)\s*m?\s*(downstream|upstream)', change_str)
    if downstream_match:
        value = float(downstream_match.group(1))
        direction = downstream_match.group(2)
        result['downstream_m'] = value if direction == 'downstream' else -value
    
    # Match lateral
    lateral_match = re.search(r'(\d+(?:\.\d+)?)\s*m?\s*lateral', change_str)
    if lateral_match:
        result['lateral_m'] = float(lateral_match.group(1))
    
    return result

def calculate_link_adjustment(downstream_m, stop_position):
    return (-downstream_m if stop_position == 'START' else downstream_m) / 1000

def format_movement(downstream_m, lateral_m):
    """Format movement display with non-negative numbers and correct direction."""
    parts = []
    
    if downstream_m != 0:
        if downstream_m > 0:
            parts.append(f"{downstream_m:.0f}m Downstream")
        else:
            parts.append(f"{abs(downstream_m):.0f}m Upstream")
    
    if lateral_m != 0:
        parts.append(f"{abs(lateral_m):.0f}m Lateral")
    
    return ", ".join(parts) if parts else "No movement"

def format_relocation_description(stop_code, road_name, status):
    """Format relocation description for DESCRIPTION_OF_CHANGE field."""
    return f"BS {stop_code} along {road_name} {status} Relocation"

def clean_input_string(value):
    """Clean input string by stripping spaces and newlines."""
    if pd.isna(value) or value is None:
        return value
    if isinstance(value, str):
        # Remove leading/trailing whitespace and newlines
        cleaned = value.strip().replace('\n', ' ').replace('\r', '')
        # Replace multiple spaces with single space
        while '  ' in cleaned:
            cleaned = cleaned.replace('  ', ' ')
        return cleaned
    return value

def clean_dataframe(df):
    """Clean all string columns in a dataframe."""
    df_cleaned = df.copy()
    for col in df_cleaned.columns:
        if df_cleaned[col].dtype == 'object':
            df_cleaned[col] = df_cleaned[col].apply(clean_input_string)
    return df_cleaned

# -----------------------------------------------------------------------------
# 4. DATA FETCHING FUNCTIONS
# -----------------------------------------------------------------------------

def get_valid_stops_df(report_date):
    query = f"""
    SELECT BUS_STOP_CODE, MARKER_ID, BUS_STOP_NAME, ROAD_NAME, 
           LATITUDE, LONGITUDE, HAS_PIDS, HAS_INDICATOR_LIGHT, 
           EFFECTIVE_DATE, REPORT_DATE, VERSION_NUM, DESCRIPTION_OF_CHANGE
    FROM {SCHEMA_PATH}.BUS_STOPS_HISTORY
    WHERE REPORT_DATE <= '{report_date}'
    QUALIFY ROW_NUMBER() OVER (PARTITION BY BUS_STOP_CODE ORDER BY REPORT_DATE DESC, VERSION_NUM DESC) = 1
    ORDER BY BUS_STOP_CODE
    """
    return session.sql(query).to_pandas()

def get_active_stop_codes(report_date):
    query = f"""
    SELECT BUS_STOP_CODE, SERVICE_INTERNAL_ID, SEQUENCE_NUM, REPORT_DATE
    FROM {SCHEMA_PATH}.SERVICE_ROUTE_HISTORY
    WHERE REPORT_DATE <= '{report_date}' AND ACTIVE_FLAG = TRUE
    QUALIFY ROW_NUMBER() OVER (PARTITION BY SERVICE_INTERNAL_ID, SEQUENCE_NUM ORDER BY REPORT_DATE DESC) = 1
    """
    df = session.sql(query).to_pandas()
    return df['BUS_STOP_CODE'].drop_duplicates().tolist()

def get_stop_by_code(stop_code, report_date):
    query = f"""
    SELECT BUS_STOP_CODE, MARKER_ID, BUS_STOP_NAME, ROAD_NAME, 
           LATITUDE, LONGITUDE, HAS_PIDS, HAS_INDICATOR_LIGHT
    FROM {SCHEMA_PATH}.BUS_STOPS_HISTORY
    WHERE BUS_STOP_CODE = {stop_code} AND REPORT_DATE <= '{report_date}'
    QUALIFY ROW_NUMBER() OVER (PARTITION BY BUS_STOP_CODE ORDER BY REPORT_DATE DESC, VERSION_NUM DESC) = 1
    """
    df = session.sql(query).to_pandas()
    return df.iloc[0] if not df.empty else None

def get_links_for_stop(stop_code, report_date):
    query = f"""
    WITH Valid_Links AS (
        SELECT * FROM {SCHEMA_PATH}.BUS_STOP_LINKS_HISTORY
        WHERE REPORT_DATE <= '{report_date}'
        QUALIFY ROW_NUMBER() OVER (PARTITION BY START_BUS_STOP_CODE, END_BUS_STOP_CODE ORDER BY REPORT_DATE DESC, VERSION_NUM DESC) = 1
    ),
    Valid_Routes AS (
        SELECT SERVICE_INTERNAL_ID, SEQUENCE_NUM, BUS_STOP_CODE
        FROM {SCHEMA_PATH}.SERVICE_ROUTE_HISTORY
        WHERE REPORT_DATE <= '{report_date}' AND ACTIVE_FLAG = TRUE
        QUALIFY ROW_NUMBER() OVER (PARTITION BY SERVICE_INTERNAL_ID, SEQUENCE_NUM ORDER BY REPORT_DATE DESC) = 1
    ),
    Active_Pairs AS (
        SELECT DISTINCT r1.BUS_STOP_CODE AS START_CODE, r2.BUS_STOP_CODE AS END_CODE
        FROM Valid_Routes r1
        JOIN Valid_Routes r2 ON r1.SERVICE_INTERNAL_ID = r2.SERVICE_INTERNAL_ID AND r1.SEQUENCE_NUM + 1 = r2.SEQUENCE_NUM
    )
    SELECT l.START_BUS_STOP_CODE, l.END_BUS_STOP_CODE, l.FARE_DISTANCE_KM, l.PHYSICAL_DISTANCE_KM,
           CASE WHEN l.START_BUS_STOP_CODE = {stop_code} THEN 'START' ELSE 'END' END AS STOP_POSITION
    FROM Valid_Links l
    INNER JOIN Active_Pairs p ON l.START_BUS_STOP_CODE = p.START_CODE AND l.END_BUS_STOP_CODE = p.END_CODE
    WHERE l.START_BUS_STOP_CODE = {stop_code} OR l.END_BUS_STOP_CODE = {stop_code}
    """
    return session.sql(query).to_pandas()

def get_valid_links_df(report_date):
    query = f"""
    WITH Valid_Links AS (
        SELECT * FROM {SCHEMA_PATH}.BUS_STOP_LINKS_HISTORY
        WHERE REPORT_DATE <= '{report_date}'
        QUALIFY ROW_NUMBER() OVER (PARTITION BY START_BUS_STOP_CODE, END_BUS_STOP_CODE ORDER BY REPORT_DATE DESC, VERSION_NUM DESC) = 1
    ),
    Valid_Stops AS (
        SELECT BUS_STOP_CODE, BUS_STOP_NAME FROM {SCHEMA_PATH}.BUS_STOPS_HISTORY
        WHERE REPORT_DATE <= '{report_date}'
        QUALIFY ROW_NUMBER() OVER (PARTITION BY BUS_STOP_CODE ORDER BY REPORT_DATE DESC, VERSION_NUM DESC) = 1
    ),
    Valid_Routes AS (
        SELECT SERVICE_INTERNAL_ID, SEQUENCE_NUM, BUS_STOP_CODE FROM {SCHEMA_PATH}.SERVICE_ROUTE_HISTORY
        WHERE REPORT_DATE <= '{report_date}' AND ACTIVE_FLAG = TRUE
        QUALIFY ROW_NUMBER() OVER (PARTITION BY SERVICE_INTERNAL_ID, SEQUENCE_NUM ORDER BY REPORT_DATE DESC) = 1
    ),
    Active_Pairs AS (
        SELECT DISTINCT r1.BUS_STOP_CODE AS START_CODE, r2.BUS_STOP_CODE AS END_CODE
        FROM Valid_Routes r1
        JOIN Valid_Routes r2 ON r1.SERVICE_INTERNAL_ID = r2.SERVICE_INTERNAL_ID AND r1.SEQUENCE_NUM + 1 = r2.SEQUENCE_NUM
    )
    SELECT l.START_BUS_STOP_CODE, s1.BUS_STOP_NAME AS START_STOP_NAME,
           l.END_BUS_STOP_CODE, s2.BUS_STOP_NAME AS END_STOP_NAME,
           l.FARE_DISTANCE_KM, l.PHYSICAL_DISTANCE_KM, l.DESCRIPTION_OF_CHANGE,
           l.EFFECTIVE_DATE, l.REPORT_DATE,
           CASE WHEN p.START_CODE IS NOT NULL THEN TRUE ELSE FALSE END AS IS_ACTIVE
    FROM Valid_Links l
    LEFT JOIN Valid_Stops s1 ON l.START_BUS_STOP_CODE = s1.BUS_STOP_CODE
    LEFT JOIN Valid_Stops s2 ON l.END_BUS_STOP_CODE = s2.BUS_STOP_CODE
    LEFT JOIN Active_Pairs p ON l.START_BUS_STOP_CODE = p.START_CODE AND l.END_BUS_STOP_CODE = p.END_CODE
    ORDER BY l.START_BUS_STOP_CODE, l.END_BUS_STOP_CODE
    """
    return session.sql(query).to_pandas()

def get_link_by_codes(start_code, end_code, report_date):
    query = f"""
    WITH Valid_Links AS (
        SELECT * FROM {SCHEMA_PATH}.BUS_STOP_LINKS_HISTORY
        WHERE REPORT_DATE <= '{report_date}' AND START_BUS_STOP_CODE = {start_code} AND END_BUS_STOP_CODE = {end_code}
        QUALIFY ROW_NUMBER() OVER (PARTITION BY START_BUS_STOP_CODE, END_BUS_STOP_CODE ORDER BY REPORT_DATE DESC, VERSION_NUM DESC) = 1
    ),
    Valid_Stops AS (
        SELECT BUS_STOP_CODE, BUS_STOP_NAME FROM {SCHEMA_PATH}.BUS_STOPS_HISTORY
        WHERE REPORT_DATE <= '{report_date}'
        QUALIFY ROW_NUMBER() OVER (PARTITION BY BUS_STOP_CODE ORDER BY REPORT_DATE DESC, VERSION_NUM DESC) = 1
    )
    SELECT l.START_BUS_STOP_CODE, s1.BUS_STOP_NAME AS START_STOP_NAME,
           l.END_BUS_STOP_CODE, s2.BUS_STOP_NAME AS END_STOP_NAME,
           l.FARE_DISTANCE_KM, l.PHYSICAL_DISTANCE_KM
    FROM Valid_Links l
    LEFT JOIN Valid_Stops s1 ON l.START_BUS_STOP_CODE = s1.BUS_STOP_CODE
    LEFT JOIN Valid_Stops s2 ON l.END_BUS_STOP_CODE = s2.BUS_STOP_CODE
    """
    df = session.sql(query).to_pandas()
    return df.iloc[0] if not df.empty else None

def get_services_using_link(start_code, end_code, report_date):
    query = f"""
    WITH Valid_Routes AS (
        SELECT SERVICE_INTERNAL_ID, SEQUENCE_NUM, BUS_STOP_CODE FROM {SCHEMA_PATH}.SERVICE_ROUTE_HISTORY
        WHERE REPORT_DATE <= '{report_date}' AND ACTIVE_FLAG = TRUE
        QUALIFY ROW_NUMBER() OVER (PARTITION BY SERVICE_INTERNAL_ID, SEQUENCE_NUM ORDER BY REPORT_DATE DESC) = 1
    ),
    Valid_Services AS (
        SELECT SERVICE_INTERNAL_ID, ACTUAL_SERVICE_NUM, DIRECTION, OPERATOR_ID FROM {SCHEMA_PATH}.BUS_SERVICES_HISTORY
        WHERE REPORT_DATE <= '{report_date}' AND IS_SERVICE_ACTIVE = TRUE
        QUALIFY ROW_NUMBER() OVER (PARTITION BY SERVICE_INTERNAL_ID ORDER BY REPORT_DATE DESC, VERSION_NUM DESC) = 1
    ),
    Link_Usage AS (
        SELECT DISTINCT r1.SERVICE_INTERNAL_ID FROM Valid_Routes r1
        JOIN Valid_Routes r2 ON r1.SERVICE_INTERNAL_ID = r2.SERVICE_INTERNAL_ID AND r1.SEQUENCE_NUM + 1 = r2.SEQUENCE_NUM
        WHERE r1.BUS_STOP_CODE = {start_code} AND r2.BUS_STOP_CODE = {end_code}
    )
    SELECT s.ACTUAL_SERVICE_NUM AS "Service", s.DIRECTION AS "Dir", s.OPERATOR_ID AS "Operator"
    FROM Link_Usage lu JOIN Valid_Services s ON lu.SERVICE_INTERNAL_ID = s.SERVICE_INTERNAL_ID
    ORDER BY s.ACTUAL_SERVICE_NUM, s.DIRECTION
    """
    return session.sql(query).to_pandas()

def get_service_route(service_internal_id, report_date):
    query = f"""
    WITH Valid_Route AS (
        SELECT r.SEQUENCE_NUM, r.BUS_STOP_CODE, r.FARE_STAGE, r.ACTIVE_FLAG, r.EFFECTIVE_DATE
        FROM {SCHEMA_PATH}.SERVICE_ROUTE_HISTORY r
        WHERE r.SERVICE_INTERNAL_ID = '{service_internal_id}' AND r.REPORT_DATE <= '{report_date}'
        QUALIFY ROW_NUMBER() OVER (PARTITION BY r.SEQUENCE_NUM ORDER BY r.REPORT_DATE DESC) = 1
    ),
    Valid_Stops AS (
        SELECT BUS_STOP_CODE, BUS_STOP_NAME, ROAD_NAME FROM {SCHEMA_PATH}.BUS_STOPS_HISTORY
        WHERE REPORT_DATE <= '{report_date}'
        QUALIFY ROW_NUMBER() OVER (PARTITION BY BUS_STOP_CODE ORDER BY REPORT_DATE DESC, VERSION_NUM DESC) = 1
    )
    SELECT r.SEQUENCE_NUM, r.BUS_STOP_CODE, s.BUS_STOP_NAME, s.ROAD_NAME, r.FARE_STAGE, r.ACTIVE_FLAG, r.EFFECTIVE_DATE
    FROM Valid_Route r LEFT JOIN Valid_Stops s ON r.BUS_STOP_CODE = s.BUS_STOP_CODE
    WHERE r.ACTIVE_FLAG = TRUE ORDER BY r.SEQUENCE_NUM
    """
    return session.sql(query).to_pandas()

def get_stop_history(stop_code):
    """Get full history for a stop."""
    query = f"""
    SELECT 
        BUS_STOP_CODE, MARKER_ID, BUS_STOP_NAME, ROAD_NAME,
        LATITUDE, LONGITUDE, HAS_PIDS, HAS_INDICATOR_LIGHT,
        EFFECTIVE_DATE, REPORT_DATE, VERSION_NUM, DESCRIPTION_OF_CHANGE
    FROM {SCHEMA_PATH}.BUS_STOPS_HISTORY
    WHERE BUS_STOP_CODE = {stop_code}
    ORDER BY EFFECTIVE_DATE DESC, VERSION_NUM DESC
    """
    return session.sql(query).to_pandas()

def get_link_history(start_code, end_code):
    """Get full history for a link between two stops."""
    query = f"""
    SELECT 
        l.START_BUS_STOP_CODE, l.END_BUS_STOP_CODE,
        s1.BUS_STOP_NAME AS START_STOP_NAME,
        s2.BUS_STOP_NAME AS END_STOP_NAME,
        l.FARE_DISTANCE_KM, l.PHYSICAL_DISTANCE_KM,
        l.EFFECTIVE_DATE, l.REPORT_DATE, l.VERSION_NUM, l.DESCRIPTION_OF_CHANGE
    FROM {SCHEMA_PATH}.BUS_STOP_LINKS_HISTORY l
    LEFT JOIN (
        SELECT BUS_STOP_CODE, BUS_STOP_NAME
        FROM {SCHEMA_PATH}.BUS_STOPS_HISTORY
        QUALIFY ROW_NUMBER() OVER (PARTITION BY BUS_STOP_CODE ORDER BY REPORT_DATE DESC, VERSION_NUM DESC) = 1
    ) s1 ON l.START_BUS_STOP_CODE = s1.BUS_STOP_CODE
    LEFT JOIN (
        SELECT BUS_STOP_CODE, BUS_STOP_NAME
        FROM {SCHEMA_PATH}.BUS_STOPS_HISTORY
        QUALIFY ROW_NUMBER() OVER (PARTITION BY BUS_STOP_CODE ORDER BY REPORT_DATE DESC, VERSION_NUM DESC) = 1
    ) s2 ON l.END_BUS_STOP_CODE = s2.BUS_STOP_CODE
    WHERE l.START_BUS_STOP_CODE = {start_code} AND l.END_BUS_STOP_CODE = {end_code}
    ORDER BY l.EFFECTIVE_DATE DESC, l.VERSION_NUM DESC
    """
    return session.sql(query).to_pandas()

def get_services_using_stop(stop_code, report_date):
    """Get services that use a specific stop."""
    query = f"""
    WITH Valid_Routes AS (
        SELECT SERVICE_INTERNAL_ID, BUS_STOP_CODE
        FROM {SCHEMA_PATH}.SERVICE_ROUTE_HISTORY
        WHERE REPORT_DATE <= '{report_date}' AND ACTIVE_FLAG = TRUE
        QUALIFY ROW_NUMBER() OVER (PARTITION BY SERVICE_INTERNAL_ID, SEQUENCE_NUM ORDER BY REPORT_DATE DESC) = 1
    ),
    Valid_Services AS (
        SELECT SERVICE_INTERNAL_ID, ACTUAL_SERVICE_NUM, DIRECTION, OPERATOR_ID
        FROM {SCHEMA_PATH}.BUS_SERVICES_HISTORY
        WHERE REPORT_DATE <= '{report_date}' AND IS_SERVICE_ACTIVE = TRUE
        QUALIFY ROW_NUMBER() OVER (PARTITION BY SERVICE_INTERNAL_ID ORDER BY REPORT_DATE DESC, VERSION_NUM DESC) = 1
    )
    SELECT DISTINCT 
        s.ACTUAL_SERVICE_NUM AS "Service",
        s.DIRECTION AS "Dir",
        s.OPERATOR_ID AS "Operator"
    FROM Valid_Routes r
    JOIN Valid_Services s ON r.SERVICE_INTERNAL_ID = s.SERVICE_INTERNAL_ID
    WHERE r.BUS_STOP_CODE = {stop_code}
    ORDER BY s.ACTUAL_SERVICE_NUM, s.DIRECTION
    """
    return session.sql(query).to_pandas()

def preview_stop_after_relocation(rel):
    """Generate a preview of what the stop will look like after relocation."""
    current = rel['current_stop']
    return {
        'BUS_STOP_CODE': rel['stop_code'],
        'MARKER_ID': current.get('MARKER_ID'),
        'BUS_STOP_NAME': rel['stop_name'],
        'ROAD_NAME': rel['road_name'],
        'LATITUDE': rel['new_latitude'],
        'LONGITUDE': rel['new_longitude'],
        'HAS_PIDS': current.get('HAS_PIDS'),
        'HAS_INDICATOR_LIGHT': current.get('HAS_INDICATOR_LIGHT'),
        'EFFECTIVE_DATE': rel['implementation_date'],
        'REPORT_DATE': rel['report_date'],
        'DESCRIPTION_OF_CHANGE': format_relocation_description(rel['stop_code'], rel['road_name'], rel['status'])
    }

def preview_link_after_change(start_code, end_code, new_phys_dist, new_fare_dist, effective_date, report_date, description, current_link=None):
    """Generate a preview of what the link will look like after change."""
    return {
        'START_BUS_STOP_CODE': start_code,
        'END_BUS_STOP_CODE': end_code,
        'START_STOP_NAME': current_link['START_STOP_NAME'] if current_link else None,
        'END_STOP_NAME': current_link['END_STOP_NAME'] if current_link else None,
        'FARE_DISTANCE_KM': new_fare_dist,
        'PHYSICAL_DISTANCE_KM': new_phys_dist,
        'EFFECTIVE_DATE': effective_date,
        'REPORT_DATE': report_date,
        'DESCRIPTION_OF_CHANGE': description
    }

def get_current_link_info(start_code, end_code, report_date):
    """Get current link info including stop names."""
    link = get_link_by_codes(start_code, end_code, report_date)
    if link is not None:
        return {
            'START_STOP_NAME': link.get('START_STOP_NAME', ''),
            'END_STOP_NAME': link.get('END_STOP_NAME', ''),
            'FARE_DISTANCE_KM': link.get('FARE_DISTANCE_KM'),
            'PHYSICAL_DISTANCE_KM': link.get('PHYSICAL_DISTANCE_KM')
        }
    return None

def get_service_by_number_direction(service_num, direction, report_date):
    """Get service details by service number and direction."""
    query = f"""
    SELECT 
        SERVICE_INTERNAL_ID, SERVICE_NUM, ACTUAL_SERVICE_NUM,
        DIRECTION, VARIANT, OPERATOR_ID, PACKAGE_ID,
        EFFECTIVE_DATE, IS_SERVICE_ACTIVE
    FROM {SCHEMA_PATH}.BUS_SERVICES_HISTORY
    WHERE SPLIT_PART(ACTUAL_SERVICE_NUM, ' ', 1) = '{service_num}'
    AND DIRECTION = {direction}
    AND REPORT_DATE <= '{report_date}'
    AND IS_SERVICE_ACTIVE = TRUE
    QUALIFY ROW_NUMBER() OVER (PARTITION BY SERVICE_INTERNAL_ID ORDER BY REPORT_DATE DESC, VERSION_NUM DESC) = 1
    ORDER BY VARIANT
    """
    df = session.sql(query).to_pandas()
    return df if not df.empty else None

def check_stop_exists(stop_code, report_date):
    """Check if a stop exists in the database."""
    query = f"""
    SELECT BUS_STOP_CODE, BUS_STOP_NAME, ROAD_NAME, LATITUDE, LONGITUDE
    FROM {SCHEMA_PATH}.BUS_STOPS_HISTORY
    WHERE BUS_STOP_CODE = {stop_code}
    AND REPORT_DATE <= '{report_date}'
    QUALIFY ROW_NUMBER() OVER (PARTITION BY BUS_STOP_CODE ORDER BY REPORT_DATE DESC, VERSION_NUM DESC) = 1
    """
    df = session.sql(query).to_pandas()
    return df.iloc[0].to_dict() if not df.empty else None

def check_link_exists(start_code, end_code, report_date):
    """Check if a link exists in the database."""
    query = f"""
    SELECT START_BUS_STOP_CODE, END_BUS_STOP_CODE, FARE_DISTANCE_KM, PHYSICAL_DISTANCE_KM
    FROM {SCHEMA_PATH}.BUS_STOP_LINKS_HISTORY
    WHERE START_BUS_STOP_CODE = {start_code}
    AND END_BUS_STOP_CODE = {end_code}
    AND REPORT_DATE <= '{report_date}'
    QUALIFY ROW_NUMBER() OVER (PARTITION BY START_BUS_STOP_CODE, END_BUS_STOP_CODE ORDER BY REPORT_DATE DESC, VERSION_NUM DESC) = 1
    """
    df = session.sql(query).to_pandas()
    return df.iloc[0].to_dict() if not df.empty else None

def get_service_timings(service_internal_id, report_date):
    """Get current timings for a service."""
    query = f"""
    SELECT 
        DAY_TYPE,
        FIRST_BUS_TIME, LAST_BUS_TIME,
        AM_PEAK_HEADWAY_MIN, AM_PEAK_HEADWAY_MAX,
        AM_OFF_PEAK_HEADWAY_MIN, AM_OFF_PEAK_HEADWAY_MAX,
        PM_PEAK_HEADWAY_MIN, PM_PEAK_HEADWAY_MAX,
        PM_OFF_PEAK_HEADWAY_MIN, PM_OFF_PEAK_HEADWAY_MAX,
        EFFECTIVE_DATE, REPORT_DATE, VERSION_NUM
    FROM {SCHEMA_PATH}.SERVICE_TIMINGS_HISTORY
    WHERE SERVICE_INTERNAL_ID = '{service_internal_id}'
    AND REPORT_DATE <= '{report_date}'
    QUALIFY ROW_NUMBER() OVER (PARTITION BY DAY_TYPE ORDER BY REPORT_DATE DESC, VERSION_NUM DESC) = 1
    ORDER BY 
        CASE DAY_TYPE 
            WHEN 'WEEKDAY' THEN 1 
            WHEN 'SATURDAY' THEN 2 
            WHEN 'SUNDAY_PH' THEN 3 
        END
    """
    return session.sql(query).to_pandas()

def get_stop_changes_between_reports(previous_report, current_report):
    """Get stop changes between two report dates."""
    query = f"""
    SELECT 
        BUS_STOP_CODE,
        BUS_STOP_NAME,
        ROAD_NAME,
        LATITUDE,
        LONGITUDE,
        EFFECTIVE_DATE,
        REPORT_DATE,
        VERSION_NUM,
        DESCRIPTION_OF_CHANGE,
        UPDATED_BY,
        UPDATED_TIMESTAMP
    FROM {SCHEMA_PATH}.BUS_STOPS_HISTORY
    WHERE REPORT_DATE > '{previous_report}'
    AND REPORT_DATE <= '{current_report}'
    ORDER BY REPORT_DATE DESC, BUS_STOP_CODE, VERSION_NUM DESC
    """
    return session.sql(query).to_pandas()

def get_link_changes_between_reports(previous_report, current_report):
    """Get link changes between two report dates."""
    query = f"""
    SELECT 
        l.START_BUS_STOP_CODE,
        l.END_BUS_STOP_CODE,
        s1.BUS_STOP_NAME AS START_STOP_NAME,
        s2.BUS_STOP_NAME AS END_STOP_NAME,
        l.FARE_DISTANCE_KM,
        l.PHYSICAL_DISTANCE_KM,
        l.EFFECTIVE_DATE,
        l.REPORT_DATE,
        l.VERSION_NUM,
        l.DESCRIPTION_OF_CHANGE,
        l.UPDATED_BY,
        l.UPDATED_TIMESTAMP
    FROM {SCHEMA_PATH}.BUS_STOP_LINKS_HISTORY l
    LEFT JOIN (
        SELECT BUS_STOP_CODE, BUS_STOP_NAME
        FROM {SCHEMA_PATH}.BUS_STOPS_HISTORY
        WHERE REPORT_DATE <= '{current_report}'
        QUALIFY ROW_NUMBER() OVER (PARTITION BY BUS_STOP_CODE ORDER BY REPORT_DATE DESC, VERSION_NUM DESC) = 1
    ) s1 ON l.START_BUS_STOP_CODE = s1.BUS_STOP_CODE
    LEFT JOIN (
        SELECT BUS_STOP_CODE, BUS_STOP_NAME
        FROM {SCHEMA_PATH}.BUS_STOPS_HISTORY
        WHERE REPORT_DATE <= '{current_report}'
        QUALIFY ROW_NUMBER() OVER (PARTITION BY BUS_STOP_CODE ORDER BY REPORT_DATE DESC, VERSION_NUM DESC) = 1
    ) s2 ON l.END_BUS_STOP_CODE = s2.BUS_STOP_CODE
    WHERE l.REPORT_DATE > '{previous_report}'
    AND l.REPORT_DATE <= '{current_report}'
    ORDER BY l.REPORT_DATE DESC, l.START_BUS_STOP_CODE, l.END_BUS_STOP_CODE, l.VERSION_NUM DESC
    """
    return session.sql(query).to_pandas()

# -----------------------------------------------------------------------------
# 5. LINK CHANGE CALCULATION (ON-THE-FLY)
# -----------------------------------------------------------------------------

def calculate_link_changes(stop_code, downstream_m, report_date):
    """Calculate link changes on-the-fly from stop movement."""
    affected_links = get_links_for_stop(stop_code, report_date)
    link_changes = []
    
    for _, link in affected_links.iterrows():
        # Skip links with NaN physical distance
        if pd.isna(link['PHYSICAL_DISTANCE_KM']):
            continue
        
        adjustment_km = calculate_link_adjustment(downstream_m, link['STOP_POSITION'])
        
        # Skip if adjustment is less than 5m (rounds to 0)
        if abs(adjustment_km * 1000) < 5:
            continue
        
        # Round adjustment to 2dp
        adjustment_km = round(adjustment_km, 2)
        
        # Skip if rounded adjustment is 0
        if adjustment_km == 0:
            continue
        
        # Physical distance changes, fare distance stays the same
        current_phys_dist = float(link['PHYSICAL_DISTANCE_KM'])
        new_phys_dist = round(current_phys_dist + adjustment_km, 2)
        
        # Fare distance unchanged (keep as-is, even if NaN)
        current_fare_dist = link['FARE_DISTANCE_KM'] if pd.notna(link['FARE_DISTANCE_KM']) else None
        new_fare_dist = current_fare_dist  # No change
        
        warnings = []
        if current_phys_dist > 0:
            pct_change = abs(adjustment_km / current_phys_dist * 100)
            if pct_change > 20:
                warnings.append(
                    f"New physical distance differs from current by more than 20% ({pct_change:.1f}%)."
                )
        if abs(adjustment_km * 1000) > 200:
            warnings.append(
                "Physical distance adjustment is more than 200m; please double-check the movement."
            )
        if new_phys_dist < 0:
            warnings.append(
                "Resulting physical distance would be negative, which is invalid."
            )
        
        link_changes.append({
            'start_stop': link['START_BUS_STOP_CODE'],
            'end_stop': link['END_BUS_STOP_CODE'],
            'stop_position': link['STOP_POSITION'],
            'current_fare_dist': current_fare_dist,
            'current_phys_dist': current_phys_dist,
            'adjustment_km': adjustment_km,
            'new_fare_dist': new_fare_dist,
            'new_phys_dist': new_phys_dist,
            'warnings': warnings
        })
    
    return link_changes

# -----------------------------------------------------------------------------
# 6. STAGING TABLE FUNCTIONS (SIMPLIFIED)
# -----------------------------------------------------------------------------

def load_staged_relocations(report_date, states=None):
    """
    Load staged relocations and calculate link changes on-the-fly.
    
    Args:
        report_date: Report date for link calculations
        states: List of states to include. Default is ['STAGED'] only.
                Use ['STAGED', 'COMMITTED', 'CANCELLED', 'POSTPONED'] for all.
    """
    if states is None:
        states = ['STAGED']
    
    states_str = "', '".join(states)
    query = f"""
    SELECT * FROM {SCHEMA_PATH}.STAGED_RELOCATIONS 
    WHERE STATE IN ('{states_str}')
    ORDER BY STAGED_AT DESC
    """
    
    try:
        df = session.sql(query).to_pandas()
        relocations = []
        
        for _, row in df.iterrows():
            # Calculate link changes on-the-fly (only for non-cancelled)
            if row.get('STATE', 'STAGED') != 'CANCELLED':
                link_changes = calculate_link_changes(row['STOP_CODE'], row['DOWNSTREAM_M'], report_date)
            else:
                link_changes = []
            
            relocations.append({
                'id': row['STAGE_ID'],
                'implementation_date': row['IMPLEMENTATION_DATE'],
                'end_date': row.get('END_DATE'),
                'report_date': row['REPORT_DATE'],
                'stop_code': row['STOP_CODE'],
                'stop_name': row['STOP_NAME'],
                'road_name': row['ROAD_NAME'],
                'status': row['STATUS'],
                'distance_change_raw': row['DISTANCE_CHANGE_RAW'],
                'downstream_m': row['DOWNSTREAM_M'],
                'lateral_m': row['LATERAL_M'],
                'new_latitude': row['NEW_LATITUDE'],
                'new_longitude': row['NEW_LONGITUDE'],
                'services_affected': row['SERVICES_AFFECTED'],
                'current_stop': {
                    'BUS_STOP_CODE': row['STOP_CODE'],
                    'BUS_STOP_NAME': row['CURRENT_STOP_NAME'],
                    'ROAD_NAME': row['CURRENT_ROAD_NAME'],
                    'LATITUDE': row['CURRENT_LATITUDE'],
                    'LONGITUDE': row['CURRENT_LONGITUDE'],
                    'HAS_PIDS': row['CURRENT_HAS_PIDS'],
                    'HAS_INDICATOR_LIGHT': row['CURRENT_HAS_INDICATOR_LIGHT'],
                    'MARKER_ID': row['CURRENT_MARKER_ID']
                },
                'link_changes': link_changes,
                'staged_by': row['STAGED_BY'],
                'staged_at': row['STAGED_AT'],
                'state': row.get('STATE', 'STAGED'),
                'state_changed_at': row.get('STATE_CHANGED_AT'),
                'state_changed_by': row.get('STATE_CHANGED_BY'),
                'state_notes': row.get('STATE_NOTES'),
                'committed_report_date': row.get('COMMITTED_REPORT_DATE')
            })
        
        return relocations
    except Exception as e:
        st.error(f"Error loading staged relocations: {e}")
        return []

def save_staged_relocations(relocations):
    """Save staged relocations to Snowflake (only STAGED ones)."""
    try:
        # Only delete STAGED records (preserve other states)
        session.sql(f"DELETE FROM {SCHEMA_PATH}.STAGED_RELOCATIONS WHERE STATE = 'STAGED'").collect()
        
        for rel in relocations:
            # Skip if not STAGED
            if rel.get('state', 'STAGED') != 'STAGED':
                continue
            
            current = rel['current_stop']
            
            # Handle NULL dates
            impl_date_sql = f"'{rel['implementation_date']}'" if rel['implementation_date'] else 'NULL'
            report_date_sql = f"'{rel['report_date']}'" if rel['report_date'] else 'NULL'
            end_date_value = rel.get('end_date')
            end_date_sql = f"'{end_date_value}'" if end_date_value else 'NULL'
            
            # Handle NULL values properly
            new_lat = rel['new_latitude'] if rel['new_latitude'] is not None else None
            new_lon = rel['new_longitude'] if rel['new_longitude'] is not None else None
            current_lat = current['LATITUDE'] if pd.notna(current['LATITUDE']) else None
            current_lon = current['LONGITUDE'] if pd.notna(current['LONGITUDE']) else None
            current_marker = current['MARKER_ID'] if pd.notna(current['MARKER_ID']) else None
            
            # Handle boolean fields
            has_pids = current.get('HAS_PIDS')
            has_light = current.get('HAS_INDICATOR_LIGHT')
            
            if pd.isna(has_pids) or has_pids is None:
                has_pids_sql = 'NULL'
            else:
                has_pids_sql = 'TRUE' if has_pids else 'FALSE'
            
            if pd.isna(has_light) or has_light is None:
                has_light_sql = 'NULL'
            else:
                has_light_sql = 'TRUE' if has_light else 'FALSE'
            
            sql = f"""
            INSERT INTO {SCHEMA_PATH}.STAGED_RELOCATIONS (
                STAGE_ID, IMPLEMENTATION_DATE, REPORT_DATE, STOP_CODE,
                STOP_NAME, ROAD_NAME, STATUS, DISTANCE_CHANGE_RAW,
                DOWNSTREAM_M, LATERAL_M, NEW_LATITUDE, NEW_LONGITUDE, SERVICES_AFFECTED,
                CURRENT_STOP_NAME, CURRENT_ROAD_NAME, CURRENT_LATITUDE, CURRENT_LONGITUDE,
                CURRENT_HAS_PIDS, CURRENT_HAS_INDICATOR_LIGHT, CURRENT_MARKER_ID,
                STAGED_BY, STAGED_AT, STATE, END_DATE
            ) VALUES (
                '{rel['id']}', 
                {impl_date_sql}, 
                {report_date_sql}, 
                {rel['stop_code']},
                '{safe_string(rel['stop_name'])}', 
                '{safe_string(rel['road_name'])}', 
                '{rel['status']}', 
                '{safe_string(rel['distance_change_raw'])}',
                {rel['downstream_m']}, 
                {rel['lateral_m']}, 
                {new_lat if new_lat is not None else 'NULL'}, 
                {new_lon if new_lon is not None else 'NULL'},
                '{safe_string(rel['services_affected'])}',
                '{safe_string(current['BUS_STOP_NAME'])}', 
                '{safe_string(current['ROAD_NAME'])}',
                {current_lat if current_lat is not None else 'NULL'},
                {current_lon if current_lon is not None else 'NULL'},
                {has_pids_sql},
                {has_light_sql},
                {current_marker if current_marker is not None else 'NULL'},
                '{rel['staged_by']}', 
                '{rel['staged_at']}',
                'STAGED',
                {end_date_sql}
            )
            """
            session.sql(sql).collect()
        
        return True, None
    except Exception as e:
        return False, str(e)

def delete_staged_relocation(stage_id):
    try:
        session.sql(f"DELETE FROM {SCHEMA_PATH}.STAGED_RELOCATIONS WHERE STAGE_ID = '{stage_id}'").collect()
        return True, None
    except Exception as e:
        return False, str(e)

def update_relocation_state(stage_id, new_state, user_id, notes=None, committed_report_date=None):
    """Update the state of a relocation."""
    try:
        notes_sql = f"'{safe_string(notes)}'" if notes else 'NULL'
        report_date_sql = f"'{committed_report_date}'" if committed_report_date else 'NULL'
        
        sql = f"""
        UPDATE {SCHEMA_PATH}.STAGED_RELOCATIONS 
        SET STATE = '{new_state}',
            STATE_CHANGED_AT = CURRENT_TIMESTAMP(),
            STATE_CHANGED_BY = '{user_id}',
            STATE_NOTES = {notes_sql},
            COMMITTED_REPORT_DATE = {report_date_sql}
        WHERE STAGE_ID = '{stage_id}'
        """
        session.sql(sql).collect()
        return True, None
    except Exception as e:
        return False, str(e)

def load_staged_remeasurements(states=None):
    """
    Load staged remeasurements from Snowflake.
    
    Args:
        states: List of states to include. Default is ['STAGED'] only.
    """
    if states is None:
        states = ['STAGED']
    
    states_str = "', '".join(states)
    query = f"""
    SELECT * FROM {SCHEMA_PATH}.STAGED_REMEASUREMENTS 
    WHERE STATE IN ('{states_str}')
    ORDER BY STAGED_AT DESC
    """
    
    try:
        df = session.sql(query).to_pandas()
        remeasurements = []
        
        for _, row in df.iterrows():
            # Calculate warnings (large changes vs current distance)
            warnings = []
            if row['CURRENT_PHYS_DIST'] and row['CURRENT_PHYS_DIST'] > 0 and row.get('STATE', 'STAGED') != 'CANCELLED':
                pct_change = abs(row['DISTANCE_CHANGE'] / row['CURRENT_PHYS_DIST'] * 100)
                if pct_change > 20:
                    warnings.append(
                        f"New distance differs from current by more than 20% ({pct_change:.1f}%)."
                    )
                if abs(row['DISTANCE_CHANGE'] * 1000) > 200:
                    warnings.append(
                        "Absolute change in physical distance is more than 200m."
                    )
            
            remeasurements.append({
                'id': row['STAGE_ID'],
                'start_code': row['START_BUS_STOP_CODE'],
                'end_code': row['END_BUS_STOP_CODE'],
                'start_name': row['START_STOP_NAME'],
                'end_name': row['END_STOP_NAME'],
                'current_fare_distance': row['CURRENT_FARE_DIST'],
                'current_phys_distance': row['CURRENT_PHYS_DIST'],
                'new_distance': row['NEW_DISTANCE'],
                'distance_change': row['DISTANCE_CHANGE'],
                'effective_date': row['EFFECTIVE_DATE'],
                'report_date': row['REPORT_DATE'],
                'description_of_change': row.get('DESCRIPTION_OF_CHANGE'),
                'warnings': warnings,
                'staged_by': row['STAGED_BY'],
                'staged_at': row['STAGED_AT'],
                'state': row.get('STATE', 'STAGED'),
                'state_changed_at': row.get('STATE_CHANGED_AT'),
                'state_changed_by': row.get('STATE_CHANGED_BY'),
                'state_notes': row.get('STATE_NOTES'),
                'committed_report_date': row.get('COMMITTED_REPORT_DATE')
            })
        
        return remeasurements
    except Exception as e:
        st.error(f"Error loading staged remeasurements: {e}")
        return []

def save_staged_remeasurements(remeasurements):
    """Save staged remeasurements to Snowflake (only STAGED ones)."""
    try:
        # Only delete STAGED records
        session.sql(f"DELETE FROM {SCHEMA_PATH}.STAGED_REMEASUREMENTS WHERE STATE = 'STAGED'").collect()
        
        for r in remeasurements:
            # Skip if not STAGED
            if r.get('state', 'STAGED') != 'STAGED':
                continue
            
            # Handle NaN fare distance
            current_fare = r['current_fare_distance']
            if current_fare is None or pd.isna(current_fare):
                current_fare_sql = 'NULL'
            else:
                current_fare_sql = f"{current_fare:.2f}"
            
            # Handle NULL dates
            eff_date_sql = f"'{r['effective_date']}'" if r['effective_date'] else 'NULL'
            report_date_sql = f"'{r['report_date']}'" if r['report_date'] else 'NULL'
            
            desc_sql = f"'{safe_string(r.get('description_of_change'))}'" if r.get('description_of_change') else 'NULL'
            sql = f"""
            INSERT INTO {SCHEMA_PATH}.STAGED_REMEASUREMENTS (
                STAGE_ID, START_BUS_STOP_CODE, END_BUS_STOP_CODE,
                START_STOP_NAME, END_STOP_NAME, CURRENT_FARE_DIST, CURRENT_PHYS_DIST,
                NEW_DISTANCE, DISTANCE_CHANGE, EFFECTIVE_DATE, REPORT_DATE,
                DESCRIPTION_OF_CHANGE, STAGED_BY, STAGED_AT, STATE
            ) VALUES (
                '{r['id']}', {r['start_code']}, {r['end_code']},
                '{safe_string(r['start_name'])}', '{safe_string(r['end_name'])}',
                {current_fare_sql}, 
                {r['current_phys_distance']:.2f},
                {r['new_distance']:.2f}, {r['distance_change']:.2f},
                {eff_date_sql}, {report_date_sql},
                {desc_sql},
                '{r['staged_by']}', '{r['staged_at']}',
                'STAGED'
            )
            """
            session.sql(sql).collect()
        
        return True, None
    except Exception as e:
        return False, str(e)

def delete_staged_remeasurement(stage_id):
    try:
        session.sql(f"DELETE FROM {SCHEMA_PATH}.STAGED_REMEASUREMENTS WHERE STAGE_ID = '{stage_id}'").collect()
        return True, None
    except Exception as e:
        return False, str(e)

def update_remeasurement_state(stage_id, new_state, user_id, notes=None, committed_report_date=None):
    """Update the state of a remeasurement."""
    try:
        notes_sql = f"'{safe_string(notes)}'" if notes else 'NULL'
        report_date_sql = f"'{committed_report_date}'" if committed_report_date else 'NULL'
        
        sql = f"""
        UPDATE {SCHEMA_PATH}.STAGED_REMEASUREMENTS 
        SET STATE = '{new_state}',
            STATE_CHANGED_AT = CURRENT_TIMESTAMP(),
            STATE_CHANGED_BY = '{user_id}',
            STATE_NOTES = {notes_sql},
            COMMITTED_REPORT_DATE = {report_date_sql}
        WHERE STAGE_ID = '{stage_id}'
        """
        session.sql(sql).collect()
        return True, None
    except Exception as e:
        return False, str(e)

def load_staged_service_variations(states=None):
    """Load staged service variations."""
    if states is None:
        states = ['STAGED']
    
    states_str = "', '".join(states)
    query = f"""
    SELECT * FROM {SCHEMA_PATH}.STAGED_SERVICE_VARIATIONS 
    WHERE STATE IN ('{states_str}')
    ORDER BY STAGED_AT DESC
    """
    
    try:
        df = session.sql(query).to_pandas()
        variations = []
        
        for _, row in df.iterrows():
            route_data = json.loads(row['ROUTE_DATA']) if row['ROUTE_DATA'] else {}
            
            variations.append({
                'id': row['STAGE_ID'],
                'service_num': row['SERVICE_NUM'],
                'direction': row['DIRECTION'],
                'effective_date': row['EFFECTIVE_DATE'],
                'report_date': row['REPORT_DATE'],
                'route_data': route_data,
                'staged_by': row['STAGED_BY'],
                'staged_at': row['STAGED_AT'],
                'state': row.get('STATE', 'STAGED'),
                'state_changed_at': row.get('STATE_CHANGED_AT'),
                'state_changed_by': row.get('STATE_CHANGED_BY'),
                'state_notes': row.get('STATE_NOTES'),
                'committed_report_date': row.get('COMMITTED_REPORT_DATE')
            })
        
        return variations
    except Exception as e:
        st.error(f"Error loading staged service variations: {e}")
        return []

def save_staged_service_variation(variation):
    """Save a single staged service variation."""
    try:
        # Handle NULL dates
        eff_date_sql = f"'{variation['effective_date']}'" if variation['effective_date'] else 'NULL'
        report_date_sql = f"'{variation['report_date']}'" if variation['report_date'] else 'NULL'
        
        # Serialize route data to JSON
        route_data_json = json.dumps(variation['route_data'])
        
        sql = f"""
        INSERT INTO {SCHEMA_PATH}.STAGED_SERVICE_VARIATIONS (
            STAGE_ID, SERVICE_NUM, DIRECTION, EFFECTIVE_DATE, REPORT_DATE,
            ROUTE_DATA, STAGED_BY, STAGED_AT, STATE
        ) VALUES (
            '{variation['id']}',
            '{safe_string(variation['service_num'])}',
            {variation['direction']},
            {eff_date_sql},
            {report_date_sql},
            '{safe_string(route_data_json)}',
            '{variation['staged_by']}',
            '{variation['staged_at']}',
            'STAGED'
        )
        """
        session.sql(sql).collect()
        return True, None
    except Exception as e:
        return False, str(e)

def update_staged_service_variation(variation):
    """Update an existing staged service variation."""
    try:
        # Handle NULL dates
        eff_date_sql = f"'{variation['effective_date']}'" if variation['effective_date'] else 'NULL'
        report_date_sql = f"'{variation['report_date']}'" if variation['report_date'] else 'NULL'
        
        # Serialize route data to JSON
        route_data_json = json.dumps(variation['route_data'])
        
        sql = f"""
        UPDATE {SCHEMA_PATH}.STAGED_SERVICE_VARIATIONS 
        SET EFFECTIVE_DATE = {eff_date_sql},
            REPORT_DATE = {report_date_sql},
            ROUTE_DATA = '{safe_string(route_data_json)}'
        WHERE STAGE_ID = '{variation['id']}'
        """
        session.sql(sql).collect()
        return True, None
    except Exception as e:
        return False, str(e)

def delete_staged_service_variation(stage_id):
    """Delete a staged service variation."""
    try:
        session.sql(f"DELETE FROM {SCHEMA_PATH}.STAGED_SERVICE_VARIATIONS WHERE STAGE_ID = '{stage_id}'").collect()
        return True, None
    except Exception as e:
        return False, str(e)

def update_service_variation_state(stage_id, new_state, user_id, notes=None, committed_report_date=None):
    """Update the state of a service variation."""
    try:
        notes_sql = f"'{safe_string(notes)}'" if notes else 'NULL'
        report_date_sql = f"'{committed_report_date}'" if committed_report_date else 'NULL'
        
        sql = f"""
        UPDATE {SCHEMA_PATH}.STAGED_SERVICE_VARIATIONS 
        SET STATE = '{new_state}',
            STATE_CHANGED_AT = CURRENT_TIMESTAMP(),
            STATE_CHANGED_BY = '{user_id}',
            STATE_NOTES = {notes_sql},
            COMMITTED_REPORT_DATE = {report_date_sql}
        WHERE STAGE_ID = '{stage_id}'
        """
        session.sql(sql).collect()
        return True, None
    except Exception as e:
        return False, str(e)

def load_staged_stop_location_updates(states=None):
    """Load staged stop location updates."""
    if states is None:
        states = ['STAGED']
    
    states_str = "', '".join(states)
    query = f"""
    SELECT * FROM {SCHEMA_PATH}.STAGED_STOP_LOCATION_UPDATES 
    WHERE STATE IN ('{states_str}')
    ORDER BY STAGED_AT DESC
    """
    
    try:
        df = session.sql(query).to_pandas()
        updates = []
        
        for _, row in df.iterrows():
            updates.append({
                'id': row['STAGE_ID'],
                'stop_code': row['STOP_CODE'],
                'current_stop_name': row['CURRENT_STOP_NAME'],
                'current_road_name': row['CURRENT_ROAD_NAME'],
                'current_latitude': row['CURRENT_LATITUDE'],
                'current_longitude': row['CURRENT_LONGITUDE'],
                'new_latitude': row['NEW_LATITUDE'],
                'new_longitude': row['NEW_LONGITUDE'],
                'effective_date': row['EFFECTIVE_DATE'],
                'report_date': row['REPORT_DATE'],
                'staged_by': row['STAGED_BY'],
                'staged_at': row['STAGED_AT'],
                'state': row.get('STATE', 'STAGED'),
                'state_changed_at': row.get('STATE_CHANGED_AT'),
                'state_changed_by': row.get('STATE_CHANGED_BY'),
                'state_notes': row.get('STATE_NOTES'),
                'committed_report_date': row.get('COMMITTED_REPORT_DATE')
            })
        
        return updates
    except Exception as e:
        st.error(f"Error loading staged stop location updates: {e}")
        return []

def save_staged_stop_location_update(update):
    """Save a staged stop location update."""
    try:
        eff_date_sql = f"'{update['effective_date']}'" if update['effective_date'] else 'NULL'
        report_date_sql = f"'{update['report_date']}'" if update['report_date'] else 'NULL'
        
        current_lat_sql = update['current_latitude'] if update['current_latitude'] is not None else 'NULL'
        current_lon_sql = update['current_longitude'] if update['current_longitude'] is not None else 'NULL'
        new_lat_sql = update['new_latitude'] if update['new_latitude'] is not None else 'NULL'
        new_lon_sql = update['new_longitude'] if update['new_longitude'] is not None else 'NULL'
        
        sql = f"""
        INSERT INTO {SCHEMA_PATH}.STAGED_STOP_LOCATION_UPDATES (
            STAGE_ID, STOP_CODE,
            CURRENT_STOP_NAME, CURRENT_ROAD_NAME, CURRENT_LATITUDE, CURRENT_LONGITUDE,
            NEW_LATITUDE, NEW_LONGITUDE,
            EFFECTIVE_DATE, REPORT_DATE,
            STAGED_BY, STAGED_AT, STATE
        ) VALUES (
            '{update['id']}', {update['stop_code']},
            '{safe_string(update['current_stop_name'])}', '{safe_string(update['current_road_name'])}',
            {current_lat_sql}, {current_lon_sql},
            {new_lat_sql}, {new_lon_sql},
            {eff_date_sql}, {report_date_sql},
            '{update['staged_by']}', '{update['staged_at']}',
            'STAGED'
        )
        """
        session.sql(sql).collect()
        return True, None
    except Exception as e:
        return False, str(e)

def update_staged_stop_location_update(update):
    """Update an existing staged stop location update."""
    try:
        eff_date_sql = f"'{update['effective_date']}'" if update['effective_date'] else 'NULL'
        report_date_sql = f"'{update['report_date']}'" if update['report_date'] else 'NULL'
        new_lat_sql = update['new_latitude'] if update['new_latitude'] is not None else 'NULL'
        new_lon_sql = update['new_longitude'] if update['new_longitude'] is not None else 'NULL'
        
        sql = f"""
        UPDATE {SCHEMA_PATH}.STAGED_STOP_LOCATION_UPDATES 
        SET NEW_LATITUDE = {new_lat_sql},
            NEW_LONGITUDE = {new_lon_sql},
            EFFECTIVE_DATE = {eff_date_sql},
            REPORT_DATE = {report_date_sql}
        WHERE STAGE_ID = '{update['id']}'
        """
        session.sql(sql).collect()
        return True, None
    except Exception as e:
        return False, str(e)

def delete_staged_stop_location_update(stage_id):
    """Delete a staged stop location update."""
    try:
        session.sql(f"DELETE FROM {SCHEMA_PATH}.STAGED_STOP_LOCATION_UPDATES WHERE STAGE_ID = '{stage_id}'").collect()
        return True, None
    except Exception as e:
        return False, str(e)

def update_stop_location_state(stage_id, new_state, user_id, notes=None, committed_report_date=None):
    """Update the state of a stop location update."""
    try:
        notes_sql = f"'{safe_string(notes)}'" if notes else 'NULL'
        report_date_sql = f"'{committed_report_date}'" if committed_report_date else 'NULL'
        
        sql = f"""
        UPDATE {SCHEMA_PATH}.STAGED_STOP_LOCATION_UPDATES 
        SET STATE = '{new_state}',
            STATE_CHANGED_AT = CURRENT_TIMESTAMP(),
            STATE_CHANGED_BY = '{user_id}',
            STATE_NOTES = {notes_sql},
            COMMITTED_REPORT_DATE = {report_date_sql}
        WHERE STAGE_ID = '{stage_id}'
        """
        session.sql(sql).collect()
        return True, None
    except Exception as e:
        return False, str(e)

def check_stop_location_update_complete(update):
    """
    Check if a stop location update is complete.
    Returns: (is_complete, missing_items)
    """
    missing = []
    
    if not update.get('effective_date'):
        missing.append("Effective date not set")
    
    if update.get('new_latitude') is None or update.get('new_longitude') is None:
        missing.append("New location not set")
    
    return len(missing) == 0, missing

def create_empty_stop_location_update_df():
    """Empty DataFrame for stop location update data editor."""
    return pd.DataFrame({
        'Stop Code': pd.Series(dtype='int64'),
        'New Latitude': pd.Series(dtype='float64'),
        'New Longitude': pd.Series(dtype='float64'),
        'Effective Date': pd.Series(dtype='datetime64[ns]')
    })

def _stop_location_update_sort_key(u):
    """Sort key for stop location updates: effective date then stop code."""
    eff = u.get('effective_date')
    if eff is None or (isinstance(eff, float) and pd.isna(eff)):
        eff_key = pd.Timestamp.max
    else:
        try:
            eff_key = pd.to_datetime(eff)
        except Exception:
            eff_key = pd.Timestamp.max
    code = u.get('stop_code') or 0
    try:
        code = int(code)
    except (TypeError, ValueError):
        code = 0
    return (eff_key, code)

def staged_stop_location_updates_to_df(staged):
    """Convert staged stop location updates to DataFrame for data editor."""
    if not staged:
        return create_empty_stop_location_update_df()
    sorted_staged = sorted(staged, key=_stop_location_update_sort_key)
    df = pd.DataFrame([{
        'Stop Code': u['stop_code'],
        'New Latitude': u.get('new_latitude'),
        'New Longitude': u.get('new_longitude'),
        'Effective Date': u.get('effective_date')
    } for u in sorted_staged])
    df['Effective Date'] = pd.to_datetime(df['Effective Date'], errors='coerce')
    return df

def process_stop_location_update_df(df, report_date, user_id):
    """
    Process edited stop location update DataFrame and return (records, errors).
    For new rows (no existing id), looks up stop by code to get current name/coords.
    """
    records = []
    errors = []
    df = clean_dataframe(df)
    
    for idx, row in df.iterrows():
        stop_code_val = row.get('Stop Code')
        if pd.isna(stop_code_val):
            continue
        try:
            stop_code = int(stop_code_val)
        except (TypeError, ValueError):
            errors.append(f"Row {idx + 1}: Invalid Stop Code")
            continue
        if stop_code > 99999:
            errors.append(f"Row {idx + 1}: Stop Code must be 5 digits")
            continue
        
        new_lat = row.get('New Latitude')
        new_lon = row.get('New Longitude')
        if pd.isna(new_lat) or pd.isna(new_lon):
            errors.append(f"Row {idx + 1} (Stop {stop_code}): New Latitude and Longitude required")
            continue
        new_lat = float(new_lat)
        new_lon = float(new_lon)
        
        eff_date = None
        report_date_calc = None
        if pd.notna(row.get('Effective Date')):
            eff_date = pd.to_datetime(row['Effective Date']).date()
            report_date_calc = calculate_report_date(eff_date)
        
        # Lookup current stop for name/road/current coords (for new records or display)
        current_stop = get_stop_by_code(stop_code, report_date)
        current_stop_name = ''
        current_road_name = ''
        current_lat = None
        current_lon = None
        if current_stop is not None:
            current_stop_name = current_stop.get('BUS_STOP_NAME') or ''
            current_road_name = current_stop.get('ROAD_NAME') or ''
            if pd.notna(current_stop.get('LATITUDE')):
                current_lat = float(current_stop['LATITUDE'])
            if pd.notna(current_stop.get('LONGITUDE')):
                current_lon = float(current_stop['LONGITUDE'])
        
        records.append({
            'id': str(uuid.uuid4()),
            'stop_code': stop_code,
            'current_stop_name': current_stop_name,
            'current_road_name': current_road_name,
            'current_latitude': current_lat,
            'current_longitude': current_lon,
            'new_latitude': new_lat,
            'new_longitude': new_lon,
            'effective_date': eff_date,
            'report_date': report_date_calc,
            'staged_by': user_id,
            'staged_at': pd.Timestamp.now().isoformat()
        })
    
    return records, errors

def get_stop_location_update_editor_config():
    """Column config for stop location update data editor."""
    return {
        "Stop Code": st.column_config.NumberColumn(required=True, min_value=0, max_value=99999, format="%d"),
        "New Latitude": st.column_config.NumberColumn(required=True, format="%.6f"),
        "New Longitude": st.column_config.NumberColumn(required=True, format="%.6f"),
        "Effective Date": st.column_config.DateColumn(required=False, help="Leave empty if date not yet confirmed")
    }

# -----------------------------------------------------------------------------
# 7. DATAFRAME CONVERSION FUNCTIONS
# -----------------------------------------------------------------------------

def create_empty_relocation_df():
    return pd.DataFrame({
        'Implementation Date': pd.Series(dtype='datetime64[ns]'),
        'Stop Code': pd.Series(dtype='int64'),
        'Stop Name': pd.Series(dtype='str'),
        'Road': pd.Series(dtype='str'),
        'Status': pd.Series(dtype='str'),
        'Distance Change': pd.Series(dtype='str'),
        'Services Affected': pd.Series(dtype='str'),
        'New Latitude': pd.Series(dtype='float64'),
        'New Longitude': pd.Series(dtype='float64'),
        'End Date': pd.Series(dtype='datetime64[ns]')
    })

def _relocation_sort_key(rel):
    """
    Sort relocations by effective/implementation date, then by stop code.
    Null or unparsable dates are pushed to the end.
    """
    eff = rel.get('implementation_date')
    if eff is None or (isinstance(eff, float) and pd.isna(eff)):
        eff_key = pd.Timestamp.max
    else:
        try:
            eff_key = pd.to_datetime(eff)
        except Exception:
            eff_key = pd.Timestamp.max
    stop_code = rel.get('stop_code')
    try:
        stop_key = int(stop_code) if stop_code is not None else 0
    except Exception:
        stop_key = 0
    return (eff_key, stop_key)

def staged_relocations_to_df(staged):
    if not staged:
        return create_empty_relocation_df()
    # Sort by Implementation Date, then Stop Code for consistent ordering
    sorted_staged = sorted(staged, key=_relocation_sort_key)
    df = pd.DataFrame([{
        'Implementation Date': r['implementation_date'],
        'Stop Code': r['stop_code'],
        'Stop Name': r['stop_name'],
        'Road': r['road_name'],
        'Status': r['status'],
        'Distance Change': r['distance_change_raw'],
        'Services Affected': r['services_affected'],
        'New Latitude': r['new_latitude'],
        'New Longitude': r['new_longitude'],

        'End Date': r.get('end_date')
    } for r in sorted_staged])
    # Ensure date columns are datetime type (handles None values)
    df['Implementation Date'] = pd.to_datetime(df['Implementation Date'], errors='coerce')
    df['End Date'] = pd.to_datetime(df['End Date'], errors='coerce')
    # Final safeguard: ensure dataframe itself is sorted by date then stop code
    df = df.sort_values(
        by=['Implementation Date', 'Stop Code'],
        ascending=[True, True],
        na_position='last'
    ).reset_index(drop=True)
    return df

def process_relocation_df(df, report_date, user_id):
    staged_records, errors = [], []
    
    # Clean the dataframe first
    df = clean_dataframe(df)
    
    for idx, row in df.iterrows():
        if pd.isna(row['Stop Code']):
            continue
        
        stop_code = int(row['Stop Code'])
        
        # Allow null implementation date (pending indefinitely)
        impl_date = None
        report_date_calc = None
        if pd.notna(row['Implementation Date']):
            impl_date = pd.to_datetime(row['Implementation Date']).date()
            report_date_calc = calculate_report_date(impl_date)

        # Optional end date (primarily for Interim/Temporary relocations)
        end_date = None
        if 'End Date' in df.columns and pd.notna(row.get('End Date')):
            try:
                end_date = pd.to_datetime(row['End Date']).date()
            except Exception:
                errors.append(f"Row {idx + 1} (Stop {stop_code}): Could not parse End Date")
                continue
        
        current_stop = get_stop_by_code(stop_code, report_date)
        if current_stop is None:
            errors.append(f"Row {idx + 1}: Stop {stop_code} not found")
            continue
        
        # Clean and parse distance change
        distance_change_raw = clean_input_string(row['Distance Change'])
        distance_info = parse_distance_change(distance_change_raw)
        if distance_info['downstream_m'] == 0 and distance_info['lateral_m'] == 0:
            errors.append(f"Row {idx + 1} (Stop {stop_code}): Could not parse '{distance_change_raw}'")
            continue
        
        link_changes = calculate_link_changes(stop_code, distance_info['downstream_m'], report_date)
        
        # Clean string fields
        stop_name = clean_input_string(row['Stop Name']) if pd.notna(row['Stop Name']) else ''
        road_name = clean_input_string(row['Road']) if pd.notna(row['Road']) else ''
        status = clean_input_string(row['Status']) if pd.notna(row['Status']) else 'Interim'
        services_affected = clean_input_string(row['Services Affected']) if pd.notna(row['Services Affected']) else ''
        
        staged_records.append({
            'id': str(uuid.uuid4()),
            'implementation_date': impl_date,
            'end_date': end_date,
            'report_date': report_date_calc,
            'stop_code': stop_code,
            'stop_name': stop_name,
            'road_name': road_name,
            'status': status,
            'distance_change_raw': distance_change_raw,
            'downstream_m': distance_info['downstream_m'],
            'lateral_m': distance_info['lateral_m'],
            'services_affected': services_affected,
            'current_stop': current_stop.to_dict(),
            'new_latitude': row['New Latitude'] if pd.notna(row['New Latitude']) else None,
            'new_longitude': row['New Longitude'] if pd.notna(row['New Longitude']) else None,
            'link_changes': link_changes,
            'staged_by': user_id,
            'staged_at': pd.Timestamp.now()
        })
    
    return staged_records, errors

def check_relocation_complete(relocation):
    """
    Check if a relocation has all required data for commit.
    Location data is optional but will be flagged.
    Returns: (is_complete, missing_items, warnings)
    """
    missing = []
    warnings = []
    
    # Required fields
    if not relocation.get('stop_code'):
        missing.append("Stop code")
    
    if not relocation.get('implementation_date'):
        missing.append("Implementation date")
    
    # Optional but flagged - location data
    if relocation.get('new_latitude') is None or relocation.get('new_longitude') is None:
        warnings.append("Location data not set")

    # Optional but important for Interim/Temporary relocations: end date
    status = (relocation.get('status') or "").strip()
    if status in ("Interim", "Temporary") and not relocation.get('end_date'):
        warnings.append("End date not set for Interim/Temporary relocation")
    
    return len(missing) == 0, missing, warnings

def get_relocation_editor_config():
    return {
        "Implementation Date": st.column_config.DateColumn(
            required=False,  # Changed to False
            help="Leave empty if date is not yet confirmed"
        ),
        "End Date": st.column_config.DateColumn(
            required=False,
            help="For Interim/Temporary relocations, when this relocation is expected to end"
        ),
        "Stop Code": st.column_config.NumberColumn(required=True, min_value=0, max_value=99999, format="%d"),
        "Stop Name": st.column_config.TextColumn(required=True),
        "Road": st.column_config.TextColumn(required=True),
        "Status": st.column_config.SelectboxColumn(required=True, options=["Interim", "Temporary", "Permanent", "Relocated"], default="Interim"),
        "Distance Change": st.column_config.TextColumn(required=True, help="e.g., '68m Downstream, 23m Lateral'"),
        "New Latitude": st.column_config.NumberColumn(format="%.6f"),
        "New Longitude": st.column_config.NumberColumn(format="%.6f"),
        "Services Affected": st.column_config.TextColumn()
    }

def display_relocation_history(relocations, state):
    """Display relocation history for a given state."""
    if not relocations:
        st.info(f"No {state.lower()} relocations.")
        return

    # Sort relocations by effective date then stop code
    sorted_relocs = sorted(relocations, key=_relocation_sort_key)

    history_df = pd.DataFrame([{
        'Stop Code': r['stop_code'],
        'Name': r['stop_name'],
        'Road': r['road_name'],
        'Status': r['status'],
        'Movement': format_movement(r['downstream_m'], r['lateral_m']),
        'Effective Date': r['implementation_date'] if r['implementation_date'] else 'Not set',
        'End Date': r.get('end_date') if r.get('end_date') else 'Not set',
        'State Changed': r['state_changed_at'],
        'Changed By': r['state_changed_by'],
        'Notes': r['state_notes'] if r['state_notes'] else '-'
    } for r in sorted_relocs])
    
    st.dataframe(
        history_df,
        width='stretch',
        hide_index=True,
        column_config={
            "Stop Code": st.column_config.NumberColumn(format="%d"),
            "Effective Date": st.column_config.TextColumn(),
            "End Date": st.column_config.TextColumn(),
            "State Changed": st.column_config.DatetimeColumn()
        }
    )
    
    # Expandable details
    for rel in sorted_relocs:
        with st.expander(f"Details: Stop {rel['stop_code']} - {rel['stop_name']}"):
            col1, col2 = st.columns(2)
            
            with col1:
                st.markdown(f"""
                **Stop Details:**
                - Code: {rel['stop_code']}
                - Name: {rel['stop_name']}
                - Road: {rel['road_name']}
                - Status: {rel['status']}
                - Movement: {format_movement(rel['downstream_m'], rel['lateral_m'])}
                """)
                
                end_date = rel.get('end_date')
                if end_date:
                    st.markdown(f"- End Date: {end_date}")
                
                if rel['new_latitude'] and rel['new_longitude']:
                    st.markdown(f"- Location: ({rel['new_latitude']:.6f}, {rel['new_longitude']:.6f})")
            
            with col2:
                st.markdown(f"""
                **State Info:**
                - State: {CHANGE_STATES[rel['state']]['icon']} {CHANGE_STATES[rel['state']]['label']}
                - Changed At: {rel['state_changed_at']}
                - Changed By: {rel['state_changed_by']}
                - Notes: {rel['state_notes'] or '-'}
                """)
                
                if rel['committed_report_date']:
                    st.markdown(f"- Report Date: {rel['committed_report_date']}")


def get_relocations_ending_soon(relocations, within_days):
    """
    Find Interim/Temporary relocations whose end dates are near or overdue.
    Returns (ending_soon, overdue).
    """
    if not relocations or within_days is None or within_days <= 0:
        return [], []
    
    today = date.today()
    deadline = today + timedelta(days=within_days)
    ending_soon = []
    overdue = []
    
    for r in relocations:
        status = (r.get('status') or "").strip()
        state = (r.get('state') or "").strip()
        # Only care about active (non-postponed / non-cancelled) Interim/Temporary relocations
        if status not in ("Interim", "Temporary") or state in ("POSTPONED", "CANCELLED"):
            continue
        
        end_date = r.get('end_date')
        if end_date is None or (isinstance(end_date, float) and pd.isna(end_date)):
            continue
        
        # Normalise to date
        if isinstance(end_date, pd.Timestamp):
            end_date = end_date.date()
        elif isinstance(end_date, str):
            try:
                end_date = pd.to_datetime(end_date).date()
            except Exception:
                continue
        
        if end_date < today:
            overdue.append({**r, "end_date": end_date})
        elif today <= end_date <= deadline:
            ending_soon.append({**r, "end_date": end_date})
    
    return ending_soon, overdue

def get_staged_relocations_for_report(report_date, previous_report_date):
    """
    Get staged relocations for this report.
    - Eligible: effective date is BETWEEN previous and current report date
    - Pending: effective date is after current report OR null (indefinitely pending)
    """
    all_staged = load_staged_relocations(report_date)
    
    eligible = []
    pending = []
    
    for rel in all_staged:
        eff_date = rel['implementation_date']
        
        # Null date = indefinitely pending
        if eff_date is None:
            pending.append(rel)
            continue
        
        if isinstance(eff_date, str):
            eff_date = pd.to_datetime(eff_date).date()
        
        # Include if effective date is > previous report and <= current report
        if previous_report_date < eff_date <= report_date:
            eligible.append(rel)
        else:
            pending.append(rel)

    # Sort both groups by effective date then stop code
    eligible_sorted = sorted(eligible, key=_relocation_sort_key)
    pending_sorted = sorted(pending, key=_relocation_sort_key)
    
    return eligible_sorted, pending_sorted

def create_empty_remeasurement_df():
    return pd.DataFrame({
        'Link': pd.Series(dtype='str'),
        'Distance (km)': pd.Series(dtype='float64'),
        'Description of change': pd.Series(dtype='str'),
        'Effective Date': pd.Series(dtype='datetime64[ns]')
    })

def _remeasurement_sort_key(rem):
    """
    Sort remeasurements by effective date, then by link (start_code, end_code).
    Null or unparsable dates are pushed to the end.
    """
    eff = rem.get('effective_date')
    if eff is None or (isinstance(eff, float) and pd.isna(eff)):
        eff_key = pd.Timestamp.max
    else:
        try:
            eff_key = pd.to_datetime(eff)
        except Exception:
            eff_key = pd.Timestamp.max
    start = rem.get('start_code')
    end = rem.get('end_code')
    try:
        start_key = int(start) if start is not None else 0
    except Exception:
        start_key = 0
    try:
        end_key = int(end) if end is not None else 0
    except Exception:
        end_key = 0
    return (eff_key, start_key, end_key)

def staged_remeasurements_to_df(staged):
    if not staged:
        return create_empty_remeasurement_df()
    # Sort staged remeasurements by Date then Link for consistent ordering
    sorted_staged = sorted(staged, key=_remeasurement_sort_key)
    df = pd.DataFrame([{
        'Link': f"{r['start_code']}-{r['end_code']}",
        'Distance (km)': r['new_distance'],
        'Description of change': r.get('description_of_change') or '',
        'Effective Date': r['effective_date']
    } for r in sorted_staged])
    # Ensure Effective Date column is datetime type (handles None values)
    df['Effective Date'] = pd.to_datetime(df['Effective Date'], errors='coerce')
    # Final safeguard: sort dataframe itself by Effective Date then Link
    df = df.sort_values(
        by=['Effective Date', 'Link'],
        ascending=[True, True],
        na_position='last'
    ).reset_index(drop=True)
    return df

def process_remeasurement_df(df, report_date, user_id):
    staged_records, errors = [], []
    
    # Clean the dataframe first
    df = clean_dataframe(df)
    
    for idx, row in df.iterrows():
        # Clean and check link
        link_str = clean_input_string(row['Link'])
        if pd.isna(link_str) or not link_str:
            continue
        
        start_code, end_code = parse_link_code(link_str)
        if start_code is None:
            errors.append(f"Row {idx + 1}: Could not parse '{link_str}'")
            continue
        
        # Allow null effective date (pending indefinitely)
        eff_date = None
        report_date_calc = None
        if pd.notna(row['Effective Date']):
            eff_date = pd.to_datetime(row['Effective Date']).date()
            report_date_calc = calculate_report_date(eff_date)
        
        if pd.isna(row['Distance (km)']):
            errors.append(f"Row {idx + 1} (Link {start_code}-{end_code}): Distance required")
            continue
        
        new_distance = float(row['Distance (km)'])
        if new_distance < 0:
            errors.append(f"Row {idx + 1} (Link {start_code}-{end_code}): Distance cannot be negative")
            continue
        
        current_link = get_link_by_codes(start_code, end_code, report_date)
        if current_link is None:
            errors.append(f"Row {idx + 1}: Link {start_code}-{end_code} not found")
            continue
        
        current_phys = current_link['PHYSICAL_DISTANCE_KM']
        if pd.isna(current_phys):
            current_phys = 0.0
        
        desc = ''
        if 'Description of change' in row.index and pd.notna(row['Description of change']):
            desc = clean_input_string(str(row['Description of change'])) or ''
        staged_records.append({
            'id': str(uuid.uuid4()),
            'start_code': start_code,
            'end_code': end_code,
            'start_name': current_link['START_STOP_NAME'],
            'end_name': current_link['END_STOP_NAME'],
            'current_fare_distance': current_link['FARE_DISTANCE_KM'] if pd.notna(current_link['FARE_DISTANCE_KM']) else None,
            'current_phys_distance': current_phys,
            'new_distance': new_distance,
            'distance_change': new_distance - current_phys,
            'effective_date': eff_date,
            'report_date': report_date_calc,
            'description_of_change': desc or None,
            'warnings': [],
            'staged_by': user_id,
            'staged_at': pd.Timestamp.now()
        })
    
    return staged_records, errors

def display_remeasurement_history(remeasurements, state):
    """Display remeasurement history for a given state."""
    if not remeasurements:
        st.info(f"No {state.lower()} remeasurements.")
        return

    # Sort remeasurements by effective date then link
    sorted_rems = sorted(remeasurements, key=_remeasurement_sort_key)

    history_df = pd.DataFrame([{
        'Link': f"{r['start_code']} → {r['end_code']}",
        'From': r['start_name'],
        'To': r['end_name'],
        'New Distance': f"{r['new_distance']:.2f} km",
        'Change': f"{r['distance_change']:+.2f} km",
        'Effective Date': r['effective_date'] if r['effective_date'] else 'Not set',
        'Description': (_d[:80] + '…' if len(_d) > 80 else _d) if (_d := (r.get('description_of_change') or '')) else '-',
        'State Changed': r['state_changed_at'],
        'Changed By': r['state_changed_by'],
        'Notes': r['state_notes'] if r['state_notes'] else '-'
    } for r in sorted_rems])
    
    st.dataframe(
        history_df,
        width='stretch',
        hide_index=True,
        column_config={
            "Effective Date": st.column_config.TextColumn(),
            "State Changed": st.column_config.DatetimeColumn()
        }
    )

def get_remeasurement_editor_config():
    return {
        "Link": st.column_config.TextColumn(required=True, help="Format: 64601-64611"),
        "Distance (km)": st.column_config.NumberColumn(required=True, min_value=0.0, format="%.2f"),
        "Description of change": st.column_config.TextColumn(
            required=False,
            help="Brief description of why this remeasurement was made (e.g. road realignment, new measurement)"
        ),
        "Effective Date": st.column_config.DateColumn(
            required=False,
            help="Leave empty if date is not yet confirmed"
        )
    }

def get_sv_new_links_editor_config():
    """Column config for service variation new links (Effective Date required)."""
    return {
        "Link": st.column_config.TextColumn(required=True, help="Format: 64601-64611"),
        "Distance (km)": st.column_config.NumberColumn(required=True, min_value=0.0, format="%.2f"),
        "Description of change": st.column_config.TextColumn(
            required=False,
            help="Brief description of the change"
        ),
        "Effective Date": st.column_config.DateColumn(
            required=True,
            help="Effective date for this new link."
        )
    }

def get_staged_remeasurements_for_report(report_date, previous_report_date):
    """
    Get staged remeasurements for this report.
    - Eligible: effective date is BETWEEN previous and current report date
    - Pending: effective date is after current report OR null (indefinitely pending)
    """
    all_staged = load_staged_remeasurements()
    
    eligible = []
    pending = []
    
    for r in all_staged:
        eff_date = r['effective_date']
        
        # Null date = indefinitely pending
        if eff_date is None:
            pending.append(r)
            continue
        
        if isinstance(eff_date, str):
            eff_date = pd.to_datetime(eff_date).date()
        
        # Include if effective date is > previous report and <= current report
        if previous_report_date < eff_date <= report_date:
            eligible.append(r)
        else:
            pending.append(r)

    # Sort both groups by effective date then link
    eligible_sorted = sorted(eligible, key=_remeasurement_sort_key)
    pending_sorted = sorted(pending, key=_remeasurement_sort_key)
    
    return eligible_sorted, pending_sorted

def get_staged_service_variations_for_report(report_date, next_report_date):
    """
    Get staged service variations for this report.
    For service variations: effective date is BETWEEN current and next report date.
    """
    all_staged = load_staged_service_variations(states=['STAGED'])
    
    eligible = []
    pending = []
    
    for var in all_staged:
        eff_date = var['effective_date']
        
        # Null date = indefinitely pending
        if eff_date is None:
            pending.append(var)
            continue
        
        if isinstance(eff_date, str):
            eff_date = pd.to_datetime(eff_date).date()
        
        # For service variations: effective date is AFTER current report and <= next report
        if report_date < eff_date <= next_report_date:
            eligible.append(var)
        else:
            pending.append(var)
    
    return eligible, pending

# Batch service variation: single draft with only new_stops and new_links (no notifications)
SV_BATCH_SERVICE_NUM = '_batch_'

def get_sv_batch_draft():
    """Return the single staged batch service variation record, or None."""
    all_staged = load_staged_service_variations(states=['STAGED'])
    for var in all_staged:
        if var.get('service_num') == SV_BATCH_SERVICE_NUM and var.get('direction') == 0:
            return var
    return None

def service_variation_new_stops_to_df(new_stops):
    """Convert new_stops list to DataFrame for data editor."""
    if not new_stops:
        return pd.DataFrame({
            'Stop Code': pd.Series(dtype='int64'),
            'Stop Name': pd.Series(dtype='str'),
            'Road Name': pd.Series(dtype='str'),
            'Latitude': pd.Series(dtype='float64'),
            'Longitude': pd.Series(dtype='float64'),
            'Effective Date': pd.Series(dtype='datetime64[ns]')
        })
    rows = [{
        'Stop Code': s.get('stop_code'),
        'Stop Name': s.get('stop_name') or '',
        'Road Name': s.get('road_name') or '',
        'Latitude': s.get('latitude'),
        'Longitude': s.get('longitude'),
        'Effective Date': s.get('effective_date')
    } for s in new_stops]
    df = pd.DataFrame(rows)
    df['Effective Date'] = pd.to_datetime(df['Effective Date'], errors='coerce')
    return df

def service_variation_new_links_to_df(new_links):
    """Convert new_links list to DataFrame (same columns as remeasurement)."""
    if not new_links:
        return create_empty_remeasurement_df()
    sorted_links = sorted(new_links, key=lambda L: (
        pd.to_datetime(L.get('effective_date')) if L.get('effective_date') else pd.Timestamp.max,
        L.get('start_code') or 0,
        L.get('end_code') or 0
    ))
    df = pd.DataFrame([{
        'Link': f"{l['start_code']}-{l['end_code']}",
        'Distance (km)': l.get('distance'),
        'Description of change': l.get('description_of_change') or '',
        'Effective Date': l.get('effective_date')
    } for l in sorted_links])
    df['Effective Date'] = pd.to_datetime(df['Effective Date'], errors='coerce')
    return df

def process_sv_new_stops_df(df):
    """Process new stops data editor DataFrame; return (new_stops_list, errors)."""
    new_stops = []
    errors = []
    df = clean_dataframe(df)
    for idx, row in df.iterrows():
        if pd.isna(row.get('Stop Code')):
            continue
        try:
            stop_code = int(row['Stop Code'])
        except (TypeError, ValueError):
            errors.append(f"Row {idx + 1}: Invalid Stop Code")
            continue
        if stop_code > 99999:
            errors.append(f"Row {idx + 1}: Stop Code must be 5 digits")
            continue
        stop_name = clean_input_string(row.get('Stop Name')) if pd.notna(row.get('Stop Name')) else ''
        road_name = clean_input_string(row.get('Road Name')) if pd.notna(row.get('Road Name')) else ''
        lat = row.get('Latitude')
        lon = row.get('Longitude')
        if pd.notna(lat):
            lat = float(lat)
        else:
            lat = None
        if pd.notna(lon):
            lon = float(lon)
        else:
            lon = None
        eff_date = None
        if pd.notna(row.get('Effective Date')):
            eff_date = pd.to_datetime(row['Effective Date']).date()
        if eff_date is None:
            errors.append(f"Row {idx + 1} (Stop {stop_code}): Effective Date required")
            continue
        new_stops.append({
            'stop_code': stop_code,
            'stop_name': stop_name,
            'road_name': road_name,
            'latitude': lat,
            'longitude': lon,
            'effective_date': eff_date
        })
    return new_stops, errors

def get_sv_new_stops_editor_config():
    """Column config for service variation new stops data editor (all editable)."""
    return {
        "Stop Code": st.column_config.NumberColumn(required=True, min_value=0, max_value=99999, format="%d"),
        "Stop Name": st.column_config.TextColumn(required=False),
        "Road Name": st.column_config.TextColumn(required=False),
        "Latitude": st.column_config.NumberColumn(required=False, format="%.6f"),
        "Longitude": st.column_config.NumberColumn(required=False, format="%.6f"),
        "Effective Date": st.column_config.DateColumn(
            required=True,
            help="Effective date for this new stop."
        )
    }

def process_sv_new_links_df(df, report_date):
    """Process new links data editor DataFrame (same as remeasurement); return (new_links_list, errors)."""
    new_links = []
    errors = []
    df = clean_dataframe(df)
    for idx, row in df.iterrows():
        link_str = clean_input_string(row.get('Link'))
        if pd.isna(link_str) or not link_str:
            continue
        start_code, end_code = parse_link_code(link_str)
        if start_code is None:
            errors.append(f"Row {idx + 1}: Could not parse '{link_str}'")
            continue
        eff_date = None
        if pd.notna(row.get('Effective Date')):
            eff_date = pd.to_datetime(row['Effective Date']).date()
        if pd.isna(row.get('Distance (km)')):
            errors.append(f"Row {idx + 1} (Link {start_code}-{end_code}): Distance required")
            continue
        dist = float(row['Distance (km)'])
        if dist < 0:
            errors.append(f"Row {idx + 1} (Link {start_code}-{end_code}): Distance cannot be negative")
            continue
        if eff_date is None:
            errors.append(f"Row {idx + 1} (Link {start_code}-{end_code}): Effective Date required")
            continue
        desc = ''
        if pd.notna(row.get('Description of change')):
            desc = clean_input_string(str(row['Description of change'])) or ''
        new_links.append({
            'start_code': start_code,
            'end_code': end_code,
            'distance': dist,
            'description_of_change': desc or None,
            'effective_date': eff_date
        })
    return new_links, errors

def check_service_variation_complete(variation):
    """
    Check if a service variation has all required data for commit.
    Simplified model: only effective_date, new_stops (optional lat/lon), new_links (all with distance).
    Returns: (is_complete, missing_items, warnings)
    """
    missing = []
    warnings = []
    route_data = variation.get('route_data', {})
    
    # Check effective date - required
    if not variation.get('effective_date'):
        missing.append("Effective date not set")
    
    # Check new stops - location optional but flagged
    new_stops = route_data.get('new_stops', [])
    for stop in new_stops:
        if stop.get('latitude') is None or stop.get('longitude') is None:
            warnings.append(f"Stop {stop.get('stop_code', '?')}: Location not set")
    
    # Check new_links - each must have distance
    new_links = route_data.get('new_links', [])
    for link in new_links:
        if link.get('distance') is None:
            missing.append(f"Link {link.get('start_code', '?')}-{link.get('end_code', '?')}: Missing distance")
    
    return len(missing) == 0, missing, warnings

def get_staged_stop_location_updates_for_report(report_date, next_report_date):
    """Get staged stop location updates for this report."""
    all_staged = load_staged_stop_location_updates(states=['STAGED'])
    
    eligible = []
    pending = []
    
    for update in all_staged:
        eff_date = update['effective_date']
        
        if eff_date is None:
            pending.append(update)
            continue
        
        if isinstance(eff_date, str):
            eff_date = pd.to_datetime(eff_date).date()
        
        if report_date < eff_date <= next_report_date:
            eligible.append(update)
        else:
            pending.append(update)
    
    return eligible, pending

def generate_map_html(items, title="Bus Stop Coordinate Picker"):
    """
    Generate HTML file for map-based coordinate picking.
    
    Args:
        items: List of dicts with keys:
            - code: Stop code
            - name: Stop name
            - road: Road name
            - type: 'Relocation' or 'New Stop'
            - old_lat, old_lon: Current location (for relocations)
            - new_lat, new_lon: New location (if set)
            - has_coords: Boolean if new coords are set
            - dist: Distance in meters (for relocation radius)
            - info: Additional info text
        title: Page title
    
    Returns:
        HTML string
    """
    
    # Calculate center point
    center_lat = 1.3521
    center_lon = 103.8198
    
    # Try to center on first item with coordinates
    for item in items:
        if item.get('old_lat') and item.get('old_lon'):
            center_lat = item['old_lat']
            center_lon = item['old_lon']
            break
        elif item.get('new_lat') and item.get('new_lon'):
            center_lat = item['new_lat']
            center_lon = item['new_lon']
            break
    
    html = f"""<!DOCTYPE html>
<html>
<head>
    <title>{title}</title>
    <link rel="stylesheet" href="https://www.onemap.gov.sg/web-assets/libs/leaflet/leaflet.css" />
    <script src="https://www.onemap.gov.sg/web-assets/libs/leaflet/onemap-leaflet.js"></script>
    <style>
        * {{ box-sizing: border-box; }}
        body {{ margin: 0; padding: 0; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; }}
        
        #mapdiv {{ height: 100vh; width: 70%; float: left; }}
        #sidebar {{ height: 100vh; width: 30%; float: right; overflow-y: auto; background: #f8f9fa; border-left: 1px solid #ddd; }}
        
        .sidebar-header {{ 
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            color: white; 
            padding: 20px; 
            position: sticky;
            top: 0;
            z-index: 100;
        }}
        .sidebar-header h2 {{ margin: 0 0 5px 0; }}
        .sidebar-header p {{ margin: 0; opacity: 0.9; font-size: 0.9em; }}
        
        .sidebar-content {{ padding: 15px; }}
        
        /* Coordinate picker box */
        .coord-box {{ 
            background: white; 
            padding: 15px; 
            margin-bottom: 15px; 
            border: 2px solid #28a745; 
            border-radius: 8px; 
            box-shadow: 0 2px 8px rgba(0,0,0,0.1); 
        }}
        .coord-box h4 {{ margin: 0 0 10px 0; color: #28a745; }}
        .coord-display {{ 
            font-family: 'Courier New', monospace; 
            font-size: 1.1em; 
            background: #f8f9fa;
            padding: 10px;
            border-radius: 4px;
            margin-bottom: 10px;
            text-align: center;
        }}
        .coord-display .lat {{ color: #dc3545; }}
        .coord-display .lon {{ color: #007bff; }}
        
        .btn {{ 
            border: none; 
            padding: 10px 15px; 
            cursor: pointer; 
            border-radius: 5px; 
            font-size: 14px; 
            width: 100%; 
            margin-bottom: 5px;
            transition: all 0.2s;
        }}
        .btn-copy {{ background: #28a745; color: white; }}
        .btn-copy:hover {{ background: #218838; transform: translateY(-1px); }}
        .btn-secondary {{ background: #6c757d; color: white; }}
        .btn-secondary:hover {{ background: #5a6268; }}
        
        /* Stats */
        .stats {{ 
            display: flex; 
            gap: 10px; 
            margin-bottom: 15px; 
        }}
        .stat-box {{ 
            flex: 1; 
            background: white; 
            padding: 12px; 
            border-radius: 8px; 
            text-align: center;
            box-shadow: 0 1px 3px rgba(0,0,0,0.1);
        }}
        .stat-box .number {{ font-size: 1.5em; font-weight: bold; }}
        .stat-box .label {{ font-size: 0.8em; color: #666; }}
        .stat-missing .number {{ color: #dc3545; }}
        .stat-complete .number {{ color: #28a745; }}
        
        /* List sections */
        .list-section {{ margin-bottom: 20px; }}
        .list-header {{ 
            font-size: 0.85em; 
            text-transform: uppercase; 
            color: #666; 
            border-bottom: 2px solid #ddd; 
            margin-bottom: 10px; 
            padding-bottom: 8px;
            display: flex;
            align-items: center;
            gap: 8px;
        }}
        
        .item {{ 
            padding: 12px; 
            margin-bottom: 8px;
            border-radius: 8px;
            cursor: pointer; 
            transition: all 0.2s; 
            background: white; 
            box-shadow: 0 1px 3px rgba(0,0,0,0.1);
        }}
        .item:hover {{ 
            transform: translateX(5px); 
            box-shadow: 0 2px 8px rgba(0,0,0,0.15);
        }}
        .item.missing {{ border-left: 4px solid #dc3545; }}
        .item.complete {{ border-left: 4px solid #28a745; }}
        
        .item-header {{ display: flex; justify-content: space-between; align-items: center; }}
        .item-code {{ font-weight: bold; font-size: 1.1em; }}
        .item-name {{ margin-top: 4px; font-size: 0.95em; color: #333; }}
        .item-road {{ font-size: 0.85em; color: #666; margin-top: 2px; }}
        .item-info {{ font-size: 0.85em; color: #888; margin-top: 4px; font-style: italic; }}
        .item-coords {{ 
            font-size: 0.8em; 
            color: #28a745; 
            margin-top: 4px; 
            font-family: monospace;
        }}
        
        .tag {{ 
            font-size: 0.7em; 
            padding: 3px 8px; 
            border-radius: 12px; 
            color: white; 
            text-transform: uppercase;
            font-weight: 600;
        }}
        .tag-reloc {{ background: linear-gradient(135deg, #007bff, #0056b3); }}
        .tag-new {{ background: linear-gradient(135deg, #6f42c1, #5a32a3); }}
        .tag-loc-update {{ background: linear-gradient(135deg, #fd7e14, #e8590c); }}
        
        /* Map markers */
        .huechange {{ filter: hue-rotate(120deg); }}
        
        /* Instructions */
        .instructions {{
            background: #fff3cd;
            border: 1px solid #ffc107;
            border-radius: 8px;
            padding: 12px;
            margin-bottom: 15px;
            font-size: 0.9em;
        }}
        .instructions h5 {{ margin: 0 0 8px 0; color: #856404; }}
        .instructions ol {{ margin: 0; padding-left: 20px; }}
        .instructions li {{ margin-bottom: 4px; }}
        
        /* Legend */
        .legend {{
            background: white;
            padding: 12px;
            border-radius: 8px;
            margin-bottom: 15px;
            box-shadow: 0 1px 3px rgba(0,0,0,0.1);
        }}
        .legend h5 {{ margin: 0 0 10px 0; }}
        .legend-item {{ display: flex; align-items: center; gap: 8px; margin-bottom: 6px; font-size: 0.9em; }}
        .legend-dot {{ width: 12px; height: 12px; border-radius: 50%; }}
        .legend-dot.red {{ background: #dc3545; }}
        .legend-dot.green {{ background: #28a745; }}
        .legend-circle {{ width: 12px; height: 12px; border: 2px solid #dc3545; border-radius: 50%; background: rgba(220, 53, 69, 0.2); }}
        .legend-line {{ width: 20px; height: 0; border-top: 2px dashed #333; }}
    </style>
</head>
<body>
    <div id='mapdiv'></div>
    <div id='sidebar'>
        <div class="sidebar-header">
            <h2>📍 Coordinate Picker</h2>
            <p>Click on the map to pick coordinates</p>
        </div>
        
        <div class="sidebar-content">
            <div class="instructions">
                <h5>📋 How to use:</h5>
                <ol>
                    <li>Click an item below to zoom to its location</li>
                    <li>Click on the map to pick new coordinates</li>
                    <li>Copy the coordinates and paste into the app</li>
                    <li>Use the ruler tool to measure distance between two points</li>
                </ol>
            </div>
            
            <div style="margin-bottom: 15px;">
                <button id="ruler-toggle" class="btn" style="width: 100%; background: #6c757d; color: white; border: none; padding: 10px; border-radius: 6px; cursor: pointer; font-size: 0.95em;" onclick="toggleRuler()">
                    📏 Enable Ruler (Measure Distance)
                </button>
            </div>
            
            <div id="ruler-measurement" class="coord-box" style="display:none;">
                <h4>📏 Distance Measurement</h4>
                <div class="coord-display" style="margin-bottom: 10px;">
                    <div style="font-size: 1.2em; font-weight: bold; color: #007bff;" id="distance-display">-</div>
                    <div style="font-size: 0.85em; color: #666; margin-top: 5px;" id="distance-details">Click two points on the map</div>
                </div>
                <button class="btn btn-secondary" onclick="clearMeasurement()" style="width: 100%;">Clear Measurement</button>
            </div>
            
            <div id="selected-coords" class="coord-box" style="display:none;">
                <h4>📌 Selected Location</h4>
                <div class="coord-display">
                    <span class="lat" id="lat-display">-</span>, 
                    <span class="lon" id="lon-display">-</span>
                </div>
                <button class="btn btn-copy" onclick="copyCoords()">📋 Copy Coordinates</button>
                <button class="btn btn-secondary" onclick="copyLatOnly()">Copy Latitude Only</button>
                <button class="btn btn-secondary" onclick="copyLonOnly()">Copy Longitude Only</button>
            </div>
            
            <div class="stats">
                <div class="stat-box stat-missing">
                    <div class="number" id="count-missing">0</div>
                    <div class="label">Missing</div>
                </div>
                <div class="stat-box stat-complete">
                    <div class="number" id="count-complete">0</div>
                    <div class="label">Complete</div>
                </div>
            </div>
            
            <div class="legend">
                <h5>🗺️ Map Legend</h5>
                <div class="legend-item"><div class="legend-dot red"></div> Current Location</div>
                <div class="legend-item"><div class="legend-dot green"></div> New Location</div>
                <div class="legend-item"><div class="legend-circle"></div> Movement Radius</div>
                <div class="legend-item"><div class="legend-line"></div> Movement Path</div>
            </div>
            
            <div class="list-section">
                <div class="list-header">⚠️ Missing Coordinates</div>
                <div id="list-missing"></div>
            </div>
            
            <div class="list-section">
                <div class="list-header">✅ Coordinates Set</div>
                <div id="list-complete"></div>
            </div>
        </div>
    </div>

    <script>
        // --- DATA ---
        const allItems = {json.dumps(items)};

        // --- MAP INIT ---
        let map = L.map('mapdiv').setView([{center_lat}, {center_lon}], 14);
        
        L.tileLayer('https://www.onemap.gov.sg/maps/tiles/Default/{{z}}/{{x}}/{{y}}.png', {{
            detectRetina: true,
            maxZoom: 19,
            minZoom: 11,
            attribution: '<a href="https://www.onemap.gov.sg/" target="_blank">OneMap</a> | <a href="https://www.sla.gov.sg/" target="_blank">SLA</a>'
        }}).addTo(map);

        // --- CUSTOM ICONS ---
        const greenIcon = L.divIcon({{
            className: 'custom-div-icon',
            html: `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 36" width="24" height="36">
                     <path fill="#28a745" stroke="#1e7e34" stroke-width="1" d="M12 0C5.4 0 0 5.4 0 12c0 9 12 24 12 24s12-15 12-24c0-6.6-5.4-12-12-12z"/>
                     <circle cx="12" cy="12" r="5" fill="white"/>
                   </svg>`,
            iconSize: [24, 36],
            iconAnchor: [12, 36],
            popupAnchor: [0, -36]
        }});
        
        const redIcon = L.divIcon({{
            className: 'custom-div-icon',
            html: `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 36" width="24" height="36">
                     <path fill="#dc3545" stroke="#a71d2a" stroke-width="1" d="M12 0C5.4 0 0 5.4 0 12c0 9 12 24 12 24s12-15 12-24c0-6.6-5.4-12-12-12z"/>
                     <circle cx="12" cy="12" r="5" fill="white"/>
                   </svg>`,
            iconSize: [24, 36],
            iconAnchor: [12, 36],
            popupAnchor: [0, -36]
        }});

        // --- PLOT ITEMS ---
        const markers = {{}};
        
        allItems.forEach((item, idx) => {{
            markers[idx] = {{}};
            
            if (item.type === 'Relocation') {{
                // Current location (red marker)
                if (item.old_lat && item.old_lon) {{
                    markers[idx].old = L.marker([item.old_lat, item.old_lon], {{ icon: redIcon }})
                        .addTo(map)
                        .bindPopup(`
                            <b>${{item.code}} - Current Location</b><br>
                            ${{item.name}}<br>
                            <small>${{item.road}}</small><br>
                            <code>${{item.old_lat.toFixed(6)}}, ${{item.old_lon.toFixed(6)}}</code><br>
                            <small style="color:#666;">${{item.info}}</small>
                        `);
                    
                    // Movement radius circle
                    if (item.dist && item.dist > 0) {{
                        L.circle([item.old_lat, item.old_lon], {{
                            color: '#dc3545',
                            fillColor: '#dc3545',
                            fillOpacity: 0.1,
                            weight: 2,
                            radius: item.dist,
                            interactive: false,
                            dashArray: '5, 5'
                        }}).addTo(map);
                    }}
                }}

                // New location (green marker)
                if (item.has_coords && item.new_lat && item.new_lon) {{
                    markers[idx].new = L.marker([item.new_lat, item.new_lon], {{ icon: greenIcon }})
                        .addTo(map)
                        .bindPopup(`
                            <b>${{item.code}} - New Location</b><br>
                            ${{item.name}}<br>
                            <small>${{item.road}}</small><br>
                            <code>${{item.new_lat.toFixed(6)}}, ${{item.new_lon.toFixed(6)}}</code>
                        `);
                    
                    // Dotted line between old and new
                    if (item.old_lat && item.old_lon) {{
                        L.polyline([[item.old_lat, item.old_lon], [item.new_lat, item.new_lon]], {{
                            color: '#333',
                            dashArray: '8, 8',
                            weight: 2,
                            opacity: 0.7
                        }}).addTo(map);
                    }}
                }}
            }}
            
            else if (item.type === 'Stop Location Update') {{
                // Same as Relocation: current (red) and new (green) with optional line
                if (item.old_lat && item.old_lon) {{
                    markers[idx].old = L.marker([item.old_lat, item.old_lon], {{ icon: redIcon }})
                        .addTo(map)
                        .bindPopup(`
                            <b>${{item.code}} - Current Location</b><br>
                            ${{item.name}}<br>
                            <small>${{item.road}}</small><br>
                            <code>${{item.old_lat.toFixed(6)}}, ${{item.old_lon.toFixed(6)}}</code><br>
                            <small style="color:#666;">${{item.info}}</small>
                        `);
                }}
                if (item.has_coords && item.new_lat && item.new_lon) {{
                    markers[idx].new = L.marker([item.new_lat, item.new_lon], {{ icon: greenIcon }})
                        .addTo(map)
                        .bindPopup(`
                            <b>${{item.code}} - New Location</b><br>
                            ${{item.name}}<br>
                            <small>${{item.road}}</small><br>
                            <code>${{item.new_lat.toFixed(6)}}, ${{item.new_lon.toFixed(6)}}</code>
                        `);
                    if (item.old_lat && item.old_lon) {{
                        L.polyline([[item.old_lat, item.old_lon], [item.new_lat, item.new_lon]], {{
                            color: '#333',
                            dashArray: '8, 8',
                            weight: 2,
                            opacity: 0.7
                        }}).addTo(map);
                    }}
                }}
            }}
            
            else if (item.type === 'New Stop') {{
                if (item.has_coords && item.new_lat && item.new_lon) {{
                    markers[idx].new = L.marker([item.new_lat, item.new_lon], {{ icon: greenIcon }})
                        .addTo(map)
                        .bindPopup(`
                            <b>New Stop ${{item.code}}</b><br>
                            ${{item.name}}<br>
                            <small>${{item.road}}</small><br>
                            <code>${{item.new_lat.toFixed(6)}}, ${{item.new_lon.toFixed(6)}}</code>
                        `);
                }}
            }}
        }});

        // --- RULER/MEASUREMENT STATE ---
        let rulerMode = false;
        let measurementPoints = [];
        let measurementLine = null;
        let measurementMarkers = [];
        let distanceLabelMarker = null;
        
        // --- CLICK LISTENER FOR COORDINATE PICKING AND MEASUREMENT ---
        let pickMarker = null;
        let selectedLat = null;
        let selectedLon = null;
        
        map.on('click', function(e) {{
            if (rulerMode) {{
                // Ruler mode: measure distance between two points
                handleMeasurementClick(e.latlng);
            }} else {{
                // Coordinate picking mode (original behavior)
                if (pickMarker) map.removeLayer(pickMarker);
                
                pickMarker = L.marker(e.latlng, {{
                    icon: L.divIcon({{
                        className: 'custom-div-icon',
                        html: `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 36" width="28" height="42">
                                 <path fill="#ffc107" stroke="#d39e00" stroke-width="2" d="M12 0C5.4 0 0 5.4 0 12c0 9 12 24 12 24s12-15 12-24c0-6.6-5.4-12-12-12z"/>
                                 <circle cx="12" cy="12" r="5" fill="white"/>
                                 <text x="12" y="15" text-anchor="middle" font-size="8" fill="#d39e00">?</text>
                               </svg>`,
                        iconSize: [28, 42],
                        iconAnchor: [14, 42]
                    }})
                }}).addTo(map);
                
                selectedLat = e.latlng.lat;
                selectedLon = e.latlng.lng;
                
                document.getElementById('selected-coords').style.display = 'block';
                document.getElementById('lat-display').innerText = selectedLat.toFixed(6);
                document.getElementById('lon-display').innerText = selectedLon.toFixed(6);
            }}
        }});
        
        // --- RULER FUNCTIONS ---
        function toggleRuler() {{
            rulerMode = !rulerMode;
            const btn = document.getElementById('ruler-toggle');
            const measurementDiv = document.getElementById('ruler-measurement');
            
            if (rulerMode) {{
                btn.innerText = '❌ Disable Ruler';
                btn.style.background = '#dc3545';
                measurementDiv.style.display = 'block';
                clearMeasurement();
                map.getContainer().style.cursor = 'crosshair';
            }} else {{
                btn.innerText = '📏 Enable Ruler (Measure Distance)';
                btn.style.background = '#6c757d';
                measurementDiv.style.display = 'none';
                clearMeasurement();
                map.getContainer().style.cursor = '';
            }}
        }}
        
        function handleMeasurementClick(latlng) {{
            measurementPoints.push(latlng);
            
            // Create marker for the point
            const marker = L.marker(latlng, {{
                icon: L.divIcon({{
                    className: 'custom-div-icon',
                    html: `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 36" width="24" height="36">
                             <path fill="#007bff" stroke="#0056b3" stroke-width="1.5" d="M12 0C5.4 0 0 5.4 0 12c0 9 12 24 12 24s12-15 12-24c0-6.6-5.4-12-12-12z"/>
                             <circle cx="12" cy="12" r="4" fill="white"/>
                           </svg>`,
                    iconSize: [24, 36],
                    iconAnchor: [12, 36]
                }})
            }}).addTo(map);
            measurementMarkers.push(marker);
            
            if (measurementPoints.length === 1) {{
                // First point - just show it
                document.getElementById('distance-details').innerText = 'Click second point on the map';
            }} else if (measurementPoints.length === 2) {{
                // Second point - calculate and display distance
                calculateAndDisplayDistance();
            }} else {{
                // More than 2 points - clear and start over
                clearMeasurement();
                measurementPoints.push(latlng);
                const newMarker = L.marker(latlng, {{
                    icon: L.divIcon({{
                        className: 'custom-div-icon',
                        html: `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 36" width="24" height="36">
                                 <path fill="#007bff" stroke="#0056b3" stroke-width="1.5" d="M12 0C5.4 0 0 5.4 0 12c0 9 12 24 12 24s12-15 12-24c0-6.6-5.4-12-12-12z"/>
                                 <circle cx="12" cy="12" r="4" fill="white"/>
                               </svg>`,
                        iconSize: [24, 36],
                        iconAnchor: [12, 36]
                    }})
                }}).addTo(map);
                measurementMarkers.push(newMarker);
            }}
        }}
        
        function calculateAndDisplayDistance() {{
            const point1 = measurementPoints[0];
            const point2 = measurementPoints[1];
            
            // Calculate distance in meters using Haversine formula
            const R = 6371000; // Earth radius in meters
            const lat1 = point1.lat * Math.PI / 180;
            const lat2 = point2.lat * Math.PI / 180;
            const deltaLat = (point2.lat - point1.lat) * Math.PI / 180;
            const deltaLon = (point2.lng - point1.lng) * Math.PI / 180;
            
            const a = Math.sin(deltaLat/2) * Math.sin(deltaLat/2) +
                      Math.cos(lat1) * Math.cos(lat2) *
                      Math.sin(deltaLon/2) * Math.sin(deltaLon/2);
            const c = 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1-a));
            const distanceMeters = R * c;
            
            // Format distance
            let distanceText = '';
            if (distanceMeters < 1000) {{
                distanceText = distanceMeters.toFixed(2) + ' m';
            }} else {{
                distanceText = (distanceMeters / 1000).toFixed(3) + ' km';
            }}
            
            // Display distance
            document.getElementById('distance-display').innerText = distanceText;
            document.getElementById('distance-details').innerHTML = `
                Point 1: ${{point1.lat.toFixed(6)}}, ${{point1.lng.toFixed(6)}}<br>
                Point 2: ${{point2.lat.toFixed(6)}}, ${{point2.lng.toFixed(6)}}
            `;
            
            // Draw line between points
            if (measurementLine) {{
                map.removeLayer(measurementLine);
            }}
            
            measurementLine = L.polyline([point1, point2], {{
                color: '#007bff',
                weight: 3,
                opacity: 0.8,
                dashArray: '10, 5'
            }}).addTo(map);
            
            // Add distance label at midpoint
            if (distanceLabelMarker) {{
                map.removeLayer(distanceLabelMarker);
            }}
            
            const midLat = (point1.lat + point2.lat) / 2;
            const midLng = (point1.lng + point2.lng) / 2;
            
            distanceLabelMarker = L.marker([midLat, midLng], {{
                icon: L.divIcon({{
                    className: 'distance-label',
                    html: `<div style="background: white; padding: 4px 8px; border-radius: 4px; border: 2px solid #007bff; font-weight: bold; font-size: 12px; white-space: nowrap;">${{distanceText}}</div>`,
                    iconSize: [100, 30],
                    iconAnchor: [50, 15]
                }}),
                interactive: false
            }}).addTo(map);
        }}
        
        function clearMeasurement() {{
            // Remove all measurement markers and line
            measurementMarkers.forEach(marker => {{
                if (marker && map.hasLayer(marker)) {{
                    map.removeLayer(marker);
                }}
            }});
            if (measurementLine && map.hasLayer(measurementLine)) {{
                map.removeLayer(measurementLine);
            }}
            if (distanceLabelMarker && map.hasLayer(distanceLabelMarker)) {{
                map.removeLayer(distanceLabelMarker);
            }}
            measurementMarkers = [];
            measurementPoints = [];
            measurementLine = null;
            distanceLabelMarker = null;
            
            document.getElementById('distance-display').innerText = '-';
            document.getElementById('distance-details').innerText = 'Click two points on the map';
        }}

        // --- COPY FUNCTIONS ---
        function copyCoords() {{
            if (selectedLat && selectedLon) {{
                const text = selectedLat.toFixed(6) + ", " + selectedLon.toFixed(6);
                navigator.clipboard.writeText(text).then(() => {{
                    showCopyFeedback("Copied: " + text);
                }});
            }}
        }}
        
        function copyLatOnly() {{
            if (selectedLat) {{
                navigator.clipboard.writeText(selectedLat.toFixed(6)).then(() => {{
                    showCopyFeedback("Copied Latitude: " + selectedLat.toFixed(6));
                }});
            }}
        }}
        
        function copyLonOnly() {{
            if (selectedLon) {{
                navigator.clipboard.writeText(selectedLon.toFixed(6)).then(() => {{
                    showCopyFeedback("Copied Longitude: " + selectedLon.toFixed(6));
                }});
            }}
        }}
        
        function showCopyFeedback(message) {{
            const btn = document.querySelector('.btn-copy');
            const originalText = btn.innerText;
            btn.innerText = '✓ ' + message;
            btn.style.background = '#1e7e34';
            setTimeout(() => {{
                btn.innerText = originalText;
                btn.style.background = '#28a745';
            }}, 2000);
        }}

        // --- POPULATE SIDEBAR ---
        const divMissing = document.getElementById('list-missing');
        const divComplete = document.getElementById('list-complete');
        let countMissing = 0;
        let countComplete = 0;

        allItems.forEach((item, idx) => {{
            const div = document.createElement('div');
            div.className = item.has_coords ? 'item complete' : 'item missing';
            
            const tagClass = item.type === 'Relocation' ? 'tag-reloc' : (item.type === 'Stop Location Update' ? 'tag-loc-update' : 'tag-new');
            const tagText = item.type === 'Relocation' ? 'Reloc' : (item.type === 'Stop Location Update' ? 'Update' : 'New');
            
            let coordsHtml = '';
            if (item.has_coords && item.new_lat && item.new_lon) {{
                coordsHtml = `<div class="item-coords">📍 ${{item.new_lat.toFixed(6)}}, ${{item.new_lon.toFixed(6)}}</div>`;
            }}
            
            div.innerHTML = `
                <div class="item-header">
                    <span class="item-code">${{item.code}}</span>
                    <span class="tag ${{tagClass}}">${{tagText}}</span>
                </div>
                <div class="item-name">${{item.name}}</div>
                <div class="item-road">${{item.road}}</div>
                <div class="item-info">${{item.info}}</div>
                ${{coordsHtml}}
            `;
            
            // Click to zoom
            div.onclick = () => {{
                let targetLat, targetLon, zoomLevel = 18;
                
                if (item.old_lat && item.old_lon) {{
                    targetLat = item.old_lat;
                    targetLon = item.old_lon;
                }} else if (item.new_lat && item.new_lon) {{
                    targetLat = item.new_lat;
                    targetLon = item.new_lon;
                }} else {{
                    // Default to Singapore center
                    targetLat = 1.3521;
                    targetLon = 103.8198;
                    zoomLevel = 12;
                }}

                map.setView([targetLat, targetLon], zoomLevel);
                
                // Open popup on the marker
                if (markers[idx] && markers[idx].old) {{
                    markers[idx].old.openPopup();
                }} else if (markers[idx] && markers[idx].new) {{
                    markers[idx].new.openPopup();
                }}
            }};

            if (item.has_coords) {{
                divComplete.appendChild(div);
                countComplete++;
            }} else {{
                divMissing.appendChild(div);
                countMissing++;
            }}
        }});
        
        // Update counts
        document.getElementById('count-missing').innerText = countMissing;
        document.getElementById('count-complete').innerText = countComplete;
        
        // Show message if no items
        if (countMissing === 0) {{
            divMissing.innerHTML = '<div style="color:#666; font-style:italic; padding:10px;">No items missing coordinates</div>';
        }}
        if (countComplete === 0) {{
            divComplete.innerHTML = '<div style="color:#666; font-style:italic; padding:10px;">No items with coordinates yet</div>';
        }}

    </script>
</body>
</html>"""
    
    return html

def build_map_items_from_relocations(relocations):
    """Build map items list from staged relocations."""
    items = []
    
    for rel in relocations:
        current = rel.get('current_stop', {})
        
        items.append({
            'code': rel['stop_code'],
            'name': rel['stop_name'] or current.get('BUS_STOP_NAME', ''),
            'road': rel['road_name'] or current.get('ROAD_NAME', ''),
            'type': 'Relocation',
            'old_lat': current.get('LATITUDE'),
            'old_lon': current.get('LONGITUDE'),
            'new_lat': rel.get('new_latitude'),
            'new_lon': rel.get('new_longitude'),
            'has_coords': rel.get('new_latitude') is not None and rel.get('new_longitude') is not None,
            'dist': abs(rel.get('downstream_m', 0)), # + abs(rel.get('lateral_m', 0)),
            'info': format_movement(rel.get('downstream_m', 0), rel.get('lateral_m', 0))
        })
    
    return items

def build_map_items_from_service_variation(variation):
    """Build map items list from a service variation's new stops."""
    items = []
    
    route_data = variation.get('route_data', {})
    new_stops = route_data.get('new_stops', [])
    
    for stop in new_stops:
        items.append({
            'code': stop['stop_code'],
            'name': stop.get('stop_name', ''),
            'road': stop.get('road_name', ''),
            'type': 'New Stop',
            'old_lat': None,
            'old_lon': None,
            'new_lat': stop.get('latitude'),
            'new_lon': stop.get('longitude'),
            'has_coords': stop.get('latitude') is not None and stop.get('longitude') is not None,
            'dist': 0,
            'info': f"Service {variation['service_num']} Dir {variation['direction']}"
        })
    
    return items

def build_map_items_from_stop_codes(stop_codes, report_date):
    """Build map items from a list of stop codes using stop details as of report_date."""
    items = []
    seen = set()
    for raw in stop_codes:
        try:
            code = int(raw)
        except (ValueError, TypeError):
            continue
        if code in seen:
            continue
        seen.add(code)
        stop = get_stop_by_code(code, report_date)
        if stop is None:
            continue
        lat = stop.get('LATITUDE')
        lon = stop.get('LONGITUDE')
        has_coords = lat is not None and lon is not None
        items.append({
            'code': code,
            'name': stop.get('BUS_STOP_NAME', ''),
            'road': stop.get('ROAD_NAME', ''),
            'type': 'Relocation',
            'old_lat': lat,
            'old_lon': lon,
            'new_lat': None,
            'new_lon': None,
            'has_coords': has_coords,
            'dist': 0,
            'info': 'As of report date'
        })
    return items

def build_map_items_from_stop_location_updates(updates):
    """Build map items list from staged stop location updates."""
    items = []
    for u in updates:
        new_lat = u.get('new_latitude')
        new_lon = u.get('new_longitude')
        items.append({
            'code': u['stop_code'],
            'name': u.get('current_stop_name', ''),
            'road': u.get('current_road_name', ''),
            'type': 'Stop Location Update',
            'old_lat': u.get('current_latitude'),
            'old_lon': u.get('current_longitude'),
            'new_lat': new_lat,
            'new_lon': new_lon,
            'has_coords': new_lat is not None and new_lon is not None,
            'dist': 0,
            'info': 'Location update'
        })
    return items

def build_editor_combined_map_items(relocations, stop_location_updates):
    """Combine relocation and stop location update items for the editor map."""
    items = build_map_items_from_relocations(relocations or [])
    items.extend(build_map_items_from_stop_location_updates(stop_location_updates or []))
    return items

# -----------------------------------------------------------------------------
# 8. SIDEBAR
# -----------------------------------------------------------------------------
st.sidebar.title("🚌 Network Manager")

# Role-based mode options
_role = st.session_state.user["role"]
if _role == "viewer":
    mode_options = ["Network Explorer"]
elif _role == "editor":
    mode_options = ["Network Explorer", "Network Editor"]
elif _role == "manager":
    mode_options = ["Network Explorer", "Network Editor", "Commit Changes"]
else:
    mode_options = ["Network Explorer", "Network Editor", "Commit Changes", "Admin"]

app_mode = st.sidebar.radio("Select Mode:", mode_options)

# Admin mode: entity selection (only for admin role)
if app_mode == "Admin":
    st.sidebar.divider()
    admin_entity = st.sidebar.radio(
        "Edit Entity:",
        ["User management", "Stops", "Links", "Services", "Routes", "Service Timings"],
        key="admin_entity"
    )
elif app_mode == "Network Explorer":
    selected_report_date = st.sidebar.date_input("View as of Report Date", get_next_report_date())
    view_mode = st.sidebar.radio("View Entity:", ["Stops", "Links", "Changes", "Tools"])

elif app_mode == "Network Editor":
    st.sidebar.info("Report Dates calculated automatically.")
    selected_report_date = get_next_report_date()
    edit_mode = st.sidebar.radio("Edit Type:", ["Relocation", "Link Remeasurement", "Service Variation", "Stop Location Update", "Tools"])
    
    # State filters
    st.sidebar.divider()
    st.sidebar.subheader("Filter by State")

    show_staged = None
    show_committed = None
    show_postponed = None
    show_cancelled = None
    
    
    if edit_mode == "Relocation":
        show_staged = st.sidebar.checkbox("📝 Staged", value=True, key="show_staged_rel")
        show_postponed = st.sidebar.checkbox("⏸️ Postponed", value=True, key="show_postponed_rel")
        show_cancelled = st.sidebar.checkbox("❌ Cancelled", value=False, key="show_cancelled_rel")
        show_committed = st.sidebar.checkbox("✅ Committed", value=False, key="show_committed_rel")
    
    elif edit_mode == "Link Remeasurement":
        show_staged = st.sidebar.checkbox("📝 Staged", value=True, key="show_staged_rem")
        show_postponed = st.sidebar.checkbox("⏸️ Postponed", value=True, key="show_postponed_rem")
        show_cancelled = st.sidebar.checkbox("❌ Cancelled", value=False, key="show_cancelled_rem")
        show_committed = st.sidebar.checkbox("✅ Committed", value=False, key="show_committed_rem")

    elif edit_mode == "Service Variation":
        show_staged = st.sidebar.checkbox("📝 Staged", value=True, key="show_staged_sv")
        show_postponed = st.sidebar.checkbox("⏸️ Postponed", value=True, key="show_postponed_sv")
        show_cancelled = st.sidebar.checkbox("❌ Cancelled", value=False, key="show_cancelled_sv")
        show_committed = st.sidebar.checkbox("✅ Committed", value=False, key="show_committed_sv")

    elif edit_mode == "Stop Location Update":
        show_staged = st.sidebar.checkbox("📝 Staged", value=True, key="show_staged_loc")
        show_postponed = st.sidebar.checkbox("⏸️ Postponed", value=True, key="show_postponed_loc")
        show_cancelled = st.sidebar.checkbox("❌ Cancelled", value=False, key="show_cancelled_loc")
        show_committed = st.sidebar.checkbox("✅ Committed", value=False, key="show_committed_loc")
    
        
elif app_mode == "Commit Changes":
    st.sidebar.subheader("Report Settings")
    
    # Get last committed report date
    last_report = get_last_committed_report_date()
    if last_report:
        st.sidebar.caption(f"Last committed: {last_report}")
    
    # Report date selection
    upcoming_dates = get_upcoming_report_dates(6)
    use_standard = st.sidebar.radio("Report Date:", ["Standard", "Ad-hoc"])
    
    if use_standard == "Standard":
        selected_report_date = st.sidebar.selectbox(
            "Select Report Date",
            options=upcoming_dates,
            format_func=lambda d: d.strftime("%d %b %Y (Week %W)")
        )
    else:
        selected_report_date = st.sidebar.date_input(
            "Ad-hoc Report Date",
            value=get_next_report_date(),
            min_value=date.today()
        )
    
    # Get previous report from database
    previous_report_date = get_previous_report_date_from_db(selected_report_date)
    
    if previous_report_date:
        st.sidebar.caption(f"Previous: {previous_report_date}")
        st.sidebar.caption(f"Range: {previous_report_date} → {selected_report_date}")
    else:
        st.sidebar.caption("No previous report (first report)")
        previous_report_date = date(1900, 1, 1)

# Logged-in user and logout
st.sidebar.divider()
user_id = st.session_state.user["username"]
st.sidebar.caption(f"Signed in as **{user_id}** ({_role})")
if st.sidebar.button("Logout", key="logout_btn"):
    del st.session_state["user"]
    if "admin_unlocked" in st.session_state:
        del st.session_state["admin_unlocked"]
    st.rerun()
st.sidebar.divider()

# SVY21 Converter in sidebar
with st.sidebar.expander("🧮 Coordinate Converter"):
    st.caption("SVY21 ↔ WGS84")
    
    converter_mode = st.radio(
        "Mode",
        ["SVY21 → WGS84", "Parse String"],
        key="converter_mode",
        horizontal=True,
        label_visibility="collapsed"
    )
    
    if converter_mode == "SVY21 → WGS84":
        conv_easting = st.number_input("Easting (X)", value=0.0, format="%.3f", key="conv_easting")
        conv_northing = st.number_input("Northing (Y)", value=0.0, format="%.3f", key="conv_northing")
        
        if st.button("Convert", key="conv_btn"):
            if conv_easting > 0 and conv_northing > 0:
                try:
                    lat, lon = svy21_to_wgs84(conv_northing, conv_easting)
                    if is_valid_wgs84_singapore(lat, lon):
                        st.success("Converted:")
                        st.code(f"{lat:.6f}, {lon:.6f}")
                        st.caption(f"Lat: {lat:.6f}")
                        st.caption(f"Lon: {lon:.6f}")
                    else:
                        st.error("Result outside Singapore bounds")
                except Exception as e:
                    st.error(f"Error: {e}")
            else:
                st.warning("Enter valid coordinates")
    
    else:  # Parse String mode
        conv_string = st.text_input(
            "Coordinate String",
            placeholder="e.g., 28001.642, 38744.572",
            key="conv_string"
        )
        
        st.caption("Accepts: SVY21, WGS84, or labeled formats")
        
        if st.button("Parse & Convert", key="conv_parse_btn"):
            if conv_string:
                lat, lon = parse_coordinate_string(conv_string)
                if lat is not None and lon is not None:
                    if is_valid_wgs84_singapore(lat, lon):
                        st.success("Parsed:")
                        st.code(f"{lat:.6f}, {lon:.6f}")
                    else:
                        st.error("Result outside Singapore bounds")
                else:
                    st.error("Could not parse coordinates")
            else:
                st.warning("Enter a coordinate string")


def _render_commit_relocations(eligible_relocations, pending_relocations, previous_report_date, selected_report_date, warning_days):
    """Render the relocations commit-tab content (used in Commit Changes and Network Editor)."""
    st.subheader("Bus Stop Relocations")
    st.caption("Relocations marked with ⚠️ have missing optional data (e.g. coordinates or end date) or large link distance adjustments. They can still be committed but should be reviewed carefully.")
    if not eligible_relocations:
        st.info(f"No relocations with effective dates between {previous_report_date} and {selected_report_date}.")
    else:
        missing_end_date = [
            r for r in eligible_relocations
            if (r.get('status') in ('Interim', 'Temporary'))
            and (r.get('state') not in ('POSTPONED', 'CANCELLED'))
            and not r.get('end_date')
        ]
        if missing_end_date:
            stops_str = ", ".join(str(r['stop_code']) for r in missing_end_date)
            st.warning(f"{len(missing_end_date)} Interim/Temporary relocation(s) in this report have no End Date set: {stops_str}")
        ending_soon, overdue = get_relocations_ending_soon(eligible_relocations, warning_days)
        if ending_soon:
            stops_str = ", ".join(f"{r['stop_code']} ({r['end_date']})" for r in ending_soon)
            st.info(f"{len(ending_soon)} Interim/Temporary relocation(s) in this report have end dates within {warning_days} day(s): {stops_str}")
        if overdue:
            stops_str = ", ".join(f"{r['stop_code']} ({r['end_date']})" for r in overdue)
            st.warning(f"{len(overdue)} Interim/Temporary relocation(s) in this report have end dates in the past: {stops_str}")
        complete_rel = []
        incomplete_rel = []
        for r in eligible_relocations:
            is_complete, missing, warnings = check_relocation_complete(r)
            r['_warnings'] = warnings
            if is_complete:
                complete_rel.append(r)
            else:
                incomplete_rel.append(r)
        # Sort incomplete relocations for consistent ordering
        incomplete_rel = sorted(incomplete_rel, key=_relocation_sort_key)
        if incomplete_rel:
            st.warning(f"⚠️ {len(incomplete_rel)} relocation(s) incomplete:")
            for r in incomplete_rel:
                missing = []
                if r['new_latitude'] is None or pd.isna(r['new_latitude']):
                    missing.append("Latitude")
                if r['new_longitude'] is None or pd.isna(r['new_longitude']):
                    missing.append("Longitude")
                if not r['stop_name'] or not str(r['stop_name']).strip():
                    missing.append("Stop Name")
                if not r['road_name'] or not str(r['road_name']).strip():
                    missing.append("Road Name")
                st.caption(f"• Stop {r['stop_code']}: Missing **{', '.join(missing)}**")
            st.info("💡 Go to Network Editor → Relocation to add missing data.")
        # Sort complete relocations for consistent ordering
        complete_rel = sorted(complete_rel, key=_relocation_sort_key)
        if complete_rel:
            st.success(f"✅ {len(complete_rel)} relocation(s) ready:")
            for rel_idx, rel in enumerate(complete_rel):
                loc_warnings = rel.get('_warnings', [])
                link_warnings = any(len(lc['warnings']) > 0 for lc in rel['link_changes'])
                icon = '⚠️' if (loc_warnings or link_warnings) else '✅'
                with st.expander(f"{icon} Stop {rel['stop_code']} - {rel['stop_name']} (Effective: {rel['implementation_date']})"):
                    col1, col2 = st.columns(2)
                    with col1:
                        lat_str = f"{rel['new_latitude']:.5f}" if rel['new_latitude'] is not None else 'N/A'
                        lon_str = f"{rel['new_longitude']:.5f}" if rel['new_longitude'] is not None else 'N/A'
                        st.markdown(f"""
                        **Stop Details:**
                        - Code: {rel['stop_code']}
                        - Name: {rel['stop_name']}
                        - Road: {rel['road_name']}
                        - Status: {rel['status']}
                        - Location: ({lat_str}, {lon_str})
                        """)
                    with col2:
                        st.markdown(f"""
                        **Dates:**
                        - Effective: {rel['implementation_date']}
                        - Report: {rel['report_date']}
                        **Movement:**
                        - {format_movement(rel['downstream_m'], rel['lateral_m'])}
                        """)
                    if rel['link_changes']:
                        st.markdown("**Link Adjustments:**")
                        link_df = pd.DataFrame([{
                            'Link': f"{int(lc['start_stop'])} → {int(lc['end_stop'])}",
                            'Current Phys': f"{lc['current_phys_dist']:.2f} km",
                            'Adjustment': f"{lc['adjustment_km']:+.2f} km",
                            'New Phys': f"{lc['new_phys_dist']:.2f} km",
                            'Fare (unchanged)': f"{lc['current_fare_dist']:.2f} km" if lc['current_fare_dist'] is not None else "N/A",
                            'Status': ' '.join(lc['warnings']) if lc['warnings'] else '✅'
                        } for lc in rel['link_changes']])
                        st.dataframe(link_df, width='stretch', hide_index=True)
                    if loc_warnings:
                        st.warning("Location Data Warnings:")
                        for w in loc_warnings:
                            st.write(f"- {w}")
                    
                    st.divider()

                    # Email template for this relocation
                    st.markdown("#### **Email template (copy/paste into email):**")
                    eff_date_val = rel['implementation_date']
                    end_date_val = rel.get('end_date')
                    # Normalise effective date to a date object if possible
                    if isinstance(eff_date_val, pd.Timestamp):
                        eff_date_val = eff_date_val.date()
                    elif isinstance(eff_date_val, str):
                        try:
                            eff_date_val = pd.to_datetime(eff_date_val).date()
                        except Exception:
                            pass
                    eff_date_str = eff_date_val.strftime("%d-%b-%Y") if isinstance(eff_date_val, date) else str(eff_date_val)
                    # Normalise end date to a date object if possible
                    if isinstance(end_date_val, pd.Timestamp):
                        end_date_val = end_date_val.date()
                    elif isinstance(end_date_val, str):
                        try:
                            end_date_val = pd.to_datetime(end_date_val).date()
                        except Exception:
                            pass
                    if isinstance(end_date_val, date):
                        end_date_str = end_date_val.strftime("%d-%b-%Y")
                    else:
                        end_date_str = "Further notice"
                    status_text = rel.get('status') or ""
                    movement_text = format_movement(rel['downstream_m'], rel['lateral_m'])
                    services_affected = rel.get('services_affected') or ""
                    lat_str_email = f"{rel['new_latitude']:.6f}" if rel['new_latitude'] is not None else ""
                    lon_str_email = f"{rel['new_longitude']:.6f}" if rel['new_longitude'] is not None else ""
                    # Build HTML body for Outlook
                    html_body = f"""
<p>Dear all,<br><br>
{{Project Team}} has informed that the following bus stop(s) will be doing a
{status_text} relocation on {eff_date_str} until {end_date_str}.<br><br>
For your necessary follow-up please.<br><br>
</p>
<table border="1" cellpadding="4" cellspacing="0" style="border-collapse:collapse; font-size:12px;">
  <tr>
    <th>Stop Code</th>
    <th>Stop Name</th>
    <th>Road</th>
    <th>Status</th>
    <th>Effective Date</th>
    <th>End Date</th>
    <th>Movement</th>
    <th>New Latitude</th>
    <th>New Longitude</th>
    <th>Services Affected</th>
  </tr>
  <tr>
    <td>{rel['stop_code']}</td>
    <td>{rel['stop_name']}</td>
    <td>{rel['road_name']}</td>
    <td>{status_text}</td>
    <td>{eff_date_str}</td>
    <td>{end_date_str}</td>
    <td>{movement_text}</td>
    <td>{lat_str_email}</td>
    <td>{lon_str_email}</td>
    <td>{services_affected}</td>
  </tr>
</table>
"""
                    st.html(html_body)
                    # Copy-to-clipboard button for email template (content passed as base64 to avoid escaping issues)
                    try:
                        html_b64 = base64.b64encode(html_body.encode("utf-8")).decode("ascii")
                    except Exception:
                        html_b64 = ""
                    copy_html = f'''
                    <div style="margin-top:8px;">
                        <button id="copy-email-btn-{rel_idx}" type="button" style="
                            background:#28a745; color:white; border:none; padding:8px 16px;
                            border-radius:6px; cursor:pointer; font-size:14px;
                        ">📋 Copy email template to clipboard</button>
                        <span id="copy-feedback-{rel_idx}" style="margin-left:10px; font-size:13px; color:#28a745;"></span>
                    </div>
                    <script>
                    (function() {{
                        var btn = document.getElementById("copy-email-btn-{rel_idx}");
                        var feedback = document.getElementById("copy-feedback-{rel_idx}");
                        var content = atob("{html_b64}");
                        if (btn && content) {{
                            btn.onclick = function() {{
                                navigator.clipboard.writeText(content).then(function() {{
                                    feedback.textContent = "Copied!";
                                    feedback.style.color = "#28a745";
                                    setTimeout(function() {{ feedback.textContent = ""; }}, 2000);
                                }}).catch(function() {{
                                    feedback.textContent = "Copy failed (check permissions)";
                                    feedback.style.color = "#dc3545";
                                }});
                            }};
                        }}
                    }})();
                    </script>
                    '''
                    st.components.v1.html(copy_html, height=50)

    if pending_relocations:
        st.divider()
        st.caption(f"**{len(pending_relocations)} relocation(s) pending:**")
        pending_df = pd.DataFrame([{
            'Stop': r['stop_code'],
            'Name': r['stop_name'],
            'Effective': r['implementation_date'] if r['implementation_date'] else '⏸️ Not set',
            'Report Date': r['report_date'] if r['report_date'] else '-',
            'Status': 'Future' if r['implementation_date'] else 'Awaiting date'
        } for r in pending_relocations])
        st.dataframe(pending_df, width='stretch', hide_index=True)


def _render_commit_remeasurements(eligible_remeasurements, pending_remeasurements, previous_report_date, selected_report_date):
    """Render the remeasurements commit-tab content (used in Commit Changes and Network Editor)."""
    st.subheader("Link Remeasurements")
    st.caption("Remeasurements marked with ⚠️ have unusually large distance changes (more than 20% or more than 200 m) compared to the current physical distance. They can still be committed but should be double‑checked.")
    if not eligible_remeasurements:
        st.info(f"No remeasurements with effective dates between {previous_report_date} and {selected_report_date}.")
    else:
        st.success(f"✅ {len(eligible_remeasurements)} remeasurement(s) ready:")
        remeasure_df = pd.DataFrame([{
            'Link': f"{r['start_code']} → {r['end_code']}",
            'From': r['start_name'],
            'To': r['end_name'],
            'Current': f"{r['current_phys_distance']:.3f} km",
            'New': f"{r['new_distance']:.3f} km",
            'Change': f"{r['distance_change']:+.3f} km",
            'Effective': r['effective_date'],
            'Status': '⚠️ Has warnings' if r['warnings'] else '✅ OK',
            'Warnings': "; ".join(r['warnings']) if r['warnings'] else '-'
        } for r in eligible_remeasurements])
        st.dataframe(remeasure_df, width='stretch', hide_index=True)
    if pending_remeasurements:
        st.divider()
        st.caption(f"**{len(pending_remeasurements)} remeasurement(s) pending:**")
        pending_df = pd.DataFrame([{
            'Link': f"{r['start_code']} → {r['end_code']}",
            'Effective': r['effective_date'] if r['effective_date'] else '⏸️ Not set',
            'Report Date': r['report_date'] if r['report_date'] else '-',
            'Status': 'Future' if r['effective_date'] else 'Awaiting date'
        } for r in pending_remeasurements])
        st.dataframe(pending_df, width='stretch', hide_index=True)


def _render_commit_service_variations(eligible_service_vars, pending_service_vars, selected_report_date, next_report_date):
    """Render the service variations commit-tab content (used in Commit Changes and Network Editor)."""
    st.subheader("Service Variations")
    st.caption(f"Including changes effective: {selected_report_date} → {next_report_date}")
    if not eligible_service_vars:
        st.info(f"No service variations with effective dates between {selected_report_date} and {next_report_date}.")
    else:
        for var in eligible_service_vars:
            route_data = var.get('route_data', {})
            processed_route = route_data.get('processed_route', [])
            new_stops = route_data.get('new_stops', [])
            new_links = route_data.get('new_links', [])
            # Batch/simplified record: no service_num or _batch_, or no processed_route
            is_batch = (var.get('service_num') == '_batch_' or var.get('direction') == 0) and not processed_route
            if is_batch:
                label = f"Service Variation (Effective: {var['effective_date']})"
            else:
                label = f"Service {var['service_num']} Dir {var['direction']} (Effective: {var['effective_date']})"
            with st.expander(label):
                st.markdown(f"""
                **Summary:**
                - New Stops: {len(new_stops)}
                - New Links: {len(new_links)}
                """)
                if new_stops:
                    stops_df = pd.DataFrame([{
                        'Stop Code': s.get('stop_code'),
                        'Stop Name': s.get('stop_name'),
                        'Road': s.get('road_name'),
                        'Lat': s.get('latitude'),
                        'Lon': s.get('longitude')
                    } for s in new_stops])
                    st.dataframe(stops_df, width='stretch', hide_index=True)
                if new_links:
                    links_df = pd.DataFrame([{
                        'Link': f"{l.get('start_code')} → {l.get('end_code')}",
                        'Distance (km)': l.get('distance'),
                        'Description': l.get('description_of_change') or '-'
                    } for l in new_links])
                    st.dataframe(links_df, width='stretch', hide_index=True)
                if processed_route:
                    route_df = pd.DataFrame([{
                        'Seq': r['sequence'],
                        'Stop': r['stop_code'],
                        'Name': r['stop_name'],
                        'New': '🆕' if r.get('is_new_stop') else ''
                    } for r in processed_route])
                    st.dataframe(route_df, width='stretch', hide_index=True)
    if pending_service_vars:
        st.divider()
        st.caption(f"**{len(pending_service_vars)} service variation(s) pending:**")
        for var in pending_service_vars:
            if var.get('service_num') == '_batch_':
                st.text(f"• Service Variation - {var['effective_date'] or 'Date not set'}")
            else:
                st.text(f"• Service {var['service_num']} Dir {var['direction']} - {var['effective_date'] or 'Date not set'}")


def _render_commit_location_updates(eligible_loc_updates, pending_loc_updates, selected_report_date, next_report_date):
    """Render the location updates commit-tab content (used in Commit Changes and Network Editor)."""
    st.subheader("Stop Location Updates")
    st.caption(f"Including changes effective: {selected_report_date} → {next_report_date}")
    if not eligible_loc_updates:
        st.info(f"No location updates with effective dates between {selected_report_date} and {next_report_date}.")
    else:
        complete_loc = []
        incomplete_loc = []
        for update in eligible_loc_updates:
            is_complete, missing = check_stop_location_update_complete(update)
            if is_complete:
                complete_loc.append(update)
            else:
                incomplete_loc.append((update, missing))
        if incomplete_loc:
            st.warning(f"⚠️ {len(incomplete_loc)} update(s) incomplete:")
            for update, missing in incomplete_loc:
                st.write(f"- Stop {update['stop_code']}: {', '.join(missing)}")
        if complete_loc:
            st.success(f"✅ {len(complete_loc)} update(s) ready to commit")
            for update in complete_loc:
                with st.expander(f"Stop {update['stop_code']} - {update['current_stop_name']}"):
                    col1, col2 = st.columns(2)
                    with col1:
                        st.markdown("**Current:**")
                        if update['current_latitude'] and update['current_longitude']:
                            st.code(f"{update['current_latitude']:.6f}, {update['current_longitude']:.6f}")
                        else:
                            st.caption("Not set")
                    with col2:
                        st.markdown("**New:**")
                        if update['new_latitude'] is not None and update['new_longitude'] is not None:
                            st.code(f"{update['new_latitude']:.6f}, {update['new_longitude']:.6f}")
                        else:
                            st.caption("Not set")
                    st.caption(f"Effective: {update['effective_date']}")
    if pending_loc_updates:
        st.divider()
        st.caption(f"**{len(pending_loc_updates)} update(s) pending:**")
        for update in pending_loc_updates:
            is_complete, _ = check_stop_location_update_complete(update)
            status = '✅' if is_complete else '⚠️'
            st.text(f"• {status} Stop {update['stop_code']} - {update['effective_date'] or 'Date not set'}")


# -----------------------------------------------------------------------------
# 9. NETWORK EXPLORER
# -----------------------------------------------------------------------------
if app_mode == "Network Explorer":
    
    # =========================================================================
    # STOPS EXPLORER
    # =========================================================================
    if view_mode == "Stops":
        st.title("🚏 Stops Explorer")
        st.caption(f"Viewing data as of Report Date: **{selected_report_date}**")
        
        df = get_valid_stops_df(selected_report_date)
        df['IS_OPERATIONAL'] = df['BUS_STOP_CODE'].isin(get_active_stop_codes(selected_report_date))
        
        col1, col2 = st.columns([2, 1])
        with col1:
            search = st.text_input("🔍 Search (Code or Name)", key="stop_search")
        with col2:
            filter_active = st.selectbox("Status", ["All", "Active Only", "Inactive Only"], key="stop_filter")
        
        # Apply filters
        df_filtered = df.copy()
        if search:
            df_filtered = df_filtered[
                df_filtered['BUS_STOP_NAME'].str.contains(search, case=False, na=False) | 
                df_filtered['BUS_STOP_CODE'].astype(str).str.contains(search)
            ]
        if filter_active == "Active Only":
            df_filtered = df_filtered[df_filtered['IS_OPERATIONAL'] == True]
        elif filter_active == "Inactive Only":
            df_filtered = df_filtered[df_filtered['IS_OPERATIONAL'] == False]
        
        st.caption(f"Showing {len(df_filtered)} of {len(df)} stops")
        stop_cols = [c for c in STOPS_EXPLORER_COLUMNS if c in df_filtered.columns]
        st.dataframe(rename_columns(df_filtered[stop_cols], STOPS_EXPLORER_COLUMNS), width='stretch', hide_index=True)
        
        # Show history if search matches a specific stop
        if search:
            # Check if search is a valid stop code
            try:
                stop_code = int(search)
                if stop_code in df['BUS_STOP_CODE'].values:
                    st.divider()
                    st.subheader(f"📜 History for Stop {stop_code}")
                    
                    history_df = get_stop_history(stop_code)
                    if not history_df.empty:
                        # Get stop name for display
                        stop_name = df[df['BUS_STOP_CODE'] == stop_code]['BUS_STOP_NAME'].values[0]
                        st.caption(f"**{stop_name}**")
                        
                        # Show services using this stop
                        services_df = get_services_using_stop(stop_code, selected_report_date)
                        if not services_df.empty:
                            services_df['Operator'] = services_df['Operator'].apply(format_operator)
                            services_list = ", ".join(services_df['Service'].tolist())
                            st.caption(f"**Services:** {services_list}")
                        
                        # Same 7 columns as main table + Report Date last
                        hist_cols = [c for c in STOPS_EXPLORER_COLUMNS if c in history_df.columns]
                        hist_cols.append("REPORT_DATE")
                        history_display = history_df[hist_cols].copy()
                        history_display = rename_columns(history_display, {**STOPS_EXPLORER_COLUMNS, "REPORT_DATE": "Report Date"})
                        st.dataframe(
                            history_display,
                            width='stretch',
                            hide_index=True,
                            column_config={
                                "Effective Date": st.column_config.DateColumn(),
                                "Report Date": st.column_config.DateColumn()
                            }
                        )
                    else:
                        st.info("No history found.")
            except ValueError:
                # Search is not a number, check if it matches exactly one stop
                if len(df_filtered) == 1:
                    stop_code = df_filtered['BUS_STOP_CODE'].values[0]
                    stop_name = df_filtered['BUS_STOP_NAME'].values[0]
                    
                    st.divider()
                    st.subheader(f"📜 History for Stop {stop_code}")
                    st.caption(f"**{stop_name}**")
                    
                    # Show services using this stop
                    services_df = get_services_using_stop(stop_code, selected_report_date)
                    if not services_df.empty:
                        services_df['Operator'] = services_df['Operator'].apply(format_operator)
                        services_list = ", ".join(services_df['Service'].tolist())
                        st.caption(f"**Services:** {services_list}")
                    
                    history_df = get_stop_history(stop_code)
                    if not history_df.empty:
                        hist_cols = [c for c in STOPS_EXPLORER_COLUMNS if c in history_df.columns]
                        hist_cols.append("REPORT_DATE")
                        history_display = history_df[hist_cols].copy()
                        history_display = rename_columns(history_display, {**STOPS_EXPLORER_COLUMNS, "REPORT_DATE": "Report Date"})
                        st.dataframe(
                            history_display,
                            width='stretch',
                            hide_index=True,
                            column_config={
                                "Effective Date": st.column_config.DateColumn(),
                                "Report Date": st.column_config.DateColumn()
                            }
                        )
        
        st.divider()
        st.subheader("🗺️ Stop Map")
        st.caption("Enter stop codes below to generate a map of their locations as of the selected report date.")
        
        stop_map_input = st.text_area(
            "Stop codes (comma- or newline-separated)",
            height=100,
            placeholder="e.g., 51031, 51021",
            key="explorer_stops_stop_map_codes"
        )
        stop_map_codes = []
        if stop_map_input:
            for part in stop_map_input.replace(",", " ").split():
                try:
                    stop_map_codes.append(int(part.strip()))
                except ValueError:
                    pass
            stop_map_codes = list(dict.fromkeys(stop_map_codes))
        if stop_map_codes:
            stop_map_items = build_map_items_from_stop_codes(stop_map_codes, selected_report_date)
            if stop_map_items:
                st.metric("Stops on map", len(stop_map_items))
                stop_map_html = generate_map_html(stop_map_items, title="Stops Map")
                st.download_button(
                    label="Download Map (HTML)",
                    data=stop_map_html,
                    file_name="stops_map.html",
                    mime="text/html",
                    key="explorer_stops_stop_map_dl"
                )
            else:
                st.info("No valid stops found for this report date.")
    
    # =========================================================================
    # LINKS EXPLORER
    # =========================================================================
    elif view_mode == "Links":
        st.title("🔗 Links Explorer")
        st.caption(f"Viewing data as of Report Date: **{selected_report_date}**")
        
        df = get_valid_links_df(selected_report_date)
        
        col1, col2 = st.columns([2, 1])
        with col1:
            search = st.text_input("🔍 Search (Stop Code, e.g., 51031 or 51021-51031)", key="link_search")
        with col2:
            filter_active = st.selectbox("Status", ["All", "Active Only", "Inactive Only"], key="link_filter")
        
        # Apply filters
        df_filtered = df.copy()
        if search:
            # Check if search is a link format (e.g., 51021-51031)
            start_code, end_code = parse_link_code(search)
            if start_code and end_code:
                df_filtered = df_filtered[
                    (df_filtered['START_BUS_STOP_CODE'] == start_code) & 
                    (df_filtered['END_BUS_STOP_CODE'] == end_code)
                ]
            else:
                # Search by single stop code
                df_filtered = df_filtered[
                    df_filtered['START_BUS_STOP_CODE'].astype(str).str.contains(search) |
                    df_filtered['END_BUS_STOP_CODE'].astype(str).str.contains(search) |
                    df_filtered['START_STOP_NAME'].str.contains(search, case=False, na=False) |
                    df_filtered['END_STOP_NAME'].str.contains(search, case=False, na=False)
                ]
        
        if filter_active == "Active Only":
            df_filtered = df_filtered[df_filtered['IS_ACTIVE'] == True]
        elif filter_active == "Inactive Only":
            df_filtered = df_filtered[df_filtered['IS_ACTIVE'] == False]
        
        st.caption(f"Showing {len(df_filtered)} of {len(df)} links")
        
        # Show history if search matches a specific link
        if search:
            start_code, end_code = parse_link_code(search)
            if start_code and end_code:
                # Exact link search
                link_exists = len(df_filtered) > 0
                if link_exists:
                    st.divider()
                    st.subheader(f"📜 History for Link {start_code} → {end_code}")
                    
                    # Get stop names
                    link_row = df_filtered.iloc[0]
                    st.caption(f"**{link_row['START_STOP_NAME']}** → **{link_row['END_STOP_NAME']}**")
                    
                    # Show services using this link
                    services_df = get_services_using_link(start_code, end_code, selected_report_date)
                    if not services_df.empty:
                        services_df['Operator'] = services_df['Operator'].apply(format_operator)
                        services_list = ", ".join(services_df['Service'].tolist())
                        st.caption(f"**Services:** {services_list}")
                    
                    history_df = get_link_history(start_code, end_code)
                    if not history_df.empty:
                        eff_hist = history_df['EFFECTIVE_DATE'].copy()
                        try:
                            dt_h = pd.to_datetime(eff_hist, errors='coerce')
                            mask_2000 = dt_h.dt.date == date(2000, 1, 1)
                            eff_hist = eff_hist.where(~mask_2000, pd.NaT)
                        except Exception:
                            pass
                        link_history_display = pd.DataFrame({
                            'Bus Stop Pair': history_df.apply(
                                lambda r: f"{int(r['START_BUS_STOP_CODE'])}-{int(r['END_BUS_STOP_CODE'])}", axis=1
                            ),
                            'Link Distance': history_df['PHYSICAL_DISTANCE_KM'].round(2),
                            'Brief Description of Changes': history_df['DESCRIPTION_OF_CHANGE'].fillna('').astype(str),
                            'Effective Date': eff_hist,
                            'Report Date': history_df['REPORT_DATE']
                        })
                        st.dataframe(
                            link_history_display,
                            width='stretch',
                            hide_index=True,
                            column_config={
                                "Link Distance": st.column_config.NumberColumn(format="%.2f"),
                                "Brief Description of Changes": st.column_config.TextColumn(width="medium"),
                                "Effective Date": st.column_config.DateColumn(),
                                "Report Date": st.column_config.DateColumn()
                            }
                        )
                    else:
                        st.info("No history found.")
            elif len(df_filtered) == 1:
                # Single link result
                link_row = df_filtered.iloc[0]
                start_code = int(link_row['START_BUS_STOP_CODE'])
                end_code = int(link_row['END_BUS_STOP_CODE'])
                
                st.divider()
                st.subheader(f"📜 History for Link {start_code} → {end_code}")
                st.caption(f"**{link_row['START_STOP_NAME']}** → **{link_row['END_STOP_NAME']}**")
                
                # Show services using this link
                services_df = get_services_using_link(start_code, end_code, selected_report_date)
                if not services_df.empty:
                    services_df['Operator'] = services_df['Operator'].apply(format_operator)
                    services_list = ", ".join(services_df['Service'].tolist())
                    st.caption(f"**Services:** {services_list}")
                
                history_df = get_link_history(start_code, end_code)
                if not history_df.empty:
                    eff_hist = history_df['EFFECTIVE_DATE'].copy()
                    try:
                        dt_h = pd.to_datetime(eff_hist, errors='coerce')
                        mask_2000 = dt_h.dt.date == date(2000, 1, 1)
                        eff_hist = eff_hist.where(~mask_2000, pd.NaT)
                    except Exception:
                        pass
                    link_history_display = pd.DataFrame({
                        'Bus Stop Pair': history_df.apply(
                            lambda r: f"{int(r['START_BUS_STOP_CODE'])}-{int(r['END_BUS_STOP_CODE'])}", axis=1
                        ),
                        'Link Distance': history_df['PHYSICAL_DISTANCE_KM'].round(2),
                        'Brief Description of Changes': history_df['DESCRIPTION_OF_CHANGE'].fillna('').astype(str),
                        'Effective Date': eff_hist,
                        'Report Date': history_df['REPORT_DATE']
                    })
                    st.dataframe(
                        link_history_display,
                        width='stretch',
                        hide_index=True,
                        column_config={
                            "Link Distance": st.column_config.NumberColumn(format="%.2f"),
                            "Brief Description of Changes": st.column_config.TextColumn(width="medium"),
                            "Effective Date": st.column_config.DateColumn(),
                            "Report Date": st.column_config.DateColumn()
                        }
                    )
        
        # 2dp masterlist (built from filtered links so search/status apply)
        effective_dates_ml = df_filtered['EFFECTIVE_DATE'].copy()
        try:
            dt_dates = pd.to_datetime(effective_dates_ml, errors='coerce')
            mask_2000 = dt_dates.dt.date == date(2000, 1, 1)
            effective_dates_ml = effective_dates_ml.where(~mask_2000, pd.NaT)
        except Exception:
            pass
        masterlist_df = pd.DataFrame({
            'Bus Stop Pair': df_filtered.apply(
                lambda r: f"{int(r['START_BUS_STOP_CODE'])}-{int(r['END_BUS_STOP_CODE'])}", axis=1
            ),
            'Link Distance': df_filtered['PHYSICAL_DISTANCE_KM'].round(2),
            'Brief Description of Changes': df_filtered['DESCRIPTION_OF_CHANGE'].fillna('').astype(str),
            'Effective Date': effective_dates_ml
        })
        # For Excel download: full masterlist and highlighting from full df
        highlight_report_date = get_previous_report_date_from_db(selected_report_date + timedelta(days=1))
        if highlight_report_date is not None:
            highlight_date_norm = pd.to_datetime(highlight_report_date).date()
            is_current_report = pd.to_datetime(df['REPORT_DATE']).dt.date == highlight_date_norm
            highlight_label = highlight_date_norm.strftime("%d %b %Y") if hasattr(highlight_date_norm, "strftime") else str(highlight_report_date)
        else:
            is_current_report = pd.Series(False, index=df.index)
            highlight_label = "N/A"
        
        st.caption(
            f"Rows updated in the most recent report (**{highlight_label}**) are highlighted in the Excel download."
        )
        st.dataframe(
            masterlist_df,
            width='stretch',
            hide_index=True,
            column_config={
                "Link Distance": st.column_config.NumberColumn(format="%.2f"),
                "Effective Date": st.column_config.DateColumn(),
                "Brief Description of Changes": st.column_config.TextColumn(width="large")
            }
        )
        
        def build_2dp_masterlist_excel():
            # Full masterlist from df for download (with highlighting)
            eff_dl = df['EFFECTIVE_DATE'].copy()
            try:
                dt_d = pd.to_datetime(eff_dl, errors='coerce')
                mask_2000 = dt_d.dt.date == date(2000, 1, 1)
                eff_dl = eff_dl.where(~mask_2000, pd.NaT)
            except Exception:
                pass
            full_masterlist = pd.DataFrame({
                'Bus Stop Pair': df.apply(
                    lambda r: f"{int(r['START_BUS_STOP_CODE'])}-{int(r['END_BUS_STOP_CODE'])}", axis=1
                ),
                'Link Distance': df['PHYSICAL_DISTANCE_KM'].round(2),
                'Brief Description of Changes': df['DESCRIPTION_OF_CHANGE'].fillna('').astype(str),
                'Effective Date': eff_dl
            })
            buffer = io.BytesIO()
            full_masterlist.to_excel(buffer, index=False, sheet_name='2dp masterlist', engine='openpyxl')
            buffer.seek(0)
            try:
                from openpyxl import load_workbook
                from openpyxl.styles import PatternFill
                wb = load_workbook(buffer)
                ws = wb.active
                fill = PatternFill(start_color='FFE699', end_color='FFE699', fill_type='solid')
                for i in range(len(full_masterlist)):
                    if is_current_report.iloc[i]:
                        for col in range(1, len(full_masterlist.columns) + 1):
                            ws.cell(row=i + 2, column=col).fill = fill
                out = io.BytesIO()
                wb.save(out)
                out.seek(0)
                return out.getvalue()
            except Exception:
                buffer.seek(0)
                return buffer.getvalue()
        
        st.download_button(
            label="📥 Download 2dp masterlist (Excel)",
            data=build_2dp_masterlist_excel(),
            file_name=f"2dp_masterlist_{selected_report_date}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            key="download_2dp_masterlist"
        )
    
    # =========================================================================
    # CHANGES EXPLORER
    # =========================================================================
    elif view_mode == "Changes":
        st.title("📋 Changes Between Reports")
        
        # Get previous report date
        previous_report = get_previous_report_date_from_db(selected_report_date)
        
        if previous_report is None:
            previous_report = date(1900, 1, 1)
            st.info(f"Showing all changes up to **{selected_report_date}** (no previous report found)")
        else:
            st.info(f"Showing changes between **{previous_report}** and **{selected_report_date}**")
        
        # Summary metrics (stops and links only)
        stop_changes = get_stop_changes_between_reports(previous_report, selected_report_date)
        link_changes = get_link_changes_between_reports(previous_report, selected_report_date)
        
        col1, col2 = st.columns(2)
        col1.metric("🚏 Stops", len(stop_changes))
        col2.metric("🔗 Links", len(link_changes))
        
        total_changes = len(stop_changes) + len(link_changes)
        
        if total_changes == 0:
            st.success("✅ No changes found between these report dates.")
        else:
            st.divider()
            
            # Tabs: Stops, Links, All Changes
            tab_stops, tab_links, tab_all = st.tabs([
                f"🚏 Stops ({len(stop_changes)})",
                f"🔗 Links ({len(link_changes)})",
                "📋 All Changes"
            ])
            
            # -----------------------------------------------------------------
            # STOP CHANGES TAB
            # -----------------------------------------------------------------
            with tab_stops:
                if stop_changes.empty:
                    st.info("No stop changes in this period.")
                else:
                    st.subheader("Stop Changes")
                    
                    # Group by stop code
                    stop_codes = stop_changes['BUS_STOP_CODE'].unique()
                    st.caption(f"{len(stop_codes)} stop(s) affected")
                    
                    for stop_code in stop_codes:
                        stop_records = stop_changes[stop_changes['BUS_STOP_CODE'] == stop_code]
                        latest = stop_records.iloc[0]
                        
                        with st.expander(f"🚏 {stop_code} - {latest['BUS_STOP_NAME']}"):
                            st.markdown(f"""
                            **Road:** {latest['ROAD_NAME']}  
                            **Location:** ({latest['LATITUDE']:.6f}, {latest['LONGITUDE']:.6f})  
                            **Effective:** {latest['EFFECTIVE_DATE']}  
                            **Description:** {latest['DESCRIPTION_OF_CHANGE'] or '-'}
                            """)
                            
                            if len(stop_records) > 1:
                                st.caption(f"**{len(stop_records)} version(s) in this period:**")
                                st.dataframe(
                                    stop_records[['VERSION_NUM', 'EFFECTIVE_DATE', 'DESCRIPTION_OF_CHANGE', 'UPDATED_BY']],
                                    width='stretch',
                                    hide_index=True,
                                    column_config={
                                        "VERSION_NUM": st.column_config.NumberColumn("Ver", format="%d"),
                                        "EFFECTIVE_DATE": st.column_config.DateColumn("Effective")
                                    }
                                )
            
            # -----------------------------------------------------------------
            # LINK CHANGES TAB
            # -----------------------------------------------------------------
            with tab_links:
                if link_changes.empty:
                    st.info("No link changes in this period.")
                else:
                    st.subheader("Link Changes")
                    
                    # Summary table
                    link_summary = link_changes.copy()
                    link_summary['Link'] = link_summary['START_BUS_STOP_CODE'].astype(str) + ' → ' + link_summary['END_BUS_STOP_CODE'].astype(str)
                    link_summary['From'] = link_summary['START_STOP_NAME']
                    link_summary['To'] = link_summary['END_STOP_NAME']
                    link_summary['Phys (km)'] = link_summary['PHYSICAL_DISTANCE_KM'].apply(lambda x: f"{x:.2f}" if pd.notna(x) else '-')
                    link_summary['Fare (km)'] = link_summary['FARE_DISTANCE_KM'].apply(lambda x: f"{x:.2f}" if pd.notna(x) else '-')
                    
                    st.dataframe(
                        link_summary[['Link', 'From', 'To', 'Phys (km)', 'Fare (km)', 'EFFECTIVE_DATE', 'DESCRIPTION_OF_CHANGE']],
                        width='stretch',
                        hide_index=True,
                        column_config={
                            "EFFECTIVE_DATE": st.column_config.DateColumn("Effective"),
                            "DESCRIPTION_OF_CHANGE": st.column_config.TextColumn("Description")
                        }
                    )
                
                # Changed links in latest report (same as highlighted rows in 2dp masterlist) - 4 columns + download
                st.divider()
                st.subheader("Changed links in latest report")
                highlight_report_date = get_previous_report_date_from_db(selected_report_date + timedelta(days=1))
                if highlight_report_date is not None:
                    changed_in_report = get_link_changes_between_reports(
                        highlight_report_date - timedelta(days=1), highlight_report_date
                    )
                    if not changed_in_report.empty:
                        # Keep only the final version of each link (query is ordered by VERSION_NUM DESC)
                        changed_in_report = changed_in_report.drop_duplicates(
                            subset=['START_BUS_STOP_CODE', 'END_BUS_STOP_CODE'], keep='first'
                        ).reset_index(drop=True)
                        eff_dates = changed_in_report['EFFECTIVE_DATE'].copy()
                        try:
                            dt_dates = pd.to_datetime(eff_dates, errors='coerce')
                            mask_2000 = dt_dates.dt.date == date(2000, 1, 1)
                            eff_dates = eff_dates.where(~mask_2000, pd.NaT)
                        except Exception:
                            pass
                        changed_links_df = pd.DataFrame({
                            'Bus Stop Pair': changed_in_report.apply(
                                lambda r: f"{int(r['START_BUS_STOP_CODE'])}-{int(r['END_BUS_STOP_CODE'])}", axis=1
                            ),
                            'Link Distance': changed_in_report['PHYSICAL_DISTANCE_KM'].round(2),
                            'Brief Description of Changes': changed_in_report['DESCRIPTION_OF_CHANGE'].fillna('').astype(str),
                            'Effective Date': eff_dates
                        })
                        highlight_label = pd.to_datetime(highlight_report_date).date()
                        highlight_label = highlight_label.strftime("%d %b %Y") if hasattr(highlight_label, "strftime") else str(highlight_report_date)
                        st.caption(f"Links updated in the most recent report (**{highlight_label}**). Same 4 columns as 2dp masterlist.")
                        st.dataframe(
                            changed_links_df,
                            width='stretch',
                            hide_index=True,
                            column_config={
                                "Link Distance": st.column_config.NumberColumn(format="%.2f"),
                                "Effective Date": st.column_config.DateColumn(),
                                "Brief Description of Changes": st.column_config.TextColumn(width="large")
                            }
                        )
                        buf = io.BytesIO()
                        changed_links_df.to_excel(buf, index=False, sheet_name='Changed links', engine='openpyxl')
                        buf.seek(0)
                        _fn_date = pd.to_datetime(highlight_report_date).strftime("%Y-%m-%d") if highlight_report_date else "report"
                        st.download_button(
                            label="📥 Download changed links (Excel)",
                            data=buf.getvalue(),
                            file_name=f"changed_links_{_fn_date}.xlsx",
                            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                            key="download_changed_links_changes_tab"
                        )
                    else:
                        st.info(f"No link changes in the most recent report ({pd.to_datetime(highlight_report_date).date() if highlight_report_date else 'N/A'}).")
                else:
                    st.info("No report date found on or before the selected date.")
            
            # -----------------------------------------------------------------
            # ALL CHANGES TAB
            # -----------------------------------------------------------------
            with tab_all:
                st.subheader("All Changes Summary")
                
                # Build combined list
                all_changes = []
                
                for _, row in stop_changes.iterrows():
                    all_changes.append({
                        'Type': '🚏 Stop',
                        'Entity': f"{row['BUS_STOP_CODE']} - {row['BUS_STOP_NAME']}",
                        'Effective': row['EFFECTIVE_DATE'],
                        'Description': row['DESCRIPTION_OF_CHANGE'] or '-',
                        'Updated By': row['UPDATED_BY'],
                        'Updated At': row['UPDATED_TIMESTAMP']
                    })
                
                for _, row in link_changes.iterrows():
                    all_changes.append({
                        'Type': '🔗 Link',
                        'Entity': f"{row['START_BUS_STOP_CODE']} → {row['END_BUS_STOP_CODE']}",
                        'Effective': row['EFFECTIVE_DATE'],
                        'Description': row['DESCRIPTION_OF_CHANGE'] or '-',
                        'Updated By': row['UPDATED_BY'],
                        'Updated At': row['UPDATED_TIMESTAMP']
                    })
                
                if all_changes:
                    all_df = pd.DataFrame(all_changes)
                    all_df = all_df.sort_values('Updated At', ascending=False)
                    
                    # Filter options
                    col1, col2 = st.columns(2)
                    with col1:
                        filter_type = st.multiselect(
                            "Filter by Type",
                            options=['🚏 Stop', '🔗 Link'],
                            default=['🚏 Stop', '🔗 Link'],
                            key="changes_filter_type"
                        )
                    with col2:
                        search_entity = st.text_input("Search Entity", key="changes_search_entity")
                    
                    # Apply filters
                    filtered_df = all_df[all_df['Type'].isin(filter_type)]
                    if search_entity:
                        filtered_df = filtered_df[filtered_df['Entity'].str.contains(search_entity, case=False, na=False)]
                    
                    st.caption(f"Showing {len(filtered_df)} of {len(all_df)} changes")
                    
                    st.dataframe(
                        filtered_df,
                        width='stretch',
                        hide_index=True,
                        column_config={
                            "Effective": st.column_config.DateColumn(),
                            "Updated At": st.column_config.DatetimeColumn()
                        }
                    )
                    
                    # Download option
                    st.divider()
                    csv = filtered_df.to_csv(index=False)
                    st.download_button(
                        label="📥 Download Changes (CSV)",
                        data=csv,
                        file_name=f"changes_{previous_report}_to_{selected_report_date}.csv",
                        mime="text/csv"
                    )
                else:
                    st.info("No changes to display.")

    # =========================================================================
    # TOOLS EXPLORER
    # =========================================================================
    elif view_mode == "Tools":
        st.title("🛠️ Network Tools")
        
        tab_converter, tab_distance, tab_lookup, tab_stop_map = st.tabs([
            "🧮 Coordinate Converter",
            "📏 Distance Calculator",
            "🔍 Quick Lookup",
            "🗺️ Stop Map"
        ])
        
        # -----------------------------------------------------------------
        # COORDINATE CONVERTER TAB
        # -----------------------------------------------------------------
        with tab_converter:
            st.subheader("SVY21 ↔ WGS84 Coordinate Converter")
            
            st.markdown("""
            Convert between Singapore's SVY21 projection and WGS84 (GPS) coordinates.
            
            | System | Format | Example |
            |--------|--------|---------|
            | **SVY21** | Easting (X), Northing (Y) | 28001.642, 38744.572 |
            | **WGS84** | Latitude, Longitude | 1.366666, 103.833333 |
            """)
            
            st.divider()
            
            conv_method = st.radio(
                "Conversion Method",
                ["Manual Entry", "Parse String", "Bulk Convert"],
                horizontal=True,
                key="tools_conv_method"
            )
            
            if conv_method == "Manual Entry":
                st.markdown("#### Enter SVY21 Coordinates")
                
                col1, col2 = st.columns(2)
                with col1:
                    manual_easting = st.number_input(
                        "Easting (X)",
                        value=28001.642,
                        format="%.3f",
                        help="X coordinate in meters",
                        key="tools_manual_easting"
                    )
                with col2:
                    manual_northing = st.number_input(
                        "Northing (Y)",
                        value=38744.572,
                        format="%.3f",
                        help="Y coordinate in meters",
                        key="tools_manual_northing"
                    )
                
                if st.button("🔄 Convert to WGS84", type="primary", key="tools_manual_convert"):
                    if manual_easting > 0 and manual_northing > 0:
                        try:
                            lat, lon = svy21_to_wgs84(manual_northing, manual_easting)
                            
                            if is_valid_wgs84_singapore(lat, lon):
                                st.success("✅ Conversion Successful")
                                
                                col1, col2 = st.columns(2)
                                with col1:
                                    st.metric("Latitude", f"{lat:.6f}")
                                with col2:
                                    st.metric("Longitude", f"{lon:.6f}")
                                
                                st.divider()
                                st.markdown("**Copy-ready formats:**")
                                
                                st.code(f"{lat:.6f}, {lon:.6f}", language=None)
                                st.code(f"Lat: {lat:.6f}\nLon: {lon:.6f}", language=None)
                            else:
                                st.error("⚠️ Result is outside Singapore bounds. Check your input.")
                        except Exception as e:
                            st.error(f"Conversion error: {e}")
                    else:
                        st.warning("Please enter valid positive coordinates.")
            
            elif conv_method == "Parse String":
                st.markdown("#### Parse Coordinate String")
                
                st.markdown("""
                Paste any coordinate format and the system will auto-detect and convert:
                - `28001.642, 38744.572` (SVY21)
                - `1.366666, 103.833333` (WGS84)
                - `N 38744.572 E 28001.642` (Labeled SVY21)
                - `Lat: 1.366666 Long: 103.833333` (Labeled WGS84)
                """)
                
                parse_input = st.text_area(
                    "Paste coordinates here",
                    height=100,
                    placeholder="e.g., N 38744.572 E 28001.642",
                    key="tools_parse_input"
                )
                
                if st.button("🔍 Parse & Convert", type="primary", key="tools_parse_convert"):
                    if parse_input:
                        # Clean input
                        parse_input = clean_input_string(parse_input)
                        
                        lat, lon = parse_coordinate_string(parse_input)
                        
                        if lat is not None and lon is not None:
                            if is_valid_wgs84_singapore(lat, lon):
                                st.success("✅ Parsed Successfully")
                                
                                col1, col2 = st.columns(2)
                                with col1:
                                    st.metric("Latitude", f"{lat:.6f}")
                                with col2:
                                    st.metric("Longitude", f"{lon:.6f}")
                                
                                st.code(f"{lat:.6f}, {lon:.6f}", language=None)
                            else:
                                st.error("⚠️ Parsed coordinates are outside Singapore bounds.")
                        else:
                            st.error("❌ Could not parse the input. Please check the format.")
                    else:
                        st.warning("Please enter coordinates to parse.")
            
            elif conv_method == "Bulk Convert":
                st.markdown("#### Bulk Convert SVY21 to WGS84")
                
                st.markdown("Paste multiple coordinates (one per row) or use the data editor.")
                
                bulk_df = st.data_editor(
                    pd.DataFrame({
                        'Easting (X)': pd.Series(dtype='float64'),
                        'Northing (Y)': pd.Series(dtype='float64'),
                        'Latitude': pd.Series(dtype='float64'),
                        'Longitude': pd.Series(dtype='float64')
                    }),
                    num_rows="dynamic",
                    width='stretch',
                    key="tools_bulk_editor",
                    column_config={
                        "Easting (X)": st.column_config.NumberColumn(format="%.3f"),
                        "Northing (Y)": st.column_config.NumberColumn(format="%.3f"),
                        "Latitude": st.column_config.NumberColumn(format="%.6f", disabled=True),
                        "Longitude": st.column_config.NumberColumn(format="%.6f", disabled=True)
                    }
                )
                
                if st.button("🔄 Convert All", type="primary", key="tools_bulk_convert"):
                    if not bulk_df.empty:
                        results = []
                        errors = 0
                        
                        for idx, row in bulk_df.iterrows():
                            easting = row['Easting (X)']
                            northing = row['Northing (Y)']
                            
                            if pd.notna(easting) and pd.notna(northing) and easting > 0 and northing > 0:
                                try:
                                    lat, lon = svy21_to_wgs84(northing, easting)
                                    if is_valid_wgs84_singapore(lat, lon):
                                        results.append({
                                            'Easting (X)': easting,
                                            'Northing (Y)': northing,
                                            'Latitude': lat,
                                            'Longitude': lon
                                        })
                                    else:
                                        errors += 1
                                except:
                                    errors += 1
                        
                        if results:
                            result_df = pd.DataFrame(results)
                            st.success(f"✅ Converted {len(results)} coordinate(s)")
                            
                            if errors > 0:
                                st.warning(f"⚠️ {errors} row(s) failed or were outside bounds")
                            
                            st.dataframe(
                                result_df,
                                width='stretch',
                                hide_index=True,
                                column_config={
                                    "Easting (X)": st.column_config.NumberColumn(format="%.3f"),
                                    "Northing (Y)": st.column_config.NumberColumn(format="%.3f"),
                                    "Latitude": st.column_config.NumberColumn(format="%.6f"),
                                    "Longitude": st.column_config.NumberColumn(format="%.6f")
                                }
                            )
                            
                            # Download option
                            csv = result_df.to_csv(index=False)
                            st.download_button(
                                label="📥 Download Results (CSV)",
                                data=csv,
                                file_name="converted_coordinates.csv",
                                mime="text/csv"
                            )
                        else:
                            st.error("No valid coordinates to convert.")
                    else:
                        st.warning("Please enter coordinates in the table.")
        
        # -----------------------------------------------------------------
        # DISTANCE CALCULATOR TAB
        # -----------------------------------------------------------------
        with tab_distance:
            st.subheader("📏 Distance Calculator")
            
            st.markdown("Calculate straight-line distance between two points.")
            st.caption("Enter coordinates as numbers or as strings (e.g., '1.3521, 103.8198' or '28001.642, 38744.572' for SVY21)")
            
            col1, col2 = st.columns(2)
            
            with col1:
                st.markdown("**Point A**")
                point_a_input = st.text_input("Coordinates (string or number)", placeholder="e.g., 1.3521, 103.8198", key="dist_point_a")
                
                # Try to parse string input first
                parsed_lat1, parsed_lon1 = None, None
                if point_a_input:
                    parsed_lat1, parsed_lon1 = parse_coordinate_string(point_a_input)
                    if parsed_lat1 is not None and parsed_lon1 is not None:
                        st.success(f"✅ Parsed: {parsed_lat1:.6f}, {parsed_lon1:.6f}")
                    else:
                        st.warning("⚠️ Could not parse coordinates. Using number inputs below.")
                
                # Always show number inputs as fallback or for direct entry
                default_lat1 = parsed_lat1 if parsed_lat1 is not None else 1.3521
                default_lon1 = parsed_lon1 if parsed_lon1 is not None else 103.8198
                dist_lat1 = st.number_input("Latitude", value=default_lat1, format="%.6f", key="dist_lat1")
                dist_lon1 = st.number_input("Longitude", value=default_lon1, format="%.6f", key="dist_lon1")
            
            with col2:
                st.markdown("**Point B**")
                point_b_input = st.text_input("Coordinates (string or number)", placeholder="e.g., 1.3621, 103.8298", key="dist_point_b")
                
                # Try to parse string input first
                parsed_lat2, parsed_lon2 = None, None
                if point_b_input:
                    parsed_lat2, parsed_lon2 = parse_coordinate_string(point_b_input)
                    if parsed_lat2 is not None and parsed_lon2 is not None:
                        st.success(f"✅ Parsed: {parsed_lat2:.6f}, {parsed_lon2:.6f}")
                    else:
                        st.warning("⚠️ Could not parse coordinates. Using number inputs below.")
                
                # Always show number inputs as fallback or for direct entry
                default_lat2 = parsed_lat2 if parsed_lat2 is not None else 1.3621
                default_lon2 = parsed_lon2 if parsed_lon2 is not None else 103.8298
                dist_lat2 = st.number_input("Latitude", value=default_lat2, format="%.6f", key="dist_lat2")
                dist_lon2 = st.number_input("Longitude", value=default_lon2, format="%.6f", key="dist_lon2")
            
            if st.button("📏 Calculate Distance", type="primary", key="calc_distance"):
                # Haversine formula
                R = 6371000  # Earth's radius in meters
                
                lat1_rad = math.radians(dist_lat1)
                lat2_rad = math.radians(dist_lat2)
                delta_lat = math.radians(dist_lat2 - dist_lat1)
                delta_lon = math.radians(dist_lon2 - dist_lon1)
                
                a = math.sin(delta_lat / 2) ** 2 + math.cos(lat1_rad) * math.cos(lat2_rad) * math.sin(delta_lon / 2) ** 2
                c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
                distance_m = R * c
                
                st.success("✅ Distance Calculated")
                
                col1, col2, col3 = st.columns(3)
                col1.metric("Meters", f"{distance_m:.2f} m")
                col2.metric("Kilometers", f"{distance_m / 1000:.3f} km")
                col3.metric("Approx. Walk Time", f"{distance_m / 80:.0f} mins")  # ~80m/min walking
        
        # -----------------------------------------------------------------
        # QUICK LOOKUP TAB
        # -----------------------------------------------------------------
        with tab_lookup:
            st.subheader("🔍 Quick Lookup")
            
            st.markdown("Quickly look up entity details by code/number.")
            
            lookup_type = st.radio(
                "Lookup Type",
                ["Stop", "Link", "Service"],
                horizontal=True,
                key="lookup_type"
            )
            
            if lookup_type == "Stop":
                lookup_code = st.text_input("Stop Code", placeholder="e.g., 51031", key="lookup_stop_code")
                
                if st.button("🔍 Lookup", key="lookup_stop_btn"):
                    if lookup_code:
                        try:
                            stop_code = int(lookup_code)
                            stop = get_stop_by_code(stop_code, selected_report_date)
                            
                            if stop is not None:
                                st.success(f"✅ Found Stop {stop_code}")
                                
                                col1, col2 = st.columns(2)
                                with col1:
                                    st.markdown(f"""
                                    **Name:** {stop['BUS_STOP_NAME']}  
                                    **Road:** {stop['ROAD_NAME']}  
                                    **Marker ID:** {stop['MARKER_ID'] or '-'}
                                    """)
                                with col2:
                                    st.markdown(f"""
                                    **Latitude:** {stop['LATITUDE']:.6f}  
                                    **Longitude:** {stop['LONGITUDE']:.6f}  
                                    **Has PIDS:** {'✅' if stop['HAS_PIDS'] else '❌'}
                                    """)
                                
                                st.code(f"{stop['LATITUDE']:.6f}, {stop['LONGITUDE']:.6f}")
                            else:
                                st.error(f"Stop {stop_code} not found")
                        except ValueError:
                            st.error("Invalid stop code")
            
            elif lookup_type == "Link":
                col1, col2 = st.columns(2)
                with col1:
                    lookup_start = st.text_input("Start Stop", placeholder="e.g., 51031", key="lookup_link_start")
                with col2:
                    lookup_end = st.text_input("End Stop", placeholder="e.g., 51039", key="lookup_link_end")
                
                if st.button("🔍 Lookup", key="lookup_link_btn"):
                    if lookup_start and lookup_end:
                        try:
                            start_code = int(lookup_start)
                            end_code = int(lookup_end)
                            link = get_link_by_codes(start_code, end_code, selected_report_date)
                            
                            if link is not None:
                                st.success(f"✅ Found Link {start_code} → {end_code}")
                                
                                col1, col2 = st.columns(2)
                                col1.metric("Physical Distance", f"{link['PHYSICAL_DISTANCE_KM']:.2f} km" if pd.notna(link['PHYSICAL_DISTANCE_KM']) else '-')
                                col2.metric("Fare Distance", f"{link['FARE_DISTANCE_KM']:.2f} km" if pd.notna(link['FARE_DISTANCE_KM']) else '-')
                            else:
                                st.error(f"Link {start_code} → {end_code} not found")
                        except ValueError:
                            st.error("Invalid stop codes")
            
            elif lookup_type == "Service":
                col1, col2 = st.columns(2)
                with col1:
                    lookup_svc = st.text_input("Service Number", placeholder="e.g., 54", key="lookup_svc_num")
                with col2:
                    lookup_dir = st.selectbox("Direction", options=[1, 2], key="lookup_svc_dir")
                
                if st.button("🔍 Lookup", key="lookup_svc_btn"):
                    if lookup_svc:
                        svc = get_service_by_number_direction(lookup_svc, lookup_dir, selected_report_date)
                        
                        if svc is not None and not svc.empty:
                            svc_row = svc.iloc[0]
                            st.success(f"✅ Found Service {lookup_svc} Dir {lookup_dir}")
                            
                            col1, col2 = st.columns(2)
                            with col1:
                                st.markdown(f"""
                                **Service ID:** {svc_row['SERVICE_INTERNAL_ID']}  
                                **Operator:** {format_operator(svc_row['OPERATOR_ID'])}  
                                **Variant:** {svc_row['VARIANT']}
                                """)
                            with col2:
                                st.markdown(f"""
                                **Active:** {'✅' if svc_row['IS_SERVICE_ACTIVE'] else '❌'}  
                                **Effective:** {svc_row['EFFECTIVE_DATE']}
                                """)
                            
                            # Show route summary
                            route = get_service_route(svc_row['SERVICE_INTERNAL_ID'], selected_report_date)
                            if not route.empty:
                                st.caption(f"**Route:** {len(route)} stops | {route.iloc[0]['BUS_STOP_NAME']} → {route.iloc[-1]['BUS_STOP_NAME']}")
                        else:
                            st.error(f"Service {lookup_svc} Dir {lookup_dir} not found")

        # -----------------------------------------------------------------
        # STOP MAP TAB
        # -----------------------------------------------------------------
        with tab_stop_map:
            st.subheader("Map stops by list")
            st.caption(f"Stops are shown as of Report Date: **{selected_report_date}**")
            
            stop_codes_input = st.text_area(
                "Stop codes (comma- or newline-separated)",
                height=120,
                placeholder="e.g., 51031, 51021\n53011",
                key="explorer_tools_stop_map_codes"
            )
            
            parsed_codes = []
            if stop_codes_input:
                for part in stop_codes_input.replace(",", " ").split():
                    try:
                        parsed_codes.append(int(part.strip()))
                    except ValueError:
                        pass
                parsed_codes = list(dict.fromkeys(parsed_codes))
            
            if parsed_codes:
                map_items = build_map_items_from_stop_codes(parsed_codes, selected_report_date)
                found = len(map_items)
                missing = len(parsed_codes) - found
                if missing > 0:
                    st.warning(f"{missing} stop(s) not found for this report date.")
                if map_items:
                    st.metric("Stops on map", found)
                    html_content = generate_map_html(map_items, title="Stops Map")
                    st.download_button(
                        label="Download Map (HTML)",
                        data=html_content,
                        file_name="stops_map.html",
                        mime="text/html",
                        key="explorer_tools_stop_map_dl"
                    )
                else:
                    st.info("No valid stops to display.")
            else:
                st.info("Enter at least one stop code to generate the map.")

# -----------------------------------------------------------------------------
# 10. NETWORK EDITOR
# -----------------------------------------------------------------------------
elif app_mode == "Network Editor":

    _can_editor = st.session_state.user["role"] in ("editor", "manager", "admin")
    if not _can_editor:
        st.warning("Access denied. You do not have permission to use Network Editor.")
    if _can_editor:
            # Build states list from sidebar checkboxes
            states_to_show = []
            if show_staged:
                states_to_show.append('STAGED')
            if show_committed:
                states_to_show.append('COMMITTED')
            if show_postponed:
                states_to_show.append('POSTPONED')
            if show_cancelled:
                states_to_show.append('CANCELLED')
            
            if not states_to_show:
                states_to_show = ['STAGED']
            
            if edit_mode == "Relocation":
                st.title("🚏 Bus Stop Relocation")
        
                # Warning configuration (session-scoped)
                warning_key = "relocation_end_warning_days"
                default_warning_days = RELOCATION_END_WARNING_DEFAULT_DAYS
                current_warning_days = st.session_state.get(warning_key, default_warning_days)
                with st.expander("Warning settings", expanded=False):
                    days_value = st.number_input(
                        "Warn when end date is within N days",
                        min_value=1,
                        max_value=90,
                        value=int(current_warning_days),
                        step=1,
                        help="Controls when warnings appear for Interim/Temporary relocations with approaching end dates.",
                    )
                    st.session_state[warning_key] = int(days_value)
                warning_days = int(st.session_state[warning_key])
                
                # Load all selected states
                all_relocations = load_staged_relocations(selected_report_date, states=states_to_show)
        
                # High-level warnings for end dates
                missing_end_date = [
                    r for r in all_relocations
                    if (r.get('status') in ('Interim', 'Temporary'))
                    and (r.get('state') not in ('POSTPONED', 'CANCELLED'))
                    and not r.get('end_date')
                ]
                if missing_end_date:
                    stops_str = ", ".join(str(r['stop_code']) for r in missing_end_date)
                    st.warning(f"{len(missing_end_date)} Interim/Temporary relocation(s) have no End Date set: {stops_str}")
        
                ending_soon, overdue = get_relocations_ending_soon(all_relocations, warning_days)
                if ending_soon:
                    stops_str = ", ".join(f"{r['stop_code']} ({r['end_date']})" for r in ending_soon)
                    st.info(f"{len(ending_soon)} Interim/Temporary relocation(s) have end dates within {warning_days} day(s): {stops_str}")
                if overdue:
                    stops_str = ", ".join(f"{r['stop_code']} ({r['end_date']})" for r in overdue)
                    st.warning(f"{len(overdue)} Interim/Temporary relocation(s) have end dates in the past: {stops_str}")
                
                # Separate by state and sort each group by effective date then stop code
                staged = sorted(
                    [r for r in all_relocations if r['state'] == 'STAGED'],
                    key=_relocation_sort_key
                )
                committed = sorted(
                    [r for r in all_relocations if r['state'] == 'COMMITTED'],
                    key=_relocation_sort_key
                )
                postponed = sorted(
                    [r for r in all_relocations if r['state'] == 'POSTPONED'],
                    key=_relocation_sort_key
                )
                cancelled = sorted(
                    [r for r in all_relocations if r['state'] == 'CANCELLED'],
                    key=_relocation_sort_key
                )
                
                # Show non-staged records (read-only)
                if committed or postponed or cancelled:
                    st.subheader("📜 Change History")
                    
                    tabs = []
                    tab_names = []
                    
                    if committed:
                        tab_names.append(f"✅ Committed ({len(committed)})")
                    if postponed:
                        tab_names.append(f"⏸️ Postponed ({len(postponed)})")
                    if cancelled:
                        tab_names.append(f"❌ Cancelled ({len(cancelled)})")
                    
                    if tab_names:
                        tabs = st.tabs(tab_names)
                        tab_idx = 0
                        
                        if committed:
                            with tabs[tab_idx]:
                                display_relocation_history(committed, 'COMMITTED')
                            tab_idx += 1
                        
                        if postponed:
                            with tabs[tab_idx]:
                                display_relocation_history(postponed, 'POSTPONED')
                                # Allow reactivating postponed items
                                st.divider()
                                st.caption("**Reactivate postponed items:**")
                                for rel in postponed:
                                    col1, col2 = st.columns([3, 1])
                                    with col1:
                                        st.text(f"Stop {rel['stop_code']} - {rel['stop_name']}")
                                    with col2:
                                        if st.button("📝 Reactivate", key=f"reactivate_rel_{rel['id']}"):
                                            success, err = update_relocation_state(rel['id'], 'STAGED', user_id, "Reactivated from postponed")
                                            if success:
                                                st.success("Reactivated!")
                                                st.rerun()
                                            else:
                                                st.error(err)
                            tab_idx += 1
                        
                        if cancelled:
                            with tabs[tab_idx]:
                                display_relocation_history(cancelled, 'CANCELLED')
                    
                    st.divider()
                
                # Staged items (editable)
                st.subheader(f"📝 Staged Relocations ({len(staged)})")
                st.markdown("**Add/edit relocations.** Link changes calculated automatically.")
                st.caption(
                    "⚠️ Relocations showing a warning icon may have missing optional data "
                    "(coordinates or end date) or large link distance adjustments. "
                    "Review these warnings before committing. "
                    "💡 Go to **Commit Changes** mode to commit staged changes."
                )
                
                edited_df = st.data_editor(
                    staged_relocations_to_df(staged),
                    num_rows="dynamic",
                    width='stretch',
                    key="rel_editor",
                    column_config=get_relocation_editor_config()
                )
                
                col1, col2, col3, col4 = st.columns([1, 1, 1, 1])
                
                with col1:
                    if st.button("🗑️ Clear All", type="secondary"):
                        session.sql(f"DELETE FROM {SCHEMA_PATH}.STAGED_RELOCATIONS WHERE STATE = 'STAGED'").collect()
                        st.rerun()
                
                with col2:
                    if st.button("↩️ Revert"):
                        st.rerun()
                
                with col3:
                    if st.button("💾 Save", type="primary"):
                        if edited_df.empty or edited_df['Stop Code'].isna().all():
                            session.sql(f"DELETE FROM {SCHEMA_PATH}.STAGED_RELOCATIONS WHERE STATE = 'STAGED'").collect()
                            st.success("Cleared")
                            st.rerun()
                        else:
                            records, errors = process_relocation_df(edited_df, selected_report_date, user_id)
                            if errors:
                                for e in errors:
                                    st.error(e)
                            else:
                                success, err = save_staged_relocations(records)
                                if success:
                                    st.success(f"Saved {len(records)}")
                                    st.rerun()
                                else:
                                    st.error(err)
                
                # Postpone/Cancel actions for staged items
                if staged:
                    st.divider()
                    st.subheader("⚡ Quick Actions")
                    
                    for rel in staged:
                        col1, col2, col3, col4 = st.columns([4, 1, 1, 1])
                        
                        with col1:
                            is_complete, missing, warnings = check_relocation_complete(rel)
                            
                            if is_complete:
                                status_icon = '⚠️' if warnings else '✅'
                            else:
                                status_icon = '❌'
                            
                            label = f"{status_icon} Stop {rel['stop_code']} - {rel['stop_name']}"
                            if warnings:
                                detail = "; ".join(warnings)
                                st.text(f"{label}  |  Warnings: {detail}")
                            else:
                                st.text(label)
                        
                        with col2:
                            if st.button("⏸️ Postpone", key=f"postpone_rel_{rel['id']}", help="Postpone indefinitely"):
                                success, err = update_relocation_state(rel['id'], 'POSTPONED', user_id, "Postponed indefinitely")
                                if success:
                                    st.rerun()
                                else:
                                    st.error(err)
                        
                        with col3:
                            if st.button("❌ Cancel", key=f"cancel_rel_{rel['id']}", help="Cancel this change"):
                                success, err = update_relocation_state(rel['id'], 'CANCELLED', user_id, "Cancelled")
                                if success:
                                    st.rerun()
                                else:
                                    st.error(err)
                if staged:
                    st.divider()
                    st.subheader("🗺️ Map View")
                    
                    # Build map items
                    map_items = build_map_items_from_relocations(staged)
                    
                    if map_items:
                        # Count missing
                        missing_count = sum(1 for item in map_items if not item['has_coords'])
                        complete_count = len(map_items) - missing_count
                        
                        col1, col2, col3 = st.columns([1, 1, 2])
                        col1.metric("Missing Coords", missing_count)
                        col2.metric("Complete", complete_count)
                        
                        with col3:
                            # Generate HTML
                            html_content = generate_map_html(
                                map_items, 
                                title="Bus Stop Relocations - Coordinate Picker"
                            )
                            
                            st.download_button(
                                label="📥 Download Map (HTML)",
                                data=html_content,
                                file_name="relocation_map.html",
                                mime="text/html",
                                help="Download and open in browser to pick coordinates"
                            )
                        
                        st.caption("💡 Download the map, open in your browser, click to pick coordinates, then paste back here.")
                
                # Commit preview for this report (same content as Commit Changes → Relocations tab)
                st.divider()
                st.subheader("📋 Commit preview for this report")
                _prev = get_previous_report_date_from_db(selected_report_date)
                if _prev is not None:
                    if isinstance(_prev, str):
                        _prev = pd.to_datetime(_prev).date()
                    elif not isinstance(_prev, date):
                        _prev = pd.to_datetime(_prev).date()
                else:
                    _prev = date(1900, 1, 1)
                _eligible_rel, _pending_rel = get_staged_relocations_for_report(selected_report_date, _prev)
                _warning_days = int(st.session_state.get("relocation_end_warning_days", RELOCATION_END_WARNING_DEFAULT_DAYS))
                _render_commit_relocations(_eligible_rel, _pending_rel, _prev, selected_report_date, _warning_days)
            
            elif edit_mode == "Link Remeasurement":
                st.title("🔗 Link Remeasurement")
                
                # Load all selected states
                all_remeasurements = load_staged_remeasurements(states=states_to_show)
                
                # Separate by state and sort each group by effective date then link
                staged = sorted(
                    [r for r in all_remeasurements if r['state'] == 'STAGED'],
                    key=_remeasurement_sort_key
                )
                committed = sorted(
                    [r for r in all_remeasurements if r['state'] == 'COMMITTED'],
                    key=_remeasurement_sort_key
                )
                postponed = sorted(
                    [r for r in all_remeasurements if r['state'] == 'POSTPONED'],
                    key=_remeasurement_sort_key
                )
                cancelled = sorted(
                    [r for r in all_remeasurements if r['state'] == 'CANCELLED'],
                    key=_remeasurement_sort_key
                )
                
                # Show non-staged records (read-only)
                if committed or postponed or cancelled:
                    st.subheader("📜 Change History")
                    
                    tabs = []
                    tab_names = []
                    
                    if committed:
                        tab_names.append(f"✅ Committed ({len(committed)})")
                    if postponed:
                        tab_names.append(f"⏸️ Postponed ({len(postponed)})")
                    if cancelled:
                        tab_names.append(f"❌ Cancelled ({len(cancelled)})")
                    
                    if tab_names:
                        tabs = st.tabs(tab_names)
                        tab_idx = 0
                        
                        if committed:
                            with tabs[tab_idx]:
                                display_remeasurement_history(committed, 'COMMITTED')
                            tab_idx += 1
                        
                        if postponed:
                            with tabs[tab_idx]:
                                display_remeasurement_history(postponed, 'POSTPONED')
                                # Allow reactivating postponed items
                                st.divider()
                                st.caption("**Reactivate postponed items:**")
                                for r in postponed:
                                    col1, col2 = st.columns([3, 1])
                                    with col1:
                                        st.text(f"Link {r['start_code']} → {r['end_code']}")
                                    with col2:
                                        if st.button("📝 Reactivate", key=f"reactivate_rem_{r['id']}"):
                                            success, err = update_remeasurement_state(r['id'], 'STAGED', user_id, "Reactivated from postponed")
                                            if success:
                                                st.success("Reactivated!")
                                                st.rerun()
                                            else:
                                                st.error(err)
                            tab_idx += 1
                        
                        if cancelled:
                            with tabs[tab_idx]:
                                display_remeasurement_history(cancelled, 'CANCELLED')
                    
                    st.divider()
                
                # Staged items (editable)
                st.subheader(f"📝 Staged Remeasurements ({len(staged)})")
                st.markdown("**Add/edit remeasurements.**")
                st.caption(
                    "⚠️ Remeasurements with unusually large changes (more than 20% or more than 200 m) "
                    "will carry warnings into the Commit screen. Use the history and link details to "
                    "confirm the measurements before committing. "
                    "💡 Go to **Commit Changes** mode to commit staged changes."
                )
                
                edited_df = st.data_editor(
                    staged_remeasurements_to_df(staged),
                    num_rows="dynamic",
                    width='stretch',
                    key="remeasure_editor",
                    column_config=get_remeasurement_editor_config()
                )
                
                col1, col2, col3 = st.columns([1, 1, 2])
                
                with col1:
                    if st.button("🗑️ Clear All", type="secondary", key="clear_r"):
                        session.sql(f"DELETE FROM {SCHEMA_PATH}.STAGED_REMEASUREMENTS WHERE STATE = 'STAGED'").collect()
                        st.rerun()
                
                with col2:
                    if st.button("↩️ Revert", key="revert_r"):
                        st.rerun()
                
                with col3:
                    if st.button("💾 Save", type="primary", key="save_r"):
                        if edited_df.empty or edited_df['Link'].isna().all():
                            session.sql(f"DELETE FROM {SCHEMA_PATH}.STAGED_REMEASUREMENTS WHERE STATE = 'STAGED'").collect()
                            st.success("Cleared")
                            st.rerun()
                        else:
                            records, errors = process_remeasurement_df(edited_df, selected_report_date, user_id)
                            if errors:
                                for e in errors:
                                    st.error(e)
                            else:
                                success, err = save_staged_remeasurements(records)
                                if success:
                                    st.success(f"Saved {len(records)}")
                                    st.rerun()
                                else:
                                    st.error(err)
                
                # Postpone/Cancel actions for staged items
                if staged:
                    st.divider()
                    st.subheader("⚡ Quick Actions")
                    
                    for r in staged:
                        col1, col2, col3 = st.columns([3, 1, 1])
                        
                        with col1:
                            # Show basic warning flag inline if present
                            status = "⚠️" if r.get("warnings") else "✅"
                            warn_text = ""
                            if r.get("warnings"):
                                warn_text = " | " + "; ".join(r["warnings"])
                            st.text(f"{status} Link {r['start_code']} → {r['end_code']}{warn_text}")
                        
                        with col2:
                            if st.button("⏸️ Postpone", key=f"postpone_rem_{r['id']}", help="Postpone indefinitely"):
                                success, err = update_remeasurement_state(r['id'], 'POSTPONED', user_id, "Postponed indefinitely")
                                if success:
                                    st.rerun()
                                else:
                                    st.error(err)
                        
                        with col3:
                            if st.button("❌ Cancel", key=f"cancel_rem_{r['id']}", help="Cancel this change"):
                                success, err = update_remeasurement_state(r['id'], 'CANCELLED', user_id, "Cancelled")
                                if success:
                                    st.rerun()
                                else:
                                    st.error(err)
                
                # Commit preview for this report (same content as Commit Changes → Remeasurements tab)
                st.divider()
                st.subheader("📋 Commit preview for this report")
                _prev = get_previous_report_date_from_db(selected_report_date)
                if _prev is not None:
                    if isinstance(_prev, str):
                        _prev = pd.to_datetime(_prev).date()
                    elif not isinstance(_prev, date):
                        _prev = pd.to_datetime(_prev).date()
                else:
                    _prev = date(1900, 1, 1)
                _eligible_rem, _pending_rem = get_staged_remeasurements_for_report(selected_report_date, _prev)
                _render_commit_remeasurements(_eligible_rem, _pending_rem, _prev, selected_report_date)
            
            elif edit_mode == "Service Variation":
                st.title("🚌 Service Variation")
                st.caption("Add new bus stops and new links.")
                
                batch = get_sv_batch_draft()
                route_data = (batch.get('route_data') or {}).copy() if batch else {}
                new_stops = route_data.get('new_stops', [])
                new_links = route_data.get('new_links', [])
                
                st.subheader("🆕 New Bus Stops")
                st.caption("Add rows for new stops. Stop Code, Name, Road, coordinates, and Effective Date (required).")
                edited_stops_df = st.data_editor(
                    service_variation_new_stops_to_df(new_stops),
                    num_rows="dynamic",
                    width='stretch',
                    key="sv_new_stops_editor",
                    column_config=get_sv_new_stops_editor_config()
                )
                
                st.subheader("🔗 New Links")
                st.caption("Link (e.g. 64601-64611), Distance (km), Description, and Effective Date. Same format as Link Remeasurement.")
                edited_links_df = st.data_editor(
                    service_variation_new_links_to_df(new_links),
                    num_rows="dynamic",
                    width='stretch',
                    key="sv_new_links_editor",
                    column_config=get_sv_new_links_editor_config()
                )
                
                col1, col2, col3, col4 = st.columns([1, 1, 1, 2])
                with col1:
                    if st.button("🗑️ Clear New Stops", type="secondary", key="sv_clear_stops"):
                        new_route = {'new_stops': [], 'new_links': new_links}
                        all_dates = []
                        for L in new_links:
                            if L.get('effective_date'):
                                d = L['effective_date']
                                all_dates.append(d if hasattr(d, 'year') else pd.to_datetime(d).date())
                        eff = min(all_dates) if all_dates else None
                        report_date_calc = calculate_report_date(eff) if eff else None
                        if batch:
                            success, err = update_staged_service_variation({
                                'id': batch['id'], 'effective_date': eff, 'report_date': report_date_calc, 'route_data': new_route
                            })
                        else:
                            success, err = save_staged_service_variation({
                                'id': str(uuid.uuid4()), 'service_num': SV_BATCH_SERVICE_NUM, 'direction': 0,
                                'effective_date': eff, 'report_date': report_date_calc, 'route_data': new_route,
                                'staged_by': user_id, 'staged_at': pd.Timestamp.now().isoformat()
                            })
                        if success:
                            st.success("New stops cleared")
                            st.rerun()
                        else:
                            st.error(err or "Failed to clear")
                with col2:
                    if st.button("🗑️ Clear New Links", type="secondary", key="sv_clear_links"):
                        new_route = {'new_stops': new_stops, 'new_links': []}
                        all_dates = []
                        for s in new_stops:
                            if s.get('effective_date'):
                                d = s['effective_date']
                                all_dates.append(d if hasattr(d, 'year') else pd.to_datetime(d).date())
                        eff = min(all_dates) if all_dates else None
                        report_date_calc = calculate_report_date(eff) if eff else None
                        if batch:
                            success, err = update_staged_service_variation({
                                'id': batch['id'], 'effective_date': eff, 'report_date': report_date_calc, 'route_data': new_route
                            })
                        else:
                            success, err = save_staged_service_variation({
                                'id': str(uuid.uuid4()), 'service_num': SV_BATCH_SERVICE_NUM, 'direction': 0,
                                'effective_date': eff, 'report_date': report_date_calc, 'route_data': new_route,
                                'staged_by': user_id, 'staged_at': pd.Timestamp.now().isoformat()
                            })
                        if success:
                            st.success("New links cleared")
                            st.rerun()
                        else:
                            st.error(err or "Failed to clear")
                with col3:
                    if st.button("↩️ Revert", key="sv_batch_revert"):
                        st.rerun()
                with col4:
                    if st.button("💾 Save", type="primary", key="sv_batch_save"):
                        new_stops_list, stop_errors = process_sv_new_stops_df(edited_stops_df)
                        new_links_list, link_errors = process_sv_new_links_df(edited_links_df, selected_report_date)
                        if stop_errors or link_errors:
                            for e in stop_errors + link_errors:
                                st.error(e)
                        else:
                            route_data = {'new_stops': new_stops_list, 'new_links': new_links_list}
                            # Derive batch effective_date from min of all stop/link dates (for eligibility and display)
                            all_dates = []
                            for s in new_stops_list:
                                if s.get('effective_date'):
                                    d = s['effective_date']
                                    all_dates.append(d if hasattr(d, 'year') else pd.to_datetime(d).date())
                            for L in new_links_list:
                                if L.get('effective_date'):
                                    d = L['effective_date']
                                    all_dates.append(d if hasattr(d, 'year') else pd.to_datetime(d).date())
                            effective_date = min(all_dates) if all_dates else None
                            report_date_calc = calculate_report_date(effective_date) if effective_date else None
                            if batch:
                                updated = {
                                    'id': batch['id'],
                                    'effective_date': effective_date,
                                    'report_date': report_date_calc,
                                    'route_data': route_data
                                }
                                success, err = update_staged_service_variation(updated)
                            else:
                                new_var = {
                                    'id': str(uuid.uuid4()),
                                    'service_num': SV_BATCH_SERVICE_NUM,
                                    'direction': 0,
                                    'effective_date': effective_date,
                                    'report_date': report_date_calc,
                                    'route_data': route_data,
                                    'staged_by': user_id,
                                    'staged_at': pd.Timestamp.now().isoformat()
                                }
                                success, err = save_staged_service_variation(new_var)
                            if success:
                                st.success("Saved")
                                st.rerun()
                            else:
                                st.error(err or "Save failed")
                
                # History: Committed, Postponed, Cancelled
                all_variations = load_staged_service_variations(states=states_to_show)
                committed_variations = [v for v in all_variations if v['state'] == 'COMMITTED']
                postponed_variations = [v for v in all_variations if v['state'] == 'POSTPONED']
                cancelled_variations = [v for v in all_variations if v['state'] == 'CANCELLED']
                if committed_variations or postponed_variations or cancelled_variations:
                    st.divider()
                    st.subheader("📜 History")
                    tab_names = []
                    if committed_variations:
                        tab_names.append(f"✅ Committed ({len(committed_variations)})")
                    if postponed_variations:
                        tab_names.append(f"⏸️ Postponed ({len(postponed_variations)})")
                    if cancelled_variations:
                        tab_names.append(f"❌ Cancelled ({len(cancelled_variations)})")
                    if tab_names:
                        history_tabs = st.tabs(tab_names)
                        tab_idx = 0
                        if committed_variations:
                            with history_tabs[tab_idx]:
                                for var in committed_variations:
                                    rd = var.get('route_data', {})
                                    n_stops = len(rd.get('new_stops', []))
                                    n_links = len(rd.get('new_links', []))
                                    if var.get('service_num') == SV_BATCH_SERVICE_NUM:
                                        st.markdown(f"**Service Variation** (Effective: {var.get('effective_date')}) — {n_stops} new stops, {n_links} new links")
                                    else:
                                        st.markdown(f"**Service {var.get('service_num')} Dir {var.get('direction')}** (Effective: {var.get('effective_date')}) — {n_stops} new stops, {n_links} new links")
                            tab_idx += 1
                        if postponed_variations:
                            with history_tabs[tab_idx]:
                                for var in postponed_variations:
                                    col1, col2 = st.columns([3, 1])
                                    with col1:
                                        if var.get('service_num') == SV_BATCH_SERVICE_NUM:
                                            st.markdown(f"**Service Variation** - {var.get('effective_date')}")
                                        else:
                                            st.markdown(f"**Service {var['service_num']} Dir {var['direction']}** - {var.get('effective_date')}")
                                    with col2:
                                        if st.button("📝 Reactivate", key=f"reactivate_sv_{var['id']}"):
                                            success, err = update_service_variation_state(var['id'], 'STAGED', user_id, "Reactivated")
                                            if success:
                                                st.rerun()
                                            else:
                                                st.error(err)
                            tab_idx += 1
                        if cancelled_variations:
                            with history_tabs[tab_idx]:
                                for var in cancelled_variations:
                                    if var.get('service_num') == SV_BATCH_SERVICE_NUM:
                                        st.markdown(f"**Service Variation** - {var.get('state_notes') or 'Cancelled'}")
                                    else:
                                        st.markdown(f"**Service {var['service_num']} Dir {var['direction']}** - {var.get('state_notes') or 'Cancelled'}")
                
                st.divider()
                st.subheader("📋 Commit preview for this report")
                _next = get_next_report_date(selected_report_date + timedelta(days=1))
                _eligible_sv, _pending_sv = get_staged_service_variations_for_report(selected_report_date, _next)
                _render_commit_service_variations(_eligible_sv, _pending_sv, selected_report_date, _next)
        
            elif edit_mode == "Stop Location Update":
                st.title("📍 Stop Location Update")
                st.caption("Update stop coordinates without affecting link distances.")
                
                # Load updates
                all_updates = load_staged_stop_location_updates(states=states_to_show)
                staged_updates = [u for u in all_updates if u['state'] == 'STAGED']
                committed_updates = [u for u in all_updates if u['state'] == 'COMMITTED']
                postponed_updates = [u for u in all_updates if u['state'] == 'POSTPONED']
                cancelled_updates = [u for u in all_updates if u['state'] == 'CANCELLED']
                
                # Tabs: Staged (data editor) and History
                tab_staged, tab_history = st.tabs([
                    f"📝 Staged ({len(staged_updates)})",
                    "📜 History"
                ])
                
                # -----------------------------------------------------------------
                # STAGED TAB (data editor)
                # -----------------------------------------------------------------
                with tab_staged:
                    st.subheader(f"📝 Staged Location Updates ({len(staged_updates)})")
                    st.markdown("**Add/edit location updates.** Enter Stop Code and new coordinates.")
                    st.caption(
                        "💡 Go to **Commit Changes** mode to commit staged changes. Use Quick Actions below to Postpone or Cancel individual items."
                    )
                    
                    edited_df = st.data_editor(
                        staged_stop_location_updates_to_df(staged_updates),
                        num_rows="dynamic",
                        width='stretch',
                        key="stop_location_update_editor",
                        column_config=get_stop_location_update_editor_config()
                    )
                    
                    col1, col2, col3 = st.columns([1, 1, 2])
                    with col1:
                        if st.button("🗑️ Clear All", type="secondary", key="clear_loc"):
                            for u in staged_updates:
                                delete_staged_stop_location_update(u['id'])
                            st.rerun()
                    with col2:
                        if st.button("↩️ Revert", key="revert_loc"):
                            st.rerun()
                    with col3:
                        if st.button("💾 Save", type="primary", key="save_loc"):
                            if edited_df.empty or (edited_df['Stop Code'].isna().all() if 'Stop Code' in edited_df.columns else True):
                                for u in staged_updates:
                                    delete_staged_stop_location_update(u['id'])
                                st.success("Cleared")
                                st.rerun()
                            else:
                                records, errors = process_stop_location_update_df(edited_df, selected_report_date, user_id)
                                if errors:
                                    for e in errors:
                                        st.error(e)
                                else:
                                    for u in staged_updates:
                                        delete_staged_stop_location_update(u['id'])
                                    for rec in records:
                                        success, err = save_staged_stop_location_update(rec)
                                        if not success:
                                            st.error(err)
                                            break
                                    else:
                                        st.success(f"Saved {len(records)}")
                                        st.rerun()
                    
                    # Quick Actions: Postpone / Cancel per staged item
                    if staged_updates:
                        st.divider()
                        st.subheader("⚡ Quick Actions")
                        for u in staged_updates:
                            is_complete, _ = check_stop_location_update_complete(u)
                            status = "✅" if is_complete else "⚠️"
                            col1, col2, col3 = st.columns([3, 1, 1])
                            with col1:
                                st.text(f"{status} Stop {u['stop_code']} - {u['current_stop_name']}")
                            with col2:
                                if st.button("⏸️ Postpone", key=f"postpone_loc_{u['id']}", help="Postpone indefinitely"):
                                    success, err = update_stop_location_state(u['id'], 'POSTPONED', user_id, "Postponed indefinitely")
                                    if success:
                                        st.rerun()
                                    else:
                                        st.error(err)
                            with col3:
                                if st.button("❌ Cancel", key=f"cancel_loc_{u['id']}", help="Cancel this change"):
                                    success, err = update_stop_location_state(u['id'], 'CANCELLED', user_id, "Cancelled")
                                    if success:
                                        st.rerun()
                                    else:
                                        st.error(err)
                
                # -----------------------------------------------------------------
                # HISTORY TAB
                # -----------------------------------------------------------------
                with tab_history:
                    st.subheader("Location Update History")
                    
                    if not (committed_updates or postponed_updates or cancelled_updates):
                        st.info("No history found. Enable filters in sidebar to view.")
                    else:
                        tab_names = []
                        if committed_updates:
                            tab_names.append(f"✅ Committed ({len(committed_updates)})")
                        if postponed_updates:
                            tab_names.append(f"⏸️ Postponed ({len(postponed_updates)})")
                        if cancelled_updates:
                            tab_names.append(f"❌ Cancelled ({len(cancelled_updates)})")
                        
                        if tab_names:
                            history_tabs = st.tabs(tab_names)
                            tab_idx = 0
                            
                            if committed_updates:
                                with history_tabs[tab_idx]:
                                    for u in committed_updates:
                                        st.markdown(f"**Stop {u['stop_code']}** - {u['current_stop_name']} | Committed: {u['committed_report_date']}")
                                tab_idx += 1
                            
                            if postponed_updates:
                                with history_tabs[tab_idx]:
                                    for u in postponed_updates:
                                        col1, col2 = st.columns([3, 1])
                                        with col1:
                                            st.markdown(f"**Stop {u['stop_code']}** - {u['current_stop_name']}")
                                        with col2:
                                            if st.button("📝 Reactivate", key=f"reactivate_loc_{u['id']}"):
                                                success, err = update_stop_location_state(u['id'], 'STAGED', user_id, "Reactivated")
                                                if success:
                                                    st.rerun()
                                tab_idx += 1
                            
                            if cancelled_updates:
                                with history_tabs[tab_idx]:
                                    for u in cancelled_updates:
                                        st.markdown(f"**Stop {u['stop_code']}** - {u['current_stop_name']} | {u['state_notes'] or 'Cancelled'}")
                
                # Commit preview for this report (same content as Commit Changes → Location Updates tab)
                st.divider()
                st.subheader("📋 Commit preview for this report")
                _next = get_next_report_date(selected_report_date + timedelta(days=1))
                _eligible_loc, _pending_loc = get_staged_stop_location_updates_for_report(selected_report_date, _next)
                _render_commit_location_updates(_eligible_loc, _pending_loc, selected_report_date, _next)
            
            elif edit_mode == "Tools":
                st.title("🛠️ Network Tools")
                
                tab_converter, tab_distance, tab_link_distance, tab_lookup = st.tabs([
                    "🧮 Coordinate Converter",
                    "📏 Distance Calculator",
                    "🔗 Link Distance Calculator",
                    "🔍 Quick Lookup"
                ])
                
                # -----------------------------------------------------------------
                # COORDINATE CONVERTER TAB
                # -----------------------------------------------------------------
                with tab_converter:
                    st.subheader("SVY21 ↔ WGS84 Coordinate Converter")
                    
                    st.markdown("""
                    Convert between Singapore's SVY21 projection and WGS84 (GPS) coordinates.
                    
                    | System | Format | Example |
                    |--------|--------|---------|
                    | **SVY21** | Easting (X), Northing (Y) | 28001.642, 38744.572 |
                    | **WGS84** | Latitude, Longitude | 1.366666, 103.833333 |
                    """)
                    
                    st.divider()
                    
                    conv_method = st.radio(
                        "Conversion Method",
                        ["Manual Entry", "Parse String", "Bulk Convert"],
                        horizontal=True,
                        key="editor_tools_conv_method"
                    )
                    
                    if conv_method == "Manual Entry":
                        st.markdown("#### Enter SVY21 Coordinates")
                        
                        col1, col2 = st.columns(2)
                        with col1:
                            manual_easting = st.number_input(
                                "Easting (X)",
                                value=28001.642,
                                format="%.3f",
                                help="X coordinate in meters",
                                key="editor_tools_manual_easting"
                            )
                        with col2:
                            manual_northing = st.number_input(
                                "Northing (Y)",
                                value=38744.572,
                                format="%.3f",
                                help="Y coordinate in meters",
                                key="editor_tools_manual_northing"
                            )
                        
                        if st.button("🔄 Convert to WGS84", type="primary", key="editor_tools_manual_convert"):
                            if manual_easting > 0 and manual_northing > 0:
                                try:
                                    lat, lon = svy21_to_wgs84(manual_northing, manual_easting)
                                    
                                    if is_valid_wgs84_singapore(lat, lon):
                                        st.success("✅ Conversion Successful")
                                        
                                        col1, col2 = st.columns(2)
                                        with col1:
                                            st.metric("Latitude", f"{lat:.6f}")
                                        with col2:
                                            st.metric("Longitude", f"{lon:.6f}")
                                        
                                        st.divider()
                                        st.markdown("**Copy-ready formats:**")
                                        
                                        st.code(f"{lat:.6f}, {lon:.6f}", language=None)
                                        st.code(f"Lat: {lat:.6f}\nLon: {lon:.6f}", language=None)
                                    else:
                                        st.error("⚠️ Result is outside Singapore bounds. Check your input.")
                                except Exception as e:
                                    st.error(f"Conversion error: {e}")
                            else:
                                st.warning("Please enter valid positive coordinates.")
                    
                    elif conv_method == "Parse String":
                        st.markdown("#### Parse Coordinate String")
                        
                        st.markdown("""
                        Paste any coordinate format and the system will auto-detect and convert:
                        - `28001.642, 38744.572` (SVY21)
                        - `1.366666, 103.833333` (WGS84)
                        - `N 38744.572 E 28001.642` (Labeled SVY21)
                        - `Lat: 1.366666 Long: 103.833333` (Labeled WGS84)
                        """)
                        
                        parse_input = st.text_area(
                            "Paste coordinates here",
                            height=100,
                            placeholder="e.g., N 38744.572 E 28001.642",
                            key="editor_tools_parse_input"
                        )
                        
                        if st.button("🔍 Parse & Convert", type="primary", key="editor_tools_parse_convert"):
                            if parse_input:
                                # Clean input
                                parse_input = clean_input_string(parse_input)
                                
                                lat, lon = parse_coordinate_string(parse_input)
                                
                                if lat is not None and lon is not None:
                                    if is_valid_wgs84_singapore(lat, lon):
                                        st.success("✅ Parsed Successfully")
                                        
                                        col1, col2 = st.columns(2)
                                        with col1:
                                            st.metric("Latitude", f"{lat:.6f}")
                                        with col2:
                                            st.metric("Longitude", f"{lon:.6f}")
                                        
                                        st.code(f"{lat:.6f}, {lon:.6f}", language=None)
                                    else:
                                        st.error("⚠️ Parsed coordinates are outside Singapore bounds.")
                                else:
                                    st.error("❌ Could not parse the input. Please check the format.")
                            else:
                                st.warning("Please enter coordinates to parse.")
                    
                    elif conv_method == "Bulk Convert":
                        st.markdown("#### Bulk Convert SVY21 to WGS84")
                        
                        st.markdown("Paste multiple coordinates (one per row) or use the data editor.")
                        
                        bulk_df = st.data_editor(
                            pd.DataFrame({
                                'Easting (X)': pd.Series(dtype='float64'),
                                'Northing (Y)': pd.Series(dtype='float64'),
                                'Latitude': pd.Series(dtype='float64'),
                                'Longitude': pd.Series(dtype='float64')
                            }),
                            num_rows="dynamic",
                            width='stretch',
                            key="editor_tools_bulk_editor",
                            column_config={
                                "Easting (X)": st.column_config.NumberColumn(format="%.3f"),
                                "Northing (Y)": st.column_config.NumberColumn(format="%.3f"),
                                "Latitude": st.column_config.NumberColumn(format="%.6f", disabled=True),
                                "Longitude": st.column_config.NumberColumn(format="%.6f", disabled=True)
                            }
                        )
                        
                        if st.button("🔄 Convert All", type="primary", key="editor_tools_bulk_convert"):
                            if not bulk_df.empty:
                                results = []
                                errors = 0
                                
                                for idx, row in bulk_df.iterrows():
                                    easting = row['Easting (X)']
                                    northing = row['Northing (Y)']
                                    
                                    if pd.notna(easting) and pd.notna(northing) and easting > 0 and northing > 0:
                                        try:
                                            lat, lon = svy21_to_wgs84(northing, easting)
                                            if is_valid_wgs84_singapore(lat, lon):
                                                results.append({
                                                    'Easting (X)': easting,
                                                    'Northing (Y)': northing,
                                                    'Latitude': lat,
                                                    'Longitude': lon
                                                })
                                            else:
                                                errors += 1
                                        except:
                                            errors += 1
                                
                                if results:
                                    result_df = pd.DataFrame(results)
                                    st.success(f"✅ Converted {len(results)} coordinate(s)")
                                    
                                    if errors > 0:
                                        st.warning(f"⚠️ {errors} row(s) failed or were outside bounds")
                                    
                                    st.dataframe(
                                        result_df,
                                        width='stretch',
                                        hide_index=True,
                                        column_config={
                                            "Easting (X)": st.column_config.NumberColumn(format="%.3f"),
                                            "Northing (Y)": st.column_config.NumberColumn(format="%.3f"),
                                            "Latitude": st.column_config.NumberColumn(format="%.6f"),
                                            "Longitude": st.column_config.NumberColumn(format="%.6f")
                                        }
                                    )
                                    
                                    # Download option
                                    csv = result_df.to_csv(index=False)
                                    st.download_button(
                                        label="📥 Download Results (CSV)",
                                        data=csv,
                                        file_name="converted_coordinates.csv",
                                        mime="text/csv"
                                    )
                                else:
                                    st.error("No valid coordinates to convert.")
                            else:
                                st.warning("Please enter coordinates in the table.")
                
                # -----------------------------------------------------------------
                # DISTANCE CALCULATOR TAB
                # -----------------------------------------------------------------
                with tab_distance:
                    st.subheader("📏 Distance Calculator")
                    
                    st.markdown("Calculate straight-line distance between two points.")
                    st.caption("Enter coordinates as numbers or as strings (e.g., '1.3521, 103.8198' or '28001.642, 38744.572' for SVY21)")
                    
                    col1, col2 = st.columns(2)
                    
                    with col1:
                        st.markdown("**Point A**")
                        point_a_input = st.text_input("Coordinates (string or number)", placeholder="e.g., 1.3521, 103.8198", key="editor_dist_point_a")
                        
                        # Try to parse string input first
                        parsed_lat1, parsed_lon1 = None, None
                        if point_a_input:
                            parsed_lat1, parsed_lon1 = parse_coordinate_string(point_a_input)
                            if parsed_lat1 is not None and parsed_lon1 is not None:
                                st.success(f"✅ Parsed: {parsed_lat1:.6f}, {parsed_lon1:.6f}")
                            else:
                                st.warning("⚠️ Could not parse coordinates. Using number inputs below.")
                        
                        # Always show number inputs as fallback or for direct entry
                        default_lat1 = parsed_lat1 if parsed_lat1 is not None else 1.3521
                        default_lon1 = parsed_lon1 if parsed_lon1 is not None else 103.8198
                        dist_lat1 = st.number_input("Latitude", value=default_lat1, format="%.6f", key="editor_dist_lat1")
                        dist_lon1 = st.number_input("Longitude", value=default_lon1, format="%.6f", key="editor_dist_lon1")
                    
                    with col2:
                        st.markdown("**Point B**")
                        point_b_input = st.text_input("Coordinates (string or number)", placeholder="e.g., 1.3621, 103.8298", key="editor_dist_point_b")
                        
                        # Try to parse string input first
                        parsed_lat2, parsed_lon2 = None, None
                        if point_b_input:
                            parsed_lat2, parsed_lon2 = parse_coordinate_string(point_b_input)
                            if parsed_lat2 is not None and parsed_lon2 is not None:
                                st.success(f"✅ Parsed: {parsed_lat2:.6f}, {parsed_lon2:.6f}")
                            else:
                                st.warning("⚠️ Could not parse coordinates. Using number inputs below.")
                        
                        # Always show number inputs as fallback or for direct entry
                        default_lat2 = parsed_lat2 if parsed_lat2 is not None else 1.3621
                        default_lon2 = parsed_lon2 if parsed_lon2 is not None else 103.8298
                        dist_lat2 = st.number_input("Latitude", value=default_lat2, format="%.6f", key="editor_dist_lat2")
                        dist_lon2 = st.number_input("Longitude", value=default_lon2, format="%.6f", key="editor_dist_lon2")
                    
                    if st.button("📏 Calculate Distance", type="primary", key="editor_calc_distance"):
                        # Haversine formula
                        R = 6371000  # Earth's radius in meters
                        
                        lat1_rad = math.radians(dist_lat1)
                        lat2_rad = math.radians(dist_lat2)
                        delta_lat = math.radians(dist_lat2 - dist_lat1)
                        delta_lon = math.radians(dist_lon2 - dist_lon1)
                        
                        a = math.sin(delta_lat / 2) ** 2 + math.cos(lat1_rad) * math.cos(lat2_rad) * math.sin(delta_lon / 2) ** 2
                        c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
                        distance_m = R * c
                        
                        st.success("✅ Distance Calculated")
                        
                        col1, col2, col3 = st.columns(3)
                        col1.metric("Meters", f"{distance_m:.2f} m")
                        col2.metric("Kilometers", f"{distance_m / 1000:.3f} km")
                        col3.metric("Approx. Walk Time", f"{distance_m / 80:.0f} mins")  # ~80m/min walking
                
                # -----------------------------------------------------------------
                # LINK DISTANCE CALCULATOR TAB (NEW)
                # -----------------------------------------------------------------
                with tab_link_distance:
                    st.subheader("🔗 Link Distance Calculator")
                    
                    st.markdown("""
                    Calculate the average distance of links from 2-3 measurements per link.
                    Enter multiple links in the table below. For each link, provide 2-3 distance measurements.
                    The tool will calculate averages and flag deviations, then allow quick addition to remeasurements or service variations.
                    """)
                    
                    st.divider()
                    
                    # Initialize empty dataframe if not in session state
                    if 'link_dist_calc_df' not in st.session_state:
                        st.session_state.link_dist_calc_df = pd.DataFrame({
                            'From Bus Stop Code': pd.Series(dtype='int64'),
                            'From Bus Stop Description': pd.Series(dtype='str'),
                            'To Bus Stop Code': pd.Series(dtype='int64'),
                            'To Bus Stop Description': pd.Series(dtype='str'),
                            'Distance 1 (km)': pd.Series(dtype='float64'),
                            'Distance 2 (km)': pd.Series(dtype='float64'),
                            'Distance 3 (km)': pd.Series(dtype='float64')
                        })
                    
                    # Data editor
                    edited_df = st.data_editor(
                        st.session_state.link_dist_calc_df,
                        num_rows="dynamic",
                        width='stretch',
                        key="link_dist_editor",
                        column_config={
                            "From Bus Stop Code": st.column_config.NumberColumn(format="%d", required=True),
                            "From Bus Stop Description": st.column_config.TextColumn(required=True),
                            "To Bus Stop Code": st.column_config.NumberColumn(format="%d", required=True),
                            "To Bus Stop Description": st.column_config.TextColumn(required=True),
                            "Distance 1 (km)": st.column_config.NumberColumn(format="%.4f", min_value=0.0, required=True),
                            "Distance 2 (km)": st.column_config.NumberColumn(format="%.4f", min_value=0.0, required=True),
                            "Distance 3 (km)": st.column_config.NumberColumn(format="%.4f", min_value=0.0, required=False)
                        }
                    )
                    
                    col1, col2 = st.columns([1, 5])
                    with col1:
                        if st.button("📊 Calculate", type="primary", key="link_dist_calc_btn"):
                            # Process calculations
                            results = []
                            errors = []
                            
                            for idx, row in edited_df.iterrows():
                                # Validate required fields
                                if pd.isna(row['From Bus Stop Code']) or pd.isna(row['To Bus Stop Code']):
                                    errors.append(f"Row {idx+1}: Missing stop codes")
                                    continue
                                
                                if pd.isna(row['Distance 1 (km)']) or pd.isna(row['Distance 2 (km)']):
                                    errors.append(f"Row {idx+1}: Need at least 2 distance measurements")
                                    continue
                                
                                # Collect measurements (filter out NaN/zero)
                                measurements = []
                                if pd.notna(row['Distance 1 (km)']) and row['Distance 1 (km)'] > 0:
                                    measurements.append(row['Distance 1 (km)'])
                                if pd.notna(row['Distance 2 (km)']) and row['Distance 2 (km)'] > 0:
                                    measurements.append(row['Distance 2 (km)'])
                                if pd.notna(row['Distance 3 (km)']) and row['Distance 3 (km)'] > 0:
                                    measurements.append(row['Distance 3 (km)'])
                                
                                if len(measurements) < 2:
                                    errors.append(f"Row {idx+1}: Need at least 2 valid measurements")
                                    continue
                                
                                # Calculate average
                                avg_distance = sum(measurements) / len(measurements)
                                
                                # Calculate deviations
                                deviations = [abs(m - avg_distance) for m in measurements]
                                max_deviation = max(deviations)
                                min_deviation = min(deviations)
                                
                                # Calculate standard deviation
                                if len(measurements) > 2:
                                    variance = sum((m - avg_distance) ** 2 for m in measurements) / len(measurements)
                                    std_dev = math.sqrt(variance)
                                else:
                                    std_dev = max_deviation / 2  # Approximate for 2 measurements
                                
                                # Calculate percentage deviation
                                percent_deviations = [(abs(m - avg_distance) / avg_distance * 100) if avg_distance > 0 else 0 for m in measurements]
                                max_percent_dev = max(percent_deviations)
                                
                                # Determine if deviation is too big
                                threshold_percent = 5.0
                                threshold_absolute = 0.05  # 50 meters
                                is_deviation_too_big = max_percent_dev > threshold_percent or max_deviation > threshold_absolute
                                
                                results.append({
                                    'start_code': int(row['From Bus Stop Code']),
                                    'end_code': int(row['To Bus Stop Code']),
                                    'start_name': row['From Bus Stop Description'],
                                    'end_name': row['To Bus Stop Description'],
                                    'measurements': measurements,
                                    'avg_distance': avg_distance,
                                    'deviations': deviations,
                                    'percent_deviations': percent_deviations,
                                    'max_deviation': max_deviation,
                                    'min_deviation': min_deviation,
                                    'max_percent_dev': max_percent_dev,
                                    'std_dev': std_dev,
                                    'is_deviation_too_big': is_deviation_too_big
                                })
                            
                            # Store results in session state
                            st.session_state.link_dist_calc_df = edited_df
                            st.session_state.link_dist_calc_results = results
                            
                            if errors:
                                for err in errors:
                                    st.error(err)
                            
                            if results:
                                st.success(f"✅ Calculated {len(results)} link(s)")
                            
                            st.rerun()
                    with col2:
                        if st.button("🗑️ Clear Table", type="secondary", key="link_dist_clear_btn"):
                            st.session_state.link_dist_calc_df = pd.DataFrame({
                                'From Bus Stop Code': pd.Series(dtype='int64'),
                                'From Bus Stop Description': pd.Series(dtype='str'),
                                'To Bus Stop Code': pd.Series(dtype='int64'),
                                'To Bus Stop Description': pd.Series(dtype='str'),
                                'Distance 1 (km)': pd.Series(dtype='float64'),
                                'Distance 2 (km)': pd.Series(dtype='float64'),
                                'Distance 3 (km)': pd.Series(dtype='float64')
                            })
                            if 'link_dist_calc_results' in st.session_state:
                                del st.session_state.link_dist_calc_results
                            st.rerun()
                    
                    # Process calculations if results exist
                    if 'link_dist_calc_results' in st.session_state and st.session_state.link_dist_calc_results:
                        st.divider()
                        st.markdown("### 📊 Calculation Results")
                        
                        results = st.session_state.link_dist_calc_results
                        stored_df = st.session_state.link_dist_calc_df
                        
                        for idx, result in enumerate(results):
                            start_code = result['start_code']
                            end_code = result['end_code']
                            
                            with st.expander(f"🔗 Link {start_code} → {end_code} | Avg: {result['avg_distance']:.4f} km", expanded=True):
                                # Metrics
                                col1, col2, col3, col4 = st.columns(4)
                                col1.metric("Average Distance", f"{result['avg_distance']:.4f} km")
                                col2.metric("Max Deviation", f"{result['max_deviation']:.4f} km")
                                col3.metric("Max % Deviation", f"{result['max_percent_dev']:.2f}%")
                                col4.metric("Status", "⚠️ High Dev" if result['is_deviation_too_big'] else "✅ OK")
                                
                                # Measurement details
                                st.markdown("**Measurement Details:**")
                                meas_details_df = pd.DataFrame({
                                    'Measurement': [f"#{i+1}" for i in range(len(result['measurements']))],
                                    'Distance (km)': [f"{m:.4f}" for m in result['measurements']],
                                    'Deviation (km)': [f"{d:.4f}" for d in result['deviations']],
                                    'Deviation (%)': [f"{p:.2f}%" for p in result['percent_deviations']]
                                })
                                st.dataframe(meas_details_df, width='stretch', hide_index=True)
                                
                                # Warning if deviation too big
                                if result['is_deviation_too_big']:
                                    st.warning(f"⚠️ Large deviation detected! Max: {result['max_deviation']:.4f} km ({result['max_deviation']*1000:.1f} m) or {result['max_percent_dev']:.2f}%")
                                
                                st.divider()
                                
                                # Action buttons
                                col1, col2 = st.columns(2)
                                
                                with col1:
                                    st.markdown("**Add to Remeasurements:**")
                                    # Get current link info
                                    current_link = get_link_by_codes(start_code, end_code, selected_report_date)
                                    
                                    if current_link is not None:
                                        rem_description = st.text_input(
                                            "Brief description of change (optional)",
                                            key=f"add_rem_desc_{idx}",
                                            placeholder="e.g. road realignment, new measurement"
                                        )
                                        if st.button(f"➕ Add Remeasurement", key=f"add_remeasure_{idx}", type="primary"):
                                            # Create remeasurement record
                                            rem_record = {
                                                'id': str(uuid.uuid4()),
                                                'start_code': start_code,
                                                'end_code': end_code,
                                                'start_name': result['start_name'],
                                                'end_name': result['end_name'],
                                                'current_fare_distance': current_link['FARE_DISTANCE_KM'] if pd.notna(current_link['FARE_DISTANCE_KM']) else None,
                                                'current_phys_distance': current_link['PHYSICAL_DISTANCE_KM'] if pd.notna(current_link['PHYSICAL_DISTANCE_KM']) else 0.0,
                                                'new_distance': result['avg_distance'],
                                                'distance_change': result['avg_distance'] - (current_link['PHYSICAL_DISTANCE_KM'] if pd.notna(current_link['PHYSICAL_DISTANCE_KM']) else 0.0),
                                                'effective_date': None,  # User can set later
                                                'report_date': None,
                                                'description_of_change': (rem_description or '').strip() or None,
                                                'staged_by': user_id,
                                                'staged_at': pd.Timestamp.now().isoformat()
                                            }
                                            
                                            # Load existing and add new
                                            existing = load_staged_remeasurements(states=['STAGED'])
                                            existing.append(rem_record)
                                            
                                            success, err = save_staged_remeasurements(existing)
                                            if success:
                                                st.success(f"✅ Added to remeasurements! Go to Link Remeasurement to set effective date.")
                                                st.rerun()
                                            else:
                                                st.error(f"Error: {err}")
                                    else:
                                        st.warning(f"Link {start_code} → {end_code} not found in database. Cannot add to remeasurements.")
                                
                                with col2:
                                    st.markdown("**Add to Service Variation:**")
                                    # Get pending service variations
                                    pending_variations = load_staged_service_variations(states=['STAGED'])
                                    # Filter to only drafts (direction != 0)
                                    drafts = [v for v in pending_variations if v['direction'] != 0]
                                    
                                    if drafts:
                                        var_options = {}
                                        for var in drafts:
                                            date_str = var['effective_date'].strftime('%d-%b-%Y') if var['effective_date'] else "No Date"
                                            label = f"Svc {var['service_num']} Dir {var['direction']} ({date_str})"
                                            var_options[label] = var
                                        
                                        selected_var_label = st.selectbox(
                                            "Select Variation",
                                            options=list(var_options.keys()),
                                            key=f"select_var_{idx}"
                                        )
                                        
                                        if st.button(f"➕ Add to Variation", key=f"add_var_{idx}", type="primary"):
                                            selected_var = var_options[selected_var_label]
                                            
                                            # Update the service variation's new_links
                                            route_data = selected_var['route_data'].copy()
                                            new_links = route_data.get('new_links', [])
                                            
                                            # Check if link already exists
                                            if not any(l['start_code'] == start_code and l['end_code'] == end_code for l in new_links):
                                                new_links.append({
                                                    'start_code': start_code,
                                                    'end_code': end_code,
                                                    'distance': round(result['avg_distance'], 2)
                                                })
                                                
                                                route_data['new_links'] = new_links
                                                
                                                updated_var = {
                                                    'id': selected_var['id'],
                                                    'effective_date': selected_var['effective_date'],
                                                    'report_date': selected_var['report_date'],
                                                    'route_data': route_data
                                                }
                                                
                                                success, err = update_staged_service_variation(updated_var)
                                                if success:
                                                    st.success(f"✅ Added to service variation!")
                                                    st.rerun()
                                                else:
                                                    st.error(f"Error: {err}")
                                            else:
                                                st.warning("Link already exists in this variation.")
                                    else:
                                        st.info("No pending service variations (drafts) found. Create one in Service Variation first.")
                        
                        # Clear results button
                        if st.button("🗑️ Clear Results", key="clear_results_btn"):
                            if 'link_dist_calc_results' in st.session_state:
                                del st.session_state.link_dist_calc_results
                            st.rerun()
                
                # -----------------------------------------------------------------
                # QUICK LOOKUP TAB
                # -----------------------------------------------------------------
                with tab_lookup:
                    st.subheader("🔍 Quick Lookup")
                    
                    st.markdown("Quickly look up entity details by code/number.")
                    
                    lookup_type = st.radio(
                        "Lookup Type",
                        ["Stop", "Link", "Service"],
                        horizontal=True,
                        key="editor_lookup_type"
                    )
                    
                    if lookup_type == "Stop":
                        lookup_code = st.text_input("Stop Code", placeholder="e.g., 51031", key="editor_lookup_stop_code")
                        
                        if st.button("🔍 Lookup", key="editor_lookup_stop_btn"):
                            if lookup_code:
                                try:
                                    stop_code = int(lookup_code)
                                    stop = get_stop_by_code(stop_code, selected_report_date)
                                    
                                    if stop is not None:
                                        st.success(f"✅ Found Stop {stop_code}")
                                        
                                        col1, col2 = st.columns(2)
                                        with col1:
                                            st.markdown(f"""
                                            **Name:** {stop['BUS_STOP_NAME']}  
                                            **Road:** {stop['ROAD_NAME']}  
                                            **Marker ID:** {stop['MARKER_ID'] or '-'}
                                            """)
                                        with col2:
                                            st.markdown(f"""
                                            **Latitude:** {stop['LATITUDE']:.6f}  
                                            **Longitude:** {stop['LONGITUDE']:.6f}  
                                            **Has PIDS:** {'✅' if stop['HAS_PIDS'] else '❌'}
                                            """)
                                        
                                        st.code(f"{stop['LATITUDE']:.6f}, {stop['LONGITUDE']:.6f}")
                                    else:
                                        st.error(f"Stop {stop_code} not found")
                                except ValueError:
                                    st.error("Invalid stop code")
                    
                    elif lookup_type == "Link":
                        col1, col2 = st.columns(2)
                        with col1:
                            lookup_start = st.text_input("Start Stop", placeholder="e.g., 51031", key="editor_lookup_link_start")
                        with col2:
                            lookup_end = st.text_input("End Stop", placeholder="e.g., 51039", key="editor_lookup_link_end")
                        
                        if st.button("🔍 Lookup", key="editor_lookup_link_btn"):
                            if lookup_start and lookup_end:
                                try:
                                    start_code = int(lookup_start)
                                    end_code = int(lookup_end)
                                    link = get_link_by_codes(start_code, end_code, selected_report_date)
                                    
                                    if link is not None:
                                        st.success(f"✅ Found Link {start_code} → {end_code}")
                                        
                                        col1, col2 = st.columns(2)
                                        col1.metric("Physical Distance", f"{link['PHYSICAL_DISTANCE_KM']:.2f} km" if pd.notna(link['PHYSICAL_DISTANCE_KM']) else '-')
                                        col2.metric("Fare Distance", f"{link['FARE_DISTANCE_KM']:.2f} km" if pd.notna(link['FARE_DISTANCE_KM']) else '-')
                                    else:
                                        st.error(f"Link {start_code} → {end_code} not found")
                                except ValueError:
                                    st.error("Invalid stop codes")
                    
                    elif lookup_type == "Service":
                        col1, col2 = st.columns(2)
                        with col1:
                            lookup_svc = st.text_input("Service Number", placeholder="e.g., 54", key="editor_lookup_svc_num")
                        with col2:
                            lookup_dir = st.selectbox("Direction", options=[1, 2], key="editor_lookup_svc_dir")
                        
                        if st.button("🔍 Lookup", key="editor_lookup_svc_btn"):
                            if lookup_svc:
                                svc = get_service_by_number_direction(lookup_svc, lookup_dir, selected_report_date)
                                
                                if svc is not None and not svc.empty:
                                    svc_row = svc.iloc[0]
                                    st.success(f"✅ Found Service {lookup_svc} Dir {lookup_dir}")
                                    
                                    col1, col2 = st.columns(2)
                                    with col1:
                                        st.markdown(f"""
                                        **Service ID:** {svc_row['SERVICE_INTERNAL_ID']}  
                                        **Operator:** {format_operator(svc_row['OPERATOR_ID'])}  
                                        **Variant:** {svc_row['VARIANT']}
                                        """)
                                    with col2:
                                        st.markdown(f"""
                                        **Active:** {'✅' if svc_row['IS_SERVICE_ACTIVE'] else '❌'}  
                                        **Effective:** {svc_row['EFFECTIVE_DATE']}
                                        """)
                                    
                                    # Show route summary
                                    route = get_service_route(svc_row['SERVICE_INTERNAL_ID'], selected_report_date)
                                    if not route.empty:
                                        st.caption(f"**Route:** {len(route)} stops | {route.iloc[0]['BUS_STOP_NAME']} → {route.iloc[-1]['BUS_STOP_NAME']}")
                                else:
                                    st.error(f"Service {lookup_svc} Dir {lookup_dir} not found")

elif app_mode == "Commit Changes":
    _can_commit = st.session_state.user["role"] in ("manager", "admin")
    if not _can_commit:
        st.warning("Access denied. You do not have permission to commit changes.")
    if _can_commit:
            st.title("📤 Commit Changes")
            
            previous_report_date = get_previous_report_date_from_db(selected_report_date)
            
            if previous_report_date:
                # Convert to date object if it's a string
                if isinstance(previous_report_date, str):
                    previous_report_date = pd.to_datetime(previous_report_date).date()
                elif not isinstance(previous_report_date, date):
                    previous_report_date = pd.to_datetime(previous_report_date).date()
                
                st.markdown(f"""
                **Report Date:** {selected_report_date.strftime("%d %b %Y")}  
                **Previous Report:** {previous_report_date.strftime("%d %b %Y")}  
                **Including changes effective:** {previous_report_date.strftime("%d %b")} → {selected_report_date.strftime("%d %b %Y")}
                """)
            else:
                st.markdown(f"""
                **Report Date:** {selected_report_date.strftime("%d %b %Y")}  
                **Previous Report:** None (first report)  
                **Including changes effective:** All up to {selected_report_date.strftime("%d %b %Y")}
                """)
                previous_report_date = date(1900, 1, 1)  # Include all changes
            
            st.divider()
            
            # Get eligible and pending changes
            next_report_date = get_next_report_date(selected_report_date + timedelta(days=1))
            
            eligible_relocations, pending_relocations = get_staged_relocations_for_report(selected_report_date, previous_report_date)
            eligible_remeasurements, pending_remeasurements = get_staged_remeasurements_for_report(selected_report_date, previous_report_date)
            eligible_service_vars, pending_service_vars = get_staged_service_variations_for_report(selected_report_date, next_report_date)
            eligible_loc_updates, pending_loc_updates = get_staged_stop_location_updates_for_report(selected_report_date, next_report_date)
            
            # Summary metrics
            col1, col2, col3, col4, col5 = st.columns(5)
            col1.metric("Relocations", len(eligible_relocations), f"{len(pending_relocations)} pending")
            col2.metric("Remeasurements", len(eligible_remeasurements), f"{len(pending_remeasurements)} pending")
            col3.metric("Service Variations", len(eligible_service_vars), f"{len(pending_service_vars)} pending")
            col4.metric("Location Updates", len(eligible_loc_updates), f"{len(pending_loc_updates)} pending")
            
            total_eligible = len(eligible_relocations) + len(eligible_remeasurements) + len(eligible_service_vars) + len(eligible_loc_updates)
            col5.metric("Total for Report", total_eligible)
            
            st.divider()
            
            # Tabs for each change type
            tab_relocations, tab_remeasurements, tab_service_var, tab_loc_updates, tab_summary = st.tabs([
                f"🚏 Relocations ({len(eligible_relocations)})",
                f"🔗 Remeasurements ({len(eligible_remeasurements)})",
                f"🚌 Service Variations ({len(eligible_service_vars)})",
                f"📍 Location Updates ({len(eligible_loc_updates)})",
                "📋 Summary"
            ])
            
            # =========================================================================
            # RELOCATIONS TAB
            # =========================================================================
            with tab_relocations:
                warning_days = int(st.session_state.get("relocation_end_warning_days", RELOCATION_END_WARNING_DEFAULT_DAYS))
                _render_commit_relocations(eligible_relocations, pending_relocations, previous_report_date, selected_report_date, warning_days)
            
            # =========================================================================
            # REMEASUREMENTS TAB
            # =========================================================================
            with tab_remeasurements:
                _render_commit_remeasurements(eligible_remeasurements, pending_remeasurements, previous_report_date, selected_report_date)
            
            # =========================================================================
            # SERVICE VARIATIONS TAB
            # =========================================================================
            with tab_service_var:
                _render_commit_service_variations(eligible_service_vars, pending_service_vars, selected_report_date, next_report_date)
        
            # =========================================================================
            # LOCATION UPDATE TAB
            # =========================================================================
            with tab_loc_updates:
                _render_commit_location_updates(eligible_loc_updates, pending_loc_updates, selected_report_date, next_report_date)
        
            # =========================================================================
            # SUMMARY & PREVIEW TAB
            # =========================================================================
            with tab_summary:
                st.subheader("Commit Summary & Preview")
                
                # Get complete items only
                complete_relocations = [r for r in eligible_relocations if check_relocation_complete(r)[0]]
                complete_remeasurements = eligible_remeasurements
                
                # Service variations: split eligible into complete vs incomplete
                complete_vars = []
                incomplete_vars = []
                for var in eligible_service_vars:
                    is_complete, missing, _ = check_service_variation_complete(var)
                    if is_complete:
                        complete_vars.append(var)
                    else:
                        incomplete_vars.append((var, missing))
                
                incomplete_count = len(eligible_relocations) - len(complete_relocations)
                incomplete_sv_count = len(incomplete_vars)
                
                st.markdown(f"""
                **Report Date:** {selected_report_date.strftime("%d %b %Y")}
                
                | Change Type | Ready | Incomplete | Pending |
                |-------------|-------|------------|---------|
                | Relocations | {len(complete_relocations)} | {incomplete_count} | {len(pending_relocations)} |
                | Remeasurements | {len(complete_remeasurements)} | 0 | {len(pending_remeasurements)} |
                | Service Variations | {len(complete_vars)} | {incomplete_sv_count} | {len(pending_service_vars)} |
                """)
                
                total_ready = len(complete_relocations) + len(complete_remeasurements) + len(complete_vars)
                total_links = sum(len(r['link_changes']) for r in complete_relocations)
                
                st.divider()
                
                if total_ready == 0:
                    st.warning("No changes ready to commit for this report date.")
                else:
                    # =====================================================================
                    # PREVIEW SECTION
                    # =====================================================================
                    st.subheader("👁️ Preview Changes")
                    st.caption("This shows how the data will appear in Network Explorer after commit.")
                    
                    preview_tab_stops, preview_tab_links, preview_service_var = st.tabs(["🚏 Stop Changes", "🔗 Link Changes", "📊 Service Variation"])
                    
                    # -----------------------------------------------------------------
                    # STOPS PREVIEW
                    # -----------------------------------------------------------------
                    with preview_tab_stops:
                        if not complete_relocations:
                            st.info("No stop changes to preview.")
                        else:
                            for rel in complete_relocations:
                                st.markdown(f"##### Stop {rel['stop_code']}")
                                
                                col_before, col_arrow, col_after = st.columns([5, 1, 5])
                                
                                with col_before:
                                    st.caption("**BEFORE**")
                                    current = rel['current_stop']
                                    before_df = pd.DataFrame([{
                                        'Field': field,
                                        'Value': value
                                    } for field, value in [
                                        ('Stop Code', current.get('BUS_STOP_CODE')),
                                        ('Name', current.get('BUS_STOP_NAME')),
                                        ('Road', current.get('ROAD_NAME')),
                                        ('Latitude', f"{current.get('LATITUDE'):.6f}" if pd.notna(current.get('LATITUDE')) else 'N/A'),
                                        ('Longitude', f"{current.get('LONGITUDE'):.6f}" if pd.notna(current.get('LONGITUDE')) else 'N/A'),
                                        ('Has PIDS', '✅' if current.get('HAS_PIDS') else '❌'),
                                        ('Has Light', '✅' if current.get('HAS_INDICATOR_LIGHT') else '❌'),
                                    ]])
                                    before_df['Value'] = before_df['Value'].astype('string')
                                    st.dataframe(before_df, width='stretch', hide_index=True)
                                
                                with col_arrow:
                                    st.markdown("<br><br><br>", unsafe_allow_html=True)
                                    st.markdown("### →")
                                
                                with col_after:
                                    st.caption("**AFTER**")
                                    after_data = preview_stop_after_relocation(rel)
                                    
                                    # Highlight changes
                                    name_changed = current.get('BUS_STOP_NAME') != rel['stop_name']
                                    road_changed = current.get('ROAD_NAME') != rel['road_name']
                                    lat_changed = current.get('LATITUDE') != rel['new_latitude']
                                    lon_changed = current.get('LONGITUDE') != rel['new_longitude']
                                    
                                    description = format_relocation_description(rel['stop_code'], rel['road_name'], rel['status'])
                                    
                                    after_df = pd.DataFrame([{
                                        'Field': field,
                                        'Value': value,
                                        'Changed': changed
                                    } for field, value, changed in [
                                        ('Stop Code', rel['stop_code'], ''),
                                        ('Name', rel['stop_name'], '🔄' if name_changed else ''),
                                        ('Road', rel['road_name'], '🔄' if road_changed else ''),
                                        ('Latitude', f"{rel['new_latitude']:.6f}" if rel['new_latitude'] is not None else 'N/A', '🔄' if lat_changed else ''),
                                        ('Longitude', f"{rel['new_longitude']:.6f}" if rel['new_longitude'] is not None else 'N/A', '🔄' if lon_changed else ''),
                                        ('Has PIDS', '✅' if current.get('HAS_PIDS') else '❌', ''),
                                        ('Has Light', '✅' if current.get('HAS_INDICATOR_LIGHT') else '❌', ''),
                                        ('Description', description, '🔄'),
                                    ]])
                                    after_df['Value'] = after_df['Value'].astype('string')
                                    st.dataframe(after_df, width='stretch', hide_index=True)
                                
                                st.caption(f"**Effective:** {rel['implementation_date']} | **Status:** {rel['status']} | **Movement:** {format_movement(rel['downstream_m'], rel['lateral_m'])}")
                                st.divider()
                    
                    # -----------------------------------------------------------------
                    # LINKS PREVIEW
                    # -----------------------------------------------------------------
                    with preview_tab_links:
                        # Collect all link changes
                        all_link_changes = []
                        
                        # From relocations
                        for rel in complete_relocations:
                            for lc in rel['link_changes']:
                                current_link = get_current_link_info(int(lc['start_stop']), int(lc['end_stop']), selected_report_date)
                                all_link_changes.append({
                                    'source': 'Relocation',
                                    'source_detail': f"Stop {rel['stop_code']}",
                                    'start_code': int(lc['start_stop']),
                                    'end_code': int(lc['end_stop']),
                                    'start_name': current_link['START_STOP_NAME'] if current_link else '',
                                    'end_name': current_link['END_STOP_NAME'] if current_link else '',
                                    'current_fare': lc['current_fare_dist'],
                                    'current_phys': lc['current_phys_dist'],
                                    'new_fare': lc['new_fare_dist'],
                                    'new_phys': lc['new_phys_dist'],
                                    'effective_date': rel['implementation_date'],
                                    'description': format_relocation_description(rel['stop_code'], rel['road_name'], rel['status'])
                                })
                        
                        # From remeasurements
                        for r in complete_remeasurements:
                            current_fare = r.get('current_fare_distance')
                            if current_fare is None or pd.isna(current_fare):
                                new_fare = None
                            else:
                                new_fare = current_fare  # Fare distance unchanged for remeasurement
                            
                            all_link_changes.append({
                                'source': 'Remeasurement',
                                'source_detail': '',
                                'start_code': r['start_code'],
                                'end_code': r['end_code'],
                                'start_name': r['start_name'],
                                'end_name': r['end_name'],
                                'current_fare': r['current_fare_distance'],
                                'current_phys': r['current_phys_distance'],
                                'new_fare': r['new_distance'],  # For remeasurement, fare = phys
                                'new_phys': r['new_distance'],
                                'effective_date': r['effective_date'],
                                'description': 'Remeasurement of link'
                            })
                        
                        if not all_link_changes:
                            st.info("No link changes to preview.")
                        else:
                            st.caption(f"**{len(all_link_changes)} link(s)** will be updated")
                            
                            # Summary table
                            preview_df = pd.DataFrame([{
                                'Link': f"{lc['start_code']} → {lc['end_code']}",
                                'From': lc['start_name'],
                                'To': lc['end_name'],
                                'Current Phys': f"{lc['current_phys']:.2f} km" if lc['current_phys'] is not None and not pd.isna(lc['current_phys']) else 'N/A',
                                'New Phys': f"{lc['new_phys']:.2f} km",
                                'Change': f"{(lc['new_phys'] - lc['current_phys']):+.2f} km" if lc['current_phys'] is not None and not pd.isna(lc['current_phys']) else 'N/A',
                                'Fare': f"{lc['new_fare']:.2f} km" if lc['new_fare'] is not None and not pd.isna(lc['new_fare']) else 'N/A',
                                'Description': lc['description'],
                                'Effective': lc['effective_date']
                            } for lc in all_link_changes])
                            
                            st.dataframe(
                                preview_df,
                                width='stretch',
                                hide_index=True,
                                column_config={
                                    "Effective": st.column_config.DateColumn(),
                                    "Description": st.column_config.TextColumn(width="large")
                                }
                            )
                            
                            # Detailed before/after for each link
                            st.divider()
                            st.caption("**Detailed Changes:**")
                            
                            for lc in all_link_changes:
                                with st.expander(f"Link {lc['start_code']} → {lc['end_code']} ({lc['source']})"):
                                    col_before, col_arrow, col_after = st.columns([5, 1, 5])
                                    
                                    with col_before:
                                        st.caption("**BEFORE**")
                                        st.markdown(f"""
                                        | Field | Value |
                                        |-------|-------|
                                        | **Link** | {lc['start_code']} → {lc['end_code']} |
                                        | **From** | {lc['start_name']} |
                                        | **To** | {lc['end_name']} |
                                        | **Physical Dist** | {f"{lc['current_phys']:.2f} km" if lc['current_phys'] is not None and not pd.isna(lc['current_phys']) else 'N/A'} |
                                        | **Fare Dist** | {f"{lc['current_fare']:.2f} km" if lc['current_fare'] is not None and not pd.isna(lc['current_fare']) else 'N/A'} |
                                        """)
                                    
                                    with col_arrow:
                                        st.markdown("<br><br><br>", unsafe_allow_html=True)
                                        st.markdown("### →")
                                    
                                    with col_after:
                                        st.caption("**AFTER**")
                                        
                                        phys_changed = lc['current_phys'] != lc['new_phys'] if lc['current_phys'] is not None and not pd.isna(lc['current_phys']) else True
                                        fare_changed = lc['current_fare'] != lc['new_fare'] if lc['current_fare'] is not None and not pd.isna(lc['current_fare']) else (lc['new_fare'] is not None)
                                        
                                        st.markdown(f"""
                                        | Field | Value | Changed |
                                        |-------|-------|---------|
                                        | **Link** | {lc['start_code']} → {lc['end_code']} | |
                                        | **From** | {lc['start_name']} | |
                                        | **To** | {lc['end_name']} | |
                                        | **Physical Dist** | {lc['new_phys']:.2f} km | {'🔄' if phys_changed else ''} |
                                        | **Fare Dist** | {f"{lc['new_fare']:.2f} km" if lc['new_fare'] is not None and not pd.isna(lc['new_fare']) else 'N/A'} | {'🔄' if fare_changed else ''} |
                                        | **Description** | {lc['description']} | 🆕 |
                                        """)
                                    
                                    st.caption(f"**Source:** {lc['source']} {lc['source_detail']} | **Effective:** {lc['effective_date']} | **Description:** {lc['description']}")
        
                    # -----------------------------------------------------------------
                    # SVC VAR PREVIEW
                    # -----------------------------------------------------------------
                    with preview_service_var:
                        st.subheader("Service Variations")
                        
                        next_report_date = get_next_report_date(selected_report_date + timedelta(days=1))
                        st.caption(f"Including changes effective: {selected_report_date} → {next_report_date}")
                        
                        # eligible_service_vars, pending_service_vars = get_staged_service_variations_for_report(selected_report_date, next_report_date)
                        
                        # # Separate complete and incomplete
                        # complete_vars = []
                        # incomplete_vars = []
                        
                        if not eligible_service_vars:
                            st.info(f"No service variations with effective dates between {selected_report_date} and {next_report_date}.")
                        else:
                            # complete_vars and incomplete_vars already computed above for summary table
                            # Show incomplete
                            if incomplete_vars:
                                st.warning(f"⚠️ {len(incomplete_vars)} variation(s) incomplete - cannot commit:")
                                for var, missing in incomplete_vars:
                                    with st.expander(f"Service {var['service_num']} Dir {var['direction']}"):
                                        st.error("Missing:")
                                        for m in missing:
                                            st.write(f"- {m}")
                                st.info("💡 Go to Network Editor → Service Variation to complete the data.")
                            
                            # Show complete
                            if complete_vars:
                                st.success(f"✅ {len(complete_vars)} variation(s) ready to commit:")
                                
                                for var in complete_vars:
                                    route_data = var.get('route_data', {})
                                    processed_route = route_data.get('processed_route', [])
                                    new_stops = route_data.get('new_stops', [])
                                    new_links = route_data.get('new_links', [])
                                    
                                    with st.expander(f"Service {var['service_num']} Dir {var['direction']} (Effective: {var['effective_date']})"):
                                        col1, col2 = st.columns(2)
                                        
                                        with col1:
                                            st.markdown(f"""
                                            **Stops:** {len(processed_route)}  
                                            **New Stops:** {len(new_stops)}  
                                            **New Links:** {len(new_links)}
                                            """)
                                        
                                        with col2:
                                            st.markdown(f"""
                                            **Effective:** {var['effective_date']}  
                                            **Report:** {var['report_date']}
                                            """)
                                        
                                        # Show route
                                        route_df = pd.DataFrame([{
                                            'Seq': r['sequence'],
                                            'Stop': r['stop_code'],
                                            'Name': r['stop_name'],
                                            'New': '🆕' if r.get('is_new_stop') else ''
                                        } for r in processed_route])
                                status = '✅' if is_complete else '⚠️'
                                st.text(f"• {status} Service {var['service_num']} Dir {var['direction']} - {var['effective_date'] or 'Date not set'}")
        
                    # =====================================================================
                    # MAP SECTION
                    # =====================================================================
                    st.divider()
                    st.subheader("🗺️ Coordinate Map")
                    
                    # Build combined map items
                    all_map_items = []
                    
                    # Add relocations
                    for rel in complete_relocations:
                        all_map_items.extend(build_map_items_from_relocations([rel]))
                    
                    # Add incomplete relocations too (for reference)
                    incomplete_rel = [r for r in eligible_relocations if not check_relocation_complete(r)[0]]
                    all_map_items.extend(build_map_items_from_relocations(incomplete_rel))
                    
                    # Add service variation new stops
                    for var in complete_vars:
                        all_map_items.extend(build_map_items_from_service_variation(var))
                    
                    for var, _ in incomplete_vars:
                        all_map_items.extend(build_map_items_from_service_variation(var))
                    
                    if all_map_items:
                        missing_count = sum(1 for item in all_map_items if not item['has_coords'])
                        
                        col1, col2, col3 = st.columns([1, 1, 2])
                        col1.metric("Total Stops", len(all_map_items))
                        col2.metric("Missing Coords", missing_count)
                        
                        with col3:
                            html_content = generate_map_html(
                                all_map_items,
                                title=f"Network Changes - Report {selected_report_date}"
                            )
                            
                            st.download_button(
                                label="📥 Download Combined Map (HTML)",
                                data=html_content,
                                file_name=f"network_changes_map_{selected_report_date}.html",
                                mime="text/html",
                                help="Download and open in browser to view all changes"
                            )
                    else:
                        st.info("No stops to display on map.")
                    
                    # =====================================================================
                    # COMMIT SECTION
                    # =====================================================================
                    st.divider()
                    st.subheader("✅ Commit")
                    
                    st.success(f"**Ready to commit:** {total_ready} change(s)")
                    st.info(f"""
                    **Records to be created:**
                    - {len(complete_relocations)} stop record(s)
                    - {total_links} link record(s) from relocations
                    - {len(complete_remeasurements)} link record(s) from remeasurements
                    - {len(complete_vars)} service variation(s)
                    - **Total:** {len(complete_relocations) + total_links + len(complete_remeasurements) + len(complete_vars)} change(s)
                    """)
                    
                    # Check for warnings
                    has_warnings = any(
                        any(len(lc['warnings']) > 0 for lc in r['link_changes']) 
                        for r in complete_relocations
                    )
                    has_warnings = has_warnings or any(len(r['warnings']) > 0 for r in complete_remeasurements)
                    
                    if has_warnings:
                        st.warning(
                            "Some relocations and remeasurements have warnings (large distance changes, "
                            "missing coordinates or missing end dates). Review the warning text in the "
                            "tabs above before committing."
                        )
                        confirm = st.checkbox("I have reviewed the warnings and want to proceed")
                    else:
                        confirm = True
                    
                    if incomplete_count > 0:
                        st.warning(f"⚠️ {incomplete_count} relocation(s) are incomplete and will NOT be committed.")
                    if incomplete_sv_count > 0:
                        st.warning(f"⚠️ {incomplete_sv_count} service variation(s) are incomplete and will NOT be committed.")
                    
                    st.divider()
                    
                    if confirm and total_ready > 0:
                        if st.button("🚀 Commit All Changes", type="primary"):
                            progress = st.progress(0)
                            status = st.empty()
                            
                            total_ops = (
                                sum(1 + len(r['link_changes']) for r in complete_relocations) +
                                len(complete_remeasurements) +
                                len(complete_vars)
                            )
                            done = 0
                            errors = []
                            
                            # Commit relocations
                            for rel in complete_relocations:
                                status.text(f"Committing stop {rel['stop_code']}...")
                                
                                curr_ver = get_max_version_bus_stop(rel['stop_code'])
                                new_ver = curr_ver + 1
                                
                                current = rel['current_stop']
                                has_pids = current.get('HAS_PIDS')
                                has_light = current.get('HAS_INDICATOR_LIGHT')
                                has_pids_sql = 'TRUE' if has_pids else 'FALSE' if has_pids is not None and not pd.isna(has_pids) else 'NULL'
                                has_light_sql = 'TRUE' if has_light else 'FALSE' if has_light is not None and not pd.isna(has_light) else 'NULL'
                                
                                stop_sql = f"""
                                INSERT INTO {SCHEMA_PATH}.BUS_STOPS_HISTORY (
                                    BUS_STOP_CODE, EFFECTIVE_DATE, REPORT_DATE, VERSION_NUM,
                                    MARKER_ID, BUS_STOP_NAME, ROAD_NAME, LATITUDE, LONGITUDE,
                                    HAS_PIDS, HAS_INDICATOR_LIGHT, DESCRIPTION_OF_CHANGE, UPDATED_BY, UPDATED_TIMESTAMP
                                ) VALUES (
                                    {rel['stop_code']}, '{rel['implementation_date']}', '{selected_report_date}', {new_ver},
                                    {current['MARKER_ID'] if pd.notna(current.get('MARKER_ID')) else 'NULL'},
                                    '{safe_string(rel['stop_name'])}', '{safe_string(rel['road_name'])}',
                                    {rel['new_latitude']}, {rel['new_longitude']},
                                    {has_pids_sql}, {has_light_sql},
                                    '{safe_string(format_relocation_description(rel['stop_code'], rel['road_name'], rel['status']))}',
                                    '{user_id}', CURRENT_TIMESTAMP()
                                )
                                """
                                success, err = execute_sql(stop_sql)
                                if not success:
                                    errors.append(f"Stop {rel['stop_code']}: {err}")
                                done += 1
                                progress.progress(done / total_ops)
                                
                                # Insert link changes
                                for lc in rel['link_changes']:
                                    status.text(f"Committing link {int(lc['start_stop'])} → {int(lc['end_stop'])}...")
                                    
                                    curr_link_ver = get_max_version_link(int(lc['start_stop']), int(lc['end_stop']))
                                    
                                    fare_dist_sql = f"{lc['new_fare_dist']:.2f}" if lc['new_fare_dist'] is not None else "NULL"
                                    
                                    link_sql = f"""
                                    INSERT INTO {SCHEMA_PATH}.BUS_STOP_LINKS_HISTORY (
                                        START_BUS_STOP_CODE, END_BUS_STOP_CODE, EFFECTIVE_DATE, REPORT_DATE, VERSION_NUM,
                                        FARE_DISTANCE_KM, PHYSICAL_DISTANCE_KM, DESCRIPTION_OF_CHANGE, UPDATED_BY, UPDATED_TIMESTAMP
                                    ) VALUES (
                                        {int(lc['start_stop'])}, {int(lc['end_stop'])}, '{rel['implementation_date']}', '{selected_report_date}', {(curr_link_ver or 0) + 1},
                                        {fare_dist_sql}, {lc['new_phys_dist']:.2f},
                                        '{safe_string(format_relocation_description(rel['stop_code'], rel['road_name'], rel['status']))}',
                                        '{user_id}', CURRENT_TIMESTAMP()
                                    )
                                    """
                                    success, err = execute_sql(link_sql)
                                    if not success:
                                        errors.append(f"Link {int(lc['start_stop'])}-{int(lc['end_stop'])}: {err}")
                                    done += 1
                                    progress.progress(done / total_ops)
                                
                                update_relocation_state(rel['id'], 'COMMITTED', user_id, None, selected_report_date)
        
                            
                            # Commit remeasurements
                            for r in complete_remeasurements:
                                status.text(f"Committing link {r['start_code']} → {r['end_code']}...")
            
                                curr_ver = get_max_version_link(r['start_code'], r['end_code'])
                                
                                # Handle NaN fare distance - keep existing fare distance unchanged
                                current_fare = r.get('current_fare_distance')
                                if current_fare is None or pd.isna(current_fare):
                                    fare_dist_sql = 'NULL'
                                else:
                                    fare_dist_sql = f"{current_fare:.2f}"
                                
                                link_sql = f"""
                                INSERT INTO {SCHEMA_PATH}.BUS_STOP_LINKS_HISTORY (
                                    START_BUS_STOP_CODE, END_BUS_STOP_CODE, EFFECTIVE_DATE, REPORT_DATE, VERSION_NUM,
                                    FARE_DISTANCE_KM, PHYSICAL_DISTANCE_KM, DESCRIPTION_OF_CHANGE, UPDATED_BY, UPDATED_TIMESTAMP
                                ) VALUES (
                                    {r['start_code']}, {r['end_code']}, '{r['effective_date']}', '{selected_report_date}', {(curr_ver or 0) + 1},
                                    {fare_dist_sql}, {r['new_distance']:.2f},
                                    'Remeasurement of link',
                                    '{user_id}', CURRENT_TIMESTAMP()
                                )
                                """
                                success, err = execute_sql(link_sql)
                                if not success:
                                    errors.append(f"Link {r['start_code']}-{r['end_code']}: {err}")
                                else:
                                    update_remeasurement_state(r['id'], 'COMMITTED', user_id, None, selected_report_date)
                                done += 1
                                progress.progress(done / total_ops)
        
                            # Commit service variations
                            for var in complete_vars:
                                status.text(f"Committing service {var['service_num']}...")
                                
                                route_data = var['route_data']
                                processed_route = route_data.get('processed_route', [])
                                new_stops = route_data.get('new_stops', [])
                                new_links = route_data.get('new_links', [])
                                
                                # 1. Create new stops
                                for stop in new_stops:
                                    stop_code = stop['stop_code']
                                    stop_eff_date = stop.get('effective_date') or var['effective_date']
                                    stop_eff_date_str = stop_eff_date if isinstance(stop_eff_date, str) else f"'{stop_eff_date}'"
                                    
                                    # Check if stop already exists (might have been created by another variation)
                                    exists_query = f"SELECT COUNT(*) AS CNT FROM {SCHEMA_PATH}.BUS_STOPS_HISTORY WHERE BUS_STOP_CODE = {stop_code}"
                                    exists = session.sql(exists_query).collect()[0]['CNT'] > 0
                                    
                                    if not exists:
                                        lat_sql = f"{stop['latitude']}" if stop.get('latitude') is not None else "NULL"
                                        lon_sql = f"{stop['longitude']}" if stop.get('longitude') is not None else "NULL"
                                        insert_stop_sql = f"""
                                        INSERT INTO {SCHEMA_PATH}.BUS_STOPS_HISTORY (
                                            BUS_STOP_CODE, EFFECTIVE_DATE, REPORT_DATE, VERSION_NUM,
                                            BUS_STOP_NAME, ROAD_NAME, LATITUDE, LONGITUDE,
                                            DESCRIPTION_OF_CHANGE, UPDATED_BY, UPDATED_TIMESTAMP
                                        ) VALUES (
                                            {stop_code}, {stop_eff_date_str}, '{selected_report_date}', 1,
                                            '{safe_string(stop['stop_name'])}', '{safe_string(stop['road_name'])}',
                                            {lat_sql}, {lon_sql},
                                            'New stop created via Service Variation',
                                            '{user_id}', CURRENT_TIMESTAMP()
                                        )
                                        """
                                        success, err = execute_sql(insert_stop_sql)
                                        if not success:
                                            errors.append(f"New Stop {stop_code}: {err}")
                                
                                # 2. Create new links
                                for link in new_links:
                                    start_code = link['start_code']
                                    end_code = link['end_code']
                                    dist = link['distance']
                                    link_eff_date = link.get('effective_date') or var['effective_date']
                                    link_eff_date_str = link_eff_date if isinstance(link_eff_date, str) else f"'{link_eff_date}'"
                                    
                                    # Check if link exists
                                    exists_query = f"""
                                    SELECT COUNT(*) AS CNT FROM {SCHEMA_PATH}.BUS_STOP_LINKS_HISTORY 
                                    WHERE START_BUS_STOP_CODE = {start_code} AND END_BUS_STOP_CODE = {end_code}
                                    """
                                    exists = session.sql(exists_query).collect()[0]['CNT'] > 0
                                    
                                    if not exists:
                                        insert_link_sql = f"""
                                        INSERT INTO {SCHEMA_PATH}.BUS_STOP_LINKS_HISTORY (
                                            START_BUS_STOP_CODE, END_BUS_STOP_CODE, EFFECTIVE_DATE, REPORT_DATE, VERSION_NUM,
                                            PHYSICAL_DISTANCE_KM, DESCRIPTION_OF_CHANGE, UPDATED_BY, UPDATED_TIMESTAMP
                                        ) VALUES (
                                            {start_code}, {end_code}, {link_eff_date_str}, '{selected_report_date}', 1,
                                            {dist}, 'New link created via Service Variation',
                                            '{user_id}', CURRENT_TIMESTAMP()
                                        )
                                        """
                                        success, err = execute_sql(insert_link_sql)
                                        if not success:
                                            errors.append(f"New Link {start_code}-{end_code}: {err}")
                                
                                # 3. Update Service History (New Version)
                                # Check if service exists
                                svc = get_service_by_number_direction(var['service_num'], var['direction'], selected_report_date)
                                
                                if svc is not None and not svc.empty:
                                    # Update existing service
                                    svc_id = svc.iloc[0]['SERVICE_INTERNAL_ID']
                                    curr_ver = svc.iloc[0]['VERSION_NUM']
                                    
                                    # Create new version of service header
                                    insert_svc_sql = f"""
                                    INSERT INTO {SCHEMA_PATH}.BUS_SERVICES_HISTORY (
                                        SERVICE_INTERNAL_ID, SERVICE_NUM, ACTUAL_SERVICE_NUM,
                                        DIRECTION, VARIANT, OPERATOR_ID, PACKAGE_ID,
                                        EFFECTIVE_DATE, REPORT_DATE, VERSION_NUM,
                                        IS_SERVICE_ACTIVE, DESCRIPTION_OF_CHANGE,
                                        UPDATED_BY, UPDATED_TIMESTAMP
                                    )
                                    SELECT 
                                        SERVICE_INTERNAL_ID, SERVICE_NUM, ACTUAL_SERVICE_NUM,
                                        DIRECTION, VARIANT, OPERATOR_ID, PACKAGE_ID,
                                        '{var['effective_date']}', '{selected_report_date}', {curr_ver + 1},
                                        TRUE, 'Service Variation',
                                        '{user_id}', CURRENT_TIMESTAMP()
                                    FROM {SCHEMA_PATH}.BUS_SERVICES_HISTORY
                                    WHERE SERVICE_INTERNAL_ID = '{svc_id}'
                                    AND REPORT_DATE <= '{selected_report_date}'
                                    QUALIFY ROW_NUMBER() OVER (ORDER BY REPORT_DATE DESC, VERSION_NUM DESC) = 1
                                    """
                                    success, err = execute_sql(insert_svc_sql)
                                    if not success:
                                        errors.append(f"Service Header {var['service_num']}: {err}")
                                else:
                                    # Create new service
                                    svc_id = str(uuid.uuid4())
                                    # Assuming standard operator/package for new service (can be enhanced)
                                    insert_svc_sql = f"""
                                    INSERT INTO {SCHEMA_PATH}.BUS_SERVICES_HISTORY (
                                        SERVICE_INTERNAL_ID, SERVICE_NUM, ACTUAL_SERVICE_NUM,
                                        DIRECTION, VARIANT, OPERATOR_ID, PACKAGE_ID,
                                        EFFECTIVE_DATE, REPORT_DATE, VERSION_NUM,
                                        IS_SERVICE_ACTIVE, DESCRIPTION_OF_CHANGE,
                                        UPDATED_BY, UPDATED_TIMESTAMP
                                    ) VALUES (
                                        '{svc_id}', {re.sub('[^0-9]', '', var['service_num'])}, '{var['service_num']}',
                                        {var['direction']}, 1, 16, NULL,
                                        '{var['effective_date']}', '{selected_report_date}', 1,
                                        TRUE, 'New Service',
                                        '{user_id}', CURRENT_TIMESTAMP()
                                    )
                                    """
                                    success, err = execute_sql(insert_svc_sql)
                                    if not success:
                                        errors.append(f"New Service Header {var['service_num']}: {err}")
        
                                # 4. Insert Route Records
                                # First, deactivate old route records for this service effective from this date
                                # (Actually, we just insert new records with higher report date/version logic handled by views)
                                
                                for route_stop in processed_route:
                                    seq = route_stop['sequence']
                                    stop_code = route_stop['stop_code']
                                    fare_stage = 1 # Default or calculate
                                    
                                    insert_route_sql = f"""
                                    INSERT INTO {SCHEMA_PATH}.SERVICE_ROUTE_HISTORY (
                                        SERVICE_INTERNAL_ID, SEQUENCE_NUM, BUS_STOP_CODE,
                                        FARE_STAGE, ACTIVE_FLAG,
                                        EFFECTIVE_DATE, REPORT_DATE,
                                        DESCRIPTION_OF_CHANGE, UPDATED_BY, UPDATED_TIMESTAMP
                                    ) VALUES (
                                        '{svc_id}', {seq}, {stop_code},
                                        {fare_stage}, TRUE,
                                        '{var['effective_date']}', '{selected_report_date}',
                                        'Service Variation',
                                        '{user_id}', CURRENT_TIMESTAMP()
                                    )
                                    """
                                    success, err = execute_sql(insert_route_sql)
                                    if not success:
                                        errors.append(f"Route Seq {seq}: {err}")
                                
                                update_service_variation_state(var['id'], 'COMMITTED', user_id, None, selected_report_date)
                                done += 1
                                progress.progress(done / total_ops)
                            
                            status.empty()
                            
                            if errors:
                                st.error("Some errors occurred:")
                                for e in errors:
                                    st.write(f"- {e}")
                            else:
                                st.success(f"✅ Successfully committed {total_ready} change(s)!")
                                st.balloons()
                                st.rerun()
                        
# -----------------------------------------------------------------------------
# 12. ADMIN MODE
# -----------------------------------------------------------------------------
if app_mode == "Admin":
    if st.session_state.user["role"] != "admin":
        st.warning("Access denied. You do not have permission to use Admin mode.")
    else:
        st.title("🔧 Admin Mode")
        st.warning("⚠️ **Direct Database Access** - Changes bypass validation. Use carefully!")

        # =====================================================================
        # USER MANAGEMENT (admin only)
        # =====================================================================
        if admin_entity == "User management":
            from auth import list_users, create_user, update_user_role, set_password, VALID_ROLES
            st.subheader("👥 User management")
            tab_list, tab_add, tab_edit = st.tabs(["📋 List users", "➕ Add user", "✏️ Edit user"])
            with tab_list:
                users = list_users(session)
                if not users:
                    st.info("No users yet.")
                else:
                    import pandas as pd
                    df_u = pd.DataFrame(users)
                    st.dataframe(df_u, hide_index=True, use_container_width=True)
            with tab_add:
                with st.form("add_user_form"):
                    new_username = st.text_input("Username")
                    new_password = st.text_input("Password", type="password")
                    new_role = st.selectbox("Role", options=list(VALID_ROLES))
                    if st.form_submit_button("Add user"):
                        err = create_user(session, new_username.strip(), new_password, new_role, created_by=user_id)
                        if err:
                            st.error(err)
                        else:
                            st.success(f"User **{new_username}** created with role **{new_role}**.")
                            st.rerun()
            with tab_edit:
                if not users:
                    st.caption("No users to edit.")
                else:
                    edit_username = st.selectbox("User", options=[u["username"] for u in users], key="edit_user_select")
                    if edit_username:
                        new_role_edit = st.selectbox("New role", options=list(VALID_ROLES), key="edit_role")
                        if st.button("Update role", key="update_role_btn"):
                            err = update_user_role(session, edit_username, new_role_edit)
                            if err:
                                st.error(err)
                            else:
                                st.success(f"Role for **{edit_username}** set to **{new_role_edit}**.")
                                st.rerun()
                        st.divider()
                        with st.form("reset_password_form"):
                            new_pw = st.text_input("New password", type="password", key="new_pw_edit")
                            if st.form_submit_button("Reset password"):
                                if not new_pw:
                                    st.error("Enter a new password.")
                                else:
                                    err = set_password(session, edit_username, new_pw)
                                    if err:
                                        st.error(err)
                                    else:
                                        st.success(f"Password for **{edit_username}** has been reset.")
                                        st.rerun()

        # =====================================================================
        # STOPS ADMIN
        # =====================================================================
        elif admin_entity == "Stops":
            st.subheader("🚏 Stops - Direct Editor")
            
            tab_view, tab_add, tab_edit = st.tabs(["📋 View/Search", "➕ Add New", "✏️ Edit Existing"])
            
            # -----------------------------------------------------------------
            # VIEW/SEARCH TAB
            # -----------------------------------------------------------------
            with tab_view:
                col1, col2 = st.columns([3, 1])
                with col1:
                    search_stop = st.text_input("🔍 Search Stop Code or Name", key="admin_search_stop")
                with col2:
                    search_limit = st.number_input("Limit", min_value=10, max_value=500, value=100, key="admin_search_limit")
                
                if search_stop:
                    query = f"""
                    SELECT 
                        BUS_STOP_CODE, BUS_STOP_NAME, ROAD_NAME, 
                        LATITUDE, LONGITUDE, MARKER_ID,
                        HAS_PIDS, HAS_INDICATOR_LIGHT,
                        EFFECTIVE_DATE, REPORT_DATE, VERSION_NUM,
                        DESCRIPTION_OF_CHANGE, UPDATED_BY, UPDATED_TIMESTAMP
                    FROM {SCHEMA_PATH}.BUS_STOPS_HISTORY
                    WHERE BUS_STOP_CODE::VARCHAR LIKE '%{search_stop}%'
                       OR UPPER(BUS_STOP_NAME) LIKE UPPER('%{search_stop}%')
                    ORDER BY BUS_STOP_CODE, REPORT_DATE DESC, VERSION_NUM DESC
                    LIMIT {search_limit}
                    """
                    df = session.sql(query).to_pandas()
                    
                    if df.empty:
                        st.info("No stops found.")
                    else:
                        st.caption(f"Found {len(df)} record(s)")
                        st.dataframe(
                            df, 
                            width='stretch', 
                            hide_index=True,
                            column_config={
                                "BUS_STOP_CODE": st.column_config.NumberColumn("Code", format="%d"),
                                "LATITUDE": st.column_config.NumberColumn("Lat", format="%.6f"),
                                "LONGITUDE": st.column_config.NumberColumn("Lon", format="%.6f"),
                                "EFFECTIVE_DATE": st.column_config.DateColumn("Effective"),
                                "REPORT_DATE": st.column_config.DateColumn("Report"),
                                "VERSION_NUM": st.column_config.NumberColumn("Ver", format="%d"),
                            }
                        )
                else:
                    st.caption("Enter a stop code or name to search.")
            
            # -----------------------------------------------------------------
            # ADD NEW TAB
            # -----------------------------------------------------------------
            with tab_add:
                st.caption("Add a new stop record directly to the database.")
                
                with st.form("add_stop_form"):
                    col1, col2 = st.columns(2)
                    
                    with col1:
                        new_stop_code = st.number_input("Stop Code *", min_value=0, max_value=99999, key="admin_new_stop_code")
                        new_stop_name = st.text_input("Stop Name *", key="admin_new_stop_name")
                        new_road_name = st.text_input("Road Name *", key="admin_new_road_name")
                        new_marker_id = st.number_input("Marker ID", min_value=0, value=0, key="admin_new_marker_id")
                    
                    with col2:
                        new_latitude = st.number_input("Latitude *", format="%.6f", value=1.3521, key="admin_new_lat")
                        new_longitude = st.number_input("Longitude *", format="%.6f", value=103.8198, key="admin_new_lon")
                        new_has_pids = st.checkbox("Has PIDS", key="admin_new_pids")
                        new_has_light = st.checkbox("Has Indicator Light", key="admin_new_light")
                    
                    st.divider()
                    
                    col1, col2 = st.columns(2)
                    with col1:
                        new_effective_date = st.date_input("Effective Date *", key="admin_new_stop_eff")
                    with col2:
                        new_report_date = st.date_input("Report Date *", value=get_next_report_date(), key="admin_new_stop_rep")
                    
                    new_description = st.text_input("Description of Change", value="Direct add via Admin", key="admin_new_stop_desc")
                    
                    submitted = st.form_submit_button("➕ Add Stop Record", type="primary")
                    
                    if submitted:
                        if not new_stop_name or not new_road_name:
                            st.error("Stop Name and Road Name are required.")
                        else:
                            # Get next version number
                            ver_query = f"""
                            SELECT COALESCE(MAX(VERSION_NUM), 0) + 1 AS NEXT_VER
                            FROM {SCHEMA_PATH}.BUS_STOPS_HISTORY
                            WHERE BUS_STOP_CODE = {new_stop_code}
                            """
                            next_ver = session.sql(ver_query).collect()[0]['NEXT_VER']
                            
                            marker_sql = new_marker_id if new_marker_id > 0 else 'NULL'
                            
                            insert_sql = f"""
                            INSERT INTO {SCHEMA_PATH}.BUS_STOPS_HISTORY (
                                BUS_STOP_CODE, EFFECTIVE_DATE, REPORT_DATE, VERSION_NUM,
                                MARKER_ID, BUS_STOP_NAME, ROAD_NAME, LATITUDE, LONGITUDE,
                                HAS_PIDS, HAS_INDICATOR_LIGHT, DESCRIPTION_OF_CHANGE,
                                UPDATED_BY, UPDATED_TIMESTAMP
                            ) VALUES (
                                {new_stop_code}, '{new_effective_date}', '{new_report_date}', {next_ver},
                                {marker_sql}, '{safe_string(new_stop_name)}', '{safe_string(new_road_name)}',
                                {new_latitude}, {new_longitude},
                                {new_has_pids}, {new_has_light},
                                '{safe_string(new_description)}',
                                '{user_id}', CURRENT_TIMESTAMP()
                            )
                            """
                            
                            success, err = execute_sql(insert_sql)
                            if success:
                                st.success(f"✅ Added stop {new_stop_code} (Version {next_ver})")
                            else:
                                st.error(f"Error: {err}")
            
            # -----------------------------------------------------------------
            # EDIT EXISTING TAB
            # -----------------------------------------------------------------
            with tab_edit:
                st.caption("Load an existing stop and create a new version with changes.")
                
                col1, col2 = st.columns([2, 1])
                with col1:
                    edit_stop_code = st.number_input("Stop Code to Edit", min_value=0, max_value=99999, key="admin_edit_stop_code")
                with col2:
                    st.write("")
                    st.write("")
                    load_stop_btn = st.button("🔍 Load Stop", key="admin_load_stop")
                
                if load_stop_btn:
                    stop_data = get_stop_by_code(edit_stop_code, get_next_report_date())
                    if stop_data is not None:
                        st.session_state.admin_edit_stop_data = stop_data.to_dict()
                        st.success(f"Loaded stop {edit_stop_code}")
                    else:
                        st.error("Stop not found")
                
                if 'admin_edit_stop_data' in st.session_state:
                    stop = st.session_state.admin_edit_stop_data
                    
                    st.divider()
                    st.markdown(f"### Editing Stop {stop['BUS_STOP_CODE']}")
                    
                    with st.form("edit_stop_form"):
                        col1, col2 = st.columns(2)
                        
                        with col1:
                            edit_stop_name = st.text_input("Stop Name", value=stop.get('BUS_STOP_NAME', ''), key="admin_edit_name")
                            edit_road_name = st.text_input("Road Name", value=stop.get('ROAD_NAME', ''), key="admin_edit_road")
                            edit_marker_id = st.number_input("Marker ID", value=int(stop.get('MARKER_ID') or 0), key="admin_edit_marker")
                        
                        with col2:
                            edit_latitude = st.number_input("Latitude", format="%.6f", value=float(stop.get('LATITUDE') or 1.3521), key="admin_edit_lat")
                            edit_longitude = st.number_input("Longitude", format="%.6f", value=float(stop.get('LONGITUDE') or 103.8198), key="admin_edit_lon")
                            edit_has_pids = st.checkbox("Has PIDS", value=bool(stop.get('HAS_PIDS')), key="admin_edit_pids")
                            edit_has_light = st.checkbox("Has Indicator Light", value=bool(stop.get('HAS_INDICATOR_LIGHT')), key="admin_edit_light")
                        
                        st.divider()
                        
                        col1, col2 = st.columns(2)
                        with col1:
                            edit_effective_date = st.date_input("Effective Date", key="admin_edit_stop_eff")
                        with col2:
                            edit_report_date = st.date_input("Report Date", value=get_next_report_date(), key="admin_edit_stop_rep")
                        
                        edit_description = st.text_input("Description of Change", value="Direct edit via Admin", key="admin_edit_stop_desc")
                        
                        col1, col2 = st.columns(2)
                        with col1:
                            submitted = st.form_submit_button("💾 Save Changes (New Version)", type="primary")
                        with col2:
                            if st.form_submit_button("❌ Cancel"):
                                del st.session_state.admin_edit_stop_data
                                st.rerun()
                        
                        if submitted:
                            ver_query = f"""
                            SELECT COALESCE(MAX(VERSION_NUM), 0) + 1 AS NEXT_VER
                            FROM {SCHEMA_PATH}.BUS_STOPS_HISTORY
                            WHERE BUS_STOP_CODE = {edit_stop_code}
                            """
                            next_ver = session.sql(ver_query).collect()[0]['NEXT_VER']
                            
                            marker_sql = edit_marker_id if edit_marker_id > 0 else 'NULL'
                            
                            insert_sql = f"""
                            INSERT INTO {SCHEMA_PATH}.BUS_STOPS_HISTORY (
                                BUS_STOP_CODE, EFFECTIVE_DATE, REPORT_DATE, VERSION_NUM,
                                MARKER_ID, BUS_STOP_NAME, ROAD_NAME, LATITUDE, LONGITUDE,
                                HAS_PIDS, HAS_INDICATOR_LIGHT, DESCRIPTION_OF_CHANGE,
                                UPDATED_BY, UPDATED_TIMESTAMP
                            ) VALUES (
                                {edit_stop_code}, '{edit_effective_date}', '{edit_report_date}', {next_ver},
                                {marker_sql}, '{safe_string(edit_stop_name)}', '{safe_string(edit_road_name)}',
                                {edit_latitude}, {edit_longitude},
                                {edit_has_pids}, {edit_has_light},
                                '{safe_string(edit_description)}',
                                '{user_id}', CURRENT_TIMESTAMP()
                            )
                            """
                            
                            success, err = execute_sql(insert_sql)
                            if success:
                                st.success(f"✅ Saved stop {edit_stop_code} (Version {next_ver})")
                                del st.session_state.admin_edit_stop_data
                            else:
                                st.error(f"Error: {err}")
        
        # =====================================================================
        # LINKS ADMIN
        # =====================================================================
        elif admin_entity == "Links":
            st.subheader("🔗 Links - Direct Editor")
            
            tab_view, tab_add, tab_edit = st.tabs(["📋 View/Search", "➕ Add New", "✏️ Edit Existing"])
            
            # -----------------------------------------------------------------
            # VIEW/SEARCH TAB
            # -----------------------------------------------------------------
            with tab_view:
                col1, col2, col3 = st.columns([2, 2, 1])
                with col1:
                    search_start = st.text_input("Start Stop Code", key="admin_search_link_start")
                with col2:
                    search_end = st.text_input("End Stop Code", key="admin_search_link_end")
                with col3:
                    search_limit = st.number_input("Limit", min_value=10, max_value=500, value=100, key="admin_link_limit")
                
                if search_start or search_end:
                    conditions = []
                    if search_start:
                        conditions.append(f"START_BUS_STOP_CODE::VARCHAR LIKE '%{search_start}%'")
                    if search_end:
                        conditions.append(f"END_BUS_STOP_CODE::VARCHAR LIKE '%{search_end}%'")
                    
                    where_clause = " AND ".join(conditions)
                    
                    query = f"""
                    SELECT 
                        START_BUS_STOP_CODE, END_BUS_STOP_CODE,
                        FARE_DISTANCE_KM, PHYSICAL_DISTANCE_KM,
                        EFFECTIVE_DATE, REPORT_DATE, VERSION_NUM,
                        DESCRIPTION_OF_CHANGE, UPDATED_BY
                    FROM {SCHEMA_PATH}.BUS_STOP_LINKS_HISTORY
                    WHERE {where_clause}
                    ORDER BY START_BUS_STOP_CODE, END_BUS_STOP_CODE, REPORT_DATE DESC, VERSION_NUM DESC
                    LIMIT {search_limit}
                    """
                    df = session.sql(query).to_pandas()
                    
                    if df.empty:
                        st.info("No links found.")
                    else:
                        st.caption(f"Found {len(df)} record(s)")
                        st.dataframe(
                            df, 
                            width='stretch', 
                            hide_index=True,
                            column_config={
                                "START_BUS_STOP_CODE": st.column_config.NumberColumn("Start", format="%d"),
                                "END_BUS_STOP_CODE": st.column_config.NumberColumn("End", format="%d"),
                                "FARE_DISTANCE_KM": st.column_config.NumberColumn("Fare (km)", format="%.2f"),
                                "PHYSICAL_DISTANCE_KM": st.column_config.NumberColumn("Phys (km)", format="%.2f"),
                                "EFFECTIVE_DATE": st.column_config.DateColumn("Effective"),
                                "REPORT_DATE": st.column_config.DateColumn("Report"),
                                "VERSION_NUM": st.column_config.NumberColumn("Ver", format="%d"),
                            }
                        )
                else:
                    st.caption("Enter start and/or end stop code to search.")
            
            # -----------------------------------------------------------------
            # ADD NEW TAB
            # -----------------------------------------------------------------
            with tab_add:
                st.caption("Add a new link record directly to the database.")
                
                with st.form("add_link_form"):
                    col1, col2 = st.columns(2)
                    
                    with col1:
                        new_start_code = st.number_input("Start Stop Code *", min_value=0, max_value=99999, key="admin_new_link_start")
                        new_fare_dist = st.number_input("Fare Distance (km)", min_value=0.0, format="%.2f", key="admin_new_fare_dist")
                    
                    with col2:
                        new_end_code = st.number_input("End Stop Code *", min_value=0, max_value=99999, key="admin_new_link_end")
                        new_phys_dist = st.number_input("Physical Distance (km) *", min_value=0.0, format="%.2f", key="admin_new_phys_dist")
                    
                    st.divider()
                    
                    col1, col2 = st.columns(2)
                    with col1:
                        new_link_effective = st.date_input("Effective Date *", key="admin_new_link_eff")
                    with col2:
                        new_link_report = st.date_input("Report Date *", value=get_next_report_date(), key="admin_new_link_rep")
                    
                    new_link_desc = st.text_input("Description of Change", value="Direct add via Admin", key="admin_new_link_desc")
                    
                    submitted = st.form_submit_button("➕ Add Link Record", type="primary")
                    
                    if submitted:
                        ver_query = f"""
                        SELECT COALESCE(MAX(VERSION_NUM), 0) + 1 AS NEXT_VER
                        FROM {SCHEMA_PATH}.BUS_STOP_LINKS_HISTORY
                        WHERE START_BUS_STOP_CODE = {new_start_code} AND END_BUS_STOP_CODE = {new_end_code}
                        """
                        next_ver = session.sql(ver_query).collect()[0]['NEXT_VER']
                        
                        fare_sql = f"{new_fare_dist:.2f}" if new_fare_dist > 0 else "NULL"
                        
                        insert_sql = f"""
                        INSERT INTO {SCHEMA_PATH}.BUS_STOP_LINKS_HISTORY (
                            START_BUS_STOP_CODE, END_BUS_STOP_CODE,
                            EFFECTIVE_DATE, REPORT_DATE, VERSION_NUM,
                            FARE_DISTANCE_KM, PHYSICAL_DISTANCE_KM,
                            DESCRIPTION_OF_CHANGE, UPDATED_BY, UPDATED_TIMESTAMP
                        ) VALUES (
                            {new_start_code}, {new_end_code},
                            '{new_link_effective}', '{new_link_report}', {next_ver},
                            {fare_sql}, {new_phys_dist:.2f},
                            '{safe_string(new_link_desc)}',
                            '{user_id}', CURRENT_TIMESTAMP()
                        )
                        """
                        
                        success, err = execute_sql(insert_sql)
                        if success:
                            st.success(f"✅ Added link {new_start_code}-{new_end_code} (Version {next_ver})")
                        else:
                            st.error(f"Error: {err}")
            
            # -----------------------------------------------------------------
            # EDIT EXISTING TAB
            # -----------------------------------------------------------------
            with tab_edit:
                st.caption("Load an existing link and create a new version with changes.")
                
                col1, col2, col3 = st.columns([2, 2, 1])
                with col1:
                    edit_link_start = st.number_input("Start Stop Code", min_value=0, max_value=99999, key="admin_edit_link_start")
                with col2:
                    edit_link_end = st.number_input("End Stop Code", min_value=0, max_value=99999, key="admin_edit_link_end")
                with col3:
                    st.write("")
                    st.write("")
                    load_link_btn = st.button("🔍 Load", key="admin_load_link")
                
                if load_link_btn:
                    link_data = get_link_by_codes(edit_link_start, edit_link_end, get_next_report_date())
                    if link_data is not None:
                        st.session_state.admin_edit_link_data = dict(link_data)
                        st.success(f"Loaded link {edit_link_start}-{edit_link_end}")
                    else:
                        st.error("Link not found")
                
                if 'admin_edit_link_data' in st.session_state:
                    link = st.session_state.admin_edit_link_data
                    
                    st.divider()
                    st.markdown(f"### Editing Link {link['START_BUS_STOP_CODE']} → {link['END_BUS_STOP_CODE']}")
                    
                    with st.form("edit_link_form"):
                        col1, col2 = st.columns(2)
                        
                        with col1:
                            edit_fare_dist = st.number_input(
                                "Fare Distance (km)", 
                                min_value=0.0, 
                                format="%.2f", 
                                value=float(link.get('FARE_DISTANCE_KM') or 0),
                                key="admin_edit_fare"
                            )
                        
                        with col2:
                            edit_phys_dist = st.number_input(
                                "Physical Distance (km)", 
                                min_value=0.0, 
                                format="%.2f", 
                                value=float(link.get('PHYSICAL_DISTANCE_KM') or 0),
                                key="admin_edit_phys"
                            )
                        
                        st.divider()
                        
                        col1, col2 = st.columns(2)
                        with col1:
                            edit_link_effective = st.date_input("Effective Date", key="admin_edit_link_eff")
                        with col2:
                            edit_link_report = st.date_input("Report Date", value=get_next_report_date(), key="admin_edit_link_rep")
                        
                        edit_link_desc = st.text_input("Description of Change", value="Direct edit via Admin", key="admin_edit_link_desc")
                        
                        col1, col2 = st.columns(2)
                        with col1:
                            submitted = st.form_submit_button("💾 Save Changes (New Version)", type="primary")
                        with col2:
                            if st.form_submit_button("❌ Cancel"):
                                del st.session_state.admin_edit_link_data
                                st.rerun()
                        
                        if submitted:
                            ver_query = f"""
                            SELECT COALESCE(MAX(VERSION_NUM), 0) + 1 AS NEXT_VER
                            FROM {SCHEMA_PATH}.BUS_STOP_LINKS_HISTORY
                            WHERE START_BUS_STOP_CODE = {edit_link_start} AND END_BUS_STOP_CODE = {edit_link_end}
                            """
                            next_ver = session.sql(ver_query).collect()[0]['NEXT_VER']
                            
                            fare_sql = f"{edit_fare_dist:.2f}" if edit_fare_dist > 0 else "NULL"
                            
                            insert_sql = f"""
                            INSERT INTO {SCHEMA_PATH}.BUS_STOP_LINKS_HISTORY (
                                START_BUS_STOP_CODE, END_BUS_STOP_CODE,
                                EFFECTIVE_DATE, REPORT_DATE, VERSION_NUM,
                                FARE_DISTANCE_KM, PHYSICAL_DISTANCE_KM,
                                DESCRIPTION_OF_CHANGE, UPDATED_BY, UPDATED_TIMESTAMP
                            ) VALUES (
                                {edit_link_start}, {edit_link_end},
                                '{edit_link_effective}', '{edit_link_report}', {next_ver},
                                {fare_sql}, {edit_phys_dist:.2f},
                                '{safe_string(edit_link_desc)}',
                                '{user_id}', CURRENT_TIMESTAMP()
                            )
                            """
                            
                            success, err = execute_sql(insert_sql)
                            if success:
                                st.success(f"✅ Saved link {edit_link_start}-{edit_link_end} (Version {next_ver})")
                                del st.session_state.admin_edit_link_data
                            else:
                                st.error(f"Error: {err}")
        
        # =====================================================================
        # SERVICES ADMIN
        # =====================================================================
        elif admin_entity == "Services":
            st.subheader("🚌 Services - Direct Editor")
            
            tab_view, tab_add, tab_edit = st.tabs(["📋 View/Search", "➕ Add New", "✏️ Edit Existing"])
            
            # -----------------------------------------------------------------
            # VIEW/SEARCH TAB
            # -----------------------------------------------------------------
            with tab_view:
                col1, col2 = st.columns([3, 1])
                with col1:
                    search_service = st.text_input("🔍 Search Service Number", key="admin_search_service")
                with col2:
                    search_limit = st.number_input("Limit", min_value=10, max_value=500, value=100, key="admin_svc_limit")
                
                if search_service:
                    query = f"""
                    SELECT 
                        SERVICE_INTERNAL_ID, SERVICE_NUM, ACTUAL_SERVICE_NUM,
                        DIRECTION, VARIANT, OPERATOR_ID, PACKAGE_ID,
                        IS_SERVICE_ACTIVE, EFFECTIVE_DATE, REPORT_DATE, VERSION_NUM,
                        DESCRIPTION_OF_CHANGE
                    FROM {SCHEMA_PATH}.BUS_SERVICES_HISTORY
                    WHERE ACTUAL_SERVICE_NUM LIKE '%{search_service}%'
                       OR SERVICE_NUM::VARCHAR LIKE '%{search_service}%'
                    ORDER BY SERVICE_NUM, DIRECTION, VARIANT, REPORT_DATE DESC, VERSION_NUM DESC
                    LIMIT {search_limit}
                    """
                    df = session.sql(query).to_pandas()
                    
                    if df.empty:
                        st.info("No services found.")
                    else:
                        df['OPERATOR'] = df['OPERATOR_ID'].apply(format_operator)
                        st.caption(f"Found {len(df)} record(s)")
                        st.dataframe(
                            df, 
                            width='stretch', 
                            hide_index=True,
                            column_config={
                                "SERVICE_NUM": st.column_config.NumberColumn("Svc#", format="%d"),
                                "DIRECTION": st.column_config.NumberColumn("Dir", format="%d"),
                                "VARIANT": st.column_config.NumberColumn("Var", format="%d"),
                                "EFFECTIVE_DATE": st.column_config.DateColumn("Effective"),
                                "REPORT_DATE": st.column_config.DateColumn("Report"),
                                "VERSION_NUM": st.column_config.NumberColumn("Ver", format="%d"),
                            }
                        )
                else:
                    st.caption("Enter a service number to search.")
            
            # -----------------------------------------------------------------
            # ADD NEW TAB
            # -----------------------------------------------------------------
            with tab_add:
                st.caption("Add a new service record directly to the database.")
                
                with st.form("add_service_form"):
                    col1, col2 = st.columns(2)
                    
                    with col1:
                        new_svc_internal_id = st.text_input("Service Internal ID *", key="admin_new_svc_id", help="Unique identifier")
                        new_svc_num = st.number_input("Service Number *", min_value=1, key="admin_new_svc_num")
                        new_actual_svc_num = st.text_input("Actual Service Number *", key="admin_new_actual_svc", help="e.g., 54, 851e")
                        new_direction = st.selectbox("Direction *", options=[1, 2], key="admin_new_direction")
                    
                    with col2:
                        new_variant = st.number_input("Variant", min_value=1, value=1, key="admin_new_variant")
                        new_operator = st.selectbox("Operator *", options=list(OPERATOR_MAP.keys()), format_func=lambda x: OPERATOR_MAP[x], key="admin_new_operator")
                        new_package = st.number_input("Package ID", min_value=0, value=0, key="admin_new_package")
                        new_svc_active = st.checkbox("Is Active", value=True, key="admin_new_svc_active")
                    
                    st.divider()
                    
                    col1, col2 = st.columns(2)
                    with col1:
                        new_svc_effective = st.date_input("Effective Date *", key="admin_new_svc_eff")
                    with col2:
                        new_svc_report = st.date_input("Report Date *", value=get_next_report_date(), key="admin_new_svc_rep")
                    
                    new_svc_desc = st.text_input("Description of Change", value="Direct add via Admin", key="admin_new_svc_desc")
                    
                    submitted = st.form_submit_button("➕ Add Service Record", type="primary")
                    
                    if submitted:
                        if not new_svc_internal_id or not new_actual_svc_num:
                            st.error("Service Internal ID and Actual Service Number are required")
                        else:
                            ver_query = f"""
                            SELECT COALESCE(MAX(VERSION_NUM), 0) + 1 AS NEXT_VER
                            FROM {SCHEMA_PATH}.BUS_SERVICES_HISTORY
                            WHERE SERVICE_INTERNAL_ID = '{new_svc_internal_id}'
                            """
                            next_ver = session.sql(ver_query).collect()[0]['NEXT_VER']
                            
                            package_sql = new_package if new_package > 0 else 'NULL'
                            
                            insert_sql = f"""
                            INSERT INTO {SCHEMA_PATH}.BUS_SERVICES_HISTORY (
                                SERVICE_INTERNAL_ID, SERVICE_NUM, ACTUAL_SERVICE_NUM,
                                DIRECTION, VARIANT, OPERATOR_ID, PACKAGE_ID,
                                EFFECTIVE_DATE, REPORT_DATE, VERSION_NUM,
                                IS_SERVICE_ACTIVE, DESCRIPTION_OF_CHANGE,
                                UPDATED_BY, UPDATED_TIMESTAMP
                            ) VALUES (
                                '{safe_string(new_svc_internal_id)}', {new_svc_num}, '{safe_string(new_actual_svc_num)}',
                                {new_direction}, {new_variant}, {new_operator}, {package_sql},
                                '{new_svc_effective}', '{new_svc_report}', {next_ver},
                                {new_svc_active}, '{safe_string(new_svc_desc)}',
                                '{user_id}', CURRENT_TIMESTAMP()
                            )
                            """
                            
                            success, err = execute_sql(insert_sql)
                            if success:
                                st.success(f"✅ Added service {new_actual_svc_num} (Version {next_ver})")
                            else:
                                st.error(f"Error: {err}")
            
            # -----------------------------------------------------------------
            # EDIT EXISTING TAB
            # -----------------------------------------------------------------
            with tab_edit:
                st.caption("Load an existing service and create a new version with changes.")
                
                col1, col2 = st.columns([3, 1])
                with col1:
                    edit_svc_internal_id = st.text_input("Service Internal ID to Edit", key="admin_edit_svc_id")
                with col2:
                    st.write("")
                    st.write("")
                    load_svc_btn = st.button("🔍 Load", key="admin_load_svc")
                
                if load_svc_btn:
                    query = f"""
                    SELECT * FROM {SCHEMA_PATH}.BUS_SERVICES_HISTORY
                    WHERE SERVICE_INTERNAL_ID = '{edit_svc_internal_id}'
                    ORDER BY REPORT_DATE DESC, VERSION_NUM DESC
                    LIMIT 1
                    """
                    df = session.sql(query).to_pandas()
                    if not df.empty:
                        st.session_state.admin_edit_svc_data = df.iloc[0].to_dict()
                        st.success(f"Loaded service {edit_svc_internal_id}")
                    else:
                        st.error("Service not found")
                
                if 'admin_edit_svc_data' in st.session_state:
                    svc = st.session_state.admin_edit_svc_data
                    
                    st.divider()
                    st.markdown(f"### Editing Service {svc['ACTUAL_SERVICE_NUM']} Dir {svc['DIRECTION']}")
                    
                    with st.form("edit_service_form"):
                        col1, col2 = st.columns(2)
                        
                        with col1:
                            edit_actual_svc = st.text_input("Actual Service Number", value=svc.get('ACTUAL_SERVICE_NUM', ''), key="admin_edit_actual_svc")
                            edit_svc_direction = st.selectbox("Direction", options=[1, 2], index=int(svc.get('DIRECTION', 1)) - 1, key="admin_edit_direction")
                            edit_variant = st.number_input("Variant", value=int(svc.get('VARIANT', 1)), key="admin_edit_variant")
                        
                        with col2:
                            operator_keys = list(OPERATOR_MAP.keys())
                            current_op = svc.get('OPERATOR_ID', 16)
                            op_index = operator_keys.index(current_op) if current_op in operator_keys else 0
                            
                            edit_operator = st.selectbox(
                                "Operator", 
                                options=operator_keys, 
                                format_func=lambda x: OPERATOR_MAP[x],
                                index=op_index,
                                key="admin_edit_operator"
                            )
                            edit_package = st.number_input("Package ID", value=int(svc.get('PACKAGE_ID') or 0), key="admin_edit_package")
                            edit_svc_active = st.checkbox("Is Active", value=bool(svc.get('IS_SERVICE_ACTIVE')), key="admin_edit_svc_active")
                        
                        st.divider()
                        
                        col1, col2 = st.columns(2)
                        with col1:
                            edit_svc_effective = st.date_input("Effective Date", key="admin_edit_svc_eff")
                        with col2:
                            edit_svc_report = st.date_input("Report Date", value=get_next_report_date(), key="admin_edit_svc_rep")
                        
                        edit_svc_desc = st.text_input("Description of Change", value="Direct edit via Admin", key="admin_edit_svc_desc")
                        
                        col1, col2 = st.columns(2)
                        with col1:
                            submitted = st.form_submit_button("💾 Save Changes (New Version)", type="primary")
                        with col2:
                            if st.form_submit_button("❌ Cancel"):
                                del st.session_state.admin_edit_svc_data
                                st.rerun()
                        
                        if submitted:
                            ver_query = f"""
                            SELECT COALESCE(MAX(VERSION_NUM), 0) + 1 AS NEXT_VER
                            FROM {SCHEMA_PATH}.BUS_SERVICES_HISTORY
                            WHERE SERVICE_INTERNAL_ID = '{edit_svc_internal_id}'
                            """
                            next_ver = session.sql(ver_query).collect()[0]['NEXT_VER']
                            
                            package_sql = edit_package if edit_package > 0 else 'NULL'
                            
                            insert_sql = f"""
                            INSERT INTO {SCHEMA_PATH}.BUS_SERVICES_HISTORY (
                                SERVICE_INTERNAL_ID, SERVICE_NUM, ACTUAL_SERVICE_NUM,
                                DIRECTION, VARIANT, OPERATOR_ID, PACKAGE_ID,
                                EFFECTIVE_DATE, REPORT_DATE, VERSION_NUM,
                                IS_SERVICE_ACTIVE, DESCRIPTION_OF_CHANGE,
                                UPDATED_BY, UPDATED_TIMESTAMP
                            ) VALUES (
                                '{safe_string(edit_svc_internal_id)}', {svc['SERVICE_NUM']}, '{safe_string(edit_actual_svc)}',
                                {edit_svc_direction}, {edit_variant}, {edit_operator}, {package_sql},
                                '{edit_svc_effective}', '{edit_svc_report}', {next_ver},
                                {edit_svc_active}, '{safe_string(edit_svc_desc)}',
                                '{user_id}', CURRENT_TIMESTAMP()
                            )
                            """
                            
                            success, err = execute_sql(insert_sql)
                            if success:
                                st.success(f"✅ Saved service {edit_actual_svc} (Version {next_ver})")
                                del st.session_state.admin_edit_svc_data
                            else:
                                st.error(f"Error: {err}")
        
        # =====================================================================
        # ROUTES ADMIN
        # =====================================================================
        elif admin_entity == "Routes":
            st.subheader("🛤️ Routes - Direct Editor")
            
            tab_view, tab_bulk, tab_deactivate = st.tabs(["📋 View/Edit", "📤 Bulk Upload", "🗑️ Deactivate Stops"])
            
            # -----------------------------------------------------------------
            # VIEW/EDIT TAB
            # -----------------------------------------------------------------
            with tab_view:
                st.caption("View and edit service routes.")
                
                col1, col2, col3 = st.columns([2, 1, 1])
                with col1:
                    route_svc_num = st.text_input("Service Number", key="admin_route_svc_num")
                with col2:
                    route_direction = st.selectbox("Direction", options=[1, 2], key="admin_route_direction")
                with col3:
                    st.write("")
                    st.write("")
                    load_route_btn = st.button("🔍 Load Route", key="admin_load_route")
                
                if load_route_btn:
                    svc = get_service_by_number_direction(route_svc_num, route_direction, get_next_report_date())
                    if svc is not None and not svc.empty:
                        svc_id = svc.iloc[0]['SERVICE_INTERNAL_ID']
                        route = get_service_route(svc_id, get_next_report_date())
                        st.session_state.admin_route_svc_id = svc_id
                        st.session_state.admin_route_data = route
                        st.session_state.admin_route_svc_num = route_svc_num
                        st.success(f"Loaded route for {route_svc_num} Dir {route_direction}")
                    else:
                        st.error("Service not found")
                
                if 'admin_route_data' in st.session_state:
                    route = st.session_state.admin_route_data
                    svc_id = st.session_state.admin_route_svc_id
                    
                    st.divider()
                    st.markdown(f"### Route: {st.session_state.admin_route_svc_num} ({len(route)} stops)")
                    
                    # Editable route
                    route_edit_df = route[['SEQUENCE_NUM', 'BUS_STOP_CODE', 'BUS_STOP_NAME', 'ROAD_NAME', 'FARE_STAGE']].copy()
                    route_edit_df.columns = ['Sequence', 'Stop Code', 'Stop Name', 'Road', 'Fare Stage']
                    
                    edited_route = st.data_editor(
                        route_edit_df,
                        num_rows="dynamic",
                        width='stretch',
                        key="admin_route_editor",
                        column_config={
                            "Sequence": st.column_config.NumberColumn(format="%d"),
                            "Stop Code": st.column_config.NumberColumn(format="%d"),
                            "Fare Stage": st.column_config.NumberColumn(format="%d")
                        }
                    )
                    
                    st.divider()
                    
                    col1, col2 = st.columns(2)
                    with col1:
                        route_effective = st.date_input("Effective Date", key="admin_route_eff")
                    with col2:
                        route_report = st.date_input("Report Date", value=get_next_report_date(), key="admin_route_rep")
                    
                    route_desc = st.text_input("Description of Change", value="Route update via Admin", key="admin_route_desc")
                    
                    if st.button("💾 Save Route", type="primary", key="admin_save_route"):
                        errors = []
                        count = 0
                        
                        for _, row in edited_route.iterrows():
                            if pd.isna(row['Sequence']) or pd.isna(row['Stop Code']):
                                continue
                            
                            seq = int(row['Sequence'])
                            stop_code = int(row['Stop Code'])
                            fare_stage = int(row['Fare Stage']) if pd.notna(row['Fare Stage']) else 1
                            
                            insert_sql = f"""
                            INSERT INTO {SCHEMA_PATH}.SERVICE_ROUTE_HISTORY (
                                SERVICE_INTERNAL_ID, SEQUENCE_NUM, BUS_STOP_CODE,
                                FARE_STAGE, ACTIVE_FLAG,
                                EFFECTIVE_DATE, REPORT_DATE,
                                DESCRIPTION_OF_CHANGE, UPDATED_BY, UPDATED_TIMESTAMP
                            ) VALUES (
                                '{svc_id}', {seq}, {stop_code},
                                {fare_stage}, TRUE,
                                '{route_effective}', '{route_report}',
                                '{safe_string(route_desc)}',
                                '{user_id}', CURRENT_TIMESTAMP()
                            )
                            """
                            
                            success, err = execute_sql(insert_sql)
                            if success:
                                count += 1
                            else:
                                errors.append(f"Seq {seq}: {err}")
                        
                        if errors:
                            st.error(f"Saved {count} records with {len(errors)} errors:")
                            for e in errors[:5]:
                                st.write(f"- {e}")
                        else:
                            st.success(f"✅ Saved {count} route records")
            
            # -----------------------------------------------------------------
            # BULK UPLOAD TAB
            # -----------------------------------------------------------------
            with tab_bulk:
                st.caption("Bulk upload route data. Paste from Excel/CSV.")
                
                bulk_svc_id = st.text_input("Service Internal ID *", key="admin_bulk_svc_id")
                
                col1, col2 = st.columns(2)
                with col1:
                    bulk_effective = st.date_input("Effective Date *", key="admin_bulk_eff")
                with col2:
                    bulk_report = st.date_input("Report Date *", value=get_next_report_date(), key="admin_bulk_rep")
                
                bulk_desc = st.text_input("Description", value="Bulk route upload via Admin", key="admin_bulk_desc")
                
                st.markdown("**Paste route data (Sequence, Stop Code, Fare Stage):**")
                
                bulk_df = st.data_editor(
                    pd.DataFrame({
                        'Sequence': pd.Series(dtype='int64'),
                        'Stop Code': pd.Series(dtype='int64'),
                        'Fare Stage': pd.Series(dtype='int64')
                    }),
                    num_rows="dynamic",
                    width='stretch',
                    key="admin_bulk_route_editor",
                    column_config={
                        "Sequence": st.column_config.NumberColumn(format="%d"),
                        "Stop Code": st.column_config.NumberColumn(format="%d"),
                        "Fare Stage": st.column_config.NumberColumn(format="%d", default=1)
                    }
                )
                
                if st.button("📤 Upload Route", type="primary", key="admin_bulk_upload"):
                    if not bulk_svc_id:
                        st.error("Service Internal ID required")
                    elif bulk_df.empty or bulk_df['Stop Code'].isna().all():
                        st.error("No route data")
                    else:
                        errors = []
                        count = 0
                        
                        for _, row in bulk_df.iterrows():
                            if pd.isna(row['Sequence']) or pd.isna(row['Stop Code']):
                                continue
                            
                            seq = int(row['Sequence'])
                            stop_code = int(row['Stop Code'])
                            fare_stage = int(row['Fare Stage']) if pd.notna(row['Fare Stage']) else 1
                            
                            insert_sql = f"""
                            INSERT INTO {SCHEMA_PATH}.SERVICE_ROUTE_HISTORY (
                                SERVICE_INTERNAL_ID, SEQUENCE_NUM, BUS_STOP_CODE,
                                FARE_STAGE, ACTIVE_FLAG,
                                EFFECTIVE_DATE, REPORT_DATE,
                                DESCRIPTION_OF_CHANGE, UPDATED_BY, UPDATED_TIMESTAMP
                            ) VALUES (
                                '{safe_string(bulk_svc_id)}', {seq}, {stop_code},
                                {fare_stage}, TRUE,
                                '{bulk_effective}', '{bulk_report}',
                                '{safe_string(bulk_desc)}',
                                '{user_id}', CURRENT_TIMESTAMP()
                            )
                            """
                            
                            success, err = execute_sql(insert_sql)
                            if success:
                                count += 1
                            else:
                                errors.append(f"Seq {seq}: {err}")
                        
                        if errors:
                            st.error(f"Uploaded {count} records with {len(errors)} errors:")
                            for e in errors[:5]:
                                st.write(f"- {e}")
                        else:
                            st.success(f"✅ Uploaded {count} route records")
            
            # -----------------------------------------------------------------
            # DEACTIVATE STOPS TAB
            # -----------------------------------------------------------------
            with tab_deactivate:
                st.caption("Deactivate stops from a route (set ACTIVE_FLAG = FALSE).")
                
                deact_svc_id = st.text_input("Service Internal ID *", key="admin_deact_svc_id")
                
                col1, col2 = st.columns(2)
                with col1:
                    deact_effective = st.date_input("Effective Date *", key="admin_deact_eff")
                with col2:
                    deact_report = st.date_input("Report Date *", value=get_next_report_date(), key="admin_deact_rep")
                
                deact_sequences = st.text_input("Sequence Numbers to Deactivate", key="admin_deact_seq", help="Comma-separated, e.g., 5, 6, 7")
                deact_desc = st.text_input("Description", value="Stop deactivation via Admin", key="admin_deact_desc")
                
                if st.button("🗑️ Deactivate Stops", type="primary", key="admin_deact_btn"):
                    if not deact_svc_id or not deact_sequences:
                        st.error("Service ID and Sequence Numbers required")
                    else:
                        try:
                            sequences = [int(s.strip()) for s in deact_sequences.split(',')]
                            errors = []
                            count = 0
                            
                            for seq in sequences:
                                insert_sql = f"""
                                INSERT INTO {SCHEMA_PATH}.SERVICE_ROUTE_HISTORY (
                                    SERVICE_INTERNAL_ID, SEQUENCE_NUM, BUS_STOP_CODE,
                                    FARE_STAGE, ACTIVE_FLAG,
                                    EFFECTIVE_DATE, REPORT_DATE,
                                    DESCRIPTION_OF_CHANGE, UPDATED_BY, UPDATED_TIMESTAMP
                                )
                                SELECT 
                                    SERVICE_INTERNAL_ID, SEQUENCE_NUM, BUS_STOP_CODE,
                                    FARE_STAGE, FALSE,
                                    '{deact_effective}', '{deact_report}',
                                    '{safe_string(deact_desc)}',
                                    '{user_id}', CURRENT_TIMESTAMP()
                                FROM {SCHEMA_PATH}.SERVICE_ROUTE_HISTORY
                                WHERE SERVICE_INTERNAL_ID = '{deact_svc_id}'
                                AND SEQUENCE_NUM = {seq}
                                AND REPORT_DATE <= '{deact_report}'
                                QUALIFY ROW_NUMBER() OVER (PARTITION BY SEQUENCE_NUM ORDER BY REPORT_DATE DESC) = 1
                                """
                                
                                success, err = execute_sql(insert_sql)
                                if success:
                                    count += 1
                                else:
                                    errors.append(f"Seq {seq}: {err}")
                            
                            if errors:
                                st.error(f"Deactivated {count} with {len(errors)} errors:")
                                for e in errors:
                                    st.write(f"- {e}")
                            else:
                                st.success(f"✅ Deactivated {count} stop(s)")
                        
                        except ValueError:
                            st.error("Invalid sequence numbers format")
        
        # =====================================================================
        # SERVICE TIMINGS ADMIN
        # =====================================================================
        elif admin_entity == "Service Timings":
            st.subheader("⏰ Service Timings - Direct Editor")
    
            tab_add, tab_edit, tab_bulk = st.tabs(["➕ Add New", "✏️ Edit Existing", "📤 Bulk Upload"])
            
            # -----------------------------------------------------------------
            # ADD NEW TAB
            # -----------------------------------------------------------------
            with tab_add:
                st.caption("Add timing data for a service.")
                
                # Service selection
                col1, col2 = st.columns(2)
                with col1:
                    add_timing_svc_num = st.text_input("Service Number", key="admin_add_timing_svc")
                with col2:
                    add_timing_direction = st.selectbox("Direction", options=[1, 2], key="admin_add_timing_dir")
                
                # Find service
                if add_timing_svc_num:
                    svc = get_service_by_number_direction(add_timing_svc_num, add_timing_direction, get_next_report_date())
                    if svc is not None and not svc.empty:
                        svc_id = svc.iloc[0]['SERVICE_INTERNAL_ID']
                        st.success(f"Found: {add_timing_svc_num} Dir {add_timing_direction} (ID: {svc_id})")
                        
                        st.divider()
                        
                        # Day type selection
                        add_day_type = st.selectbox(
                            "Day Type",
                            options=list(DAY_TYPES.keys()),
                            format_func=lambda x: DAY_TYPES[x],
                            key="admin_add_timing_day"
                        )
                        
                        st.divider()
                        
                        # First/Last bus
                        col1, col2 = st.columns(2)
                        with col1:
                            add_first_bus = st.text_input("First Bus (HH:MM)", placeholder="05:30", key="admin_add_first")
                        with col2:
                            add_last_bus = st.text_input("Last Bus (HH:MM)", placeholder="23:45", key="admin_add_last")
                        
                        st.divider()
                        st.markdown("**Headway (Frequency in minutes)**")
                        
                        # AM Peak
                        st.caption("🌅 AM Peak (06:30 - 08:30)")
                        col1, col2 = st.columns(2)
                        with col1:
                            add_am_peak_min = st.number_input("Min", min_value=1, max_value=60, value=8, key="admin_add_am_peak_min")
                        with col2:
                            add_am_peak_max = st.number_input("Max", min_value=1, max_value=60, value=12, key="admin_add_am_peak_max")
                        
                        # AM Off-Peak
                        st.caption("☀️ AM Off-Peak (08:31 - 16:59)")
                        col1, col2 = st.columns(2)
                        with col1:
                            add_am_off_min = st.number_input("Min", min_value=1, max_value=60, value=10, key="admin_add_am_off_min")
                        with col2:
                            add_am_off_max = st.number_input("Max", min_value=1, max_value=60, value=15, key="admin_add_am_off_max")
                        
                        # PM Off-Peak
                        st.caption("🌙 PM Off-Peak (After 19:00)")
                        col1, col2 = st.columns(2)
                        with col1:
                            add_pm_off_min = st.number_input("Min", min_value=1, max_value=60, value=10, key="admin_add_pm_off_min")
                        with col2:
                            add_pm_off_max = st.number_input("Max", min_value=1, max_value=60, value=15, key="admin_add_pm_off_max")
                        
                        # PM Peak
                        st.caption("🌆 PM Peak (17:00 - 19:00)")
                        col1, col2 = st.columns(2)
                        with col1:
                            add_pm_peak_min = st.number_input("Min", min_value=1, max_value=60, value=8, key="admin_add_pm_peak_min")
                        with col2:
                            add_pm_peak_max = st.number_input("Max", min_value=1, max_value=60, value=12, key="admin_add_pm_peak_max")
                        
                        st.divider()
                        
                        # Dates
                        col1, col2 = st.columns(2)
                        with col1:
                            add_timing_effective = st.date_input("Effective Date", key="admin_add_timing_eff")
                        with col2:
                            add_timing_report = st.date_input("Report Date", value=get_next_report_date(), key="admin_add_timing_rep")
                        
                        add_timing_desc = st.text_input("Description", value="Timing update via Admin", key="admin_add_timing_desc")
                        
                        if st.button("➕ Add Timing Record", type="primary", key="admin_add_timing_btn"):
                            # Validate time format
                            time_pattern = re.compile(r'^([01]?[0-9]|2[0-3]):[0-5][0-9]')
                            
                            if add_first_bus and not time_pattern.match(add_first_bus):
                                st.error("Invalid First Bus time format. Use HH:MM")
                            elif add_last_bus and not time_pattern.match(add_last_bus):
                                st.error("Invalid Last Bus time format. Use HH:MM")
                            else:
                                # Get next version
                                ver_query = f"""
                                SELECT COALESCE(MAX(VERSION_NUM), 0) + 1 AS NEXT_VER
                                FROM {SCHEMA_PATH}.SERVICE_TIMINGS_HISTORY
                                WHERE SERVICE_INTERNAL_ID = '{svc_id}'
                                AND DAY_TYPE = '{add_day_type}'
                                AND EFFECTIVE_DATE = '{add_timing_effective}'
                                """
                                next_ver = session.sql(ver_query).collect()[0]['NEXT_VER']
                                
                                first_sql = f"'{add_first_bus}'" if add_first_bus else "NULL"
                                last_sql = f"'{add_last_bus}'" if add_last_bus else "NULL"
                                
                                insert_sql = f"""
                                INSERT INTO {SCHEMA_PATH}.SERVICE_TIMINGS_HISTORY (
                                    SERVICE_INTERNAL_ID, DAY_TYPE,
                                    FIRST_BUS_TIME, LAST_BUS_TIME,
                                    AM_PEAK_HEADWAY_MIN, AM_PEAK_HEADWAY_MAX,
                                    AM_OFF_PEAK_HEADWAY_MIN, AM_OFF_PEAK_HEADWAY_MAX,
                                    PM_PEAK_HEADWAY_MIN, PM_PEAK_HEADWAY_MAX,
                                    PM_OFF_PEAK_HEADWAY_MIN, PM_OFF_PEAK_HEADWAY_MAX,
                                    EFFECTIVE_DATE, REPORT_DATE, VERSION_NUM,
                                    DESCRIPTION_OF_CHANGE, UPDATED_BY, UPDATED_TIMESTAMP
                                ) VALUES (
                                    '{svc_id}', '{add_day_type}',
                                    {first_sql}, {last_sql},
                                    {add_am_peak_min}, {add_am_peak_max},
                                    {add_am_off_min}, {add_am_off_max},
                                    {add_pm_peak_min}, {add_pm_peak_max},
                                    {add_pm_off_min}, {add_pm_off_max},
                                    '{add_timing_effective}', '{add_timing_report}', {next_ver},
                                    '{safe_string(add_timing_desc)}',
                                    '{user_id}', CURRENT_TIMESTAMP()
                                )
                                """
                                
                                success, err = execute_sql(insert_sql)
                                if success:
                                    st.success(f"✅ Added timing for {add_timing_svc_num} Dir {add_timing_direction} ({add_day_type})")
                                else:
                                    st.error(f"Error: {err}")
                    else:
                        st.warning("Service not found")
            
            # -----------------------------------------------------------------
            # EDIT EXISTING TAB
            # -----------------------------------------------------------------
            with tab_edit:
                st.caption("Edit existing timing data.")
                
                # Service selection
                col1, col2 = st.columns(2)
                with col1:
                    edit_timing_svc_num = st.text_input("Service Number", key="admin_edit_timing_svc")
                with col2:
                    edit_timing_direction = st.selectbox("Direction", options=[1, 2], key="admin_edit_timing_dir")
                
                if st.button("🔍 Load Timings", key="admin_load_timings"):
                    svc = get_service_by_number_direction(edit_timing_svc_num, edit_timing_direction, get_next_report_date())
                    if svc is not None and not svc.empty:
                        svc_id = svc.iloc[0]['SERVICE_INTERNAL_ID']
                        timings = get_service_timings(svc_id, get_next_report_date())
                        st.session_state.admin_edit_timing_svc_id = svc_id
                        st.session_state.admin_edit_timing_data = timings
                        st.session_state.admin_edit_timing_svc_num = edit_timing_svc_num
                        st.success(f"Loaded timings for {edit_timing_svc_num} Dir {edit_timing_direction}")
                    else:
                        st.error("Service not found")
                
                if 'admin_edit_timing_data' in st.session_state:
                    svc_id = st.session_state.admin_edit_timing_svc_id
                    timings = st.session_state.admin_edit_timing_data
                    
                    st.divider()
                    st.markdown(f"### Editing Timings: {st.session_state.admin_edit_timing_svc_num}")
                    
                    if timings.empty:
                        st.info("No existing timing data. Use 'Add New' tab to create.")
                    else:
                        # Select day type to edit
                        edit_day_type = st.selectbox(
                            "Select Day Type to Edit",
                            options=timings['DAY_TYPE'].tolist(),
                            format_func=lambda x: DAY_TYPES.get(x, x),
                            key="admin_edit_timing_day_select"
                        )
                        
                        # Get current values
                        current = timings[timings['DAY_TYPE'] == edit_day_type].iloc[0]
                        
                        st.divider()
                        
                        with st.form("edit_timing_form"):
                            # First/Last bus
                            col1, col2 = st.columns(2)
                            with col1:
                                edit_first_bus = st.text_input(
                                    "First Bus (HH:MM)", 
                                    value=current['FIRST_BUS_TIME'] or '',
                                    key="admin_edit_first"
                                )
                            with col2:
                                edit_last_bus = st.text_input(
                                    "Last Bus (HH:MM)", 
                                    value=current['LAST_BUS_TIME'] or '',
                                    key="admin_edit_last"
                                )
                            
                            st.divider()
                            st.markdown("**Headway (Frequency in minutes)**")
                            
                            # AM Peak
                            st.caption("🌅 AM Peak (06:30 - 08:30)")
                            col1, col2 = st.columns(2)
                            with col1:
                                edit_am_peak_min = st.number_input(
                                    "Min", min_value=1, max_value=60, 
                                    value=int(current['AM_PEAK_HEADWAY_MIN'] or 8),
                                    key="admin_edit_am_peak_min"
                                )
                            with col2:
                                edit_am_peak_max = st.number_input(
                                    "Max", min_value=1, max_value=60, 
                                    value=int(current['AM_PEAK_HEADWAY_MAX'] or 12),
                                    key="admin_edit_am_peak_max"
                                )
                            
                            # AM Off-Peak
                            st.caption("☀️ AM Off-Peak (08:31 - 16:59)")
                            col1, col2 = st.columns(2)
                            with col1:
                                edit_am_off_min = st.number_input(
                                    "Min", min_value=1, max_value=60, 
                                    value=int(current['AM_OFF_PEAK_HEADWAY_MIN'] or 10),
                                    key="admin_edit_am_off_min"
                                )
                            with col2:
                                edit_am_off_max = st.number_input(
                                    "Max", min_value=1, max_value=60, 
                                    value=int(current['AM_OFF_PEAK_HEADWAY_MAX'] or 15),
                                    key="admin_edit_am_off_max"
                                )
                            
                            # PM Off-Peak
                            st.caption("🌙 PM Off-Peak (After 19:00)")
                            col1, col2 = st.columns(2)
                            with col1:
                                edit_pm_off_min = st.number_input(
                                    "Min", min_value=1, max_value=60, 
                                    value=int(current['PM_OFF_PEAK_HEADWAY_MIN'] or 10),
                                    key="admin_edit_pm_off_min"
                                )
                            with col2:
                                edit_pm_off_max = st.number_input(
                                    "Max", min_value=1, max_value=60, 
                                    value=int(current['PM_OFF_PEAK_HEADWAY_MAX'] or 15),
                                    key="admin_edit_pm_off_max"
                                )
                            
                            # PM Peak
                            st.caption("🌆 PM Peak (17:00 - 19:00)")
                            col1, col2 = st.columns(2)
                            with col1:
                                edit_pm_peak_min = st.number_input(
                                    "Min", min_value=1, max_value=60, 
                                    value=int(current['PM_PEAK_HEADWAY_MIN'] or 8),
                                    key="admin_edit_pm_peak_min"
                                )
                            with col2:
                                edit_pm_peak_max = st.number_input(
                                    "Max", min_value=1, max_value=60, 
                                    value=int(current['PM_PEAK_HEADWAY_MAX'] or 12),
                                    key="admin_edit_pm_peak_max"
                                )
                            
                            st.divider()
                            
                            # Dates
                            col1, col2 = st.columns(2)
                            with col1:
                                edit_timing_effective = st.date_input("Effective Date", key="admin_edit_timing_eff")
                            with col2:
                                edit_timing_report = st.date_input("Report Date", value=get_next_report_date(), key="admin_edit_timing_rep")
                            
                            edit_timing_desc = st.text_input("Description", value="Timing update via Admin", key="admin_edit_timing_desc")
                            
                            col1, col2 = st.columns(2)
                            with col1:
                                submitted = st.form_submit_button("💾 Save Changes (New Version)", type="primary")
                            with col2:
                                if st.form_submit_button("❌ Cancel"):
                                    del st.session_state.admin_edit_timing_data
                                    del st.session_state.admin_edit_timing_svc_id
                                    st.rerun()
                            
                            if submitted:
                                time_pattern = re.compile(r'^([01]?[0-9]|2[0-3]):[0-5][0-9]')
                                
                                if edit_first_bus and not time_pattern.match(edit_first_bus):
                                    st.error("Invalid First Bus time format. Use HH:MM")
                                elif edit_last_bus and not time_pattern.match(edit_last_bus):
                                    st.error("Invalid Last Bus time format. Use HH:MM")
                                else:
                                    # Get next version
                                    ver_query = f"""
                                    SELECT COALESCE(MAX(VERSION_NUM), 0) + 1 AS NEXT_VER
                                    FROM {SCHEMA_PATH}.SERVICE_TIMINGS_HISTORY
                                    WHERE SERVICE_INTERNAL_ID = '{svc_id}'
                                    AND DAY_TYPE = '{edit_day_type}'
                                    AND EFFECTIVE_DATE = '{edit_timing_effective}'
                                    """
                                    next_ver = session.sql(ver_query).collect()[0]['NEXT_VER']
                                    
                                    first_sql = f"'{edit_first_bus}'" if edit_first_bus else "NULL"
                                    last_sql = f"'{edit_last_bus}'" if edit_last_bus else "NULL"
                                    
                                    insert_sql = f"""
                                    INSERT INTO {SCHEMA_PATH}.SERVICE_TIMINGS_HISTORY (
                                        SERVICE_INTERNAL_ID, DAY_TYPE,
                                        FIRST_BUS_TIME, LAST_BUS_TIME,
                                        AM_PEAK_HEADWAY_MIN, AM_PEAK_HEADWAY_MAX,
                                        AM_OFF_PEAK_HEADWAY_MIN, AM_OFF_PEAK_HEADWAY_MAX,
                                        PM_PEAK_HEADWAY_MIN, PM_PEAK_HEADWAY_MAX,
                                        PM_OFF_PEAK_HEADWAY_MIN, PM_OFF_PEAK_HEADWAY_MAX,
                                        EFFECTIVE_DATE, REPORT_DATE, VERSION_NUM,
                                        DESCRIPTION_OF_CHANGE, UPDATED_BY, UPDATED_TIMESTAMP
                                    ) VALUES (
                                        '{svc_id}', '{edit_day_type}',
                                        {first_sql}, {last_sql},
                                        {edit_am_peak_min}, {edit_am_peak_max},
                                        {edit_am_off_min}, {edit_am_off_max},
                                        {edit_pm_peak_min}, {edit_pm_peak_max},
                                        {edit_pm_off_min}, {edit_pm_off_max},
                                        '{edit_timing_effective}', '{edit_timing_report}', {next_ver},
                                        '{safe_string(edit_timing_desc)}',
                                        '{user_id}', CURRENT_TIMESTAMP()
                                    )
                                    """
                                    
                                    success, err = execute_sql(insert_sql)
                                    if success:
                                        st.success(f"✅ Saved timing update (Version {next_ver})")
                                        del st.session_state.admin_edit_timing_data
                                    else:
                                        st.error(f"Error: {err}")

            # -----------------------------------------------------------------
            # BULK UPLOAD TAB
            # -----------------------------------------------------------------
            with tab_bulk:
                st.caption("Bulk upload timing data from a table.")
                
                st.markdown("""
                **Expected columns:**
                - Service Number
                - Direction (1 or 2)
                - Day Type (WEEKDAY, SATURDAY, SUNDAY_PH)
                - First Bus (HH:MM)
                - Last Bus (HH:MM)
                - AM Peak Min/Max, AM Off-Peak Min/Max
                - PM Peak Min/Max, PM Off-Peak Min/Max
                """)
                
                col1, col2 = st.columns(2)
                with col1:
                    bulk_timing_effective = st.date_input("Effective Date", key="admin_bulk_timing_eff")
                with col2:
                    bulk_timing_report = st.date_input("Report Date", value=get_next_report_date(), key="admin_bulk_timing_rep")
                
                bulk_timing_desc = st.text_input("Description", value="Bulk timing upload via Admin", key="admin_bulk_timing_desc")
                
                # Data editor for bulk input
                bulk_timing_df = st.data_editor(
                    pd.DataFrame({
                        'Service': pd.Series(dtype='str'),
                        'Dir': pd.Series(dtype='int64'),
                        'Day Type': pd.Series(dtype='str'),
                        'First': pd.Series(dtype='str'),
                        'Last': pd.Series(dtype='str'),
                        'AM Pk Min': pd.Series(dtype='int64'),
                        'AM Pk Max': pd.Series(dtype='int64'),
                        'AM Off Min': pd.Series(dtype='int64'),
                        'AM Off Max': pd.Series(dtype='int64'),
                        'PM Off Min': pd.Series(dtype='int64'),
                        'PM Off Max': pd.Series(dtype='int64'),
                        'PM Pk Min': pd.Series(dtype='int64'),
                        'PM Pk Max': pd.Series(dtype='int64')
                    }),
                    num_rows="dynamic",
                    width='stretch',
                    key="admin_bulk_timing_editor",
                    column_config={
                        "Service": st.column_config.TextColumn(required=True),
                        "Dir": st.column_config.SelectboxColumn(options=[1, 2], required=True),
                        "Day Type": st.column_config.SelectboxColumn(options=list(DAY_TYPES.keys()), required=True),
                        "First": st.column_config.TextColumn(help="HH:MM"),
                        "Last": st.column_config.TextColumn(help="HH:MM"),
                        "AM Pk Min": st.column_config.NumberColumn(min_value=1, max_value=60),
                        "AM Pk Max": st.column_config.NumberColumn(min_value=1, max_value=60),
                        "AM Off Min": st.column_config.NumberColumn(min_value=1, max_value=60),
                        "AM Off Max": st.column_config.NumberColumn(min_value=1, max_value=60),
                        "PM Off Min": st.column_config.NumberColumn(min_value=1, max_value=60),
                        "PM Off Max": st.column_config.NumberColumn(min_value=1, max_value=60),
                        "PM Pk Min": st.column_config.NumberColumn(min_value=1, max_value=60),
                        "PM Pk Max": st.column_config.NumberColumn(min_value=1, max_value=60)
                    }
                )
                
                if st.button("📤 Upload Timings", type="primary", key="admin_bulk_timing_upload"):
                    if bulk_timing_df.empty or bulk_timing_df['Service'].isna().all():
                        st.error("No data to upload")
                    else:
                        errors = []
                        count = 0
                        
                        for idx, row in bulk_timing_df.iterrows():
                            if pd.isna(row['Service']) or pd.isna(row['Direction']) or pd.isna(row['Day Type']):
                                continue
                            
                            # Find service
                            svc = get_service_by_number_direction(str(row['Service']), int(row['Direction']), get_next_report_date())
                            if svc is None or svc.empty:
                                errors.append(f"Row {idx + 1}: Service {row['Service']} Dir {row['Direction']} not found")
                                continue
                            
                            svc_id = svc.iloc[0]['SERVICE_INTERNAL_ID']
                            day_type = row['Day Type']
                            
                            # Get next version
                            ver_query = f"""
                            SELECT COALESCE(MAX(VERSION_NUM), 0) + 1 AS NEXT_VER
                            FROM {SCHEMA_PATH}.SERVICE_TIMINGS_HISTORY
                            WHERE SERVICE_INTERNAL_ID = '{svc_id}'
                            AND DAY_TYPE = '{day_type}'
                            AND EFFECTIVE_DATE = '{bulk_timing_effective}'
                            """
                            next_ver = session.sql(ver_query).collect()[0]['NEXT_VER']
                            
                            # Build SQL
                            first_sql = f"'{row['First Bus']}'" if pd.notna(row['First Bus']) and row['First Bus'] else "NULL"
                            last_sql = f"'{row['Last Bus']}'" if pd.notna(row['Last Bus']) and row['Last Bus'] else "NULL"
                            
                            am_pk_min = int(row['AM Pk Min']) if pd.notna(row['AM Pk Min']) else "NULL"
                            am_pk_max = int(row['AM Pk Max']) if pd.notna(row['AM Pk Max']) else "NULL"
                            am_off_min = int(row['AM Off Min']) if pd.notna(row['AM Off Min']) else "NULL"
                            am_off_max = int(row['AM Off Max']) if pd.notna(row['AM Off Max']) else "NULL"
                            pm_off_min = int(row['PM Off Min']) if pd.notna(row['PM Off Min']) else "NULL"
                            pm_off_max = int(row['PM Off Max']) if pd.notna(row['PM Off Max']) else "NULL"
                            pm_pk_min = int(row['PM Pk Min']) if pd.notna(row['PM Pk Min']) else "NULL"
                            pm_pk_max = int(row['PM Pk Max']) if pd.notna(row['PM Pk Max']) else "NULL"
                            
                            insert_sql = f"""
                            INSERT INTO {SCHEMA_PATH}.SERVICE_TIMINGS_HISTORY (
                                SERVICE_INTERNAL_ID, DAY_TYPE,
                                FIRST_BUS_TIME, LAST_BUS_TIME,
                                AM_PEAK_HEADWAY_MIN, AM_PEAK_HEADWAY_MAX,
                                AM_OFF_PEAK_HEADWAY_MIN, AM_OFF_PEAK_HEADWAY_MAX,
                                PM_PEAK_HEADWAY_MIN, PM_PEAK_HEADWAY_MAX,
                                PM_OFF_PEAK_HEADWAY_MIN, PM_OFF_PEAK_HEADWAY_MAX,
                                EFFECTIVE_DATE, REPORT_DATE, VERSION_NUM,
                                DESCRIPTION_OF_CHANGE, UPDATED_BY, UPDATED_TIMESTAMP
                            ) VALUES (
                                '{svc_id}', '{day_type}',
                                {first_sql}, {last_sql},
                                {am_pk_min}, {am_pk_max},
                                {am_off_min}, {am_off_max},
                                {pm_pk_min}, {pm_pk_max},
                                {pm_off_min}, {pm_off_max},
                                '{bulk_timing_effective}', '{bulk_timing_report}', {next_ver},
                                '{safe_string(bulk_timing_desc)}',
                                '{user_id}', CURRENT_TIMESTAMP()
                            )
                            """
                            
                            success, err = execute_sql(insert_sql)
                            if success:
                                count += 1
                            else:
                                errors.append(f"Row {idx + 1}: {err}")
                        
                        if errors:
                            st.error(f"Uploaded {count} records with {len(errors)} errors:")
                            for e in errors[:10]:
                                st.write(f"- {e}")
                        else:
                            st.success(f"✅ Uploaded {count} timing records")
