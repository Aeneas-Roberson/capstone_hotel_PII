"""Regression checks from independently recorded source examples and edge cases."""
import random, unittest
from license_plates import RULES,generate_plate,generate_profile_plates,plate_matches

class PlateRulesTest(unittest.TestCase):
 def test_every_jurisdiction(self):
  expected=set('AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY DC'.split())
  self.assertEqual(set(RULES),expected)
  for state in sorted(expected):
   for i in range(1000):
    plate,meta=generate_plate(state,random.Random(f'{state}-{i}'))
    self.assertTrue(plate_matches(state,plate),(state,plate))
    if state=='MO':self.assertIn(meta['renewal_month'],range(1,13))
    if state=='MA':self.assertEqual(meta['renewal_month'],int(plate[-1]) or 10)
 def test_specific_documented_patterns(self):
  # Samples of documented selected families; numeric values deliberately synthetic.
  valid={'OH':['GIQ 1234','HOA 4321'],'CA':['8AQA123'],'CO':['ABC-D12'],
         'NV':['123-4A5'],'WY':['5P1234','23P1234'],'MT':['1-12345A','12-1234A'],
         'AL':['3A12345','12A1234'],'NE':['4-A1234','87-A123'],
         'AZ':['B7A4CB'],'MD':['1CD2345'],'PA':['JBC-1234'],
         'TN':['BBB 1234'],'TX':['MBB-1234'],'VT':['KUV 123'],'WA':['AIA1234'],
         'MS':['CYA 123'],'MO':['AA0 A1A'],'MA':['1ABC 20']}
  for st,values in valid.items():
   for value in values:self.assertTrue(plate_matches(st,value),(st,value))
 def test_reject_old_errors_and_constraints(self):
  invalid={'OH':['GAA 0001','GIA-1234','GIO 1234','HQA 123'],
           'CA':['8IAA123','8AAQ123'],'NV':['123-A45'],'WY':['1-12345'],
           'AZ':['ABC1234','BIA4CA','B7ABCA'],'MO':['AA0 A0A'],
           'MS':['CYA 666','CYO 123'],'PA':['JAC-1234','JEQ-1234'],
           'TX':['MAA-1234'],'TN':['BAY 1234'],'VT':['KIJ 123'],
           'MD':['1CI2345'],'NC':['BGH-1234'],'AL':['3A00000'],
           'MT':['12-0000A'],'IL':['AB 00012']}
  for st,values in invalid.items():
   for value in values:self.assertFalse(plate_matches(st,value),(st,value))
  self.assertFalse(plate_matches('XX','ABC123'))
  with self.assertRaises(ValueError):generate_plate('XX',random.Random(1))
 def test_profile_stability_and_unique_pairs(self):
  rows=[{'person_id':str(i),'has_car':i%5!=0,'license_plate_state':'OH'} for i in range(1000)]
  first=generate_profile_plates(rows)
  self.assertEqual(first,generate_profile_plates(list(reversed(rows))))
  self.assertEqual(len(first),800)
  self.assertEqual(len({v[0] for v in first.values()}),800)

if __name__=='__main__':unittest.main()
