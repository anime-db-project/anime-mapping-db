"""Build and consume the anime-db-project cross-database mapping dataset."""

from anime_mapping_db.ambiguity import AmbiguityResolver
from anime_mapping_db.anchors import (
    ANCHOR_NAMESPACE,
    ANCHOR_SCHEMA_VERSION,
    AnchorBuildStats,
    AnchorIdentity,
    AnchorResolver,
    format_anchor,
    materialize_anchor_index,
    parse_anchor,
)
from anime_mapping_db.database import (
    SCHEMA_VERSION,
    MappingBuildStats,
    MappingDatabaseBuilder,
    MappingRecord,
)
from anime_mapping_db.identifier_types import IdentifierResolver, TypedReference
from anime_mapping_db.extended_resolver import ExtendedResolver
from anime_mapping_db.resolver import MappingResolver
from anime_mapping_db.title_names import TitleNameResolver
from anime_mapping_db.title_urls import URLResolver
from anime_mapping_db.scoped_links import ScopedLinkResolver
from anime_mapping_db.work_catalogue import WorkResolver
from anime_mapping_db.storage.paired_evidence import open_evidence
from anime_mapping_db.storage.modules import open_module

__all__ = [
    "AmbiguityResolver",
    "ANCHOR_NAMESPACE",
    "ANCHOR_SCHEMA_VERSION",
    "SCHEMA_VERSION",
    "AnchorBuildStats",
    "AnchorIdentity",
    "AnchorResolver",
    "MappingBuildStats",
    "MappingDatabaseBuilder",
    "MappingRecord",
    "MappingResolver",
    "ExtendedResolver",
    "IdentifierResolver",
    "TypedReference",
    "TitleNameResolver",
    "URLResolver",
    "ScopedLinkResolver",
    "WorkResolver",
    "open_evidence",
    "open_module",
    "format_anchor",
    "materialize_anchor_index",
    "parse_anchor",
]
