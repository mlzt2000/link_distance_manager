import streamlit as st

from datetime import date

def render_relocation_fields(defaults=None, is_edit=False):
    """Renders fields for Relocation. Returns dict of inputs."""
    data = defaults or {}
        
    c1, c2, c3 = st.columns(3)
    # If editing, ID is locked
    code = c1.text_input("Stop Code", value=data.get('stop_code', ''))
    road = c2.text_input("Road Name", value=data.get('road_name', ''))
    # If editing, date comes from row, else default
    dt = c3.date_input("Effective Date", value=get_default_date(data))
    
    c4, c5, c6 = st.columns(3)
    dir_idx = 1 if data.get('direction') == 'Upstream' else 0
    direc = c4.selectbox("Direction", ["Downstream", "Upstream"], index=dir_idx)
    
    dist = c5.number_input("Distance Moved (m)", min_value=0.0, step=10.0, value=float(data.get('distance_m', 0.0)))
    
    stat_idx = 1 if data.get('status') == 'Temporary' else 0
    stat = c6.selectbox("Status", ["Permanent", "Temporary"], index=stat_idx)
    
    c7, c8 = st.columns(2)
    lat = c7.number_input("New Latitude", format="%.6f", value=float(data.get('new_latitude') or 0.0))
    lon = c8.number_input("New Longitude", format="%.6f", value=float(data.get('new_longitude') or 0.0))

    if lat == 0.0:
        lat = None
    if lon == 0.0:
        lon = None
    return {
        "stop_code": code,
        "road_name": road,
        "effective_date": dt,
        "direction": direc, 
        "distance_m": dist,
        "status": stat,
        "new_latitude": lat,
        "new_longitude": lon
    }

def render_remeasure_fields(defaults=None, is_edit=False):
    data = defaults or {}
    
    c1, c2 = st.columns(2)
    start = c1.text_input("Start Stop Code", value=data.get('start_node', ''))
    end = c2.text_input("End Stop Code", value=data.get('end_node', ''))
    
    c3, c4 = st.columns(2)
    dist = c3.number_input("Distance (km)", format="%.3f", value=float(data.get('distance_km', 0.0)))
    dt = c4.date_input("Effective Date", value=get_default_date(data))
        
    return {
        "start_node": start,
        "end_node": end, 
        "distance_km": dist,
        "effective_date": dt
    }

def render_new_stop_fields(defaults=None, is_edit=False):
    data = defaults or {}
    
    c1, c2, c3 = st.columns(3)
    code = c1.text_input("Stop Code", value=data.get('stop_code', ''))
    road = c2.text_input("Road Name", value=data.get('road_name', ''))
    dt = c3.date_input("Effective Date", value=get_default_date(data))
    
    c4, c5 = st.columns(2)
    lat = c4.number_input("Latitude", format="%.6f", value=float(data.get('latitude', 0.0)))
    lon = c5.number_input("Longitude", format="%.6f", value=float(data.get('longitude', 0.0)))
    
    return {
        "stop_code": code,
        "road_name": road,
        "latitude": lat,
        "longitude": lon,
        "effective_date": dt
    }

def render_new_link_fields(defaults=None, is_edit=False):
    data = defaults or {}
 
    c1, c2 = st.columns(2)
    start = c1.text_input("Start Stop Code", value=data.get('start_node', ''))
    end = c2.text_input("End Stop Code", value=data.get('end_node', ''))
    
    c3, c4 = st.columns(2)
    dist = c3.number_input("Distance (km)", format="%.3f", value=float(data.get('distance_km', 0.0)))
    dt = c4.date_input("Effective Date", value=get_default_date(data))
    
    return {
        "start_node": start, 
        "end_node": end,
        "distance_km": dist,
        "effective_date": dt
    }

def get_default_date(data):
    dt_val = data.get('effective_date')
    if dt_val:
        # Handle pandas Timestamp or string if necessary
        if hasattr(dt_val, 'date'): 
            default_date = dt_val.date()
        else:
            default_date = dt_val # Assume it's already a date object
    else:
        # 3. If it doesn't exist (Add mode), default to Today
        default_date = date.today()
    return default_date