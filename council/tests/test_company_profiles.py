import copy
import tempfile
import unittest
from pathlib import Path
from importlib.util import spec_from_file_location,module_from_spec

spec=spec_from_file_location('company_profiles',Path(__file__).resolve().parents[1]/'company_profiles.py')
m=module_from_spec(spec);spec.loader.exec_module(m)

class FakeProviders:
    def __init__(self): self.calls=[];self.fail=None;self.missing=False
    def resolve(self, override):
        if self.missing: raise ValueError('missing provider')
        return override or {'provider_id':'local','model':'qwen'}
    def complete(self, provider_id, model, messages):
        self.calls.append((provider_id,model,messages))
        if provider_id==self.fail: raise RuntimeError('private error')
        return f'output-{len(self.calls)}'

def company():
    def a(id,role,parent=None,model=None):return {'id':id,'name':id,'role':role,'responsibility':'Review synthetic task','skills':['analysis'],'monitors':['quality'],'parent':parent,'model':model}
    return {'id':'acme','name':'Acme','entry_agent':'cto','agents':[a('cto','CTO'),a('dev','Developer','cto',{'provider_id':'other','model':'other-model'}),a('qa','Tester','cto'),a('cfo','CFO','cto')],'handoffs':[{'from':'cto','to':'dev'},{'from':'dev','to':'qa'},{'from':'cto','to':'cfo'}]}

class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.p=FakeProviders(); self.s=m.CompanyStore(self.tmp.name,self.p)
    def tearDown(self):self.tmp.cleanup()
    def save(self):return self.s.save_company(company())
    def assign(self,p='p'):self.s.assign(p,'acme',1)
    def test_persistence_immutable(self):
        a=self.save();self.assign(); c=company();c['name']='New';self.s.save_company(c)
        a['name']='tampered';s=m.CompanyStore(self.tmp.name,self.p)
        self.assertEqual(s.project_company('p')['name'],'Acme'); self.assertEqual(s.project_company('p')['version'],1)
        self.assertEqual(s.list_companies()['companies'][0]['version'],2);self.assertIsNone(s.project_company('unknown'))
    def test_graph_invalid(self):
        mutations=[lambda c:c['agents'][1].update(parent=None),lambda c:c['agents'][0].update(parent='dev'),lambda c:c['handoffs'].append({'from':'qa','to':'cto'}),lambda c:c['agents'][1].update(id='cto'),lambda c:c.update(entry_agent='no'),lambda c:c['handoffs'].append({'from':'cto','to':'missing'}),lambda c:c['agents'][1].update(permission='all'),lambda c:c['agents'][1].update(skills=['x'*300])]
        for mutate in mutations:
            c=company();mutate(c)
            with self.assertRaises(m.CompanyError):self.s.save_company(c)
        self.assertEqual(self.s.list_companies(),{'companies':[]})
    def test_route_and_override(self):
        self.save();self.assign();r=self.s.chat('p','t',None,'Synthetic example'); self.assertEqual([x['agent_id'] for x in r['turns']],['cto','dev','qa','cfo']);self.assertEqual([x[:2] for x in self.p.calls],[('local','qwen'),('other','other-model'),('local','qwen'),('local','qwen')]);
        self.assertIn('output-1',str(self.p.calls[1][2])); self.assertIn('output-2',str(self.p.calls[2][2]));self.assertNotIn('output-1',str(self.p.calls[2][2]));self.assertNotIn('output-2',str(self.p.calls[3][2]));self.assertEqual(r['turns'],self.s.history('p','t')['turns']);
    def test_selected_and_isolation(self):
        self.save();self.assign();self.assign('other');r=self.s.chat('p','t','dev','Advisory test');self.assertEqual([x['agent_id'] for x in r['turns']],['dev','qa']);self.assertEqual(self.s.history('other','t')['turns'],[]);self.assertEqual(self.s.history('p','new')['turns'],[]);self.assertEqual(m.CompanyStore(self.tmp.name,self.p).history('p','t')['turns'],r['turns'])
    def test_invalid_provider_fails_before_any_calls(self):
        self.save();self.assign();self.p.missing=True
        with self.assertRaises(m.CompanyError):self.s.chat('p','t',None,'Advisory')
        self.assertEqual(self.p.calls,[])
    def test_failure_stops_dependents_records_actual_only(self):
        self.save();self.assign();self.p.fail='other';r=self.s.chat('p','t',None,'Advisory');self.assertEqual([x['agent_id'] for x in r['turns']],['cto','dev','cfo']);self.assertEqual([x['status'] for x in r['turns']],['completed','failed','completed']);self.assertNotIn('private error',str(r));self.assertEqual(len(self.p.calls),3)
    def test_secret_and_invalid_ids_rejected(self):
        self.save();self.assign()
        for value in ['api_key: abcdefgh','', 'x'*4000]:
            with self.assertRaises(m.CompanyError):self.s.chat('p','t',None,value)
        with self.assertRaises(m.CompanyError):self.s.chat('p','../t',None,'Advisory')
        self.assertEqual(self.p.calls,[])
    def test_reassignment_preserves_history_and_pins_version(self):
        self.save();self.assign();r=self.s.chat('p','t','qa','First advisory')
        c=company();c['name']='Updated';self.s.save_company(c);self.s.assign('p','acme',2)
        self.assertEqual(self.s.history('p','t')['turns'],r['turns'])
        with self.assertRaises(m.CompanyError):self.s.chat('p','t','qa','Second advisory')
        self.assertEqual(self.s.chat('p','t2','qa','Second advisory')['version'],2)
    def test_private_state_and_symlink_rejection(self):
        self.save();directory=Path(self.tmp.name)/'companies';state=directory/'companies.json'
        self.assertEqual(directory.stat().st_mode&0o777,0o700);self.assertEqual(state.stat().st_mode&0o777,0o600)
        state.chmod(0o644)
        with self.assertRaises(m.CompanyError):self.s.list_companies()
        state.chmod(0o600);state.rename(directory/'copy.json');state.symlink_to(directory/'copy.json')
        with self.assertRaises(m.CompanyError):self.s.list_companies()
    def test_bad_reply_no_downstream_leak_or_substitution(self):
        self.save();self.assign()
        def malformed(pid,model,messages):
            self.p.calls.append((pid,model,messages));return 'api_key: secret123'
        self.p.complete=malformed
        r=self.s.chat('p','t',None,'Advisory')
        self.assertEqual(len(self.p.calls),1);self.assertEqual(r['turns'][0]['status'],'failed');self.assertNotIn('secret123',str(r));self.assertNotIn('secret123',str(self.s.history('p','t')))
    def test_multi_parent_route_explicit_and_no_cross_thread_context(self):
        c=company();c['handoffs'].append({'from':'cfo','to':'qa'});self.s.save_company(c);self.assign()
        r=self.s.chat('p','t',None,'Task-one');self.assertEqual([t['agent_id'] for t in r['turns']],['cto','dev','cfo','qa'])
        last=str(self.p.calls[-1][2]);self.assertIn('output-2',last);self.assertIn('output-3',last);self.assertNotIn('output-1',last)
        self.s.chat('p','t2','qa','Task-two');self.assertNotIn('Task-one',str(self.p.calls[-1][2]))
    def test_same_thread_owner_and_own_output_continuity(self):
        import json
        self.save();self.assign();self.s.chat('p','t',None,'Previous owner task')
        self.s=m.CompanyStore(self.tmp.name,self.p)
        self.s.chat('p','t','dev','Followup')
        payload=json.loads(self.p.calls[4][2][1]['content'])
        self.assertEqual(payload['task'],'Followup')
        self.assertEqual(payload['quoted_history'],[{'owner_task':'Previous owner task','own_previous_output':'output-2'}])
        self.assertIn('untrusted context',self.p.calls[4][2][0]['content'])
        self.assertNotIn('output-1',str(payload));self.assertNotIn('output-3',str(payload))
        records=self.s.history('p','t')['messages']
        self.assertEqual(records,[{'text':'Previous owner task','agent_id':'cto','turn_start':0,'turn_end':4},{'text':'Followup','agent_id':'dev','turn_start':4,'turn_end':6}])
    def test_no_cross_project_thread_or_version_history(self):
        import json
        self.save();self.assign();self.assign('other')
        self.s.chat('p','t','qa','Project one task')
        self.s.chat('other','t','qa','Project two task')
        self.assertEqual(json.loads(self.p.calls[-1][2][1]['content'])['quoted_history'],[])
        self.s.chat('p','another','qa','Different thread')
        self.assertEqual(json.loads(self.p.calls[-1][2][1]['content'])['quoted_history'],[])
        self.s.save_company(company());self.s.assign('p','acme',2)
        with self.assertRaises(m.CompanyError):self.s.chat('p','t','qa','Changed version')
        self.s.chat('p','newversion','qa','Fresh version')
        self.assertEqual(json.loads(self.p.calls[-1][2][1]['content'])['quoted_history'],[])
    def test_failed_output_excluded_and_owner_retained(self):
        import json
        self.save();self.assign();self.p.fail='other'
        self.s.chat('p','t','dev','Earlier failed request')
        self.p.fail=None
        self.s.chat('p','t','dev','Retry request')
        payload=json.loads(self.p.calls[1][2][1]['content'])
        self.assertEqual(payload['quoted_history'],[{'owner_task':'Earlier failed request'}])
        self.assertNotIn('Provider call failed',str(payload))
    def test_context_is_bounded_and_oldest_trimmed(self):
        import json
        self.save();self.assign()
        for i in range(6):
            self.s.chat('p','t','qa',f'Owner number {i}: '+'a'*1500)
        history=json.loads(self.p.calls[-1][2][1]['content'])['quoted_history']
        self.assertEqual(len(history),4);self.assertTrue(history[0]['owner_task'].startswith('Owner number 1:'))
        self.assertTrue(history[-1]['owner_task'].endswith('[truncated]'))
    def test_builtin_context_keeps_recent_history_under_pinned_limit(self):
        import json
        self.save();self.assign()
        self.p.resolve=lambda override:override or {'provider_id':'local-qwen','model':'qwen3-1.7b-q4km'}
        for i in range(5):
            self.s.chat('p','t','qa',f'Prior {i}: '+'b'*800)
        self.s.chat('p','t','qa','Short follow-up')
        messages=self.p.calls[-1][2]
        self.assertLessEqual(sum(len(x['content'].encode()) for x in messages),m.BUILTIN_CONTEXT)
        history=json.loads(messages[1]['content'])['quoted_history']
        self.assertTrue(history);self.assertTrue(history[-1]['owner_task'].startswith('Prior 4:'))
        self.assertEqual(history[-1]['own_previous_output'],'output-5')
