"""Trusted-host-only development adapter; not an authentication boundary."""
from dataclasses import dataclass
import re
from logistream.core.ledger import parse
from logistream.core.snapshot_txn import SnapshotStore

_DIGEST = re.compile(r"[0-9a-f]{64}")

@dataclass(frozen=True)
class TrustedRequest:
    snapshot: str
    query: str
    current_tip: str
    principal: str


class TrustedVerdict:
    def __init__(self, store):
        if type(store) is not SnapshotStore:
            raise TypeError("native store required")
        self._store = store
        self._last_internal = None

    def evaluate(self, request):
        self._last_internal = None
        if type(request) is not TrustedRequest:
            self._last_internal = "INVALID_REQUEST"
            return "UNKNOWN"
        fields = (request.snapshot, request.query, request.current_tip, request.principal)
        if (any(type(x) is not str for x in fields)
                or not _DIGEST.fullmatch(request.snapshot)
                or not _DIGEST.fullmatch(request.current_tip)
                or not request.principal.strip()):
            self._last_internal = "INVALID_REQUEST"
            return "UNKNOWN"
        try:
            parse(request.query, "ancestor")
        except ValueError:
            self._last_internal = "INVALID_QUERY"
            return "UNKNOWN"
        except Exception:
            self._last_internal = "FAULT"
            return "UNKNOWN"
        try:
            result = self._store.answer(request.snapshot, request.query,
                                        request.current_tip, request.principal)
        except Exception:
            self._last_internal = "FAULT"
            return "UNKNOWN"
        self._last_internal = result.status
        return "VERIFIED" if result.status == "VERIFIED" else "UNKNOWN"
