"""Conservative sequence evidence for existing title-name candidates."""

from anime_mapping_db.identifier_types import NAMESPACE_TYPES


def _neighbors(resolver, provider, external_id):
    """Canonicalize inverse claims, require an unconflicted mapped neighbor."""
    if NAMESPACE_TYPES.get(provider, (None, None, None))[1:] != ("title", "one"):
        return {}
    rows = resolver._query(
        """
        WITH observed AS (
            SELECT relation AS direction,target_provider AS provider,target_id AS external_id,
                dataset,source_field
            FROM work_relation_claims
            WHERE provider=? AND external_id=? AND relation IN ('prequel','sequel')
            UNION ALL
            SELECT CASE relation WHEN 'prequel' THEN 'sequel' ELSE 'prequel' END,
                provider,external_id,dataset,source_field
            FROM work_relation_claims
            WHERE target_provider=? AND target_id=? AND relation IN ('prequel','sequel')
        )
        SELECT DISTINCT o.direction,o.provider,o.external_id,o.dataset,o.source_field,e.anchor_id
        FROM observed o JOIN nodes n USING(provider,external_id)
        JOIN entity_nodes en ON en.node_id=n.id JOIN entities e USING(entity_id)
        WHERE o.provider=?
          AND EXISTS (SELECT 1 FROM entity_nodes peer WHERE peer.entity_id=en.entity_id AND peer.node_id<>n.id)
          AND NOT EXISTS (
              SELECT 1 FROM entity_nodes peer JOIN conflicts c ON c.source_node=peer.node_id
              WHERE peer.entity_id=en.entity_id
          )
        ORDER BY o.direction,e.anchor_id,o.provider,o.external_id,o.dataset,o.source_field
        """,
        (provider, str(external_id), provider, str(external_id), provider),
    )
    result = {}
    for row in rows:
        result.setdefault((row["direction"], row["anchor_id"]), []).append(row)
    # Conflicting orientation is not a useful witness.
    contradictory = {
        anchor
        for direction, anchor in result
        if ("prequel", anchor) in result and ("sequel", anchor) in result
    }
    return {
        key: values for key, values in result.items() if key[1] not in contradictory
    }


def sequence_candidates(resolver, provider, external_id, *, limit=20):
    """Rank name/format candidates by shared directed AMDB neighbors.

    This is deliberately read-only and bounded to the first 100 exact
    multi-name candidates. It does not interpret season numbers, shared
    franchise membership, or a single name as identity evidence.
    """
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Limit must be 1..100")
    with resolver.session():
        own = _neighbors(resolver, provider, external_id)
        if not own:
            return []
        own_anchor = resolver._query(
            """SELECT e.anchor_id FROM nodes n JOIN entity_nodes en ON en.node_id=n.id
               JOIN entities e USING(entity_id) WHERE n.provider=? AND n.external_id=?""",
            (provider, str(external_id)),
        )
        own_anchor = own_anchor[0]["anchor_id"] if own_anchor else None
        found = []
        for candidate in resolver.candidates(provider, external_id, limit=100):
            target = _neighbors(
                resolver, candidate["provider"], candidate["external_id"]
            )
            if not target:
                continue
            if any(
                (("sequel" if direction == "prequel" else "prequel"), anchor) in target
                for direction, anchor in own
            ):
                continue
            common = sorted(
                key
                for key in own.keys() & target.keys()
                if key[1] not in {own_anchor, candidate["anchor_id"]}
            )
            if not common:
                continue
            found.append(
                {
                    **candidate,
                    "reason": "exact_shared_names_and_sequence",
                    "shared_sequence_neighbors": len(common),
                    "sequence_evidence": [
                        {
                            "direction": direction,
                            "anchor_id": anchor,
                            "source_claims": own[(direction, anchor)],
                            "candidate_claims": target[(direction, anchor)],
                        }
                        for direction, anchor in common
                    ],
                }
            )
        found.sort(
            key=lambda c: (
                -c["shared_sequence_neighbors"],
                -c["shared_names"],
                c["provider"],
                c["external_id"],
            )
        )
        return found[:limit]
