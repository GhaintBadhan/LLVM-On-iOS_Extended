#!/usr/bin/env python3
import importlib.util
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location("profiles", Path(__file__).with_name("backend-profile.py"))
p = importlib.util.module_from_spec(spec)
spec.loader.exec_module(p)

class ProfileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.preset = "release\nhost-target=macosx-arm64\n"
    def caches(self, targets):
        for host in p.HOSTS:
            path = self.root / host
            path.mkdir(exist_ok=True)
            (path / "CMakeCache.txt").write_text("LLVM_TARGETS_TO_BUILD:STRING=" + targets + "\n")
    def test_baseline(self):
        self.assertIn("llvm-targets-to-build=" + p.BASELINE, p.select_preset(self.preset, "baseline"))
    def test_apple_arm64(self):
        self.assertEqual(p.select_preset(self.preset, "apple-arm64"),
                         "release\nllvm-targets-to-build=AArch64\nhost-target=macosx-arm64\n")
    def test_unknown(self):
        with self.assertRaises(ValueError):
            p.select_preset(self.preset, "unknown")
    def test_existing_option(self):
        for flag in ("llvm-targets-to-build=X86", "    -DLLVM_TARGETS_TO_BUILD:STRING=X86"):
            with self.assertRaises(ValueError):
                p.select_preset(self.preset + flag + "\n", "apple-arm64")
    def test_resume(self):
        first = p.configure(self.root, self.preset, "baseline")
        original = first.read_bytes()
        self.assertEqual(p.configure(self.root, self.preset, "baseline").read_bytes(), original)
    def test_cross_profile_rejected(self):
        p.configure(self.root, self.preset, "baseline")
        with self.assertRaises(ValueError):
            p.configure(self.root, self.preset, "apple-arm64")
    def test_changed_preset_rejected(self):
        p.configure(self.root, self.preset, "baseline")
        with self.assertRaises(ValueError):
            p.configure(self.root, self.preset + "extra\n", "baseline")
    def test_untracked_cache_rejected(self):
        self.caches(p.BASELINE)
        with self.assertRaises(ValueError):
            p.configure(self.root, self.preset, "apple-arm64")
    def test_actual_cache(self):
        p.configure(self.root, self.preset, "apple-arm64")
        self.caches("AArch64")
        self.assertEqual(p.inventory(self.root, "apple-arm64"), {host: ["AArch64"] for host in p.HOSTS})
    def test_unexpected_backend_rejected(self):
        p.configure(self.root, self.preset, "apple-arm64")
        self.caches("AArch64;X86")
        with self.assertRaises(ValueError):
            p.inventory(self.root, "apple-arm64")
    def test_duplicate_cache_entry_rejected(self):
        p.configure(self.root, self.preset, "apple-arm64")
        self.caches("AArch64")
        (self.root / p.HOSTS[0] / "CMakeCache.txt").write_text("LLVM_TARGETS_TO_BUILD:STRING=AArch64\nLLVM_TARGETS_TO_BUILD:STRING=X86\n")
        with self.assertRaises(ValueError):
            p.inventory(self.root, "apple-arm64")

if __name__ == "__main__":
    unittest.main()
