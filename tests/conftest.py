import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from support import DESKTOP  # noqa: E402


@pytest.fixture(scope="session")
def browser_context_args(browser_context_args):
    return {**browser_context_args, "viewport": DESKTOP, "device_scale_factor": 1,
            "timezone_id": "UTC", "locale": "en-US", "reduced_motion": "reduce"}
