"""Schema type compatible with supported Home Assistant releases."""

from __future__ import annotations

import importlib.util
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # noqa: SIM114
    from probatio import Schema as ConfigSchema
elif importlib.util.find_spec("probatio"):
    from probatio import Schema as ConfigSchema
else:
    from voluptuous import Schema as ConfigSchema  # noqa: F401
