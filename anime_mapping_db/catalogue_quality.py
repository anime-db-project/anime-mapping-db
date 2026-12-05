"""Admission rules for mixed-media catalogues; unknown scope is not anime."""

from __future__ import annotations

# These categories were directly observed on AnimeZone's watchable cards.
# Additional formats require a source-specific verification before admission.
ANIMEZONE_CATEGORIES = frozenset({"tv", "movie", "ova"})
ANIMEZONE_PROOF_FIELD = "singleSerie.title"
SCOPE_GATED_IMPORTERS = frozenset({"titles_animezone"})


def animezone_admitted(row):
    if not isinstance(row, dict):
        return False
    scope = row.get("catalogue_scope")
    return (
        isinstance(scope, dict)
        and scope.get("version") == 1
        and scope.get("kind") == "WATCHABLE"
        and scope.get("typename") == "SerieWatchable"
        and isinstance(scope.get("category"), str)
        and scope["category"] in ANIMEZONE_CATEGORIES
        and isinstance(row.get("title_names"), list)
        and any(
            isinstance(name, dict)
            and name.get("field") == ANIMEZONE_PROOF_FIELD
            and name.get("kind") == "primary"
            and isinstance(name.get("name"), str)
            and bool(name["name"].strip())
            for name in row.get("title_names", [])
        )
    )


def admitted_rows(importer, rows):
    if importer == "titles_animezone":
        return (row for row in rows if animezone_admitted(row))
    return rows


def previous_scope_filter(importer, prior):
    """Permit carry-forward only with provenance from the validated projector.

    The native title and its data belong to the same dataset. Pre-audit rows
    used the generic 'title' field and cannot be grandfathered in.
    """
    if importer not in SCOPE_GATED_IMPORTERS:
        return "", ()
    if not prior.execute(
        "SELECT 1 FROM sqlite_master WHERE name='title_names' AND type IN ('table','view')"
    ).fetchone():
        return " AND 0", ()
    return (
        " AND provider='animezone' AND external_id IN "
        "(SELECT external_id FROM title_names WHERE provider='animezone' "
        "AND dataset=? AND kind='primary' AND "
        "(source_field=? OR source_field IN (?,?,?,?)))",
        (
            ANIMEZONE_PROOF_FIELD,
            *(
                ANIMEZONE_PROOF_FIELD + "|amdb-language:" + rule
                for rule in ("identity", "anchor", "script", "field")
            ),
        ),
    )
