"""Opt-in, thread-local reuse of read-only SQLite connections."""

from __future__ import annotations

import sqlite3
from contextlib import closing, contextmanager
from threading import local
from typing import Iterator, Self


class ReadSessionMixin:
    def __init__(self) -> None:
        self._read_local = local()

    def _connect(self) -> sqlite3.Connection:
        raise NotImplementedError

    @contextmanager
    def _read_connection(self) -> Iterator[sqlite3.Connection]:
        active = getattr(self._read_local, "connection", None)
        if active is not None:
            yield active
        else:
            with closing(self._connect()) as conn:
                yield conn

    @contextmanager
    def session(self) -> Iterator[Self]:
        """Reuse a connection within a synchronous batch in the calling thread.

        Nested sessions reuse the outer connection. The outer context always
        closes it; other threads and ordinary calls keep independent connections.
        Reopen after replacing the database file.
        """
        active = getattr(self._read_local, "connection", None)
        if active is not None:
            yield self
            return
        with self._read_connection() as conn:
            self._read_local.connection = conn
            try:
                yield self
            finally:
                del self._read_local.connection
