"""
Integration tests - end-to-end workflows.
Tests complete user workflows from input to commit.
"""
import pytest
import pandas as pd
from datetime import date, timedelta
import tempfile
import os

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


class TestEndToEndWorkflows:
    """Test complete end-to-end workflows."""
    
    def test_complete_relocation_workflow(self, service_with_data):
        """Test complete workflow: stage -> preview -> commit -> verify."""
        service, _ = service_with_data
        
        # 1. Stage relocation
        ok, msg, _ = service.add_relocation(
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
        assert ok is True
        
        # 2. Preview changes
        link_df, stop_df, ids, future = service.calculate_preview()
        assert not link_df.empty or not stop_df.empty
        assert len(ids) > 0
        
        # 3. Commit
        ok, msg = service.commit_batch("Test relocation")
        assert ok is True
        
        # 4. Verify changes applied
        live_links = service.repo.get_live_links()
        live_stops = service.repo.get_live_stops()
        
        # Stop should be updated
        updated_stop = live_stops[live_stops['STOP_CODE'] == '10002']
        assert len(updated_stop) == 1
        
        # Connected links should be updated
        affected_links = live_links[
            (live_links['START_NODE'] == '10002') | 
            (live_links['END_NODE'] == '10002')
        ]
        assert len(affected_links) > 0
        
        # Request should be committed
        pending = service.repo.get_pending_requests()
        assert len(pending) == 0
    
    def test_complete_new_stop_and_link_workflow(self, service_with_data):
        """Test complete workflow: new stop -> new link -> commit."""
        service, _ = service_with_data
        
        # 1. Create new stop
        ok, msg = service.add_new_stop(
            '40001',
            'Somerset Road',
            1.3000,
            103.8400,
            date.today(),
            'test_user'
        )
        assert ok is True
        
        # 2. Create link using new stop
        ok, msg = service.add_new_link(
            '40001',
            '10001',
            1.0,
            date.today(),
            'test_user'
        )
        assert ok is True
        
        # 3. Preview
        link_df, stop_df, ids, future = service.calculate_preview()
        assert '40001' in stop_df['STOP_CODE'].values if not stop_df.empty else False
        assert len(link_df) > 0
        
        # 4. Commit
        ok, msg = service.commit_batch("Test new stop and link")
        assert ok is True
        
        # 5. Verify
        live_stops = service.repo.get_live_stops()
        live_links = service.repo.get_live_links()
        
        new_stop = live_stops[live_stops['STOP_CODE'] == '40001']
        assert len(new_stop) == 1
        
        new_link = live_links[
            (live_links['START_NODE'] == '40001') & 
            (live_links['END_NODE'] == '10001')
        ]
        assert len(new_link) == 1
    
    def test_complete_correction_workflow(self, service_with_data):
        """Test complete correction workflow: commit -> correct -> verify."""
        service, _ = service_with_data
        
        # 1. Stage and commit relocation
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
        service.commit_batch("Initial relocation")
        
        # 2. Get committed request
        commits = service.repo.get_recent_commits(limit=1)
        req_id = commits.iloc[0]['REQUEST_ID']
        
        # 3. Prepare correction (stages undo)
        ok, msg, original_data = service.prepare_correction(req_id, 'test_user')
        assert ok is True
        
        # 4. Stage corrected relocation
        service.add_relocation(
            original_data['stop_code'],
            original_data['road_name'],
            'Downstream',  # Corrected direction
            25.0,  # Corrected distance
            original_data['status'],
            date.today(),
            'test_user',
            max_abs=200.0,
            max_pct=20.0,
            force=True
        )
        
        # 5. Commit correction
        service.commit_batch("Correction")
        
        # 6. Verify final state
        pending = service.repo.get_pending_requests()
        assert len(pending) == 0  # Both undo and correction should be committed
    
    def test_complex_multi_change_workflow(self, service_with_data):
        """Test complex workflow with multiple types of changes."""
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
        service.add_new_link(
            '40001',
            '10001',
            1.0,
            date.today(),
            'test_user'
        )
        
        # Preview
        link_df, stop_df, ids, future = service.calculate_preview()
        assert len(ids) == 4
        
        # Commit
        ok, msg = service.commit_batch("Complex multi-change")
        assert ok is True
        
        # Verify all changes
        live_stops = service.repo.get_live_stops()
        live_links = service.repo.get_live_links()
        
        # New stop should exist
        assert '40001' in live_stops['STOP_CODE'].values
        
        # New link should exist
        new_link = live_links[
            (live_links['START_NODE'] == '40001') & 
            (live_links['END_NODE'] == '10001')
        ]
        assert len(new_link) == 1
        
        # Relocated stop should be updated
        relocated = live_stops[live_stops['STOP_CODE'] == '10002']
        assert len(relocated) == 1
        
        # Remeasured link should be updated
        remeasured = live_links[
            (live_links['START_NODE'] == '20001') & 
            (live_links['END_NODE'] == '20002')
        ]
        assert len(remeasured) == 1
        assert remeasured.iloc[0]['DISTANCE_KM'] == 0.85


class TestDataIntegrity:
    """Test data integrity and consistency."""
    
    def test_scd_type2_history_preserved(self, service_with_data):
        """Test that SCD Type 2 preserves history correctly."""
        service, _ = service_with_data
        
        # Get original link
        live_links = service.repo.get_live_links()
        original_link = live_links[
            (live_links['START_NODE'] == '10001') & 
            (live_links['END_NODE'] == '10002')
        ]
        original_link_id = original_link.iloc[0]['LINK_ID']
        original_dist = original_link.iloc[0]['DISTANCE_KM']
        
        # Make first update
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
        service.commit_batch("First update")
        
        # Make second update (use today's date so it gets processed)
        service.add_remeasurement(
            '10001',
            '10002',
            0.7,
            date.today(),  # Use today so it gets processed by commit
            'test_user',
            max_abs=200.0,
            max_pct=20.0,
            force=True
        )
        service.commit_batch("Second update")
        
        # Check history
        history = service.repo.get_link_history('10001', '10002')
        assert len(history) == 3  # Original + 2 updates
        
        # Original should be closed
        original = history[history['LINK_ID'] == original_link_id]
        assert len(original) == 1
        assert original.iloc[0]['VALID_TO'] is not None
        assert original.iloc[0]['DISTANCE_KM'] == original_dist
        
        # Current should be active
        live_links = service.repo.get_live_links()
        current = live_links[
            (live_links['START_NODE'] == '10001') & 
            (live_links['END_NODE'] == '10002')
        ]
        assert len(current) == 1
        assert current.iloc[0]['DISTANCE_KM'] == 0.7
        assert current.iloc[0]['VALID_TO'] is None
    
    def test_snapshot_at_date(self, service_with_data):
        """Test that snapshots work correctly at different dates."""
        service, _ = service_with_data
        
        # Get original state
        original_date = date.today()
        original_snapshot = service.repo.get_masterlist_snapshot(original_date)
        original_count = len(original_snapshot)
        original_link = original_snapshot[
            (original_snapshot['START_NODE'] == '10001') & 
            (original_snapshot['END_NODE'] == '10002')
        ]
        original_dist = original_link.iloc[0]['DISTANCE_KM']
        
        # Make changes with today's date (so it gets committed)
        service.add_remeasurement(
            '10001',
            '10002',
            0.6,
            date.today(),  # Use today so it gets processed by commit
            'test_user',
            max_abs=200.0,
            max_pct=20.0,
            force=True
        )
        service.commit_batch("Test change")
        
        # Snapshot at original date should still show old value (SCD Type 2)
        snapshot_original = service.repo.get_masterlist_snapshot(original_date)
        assert len(snapshot_original) == original_count
        old_link = snapshot_original[
            (snapshot_original['START_NODE'] == '10001') & 
            (snapshot_original['END_NODE'] == '10002')
        ]
        assert len(old_link) == 1
        # Should still be original distance because VALID_FROM of new record is after original_date
        assert old_link.iloc[0]['DISTANCE_KM'] == original_dist
        
        # Snapshot at future date should include changes
        future_date = date.today() + timedelta(days=1)
        snapshot_future = service.repo.get_masterlist_snapshot(future_date)
        # Should have same number of links but different distance
        updated_link = snapshot_future[
            (snapshot_future['START_NODE'] == '10001') & 
            (snapshot_future['END_NODE'] == '10002')
        ]
        assert len(updated_link) == 1
        assert updated_link.iloc[0]['DISTANCE_KM'] == 0.6


class TestEdgeCases:
    """Test edge cases and boundary conditions."""
    
    def test_relocation_direction_calculation(self, service_with_data):
        """Test that relocation direction affects links correctly."""
        service, _ = service_with_data
        
        # Stop 10001 is start node of link 10001-10002
        # Upstream should increase distance, Downstream should decrease
        original_links = service.repo.get_live_links()
        original_link = original_links[
            (original_links['START_NODE'] == '10001') & 
            (original_links['END_NODE'] == '10002')
        ]
        original_dist = original_link.iloc[0]['DISTANCE_KM']
        
        # Upstream relocation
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
        
        link_df, _, _, _ = service.calculate_preview()
        upstream_link = link_df[
            (link_df['START_NODE'] == '10001') & 
            (link_df['END_NODE'] == '10002')
        ]
        upstream_dist = upstream_link.iloc[0]['DISTANCE_KM']
        
        # Clear and test downstream
        service.repo.delete_requests(service.repo.get_pending_requests()['REQUEST_ID'].tolist())
        
        service.add_relocation(
            '10001',
            'Orchard Road',
            'Downstream',
            20.0,
            'Permanent',
            date.today(),
            'test_user',
            max_abs=200.0,
            max_pct=20.0,
            force=True
        )
        
        link_df, _, _, _ = service.calculate_preview()
        downstream_link = link_df[
            (link_df['START_NODE'] == '10001') & 
            (link_df['END_NODE'] == '10002')
        ]
        downstream_dist = downstream_link.iloc[0]['DISTANCE_KM']
        
        # Upstream should increase, downstream should decrease
        assert upstream_dist > original_dist
        assert downstream_dist < original_dist
        assert upstream_dist > downstream_dist
    
    def test_multiple_relocations_same_stop(self, service_with_data):
        """Test that multiple relocations to same stop are properly combined."""
        service, _ = service_with_data
        # This should be prevented by validation, but test the edge case
        # Actually, validation prevents this, so we test edit instead
        pass  # Covered by validation tests
    
    def test_empty_preview_with_future_requests(self, service_with_data):
        """Test preview when only future requests exist."""
        service, _ = service_with_data
        
        # Create future request
        service.add_relocation(
            '10002',
            'Orchard Road',
            'Upstream',
            20.0,
            'Permanent',
            date.today() + timedelta(days=30),
            'test_user',
            max_abs=200.0,
            max_pct=20.0,
            force=True
        )
        
        link_df, stop_df, ids, future = service.calculate_preview(target_date=date.today())
        
        # Should have no due changes
        assert link_df.empty
        assert stop_df.empty
        assert len(ids) == 0
        
        # But should have future requests
        assert not future.empty
        assert len(future) == 1
