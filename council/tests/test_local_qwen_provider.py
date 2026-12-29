import json
import pathlib
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from council import local_qwen_provider as q

P = pathlib.Path('/fixture/Qwen3-1.7B-Q4_K_M.gguf')

def transcript(prompt, body, model=P):
    return ('\n\nLoading model... \n\nlogo\nbuild      : b13695-e4b54f391\nmodel      : '+str(model)+'\nftype      : Q4_K - Medium\nmodalities : text\n\n> '+prompt+'\n'+body+'\n\n[ Prompt: 39.8 t/s | Generation: 18.4 t/s ]\n\n\nExiting...\n').encode()

class ProviderTest(unittest.TestCase):
    def test_actual_assistant_json_only(self):
        p='Review this.\nNo tools.'
        self.assertEqual(q.parse_result(transcript(p,'{"finding":"contrast"}'),b'',p,P,True),'{"finding":"contrast"}')
    def test_reject_missing_metric_echo_and_invalid_json(self):
        p='review'
        for body,stdout in [('truncated',transcript(p,'{"finding":')),('echo',transcript('other','{}')),('dup',transcript(p,'{"a":1,"a":2}')),('nonfinite',transcript(p,'{"a":1e999}')),('extra',transcript(p,'{}\nextra')),('tool',transcript(p,'{"x":"<think>"}'))]:
            with self.subTest(body=body), self.assertRaises(q.ProviderError):q.parse_result(stdout,b'',p,P,True)
        with self.assertRaises(q.ProviderError):q.parse_result(transcript(p,'{}'),b'error',p,P,True)
    def test_text_completion_marker_and_input_guards(self):
        p='hello'
        self.assertEqual(q.parse_result(transcript(p,'BLUE\nCOUNCIL_END_TEXT'),b'',p,P,False),'BLUE')
        with self.assertRaises(q.ProviderError):q.parse_result(transcript(p,'BLUE'),b'',p,P,False)
        for role,scope,txt,tokens in [('bad','synthetic','x',16),('designer','private','secret',16),('designer','synthetic','a\x1b',16),('designer','synthetic','x',257),('designer','synthetic','x'*4000,16)]:
            with self.assertRaises(q.ProviderError):q.build_prompt(role,scope,txt,tokens,True)
    def test_fixed_offline_invocation_no_fallback(self):
        cfg={'enabled':True,'tools':False,'model':'qwen3-1.7b-q4km','runtime_dir':'/unused','archive_path':'/unused','model_path':str(P)}
        def captured(argv,env,cwd,timeout):
            self.assertIn('--offline',argv); self.assertIn('--single-turn',argv); self.assertIn('--json-schema',argv)
            self.assertEqual(argv[argv.index('-m')+1],str(P)); self.assertNotIn('OPENAI_API_KEY',env); self.assertIn('LD_LIBRARY_PATH',env)
            return transcript(argv[-1],'{"answer":"ok"}'), b''
        with patch.object(q,'verify_artifacts',return_value=(pathlib.Path('/fixture/llama-cli'),P)),patch.object(q,'capture',side_effect=captured):
            res=q.generate(cfg,'designer','synthetic','One scoped prompt',32)
        self.assertTrue(res['model_called']);self.assertFalse(res['tools']);self.assertFalse(res['dispatch']);self.assertFalse(res['quality_verified']);self.assertEqual(json.loads(res['text']),{'answer':'ok'})
    def test_capture_limits_and_normal(self):
        env={'PATH':'/usr/bin:/bin'}
        self.assertEqual(q.capture([sys.executable,'-c','print("sample")'],env,'.',5),(b'sample\n',b''))
        for code,timeout in [('raise SystemExit(7)',5),('import sys;sys.stdout.write("x"*33000)',5),('import time;time.sleep(5)',0.1)]:
            with self.assertRaises(q.ProviderError):q.capture([sys.executable,'-c',code],env,'.',timeout)
    def test_descendant_holding_pipe_is_terminated_when_leader_exits(self):
        with tempfile.TemporaryDirectory() as td:
            pidfile=pathlib.Path(td)/'child.pid'
            code='import subprocess,sys,pathlib; p=subprocess.Popen([sys.executable,"-c","import time;time.sleep(10)"]);pathlib.Path(sys.argv[1]).write_text(str(p.pid))'
            with self.assertRaises(q.ProviderError):q.capture([sys.executable,'-c',code,str(pidfile)],{'PATH':'/usr/bin:/bin'},td,2.0)
            child=int(pidfile.read_text()); proc=pathlib.Path(f'/proc/{child}/stat')
            until=time.monotonic()+0.5
            while proc.exists() and time.monotonic()<until:
                try:
                    if proc.read_text().rsplit(')',1)[1].strip().split()[0]=='Z':break
                except FileNotFoundError:break
                time.sleep(0.01)
            if proc.exists():self.assertEqual(proc.read_text().rsplit(')',1)[1].strip().split()[0],'Z')
    def test_exact_pinned_truncated_echo(self):
        # llama.cpp b13695 cli-ui.h prints first 500 BYTES, possibly splitting UTF8.
        prompt='a'*499+'é'+'more text'
        original=transcript(prompt,'{"ok":true}')
        exact=b'\n> '+prompt.encode()[:500]+b' ... (truncated)\n'
        actual=original.replace(b'\n> '+prompt.encode()+b'\n',exact,1)
        self.assertEqual(q.parse_result(actual,b'',prompt,P,True),'{"ok":true}')
        with self.assertRaises(q.ProviderError):q.parse_result(actual.replace(exact,b'\n> bogus ... (truncated)\n',1),b'',prompt,P,True)
    def test_nonfinite_metric_denied(self):
        with self.assertRaises(q.ProviderError):q.parse_result(transcript('review','{}').replace(b'39.8',b'9'*400),b'','review',P,True)
    def test_bounded_trusted_stage_schema(self):
        schema={'type':'object','properties':{'tasks':{'type':'array','minItems':1,'maxItems':2,'items':{'type':'string','enum':['visual_identity','layout_components']}}},'required':['tasks'],'additionalProperties':False}
        self.assertEqual(json.loads(q.validate_json_schema(schema)),schema)
        bad=[{'$ref':'https://example.invalid/schema'}, {'type':'object'}, dict(schema,additionalProperties=True), {'type':'object','properties':{'x':{'type':'array','maxItems':100,'items':{'type':'string'}}},'required':['x'],'additionalProperties':False}, {'type':'object','properties':{'x':{'type':'string','pattern':'.*'}},'required':['x'],'additionalProperties':False}]
        for item in bad:
            with self.assertRaises(q.ProviderError):q.validate_json_schema(item)
        cfg={'enabled':True,'tools':False,'model':'qwen3-1.7b-q4km','runtime_dir':'/unused','archive_path':'/unused','model_path':str(P)}
        def captured(argv,env,cwd,timeout):
            self.assertEqual(json.loads(argv[argv.index('--json-schema')+1]),schema)
            return transcript(argv[-1],'{"tasks":["layout_components"]}'),b''
        with patch.object(q,'verify_artifacts',return_value=(pathlib.Path('/fixture/llama-cli'),P)),patch.object(q,'capture',side_effect=captured):
            r=q.generate(cfg,'designer','synthetic','Choose a task.',32,json_schema=schema)
        self.assertEqual(json.loads(r['text']),{'tasks':['layout_components']})
    def test_model_enum_rejects_unapproved_and_mutable(self):
        for cfg in ({}, {'enabled':True,'tools':False,'runtime_dir':'/a','archive_path':'/b','model_path':'/c','model':'cloud-latest'}, {'enabled':True,'tools':True,'runtime_dir':'/a','archive_path':'/b','model_path':'/c','model':'qwen3-1.7b-q4km'}):
            with self.assertRaises(q.ProviderError):q.verify_artifacts(cfg)

if __name__ == '__main__':unittest.main()
