"""an1me title catalogue."""

from __future__ import annotations


import re
from anime_mapping_db.collectors._public_http import PublicReader
from anime_mapping_db.title_names import project_names
from anime_mapping_db.title_urls import add_observed
from anime_mapping_db.collectors._catalogue_discovery import SLUG, row_for


def fetch_an1me(client, url):
    origin = "https://an1me.to"
    reader = PublicReader(client, "titles_an1me", origin)
    rows = {}
    total = pages = None
    for page in range(1, 1001):
        response = reader.get(
            url + f"?per_page=100&page={page}&_fields=id,slug,title,link",
            accept="application/json",
        )
        current_total = int(response.headers["X-WP-Total"])
        current_pages = int(response.headers["X-WP-TotalPages"])
        if total is None:
            total, pages = current_total, current_pages
        if (total, pages) != (current_total, current_pages) or not 1 <= pages <= 1000:
            raise ValueError("Changing or invalid WordPress pagination")
        data = response.json()
        if not isinstance(data, list) or len(data) != min(
            100, total - (page - 1) * 100
        ):
            raise ValueError("Incomplete WordPress page")
        for item in data:
            native = str(item["id"])
            slug = item["slug"]
            if (
                not re.fullmatch(r"[1-9]\d*", native)
                or not re.fullmatch(SLUG, slug)
                or native in rows
            ):
                raise ValueError("Invalid or duplicate An1me identity")
            title = __import__("html").unescape(item["title"]["rendered"])
            row = row_for(
                "an1me",
                native,
                item["link"],
                project_names({"title": title}, (("title", "und", "primary"),)),
                "api.link",
            )
            row["slug"] = slug
            add_observed(
                row, "an1me", native, item["link"], "api.link", checked_page=True
            )
            add_observed(row, "an1me_slug", slug, item["link"], "api.link")
            rows[native] = row
        if page == pages:
            if len(rows) != total:
                raise ValueError("Incomplete An1me snapshot")
            return list(rows.values())
    raise ValueError("An1me page limit")


def fetch_titles(client, url, previous=None, target=None):
    return fetch_an1me(client, url)


from anime_mapping_db.title_urls import parse_card_id
from anime_mapping_db.native_ids import positive_id


def write_aliases(conn, rows, dataset):
    provider = "an1me"
    for row in rows:
        slug = row.get("slug")
        if (
            positive_id(row["id"]) == row["id"]
            and isinstance(slug, str)
            and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,240}", slug)
            and any(
                claim.get("provider") == "an1me_slug"
                and parse_card_id(claim.get("url")) == ("an1me_slug", slug)
                for claim in row.get("title_urls", [])
            )
        ):
            conn.execute(
                "INSERT OR IGNORE INTO identifier_aliases VALUES('an1me_slug',?,'an1me',?,'current',?)",
                (slug, row["id"], dataset),
            )


def checked_title_url(row, provider, value, url, field):
    return (
        provider == "an1me"
        and value == row.get("id")
        and field == "api.link"
        and isinstance(row.get("slug"), str)
        and parse_card_id(url) == ("an1me_slug", row["slug"])
    )
