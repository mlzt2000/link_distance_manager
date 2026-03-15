import json
import math
import pandas as pd
import re
import streamlit as st

from datetime import date, timedelta

# --- BULK IMPORTS ---

def parse_bulk_relocation(file_obj):
    """Parses Relocation Excel. Returns list of dicts."""
    try:
        df = pd.read_excel(file_obj)
        df.columns = df.columns.str.strip()
        
        # Map User Headers -> Internal Keys
        header_map = {
            "Bus Stop Code": "stop_code",
            "Road Name": "road_name",
            "Change in Distance": "raw_dist",
            "Status of Bus Stop": "status",
            "Implementation Date": "effective_date"
        }
        # Check required headers
        missing = [h for h in header_map.keys() if h not in df.columns]
        if missing:
            return None, f"Missing columns. Required: {missing}"
            
        results = []
        skipped_rows = []
        
        for idx, row in df.iterrows():
            row_num = idx + 2
            raw_str = str(row["Change in Distance"])
            
            # --- PARSING LOGIC ---
            # Regex looks for: Number (float/int) followed by 'm' followed by Upstream or Downstream
            # Case insensitive flag (?i)
            match = re.search(r'(\d+\.?\d*)\s*m\s+(Upstream|Downstream)', raw_str, re.IGNORECASE)
            
            if not match:
                # If no Upstream/Downstream found (e.g., only "3.9m Lateral"), skip it
                skipped_rows.append(f"Row {row_num}: Ignored (Lateral only or invalid format: '{raw_str}')")
                continue
                
            dist_val = float(match.group(1))
            direction_str = match.group(2).capitalize() # Ensure 'Upstream' or 'Downstream'
            
            # Handle Coordinates (Optional)
            lat = row.get("Latitude")
            lon = row.get("Longitude")
            
            # Convert to None if NaN/Empty
            if pd.isna(lat) or lat == '': lat = None
            if pd.isna(lon) or lon == '': lon = None
            
            results.append({
                "stop_code": str(row["Bus Stop Code"]).strip(),
                "road_name": str(row["Road Name"]).strip(),
                "direction": direction_str,
                "distance_m": dist_val,
                "status": row["Status of Bus Stop"],
                "effective_date": pd.to_datetime(row["Implementation Date"]).date(),
                "new_latitude": lat,
                "new_longitude": lon
            })
            
        # Optional: You could return skipped_rows to display a warning in UI
        # For now, we just return the valid results
        return results, None, skipped_rows
        
    except Exception as e:
        return None, str(e), []

def parse_bulk_remeasure(file_obj):
    """
    Parses Remeasurement Excel.
    Headers: 'Bus Stop Pairs', 'Link Distance', 'Effective Date'
    """
    try:
        df = pd.read_excel(file_obj)
        df.columns = df.columns.str.strip()
        
        # Map User Headers -> Internal Keys
        header_map = {
            "Bus Stop Pairs": "pair",
            "Link Distance": "distance_km",
            "Effective Date": "effective_date"
        }
        
        missing = [h for h in header_map.keys() if h not in df.columns]
        if missing:
            return None, f"Missing columns. Required: {missing}", []
            
        results = []
        warnings = []
        
        for idx, row in df.iterrows():
            row_num = idx + 2

            # 1. Parse Pair (Start-End)
            raw_pair = str(row["Bus Stop Pairs"]).strip()
            if "-" not in raw_pair:
                warnings.append(f"Row {row_num}: Skipped '{raw_pair}' - Invalid format (Expected 'Start-End')")
                continue
                
            parts = raw_pair.split("-")
            if len(parts) < 2:
                warnings.append(f"Row {row_num}: Skipped '{raw_pair}' - Could not split nodes")
                continue
            
            start_node = parts[0].strip()
            end_node = parts[1].strip()
            
            # 2. Parse Distance
            try:
                dist_val = float(row["Link Distance"])
            except (ValueError, TypeError):
                warnings.append(f"Row {row_num}: Skipped - Invalid Distance '{row['Link Distance']}'")
                continue # Skip non-numeric distances

            results.append({
                "start_node": start_node,
                "end_node": end_node,
                "distance_km": dist_val,
                "effective_date": pd.to_datetime(row["Effective Date"]).date()
            })
        
        return results, None, warnings
        
    except Exception as e:
        return None, str(e)

def parse_bulk_new_stop(file_obj):
    try:
        df = pd.read_excel(file_obj)
        df.columns = df.columns.str.strip()

        header_map = {
            "Bus Stop Code": "stop_code",
            "Road Name": "road_name",
            "Latitude": "latitude",
            "Longitude": "longitude",
            "Effective Date": "effective_date"
        }
        missing = [h for h in header_map.keys() if h not in df.columns]
        if missing:
            return None, f"Missing columns. Required: {req}", []
            
        results = []
        warnings = []
        
        for idx, row in df.iterrows():
            row_num = idx + 2
            
            # 1. Validate Coordinates
            try:
                lat = float(row["Latitude"])
                lon = float(row["Longitude"])
                if pd.isna(lat) or pd.isna(lon) or lat == 0 or lon == 0:
                    raise ValueError("Zero or NaN")
            except (ValueError, TypeError):
                warnings.append(f"Row {row_num} (Stop {row.get('Bus Stop Code', 'Unknown')}): Skipped - Invalid Coordinates")
                continue

            # 2. Validate Code
            code = str(row["Bus Stop Code"]).strip()
            if not code:
                warnings.append(f"Row {row_num}: Skipped - Missing Bus Stop Code")
                continue
            
            results.append({
                "stop_code": code,
                "road_name": str(row["Road Name"]).strip(),
                "latitude": lat,
                "longitude": lon,
                "effective_date": pd.to_datetime(row["Effective Date"]).date()
            })
        
        return results, None, warnings
    except Exception as e:
        return None, str(e), []

def parse_bulk_new_link(file_obj):
    try:
        df = pd.read_excel(file_obj)
        df.columns = df.columns.str.strip()

        header_map = {
            "Bus Stop Pair": "pair",
            "Link Distance": "distance_km",
            "Effective Date": "effective_date",
        }
        
        # Check for critical columns (Is New might be optional in practice, but let's check for the core ones)
        required_cols = ["Bus Stop Pair", "Link Distance", "Effective Date", "Service"]
        missing = [h for h in required_cols if h not in df.columns]
        if missing:
            return None, f"Missing columns. Required: {missing}", []
            
        results = []
        warnings = []
        
        for idx, row in df.iterrows():
            row_num = idx + 2
            
            # 1. Parse Pair
            raw_pair = str(row["Bus Stop Pair"]).strip()
            if "-" not in raw_pair:
                warnings.append(f"Row {row_num}: Skipped '{raw_pair}' - Invalid format (Expected 'Start-End')")
                continue
                
            parts = raw_pair.split("-")
            if len(parts) < 2:
                warnings.append(f"Row {row_num}: Skipped '{raw_pair}' - Could not split nodes")
                continue

            start_node = parts[0].strip()
            end_node = parts[1].strip()

            # 2. Parse Distance
            try:
                dist_val = float(row["Link Distance"])
            except (ValueError, TypeError):
                warnings.append(f"Row {row_num}: Skipped - Invalid Distance '{row['Link Distance']}'")
                continue

            # 3. Parse Is New Service flag
            is_new = False
            if "Is New" in df.columns:
                val = str(row["Is New"]).lower()
                is_new = val in ['yes', 'true', '1', 'y']

            results.append({
                "start_node": start_node,
                "end_node": end_node,
                "distance_km": dist_val,
                "effective_date": pd.to_datetime(row["Effective Date"]).date()
            })
        
        return results, None, warnings
        
    except Exception as e:
        return None, str(e), []
        
# --- VIEW STAGED CHANGES ---

def format_request_summary(row):
    """
    Parses a staging row (Series) and returns a human-readable summary string.
    Expects row to have 'PAYLOAD' and 'REQUEST_TYPE'.
    """
    try:
        # Handle case where PAYLOAD might already be a dict or needs parsing
        if isinstance(row['PAYLOAD'], str):
            d = json.loads(row['PAYLOAD'])
        else:
            d = row['PAYLOAD']
            
        t = row['REQUEST_TYPE']
        
        if t == 'RELOCATE':
            return f"Relocate Stop {d['stop_code']}: {d['distance_m']}m {d['direction']} along {d['road_name']} to ({d['new_latitude']}, {d['new_longitude']}) ({d['status']})"
        
        elif t == 'REMEASURE':
            return f"Remeasure {d['start_node']} -> {d['end_node']} to {d['distance_km']}km"
        
        elif t == 'NEW_LINK':
            return f"New Link {d['start_node']} -> {d['end_node']} ({d['distance_km']}km)"
        
        elif t == 'NEW_STOP':
            return f"New Stop {d['stop_code']} at {d['road_name']} at ({d['latitude']}, {d['longitude']})"
            
        return f"{t} (Details hidden)"
    except Exception:
        return "Error parsing details"

# --- WARNINGS ---

def handle_warning_confirmation(session_key_prefix, confirm_callback):
    """
    Renders the Warning UI (Table + Confirm/Cancel buttons).
    
    Args:
        session_key_prefix (str): Prefix used in session_state (e.g., 'reloc', 'rem', 'edit').
        confirm_callback (func): Function to call when 'Confirm' is clicked. 
                                 Should return (success, msg).
    """
    # Construct keys based on prefix
    warn_key = f"{session_key_prefix}_warnings"
    input_key = f"{session_key_prefix}_pending_inputs"
    
    if warn_key in st.session_state:
        st.warning("⚠️ **Threshold Warning:** The proposed change exceeds safety limits:")
        
        # Display Data
        warn_data = st.session_state[warn_key]
        st.dataframe(pd.DataFrame(warn_data).style.format({
            "old": "{:.1f}m", "new": "{:.1f}m", "diff": "{:.1f}m", "pct": "{:.1f}%"
        }))
        
        c1, c2 = st.columns(2)
        
        # --- CONFIRM BUTTON ---
        with c1:
            if st.button("✅ Confirm & Stage Anyway", key=f"btn_conf_{session_key_prefix}"):
                # Execute the callback passed from app.py
                ok, msg = confirm_callback()
                
                if ok:
                    st.success(msg)
                    # Cleanup State
                    del st.session_state[warn_key]
                    del st.session_state[input_key]
                    # Optional: Clear specific edit keys if they exist
                    if f"{session_key_prefix}_req_id" in st.session_state:
                        del st.session_state[f"{session_key_prefix}_req_id"]
                    st.rerun()
                else:
                    st.error(msg)
        
        # --- CANCEL BUTTON ---
        with c2:
            if st.button("❌ Cancel", key=f"btn_cancel_{session_key_prefix}"):
                del st.session_state[warn_key]
                del st.session_state[input_key]
                if f"{session_key_prefix}_req_id" in st.session_state:
                    del st.session_state[f"{session_key_prefix}_req_id"]
                st.rerun()

# --- COMMIT ---

def get_next_commit_date(base_date=None):
    """
    Calculates the next valid commit date (2nd or 4th Sunday).
    If today is a 2nd/4th Sunday, returns today.
    """
    if base_date is None:
        base_date = date.today()
    
    # Helper to find 2nd and 4th Sunday of a given month
    def get_commit_sundays(year, month):
        # Start at day 1
        d = date(year, month, 1)
        # Find first Sunday (weekday 6)
        # weekday(): Mon=0, Sun=6
        days_ahead = 6 - d.weekday()
        if days_ahead < 0: days_ahead += 7
        first_sunday = d + timedelta(days=days_ahead)
        
        second_sunday = first_sunday + timedelta(days=7)
        fourth_sunday = first_sunday + timedelta(days=21)
        return [second_sunday, fourth_sunday]

    # Check current month
    sundays = get_commit_sundays(base_date.year, base_date.month)
    for s in sundays:
        if s >= base_date:
            return s
            
    # If passed both, move to next month
    next_month = base_date.month + 1
    next_year = base_date.year
    if next_month > 12:
        next_month = 1
        next_year += 1
        
    next_sundays = get_commit_sundays(next_year, next_month)
    return next_sundays[0] # Return 2nd Sunday of next month

def parse_bst_for_service_mapping(file_obj):
    """
    Parses Full BST to map Links to Services.
    Returns: Dictionary {(start, end): {'SBST': ['12', '14'], 'SMRT': ['960']...}}
    """
    sheets = ["SBST", "SMRT", "TTS", "GAS"]
    link_svc_map = {} # Key: (start, end), Value: {Op: set(services)}

    try:
        xls = pd.ExcelFile(file_obj)
        
        for sheet in sheets:
            if sheet not in xls.sheet_names: continue
                
            df = pd.read_excel(xls, sheet_name=sheet)
            df.columns = df.columns.str.strip().str.upper()
            
            # Ensure required columns exist
            # Note: User mentioned 'ACTUAL_SVCE_NO' is the name to use
            req = ["ACTUAL_SVCE_NO", "SP_ID", "VARIANT_PORTION_ID", "VARIANT_SVCE_ID", "BUS_STOP_ID"]
            if not all(c in df.columns for c in req): continue

            # Sort
            df = df.sort_values(by=["ACTUAL_SVCE_NO", "SP_ID", "VARIANT_PORTION_ID", "VARIANT_SVCE_ID"])
            
            grouped = df.groupby(["ACTUAL_SVCE_NO", "SP_ID", "VARIANT_PORTION_ID"])

            for _, group in grouped:
                rows = group.to_dict('records')
                svc_name = str(rows[0]['ACTUAL_SVCE_NO'])
                
                for i in range(len(rows) - 1):
                    start = str(rows[i]['BUS_STOP_ID']).strip()
                    end = str(rows[i+1]['BUS_STOP_ID']).strip()
                    
                    key = (start, end)
                    if key not in link_svc_map:
                        link_svc_map[key] = {op: set() for op in sheets}
                    
                    link_svc_map[key][sheet].add(svc_name)
                    
    except Exception as e:
        return None, str(e)

    return link_svc_map, None

# --- BST VALIDATION --- 

def parse_bst_file(file_obj):
    """
    Parses the 4-sheet BST Excel file into a single DataFrame of Links.
    Returns: DataFrame with columns [START_NODE, END_NODE, BST_DIST_KM, SERVICE_INFO]
    """
    sheets = ["SBST", "SMRT", "TTS", "GAS"]
    all_links = []

    try:
        # Read all sheets
        xls = pd.ExcelFile(file_obj)
        
        for sheet in sheets:
            if sheet not in xls.sheet_names:
                continue
                
            df = pd.read_excel(xls, sheet_name=sheet)
            df.columns = df.columns.str.strip().str.upper()
            
            # Required columns
            req_cols = ["SVCE_NO", "SP_ID", "VARIANT_PORTION_ID", "VARIANT_SVCE_ID", "BUS_STOP_ID", "NEXT_MARKER_DIST"]
            if not all(col in df.columns for col in req_cols):
                continue # Skip malformed sheets or raise error

            # Sort to ensure sequence is correct
            df = df.sort_values(by=["SVCE_NO", "SP_ID", "VARIANT_PORTION_ID", "VARIANT_SVCE_ID"])

            # Group by unique service identifier
            grouped = df.groupby(["SVCE_NO", "SP_ID", "VARIANT_PORTION_ID"])

            for name, group in grouped:
                # Convert to list of dicts for faster iteration
                rows = group.to_dict('records')
                
                # Iterate through the sequence
                # We stop at len(rows) - 1 because the last stop has no "next stop"
                for i in range(len(rows) - 1):
                    current_row = rows[i]
                    next_row = rows[i+1]
                    
                    # Logic: Link is from Current -> Next
                    # Distance is in Current's NEXT_MARKER_DIST
                    
                    start_node = str(current_row["BUS_STOP_ID"]).strip()
                    end_node = str(next_row["BUS_STOP_ID"]).strip()
                    
                    # BST dist is usually in Meters, convert to KM
                    dist_m = float(current_row["NEXT_MARKER_DIST"] or 0)
                    dist_km = dist_m / 1000.0
                    
                    svc_info = f"{sheet} {current_row['SVCE_NO']} (Var {current_row['VARIANT_PORTION_ID']})"
                    
                    all_links.append({
                        "START_NODE": start_node,
                        "END_NODE": end_node,
                        "BST_DIST_KM": dist_km,
                        "SERVICE_INFO": svc_info
                    })
    
    except Exception as e:
        return None, str(e)

    return pd.DataFrame(all_links), None

def parse_service_bst(file_obj):
    """
    Parses the 2-sheet Service BST Excel.
    Returns: 
      - base_df: DataFrame of the Base Portion
      - variant_df: DataFrame of the Variant Portion
      - error: Error string if any
    """
    try:
        xls = pd.ExcelFile(file_obj)
        
        # 1. Parse Base Portion
        if "Base Portion" not in xls.sheet_names:
            return None, None, "Missing sheet: 'Base Portion'"
        
        # Skip row 0, header is row 1
        base_df = pd.read_excel(xls, sheet_name="Base Portion", header=1)
        base_df.columns = base_df.columns.str.strip()
        
        req_base = [
            "Service Number",
            "Direction Number",
            "Base Service Id",
            "Marker Id"
        ]
        if not all(c in base_df.columns for c in req_base):
            return None, None, f"Base Portion missing columns: {req_base}"

        # 2. Parse Variant Portion Detail
        if "Variant Portion Detail" not in xls.sheet_names:
            return None, None, "Missing sheet: 'Variant Portion Detail'"
            
        var_df = pd.read_excel(xls, sheet_name="Variant Portion Detail", header=1)
        var_df.columns = var_df.columns.str.strip()
        
        req_var = [
            "Service Number",
            "Variant Portion ID",
            "Direction Number", 
            "Variant Service ID",
            "Active Marker Type",
            "Next Marker Distance"
        ]
        if not all(c in var_df.columns for c in req_var):
            return None, None, f"Variant Portion missing columns: {req_var}"

        return base_df, var_df, None

    except Exception as e:
        return None, None, str(e)
