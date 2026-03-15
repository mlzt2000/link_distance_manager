# Quick Test Checklist - Bus Network Manager v2

A condensed checklist for quick manual testing. Mark items as you test.

## Setup
- [ ] App starts without errors
- [ ] Database connection works
- [ ] Test data loaded (if needed)

## Basic Navigation
- [ ] Switch between View Mode and Edit Mode
- [ ] Change report date
- [ ] Sidebar navigation works
- [ ] Tabs switch correctly

## View Mode - Quick Tests

### Stops
- [ ] View stops table
- [ ] Filter by status (All/Active/Inactive)
- [ ] Search stop by code
- [ ] View stop history
- [ ] View services using stop

### Links
- [ ] View links table
- [ ] Filter by status
- [ ] Search link by stop codes
- [ ] View link history
- [ ] View services using link

### Services
- [ ] View services table
- [ ] Filter by operator
- [ ] View service route
- [ ] View service timings
- [ ] View service history

### Routes
- [ ] View routes
- [ ] Filter by operator
- [ ] View route at specific date
- [ ] View route history

### Timings
- [ ] View service timings
- [ ] Filter by service/direction
- [ ] View different day types

### Changes
- [ ] View stop changes between reports
- [ ] View link changes
- [ ] View service changes
- [ ] View route changes
- [ ] View timing changes

### Tools
- [ ] Coordinate converter (SVY21 ↔ WGS84)
- [ ] Parse & convert coordinates
- [ ] Distance calculator
- [ ] Lookup stop
- [ ] Lookup link
- [ ] Lookup service

## Edit Mode - Quick Tests

### Relocations
- [ ] Create new relocation
- [ ] Edit staged relocation
- [ ] Delete relocation
- [ ] Commit relocation
- [ ] Postpone relocation
- [ ] Cancel relocation
- [ ] Filter by state
- [ ] View relocation history

### Link Remeasurement
- [ ] Create new remeasurement
- [ ] Edit remeasurement
- [ ] Commit/Postpone/Cancel
- [ ] View history

### Service Variation
- [ ] Register new variation
- [ ] Process route
- [ ] Edit route details
- [ ] Save to drafts
- [ ] Commit variation
- [ ] View drafts

### Stop Location Update
- [ ] Create location update
- [ ] Edit update
- [ ] State management (Commit/Postpone/Cancel)
- [ ] View history

## Data Validation
- [ ] Invalid stop codes rejected
- [ ] Invalid coordinates rejected
- [ ] Missing required fields prevented
- [ ] Duplicate entries detected
- [ ] Error messages clear and helpful

## Coordinate Functions
- [ ] SVY21 → WGS84 conversion
- [ ] WGS84 → SVY21 conversion
- [ ] Coordinate parsing (various formats)
- [ ] Singapore bounds validation

## Report Dates
- [ ] Standard report date calculation
- [ ] Ad-hoc report dates
- [ ] Previous report date display
- [ ] Date range calculation

## Database Operations
- [ ] Data persists after refresh
- [ ] Commits work correctly
- [ ] History tracked properly
- [ ] Version numbers increment

## UI/UX
- [ ] Tables display correctly
- [ ] Forms work properly
- [ ] Buttons respond
- [ ] Navigation smooth
- [ ] No broken links

## Edge Cases
- [ ] Empty database handled
- [ ] Large datasets perform well
- [ ] Special characters handled
- [ ] Concurrent access (if applicable)

## Critical Functions to Test Thoroughly

### Must Work:
1. **get_active_stop_codes()** - Fixed recently, verify works
2. **Coordinate conversion** - Core functionality
3. **Report date calculation** - Used throughout
4. **Staging operations** - Create, edit, delete, commit
5. **History queries** - View changes over time

### Test with Real Data:
- Use actual bus stop codes if available
- Test with real coordinate pairs
- Verify distances make sense
- Check service routes are logical

## Quick Smoke Test (5 minutes)
If short on time, test these critical paths:
1. [ ] App loads
2. [ ] View stops (search one)
3. [ ] View links (search one)
4. [ ] Create one relocation
5. [ ] Commit relocation
6. [ ] Coordinate converter
7. [ ] Report date selection

## Issues Found
Document any issues here:

1. **Issue**: 
   - **Location**: 
   - **Steps to Reproduce**: 
   - **Severity**: Critical / High / Medium / Low

2. **Issue**: 
   - **Location**: 
   - **Steps to Reproduce**: 
   - **Severity**: Critical / High / Medium / Low

---

**Tester**: _______________  
**Date**: _______________  
**Version**: v2
