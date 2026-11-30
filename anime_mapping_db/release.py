"""Compatibility entry point; implementation in pipeline.release."""

import sys

from anime_mapping_db.pipeline import release as _implementation

sys.modules[__name__] = _implementation
