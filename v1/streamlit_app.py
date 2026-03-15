import json
import pandas as pd
import streamlit as st

from datetime import date, datetime

import forms
import utils

from repository import SQLiteRepo
from service import NetworkService

st.set_page_config(layout="wide", page_title="Bus Network Manager")

# --- Dependency Injection ---
if "service" not in st.session_state:
    # Use SQLite instead of Snowflakex
    repo = SQLiteRepo(db_path="bus_network.db")
    st.session_state.service = NetworkService(repo)
    st.session_state.repo = repo

service = st.session_state.service
repo = st.session_state.repo

st.title("Bus Network Manager")

tab1, tab2, tab3, tab4, tab5, tab6 = st.tabs([
    "1. Input Changes",
    "2. Map Helper",
    "3. Review & Commit",
    "4. History & Audit",
    "5. Live Network",
    "6. BST Validation"
])

# --- TAB 1: INPUT ---
with tab1:
    
    st.subheader("Stage New Changes")

    # --- THRESHOLD CONTROLS ---
    with st.expander("⚙️ Validation Thresholds (Safety Checks)", expanded=False):
        c1, c2 = st.columns(2)
        max_abs = c1.number_input(
            "Max Absolute Change (meters)", 
            value=200.0, 
            help="Reject changes larger than this distance."
        )
        max_pct = c2.number_input(
            "Max Percentage Change (%)", 
            value=20.0, 
            help="Reject changes that alter the link length by more than this percentage."
        )
    
    # --- ADD SECTION ---
    t_reloc, t_rem, t_new_stop, t_new_link = st.tabs(["Relocation", "Remeasurement", "New Bus Stop", "New Link"])
    
    user = "Current_User" # In real app: st.experimental_user.user_name

    # Relocations
    with t_reloc:
        reloc_man, reloc_bulk = st.tabs(["Manual", "Bulk"])

        # Manual Relocations
        with reloc_man:
            # Check if we have correction data pending
            defaults = st.session_state.get("correction_data", {})

            if defaults:
                st.warning(f"📝 **Correction Mode:** Editing previous move for Stop {defaults.get('stop_code')}.")
            
            with st.form("frm_reloc", clear_on_submit=False):
                inputs = forms.render_relocation_fields(defaults=defaults, is_edit=False)
                
                submitted = st.form_submit_button("Stage Relocation")

            if submitted:
                # Unpack dict to args
                ok, msg, warnings = service.add_relocation(
                    inputs['stop_code'],
                    inputs['road_name'],
                    inputs['direction'], 
                    inputs['distance_m'],
                    inputs['status'],
                    inputs['effective_date'],
                    user,
                    max_abs,
                    max_pct,
                    inputs['new_latitude'],
                    inputs['new_longitude'],
                    force=False
                )
                if ok:
                    st.success(msg)
                    if "correction_data" in st.session_state:
                        del st.session_state.correction_data
                    st.rerun()
                    # Clear inputs manually if needed or rely on user
                elif msg == "WARNING_THRESHOLD":
                    # Store inputs in session state to persist for the confirmation step
                    st.session_state.reloc_pending_inputs = inputs
                    st.session_state.reloc_warnings = warnings
                else:
                    st.error(msg)

        # --- CONFIRMATION SECTION (Outside Form) ---
        def confirm_reloc():
            inp = st.session_state.reloc_pending_inputs
            # Return (ok, msg) only, ignore warnings return
            ok, msg, _ = service.add_relocation(
                inp['stop_code'],
                inp['road_name'],
                inp['direction'], 
                inp['distance_m'],
                inp['status'],
                inp['effective_date'],
                user,
                max_abs,
                max_pct,
                inp['new_latitude'], inp['new_longitude'],
                force=True
            )
            return ok, msg

        utils.handle_warning_confirmation('reloc', confirm_reloc)
        
        # Bulk Relocations
        with reloc_bulk:
            st.markdown("""
            **Required Headers:** 
            * `Bus Stop Code`, `Road Name`, `Status of Bus Stop`, `Implementation Date`
            * `Change in Distance` (e.g. "20m Upstream, 5m Lateral")
            * `Latitude`, `Longitude` (Optional)
            """)

            # Force checkbox
            force_upload = st.checkbox(
                "Force Upload (Ignore Safety Thresholds)", 
                key="force_reloc",
                help="If checked, rows exceeding the Absolute/Percentage limits will be staged anyway."
            )
            
            f_reloc = st.file_uploader("Upload Relocations", type=["xlsx"], key="up_reloc")
            
            if f_reloc and st.button("Process File", key="btn_reloc"):
                # Unpack 3 values now
                data, err, warnings = utils.parse_bulk_relocation(f_reloc)
                
                if err:
                    st.error(err)
                else:
                    # 1. Show Warnings (Skipped Rows)
                    if warnings:
                        st.warning(f"Skipped {len(warnings)} rows (Lateral changes only or invalid format).")
                        with st.expander("View Skipped Rows"):
                            for w in warnings:
                                st.write(f"- {w}")
                    
                    # 2. Process Valid Rows
                    if data:
                        suc, errs = service.process_bulk_upload('RELOCATE', data, user, max_abs, max_pct, force=force_upload)
                        
                        if suc > 0: 
                            st.success(f"Successfully staged {suc} relocations.")
                            
                        if errs: 
                            st.error(f"Failed to stage {len(errs)} rows:")
                            with st.expander("View Database Errors"):
                                for e in errs:
                                    st.write(f"- {e}")
                            
                            if not force_upload:
                                st.info("Check 'Force Upload' above and retry to bypass threshold warnings.")
                                
                        if suc > 0:
                            st.info("Table needs refresh to show new data.")
                            if st.button("Refresh Staging Table", key="refresh_reloc"):
                                st.rerun()
                    else:
                        st.info("No valid Upstream/Downstream changes found in file.")

    # Remeasurements
    with t_rem:
        rem_man, rem_bulk = st.tabs(["Manual", "Bulk"])

        # Manual Remeasurement
        with rem_man:
            with st.form("frm_rem", clear_on_submit=False):
                inputs = forms.render_remeasure_fields(is_edit=False)
                submitted = st.form_submit_button("Stage Remeasurement")

            if submitted:
                ok, msg, _ = service.add_remeasurement(
                    inputs['start_node'],
                    inputs['end_node'],
                    inputs['distance_km'], 
                    inputs['effective_date'],
                    user,
                    max_abs,
                    max_pct,
                    force=False
                )
                if ok:
                    st.success(msg)
                elif msg == "WARNING_THRESHOLD":
                    st.session_state.rem_pending_inputs = inputs
                    st.session_state.rem_warnings = warnings
                else:
                    st.error(msg)

        # Confirmation UI (Outside Form)
        def confirm_rem():
            inp = st.session_state.rem_pending_inputs
            ok, msg, _ = service.add_remeasurement(
                inp['start_node'],
                inp['end_node'],
                inp['distance_km'], 
                inp['reason'],
                inp['effective_date'],
                user,
                max_abs,
                max_pct,
                force=True
            )
            return ok, msg

        utils.handle_warning_confirmation('rem', confirm_rem)    

        # Bulk Remeasurements
        with rem_bulk:
            st.markdown("""
            **Required Headers:** 
            * `Bus Stop Pairs` (e.g. "12345-67890")
            * `Link Distance` (km)
            * `Effective Date`
            """)
            
            force_rem = st.checkbox(
                "Force Upload (Ignore Safety Thresholds)", 
                key="force_rem",
                help="If checked, rows exceeding the Absolute/Percentage limits will be staged anyway."
            )
            
            f_rem = st.file_uploader("Upload Remeasurements", type=["xlsx"], key="up_rem")
            
            if f_rem and st.button("Process File", key="btn_rem"):
                data, err, warnings = utils.parse_bulk_remeasure(f_rem)
                if err:
                    st.error(err)
                else:
                    # 1. Show Warnings
                    if warnings:
                        st.warning(f"Skipped {len(warnings)} rows due to invalid format.")
                        with st.expander("View Skipped Rows"):
                            for w in warnings: st.write(f"- {w}")

                    # 2. Process Valid Rows
                    if data:
                        suc, errs = service.process_bulk_upload('REMEASURE', data, user, max_abs, max_pct)
                        
                        if suc > 0: st.success(f"Staged {suc} rows.")
                        
                        if errs: 
                            st.error(f"Failed {len(errs)} rows:")
                            with st.expander("View Errors"):
                                for e in errs: st.write(f"- {e}")

                            if not force_rem:
                                st.info("Check 'Force Upload' above and retry to bypass threshold warnings.")
                        
                        # Manual Refresh
                        if suc > 0:
                            st.info("Table needs refresh.")
                            if st.button("Refresh Staging Table", key="refresh_rem"):
                                st.rerun()
                    else:
                       st.info("No valid rows found in file.") 

    # New Bus Stop
    with t_new_stop:
        new_stop_man, new_stop_bulk = st.tabs(["Manual", "Bulk"])

        # Manual New Bus Stop
        with new_stop_man:
            with st.form("frm_new_stop", clear_on_submit=True):
                inputs = forms.render_new_stop_fields(is_edit=False)
                if st.form_submit_button("Stage New Stop"):
                    ok, msg = service.add_new_stop(
                        inputs['stop_code'],
                        inputs['road_name'],
                        inputs['latitude'], 
                        inputs['longitude'],
                        inputs['effective_date'],
                        user
                    )
                    if ok: 
                        st.success(msg)
                        st.rerun() # Refresh to show in staging table
                    else: 
                        st.error(msg)

        # Bulk New Bus Stop
        with new_stop_bulk:
            st.markdown("""
            **Required Headers:** 
            * `Bus Stop Code`, `Road Name`
            * `Latitude`, `Longitude`
            * `Effective Date`
            """)
            
            f_stop = st.file_uploader("Upload New Stops", type=["xlsx"], key="up_stop")
            if f_stop and st.button("🚀 Process File", key="btn_stop"):
                data, err, warnings = utils.parse_bulk_new_stop(f_stop)
                if err:
                    st.error(err)
                else:
                    if warnings:
                        st.warning(f"Skipped {len(warnings)} rows due to invalid format.")
                        with st.expander("View Skipped Rows"):
                            for w in warnings: st.write(f"- {w}")

                    if data:
                        suc, errs = service.process_bulk_upload('NEW_STOP', data, user)
                        if suc > 0:
                            st.success(f"Staged {suc} rows.")
                        if errs:
                            st.error(f"Failed {len(errs)} rows:")
                            with st.expander("View Errors"):
                                for e in errs: st.write(f"- {e}")
                        if suc > 0:
                            st.info("Table needs refresh.")
                            if st.button("Refresh Staging Table", key="refresh_stop"):
                                st.rerun()
                    else:
                       st.info("No valid rows found in file.") 

    # New Link
    with t_new_link:
        new_link_man, new_link_bulk = st.tabs(["Manual", "Bulk"])

        # Manual New Link
        with new_link_man:
            with st.form("frm_link", clear_on_submit=True):
                inputs = forms.render_new_link_fields(is_edit=False)
                if st.form_submit_button("Stage New Link"):
                    ok, msg = service.add_new_link(
                        inputs['start_node'],
                        inputs['end_node'],
                        inputs['distance_km'], 
                        inputs['effective_date'],
                        user
                    )
                    if ok:
                        st.success(msg)
                    else:
                        st.error(msg)

        # Bulk New Link
        with new_link_bulk:
            st.markdown("""
            **Required Headers:** 
            * `Bus Stop Pair` (e.g. "12345-67890")
            * `Link Distance` (km)
            * `Effective Date`
            """)
            
            f_link = st.file_uploader("Upload New Links", type=["xlsx"], key="up_link")
            if f_link and st.button("Process File", key="btn_link"):
                data, err, warnings = utils.parse_bulk_new_link(f_link)
                if err:
                    st.error(err)
                else:
                    if warnings:
                        st.warning(f"⚠️ Skipped {len(warnings)} rows due to invalid format.")
                        with st.expander("View Skipped Rows"):
                            for w in warnings: st.write(f"- {w}")

                    if data:
                        suc, errs = service.process_bulk_upload('NEW_LINK', data, user)
                        if suc > 0:
                            st.success(f"Staged {suc} rows.")
                        if errs:
                            st.error(f"Failed {len(errs)} rows:")
                            with st.expander("View Errors"):
                                for e in errs: st.write(f"- {e}")
                        if suc > 0:
                            st.info("Table needs refresh.")
                            if st.button("Refresh Staging Table", key="refresh_link"):
                                st.rerun()

    # --- STAGED CHANGES --- 
    
    st.divider()
    st.subheader("Current Staging and Editing")
    
    pending = repo.get_pending_requests()
    
    if not pending.empty:
        # 1. Prepare Data for Display
        pending['Summary'] = pending.apply(utils.format_request_summary, axis=1)
        pending = pending.sort_values(["REQUEST_TYPE", "Summary"]).reset_index()

        # 2. Display Selectable Table
        selection = st.dataframe(
            pending[['REQUEST_TYPE', 'Summary', 'EFFECTIVE_DATE', 'CREATED_BY']],
            use_container_width=True,
            on_select="rerun", # Triggers rerun when row clicked
            selection_mode="single-row",
        )
        num_pending = len(pending)
        # num_new_links = len(pending[pending["REQUEST_TYPE"] == 'NEW_LINK'])
        # num_new_stops = len(pending[pending["REQUEST_TYPE"] == 'NEW_STOP'])
        # num_reloc = len(pending[pending["REQUEST_TYPE"] == 'RELOCATE'])
        # num_rem = len(pending[pending["REQUEST_TYPE"] == 'REMEASURE'])
        st.caption(f"Total Staged Changes: {len(pending)}")
        # st.caption(f"New links: {num_new_links}")
        # st.caption(f"New stops: {num_new_stops}")
        # st.caption(f"Relocated stops: {num_reloc}")
        # st.caption(f"Remeasured links: {num_rem}")

        # 3. Handle Selection 
        if selection.selection.rows:
            idx = selection.selection.rows[0]
            row = pending.iloc[idx]
            req_id = row['REQUEST_ID']
            req_type = row['REQUEST_TYPE']
            data = json.loads(row['PAYLOAD'])
            eff_date = row['EFFECTIVE_DATE']

            # Delete Button (Outside form to avoid validation issues)
            if st.button("🗑️ Delete Selected Request", type="primary"):
                repo.delete_requests([req_id])
                st.success("Deleted")
                st.rerun()
            
            # Inject effective date into data payload
            if pd.notnull(eff_date):
                # If it's a pandas Timestamp, convert to date. If string, parse it.
                eff_date_val = pd.to_datetime(eff_date).date()
                data['effective_date'] = eff_date_val
            else:
                data['effective_date'] = None

            st.info(f"Editing: **{req_type}** - {row['Summary']}")

            # --- DYNAMIC EDIT FORM ---
            with st.form(key=f"edit_form_{req_id}"):
                # A. RELOCATION EDIT
                if req_type == 'RELOCATE':
                    inputs = forms.render_relocation_fields(defaults=data, is_edit=True)
                    if st.form_submit_button("Save Changes"):
                        ok, msg, warnings = service.edit_relocation(
                            req_id,
                            inputs['stop_code'],
                            inputs['road_name'],
                            inputs['direction'], 
                            inputs['distance_m'],
                            inputs['status'],
                            inputs['effective_date'],
                            user,
                            max_abs,
                            max_pct,
                            inputs['new_latitude'],
                            inputs['new_longitude'],
                            force=False
                        )
                        if ok: 
                            st.success(msg)
                            st.rerun()
                        elif msg == "WARNING_THRESHOLD":
                            st.session_state.edit_pending_inputs = inputs
                            st.session_state.edit_warnings = warnings
                            st.session_state.edit_req_id = req_id
                            st.session_state.edit_type = 'RELOCATE'
                        else:
                            st.error(msg)
                            
                # B. REMEASURE EDIT
                elif req_type == 'REMEASURE':
                    inputs = forms.render_remeasure_fields(defaults=data, is_edit=True)
                    if st.form_submit_button("Save Changes"):
                        ok, msg, warnings = service.edit_remeasurement(
                            req_id,
                            inputs['start_node'],
                            inputs['end_node'],
                            inputs['distance_km'], 
                            inputs['effective_date'],
                            user,
                            max_abs,
                            max_pct,
                            force=False
                        )   
                        if ok:
                            st.success(msg)
                            st.rerun()
                        elif warnings == "WARNING_THRESHOLD":
                            st.session_state.edit_pending_inputs = inputs
                            st.session_state.edit_warnings = warnings
                            st.session_state.edit_req_id = req_id
                            st.session_state.edit_type = 'REMEASURE'
                        else:
                            st.error(msg)

                # C. NEW STOP EDIT
                elif req_type == 'NEW_STOP':
                    inputs = forms.render_new_stop_fields(defaults=data, is_edit=True)
                    if st.form_submit_button("Save Changes"):
                        ok, msg = service.edit_new_stop(
                            req_id,
                            inputs['stop_code'],
                            inputs['road_name'],
                            inputs['latitude'], 
                            inputs['longitude'],
                            inputs['effective_date'],
                            user
                        )
                        if ok:
                            st.success(msg)
                            st.rerun()
                        else:
                            st.error(msg)
                            
                # D. NEW LINK EDIT
                elif req_type == 'NEW_LINK':
                    inputs = forms.render_new_link_fields(defaults=data, is_edit=True)
                    if st.form_submit_button("Save Changes"):
                        ok, msg = service.edit_new_link(
                            req_id,
                            inputs['start_node'],
                            inputs['end_node'],
                            inputs['distance_km'], 
                            inputs['effective_date'],
                            user
                        )
                        if ok:
                            st.success(msg)
                            st.rerun()
                        else:
                            st.error(msg)
            
            # --- SHARED CONFIRMATION UI (Outside Form) ---
            # Check if we have a pending warning for the CURRENTLY selected request
            if "edit_warnings" in st.session_state and st.session_state.get("edit_req_id") == req_id:
                
                def confirm_edit():
                    inp = st.session_state.edit_pending_inputs
                    etype = st.session_state.edit_type
                    
                    if etype == 'RELOCATE':
                        ok, msg, _ = service.edit_relocation(
                            req_id,
                            inp['stop_code'],
                            inp['road_name'],
                            inp['direction'], 
                            inp['distance_m'],
                            inp['status'],
                            inp['effective_date'],
                            user,
                            max_abs,
                            max_pct,
                            inp['new_latitude'],
                            inp['new_longitude'],
                            force=True
                        )
                        return ok, msg
                    elif etype == 'REMEASURE':
                        ok, msg, _ = service.edit_remeasurement(
                            req_id,
                            inp['start_node'],
                            inp['end_node'],
                            inp['distance_km'], 
                            inp['reason'],
                            inp['effective_date'],
                            user,
                            max_abs,
                            max_pct,
                            force=True
                        )
                        return ok, msg
                    return False, "Unknown Type"

            # --- REFACTORED BLOCK ---
            utils.handle_warning_confirmation('edit', confirm_edit)
                
        # Global Clear Button
        if st.button("🗑️ Clear All Staging", type="primary"):
            ids = pending['REQUEST_ID'].tolist()
            repo.delete_requests(ids)
            st.rerun()
    else:
        st.info("Staging is empty.")

# --- TAB 2: MAP HELPER ---

with tab2:
    st.header("Coordinate Picker (OneMap)")
    st.markdown("""
    **Instructions:**
    1. Download the HTML file below.
    2. **Red Dot:** Existing Bus Stop location.
    3. **Red Circle:** The radius of the relocation distance (e.g., 50m). The new stop should likely be somewhere on this circle's edge along the road.
    4. **Green Pin:** The proposed new location (if you have already entered coordinates).
    5. Click anywhere on the map to get coordinates to copy back into the app.
    """)

    # 1. Gather Data for the Map
    # We need: Live Stops, Pending Relocations, Pending New Stops
    
    live_stops = repo.get_live_stops()
    pending = repo.get_pending_requests()
    
    # We will store everything in one list, but mark them as 'complete' or 'missing'
    all_map_items = []

    if not pending.empty:
        # --- Process Relocations ---
        relocs = pending[pending['REQUEST_TYPE'] == 'RELOCATE']
        for _, row in relocs.iterrows():
            d = json.loads(row['PAYLOAD'])
            code = d['stop_code']
            
            old_stop = live_stops[live_stops['STOP_CODE'] == code]
            if not old_stop.empty:
                old_lat = old_stop.iloc[0]['LATITUDE']
                old_lon = old_stop.iloc[0]['LONGITUDE']
                
                new_lat = d.get('new_latitude')
                new_lon = d.get('new_longitude')
                
                has_coords = (new_lat is not None and new_lat != 0)
                
                all_map_items.append({
                    "type": "Relocation",
                    "code": code,
                    "road": d['road_name'],
                    "info": f"Relocate {d['distance_m']}m {d['direction']}",
                    "old_lat": old_lat,
                    "old_lon": old_lon,
                    "new_lat": new_lat,
                    "new_lon": new_lon,
                    "dist": d['distance_m'],
                    "has_coords": has_coords
                })

        # --- Process New Stops ---
        new_stops = pending[pending['REQUEST_TYPE'] == 'NEW_STOP']
        for _, row in new_stops.iterrows():
            d = json.loads(row['PAYLOAD'])
            
            has_coords = (d['latitude'] is not None and d['latitude'] != 0)
            
            all_map_items.append({
                "type": "New Stop",
                "code": d['stop_code'],
                "road": d['road_name'],
                "info": "New BS",
                # No old location
                "old_lat": None,
                "old_lon": None,
                "new_lat": d['latitude'], "new_lon": d['longitude'],
                "dist": 0,
                "has_coords": has_coords
            })

    # 2. Display Table
    if all_map_items:
        df_map = pd.DataFrame(all_map_items)
        
        # Sort: Missing coords first
        df_map = df_map.sort_values(by=['has_coords', 'type', 'code'])
        
        st.dataframe(
            df_map[[
                "has_coords", "type", "code", "road", 
                "info", "new_lat", "new_lon"
            ]],
            use_container_width=True,
            column_config={
                "has_coords": st.column_config.CheckboxColumn("Status"),
                "type": st.column_config.TextColumn("Type"),
                "code": st.column_config.TextColumn("Stop Code"),
                "road": st.column_config.TextColumn("Road Name"),
                "info": st.column_config.TextColumn("Details"),
                "new_lat": st.column_config.NumberColumn("New Lat", format="%.6f"),
                "new_lon": st.column_config.NumberColumn("New Lon", format="%.6f"),
            },
            hide_index=True
        )
    else:
        st.info("No pending relocations or new stops found.")

    # 2. Generate HTML
    html_content = f"""
    <!DOCTYPE html>
    <html>
    <head>
        <title>Bus Stop Coordinate Picker</title>
        <link rel="stylesheet" href="https://www.onemap.gov.sg/web-assets/libs/leaflet/leaflet.css" />
        <script src="https://www.onemap.gov.sg/web-assets/libs/leaflet/onemap-leaflet.js"></script>
        <style>
            body {{ margin: 0; padding: 0; font-family: sans-serif; }}
            #mapdiv {{ height: 100vh; width: 75%; float: left; }}
            #sidebar {{ height: 100vh; width: 25%; float: right; padding: 20px; box-sizing: border-box; overflow-y: auto; background: #f8f9fa; border-left: 1px solid #ddd; }}

            img.huechange {{ filter: hue-rotate(240deg); }}

            .coord-box {{ background: white; padding: 15px; margin-bottom: 15px; border: 1px solid #ccc; border-radius: 5px; box-shadow: 0 2px 5px rgba(0,0,0,0.1); }}
            .copy-btn {{ background: #28a745; color: white; border: none; padding: 8px 12px; cursor: pointer; border-radius: 4px; font-size: 14px; width: 100%; }}
            .copy-btn:hover {{ background: #218838; }}
            
            .list-section {{ margin-bottom: 20px; }}
            .list-header {{ font-size: 0.85em; text-transform: uppercase; color: #666; border-bottom: 2px solid #ddd; margin-bottom: 10px; padding-bottom: 5px; }}
            
            .item {{ padding: 10px; border-bottom: 1px solid #eee; cursor: pointer; transition: background 0.2s; background: white; }}
            .item:hover {{ background: #e9ecef; }}
            .item.missing {{ border-left: 4px solid #dc3545; }}
            .item.complete {{ border-left: 4px solid #28a745; }}
            
            .tag {{ font-size: 0.75em; padding: 2px 5px; border-radius: 3px; color: white; float: right; }}
            .tag-reloc {{ background: #007bff; }}
            .tag-new {{ background: #6f42c1; }}
        </style>
    </head>
    <body>
        <div id='mapdiv'></div>
        <div id='sidebar'>
            <h2>📍 Coordinate Picker</h2>
            
            <div id="selected-coords" class="coord-box" style="display:none;">
                <h4 style="margin-top:0;">Selected Location</h4>
                <div id="latlon-display" style="font-family: monospace; font-size: 1.2em; margin-bottom: 10px;"></div>
                <button class="copy-btn" onclick="copyCoords()">📋 Copy Coordinates</button>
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
    
        <script>
            // --- DATA ---
            const allItems = {json.dumps(all_map_items)};
    
            // --- MAP INIT ---
            let map = L.map('mapdiv').setView([1.3521, 103.8198], 12);
            
            L.tileLayer('https://www.onemap.gov.sg/maps/tiles/Default/{{z}}/{{x}}/{{y}}.png', {{
                detectRetina: true,
                maxZoom: 19,
                minZoom: 11,
                attribution: 'OneMap | SLA'
            }}).addTo(map);
    
            // --- PLOT ITEMS ---
            var greenIcon = L.divIcon({{
                className: 'custom-div-icon',
                html: `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="36" height="36">
                         <path fill="#28a745" stroke="#1e7e34" stroke-width="1" d="M12 0C7.58 0 4 3.58 4 8c0 5.25 7 13 7 13s7-7.75 7-13c0-4.42-3.58-8-8-8z"/>
                         <circle cx="12" cy="8" r="3" fill="white"/>
                       </svg>`
            }});

            allItems.forEach(item => {{
                
                // 1. RELOCATION LOGIC
                if (item.type === 'Relocation') {{
                    // Red Dot (Old)
                    L.circleMarker([item.old_lat, item.old_lon], {{
                        color: 'red', fillColor: '#f03', fillOpacity: 0.8, radius: 6
                    }}).addTo(map).bindPopup(`<b>${{item.code}} (Current)</b><br>${{item.road}}`);
    
                    // Red Circle (Radius) - INTERACTIVE FALSE allows clicking through it
                    L.circle([item.old_lat, item.old_lon], {{
                        color: 'red', fillColor: '#f03', fillOpacity: 0.1, weight: 1,
                        radius: item.dist,
                        interactive: false 
                    }}).addTo(map);
    
                    // Green Pin (New) - If exists
                    if (item.has_coords) {{
                        L.marker([item.new_lat, item.new_lon], {{
                            icon: new L.Icon.Default({{ className: 'huechange' }})
                        }}).addTo(map).bindPopup(`<b>${{item.code}} (New)</b><br>Proposed Location`);
                        
                        // Dotted Line
                        L.polyline([[item.old_lat, item.old_lon], [item.new_lat, item.new_lon]], {{
                            color: 'black', dashArray: '5, 5', weight: 2
                        }}).addTo(map);
                    }}
                }}
                
                // 2. NEW STOP LOGIC
                else if (item.type === 'New Stop') {{
                    if (item.has_coords) {{
                        L.marker([item.new_lat, item.new_lon], {{
                            icon: new L.Icon.Default({{ className: 'huechange' }})
                        }}).addTo(map).bindPopup(`<b>New Stop ${{item.code}}</b><br>${{item.road}}`);
                    }}
                }}
            }});
    
            // --- CLICK LISTENER ---
            let pickMarker;
            map.on('click', function(e) {{
                if (pickMarker) map.removeLayer(pickMarker);
                pickMarker = L.marker(e.latlng).addTo(map);
                
                document.getElementById('selected-coords').style.display = 'block';
                document.getElementById('latlon-display').innerText = 
                    e.latlng.lat.toFixed(6) + ", " + e.latlng.lng.toFixed(6);
            }});
    
            function copyCoords() {{
                const text = document.getElementById('latlon-display').innerText;
                navigator.clipboard.writeText(text);
                alert("Copied: " + text);
            }}
    
            // --- POPULATE SIDEBAR ---
            const divMissing = document.getElementById('list-missing');
            const divComplete = document.getElementById('list-complete');
    
            allItems.forEach(item => {{
                const div = document.createElement('div');
                div.className = item.has_coords ? 'item complete' : 'item missing';
                
                const tagClass = item.type === 'Relocation' ? 'tag-reloc' : 'tag-new';
                
                div.innerHTML = `
                    <div>
                        <span class="tag ${{tagClass}}">${{item.type}}</span> 
                        <b>${{item.code}}</b>
                    </div>
                    <div style="margin-top:4px; font-size:0.9em; color:#555;">${{item.info}}</div>
                    <div style="font-size:0.8em; color:#888;">${{item.road}}</div>
                `;
                
                // CLICK TO ZOOM LOGIC
                div.onclick = () => {{
                    let targetLat, targetLon;
                    
                    // Priority: Zoom to Old location (to see context), else New location
                    if (item.old_lat) {{
                        targetLat = item.old_lat;
                        targetLon = item.old_lon;
                    }} else if (item.new_lat) {{
                        targetLat = item.new_lat;
                        targetLon = item.new_lon;
                    }} else {{
                        // Fallback for New Stop with no coords
                        targetLat = 1.3521; 
                        targetLon = 103.8198;
                    }}
    
                    map.setView([targetLat, targetLon], 18);
                    
                    // Open popup
                    L.popup()
                        .setLatLng([targetLat, targetLon])
                        .setContent(`<b>${{item.code}}</b><br>Click map to pick coordinates.`)
                        .openOn(map);
                }};
    
                if (item.has_coords) {{
                    divComplete.appendChild(div);
                }} else {{
                    divMissing.appendChild(div);
                }}
            }});
    
        </script>
    </body>
    </html>
    """

    # 4. Download Button
    st.download_button(
        label="Download Map Tool (HTML)",
        data=html_content,
        file_name="bus_stop_map_tool.html",
        mime="text/html"
    )

# --- TAB 3: REVIEW ---
with tab3:
    st.header("Release Management")
    
    # Determine Dates
    today = datetime.now().date()
    next_commit = utils.get_next_commit_date(today)
    is_commit_day = (today == next_commit)
    
    # Display Status
    col1, col2, col3 = st.columns(3)
    col1.metric("Today's Date", str(today))
    col2.metric("Next Commit Cycle", str(next_commit), 
                delta="Today" if is_commit_day else f"{(next_commit - today).days} days away")

    # Logic Control
    # We allow the user to override the date for testing, but default to the rule
    target_date = st.date_input(
        "Filter Changes Effective By:", 
        value=next_commit,
        help="Only changes effective on or before this date will be included in the commit."
    )
    
    st.divider()

    # --- BST UPLOAD FOR IMPACT ANALYSIS ---
    st.subheader("🔍 Service Impact Analysis (Optional)")
    st.markdown("Upload the **Full BST** to see which services are affected by these link changes.")
    
    bst_impact_file = st.file_uploader("Upload Full BST (4 Sheets)", type=["xlsx"], key="bst_impact")
    
    # Parse BST immediately if uploaded (cache this in session state ideally, but simple var works for now)
    link_svc_map = None
    if bst_impact_file:
        with st.spinner("Parsing BST for Service Mapping..."):
            link_svc_map, err = utils.parse_bst_for_service_mapping(bst_impact_file)
            if err:
                st.error(f"Error parsing BST: {err}")
            else:
                st.success("BST Parsed. Preview will now include affected services.")

    st.divider()

    col_act, col_info = st.columns([1, 3])

    with col_act:
        if st.button("Calculate Impact Preview"):
            link_df, stop_df, ids, future_df = service.calculate_preview(target_date=target_date)

            if link_svc_map and not link_df.empty:
                link_df = service.enrich_preview_with_services(link_df, link_svc_map)
            
            st.session_state.preview_links = link_df
            st.session_state.preview_stops = stop_df
            st.session_state.preview_ids = ids # Store ids to know count
            st.session_state.preview_future = future_df
            st.session_state.preview_calculated = True
    
    # 4. Display results
    if st.session_state.get("preview_calculated", False):

        # --- FUTURE ITEMS DROPDOWN --- 
        future_df = st.session_state.get("preview_future", pd.DataFrame())
        
        if not future_df.empty:
            count = len(future_df)
            st.info(f"**{count} changes are held back** (Effective after {target_date}).")
            
            with st.expander(f"View {count} Future Changes"):
                future_display = future_df.copy()
                future_display['Summary'] = future_display.apply(utils.format_request_summary, axis=1)
                
                st.dataframe(
                    future_display[['EFFECTIVE_DATE', 'REQUEST_TYPE', 'Summary', 'CREATED_BY']],
                    use_container_width=True,
                    column_config={
                        "EFFECTIVE_DATE": st.column_config.DateColumn("Effective Date"),
                        "REQUEST_TYPE": "Type",
                        "CREATED_BY": "User"
                    }
                )
        else:
            st.success("No future changes pending.")

        st.divider()
        
        # --- 1. LINK IMPACTS ---
        st.subheader("1. Network Link Updates")
        link_df = st.session_state.preview_links
        if not link_df.empty:
            # Define columns to show
            base_cols = [
                'START_NODE',
                'END_NODE',
                'DISTANCE_KM',
                'EFFECTIVE_DATE',
                'CHANGE_REASON'
            ]

            # Add Operator columns if they exist (meaning BST was uploaded)
            op_cols = ["SBST", "SMRT", "TTS", "GAS"]
            final_cols = base_cols + [c for c in op_cols if c in link_df.columns]
            
            st.dataframe(
                link_df[final_cols].sort_values("CHANGE_REASON"), 
                use_container_width=True,
                column_config={
                    "EFFECTIVE_DATE": st.column_config.DateColumn("Effective Date"),
                    "DISTANCE_KM": st.column_config.NumberColumn("New Dist (km)", format="%.4f"),
                    "SBST": st.column_config.TextColumn("SBST Svcs", width="medium"),
                    "SMRT": st.column_config.TextColumn("SMRT Svcs", width="medium"),
                    "TTS": st.column_config.TextColumn("TTS Svcs", width="medium"),
                    "GAS": st.column_config.TextColumn("GAS Svcs", width="medium"),
                },
                hide_index=True
            )
            st.caption(f"Total Links Affected: {len(link_df)}")
        else:
            st.info("No links will be modified.")

        st.divider()

        # --- 2. BUS STOP IMPACTS ---
        st.subheader("2. Bus Stop Updates")
        stop_df = st.session_state.preview_stops
        if not stop_df.empty:
            # Reorder columns for readability
            display_cols = [
                'STOP_CODE',
                'ROAD_NAME',
                'LATITUDE',
                'LONGITUDE',
                'CHANGE_REASON',
                'EFFECTIVE_DATE'
            ]
            st.dataframe(
                stop_df[display_cols], 
                use_container_width=True,
                hide_index=True
            )
            st.caption(f"Total Stops Affected: {len(stop_df)}")
        else:
            st.info("No bus stops will be modified.")
        
        st.divider()

        # --- COMMIT BUTTON ---
        # Only show commit if there is something to commit
        if not link_df.empty or not stop_df.empty:
            if st.button("Commit to Live Network", type="primary"):
                with st.spinner("Committing transaction..."):
                    ok, msg = service.commit_batch("Batch Update")
                    if ok:
                        st.success(msg)
                        # Clear state
                        del st.session_state.preview_links
                        del st.session_state.preview_stops
                        st.session_state.preview_calculated = False
                        st.rerun()
                    else:
                        st.error(msg)
        else:
            st.warning("Nothing to commit.")

# --- TAB 4: HISTORY & CORRECTIONS --- 
with tab4:
    st.header("History, Audit & Corrections")

    # Sub-tabs for different historical tasks
    t_timeline, t_snapshot, t_admin = st.tabs(["🔍 Item Timeline & Corrections", "📅 Masterlist Snapshot", "⚠️ Admin Tools"])

    # --- SUB-TAB 1: TIMELINE & CORRECTIONS ---
    with t_timeline:
        st.markdown("Search for a specific Bus Stop or Link to see its full history and **correct mistakes**.")
        
        search_type = st.selectbox("Search For:", ["Bus Stop", "Link"], key="hist_search_type")
        
        if search_type == "Bus Stop":
            code = st.text_input("Enter Bus Stop Code (e.g. 12345)", key="hist_stop_code")
            if st.button("Show History", key="btn_hist_stop"):
                if code:
                    df = repo.get_stop_history(code)
                    if not df.empty:
                        st.dataframe(
                            df, 
                            use_container_width=True,
                            column_config={
                                "VALID_FROM": st.column_config.DatetimeColumn("Valid From", format="D MMM YYYY, h:mm a"),
                                "VALID_TO": st.column_config.DatetimeColumn("Valid To", format="D MMM YYYY, h:mm a"),
                                "LATITUDE": st.column_config.NumberColumn("Lat", format="%.6f"),
                                "LONGITUDE": st.column_config.NumberColumn("Lon", format="%.6f"),
                            }
                        )
                    else:
                        st.info("No history found for this stop.")
        
        elif search_type == "Link":
            c1, c2 = st.columns(2)
            start = c1.text_input("Start Node", key="hist_link_start")
            end = c2.text_input("End Node", key="hist_link_end")
            
            if st.button("Show History", key="btn_hist_link"):
                if start and end:
                    df = repo.get_link_history(start, end)
                    if not df.empty:
                        st.dataframe(
                            df, 
                            use_container_width=True,
                            column_config={
                                "VALID_FROM": st.column_config.DatetimeColumn("Valid From", format="D MMM YYYY, h:mm a"),
                                "VALID_TO": st.column_config.DatetimeColumn("Valid To", format="D MMM YYYY, h:mm a"),
                                "DISTANCE_KM": st.column_config.NumberColumn("Dist (km)", format="%.4f"),
                            }
                        )
                    else:
                        st.info("No history found for this link.")

        st.divider()
        st.subheader("🛠️ Recent Commits (Correction Mode)")
        st.markdown("Select a recent commit below to **Revert & Re-stage** (Fix a mistake).")
        
        # Show recent commits for correction workflow
        recent_commits = repo.get_recent_commits(limit=20)
        if not recent_commits.empty:
            recent_commits['Summary'] = recent_commits.apply(utils.format_request_summary, axis=1)
            
            selection = st.dataframe(
                recent_commits[['EFFECTIVE_DATE', 'REQUEST_TYPE', 'Summary', 'CREATED_BY']],
                use_container_width=True,
                on_select="rerun",
                selection_mode="single-row",
                key="hist_selection"
            )
            
            if selection.selection.rows:
                idx = selection.selection.rows[0]
                row = recent_commits.iloc[idx]
                
                if row['REQUEST_TYPE'] == 'RELOCATE':
                    st.info(f"Selected: **{row['Summary']}**")
                    if st.button("Start Correction Workflow", type="primary"):
                        ok, msg, original_data = service.prepare_correction(row['REQUEST_ID'], user)
                        if ok:
                            st.success(msg)
                            st.session_state.correction_data = original_data
                            # Switch to Tab 1 logic (User must manually click Tab 1, or we use JS hack, 
                            # but usually a message is enough)
                            st.warning("👉 Go to **Tab 1 (Input Changes)** now. The form is pre-filled for you.")
                        else:
                            st.error(msg)
                else:
                    st.info("Only Relocations can be corrected via this workflow. Use Remeasurement for others.")

    # --- SUB-TAB 2: SNAPSHOT ---
    with t_snapshot:
        st.markdown("View the state of the network as it existed on a specific date.")
        
        c1, c2 = st.columns([1, 3])
        snap_date = c1.date_input("Select Date", value=date.today(), key="snap_date")
        
        if c1.button("Load Snapshot", key="btn_snap"):
            with st.spinner("Traveling back in time..."):
                snap_ts = datetime.combine(snap_date, datetime.max.time())
                df = repo.get_masterlist_snapshot(snap_ts)
                
                if not df.empty:
                    st.success(f"Found {len(df)} active links on {snap_date}.")
                    st.dataframe(
                        df, 
                        use_container_width=True,
                        column_config={
                            "VALID_FROM": st.column_config.DatetimeColumn("Active Since", format="D MMM YYYY"),
                            "DISTANCE_KM": st.column_config.NumberColumn("Dist (km)", format="%.4f")
                        }
                    )
                    csv = df.to_csv(index=False).encode('utf-8')
                    st.download_button("📥 Download Snapshot (CSV)", csv, f"masterlist_{snap_date}.csv", "text/csv")
                else:
                    st.warning("No data found for this date.")

    # --- SUB-TAB 3: ADMIN --- 
    with t_admin:
        st.header("Admin: System Bootstrap")
        st.warning("These actions will WIPE the existing database and replace it with the uploaded file. Use only for initialization.")
    
        col_stops, col_links = st.columns(2)
    
        # --- 1. Overwrite Stops ---
        with col_stops:
            st.subheader("1. Upload Bus Stops")
            st.markdown("*Required Headers:* `Bus Stop Code`, `Road Name`, `Latitude`, `Longitude`, `Brief Description of Changes`")
            
            file_stops = st.file_uploader("Bus Stops Excel", type=["xlsx"], key="admin_stops")
            
            if st.button("Overwrite Bus Stops", type="primary"):
                if file_stops:
                    try:
                        df = pd.read_excel(file_stops)
    
                        # 1. Standardize Headers
                        df.columns = df.columns.str.strip()
                        
                        # 2. Map Excel headers to DB columns
                        # Adjust these keys based on the actual Excel file headers
                        df = df.rename(columns={
                            "Bus Stop Code": "STOP_CODE",
                            "Road Name": "ROAD_NAME",
                            "Latitude": "LATITUDE",
                            "Longitude": "LONGITUDE",
                            "Brief Description of Changes": "DESCRIPTION"
                        })
                        
                        # 3. Validate Required Columns
                        required = ["STOP_CODE", "ROAD_NAME", "LATITUDE", "LONGITUDE"]
                        missing = [c for c in required if c not in df.columns]
                        
                        if missing:
                            st.error(f"Missing columns: {missing}")
                            st.stop()
                            
                        # 4. Clean Data
                        df['STOP_CODE'] = df['STOP_CODE'].astype(str).str.strip()
                        df['LATITUDE'] = pd.to_numeric(df['LATITUDE'], errors='coerce')
                        df['LONGITUDE'] = pd.to_numeric(df['LONGITUDE'], errors='coerce')
                        
                        # 4. Identify Bad Rows
                        # A row is bad if Lat OR Lon is NaN (Not a Number)
                        mask_invalid = df['LATITUDE'].isna() | df['LONGITUDE'].isna()
    
                        bad_rows = df[mask_invalid]
                        valid_rows = df[~mask_invalid].copy()
    
                        # 5. Process Valid Rows
                        if not valid_rows.empty:
                            with st.spinner("Overwriting..."):
                                repo.admin_overwrite_stops(valid_rows)
                            st.success(f"Successfully uploaded {len(valid_rows)} stops.")
                        else:
                            st.error("No valid stops found in file.")
    
                        # 6. Report Invalid Rows
                        if not bad_rows.empty:
                            skipped_codes = bad_rows['STOP_CODE'].tolist()
                            st.warning(f"**Skipped {len(bad_rows)} rows due to invalid coordinates:**")
                            
                            # Show the list in an expander so it doesn't clutter the screen
                            with st.expander("View Skipped Bus Stop Codes"):
                                st.write(", ".join(skipped_codes))
                                st.dataframe(bad_rows[['STOP_CODE', 'LATITUDE', 'LONGITUDE']])
    
                    except Exception as e:
                        st.error(f"Error: {e}")
                else:
                    st.error("Please upload a file.")
    
        # --- 2. Overwrite Links ---
        with col_links:
            st.subheader("2. Upload Network Links")
            st.markdown("""
            *Required Headers:* 
            * `Bus Stop Pairs` (e.g. '12345-67890')
            * `Link Distance` (km)
            """)
            
            file_links = st.file_uploader("Links Excel", type=["xlsx"], key="admin_links")
            
            if st.button("Overwrite Links", type="primary"):
                if file_links:
                    try:
                        df = pd.read_excel(file_links)
                        
                        # 1. Standardize Headers (Strip whitespace)
                        df.columns = df.columns.str.strip()
                        
                        # 2. Check for required columns
                        # Note: Ignore Description/Effective Date for the bootstrap 
                        # because this is the "Initial State" (Day 0).
                        if "Bus Stop Pairs" not in df.columns or "Link Distance" not in df.columns:
                            st.error(f"Missing columns. Found: {df.columns.tolist()}")
                            st.stop()
    
                        # 3. Split 'Bus Stop Pairs' into Start/End
                        # This regex looks for: (digits/chars) - (digits/chars)
                        split_data = df["Bus Stop Pairs"].astype(str).str.split('-', n=1, expand=True)
                        
                        if split_data.shape[1] != 2:
                            st.error("Error parsing pairs. Ensure format is 'Start-End'.")
                            st.stop()
                            
                        df["START_NODE"] = split_data[0].str.strip()
                        df["END_NODE"] = split_data[1].str.strip()
                        
                        # 4. Rename Distance Column
                        df["DISTANCE_KM"] = df["Link Distance"]
                        
                        # 5. Clean Types
                        df["DISTANCE_KM"] = pd.to_numeric(df["DISTANCE_KM"], errors='coerce')
                        
                        # Drop rows where parsing failed
                        initial_count = len(df)
                        df = df.dropna(subset=["START_NODE", "END_NODE", "DISTANCE_KM"])
                        final_count = len(df)
                        
                        if initial_count != final_count:
                            st.warning(f"Dropped {initial_count - final_count} invalid rows (bad format or empty distance).")
    
                        # 6. Send to Repo
                        with st.spinner("Overwriting..."):
                            repo.admin_overwrite_links(df, "Initial Bootstrap from Excel")
                        
                        st.success(f"Successfully uploaded {len(df)} links.")
                            
                    except Exception as e:
                        st.error(f"Error processing file: {e}")
                else:
                    st.error("Please upload a file.")
    

# --- TAB 5: LIVE ---
with tab5:
    st.header("Live Network")
    live_df = repo.get_live_links()
    live_df['Bus Stop Pairs'] = live_df['START_NODE'].astype(str) + "-" + live_df['END_NODE'].astype(str)
    st.dataframe(
        live_df[[
            'Bus Stop Pairs',
            'DISTANCE_KM',
            'CHANGE_REASON',
            'VALID_FROM'
        ]],
        column_config={
            'Bus Stop Pairs': st.column_config.TextColumn("Bus Stop Pairs"),
            'DISTANCE_KM': st.column_config.NumberColumn("Link Distance"),
            'CHANGE_REASON': st.column_config.TextColumn("Brief Description of Changes"),
            'VALID_FROM': st.column_config.DateColumn("Effective Date")
        }
    )
    
    st.metric("Active Links", len(live_df))

# --- TAB 6: BST VALIDATION ---
with tab6:
    st.header("Bus Service Table (BST) Validation")
    full_bst_tab, svc_bst_tab = st.tabs(["Full Network BST (4 Sheets)", "Single Service BST (2 Sheets)"])

    # --- MODE 1: FULL NETWORK ---
    with full_bst_tab:
        st.markdown("""
        Upload the **Bus Service Table** workbook (containing sheets: SBST, SMRT, TTS, GAS) to verify link distances.
        
        **Logic:**
        1. Reads `NEXT_MARKER_DIST` between sequential stops (`VARIANT_SVCE_ID`).
        2. Compares this distance against the **Live Network**.
        3. Flags discrepancies > 10m or missing links.
        """)
        
        bst_file = st.file_uploader("Upload BST Excel", type=["xlsx"], key="bst_upload")
        
        if bst_file:
            if st.button("Analyze & Compare", type="primary"):
                with st.spinner("Parsing BST and comparing with Live Network..."):
                    # 1. Parse
                    bst_links_df, error = utils.parse_bst_file(bst_file)
                    
                    if error:
                        st.error(f"Error parsing file: {error}")
                    elif bst_links_df.empty:
                        st.warning("No links found in the uploaded file. Check sheet names and headers.")
                    else:
                        # 2. Compare
                        results = service.validate_bst_distances(bst_links_df)
                        
                        # 3. Display Results
                        if results.empty:
                            st.success("Perfect Match! All BST links match Live Network distances.")
                        else:
                            st.error(f"Found {len(results)} discrepancies.")
                            
                            # Filters
                            st.markdown("### Discrepancy Report")
                            
                            # Split into Mismatch vs Missing
                            mismatches = results[results['Status'] == 'Mismatch']
                            missing = results[results['Status'] == 'Missing in Live']
                            
                            t_mis, t_gone = st.tabs([f"Distance Mismatches ({len(mismatches)})", f"Missing Links ({len(missing)})"])
                            
                            with t_mis:
                                st.dataframe(
                                    mismatches, 
                                    use_container_width=True,
                                    column_config={
                                        "Diff (m)": st.column_config.NumberColumn("Diff (m)", format="%.1f")
                                    }
                                )
                            
                            with t_gone:
                                st.dataframe(missing, use_container_width=True)
                                
                            # Download
                            csv = results.to_csv(index=False).encode('utf-8')
                            st.download_button(
                                "Download Full Report (CSV)",
                                csv,
                                "bst_validation_report.csv",
                                "text/csv"
                            )

    # --- MODE 2: SINGLE SERVICE ---
    with svc_bst_tab:
        st.markdown("""
        **Required Sheets:** `Base Portion`, `Variant Portion Detail`
        
        **Logic:**
        1. Resolves `Marker Id` to `Bus Stop Code` using database mapping (handles -999 logic).
        2. Joins Base and Variant data to form links.
        3. Validates distances for **Active** links only.
        """)
        
        svc_file = st.file_uploader("Upload Service BST", type=["xls", "xlsx"], key="bst_svc")
        
        if svc_file and st.button("Analyze Service", type="primary"):
            with st.spinner("Resolving Marker IDs and Validating..."):
                # 1. Parse
                base_df, var_df, err = utils.parse_service_bst(svc_file)
                
                if err:
                    st.error(err)
                else:
                    # 2. Validate
                    results, warnings = service.validate_service_bst(base_df, var_df)
                    
                    # 3. Show Warnings (Marker ID issues)
                    if warnings:
                        st.warning(f"Encountered {len(warnings)} Marker ID resolution issues.")
                        with st.expander("View Resolution Warnings"):
                            for w in warnings: st.write(w)
                    
                    # 4. Show Results
                    if results.empty:
                        if not warnings:
                            st.success("Perfect Match! All active links match Live Network.")
                        else:
                            st.info("No discrepancies found in resolved links.")
                    else:
                        st.error(f"Found {len(results)} discrepancies.")
                        
                        mismatches = results[results['Status'] == 'Mismatch']
                        missing = results[results['Status'] == 'Missing in Live']

                        col_cfg = {
                            "Link": st.column_config.TextColumn("Stop Code Pair", width="medium"),
                            "Marker Pair": st.column_config.TextColumn("Marker ID Pair", width="medium"),
                            "Seq Pair": st.column_config.TextColumn("Seq ID Pair", width="small"),
                            "Diff (m)": st.column_config.NumberColumn("Diff (m)", format="%.1f")
                        }
                        
                        t1, t2 = st.tabs([f"Mismatches ({len(mismatches)})", f"❌ Missing ({len(missing)})"])
                        with t1:
                            st.dataframe(mismatches, use_container_width=True)
                        with t2: 
                            st.dataframe(missing, use_container_width=True)
