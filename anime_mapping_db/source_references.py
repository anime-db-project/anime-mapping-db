"""Compatibility exports for source-specific reference projections."""

from anime_mapping_db.collectors.animeon import (
    write_animeon_references as write_animeon_references,
)
from anime_mapping_db.collectors.aniliberty import (
    write_aniliberty_aliases as write_aniliberty_aliases,
)
from anime_mapping_db.collectors.kodik import create_kodik_tables as create_kodik_tables
from anime_mapping_db.collectors.kodik import (
    write_kodik_references as write_kodik_references,
)
from anime_mapping_db.collectors.kodik import (
    write_kodik_dictionary as write_kodik_dictionary,
)
