"""High-craft procedural + vanilla-guided texture generator for gore_mod (Graviteam Tactics: Mius-Front).

Produces:
  1. trans_gore_01_dift.png  (1024x1024 RGBA -> DXT5)  Dedicated gore/blood/chunk sprite atlas
  2. bump_gore_01_norsp.png  (1024x1024 RGBA -> DXT5)  Matching Mius-Front norsp (R=Nx, G=Ny, B=wet spec, A=wet mask)
  3. trans_hblood_dift.png   (1024x1024 RGBA -> DXT5)  Upgraded uniform blood overlay (exact vanilla UV regions, zero crop boxes)
  4. trans_hburn_dift.png    (1024x1024 RGBA -> DXT5)  Deeper scorched/charred burn overlay
  5. reg_ghum_body_sum_dift.png, reg_rhum_body_sum_dift.png,
     reg_ghum_body_dift.png, reg_rhum_body_dift.png    (1024x1024 RGB  -> DXT1)  Grounded corpse trauma re-grade
"""
import os
import sys
import math
import struct
import subprocess
import numpy as np
from PIL import Image

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'tiger2_mod', 'tools'))
import azp3

TEXCONV = os.path.join(ROOT, 'tiger2_mod', 'tools', 'texconv.exe')
OUT_DIR = os.path.join(ROOT, 'gore_mod', 'work', 'tex')
VANILLA_DIR = os.path.join(ROOT, 'gore_mod', 'work', 'vanilla')


def atf1_to_png(arc_path: str, entry_name: str, out_dir: str) -> str:
    os.makedirs(out_dir, exist_ok=True)
    png_path = os.path.join(out_dir, entry_name + '.png')
    if os.path.exists(png_path):
        return png_path
    raw = azp3.extract_by_name(arc_path, entry_name, 'texture', None)
    assert raw[:4] == b'ATF1', f"Not ATF1: {entry_name}"
    fourcc = raw[4:8]
    mip_cnt = struct.unpack_from('<I', raw, 0x80)[0]
    mips = []
    bpb = 8 if fourcc == b'DXT1' else 16
    for i in range(mip_cnt):
        mw, mh, moff = struct.unpack_from('<HHI', raw, 0x88 + i * 8)
        sz = max(1, (mw + 3) // 4) * max(1, (mh + 3) // 4) * bpb
        mips.append((mw, mh, raw[0x2000 + moff:0x2000 + moff + sz]))
    mips.reverse()
    w, h = mips[0][0], mips[0][1]
    hdr = bytearray(128)
    hdr[0:4] = b'DDS '
    struct.pack_into('<7I', hdr, 4, 124, 0x21007, h, w, len(mips[0][2]), 0, len(mips))
    struct.pack_into('<2I', hdr, 76, 32, 4)
    hdr[84:88] = fourcc
    struct.pack_into('<I', hdr, 108, 0x401008)
    dds_path = os.path.join(out_dir, entry_name + '.dds')
    with open(dds_path, 'wb') as f:
        f.write(hdr)
        for _, _, mdata in mips:
            f.write(mdata)
    subprocess.run([TEXCONV, '-ft', 'PNG', '-y', '-o', out_dir, dds_path], check=True, capture_output=True)
    return png_path


def fbm2d(h: int, w: int, rng: np.random.Generator, octaves=(4, 8, 16, 32, 64), persistence=0.52) -> np.ndarray:
    acc = np.zeros((h, w), dtype=np.float32)
    amp = 1.0
    tot = 0.0
    for freq in octaves:
        gh = max(2, freq)
        gw = max(2, int(round(freq * w / h)))
        grid = rng.random((gh, gw)).astype(np.float32)
        up = np.array(
            Image.fromarray((grid * 255.0).astype(np.uint8)).resize((w, h), Image.BICUBIC),
            dtype=np.float32,
        ) / 255.0
        acc += up * amp
        tot += amp
        amp *= persistence
    return acc / tot


def colorize_blood(density: np.ndarray, noise: np.ndarray, soot: np.ndarray = None,
                   arterial_boost: float = 0.0) -> np.ndarray:
    """Calibrated for Mius-Front lighting & vertex tint (0xffc0c0c0 -> 0xc0808080):
    Rich crimson edges -> deep burgundy venous core (reads clearly as real blood, never black tar or neon pink)."""
    d = np.clip(density, 0.0, 1.0)
    r_thin, g_thin, b_thin = 162.0 + 24.0 * arterial_boost, 16.0, 13.0
    r_mid,  g_mid,  b_mid  = 112.0 + 18.0 * arterial_boost,  9.0,  8.0
    r_core, g_core, b_core =  58.0 + 12.0 * arterial_boost,  4.5,  5.0

    t1 = np.clip(d * 2.0, 0.0, 1.0)
    t2 = np.clip((d - 0.5) * 2.0, 0.0, 1.0)
    r = (r_thin * (1 - t1) + r_mid * t1) * (1 - t2) + r_core * t2
    g = (g_thin * (1 - t1) + g_mid * t1) * (1 - t2) + g_core * t2
    b = (b_thin * (1 - t1) + b_mid * t1) * (1 - t2) + b_core * t2

    # Organic clotting / thickness variation
    var = 0.74 + 0.50 * noise
    r *= var
    g *= var
    b *= var

    if soot is not None:
        s = np.clip(soot, 0.0, 1.0)
        r = r * (1.0 - s) + 24.0 * s
        g = g * (1.0 - s) + 19.0 * s
        b = b * (1.0 - s) + 17.0 * s

    return np.stack([np.clip(r, 0, 255), np.clip(g, 0, 255), np.clip(b, 0, 255)], axis=-1)


def height_to_norsp(height: np.ndarray, alpha: np.ndarray, wetness: float = 1.0,
                    bump_strength: float = 3.2) -> np.ndarray:
    """Mius-Front norsp (R=Nx, G=Ny, B=wet specular, A=gloss/mask)."""
    gy, gx = np.gradient(height)
    nx = np.clip(128.0 - gx * 127.0 * bump_strength, 8.0, 248.0)
    ny = np.clip(128.0 - gy * 127.0 * bump_strength, 8.0, 248.0)
    mask = np.clip(alpha, 0.0, 1.0)
    spec = np.clip((32.0 + 98.0 * (height ** 0.7)) * wetness * mask, 0.0, 175.0)
    gloss_a = np.clip((42.0 + 190.0 * (height ** 0.6)) * wetness * mask, 0.0, 245.0)
    return np.stack([nx, ny, spec, gloss_a], axis=-1).astype(np.uint8)


def paint_splatter_tile(sz: int, seed: int, style: str = 'sm_cluster') -> tuple:
    """Organic fluid-impact blood splatters, coagulating venous pools, and 155mm HE blast stains."""
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:sz, 0:sz].astype(np.float32)
    u = (xx / (sz - 1)) * 2.0 - 1.0
    v = (yy / (sz - 1)) * 2.0 - 1.0
    r = np.hypot(u, v)
    ang = np.arctan2(v, u)

    n_coarse = fbm2d(sz, sz, rng, octaves=(4, 8, 16, 32))
    n_coarse2 = fbm2d(sz, sz, rng, octaves=(4, 8, 16, 32))
    n_fine = fbm2d(sz, sz, rng, octaves=(12, 24, 48, 96))

    # Multi-scale domain-warped coordinates so NO blob ever reads as a geometric circle!
    wu = u + (n_coarse - 0.5) * 0.28 + (n_fine - 0.5) * 0.09
    wv = v + (n_coarse2 - 0.5) * 0.28 + (n_fine - 0.5) * 0.09
    wr = np.hypot(wu, wv)

    density = np.zeros((sz, sz), dtype=np.float32)
    soot = np.zeros((sz, sz), dtype=np.float32)

    def add_organic_splat(cx, cy, rx, ry, theta, strength=1.0, warp_amt=0.22, spiky=0.18):
        ct, st = math.cos(theta), math.sin(theta)
        du = (u + (n_coarse - 0.5) * warp_amt + (n_fine - 0.5) * 0.06) - cx
        dv = (v + (n_coarse2 - 0.5) * warp_amt + (n_fine - 0.5) * 0.06) - cy
        lu = du * ct + dv * st
        lv = -du * st + dv * ct
        lang = np.arctan2(lv, lu)
        # Crown-splash irregularity
        crown = 1.0 + spiky * np.sin(lang * rng.uniform(5, 9) + rng.uniform(0, 6.28)) * (0.4 + 0.6 * n_fine)
        d = np.hypot(lu / np.maximum(rx * crown, 1e-4), lv / np.maximum(ry * crown, 1e-4))
        w = np.clip(1.0 - (d - 0.52) * 4.2, 0.0, 1.0)
        w = w * w * (3.0 - 2.0 * w)
        # Break up interior subtly so it reads like uneven liquid film
        w *= (0.72 + 0.38 * n_fine)
        nonlocal density
        density = np.maximum(density, np.clip(w * strength, 0.0, 1.0))

    def add_droplet(cx, cy, rx, ry, theta, strength=0.9):
        ct, st = math.cos(theta), math.sin(theta)
        du = (u + (n_fine - 0.5) * 0.03) - cx
        dv = (v + (n_coarse - 0.5) * 0.03) - cy
        lu = du * ct + dv * st
        lv = -du * st + dv * ct
        d = np.hypot(lu / max(rx, 1e-4), lv / max(ry, 1e-4))
        w = np.clip(1.0 - (d - 0.55) * 6.5, 0.0, 1.0)
        nonlocal density
        density = np.maximum(density, w * strength)

    def add_ray(cx, cy, theta, length, width0, width1, strength=0.92):
        ct, st = math.cos(theta), math.sin(theta)
        du = (u + (n_fine - 0.5) * 0.045) - cx
        dv = (v + (n_coarse2 - 0.5) * 0.045) - cy
        along = du * ct + dv * st
        perp = np.abs(-du * st + dv * ct)
        t = np.clip(along / max(length, 1e-4), 0.0, 1.0)
        valid = (along >= -0.02) & (along <= length)
        w_cur = width0 * (1.0 - t) + width1 * t
        # Natural pinch-off / beading along outer half of fluid finger
        bead = 0.65 + 0.55 * np.sin(t * rng.uniform(14.0, 26.0) + n_fine * 4.0)
        val = np.clip(1.0 - perp / np.maximum(w_cur, 1e-4), 0.0, 1.0)
        val = np.where(valid, val * np.where(t > 0.55, np.clip(bead, 0.0, 1.0), 1.0) * (1.0 - 0.30 * t), 0.0)
        nonlocal density
        density = np.maximum(density, val * strength)

    if style == 'sm_cluster':
        # Organic ragged arterial impact splash + scattered satellite droplets
        for i in range(4):
            cx, cy = rng.uniform(-0.20, 0.20), rng.uniform(-0.20, 0.20)
            rad = rng.uniform(0.11, 0.23) if i < 2 else rng.uniform(0.06, 0.14)
            add_organic_splat(cx, cy, rad, rad * rng.uniform(0.65, 1.35), rng.uniform(0, 6.28),
                              strength=rng.uniform(0.80, 1.0), warp_amt=0.26, spiky=0.22)
        for _ in range(20):
            th = rng.uniform(0, 6.28)
            add_ray(rng.uniform(-0.14, 0.14), rng.uniform(-0.14, 0.14), th,
                    rng.uniform(0.22, 0.64), rng.uniform(0.016, 0.040), 0.004,
                    strength=rng.uniform(0.60, 0.92))
        for _ in range(95):
            th = rng.uniform(0, 6.28)
            dist = rng.uniform(0.14, 0.82)
            rx = rng.uniform(0.009, 0.036) * (1.15 - 0.45 * dist)
            add_droplet(math.cos(th) * dist, math.sin(th) * dist, rx * rng.uniform(1.1, 2.2), rx,
                        th, strength=rng.uniform(0.50, 0.95))

    elif style == 'directional':
        # High-velocity bullet-exit cone spray (ragged core + sweeping fan of droplets)
        base_ang = rng.uniform(-0.35, 0.35)
        ox, oy = -0.34 * math.cos(base_ang), -0.34 * math.sin(base_ang)
        add_organic_splat(ox, oy, 0.24, 0.17, base_ang, strength=1.0, warp_amt=0.24, spiky=0.24)
        add_organic_splat(ox + 0.14 * math.cos(base_ang), oy + 0.14 * math.sin(base_ang),
                          0.16, 0.12, base_ang, strength=0.88, warp_amt=0.28, spiky=0.20)
        for _ in range(28):
            th = base_ang + rng.normal(0.0, 0.44)
            add_ray(ox, oy, th, rng.uniform(0.32, 1.02), rng.uniform(0.018, 0.046), 0.004,
                    strength=rng.uniform(0.62, 0.95))
        for _ in range(110):
            th = base_ang + rng.normal(0.0, 0.56)
            dist = rng.uniform(0.20, 1.18)
            cx = ox + math.cos(th) * dist
            cy = oy + math.sin(th) * dist
            if abs(cx) > 0.88 or abs(cy) > 0.88:
                continue
            rx = rng.uniform(0.009, 0.034)
            add_droplet(cx, cy, rx * rng.uniform(1.4, 2.9), rx, th, strength=rng.uniform(0.48, 0.94))

    elif style == 'pool':
        # Organic spreading venous pool (deep thick heart, translucent crimson-wet edge, uneven clotting lobes)
        lobe_mod = 0.0
        for k in range(2, 8):
            ph = rng.uniform(0, 6.28)
            amp = rng.uniform(0.04, 0.11) / (k * 0.55)
            lobe_mod = lobe_mod + amp * np.sin(k * ang + ph)
        rad_lim = 0.60 + lobe_mod + (n_coarse - 0.5) * 0.24
        pool_d = np.clip((rad_lim - wr) / 0.18, 0.0, 1.0)
        pool_d = pool_d * pool_d * (3.0 - 2.0 * pool_d)
        # Rich thickness gradient: thickest in core, thinner crimson seepage near rim
        core_thick = np.clip(1.0 - wr / 0.72, 0.0, 1.0) * 0.45 + 0.45
        density = np.clip(pool_d * core_thick * (0.76 + 0.42 * n_fine), 0.0, 1.0)
        for _ in range(36):
            th = rng.uniform(0, 6.28)
            dist = rng.uniform(0.50, 0.84)
            rx = rng.uniform(0.010, 0.034)
            add_droplet(math.cos(th) * dist, math.sin(th) * dist, rx * rng.uniform(1.0, 1.6), rx, th,
                        strength=rng.uniform(0.55, 0.90))

    elif style == 'blast_core':
        # Brutal 155mm HE direct-hit core: jagged asymmetric splash + tearing radial streaks + soot mix
        add_organic_splat(rng.uniform(-0.08, 0.08), rng.uniform(-0.08, 0.08),
                          0.42, 0.34, rng.uniform(0, 6.28), strength=1.0, warp_amt=0.34, spiky=0.28)
        for _ in range(4):
            th = rng.uniform(0, 6.28)
            d0 = rng.uniform(0.14, 0.30)
            add_organic_splat(math.cos(th) * d0, math.sin(th) * d0, 0.20, 0.14, th,
                              strength=0.88, warp_amt=0.30, spiky=0.25)
        for _ in range(42):
            th = rng.uniform(0, 6.28)
            add_ray(rng.uniform(-0.12, 0.12), rng.uniform(-0.12, 0.12), th,
                    rng.uniform(0.40, 0.90), rng.uniform(0.024, 0.060), 0.005,
                    strength=rng.uniform(0.68, 0.98))
        for _ in range(150):
            th = rng.uniform(0, 6.28)
            dist = rng.uniform(0.24, 0.88)
            rx = rng.uniform(0.010, 0.038)
            add_droplet(math.cos(th) * dist, math.sin(th) * dist, rx * rng.uniform(1.5, 3.2), rx,
                        th, strength=rng.uniform(0.52, 0.96))
        soot = np.clip((0.46 - wr) * 0.55 + (n_fine - 0.58) * 0.45, 0.0, 0.34) * (density > 0.1)

    elif style == 'blast_ring':
        # Asymmetric chaotic HE blast scatter (clustered splashes + misted streaks, no circular donut hole!)
        for _ in range(7):
            th = rng.uniform(0, 6.28)
            dist = rng.uniform(0.22, 0.56)
            add_organic_splat(math.cos(th) * dist, math.sin(th) * dist,
                              rng.uniform(0.10, 0.20), rng.uniform(0.06, 0.13), th,
                              strength=rng.uniform(0.55, 0.88), warp_amt=0.26, spiky=0.25)
        for _ in range(46):
            th = rng.uniform(0, 6.28)
            start_d = rng.uniform(0.08, 0.40)
            add_ray(math.cos(th) * start_d, math.sin(th) * start_d, th + rng.normal(0, 0.14),
                    rng.uniform(0.20, 0.52), rng.uniform(0.012, 0.032), 0.003,
                    strength=rng.uniform(0.45, 0.85))
        for _ in range(210):
            th = rng.uniform(0, 6.28)
            dist = rng.uniform(0.10, 0.88)
            rx = rng.uniform(0.008, 0.030)
            add_droplet(math.cos(th) * dist, math.sin(th) * dist, rx * rng.uniform(1.4, 3.1), rx,
                        th, strength=rng.uniform(0.42, 0.90))
        # Fine outer aerosol mist speckles
        mist_specks = np.clip((n_fine - 0.55) * 2.8, 0.0, 1.0) * np.clip(1.0 - r / 0.90, 0.0, 1.0) * 0.48
        density = np.maximum(density, mist_specks)
        soot = np.clip((n_coarse - 0.52) * 0.38, 0.0, 0.26) * (density > 0.05)

    border_fade = np.clip((0.94 - np.maximum(np.abs(u), np.abs(v))) / 0.10, 0.0, 1.0)
    density = np.clip(density * border_fade, 0.0, 1.0)
    alpha = np.clip((density - 0.05) / 0.38, 0.0, 1.0) ** 0.76
    if style == 'blast_ring':
        alpha *= 0.86

    rgb = colorize_blood(density, n_fine, soot=soot, arterial_boost=0.25 if style != 'pool' else 0.05)
    rgba = np.concatenate([rgb, (alpha * 255.0)[..., None]], axis=-1).astype(np.uint8)
    norsp = height_to_norsp(density, alpha, wetness=1.25 if style in ('pool', 'blast_core') else 1.05, bump_strength=3.6)
    return rgba, norsp


def paint_mist_or_fan_tile(sz: int, seed: int, is_fan: bool = False) -> tuple:
    """Render aerial arterial mist (is_fan=False) or jagged erupting HE blood fountain (is_fan=True)."""
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:sz, 0:sz].astype(np.float32)
    u = (xx / (sz - 1)) * 2.0 - 1.0
    v = (yy / (sz - 1)) * 2.0 - 1.0

    n1 = fbm2d(sz, sz, rng, octaves=(4, 8, 16, 32))
    n2 = fbm2d(sz, sz, rng, octaves=(10, 20, 40, 80))

    if not is_fan:
        # Airy, rich crimson arterial aerosol puff with micro-droplets inside
        r = np.hypot(u + (n1 - 0.5) * 0.36, v + (n2 - 0.5) * 0.36)
        cloud = np.clip(1.0 - r / 0.84, 0.0, 1.0) ** 1.45
        wisps = np.clip(cloud * (0.58 + 0.85 * n2), 0.0, 1.0)
        specks = np.clip((n2 - 0.62) * 4.5, 0.0, 1.0) * np.clip(1.0 - r / 0.90, 0.0, 1.0)
        density = np.clip(wisps * 0.78 + specks * 0.68, 0.0, 1.0)
        alpha = np.clip(density * 0.92, 0.0, 0.94)
        rgb = colorize_blood(density * 0.72, n2, arterial_boost=0.55)
    else:
        # Violent upward-erupting ragged fluid jets (zero flat top edge!)
        h_frac = np.clip((0.92 - v) / 1.75, 0.0, 1.0)
        # Ragged top height varies wildly across X so fluid tongues reach different heights!
        top_lim = 0.55 + 0.42 * n1 + 0.16 * np.sin(u * 13.0 + seed)
        vert_mask = np.clip((top_lim - h_frac) / 0.22, 0.0, 1.0) * np.clip(h_frac * 5.5, 0.0, 1.0)
        fan_w = 0.18 + 0.66 * (h_frac ** 0.78)
        horiz = np.abs(u + (n1 - 0.5) * 0.30) / fan_w
        envelope = np.clip(1.0 - horiz, 0.0, 1.0) ** 1.15 * vert_mask
        jet_ang = np.arctan2(1.0 - v + 0.12, u)
        jets = 0.45 + 0.55 * np.sin(jet_ang * rng.uniform(16.0, 24.0) + n1 * 7.0)
        density = np.clip(envelope * (0.48 + 0.85 * jets * n2 + 0.30 * n2), 0.0, 1.0)
        # High-velocity escaping fluid tongues & droplets at top & flanks
        for _ in range(70):
            hf = rng.uniform(0.12, 0.92)
            cy = 0.92 - hf * 1.75
            cx = rng.uniform(-0.80, 0.80) * (0.22 + 0.78 * hf)
            rad = rng.uniform(0.012, 0.040)
            d = np.hypot((u - cx) / rad, (v - cy) / (rad * rng.uniform(1.6, 3.2)))
            w = np.clip(1.0 - d, 0.0, 1.0) ** 1.4
            density = np.maximum(density, w * rng.uniform(0.60, 0.98))
        alpha = np.clip((density - 0.05) / 0.42, 0.0, 1.0) ** 0.82
        rgb = colorize_blood(density * 0.85, n2, arterial_boost=0.45)

    border = np.clip((0.94 - np.maximum(np.abs(u), np.abs(v))) / 0.08, 0.0, 1.0)
    alpha *= border
    rgba = np.concatenate([rgb, (alpha * 255.0)[..., None]], axis=-1).astype(np.uint8)
    norsp = height_to_norsp(density * border, alpha, wetness=1.0, bump_strength=2.5)
    return rgba, norsp


def paint_debris_tile(sz: int, seed: int, kind: str) -> tuple:
    """Render 128x128 ballistic particle tile: 'droplet', 'streak', 'chunk', or 'rag'."""
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:sz, 0:sz].astype(np.float32)
    u = (xx / (sz - 1)) * 2.0 - 1.0
    v = (yy / (sz - 1)) * 2.0 - 1.0
    ang = np.arctan2(v, u)

    n1 = fbm2d(sz, sz, rng, octaves=(4, 8, 16, 32))
    n2 = fbm2d(sz, sz, rng, octaves=(8, 16, 32, 64))

    density = np.zeros((sz, sz), dtype=np.float32)
    height = np.zeros((sz, sz), dtype=np.float32)

    if kind == 'droplet':
        # Tight cluster of 3-6 irregular flying arterial drops
        for i in range(rng.integers(3, 7)):
            cx = rng.uniform(-0.42, 0.42) if i > 0 else rng.uniform(-0.12, 0.12)
            cy = rng.uniform(-0.42, 0.42) if i > 0 else rng.uniform(-0.12, 0.12)
            rx = rng.uniform(0.18, 0.34) if i == 0 else rng.uniform(0.07, 0.17)
            ry = rx * rng.uniform(0.75, 1.55)
            th = rng.uniform(0, 6.28)
            ct, st = math.cos(th), math.sin(th)
            lu = (u - cx) * ct + (v - cy) * st
            lv = -(u - cx) * st + (v - cy) * ct
            d = np.hypot(lu / rx, lv / ry) + (n1 - 0.5) * 0.34
            h = np.clip(1.0 - d, 0.0, 1.0)
            density = np.maximum(density, np.clip(h * 2.5, 0.0, 1.0))
            height = np.maximum(height, np.sqrt(np.clip(h, 0.0, 1.0)))
        alpha = np.clip((density - 0.08) / 0.30, 0.0, 1.0)
        rgb = colorize_blood(density * 0.78, n2, arterial_boost=0.55)
        norsp = height_to_norsp(height, alpha, wetness=1.35, bump_strength=4.5)

    elif kind == 'streak':
        # High-velocity broken arterial spray burst (2-3 ragged fluid ribbons + trailing droplet swarm!)
        base_th = rng.uniform(-0.55, 0.55)
        for k in range(3):
            th = base_th + rng.normal(0.0, 0.24)
            ct, st = math.cos(th), math.sin(th)
            off_v = rng.uniform(-0.28, 0.28)
            lu = u * ct + v * st
            lv = -u * st + v * ct - off_v
            curve = rng.uniform(0.06, 0.16) * np.sin(lu * rng.uniform(2.2, 3.8) + rng.uniform(0, 6.28))
            w_rib = rng.uniform(0.04, 0.09) * (1.0 - 0.45 * np.abs(lu)) + (n1 - 0.5) * 0.07
            d_perp = np.abs(lv - curve) / np.maximum(w_rib, 0.015)
            d_end = np.clip((rng.uniform(0.65, 0.88) - np.abs(lu)) / 0.24, 0.0, 1.0)
            # Break up ribbon into beads + splashes
            beads = np.clip(0.45 + 0.85 * n2, 0.0, 1.0)
            rib = np.clip((1.0 - d_perp) * d_end * beads, 0.0, 1.0)
            density = np.maximum(density, rib * rng.uniform(0.75, 1.0))
        # Trailing spray droplets
        for _ in range(18):
            cx, cy = rng.uniform(-0.75, 0.75), rng.uniform(-0.65, 0.65)
            rx = rng.uniform(0.03, 0.09)
            ct, st = math.cos(base_th), math.sin(base_th)
            lu = (u - cx) * ct + (v - cy) * st
            lv = -(u - cx) * st + (v - cy) * ct
            d = np.hypot(lu / (rx * 1.9), lv / rx) + (n2 - 0.5) * 0.25
            density = np.maximum(density, np.clip((1.0 - d) * 2.0, 0.0, 0.95))
        height = np.sqrt(np.clip(density, 0.0, 1.0))
        alpha = np.clip((density - 0.08) / 0.34, 0.0, 1.0)
        rgb = colorize_blood(density * 0.72, n2, arterial_boost=0.55)
        norsp = height_to_norsp(height, alpha, wetness=1.25, bump_strength=3.6)

    elif kind == 'chunk':
        # Jagged, sculpted dark crimson meat/tissue chunk for 155mm HE blasts
        lobe = np.zeros_like(ang)
        for k in range(2, 6):
            lobe += (rng.uniform(0.08, 0.16) / (k * 0.55)) * np.sin(k * ang + rng.uniform(0, 6.28))
        ax = rng.uniform(0.54, 0.76)
        ay = rng.uniform(0.36, 0.62)
        th = rng.uniform(0, 6.28)
        ct, st = math.cos(th), math.sin(th)
        lu = u * ct + v * st
        lv = -u * st + v * ct
        rad = np.hypot(lu / ax, lv / ay)
        lim = 0.80 + lobe + (n1 - 0.5) * 0.40
        inside = np.clip((lim - rad) / 0.12, 0.0, 1.0)
        height = np.clip(inside * (0.45 + 0.55 * n2) * np.sqrt(np.clip(1.0 - (rad / np.maximum(lim, 0.2)) ** 2, 0.0, 1.0) + 0.18), 0.0, 1.0)
        alpha = np.clip((inside - 0.12) / 0.22, 0.0, 1.0)
        # Rich dark crimson muscle + deep venous clots + subtle pale sinew/bone highlights so it reads as tissue, not rocks!
        dark_meat = np.array([104.0, 16.0, 14.0], dtype=np.float32)
        clot_blk  = np.array([ 46.0,  7.0,  7.0], dtype=np.float32)
        sinew     = np.array([145.0, 88.0, 74.0], dtype=np.float32)
        t_sinew = np.clip((n2 - 0.66) * 3.8, 0.0, 0.58)[..., None]
        t_dark = np.clip(n1, 0.0, 1.0)[..., None]
        base = clot_blk * (1.0 - t_dark) + dark_meat * t_dark
        base = base * (1.0 - t_sinew) + sinew * t_sinew
        gy, gx = np.gradient(height)
        shade = np.clip(0.82 - gx * 1.9 - gy * 2.3, 0.42, 1.32)[..., None]
        rgb = np.clip(base * shade, 0, 255)
        norsp = height_to_norsp(height, alpha, wetness=1.25, bump_strength=5.2)

    elif kind == 'rag':
        # Tattered, blood-soaked uniform cloth scrap (field-grey / khaki wool + rich crimson blood + singed edges)
        th = rng.uniform(0, 6.28)
        ct, st = math.cos(th), math.sin(th)
        lu = u * ct + v * st
        lv = -u * st + v * ct
        half_x = rng.uniform(0.46, 0.74)
        half_y = rng.uniform(0.22, 0.42)
        warp_x = (n1 - 0.5) * 0.30 + (n2 - 0.5) * 0.16
        warp_y = (n2 - 0.5) * 0.28
        dx = np.abs(lu) - (half_x + warp_x)
        dy = np.abs(lv) - (half_y + warp_y)
        sdf = np.maximum(dx, dy)
        inside = np.clip(-sdf / 0.08, 0.0, 1.0)
        alpha = np.clip((inside - 0.10) / 0.20, 0.0, 1.0)
        cloth_col = np.array([78.0, 82.0, 70.0], dtype=np.float32) if (seed % 2 == 0) else np.array([98.0, 90.0, 66.0], dtype=np.float32)
        weave = 0.84 + 0.32 * n2
        cloth_rgb = cloth_col * weave[..., None]
        blood_mask = np.clip((n1 - 0.32) * 2.3, 0.0, 0.82)[..., None]
        blood_rgb = np.array([82.0, 11.0, 10.0], dtype=np.float32)
        char_mask = np.clip((0.12 + sdf) * 5.0, 0.0, 0.65)[..., None]
        rgb = cloth_rgb * (1.0 - blood_mask) + blood_rgb * blood_mask
        rgb = rgb * (1.0 - char_mask) + np.array([22.0, 19.0, 17.0], dtype=np.float32) * char_mask
        rgb = np.clip(rgb, 0, 255)
        height = inside * (0.3 + 0.4 * n2)
        norsp = height_to_norsp(height, alpha, wetness=0.5, bump_strength=3.0)

    border = np.clip((0.94 - np.maximum(np.abs(u), np.abs(v))) / 0.08, 0.0, 1.0)
    alpha *= border
    rgba = np.concatenate([rgb, (alpha * 255.0)[..., None]], axis=-1).astype(np.uint8)
    return rgba, norsp


def build_gore_atlas():
    """Compose two 1024x1024 atlases (every strip is 4-wide matching vanilla u17..20=[4,1,0,2]):
      1. trans_gore_01_dift / bump_gore_01_norsp  (ground splatters, venous pools, HE blast cores, HE blast scatter rings)
      2. trans_gore_02_dift / bump_gore_02_norsp  (arterial mists, erupting HE fountains, droplets, streaks, HE gore chunks, rags)
    """
    # --- Atlas 1: Ground Decals (4 rows x 4 cols of 256x256) ---
    d1 = np.zeros((1024, 1024, 4), dtype=np.uint8)
    n1 = np.zeros((1024, 1024, 4), dtype=np.uint8)
    n1[:, :, 0] = 128
    n1[:, :, 1] = 128

    # Row 0 (v=0.00): 4 crisp small/medium ground splatters
    for col, (st, sd) in enumerate([('sm_cluster', 101), ('directional', 102), ('sm_cluster', 103), ('directional', 104)]):
        r, n = paint_splatter_tile(256, sd, style=st)
        d1[0:256, col*256:(col+1)*256] = r
        n1[0:256, col*256:(col+1)*256] = n

    # Row 1 (v=0.25): 4 distinct deep coagulating venous blood pools
    for col, sd in enumerate([201, 202, 205, 206]):
        r, n = paint_splatter_tile(256, sd, style='pool')
        d1[256:512, col*256:(col+1)*256] = r
        n1[256:512, col*256:(col+1)*256] = n

    # Row 2 (v=0.50): 4 distinct brutal 155mm HE blast cores
    for col, sd in enumerate([211, 212, 213, 214]):
        r, n = paint_splatter_tile(256, sd, style='blast_core')
        d1[512:768, col*256:(col+1)*256] = r
        n1[512:768, col*256:(col+1)*256] = n

    # Row 3 (v=0.75): 4 distinct wide chaotic HE blast scatter rings
    for col, sd in enumerate([221, 222, 223, 224]):
        r, n = paint_splatter_tile(256, sd, style='blast_ring')
        d1[768:1024, col*256:(col+1)*256] = r
        n1[768:1024, col*256:(col+1)*256] = n

    Image.fromarray(d1, mode='RGBA').save(os.path.join(OUT_DIR, 'trans_gore_01_dift.png'))
    Image.fromarray(n1, mode='RGBA').save(os.path.join(OUT_DIR, 'bump_gore_01_norsp.png'))

    # --- Atlas 2: Aerial Mist, Fountains, Ballistic Droplets/Streaks & HE Gore Chunks/Rags ---
    d2 = np.zeros((1024, 1024, 4), dtype=np.uint8)
    n2 = np.zeros((1024, 1024, 4), dtype=np.uint8)
    n2[:, :, 0] = 128
    n2[:, :, 1] = 128

    # Row 0 (v=0.00): 4 airy crimson arterial mist puffs
    for col, sd in enumerate([301, 302, 305, 306]):
        r, n = paint_mist_or_fan_tile(256, sd, is_fan=False)
        d2[0:256, col*256:(col+1)*256] = r
        n2[0:256, col*256:(col+1)*256] = n

    # Row 1 (v=0.25): 4 ragged erupting HE arterial spray fountains
    for col, sd in enumerate([311, 312, 313, 314]):
        r, n = paint_mist_or_fan_tile(256, sd, is_fan=True)
        d2[256:512, col*256:(col+1)*256] = r
        n2[256:512, col*256:(col+1)*256] = n

    # Row 2a (v=0.50, h=128): left 4 = flying arterial droplets, right 4 = ballistic spray streak clusters
    for col in range(4):
        r, n = paint_debris_tile(128, 401 + col, 'droplet')
        d2[512:640, col*128:(col+1)*128] = r
        n2[512:640, col*128:(col+1)*128] = n
    for col in range(4):
        r, n = paint_debris_tile(128, 411 + col, 'streak')
        d2[512:640, (4+col)*128:(5+col)*128] = r
        n2[512:640, (4+col)*128:(5+col)*128] = n

    # Row 2b (v=0.625, h=128): left 4 = dark meaty HE gore chunks, right 4 = tattered blood-soaked uniform rags
    for col in range(4):
        r, n = paint_debris_tile(128, 501 + col, 'chunk')
        d2[640:768, col*128:(col+1)*128] = r
        n2[640:768, col*128:(col+1)*128] = n
    for col in range(4):
        r, n = paint_debris_tile(128, 511 + col, 'rag')
        d2[640:768, (4+col)*128:(5+col)*128] = r
        n2[640:768, (4+col)*128:(5+col)*128] = n

    # Row 3 (v=0.75, h=256): 4 crisp mid-air directional arterial burst splatters
    for col, sd in enumerate([601, 602, 603, 604]):
        r, n = paint_splatter_tile(256, sd, style='directional')
        d2[768:1024, col*256:(col+1)*256] = r
        n2[768:1024, col*256:(col+1)*256] = n

    Image.fromarray(d2, mode='RGBA').save(os.path.join(OUT_DIR, 'trans_gore_02_dift.png'))
    Image.fromarray(n2, mode='RGBA').save(os.path.join(OUT_DIR, 'bump_gore_02_norsp.png'))
    print(f"Saved trans_gore_01/02 + bump_gore_01/02 in {OUT_DIR}")


def upgrade_hblood_and_hburn():
    """Upgrade vanilla trans_hblood_dift and trans_hburn_dift in-place (100% UV-compatible)."""
    tex_hum = os.path.join(ROOT, 'data', 'common', 'shared', 'packed_data', 'tex_humans.flatdata')

    # 1. trans_hblood_dift: strip faint rectangular crop-box noise, enrich dusty pink -> rich wet crimson-burgundy
    hb_png = atf1_to_png(tex_hum, 'trans_hblood_dift', VANILLA_DIR)
    arr = np.array(Image.open(hb_png).convert('RGBA'), dtype=np.float32)
    a = arr[:, :, 3] / 255.0
    clean_a = np.clip((a - 0.08) / 0.74, 0.0, 1.0)
    rng = np.random.default_rng(777)
    clot_noise = fbm2d(1024, 1024, rng, octaves=(16, 32, 64, 128))
    lum = (0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]) / 255.0
    thickness = np.clip(clean_a * (1.15 - 0.45 * lum), 0.0, 1.0)
    new_rgb = colorize_blood(thickness, clot_noise, arterial_boost=0.22)
    new_a = np.clip((clean_a ** 0.76) * 1.12, 0.0, 0.94)
    out_hb = np.concatenate([new_rgb, (new_a * 255.0)[..., None]], axis=-1).astype(np.uint8)
    out_hb_path = os.path.join(OUT_DIR, 'trans_hblood_dift.png')
    Image.fromarray(out_hb, mode='RGBA').save(out_hb_path)
    print(f"Saved {out_hb_path}")

    # 2. trans_hburn_dift: deepen grey dust into authentic blackened blast/flamethrower char
    hburn_png = atf1_to_png(tex_hum, 'trans_hburn_dift', VANILLA_DIR)
    burn = np.array(Image.open(hburn_png).convert('RGBA'), dtype=np.float32)
    b_rgb = burn[:, :, :3]
    b_a = burn[:, :, 3]
    dark_rgb = np.stack([
        np.clip((b_rgb[:, :, 0] / 255.0) ** 2.1 * 102.0, 8.0, 118.0),
        np.clip((b_rgb[:, :, 1] / 255.0) ** 2.2 * 88.0,  6.0, 102.0),
        np.clip((b_rgb[:, :, 2] / 255.0) ** 2.3 * 76.0,  5.0,  90.0),
    ], axis=-1)
    dark_a = np.clip(b_a * 1.16, 0.0, 255.0)
    out_burn = np.concatenate([dark_rgb, dark_a[..., None]], axis=-1).astype(np.uint8)
    out_burn_path = os.path.join(OUT_DIR, 'trans_hburn_dift.png')
    Image.fromarray(out_burn, mode='RGBA').save(out_burn_path)
    print(f"Saved {out_burn_path}")


def regrade_corpse_textures():
    """Smoothly replace vanilla neon-red airbrush dots on static ostov corpses with grounded dark crimson soak."""
    tex_hum = os.path.join(ROOT, 'data', 'common', 'shared', 'packed_data', 'tex_humans.flatdata')
    rng = np.random.default_rng(909)

    for name in ('reg_ghum_body_sum_dift', 'reg_rhum_body_sum_dift', 'reg_ghum_body_dift', 'reg_rhum_body_dift'):
        src_png = atf1_to_png(tex_hum, name, VANILLA_DIR)
        arr = np.array(Image.open(src_png).convert('RGB'), dtype=np.float32)
        h, w, _ = arr.shape
        r, g, b = arr[:, :, 0], arr[:, :, 1], arr[:, :, 2]

        is_winter = '_sum_' not in name
        max_gb = np.maximum(g, b)
        red_excess = r - max_gb
        ratio = r / (g + 8.0)

        # Gentle threshold: catches both summer bright-red spots and winter dark-red airbrush spots without touching skin
        exc_lo = 18.0 if is_winter else 24.0
        rat_lo = 1.38 if is_winter else 1.48
        blood_mask = np.clip((red_excess - exc_lo) / 38.0, 0.0, 1.0) * np.clip((ratio - rat_lo) / 0.55, 0.0, 1.0)

        # Organic cloth-soak breakup (no hard black cutoffs!)
        soak_n = fbm2d(h, w, rng, octaves=(12, 24, 48, 96))
        coag = np.clip(blood_mask * (0.62 + 0.65 * soak_n), 0.0, 0.88)

        # Preserve underlying uniform folds & skin shading while shifting neon-red -> rich deep venous crimson
        fold_shade = np.clip((r * 0.35 + g * 0.65) / 85.0, 0.45, 1.20)
        target_r = (86.0 - 28.0 * coag) * fold_shade * (0.78 + 0.42 * soak_n)
        target_g = (15.0 -  6.0 * coag) * fold_shade
        target_b = (13.0 -  5.0 * coag) * fold_shade

        out_r = r * (1.0 - coag) + target_r * coag
        out_g = g * (1.0 - coag) + target_g * coag
        out_b = b * (1.0 - coag) + target_b * coag

        out_arr = np.stack([np.clip(out_r, 0, 255), np.clip(out_g, 0, 255), np.clip(out_b, 0, 255)], axis=-1).astype(np.uint8)
        out_path = os.path.join(OUT_DIR, name + '.png')
        Image.fromarray(out_arr, mode='RGB').save(out_path)
        print(f"Saved {out_path} (regraded {int((coag > 0.15).sum()):,} blood pixels)")


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    os.makedirs(VANILLA_DIR, exist_ok=True)
    build_gore_atlas()
    upgrade_hblood_and_hburn()
    regrade_corpse_textures()


if __name__ == '__main__':
    main()
