"""Tests for versioned resource catalog and usage pricing."""

from decimal import Decimal
import unittest

from zen_platform.resources import (
    PROPOSED_RATE_CARD,
    RESOURCE_PROFILES,
    RateCard,
    ResourceProfile,
    calculate_usage_charge,
)


class ResourceCatalogTests(unittest.TestCase):
    def test_profiles_are_catalog_only_until_evidence_gate_exists(self):
        self.assertEqual(
            set(RESOURCE_PROFILES), {"micro", "small", "standard", "performance"}
        )
        self.assertTrue(
            all(not item.launch_eligible for item in RESOURCE_PROFILES.values())
        )

    def test_profile_targets(self):
        small = RESOURCE_PROFILES["small"]
        self.assertEqual(small.cpu_vcpus, Decimal("1"))
        self.assertEqual(small.memory_gib, Decimal("1"))
        self.assertEqual(small.max_runtime_seconds, 3600)

    def test_profiles_cannot_self_authorize(self):
        with self.assertRaisesRegex(ValueError, "cannot self-authorize"):
            ResourceProfile(
                "unsafe",
                Decimal("1"),
                Decimal("1"),
                Decimal("1"),
                64,
                60,
                ("cpu_quota",),
                launch_eligible=True,
            )

    def test_invalid_profile_resource_is_rejected(self):
        with self.assertRaises(ValueError):
            ResourceProfile(
                "bad",
                Decimal("0"),
                Decimal("1"),
                Decimal("1"),
                64,
                60,
                ("cpu_quota",),
            )

    def test_profile_rejects_noncanonical_id_and_mutable_controls(self):
        args = (
            Decimal("1"),
            Decimal("1"),
            Decimal("1"),
            64,
            60,
        )
        with self.assertRaisesRegex(ValueError, "canonical lowercase"):
            ResourceProfile("Bad_ID", *args, ("cpu_quota",))
        with self.assertRaisesRegex(ValueError, "unique tuple"):
            ResourceProfile("bad", *args, ["cpu_quota"])
        with self.assertRaisesRegex(ValueError, "unique tuple"):
            ResourceProfile("bad", *args, ("cpu_quota", "cpu_quota"))

    def test_profile_rejects_unbounded_resource_values(self):
        with self.assertRaisesRegex(ValueError, "supported maximum"):
            ResourceProfile(
                "oversized",
                Decimal("1025"),
                Decimal("1"),
                Decimal("1"),
                64,
                60,
                ("cpu_quota",),
            )

    def test_profile_rejects_excessive_decimal_scale_and_boolean_limits(self):
        with self.assertRaisesRegex(ValueError, "decimal places"):
            ResourceProfile(
                "scale",
                Decimal("0.1234567"),
                Decimal("1"),
                Decimal("1"),
                64,
                60,
                ("cpu_quota",),
            )
        with self.assertRaisesRegex(ValueError, "pids_limit"):
            ResourceProfile(
                "bool-pid",
                Decimal("1"),
                Decimal("1"),
                Decimal("1"),
                True,
                60,
                ("cpu_quota",),
            )


class UsagePricingTests(unittest.TestCase):
    def test_hourly_reference_prices(self):
        expected = {
            "micro": Decimal("0.0365"),
            "small": Decimal("0.073"),
            "standard": Decimal("0.182"),
            "performance": Decimal("0.364"),
        }
        for profile_id, amount in expected.items():
            with self.subTest(profile=profile_id):
                profile = RESOURCE_PROFILES[profile_id]
                billable_seconds = min(3600, profile.max_runtime_seconds)
                charge = calculate_usage_charge(profile, billable_seconds)
                hourly_equivalent = (
                    charge.total_charge * Decimal(3600) / Decimal(billable_seconds)
                )
                self.assertEqual(hourly_equivalent, amount)

    def test_ten_minute_small_charge(self):
        charge = calculate_usage_charge(RESOURCE_PROFILES["small"], 600)
        self.assertEqual(charge.total_charge, Decimal("0.01216667"))

    def test_one_second_is_billed_at_second_granularity(self):
        charge = calculate_usage_charge(RESOURCE_PROFILES["small"], 1)
        self.assertEqual(charge.total_charge, Decimal("0.00002028"))

    def test_duration_over_profile_maximum_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "exceeds"):
            calculate_usage_charge(RESOURCE_PROFILES["micro"], 901)

    def test_zero_or_non_integer_duration_is_rejected(self):
        for duration in (0, -1, 1.5, True):
            with self.subTest(duration=duration):
                with self.assertRaises(ValueError):
                    calculate_usage_charge(RESOURCE_PROFILES["small"], duration)

    def test_rate_card_requires_positive_finite_rates(self):
        with self.assertRaises(ValueError):
            RateCard("bad", "USD", Decimal("NaN"), Decimal("0.01"))

    def test_rate_card_rejects_invalid_identity_and_excessive_scale(self):
        with self.assertRaises(ValueError):
            RateCard("bad version", "USD", Decimal("0.01"), Decimal("0.01"))
        with self.assertRaisesRegex(ValueError, "decimal places"):
            RateCard(
                "v2",
                "USD",
                Decimal("0.123456789"),
                Decimal("0.01"),
            )
        with self.assertRaisesRegex(ValueError, "currency"):
            RateCard("v2", "IDR", Decimal("0.01"), Decimal("0.01"))

    def test_charge_records_rate_card_version_and_currency(self):
        charge = calculate_usage_charge(RESOURCE_PROFILES["small"], 60)
        self.assertEqual(charge.rate_card_version, PROPOSED_RATE_CARD.version)
        self.assertEqual(charge.currency, PROPOSED_RATE_CARD.currency)

    def test_calculator_does_not_accept_untrusted_types(self):
        with self.assertRaises(TypeError):
            calculate_usage_charge(object(), 60)
        with self.assertRaises(TypeError):
            calculate_usage_charge(RESOURCE_PROFILES["small"], 60, object())


if __name__ == "__main__":
    unittest.main()
