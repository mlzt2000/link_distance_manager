# Testing Documentation - Bus Network Manager v2

This directory contains comprehensive manual testing documentation for the Bus Network Manager application.

## Files

### 1. `MANUAL_TESTING_GUIDE.md`
**Comprehensive testing guide** with detailed test cases for all features.

- **Use when**: You need thorough, detailed testing procedures
- **Contains**: 
  - 20 major test sections
  - 100+ individual test cases
  - Step-by-step instructions
  - Expected results
  - Status checkboxes

### 2. `QUICK_TEST_CHECKLIST.md`
**Condensed checklist** for quick testing sessions.

- **Use when**: You need a quick smoke test or rapid verification
- **Contains**:
  - Quick reference checklist
  - Critical functions to test
  - 5-minute smoke test
  - Issue tracking section

### 3. `setup_test_data.py`
**Test data setup script** to create sample data for testing.

- **Use when**: You need test data to verify functionality
- **Creates**:
  - 5 test bus stops
  - 4 test links
  - 1 test service with route
  - Service timings for 3 day types
  - 1 staged relocation

## Quick Start

### 1. Setup Test Data
```bash
cd v2
export USE_SQLITE=1
python setup_test_data.py
```

This will create sample data you can use for testing.

### 2. Run the App
```bash
export USE_SQLITE=1
streamlit run streamlit_app.py
```

### 3. Start Testing
- **Quick test**: Use `QUICK_TEST_CHECKLIST.md`
- **Thorough test**: Use `MANUAL_TESTING_GUIDE.md`

## Test Coverage

The testing documentation covers:

### View Mode Features
- ✅ Stops Explorer
- ✅ Links Explorer
- ✅ Services Explorer
- ✅ Routes Explorer
- ✅ Service Timings Explorer
- ✅ Changes Between Reports
- ✅ Tools (Converter, Calculator, Lookup)

### Edit Mode Features
- ✅ Relocations (Create, Edit, Commit, Postpone, Cancel)
- ✅ Link Remeasurement
- ✅ Service Variation (Register, Process, Drafts)
- ✅ Stop Location Update

### Core Functions
- ✅ Coordinate conversion (SVY21 ↔ WGS84)
- ✅ Report date calculation
- ✅ Data validation
- ✅ Database operations
- ✅ History tracking
- ✅ State management

### Edge Cases
- ✅ Empty database handling
- ✅ Invalid inputs
- ✅ Missing required fields
- ✅ Duplicate entries
- ✅ Large datasets

## Testing Workflow

1. **Setup**: Run `setup_test_data.py` to create test data
2. **Start App**: Launch Streamlit app
3. **Quick Check**: Run 5-minute smoke test from quick checklist
4. **Full Test**: Work through comprehensive guide
5. **Document Issues**: Note any bugs or issues found

## Test Data

The setup script creates:
- **Stop Codes**: 12345, 12346, 12347, 12348, 12349
- **Service**: TEST_SVC_001 (Service 1, Direction 1)
- **Links**: Between consecutive stops
- **Coordinates**: Valid Singapore coordinates

You can use these in your testing, or create your own test data.

## Tips for Testers

1. **Start Small**: Begin with quick checklist, then expand
2. **Document Issues**: Note test case number, steps, and severity
3. **Test Real Scenarios**: Use realistic data when possible
4. **Check Edge Cases**: Test boundary conditions and error cases
5. **Verify Data**: After commits, verify data in database
6. **Multiple Browsers**: Test in different browsers if possible

## Critical Functions to Test

These functions were recently fixed or are critical:

1. **`get_active_stop_codes()`** - Recently fixed SQL issue
2. **Coordinate Conversion** - Core functionality
3. **Report Date Calculation** - Used throughout app
4. **Staging Operations** - Create, edit, delete, commit
5. **QUALIFY Rewrite** - SQLite compatibility

## Issue Reporting

When you find an issue, document:
- Test case number (from guide)
- Steps to reproduce
- Expected behavior
- Actual behavior
- Screenshots (if helpful)
- Severity (Critical/High/Medium/Low)

## Notes

- All tests assume SQLite mode (`USE_SQLITE=1`)
- Test data is safe to delete/recreate
- Some features may require admin access
- Report dates are calculated automatically (2nd/4th Sunday)

---

**Last Updated**: 2026-02-25  
**Version**: v2
