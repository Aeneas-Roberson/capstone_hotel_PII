import unittest
from datetime import date
from random import Random

try:
    from .generation_logic import (
        add_years, dob_bounds, documentation_ipv4, generate_date_of_birth,
        generate_passport_dates, generate_passport_number, generate_street_number,
        generate_ssn, generate_medical_record_number, generate_health_insurance_member_id,
        generate_from_pattern, luhn_valid, make_username, reserved_phone, synthetic_identifier_matches,
    )
except ImportError:  # Also support running this file from database/ directly.
    from generation_logic import (
        add_years, dob_bounds, documentation_ipv4, generate_date_of_birth,
        generate_passport_dates, generate_passport_number, generate_street_number,
        generate_ssn, generate_medical_record_number, generate_health_insurance_member_id,
        generate_from_pattern, luhn_valid, make_username, reserved_phone, synthetic_identifier_matches,
    )


class GenerationLogicTests(unittest.TestCase):
    def test_passport_design_era(self):
        for seed in range(20):
            dates = generate_passport_dates(date(2026, 9, 5), date(1950, 1, 1), Random(seed))
            self.assertGreaterEqual(dates.issue_date, date(2022, 1, 1))
        with self.assertRaises(ValueError):
            generate_passport_dates(date(2021, 12, 31), date(1990, 1, 1), Random(1))

    def test_reproducibility(self):
        reference = date(2026, 9, 5)
        values_a = (generate_date_of_birth(reference, Random(7)), generate_passport_number(Random(8)), documentation_ipv4(Random(9)))
        values_b = (generate_date_of_birth(reference, Random(7)), generate_passport_number(Random(8)), documentation_ipv4(Random(9)))
        self.assertEqual(values_a, values_b)

    def test_age_bounds_are_inclusive(self):
        lower, upper = dob_bounds(date(2026, 9, 5))
        self.assertEqual(lower, date(1945, 9, 6))
        self.assertEqual(upper, date(2008, 9, 5))
        for seed in range(100):
            dob = generate_date_of_birth(date(2026, 9, 5), Random(seed))
            self.assertTrue(lower <= dob <= upper)

    def test_leap_day_arithmetic_is_explicit(self):
        self.assertEqual(add_years(date(2020, 2, 29), 4), date(2024, 2, 29))
        self.assertEqual(add_years(date(2024, 2, 29), -1), date(2023, 2, 28))
        lower, upper = dob_bounds(date(2024, 2, 29))
        self.assertEqual((lower, upper), (date(1943, 3, 1), date(2006, 2, 28)))

    def test_phone_reserved_range_and_leading_zero(self):
        self.assertEqual(reserved_phone("617", index=0), "6175550100")
        self.assertEqual(reserved_phone("617", index=99), "6175550199")

    def test_street_number_is_unpadded_and_bounded(self):
        self.assertEqual(generate_street_number(Random(3)), generate_street_number(Random(3)))
        self.assertTrue(1 <= int(generate_street_number(Random(4))) <= 10999)

    def test_passport_number_dates_and_username_ip(self):
        reference, dob = date(2026, 9, 5), date(1990, 2, 28)
        number = generate_passport_number(Random(1))
        self.assertTrue(synthetic_identifier_matches("passport", number))
        dates = generate_passport_dates(reference, dob, Random(2))
        self.assertGreaterEqual(dates.issue_date, dob)
        self.assertGreaterEqual(dates.issue_date, add_years(dob, 18))
        self.assertLessEqual(dates.issue_date, reference)
        self.assertGreater(dates.expiration_date, reference)
        self.assertEqual(make_username("Zoë", "O'Neil"), "zoe.oneil")
        self.assertTrue(synthetic_identifier_matches("ssn", "123456789"))
        self.assertFalse(synthetic_identifier_matches("ssn", "000123456"))
        self.assertTrue(synthetic_identifier_matches("passport", "A12345678"))
        self.assertRegex(documentation_ipv4(Random(4)), r"^(192\.0\.2|198\.51\.100|203\.0\.113)\.[0-9]+$")

    def test_luhn_helper(self):
        self.assertTrue(luhn_valid("4242424242424242"))
        self.assertFalse(luhn_valid("4242424242424243"))
        self.assertFalse(luhn_valid("４２４２４２４２４２４２４２４２"))

    def test_synthetic_identifiers_and_limited_pattern_generator(self):
        rng = Random(11)
        self.assertTrue(synthetic_identifier_matches("ssn", generate_ssn(rng)))
        self.assertTrue(synthetic_identifier_matches("medical_record", generate_medical_record_number(rng)))
        self.assertTrue(synthetic_identifier_matches("health_insurance_member", generate_health_insurance_member_id(rng)))
        self.assertRegex(generate_from_pattern("A[0-9]{2}[A-Z0-9]{3}", rng), r"^A[0-9]{2}[A-Z0-9]{3}$")
        with self.assertRaises(ValueError):
            generate_from_pattern("[0-9]+", rng)

    def test_passport_requires_study_adult_dob_range(self):
        with self.assertRaises(ValueError):
            generate_passport_dates(date(2026, 9, 5), date(2008, 9, 6), Random(1))
        with self.assertRaises(ValueError):
            generate_passport_dates(date(2026, 9, 5), date(1945, 9, 5), Random(1))


if __name__ == "__main__":
    unittest.main()
