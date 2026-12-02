import importlib.util
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location("services", Path(__file__).with_name("language-services.py"))
s = importlib.util.module_from_spec(spec)
spec.loader.exec_module(s)

class ServicesTests(unittest.TestCase):
    def setUp(self):
        self.preset = Path(__file__).with_name("swift-ios-toolchain-presets.ini").read_text()
    def test_off(self):
        self.assertEqual(s.configure(self.preset, "off"), self.preset)
    def test_sourcekit(self):
        out = s.configure(self.preset, "sourcekit")
        self.assertIn("-DSWIFT_BUILD_SOURCEKIT:BOOL=TRUE", out)
        self.assertIn("-DSWIFT_ENABLE_DISPATCH:BOOL=TRUE", out)
        self.assertIn("-DCLANG_ENABLE_CLANGD:BOOL=OFF", out)
    def test_clangd(self):
        out = s.configure(self.preset, "clangd")
        self.assertIn("-DCLANG_ENABLE_CLANGD:BOOL=ON", out)
        self.assertNotIn("skip-build-clang-tools-extra", out)
        self.assertIn(";lld;clangd\n", out)
        self.assertIn("-DCLANGD_BUILD_XPC:BOOL=OFF", out)
        self.assertIn("-DCLANGD_ENABLE_REMOTE:BOOL=OFF", out)
        self.assertIn("-DSWIFT_BUILD_SOURCEKIT:BOOL=FALSE", out)
    def test_both(self):
        out = s.configure(self.preset, "both")
        self.assertIn("-DSWIFT_BUILD_SOURCEKIT:BOOL=TRUE", out)
        self.assertIn("-DCLANG_ENABLE_CLANGD:BOOL=ON", out)
    def test_drift(self):
        with self.assertRaises(ValueError):
            s.configure(self.preset.replace("-DCLANG_ENABLE_CLANGD:BOOL=OFF", ""), "clangd")
    def test_unknown(self):
        with self.assertRaises(ValueError):
            s.configure(self.preset, "unknown")
    def test_missing_sourcekit(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError):
                s.unique_sourcekit(Path(d))
    def test_framework(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "sourcekitdInProc.framework/sourcekitdInProc"
            p.parent.mkdir()
            p.touch()
            self.assertEqual(s.unique_sourcekit(Path(d)), p.resolve())
    def test_ambiguous_sourcekit(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            for name in ("a", "b"):
                path = p / name / "libsourcekitdInProc.dylib"
                path.parent.mkdir()
                path.touch()
            with self.assertRaises(ValueError):
                s.unique_sourcekit(p)
    def test_off_inventory(self):
        self.assertEqual(s.inventory(Path("/nonexistent"), "off"), {})

if __name__ == "__main__":
    unittest.main()
