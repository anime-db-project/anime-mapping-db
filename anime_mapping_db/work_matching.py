"""Re-evaluate independent catalogue reference claims after all source imports."""

from __future__ import annotations

from collections import defaultdict
import logging
import re

from anime_mapping_db.anchors import _union_find_components
from anime_mapping_db.database import MappingRecord
from anime_mapping_db.identifier_types import NAMESPACE_TYPES
from anime_mapping_db.native_ids import positive_id

ANCHORS = frozenset({"mal", "shikimori", "anilist", "anidb", "kitsu"})


class _GraphSnapshot:
    """Lazy shared graph state for the two catalogue inference passes."""

    def __init__(self, conn):
        self.conn = conn
        self._data = None

    def get(self):
        if self._data is None:
            lookup = {
                (p, v): n
                for n, p, v in self.conn.execute(
                    "SELECT id,provider,external_id FROM nodes"
                )
            }
            by_node = {n: (p, v) for (p, v), n in lookup.items()}
            components = _union_find_components(self.conn)
            group_of = {n: i for i, group in enumerate(components) for n in group}
            namespaces = [{by_node[n][0] for n in group} for group in components]
            conflicts = set(
                self.conn.execute("SELECT source_node,target_provider FROM conflicts")
            )
            self._data = lookup, by_node, components, group_of, namespaces, conflicts
        return self._data


def catalogue_promotions(conn, datasets, *, graph=None):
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
    lookup, by_node, components, group_of, group_namespaces, conflicts = (
        graph or _GraphSnapshot(conn)
    ).get()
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
    graph = _GraphSnapshot(builder.conn)
    promotions = catalogue_promotions(builder.conn, datasets, graph=graph)
    for dataset, records in name_promotions(
        builder.conn, datasets, graph=graph
    ).items():
        promotions.setdefault(dataset, []).extend(records)
    del graph
    if not promotions:
        return None
    for dataset, records in promotions.items():
        n = builder.append_dataset_records(dataset, records)
        logging.info(
            "Independent catalogue promotion %s: %d validated claims", dataset, n
        )
    return builder.finalize(built_at=built_at)


# Start with sources with an audited title-level scope and full metadata.
# More providers can opt into this same matcher after source-specific validation.
NAME_MATCH_PROVIDERS = frozenset({"anixart", "anizone"})
NAME_MATCH_GROUP = "exact-title-names-and-facts"


def _valid_name_identity(provider, value):
    if NAMESPACE_TYPES.get(provider, (None, None, None))[1:] != ("title", "one"):
        return False
    if provider == "anixart":
        return positive_id(value) == value
    if provider == "anizone":
        return (
            isinstance(value, str)
            and re.fullmatch(r"[A-Za-z0-9]{8}", value) is not None
        )
    return False


def name_promotions(conn, datasets, *, graph=None):
    """Attach independent IDs to a unique existing graph component.

    Names are exact normalized keys, not fuzzy matches. Require two different
    names, an exact year/format/episode tuple and two existing anchor namespaces.
    A competing compatible title, conflicting metadata or override vetoes the
    promotion. Never connect two already existing graph components.
    """
    if not conn.execute(
        "SELECT 1 FROM sqlite_temp_master WHERE name='work_match_facts' AND type='table'"
    ).fetchone():
        return {}
    sources = [
        (p, v, d)
        for p, v, d in conn.execute(
            "SELECT c.provider,c.external_id,c.dataset FROM title_catalogue_ids c "
            "WHERE EXISTS (SELECT 1 FROM temp.work_match_facts f WHERE f.provider=c.provider "
            "AND f.external_id=c.external_id AND f.dataset=c.dataset "
            "AND f.year<>'' AND f.format<>'' AND f.episodes<>'') AND c.provider IN ("
            + ",".join("?" for _ in NAME_MATCH_PROVIDERS)
            + ")",
            tuple(sorted(NAME_MATCH_PROVIDERS)),
        )
        if datasets.get(d) == "titles_" + p and _valid_name_identity(p, v)
    ]
    if not sources:
        return {}
    lookup, by_node, components, group_of, namespaces, conflicts = (
        graph or _GraphSnapshot(conn)
    ).get()
    overridden = set()
    for p, v, q, w in conn.execute(
        "SELECT source_provider,source_id,target_provider,target_id FROM mapping_overrides"
    ):
        overridden.update(((p, v), (q, w)))
    proposals = defaultdict(list)
    fact_cache = {}

    def facts(provider, value, dataset=None):
        key = (provider, value, dataset)
        if key in fact_cache:
            return fact_cache[key]
        sql = "SELECT DISTINCT year,format,episodes FROM temp.work_match_facts WHERE provider=? AND external_id=?"
        args = (provider, value)
        if dataset is not None:
            sql += " AND dataset=?"
            args += (dataset,)
        rows = set(conn.execute(sql, args))
        fact_cache[key] = rows
        return rows

    def compatible(rows, wanted):
        return not any(
            actual and actual != expected
            for row in rows
            for actual, expected in zip(row, wanted)
        )

    for p, v, dataset in sorted(sources):
        key = (p, v)
        if key in lookup or key in overridden:
            continue
        own_facts = facts(p, v, dataset)
        if len(own_facts) != 1:
            continue
        wanted = next(iter(own_facts))
        if not all(wanted) or not compatible(facts(p, v), wanted):
            continue
        names = {
            r[0]
            for r in conn.execute(
                "SELECT DISTINCT normalized_name FROM title_names WHERE provider=? AND external_id=? AND dataset=? AND length(normalized_name)>=4",
                (p, v, dataset),
            )
        }
        if len(names) < 2:
            continue
        # A source-side explicit reference is handled by the ID matcher,
        # not overridden by a text heuristic.
        if conn.execute(
            "SELECT 1 FROM title_catalogue_references WHERE provider=? AND external_id=? LIMIT 1",
            key,
        ).fetchone():
            continue
        hits = defaultdict(set)
        for target, target_id, name in conn.execute(
            """
            SELECT DISTINCT t.provider,t.external_id,t.normalized_name
            FROM title_names o JOIN title_names t USING(normalized_name)
            WHERE o.provider=? AND o.external_id=? AND o.dataset=?
            AND length(o.normalized_name)>=4
            AND t.provider IN ('mal','shikimori','anilist','anidb','kitsu')
            """,
            (p, v, dataset),
        ):
            hits[(target, target_id)].add(name)
        groups = defaultdict(list)
        unresolved = False
        for anchor, shared in hits.items():
            fs = facts(*anchor)
            if not compatible(fs, wanted):
                continue
            if anchor not in lookup:
                if len(shared) >= 2 or wanted in fs:
                    unresolved = True
                continue
            groups[group_of[lookup[anchor]]].append((anchor, shared, fs))
        if unresolved:
            continue
        # A group with a single name and matching full facts is already a
        # meaningful competing candidate. Two names without facts also veto.
        plausible = []
        for g, candidates in groups.items():
            shared = set().union(*(c[1] for c in candidates))
            full = [a for a, _, fs in candidates if wanted in fs]
            if len(shared) >= 2 or full:
                plausible.append((g, shared, full))
        if len(plausible) != 1:
            continue
        g, shared, full = plausible[0]
        if (
            len(shared) < 2
            or not full
            or len(namespaces[g] & ANCHORS) < 2
            or p in namespaces[g]
        ):
            continue
        if any(
            (n, target) in conflicts
            for n in components[g]
            for target in namespaces[g] | {p}
            if target != by_node[n][0]
        ):
            continue
        if any(
            conn.execute(
                "SELECT 1 FROM title_catalogue_references WHERE provider=? AND target_provider=? AND target_id=? AND relation_scope='title_reference' LIMIT 1",
                (p, *by_node[n]),
            ).fetchone()
            for n in components[g]
        ):
            continue
        if any(
            not compatible(facts(*by_node[n]), wanted)
            for n in components[g]
            if by_node[n][0] in ANCHORS
        ):
            continue
        # Check *all* same-provider native cards, even when their facts
        # are incomplete or they were not eligible for a proposal.
        competition = defaultdict(set)
        for anchor_key, _, _ in groups[g]:
            for other, shared_name in conn.execute(
                """SELECT DISTINCT candidate.external_id,candidate.normalized_name
                   FROM title_names base
                   JOIN title_names candidate USING(normalized_name)
                   WHERE base.provider=? AND base.external_id=?
                     AND candidate.provider=? AND candidate.external_id<>?
                     AND length(base.normalized_name)>=4""",
                (*anchor_key, p, v),
            ):
                if _valid_name_identity(p, other):
                    competition[other].add(shared_name)
        if any(
            compatible(other_facts := facts(p, other), wanted)
            and (len(shared_keys) >= 2 or wanted in other_facts)
            for other, shared_keys in competition.items()
        ):
            continue
        anchor = sorted(full)[0]
        proposals[(g, p)].append((key, dataset, anchor))
    output = defaultdict(list)
    for choices in proposals.values():
        # Two different releases from one source must not silently collapse.
        if len({c[0] for c in choices}) != 1:
            continue
        for (p, v), dataset, (q, w) in choices:
            output[dataset].append(
                MappingRecord(
                    record_key=f"name-catalogue:{p}:{v}:{q}:{w}",
                    ids={p: (v,), q: (w,)},
                    evidence_group=NAME_MATCH_GROUP,
                    weight=80,
                )
            )
    return dict(output)
