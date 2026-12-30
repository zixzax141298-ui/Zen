"""Versioned resource profiles and deterministic usage pricing.

Profiles are planning/catalog records only. They remain ineligible for execution
until independent evidence verifies every required enforcement control.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from types import MappingProxyType
from typing import Mapping

RATE_CARD_VERSION = "2026-12-31"
CURRENCY = "USD"
SECONDS_PER_HOUR = Decimal("3600")
MONEY_QUANTUM = Decimal("0.00000001")
_MAX_RESOURCE_SCALE = 6
_MAX_RATE_SCALE = 8
_MAX_CPU_VCPUS = Decimal("1024")
_MAX_MEMORY_GIB = Decimal("4096")
_MAX_STORAGE_GIB = Decimal("1048576")
_MAX_RATE = Decimal("1000000")
_PROFILE_ID_PATTERN = re.compile(r"[a-z][a-z0-9-]{0,31}")
_CONTROL_PATTERN = re.compile(r"[a-z][a-z0-9_]{0,63}")
_RATE_VERSION_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")


def _validate_decimal(
    value: Decimal, name: str, max_scale: int, max_value: Decimal
) -> None:
    if not isinstance(value, Decimal) or not value.is_finite() or value <= 0:
        raise ValueError(f"{name} must be a finite positive Decimal")
    if value > max_value:
        raise ValueError(f"{name} exceeds the supported maximum")
    if max(0, -value.as_tuple().exponent) > max_scale:
        raise ValueError(f"{name} supports at most {max_scale} decimal places")


@dataclass(frozen=True, slots=True)
class ResourceProfile:
    profile_id: str
    cpu_vcpus: Decimal
    memory_gib: Decimal
    storage_gib: Decimal
    pids_limit: int
    max_runtime_seconds: int
    required_controls: tuple[str, ...]
    launch_eligible: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.profile_id, str) or not _PROFILE_ID_PATTERN.fullmatch(
            self.profile_id
        ):
            raise ValueError("profile_id must be a canonical lowercase identifier")
        resource_maxima = {
            "cpu_vcpus": _MAX_CPU_VCPUS,
            "memory_gib": _MAX_MEMORY_GIB,
            "storage_gib": _MAX_STORAGE_GIB,
        }
        for name, maximum in resource_maxima.items():
            _validate_decimal(getattr(self, name), name, _MAX_RESOURCE_SCALE, maximum)
        if type(self.pids_limit) is not int or self.pids_limit <= 0:
            raise ValueError("pids_limit must be a positive integer")
        if type(self.max_runtime_seconds) is not int or self.max_runtime_seconds <= 0:
            raise ValueError("max_runtime_seconds must be a positive integer")
        if (
            not isinstance(self.required_controls, tuple)
            or not self.required_controls
            or any(
                not isinstance(item, str) or not _CONTROL_PATTERN.fullmatch(item)
                for item in self.required_controls
            )
            or len(set(self.required_controls)) != len(self.required_controls)
        ):
            raise ValueError(
                "required_controls must be a unique tuple of canonical IDs"
            )
        if type(self.launch_eligible) is not bool or self.launch_eligible:
            raise ValueError("profiles cannot self-authorize launch eligibility")


@dataclass(frozen=True, slots=True)
class RateCard:
    version: str
    currency: str
    cpu_per_vcpu_hour: Decimal
    memory_per_gib_hour: Decimal

    def __post_init__(self) -> None:
        if not isinstance(self.version, str) or not _RATE_VERSION_PATTERN.fullmatch(
            self.version
        ):
            raise ValueError("rate-card version must be a canonical identifier")
        if self.currency != CURRENCY:
            raise ValueError("unsupported rate-card currency")
        _validate_decimal(
            self.cpu_per_vcpu_hour, "cpu_per_vcpu_hour", _MAX_RATE_SCALE, _MAX_RATE
        )
        _validate_decimal(
            self.memory_per_gib_hour, "memory_per_gib_hour", _MAX_RATE_SCALE, _MAX_RATE
        )


@dataclass(frozen=True, slots=True)
class UsageCharge:
    profile_id: str
    rate_card_version: str
    duration_seconds: int
    cpu_charge: Decimal
    memory_charge: Decimal
    total_charge: Decimal
    currency: str = CURRENCY


PROPOSED_RATE_CARD = RateCard(
    version=RATE_CARD_VERSION,
    currency=CURRENCY,
    cpu_per_vcpu_hour=Decimal("0.055"),
    memory_per_gib_hour=Decimal("0.018"),
)

_REQUIRED_CONTROLS = (
    "cpu_quota",
    "memory_limit",
    "pid_limit",
    "runtime_timeout",
    "storage_limit",
    "verified_termination",
    "verified_cleanup",
)

# Target SKUs only; these are not currently available/enforced profiles.
RESOURCE_PROFILES: Mapping[str, ResourceProfile] = MappingProxyType(
    {
        "micro": ResourceProfile(
            "micro",
            Decimal("0.5"),
            Decimal("0.5"),
            Decimal("1"),
            64,
            15 * 60,
            _REQUIRED_CONTROLS,
        ),
        "small": ResourceProfile(
            "small",
            Decimal("1"),
            Decimal("1"),
            Decimal("2"),
            128,
            60 * 60,
            _REQUIRED_CONTROLS,
        ),
        "standard": ResourceProfile(
            "standard",
            Decimal("2"),
            Decimal("4"),
            Decimal("5"),
            256,
            4 * 60 * 60,
            _REQUIRED_CONTROLS,
        ),
        "performance": ResourceProfile(
            "performance",
            Decimal("4"),
            Decimal("8"),
            Decimal("10"),
            512,
            8 * 60 * 60,
            _REQUIRED_CONTROLS,
        ),
    }
)


def calculate_usage_charge(
    profile: ResourceProfile,
    duration_seconds: int,
    rate_card: RateCard = PROPOSED_RATE_CARD,
) -> UsageCharge:
    """Calculate a reference charge for a trusted, reserved-resource interval.

    This is a deterministic calculator, not a metering source. The caller must
    supply a trusted duration and a selected resource profile. It does not
    prove enforcement or measure customer-host resource consumption.
    """
    if not isinstance(profile, ResourceProfile):
        raise TypeError("profile must be a ResourceProfile")
    if not isinstance(rate_card, RateCard):
        raise TypeError("rate_card must be a RateCard")
    if type(duration_seconds) is not int or duration_seconds <= 0:
        raise ValueError("duration_seconds must be a positive integer")
    if duration_seconds > profile.max_runtime_seconds:
        raise ValueError("duration exceeds the profile maximum runtime")

    hours = Decimal(duration_seconds) / SECONDS_PER_HOUR
    cpu = (profile.cpu_vcpus * rate_card.cpu_per_vcpu_hour * hours).quantize(
        MONEY_QUANTUM, rounding=ROUND_HALF_UP
    )
    memory = (profile.memory_gib * rate_card.memory_per_gib_hour * hours).quantize(
        MONEY_QUANTUM, rounding=ROUND_HALF_UP
    )
    total = cpu + memory
    return UsageCharge(
        profile_id=profile.profile_id,
        rate_card_version=rate_card.version,
        duration_seconds=duration_seconds,
        cpu_charge=cpu,
        memory_charge=memory,
        total_charge=total,
        currency=rate_card.currency,
    )
