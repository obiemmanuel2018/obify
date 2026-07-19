"""Pre-channel niche discovery and creator-approved scaffold handoff."""

from obify.intelligence.niche.service import (
    NicheDiscoveryError,
    NicheDiscoveryOptions,
    build_niche_market_profile,
    generate_niche_angles,
    review_niche_evidence,
)
from obify.intelligence.niche.store import (
    NicheDiscoveryStoreError,
    load_niche_discovery_report,
    niche_discovery_run_root,
    write_niche_discovery_report,
)

__all__ = [
    "NicheDiscoveryError",
    "NicheDiscoveryOptions",
    "NicheDiscoveryStoreError",
    "build_niche_market_profile",
    "generate_niche_angles",
    "load_niche_discovery_report",
    "niche_discovery_run_root",
    "review_niche_evidence",
    "write_niche_discovery_report",
]
