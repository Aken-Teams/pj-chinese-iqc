import pytest


@pytest.fixture(autouse=True)
def _fresh_health_cache():
    """Template health is remembered per template id, and every test database
    numbers its templates from 1 - so one test's answer must not reach the next."""
    from app.services import format_health
    format_health._CACHE.clear()
    yield
    format_health._CACHE.clear()
