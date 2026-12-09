import unittest
from market_atlas_v8 import replay
class FrequencyReplayTests(unittest.TestCase):
    def test_lower_rank_cutoff(self):
        events={0:[(2,1,0)],2:[(2,1,5)],4:[(2,1,1)]}
        filtered={i:[r for r in rows if r[2]<2] for i,rows in events.items()}
        self.assertEqual(len(replay(events,0,10)[0]),3)
        self.assertEqual(len(replay(filtered,0,10)[0]),2)
