# Test Suite Documentation

## Overview

This test suite provides comprehensive coverage for the Bus Network Manager application. The tests are organized into several categories:

1. **Repository Tests** (`test_repository.py`) - Database operations and data integrity
2. **Service Validation Tests** (`test_service_validation.py`) - Business rule validation
3. **Service Business Logic Tests** (`test_service_business_logic.py`) - Core business logic (preview, commit, corrections)
4. **Integration Tests** (`test_integration.py`) - End-to-end workflows

## Test Data

Test data fixtures are defined in `test_data_fixtures.py`:
- **Test Stops**: 6 bus stops across different areas (Orchard, Marina Bay, Jurong East)
- **Test Links**: 5 links connecting the stops with varying distances
- **Marker Mapping**: Sample marker-to-stop mappings for BST validation

## Running Tests

### Run all tests
```bash
source .venv/bin/activate
pytest
```

### Run specific test file
```bash
pytest tests/test_repository.py
```

### Run specific test class
```bash
pytest tests/test_service_validation.py::TestRelocationValidation
```

### Run specific test
```bash
pytest tests/test_service_validation.py::TestRelocationValidation::test_valid_relocation
```

### Run with coverage
```bash
pytest --cov=. --cov-report=html
```

### Run in verbose mode
```bash
pytest -v
```

## Test Categories

### Repository Tests
- **Reads**: Testing all read operations (get_live_links, get_live_stops, etc.)
- **Writes**: Testing staging, updating, and deleting requests
- **Commit**: Testing SCD Type 2 commit operations
- **History**: Testing history and audit operations
- **Admin**: Testing bootstrap/overwrite operations
- **Marker Mapping**: Testing marker mapping operations

### Service Validation Tests
- **Relocation Validation**: 
  - Valid relocations
  - Non-existent stops
  - Stops not connected to links
  - Threshold violations
  - Distance rounding
  - Duplicate pending requests
  
- **Remeasurement Validation**:
  - Valid remeasurements
  - Non-existent links
  - Absolute threshold violations
  - Percentage threshold violations
  - Duplicate pending requests

- **New Stop Validation**:
  - Valid new stops
  - Duplicate stops
  - Invalid stop codes (non-numeric)
  - Duplicate pending requests

- **New Link Validation**:
  - Valid new links
  - Duplicate links
  - Missing start/end stops
  - Date validation with pending stops

### Service Business Logic Tests
- **Preview Calculation**:
  - Empty previews
  - Single relocations
  - Multiple link effects
  - Remeasurement overriding relocations
  - New stops and links
  - Future request separation

- **Commit Operations**:
  - Empty commits
  - Single relocations
  - SCD Type 2 for links
  - SCD Type 2 for stops
  - Multiple change types

- **Correction Operations**:
  - Preparing corrections
  - Non-existent requests
  - Non-relocation requests

- **Edit Operations**:
  - Editing relocations
  - Editing remeasurements

- **Bulk Operations**:
  - Bulk uploads
  - Bulk uploads with errors

### Integration Tests
- **End-to-End Workflows**:
  - Complete relocation workflow
  - New stop and link workflow
  - Correction workflow
  - Complex multi-change workflow

- **Data Integrity**:
  - SCD Type 2 history preservation
  - Snapshot at date functionality

- **Edge Cases**:
  - Relocation direction calculations
  - Multiple relocations
  - Empty previews with future requests

## Test Coverage Goals

- **Repository Layer**: 100% coverage
- **Service Validation**: 100% coverage of validation rules
- **Service Business Logic**: 90%+ coverage
- **Integration**: All major workflows covered

## Notes

- All tests use temporary databases that are cleaned up after each test
- Test data is isolated - each test starts with a fresh database
- Tests are designed to be independent and can run in any order
- Some tests use `force=True` to bypass validation thresholds for testing purposes
