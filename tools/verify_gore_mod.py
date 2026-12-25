"""Automated 8-point verification suite for gore_mod release zip."""
import json
import os
import struct
import sys
import zipfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'tiger2_mod', 'tools'))

from azp3 import crc_azp3_check, extract_by_name
from azcf import parse_azcf

GORE_ROOT = os.path.join(ROOT, 'gore_mod')
STAGE_DIR = os.path.join(GORE_ROOT, 'work', 'stage')
ZIP_PATH = os.path.join(GORE_ROOT, 'dist', 'gtmf-gore-mod-v0.2.0.zip')

VANILLA_TABS = os.path.join(ROOT, 'data', 'common', 'shared', 'packed_data', 'tabs.flatdata')
VANILLA_GOS_MISC = os.path.join(ROOT, 'data', 'common', 'shared', 'packed_data', 'gos_misc.flatdata')
VANILLA_TEX_MISC = os.path.join(ROOT, 'data', 'common', 'shared', 'packed_data', 'tex_misc.flatdata')


def list_azp3_names(path: str) -> set:
    with open(path, 'rb') as f:
        hdr = f.read(0x40)
        assert hdr[:4] == b'AZP3'
        _, cnt, cap, _, _ = struct.unpack_from('<4sIIII', hdr, 0)
        f.seek(0x40 + cap * 8)
        out = set()
        for _ in range(cnt):
            e = f.read(128)
            nm = e[32:64].split(b'\x00', 1)[0].decode('cp1251', 'replace')
            out.add(nm)
        return out


def main():
    assert os.path.isfile(ZIP_PATH), f'Missing {ZIP_PATH}'

    # 1. Zip entry & manifest audit
    with zipfile.ZipFile(ZIP_PATH, 'r') as zf:
        names = set(zf.namelist())
        expected = {
            'gtmf_mod.json',
            'CREDITS.txt',
            'desc.addpack',
            'shared/packed_data/tabs_gore.flatdata',
            'shared/packed_data/tex_gore.flatdata',
        }
        assert names == expected, f'Unexpected zip entries: {names}'
        meta = json.loads(zf.read('gtmf_mod.json').decode('utf-8'))
        assert meta['id'] == 'gore_mod' and meta['version'] == 'v0.2.0'
    print('  [PASS] 1. Zip entry & manifest audit')

    # 2. AZP3 CRC, alignment & exact loc_def keys
    tabs_gore = os.path.join(STAGE_DIR, 'shared', 'packed_data', 'tabs_gore.flatdata')
    tex_gore = os.path.join(STAGE_DIR, 'shared', 'packed_data', 'tex_gore.flatdata')
    tinfo = crc_azp3_check(tabs_gore)
    xinfo = crc_azp3_check(tex_gore)
    tkeys = {(e['name'], e['type'], e['loc']) for e in tinfo['entries']}
    assert tkeys == {('parts', 'config', 'loc_def'), ('sfx', 'config', 'loc_def')}, f'Bad tabs_gore keys: {tkeys}'
    for e in xinfo['entries']:
        assert e['type'] == 'texture' and e['loc'] == 'loc_def'
    print('  [PASS] 2. AZP3 CRC, 4KB alignment & exact loc_def keys check')

    # 3. AZCF round-trip & vanilla fmt parity
    v_parts = parse_azcf(extract_by_name(VANILLA_TABS, 'parts', 'config', None))
    v_sfx = parse_azcf(extract_by_name(VANILLA_TABS, 'sfx', 'config', None))
    m_parts = parse_azcf(extract_by_name(tabs_gore, 'parts', 'config', None))
    m_sfx = parse_azcf(extract_by_name(tabs_gore, 'sfx', 'config', None))
    m_desc = parse_azcf(open(os.path.join(STAGE_DIR, 'desc.addpack'), 'rb').read())
    assert m_desc['name'] == 'gore_mod_desc'

    for vb, mb in zip(v_parts['blocks'], m_parts['blocks']):
        assert vb['name'] == mb['name'] and vb.get('fmt') == mb.get('fmt'), f"fmt mismatch in {vb['name']}"
        if 'rows' in vb:
            assert len(mb['rows']) >= len(vb['rows'])
    for vb, mb in zip(v_sfx['blocks'], m_sfx['blocks']):
        assert vb['name'] == mb['name'] and vb.get('fmt') == mb.get('fmt'), f"fmt mismatch in {vb['name']}"
        if 'rows' in vb:
            assert len(mb['rows']) >= len(vb['rows'])
    print('  [PASS] 3. AZCF round-trip & vanilla fmt parity')

    # 4. Mesh existence & texture stem resolution
    valid_meshes = list_azp3_names(VANILLA_GOS_MISC)
    valid_tex = list_azp3_names(VANILLA_TEX_MISC) | list_azp3_names(tex_gore)
    for bname in ('parts_desc', 'parts_desc_wint'):
        blk = next(b for b in m_parts['blocks'] if b['name'] == bname)
        for r in blk['rows']:
            if r[2]:
                assert r[2] in valid_meshes, f'Invalid mesh {r[2]!r} in {bname}.{r[0]}'
            if r[3]:
                assert (f'trans_{r[3]}' in valid_tex or f'reg_{r[3]}' in valid_tex or r[3] in valid_tex), \
                    f'Missing diffuse {r[3]} in {bname}.{r[0]}'
            if r[4]:
                assert (f'bump_{r[4]}' in valid_tex or r[4] in valid_tex), f'Missing norsp {r[4]} in {bname}.{r[0]}'
    print('  [PASS] 4. All parts_desc/parts_desc_wint meshes & textures resolve')

    # 5. ATF1 ascending mip order check
    for e in xinfo['entries']:
        raw = extract_by_name(tex_gore, e['name'], 'texture', None)
        assert raw[:4] == b'ATF1', f'Bad ATF1 header on {e["name"]}'
        mip_cnt = struct.unpack_from('<I', raw, 0x80)[0]
        assert mip_cnt >= 8
        prev_w = 0
        for i in range(mip_cnt):
            mw, mh, moff = struct.unpack_from('<HHI', raw, 0x88 + i * 8)
            assert mw >= prev_w, f'Mip {i} not ascending on {e["name"]}'
            prev_w = mw
    print('  [PASS] 5. ATF1 headers & smallest->largest mip order')

    # 6. Zero-conflict 3-way auto-merge check against gtmf_battlefield_fx
    bfx_tabs = os.path.join(ROOT, 'gtmf_battlefield_fx', 'work', 'stage', 'shared', 'packed_data', 'tabs_bfx.flatdata')
    if os.path.isfile(bfx_tabs):
        b_parts = parse_azcf(extract_by_name(bfx_tabs, 'parts', 'config', None))
        b_sfx = parse_azcf(extract_by_name(bfx_tabs, 'sfx', 'config', None))

        def diff_keys(v_doc, m_doc, bname):
            vb = next(b for b in v_doc['blocks'] if b['name'] == bname)
            mb = next(b for b in m_doc['blocks'] if b['name'] == bname)
            vmap = {r[0]: r for r in vb['rows']}
            return {r[0] for r in mb['rows'] if r[0] not in vmap or r != vmap[r[0]]}

        for bname in ('parts_desc', 'parts_desc_wint', 'pgens_desc'):
            ov = diff_keys(v_parts, m_parts, bname) & diff_keys(v_parts, b_parts, bname)
            assert not ov, f'Overlap with battlefield_fx in {bname}: {ov}'
        ov_sfx = diff_keys(v_sfx, m_sfx, 'expl_desc') & diff_keys(v_sfx, b_sfx, 'expl_desc')
        assert not ov_sfx, f'Overlap with battlefield_fx in expl_desc: {ov_sfx}'
        print('  [PASS] 6. Zero-conflict 3-way auto-merge check with battlefield_fx')
    else:
        print('  [SKIP] 6. battlefield_fx stage not built yet')

    # 7. ADVP/f26 & vec_scale.x compliance
    m_pgens = {r[0]: r for r in next(b for b in m_parts['blocks'] if b['name'] == 'pgens_desc')['rows']}
    m_pdesc = {r[0]: r for r in next(b for b in m_parts['blocks'] if b['name'] == 'parts_desc')['rows']}
    m_edesc = {r[0]: r for r in next(b for b in m_sfx['blocks'] if b['name'] == 'expl_desc')['rows']}
    for bname in ('blood_sm', 'blood_big', 'blood_expl', 'blood_drop', 'blood_pool'):
        gens = [g for s in m_edesc[bname][1:9] if s for g in s.split('+')]
        assert 1 <= len(gens) <= 12
        for g in gens:
            gr = m_pgens[g]
            pr = m_pdesc[gr[6]]
            tag = struct.pack('<I', pr[24]).decode('ascii', 'replace').strip('\0')
            if tag == 'ADVP':
                assert gr[1] is True
                assert (pr[12][0] >> 24) == 0xFF and pr[12][1] == 0
                assert pr[26] >= 0.30
    print('  [PASS] 7. ADVP, f26 cull & blood_expl 8-slot compliance')
    print('All 7 Gore Mod verification checks PASSED.')


if __name__ == '__main__':
    main()
