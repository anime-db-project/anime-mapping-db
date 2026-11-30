"""Compatibility entry point; implementation in pipeline.updater."""

import sys

from anime_mapping_db.pipeline import updater as _implementation

sys.modules[__name__] = _implementation
