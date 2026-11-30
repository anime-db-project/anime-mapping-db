"""Compatibility entry point; implementation in pipeline.snapshots."""

import sys

from anime_mapping_db.pipeline import snapshots as _implementation

if __name__ == "__main__":
    _implementation.main()
else:
    sys.modules[__name__] = _implementation
