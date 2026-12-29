"""Owner-root Git Planner. No source inspection, branch switching or remote access."""
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess

class GitWorkspaceError(ValueError):
    pass

MAX_BRANCHES = 128
MAX_OUTPUT = 1024 * 1024
TIMEOUT = 5
# Use a fixed system search path, not caller PATH or GIT_* environment.
GIT_PATH = "/usr/local/bin:/usr/bin:/bin"
BRANCH = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.\-/]{0,254}")

def _branch(value):
    if (type(value) is not str or not BRANCH.fullmatch(value) or
        value.startswith("refs/") or ".." in value or "//" in value or
        value.endswith((".", "/", ".lock")) or
        any(part.startswith(".") or part.endswith(".lock") for part in value.split("/"))):
        raise GitWorkspaceError("unsupported local branch name")
    return value

def _directory(path):
    try:
        info = path.lstat()
    except OSError:
        raise GitWorkspaceError("existing workspace directory required") from None
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
        raise GitWorkspaceError("owner-controlled directory required")
    return path

def _git_marker(path):
    marker = path / ".git"
    try:
        info = marker.lstat()
    except FileNotFoundError:
        return None
    except OSError:
        raise GitWorkspaceError("Git metadata unavailable") from None
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
        raise GitWorkspaceError("linked or unsupported Git metadata")
    return marker

class GitWorkspace:
    def __init__(self, root):
        self.root = Path(os.path.abspath(os.fspath(root)))
        _directory(self.root)
        # Reject symlinks on every root component, not just the last.
        if self.root.resolve(strict=True) != self.root:
            raise GitWorkspaceError("workspace root must not contain symlinks")
        self.git = shutil.which("git", path=GIT_PATH)
        if not self.git:
            raise GitWorkspaceError("system Git unavailable")

    def _selected(self, relative):
        if (type(relative) is not str or not relative or len(relative.encode("utf-8",errors="replace")) > 1024
            or "\\" in relative or any(ord(c)<32 or ord(c)==127 for c in relative)):
            raise GitWorkspaceError("relative workspace folder required")
        raw = relative.split("/")
        if any(p in ("", ".", "..") for p in raw) or PurePosixPath(relative).is_absolute():
            raise GitWorkspaceError("relative workspace folder required")
        if self.root.resolve(strict=True) != self.root:
            raise GitWorkspaceError("workspace root changed")
        path = _directory(self.root)
        for part in raw:
            path = _directory(path / part)
        if path.resolve(strict=True) != path:
            raise GitWorkspaceError("workspace symlinks are not supported")
        return path

    def _parent_repo(self, path):
        # The explicitly configured root is the discovery boundary.
        for parent in path.parents:
            if _git_marker(parent) is not None:
                raise GitWorkspaceError("selected folder is inside another repository")
            if parent == self.root:
                break

    @staticmethod
    def _metadata(marker):
        # Ref/HEAD symlinks could otherwise point outside the selected repository.
        # No file contents are opened by this guard.
        for name in ("HEAD", "config", "packed-refs", "refs", "commondir", "gitdir"):
            item = marker / name
            try:
                info = item.lstat()
            except FileNotFoundError:
                continue
            if stat.S_ISLNK(info.st_mode) or info.st_uid != os.getuid() or name in ("commondir", "gitdir"):
                raise GitWorkspaceError("unsupported linked Git metadata")
            if name != "refs" and not stat.S_ISREG(info.st_mode):
                raise GitWorkspaceError("unsupported Git metadata type")
        refs = marker / "refs"
        if refs.exists():
            count = 0
            for base, dirs, files in os.walk(refs, followlinks=False):
                for name in dirs + files:
                    count += 1
                    if count > 8192:
                        raise GitWorkspaceError("Git reference inventory exceeds bound")
                    info = (Path(base) / name).lstat()
                    if info.st_uid != os.getuid() or not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
                        raise GitWorkspaceError("unsupported linked Git reference")

    def _run(self, selected, args, *, allowed=(0,), existing=True):
        env = {"PATH":GIT_PATH,"HOME":"/nonexistent","XDG_CONFIG_HOME":"/nonexistent",
               "GIT_CONFIG_NOSYSTEM":"1","GIT_CONFIG_SYSTEM":"/dev/null","GIT_CONFIG_GLOBAL":"/dev/null",
               "GIT_TERMINAL_PROMPT":"0","GIT_OPTIONAL_LOCKS":"0","GIT_NO_LAZY_FETCH":"1",
               "GIT_PROTOCOL_FROM_USER":"0","GIT_PAGER":"cat","LC_ALL":"C.UTF-8"}
        git = [self.git,"-c","core.hooksPath=/dev/null","-c","protocol.allow=never",
               "-c","core.fsmonitor=false","-c","credential.helper=","-c","core.pager=cat",
               "-c","init.templateDir=","-C",str(selected)]
        if existing:
            git += ["--git-dir="+str(selected/".git"),"--work-tree="+str(selected)]
        try:
            process = subprocess.run(git+list(args), env=env, stdin=subprocess.DEVNULL,
                                     capture_output=True, timeout=TIMEOUT, check=False)
        except (OSError,subprocess.TimeoutExpired):
            raise GitWorkspaceError("Git metadata command unavailable") from None
        if process.returncode not in allowed or len(process.stdout)>MAX_OUTPUT or len(process.stderr)>MAX_OUTPUT:
            raise GitWorkspaceError("Git metadata command failed")
        try:
            output = process.stdout.decode("utf-8").strip("\n")
        except UnicodeError:
            raise GitWorkspaceError("unsupported Git metadata encoding") from None
        return process.returncode, output

    def detect(self, path):
        selected = self._selected(path)
        marker = _git_marker(selected)
        if marker is None:
            self._parent_repo(selected)
            return {"path":path,"is_git":False,"branch":None,"head_state":"not_git","branches":[]}
        self._metadata(marker)
        # Read-only ref commands; use full refs/heads paths so tags cannot be mistaken for branches.
        code, current = self._run(selected, ["symbolic-ref","--quiet","HEAD"],allowed=(0,1))
        _, listed = self._run(selected, ["for-each-ref","--count="+str(MAX_BRANCHES+1),
                                        "--format=%(refname)","refs/heads/"])
        refs = listed.splitlines() if listed else []
        if len(refs)>MAX_BRANCHES or any(not ref.startswith("refs/heads/") for ref in refs):
            raise GitWorkspaceError("local branch inventory exceeds bound")
        branches = [_branch(ref[len("refs/heads/"):]) for ref in refs]
        if code == 1:
            branch, state = None, "detached"
        else:
            if not current.startswith("refs/heads/"):
                raise GitWorkspaceError("HEAD does not reference a local branch")
            branch = _branch(current[len("refs/heads/"):])
            state = "branch" if branch in branches else "unborn"
        return {"path":path,"is_git":True,"branch":branch,"head_state":state,"branches":branches}

    def init(self, path):
        selected = self._selected(path)
        if _git_marker(selected) is not None:
            raise GitWorkspaceError("selected folder is already a Git repository")
        self._parent_repo(selected)
        # An empty template avoids importing default hooks/config. No remote
        # is configured, no source files are inspected or staged.
        try:
            (selected / ".git").mkdir(mode=0o700, exist_ok=False)
        except OSError:
            raise GitWorkspaceError("could not exclusively create Git metadata") from None
        self._run(selected, ["init","--quiet","--initial-branch=main","--template="])
        result = self.detect(path)
        if result["head_state"] != "unborn" or result["branch"] != "main":
            raise GitWorkspaceError("unexpected initialized repository state")
        return result

    def validate_branch(self, path, branch):
        result = self.detect(path)
        if not result["is_git"]:
            raise GitWorkspaceError("Git repository required for branch planning")
        if branch is not None:
            branch = _branch(branch)
            if branch not in result["branches"] and not (result["head_state"]=="unborn" and branch==result["branch"]):
                raise GitWorkspaceError("planned branch must be an existing local branch")
        return {**result,"planned_branch":branch}
