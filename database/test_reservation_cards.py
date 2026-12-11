"""Offline checks for reservation generation and card population (no database needed).

Uses the saved profile export and the lookup SQL files. The browser test runs only
when Playwright is installed.
"""
import json, re, unittest
from datetime import date
from decimal import Decimal
from pathlib import Path
import generate_hotel_reservations as g
import render_reservation_cards as rc

DB = Path(__file__).resolve().parent


def offline_inputs():
    profiles = [json.loads(l) for l in g.EXPORT.read_text().splitlines()]
    names = {c: n for n, c in re.findall(r"= '([^']+)' WHERE room_type_code = '(\w+)'", (DB/'hotel_room_descriptions.sql').read_text())}
    rooms = [{'room_number': int(n), 'room_type_code': c, 'room_type_name': names[c]}
             for n, c in sorted(re.findall(r"\((\d{3}), '(\w{4})'\)", (DB/'hotel_rooms.sql').read_text()), key=lambda x: int(x[0]))]
    rates = sorted(({'rate_code': c, 'nightly_room_rate': p} for c, p in re.findall(r"\('(\w+)', ([\d.]+)\)", (DB/'hotel_rate_codes.sql').read_text())),
                   key=lambda r: r['rate_code'])
    return profiles, rooms, rates


class ReservationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.profiles, cls.rooms, cls.rates = offline_inputs()
        cls.records, cls.eligible = g.build_reservations(cls.profiles, cls.rooms, cls.rates, 7, 'test-batch')

    def test_lookups_parsed(self):
        self.assertEqual([r['room_number'] for r in self.rooms], g.ROOM_NUMBERS)
        self.assertEqual(len(self.rates), 50)

    def test_per_night_rounding(self):
        # 3% of 101.21 = 3.0363 -> 3.04 per night; 7 nights = 21.28, not round(708.47 * 0.03) = 21.25.
        nightly, totals = g.stay_charges(date(2025, 3, 1), 7, '101.21')
        self.assertEqual(totals['city_tax_total'], '21.28')
        self.assertEqual(totals['room_subtotal'], '708.47')
        self.assertEqual(Decimal(totals['stay_total']), Decimal('708.47') + Decimal(totals['tax_total']))
        self.assertEqual([n['date'] for n in nightly][-1], '2025-03-07')
        self.assertEqual(g.stay_charges(date(2025, 1, 1), 1, '85.68')[1],
                         {'room_subtotal': '85.68', 'city_tax_total': '2.57', 'state_tax_total': '4.28',
                          'occupancy_tax_total': '2.57', 'tax_total': '9.42', 'stay_total': '95.10'})

    def test_batch_checks_pass(self):
        checks, counts = g.validate(self.records, self.profiles, self.rooms, self.rates, self.eligible)
        self.assertTrue(all(checks.values()), [k for k, v in checks.items() if not v])
        self.assertGreaterEqual(counts['eligible_additional_pool_size'], 350)

    def test_deterministic(self):
        again, _ = g.build_reservations(self.profiles, self.rooms, self.rates, 7, 'test-batch')
        self.assertEqual(again, self.records)
        other, _ = g.build_reservations(self.profiles, self.rooms, self.rates, 8, 'test-batch')
        self.assertNotEqual(other, self.records)

    def test_validation_catches_bad_records(self):
        bad = json.loads(json.dumps(self.records))
        bad[0]['departure_date'] = '2025-01-01' if bad[0]['arrival_date'] != '2025-01-01' else '2025-01-02'
        bad[1]['additional_guest'] = {'person_id': bad[2]['primary_person_id'], 'first_name': 'x', 'last_name': 'y'}
        checks, _ = g.validate(bad, self.profiles, self.rooms, self.rates, self.eligible)
        self.assertFalse(checks['departure_matches_nights'])
        self.assertFalse(checks['additional_guests_eligible'])

    def test_december_departure_crosses_year(self):
        nightly, _ = g.stay_charges(date(2025, 12, 29), 7, '90.00')
        self.assertEqual(nightly[-1]['date'], '2026-01-04')


class CardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.profiles, cls.rooms, cls.rates = offline_inputs()
        cls.records, _ = g.build_reservations(cls.profiles, cls.rooms, cls.rates, 7, 'test-batch')
        cls.template = rc.TEMPLATE.read_text()

    def record_for(self, profile, **extra):
        r = json.loads(json.dumps(self.records[0]))
        r['primary_profile'] = {k: profile[k] for k in g.PROFILE_COLUMNS}
        r.update(extra)
        return r

    def test_member_and_car_blanks(self):
        nonmember = next(p for p in self.profiles if not p['is_loyalty_member'] and not p['has_car'])
        f = rc.card_fields(self.record_for(nonmember))
        for k in ['loyalty_number', 'loyalty_tier', 'car_license_plate', 'car_make_model', *rc.OPTIONAL_BLANK]:
            self.assertEqual(f[k], '', k)
        member = next(p for p in self.profiles if p['is_loyalty_member'] and p['has_car'] and p['unit_number'])
        f = rc.card_fields(self.record_for(member))
        self.assertEqual(f['loyalty_number'], member['loyalty_number'])
        self.assertEqual(f['car_make_model'], f"{member['vehicle_make']} {member['vehicle_model']}")
        self.assertEqual(f['address_2'], member['unit_number'])
        self.assertEqual(re.sub(r'\D', '', f['phone_number']), member['full_phone_number'])

    def test_escaping_and_no_inputs_left(self):
        p = dict(self.profiles[0], last_name='<O\'Brien & "Co">')
        doc, _ = rc.populate(self.template, self.record_for(p))
        self.assertIn('&lt;O&#x27;Brien &amp; &quot;Co&quot;&gt;', doc)
        self.assertNotIn('<input type="text"', doc)
        self.assertNotIn('Blank Hotel Registration Card', doc)

    def test_zip_leading_zero_kept(self):
        p = next(p for p in self.profiles if p['zip_code'].startswith('0'))
        self.assertEqual(rc.card_fields(self.record_for(p))['postal_code'], p['zip_code'])

    @unittest.skipUnless(__import__('importlib').util.find_spec('playwright'), 'Playwright not installed')
    def test_longest_values_fit_one_page(self):
        """Worst case from all 500 profiles combined on one card."""
        from playwright.sync_api import sync_playwright
        longest = lambda k: max((p[k] or '' for p in self.profiles), key=len)
        p = dict(next(p for p in self.profiles if p['is_loyalty_member'] and p['has_car']),
                 **{k: longest(k) for k in ['first_name', 'last_name', 'email', 'city', 'street_name', 'street_suffix', 'unit_number']},
                 street_number='99999', vehicle_make='Chevrolet', vehicle_model='Silverado 1500', loyalty_tier='Platinum Elite')
        r = self.record_for(p, total_room_rate='1388.24', confirmation_number='99999999')
        doc, fields = rc.populate(self.template, r)
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page()
            page.set_content(doc)
            page.emulate_media(media='print')
            layout = page.evaluate(rc.FIT_JS, rc.MIN_FONT_PT)
            pdf = page.pdf(format='Letter', print_background=True, prefer_css_page_size=True)
            browser.close()
        self.assertFalse([f['name'] for f in layout['fields'] if f['overflow']])
        from io import BytesIO
        from pypdf import PdfReader
        self.assertEqual(len(PdfReader(BytesIO(pdf)).pages), 1)


if __name__ == '__main__':
    unittest.main()
