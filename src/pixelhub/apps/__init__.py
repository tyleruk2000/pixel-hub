"""Built-in apps, listed explicitly so discovery is predictable."""

from typing import Any

from pixelhub.apps.clock import ClockApp
from pixelhub.apps.testpattern import TestPatternApp
from pixelhub.sdk import AppPlugin

BUILTIN_APPS: tuple[type[AppPlugin[Any]], ...] = (ClockApp, TestPatternApp)
