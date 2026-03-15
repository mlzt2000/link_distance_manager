# Quick Start Guide for Testing

## Installation

If pytest is not installed:
```bash
source .venv/bin/activate
pip install pytest pytest-cov
```

## Running Tests

### Run All Tests
```bash
pytest
```

### Run with Output
```bash
pytest -v
```

### Run with Coverage
```bash
pytest --cov=. --cov-report=html
# Then open htmlcov/index.html in browser
```

### Run Specific Test File
```bash
pytest tests/test_repository.py
pytest tests/test_service_validation.py
pytest tests/test_service_business_logic.py
pytest tests/test_integration.py
```

### Run Specific Test Class
```bash
pytest tests/test_service_validation.py::TestRelocationValidation
```

### Run Specific Test
```bash
pytest tests/test_service_validation.py::TestRelocationValidation::test_valid_relocation
```

### Run Tests Matching Pattern
```bash
pytest -k "relocation"
pytest -k "validation"
```

## Test Organization

- **test_repository.py**: Database operations (30+ tests)
- **test_service_validation.py**: Validation rules (25+ tests)
- **test_service_business_logic.py**: Business logic (20+ tests)
- **test_integration.py**: End-to-end workflows (15+ tests)

## Common Issues

### Import Errors
Make sure you're in the project root and virtual environment is activated:
```bash
cd /home/mlzt2000/Documents/personal/LTA/link_distance_manager
source .venv/bin/activate
```

### Database Errors
Tests use temporary databases that are automatically cleaned up. If you see database errors, check that:
1. SQLite is available
2. You have write permissions in the test directory

### Missing Dependencies
Install all required packages:
```bash
pip install pytest pytest-cov pandas pydantic
```

## Test Output

Tests will show:
- ✅ Passing tests (green dots)
- ❌ Failing tests (red F)
- ⚠️  Warnings (yellow W)
- Summary with pass/fail counts

## Next Steps

1. Run all tests: `pytest`
2. Check coverage: `pytest --cov=. --cov-report=html`
3. Review failing tests and fix issues
4. Add new tests for any missing scenarios
