"""Settings for the test suite: same as production code paths, test-only backends."""

import os

os.environ.setdefault("DJANGO_ENV", "test")

from .settings import *  # noqa: E402, F403
