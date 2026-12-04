"""Re-evaluate independent catalogue reference claims after all source imports."""

from __future__ import annotations

from collections import defaultdict
import logging

from anime_mapping_db.anchors import _union_find_components
from anime_mapping_db.database import MappingRecord
from anime_mapping_db.identifier_types import NAMESPACE_TYPES
from anime_mapping_db.native_ids import positive_id

ANCHORS = frozenset({"mal", "shikimori", "anilist", "anidb", "kitsu"})


def catalogue_promotions(conn, datasets):
    """Only attach a new one-to-one title ID using two explicit, consistent
    reference claims in one real dataset. All competing title claims veto it.

    Neither names, shared franchise membership, nor scoped season/material
    references are equivalence evidence. Existing AMDB components are not
    joined by this pass; all generated claims still use the graph validator.
    """
    refs = defaultdict(lambda: defaultdict(set))
    for provider, value, target, target_id, dataset in conn.execute(
        """SELECT provider,external_id,target_provider,target_id,dataset
        FROM title_catalogue_references WHERE relation_scope='title_reference'"""
    ):
        if (
            provider == target
            or target not in ANCHORS
            or not positive_id(target_id)
            or NAMESPACE_TYPES.get(provider, (None, None, None))[1:] != ("title", "one")
        ):
            continue
        refs[(provider, value)][dataset].add((target, target_id))
    if not refs:
        return {}
    lookup = {
        (p, v): n
        for n, p, v in conn.execute("SELECT id,provider,external_id FROM nodes")
    }
    by_node = {n: (p, v) for (p, v), n in lookup.items()}
    components = _union_find_components(conn)
    group_of = {n: i for i, group in enumerate(components) for n in group}
    group_namespaces = [{by_node[n][0] for n in group} for group in components]
    conflicts = set(conn.execute("SELECT source_node,target_provider FROM conflicts"))
    rejected = set()
    for p, v, q, w in conn.execute(
        """SELECT source_provider,source_id,target_provider,target_id
        FROM mapping_overrides WHERE action='reject'"""
    ):
        rejected.add(((p, v), (q, w)))
        rejected.add(((q, w), (p, v)))
    # Include existing and incomplete native candidates when checking competition.
    competing = defaultdict(set)
    for key, claims in refs.items():
        for anchor in set().union(*claims.values()):
            if anchor in lookup:
                competing[(group_of[lookup[anchor]], key[0])].add(key[1])
    output = defaultdict(list)
    for key, claims in sorted(refs.items()):
        provider, value = key
        if key in lookup:
            continue
        anchors = set().union(*claims.values())
        if len({p for p, v in anchors}) != len(anchors) or len(anchors) < 2:
            continue
        # Reject unknown or contradictory anchors; never guess their mapping.
        if any(a not in lookup for a in anchors):
            continue
        groups = {group_of[lookup[a]] for a in anchors}
        if len(groups) != 1:
            continue
        group = next(iter(groups))
        if provider in group_namespaces[group] or competing[group, provider] != {value}:
            continue
        if any(
            (n, provider) in conflicts or (key, by_node[n]) in rejected
            for n in components[group]
        ):
            continue
        if any(
            (lookup[a], b[0]) in conflicts or (a, b) in rejected
            for a in anchors
            for b in anchors
            if a != b
        ):
            continue
        # Require two explicit anchors together in a dataset actually imported
        # in this generation. Copied-only metadata cannot fabricate evidence.
        for dataset, pairs in sorted(claims.items()):
            if dataset not in datasets or len({p for p, v in pairs}) < 2:
                continue
            for p, v in sorted(pairs):
                output[dataset].append(
                    MappingRecord(
                        record_key=f"independent-catalogue:{provider}:{value}:{p}:{v}",
                        ids={provider: (value,), p: (v,)},
                        evidence_group=f"independent-catalogue:{datasets[dataset]}",
                        weight=80,
                    )
                )
    return dict(output)


def promote_independent_catalogues(builder, *, built_at):
    datasets = dict(builder.evidence_conn.execute("SELECT name,importer FROM datasets"))
    promotions = catalogue_promotions(builder.conn, datasets)
    if not promotions:
        return None
    for dataset, records in promotions.items():
        n = builder.append_dataset_records(dataset, records)
        logging.info(
            "Independent catalogue promotion %s: %d explicit claims", dataset, n
        )
    return builder.finalize(built_at=built_at)
