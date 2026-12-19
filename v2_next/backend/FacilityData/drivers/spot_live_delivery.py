"""Optional live-image scheduling for clients with a confirmed previous image.

Only the pre-dispatch wait changes. The existing fetch path owns the refresh,
request budget, storage checks, error propagation and device lock.
"""
from __future__ import annotations

import asyncio
import re
import time

from backend.FacilityData.drivers import spot_api as spot

_RECEIPT = re.compile(r"spotimg_[0-9]{8}T[0-9]{12}Z_[0-9a-f]{32}")
_MAX_ALIGN_SEC = 0.100
DELIVERY_HEADERS = ("X-Spot-Receipt", "X-Spot-Decision", "X-Spot-Start-Age-Ms", "X-Spot-Align-Ms")


async def fetch_live_after(previous: str, *, record_wait=None) -> tuple[bytes, dict]:
    """Recheck once at expiry, outside both locks. No timer owns any camera work."""
    profile = "operator_live"
    if previous != "start" and not _RECEIPT.fullmatch(previous):
        return await spot.fetch_image_async(profile=profile, record_wait=record_wait)

    entry = spot._img_cache_entry
    owner = spot._spot_image_production
    age = None
    elapsed_ms = 0.0
    decision = "initial" if previous == "start" else "no_match"
    if previous != "start" and entry and spot._img_accepting_requests:
        try:
            url = spot._resolve_spot_image_url()
        except spot.SpotImageConfigError:
            # Preserve the normal diagnostics and accounting for configuration errors.
            return await spot.fetch_image_async(profile=profile, record_wait=record_wait)
        if entry.image_url == url:
            age = time.monotonic() - entry.captured_at_monotonic
            remaining = spot.get_spot_live_image_refresh_interval_sec() - age
            pressure = spot._storage_pressure_monitor
            if not entry.capture_id or previous != entry.capture_id:
                decision = "other_receipt"
            elif age < 0 or remaining <= 0:
                decision = "expired" if age >= 0 else "clock_reset"
            elif pressure is not None and pressure.snapshot().state in ("PERSISTENCE_BLOCKED", "PRESSURED"):
                decision = "pressure_bypass"
            elif remaining > _MAX_ALIGN_SEC:
                decision = "too_early"
            else:
                # A coarse monotonic tick can otherwise wake us before the strict TTL.
                delay = min(_MAX_ALIGN_SEC, remaining + time.get_clock_info("monotonic").resolution)
                decision = "expiry_wait"
                started = time.perf_counter()
                del entry
                await asyncio.sleep(delay)
                elapsed_ms = (time.perf_counter() - started) * 1000
                if not spot._img_accepting_requests or owner is not spot._spot_image_production:
                    raise spot.SpotImageFetchError("shutdown", "SPOT image service is stopping",
                                                   image_url="", upstream_status=None)

    data, meta = await spot.fetch_image_async(profile=profile, record_wait=record_wait)
    receipt = meta.get("capture_id")
    if isinstance(receipt, str) and _RECEIPT.fullmatch(receipt):
        fields = {"X-Spot-Receipt": receipt, "X-Spot-Decision": decision,
                  "X-Spot-Align-Ms": f"{elapsed_ms:.3f}"}
        if age is not None:
            fields["X-Spot-Start-Age-Ms"] = f"{age * 1000:.3f}"
        meta["delivery_headers"] = fields
    return data, meta
