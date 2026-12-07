"""What every outside source shares."""
from __future__ import annotations

from ..core.errors import UpstreamError


class SourceError(UpstreamError):
    """An outside source couldn't be reached or sent something unexpected (HTTP 502, logged)."""
