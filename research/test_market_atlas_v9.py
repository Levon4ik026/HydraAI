import unittest
from market_atlas_v9 import qualifies
class ComplementTests(unittest.TestCase):
    def test_quality(self):
        b={'0':{'n':100,'wr':.67},'1':{'expectancy':.17}}
        m={'0':{'n':101,'wr':.67},'1':{'expectancy':.17},'2':{'expectancy':.01}}
        self.assertTrue(qualifies(m,b))
        m['2']['expectancy']=0
        self.assertFalse(qualifies(m,b))
