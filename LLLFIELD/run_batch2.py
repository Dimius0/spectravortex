# run_batch2.py
import json, subprocess, sys
ops = [["remember",  {"charges": [[1.0, 32, 32], [-1.0, 20, 20]]}],
       ["potential", {"charges": [[1.0, 32, 32], [-1.0, 20, 20]], "seed": 7}],
       ["potential", {"charges": [[1.0, 32, 32], [-1.0, 20, 20]], "seed": 42}],
       ["loop",      {"charges": [[1.0, 32, 32], [-1.0, 20, 20]]}]]
p = subprocess.run([sys.executable, "vmmp_tools.py", json.dumps(ops)],
                   capture_output=True, text=True)
print(p.stdout)
if p.stderr: print("STDERR:", p.stderr)