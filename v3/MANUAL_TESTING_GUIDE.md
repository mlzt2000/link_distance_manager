# Manual Testing Guide - Bus Network Manager v2

This guide provides comprehensive test cases for manual testing of the Bus Network Manager application. Test each section systematically and document any issues found.

## Prerequisites

1. **Database Setup**: Ensure SQLite database is initialized with `USE_SQLITE=1`
2. **Test Data**: You may need to insert sample data for testing. See "Test Data Setup" section below.
3. **Environment**: Run the app with `USE_SQLITE=1 streamlit run streamlit_app.py`

---

## Test Data Setup

Before testing, you may need to create test data. Here are sample SQL inserts:

```sql
-- Sample Bus Stop
INSERT INTO BUS_STOPS_HISTORY (
    BUS_STOP_CODE, EFFECTIVE_DATE, REPORT_DATE, VERSION_NUM,
    BUS_STOP_NAME, ROAD_NAME, LATITUDE, LONGITUDE,
    HAS_PIDS, HAS_INDICATOR_LIGHT, IS_OPERATIONAL
) VALUES (
    12345, '2026-01-01', '2026-01-15', 1,
    'Test Stop', 'Test Road', 1.290270, 103.851959,
    1, 0, 1
);

-- Sample Link
INSERT INTO BUS_STOP_LINKS_HISTORY (
    START_BUS_STOP_CODE, END_BUS_STOP_CODE, EFFECTIVE_DATE, REPORT_DATE, VERSION_NUM,
    FARE_DISTANCE_KM, PHYSICAL_DISTANCE_KM, IS_ACTIVE
) VALUES (
    12345, 12346, '2026-01-01', '2026-01-15', 1,
    0.5, 0.52, 1
);

-- Sample Service
INSERT INTO BUS_SERVICES_HISTORY (
    SERVICE_INTERNAL_ID, EFFECTIVE_DATE, REPORT_DATE, VERSION_NUM,
    SERVICE_NUM, ACTUAL_SERVICE_NUM, DIRECTION, OPERATOR_ID, IS_SERVICE_ACTIVE
) VALUES (
    'TEST_SVC_001', '2026-01-01', '2026-01-15', 1,
    1, '1', 1, 16, 1
);

-- Sample Route
INSERT INTO SERVICE_ROUTE_HISTORY (
    SERVICE_INTERNAL_ID, SEQUENCE_NUM, EFFECTIVE_DATE, REPORT_DATE, VERSION_NUM,
    BUS_STOP_CODE, ACTIVE_FLAG
) VALUES (
    'TEST_SVC_001', 1, '2026-01-01', '2026-01-15', 1,
    12345, 1
);
```

---

## 1. Application Startup & Configuration

### Test Case 1.1: Application Launch
- **Steps**:
  1. Start the app with `USE_SQLITE=1 streamlit run streamlit_app.py`
  2. Open browser to `http://localhost:8501`
- **Expected**: 
  - App loads without errors
  - Sidebar displays "🚌 Network Manager"
  - No error messages in console
- **Status**: ☐ Pass ☐ Fail

### Test Case 1.2: Report Date Selection
- **Steps**:
  1. Check sidebar "View as of Report Date" field
  2. Change the date to a future date
  3. Change to a past date
- **Expected**:
  - Date picker works correctly
  - App updates to show data as of selected date
  - No errors when changing dates
- **Status**: ☐ Pass ☐ Fail

### Test Case 1.3: Mode Selection
- **Steps**:
  1. Select "View Mode" in sidebar
  2. Select "Edit Mode" in sidebar
  3. Try to access "Admin Mode" (if password protected)
- **Expected**:
  - Mode switches correctly
  - UI updates based on selected mode
  - Admin mode requires password
- **Status**: ☐ Pass ☐ Fail

---

## 2. View Mode - Stops Explorer

### Test Case 2.1: View All Stops
- **Steps**:
  1. Select "View Mode" → "Stops"
  2. Check if stops table displays
  3. Verify columns: Stop Code, Marker ID, Name, Road, Latitude, Longitude, etc.
- **Expected**:
  - Table displays all stops
  - All expected columns are visible
  - Data is formatted correctly
- **Status**: ☐ Pass ☐ Fail

### Test Case 2.2: Filter Stops by Status
- **Steps**:
  1. In Stops view, use "Status" filter dropdown
  2. Select "Active Only"
  3. Select "Inactive Only"
  4. Select "All"
- **Expected**:
  - Filtering works correctly
  - Table updates to show filtered results
  - Counts match expected values
- **Status**: ☐ Pass ☐ Fail

### Test Case 2.3: Search Stop by Code
- **Steps**:
  1. Enter a stop code in search box
  2. Verify results
  3. Try invalid stop code
- **Expected**:
  - Valid stop code shows correct stop details
  - Invalid code shows appropriate message
  - No errors thrown
- **Status**: ☐ Pass ☐ Fail

### Test Case 2.4: View Stop History
- **Steps**:
  1. Search for a stop code
  2. Click on "History" tab or button
  3. Review history entries
- **Expected**:
  - History shows all versions of the stop
  - Dates are correct
  - Change descriptions are visible
- **Status**: ☐ Pass ☐ Fail

### Test Case 2.5: View Services Using Stop
- **Steps**:
  1. Search for a stop code
  2. Find "Services Using This Stop" section
  3. Verify service list
- **Expected**:
  - Shows all services that use the stop
  - Service numbers, directions, and operators are correct
- **Status**: ☐ Pass ☐ Fail

---

## 3. View Mode - Links Explorer

### Test Case 3.1: View All Links
- **Steps**:
  1. Select "View Mode" → "Links"
  2. Check if links table displays
  3. Verify columns: From Stop, To Stop, Fare Dist, Physical Dist, etc.
- **Expected**:
  - Table displays all links
  - All expected columns are visible
  - Distances are formatted correctly
- **Status**: ☐ Pass ☐ Fail

### Test Case 3.2: Filter Links by Status
- **Steps**:
  1. Use "Status" filter dropdown
  2. Test "Active Only", "Inactive Only", "All"
- **Expected**:
  - Filtering works correctly
  - Active links show IS_ACTIVE = True
- **Status**: ☐ Pass ☐ Fail

### Test Case 3.3: Search Link by Stop Codes
- **Steps**:
  1. Enter start and end stop codes
  2. Verify link details
  3. Try non-existent link
- **Expected**:
  - Valid link shows correct details
  - Invalid link shows appropriate message
- **Status**: ☐ Pass ☐ Fail

### Test Case 3.4: View Link History
- **Steps**:
  1. Search for a link
  2. View history tab
- **Expected**:
  - Shows all versions of the link
  - Distance changes are visible
- **Status**: ☐ Pass ☐ Fail

### Test Case 3.5: View Services Using Link
- **Steps**:
  1. Search for a link
  2. Find "Services Using This Link" section
- **Expected**:
  - Shows all services that traverse this link
  - Service information is correct
- **Status**: ☐ Pass ☐ Fail

---

## 4. View Mode - Services Explorer

### Test Case 4.1: View All Services
- **Steps**:
  1. Select "View Mode" → "Services"
  2. Check services table
- **Expected**:
  - All services displayed
  - Service numbers, directions, operators visible
- **Status**: ☐ Pass ☐ Fail

### Test Case 4.2: Filter Services by Operator
- **Steps**:
  1. Use operator filter dropdown
  2. Select different operators (SBST, SMRT, TTS, GAS)
- **Expected**:
  - Filtering works correctly
  - Only selected operator's services shown
- **Status**: ☐ Pass ☐ Fail

### Test Case 4.3: View Service Details
- **Steps**:
  1. Select a service from dropdown
  2. View Route tab
  3. View Timings tab
  4. View History tab
- **Expected**:
  - Route shows all stops in sequence
  - Timings show weekday/saturday/sunday schedules
  - History shows all changes
- **Status**: ☐ Pass ☐ Fail

### Test Case 4.4: View Service Route
- **Steps**:
  1. Select a service
  2. View route with stop names
  3. Check fare stages
- **Expected**:
  - Route is in correct sequence
  - Stop names are correct
  - Fare stages are accurate
- **Status**: ☐ Pass ☐ Fail

### Test Case 4.5: View Service Timings
- **Steps**:
  1. Select a service
  2. View timings for different day types
  3. Check headway ranges
- **Expected**:
  - First/last bus times displayed
  - Headway ranges for each period shown
  - Times formatted correctly
- **Status**: ☐ Pass ☐ Fail

---

## 5. View Mode - Routes Explorer

### Test Case 5.1: View Routes
- **Steps**:
  1. Select "View Mode" → "Routes"
  2. Check routes table
- **Expected**:
  - Routes displayed with service info
  - Can filter by operator
- **Status**: ☐ Pass ☐ Fail

### Test Case 5.2: View Route at Specific Date
- **Steps**:
  1. Select a service
  2. Go to Route History tab
  3. Select a date from dropdown
- **Expected**:
  - Route as it was on that date is shown
  - Correct stops displayed
- **Status**: ☐ Pass ☐ Fail

---

## 6. View Mode - Service Timings Explorer

### Test Case 6.1: View Timings
- **Steps**:
  1. Select "View Mode" → "Service Timings"
  2. Filter by service number, direction
  3. View different day types
- **Expected**:
  - Timings displayed correctly
  - Day type tabs work
  - Headway information accurate
- **Status**: ☐ Pass ☐ Fail

---

## 7. View Mode - Changes Between Reports

### Test Case 7.1: View Stop Changes
- **Steps**:
  1. Select "View Mode" → "Changes"
  2. Go to "Stop Changes" tab
  3. Select two report dates
- **Expected**:
  - Shows all stop changes between dates
  - New stops, relocations, updates listed
- **Status**: ☐ Pass ☐ Fail

### Test Case 7.2: View Link Changes
- **Steps**:
  1. Go to "Link Changes" tab
  2. Select report date range
- **Expected**:
  - Shows all link changes
  - Distance changes visible
- **Status**: ☐ Pass ☐ Fail

### Test Case 7.3: View Service Changes
- **Steps**:
  1. Go to "Service Changes" tab
- **Expected**:
  - Service changes between reports shown
- **Status**: ☐ Pass ☐ Fail

### Test Case 7.4: View Route Changes
- **Steps**:
  1. Go to "Route Changes" tab
- **Expected**:
  - Route modifications shown
- **Status**: ☐ Pass ☐ Fail

### Test Case 7.5: View Timing Changes
- **Steps**:
  1. Go to "Timing Changes" tab
- **Expected**:
  - Timing updates shown
- **Status**: ☐ Pass ☐ Fail

---

## 8. View Mode - Tools

### Test Case 8.1: Coordinate Converter
- **Steps**:
  1. Select "View Mode" → "Tools"
  2. Go to "Coordinate Converter" tab
  3. Enter SVY21 coordinates (e.g., 30000, 30000)
  4. Click "Convert to WGS84"
- **Expected**:
  - Converts SVY21 to WGS84 correctly
  - Shows latitude/longitude
  - Validates Singapore coordinates
- **Status**: ☐ Pass ☐ Fail

### Test Case 8.2: Parse & Convert Coordinates
- **Steps**:
  1. Enter coordinate string (e.g., "30000, 30000" or "1.290270, 103.851959")
  2. Click "Parse & Convert"
- **Expected**:
  - Parses different formats
  - Converts correctly
  - Shows both formats
- **Status**: ☐ Pass ☐ Fail

### Test Case 8.3: Distance Calculator
- **Steps**:
  1. Go to "Distance Calculator" tab
  2. Enter two stop codes or coordinates
  3. Click "Calculate Distance"
- **Expected**:
  - Calculates distance correctly
  - Shows result in kilometers
- **Status**: ☐ Pass ☐ Fail

### Test Case 8.4: Lookup Functions
- **Steps**:
  1. Test "Lookup Stop" with valid code
  2. Test "Lookup Link" with valid codes
  3. Test "Lookup Service" with number and direction
- **Expected**:
  - All lookups work correctly
  - Shows relevant information
- **Status**: ☐ Pass ☐ Fail

---

## 9. Edit Mode - Relocations

### Test Case 9.1: Create New Relocation
- **Steps**:
  1. Select "Edit Mode" → "Relocation"
  2. Click "Add New Relocation" or use data editor
  3. Enter:
     - Stop Code: 12345
     - Stop Name: "Test Stop"
     - Road Name: "Test Road"
     - New Latitude: 1.290270
     - New Longitude: 103.851959
     - Distance Change: "+5m downstream"
     - Implementation Date: Future date
     - Report Date: Next report date
  4. Save
- **Expected**:
  - Relocation saved to staging table
  - Appears in staged relocations list
  - State is "STAGED"
- **Status**: ☐ Pass ☐ Fail

### Test Case 9.2: Edit Staged Relocation
- **Steps**:
  1. Find a staged relocation
  2. Modify fields in data editor
  3. Save changes
- **Expected**:
  - Changes saved correctly
  - Updated data visible
- **Status**: ☐ Pass ☐ Fail

### Test Case 9.3: Delete Staged Relocation
- **Steps**:
  1. Select a staged relocation
  2. Click delete/remove button
  3. Confirm deletion
- **Expected**:
  - Relocation removed from staging
  - No errors
- **Status**: ☐ Pass ☐ Fail

### Test Case 9.4: Commit Relocation
- **Steps**:
  1. Select a staged relocation
  2. Change state to "COMMITTED"
  3. Enter report date
  4. Save
- **Expected**:
  - State changes to COMMITTED
  - Data appears in history tables
  - Can filter by committed state
- **Status**: ☐ Pass ☐ Fail

### Test Case 9.5: Postpone Relocation
- **Steps**:
  1. Select a staged relocation
  2. Click "Postpone" button
  3. Add notes (optional)
- **Expected**:
  - State changes to POSTPONED
  - Appears in postponed filter
- **Status**: ☐ Pass ☐ Fail

### Test Case 9.6: Cancel Relocation
- **Steps**:
  1. Select a staged relocation
  2. Click "Cancel" button
- **Expected**:
  - State changes to CANCELLED
  - No longer in active staging
- **Status**: ☐ Pass ☐ Fail

### Test Case 9.7: View Relocation History
- **Steps**:
  1. Filter by different states (Staged, Committed, Postponed, Cancelled)
  2. Review history entries
- **Expected**:
  - All states filter correctly
  - History shows all changes
  - Dates and users tracked
- **Status**: ☐ Pass ☐ Fail

### Test Case 9.8: Bulk Operations
- **Steps**:
  1. Create multiple relocations
  2. Test "Clear All" button
  3. Test "Revert" button
  4. Test "Save" for all
- **Expected**:
  - Bulk operations work correctly
  - No data loss
- **Status**: ☐ Pass ☐ Fail

---

## 10. Edit Mode - Link Remeasurement

### Test Case 10.1: Create New Remeasurement
- **Steps**:
  1. Select "Edit Mode" → "Link Remeasurement"
  2. Enter:
     - Start Stop Code: 12345
     - End Stop Code: 12346
     - New Distance: 0.55
     - Distance Change: +0.03
     - Effective Date: Future date
     - Report Date: Next report date
  3. Save
- **Expected**:
  - Remeasurement saved
  - Appears in staged list
- **Status**: ☐ Pass ☐ Fail

### Test Case 10.2: Edit Remeasurement
- **Steps**:
  1. Modify a staged remeasurement
  2. Update distance values
  3. Save
- **Expected**:
  - Changes saved correctly
- **Status**: ☐ Pass ☐ Fail

### Test Case 10.3: State Management
- **Steps**:
  1. Test Commit, Postpone, Cancel for remeasurements
- **Expected**:
  - All state changes work
  - History tracked
- **Status**: ☐ Pass ☐ Fail

---

## 11. Edit Mode - Service Variation

### Test Case 11.1: Register Service Variation
- **Steps**:
  1. Select "Edit Mode" → "Service Variation"
  2. Go to "Register" tab
  3. Enter service details:
     - Service Number: "1"
     - Direction: 1
     - PTO: SBST
     - Type: Stopping Pattern
     - Effective Date: Future date
  4. Click "Register All"
- **Expected**:
  - Service variation registered
  - Appears in processing queue
- **Status**: ☐ Pass ☐ Fail

### Test Case 11.2: Process Service Variation
- **Steps**:
  1. Go to "Process" tab
  2. Select a registered variation
  3. Load current route
  4. Edit route (add/remove stops)
  5. Save to drafts
- **Expected**:
  - Route editing works
  - Changes saved to drafts
- **Status**: ☐ Pass ☐ Fail

### Test Case 11.3: Edit Route Details
- **Steps**:
  1. Edit PTO, Type, dates
  2. Update route for each direction
- **Expected**:
  - All edits save correctly
- **Status**: ☐ Pass ☐ Fail

### Test Case 11.4: View Drafts
- **Steps**:
  1. Go to "Drafts" tab
  2. Review draft variations
- **Expected**:
  - Drafts listed correctly
  - Can edit or commit
- **Status**: ☐ Pass ☐ Fail

### Test Case 11.5: Commit Service Variation
- **Steps**:
  1. Select a draft
  2. Commit with report date
- **Expected**:
  - Committed to database
  - Appears in history
- **Status**: ☐ Pass ☐ Fail

---

## 12. Edit Mode - Stop Location Update

### Test Case 12.1: Create Location Update
- **Steps**:
  1. Select "Edit Mode" → "Stop Location Update"
  2. Enter:
     - Stop Code: 12345
     - New Latitude: 1.291000
     - New Longitude: 103.852000
     - Effective Date: Future date
     - Report Date: Next report date
  3. Save
- **Expected**:
  - Location update saved
  - Appears in staging
- **Status**: ☐ Pass ☐ Fail

### Test Case 12.2: State Management
- **Steps**:
  1. Test all state changes (Staged, Committed, Postponed, Cancelled)
- **Expected**:
  - All states work correctly
- **Status**: ☐ Pass ☐ Fail

---

## 13. Admin Mode

### Test Case 13.1: Access Admin Mode
- **Steps**:
  1. Enter admin password (if configured)
  2. Click "Unlock"
- **Expected**:
  - Admin mode unlocks
  - Admin options visible
- **Status**: ☐ Pass ☐ Fail

### Test Case 13.2: Admin Functions
- **Steps**:
  1. Test admin entity selection
  2. Test admin-specific functions
- **Expected**:
  - Admin functions accessible
  - Can lock admin mode
- **Status**: ☐ Pass ☐ Fail

---

## 14. Data Validation & Error Handling

### Test Case 14.1: Invalid Inputs
- **Steps**:
  1. Enter invalid stop codes (non-numeric, out of range)
  2. Enter invalid coordinates (outside Singapore)
  3. Enter invalid dates (past effective dates)
  4. Enter invalid distances (negative, too large)
- **Expected**:
  - Validation errors shown
  - No crashes
  - Helpful error messages
- **Status**: ☐ Pass ☐ Fail

### Test Case 14.2: Missing Required Fields
- **Steps**:
  1. Try to save relocation without required fields
  2. Try to save remeasurement without distances
- **Expected**:
  - Validation prevents saving
  - Clear error messages
- **Status**: ☐ Pass ☐ Fail

### Test Case 14.3: Duplicate Entries
- **Steps**:
  1. Try to create duplicate relocation for same stop/date
  2. Try to create duplicate remeasurement
- **Expected**:
  - Duplicate detection works
  - Appropriate warnings
- **Status**: ☐ Pass ☐ Fail

---

## 15. Coordinate Conversion Functions

### Test Case 15.1: SVY21 to WGS84
- **Steps**:
  1. Test multiple SVY21 coordinates
  2. Verify conversion accuracy
- **Expected**:
  - Conversions accurate
  - Results within Singapore bounds
- **Status**: ☐ Pass ☐ Fail

### Test Case 15.2: WGS84 to SVY21
- **Steps**:
  1. Test WGS84 coordinates
  2. Convert to SVY21
- **Expected**:
  - Conversions accurate
- **Status**: ☐ Pass ☐ Fail

### Test Case 15.3: Coordinate Parsing
- **Steps**:
  1. Test various input formats:
     - "30000, 30000"
     - "30000,30000"
     - "1.290270, 103.851959"
     - "1°17'25.0\"N 103°51'7.1\"E"
- **Expected**:
  - All formats parsed correctly
  - Appropriate conversions shown
- **Status**: ☐ Pass ☐ Fail

---

## 16. Report Date Functions

### Test Case 16.1: Report Date Calculation
- **Steps**:
  1. Test "Standard" report date mode
  2. Test "Ad-hoc" report date mode
  3. Verify next report date calculation
- **Expected**:
  - Standard dates calculated correctly (2nd/4th Sunday)
  - Ad-hoc dates work
  - Previous report date shown correctly
- **Status**: ☐ Pass ☐ Fail

### Test Case 16.2: Report Date Range
- **Steps**:
  1. Select different report dates
  2. Verify "Previous" and "Range" display
- **Expected**:
  - Date ranges calculated correctly
  - Changes between reports shown
- **Status**: ☐ Pass ☐ Fail

---

## 17. Database Operations

### Test Case 17.1: Data Persistence
- **Steps**:
  1. Create staging entries
  2. Refresh page
  3. Verify data still exists
- **Expected**:
  - Data persists after refresh
  - No data loss
- **Status**: ☐ Pass ☐ Fail

### Test Case 17.2: Commit Operations
- **Steps**:
  1. Commit a relocation
  2. Verify it appears in history tables
  3. Check data integrity
- **Expected**:
  - Committed data in correct tables
  - Version numbers incremented
  - Timestamps correct
- **Status**: ☐ Pass ☐ Fail

### Test Case 17.3: Query Performance
- **Steps**:
  1. Test with large datasets
  2. Check query response times
- **Expected**:
  - Queries complete in reasonable time
  - No timeouts
- **Status**: ☐ Pass ☐ Fail

---

## 18. UI/UX Testing

### Test Case 18.1: Navigation
- **Steps**:
  1. Navigate between all modes and views
  2. Test sidebar navigation
  3. Test tab switching
- **Expected**:
  - Smooth navigation
  - No broken links
  - State preserved where appropriate
- **Status**: ☐ Pass ☐ Fail

### Test Case 18.2: Data Tables
- **Steps**:
  1. Test table sorting
  2. Test table filtering
  3. Test pagination (if applicable)
- **Expected**:
  - All table functions work
  - Data displays correctly
- **Status**: ☐ Pass ☐ Fail

### Test Case 18.3: Forms and Inputs
- **Steps**:
  1. Test all input fields
  2. Test dropdowns
  3. Test date pickers
  4. Test buttons
- **Expected**:
  - All inputs work correctly
  - Validation feedback clear
  - Buttons respond appropriately
- **Status**: ☐ Pass ☐ Fail

### Test Case 18.4: Error Messages
- **Steps**:
  1. Trigger various error conditions
  2. Check error message clarity
- **Expected**:
  - Error messages helpful
  - No technical jargon for users
  - Suggests fixes
- **Status**: ☐ Pass ☐ Fail

---

## 19. Integration Testing

### Test Case 19.1: End-to-End Relocation Workflow
- **Steps**:
  1. Create relocation
  2. Stage it
  3. Review and edit
  4. Commit
  5. Verify in history
  6. Check stop data updated
- **Expected**:
  - Complete workflow works
  - Data flows correctly
- **Status**: ☐ Pass ☐ Fail

### Test Case 19.2: End-to-End Remeasurement Workflow
- **Steps**:
  1. Create remeasurement
  2. Stage and commit
  3. Verify link distances updated
- **Expected**:
  - Complete workflow works
- **Status**: ☐ Pass ☐ Fail

### Test Case 19.3: Service Variation Workflow
- **Steps**:
  1. Register variation
  2. Process route
  3. Save to drafts
  4. Commit
  5. Verify route updated
- **Expected**:
  - Complete workflow works
- **Status**: ☐ Pass ☐ Fail

---

## 20. Edge Cases

### Test Case 20.1: Empty Database
- **Steps**:
  1. Test with empty database
  2. Verify no crashes
  3. Check appropriate messages
- **Expected**:
  - Handles empty state gracefully
  - Shows "No data" messages
- **Status**: ☐ Pass ☐ Fail

### Test Case 20.2: Concurrent Edits
- **Steps**:
  1. Open app in two browsers
  2. Make edits in both
  3. Verify no conflicts
- **Expected**:
  - Handles concurrent access
  - Last save wins or appropriate locking
- **Status**: ☐ Pass ☐ Fail

### Test Case 20.3: Large Data Sets
- **Steps**:
  1. Test with many stops/links/services
  2. Verify performance
- **Expected**:
  - App handles large datasets
  - Performance acceptable
- **Status**: ☐ Pass ☐ Fail

### Test Case 20.4: Special Characters
- **Steps**:
  1. Enter special characters in text fields
  2. Test SQL injection attempts (safely)
- **Expected**:
  - Special characters handled
  - SQL injection prevented
- **Status**: ☐ Pass ☐ Fail

---

## Test Summary

### Overall Status
- **Total Test Cases**: ___
- **Passed**: ___
- **Failed**: ___
- **Blocked**: ___

### Critical Issues Found
1. 
2. 
3. 

### Minor Issues Found
1. 
2. 
3. 

### Notes
_Add any additional observations or notes here_

---

## Testing Checklist

Use this checklist to track your testing progress:

- [ ] Application Startup & Configuration
- [ ] View Mode - Stops Explorer
- [ ] View Mode - Links Explorer
- [ ] View Mode - Services Explorer
- [ ] View Mode - Routes Explorer
- [ ] View Mode - Service Timings Explorer
- [ ] View Mode - Changes Between Reports
- [ ] View Mode - Tools
- [ ] Edit Mode - Relocations
- [ ] Edit Mode - Link Remeasurement
- [ ] Edit Mode - Service Variation
- [ ] Edit Mode - Stop Location Update
- [ ] Admin Mode
- [ ] Data Validation & Error Handling
- [ ] Coordinate Conversion Functions
- [ ] Report Date Functions
- [ ] Database Operations
- [ ] UI/UX Testing
- [ ] Integration Testing
- [ ] Edge Cases

---

## Notes for Testers

1. **Document Issues**: When you find a bug, note:
   - Test case number
   - Steps to reproduce
   - Expected vs actual behavior
   - Screenshots if helpful

2. **Test Data**: Use realistic test data that matches production patterns

3. **Browser Testing**: Test in multiple browsers (Chrome, Firefox, Safari)

4. **Performance**: Note any slow operations or timeouts

5. **Accessibility**: Check keyboard navigation, screen reader compatibility

---

**Last Updated**: [Date]
**Tester**: [Name]
**Version**: v2
