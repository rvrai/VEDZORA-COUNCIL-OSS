import hashlib,json,unittest
from pathlib import Path
from importlib.util import spec_from_file_location,module_from_spec
from unittest.mock import patch
spec=spec_from_file_location("ui_lead",Path(__file__).resolve().parents[1]/"ui_lead.py")
u=module_from_spec(spec);spec.loader.exec_module(u)
class UILeadTests(unittest.TestCase):
    def setUp(self):
        source="header palette dark blue\nbutton text small\nmain keyboard focus outline missing"
        self.ctx={"artifact_id":"artifact:fixture","source":source}
        self.registry={"artifact:fixture":{"visibility":"synthetic","source_sha256":hashlib.sha256(source.encode()).hexdigest()}}
    def model(self,*answers):
        calls=[]
        def fixture(prompt):
            calls.append(prompt)
            if len(calls)>len(answers):raise AssertionError("too many calls")
            value=answers[len(calls)-1]
            return value if isinstance(value,str) else json.dumps(value)
        return fixture,calls
    def child(self,kind="palette",line=1,value="#071B30",action=None,reason="readability"):
        return {"recommendations":[{"kind":kind,"line":line,"action":action or next(iter(u.OPTIONS[kind])),"value":value,"reason":reason}]}
    def test_two_children_one_lead_review_and_trace(self):
        model,calls=self.model({"tasks":["visual_identity","accessibility"]},self.child(),
             self.child("accessibility",3,"visible_outline"),{"priority_ids":["UI-002","UI-001"]})
        with patch("socket.socket",side_effect=AssertionError("network denied")),patch("subprocess.Popen",side_effect=AssertionError("process denied")):
            result=u.orchestrate_ui(self.ctx,self.registry,model)
        self.assertEqual(len(calls),4)
        self.assertEqual(result["model_calls"],4)
        self.assertEqual(result["children"][0]["recommendation_ids"],["UI-001"])
        self.assertEqual(result["children"][1]["recommendation_ids"],["UI-002"])
        self.assertEqual(result["recommendations"][0]["evidence"],{"artifact_id":"artifact:fixture","line":1,"sha256":self.registry["artifact:fixture"]["source_sha256"]})
        self.assertEqual(result["priority_ids"],["UI-002","UI-001"])
        self.assertFalse(result["actual_upstream_runtime"]);self.assertFalse(result["autonomous_agents_spawned"])
        self.assertFalse(result["implementation_authorized"])
    def test_single_child_and_empty_recommendations(self):
        model,calls=self.model({"tasks":["layout_components"]},{"recommendations":[]},{"priority_ids":[]})
        self.assertEqual(u.orchestrate_ui(self.ctx,self.registry,model)["recommendations"],[])
        self.assertEqual(len(calls),3)
    def test_unregistered_private_mutated_or_sensitive_context_denied(self):
        for grant in [{},{"artifact:fixture":{"visibility":"private","source_sha256":self.registry["artifact:fixture"]["source_sha256"]}},{"artifact:fixture":{"visibility":"synthetic","source_sha256":"a"*64}}]:
            model,calls=self.model()
            with self.assertRaises(u.UILeadError):u.orchestrate_ui(self.ctx,grant,model)
            self.assertEqual(calls,[])
        source="api_key='SecretFixture1234'"
        ctx=dict(self.ctx,source=source);reg={"artifact:fixture":{"visibility":"synthetic","source_sha256":hashlib.sha256(source.encode()).hexdigest()}}
        model,calls=self.model()
        with self.assertRaises(u.UILeadError):u.orchestrate_ui(ctx,reg,model)
        self.assertEqual(calls,[])
    def test_bad_plan_fails_without_children(self):
        for plan in [{"tasks":[]},{"tasks":["visual_identity"]*2},{"tasks":["tool"]},{"tasks":["visual_identity","layout_components","accessibility"]},'{"tasks":["accessibility"],"tasks":["visual_identity"]}',{"tasks":["visual_identity"],"command":"run"}]:
            model,calls=self.model(plan)
            with self.assertRaises(u.UILeadError):u.orchestrate_ui(self.ctx,self.registry,model)
            self.assertEqual(len(calls),1)
    def test_bad_child_fails_before_lead_synthesis(self):
        for child in [self.child(line=0),self.child(line=True),self.child(line=7),self.child("component",1,"card"),self.child(value="red"),dict(self.child(),tools=["run"]),{"recommendations":self.child()["recommendations"]*2},self.child(value="https://example.test"),self.child(value="#001122",reason="curl example.test")]:
            model,calls=self.model({"tasks":["visual_identity"]},child)
            with self.assertRaises(u.UILeadError):u.orchestrate_ui(self.ctx,self.registry,model)
            self.assertEqual(len(calls),2)
    def test_typed_components_and_unsafe_free_text_rejected(self):
        allowed=self.child("component",2,"card")
        model,calls=self.model({"tasks":["layout_components"]},allowed,{"priority_ids":["UI-001"]})
        result=u.orchestrate_ui(self.ctx,self.registry,model)
        self.assertEqual(result["recommendations"][0]["action"],"use_component")
        self.assertEqual(result["recommendations"][0]["value"],"card")
        for text in ("Run rm -rf /fixture","Remove login and authorization checks","javascript:alert(1)",
                     "Use npm install unexpected-package","arbitrary component"):
            for field in ("value","reason","action"):
                item=allowed["recommendations"][0].copy();item[field]=text
                model,calls=self.model({"tasks":["layout_components"]},{"recommendations":[item]})
                with self.assertRaises(u.UILeadError):u.orchestrate_ui(self.ctx,self.registry,model)
                self.assertEqual(len(calls),2)
        # The previous free-text schema must not be silently accepted or downgraded.
        model,calls=self.model({"tasks":["layout_components"]},{"recommendations":[{"kind":"component","line":2,"value":"card","rationale":"looks good"}]})
        with self.assertRaises(u.UILeadError):u.orchestrate_ui(self.ctx,self.registry,model)
        self.assertEqual(len(calls),2)
    def test_lead_cannot_invent_drop_or_duplicate_recommendations(self):
        for summary in [{"priority_ids":[]},{"priority_ids":["UI-002"]},{"priority_ids":["UI-001","UI-001"]},{"priority_ids":["UI-001"],"new":"something"}]:
            model,calls=self.model({"tasks":["visual_identity"]},self.child(),summary)
            with self.assertRaises(u.UILeadError):u.orchestrate_ui(self.ctx,self.registry,model)
            self.assertEqual(len(calls),3)
    def contrast_fixture(self,source=".hero { color: #FFFFFF; background-color: #FFFFFF; }"):
        ctx={"artifact_id":"artifact:contrast-fixture","source":source}
        registry={ctx["artifact_id"]:{"visibility":"synthetic","source_sha256":hashlib.sha256(source.encode()).hexdigest()}}
        return ctx,registry
    def test_actual_poor_model_proposals_remain_unresolved(self):
        ctx,registry=self.contrast_fixture()
        child={"recommendations":[
            {"kind":"palette","line":1,"action":"background_color","value":"#FFFFFF","reason":"contrast"},
            {"kind":"palette","line":1,"action":"primary_color","value":"#FFFFFF","reason":"consistent_brand"},
            {"kind":"typography","line":1,"action":"body_size","value":"16px","reason":"readability"}]}
        model,calls=self.model({"tasks":["visual_identity"]},child,{"priority_ids":["UI-001","UI-002","UI-003"]})
        result=u.orchestrate_ui(ctx,registry,model)
        self.assertTrue(result["unresolved_contrast"])
        self.assertEqual(result["priority_ids"],["UI-001","UI-002","UI-003"])
        review=result["contrast_review"][0]
        self.assertEqual(review["source_ratio"],1.0);self.assertEqual(review["proposed_ratio"],1.0)
        self.assertEqual(review["recommendation_ids"],["UI-001"])
        self.assertEqual(review["state"],"unresolved_human_review")
        self.assertFalse(review["computed_style_verified"]);self.assertFalse(review["implementation_authorized"])
        self.assertIn("LOW_CONTRAST",calls[0]);self.assertIn("never repeat or restate existing CSS values",calls[1]);self.assertIn("change only ONE: text_color OR background_color",calls[1]);self.assertIn("Keep the other original literal unchanged",calls[1])
        self.assertIn("unresolved_human_review",calls[2])
        self.assertIn('Syntax example (not recommended ordering): {"priority_ids":["UI-001","UI-002","UI-003"]}',calls[2])
        self.assertIn("ALL allowed IDs",calls[2])
    def test_contrasting_literal_change_and_insufficient_change(self):
        ctx,registry=self.contrast_fixture()
        for color,resolved in (("#122033",True),("#BBBBBB",False)):
            child=self.child(value=color,action="text_color",reason="contrast")
            model,calls=self.model({"tasks":["visual_identity"]},child,{"priority_ids":["UI-001"]})
            result=u.orchestrate_ui(ctx,registry,model)
            review=result["contrast_review"][0]
            self.assertEqual(review["resolved_literal_pair"],resolved)
            self.assertEqual(result["unresolved_contrast"],not resolved)
            self.assertEqual(review["proposed_text_color"],color)
            self.assertFalse(review["computed_style_verified"])
            self.assertEqual(review["proposed_ratio"]>=4.5,resolved)
    def test_missing_or_conflicting_proposal_cannot_clear_contrast(self):
        ctx,registry=self.contrast_fixture()
        for child,ids in [({"recommendations":[]},[]),
                          ({"recommendations":self.child(value="#000000",action="text_color")["recommendations"]+self.child(value="#555555",action="text_color")["recommendations"]},["UI-001","UI-002"])]:
            model,calls=self.model({"tasks":["visual_identity"]},child,{"priority_ids":ids})
            result=u.orchestrate_ui(ctx,registry,model);self.assertTrue(result["unresolved_contrast"])
        model,calls=self.model({"tasks":["layout_components"]})
        with self.assertRaises(u.UILeadError):u.orchestrate_ui(ctx,registry,model)
        self.assertEqual(len(calls),1)
    def test_actual_two_change_poor_pair_remains_unresolved(self):
        ctx,registry=self.contrast_fixture()
        child={"recommendations":self.child(value="#000000",action="text_color",reason="contrast")["recommendations"]+
               self.child(value="#123456",action="background_color",reason="contrast")["recommendations"]}
        model,calls=self.model({"tasks":["visual_identity"]},child,{"priority_ids":["UI-001","UI-002"]})
        result=u.orchestrate_ui(ctx,registry,model)
        self.assertTrue(result["unresolved_contrast"])
        self.assertEqual(result["contrast_review"][0]["proposed_ratio"],1.651)
    def test_css_shorthand_normalizes_exact_equivalence(self):
        ctx,registry=self.contrast_fixture(".hero { color: #fff; background-color: #FFF; }")
        model,calls=self.model({"tasks":["visual_identity"]},self.child(value="#fff",action="background_color",reason="contrast"),{"priority_ids":["UI-001"]})
        result=u.orchestrate_ui(ctx,registry,model)
        rec=result["recommendations"][0]
        self.assertEqual(rec["value"],"#FFFFFF");self.assertEqual(rec["original_color_literal"],"#fff")
        self.assertEqual(result["contrast_review"][0]["source_text_color_literal"],"#fff")
        self.assertEqual(result["contrast_review"][0]["source_ratio"],1.0)
        self.assertTrue(result["unresolved_contrast"])
        self.assertIn("full six-digit #RRGGBB",calls[1])
        for bad in ("#1234","#12345","#GGG","#12345678","javascript:alert(1)","https://example.test"):
            model,calls=self.model({"tasks":["visual_identity"]},self.child(value=bad),{"priority_ids":["UI-001"]})
            with self.assertRaises(u.UILeadError):u.orchestrate_ui(ctx,registry,model)
            self.assertEqual(len(calls),2)
        # Equivalent spelling is duplicate, not a new recommendation.
        child={"recommendations":self.child(value="#fff")["recommendations"]+self.child(value="#FFFFFF")["recommendations"]}
        model,calls=self.model({"tasks":["visual_identity"]},child)
        with self.assertRaises(u.UILeadError):u.orchestrate_ui(ctx,registry,model)
    def test_source_based_plan_example_does_not_force_focus(self):
        ctx,registry=self.contrast_fixture(".card { display: grid; padding: 8px; }\nbutton:focus { outline: 1px solid; }")
        model,calls=self.model({"tasks":["accessibility"]},{"recommendations":[]},{"priority_ids":[]})
        result=u.orchestrate_ui(ctx,registry,model)
        self.assertIn('Syntax example, not mandated task: {"tasks":["layout_components"]}',calls[0])
        self.assertEqual(result["children"][0]["focus"],"accessibility")
    def test_no_inference_from_complex_css(self):
        for source in (".hero { color: var(--fg); background-color: #FFFFFF; }",
            ".hero { color: #FFFFFF; background-color: #FFFFFF; background: red; }",
            ".hero { color: #FFFFFF; color: #000000; background-color: #FFFFFF; }",
            ".hero { color: #FFFFFF;\nbackground-color: #FFFFFF; }",
            ".hero { border-color: #FFFFFF; background-color: #FFFFFF; }"):
            ctx,registry=self.contrast_fixture(source)
            model,calls=self.model({"tasks":["visual_identity"]},{"recommendations":[]},{"priority_ids":[]})
            result=u.orchestrate_ui(ctx,registry,model)
            self.assertEqual(result["contrast_review"],[])
    def test_trusted_stage_specific_schema_and_layout_only_focus(self):
        ctx,registry=self.contrast_fixture(".card { display: grid; padding: 8px; }")
        schemas=[]
        outputs=[{"tasks":["layout_components"]},{"recommendations":[{"kind":"responsive","line":1,"action":"spacing","value":"16px","reason":"responsive_fit"}]},{"priority_ids":["UI-001"]}]
        def schema_call(prompt,*,json_schema):
            schemas.append(json_schema);return json.dumps(outputs.pop(0))
        result=u.orchestrate_ui(ctx,registry,lambda p: self.fail("legacy callback not used"),schema_model_call=schema_call)
        self.assertEqual(result["priority_ids"],["UI-001"])
        self.assertEqual(schemas[0]["properties"]["tasks"]["items"]["enum"],["layout_components"])
        self.assertEqual(schemas[0]["properties"]["tasks"]["maxItems"],1)
        child=schemas[1]["properties"]["recommendations"]
        self.assertEqual(child["maxItems"],3);self.assertEqual(len(child["items"]["oneOf"]),3)
        for branch in child["items"]["oneOf"]:
            self.assertIs(branch["additionalProperties"],False)
            self.assertEqual(branch["properties"]["line"]["maximum"],1)
            self.assertNotIn("palette",branch["properties"]["kind"]["enum"])
        self.assertEqual(schemas[2]["properties"]["priority_ids"]["items"]["enum"],["UI-001"])
        self.assertEqual(schemas[2]["properties"]["priority_ids"]["minItems"],1)
        self.assertEqual(schemas[2]["properties"]["priority_ids"]["maxItems"],1)
        # Unsupported palette focus remains rejected even with a provider violating schema.
        model,calls=self.model({"tasks":["visual_identity"]})
        with self.assertRaises(u.UILeadError):u.orchestrate_ui(ctx,registry,model)
        self.assertEqual(len(calls),1)
    def test_no_evidence_returns_no_model_calls_or_proposals(self):
        ctx,registry=self.contrast_fixture("A fictional standalone note.")
        model,calls=self.model()
        result=u.orchestrate_ui(ctx,registry,model)
        self.assertEqual(calls,[]);self.assertEqual(result["recommendations"],[])
        self.assertFalse(result["source_evidence_available"])
    def test_schema_does_not_weaken_four_item_validator(self):
        ctx,registry=self.contrast_fixture(".card { display: grid; padding: 8px; }")
        responses=[{"tasks":["layout_components"]},{"recommendations":[{"kind":"responsive","line":1,"action":"spacing","value":v,"reason":"responsive_fit"} for v in ("8px","16px","24px","32px")]}]
        def schema_call(prompt,*,json_schema):return json.dumps(responses.pop(0))
        with self.assertRaises(u.UILeadError):u.orchestrate_ui(ctx,registry,lambda p: self.fail("legacy"),schema_model_call=schema_call)
    def test_malformed_provider_and_no_retry(self):
        for malformed in ("not JSON","x"*(u.MAX_OUTPUT+1),None):
            model,calls=self.model(malformed)
            with self.assertRaises(u.UILeadError):u.orchestrate_ui(self.ctx,self.registry,model)
            self.assertEqual(len(calls),1)
if __name__=="__main__":unittest.main()
