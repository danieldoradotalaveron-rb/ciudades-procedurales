// =====================================================================================
// WEATHER LAYER (material 86 bolt, FX kinds 43..47, sky / cloud deck snippet) -- to PASTE
// =====================================================================================
// Blocks (see INTEGRATION.md for the exact spots):
//   [WG1] functions for src/shaders/gbuffer.frag     (after fbm(), before main)
//   [WG2] the material branch inside gbuffer.frag main()
//   [WF1] function for src/shaders/billboard.frag    (after fireRamp(), before main)
//   [WF2] the early-out branch inside billboard.frag main()
//   [WS0] uniforms for lighting.frag AND volumetric.frag (u_sky_flash, u_cloud_drift)
//   [WS1] functions for lighting.frag (after fbm) -> weather_sky(), called at the end of skyColor()
//   [WS2] the two lines inside skyColor() just before `return col;`
//   [WV1] functions for volumetric.frag (after hazeTau)
//   [WV2] the lines inside volumetric.frag main(), just before `o_vol = vec4(col, ...)`
// src/weather/preview.py compiles exactly this text under #version 430 (WG in a forward-lit
// program, WF in a billboard program, WS/WV in a fullscreen program).
//
// Vertex channel conventions (src/weather/*.py):
//   FX 43 rain streak   quad along the fall vector, uv.x across 0..1, uv.y along (0 head / bottom, 1 tail)
//                       p0 = light factor (0..~2, CPU: nearest fires / flare / blast), p1 = alpha scale (distance)
//   FX 44 rain splash   ground quad (world xy), uv 0..1, p0 = light factor, p1 = age 0..1 (ring grows + fades)
//   FX 45 rain sheet    huge camera-facing quad far away, p0 = opacity, p1 = scroll cycles per loop (integer)
//   FX 46 leaflet       camera-facing quad, p0 = tumble phase 0..1, p1 = light factor + 10 * faction (0 EAST 1 WEST)
//   FX 47 landed leaflet ground quad (world xy, uv 0..1), p0 = yaw (rad), p1 = light factor + 10 * faction
//   mat 86 bolt         camera-facing ribbon, uv.x across 0..1, uv.y along, p0 = along fraction 0 top .. 1 tip,
//                       p1 = brightness (CPU: strike frame envelope x fade into the deck / at the tip)
// -------------------------------------------------------------------------------------

// >>> PASTE [WG1] : functions (gbuffer.frag, after fbm) -----------------------------------
const vec3 WX_BOLT_COL = vec3(0.72, 0.82, 1.00);
// Lightning bolt ribbon (mat 86): white-blue core, soft cold halo, no albedo (pure emission, thin class).
// Returns true when the fragment must be discarded.
bool weather_material(int mat, vec3 P, vec3 N, vec2 uv, float seed, float p0, float p1, float time,
                      inout vec3 albedo, inout vec3 emis, inout float rough, inout float thin, inout float wet) {
    if (mat == 86) {
        float x = (uv.x - 0.5) * 2.0;                                 // -1..1 across the ribbon
        float core = exp(-x * x * 9.0);
        float halo = exp(-x * x * 1.8) * 0.35;
        // the channel is not uniformly bright: beads along it (tortuosity) and a slightly hotter lower half
        float bead = 0.75 + 0.25 * sin(uv.y * 41.0 + seed * 50.0) * sin(uv.y * 17.0 + seed * 9.0);
        float I = p1 * bead * (0.85 + 0.3 * p0);
        if ((core + halo) * I < 0.03) return true;
        albedo = vec3(0.0); rough = 1.0; thin = 1.0; wet = 0.0;
        emis = WX_BOLT_COL * I * (core * 9.0 + halo * 2.0) + vec3(0.95, 0.97, 1.0) * I * core * core * 6.0;
        return false;
    }
    return false;
}
// <<< end [WG1]

// >>> PASTE [WG2] : branch inside gbuffer.frag main(), right before `o_albedo = vec4(albedo, rough);`
else if (mat == 86) {
    if (weather_material(mat, v_pos, N, v_uv, seed, v_p0, v_p1, u_time, albedo, emis, rough, thin, wet)) discard;
}
// <<< end [WG2]

// >>> PASTE [WF1] : function (billboard.frag, after fireRamp) ------------------------------
float wx_hash11(float p){ p = fract(p*0.1031); p *= p+33.33; p *= p+p; return fract(p); }
// value noise tileable with integer period `per` (so scrolling by exactly `per` closes the loop)
float wx_tnoise(vec2 p, vec2 per){
    vec2 i = floor(p), f = fract(p); f = f*f*(3.0-2.0*f);
    vec2 i0 = mod(i, per), i1 = mod(i + 1.0, per);
    float a = hash21(i0), b = hash21(vec2(i1.x, i0.y)), c = hash21(vec2(i0.x, i1.y)), d = hash21(i1);
    return mix(mix(a, b, f.x), mix(c, d, f.x), f.y);
}
// Leaflet face: rectangle in -1..1 coords with two printed bands (text lines, nothing legible).
// `back` = reverse side (blank). Returns premultiplied colour of the paper.
vec3 wx_leaflet_paper(vec2 q, float faction, float seed, bool back){
    vec3 paper = faction > 0.5 ? vec3(0.90, 0.90, 0.87) : vec3(0.86, 0.80, 0.66);     // WEST off-white / EAST bone
    vec3 ink   = faction > 0.5 ? vec3(0.12, 0.13, 0.15) : vec3(0.42, 0.11, 0.07);     // slate / rust
    float age = 0.85 + 0.15 * wx_hash11(seed * 7.3);                                  // some sheets dirtier
    vec3 c = paper * age;
    if (!back) {
        // header band + body band; the WEST sheet has a thin rule under the header
        float b1 = smoothstep(0.16, 0.10, abs(q.y - 0.42)) * step(abs(q.x), 0.72);
        float b2 = smoothstep(0.22, 0.16, abs(q.y + 0.15)) * step(abs(q.x), 0.80);
        float rule = faction > 0.5 ? smoothstep(0.05, 0.02, abs(q.y - 0.18)) * step(abs(q.x), 0.85) : 0.0;
        float bands = clamp(b1 * 0.9 + b2 * 0.6 + rule, 0.0, 1.0);
        c = mix(c, ink, bands);
    } else {
        c *= 0.82;
    }
    return c;
}
// Returns true when `kind` is a weather FX kind; `color` is premultiplied (rgb*a, a).
bool weather_fx(int kind, vec2 uv, float seed, float p0, float p1, float time, out vec4 color){
    color = vec4(0.0);
    if (kind == 43) {
        // ------------------------------------------------ rain streak
        float x = abs(uv.x * 2.0 - 1.0);
        float across = smoothstep(1.0, 0.0, x);
        float along = smoothstep(0.0, 0.18, uv.y) * smoothstep(1.0, 0.45, uv.y);     // bright head, tapering tail
        float light = p0;                                                             // CPU light factor
        float a = across * along * p1 * clamp(0.6 * light - 0.01, 0.0, 0.9);     // ~0 in the dark: no veil
        if (a < 0.004) return true;
        vec3 col = vec3(0.66, 0.70, 0.78) * (0.12 + 0.9 * light);                       // neutral pale; warms with the light
        col = mix(col, col * vec3(1.15, 0.92, 0.75), clamp(light * 0.5, 0.0, 0.7));
        color = vec4(col * a, a * 0.85);
        return true;
    } else if (kind == 44) {
        // ------------------------------------------------ splash ring on wet ground
        vec2 p = uv * 2.0 - 1.0;
        float r = length(p);
        float age = clamp(p1, 0.0, 1.0);
        float R = 0.15 + 0.8 * age;
        float ring = exp(-pow((r - R) * 9.0, 2.0)) * (1.0 - age) * (1.0 - age);
        float crown = exp(-r * r * 30.0) * (1.0 - smoothstep(0.0, 0.35, age));
        float a = (ring * 0.6 + crown) * clamp(0.1 + p0, 0.0, 1.2) * 0.8;
        if (a < 0.01) return true;
        color = vec4(vec3(0.70, 0.74, 0.80) * (0.3 + 1.2 * p0) * a, a * 0.7);
        return true;
    } else if (kind == 45) {
        // ------------------------------------------------ distant rain sheet: faint vertical streak veil
        float cycles = max(floor(p1 + 0.5), 1.0);                                      // integer -> closes over the loop
        float per = 6.0;
        vec2 q = vec2(uv.x * 36.0 + seed * 40.0, uv.y * 3.0 + time * (per * cycles / 15.0));
        float n = wx_tnoise(q, vec2(1e6, per)) * 0.6 + wx_tnoise(q * vec2(2.0, 1.0) + 7.0, vec2(1e6, per)) * 0.4;      // y scale 1: the scroll stays an integer number of periods
        float edge = smoothstep(0.0, 0.25, uv.x) * smoothstep(1.0, 0.75, uv.x) * smoothstep(0.0, 0.35, uv.y) * smoothstep(1.0, 0.6, uv.y);
        float a = edge * p0 * smoothstep(0.35, 0.75, n) * 0.12;
        if (a < 0.003) return true;
        color = vec4(vec3(0.16, 0.17, 0.21) * a, a);
        return true;
    } else if (kind == 46) {
        // ------------------------------------------------ fluttering leaflet (camera-facing quad, tumble by p0)
        float faction = floor(p1 / 10.0 + 1e-3);
        float light = p1 - faction * 10.0;
        float a0 = p0 * 6.2831853;
        float ca = cos(a0);
        float sb = sin(a0 * 0.5 + seed * 6.0);
        vec2 q = uv * 2.0 - 1.0;
        // foreshortening about a tilted axis: width follows cos(a), height a slower cycle; slight shear
        float hx = 0.12 + 0.88 * abs(ca);
        float hy = 0.30 + 0.70 * abs(sb);
        q.x += q.y * 0.35 * sin(a0 + seed * 3.0);
        vec2 qq = vec2(q.x / hx, q.y / hy);
        if (abs(qq.x) > 1.0 || abs(qq.y) > 1.0) return true;
        float aa = (1.0 - smoothstep(0.85, 1.0, abs(qq.x))) * (1.0 - smoothstep(0.85, 1.0, abs(qq.y)));
        vec3 c = wx_leaflet_paper(qq, faction, seed, ca < 0.0);
        // the face catches the fires: cos-ish term from the tumble so the sheet twinkles while it turns
        float facing = 0.55 + 0.45 * abs(ca);
        vec3 col = c * mix(vec3(1.0), vec3(1.0, 0.74, 0.50), 0.5) * (0.02 + light * facing * 0.30) + c * 0.006;   // fire-lit paper
        color = vec4(col * aa, aa);
        return true;
    } else if (kind == 47) {
        // ------------------------------------------------ landed leaflet, flat on the ground
        float faction = floor(p1 / 10.0 + 1e-3);
        float light = p1 - faction * 10.0;
        vec2 q = uv * 2.0 - 1.0;
        float cy = cos(p0), sy = sin(p0);
        q = vec2(q.x * cy - q.y * sy, q.x * sy + q.y * cy) * 1.25;
        if (abs(q.x) > 1.0 || abs(q.y) > 1.0) return true;
        vec3 c = wx_leaflet_paper(q, faction, seed, wx_hash11(seed * 11.0) < 0.3);
        float wetdark = 0.75;                                                          // wet paper
        vec3 col = c * wetdark * (0.03 + light * 0.5);
        color = vec4(col, 1.0);
        return true;
    }
    return false;
}
// <<< end [WF1]

// >>> PASTE [WF2] : inside billboard.frag main(), right after `int kind = int(v_mat + 0.5);`
{ vec4 wc; if (weather_fx(kind, v_uv, v_seed, v_p0, v_p1, u_time, wc)) { if (wc.a < 0.003) discard; o_color = wc; return; } }
// <<< end [WF2]

// >>> PASTE [WS0] : uniforms (lighting.frag AND volumetric.frag) ---------------------------
uniform float u_sky_flash;      // 0..1 lightning: cold brightening of the cloud underside (Lightning.sky_flash(t))
uniform float u_cloud_drift;    // 0..1 = t / 15: the deck detail layer drifts one tile period per loop
// <<< end [WS0]

// >>> PASTE [WS1] : functions (lighting.frag, after fbm) -----------------------------------
const vec3 WX_FLASH_COL = vec3(0.62, 0.72, 1.00);
float wx_tnoise_sky(vec2 p, vec2 per){
    vec2 i = floor(p), f = fract(p); f = f*f*(3.0-2.0*f);
    vec2 i0 = mod(i, per), i1 = mod(i + 1.0, per);
    float a = hash21(i0), b = hash21(vec2(i1.x, i0.y)), c = hash21(vec2(i0.x, i1.y)), d = hash21(i1);
    return mix(mix(a, b, f.x), mix(c, d, f.x), f.y);
}
// 2-octave tileable fbm (period `per` cells) -- the drift below moves exactly one period per loop
float wx_fbm2(vec2 p, vec2 per){
    return 0.64 * wx_tnoise_sky(p, per) + 0.36 * wx_tnoise_sky(p * 2.0 + 3.7, per * 2.0);
}
// Cloud-underside detail + horizon glow + lightning flash.  `col` is skyColor()'s result so far,
// `deck` its deck coverage (0..1), `fireUnder` the fire light it computed for the underside (already
// scaled), `dir` the view ray.  The deck is a low, heavy sheet; its underside shows lobes and troughs,
// the troughs (thinner cloud) darker and bluer, the lobes catching the fire glow.
vec3 weather_sky(vec3 col, vec3 dir, float deck, vec3 fireUnder, float time){
    vec2 p = dir.xy / max(dir.z + 0.08, 0.02);
    const vec2 PER = vec2(6.0, 6.0);
    vec2 q = p * 1.9 + vec2(u_cloud_drift * PER.x, 0.0) + 11.0;         // drift along +x of the projected plane
    float n = wx_fbm2(q, PER);
    float lobes = smoothstep(0.30, 0.80, n);                            // 1 = belly of a lobe, 0 = trough
    float horizonGlow = exp(-max(dir.z, 0.0) * 6.0);
    // the detail layer: darken the troughs, warm the lobes where the fires reach them
    vec3 trough = col * 0.55 + vec3(0.000, 0.001, 0.004);
    vec3 lobe = col * 1.25 + fireUnder * 0.45 * (0.5 + 0.5 * horizonGlow);
    col = mix(col, mix(trough, lobe, lobes), deck * 0.85);
    // faint moonless glow towards the horizon over the city (ash-grey warm, under the deck only)
    float hz = exp(-max(dir.z, 0.0) * 11.0);
    col += vec3(0.020, 0.013, 0.010) * hz * (0.6 + 0.4 * deck);
    // lightning: cold sheet light on the underside, brightest in the lobes (more cloud to catch it)
    if (u_sky_flash > 0.001) {
        float under = (0.25 + 0.75 * deck) * (0.45 + 0.55 * lobes);
        col += WX_FLASH_COL * u_sky_flash * (0.09 * under + 0.012 * horizonGlow);
    }
    return col;
}
// <<< end [WS1]

// >>> PASTE [WS2] : in lighting.frag skyColor(), just before `return col;` (after the flashTint line)
col = weather_sky(col, dir, deck, fire * (0.6 + 0.4*w1), u_time);
// <<< end [WS2]

// >>> PASTE [WV1] : functions (volumetric.frag, after hazeTau) -----------------------------
float wx_tnoise_vol(vec2 p, vec2 per){
    vec2 i = floor(p), f = fract(p); f = f*f*(3.0-2.0*f);
    vec2 i0 = mod(i, per), i1 = mod(i + 1.0, per);
    // volumetric.frag has no hash21: cheap sin hash (per-cell constant, fine for a veil)
    #define WXH(v) fract(sin(dot(v, vec2(127.1, 311.7))) * 43758.5453)
    float a = WXH(i0), b = WXH(vec2(i1.x, i0.y)), c = WXH(vec2(i0.x, i1.y)), d = WXH(i1);
    #undef WXH
    return mix(mix(a, b, f.x), mix(c, d, f.x), f.y);
}
// Rain curtains: vertical streak noise in the far haze (only where the ray is long), scrolling down
// an integer number of periods per loop.  Returns a multiplier for the haze colour term.
float weather_curtain(vec2 uv, float tmax, float time){
    float far = smoothstep(900.0, 3500.0, tmax);
    if (far < 0.001) return 0.0;
    float per = 8.0;
    vec2 q = vec2(uv.x * 48.0, uv.y * 4.0 + u_cloud_drift * per * 3.0);     // 3 periods per loop
    float n = wx_tnoise_vol(q, vec2(1e6, per)) * 0.6 + wx_tnoise_vol(q * vec2(2.3, 1.0) + 5.0, vec2(1e6, per)) * 0.4;
    return far * (smoothstep(0.42, 0.75, n) - 0.25) * 0.35;
}
// <<< end [WV1]

// >>> PASTE [WV2] : in volumetric.frag main(), just before `o_vol = vec4(col, T * (1.0 - hazeA*0.0));`
{
    float curtain = weather_curtain(v_uv, tmax, u_time);
    col += hazeA * hc * 0.55 * curtain * (0.35 + 0.65*T);                       // streaky veil in the distance
    col += vec3(0.62, 0.72, 1.00) * u_sky_flash * hazeA * 0.15 * (0.35 + 0.65*T); // the strike lights the haze cold
}
// <<< end [WV2]
