from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
import unittest

from database.generation_settings import PhoneSettings, generate_phone_for_state, load_phone_settings


class PhoneSettingsTests(unittest.TestCase):
    pool = {'MA': ['617', '508'], 'NY': ['212'], 'OR': ['503']}

    def test_probability_boundaries_and_exclusions(self):
        for probability, expected in [(1.0, True), (0.0, False)]:
            rng = Random(42)
            for _ in range(100):
                result = generate_phone_for_state('MA', self.pool, rng, PhoneSettings(probability))
                self.assertEqual(result['same_state'], expected)
                self.assertEqual(result['area_code_state'] == 'MA', expected)
                self.assertNotEqual(result['area_code'], '503')

    def test_independent_draw_and_reproducibility(self):
        class Draw(Random):
            def __init__(self, value):
                super().__init__(42)
                self.value = value
            def random(self):
                return self.value
        for draw, expected in [(0.799, True), (0.8, False), (0.99, False)]:
            self.assertEqual(generate_phone_for_state('MA', self.pool, Draw(draw), PhoneSettings(0.8))['same_state'], expected)
        def sample():
            rng = Random(7)
            return [generate_phone_for_state('MA', self.pool, rng, PhoneSettings(0.8)) for _ in range(100)]
        self.assertEqual(sample(), sample())

    def test_invalid_settings_and_impossible_pool(self):
        for value in [-0.1, 1.1, float('nan'), True, '80%']:
            with self.assertRaises(ValueError):
                PhoneSettings(value)
        with self.assertRaises(ValueError):
            generate_phone_for_state('MA', {'MA': ['617']}, Random(1), PhoneSettings(0.8))

    def test_toml_loading(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'settings.toml'
            path.write_text('[phone]\nsame_state_probability = 0.8\n')
            self.assertEqual(load_phone_settings(path).same_state_probability, 0.8)
            path.write_text('[phone]\nsame_state_probabilty = 0.8\n')
            with self.assertRaises(ValueError):
                load_phone_settings(path)


if __name__ == '__main__':
    unittest.main()
