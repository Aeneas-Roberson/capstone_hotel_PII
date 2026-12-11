from copy import deepcopy
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
import unittest

from database.generation_settings import DEFAULT_SETTINGS, load_generation_settings, plan_document_variations


class VariationTests(unittest.TestCase):
    def setUp(self):
        self.settings = load_generation_settings()
        self.occurrences = [{'id': 'phone1', 'field': 'full_phone_number'},
                            {'id': 'phone2', 'field': 'full_phone_number'},
                            {'id': 'name', 'field': 'full_name'}]

    def test_clean_default(self):
        self.assertEqual(plan_document_variations(self.settings, self.occurrences, Random(42)), [])

    def test_probability_choice_weights_and_consistent_repetition(self):
        op = self.settings['variations']['phone_country_prefix']
        op['probability'] = 1.0
        op['weights'] = [0] * len(op['choices'])
        op['weights'][1] = 1
        before = deepcopy(self.occurrences)
        recipe = plan_document_variations(self.settings, self.occurrences, Random(42))
        self.assertEqual([r['choice'] for r in recipe], ['+1 ', '+1 '])
        self.assertEqual([r['target'] for r in recipe], ['phone1', 'phone2'])
        self.assertEqual(self.occurrences, before)
        self.settings['documents']['variation_probability'] = 0
        self.assertEqual(plan_document_variations(self.settings, self.occurrences, Random(42)), [])

    def test_reproducible_intermediate_probability(self):
        self.settings['documents']['repeat_policy'] = 'independent'
        self.settings['variations']['phone_format']['probability'] = 0.8
        inputs = [{'id': str(i), 'field': 'full_phone_number'} for i in range(50)]
        a = plan_document_variations(self.settings, inputs, Random(4))
        b = plan_document_variations(self.settings, inputs, Random(4))
        self.assertEqual(a, b)
        self.assertTrue(0 < len(a) < len(inputs))

    def test_invalid_probability_and_weights(self):
        source = DEFAULT_SETTINGS.read_text()
        for replacement in ['probability = 1.1', 'probability = nan', 'probability = true']:
            with TemporaryDirectory() as directory:
                path = Path(directory) / 'bad.toml'
                path.write_text(source.replace('probability = 0.0', replacement, 1))
                with self.assertRaises(ValueError):
                    load_generation_settings(path)
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'bad.toml'
            path.write_text(source.replace('weights = [1, 1, 1, 1, 1, 1]', 'weights = [0, 0, 0, 0, 0, 0]', 1))
            with self.assertRaises(ValueError):
                load_generation_settings(path)

    def test_no_missing_fields_or_inconsistent_cap(self):
        self.settings['variations']['date_display']['probability'] = 1
        self.assertEqual(plan_document_variations(self.settings, self.occurrences, Random(42)), [])
        self.settings['variations']['phone_format']['probability'] = 1
        self.settings['documents']['max_operations_per_document'] = 1
        with self.assertRaises(ValueError):
            plan_document_variations(self.settings, self.occurrences, Random(42))


if __name__ == '__main__':
    unittest.main()
