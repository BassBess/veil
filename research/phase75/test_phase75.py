import unittest
import numpy as np
from tab_gate import compare,TARGET
from mask_head import votes,fit,predict

class Gate(unittest.TestCase):
    def setUp(self):
        self.data=dict(dataset="TAB",split="test",expected_documents=127,scored_documents=127,
          unique_documents=127,failed_documents=0,all_annotators=True,official_protocol_verified=True,
          exact_split_verified=True,frozen_before_scoring=True,unrounded_metrics=True,
          single_configuration=True,config_sha256='a'*64,scorer_sha256='b'*64,split_sha256='c'*64,
          metrics={k:v/1000 for k,v in TARGET.items()})
    def test_equal(self):
        self.assertEqual(compare(self.data)['status'],'meets_printed_targets')
    def test_short(self):
        self.data['metrics']['direct_entity_recall']=.99999
        self.assertEqual(compare(self.data)['status'],'below_one_or_more_targets')
    def test_invalid(self):
        for d in [dict(scored_documents=32),dict(unique_documents=126),dict(metrics={}),
                  dict(single_configuration=False),dict(official_protocol_verified=False),
                  dict(metrics=dict(self.data['metrics'],token_precision=float('nan')))]:
            self.assertEqual(compare(self.data|d)['status'],'inconclusive')
class Head(unittest.TestCase):
    def test_disagreement(self):
        np.testing.assert_equal(votes([(0,2),(2,4)],4,[[(1,3),(0,2)],[]]),[.5,.5])
    def test_bad(self):
        with self.assertRaises(ValueError):
            votes([(0,0)],1,[[]])
    def test_fit(self):
        x=np.array([[1,0],[1,0],[-1,0],[-1,0]])
        off=[(0,1),(1,2),(3,4),(4,5)]
        read=lambda i:(x,off,5,[[(0,2)]])
        h=fit(range(6),read,weight=1)
        np.testing.assert_allclose(h[0],fit(range(6),read,weight=1)[0])
        self.assertEqual(predict(h,x,off,'ab cd',0),[(0,2)])
