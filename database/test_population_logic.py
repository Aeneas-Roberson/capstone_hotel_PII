import unittest
from collections import Counter
from random import Random
from database.generation_settings import load_generation_settings
from database.population_logic import clean_case,jurisdiction_sequence,varied_identifier,varied_username,validate_population,check_probability_counts

class PopulationTests(unittest.TestCase):
    def setUp(self):self.cfg=load_generation_settings()['population']
    def test_case_and_idempotence(self):
        for raw,expected in [("o'neil","O'Neil"),('mcmillen','McMillen'),('smith-jones','Smith-Jones'),('Zoë','Zoë'),('oak manor','Oak Manor')]:
            self.assertEqual(clean_case(raw),expected);self.assertEqual(clean_case(expected),expected)
        self.assertEqual(clean_case('mcmillen','source'),'mcmillen')
    def test_balanced_coverage_and_minimum(self):
        cfg=dict(self.cfg,minimum_per_jurisdiction=2)
        a=jurisdiction_sequence(['AZ','NY','MA'],10,cfg,Random(1))
        self.assertEqual(len(a),10);self.assertEqual(sorted(Counter(a).values()),[3,3,4])
        self.assertEqual(a,jurisdiction_sequence(['MA','NY','AZ'],10,cfg,Random(1)))
        with self.assertRaises(ValueError):jurisdiction_sequence(['AZ','NY','MA'],5,cfg,Random(1))
    def test_varied_names_and_identifiers(self):
        rng=Random(3);styles=set();patterns=set()
        for _ in range(200):
            u,style=varied_username('Zoë',"O'Neil",self.cfg['usernames'],rng)
            self.assertRegex(u,r'^[a-z0-9_.]{6,24}$');styles.add(style)
            value,p=varied_identifier(self.cfg['medical_records'],rng)
            self.assertRegex(value,'^'+p+'$');patterns.add(p)
        self.assertEqual(styles,set(self.cfg['usernames']['styles']))
        self.assertEqual(patterns,set(self.cfg['medical_records']['patterns']))
    def test_probabilities_not_booleans(self):
        cfg=dict(self.cfg,unit_probability=True)
        with self.assertRaises(ValueError):validate_population(cfg)
    def test_sampling_drift_and_boundaries(self):
        check_probability_counts({'word_pair':10000,'other':90000},['word_pair','other'],[1,9],100000)
        with self.assertRaises(ValueError):
            check_probability_counts({'word_pair':90,'other':99910},['word_pair','other'],[1,9],100000)
        with self.assertRaises(ValueError):
            check_probability_counts({'yes':99,'no':1},['yes','no'],[1,0],100)
    def test_word_pair_capacity_and_fixed_style(self):
        rng=Random(42)
        values={varied_username('John','Smith',self.cfg['usernames'],rng,style='word_pair')[0] for _ in range(10000)}
        self.assertGreater(len(values),9500)

if __name__=='__main__':unittest.main()
