"""JSON-safe lookup of identities and scoped related objects, without graph guessing."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

from anime_mapping_db.ambiguity import AmbiguityResolver
from anime_mapping_db.anchors import AnchorResolver, parse_anchor
from anime_mapping_db.identifier_types import canonical_alias
from anime_mapping_db.resolver import MappingResolver
from anime_mapping_db.scoped_links import ScopedLinkResolver


class ExtendedResolver:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def resolve(self, provider: str, external_id: str) -> dict:
        provider = provider.strip().casefold()
        external_id = str(external_id).strip()
        result = {
            "query": {"provider": provider, "id": external_id},
            "anchor": None,
            "anchor_members": {},
            "direct_mappings": {},
            "alias_candidates": [],
            "alias_status": "none",
            "objects": [],
            "scoped_anchor_candidates": [],
            "anchor_scoped_references": [],
            "typed_tmdb_candidates": [],
            "ambiguity_routes": [],
        }
        if not provider or not external_id or not self.path.is_file():
            return result
        with closing(
            sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)
        ) as conn:
            conn.row_factory = sqlite3.Row
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master")}

            def read(table, sql, params):
                if table not in tables:
                    return []
                return [dict(row) for row in conn.execute(sql, params)]

            seeds = {(provider, external_id)}
            anchors = AnchorResolver(self.path)
            if provider == "amdb":
                if {"entities", "entity_nodes", "anchor_redirects"} <= tables:
                    anchor = parse_anchor(external_id)
                    redirect = conn.execute(
                        "SELECT anchor_id FROM anchor_redirects WHERE old_anchor_id=?",
                        (anchor,),
                    ).fetchone()
                    if redirect:
                        anchor = redirect[0]
                    members = anchors.ids_for(anchor)
                    if members:
                        result["anchor"] = f"amdb:{anchor}"
                        result["anchor_members"] = {
                            p: list(ids) for p, ids in members.items()
                        }
                        seeds.update((p, i) for p, ids in members.items() for i in ids)
            else:
                result["alias_candidates"] = read(
                    "identifier_aliases",
                    "SELECT canonical_provider, canonical_id, status, dataset "
                    "FROM identifier_aliases WHERE namespace=? AND external_id=? "
                    "ORDER BY canonical_provider, canonical_id",
                    (provider, external_id),
                )
                canonical = canonical_alias(conn, provider, external_id)
                if canonical:
                    result["alias_status"] = "resolved"
                    seeds.add(canonical)
                elif result["alias_candidates"]:
                    result["alias_status"] = "ambiguous_or_shadowed"
                p, i = canonical or (provider, external_id)
                if {"entities", "entity_nodes", "nodes"} <= tables:
                    identity = anchors.anchor_for({p: i})
                    if identity:
                        result["anchor"] = f"amdb:{identity.anchor_id}"
                        members = anchors.ids_for(identity.anchor_id)
                        result["anchor_members"] = {
                            ns: list(ids) for ns, ids in members.items()
                        }
                        seeds.update(
                            (ns, val) for ns, ids in members.items() for val in ids
                        )
                if "nodes" in tables:
                    resolver = MappingResolver(self.path)
                    result["direct_mappings"] = resolver.resolve({p: i})

            def details(p, i):
                key = (p, i)
                return {
                    "provider": p,
                    "id": i,
                    "registry_status": read(
                        "identifier_status",
                        "SELECT anchor_id,status,has_names FROM identifier_status WHERE provider=? AND external_id=?",
                        key,
                    ),
                    "namespace": read(
                        "identifier_namespaces",
                        "SELECT source, identifier_type, cardinality "
                        "FROM identifier_namespaces WHERE namespace=?",
                        (p,),
                    ),
                    "names": read(
                        "title_names",
                        "SELECT language, kind, name, dataset, source_field "
                        "FROM title_names WHERE provider=? AND external_id=? "
                        "ORDER BY language, kind, name, dataset, source_field",
                        key,
                    ),
                    "aliases": read(
                        "identifier_aliases",
                        "SELECT namespace, external_id, status, dataset "
                        "FROM identifier_aliases WHERE canonical_provider=? "
                        "AND canonical_id=? ORDER BY namespace, external_id",
                        key,
                    ),
                    "labels": read(
                        "identifier_labels",
                        "SELECT label, dataset FROM identifier_labels "
                        "WHERE namespace=? AND external_id=? ORDER BY label, dataset",
                        key,
                    ),
                    "catalogues": read(
                        "title_catalogue_ids",
                        "SELECT dataset FROM title_catalogue_ids "
                        "WHERE provider=? AND external_id=? ORDER BY dataset",
                        key,
                    ),
                    "material_types": read(
                        "kodik_material_ids",
                        "SELECT material_type FROM kodik_material_ids WHERE material_id=?",
                        (i,),
                    )
                    if p in ("kodik", "kodik_material")
                    else [],
                    "translation_types": read(
                        "kodik_translation_types",
                        "SELECT type FROM kodik_translation_types "
                        "WHERE translation_id=? ORDER BY type",
                        (i,),
                    )
                    if p == "kodik_translation"
                    else [],
                }

            def references(p, i):
                refs = []
                for table, prefix, dataset in (
                    ("source_references", "source_", ""),
                    ("title_catalogue_references", "", ", dataset"),
                ):
                    left = prefix + "provider"
                    id_col = "source_id" if prefix else "external_id"
                    refs.extend(
                        read(
                            table,
                            f"SELECT target_provider AS provider, target_id AS id, "
                            f"relation_scope, 'outgoing' AS direction{dataset} "
                            f"FROM {table} WHERE {left}=? AND {id_col}=? "
                            f"ORDER BY 1, 2, 3",
                            (p, i),
                        )
                    )
                    refs.extend(
                        read(
                            table,
                            f"SELECT {left} AS provider, {id_col} AS id, "
                            f"relation_scope, 'incoming' AS direction{dataset} "
                            f"FROM {table} WHERE target_provider=? AND target_id=? "
                            f"ORDER BY 1, 2, 3",
                            (p, i),
                        )
                    )
                return refs

            # Only expand the selected identities, plus one material -> translation
            # hop. Never traverse from a translation to unrelated anime.
            objects = {}
            for p, i in sorted(seeds):
                obj = details(p, i)
                obj["references"] = references(p, i)
                if p == "kodik_translation" and provider != p:
                    obj["references"] = []
                obj["identity_member"] = i in result["anchor_members"].get(p, ())
                objects[p, i] = obj
            related = {
                (ref["provider"], ref["id"])
                for obj in objects.values()
                for ref in obj["references"]
            }
            for p, i in sorted(related - seeds):
                obj = details(p, i)
                obj["identity_member"] = False
                obj["references"] = (
                    [
                        ref
                        for ref in references(p, i)
                        if ref["provider"] == "kodik_translation"
                    ]
                    if p in ("kodik", "kodik_material")
                    else []
                )
                objects[p, i] = obj
            translations = {
                (ref["provider"], ref["id"])
                for obj in objects.values()
                for ref in obj["references"]
                if ref["provider"] == "kodik_translation"
            }
            for p, i in sorted(translations - objects.keys()):
                obj = details(p, i)
                obj.update(identity_member=False, references=[])
                objects[p, i] = obj
            result["objects"] = [objects[key] for key in sorted(objects)]
        ambiguity = AmbiguityResolver(self.path)
        with ambiguity.session():
            for p, i in sorted(seeds):
                result["ambiguity_routes"].extend(
                    {"source_provider": p, "source_id": i, **route}
                    for route in ambiguity.routes_for(p, i)
                )
        scoped = ScopedLinkResolver(self.path)
        with scoped.session():
            result["scoped_anchor_candidates"] = scoped.anchors_for(
                provider, external_id
            )
            if result["anchor"]:
                result["anchor_scoped_references"] = scoped.references_for(
                    result["anchor"]
                )
            if provider == "tmdb":
                result["typed_tmdb_candidates"] = scoped.typed_tmdb_candidates(
                    external_id
                )
        return result
