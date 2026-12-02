#!/usr/bin/env python3
import importlib.util
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

spec = importlib.util.spec_from_file_location("fixes", Path(__file__).with_name("apply-compiler-fixes.py"))
fixes = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixes)

class CompilerFixTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        for name, data in {fixes.BAREMETAL: fixes.BARE_OLD, fixes.EXTERNAL: fixes.LTO_OLD,
                           **{name: "\n".join(old for old, new in pairs) for name, pairs in fixes.RUNTIME.items()}}.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(data + "\n")
    def snapshot(self):
        return {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
    def test_legacy_is_idempotent_and_preserves_floors(self):
        initial = self.snapshot()
        fixes.apply(self.root)
        self.assertIn(fixes.BARE_NEW, (self.root / fixes.BAREMETAL).read_text())
        self.assertIn(fixes.LTO_NEW, (self.root / fixes.EXTERNAL).read_text())
        for name in fixes.RUNTIME:
            self.assertEqual(initial[Path(name)], (self.root / name).read_bytes())
        once = self.snapshot()
        fixes.apply(self.root)
        self.assertEqual(once, self.snapshot())
    def test_modern_is_idempotent_and_changes_only_expected_floors(self):
        fixes.apply(self.root, True)
        for name, pairs in fixes.RUNTIME.items():
            data = (self.root / name).read_text()
            for old, new in pairs:
                self.assertNotIn(old, data)
                self.assertIn(new, data)
        once = self.snapshot()
        fixes.apply(self.root, True)
        self.assertEqual(once, self.snapshot())
    def test_drift_fails_before_writes(self):
        (self.root / fixes.CONFIG).write_text("unexpected source\n")
        before = self.snapshot()
        with self.assertRaises(ValueError):
            fixes.apply(self.root)
        self.assertEqual(before, self.snapshot())
    def test_duplicate_anchor_rejected(self):
        (self.root / fixes.BAREMETAL).write_text((fixes.BARE_OLD + "\n") * 2)
        before = self.snapshot()
        with self.assertRaises(ValueError):
            fixes.apply(self.root)
        self.assertEqual(before, self.snapshot())
    def test_modern_to_legacy_requires_clean_sources(self):
        fixes.apply(self.root, True)
        before = self.snapshot()
        with self.assertRaises(ValueError):
            fixes.apply(self.root)
        self.assertEqual(before, self.snapshot())

if __name__ == "__main__":
    unittest.main()
