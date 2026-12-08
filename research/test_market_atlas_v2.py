import unittest
import pandas as pd
from market_atlas_v2 import valid_entries
class TestValidity(unittest.TestCase):
    def test_gap(self):
        t=pd.Series(pd.to_datetime(['2026-11-02T00:00Z','2026-11-02T00:01Z','2026-11-02T00:03Z']))
        self.assertEqual(valid_entries(t,1).tolist(),[True,False,False])
    def test_weekend(self):
        t=pd.Series(pd.date_range('2026-11-06T23:59Z',periods=3,freq='min'))
        self.assertFalse(valid_entries(t,1).any())
