#!/usr/bin/env python3
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location("release", Path(__file__).with_name("release-manifest.py"))
r = importlib.util.module_from_spec(spec)
spec.loader.exec_module(r)

class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.commit = "a" * 40
        self.tag = "toolchain-" + self.commit[:12] + "-123-1"
        self.repo = "owner/repo"
        (self.root / "verification-report.json").write_text(json.dumps({
            "status": r.REPORT_STATUS, "device_execution": "not tested", "full_nyxian_abi": "not tested"}))
        (self.root / "toolchain.tar.gz.part-aaa").write_bytes(b"part one")
        (self.root / "toolchain.tar.gz.part-aab").write_bytes(b"part two")
        self.data = {"schema": 1, "kind": "completed-toolchain-candidate", "tag": self.tag,
                     "commit": self.commit, "repository": self.repo, "host_platform": "iphoneos",
                     "architecture": "arm64", "verification": r.REPORT_STATUS, "production_approved": False,
                     "assets": [r.record(self.root / "verification-report.json")] +
                               [r.record(p) for p in r.parts(self.root)]}
    def write(self):
        p = self.root / "manifest.json"
        p.write_text(json.dumps(self.data))
        return r.digest(p)
    def verify(self, pin=None, commit=None):
        actual = self.write()
        r.verify(self.root, pin if pin is not None else actual, self.tag, self.repo, commit or self.commit)
    def test_valid(self):
        self.verify()
    def test_corrupt_asset(self):
        (self.root / "toolchain.tar.gz.part-aaa").write_bytes(b"modified")
        with self.assertRaises(ValueError):
            self.verify()
    def test_manifest_pin(self):
        with self.assertRaises(ValueError):
            self.verify("b" * 64)
    def test_wrong_revision(self):
        with self.assertRaises(ValueError):
            self.verify(commit="b" * 40)
    def test_wrong_platform(self):
        self.data["host_platform"] = "macos"
        with self.assertRaises(ValueError):
            self.verify()
    def test_path_traversal(self):
        self.data["assets"][1]["name"] = "../bad"
        with self.assertRaises(ValueError):
            self.verify()
    def test_missing_part(self):
        del self.data["assets"][1]
        with self.assertRaises(ValueError):
            self.verify()
    def test_duplicate_part(self):
        self.data["assets"].append(self.data["assets"][-1])
        with self.assertRaises(ValueError):
            self.verify()
    def test_checkpoint_not_release(self):
        self.data["kind"] = "checkpoint"
        with self.assertRaises(ValueError):
            self.verify()
    def test_production_claim_rejected(self):
        self.data["production_approved"] = True
        with self.assertRaises(ValueError):
            self.verify()

if __name__ == "__main__":
    unittest.main()
