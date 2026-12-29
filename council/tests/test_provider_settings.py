"""Offline protocol and trust-boundary fixtures; no external model/provider calls."""
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
spec = importlib.util.spec_from_file_location("council_provider_settings", Path(__file__).resolve().parents[1] / "provider_settings.py")
providers = importlib.util.module_from_spec(spec)
spec.loader.exec_module(providers)

class ProviderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.calls = []
        self.answer = {"data": [{"id": "model-x"}]}
        self.store = providers.ProviderStore(self.tmp.name, self.transport, lambda model, messages: "builtin answer")
    def tearDown(self):
        self.tmp.cleanup()
    def transport(self, method, url, headers, payload, timeout, max_bytes):
        self.calls.append((method, url, headers, payload, timeout, max_bytes))
        return self.answer
    def save(self, kind, **kwargs):
        profile = {"id": kind, "kind": kind, "label": kind, "enabled": True}
        if kind in {"openai","deepseek","qwen","anthropic"}:
            profile["api_key"] = "fixture-key-" + kind
        else:
            profile["base_url"] = "http://127.0.0.1:12345"
        profile.update(kwargs)
        return self.store.save_provider(profile)
    def test_builtin_and_default(self):
        self.assertIsNone(self.store.list_profiles()["default"])
        self.assertEqual(self.store.discover("local-qwen"), ["qwen3-1.7b-q4km"])
        self.store.set_default("local-qwen","qwen3-1.7b-q4km")
        self.assertEqual(self.store.resolve(None), {"provider_id":"local-qwen","model":"qwen3-1.7b-q4km"})
        self.assertEqual(self.store.complete("local-qwen","qwen3-1.7b-q4km",[{"role":"user","content":"test"}]),"builtin answer")
        self.assertEqual(self.calls,[])
    def test_online_metadata_rehydration_and_key_preservation(self):
        self.save("openai")
        self.store.save_provider({"id":"openai","kind":"openai","label":"OpenAI","enabled":True})
        self.store.set_default("openai","model-x")
        self.assertNotIn("fixture-key", json.dumps(self.store.list_profiles()))
        fresh=providers.ProviderStore(self.tmp.name,self.transport)
        self.assertEqual(fresh.resolve(None), {"provider_id":"openai","model":"model-x"})
        self.assertEqual(fresh.discover("openai"),["model-x"])
        self.assertEqual(self.calls[-1][2]["Authorization"],"Bearer fixture-key-openai")
        if os.name=="posix":
            files=list(Path(self.tmp.name).rglob("*.json"))
            self.assertEqual(len(files),1)
            self.assertEqual(files[0].stat().st_mode & 0o777,0o600)
            self.assertEqual(files[0].parent.stat().st_mode & 0o777,0o700)
    def test_openai_compatible_protocols(self):
        for kind, url in (("openai","https://api.openai.com/v1"),("deepseek","https://api.deepseek.com"),("local-openai","http://127.0.0.1:12345/v1")):
            with self.subTest(kind=kind):
                self.save(kind)
                self.answer={"data":[{"id":"model-x"}]}
                self.assertEqual(self.store.discover(kind),["model-x"])
                self.assertEqual(self.calls[-1][:2],("GET",url+"/models"))
                self.answer={"choices":[{"message":{"role":"assistant","content":"response"}}]}
                self.assertEqual(self.store.complete(kind,"model-x",[{"role":"user","content":"question"}]),"response")
                method,actual,headers,body,timeout,max_bytes=self.calls[-1]
                self.assertEqual((method,actual),("POST",url+"/chat/completions"))
                self.assertIs(body["stream"],False)
                self.assertNotIn("tools",body)
                self.assertTrue("max_completion_tokens" in body or "max_tokens" in body)
    def test_qwen_native_catalog_compatible_completion(self):
        self.save("qwen")
        self.answer={"success":True,"output":{"models":[{"model":"qwen-plus"}]}}
        self.assertEqual(self.store.discover("qwen"),["qwen-plus"])
        self.assertTrue(self.calls[-1][1].startswith("https://dashscope-us.aliyuncs.com/api/v1/models"))
        self.answer={"choices":[{"message":{"content":"ok"}}]}
        self.assertEqual(self.store.complete("qwen","qwen-plus",[{"role":"user","content":"hello"}]),"ok")
        self.assertEqual(self.calls[-1][1],"https://dashscope-us.aliyuncs.com/compatible-mode/v1/chat/completions")
    def test_ollama(self):
        self.save("ollama",base_url="http://localhost:11434/api")
        self.answer={"models":[{"name":"qwen3:1.7b"}]}
        self.assertEqual(self.store.discover("ollama"),["qwen3:1.7b"])
        self.assertEqual(self.calls[-1][1],"http://127.0.0.1:11434/api/tags")
        self.answer={"message":{"content":"ok"},"done":True}
        self.assertEqual(self.store.complete("ollama","qwen3:1.7b",[{"role":"user","content":"hello"}]),"ok")
        self.assertEqual(self.calls[-1][1],"http://127.0.0.1:11434/api/chat")
        self.assertIn("num_predict",self.calls[-1][3]["options"])
    def test_anthropic(self):
        self.save("anthropic")
        self.answer={"data":[{"id":"claude-model"}]}
        self.assertEqual(self.store.discover("anthropic"),["claude-model"])
        self.assertEqual(self.calls[-1][1],"https://api.anthropic.com/v1/models")
        self.answer={"content":[{"type":"text","text":"generated"}],"stop_reason":"end_turn"}
        self.assertEqual(self.store.complete("anthropic","claude-model",[{"role":"system","content":"advisory"},{"role":"user","content":"hello"}]),"generated")
        _,url,headers,body,*_=self.calls[-1]
        self.assertEqual(url,"https://api.anthropic.com/v1/messages")
        self.assertEqual(headers["x-api-key"],"fixture-key-anthropic")
        self.assertIn("anthropic-version",headers)
        self.assertEqual(body["system"],"advisory")
        self.assertEqual(body["messages"],[{"role":"user","content":"hello"}])
        self.assertNotIn("tools",body)
    def test_reject_unsafe_urls_and_key_rebinding(self):
        for url in ["http://10.0.0.1:1","http://127.0.0.1.evil.invalid:1","http://localhost@evil.invalid:1","http://127.1:1","http://127.0.0.1:80/admin","http://127.0.0.1:80?url=http://evil.invalid","https://127.0.0.1:1","http://[::ffff:127.0.0.1]:1"]:
            with self.subTest(url=url),self.assertRaises(providers.ProviderError):
                self.save("local-openai",base_url=url)
        with self.assertRaises(providers.ProviderError):
            self.save("openai",base_url="https://evil.invalid")
        self.save("openai")
        with self.assertRaises(providers.ProviderError):
            self.store.save_provider({"id":"openai","kind":"deepseek","label":"changed","enabled":True})
        self.assertEqual(self.calls,[])
    def test_disabled_and_missing_key_fail_before_call(self):
        with self.assertRaises(providers.ProviderError):
            self.save("openai",api_key="")
        self.save("openai",enabled=False)
        with self.assertRaises(providers.ProviderError):
            self.store.discover("openai")
        with self.assertRaises(providers.ProviderError):
            self.store.resolve({"provider_id":"openai","model":"model-x"})
        self.assertEqual(self.calls,[])
    def test_invalid_messages_models_and_response_no_leak(self):
        self.save("openai")
        for messages in [[{"role":"tool","content":"no"}],[{"role":"user","content":"test","tools":[]}],[{"role":"user","content":"x"*30000}],[{"role":"user","content":"fixture-key-openai"}]]:
            with self.assertRaises(providers.ProviderError):
                self.store.complete("openai","model-x",messages)
        with self.assertRaises(providers.ProviderError):
            self.store.complete("openai","model-x?x=bad",[{"role":"user","content":"test"}])
        self.assertEqual(self.calls,[])
        self.answer={"choices":[{"message":{"content":"fixture-key-openai"}}]}
        with self.assertRaises(providers.ProviderError) as error:
            self.store.complete("openai","model-x",[{"role":"user","content":"test"}])
        self.assertNotIn("fixture-key",str(error.exception))
        self.answer={"choices":[{"message":{"content":"anything","tool_calls":[{}]}}]}
        with self.assertRaises(providers.ProviderError):
            self.store.complete("openai","model-x",[{"role":"user","content":"test"}])
    def test_sanitized_transport_exception(self):
        self.save("openai")
        def fail(*args):raise RuntimeError("sensitive fixture-key-openai")
        self.store.transport=fail
        with self.assertRaises(providers.ProviderError) as error:
            self.store.discover("openai")
        self.assertNotIn("fixture-key",str(error.exception))
    def test_symlink_state_rejected(self):
        if os.name != 'posix':return
        self.save("local-openai")
        path=next(Path(self.tmp.name).rglob("*.json"))
        path.unlink()
        target=Path(self.tmp.name)/"target"
        target.write_text("{}")
        path.symlink_to(target)
        with self.assertRaises(providers.ProviderError):self.store.list_profiles()
    def test_catalog_and_response_limits(self):
        self.save("openai")
        self.answer={"data":[{"id":"fixture-key-openai"}]}
        with self.assertRaises(providers.ProviderError) as err:
            self.store.discover("openai")
        self.assertNotIn("fixture-key",str(err.exception))
        self.answer={"choices":[{"message":{"content":"x"*(providers.MAX_OUTPUT+1)}}]}
        with self.assertRaises(providers.ProviderError):
            self.store.complete("openai","model-x",[{"role":"user","content":"hello"}])
    def test_file_and_directory_modes_fail_closed(self):
        self.save("local-openai")
        path=next(Path(self.tmp.name).rglob("*.json"))
        path.chmod(0o644)
        with self.assertRaises(providers.ProviderError):self.store.list_profiles()
        path.chmod(0o600)
        path.parent.chmod(0o755)
        with self.assertRaises(providers.ProviderError):self.store.list_profiles()
        path.parent.chmod(0o700)
    def test_different_endpoint_requires_key_explicitly_replaced(self):
        self.save("local-openai",api_key="fixture-local-key")
        profile={"id":"local-openai","kind":"local-openai","label":"Changed","enabled":True,"base_url":"http://127.0.0.1:12346"}
        with self.assertRaises(providers.ProviderError):
            self.store.save_provider(profile)
        self.store.save_provider({**profile,"api_key":""})
        self.assertFalse(next(p for p in self.store.list_profiles()["profiles"] if p["id"]=="local-openai")["has_key"])
    def test_ollama_cloud_catalog_and_selection_hold(self):
        self.save("ollama")
        self.answer={"models":[{"name":"qwen3:1.7b"},{"name":"qwen3:cloud"},{"name":"alias","remote_host":"cloud.invalid"}]}
        self.assertEqual(self.store.discover("ollama"),["qwen3:1.7b"])
        with self.assertRaises(providers.ProviderError):
            self.store.resolve({"provider_id":"ollama","model":"qwen3:cloud"})
    def test_real_transport_rejects_redirect_and_oversize(self):
        from unittest.mock import MagicMock
        fake=MagicMock()
        fake.sock=MagicMock()
        response=fake.getresponse.return_value
        response.status=302
        response.getheader.side_effect=lambda name,default=None: "https://evil.invalid" if name=="Location" else default
        with patch.object(providers.http.client,"HTTPSConnection",return_value=fake) as constructor:
            with self.assertRaises(providers.ProviderError):
                providers._transport("GET","https://api.openai.com/v1/models",{"Authorization":"Bearer fake-key"},None,1,100)
            self.assertEqual(constructor.call_count,1)
            self.assertEqual(constructor.call_args.args[:2],("api.openai.com",443))
            self.assertEqual(fake.request.call_args.args[:2],("GET","/v1/models"))
            response.read.assert_not_called()
        response.status=200
        response.getheader.side_effect=lambda name,default=None: "1000" if name=="Content-Length" else default
        with patch.object(providers.http.client,"HTTPConnection",return_value=fake) as constructor:
            with self.assertRaises(providers.ProviderError):
                providers._transport("GET","http://127.0.0.1:12345/v1/models",{},None,1,100)
            self.assertEqual(constructor.call_args.args[:2],("127.0.0.1",12345))
            response.read.assert_not_called()
        response.getheader.side_effect=lambda name,default=None: default
        response.read.return_value=b"x"*101
        with patch.object(providers.http.client,"HTTPConnection",return_value=fake):
            with self.assertRaises(providers.ProviderError):
                providers._transport("GET","http://127.0.0.1:12345/v1/models",{},None,1,100)
            response.read.assert_called_with(101)

    def test_credentials_authenticated_encrypted_and_bound(self):
        self.save("openai")
        self.save("deepseek")
        path=next(Path(self.tmp.name).rglob("*.json"))
        raw=path.read_text()
        self.assertNotIn("fixture-key-openai",raw)
        self.assertNotIn("fixture-key-deepseek",raw)
        self.assertNotIn('"api_key"',raw)
        key=path.parent/"credentials.key"
        self.assertEqual(key.stat().st_mode & 0o777,0o600)
        records=json.loads(raw)
        one,two=records["profiles"]
        one["credential"],two["credential"]=two["credential"],one["credential"]
        path.write_text(json.dumps(records))
        with self.assertRaises(providers.ProviderError):
            self.store.list_profiles()
        path.write_text(raw)
        records=json.loads(raw)
        token=records["profiles"][0]["credential"]
        records["profiles"][0]["credential"]=("A" if token[0]!="A" else "B") + token[1:]
        path.write_text(json.dumps(records))
        with self.assertRaises(providers.ProviderError):
            self.store.list_profiles()
        path.write_text(raw)
        key.unlink()
        with self.assertRaises(providers.ProviderError):
            self.store.list_profiles()
        self.assertFalse(key.exists())
    def test_without_crypto_only_uncredentialed_local_profile_works(self):
        import builtins
        real=builtins.__import__
        def importer(name,*args,**kwargs):
            if name=="cryptography.fernet":raise ImportError()
            return real(name,*args,**kwargs)
        with patch("builtins.__import__",side_effect=importer):
            self.save("ollama")
            self.assertEqual(self.store.discover("local-qwen"),["qwen3-1.7b-q4km"])
            with self.assertRaises(providers.ProviderError):
                self.save("openai")
        self.assertFalse((Path(self.tmp.name)/"provider-settings"/"credentials.key").exists())

if __name__=="__main__":unittest.main()
