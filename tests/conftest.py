"""Pytest config. WHY: sqlite for unit tests; CI never touches the real sandbox."""


def pytest_configure(config):
    config.addinivalue_line("markers", "live: marks tests needing the real TMS sandbox (never in CI)")
