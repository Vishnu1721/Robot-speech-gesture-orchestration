import unittest
from unittest.mock import Mock
from hello_wave import demo, parser

class TestDemo(unittest.TestCase):
    def setUp(self):
        self.a = parser().parse_args('--execute --authorized --ready --resource http://mock --tts http://mock --motion http://mock --wave-id 7 --wave-path /wave.mcap'.split())
        self.responses = [{'resources':[dict(resource_id=7,resource_path='/wave.mcap',resource_type=1,duration=2000)]}, {'is_sucess':True,'trace_id':'test'}, {'tts_status':{'tts_status':'TTSStatusType_Playing'}}, {'state':'CommonState_SUCCESS'}]
    def test_dry(self):
        c=Mock(); demo(parser().parse_args([]),c); c.assert_not_called()
    def test_gate(self):
        self.a.ready=False; c=Mock()
        with self.assertRaises(RuntimeError): demo(self.a,c)
        c.assert_not_called()
    def test_success(self):
        c=Mock(side_effect=self.responses); demo(self.a,c,Mock())
        self.assertEqual(c.call_count,4)
        self.assertFalse(c.call_args.args[2]['cmd_repeat'])
        self.assertTrue(c.call_args.args[2]['cmd_end'])
    def test_timeout(self):
        c=Mock(side_effect=self.responses[:3]+[TimeoutError(),{'state':'CommonState_SUCCESS'},{}])
        with self.assertRaises(TimeoutError): demo(self.a,c,Mock())
        self.assertTrue(c.call_args_list[-2].args[2]['cmd_reset'])
    def test_rejected(self):
        c=Mock(side_effect=self.responses[:3]+[{'state':'CommonState_FAILURE'},{'state':'CommonState_SUCCESS'},{}])
        with self.assertRaises(RuntimeError): demo(self.a,c,Mock())
    def test_cancel(self):
        c=Mock(side_effect=self.responses+[{'state':'CommonState_SUCCESS'},{}])
        with self.assertRaises(KeyboardInterrupt): demo(self.a,c,Mock(side_effect=KeyboardInterrupt))
        self.assertTrue(c.call_args_list[-2].args[2]['cmd_reset'])
if __name__=='__main__': unittest.main()
