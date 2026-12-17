"""Settings for unit tests: no Postgres, Redis or RabbitMQ required."""
import os

os.environ.setdefault("DJANGO_DB", "sqlite")
os.environ.setdefault("SQLITE_PATH", ":memory:")
os.environ.setdefault("CHANNEL_LAYER", "memory")
os.environ.setdefault("LOG_LEVEL", "WARNING")

from .settings import *  # noqa: E402,F401,F403
