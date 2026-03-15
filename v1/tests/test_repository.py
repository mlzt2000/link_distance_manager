"""
Tests for Repository layer (SQLiteRepo).
Tests database operations, CRUD, and data integrity.
"""
import pytest
import pandas as pd
import os
import tempfile
from datetime import date, datetime, timedelta
import uuid

from repository import SQLiteRepo
from test_data_fixtures import create_test_stops, create_test_links, create_marker_mapping


@pytest.fixture
def temp_db():
    """Create a temporary database for testing."""
    fd, path = tempfile.mkstemp(suffix='.db')
    os.close(fd)
    repo = SQLiteRepo(db_path=path)
    yield repo, path
    # Cleanup
    if os.path.exists(path):
        os.remove(path)


@pytest.fixture
def populated_db(temp_db):
    """Create a database with test data."""
    repo, path = temp_db
    # Populate with test data
    stops_df = create_test_stops()
    links_df = create_test_links()
    
    # Insert stops
    conn = repo._get_conn()
    stops_df.to_sql('MASTERLIST_TEST_BUS_STOPS', conn, if_exists='append', index=False)
    links_df.to_sql('MASTERLIST_TEST_NETWORK_LINKS', conn, if_exists='append', index=False)
    conn.close()
    
    return repo, path


class TestRepositoryReads:
    """Test read operations."""
    
    def test_get_live_links_empty(self, temp_db):
        """Test getting live links from empty database."""
        repo, _ = temp_db
        df = repo.get_live_links()
        assert isinstance(df, pd.DataFrame)
        assert len(df) == 0
    
    def test_get_live_stops_empty(self, temp_db):
        """Test getting live stops from empty database."""
        repo, _ = temp_db
        df = repo.get_live_stops()
        assert isinstance(df, pd.DataFrame)
        assert len(df) == 0
    
    def test_get_live_links_populated(self, populated_db):
        """Test getting live links from populated database."""
        repo, _ = populated_db
        df = repo.get_live_links()
        assert len(df) == 5  # 5 test links
        assert 'START_NODE' in df.columns
        assert 'END_NODE' in df.columns
        assert 'DISTANCE_KM' in df.columns
    
    def test_get_live_stops_populated(self, populated_db):
        """Test getting live stops from populated database."""
        repo, _ = populated_db
        df = repo.get_live_stops()
        assert len(df) == 6  # 6 test stops
        assert 'STOP_CODE' in df.columns
        assert 'LATITUDE' in df.columns
        assert 'LONGITUDE' in df.columns
    
    def test_get_links_connected_to(self, populated_db):
        """Test getting links connected to a specific stop."""
        repo, _ = populated_db
        df = repo.get_links_connected_to('10001')
        # Stop 10001 is connected to: 10002 (as start), 20001 (as start), and 30001 (as end)
        assert len(df) == 3
        assert all((df['START_NODE'] == '10001') | (df['END_NODE'] == '10001'))
    
    def test_get_pending_requests_empty(self, temp_db):
        """Test getting pending requests from empty database."""
        repo, _ = temp_db
        df = repo.get_pending_requests()
        assert isinstance(df, pd.DataFrame)
        assert len(df) == 0


class TestRepositoryWrites:
    """Test write operations."""
    
    def test_stage_request(self, temp_db):
        """Test staging a request."""
        repo, _ = temp_db
        payload = {'stop_code': '10001', 'direction': 'Upstream', 'distance_m': 20.0}
        repo.stage_request('RELOCATE', payload, 'test_user', date.today())
        
        pending = repo.get_pending_requests()
        assert len(pending) == 1
        assert pending.iloc[0]['REQUEST_TYPE'] == 'RELOCATE'
        assert pending.iloc[0]['STATUS'] == 'PENDING'
        assert pending.iloc[0]['CREATED_BY'] == 'test_user'
    
    def test_update_request(self, temp_db):
        """Test updating a staged request."""
        repo, _ = temp_db
        payload1 = {'stop_code': '10001', 'direction': 'Upstream', 'distance_m': 20.0}
        repo.stage_request('RELOCATE', payload1, 'test_user', date.today())
        
        pending = repo.get_pending_requests()
        req_id = pending.iloc[0]['REQUEST_ID']
        
        payload2 = {'stop_code': '10001', 'direction': 'Downstream', 'distance_m': 30.0}
        repo.update_request(req_id, payload2, 'test_user2', date.today() + timedelta(days=1))
        
        updated = repo.get_pending_requests()
        assert len(updated) == 1
        assert updated.iloc[0]['CREATED_BY'] == 'test_user2'
    
    def test_delete_requests(self, temp_db):
        """Test deleting requests."""
        repo, _ = temp_db
        # Create multiple requests
        for i in range(3):
            payload = {'stop_code': f'1000{i}', 'direction': 'Upstream', 'distance_m': 20.0}
            repo.stage_request('RELOCATE', payload, 'test_user', date.today())
        
        pending = repo.get_pending_requests()
        assert len(pending) == 3
        
        # Delete one
        req_id = pending.iloc[0]['REQUEST_ID']
        repo.delete_requests([req_id])
        
        remaining = repo.get_pending_requests()
        assert len(remaining) == 2
    
    def test_delete_multiple_requests(self, temp_db):
        """Test deleting multiple requests at once."""
        repo, _ = temp_db
        req_ids = []
        for i in range(3):
            payload = {'stop_code': f'1000{i}', 'direction': 'Upstream', 'distance_m': 20.0}
            repo.stage_request('RELOCATE', payload, 'test_user', date.today())
            pending = repo.get_pending_requests()
            req_ids.append(pending.iloc[i]['REQUEST_ID'])
        
        repo.delete_requests(req_ids[:2])
        remaining = repo.get_pending_requests()
        assert len(remaining) == 1


class TestRepositoryCommit:
    """Test commit operations (SCD Type 2)."""
    
    def test_commit_transaction_new_link(self, populated_db):
        """Test committing a new link."""
        repo, _ = populated_db
        new_link_df = pd.DataFrame([{
            'START_NODE': '20002',
            'END_NODE': '30001',
            'DISTANCE_KM': 10.0,
            'VERSION_ID': 'TEST_V1',
            'CREATED_BY': 'test_user',
            'CHANGE_REASON': 'Test new link',
            'PREV_LINK_ID': None
        }])
        
        repo.commit_transaction(new_link_df, [], 'TEST_V1')
        
        live_links = repo.get_live_links()
        # Should have 6 links now (5 original + 1 new)
        assert len(live_links) == 6
        
        # Check new link exists
        new_link = live_links[
            (live_links['START_NODE'] == '20002') & 
            (live_links['END_NODE'] == '30001')
        ]
        assert len(new_link) == 1
        assert new_link.iloc[0]['DISTANCE_KM'] == 10.0
    
    def test_commit_transaction_update_link(self, populated_db):
        """Test committing an update to existing link (SCD Type 2)."""
        repo, _ = populated_db
        # Get existing link
        live_links = repo.get_live_links()
        existing_link = live_links[
            (live_links['START_NODE'] == '10001') & 
            (live_links['END_NODE'] == '10002')
        ]
        prev_link_id = existing_link.iloc[0]['LINK_ID']
        
        # Create update
        update_df = pd.DataFrame([{
            'START_NODE': '10001',
            'END_NODE': '10002',
            'DISTANCE_KM': 0.6,  # Updated distance
            'VERSION_ID': 'TEST_V1',
            'CREATED_BY': 'test_user',
            'CHANGE_REASON': 'Test update',
            'PREV_LINK_ID': prev_link_id
        }])
        
        repo.commit_transaction(update_df, [], 'TEST_V1')
        
        # Old link should be closed (VALID_TO set)
        conn = repo._get_conn()
        old_link = pd.read_sql_query(
            "SELECT * FROM MASTERLIST_TEST_NETWORK_LINKS WHERE LINK_ID = ?",
            conn,
            params=(prev_link_id,)
        )
        conn.close()
        assert old_link.iloc[0]['VALID_TO'] is not None
        
        # New link should be active
        live_links = repo.get_live_links()
        updated_link = live_links[
            (live_links['START_NODE'] == '10001') & 
            (live_links['END_NODE'] == '10002')
        ]
        assert len(updated_link) == 1
        assert updated_link.iloc[0]['DISTANCE_KM'] == 0.6
    
    def test_commit_stop_changes_new_stop(self, populated_db):
        """Test committing a new stop."""
        repo, _ = populated_db
        new_stop_df = pd.DataFrame([{
            'STOP_CODE': '40001',
            'ROAD_NAME': 'Somerset Road',
            'LATITUDE': 1.3000,
            'LONGITUDE': 103.8400,
            'DESCRIPTION': 'New test stop',
            'VERSION_ID': 'TEST_V1',
            'CREATED_BY': 'test_user',
            'CHANGE_REASON': 'Test new stop'
        }])
        
        repo.commit_stop_changes(new_stop_df, [], 'TEST_V1')
        
        live_stops = repo.get_live_stops()
        assert len(live_stops) == 7  # 6 original + 1 new
        
        new_stop = live_stops[live_stops['STOP_CODE'] == '40001']
        assert len(new_stop) == 1
        assert new_stop.iloc[0]['ROAD_NAME'] == 'Somerset Road'
    
    def test_commit_stop_changes_update_stop(self, populated_db):
        """Test committing an update to existing stop (SCD Type 2)."""
        repo, _ = populated_db
        update_stop_df = pd.DataFrame([{
            'STOP_CODE': '10001',
            'ROAD_NAME': 'Orchard Road Updated',
            'LATITUDE': 1.3046,
            'LONGITUDE': 103.8323,
            'DESCRIPTION': 'Updated description',
            'VERSION_ID': 'TEST_V1',
            'CREATED_BY': 'test_user',
            'CHANGE_REASON': 'Test update'
        }])
        
        repo.commit_stop_changes(update_stop_df, ['test_req_id'], 'TEST_V1')
        
        # Old stop should be closed
        conn = repo._get_conn()
        old_stops = pd.read_sql_query(
            "SELECT * FROM MASTERLIST_TEST_BUS_STOPS WHERE STOP_CODE = '10001' AND VALID_TO IS NOT NULL",
            conn
        )
        conn.close()
        assert len(old_stops) > 0
        
        # New stop should be active
        live_stops = repo.get_live_stops()
        updated_stop = live_stops[live_stops['STOP_CODE'] == '10001']
        assert len(updated_stop) == 1
        assert updated_stop.iloc[0]['ROAD_NAME'] == 'Orchard Road Updated'


class TestRepositoryHistory:
    """Test history and audit operations."""
    
    def test_get_recent_commits(self, temp_db):
        """Test getting recent commits."""
        repo, _ = temp_db
        # Create and commit some requests
        payload = {'stop_code': '10001', 'direction': 'Upstream', 'distance_m': 20.0}
        repo.stage_request('RELOCATE', payload, 'test_user', date.today())
        
        pending = repo.get_pending_requests()
        req_id = pending.iloc[0]['REQUEST_ID']
        
        # Mark as committed (simulate commit)
        conn = repo._get_conn()
        cursor = conn.cursor()
        cursor.execute(
            "UPDATE MASTERLIST_TEST_CHANGE_REQUESTS SET STATUS = 'COMMITTED' WHERE REQUEST_ID = ?",
            (req_id,)
        )
        conn.commit()
        conn.close()
        
        commits = repo.get_recent_commits(limit=10)
        assert len(commits) == 1
        assert commits.iloc[0]['STATUS'] == 'COMMITTED'
    
    def test_get_masterlist_snapshot(self, populated_db):
        """Test getting masterlist snapshot at a specific date."""
        repo, _ = populated_db
        snapshot_date = date.today()
        snapshot = repo.get_masterlist_snapshot(snapshot_date)
        
        assert len(snapshot) == 5  # All 5 links should be active
        assert 'START_NODE' in snapshot.columns
        assert 'END_NODE' in snapshot.columns
    
    def test_get_stop_history(self, populated_db):
        """Test getting history for a specific stop."""
        repo, _ = populated_db
        history = repo.get_stop_history('10001')
        
        assert len(history) >= 1
        assert all(history['STOP_CODE'] == '10001')
    
    def test_get_link_history(self, populated_db):
        """Test getting history for a specific link."""
        repo, _ = populated_db
        history = repo.get_link_history('10001', '10002')
        
        assert len(history) >= 1
        assert all(
            (history['START_NODE'] == '10001') & 
            (history['END_NODE'] == '10002')
        )


class TestRepositoryAdmin:
    """Test admin/bootstrap operations."""
    
    def test_admin_overwrite_stops(self, populated_db):
        """Test admin overwrite of stops."""
        repo, _ = populated_db
        new_stops = pd.DataFrame([
            {
                'STOP_CODE': '50001',
                'ROAD_NAME': 'Test Road',
                'LATITUDE': 1.0,
                'LONGITUDE': 103.0,
                'DESCRIPTION': 'Test'
            }
        ])
        
        repo.admin_overwrite_stops(new_stops)
        
        live_stops = repo.get_live_stops()
        assert len(live_stops) == 1  # Should have only the new stop
        assert live_stops.iloc[0]['STOP_CODE'] == '50001'
    
    def test_admin_overwrite_links(self, populated_db):
        """Test admin overwrite of links."""
        repo, _ = populated_db
        new_links = pd.DataFrame([
            {
                'START_NODE': '10001',
                'END_NODE': '10002',
                'DISTANCE_KM': 1.0
            }
        ])
        
        repo.admin_overwrite_links(new_links, 'Test overwrite')
        
        live_links = repo.get_live_links()
        assert len(live_links) == 1  # Should have only the new link
        assert live_links.iloc[0]['DISTANCE_KM'] == 1.0


class TestRepositoryMarkerMapping:
    """Test marker mapping operations."""
    
    def test_get_marker_mapping_empty(self, temp_db):
        """Test getting marker mapping from empty table."""
        repo, _ = temp_db
        mapping = repo.get_marker_mapping()
        assert isinstance(mapping, pd.DataFrame)
        assert len(mapping) == 0
    
    def test_get_marker_mapping_populated(self, populated_db):
        """Test getting marker mapping from populated table."""
        repo, _ = populated_db
        # Populate marker mapping
        mapping_df = create_marker_mapping()
        conn = repo._get_conn()
        mapping_df.to_sql('MARKER_MAPPING', conn, if_exists='replace', index=False)
        conn.close()
        
        mapping = repo.get_marker_mapping()
        assert len(mapping) == 7
        assert 'MARKER_ID' in mapping.columns
        assert 'STOP_CODE' in mapping.columns
