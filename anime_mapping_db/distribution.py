"""Compatibility entry point; implementation in storage.distribution."""

import sys

from anime_mapping_db.storage import distribution as _implementation

sys.modules[__name__] = _implementation
