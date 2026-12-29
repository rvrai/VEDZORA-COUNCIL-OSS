"""Static frontend contracts only; actual browser E2E is separate browser_e2e.py."""
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
import re
import unittest

ROOT=Path(__file__).resolve().parents[1]
class DOM(HTMLParser):
    def __init__(self):
        super().__init__();self.ids={};self.count=Counter();self.labels=[]
    def handle_starttag(self, tag, attrs):
        a=dict(attrs)
        if "id" in a:self.ids[a["id"]]=(tag,a);self.count[a["id"]]+=1
        if "for" in a:self.labels.append(a["for"])

def luminance(value):
    c=[int(value[i:i+2],16)/255 for i in (1,3,5)]
    c=[x/12.92 if x<=.04045 else ((x+.055)/1.055)**2.4 for x in c]
    return sum(x*y for x,y in zip(c,(.2126,.7152,.0722)))
def contrast(a,b):
    bright,dark=sorted((luminance(a),luminance(b)),reverse=True)
    return (bright+.05)/(dark+.05)

class FrontendContracts(unittest.TestCase):
    def setUp(self):
        self.html=(ROOT/"private_web.html").read_text();self.css=(ROOT/"private_web.css").read_text();self.js=(ROOT/"private_web.js").read_text();self.dom=DOM();self.dom.feed(self.html)
    def test_static_labels_and_unique_ids(self):
        self.assertTrue(all(n==1 for n in self.dom.count.values()))
        for target in self.dom.labels:
            self.assertIn(target,self.dom.ids)
            self.assertIn(self.dom.ids[target][0],("input","select","textarea"))
        for element in re.findall(r'\$\("([^"]+)"\)',self.js):
            self.assertIn(element,self.dom.ids)
    def test_credentials_are_password_and_no_browser_persistence(self):
        for key in ("token","provider-key"):
            self.assertEqual(self.dom.ids[key][1]["type"],"password")
        for unsafe in ("localStorage","sessionStorage","innerHTML","document.cookie"):
            self.assertNotIn(unsafe,self.js)
        self.assertIn('$("provider-key").value=""',self.js)
        self.assertIn("delete body.api_key",self.js)
        self.assertEqual(self.dom.ids["company-chat-attest"][1]["type"],"checkbox")
    def test_palette_normal_text_contrast(self):
        blocks=re.findall(r':root(?:\[data-palette="[^"]+"\])?\{([^{}]+)\}',self.css)[-3:]
        self.assertEqual(len(blocks),3)
        for body in blocks:
            t=dict(re.findall(r'--([\w-]+):([^;]+)',body))
            for bg in ("bg","panel","input"):
                for fg in ("text","muted","accent"):
                    self.assertGreaterEqual(contrast(t[bg],t[fg]),4.5,(bg,fg,t))
    def test_git_initialization_is_explicit_and_not_automatic(self):
        self.assertIn("disabled",self.dom.ids["git-init"][1])
        self.assertEqual(self.js.count('api("/api/v2/project-git/init"'),1)
        self.assertIn('$("git-init").addEventListener("click"',self.js)
        self.assertNotIn('/api/v2/project-git/checkout',self.js)
        self.assertNotIn('/api/v2/project-git/push',self.js)

if __name__=="__main__":unittest.main()
