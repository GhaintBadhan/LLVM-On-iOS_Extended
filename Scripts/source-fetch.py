#!/usr/bin/env python3
"""Fetch the reviewed compiler sources, with step-local GitHub authentication.

Public anonymous access is preferred. When it fails, use the workflow token
only for HTTPS GitHub requests, via process environment rather than Git config
files or clone URLs. No token is written to the checkpoint workspace.
"""
import argparse
import base64
import os
from pathlib import Path
import subprocess
from unittest import mock

URL = "https://github.com/swiftlang/swift.git"

def auth_environment(env, token):
    result = dict(env)
    index = int(result.get("GIT_CONFIG_COUNT", "0"))
    header = "AUTHORIZATION: basic " + base64.b64encode(
        ("x-access-token:" + token).encode()).decode()
    result["GIT_CONFIG_COUNT"] = str(index + 1)
    result[f"GIT_CONFIG_KEY_{index}"] = "http.https://github.com/.extraheader"
    result[f"GIT_CONFIG_VALUE_{index}"] = header
    return result, header

def fetch(workspace, tag, original_env):
    env = dict(original_env)
    token = env.pop("SOURCE_FETCH_TOKEN", "")
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["SWIFT_BRANCH"] = tag
    probe = ["git", "ls-remote", "--exit-code", "--refs", URL, "refs/tags/" + tag]
    def accessible(e):
        return subprocess.run(probe, env=e, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=60).returncode == 0
    if accessible(env):
        print("Reviewed Swift tag reachable through anonymous HTTPS.", flush=True)
    else:
        if not token:
            raise RuntimeError("Anonymous source access failed and no workflow token was supplied")
        env, header = auth_environment(env, token)
        # GitHub masks the original token; mask its derived authorization value too.
        if original_env.get("GITHUB_ACTIONS") == "true":
            print("::add-mask::" + header, flush=True)
            print("::add-mask::" + header.split()[-1], flush=True)
        print("Anonymous source access failed; checking step-local GitHub authentication.", flush=True)
        if not accessible(env):
            raise RuntimeError("GitHub source access failed with both anonymous HTTPS and the workflow token; check upstream access and runner network")
        print("Reviewed Swift tag reachable with step-local authentication.", flush=True)
    # Existing make target still verifies the pinned Swift and LLVM commits.
    subprocess.run(["make","-C",str(workspace),"swift"], env=env, check=True)

def test():
    base={"SOURCE_FETCH_TOKEN":"fixture-token","GIT_CONFIG_COUNT":"1",
          "GIT_CONFIG_KEY_0":"protocol.version","GIT_CONFIG_VALUE_0":"2"}
    with mock.patch("subprocess.run") as run:
        run.side_effect=[mock.Mock(returncode=0),mock.Mock(returncode=0)]
        fetch(Path("/fixture"),"swift-6.4.0-RELEASE",base)
        env=run.call_args.kwargs["env"]
        assert "SOURCE_FETCH_TOKEN" not in env and env["GIT_CONFIG_COUNT"]=="1"
    with mock.patch("subprocess.run") as run:
        run.side_effect=[mock.Mock(returncode=128),mock.Mock(returncode=0),mock.Mock(returncode=0)]
        fetch(Path("/fixture"),"swift-6.4.0-RELEASE",base)
        env=run.call_args.kwargs["env"]
        assert env["GIT_CONFIG_COUNT"]=="2" and env["GIT_CONFIG_KEY_1"]=="http.https://github.com/.extraheader"
        assert "SOURCE_FETCH_TOKEN" not in env and "fixture-token" not in str(run.call_args.args)
        assert base["GIT_CONFIG_COUNT"]=="1"
    with mock.patch("subprocess.run") as run:
        run.side_effect=[mock.Mock(returncode=128),mock.Mock(returncode=128)]
        try: fetch(Path("/fixture"),"swift-6.4.0-RELEASE",base)
        except RuntimeError: pass
        else: raise AssertionError("Fetch continued after denied access")
        assert run.call_count==2
    print("Anonymous, scoped-auth fallback and denied-access fixtures passed.")

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--workspace",type=Path)
    p.add_argument("--tag",default="swift-6.4.0-RELEASE",choices=("swift-6.4.0-RELEASE","swift-6.4.2-RELEASE","swift-6.4.3-RELEASE"))
    p.add_argument("--test",action="store_true")
    a=p.parse_args()
    if a.test: test()
    else:
        if a.workspace is None: p.error("--workspace required")
        try: fetch(a.workspace,a.tag,os.environ)
        except (RuntimeError,ValueError,OSError,subprocess.SubprocessError) as e: p.exit(1,f"Compiler source fetch failed: {e}\n")
if __name__=="__main__": main()
