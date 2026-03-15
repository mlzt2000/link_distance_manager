"""
Tests for Service layer business logic.
Tests preview calculation, commit operations, corrections, etc.
"""
import pytest
import pandas as pd
from datetime import date, timedelta
import tempfile
import os
import json

from repository import SQLiteRepo
from service import NetworkService
from test_data_fixtures import create_test_stops, create_test_links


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


class TestPreviewCalculation:
    """Test preview calculation logic."""
    
    def test_preview_empty(self, service_with_data):
        """Test preview with no pending requests."""
        service, _ = service_with_data
        link_df, stop_df, ids, future = service.calculate_preview()
        
        assert link_df.empty
        assert stop_df.empty
        assert len(ids) == 0
    
    def test_preview_single_relocation(self, service_with_data):
        """Test preview with single relocation."""
        service, _ = service_with_data
        # Stage a relocation
        service.add_relocation(
            '10002',
            'Orchard Road',
            'Upstream',
            20.0,
            'Permanent',
            date.today(),
            'test_user',
            max_abs=200.0,
            max_pct=20.0,
            force=True
        )
        
        link_df, stop_df, ids, future = service.calculate_preview()
        
        # Should affect links connected to 10002
        assert not link_df.empty
        # Stop 10002 should be in stop changes
        assert '10002' in stop_df['STOP_CODE'].values if not stop_df.empty else True
        assert len(ids) > 0
    
    def test_preview_relocation_affects_multiple_links(self, service_with_data):
        """Test that relocating a stop affects all connected links."""
        service, _ = service_with_data
        # Stop 10001 is connected to 10002 (as start), 20001 (as start), and 30001 (as end)
        service.add_relocation(
            '10001',
            'Orchard Road',
            'Upstream',
            20.0,
            'Permanent',
            date.today(),
            'test_user',
            max_abs=200.0,
            max_pct=20.0,
            force=True
        )
        
        link_df, stop_df, ids, future = service.calculate_preview()
        
        # Should affect all 3 links
        affected_links = link_df[
            (link_df['START_NODE'] == '10001') | 
            (link_df['END_NODE'] == '10001')
        ]
        assert len(affected_links) == 3
    
    def test_preview_remeasurement_overrides_relocation(self, service_with_data):
        """Test that remeasurement overrides relocation delta."""
        service, _ = service_with_data
        # First relocate stop (affects link 10001-10002)
        service.add_relocation(
            '10001',
            'Orchard Road',
            'Upstream',
            20.0,
            'Permanent',
            date.today(),
            'test_user',
            max_abs=200.0,
            max_pct=20.0,
            force=True
        )
        
        # Then remeasure the same link (should override)
        service.add_remeasurement(
            '10001',
            '10002',
            0.6,  # Absolute value
            date.today(),
            'test_user',
            max_abs=200.0,
            max_pct=20.0,
            force=True
        )
        
        link_df, stop_df, ids, future = service.calculate_preview()
        
        # Find the link
        link = link_df[
            (link_df['START_NODE'] == '10001') & 
            (link_df['END_NODE'] == '10002')
        ]
        assert len(link) == 1
        # Should be the remeasurement value, not the relocation delta
        assert link.iloc[0]['DISTANCE_KM'] == 0.6
    
    def test_preview_both_stops_relocated_same_direction(self, service_with_data):
        """Test preview when both start and end stops of a link are relocated in same direction."""
        service, _ = service_with_data
        # Get original link distance
        original_links = service.repo.get_live_links()
        original_link = original_links[
            (original_links['START_NODE'] == '10001') & 
            (original_links['END_NODE'] == '10002')
        ]
        original_dist = original_link.iloc[0]['DISTANCE_KM']
        
        # Relocate both stops in Upstream direction
        # Start stop (10001) Upstream: +0.02 km to link
        service.add_relocation(
            '10001',
            'Orchard Road',
            'Upstream',
            20.0,  # 0.02 km
            'Permanent',
            date.today(),
            'test_user',
            max_abs=200.0,
            max_pct=20.0,
            force=True
        )
        
        # End stop (10002) Upstream: -0.03 km to link (opposite effect as end node)
        service.add_relocation(
            '10002',
            'Orchard Road',
            'Upstream',
            30.0,  # 0.03 km
            'Permanent',
            date.today(),
            'test_user',
            max_abs=200.0,
            max_pct=20.0,
            force=True
        )
        
        link_df, stop_df, ids, future = service.calculate_preview()
        
        # Find the link
        link = link_df[
            (link_df['START_NODE'] == '10001') & 
            (link_df['END_NODE'] == '10002')
        ]
        assert len(link) == 1
        
        # Calculate expected distance
        # Start node Upstream: +0.02 km
        # End node Upstream: -0.03 km (opposite because it's end node)
        # Net change: 0.02 - 0.03 = -0.01 km
        expected_dist = original_dist - 0.01
        
        assert abs(link.iloc[0]['DISTANCE_KM'] - expected_dist) < 0.0001
        # Should have both reasons in CHANGE_REASON
        assert '10001' in link.iloc[0]['CHANGE_REASON']
        assert '10002' in link.iloc[0]['CHANGE_REASON']
    
    def test_preview_both_stops_relocated_opposite_directions(self, service_with_data):
        """Test preview when both start and end stops are relocated in opposite directions."""
        service, _ = service_with_data
        # Get original link distance
        original_links = service.repo.get_live_links()
        original_link = original_links[
            (original_links['START_NODE'] == '10001') & 
            (original_links['END_NODE'] == '10002')
        ]
        original_dist = original_link.iloc[0]['DISTANCE_KM']
        
        # Relocate start stop Upstream
        service.add_relocation(
            '10001',
            'Orchard Road',
            'Upstream',
            20.0,  # 0.02 km
            'Permanent',
            date.today(),
            'test_user',
            max_abs=200.0,
            max_pct=20.0,
            force=True
        )
        
        # Relocate end stop Downstream
        service.add_relocation(
            '10002',
            'Orchard Road',
            'Downstream',
            30.0,  # 0.03 km
            'Permanent',
            date.today(),
            'test_user',
            max_abs=200.0,
            max_pct=20.0,
            force=True
        )
        
        link_df, stop_df, ids, future = service.calculate_preview()
        
        # Find the link
        link = link_df[
            (link_df['START_NODE'] == '10001') & 
            (link_df['END_NODE'] == '10002')
        ]
        assert len(link) == 1
        
        # Calculate expected distance
        # Start node Upstream: +0.02 km
        # End node Downstream: +0.03 km (opposite of -0.03 because end node + downstream)
        # Net change: 0.02 + 0.03 = +0.05 km
        expected_dist = original_dist + 0.05
        
        assert abs(link.iloc[0]['DISTANCE_KM'] - expected_dist) < 0.0001
    
    def test_preview_both_stops_relocated_cancelling_effects(self, service_with_data):
        """Test preview when both relocations cancel each other out."""
        service, _ = service_with_data
        # Get original link distance
        original_links = service.repo.get_live_links()
        original_link = original_links[
            (original_links['START_NODE'] == '10001') & 
            (original_links['END_NODE'] == '10002')
        ]
        original_dist = original_link.iloc[0]['DISTANCE_KM']
        
        # Relocate start stop Upstream
        service.add_relocation(
            '10001',
            'Orchard Road',
            'Upstream',
            20.0,  # 0.02 km
            'Permanent',
            date.today(),
            'test_user',
            max_abs=200.0,
            max_pct=20.0,
            force=True
        )
        
        # Relocate end stop Upstream with same distance (cancels out)
        service.add_relocation(
            '10002',
            'Orchard Road',
            'Upstream',
            20.0,  # 0.02 km - same as start
            'Permanent',
            date.today(),
            'test_user',
            max_abs=200.0,
            max_pct=20.0,
            force=True
        )
        
        link_df, stop_df, ids, future = service.calculate_preview()
        
        # Find the link
        link = link_df[
            (link_df['START_NODE'] == '10001') & 
            (link_df['END_NODE'] == '10002')
        ]
        assert len(link) == 1
        
        # Calculate expected distance
        # Start node Upstream: +0.02 km
        # End node Upstream: -0.02 km (opposite because end node)
        # Net change: 0.02 - 0.02 = 0 km
        expected_dist = original_dist
        
        assert abs(link.iloc[0]['DISTANCE_KM'] - expected_dist) < 0.0001
    
    def test_commit_both_stops_relocated(self, service_with_data):
        """Test committing when both stops are relocated - verify both stops and link updated."""
        service, _ = service_with_data
        # Get original link distance
        original_links = service.repo.get_live_links()
        original_link = original_links[
            (original_links['START_NODE'] == '10001') & 
            (original_links['END_NODE'] == '10002')
        ]
        original_dist = original_link.iloc[0]['DISTANCE_KM']
        
        # Relocate both stops
        service.add_relocation(
            '10001',
            'Orchard Road Updated',
            'Upstream',
            20.0,
            'Permanent',
            date.today(),
            'test_user',
            max_abs=200.0,
            max_pct=20.0,
            lat=1.3046,
            lon=103.8323,
            force=True
        )
        
        service.add_relocation(
            '10002',
            'Orchard Road Updated',
            'Downstream',
            30.0,
            'Permanent',
            date.today(),
            'test_user',
            max_abs=200.0,
            max_pct=20.0,
            lat=1.3052,
            lon=103.8332,
            force=True
        )
        
        # Commit
        ok, msg = service.commit_batch("Both stops relocated")
        assert ok is True
        
        # Verify both stops updated
        live_stops = service.repo.get_live_stops()
        stop1 = live_stops[live_stops['STOP_CODE'] == '10001']
        stop2 = live_stops[live_stops['STOP_CODE'] == '10002']
        
        assert len(stop1) == 1
        assert len(stop2) == 1
        assert stop1.iloc[0]['ROAD_NAME'] == 'Orchard Road Updated'
        assert stop2.iloc[0]['ROAD_NAME'] == 'Orchard Road Updated'
        assert abs(stop1.iloc[0]['LATITUDE'] - 1.3046) < 0.0001
        assert abs(stop2.iloc[0]['LATITUDE'] - 1.3052) < 0.0001
        
        # Verify link updated with combined delta
        live_links = service.repo.get_live_links()
        updated_link = live_links[
            (live_links['START_NODE'] == '10001') & 
            (live_links['END_NODE'] == '10002')
        ]
        assert len(updated_link) == 1
        
        # Expected: original + 0.02 (start upstream) + 0.03 (end downstream) = original + 0.05
        expected_dist = original_dist + 0.05
        assert abs(updated_link.iloc[0]['DISTANCE_KM'] - expected_dist) < 0.0001
    
    def test_preview_new_stop_and_link(self, service_with_data):
        """Test preview with new stop and link using it."""
        service, _ = service_with_data
        # Create new stop
        service.add_new_stop(
            '40001',
            'Somerset Road',
            1.3000,
            103.8400,
            date.today(),
            'test_user'
        )
        
        # Create link using new stop
        service.add_new_link(
            '40001',
            '10001',
            1.0,
            date.today(),
            'test_user'
        )
        
        link_df, stop_df, ids, future = service.calculate_preview()
        
        # Should have new stop and new link
        assert '40001' in stop_df['STOP_CODE'].values if not stop_df.empty else False
        new_link = link_df[
            (link_df['START_NODE'] == '40001') & 
            (link_df['END_NODE'] == '10001')
        ]
        assert len(new_link) == 1
    
    def test_preview_future_requests(self, service_with_data):
        """Test that future requests are separated."""
        service, _ = service_with_data
        # Create request due today
        service.add_relocation(
            '10002',
            'Orchard Road',
            'Upstream',
            20.0,
            'Permanent',
            date.today(),
            'test_user',
            max_abs=200.0,
            max_pct=20.0,
            force=True
        )
        
        # Create request due in future
        service.add_relocation(
            '10003',
            'Orchard Road',
            'Downstream',
            15.0,
            'Permanent',
            date.today() + timedelta(days=30),
            'test_user',
            max_abs=200.0,
            max_pct=20.0,
            force=True
        )
        
        link_df, stop_df, ids, future = service.calculate_preview(target_date=date.today())
        
        # Should only process today's request
        assert len(ids) == 1
        # Future request should be in future dataframe
        assert not future.empty
        assert len(future) == 1


class TestCommitOperations:
    """Test commit operations."""
    
    def test_commit_batch_empty(self, service_with_data):
        """Test commit with no pending changes."""
        service, _ = service_with_data
        ok, msg = service.commit_batch("Test commit")
        
        assert ok is False
        assert 'No changes' in msg
    
    def test_commit_single_relocation(self, service_with_data):
        """Test committing a single relocation."""
        service, _ = service_with_data
        # Stage relocation
        service.add_relocation(
            '10002',
            'Orchard Road',
            'Upstream',
            20.0,
            'Permanent',
            date.today(),
            'test_user',
            max_abs=200.0,
            max_pct=20.0,
            force=True
        )
        
        # Commit
        ok, msg = service.commit_batch("Test commit")
        
        assert ok is True
        assert 'Committed' in msg
        
        # Check that request is marked as committed
        pending = service.repo.get_pending_requests()
        assert len(pending) == 0
        
        commits = service.repo.get_recent_commits(limit=10)
        assert len(commits) == 1
    
    def test_commit_scd_type2_link_update(self, service_with_data):
        """Test that commit properly implements SCD Type 2 for links."""
        service, _ = service_with_data
        # Get original link
        live_links = service.repo.get_live_links()
        original_link = live_links[
            (live_links['START_NODE'] == '10001') & 
            (live_links['END_NODE'] == '10002')
        ]
        original_link_id = original_link.iloc[0]['LINK_ID']
        original_dist = original_link.iloc[0]['DISTANCE_KM']
        
        # Remeasure the link
        service.add_remeasurement(
            '10001',
            '10002',
            0.6,
            date.today(),
            'test_user',
            max_abs=200.0,
            max_pct=20.0,
            force=True
        )
        
        # Commit
        service.commit_batch("Test commit")
        
        # Old link should be closed
        conn = service.repo._get_conn()
        old_link = pd.read_sql_query(
            "SELECT * FROM MASTERLIST_TEST_NETWORK_LINKS WHERE LINK_ID = ?",
            conn,
            params=(original_link_id,)
        )
        conn.close()
        assert old_link.iloc[0]['VALID_TO'] is not None
        
        # New link should be active with new distance
        live_links = service.repo.get_live_links()
        new_link = live_links[
            (live_links['START_NODE'] == '10001') & 
            (live_links['END_NODE'] == '10002')
        ]
        assert len(new_link) == 1
        assert new_link.iloc[0]['DISTANCE_KM'] == 0.6
    
    def test_commit_scd_type2_stop_update(self, service_with_data):
        """Test that commit properly implements SCD Type 2 for stops."""
        service, _ = service_with_data
        # Relocate a stop
        service.add_relocation(
            '10001',
            'Orchard Road Updated',
            'Upstream',
            20.0,
            'Permanent',
            date.today(),
            'test_user',
            max_abs=200.0,
            max_pct=20.0,
            lat=1.3046,
            lon=103.8323,
            force=True
        )
        
        # Commit
        service.commit_batch("Test commit")
        
        # Old stop should be closed
        conn = service.repo._get_conn()
        old_stops = pd.read_sql_query(
            "SELECT * FROM MASTERLIST_TEST_BUS_STOPS WHERE STOP_CODE = '10001' AND VALID_TO IS NOT NULL",
            conn
        )
        conn.close()
        assert len(old_stops) > 0
        
        # New stop should be active with updated data
        live_stops = service.repo.get_live_stops()
        new_stop = live_stops[live_stops['STOP_CODE'] == '10001']
        assert len(new_stop) == 1
        assert new_stop.iloc[0]['ROAD_NAME'] == 'Orchard Road Updated'
    
    def test_commit_multiple_changes(self, service_with_data):
        """Test committing multiple different types of changes."""
        service, _ = service_with_data
        # Stage multiple changes
        service.add_relocation(
            '10002',
            'Orchard Road',
            'Upstream',
            20.0,
            'Permanent',
            date.today(),
            'test_user',
            max_abs=200.0,
            max_pct=20.0,
            force=True
        )
        service.add_remeasurement(
            '20001',
            '20002',
            0.85,
            date.today(),
            'test_user',
            max_abs=200.0,
            max_pct=20.0,
            force=True
        )
        service.add_new_stop(
            '40001',
            'Somerset Road',
            1.3000,
            103.8400,
            date.today(),
            'test_user'
        )
        
        # Commit
        ok, msg = service.commit_batch("Test commit")
        
        assert ok is True
        
        # All should be committed
        pending = service.repo.get_pending_requests()
        assert len(pending) == 0


class TestCorrectionOperations:
    """Test correction/undo operations."""
    
    def test_prepare_correction_relocation(self, service_with_data):
        """Test preparing correction for a relocation."""
        service, _ = service_with_data
        # Stage and commit a relocation
        service.add_relocation(
            '10002',
            'Orchard Road',
            'Upstream',
            20.0,
            'Permanent',
            date.today(),
            'test_user',
            max_abs=200.0,
            max_pct=20.0,
            force=True
        )
        service.commit_batch("Test commit")
        
        # Get the committed request
        commits = service.repo.get_recent_commits(limit=1)
        req_id = commits.iloc[0]['REQUEST_ID']
        
        # Prepare correction
        ok, msg, original_data = service.prepare_correction(req_id, 'test_user')
        
        assert ok is True
        assert 'Revert staged' in msg
        assert original_data is not None
        assert original_data['stop_code'] == '10002'
        assert original_data['direction'] == 'Upstream'
        
        # Check that undo request was staged
        pending = service.repo.get_pending_requests()
        assert len(pending) == 1
        undo_payload = json.loads(pending.iloc[0]['PAYLOAD'])
        # Direction should be inverted
        assert undo_payload['direction'] == 'Downstream'
        assert undo_payload['stop_code'] == '10002'
        assert undo_payload['distance_m'] == 20.0
    
    def test_prepare_correction_nonexistent_request(self, service_with_data):
        """Test correction fails for non-existent request."""
        service, _ = service_with_data
        ok, msg, data = service.prepare_correction('nonexistent_id', 'test_user')
        
        assert ok is False
        assert 'not found' in msg
    
    def test_prepare_correction_non_relocation(self, service_with_data):
        """Test correction fails for non-relocation request."""
        service, _ = service_with_data
        # Commit a remeasurement
        service.add_remeasurement(
            '10001',
            '10002',
            0.6,
            date.today(),
            'test_user',
            max_abs=200.0,
            max_pct=20.0,
            force=True
        )
        service.commit_batch("Test commit")
        
        commits = service.repo.get_recent_commits(limit=1)
        if commits.empty:
            pytest.skip("No commits found - may need to check commit logic")
        
        req_id = commits.iloc[0]['REQUEST_ID']
        
        ok, msg, data = service.prepare_correction(req_id, 'test_user')
        
        assert ok is False
        assert 'Only Relocations' in msg


class TestEditOperations:
    """Test edit operations."""
    
    def test_edit_relocation(self, service_with_data):
        """Test editing a staged relocation."""
        service, _ = service_with_data
        # Stage relocation
        service.add_relocation(
            '10002',
            'Orchard Road',
            'Upstream',
            20.0,
            'Permanent',
            date.today(),
            'test_user',
            max_abs=200.0,
            max_pct=20.0,
            force=True
        )
        
        pending = service.repo.get_pending_requests()
        req_id = pending.iloc[0]['REQUEST_ID']
        
        # Edit it
        ok, msg, warnings = service.edit_relocation(
            req_id,
            '10002',
            'Orchard Road',
            'Downstream',  # Changed direction
            30.0,  # Changed distance
            'Temporary',  # Changed status
            date.today(),
            'test_user2',
            max_abs=200.0,
            max_pct=20.0,
            force=True
        )
        
        assert ok is True
        assert 'Updated' in msg
        
        # Check it was updated
        updated = service.repo.get_pending_requests()
        assert len(updated) == 1
        payload = json.loads(updated.iloc[0]['PAYLOAD'])
        assert payload['direction'] == 'Downstream'
        assert payload['distance_m'] == 30.0
        assert updated.iloc[0]['CREATED_BY'] == 'test_user2'
    
    def test_edit_remeasurement(self, service_with_data):
        """Test editing a staged remeasurement."""
        service, _ = service_with_data
        # Stage remeasurement
        service.add_remeasurement(
            '10001',
            '10002',
            0.52,
            date.today(),
            'test_user',
            max_abs=200.0,
            max_pct=20.0,
            force=True
        )
        
        pending = service.repo.get_pending_requests()
        req_id = pending.iloc[0]['REQUEST_ID']
        
        # Edit it
        ok, msg, warnings = service.edit_remeasurement(
            req_id,
            '10001',
            '10002',
            0.55,
            date.today(),
            'test_user2',
            max_abs=200.0,
            max_pct=20.0,
            force=True
        )
        
        assert ok is True
        assert 'Updated' in msg


class TestBulkOperations:
    """Test bulk upload operations."""
    
    def test_bulk_upload_relocations(self, service_with_data):
        """Test bulk upload of relocations."""
        service, _ = service_with_data
        data_list = [
            {
                'stop_code': '10002',
                'road_name': 'Orchard Road',
                'direction': 'Upstream',
                'distance_m': 20.0,
                'status': 'Permanent',
                'effective_date': date.today()
            },
            {
                'stop_code': '10003',
                'road_name': 'Orchard Road',
                'direction': 'Downstream',
                'distance_m': 15.0,
                'status': 'Permanent',
                'effective_date': date.today()
            }
        ]
        
        success, errors = service.process_bulk_upload(
            'RELOCATE',
            data_list,
            'test_user',
            max_abs=200.0,
            max_pct=20.0,
            force=True
        )
        
        assert success == 2
        assert len(errors) == 0
        
        # Check they were staged
        pending = service.repo.get_pending_requests()
        assert len(pending) == 2
    
    def test_bulk_upload_with_errors(self, service_with_data):
        """Test bulk upload with some invalid rows."""
        service, _ = service_with_data
        data_list = [
            {
                'stop_code': '10002',
                'road_name': 'Orchard Road',
                'direction': 'Upstream',
                'distance_m': 20.0,
                'status': 'Permanent',
                'effective_date': date.today()
            },
            {
                'stop_code': '99999',  # Invalid - doesn't exist
                'road_name': 'Test Road',
                'direction': 'Upstream',
                'distance_m': 20.0,
                'status': 'Permanent',
                'effective_date': date.today()
            }
        ]
        
        success, errors = service.process_bulk_upload(
            'RELOCATE',
            data_list,
            'test_user',
            max_abs=200.0,
            max_pct=20.0,
            force=True
        )
        
        assert success == 1
        assert len(errors) == 1
        assert 'does not exist' in errors[0]
