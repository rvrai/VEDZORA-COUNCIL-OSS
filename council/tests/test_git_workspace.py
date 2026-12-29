import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from importlib.util import spec_from_file_location, module_from_spec

spec=spec_from_file_location('git_workspace',Path(__file__).resolve().parents[1]/'git_workspace.py')
g=module_from_spec(spec);spec.loader.exec_module(g)

class GitWorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)/'root';self.root.mkdir();self.p=self.root/'project';self.p.mkdir();self.git=g.GitWorkspace(self.root)
    def tearDown(self):self.tmp.cleanup()
    def command(self,*args):
        return subprocess.run(['git','-C',str(self.p),*args],check=True,capture_output=True,text=True).stdout.strip()
    def commit(self):
        self.command('-c','user.name=Fixture','-c','user.email=fixture@example.invalid','commit','--allow-empty','-m','Synthetic fixture')
    def test_detect_init_and_unborn(self):
        self.assertEqual(self.git.detect('project'),{'path':'project','is_git':False,'branch':None,'head_state':'not_git','branches':[]})
        r=self.git.init('project');self.assertEqual(r['head_state'],'unborn');self.assertEqual(r['branch'],'main');self.assertEqual(r['branches'],[])
        with self.assertRaises(g.GitWorkspaceError): self.git.init('project')
    def test_existing_branch_and_override_never_checkout(self):
        self.git.init('project');self.commit();self.command('branch','feature/test')
        r=self.git.detect('project');self.assertEqual(r['branch'],'main');self.assertEqual(r['head_state'],'branch');self.assertEqual(r['branches'],['feature/test','main'])
        self.assertEqual(self.git.validate_branch('project','feature/test')['planned_branch'],'feature/test')
        self.assertEqual(self.git.detect('project')['branch'],'main')
        with self.assertRaises(g.GitWorkspaceError):self.git.validate_branch('project','missing')
    def test_detached(self):
        self.git.init('project');self.commit();self.command('checkout','--detach')
        r=self.git.detect('project');self.assertIsNone(r['branch']);self.assertEqual(r['head_state'],'detached');self.assertIn('main',r['branches'])
    def test_traversal_symlinks_and_missing(self):
        outside=Path(self.tmp.name)/'outside';outside.mkdir();(self.root/'link').symlink_to(outside,target_is_directory=True)
        for path in ('../outside','/tmp','project/../link','link','missing','', '.'):
            with self.subTest(path=path),self.assertRaises(g.GitWorkspaceError):self.git.detect(path)
        self.assertFalse((outside/'.git').exists())
    def test_parent_repo_rejects_nested_init(self):
        self.git.init('project');(self.p/'sub').mkdir()
        with self.assertRaises(g.GitWorkspaceError):self.git.init('project/sub')
        with self.assertRaises(g.GitWorkspaceError):self.git.detect('project/sub')
        self.assertFalse((self.p/'sub/.git').exists())
    def test_linked_gitdir_not_followed(self):
        (self.p/'.git').write_text('gitdir: /tmp/outside\n')
        with self.assertRaises(g.GitWorkspaceError):self.git.detect('project')
        with self.assertRaises(g.GitWorkspaceError):self.git.init('project')
    def test_no_inherited_git_env_or_hooks(self):
        with unittest.mock.patch.dict(os.environ,{'GIT_DIR':'/tmp/foreign','GIT_WORK_TREE':'/tmp','GIT_CONFIG_COUNT':'1','GIT_CONFIG_KEY_0':'init.defaultBranch','GIT_CONFIG_VALUE_0':'poison'}):
            self.assertEqual(self.git.init('project')['branch'],'main')
        self.assertEqual(self.git.detect('project')['branch'],'main')
        self.assertFalse((self.p/'.git/hooks/pre-commit.sample').exists())
    def test_bad_branch_validation(self):
        self.git.init('project')
        self.assertEqual(self.git.validate_branch('project','main')['planned_branch'],'main')
        for branch in ('-bad','../bad','refs/heads/main','main\nother','missing'):
            with self.assertRaises(g.GitWorkspaceError):self.git.validate_branch('project',branch)

from unittest import mock
