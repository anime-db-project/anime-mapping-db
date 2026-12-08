import gzip
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import httpx

from anime_mapping_db.config import MappingSourceSpec
from anime_mapping_db.pipeline.collection import (
    assemble,
    collect_one,
    matrix,
    source_key,
)
from anime_mapping_db.pipeline.http_validators import URL, validated


class HTTPValidatorTests(unittest.TestCase):
    def test_conditional_dump_roundtrip_and_parser_invalidation(self):
        for kind, token, header in (
            ("etag", '"revision-1"', "If-None-Match"),
            ("last_modified", "Mon, 07 Dec 2026 10:00:00 GMT", "If-Modified-Since"),
        ):
            with self.subTest(kind=kind), TemporaryDirectory() as tmp:
                root = Path(tmp)
                previous = root / "snapshots"
                parts = root / "parts"
                spec = MappingSourceSpec(
                    "AniDB test",
                    URL,
                    "titles_anidb",
                    False,
                    "fixture",
                    supplemental=True,
                )
                part = parts / f"mapping-source-{source_key(spec)}"
                calls = []
                etag_header = "ETag" if kind == "etag" else "Last-Modified"
                payload = gzip.compress(
                    b'<animetitles><anime aid="1"><title type="main" xml:lang="en">Example</title></anime></animetitles>'
                )

                def handler(req):
                    calls.append(req.headers.get(header))
                    self.assertEqual(str(req.url), URL)
                    if req.headers.get(header) == token:
                        return httpx.Response(304, headers={etag_header: token})
                    return httpx.Response(
                        200, content=payload, headers={etag_header: token}
                    )

                client_class = httpx.Client
                with (
                    patch.dict(
                        os.environ, {"MAPPINGS_ANIDB_TITLES_PERMISSION_CONFIRMED": "1"}
                    ),
                    patch(
                        "anime_mapping_db.collectors.title_catalogues.httpx.Client",
                        side_effect=lambda **kw: client_class(
                            transport=httpx.MockTransport(handler), **kw
                        ),
                    ),
                ):
                    collect_one(part, spec, check_upstream=True)
                    first = assemble(previous, parts, (spec,))
                    self.assertEqual(
                        first["sources"][0]["http_validator"],
                        {"kind": kind, "value": token},
                    )
                    state = json.loads(
                        matrix((spec,), previous)["include"][0]["upstream_state"]
                    )
                    self.assertEqual(
                        state["parser_revision"], first["sources"][0]["parser_revision"]
                    )
                    # Distributed jobs start with an empty per-source output.
                    import shutil

                    shutil.rmtree(part)
                    collect_one(part, spec, check_upstream=True, upstream_state=state)
                    self.assertEqual(
                        json.loads((part / "collection-report.json").read_text())[
                            "sources"
                        ][0]["status"],
                        "unchanged_http",
                    )
                    second = assemble(previous, parts, (spec,))
                    self.assertEqual(
                        first["source_fingerprint"], second["source_fingerprint"]
                    )
                    self.assertEqual(calls, [None, token])
                    # An invalid previous payload hash must not permit reuse.
                    report_path = part / "collection-report.json"
                    report = json.loads(report_path.read_text())
                    report["sources"][0]["previous_sha256"] = "0" * 64
                    report_path.write_text(json.dumps(report))
                    with self.assertRaisesRegex(ValueError, "Unverified HTTP reuse"):
                        assemble(previous, parts, (spec,))
                    shutil.rmtree(part)
                    with patch(
                        "anime_mapping_db.pipeline.snapshots.parser_revision",
                        return_value=9,
                    ):
                        collect_one(
                            part, spec, check_upstream=True, upstream_state=state
                        )
                    third = assemble(previous, parts, (spec,))
                    self.assertEqual(calls, [None, token, None])
                    self.assertEqual(third["sources"][0]["parser_revision"], 9)
                    self.assertEqual(
                        json.loads(
                            matrix((spec,), previous)["include"][0]["upstream_state"]
                        )["parser_revision"],
                        9,
                    )
                    self.assertEqual(
                        matrix((spec,), previous, force=True)["include"][0][
                            "upstream_state"
                        ],
                        "",
                    )

    def test_invalid_headers_not_reused(self):
        for value in (
            None,
            {},
            {"kind": "etag", "value": 'W/"weak"'},
            {"kind": "etag", "value": "bad\r\nheader"},
            {"kind": "last_modified", "value": "invalid"},
            {"kind": "last_modified", "value": "Mon, 07 Dec 2026 10:00:00"},
        ):
            self.assertIsNone(validated(value))
