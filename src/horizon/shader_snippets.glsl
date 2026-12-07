// =====================================================================================
// HORIZON LAYER (FX kinds 49 mushroom, 50 dome, 51 deck ring; sky / haze flash uniforms) -- to PASTE
// =====================================================================================
// Blocks (see INTEGRATION.md for the exact spots):
//   [HF1] functions for src/shaders/billboard.frag   (after fireRamp(), before main; needs hash21 only)
//   [HF2] the early-out branch inside billboard.frag main()
//   [HS0] uniforms for lighting.frag AND volumetric.frag (u_nuke_flash, u_nNukeGlow, u_nuke_glow)
//   [HS1] function for lighting.frag (after fbm) -> horizon_sky(), called at the end of skyColor()
//   [HS2] the line inside skyColor() just before `return col;`
//   [HV2] the lines inside volumetric.frag main(), just before `o_vol = vec4(col, ...)`
//   [HL1] the one-line hierarchy guard inside lighting.frag's light loop (far facades only)
// src/horizon/preview.py compiles exactly this text under #version 430.
//
// Vertex channel conventions (src/horizon/detonations.py):
//   FX 49 mushroom  camera-facing quad anchored at its BASE (uv.y 0 = horizon, 1 = top), uv.x across
//                   seed = shape seed;  p0 = boil phase 0..1 (exactly 1 cycle per loop -> frame 450 == frame 0)
//                   p1 = floor(opacity*1000) + maturity   (maturity 0 = young stem forming .. 0.999 = old, cold)
//   FX 50 dome      centred camera-facing quad; p0 = age 0..1 over the fireball life (1.2 s); p1 = brightness
//   FX 51 ring      world-xy quad on the deck underside; p0 = age 0..1; p1 = brightness
// All three output premultiplied (rgb*a, a) for the pass's (ONE, ONE_MINUS_SRC_ALPHA) blend; the dome and
// the ring keep alpha small (mostly additive light), the mushroom is a real occluding mass.
// -------------------------------------------------------------------------------------

// >>> PASTE [HF1] : functions (billboard.frag, after fireRamp) ------------------------------
float hz_hash11(float p){ p = fract(p*0.1031); p *= p+33.33; p *= p+p; return fract(p); }
float hz_vnoise(vec2 p){ vec2 i=floor(p), f=fract(p); f=f*f*(3.0-2.0*f);
    return mix(mix(hash21(i),hash21(i+vec2(1,0)),f.x), mix(hash21(i+vec2(0,1)),hash21(i+vec2(1,1)),f.x), f.y); }
float hz_fbm(vec2 p){ float a=0.5, s=0.0; for(int i=0;i<4;i++){ s+=a*hz_vnoise(p); p=p*2.07+vec2(2.3,5.1); a*=0.5;} return s; }
// palette (HDR, pre-haze): the horizon sky is ~0.05, the fires 1-5. A mushroom must read as a dark mass with a
// dim ember underside: everything here stays < 0.3 even for the young cloud.
const vec3 HZ_COLD   = vec3(0.011, 0.010, 0.017);   // cold grey-violet cloud body (top, lit by nothing)
const vec3 HZ_LOBE   = vec3(0.034, 0.025, 0.023);   // the faint lit lobes of the cap (ash-warm)
const vec3 HZ_EMBER  = vec3(0.62, 0.17, 0.045);     // ember glow under the cap / at the stem base
const vec3 HZ_WHITE  = vec3(1.00, 0.98, 0.92);
const vec3 HZ_YELLOW = vec3(1.00, 0.74, 0.30);
const vec3 HZ_ORANGE = vec3(0.85, 0.26, 0.05);
// Returns true when `kind` is a horizon FX kind; `color` is premultiplied (rgb*a, a).
bool horizon_fx(int kind, vec2 uv, float seed, float p0, float p1, float time, out vec4 color){
    color = vec4(0.0);
    if (kind == 49) {
        // ------------------------------------------------ distant mushroom cloud (cap + stem + skirt)
        float op = floor(p1) / 1000.0;                       // opacity
        float m  = fract(p1);                                // maturity 0 young .. 1 old
        vec2 p = vec2(uv.x * 2.0 - 1.0, uv.y);               // x -1..1 across, y 0 base .. 1 top
        float ph = p0 * 6.2831853;
        vec2 boil = vec2(cos(ph), sin(ph)) * 0.35;           // closed circular drift of the noise domain
        float s1 = seed * 17.0, s2 = seed * 9.0;
        float n1 = hz_fbm(p * vec2(2.6, 3.4) + s1 + boil);
        float n2 = hz_fbm(p * vec2(6.0, 8.0) - s2 - boil.yx * 0.7);
        float dn = (n1 - 0.5) * 0.20 + (n2 - 0.5) * 0.07;    // edge displacement (soft, boiling)
        // geometry in uv units: young clouds are lower and squatter, old ones tall with a wide flat cap
        float yc = mix(0.40, 0.66, m);                       // cap centre height
        float rx = mix(0.30, 0.52, m) * (0.88 + 0.24 * hz_hash11(seed * 3.1));
        float ry = rx * mix(0.62, 0.40, m);
        vec2 dc = (p - vec2(dn * 0.6, yc)) / vec2(rx, ry);
        dc.y *= (dc.y > 0.0) ? 1.25 : 0.85;                  // flatter top, fuller belly
        float cap = 1.0 - length(dc) + dn * 1.6;             // > 0 inside
        float ws = mix(0.075, 0.115, m) * (1.0 + 0.9 * smoothstep(0.30, 0.0, p.y)) * (0.85 + 0.3 * hz_hash11(seed * 5.7));
        float sway = 0.05 * sin(p.y * 6.0 + seed * 11.0) * (0.3 + 0.7 * m);
        float stem = (1.0 - abs(p.x - sway + dn * 0.5) / ws) * 0.5 * step(p.y, yc + ry * 0.2);
        vec2 ds = (p - vec2(0.0, yc - ry * 1.05)) / vec2(rx * 0.66, ry * 0.42);
        float skirt = (1.0 - length(ds) + dn * 1.2) * 0.75;  // the torus skirt under the cap (old clouds mostly)
        skirt *= smoothstep(0.25, 0.7, m);
        float body = max(max(cap, stem), skirt);
        float a = smoothstep(-0.02, 0.16, body);
        // the top dissolves into the deck / the haze; the base hides behind the far city band
        a *= 1.0 - 0.75 * smoothstep(0.80, 1.0, p.y);
        a *= smoothstep(0.0, 0.06, p.y);
        a *= op;
        if (a < 0.004) return true;
        // colour
        float hot = mix(1.9, 0.45, smoothstep(0.0, 1.0, m));                      // young = bright ember
        float under = smoothstep(0.0, 0.35, cap) * smoothstep(yc + ry * 0.25, yc - ry * 0.75, p.y);   // cap underside
        float baseGlow = smoothstep(0.42, 0.0, p.y) * smoothstep(0.0, 0.3, body) * smoothstep(0.45, 0.0, abs(p.x));  // fires under the stem
        float lobes = smoothstep(0.38, 0.85, n2) * smoothstep(0.0, 0.30, cap) * smoothstep(yc - ry * 0.3, yc + ry * 0.6, p.y);
        vec3 col = HZ_COLD * (0.65 + 0.7 * n1);
        col += HZ_LOBE * lobes * (0.5 + 0.5 * hot);
        col += HZ_EMBER * (under * 0.30 + baseGlow * 0.045) * hot;
        col += HZ_EMBER * 0.025 * hot * smoothstep(0.2, 0.0, abs(p.x)) * smoothstep(yc, yc - ry * 2.0, p.y) * step(p.y, yc);   // lit stem core
        color = vec4(col * a, a * 0.92);
        return true;
    } else if (kind == 50) {
        // ------------------------------------------------ fresh fireball: pinpoint -> dome, white -> yellow -> deep orange
        float age = clamp(p0, 0.0, 1.0);
        vec2 q = uv * 2.0 - 1.0;
        float r = length(q);
        float R = mix(0.06, 0.92, pow(age, 0.42));                                  // dome radius (quad units)
        float pin = 1.0 - smoothstep(0.0, 0.07, age);                                // the 2-frame pinpoint
        vec3 col = mix(HZ_WHITE, HZ_YELLOW, smoothstep(0.05, 0.32, age));
        col = mix(col, HZ_ORANGE, smoothstep(0.30, 0.95, age));
        float I = mix(7.0, 0.22, smoothstep(0.0, 0.55, age)) * (1.0 + 3.0 * pin);
        I *= 1.0 - smoothstep(0.72, 1.0, age);                                       // hands over to the young mushroom (kind 49)
        float dome = smoothstep(R, R * 0.45, r) * (1.0 - 0.55 * smoothstep(-0.15, -0.9, q.y) * (1.0 - pin));   // flat-ish bottom
        float halo = exp(-r * r / (R * R * 1.6 + 1e-3)) * 0.35;
        float a = clamp(dome + halo, 0.0, 1.0) * p1;
        if (a * I < 0.003) return true;
        color = vec4(col * I * a, a * (0.55 - 0.3 * pin));
        return true;
    } else if (kind == 51) {
        // ------------------------------------------------ expanding ring of light on the cloud underside
        float age = clamp(p0, 0.0, 1.0);
        vec2 q = uv * 2.0 - 1.0;
        float r = length(q);
        float R = mix(0.08, 1.0, pow(age, 0.6));
        float ring = exp(-pow((r - R) * 7.0, 2.0)) * pow(1.0 - age, 1.4);
        float fill = smoothstep(R, R * 0.2, r) * pow(1.0 - age, 2.0) * 0.35;         // the inside stays faintly lit
        vec3 col = mix(HZ_WHITE, HZ_ORANGE, smoothstep(0.0, 0.5, age));
        float a = (ring + fill) * p1;
        if (a < 0.003) return true;
        color = vec4(col * a * 0.35, 0.0);                                           // additive
        return true;
    }
    return false;
}
// <<< end [HF1]

// >>> PASTE [HF2] : inside billboard.frag main(), right after `int kind = int(v_mat + 0.5);`
{ vec4 hc; if (horizon_fx(kind, v_uv, v_seed, v_p0, v_p1, u_time, hc)) { if (dot(hc, hc) < 1e-7) discard; o_color = hc; return; } }
// <<< end [HF2]

// >>> PASTE [HS0] : uniforms (lighting.frag AND volumetric.frag) ---------------------------
uniform vec4 u_nuke_flash;        // xy unit azimuth (world xy, camera -> detonation), z strength 0..1, w warmth 0..1 (white -> orange)
uniform int  u_nNukeGlow;         // <= 3 old detonations: persistent faint glow domes on the horizon
uniform vec4 u_nuke_glow[3];      // xy unit azimuth, z strength, w lobe exponent (azimuthal tightness)
// <<< end [HS0]

// >>> PASTE [HS1] : function (lighting.frag, after fbm) -------------------------------------
// Horizon detonations on the sky dome. `col` is skyColor()'s result so far, `deck` its deck coverage,
// `dir` the view ray. The fresh flash is a one-sided event: only the sky towards the detonation lights up
// (azimuthal lobe), the deck underside more than the clear gaps, the haze band at the horizon most.
vec3 horizon_sky(vec3 col, vec3 dir, float deck){
    vec2 h = normalize(dir.xy + vec2(1e-6, 0.0));
    float up = max(dir.z, 0.0);
    for (int i = 0; i < u_nNukeGlow; i++) {
        float c = max(dot(h, u_nuke_glow[i].xy), 0.0);
        float lobe = pow(c, u_nuke_glow[i].w);
        // a low dome: dies within ~2 deg of elevation, brighter where the deck is (it is lit from below)
        col += vec3(0.55, 0.20, 0.07) * u_nuke_glow[i].z * lobe * exp(-up * 32.0) * (0.55 + 0.45 * deck);
    }
    if (u_nuke_flash.z > 0.001) {
        float c = max(dot(h, u_nuke_flash.xy), 0.0);
        float lobe = pow(c, 110.0);                                                  // ~ +-8 deg half-width
        vec3 fc = mix(vec3(0.90, 0.93, 1.00), vec3(1.00, 0.56, 0.22), u_nuke_flash.w);
        float underside = (0.30 + 0.70 * deck) * exp(-up * 5.0);                     // the deck above the city catches it
        float band = exp(-up * 24.0);                                                // the haze band at the horizon
        col += fc * u_nuke_flash.z * (0.085 * lobe * underside + 0.06 * pow(c, 220.0) * band
                                      + 0.005 * pow(c, 14.0) * deck);                // + a wide whisper over the deck
    }
    return col;
}
// <<< end [HS1]

// >>> PASTE [HS2] : in lighting.frag skyColor(), just before `return col;` (after the flashTint / weather lines)
col = horizon_sky(col, dir, deck);
// <<< end [HS2]

// >>> PASTE [HV2] : in volumetric.frag main(), just before `o_vol = vec4(col, T * (1.0 - hazeA*0.0));`
if (u_nuke_flash.z > 0.001) {
    // the flash lights the haze on its side of the sky (long rays only: hazeA is already ~0 for near surfaces)
    vec2 hh = normalize(V.xy + vec2(1e-6, 0.0));
    float lobe = pow(max(dot(hh, u_nuke_flash.xy), 0.0), 110.0);
    vec3 fc = mix(vec3(0.90, 0.93, 1.00), vec3(1.00, 0.56, 0.22), u_nuke_flash.w);
    col += fc * u_nuke_flash.z * lobe * hazeA * 0.12 * (0.35 + 0.65 * T);
}
for (int i = 0; i < u_nNukeGlow; i++) {
    vec2 hh = normalize(V.xy + vec2(1e-6, 0.0));
    float lobe = pow(max(dot(hh, u_nuke_glow[i].xy), 0.0), u_nuke_glow[i].w);
    col += vec3(0.55, 0.20, 0.07) * u_nuke_glow[i].z * lobe * hazeA * 0.30 * smoothstep(3000.0, 9000.0, tmax) * (0.35 + 0.65 * T);
}
// <<< end [HV2]

// >>> PASTE [HL1] : lighting.frag, inside the light loop right after `else att = min(att, 0.30);`
// Horizon detonation (kind 2, radius > 5 km): only the FAR city gleams. Near objects (tower, crowd,
// quays, < 1.5 km) are left to the fires -> hierarchy. `depth` is the fragment's view depth.
if (kind == 2 && r > 5000.0) att *= smoothstep(1500.0, 4000.0, depth);
// <<< end [HL1]
