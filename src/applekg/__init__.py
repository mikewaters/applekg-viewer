"""applekg: parse Apple's on-device knowledge stores and load them into DuckDB.

See README.md for usage and SCHEMA.md for the master schema.
"""

from .api import AppleData
from .snapshot import Snapshot, latest_snapshot, open_readonly, working_copy

__all__ = ["AppleData", "Snapshot", "latest_snapshot", "open_readonly", "working_copy"]
