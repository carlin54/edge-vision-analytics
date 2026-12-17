import pytest


def pytest_addoption(parser):
    parser.addoption("--update-baselines", action="store_true", default=False,
                     help="Regenerate golden screenshots instead of comparing against them.")


@pytest.fixture(scope="session")
def update_baselines(request):
    return request.config.getoption("--update-baselines")
