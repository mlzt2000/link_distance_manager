"""
Tests for Service layer validation logic.
Tests all validation rules for each request type.
"""
import pytest
import pandas as pd
from datetime import date, timedelta
import tempfile
import os

from repository import SQLiteRepo
from service import NetworkService
from test_data_fixtures import (
    create_test_stops, create_test_links,
    get_test_relocation_data, get_test_remeasurement_data,
    get_test_new_stop_data, get_test_new_link_data
)


@pytest.fixture
def service_with_data():
    """Create a service with populated test data."""
    fd, path = tempfile.mkstemp(suffix='.db')
    os.close(fd)
    repo = SQLiteRepo(db_path=path)
    
    # Populate with test data
    stops_df = create_test_stops()
    links_df = create_test_links()
    
    conn = repo._get_conn()
    stops_df.to_sql('MASTERLIST_TEST_BUS_STOPS', conn, if_exists='append', index=False)
    links_df.to_sql('MASTERLIST_TEST_NETWORK_LINKS', conn, if_exists='append', index=False)
    conn.close()
    
    service = NetworkService(repo)
    yield service, path
    # Cleanup
    if os.path.exists(path):
        os.remove(path)


class TestRelocationValidation:
    """Test relocation validation logic."""
    
    def test_valid_relocation(self, service_with_data):
        """Test valid relocation passes validation."""
        service, _ = service_with_data
        data = get_test_relocation_data()['valid_relocation']
        
        ok, msg, warnings = service.add_relocation(
            data['stop_code'],
            data['road_name'],
            data['direction'],
            data['distance_m'],
            data['status'],
            data['effective_date'],
            'test_user',
            max_abs=200.0,
            max_pct=20.0
        )
        
        assert ok is True
        assert 'Staged' in msg
    
    def test_relocation_nonexistent_stop(self, service_with_data):
        """Test relocation fails for non-existent stop."""
        service, _ = service_with_data
        data = get_test_relocation_data()['invalid_stop']
        
        ok, msg, warnings = service.add_relocation(
            data['stop_code'],
            data['road_name'],
            data['direction'],
            data['distance_m'],
            data['status'],
            data['effective_date'],
            'test_user',
            max_abs=200.0,
            max_pct=20.0
        )
        
        assert ok is False
        assert 'does not exist' in msg
    
    def test_relocation_stop_not_connected(self, service_with_data):
        """Test relocation fails for stop not connected to any links."""
        service, _ = service_with_data
        # Create an isolated stop (not in any links)
        repo = service.repo
        conn = repo._get_conn()
        isolated_stop = pd.DataFrame([{
            'STOP_UID': 'test_uid',
            'STOP_CODE': '99999',
            'ROAD_NAME': 'Isolated Road',
            'LATITUDE': 1.0,
            'LONGITUDE': 103.0,
            'DESCRIPTION': 'Isolated',
            'VALID_FROM': pd.Timestamp.now(),
            'VALID_TO': None,
            'VERSION_ID': 'TEST',
            'CREATED_BY': 'TEST',
            'CHANGE_REASON': 'TEST'
        }])
        isolated_stop.to_sql('MASTERLIST_TEST_BUS_STOPS', conn, if_exists='append', index=False)
        conn.close()
        
        ok, msg, warnings = service.add_relocation(
            '99999',
            'Isolated Road',
            'Upstream',
            20.0,
            'Permanent',
            date.today(),
            'test_user',
            max_abs=200.0,
            max_pct=20.0
        )
        
        assert ok is False
        assert 'not connected' in msg
    
    def test_relocation_threshold_exceeded(self, service_with_data):
        """Test relocation fails when threshold exceeded."""
        service, _ = service_with_data
        data = get_test_relocation_data()['threshold_exceeded']
        
        ok, msg, warnings = service.add_relocation(
            data['stop_code'],
            data['road_name'],
            data['direction'],
            data['distance_m'],
            data['status'],
            data['effective_date'],
            'test_user',
            max_abs=200.0,
            max_pct=20.0,
            force=False
        )
        
        assert ok is False
        assert msg == "WARNING_THRESHOLD"
        assert warnings is not None
        assert len(warnings) > 0
    
    def test_relocation_force_bypass_threshold(self, service_with_data):
        """Test relocation succeeds with force=True even if threshold exceeded."""
        service, _ = service_with_data
        data = get_test_relocation_data()['threshold_exceeded']
        
        ok, msg, warnings = service.add_relocation(
            data['stop_code'],
            data['road_name'],
            data['direction'],
            data['distance_m'],
            data['status'],
            data['effective_date'],
            'test_user',
            max_abs=200.0,
            max_pct=20.0,
            force=True
        )
        
        assert ok is True
        assert 'Staged' in msg
    
    def test_relocation_rounds_to_zero(self, service_with_data):
        """Test relocation fails when distance rounds to zero."""
        service, _ = service_with_data
        data = get_test_relocation_data()['rounds_to_zero']
        
        ok, msg, warnings = service.add_relocation(
            data['stop_code'],
            data['road_name'],
            data['direction'],
            data['distance_m'],
            data['status'],
            data['effective_date'],
            'test_user',
            max_abs=200.0,
            max_pct=20.0
        )
        
        assert ok is False
        assert 'rounds to 0' in msg
    
    def test_relocation_duplicate_pending(self, service_with_data):
        """Test relocation fails if stop already has pending relocation."""
        service, _ = service_with_data
        data = get_test_relocation_data()['valid_relocation']
        
        # Stage first relocation
        ok1, msg1, _ = service.add_relocation(
            data['stop_code'],
            data['road_name'],
            data['direction'],
            data['distance_m'],
            data['status'],
            data['effective_date'],
            'test_user',
            max_abs=200.0,
            max_pct=20.0
        )
        assert ok1 is True
        
        # Try to stage second relocation for same stop
        ok2, msg2, _ = service.add_relocation(
            data['stop_code'],
            data['road_name'],
            'Downstream',  # Different direction
            30.0,  # Different distance
            data['status'],
            data['effective_date'],
            'test_user',
            max_abs=200.0,
            max_pct=20.0
        )
        
        assert ok2 is False
        assert 'already has a pending' in msg2
    
    def test_relocation_rounding_logic(self, service_with_data):
        """Test that distances are rounded to nearest 10m."""
        service, _ = service_with_data
        data = get_test_relocation_data()['valid_relocation']
        data['distance_m'] = 23.0  # Should round to 20m
        
        ok, msg, warnings = service.add_relocation(
            data['stop_code'],
            data['road_name'],
            data['direction'],
            data['distance_m'],
            data['status'],
            data['effective_date'],
            'test_user',
            max_abs=200.0,
            max_pct=20.0
        )
        
        assert ok is True
        assert 'rounded to 20m' in msg


class TestRemeasurementValidation:
    """Test remeasurement validation logic."""
    
    def test_valid_remeasurement(self, service_with_data):
        """Test valid remeasurement passes validation."""
        service, _ = service_with_data
        data = get_test_remeasurement_data()['valid_remeasurement']
        
        ok, msg, warnings = service.add_remeasurement(
            data['start_node'],
            data['end_node'],
            data['distance_km'],
            data['effective_date'],
            'test_user',
            max_abs=200.0,
            max_pct=20.0
        )
        
        assert ok is True
        assert 'Staged' in msg
    
    def test_remeasurement_nonexistent_link(self, service_with_data):
        """Test remeasurement fails for non-existent link."""
        service, _ = service_with_data
        data = get_test_remeasurement_data()['invalid_link']
        
        ok, msg, warnings = service.add_remeasurement(
            data['start_node'],
            data['end_node'],
            data['distance_km'],
            data['effective_date'],
            'test_user',
            max_abs=200.0,
            max_pct=20.0
        )
        
        assert ok is False
        assert 'does not exist' in msg
    
    def test_remeasurement_threshold_absolute(self, service_with_data):
        """Test remeasurement fails when absolute threshold exceeded."""
        service, _ = service_with_data
        data = get_test_remeasurement_data()['threshold_exceeded_abs']
        
        ok, msg, warnings = service.add_remeasurement(
            data['start_node'],
            data['end_node'],
            data['distance_km'],
            data['effective_date'],
            'test_user',
            max_abs=200.0,  # 200m threshold
            max_pct=20.0,
            force=False
        )
        
        assert ok is False
        assert msg == "WARNING_THRESHOLD"
        assert warnings is not None
    
    def test_remeasurement_threshold_percentage(self, service_with_data):
        """Test remeasurement fails when percentage threshold exceeded."""
        service, _ = service_with_data
        data = get_test_remeasurement_data()['threshold_exceeded_pct']
        
        ok, msg, warnings = service.add_remeasurement(
            data['start_node'],
            data['end_node'],
            data['distance_km'],
            data['effective_date'],
            'test_user',
            max_abs=200.0,
            max_pct=20.0,  # 20% threshold
            force=False
        )
        
        assert ok is False
        assert msg == "WARNING_THRESHOLD"
        assert warnings is not None
    
    def test_remeasurement_duplicate_pending(self, service_with_data):
        """Test remeasurement fails if link already has pending remeasurement."""
        service, _ = service_with_data
        data = get_test_remeasurement_data()['valid_remeasurement']
        
        # Stage first remeasurement
        ok1, msg1, _ = service.add_remeasurement(
            data['start_node'],
            data['end_node'],
            data['distance_km'],
            data['effective_date'],
            'test_user',
            max_abs=200.0,
            max_pct=20.0
        )
        assert ok1 is True
        
        # Try to stage second remeasurement for same link
        ok2, msg2, _ = service.add_remeasurement(
            data['start_node'],
            data['end_node'],
            0.55,  # Different distance
            data['effective_date'],
            'test_user',
            max_abs=200.0,
            max_pct=20.0
        )
        
        assert ok2 is False
        assert 'already has a pending' in msg2


class TestNewStopValidation:
    """Test new stop validation logic."""
    
    def test_valid_new_stop(self, service_with_data):
        """Test valid new stop passes validation."""
        service, _ = service_with_data
        data = get_test_new_stop_data()['valid_new_stop']
        
        ok, msg = service.add_new_stop(
            data['stop_code'],
            data['road_name'],
            data['latitude'],
            data['longitude'],
            data['effective_date'],
            'test_user'
        )
        
        assert ok is True
        assert 'Staged' in msg
    
    def test_new_stop_duplicate(self, service_with_data):
        """Test new stop fails if stop already exists."""
        service, _ = service_with_data
        data = get_test_new_stop_data()['duplicate_stop']
        
        ok, msg = service.add_new_stop(
            data['stop_code'],
            data['road_name'],
            data['latitude'],
            data['longitude'],
            data['effective_date'],
            'test_user'
        )
        
        assert ok is False
        assert 'already exists' in msg
    
    def test_new_stop_invalid_code(self, service_with_data):
        """Test new stop fails with non-numeric code."""
        service, _ = service_with_data
        data = get_test_new_stop_data()['invalid_code']
        
        ok, msg = service.add_new_stop(
            data['stop_code'],
            data['road_name'],
            data['latitude'],
            data['longitude'],
            data['effective_date'],
            'test_user'
        )
        
        assert ok is False
        assert 'numeric' in msg.lower() or 'Error' in msg
    
    def test_new_stop_duplicate_pending(self, service_with_data):
        """Test new stop fails if already pending."""
        service, _ = service_with_data
        data = get_test_new_stop_data()['valid_new_stop']
        
        # Stage first new stop
        ok1, msg1 = service.add_new_stop(
            data['stop_code'],
            data['road_name'],
            data['latitude'],
            data['longitude'],
            data['effective_date'],
            'test_user'
        )
        assert ok1 is True
        
        # Try to stage second new stop with same code
        ok2, msg2 = service.add_new_stop(
            data['stop_code'],
            'Different Road',
            1.3001,
            103.8401,
            data['effective_date'],
            'test_user'
        )
        
        assert ok2 is False
        assert 'already pending' in msg2


class TestNewLinkValidation:
    """Test new link validation logic."""
    
    def test_valid_new_link(self, service_with_data):
        """Test valid new link passes validation."""
        service, _ = service_with_data
        data = get_test_new_link_data()['valid_new_link']
        
        ok, msg = service.add_new_link(
            data['start_node'],
            data['end_node'],
            data['distance_km'],
            data['effective_date'],
            'test_user'
        )
        
        assert ok is True
        assert 'Staged' in msg
    
    def test_new_link_duplicate(self, service_with_data):
        """Test new link fails if link already exists."""
        service, _ = service_with_data
        data = get_test_new_link_data()['duplicate_link']
        
        ok, msg = service.add_new_link(
            data['start_node'],
            data['end_node'],
            data['distance_km'],
            data['effective_date'],
            'test_user'
        )
        
        assert ok is False
        assert 'already exists' in msg
    
    def test_new_link_missing_start_stop(self, service_with_data):
        """Test new link fails if start stop doesn't exist."""
        service, _ = service_with_data
        data = get_test_new_link_data()['missing_start_stop']
        
        ok, msg = service.add_new_link(
            data['start_node'],
            data['end_node'],
            data['distance_km'],
            data['effective_date'],
            'test_user'
        )
        
        assert ok is False
        assert 'does not exist' in msg
    
    def test_new_link_missing_end_stop(self, service_with_data):
        """Test new link fails if end stop doesn't exist."""
        service, _ = service_with_data
        data = get_test_new_link_data()['missing_end_stop']
        
        ok, msg = service.add_new_link(
            data['start_node'],
            data['end_node'],
            data['distance_km'],
            data['effective_date'],
            'test_user'
        )
        
        assert ok is False
        assert 'does not exist' in msg
    
    def test_new_link_with_pending_stop(self, service_with_data):
        """Test new link works with pending new stop if dates align."""
        service, _ = service_with_data
        # First create a pending new stop
        ok_stop, _ = service.add_new_stop(
            '40001',
            'Somerset Road',
            1.3000,
            103.8400,
            date.today() + timedelta(days=7),
            'test_user'
        )
        assert ok_stop is True
        
        # Then create a link using that pending stop
        ok_link, msg = service.add_new_link(
            '40001',
            '10001',
            1.0,
            date.today() + timedelta(days=7),  # Same date as stop
            'test_user'
        )
        
        assert ok_link is True
    
    def test_new_link_date_before_pending_stop(self, service_with_data):
        """Test new link fails if date is before pending stop's date."""
        service, _ = service_with_data
        # Create a pending new stop with future date
        ok_stop, _ = service.add_new_stop(
            '40001',
            'Somerset Road',
            1.3000,
            103.8400,
            date.today() + timedelta(days=14),
            'test_user'
        )
        assert ok_stop is True
        
        # Try to create link with earlier date
        ok_link, msg = service.add_new_link(
            '40001',
            '10001',
            1.0,
            date.today() + timedelta(days=7),  # Before stop's date
            'test_user'
        )
        
        assert ok_link is False
        assert 'effective later' in msg
