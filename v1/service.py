import pandas as pd
import json
from datetime import date, datetime
from models import RelocationPayload, RemeasurePayload, NewLinkPayload, NewStopPayload

class NetworkService:
    def __init__(self, repo):
        self.repo = repo

    # -- HELPER FUNCTIONS ---
    
    def _get_pending_payloads(self, req_type):
        """Helper to get list of payloads for a specific request type."""
        pending = self.repo.get_pending_requests()
        if pending.empty: return []
        
        # Filter by type
        filtered = pending[pending['REQUEST_TYPE'] == req_type]
        
        # Parse JSON payloads into a list of dicts
        return [json.loads(p) for p in filtered['PAYLOAD']]

    # --- VALIDATION LOGIC ---

    def _validate_relocation(self, stop_code, road, direction, dist_m, status, lat, lon, max_abs_diff_m, max_pct_diff, is_edit=False, force=False):
        """
        Validates logic for Relocations. Returns (PayloadObject, Message, WarningDict).
        WarningDict is None if success or hard error. It contains data if soft warning.
        """
        # 1. Check Live Existence
        live_stops = self.repo.get_live_stops()
        if stop_code not in live_stops['STOP_CODE'].values:
            return None, f"Error: Bus Stop {stop_code} does not exist in Live Masterlist.", None

        # 2. Check Pending Conflicts (Skip if editing self)
        if not is_edit:
            pending_relocs = self._get_pending_payloads('RELOCATE')
            for p in pending_relocs:
                if p['stop_code'] == stop_code:
                    return None, f"Error: Bus Stop {stop_code} already has a pending Relocation.", None

        # 3. Rounding Logic
        rounded_dist = round(dist_m / 10) * 10

        if rounded_dist == 0:
            return None, f"Ignored: Distance {dist_m}m rounds to 0m. No effective change.", None

        # 4. Part of at least 1 link check
        live_links = self.repo.get_live_links()
        affected_links = live_links[(live_links['START_NODE'] == stop_code) | (live_links['END_NODE'] == stop_code)]

        if affected_links.empty:
            return None, f"Error: Stop {stop_code} is not connected to any links in the Live Network.", None

        # 5. Threshold Check
        if not force:
            warnings = []
            for _, link in affected_links.iterrows():
                original_dist_m = link['DISTANCE_KM'] * 1000

                # Calculate New Distance for this specific link
                # If start node, Upstream movement adds to link distance, Downstream subtracts.
                change = rounded_dist if direction == 'Upstream' else -rounded_dist
                # Opposite for end node
                if link['END_NODE'] == stop_code:
                    change = -change
                
                new_dist_m = original_dist_m + change
                
                abs_diff = abs(new_dist_m - original_dist_m)
                pct_diff = 0
                if original_dist_m > 0:
                    pct_diff = (abs_diff / original_dist_m) * 100
                
                # Check Thresholds
                if abs_diff > max_abs_diff_m or pct_diff > max_pct_diff:
                    warnings.append({
                        "link": f"{link['START_NODE']}-{link['END_NODE']}",
                        "old": original_dist_m,
                        "new": new_dist_m,
                        "diff": abs_diff,
                        "pct": pct_diff
                    })
            
            if warnings:
                # Return None payload, but provide Warning Data
                return None, "Threshold Exceeded", warnings
                  
        # 5. Build Payload
        try:
            payload = RelocationPayload(
                stop_code=stop_code,
                road_name=road,
                direction=direction, 
                distance_m=rounded_dist,
                status=status, 
                new_latitude=lat,
                new_longitude=lon,
            )
            return payload, f"Distance rounded to {int(rounded_dist)}m", None
        except Exception as e:
            return None, str(e), None

    def _validate_remeasurement(self, start, end, dist_km, max_abs_diff_m, max_pct_diff, is_edit=False, force=False):
        reason = "Remeasurement of link"
        
        # 1. Check Live Existence
        live_links = self.repo.get_live_links()
        match = live_links[(live_links['START_NODE'] == start) & (live_links['END_NODE'] == end)]
        
        if match.empty:
            return None, f"Error: Link {start}-{end} does not exist.", None

        # 2. Check Pending Conflicts
        if not is_edit:
            pending = self._get_pending_payloads('REMEASURE')
            for p in pending:
                if p['start_node'] == start and p['end_node'] == end:
                    return None, f"Error: Link {start}-{end} already has a pending Remeasurement.", None

        # 3. Threshold Check
        original_dist_km = match.iloc[0]['DISTANCE_KM']
        diff_km = abs(dist_km - original_dist_km)
        diff_m = diff_km * 1000
        if not force:
            warnings = []
            
            # Check 1: Absolute
            if diff_m > max_abs_diff_m:
                warnings.append({
                    "link": f"{start}-{end}",
                    "old": original_dist_km * 1000,
                    "new": dist_km * 1000,
                    "diff": diff_m,
                    "pct": 0 # Placeholder
                })
                
            # Check 2: Percentage
            elif original_dist_km > 0:
                pct_change = (diff_km / original_dist_km) * 100
                if pct_change > max_pct_diff:
                    warnings.append({
                        "link": f"{start}-{end}",
                        "old": original_dist_km * 1000,
                        "new": dist_km * 1000,
                        "diff": diff_m,
                        "pct": pct_change
                    })
            
            if warnings:
                return None, "WARNING_THRESHOLD", warnings
                
        # 4. Build Payload
        try:
            payload = RemeasurePayload(
                start_node=start,
                end_node=end,
                distance_km=dist_km,
                reason=reason
            )
            return payload, "Validated", None
        except Exception as e:
            return None, str(e), None

    def _validate_new_stop(self, code, road, lat, lon, is_edit=False):
        desc = f"New BS along {road}"
        # 1. Check Live
        live_stops = self.repo.get_live_stops()
        if code in live_stops['STOP_CODE'].values:
            return None, f"Error: Bus Stop {code} already exists."

        # 2. Check Pending
        if not is_edit:
            pending = self._get_pending_payloads('NEW_STOP')
            for p in pending:
                if p['stop_code'] == code:
                    return None, f"Error: Bus Stop {code} is already pending."

        try:
            payload = NewStopPayload(stop_code=code, road_name=road, latitude=lat, longitude=lon, description=desc)
            return payload, None
        except Exception as e:
            return None, str(e)

    def _validate_new_link(self, start, end, dist, date, is_edit=False):
        # 1. Check Live Existence (Should NOT exist)
        live_links = self.repo.get_live_links()
        exists = ((live_links['START_NODE'] == start) & (live_links['END_NODE'] == end)).any()
        if exists:
            return None, f"Error: Link {start}-{end} already exists in Live Network."

        # 2. Check Pending Conflicts
        if not is_edit:
            pending = self._get_pending_payloads('NEW_LINK')
            for p in pending:
                if p['start_node'] == start and p['end_node'] == end:
                    return None, f"Error: Link {start}-{end} is already pending creation."

        # 3. Validate Nodes & Dates
        # (Reusing the logic from previous answer, condensed here)
        live_stops = self.repo.get_live_stops()['STOP_CODE'].tolist()
        pending_df = self.repo.get_pending_requests()
        pending_dates = {}
        if not pending_df.empty:
            for _, row in pending_df[pending_df['REQUEST_TYPE'] == 'NEW_STOP'].iterrows():
                p = json.loads(row['PAYLOAD'])
                # Convert EFFECTIVE_DATE to date if it's a string or Timestamp
                eff_date = row['EFFECTIVE_DATE']
                if isinstance(eff_date, str):
                    eff_date = pd.to_datetime(eff_date).date()
                elif hasattr(eff_date, 'date'):
                    eff_date = eff_date.date()
                pending_dates[p['stop_code']] = eff_date

        for node in [start, end]:
            if node in live_stops:
                continue
            if node in pending_dates:
                if date < pending_dates[node]:
                    return None, f"Stop {node} is effective later ({pending_dates[node]}) than this link."
                continue
            return None, f"Stop {node} does not exist (Live or Pending)."

        try:
            payload = NewLinkPayload(
                start_node=start,
                end_node=end,
                distance_km=dist,
            )
            return payload, None
        except Exception as e:
            return None, str(e)
            
    # --- ADD CHANGES TO STAGE ---
    
    def add_relocation(self, stop_code, road, direction, dist_m, status, date, user, max_abs, max_pct, lat=None, lon=None, force=False):
        payload, msg, warnings = self._validate_relocation(stop_code, road, direction, dist_m, status, lat, lon, max_abs, max_pct, is_edit=False, force=force)
        
        if warnings:
            return False, "WARNING_THRESHOLD", warnings
        
        if not payload:
            return False, msg, None
        
        self.repo.stage_request("RELOCATE", payload.dict(), user, date)
        return True, f"Relocation Staged. {msg}", None
    
    def add_remeasurement(self, start, end, dist, date, user, max_abs, max_pct, force=False):
        payload, msg, warnings = self._validate_remeasurement(start, end, dist, max_abs, max_pct, is_edit=False, force=force)

        if warnings:
            return False, "WARNING_THRESHOLD", warnings
        
        if not payload: 
            return False, msg, None
        
        self.repo.stage_request("REMEASURE", payload.dict(), user, date)
        return True, "Remeasurement Staged", None

    def add_new_stop(self, code, road, lat, lon, date, user):
        payload, msg = self._validate_new_stop(code, road, lat, lon, is_edit=False)
        if not payload:
            return False, msg
        
        self.repo.stage_request("NEW_STOP", payload.dict(), user, date)
        return True, "New Stop Staged"
    
    def add_new_link(self, start, end, dist, date, user):
        payload, msg = self._validate_new_link(start, end, dist, date, is_edit=False)
        if not payload:
            return False, msg
        
        self.repo.stage_request("NEW_LINK", payload.dict(), user, date)
        return True, "New Link Staged"

    # --- EDIT STAGED CHANGES -- 
    
    def edit_relocation(self, req_id, stop_code, road, direction, dist_m, status, date, user, max_abs, max_pct, lat=None, lon=None, force=False):
        # Pass is_edit=True to skip "Already Pending" check
        payload, msg, warnings = self._validate_relocation(stop_code, road, direction, dist_m, status, lat, lon, max_abs, max_pct, is_edit=True, force=force)

        if warnings:
            return False, "WARNING_THRESHOLD", warnings
            
        if not payload:
            return False, msg, None
        
        self.repo.update_request(req_id, payload.dict(), user, date)
        return True, f"Relocation Updated. {msg}", None

    def edit_remeasurement(self, req_id, start, end, dist, date, user, max_abs, max_pct, force=False):
        payload, msg, warnings = self._validate_remeasurement(start, end, dist, max_abs, max_pct, is_edit=True, force=force)

        if warnings:
            return False, "WARNING_THRESHOLD", warnings
        
        if not payload:
            return False, msg, None
        
        self.repo.update_request(req_id, payload.dict(), user, date)
        return True, "Remeasurement Updated", None

    def edit_new_stop(self, req_id, code, road, lat, lon, date, user):
        payload, msg = self._validate_new_stop(code, road, lat, lon, is_edit=True)
        if not payload: return False, msg
        
        self.repo.update_request(req_id, payload.dict(), user, date)
        return True, "New Stop Updated"
    
    def edit_new_link(self, req_id, start, end, dist, date, user):
        payload, msg = self._validate_new_link(start, end, dist, date, is_edit=True)
        if not payload:
            return False, msg
        
        self.repo.update_request(req_id, payload.dict(), user, date)
        return True, "New Link Updated"

    # --- BULK UPLOADS ---

    def process_bulk_upload(self, upload_type, data_list, user, max_abs, max_pct, force=False):
        """
        Generic bulk processor.
        upload_type: 'RELOCATE', 'REMEASURE', 'NEW_LINK', 'NEW_STOP'
        data_list: List of dicts from the parser
        """
        success_count = 0
        errors = []
        warnings_log = []
        
        for i, item in enumerate(data_list):
            row_num = i + 2 # Excel row (header is 1)
            
            # 1. Validate based on type
            payload = None
            msg = ""
            warn_data = None
            
            if upload_type == 'RELOCATE':
                # Handle optional coords safely
                lat = item.get('new_latitude')
                lon = item.get('new_longitude')
                # Convert NaN to None
                if pd.isna(lat): lat = None
                if pd.isna(lon): lon = None
                
                payload, msg, warn_data = self._validate_relocation(
                    item['stop_code'],
                    item['road_name'],
                    item['direction'], 
                    item['distance_m'],
                    item['status'],
                    lat,
                    lon,
                    max_abs,
                    max_pct,
                    force=force
                )
                
            elif upload_type == 'REMEASURE':
                payload, msg, warn_data = self._validate_remeasurement(
                    item['start_node'],
                    item['end_node'],
                    item['distance_km'],
                    max_abs,
                    max_pct,
                    force=force
                )
                
            elif upload_type == 'NEW_LINK':
                payload, msg = self._validate_new_link(
                    item['start_node'],
                    item['end_node'],
                    item['distance_km'],
                    item['effective_date']
                )
                
            elif upload_type == 'NEW_STOP':
                payload, msg = self._validate_new_stop(
                    item['stop_code'],
                    item['road_name'],
                    item['latitude'], 
                    item['longitude'],
                )

            # 2. Stage or Log Error
            if payload:
                try:
                    self.repo.stage_request(upload_type, payload.dict(), user, item['effective_date'])
                    success_count += 1
                except Exception as e:
                    errors.append(f"Row {row_num}: DB Error - {str(e)}")
            elif msg == "WARNING_THRESHOLD":
                # Reaching here implies force=False and thresholds failed
                details = "; ".join([f"{w['link']}: {w['pct']:.1f}% change" for w in warn_data])
                errors.append(f"Row {row_num}: Threshold Exceeded ({details})")
            else:
                errors.append(f"Row {row_num}: {msg}")
                
        return success_count, errors

    # --- VIEW COMMIT-READY PREVIEW OF STAGED CHANGES --- 
    
    def calculate_preview(self, target_date=None):
        """
        The Core Logic: Reads pending requests and calculates impact on Live Data.
        Returns a DataFrame ready for committing.
        """
        if target_date is None:
            target_date = date.today()

        # A. Get all pending requests
        all_requests = self.repo.get_pending_requests()
        if all_requests.empty:
            return pd.DataFrame(), pd.DataFrame(), [], pd.DataFrame()

        # B. Filter: Only process items due by the target date
        all_requests['EFFECTIVE_DATE'] = pd.to_datetime(all_requests['EFFECTIVE_DATE']).dt.date

        # Split into Due vs Future
        requests = all_requests[all_requests['EFFECTIVE_DATE'] <= target_date].copy()
        future_requests = all_requests[all_requests['EFFECTIVE_DATE'] > target_date].copy()

        if requests.empty:
            # Return empty results for due items, but return future items
            return pd.DataFrame(), pd.DataFrame(), [], future_requests

        # --- 1. PROCESS DUE REQUESTS ---
        live_links = self.repo.get_live_links()
        live_stops = self.repo.get_live_stops()
        
        # We will build dictionaries of "Proposed Links"
        # Key: (start node, end node)
        # Value: {
        #    'delta': float,
        #    'reasons': list,
        #    'prev_id': str,
        #    'base_dist': float,
        #    'is_new': bool,
        #    'max_date': datetime
        #    }
        link_changes = {}

        # "Proposed Stops"
        # Key: stop_code
        # Value: {... stop data ...}
        stop_changes = {}
        
        processed_ids = []

        # Helper to initialize a link entry if not exists
        def get_or_init_link(start, end):
            key = (start, end)
            if key not in link_changes:
                # Check if it exists in Live
                match = live_links[(live_links['START_NODE'] == start) & (live_links['END_NODE'] == end)]
                if not match.empty:
                    base_dist = match.iloc[0]['DISTANCE_KM']
                    prev_id = match.iloc[0]['LINK_ID']
                    is_new = False
                else:
                    base_dist = 0.0
                    prev_id = None
                    is_new = True
                
                link_changes[key] = {
                    'delta': 0.0,
                    'reasons': [],
                    'prev_id': prev_id,
                    'base_dist': base_dist,
                    'is_new': is_new,
                    'override_dist': None, # Used for Remeasurements/New Links
                    'dates': []
                }
            return link_changes[key]

        # --- 2. PROCESS NEW STOPS ---
        # We process these first so we can grab their descriptions for New Links if needed
        new_stops_req = requests[requests['REQUEST_TYPE'] == 'NEW_STOP']
        new_stop_descs = {} # Map code -> description (e.g. "New BS along Road X")
        
        for _, req in new_stops_req.iterrows():
            data = json.loads(req['PAYLOAD'])
            code = data['stop_code']
            desc = data.get('description', f"New BS along {data['road_name']}") # Use description or generate
            new_stop_descs[code] = desc
            
            stop_changes[code] = {
                "STOP_CODE": code,
                "ROAD_NAME": data['road_name'],
                "LATITUDE": data['latitude'],
                "LONGITUDE": data['longitude'],
                "DESCRIPTION": data.get('description', ''),
                "CHANGE_REASON": desc,
                "CREATED_BY": req['CREATED_BY'],
                "EFFECTIVE_DATE": req["EFFECTIVE_DATE"]
            }
            processed_ids.append(req['REQUEST_ID'])

        # --- 3. PROCESS RELOCATIONS ---
        relocs = requests[requests['REQUEST_TYPE'] == 'RELOCATE']
        for _, req in relocs.iterrows():
            data = json.loads(req['PAYLOAD'])
            stop_code = data['stop_code']
            shift_km = data['distance_m'] / 1000.0
            direction = data['direction']
            eff_date = req["EFFECTIVE_DATE"]
            
            reason_text = f"Bus Stop {stop_code} along {data['road_name']} {data['status']} Relocation"

            # A. Update Stop Coordinates
            current_stop = live_stops[live_stops['STOP_CODE'] == stop_code]
            if not current_stop.empty:
                # Use new coordinates if provided, otherwise keep old ones
                # This prevents wiping out coordinates if the user left them blank
                old_lat = current_stop.iloc[0]['LATITUDE']
                old_lon = current_stop.iloc[0]['LONGITUDE']

                final_lat = data.get('new_latitude')
                final_lon = data.get('new_longitude')
                
                # If data is None (from JSON) or 0.0, fallback to old
                if final_lat is None:
                    final_lat = old_lat
                if final_lon is None:
                    final_lon = old_lon
                
                # Get existing description if available
                existing_desc = current_stop.iloc[0].get('DESCRIPTION', '') if not current_stop.empty else ''
                
                stop_changes[stop_code] = {
                    "STOP_CODE": stop_code,
                    "ROAD_NAME": data['road_name'], # Updates Road Name if changed
                    "LATITUDE": final_lat,
                    "LONGITUDE": final_lon,
                    "DESCRIPTION": existing_desc,  # Keep existing description for relocations
                    "CHANGE_REASON": reason_text,
                    "CREATED_BY": req['CREATED_BY'],
                    "VERSION_ID": "PENDING",
                    "EFFECTIVE_DATE": eff_date
                }

            # B. Update Connected Links
            affected = live_links[(live_links['START_NODE'] == stop_code) | (live_links['END_NODE'] == stop_code)]
            
            for _, link in affected.iterrows():
                entry = get_or_init_link(link['START_NODE'], link['END_NODE'])
                
                # Calculate Delta
                change = 0.0
                if link['START_NODE'] == stop_code:
                    change = shift_km if direction == 'Upstream' else -shift_km
                elif link['END_NODE'] == stop_code:
                    change = -shift_km if direction == 'Upstream' else shift_km
                
                entry['delta'] += change
                entry['reasons'].append(reason_text)
                entry['dates'].append(eff_date)
            
            processed_ids.append(req['REQUEST_ID'])

        # --- 4. PROCESS REMEASUREMENTS ---
        rems = requests[requests['REQUEST_TYPE'] == 'REMEASURE']
        for _, req in rems.iterrows():
            data = json.loads(req['PAYLOAD'])
            entry = get_or_init_link(data['start_node'], data['end_node'])
            
            entry['reasons'].append(data['reason'])
            entry['override_dist'] = data['distance_km'] # Absolute value overrides relocations
            entry['dates'].append(req['EFFECTIVE_DATE'])
            
            processed_ids.append(req['REQUEST_ID'])

        # --- 5. PROCESS NEW LINKS ---
        new_links = requests[requests['REQUEST_TYPE'] == 'NEW_LINK']
        for _, req in new_links.iterrows():
            data = json.loads(req['PAYLOAD'])
            start, end = data['start_node'], data['end_node']
            
            entry = get_or_init_link(start, end)
            
            # Build Description
            reasons = []
            
            # A. Check if Start or End is a New Stop
            if start in new_stop_descs:
                reasons.append(new_stop_descs[start])
            if end in new_stop_descs:
                reasons.append(new_stop_descs[end])

            # C. Standard reason
            reasons.append(f"New link")

            entry['reasons'].extend(reasons)
            entry['override_dist'] = data['distance_km'] # Absolute value
            entry['is_new'] = True
            entry['dates'].append(req['EFFECTIVE_DATE'])
            
            processed_ids.append(req['REQUEST_ID'])

        # --- 6. FINALIZE OUTPUT ---
        final_links = []
        for (start, end), data in link_changes.items():
            # Calculate Final Distance
            if data['override_dist'] is not None:
                final_dist = data['override_dist']
            else:
                final_dist = data['base_dist'] + data['delta']
            
            # Concatenate Reasons
            # Use dict.fromkeys to remove duplicates while preserving order
            unique_reasons = list(dict.fromkeys(data['reasons']))
            final_reason = "; ".join(unique_reasons)

            # Determine Effective Date: Take the MAX date if multiple exist
            # Convert to pandas datetime to ensure max() works, then back to date
            if data['dates']:
                final_date = max(pd.to_datetime(data['dates'])).date()
            else:
                final_date = None
            
            final_links.append({
                "START_NODE": start,
                "END_NODE": end,
                "DISTANCE_KM": round(final_dist, 4),
                "CHANGE_REASON": final_reason,
                "PREV_LINK_ID": data['prev_id'],
                "CREATED_BY": "System", # Or aggregate users
                "EFFECTIVE_DATE": final_date
            })

        # Convert Stop Dict to List
        final_stops = list(stop_changes.values())

        return pd.DataFrame(final_links), pd.DataFrame(final_stops), processed_ids, future_requests

    def enrich_preview_with_services(self, preview_df, link_svc_map):
        """
        Adds SBST, SMRT, TTS, GAS columns to the preview dataframe.
        """
        if preview_df.empty or not link_svc_map:
            return preview_df

        operators = ["SBST", "SMRT", "TTS", "GAS"]
        
        # Initialize columns
        for op in operators:
            preview_df[op] = ""

        # Iterate and lookup
        for idx, row in preview_df.iterrows():
            start = str(row['START_NODE'])
            end = str(row['END_NODE'])
            key = (start, end)
            
            if key in link_svc_map:
                data = link_svc_map[key]
                for op in operators:
                    # Join set into comma-separated string
                    svcs = sorted(list(data[op]))
                    preview_df.at[idx, op] = ", ".join(svcs)
        
        return preview_df
    
    # --- COMMIT STAGED CHANGES ---
        
    def commit_batch(self, version_comment):
        link_df, stop_df, ids, future_requests = self.calculate_preview()
        
        if link_df.empty and stop_df.empty: 
            return False, "No changes."
        
        version_id = f"{datetime.now().strftime('%Y%m%d')}_V1"
        
        # Commit Links
        if not link_df.empty:
            link_df['VERSION_ID'] = version_id
            # Pass IDs to mark link-related requests as committed
            self.repo.commit_transaction(link_df, ids, version_id)
            
        # Commit Stops
        if not stop_df.empty:
            stop_df['VERSION_ID'] = version_id
            # Pass IDs here to mark stop-related requests as committed
            self.repo.commit_stop_changes(stop_df, ids, version_id)
            
        return True, f"Committed Version {version_id}"

    # --- HISTORY / CORRECTION

    def prepare_correction(self, request_id, user):
        """
        1. Fetches the committed request.
        2. Stages an INVERSE request to undo the impact.
        3. Returns the original data so the UI can pre-fill the form for the user to 'edit'.
        """
        df = self.repo.get_committed_request(request_id)
        if df.empty: return False, "Request not found", None
        
        row = df.iloc[0]
        req_type = row['REQUEST_TYPE']
        data = json.loads(row['PAYLOAD'])
        eff_date = row['EFFECTIVE_DATE']
        
        if req_type != 'RELOCATE':
            return False, "Only Relocations can be corrected this way currently.", None

        # --- STEP 1: STAGE THE UNDO (The Inverse) ---
        # Inverse Direction
        undo_dir = 'Upstream' if data['direction'] == 'Downstream' else 'Downstream'
        
        # Stage this immediately as a pending request
        # Mark it clearly in the description
        undo_payload = RelocationPayload(
            stop_code=data['stop_code'],
            road_name=data['road_name'],
            direction=undo_dir, # Inverted
            distance_m=data['distance_m'], # Same distance
            status=data['status'],
            # Don't revert coords because the 'New Correct' move will overwrite them anyway
            new_latitude=None, 
            new_longitude=None 
        )
        
        self.repo.stage_request(
            "RELOCATE", 
            undo_payload.dict(), 
            user, 
            eff_date # Same date
        )
        
        # --- STEP 2: RETURN ORIGINAL DATA ---
        # Allow the UI to show the form with the previous (erroneous) relocation filled in, 
        # so the user can change it to the correct relocation.
        return True, "Revert staged. Please submit the corrected value below.", data
    
    
    # --- VALIDATE BST --- 

    def validate_bst_distances(self, bst_df):
        """
        Compares BST Links against Live Network Links.
        Returns: DataFrame of discrepancies.
        """
        # 1. Get Live Data
        live_links = self.repo.get_live_links()
        
        # Create a lookup dictionary for O(1) access
        # Key: (Start, End) -> Value: Distance_KM
        live_lookup = dict(zip(
            zip(live_links['START_NODE'], live_links['END_NODE']), 
            live_links['DISTANCE_KM']
        ))
        
        discrepancies = []
        
        # 2. Iterate BST Links
        for _, row in bst_df.iterrows():
            start = row['START_NODE']
            end = row['END_NODE']
            bst_dist = row['BST_DIST_KM']
            svc = row['SERVICE_INFO']
            
            key = (start, end)
            
            if key in live_lookup:
                live_dist = live_lookup[key]
                diff = abs(live_dist - bst_dist)
                
                # Threshold: Flag if difference > 10 meters (0.01 km)
                if diff > 0.01:
                    discrepancies.append({
                        "Service": svc,
                        "Link": f"{start}-{end}",
                        "BST Dist (km)": round(bst_dist, 3),
                        "Live Dist (km)": round(live_dist, 3),
                        "Diff (m)": round(diff * 1000, 1),
                        "Status": "Mismatch"
                    })
            else:
                # Link exists in BST but NOT in Live
                discrepancies.append({
                    "Service": svc,
                    "Link": f"{start}-{end}",
                    "BST Dist (km)": round(bst_dist, 3),
                    "Live Dist (km)": None,
                    "Diff (m)": None,
                    "Status": "Missing in Live"
                })
                
        return pd.DataFrame(discrepancies)

    def validate_service_bst(self, base_df, var_df):
        """
        Validates the Service-specific BST format.
        """
        warnings = []
        
        # --- STEP 1: RESOLVE MARKER IDs ---
        # Fetch mapping
        mapping_df = self.repo.get_marker_mapping()
        
        # Create lookup dicts
        # 1. Direct Map: Marker -> Code
        marker_to_code = dict(zip(mapping_df['MARKER_ID'], mapping_df['STOP_CODE']))
        
        # 2. Name Map: Name -> Code (excluding -999)
        valid_stops = mapping_df[mapping_df['STOP_CODE'] != '-999']
        name_to_code = dict(zip(valid_stops['STOP_NAME'], valid_stops['STOP_CODE']))
        
        # 3. Marker -> Name (for fallback lookup)
        marker_to_name = dict(zip(mapping_df['MARKER_ID'], mapping_df['STOP_NAME']))

        def resolve_stop_code(marker_id):
            marker_str = str(marker_id).strip()
            
            # Attempt 1: Direct Lookup
            code = marker_to_code.get(marker_str)
            
            if code and code != '-999':
                return code
            
            # Attempt 2: If -999 or missing, try lookup by Name
            stop_name = marker_to_name.get(marker_str)
            if stop_name:
                alt_code = name_to_code.get(stop_name)
                if alt_code:
                    return alt_code
            
            return None # Failed to resolve

        # Apply resolution to Base DF
        base_df['STOP_CODE'] = base_df['Marker Id'].apply(resolve_stop_code)
        
        # Log warnings for unresolved markers
        unresolved = base_df[base_df['STOP_CODE'].isna()]['Marker Id'].unique()
        for m in unresolved:
            warnings.append(f"⚠️ Marker ID {m}: Could not resolve to a valid Bus Stop Code (Check -999 mapping).")

        # --- STEP 2: MERGE BASE & VARIANT ---
        # We join on Service, Direction, and Sequence ID
        # Note: Base uses 'Base Service Id', Variant uses 'Variant Service ID'. 
        # The prompt implies Variant Service ID maps to the sequence, but Base Service ID is the master sequence.
        # Usually, Variant Service ID aligns with Base Service ID for the same stop.
        # Let's assume: Variant Service ID corresponds to Base Service ID.
        
        merged = pd.merge(
            var_df, 
            base_df[['Service Number', 'Direction Number', 'Base Service Id', 'STOP_CODE', 'Marker Id']],
            left_on=['Service Number', 'Direction Number', 'Variant Service ID'],
            right_on=['Service Number', 'Direction Number', 'Base Service Id'],
            how='left'
        )

        # --- STEP 3: CONSTRUCT LINKS ---
        links_to_validate = []
        
        # Group by Service + Direction + Variant Portion
        grouped = merged.groupby(['Service Number', 'Direction Number', 'Variant Portion ID'])
        
        for name, group in grouped:
            svc_num, dir_num, var_id = name
            
            # Sort by sequence
            group = group.sort_values('Variant Service ID')
            rows = group.to_dict('records')
            
            for i in range(len(rows) - 1):
                curr = rows[i]
                
                # Only care if the current node is active (type 2)
                if curr['Active Marker Type'] == 2:
                    start_node = curr['STOP_CODE']
                    start_marker = curr['Marker Id']
                    start_seq = curr['Variant Service ID']

                    # Find the next active node
                    end_node = None
                    end_marker = None
                    end_seq = None

                    for j in range(i + 1, len(rows)):
                        next_row = rows[j]
                        if next_row['Active Marker Type'] == 2:
                            end_node = next_row['STOP_CODE']
                            end_marker = next_row['Marker Id']
                            end_seq = next_row['Variant Service ID']
                            break

                    # If pair found                    
                    if start_node and end_node:
                        dist_m = float(curr['Next Marker Distance'] or 0)
                        dist_km = dist_m / 1000.0
                        
                        links_to_validate.append({
                            "START_NODE": start_node,
                            "END_NODE": end_node,
                            "BST_DIST_KM": dist_km,
                            "SERVICE_INFO": f"Svc {svc_num} Dir {dir_num} Var {var_id}",
                            "MARKER_PAIR": f"{start_marker}-{end_marker}",
                            "SEQ_PAIR": f"{start_seq}-{end_seq}"
                        })

        if not links_to_validate:
            return pd.DataFrame(), warnings

        # --- STEP 4: VALIDATE AGAINST LIVE ---
        # Update validate_bst_distances to preserve these new columns
        # Instead of calling the generic validator, do a custom join here 
        # to ensure the extra columns survive the process.
        bst_links_df = pd.DataFrame(links_to_validate)
        
        live_links = self.repo.get_live_links()
        live_lookup = dict(zip(
            zip(live_links['START_NODE'], live_links['END_NODE']), 
            live_links['DISTANCE_KM']
        ))
        
        discrepancies = []
        
        for _, row in bst_links_df.iterrows():
            start = row['START_NODE']
            end = row['END_NODE']
            bst_dist = row['BST_DIST_KM']
            
            key = (start, end)
            
            base_data = {
                "Service": row['SERVICE_INFO'],
                "Link": f"{start}-{end}",
                "Marker Pair": row['MARKER_PAIR'], # <--- Added
                "Seq Pair": {row['SEQ_PAIR']},     # <--- Added
                "BST Dist (km)": bst_dist,
            }

            if key in live_lookup:
                live_dist = live_lookup[key]
                diff = abs(live_dist - bst_dist)
                
                if diff > 0: # 10m threshold
                    base_data.update({
                        "Live Dist (km)": live_dist,
                        "Diff (m)": round(diff * 1000, 1),
                        "Status": "Mismatch"
                    })
                    discrepancies.append(base_data)
            else:
                base_data.update({
                    "Live Dist (km)": None,
                    "Diff (m)": None,
                    "Status": "Missing in Live"
                })
                discrepancies.append(base_data)
                
        return pd.DataFrame(discrepancies), warnings
