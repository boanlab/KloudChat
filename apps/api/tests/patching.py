"""Patching a name everywhere a package's modules hold it."""

from __future__ import annotations

import sys
from types import ModuleType
from typing import Any

import pytest


def holders(package: ModuleType, name: str) -> list[ModuleType]:
    """`from x import name` gives every importing module its own reference: all that hold one."""
    inside = package.__name__ + "."
    held = [module for path, module in sorted(sys.modules.items())
            if path.startswith(inside) and name in vars(module)]
    if not held:
        raise AttributeError(f"no module of {package.__name__} has {name!r}")
    return held


def patch_package(monkeypatch: pytest.MonkeyPatch, package: ModuleType, name: str,
                  value: Any) -> None:
    for module in holders(package, name):
        monkeypatch.setattr(module, name, value)
