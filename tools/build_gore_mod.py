"""Build standalone Grounded Blood & HE Gore addon (data/addons/gore_mod/) for Graviteam Tactics: Mius-Front.

Architecture:
  - Preserves ALL vanilla non-blood entries in tabs/parts and tabs/sfx.
  - Zero overlap with tiger2 addon or any DLC configs; registered alongside existing addons in data/paths.cfgpack.
  - 100% cosmetic / deterministic / co-op lockstep safe.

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
                                 - 14 tattered blood-soaked uniform rags (gore_expl_rags, fluttering & settling)
                                 - layered massive blast core + wide crater-rim blood scatter (round_blood+round_blood_expl_ring)
"""
import os
import sys
import struct
import shutil

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'tiger2_mod', 'tools'))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from azp3 import extract_by_name, write_azp3
from azcf import parse_azcf, write_azcf
from atf1 import png_to_atf1
import gen_textures

MOD_DIR = os.path.join(ROOT, 'data', 'addons', 'gore_mod')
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


def build_desc_addpack() -> bytes:
    orig = parse_azcf(open(os.path.join(ROOT, 'data', 'addons', 'op_victory', 'desc.addpack'), 'rb').read())
    b1 = orig['blocks'][1]
    kv1 = []
    for k, ch, v in b1['kv']:
        if k == 'path':
            v = 'gore_mod'
        elif k == 'authors':
            v = 'Custom Mod'
        elif k == 'version':
            v = 100
        kv1.append((k, ch, v))
    b1['kv'] = kv1
    orig['name'] = 'gore_mod_desc'
    orig['blocks'][2]['kv'] = [('desc', 's', 'Grounded Blood & Heavy HE Gore Overhaul')]
    orig['blocks'][3]['kv'] = [('desc', 's', 'Grounded Blood & Heavy HE Gore Overhaul')]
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
    # =========================================================================
    new_parts = [
        # --- Small-arms / non-lethal wound mist (restrained & crisp!) ---
        ['blood_sm', 'sh_smoke', 'gore_mist', 'gore_02_dift', 'gore_02_norsp', 5,
         [0.0, -2.2, 0.0, 0.0], [0.0, 0.0, 0.25, 0.25], PAD,
         [0.24, 0.24, 0.0, 0.0], [0.68, 0.68, 0.0, 0.0],
         [0xe8d8d8d8, 0, 0, 0], [0x00888888, 0xc0b0b0b0, 0, 0],
         [0.48, 0.0, 0.08, 0.45], 0.10, 1.0, 1.0, *F4102, False, 2.0, 40.0, fourcc_u32('ADV'), False, -1.0],

        # --- Heavy kinetic (MG / ATR / heavy shrapnel) mist ---
        ['blood_big_mist', 'sh_smoke', 'gore_mist', 'gore_02_dift', 'gore_02_norsp', 5,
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
        ['blood_expl_mist', 'sh_smoke', 'gore_mist', 'gore_02_dift', 'gore_02_norsp', 5,
         [0.0, -1.4, 0.0, 0.0], [0.0, 0.75, 0.25, 0.25], PAD,
         [0.55, 0.55, 0.0, 0.0], [2.25, 2.25, 0.0, 0.0],
         [0xf5e8e8e8, 0, 0, 0], [0x00787878, 0xd4b8b8b8, 0, 0],
         [1.05, 0.0, 0.08, 0.85], 0.15, 1.0, 3.0, *F4102, False, 2.8, 90.0, fourcc_u32('ADV'), False, -1.0],

        # --- 155mm HE erupting arterial blood fountain (GBST column; effective ~3.7m tall at 1.20x) ---
        ['blood_expl_fan', 'sh_dirt', 'gore_fan', 'gore_02_dift', 'gore_02_norsp', 5,
         [0.0, -2.5, 0.0, 0.0], [0.0, 0.25, 0.25, 0.25], PAD,
         [0.85, 1.10, 0.0, 0.0], [2.20, 3.10, 0.0, 0.0],
         [0xffe0e0e0, 0, 0, 0], [0x00909090, 0xd8c0c0c0, 0, 0],
         [1.15, 0.0, 0.06, 0.55], 0.22, 1.0, 4.0, *F4102, False, 4.0, 0.0, fourcc_u32('ADV'), False, -1.0],

        # --- Ballistic blood droplets (ADVP gravity + ground bounce; vanilla c1=[0xff..., 0, 0, 0]) ---
        ['blood_sm_droplet', 'sh_dirt_sm', 'gore_drop', 'gore_02_dift', 'gore_02_norsp', 5,
         [0.0, -9.8, 0.0, 0.0], [0.0, 0.50, 0.125, 0.125], PAD,
         [0.026, 0.026, 0.0, 0.0], [0.022, 0.022, 0.0, 0.0],
         [0xffe8e8e8, 0, 0, 0], [0xffc0c0c0, 0, 0, 0],
         [1.6, 0.15, 0.35, 0.08], 0.20, 1.0, 4.0, *F4102, False, 0.0, 200.0, fourcc_u32('ADVP'), False, 0.12],

        ['blood_big_droplet', 'sh_dirt_sm', 'gore_drop', 'gore_02_dift', 'gore_02_norsp', 5,
         [0.0, -9.8, 0.0, 0.0], [0.0, 0.50, 0.125, 0.125], PAD,
         [0.038, 0.038, 0.0, 0.0], [0.034, 0.034, 0.0, 0.0],
         [0xfff0f0f0, 0, 0, 0], [0xffc8c8c8, 0, 0, 0],
         [2.4, 0.18, 0.45, 0.10], 0.22, 1.0, 4.0, *F4102, False, 0.0, 240.0, fourcc_u32('ADVP'), False, 0.18],

        ['blood_expl_droplet', 'sh_dirt_sm', 'gore_drop', 'gore_02_dift', 'gore_02_norsp', 5,
         [0.0, -9.8, 0.0, 0.0], [0.0, 0.50, 0.125, 0.125], PAD,
         [0.046, 0.046, 0.0, 0.0], [0.040, 0.040, 0.0, 0.0],
         [0xfff5f5f5, 0, 0, 0], [0xffd0d0d0, 0, 0, 0],
         [3.6, 0.20, 0.55, 0.12], 0.25, 1.0, 4.0, *F4102, False, 0.0, 280.0, fourcc_u32('ADVP'), False, 0.22],

        # --- High-velocity arterial streak clusters ---
        ['blood_streak', 'sh_dirt', 'gore_str', 'gore_02_dift', 'gore_02_norsp', 5,
         [0.0, -9.8, 0.0, 0.0], [0.50, 0.50, 0.125, 0.125], PAD,
         [0.09, 0.09, 0.0, 0.0], [0.15, 0.15, 0.0, 0.0],
         [0xffe8e8e8, 0, 0, 0], [0x00888888, 0xd0c0c0c0, 0, 0],
         [1.4, 0.0, 0.25, 0.35], 0.18, 1.0, 4.0, *F4102, False, 0.0, 180.0, fourcc_u32('ADV'), False, -1.0],

        ['blood_expl_streak', 'sh_dirt', 'gore_str', 'gore_02_dift', 'gore_02_norsp', 5,
         [0.0, -9.8, 0.0, 0.0], [0.50, 0.50, 0.125, 0.125], PAD,
         [0.14, 0.14, 0.0, 0.0], [0.24, 0.24, 0.0, 0.0],
         [0xfff2f2f2, 0, 0, 0], [0x00888888, 0xd8c8c8c8, 0, 0],
         [2.1, 0.0, 0.35, 0.45], 0.22, 1.0, 4.0, *F4102, False, 0.0, 220.0, fourcc_u32('ADV'), False, -1.0],

        # --- 155mm HE Tumbling Meaty Gore Chunks (ADVP: vanilla c1=[0xff..., 0, 0, 0], effective ~0.12m) ---
        ['gore_chunk', 'sh_dirt', 'gore_chk', 'gore_02_dift', 'gore_02_norsp', 5,
         [0.0, -9.8, 0.0, 0.0], [0.0, 0.625, 0.125, 0.125], PAD,
         [0.10, 0.10, 0.0, 0.0], [0.10, 0.10, 0.0, 0.0],
         [0xfff0f0f0, 0, 0, 0], [0xffc8c8c8, 0, 0, 0],
         [20.0, 0.30, 0.60, 0.45], 0.25, 1.0, 4.0, *F4102, False, 0.0, 340.0, fourcc_u32('ADVP'), False, 0.28],

        # --- 155mm HE Shredded Blood-Soaked Uniform Cloth Rags (EDIR + ADVP, effective ~0.18m) ---
        ['gore_rag', 'sh_dirt', 'gore_chk', 'gore_02_dift', 'gore_02_norsp', 5,
         [0.0, -6.2, 0.0, 0.0], [0.50, 0.625, 0.125, 0.125], PAD,
         [0.15, 0.15, 0.0, 0.0], [0.15, 0.15, 0.0, 0.0],
         [0xfff0f0f0, 0, 0, 0], [0xffc0c0c0, 0, 0, 0],
         [16.0, 0.35, 0.80, 0.50], 0.20, 1.0, 4.0, *F4102, False, 0.0, 210.0, fourcc_u32('ADVP'), False, 0.15],

        # --- Ground Decals (sh_dirt_rnd, DEC, full-battle persistence, wet norsp) ---
        # Wounded bleeding drips (small dark spots)
        ['round_blood_drop', 'sh_dirt_rnd', 'gore_dec', 'gore_01_dift', 'gore_01_norsp', 5,
         [0.0, 0.0, 0.0, 0.0], [0.0, 0.0, 0.25, 0.25], PAD,
         [0.32, 0.0, 0.32, 0.0], [0.68, 0.0, 0.68, 0.0],
         [0xffe0e0e0, 0, 0, 0], [0x00909090, 0xd8a8a8a8, 0, 0],
         [2400.0, 1.5, 0.10, 2.0], 0.20, 1.0, 4.0, *F4102, False, 3.0, 0.0, fourcc_u32('DEC'), False, -1.0],

        # Lethal small-arms splatter (grounded, tight, realistic)
        ['round_blood_sm', 'sh_dirt_rnd', 'gore_dec', 'gore_01_dift', 'gore_01_norsp', 5,
         [0.0, 0.0, 0.0, 0.0], [0.0, 0.0, 0.25, 0.25], PAD,
         [0.80, 0.0, 0.80, 0.0], [1.75, 0.0, 1.75, 0.0],
         [0xffe8e8e8, 0, 0, 0], [0x00989898, 0xdcb0b0b0, 0, 0],
         [3600.0, 1.8, 0.10, 2.0], 0.25, 1.0, 4.0, *F4102, False, 3.0, 0.0, fourcc_u32('DEC'), False, -1.0],

        # Lethal heavy kinetic splatter (MG / AT rifle / heavy shrapnel; effective ~2.65m at 1.15x)
        ['round_blood_big', 'sh_dirt_rnd', 'gore_dec', 'gore_01_dift', 'gore_01_norsp', 5,
         [0.0, 0.0, 0.0, 0.0], [0.0, 0.0, 0.25, 0.25], PAD,
         [1.00, 0.0, 1.00, 0.0], [2.30, 0.0, 2.30, 0.0],
         [0xfff0f0f0, 0, 0, 0], [0x00989898, 0xe4b8b8b8, 0, 0],
         [3600.0, 1.8, 0.10, 2.0], 0.25, 1.0, 4.0, *F4102, False, 3.0, 0.0, fourcc_u32('DEC'), False, -1.0],

        # Slowly spreading deep venous corpse blood pool
        ['round_blood_pool', 'sh_dirt_rnd', 'gore_dec', 'gore_01_dift', 'gore_01_norsp', 5,
         [0.0, 0.0, 0.0, 0.0], [0.0, 0.25, 0.25, 0.25], PAD,
         [0.35, 0.0, 0.35, 0.0], [2.10, 0.0, 2.10, 0.0],
         [0xffd8d8d8, 0, 0, 0], [0x00909090, 0xecb0b0b0, 0, 0],
         [3600.0, 5.5, 0.10, 2.5], 0.15, 1.0, 4.0, *F4102, False, 4.0, 0.0, fourcc_u32('DEC'), False, -1.0],

        # 155mm HE brutal primary blast core splatter (effective ~1.5m -> 3.84m at 1.20x)
        ['round_blood', 'sh_dirt_rnd', 'gore_dec', 'gore_01_dift', 'gore_01_norsp', 5,
         [0.0, 0.0, 0.0, 0.0], [0.0, 0.50, 0.25, 0.25], PAD,
         [1.25, 0.0, 1.25, 0.0], [3.20, 0.0, 3.20, 0.0],
         [0xfff2f2f2, 0, 0, 0], [0x00989898, 0xe8b8b8b8, 0, 0],
         [3600.0, 1.2, 0.10, 2.0], 0.25, 1.0, 4.0, *F4102, False, 3.5, 0.0, fourcc_u32('DEC'), False, -1.0],

        # 155mm HE wide chaotic crater-rim scatter ring (effective ~2.16m -> 5.28m at 1.20x)
        ['round_blood_expl_ring', 'sh_dirt_rnd', 'gore_dec', 'gore_01_dift', 'gore_01_norsp', 5,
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
            nm, 'sh_dirt_rnd', 'gore_dec', 'gore_01_dift', 'gore_01_norsp', 5,
            [0.0, 0.0, 0.0, 0.0], uv, PAD, sz0, sz1,
            [0xffffffff, 0, 0, 0], [0x00a8a8a8, 0xe8d0d0d0, 0, 0],
            [life_s, fade_in, 0.10, 2.0], f14, 1.0, 4.0, *F4102, False, f22, 0.0, fourcc_u32('DEC'), False, -1.0,
        ]
        upsert_row(pdesc_wint['rows'], wrow)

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


def build_tex_flatdata() -> str:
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

    out_fp = os.path.join(MOD_DIR, 'shared', 'packed_data', 'tex_gore.flatdata')
    write_azp3(out_fp, items)
    return out_fp


def register_in_paths_cfgpack():
    paths_fp = os.path.join(ROOT, 'data', 'paths.cfgpack')
    os.makedirs(os.path.dirname(BACKUP_PATHS), exist_ok=True)
    if not os.path.exists(BACKUP_PATHS):
        shutil.copy2(paths_fp, BACKUP_PATHS)
        print(f"Backed up current data/paths.cfgpack -> {BACKUP_PATHS}")

    doc = parse_azcf(open(paths_fp, 'rb').read())
    objman = doc['blocks'][1]
    rows = [r for r in objman['rows'] if r[0] != 'data\\addons\\gore_mod']
    # Insert at top with priority 5 (coexists cleanly with tiger2 at priority 5, zero config overlap!)
    rows.insert(0, ['data\\addons\\gore_mod', 5])
    objman['rows'] = rows
    with open(paths_fp, 'wb') as f:
        f.write(write_azcf(doc))
    print("Registered data\\addons\\gore_mod (priority 5) in data/paths.cfgpack")


def write_helper_scripts():
    uninstall_py = os.path.join(ROOT, 'gore_mod', 'tools', 'uninstall_gore_mod.py')
    with open(uninstall_py, 'w', encoding='utf-8') as f:
        f.write(
'''"""Cleanly remove data\\\\addons\\\\gore_mod from data/paths.cfgpack (preserving tiger2 and all other addons)."""
import os, sys, shutil
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'tiger2_mod', 'tools'))
from azcf import parse_azcf, write_azcf

paths_fp = os.path.join(ROOT, 'data', 'paths.cfgpack')
doc = parse_azcf(open(paths_fp, 'rb').read())
objman = doc['blocks'][1]
objman['rows'] = [r for r in objman['rows'] if r[0] != 'data\\\\addons\\\\gore_mod']
with open(paths_fp, 'wb') as out:
    out.write(write_azcf(doc))

mod_dir = os.path.join(ROOT, 'data', 'addons', 'gore_mod')
if os.path.exists(mod_dir):
    shutil.rmtree(mod_dir)
print("gore_mod cleanly uninstalled (other addons preserved).")
''')

    with open(os.path.join(ROOT, 'gore_mod', 'rebuild.bat'), 'w', encoding='utf-8') as f:
        f.write('@echo off\ncd /d "%~dp0.."\n"tiger2_mod\\.venv\\Scripts\\python.exe" "gore_mod\\tools\\build_gore_mod.py"\npause\n')

    with open(os.path.join(ROOT, 'gore_mod', 'uninstall.bat'), 'w', encoding='utf-8') as f:
        f.write('@echo off\ncd /d "%~dp0.."\n"tiger2_mod\\.venv\\Scripts\\python.exe" "gore_mod\\tools\\uninstall_gore_mod.py"\npause\n')


def main():
    os.makedirs(os.path.join(MOD_DIR, 'shared', 'packed_data'), exist_ok=True)

    print("=== Step 1: Generating textures ===")
    gen_textures.main()

    print("\n=== Step 2: Writing desc.addpack ===")
    with open(os.path.join(MOD_DIR, 'desc.addpack'), 'wb') as f:
        f.write(build_desc_addpack())

    print("\n=== Step 3: Building tabs_gore.flatdata (parts + sfx) ===")
    tabs_items = [
        ('parts', 'config', 'loc_def', build_parts_cfgpack()),
        ('sfx',   'config', 'loc_def', build_sfx_cfgpack()),
    ]
    tabs_out = os.path.join(MOD_DIR, 'shared', 'packed_data', 'tabs_gore.flatdata')
    write_azp3(tabs_out, tabs_items)
    print(f"Wrote {tabs_out} ({os.path.getsize(tabs_out):,} bytes)")

    print("\n=== Step 4: Building tex_gore.flatdata ===")
    tex_out = build_tex_flatdata()
    print(f"Wrote {tex_out} ({os.path.getsize(tex_out):,} bytes)")

    print("\n=== Step 5: Registering in data/paths.cfgpack & writing scripts ===")
    register_in_paths_cfgpack()
    write_helper_scripts()
    print("\nDONE: gore_mod built and installed cleanly!")


if __name__ == '__main__':
    main()
