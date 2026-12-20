"""Persistent hash cache for incremental deduplication."""

import json
import os
import tempfile
import threading
from typing import Set


class HashCache:
    """Thread-safe file-backed SHA256 cache."""

    def __init__(self, path: str):
        """Initialize cache backend.

        :param path: JSON file path.
        """
        self.path = path
        self._hashes: Set[str] = set()
        self._loaded = False
        self._lock = threading.Lock()

    def load(self) -> Set[str]:
        """Load cache from disk.

        :return: Copy of cached hashes.
        """
        with self._lock:
            if self._loaded:
                return set(self._hashes)
            self._loaded = True
            if not os.path.exists(self.path):
                self._hashes = set()
                return set(self._hashes)
            try:
                with open(self.path, "r", encoding="utf-8") as handle:
                    payload = json.load(handle)
                if isinstance(payload, dict) and isinstance(payload.get("hashes"), list):
                    self._hashes = {str(item) for item in payload["hashes"]}
                else:
                    self._hashes = set()
            except (OSError, json.JSONDecodeError):
                self._hashes = set()
            return set(self._hashes)

    def add(self, value: str) -> None:
        """Add hash to in-memory set.

        :param value: SHA256 value.
        """
        with self._lock:
            self._hashes.add(value)

    def contains(self, value: str) -> bool:
        """Check if hash exists.

        :param value: SHA256 value.
        :return: ``True`` when found.
        """
        with self._lock:
            return value in self._hashes

    def save(self) -> None:
        """Persist cache file atomically."""
        with self._lock:
            snapshot = sorted(self._hashes)
            parent = os.path.dirname(os.path.abspath(self.path))
            os.makedirs(parent, exist_ok=True)
            payload = {"hashes": snapshot}
            temp_path = None
            try:
                with tempfile.NamedTemporaryFile(
                    mode="w",
                    encoding="utf-8",
                    dir=parent,
                    prefix=".hash_cache_",
                    suffix=".tmp",
                    delete=False,
                ) as handle:
                    temp_path = handle.name
                    json.dump(payload, handle, indent=2)
                os.replace(temp_path, self.path)
            except Exception:
                if temp_path and os.path.exists(temp_path):
                    os.remove(temp_path)
                raise
