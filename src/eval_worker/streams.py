"""Minimal Redis Streams transport with pending-message reclaim."""

from __future__ import annotations

import json
from typing import Any

from redis import ResponseError
from redis import Redis


class StreamConsumer:
    def __init__(self, client: Redis, stream: str, group: str, consumer: str,
                 dead_letter_stream: str, block_ms: int = 1000,
                 reclaim_idle_ms: int = 60000) -> None:
        self._client = client
        self.stream = stream
        self.group = group
        self.consumer = consumer
        self.dead_letter_stream = dead_letter_stream
        self.block_ms = block_ms
        self.reclaim_idle_ms = reclaim_idle_ms

    def ensure_group(self) -> None:
        try:
            self._client.xgroup_create(self.stream, self.group, id="0", mkstream=True)
        except ResponseError as exc:
            if "BUSYGROUP" not in str(exc):
                raise

    def read(self, count: int = 1) -> list[tuple[str, dict[str, Any]]]:
        response = self._client.xreadgroup(self.group, self.consumer,
                                           {self.stream: ">"}, count=count,
                                           block=self.block_ms)
        return self._flatten(response)

    def autoclaim(self) -> list[tuple[str, dict[str, Any]]]:
        response = self._client.xautoclaim(self.stream, self.group, self.consumer,
                                           min_idle_time=self.reclaim_idle_ms,
                                           start_id="0-0", count=10)
        claimed = response[1] if isinstance(response, (list, tuple)) and len(response) > 1 else []
        return [(str(entry_id), dict(fields)) for entry_id, fields in claimed or [] if fields]

    @staticmethod
    def _flatten(response: Any) -> list[tuple[str, dict[str, Any]]]:
        entries = []
        for _stream, items in response or []:
            for entry_id, fields in items:
                entries.append((str(entry_id), dict(fields)))
        return entries

    def ack(self, entry_id: str) -> None:
        self._client.xack(self.stream, self.group, entry_id)

    def dead_letter(self, entry_id: str, fields: dict[str, Any], reason: str) -> None:
        payload = dict(fields)
        payload.update({"_reason": reason[:2000], "_source_stream": self.stream,
                        "_source_entry": entry_id, "_consumer": self.consumer})
        self._client.xadd(self.dead_letter_stream,
                          {key: json.dumps(value, ensure_ascii=False)
                           if not isinstance(value, str) else value
                           for key, value in payload.items()})
        self.ack(entry_id)
