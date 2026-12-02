#!/usr/bin/env python3
import importlib.util
import io
import struct
import tempfile
import unittest
from pathlib import Path
spec = importlib.util.spec_from_file_location("verify", Path(__file__).with_name("verify-toolchain.py"))
v = importlib.util.module_from_spec(spec)
spec.loader.exec_module(v)

def binary(platform=2, cpu=v.ARM64, kind=v.MH_OBJECT):
    commands = b"" if platform is None else struct.pack("<6I", 0x32, 24, platform, 0x100000, 0x100000, 0)
    return struct.pack("<8I", 0xFEEDFACF, cpu, 0, kind, bool(commands), len(commands), 0, 0) + commands

def member(name, data):
    header = f"{name:<16}{0:<12}{0:<6}{0:<6}{644:<8}{len(data):<10}" .encode("ascii") + b"\x60\n"
    return header + data + (b"\n" if len(data) % 2 else b"")

class VerificationTests(unittest.TestCase):
    def check(self, data, kind=v.MH_OBJECT, untagged=False):
        return v.macho(io.BytesIO(data), 0, len(data), kind, untagged)
    def archive(self, *members):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "llvm.a"
            p.write_bytes(b"!<arch>\n" + b"".join(members))
            return v.check_archive(p)
    def test_ios_object(self):
        self.assertTrue(self.check(binary()))
    def test_macos_and_simulator_rejected(self):
        for platform in (1, 7):
            with self.assertRaises(ValueError):
                self.check(binary(platform))
    def test_wrong_cpu_rejected(self):
        with self.assertRaises(ValueError):
            self.check(binary(cpu=0x01000007))
    def test_wrong_file_type_rejected(self):
        with self.assertRaises(ValueError):
            self.check(binary(kind=v.MH_DYLIB))
    def test_missing_platform(self):
        self.assertFalse(self.check(binary(None), untagged=True))
        with self.assertRaises(ValueError):
            self.check(binary(None))
    def test_truncated_load_commands(self):
        with self.assertRaises(ValueError):
            self.check(binary()[:-1])
    def test_archive_members_and_bitcode(self):
        counts = self.archive(member("a.o", binary()), member("b.o", binary(None)), member("c.bc", b"BC\xc0\xde"))
        self.assertEqual(counts, {"ios_objects": 1, "untagged_arm64_objects": 1, "bitcode_members": 1})
    def test_archive_wrong_platform(self):
        with self.assertRaises(ValueError):
            self.archive(member("ok.o", binary()), member("bad.o", binary(1)))
    def test_bsd_extended_name(self):
        name = b"long-object-name.o\0\0"
        self.assertEqual(self.archive(member(f"#1/{len(name)}", name + binary()))["ios_objects"], 1)
    def test_truncated_archive(self):
        with self.assertRaises(ValueError):
            self.archive(member("a.o", binary())[:-2])
    def test_no_tagged_objects(self):
        with self.assertRaises(ValueError):
            self.archive(member("a.o", binary(None)))

if __name__ == "__main__":
    unittest.main()
