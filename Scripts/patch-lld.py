#!/usr/bin/env python3
"""Apply the inherited Mach-O compatibility patch once; fail on unexpected source."""
import re
import sys
from pathlib import Path

path = Path(sys.argv[1])
source = path.read_text()
sentinel = "/* NYXIAN: allow the existing Mach-O linker path"
legacy = "/* NYXIAN: apple lies, lld works fine for MachO"
pattern = re.compile(r"(// Swift LLVM fork downstream change start\n)(.*?)(// Swift LLVM fork downstream change end\n)", re.S)
matches = list(pattern.finditer(source))
if len(matches) != 1:
    raise SystemExit(f"Expected one LLD compatibility block in {path}, found {len(matches)}")
match = matches[0]
if sentinel in match.group(2) or legacy in match.group(2):
    print("LLD compatibility patch already applied")
else:
    updated = source[:match.start()] + match.group(1) + sentinel + "\n" + match.group(2) + "*/\n" + match.group(3) + source[match.end():]
    path.write_text(updated)
    print("LLD compatibility patch applied")
