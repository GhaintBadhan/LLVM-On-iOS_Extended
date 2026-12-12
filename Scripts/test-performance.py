import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile

scripts = Path(__file__).resolve().parent
compare = runpy.run_path(str(scripts/"compare-performance.py"))["main"]
with tempfile.TemporaryDirectory() as d:
    root = Path(d)
    a, b = root/"original", root/"extended"
    for folder in (a, b):
        folder.mkdir()
        (folder/"result.txt").write_text("complete")
    for result, code in (("complete", 0), ("ready", 0), ("checkpoint", 0), ("failed", 7)):
        output = root / "step-output"
        command = [sys.executable, "-c", "import os,sys; open(os.environ['GITHUB_OUTPUT'],'w').write(sys.argv[1]); sys.exit(int(sys.argv[2]))",
                   result, str(code)]
        for metrics, summary in ((root, root/"summary"), (root/"report", root)):
            output.unlink(missing_ok=True)
            proc = subprocess.run([sys.executable, str(scripts/"measure-build.py"), str(metrics), d, *command],
                                  env=dict(os.environ, GITHUB_STEP_SUMMARY=str(summary), GITHUB_OUTPUT=str(output)),
                                  capture_output=True, text=True)
            assert proc.returncode == code and output.read_text() == result and "::warning::" in proc.stdout
    for code in (7, 0):
        process = subprocess.run([sys.executable, str(scripts/"measure-build.py"), str(root/"test.json"),
                                  d, sys.executable, "-c", f"import time; time.sleep(.1); exit({code})"],
                                 env={k:v for k,v in os.environ.items() if k!="GITHUB_STEP_SUMMARY"})
        data = json.loads((root/"test.json").read_text())
        assert process.returncode == data["exit_code"] == code and data["wall_seconds"] >= .09
    for folder in (a, b):
        data.update(cpu="mock", memory="mock", xcode="mock", sdk="mock", framework_allocated_bytes=1024,
                    sampled_tree_rss_bytes=1024, child_cpu_seconds=1,
                    environment=dict(ImageVersion="1",RUNNER_IMAGE="mock",GITHUB_RUN_ID="1"))
        (folder/"metrics.json").write_text(json.dumps(data))
    compare(a,b)
    for change in ({"cpu":"other"}, {"exit_code":1}):
        (b/"metrics.json").write_text(json.dumps(dict(data,**change)))
        try:
            compare(a,b)
        except ValueError:
            pass
        else:
            raise AssertionError("Invalid comparison accepted")
    source = root/"test.c"
    source.write_text('''#include "device-benchmark.h"
static int prep(void *p,unsigned i) {return 0;}
static int run(void *p,unsigned i) {
    struct timespec delay={0,1000000};
    return nanosleep(&delay,NULL);
}
int main(void) {return measure_ios_compiler(stdout,NULL,prep,run);}
''')
    subprocess.run(["cc", "-I", str(scripts), str(source), "-o", str(root/"test")],check=True)
    with (root/"sample.csv").open("w") as out:
        subprocess.run([str(root/"test")],stdout=out,check=True)
    compare(root/"sample.csv",root/"sample.csv")
print("Synthetic performance fixtures passed, no toolchain results")
