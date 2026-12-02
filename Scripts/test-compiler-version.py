#!/usr/bin/env python3
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("versions", Path(__file__).with_name("compiler-version.py"))
v = importlib.util.module_from_spec(spec)
spec.loader.exec_module(v)

class Versions(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.tag = "swift-6.4.3-RELEASE"
        self.lock = v.entry(self.tag)
        path = self.root / "llvm-project/cmake/Modules/LLVMVersion.cmake"
        path.parent.mkdir(parents=True)
        path.write_text("set(LLVM_VERSION_MAJOR 21)\nset(LLVM_VERSION_MINOR 1)\nset(LLVM_VERSION_PATCH 6)\n")
    def test_baseline(self):
        self.assertEqual(v.entry("swift-6.4.0-RELEASE")["llvm_version"], "21.1.6")
    def test_candidate(self):
        self.assertEqual(self.lock["llvm_version"], "21.1.6")
    def test_unknown_tag(self):
        with self.assertRaises(ValueError):
            v.entry("main")
    def test_matching_pair(self):
        with patch.object(v.subprocess, "check_output", side_effect=[self.lock["swift"], self.lock["llvm-project"]]):
            self.assertEqual(v.check(self.tag, self.root), self.lock)
    def test_mismatched_llvm(self):
        with patch.object(v.subprocess, "check_output", side_effect=[self.lock["swift"], "0" * 40]):
            with self.assertRaises(ValueError):
                v.check(self.tag, self.root)
    def test_mismatched_swift(self):
        with patch.object(v.subprocess, "check_output", return_value="0" * 40):
            with self.assertRaises(ValueError):
                v.check(self.tag, self.root)
    def test_llvm_version_mismatch(self):
        (self.root / "llvm-project/cmake/Modules/LLVMVersion.cmake").write_text("set(LLVM_VERSION_MAJOR 23)\nset(LLVM_VERSION_MINOR 1)\nset(LLVM_VERSION_PATCH 7)\n")
        with patch.object(v.subprocess, "check_output", side_effect=[self.lock["swift"], self.lock["llvm-project"]]):
            with self.assertRaises(ValueError):
                v.check(self.tag, self.root)
    def test_stamp_resume(self):
        v.stamp(self.tag, self.root)
        v.stamp(self.tag, self.root)
    def test_stamp_cross_version(self):
        v.stamp(self.tag, self.root)
        with self.assertRaises(ValueError):
            v.stamp("swift-6.4.0-RELEASE", self.root)
    def test_untracked_cache(self):
        cache = self.root / "llvm-iphoneos-arm64/CMakeCache.txt"
        cache.parent.mkdir()
        cache.touch()
        with self.assertRaises(ValueError):
            v.stamp(self.tag, self.root)

if __name__ == "__main__":
    unittest.main()
