"""Cleanly remove data\\addons\\gore_mod from data/paths.cfgpack (preserving tiger2 and all other addons)."""
import os, sys, shutil
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'tiger2_mod', 'tools'))
from azcf import parse_azcf, write_azcf

paths_fp = os.path.join(ROOT, 'data', 'paths.cfgpack')
doc = parse_azcf(open(paths_fp, 'rb').read())
objman = doc['blocks'][1]
objman['rows'] = [r for r in objman['rows'] if r[0] != 'data\\addons\\gore_mod']
with open(paths_fp, 'wb') as out:
    out.write(write_azcf(doc))

mod_dir = os.path.join(ROOT, 'data', 'addons', 'gore_mod')
if os.path.exists(mod_dir):
    shutil.rmtree(mod_dir)
print("gore_mod cleanly uninstalled (other addons preserved).")
