"""Zhixu self-hosted and loopback server assembly."""

from .app import create_app
from .settings import ServerSettings

__all__ = ["ServerSettings", "create_app"]
