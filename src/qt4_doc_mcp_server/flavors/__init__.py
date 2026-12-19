"""Documentation generators' rules, one module per generator.

Each page is matched on its own: a documentation set may bundle pages of
another generator (an SDK may ship Qt's pages beside its own).
"""
from __future__ import annotations

from bs4 import BeautifulSoup

from .base import (
    KIND_COMPAT,
    KIND_FILE,
    KIND_MEMBER_INDEX,
    KIND_MEMBERS,
    KIND_OBSOLETE,
    KIND_PAGE,
    KIND_SOURCE,
    Flavor,
)
from .doxygen import DoxygenFlavor
from .qt import QtFlavor

DOXYGEN = DoxygenFlavor()
QT = QtFlavor()

# In detection order; Qt, the last, claims every page.
FLAVORS: tuple[Flavor, ...] = (DOXYGEN, QT)


def detect(soup: BeautifulSoup) -> Flavor:
    """Return the flavor of a parsed page."""
    return next(flavor for flavor in FLAVORS if flavor.matches(soup))


__all__ = [
    "DOXYGEN",
    "FLAVORS",
    "KIND_COMPAT",
    "KIND_FILE",
    "KIND_MEMBER_INDEX",
    "KIND_MEMBERS",
    "KIND_OBSOLETE",
    "KIND_PAGE",
    "KIND_SOURCE",
    "QT",
    "Flavor",
    "detect",
]
