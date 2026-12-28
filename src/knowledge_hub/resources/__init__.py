"""Canonical packaged runtime resources."""

from __future__ import annotations

from importlib.resources import files
from importlib.resources.abc import Traversable


class ResourceError(RuntimeError):
    """Raised when a required packaged runtime resource is missing."""


def resource_root() -> Traversable:
    root = files("knowledge_hub").joinpath("resources")
    if not root.is_dir():
        raise ResourceError("Packaged runtime resources are missing")
    return root


def migrations_dir() -> Traversable:
    directory = resource_root().joinpath("migrations")
    if not directory.is_dir():
        raise ResourceError("Packaged SQL migrations are missing")
    return directory


def config_dir() -> Traversable:
    directory = resource_root().joinpath("config")
    if not directory.is_dir():
        raise ResourceError("Packaged configuration templates are missing")
    return directory


def config_file(name: str) -> Traversable:
    path = config_dir().joinpath(name)
    if not path.is_file():
        raise ResourceError(f"Packaged configuration template is missing: {name}")
    return path


def read_text(resource: Traversable) -> str:
    return resource.read_text(encoding="utf-8")
