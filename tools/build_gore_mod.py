"""Build standalone Grounded Blood & HE Gore addon (data/addons/gore_mod/) for Graviteam Tactics: Mius-Front.

Architecture:
  - Preserves ALL vanilla non-blood entries in tabs/parts and tabs/sfx (3-way AZCF auto-merge safe).
  - Zero overlap with tiger2 addon or any DLC configs.
  - 100% cosmetic / deterministic / co-op lockstep safe.

Usage:
  python gore_mod/tools/build_gore_mod.py              # Build, install to data/addons/gore_mod, and pack dist zip
  python gore_mod/tools/build_gore_mod.py --pack-only  # Build & pack dist/gtmf-gore-mod-vX.Y.Z.zip without touching data/

Trauma Escalation (matching adv_physic.codelib @0x0e44e0):
  1. Non-lethal wound       -> blood_sm (slot 0 ONLY, r9d=1): restrained dark arterial puff
  2. Wounded bleeding trail -> blood_drop: subtle dark coagulating drips along the ground
  3. Lethal small arms      -> blood_sm (all slots, r9d=-1): dark mist + modest ballistic droplets + tight ground splatter
  4. Lethal heavy kinetic   -> blood_big (MG/ATR/heavy shrapnel): heavier dark mist + fast arterial spray + streaks + directional splatter
  5. Corpse blood pool      -> blood_pool: slow-growing deep venous pool lasting full battle (3600s+), wet normal/spec
  6. Lethal HE / 155mm /    -> blood_expl (all 8 slots + '+' chaining):
     Direct Shell / Mine         - billowing crimson-black 3D aerosol cloud (blood_big)
                                 - dense arterial spray cloud (blood_expl_mist)
                                 - violent erupting blood fountain column (blood_expl_fan)
                                 - 52 high-velocity radial arcing blood droplets (blood_expl_spray, ADVP gravity)
                                 - 28 flying arterial streak clusters (blood_expl_streaks)
                                 - 22 tumbling dark meaty gore chunks (gore_expl_chunks, ADVP bouncing & settling)
                                 - 14 tattered blood-soaked uniform rags (gore_expl_rags, EDIR + ADVP)
                                 - layered massive blast core + wide crater-rim blood scatter (round_blood+round_blood_expl_ring)
"""
import argparse
import json
import os
import shutil
import struct
import subprocess
import sys
import zipfile

MOD_VERSION = 'v0.2.0'
MOD_VERSION_NUM = 200
MOD_AUTHOR = 'propst-design'
MOD_NAME = 'Grounded Blood & Heavy HE Gore Overhaul'

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'tiger2_mod', 'tools'))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from azp3 import crc_azp3_check, extract_by_name, write_azp3
from azcf import parse_azcf, write_azcf
from atf1 import png_to_atf1
import gen_textures

MOD_DIR = os.path.join(ROOT, 'data', 'addons', 'gore_mod')
STAGE_DIR = os.path.join(ROOT, 'gore_mod', 'work', 'stage')
DIST_DIR = os.path.join(ROOT, 'gore_mod', 'dist')
WORK_TEX = os.path.join(ROOT, 'gore_mod', 'work', 'tex')
WORK_DDS = os.path.join(ROOT, 'gore_mod', 'work', 'dds')
BACKUP_PATHS = os.path.join(ROOT, 'gore_mod', 'backup', 'paths.cfgpack.before_gore')
VANILLA_TABS = os.path.join(ROOT, 'data', 'common', 'shared', 'packed_data', 'tabs.flatdata')


def fourcc_u32(tag: str) -> int:
    b = tag.encode('ascii').ljust(4, b'\x00')[:4]
    return struct.unpack('<I', b)[0]


def upsert_row(rows: list, new_row: list):
    name = new_row[0]
    for i, r in enumerate(rows):
        if r[0] == name:
            rows[i] = new_row
            return
    rows.append(new_row)


def assert_game_not_running():
    """Refuse to mutate data/paths.cfgpack or live addons while starter_x64.exe holds file handles."""
    try:
        out = subprocess.check_output(
            ['tasklist', '/FI', 'IMAGENAME eq starter_x64.exe', '/NH'],
            text=True, stderr=subprocess.DEVNULL,
        )
        if 'starter_x64.exe' in out.lower():
            raise RuntimeError(
                'starter_x64.exe is currently running! Close the game before installing/uninstalling, '
                'or run with --pack-only to build the release zip safely.'
            )
    except FileNotFoundError:
        pass


def atomic_write_azcf(path: str, doc: dict):
    """Serialize, round-trip verify, and atomically swap an AZCF file."""
    blob = write_azcf(doc)
    parsed = parse_azcf(blob)
    assert parsed['name'] == doc['name'], 'AZCF round-trip doc name mismatch'
    assert len(parsed['blocks']) == len(doc['blocks']), 'AZCF round-trip block count mismatch'
    tmp_path = path + '.tmp'
    with open(tmp_path, 'wb') as f:
        f.write(blob)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp_path, path)


def build_desc_addpack() -> bytes:
    orig = parse_azcf(open(os.path.join(ROOT, 'data', 'addons', 'op_victory', 'desc.addpack'), 'rb').read())
    b1 = orig['blocks'][1]
    kv1 = []
    for k, ch, v in b1['kv']:
        if k == 'path':
            v = 'gore_mod'
        elif k == 'authors':
            v = MOD_AUTHOR
        elif k == 'version':
            v = MOD_VERSION_NUM
        kv1.append((k, ch, v))
    b1['kv'] = kv1
    orig['name'] = 'gore_mod_desc'
    orig['blocks'][2]['kv'] = [('desc', 's', MOD_NAME)]
    orig['blocks'][3]['kv'] = [('desc', 's', MOD_NAME)]
    return write_azcf(orig)


def build_parts_cfgpack() -> bytes:
    doc = parse_azcf(extract_by_name(VANILLA_TABS, 'parts', 'config', None))
    pgens = next(b for b in doc['blocks'] if b['name'] == 'pgens_desc')
    pdesc = next(b for b in doc['blocks'] if b['name'] == 'parts_desc')
    pdesc_wint = next(b for b in doc['blocks'] if b['name'] == 'parts_desc_wint')

    PAD = [0.002, 0.002, -0.004, -0.004]
    F4102 = [4, 1, 0, 2]

    # =========================================================================
    # 1. PARTICLE DEFINITIONS (parts_desc) — Summer / Autumn / Default
    # Schema: sssssuvvvvvaavfffuuuubffubf
    #   [2]  = real gos_misc.flatdata mesh (NEVER invent mesh names!)
    #   [26] = camera view-distance fade/cull factor (adv_render +0x1B0 @0x35698):
    #          <=0.0 (-1.0) = never culled; 0.07..0.83 = LOD cull range (higher = visible further!)
    # =========================================================================
    new_parts = [
        # --- Small-arms / non-lethal wound mist (restrained & crisp!) ---
        ['blood_sm', 'sh_smoke', 'sfx_01', 'gore_02_dift', 'gore_02_norsp', 5,
         [0.0, -2.2, 0.0, 0.0], [0.0, 0.0, 0.25, 0.25], PAD,
         [0.24, 0.24, 0.0, 0.0], [0.68, 0.68, 0.0, 0.0],
         [0xe8d8d8d8, 0, 0, 0], [0x00888888, 0xc0b0b0b0, 0, 0],
         [0.48, 0.0, 0.08, 0.45], 0.10, 1.0, 1.0, *F4102, False, 2.0, 40.0, fourcc_u32('ADV'), False, -1.0],

        # --- Heavy kinetic (MG / ATR / heavy shrapnel) mist ---
        ['blood_big_mist', 'sh_smoke', 'sfx_01', 'gore_02_dift', 'gore_02_norsp', 5,
         [0.0, -1.8, 0.0, 0.0], [0.0, 0.0, 0.25, 0.25], PAD,
         [0.36, 0.36, 0.0, 0.0], [1.25, 1.25, 0.0, 0.0],
         [0xf2e0e0e0, 0, 0, 0], [0x00808080, 0xd0b8b8b8, 0, 0],
         [0.65, 0.0, 0.08, 0.60], 0.12, 1.0, 2.0, *F4102, False, 2.2, 55.0, fourcc_u32('ADV'), False, -1.0],

        # --- 155mm HE / Blast billowing crimson-black 3D blood cloud (replaces vanilla blood_big) ---
        # Note: adv_game @0x0ac578 multiplies all blood_expl emitter sizes by expl_desc vec0.x (1.20x).
        ['blood_big', 'sh_smoke_3d', 'smoke', 'smoke_01_dift', 'smoke_01_norsp', 5,
         [0.0, -0.7, 0.0, 0.0], [0.0, 0.0, 0.0, 0.0], [0.0, 0.0, 0.0, 0.0],
         [0.45, 0.45, 0.0, 0.0], [2.60, 2.60, 0.0, 0.0],
         [0xf56e0808, 0, 0, 0], [0x003a0404, 0xd8520606, 0, 0],
         [1.65, 0.0, 0.12, 1.25], 0.14, 1.0, 4.0, *F4102, False, 2.5, 25.0, fourcc_u32('ADV'), True, -1.0],

        # --- 155mm HE dense arterial aerosol spray cloud ---
        ['blood_expl_mist', 'sh_smoke', 'sfx_01', 'gore_02_dift', 'gore_02_norsp', 5,
         [0.0, -1.4, 0.0, 0.0], [0.0, 0.75, 0.25, 0.25], PAD,
         [0.55, 0.55, 0.0, 0.0], [2.25, 2.25, 0.0, 0.0],
         [0xf5e8e8e8, 0, 0, 0], [0x00787878, 0xd4b8b8b8, 0, 0],
         [1.05, 0.0, 0.08, 0.85], 0.15, 1.0, 3.0, *F4102, False, 2.8, 90.0, fourcc_u32('ADV'), False, -1.0],

        # --- 155mm HE erupting arterial blood fountain (GBST column; effective ~3.7m tall at 1.20x) ---
        ['blood_expl_fan', 'sh_dirt', 'sfx_02', 'gore_02_dift', 'gore_02_norsp', 5,
         [0.0, -2.5, 0.0, 0.0], [0.0, 0.25, 0.25, 0.25], PAD,
         [0.85, 1.10, 0.0, 0.0], [2.20, 3.10, 0.0, 0.0],
         [0xffe0e0e0, 0, 0, 0], [0x00909090, 0xd8c0c0c0, 0, 0],
         [1.15, 0.0, 0.06, 0.55], 0.22, 1.0, 4.0, *F4102, False, 4.0, 0.0, fourcc_u32('ADV'), False, -1.0],

        # --- Ballistic blood droplets (ADVP gravity + ground bounce; vanilla c1=[0xff..., 0, 0, 0]) ---
        # f26 calibrated to vanilla ext_dirt_sm (0.30) .. ext_dirt (0.70) so spray stays visible at tactical zoom!
        ['blood_sm_droplet', 'sh_dirt_sm', 'sfx_01e', 'gore_02_dift', 'gore_02_norsp', 5,
         [0.0, -9.8, 0.0, 0.0], [0.0, 0.50, 0.125, 0.125], PAD,
         [0.026, 0.026, 0.0, 0.0], [0.022, 0.022, 0.0, 0.0],
         [0xffe8e8e8, 0, 0, 0], [0xffc0c0c0, 0, 0, 0],
         [1.6, 0.15, 0.35, 0.08], 0.20, 1.0, 4.0, *F4102, False, 0.0, 200.0, fourcc_u32('ADVP'), False, 0.35],

        ['blood_big_droplet', 'sh_dirt_sm', 'sfx_01e', 'gore_02_dift', 'gore_02_norsp', 5,
         [0.0, -9.8, 0.0, 0.0], [0.0, 0.50, 0.125, 0.125], PAD,
         [0.038, 0.038, 0.0, 0.0], [0.034, 0.034, 0.0, 0.0],
         [0xfff0f0f0, 0, 0, 0], [0xffc8c8c8, 0, 0, 0],
         [2.4, 0.18, 0.45, 0.10], 0.22, 1.0, 4.0, *F4102, False, 0.0, 240.0, fourcc_u32('ADVP'), False, 0.45],

        ['blood_expl_droplet', 'sh_dirt_sm', 'sfx_01e', 'gore_02_dift', 'gore_02_norsp', 5,
         [0.0, -9.8, 0.0, 0.0], [0.0, 0.50, 0.125, 0.125], PAD,
         [0.046, 0.046, 0.0, 0.0], [0.040, 0.040, 0.0, 0.0],
         [0xfff5f5f5, 0, 0, 0], [0xffd0d0d0, 0, 0, 0],
         [3.6, 0.20, 0.55, 0.12], 0.25, 1.0, 4.0, *F4102, False, 0.0, 280.0, fourcc_u32('ADVP'), False, 0.60],

        # --- High-velocity arterial streak clusters (matches vanilla sfx_01f/ADV wood_chip: c1[1]=0, f26>0) ---
        ['blood_streak', 'sh_dirt', 'sfx_01f', 'gore_02_dift', 'gore_02_norsp', 5,
         [0.0, -9.8, 0.0, 0.0], [0.50, 0.50, 0.125, 0.125], PAD,
         [0.09, 0.09, 0.0, 0.0], [0.15, 0.15, 0.0, 0.0],
         [0xffe8e8e8, 0, 0, 0], [0x00888888, 0, 0, 0],
         [1.4, 0.0, 0.25, 0.35], 0.18, 1.0, 4.0, *F4102, False, 0.0, 180.0, fourcc_u32('ADV'), False, 0.50],

        ['blood_expl_streak', 'sh_dirt', 'sfx_01f', 'gore_02_dift', 'gore_02_norsp', 5,
         [0.0, -9.8, 0.0, 0.0], [0.50, 0.50, 0.125, 0.125], PAD,
         [0.14, 0.14, 0.0, 0.0], [0.24, 0.24, 0.0, 0.0],
         [0xfff2f2f2, 0, 0, 0], [0x00888888, 0, 0, 0],
         [2.1, 0.0, 0.35, 0.45], 0.22, 1.0, 4.0, *F4102, False, 0.0, 220.0, fourcc_u32('ADV'), False, 0.65],

        # --- 155mm HE Tumbling Meaty Gore Chunks (ADVP: f26=0.75 matching vanilla ext_dirt 0.70, effective ~0.12m) ---
        ['gore_chunk', 'sh_dirt', 'sfx_01f', 'gore_02_dift', 'gore_02_norsp', 5,
         [0.0, -9.8, 0.0, 0.0], [0.0, 0.625, 0.125, 0.125], PAD,
         [0.10, 0.10, 0.0, 0.0], [0.10, 0.10, 0.0, 0.0],
         [0xfff0f0f0, 0, 0, 0], [0xffc8c8c8, 0, 0, 0],
         [20.0, 0.30, 0.60, 0.45], 0.25, 1.0, 4.0, *F4102, False, 0.0, 340.0, fourcc_u32('ADVP'), False, 0.75],

        # --- 155mm HE Shredded Blood-Soaked Uniform Cloth Rags (EDIR + ADVP, f26=0.75, effective ~0.18m) ---
        ['gore_rag', 'sh_dirt', 'sfx_01f', 'gore_02_dift', 'gore_02_norsp', 5,
         [0.0, -6.2, 0.0, 0.0], [0.50, 0.625, 0.125, 0.125], PAD,
         [0.15, 0.15, 0.0, 0.0], [0.15, 0.15, 0.0, 0.0],
         [0xfff0f0f0, 0, 0, 0], [0xffc0c0c0, 0, 0, 0],
         [16.0, 0.35, 0.80, 0.50], 0.20, 1.0, 4.0, *F4102, False, 0.0, 210.0, fourcc_u32('ADVP'), False, 0.75],

        # --- Ground Decals (sh_dirt_rnd, DEC, full-battle persistence, wet norsp) ---
        # Wounded bleeding drips (small dark spots)
        ['round_blood_drop', 'sh_dirt_rnd', 'sfx_03b', 'gore_01_dift', 'gore_01_norsp', 5,
         [0.0, 0.0, 0.0, 0.0], [0.0, 0.0, 0.25, 0.25], PAD,
         [0.32, 0.0, 0.32, 0.0], [0.68, 0.0, 0.68, 0.0],
         [0xffe0e0e0, 0, 0, 0], [0x00909090, 0xd8a8a8a8, 0, 0],
         [2400.0, 1.5, 0.10, 2.0], 0.20, 1.0, 4.0, *F4102, False, 3.0, 0.0, fourcc_u32('DEC'), False, -1.0],

        # Lethal small-arms splatter (grounded, tight, realistic)
        ['round_blood_sm', 'sh_dirt_rnd', 'sfx_03b', 'gore_01_dift', 'gore_01_norsp', 5,
         [0.0, 0.0, 0.0, 0.0], [0.0, 0.0, 0.25, 0.25], PAD,
         [0.80, 0.0, 0.80, 0.0], [1.75, 0.0, 1.75, 0.0],
         [0xffe8e8e8, 0, 0, 0], [0x00989898, 0xdcb0b0b0, 0, 0],
         [3600.0, 1.8, 0.10, 2.0], 0.25, 1.0, 4.0, *F4102, False, 3.0, 0.0, fourcc_u32('DEC'), False, -1.0],

        # Lethal heavy kinetic splatter (MG / AT rifle / heavy shrapnel; effective ~2.65m at 1.15x)
        ['round_blood_big', 'sh_dirt_rnd', 'sfx_03b', 'gore_01_dift', 'gore_01_norsp', 5,
         [0.0, 0.0, 0.0, 0.0], [0.0, 0.0, 0.25, 0.25], PAD,
         [1.00, 0.0, 1.00, 0.0], [2.30, 0.0, 2.30, 0.0],
         [0xfff0f0f0, 0, 0, 0], [0x00989898, 0xe4b8b8b8, 0, 0],
         [3600.0, 1.8, 0.10, 2.0], 0.25, 1.0, 4.0, *F4102, False, 3.0, 0.0, fourcc_u32('DEC'), False, -1.0],

        # Slowly spreading deep venous corpse blood pool
        ['round_blood_pool', 'sh_dirt_rnd', 'sfx_03b', 'gore_01_dift', 'gore_01_norsp', 5,
         [0.0, 0.0, 0.0, 0.0], [0.0, 0.25, 0.25, 0.25], PAD,
         [0.35, 0.0, 0.35, 0.0], [2.10, 0.0, 2.10, 0.0],
         [0xffd8d8d8, 0, 0, 0], [0x00909090, 0xecb0b0b0, 0, 0],
         [3600.0, 5.5, 0.10, 2.5], 0.15, 1.0, 4.0, *F4102, False, 4.0, 0.0, fourcc_u32('DEC'), False, -1.0],

        # 155mm HE brutal primary blast core splatter (effective ~1.5m -> 3.84m at 1.20x)
        ['round_blood', 'sh_dirt_rnd', 'sfx_03b', 'gore_01_dift', 'gore_01_norsp', 5,
         [0.0, 0.0, 0.0, 0.0], [0.0, 0.50, 0.25, 0.25], PAD,
         [1.25, 0.0, 1.25, 0.0], [3.20, 0.0, 3.20, 0.0],
         [0xfff2f2f2, 0, 0, 0], [0x00989898, 0xe8b8b8b8, 0, 0],
         [3600.0, 1.2, 0.10, 2.0], 0.25, 1.0, 4.0, *F4102, False, 3.5, 0.0, fourcc_u32('DEC'), False, -1.0],

        # 155mm HE wide chaotic crater-rim scatter ring (effective ~2.16m -> 5.28m at 1.20x)
        ['round_blood_expl_ring', 'sh_dirt_rnd', 'sfx_03b', 'gore_01_dift', 'gore_01_norsp', 5,
         [0.0, 0.0, 0.0, 0.0], [0.0, 0.75, 0.25, 0.25], PAD,
         [1.80, 0.0, 1.80, 0.0], [4.40, 0.0, 4.40, 0.0],
         [0xffe8e8e8, 0, 0, 0], [0x00909090, 0xdcb0b0b0, 0, 0],
         [3600.0, 1.0, 0.10, 2.0], 0.25, 1.0, 4.0, *F4102, False, 3.5, 0.0, fourcc_u32('DEC'), False, -1.0],
    ]

    for row in new_parts:
        upsert_row(pdesc['rows'], row)

    # =========================================================================
    # 2. WINTER SNOW OVERRIDES (parts_desc_wint) — vivid contrast on white snow
    # =========================================================================
    wint_decals = [
        ('round_blood_drop',      [0.0, 0.0,  0.25, 0.25], [0.32, 0.0, 0.32, 0.0], [0.68, 0.0, 0.68, 0.0], 2400.0, 1.5, 0.20, 3.0),
        ('round_blood_sm',        [0.0, 0.0,  0.25, 0.25], [0.80, 0.0, 0.80, 0.0], [1.75, 0.0, 1.75, 0.0], 3600.0, 1.8, 0.25, 3.0),
        ('round_blood_big',       [0.0, 0.0,  0.25, 0.25], [1.00, 0.0, 1.00, 0.0], [2.30, 0.0, 2.30, 0.0], 3600.0, 1.8, 0.25, 3.0),
        ('round_blood_pool',      [0.0, 0.25, 0.25, 0.25], [0.35, 0.0, 0.35, 0.0], [2.10, 0.0, 2.10, 0.0], 3600.0, 5.5, 0.15, 4.0),
        ('round_blood',           [0.0, 0.50, 0.25, 0.25], [1.25, 0.0, 1.25, 0.0], [3.20, 0.0, 3.20, 0.0], 3600.0, 1.2, 0.25, 3.5),
        ('round_blood_expl_ring', [0.0, 0.75, 0.25, 0.25], [1.80, 0.0, 1.80, 0.0], [4.40, 0.0, 4.40, 0.0], 3600.0, 1.0, 0.25, 3.5),
    ]
    for nm, uv, sz0, sz1, life_s, fade_in, f14, f22 in wint_decals:
        wrow = [
            nm, 'sh_dirt_rnd', 'sfx_03b', 'gore_01_dift', 'gore_01_norsp', 5,
            [0.0, 0.0, 0.0, 0.0], uv, PAD, sz0, sz1,
            [0xffffffff, 0, 0, 0], [0x00a8a8a8, 0xe8d0d0d0, 0, 0],
            [life_s, fade_in, 0.10, 2.0], f14, 1.0, 4.0, *F4102, False, f22, 0.0, fourcc_u32('DEC'), False, -1.0,
        ]
        upsert_row(pdesc_wint['rows'], wrow)

    # Winter snow contrast overrides for arterial mist clouds
    wint_mist = [
        ('blood_sm',        [0.24, 0.24, 0.0, 0.0], [0.68, 0.68, 0.0, 0.0], 0.48, 0.45, 0.10, 1.0, 2.0, 40.0),
        ('blood_big_mist',  [0.36, 0.36, 0.0, 0.0], [1.25, 1.25, 0.0, 0.0], 0.65, 0.60, 0.12, 2.0, 2.2, 55.0),
        ('blood_expl_mist', [0.55, 0.55, 0.0, 0.0], [2.25, 2.25, 0.0, 0.0], 1.05, 0.85, 0.15, 3.0, 2.8, 90.0),
    ]
    for nm, sz0, sz1, life_s, f13_3, f14, f16, f22, f23 in wint_mist:
        upsert_row(pdesc_wint['rows'], [
            nm, 'sh_smoke', 'sfx_01', 'gore_02_dift', 'gore_02_norsp', 5,
            [0.0, -1.8, 0.0, 0.0], [0.0, 0.0, 0.25, 0.25], PAD, sz0, sz1,
            [0xfff4f4f4, 0, 0, 0], [0x00989898, 0xd8c8c8c8, 0, 0],
            [life_s, 0.0, 0.08, f13_3], f14, 1.0, f16, *F4102, False, f22, f23, fourcc_u32('ADV'), False, -1.0,
        ])

    # =========================================================================
    # 3. PARTICLE GENERATORS (pgens_desc)
    # Schema: sbufbfsb  (name, ext_parts, shape_4cc, dur, oneshot, count, part_name, loop)
    # =========================================================================
    new_gens = [
        # Grounded small-arms
        ['blood_sm',              False, fourcc_u32('VEL1'), -1.0, True,  1.0, 'blood_sm',              False],
        ['blood_sm_droplets',     True,  fourcc_u32('EDI0'), -1.0, True,  6.0, 'blood_sm_droplet',      False],
        ['round_blood_sm',        False, fourcc_u32('PLAN'), -1.0, True,  1.0, 'round_blood_sm',        False],

        # Wounded bleeding trail & corpse pool
        ['round_blood_drop',      False, fourcc_u32('PLAN'), -1.0, True,  1.0, 'round_blood_drop',      False],
        ['round_blood_pool',      False, fourcc_u32('PLAN'), -1.0, True,  1.0, 'round_blood_pool',      False],

        # Heavy kinetic (MG / ATR / heavy shrapnel)
        ['blood_big_mist',        False, fourcc_u32('VEL1'), -1.0, True,  2.0, 'blood_big_mist',        False],
        ['blood_big_spray',       True,  fourcc_u32('EDI1'), -1.0, True, 16.0, 'blood_big_droplet',     False],
        ['blood_big_streaks',     True,  fourcc_u32('EDI1'), -1.0, True,  8.0, 'blood_streak',          False],
        ['round_blood_big',       False, fourcc_u32('PLAN'), -1.0, True,  1.0, 'round_blood_big',       False],

        # 155mm HE / Artillery / Direct Shell / Mine INSANITY
        ['blood_big',             False, fourcc_u32('VEL1'), -1.0, True,  3.0, 'blood_big',             False],
        ['blood_expl_mist',       False, fourcc_u32('VEL1'), -1.0, True,  4.0, 'blood_expl_mist',       False],
        ['blood_expl_fan',        False, fourcc_u32('GBST'), -1.0, True,  4.0, 'blood_expl_fan',        False],
        ['blood_expl_spray',      True,  fourcc_u32('EDIR'), -1.0, True, 52.0, 'blood_expl_droplet',    False],
        ['blood_expl_streaks',    True,  fourcc_u32('EDIR'), -1.0, True, 28.0, 'blood_expl_streak',     False],
        ['gore_expl_chunks',      True,  fourcc_u32('EDIR'), -1.0, True, 22.0, 'gore_chunk',            False],
        ['gore_expl_rags',        True,  fourcc_u32('EDIR'), -1.0, True, 14.0, 'gore_rag',              False],
        ['round_blood',           False, fourcc_u32('PLAN'), -1.0, True,  1.0, 'round_blood',           False],
        ['round_blood_expl_ring', False, fourcc_u32('PLAN'), -1.0, True,  1.0, 'round_blood_expl_ring', False],
    ]
    for row in new_gens:
        upsert_row(pgens['rows'], row)

    return write_azcf(doc)


def build_sfx_cfgpack() -> bytes:
    doc = parse_azcf(extract_by_name(VANILLA_TABS, 'sfx', 'config', None))
    edesc = next(b for b in doc['blocks'] if b['name'] == 'expl_desc')

    # Schema: sssssssssvvvssa (name, slot0..slot7, vec_scale, vec_vel, vec_cam, snd1, snd2, a_flags)
    # CRITICAL from adv_physic.codelib @0x0e44e0:
    #   - Non-lethal hit calls blood_sm with r9d = 1 -> ONLY slot 0 fires!
    #   - Lethal hit calls blood_sm/blood_big/blood_expl with r9d = -1 -> ALL 8 slots fire!
    blood_rows = [
        # 1. Small arms: slot0 = subtle puff (wound+kill); slots 1-2 = droplets + tight splatter (kills only!)
        ['blood_sm',
         'blood_sm', 'blood_sm_droplets', 'round_blood_sm', '', '', '', '', '',
         [1.0, 1.0, 1.0, 0.0], [1.0, 1.0, 1.0, 0.0], [0.0, 0.0, 0.0, 0.0], '', '', [0, 0, 0, 0]],

        # 2. Heavy kinetic kills (MG / AT rifle / heavy fragment): distinct heavy mist + directional spray + wider splatter
        ['blood_big',
         'blood_big_mist', 'blood_big_spray', 'blood_big_streaks', 'round_blood_big', '', '', '', '',
         [1.15, 1.15, 1.0, 0.0], [1.0, 1.0, 1.0, 0.0], [0.0, 0.0, 0.0, 0.0], '', '', [0, 0, 0, 0]],

        # 3. 155mm HE / Direct Shell / Mine / Artillery Blast Kills: ALL 8 SLOTS + '+'-chained double crater splatter!
        ['blood_expl',
         'blood_big', 'blood_expl_mist', 'blood_expl_fan', 'blood_expl_spray',
         'blood_expl_streaks', 'gore_expl_chunks', 'gore_expl_rags', 'round_blood+round_blood_expl_ring',
         [1.20, 1.20, 1.0, 0.0], [1.0, 1.0, 1.0, 0.0], [0.0, 0.0, 0.0, 0.0], '', '', [0, 0, 0, 0]],

        # 4. Wounded soldier bleeding drip trail
        ['blood_drop',
         'round_blood_drop', '', '', '', '', '', '', '',
         [0.85, 1.0, 1.0, 0.0], [1.0, 1.0, 1.0, 0.0], [0.0, 0.0, 0.0, 0.0], '', '', [0, 0, 0, 0]],

        # 5. Expanding corpse blood pool
        ['blood_pool',
         'round_blood_pool', '', '', '', '', '', '', '',
         [1.0, 1.0, 1.0, 0.0], [1.0, 1.0, 1.0, 0.0], [0.0, 0.0, 0.0, 0.0], '', '', [0, 0, 0, 0]],
    ]
    for row in blood_rows:
        upsert_row(edesc['rows'], row)

    return write_azcf(doc)


def build_tex_flatdata(out_dir: str) -> str:
    os.makedirs(WORK_DDS, exist_ok=True)
    tex_specs = [
        ('trans_gore_01_dift',     b'DXT5'),
        ('bump_gore_01_norsp',     b'DXT5'),
        ('trans_gore_02_dift',     b'DXT5'),
        ('bump_gore_02_norsp',     b'DXT5'),
        ('trans_hblood_dift',      b'DXT5'),
        ('trans_hburn_dift',       b'DXT5'),
        ('reg_ghum_body_sum_dift', b'DXT1'),
        ('reg_rhum_body_sum_dift', b'DXT1'),
        ('reg_ghum_body_dift',     b'DXT1'),
        ('reg_rhum_body_dift',     b'DXT1'),
    ]
    items = []
    for name, fourcc in tex_specs:
        png = os.path.join(WORK_TEX, name + '.png')
        assert os.path.exists(png), f"Missing texture PNG: {png}"
        atf = png_to_atf1(png, WORK_DDS, fourcc)
        items.append((name, 'texture', 'loc_def', atf))
        print(f"  Packed {name:26s} ({fourcc.decode()}): {len(atf):,} bytes")

    out_fp = os.path.join(out_dir, 'shared', 'packed_data', 'tex_gore.flatdata')
    write_azp3(out_fp, items)
    return out_fp


def validate_built_addon(addon_dir: str):
    """Strict verification against vanilla effects.flatdata, gos_misc.flatdata, tex_misc.flatdata & 3-way merge rules."""
    tabs_fp = os.path.join(addon_dir, 'shared', 'packed_data', 'tabs_gore.flatdata')
    tex_fp = os.path.join(addon_dir, 'shared', 'packed_data', 'tex_gore.flatdata')
    desc_fp = os.path.join(addon_dir, 'desc.addpack')

    desc = parse_azcf(open(desc_fp, 'rb').read())
    assert desc['name'] == 'gore_mod_desc'

    fx = {e['name'] for e in crc_azp3_check(os.path.join(ROOT, 'data', 'common', 'shared', 'packed_data', 'effects.flatdata'))['entries']}
    gm = {e['name'] for e in crc_azp3_check(os.path.join(ROOT, 'data', 'common', 'shared', 'packed_data', 'gos_misc.flatdata'))['entries']}
    van_parts = parse_azcf(extract_by_name(VANILLA_TABS, 'parts', 'config', None))
    van_sfx = parse_azcf(extract_by_name(VANILLA_TABS, 'sfx', 'config', None))
    van_pairs = {
        (r[1], r[2])
        for b in van_parts['blocks'] if b['name'] in ('parts_desc', 'parts_desc_wint')
        for r in b.get('rows', [])
    }

    parts = parse_azcf(extract_by_name(tabs_fp, 'parts', 'config', 'loc_def'))
    sfx = parse_azcf(extract_by_name(tabs_fp, 'sfx', 'config', 'loc_def'))

    # 3-way auto-merge check: schema/fmt & untouched rows preserved
    for vd, md in ((van_parts, parts), (van_sfx, sfx)):
        assert len(vd['blocks']) == len(md['blocks'])
        for vb, mb in zip(vd['blocks'], md['blocks']):
            assert vb['name'] == mb['name'] and vb['type'] == mb['type'] and vb['fmt'] == mb['fmt']
            if vb['type'] == 2:
                vkeys = {r[0] for r in vb.get('rows', [])}
                mkeys = {r[0] for r in mb.get('rows', [])}
                assert vkeys.issubset(mkeys), f"Dropped vanilla rows in {vb['name']}: {vkeys - mkeys}"

    pgens = {r[0]: r for r in next(b for b in parts['blocks'] if b['name'] == 'pgens_desc')['rows']}
    pdesc = {r[0]: r for r in next(b for b in parts['blocks'] if b['name'] == 'parts_desc')['rows']}
    pwint = {r[0]: r for r in next(b for b in parts['blocks'] if b['name'] == 'parts_desc_wint')['rows']}
    edesc = {r[0]: r for r in next(b for b in sfx['blocks'] if b['name'] == 'expl_desc')['rows']}

    all_tex = (
        {e['name'] for e in crc_azp3_check(tex_fp)['entries']}
        | {e['name'] for e in crc_azp3_check(os.path.join(ROOT, 'data', 'common', 'shared', 'packed_data', 'tex_misc.flatdata'))['entries']}
    )

    for tbl_name, tbl in (('parts_desc', pdesc), ('parts_desc_wint', pwint)):
        for nm, pr in tbl.items():
            assert pr[1] in fx, f"{tbl_name}.{nm}: unknown shader {pr[1]}"
            assert pr[2] in gm, f"{tbl_name}.{nm}: unknown mesh {pr[2]} (NOT in gos_misc.flatdata)"
            assert (pr[1], pr[2]) in van_pairs, f"{tbl_name}.{nm}: unverified (shader, mesh) {(pr[1], pr[2])}"

    for bname in ('blood_sm', 'blood_big', 'blood_expl', 'blood_drop', 'blood_pool'):
        gens = [g for s in edesc[bname][1:9] if s for g in s.split('+')]
        assert 1 <= len(gens) <= 12, f"{bname}: generator count {len(gens)} out of bounds"
        for g in gens:
            assert g in pgens, f"Missing generator {g}"
            gr = pgens[g]
            pr = pdesc[gr[6]]
            assert ('trans_' + pr[3]) in all_tex or ('reg_' + pr[3]) in all_tex, f"Missing dift {pr[3]}"
            if pr[4]:
                assert ('bump_' + pr[4]) in all_tex, f"Missing norsp {pr[4]}"
            assert tuple(pr[17:21]) == (4, 1, 0, 2), f"Unexpected frame tuple on {pr[0]}"
            tag = struct.pack('<I', pr[24]).decode('ascii', 'replace').strip('\0')
            if tag == 'ADVP':
                assert gr[1] is True, f"ADVP {pr[0]} must have ext_parts=True"
                assert (pr[12][0] >> 24) == 0xff and pr[12][1] == 0, f"ADVP {pr[0]} must use opaque single-stop c1"
                assert pr[26] >= 0.30, f"ADVP {pr[0]} f26={pr[26]} too aggressively distance-culled"
            if gr[1]:
                assert pr[26] > 0.0, f"ext_parts=True generator {g} should have positive f26 cull factor"

    print("Validation PASSED: all meshes, shaders, textures, ADVP/f26 invariants, and 3-way merge rules verified.")


def build_release_zip(addon_dir: str) -> str:
    os.makedirs(DIST_DIR, exist_ok=True)
    zip_path = os.path.join(DIST_DIR, f'gtmf-gore-mod-{MOD_VERSION}.zip')
    manifest = {
        'id': 'gore_mod',
        'name': MOD_NAME,
        'author': MOD_AUTHOR,
        'version': MOD_VERSION,
        'addon_folder': 'gore_mod',
    }
    credits_fp = os.path.join(ROOT, 'gore_mod', 'CREDITS.txt')  # license scope: must ship in every release
    if not os.path.isfile(credits_fp) or os.path.getsize(credits_fp) == 0:
        raise RuntimeError(f'Missing or empty required credits file: {credits_fp}')
    with zipfile.ZipFile(zip_path, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        zf.writestr('gtmf_mod.json', json.dumps(manifest, indent=2) + '\n')
        zf.write(credits_fp, 'CREDITS.txt')
        zf.write(os.path.join(addon_dir, 'desc.addpack'), 'desc.addpack')
        zf.write(os.path.join(addon_dir, 'shared', 'packed_data', 'tabs_gore.flatdata'), 'shared/packed_data/tabs_gore.flatdata')
        zf.write(os.path.join(addon_dir, 'shared', 'packed_data', 'tex_gore.flatdata'), 'shared/packed_data/tex_gore.flatdata')
    print(f"Wrote release zip: {zip_path} ({os.path.getsize(zip_path):,} bytes)")
    return zip_path


def register_in_paths_cfgpack():
    assert_game_not_running()
    paths_fp = os.path.join(ROOT, 'data', 'paths.cfgpack')
    os.makedirs(os.path.dirname(BACKUP_PATHS), exist_ok=True)
    if not os.path.exists(BACKUP_PATHS):
        shutil.copy2(paths_fp, BACKUP_PATHS)
        print(f"Backed up current data/paths.cfgpack -> {BACKUP_PATHS}")

    doc = parse_azcf(open(paths_fp, 'rb').read())
    objman = doc['blocks'][1]
    rows = [r for r in objman['rows'] if r[0] != 'data\\addons\\gore_mod']
    rows.insert(0, ['data\\addons\\gore_mod', 5])
    objman['rows'] = rows
    atomic_write_azcf(paths_fp, doc)
    print("Atomically registered data\\addons\\gore_mod (priority 5) in data/paths.cfgpack")


def write_helper_scripts():
    uninstall_py = os.path.join(ROOT, 'gore_mod', 'tools', 'uninstall_gore_mod.py')
    with open(uninstall_py, 'w', encoding='utf-8') as f:
        f.write(
'''"""Cleanly remove data\\\\addons\\\\gore_mod from data/paths.cfgpack (preserving all other addons)."""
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
objman['rows'] = [r for r in objman['rows'] if r[0] != 'data\\\\addons\\\\gore_mod']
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
''')

    with open(os.path.join(ROOT, 'gore_mod', 'rebuild.bat'), 'w', encoding='utf-8') as f:
        f.write('@echo off\ncd /d "%~dp0.."\n"tiger2_mod\\.venv\\Scripts\\python.exe" "gore_mod\\tools\\build_gore_mod.py" %*\npause\n')

    with open(os.path.join(ROOT, 'gore_mod', 'uninstall.bat'), 'w', encoding='utf-8') as f:
        f.write('@echo off\ncd /d "%~dp0.."\n"tiger2_mod\\.venv\\Scripts\\python.exe" "gore_mod\\tools\\uninstall_gore_mod.py"\npause\n')


def main():
    ap = argparse.ArgumentParser(description='Build and package Grounded Blood & Heavy HE Gore Overhaul.')
    ap.add_argument('--pack-only', action='store_true',
                    help='Build staging files and dist release zip without installing to data/addons or mutating data/paths.cfgpack')
    args = ap.parse_args()

    out_dir = STAGE_DIR if args.pack_only else MOD_DIR
    if not args.pack_only:
        assert_game_not_running()
    os.makedirs(os.path.join(out_dir, 'shared', 'packed_data'), exist_ok=True)

    print("=== Step 1: Generating textures ===")
    gen_textures.main()

    print("\n=== Step 2: Writing desc.addpack ===")
    with open(os.path.join(out_dir, 'desc.addpack'), 'wb') as f:
        f.write(build_desc_addpack())

    print("\n=== Step 3: Building tabs_gore.flatdata (parts + sfx) ===")
    tabs_items = [
        ('parts', 'config', 'loc_def', build_parts_cfgpack()),
        ('sfx',   'config', 'loc_def', build_sfx_cfgpack()),
    ]
    tabs_out = os.path.join(out_dir, 'shared', 'packed_data', 'tabs_gore.flatdata')
    write_azp3(tabs_out, tabs_items)
    print(f"Wrote {tabs_out} ({os.path.getsize(tabs_out):,} bytes)")

    print("\n=== Step 4: Building tex_gore.flatdata ===")
    tex_out = build_tex_flatdata(out_dir)
    print(f"Wrote {tex_out} ({os.path.getsize(tex_out):,} bytes)")

    print("\n=== Step 5: Validating built addon ===")
    validate_built_addon(out_dir)

    print("\n=== Step 6: Packing release zip ===")
    build_release_zip(out_dir)

    print("\n=== Step 7: Updating helper scripts" + (" (pack-only: skipping live install)" if args.pack_only else " & registering in data/paths.cfgpack") + " ===")
    write_helper_scripts()
    if not args.pack_only:
        register_in_paths_cfgpack()

    print(f"\nDONE: gore_mod {MOD_VERSION} built and verified cleanly!")


if __name__ == '__main__':
    main()
