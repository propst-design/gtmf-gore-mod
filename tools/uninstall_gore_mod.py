"""Cleanly remove data\\addons\\gore_mod from data/paths.cfgpack (preserving all other addons)."""
import os, sys, shutil, subprocess
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'tiger2_mod', 'tools'))
from azcf import parse_azcf, write_azcf

out = subprocess.check_output(['tasklist', '/FI', 'IMAGENAME eq starter_x64.exe', '/NH'], text=True, stderr=subprocess.DEVNULL)
if 'starter_x64.exe' in out.lower():
    raise RuntimeError('starter_x64.exe is running! Close the game before uninstalling.')

paths_fp = os.path.join(ROOT, 'data', 'paths.cfgpack')
doc = parse_azcf(open(paths_fp, 'rb').read())
objman = doc['blocks'][1]
objman['rows'] = [r for r in objman['rows'] if r[0] != 'data\\addons\\gore_mod']
blob = write_azcf(doc)
parse_azcf(blob)  # round-trip verify before swap
tmp = paths_fp + '.tmp'
with open(tmp, 'wb') as f:
    f.write(blob)
    f.flush()
    os.fsync(f.fileno())
os.replace(tmp, paths_fp)

mod_dir = os.path.join(ROOT, 'data', 'addons', 'gore_mod')
if os.path.exists(mod_dir):
    shutil.rmtree(mod_dir)
print("gore_mod cleanly uninstalled (other addons preserved).")
