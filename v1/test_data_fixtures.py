"""
Test data fixtures for comprehensive testing.
Creates artificial bus network data for testing all features.
"""
import pandas as pd
from datetime import date, datetime, timedelta
import uuid


def create_test_stops():
    """Create a set of test bus stops."""
    return pd.DataFrame([
        {
            'STOP_UID': str(uuid.uuid4()),
            'STOP_CODE': '10001',
            'ROAD_NAME': 'Orchard Road',
            'LATITUDE': 1.3045,
            'LONGITUDE': 103.8322,
            'DESCRIPTION': 'Orchard MRT Station',
            'VALID_FROM': datetime.now() - timedelta(days=365),
            'VALID_TO': None,
            'VERSION_ID': 'V1_BOOTSTRAP',
            'CREATED_BY': 'ADMIN',
            'CHANGE_REASON': 'Initial Bootstrap'
        },
        {
            'STOP_UID': str(uuid.uuid4()),
            'STOP_CODE': '10002',
            'ROAD_NAME': 'Orchard Road',
            'LATITUDE': 1.3050,
            'LONGITUDE': 103.8330,
            'DESCRIPTION': 'Orchard Central',
            'VALID_FROM': datetime.now() - timedelta(days=365),
            'VALID_TO': None,
            'VERSION_ID': 'V1_BOOTSTRAP',
            'CREATED_BY': 'ADMIN',
            'CHANGE_REASON': 'Initial Bootstrap'
        },
        {
            'STOP_UID': str(uuid.uuid4()),
            'STOP_CODE': '10003',
            'ROAD_NAME': 'Orchard Road',
            'LATITUDE': 1.3055,
            'LONGITUDE': 103.8340,
            'DESCRIPTION': 'ION Orchard',
            'VALID_FROM': datetime.now() - timedelta(days=365),
            'VALID_TO': None,
            'VERSION_ID': 'V1_BOOTSTRAP',
            'CREATED_BY': 'ADMIN',
            'CHANGE_REASON': 'Initial Bootstrap'
        },
        {
            'STOP_UID': str(uuid.uuid4()),
            'STOP_CODE': '20001',
            'ROAD_NAME': 'Marina Bay',
            'LATITUDE': 1.2810,
            'LONGITUDE': 103.8540,
            'DESCRIPTION': 'Marina Bay MRT',
            'VALID_FROM': datetime.now() - timedelta(days=365),
            'VALID_TO': None,
            'VERSION_ID': 'V1_BOOTSTRAP',
            'CREATED_BY': 'ADMIN',
            'CHANGE_REASON': 'Initial Bootstrap'
        },
        {
            'STOP_UID': str(uuid.uuid4()),
            'STOP_CODE': '20002',
            'ROAD_NAME': 'Marina Bay',
            'LATITUDE': 1.2820,
            'LONGITUDE': 103.8550,
            'DESCRIPTION': 'Marina Bay Sands',
            'VALID_FROM': datetime.now() - timedelta(days=365),
            'VALID_TO': None,
            'VERSION_ID': 'V1_BOOTSTRAP',
            'CREATED_BY': 'ADMIN',
            'CHANGE_REASON': 'Initial Bootstrap'
        },
        {
            'STOP_UID': str(uuid.uuid4()),
            'STOP_CODE': '30001',
            'ROAD_NAME': 'Jurong East',
            'LATITUDE': 1.3330,
            'LONGITUDE': 103.7430,
            'DESCRIPTION': 'Jurong East MRT',
            'VALID_FROM': datetime.now() - timedelta(days=365),
            'VALID_TO': None,
            'VERSION_ID': 'V1_BOOTSTRAP',
            'CREATED_BY': 'ADMIN',
            'CHANGE_REASON': 'Initial Bootstrap'
        },
    ])


def create_test_links():
    """Create a set of test links connecting the stops."""
    return pd.DataFrame([
        {
            'LINK_ID': str(uuid.uuid4()),
            'START_NODE': '10001',
            'END_NODE': '10002',
            'DISTANCE_KM': 0.5,  # 500m
            'VALID_FROM': datetime.now() - timedelta(days=365),
            'VALID_TO': None,
            'VERSION_ID': 'V1_BOOTSTRAP',
            'CREATED_BY': 'ADMIN',
            'CHANGE_REASON': 'Initial Bootstrap'
        },
        {
            'LINK_ID': str(uuid.uuid4()),
            'START_NODE': '10002',
            'END_NODE': '10003',
            'DISTANCE_KM': 0.4,  # 400m
            'VALID_FROM': datetime.now() - timedelta(days=365),
            'VALID_TO': None,
            'VERSION_ID': 'V1_BOOTSTRAP',
            'CREATED_BY': 'ADMIN',
            'CHANGE_REASON': 'Initial Bootstrap'
        },
        {
            'LINK_ID': str(uuid.uuid4()),
            'START_NODE': '20001',
            'END_NODE': '20002',
            'DISTANCE_KM': 0.8,  # 800m
            'VALID_FROM': datetime.now() - timedelta(days=365),
            'VALID_TO': None,
            'VERSION_ID': 'V1_BOOTSTRAP',
            'CREATED_BY': 'ADMIN',
            'CHANGE_REASON': 'Initial Bootstrap'
        },
        {
            'LINK_ID': str(uuid.uuid4()),
            'START_NODE': '10001',
            'END_NODE': '20001',
            'DISTANCE_KM': 5.2,  # 5.2km - longer link
            'VALID_FROM': datetime.now() - timedelta(days=365),
            'VALID_TO': None,
            'VERSION_ID': 'V1_BOOTSTRAP',
            'CREATED_BY': 'ADMIN',
            'CHANGE_REASON': 'Initial Bootstrap'
        },
        {
            'LINK_ID': str(uuid.uuid4()),
            'START_NODE': '30001',
            'END_NODE': '10001',
            'DISTANCE_KM': 15.0,  # 15km - very long link
            'VALID_FROM': datetime.now() - timedelta(days=365),
            'VALID_TO': None,
            'VERSION_ID': 'V1_BOOTSTRAP',
            'CREATED_BY': 'ADMIN',
            'CHANGE_REASON': 'Initial Bootstrap'
        },
    ])


def create_marker_mapping():
    """Create test marker mapping data."""
    return pd.DataFrame([
        {'MARKER_ID': 'M001', 'STOP_CODE': '10001', 'STOP_NAME': 'Orchard MRT Station'},
        {'MARKER_ID': 'M002', 'STOP_CODE': '10002', 'STOP_NAME': 'Orchard Central'},
        {'MARKER_ID': 'M003', 'STOP_CODE': '10003', 'STOP_NAME': 'ION Orchard'},
        {'MARKER_ID': 'M004', 'STOP_CODE': '20001', 'STOP_NAME': 'Marina Bay MRT'},
        {'MARKER_ID': 'M005', 'STOP_CODE': '20002', 'STOP_NAME': 'Marina Bay Sands'},
        {'MARKER_ID': 'M006', 'STOP_CODE': '30001', 'STOP_NAME': 'Jurong East MRT'},
        # Add some -999 entries for testing
        {'MARKER_ID': 'M999', 'STOP_CODE': '-999', 'STOP_NAME': 'Temporary Marker'},
    ])


def get_test_relocation_data():
    """Get test data for relocation requests."""
    return {
        'valid_relocation': {
            'stop_code': '10002',
            'road_name': 'Orchard Road',
            'direction': 'Upstream',
            'distance_m': 25.0,
            'status': 'Permanent',
            'new_latitude': 1.3052,
            'new_longitude': 103.8332,
            'effective_date': date.today() + timedelta(days=7)
        },
        'invalid_stop': {
            'stop_code': '99999',  # Doesn't exist
            'road_name': 'Test Road',
            'direction': 'Upstream',
            'distance_m': 20.0,
            'status': 'Permanent',
            'effective_date': date.today()
        },
        'threshold_exceeded': {
            'stop_code': '10002',
            'road_name': 'Orchard Road',
            'direction': 'Upstream',
            'distance_m': 250.0,  # Large change
            'status': 'Permanent',
            'effective_date': date.today()
        },
        'rounds_to_zero': {
            'stop_code': '10002',
            'road_name': 'Orchard Road',
            'direction': 'Upstream',
            'distance_m': 3.0,  # Rounds to 0
            'status': 'Permanent',
            'effective_date': date.today()
        },
    }


def get_test_remeasurement_data():
    """Get test data for remeasurement requests."""
    return {
        'valid_remeasurement': {
            'start_node': '10001',
            'end_node': '10002',
            'distance_km': 0.52,  # Slight adjustment
            'effective_date': date.today() + timedelta(days=7)
        },
        'invalid_link': {
            'start_node': '99999',
            'end_node': '88888',
            'distance_km': 1.0,
            'effective_date': date.today()
        },
        'threshold_exceeded_abs': {
            'start_node': '10001',
            'end_node': '10002',
            'distance_km': 1.0,  # Large absolute change (500m -> 1000m)
            'effective_date': date.today()
        },
        'threshold_exceeded_pct': {
            'start_node': '10002',
            'end_node': '10003',
            'distance_km': 0.6,  # 50% increase (400m -> 600m)
            'effective_date': date.today()
        },
    }


def get_test_new_stop_data():
    """Get test data for new stop requests."""
    return {
        'valid_new_stop': {
            'stop_code': '40001',
            'road_name': 'Somerset Road',
            'latitude': 1.3000,
            'longitude': 103.8400,
            'effective_date': date.today() + timedelta(days=7)
        },
        'duplicate_stop': {
            'stop_code': '10001',  # Already exists
            'road_name': 'Test Road',
            'latitude': 1.3000,
            'longitude': 103.8400,
            'effective_date': date.today()
        },
        'invalid_code': {
            'stop_code': 'ABC123',  # Not numeric
            'road_name': 'Test Road',
            'latitude': 1.3000,
            'longitude': 103.8400,
            'effective_date': date.today()
        },
    }


def get_test_new_link_data():
    """Get test data for new link requests."""
    return {
        'valid_new_link': {
            'start_node': '10003',
            'end_node': '20001',
            'distance_km': 5.5,
            'effective_date': date.today() + timedelta(days=7)
        },
        'duplicate_link': {
            'start_node': '10001',
            'end_node': '10002',  # Already exists
            'distance_km': 0.5,
            'effective_date': date.today()
        },
        'missing_start_stop': {
            'start_node': '99999',  # Doesn't exist
            'end_node': '10001',
            'distance_km': 1.0,
            'effective_date': date.today()
        },
        'missing_end_stop': {
            'start_node': '10001',
            'end_node': '99999',  # Doesn't exist
            'distance_km': 1.0,
            'effective_date': date.today()
        },
        'future_stop_date_issue': {
            'start_node': '40001',  # New stop effective later
            'end_node': '10001',
            'distance_km': 1.0,
            'effective_date': date.today(),  # Before new stop
        },
    }
