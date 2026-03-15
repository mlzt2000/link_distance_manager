#!/usr/bin/env python3
"""
Test Data Setup Script for Bus Network Manager v2

This script creates sample test data for manual testing.
Run with: python setup_test_data.py

Make sure USE_SQLITE=1 is set and the database is initialized.
"""

import os
import sys
from datetime import date, timedelta

# Add current directory to path
sys.path.insert(0, os.path.dirname(__file__))

from db_backend import session, use_sqlite, get_sqlite_path
from db_init_sqlite import init_database

def get_next_sunday():
    """Get next Sunday from today."""
    today = date.today()
    days_ahead = 6 - today.weekday()  # Sunday is 6
    if days_ahead <= 0:
        days_ahead += 7
    return today + timedelta(days=days_ahead)

def setup_test_data():
    """Create test data for manual testing."""
    
    if not use_sqlite():
        print("ERROR: This script only works with SQLite. Set USE_SQLITE=1")
        return False
    
    # Initialize database if needed
    db_path = get_sqlite_path()
    init_database(db_path)
    
    # Report dates
    base_date = date(2026, 1, 1)
    report_date_1 = get_next_sunday()  # First report
    report_date_2 = report_date_1 + timedelta(days=14)  # Second report (2 weeks later)
    
    print(f"Setting up test data...")
    print(f"Report Date 1: {report_date_1}")
    print(f"Report Date 2: {report_date_2}")
    print()
    
    try:
        # 1. Create Test Bus Stops
        print("Creating test bus stops...")
        stops_data = [
            (12345, "Test Stop A", "Test Road A", 1.290270, 103.851959, 1, 0),
            (12346, "Test Stop B", "Test Road B", 1.291000, 103.852000, 1, 1),
            (12347, "Test Stop C", "Test Road C", 1.292000, 103.853000, 0, 0),
            (12348, "Test Stop D", "Test Road D", 1.293000, 103.854000, 1, 0),
            (12349, "Test Stop E", "Test Road E", 1.294000, 103.855000, 0, 1),
        ]
        
        for stop_code, name, road, lat, lon, has_pids, has_light in stops_data:
            query = f"""
            INSERT INTO BUS_STOPS_HISTORY (
                BUS_STOP_CODE, EFFECTIVE_DATE, REPORT_DATE, VERSION_NUM,
                BUS_STOP_NAME, ROAD_NAME, LATITUDE, LONGITUDE,
                HAS_PIDS, HAS_INDICATOR_LIGHT, DESCRIPTION_OF_CHANGE
            ) VALUES (
                {stop_code}, '{base_date}', '{report_date_1}', 1,
                '{name}', '{road}', {lat}, {lon},
                {has_pids}, {has_light}, 'Initial test data'
            )
            """
            session.sql(query).collect()
            print(f"  ✓ Created stop {stop_code}: {name}")
        
        # 2. Create Test Links
        print("\nCreating test links...")
        links_data = [
            (12345, 12346, 0.5, 0.52),  # A → B
            (12346, 12347, 0.6, 0.63),  # B → C
            (12347, 12348, 0.7, 0.74),  # C → D
            (12348, 12349, 0.8, 0.85),  # D → E
        ]
        
        for start, end, fare_dist, phys_dist in links_data:
            query = f"""
            INSERT INTO BUS_STOP_LINKS_HISTORY (
                START_BUS_STOP_CODE, END_BUS_STOP_CODE, EFFECTIVE_DATE, REPORT_DATE, VERSION_NUM,
                FARE_DISTANCE_KM, PHYSICAL_DISTANCE_KM, DESCRIPTION_OF_CHANGE
            ) VALUES (
                {start}, {end}, '{base_date}', '{report_date_1}', 1,
                {fare_dist}, {phys_dist}, 'Initial test data'
            )
            """
            session.sql(query).collect()
            print(f"  ✓ Created link {start} → {end}")
        
        # 3. Create Test Service
        print("\nCreating test service...")
        service_id = "TEST_SVC_001"
        query = f"""
        INSERT INTO BUS_SERVICES_HISTORY (
            SERVICE_INTERNAL_ID, EFFECTIVE_DATE, REPORT_DATE, VERSION_NUM,
            SERVICE_NUM, ACTUAL_SERVICE_NUM, DIRECTION, OPERATOR_ID, IS_SERVICE_ACTIVE,
            DESCRIPTION_OF_CHANGE
        ) VALUES (
            '{service_id}', '{base_date}', '{report_date_1}', 1,
            1, '1', 1, 16, 1,
            'Initial test data'
        )
        """
        session.sql(query).collect()
        print(f"  ✓ Created service {service_id}")
        
        # 4. Create Test Route
        print("\nCreating test route...")
        sequence = 1
        for stop_code in [12345, 12346, 12347, 12348, 12349]:
            query = f"""
            INSERT INTO SERVICE_ROUTE_HISTORY (
                SERVICE_INTERNAL_ID, SEQUENCE_NUM, EFFECTIVE_DATE, REPORT_DATE, VERSION_NUM,
                BUS_STOP_CODE, ACTIVE_FLAG, DESCRIPTION_OF_CHANGE
            ) VALUES (
                '{service_id}', {sequence}, '{base_date}', '{report_date_1}', 1,
                {stop_code}, 1, 'Initial test data'
            )
            """
            session.sql(query).collect()
            sequence += 1
        print(f"  ✓ Created route with {sequence - 1} stops")
        
        # 5. Create Test Service Timings
        print("\nCreating test service timings...")
        timings_data = [
            ("WEEKDAY", "05:30", "23:45", 5, 8, 10, 12, 5, 8, 10, 15),
            ("SATURDAY", "05:45", "23:30", 6, 9, 12, 15, 6, 9, 12, 18),
            ("SUNDAY_PH", "06:00", "23:00", 8, 12, 15, 20, 8, 12, 15, 20),
        ]
        
        for day_type, first_bus, last_bus, am_peak_min, am_peak_max, am_off_min, am_off_max, pm_peak_min, pm_peak_max, pm_off_min, pm_off_max in timings_data:
            query = f"""
            INSERT INTO SERVICE_TIMINGS_HISTORY (
                SERVICE_INTERNAL_ID, DAY_TYPE, EFFECTIVE_DATE, REPORT_DATE, VERSION_NUM,
                FIRST_BUS_TIME, LAST_BUS_TIME,
                AM_PEAK_HEADWAY_MIN, AM_PEAK_HEADWAY_MAX,
                AM_OFF_PEAK_HEADWAY_MIN, AM_OFF_PEAK_HEADWAY_MAX,
                PM_PEAK_HEADWAY_MIN, PM_PEAK_HEADWAY_MAX,
                PM_OFF_PEAK_HEADWAY_MIN, PM_OFF_PEAK_HEADWAY_MAX,
                DESCRIPTION_OF_CHANGE
            ) VALUES (
                '{service_id}', '{day_type}', '{base_date}', '{report_date_1}', 1,
                '{first_bus}', '{last_bus}',
                {am_peak_min}, {am_peak_max},
                {am_off_min}, {am_off_max},
                {pm_peak_min}, {pm_peak_max},
                {pm_off_min}, {pm_off_max},
                'Initial test data'
            )
            """
            session.sql(query).collect()
            print(f"  ✓ Created timings for {day_type}")
        
        # 6. Create a sample staged relocation
        print("\nCreating sample staged relocation...")
        import uuid
        stage_id = str(uuid.uuid4())
        query = f"""
        INSERT INTO STAGED_RELOCATIONS (
            STAGE_ID, IMPLEMENTATION_DATE, REPORT_DATE, STOP_CODE,
            STOP_NAME, ROAD_NAME, STATUS, DOWNSTREAM_M, LATERAL_M,
            NEW_LATITUDE, NEW_LONGITUDE, STAGED_BY, STATE,
            CURRENT_STOP_NAME, CURRENT_ROAD_NAME, CURRENT_LATITUDE, CURRENT_LONGITUDE,
            CURRENT_HAS_PIDS, CURRENT_HAS_INDICATOR_LIGHT, END_DATE
        ) VALUES (
            '{stage_id}', '{base_date + timedelta(days=30)}', '{report_date_2}',
            12345, 'Test Stop A', 'Test Road A', 'RELOCATE',
            5.0, 0.0, 1.290300, 103.852000, 'test_user', 'STAGED',
            'Test Stop A', 'Test Road A', 1.290270, 103.851959, 1, 0,
            '{base_date + timedelta(days=60)}'
        )
        """
        session.sql(query).collect()
        print(f"  ✓ Created staged relocation for stop 12345")
        
        print("\n" + "="*50)
        print("Test data setup complete!")
        print("="*50)
        print("\nTest Data Summary:")
        print(f"  - Bus Stops: {len(stops_data)}")
        print(f"  - Links: {len(links_data)}")
        print(f"  - Service: 1 (TEST_SVC_001)")
        print(f"  - Route Stops: 5")
        print(f"  - Service Timings: 3 day types")
        print(f"  - Staged Relocation: 1")
        print("\nYou can now test the application with this data.")
        print(f"\nTest with stop codes: {', '.join(str(s[0]) for s in stops_data)}")
        print(f"Test service: {service_id} (Service 1, Direction 1)")
        
        return True
        
    except Exception as e:
        print(f"\nERROR: Failed to create test data: {e}")
        import traceback
        traceback.print_exc()
        return False

if __name__ == "__main__":
    print("Bus Network Manager v2 - Test Data Setup")
    print("="*50)
    
    if setup_test_data():
        print("\n✓ Setup successful!")
        sys.exit(0)
    else:
        print("\n✗ Setup failed!")
        sys.exit(1)
