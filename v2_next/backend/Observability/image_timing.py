"""Opt-in elapsed times for a local operator live-image request."""

from dataclasses import dataclass, field
import ipaddress
import json
import os
import time

from starlette.requests import Request


IMAGE_TIMING_HEADER = "X-SFL-Image-Timing"


@dataclass
class SpotImageTiming:
    started_ns: int = field(default_factory=time.perf_counter_ns)
    entry_epoch_ms: int = field(default_factory=lambda: time.time_ns() // 1_000_000)
    leader_wait_ns: int = 0
    shared_wait_ns: int = 0

    def note_refresh_wait(self, is_leader: bool, elapsed_ns: int) -> None:
        if is_leader:
            self.leader_wait_ns += elapsed_ns
        else:
            self.shared_wait_ns += elapsed_ns

    def header(self) -> str:
        return json.dumps({
            "v": 1,
            "entry_epoch_ms": self.entry_epoch_ms,
            "route_ns": time.perf_counter_ns() - self.started_ns,
            "leader_wait_ns": self.leader_wait_ns,
            "shared_wait_ns": self.shared_wait_ns,
        }, separators=(",", ":"))


def start_image_timing(request: Request) -> SpotImageTiming | None:
    if os.environ.get("SFL_FIELD_IMAGE_TIMING") != "1" or request.client is None:
        return None
    try:
        if ipaddress.ip_address(request.client.host).is_loopback:
            return SpotImageTiming()
    except ValueError:
        pass
    return None
