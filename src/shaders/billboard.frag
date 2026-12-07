#version 430
// Camera-facing effect billboards rendered into the HDR buffer after lighting
// (depth-tested against the G-buffer, premultiplied alpha blending).
//   kind 30 flame   31 smoke wisp   32 ember   33 ash   34 flare   35 flare trail   37-39 press (gas / spark / jet)
in vec3 v_pos;
in vec3 v_nrm;
in vec2 v_uv;
flat in float v_mat;
flat in float v_seed;
flat in float v_p0;
flat in float v_p1;
in float v_depth;
layout(location=0) out vec4 o_color;
uniform float u_time;

float hash21(vec2 p){ vec3 p3 = fract(vec3(p.xyx)*0.1031); p3 += dot(p3,p3.yzx+33.33); return fract((p3.x+p3.y)*p3.z); }
float vnoise(vec2 p){ vec2 i=floor(p), f=fract(p); f=f*f*(3.0-2.0*f);
    return mix(mix(hash21(i),hash21(i+vec2(1,0)),f.x), mix(hash21(i+vec2(0,1)),hash21(i+vec2(1,1)),f.x), f.y); }
float fbm(vec2 p){ float a=0.5, s=0.0; for(int i=0;i<4;i++){ s+=a*vnoise(p); p=p*2.1+vec2(1.3,7.1); a*=0.5;} return s; }

vec3 fireRamp(float T){
    vec3 c = mix(vec3(0.30,0.025,0.0), vec3(0.95,0.20,0.03), smoothstep(0.0,0.35,T));
    c = mix(c, vec3(1.0,0.48,0.10), smoothstep(0.35,0.75,T));
    c = mix(c, vec3(1.0,0.74,0.38), smoothstep(0.75,1.0,T));
    return c;
}

// ================================================================== weather layer FX (kinds 43 rain streak, 44 splash, 45 sheet, 46 leaflet, 47 landed)
// pasted from src/weather/shader_snippets.glsl [WF1]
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

// ================================================================== hero leaflets (FX kind 48, src/dieselpunk/hero_pass.py)
// Close-up propaganda leaflet: pale bone paper (0.30 x 0.20 m, boosted ~x2 for legibility) tumbling in the air.
// Camera-facing square quad, uv 0..1. seed = per-leaflet random; p0 = tumble phase (turns);
// p1 = alpha (fractional part) + 10 * fire-light factor (integer part / 10, 0..3).
// Two-sided: printed face (header + two dark text bands + emblem block) / blank reverse with one block.
// Foreshortened by the tumble, lit warm from below (the fires), cold and dark on the sky side, glinting when
// the sheet turns face-on. Returns true when `kind` is 48; `color` is premultiplied.
bool hero_leaflet(int kind, vec2 uv, float seed, float p0, float p1, float time, out vec4 color) {
    color = vec4(0.0);
    if (kind != 48) return false;
    float alpha = fract(p1);
    float light = floor(p1 + 1e-4) * 0.1;
    vec2 p = uv * 2.0 - 1.0;
    float ph = p0 * 6.2831853;
    float spin = ph * 0.5 + seed * 6.2831853;                 // slow spin about the view axis
    float cs = cos(spin), sn = sin(spin);
    vec2 q = vec2(cs * p.x + sn * p.y, -sn * p.x + cs * p.y);
    float flip = cos(ph);                                     // flip about the long axis: |flip| = foreshortening
    float fs = max(abs(flip), 0.06);
    vec2 hsz = vec2(0.82, 0.55 * fs);                         // paper half-size in quad units (3:2 sheet)
    vec2 r = q / hsz;
    if (abs(r.x) > 1.0 || abs(r.y) > 1.0) return true;
    vec2 luv = r * 0.5 + 0.5;
    bool back = flip < 0.0;
    vec3 paper = vec3(0.86, 0.80, 0.66) * (0.92 + 0.08 * hash21(vec2(seed * 91.0, 3.0)));   // EAST bone
    float ink = 0.0;
    if (!back) {
        ink += step(0.08, luv.y) * step(luv.y, 0.22) * step(0.10, luv.x) * step(luv.x, 0.90);   // bold header
        ink += step(0.34, luv.y) * step(luv.y, 0.42) * step(0.08, luv.x) * step(luv.x, 0.92);   // text band 1
        ink += step(0.50, luv.y) * step(luv.y, 0.58) * step(0.08, luv.x) * step(luv.x, 0.80);   // text band 2
        ink += step(0.70, luv.y) * step(luv.y, 0.90) * step(0.32, luv.x) * step(luv.x, 0.68);   // emblem block
    } else {
        ink += step(0.32, luv.y) * step(luv.y, 0.68) * step(0.18, luv.x) * step(luv.x, 0.82) * 0.6;
    }
    ink = clamp(ink, 0.0, 1.0) * (0.7 + 0.3 * hash21(floor(luv * vec2(8.0, 12.0)) + seed));    // broken print
    vec3 c = mix(paper, vec3(0.12, 0.10, 0.09), ink);
    float below = clamp(0.5 - 0.5 * q.y, 0.0, 1.0);          // 1 at the bottom of the quad (faces the fires)
    // most sheets are dim (edge-on / turned away); the ones swinging face-on to the fires flash -> glitter
    float glint = pow(fs, 4.0) * (0.5 + 0.5 * sin(ph * 2.0 + seed * 20.0));
    vec3 warm = vec3(1.0, 0.68, 0.42), cold = vec3(0.30, 0.34, 0.50);
    vec3 lit = c * (cold * 0.10 + warm * light * (0.18 + 0.55 * below) * (0.30 + 1.8 * glint));
    float edge = smoothstep(1.0, 0.8, max(abs(r.x), abs(r.y)));
    float a = alpha * mix(0.6, 0.85, edge);
    color = vec4(lit * a, a);
    return true;
}

// ================================================================== horizon layer FX (kinds 49 mushroom, 50 dome, 51 deck ring)
// pasted from src/horizon/shader_snippets.glsl [HF1]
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

// ================================================================== press layer FX (kinds 37 gas, 38 spark, 39 water jet)
// pasted from src/press/shader_snippets.glsl PART 2
// returns true when `kind` is a press effect; `color` is premultiplied (rgb*a, a)
bool pressFX(int kind, vec2 uv, float seed, float p0, float p1, float time, out vec4 color){
    color = vec4(0.0);
    vec2 p = uv*2.0 - 1.0;
    float r = length(p);
    if (kind == 37) {
        // ------------------------------------------------ tear gas / cool haze puff, hugging the ground
        float n = fbm(p*2.2 + seed*13.0 + vec2(0.0, -time*0.12));
        float n2 = fbm(p*4.5 - seed*7.0 + vec2(time*0.07, 0.0));
        float edge = r + (n - 0.5)*0.9 + (n2 - 0.5)*0.3;
        float shape = smoothstep(1.0, 0.25, edge);
        float a = shape * p0 * 0.8;
        if (a < 0.01) return true;
        vec3 col = vec3(0.55,0.57,0.58) * (0.55 + 0.55*smoothstep(0.1, 0.9, 1.0 - r) ) * (0.75 + 0.5*n);
        col = mix(col, vec3(0.62,0.44,0.30), p1*0.6);                  // warmed by a nearby fire
        color = vec4(col * a, a);
    } else if (kind == 38) {
        // ------------------------------------------------ canister spark / muzzle flash
        if (r > 1.0) return true;
        float I = p0;
        float fl = 0.75 + 0.25*sin(time*(41.0 + 20.0*seed))*sin(time*17.3 + seed*30.0);
        float core = smoothstep(0.32, 0.0, r);
        float halo = smoothstep(1.0, 0.15, r);
        vec3 col = (vec3(3.0,2.4,1.6)*core*2.0 + vec3(2.0,0.9,0.4)*halo*0.6) * I * fl;
        float a = clamp(core + halo*0.55, 0.0, 1.0) * I;
        color = vec4(col * a, a * 0.9);
    } else if (kind == 39) {
        // ------------------------------------------------ water-cannon jet segment, p1 = position along the jet
        float n = fbm(p*3.0 + seed*7.0 + vec2(-time*2.5, time*0.3));
        float shape = smoothstep(1.0, 0.2, r + (n - 0.5)*0.55);
        float a = shape * p0 * 0.75;                                   // (0.55 -> 0.75: the jet has to read over the lit crowd)
        if (a < 0.01) return true;
        vec3 col = vec3(0.62,0.70,0.80) * (0.7 + 0.6*n) * (1.25 - 0.45*p1);
        color = vec4(col * a, a);
    } else {
        return false;
    }
    return true;
}

// ================================================================== rave layer (FX kinds 40-42)
// pasted from src/rave/shader_snippets.glsl [F1]
float rave_hash11(float p){ p = fract(p*0.1031); p *= p+33.33; p *= p+p; return fract(p); }
// Returns true when `kind` is a rave FX kind; `color` is premultiplied (alpha 0 -> pure additive).
bool rave_fx(int kind, vec2 uv, float seed, float p0, float p1, float time, out vec4 color) {
    const vec3 laser = vec3(0.10, 1.00, 0.25);
    color = vec4(0.0);
    if (kind == 40) {
        // soft glow ribbon around a beam: uv.x along (0..1), uv.y across (0..1)
        float a = exp(-pow((uv.y - 0.5) * 2.0, 2.0) * 2.5);
        float fall = exp(-2.2 * uv.x) * 0.85 + 0.15;
        color = vec4(laser * p0 * fall * 0.30 * a, 0.0);
        return true;
    } else if (kind == 41) {
        // bloom around a ground hit
        float r = length(uv * 2.0 - 1.0);
        if (r > 1.0) { color = vec4(0.0); return true; }
        float a = pow(smoothstep(1.0, 0.0, r), 2.0);
        color = vec4(laser * p0 * 1.2 * a, 0.0);
        return true;
    } else if (kind == 42) {
        // strobe flash glow
        float r = length(uv * 2.0 - 1.0);
        if (r > 1.0) { color = vec4(0.0); return true; }
        float a = pow(smoothstep(1.0, 0.0, r), 1.5);
        color = vec4(vec3(1.0, 1.0, 1.05) * p0 * 1.5 * a, 0.0);
        return true;
    }
    return false;
}

//@LIB_FX

void main(){
    int kind = int(v_mat + 0.5);
    { vec4 lc; int lr = lib_fx(kind, v_uv, v_seed, v_p0, v_p1, u_time, lc); if (lr == 2) discard; if (lr == 1) { o_color = lc; return; } }
    { vec4 hc; if (hero_leaflet(kind, v_uv, v_seed, v_p0, v_p1, u_time, hc)) { if (hc.a < 0.004) discard; o_color = hc; return; } }
    { vec4 wc; if (weather_fx(kind, v_uv, v_seed, v_p0, v_p1, u_time, wc)) { if (wc.a < 0.003) discard; o_color = wc; return; } }
    { vec4 hz; if (horizon_fx(kind, v_uv, v_seed, v_p0, v_p1, u_time, hz)) { if (dot(hz, hz) < 1e-7) discard; o_color = hz; return; } }
    { vec4 rc; if (rave_fx(kind, v_uv, v_seed, v_p0, v_p1, u_time, rc)) { if (dot(rc, rc) < 1e-7) discard; o_color = rc; return; } }
    vec4 pc;
    if (pressFX(kind, v_uv, v_seed, v_p0, v_p1, u_time, pc)) { if (pc.a < 0.01) discard; o_color = pc; return; }
    float seed = v_seed;
    float I = v_p0;
    vec2 uv = v_uv;
    if (kind == 30) {
        // ------------------------------------------------ flame tongue field
        float x = uv.x*2.0 - 1.0, y = uv.y;
        float speed = 0.9 + 0.8*seed;
        vec2 q = vec2(x*2.2 + seed*31.0, y*3.0 - u_time*speed*1.6);
        float w1 = fbm(q*0.8 + vec2(0.0, -u_time*0.4)) - 0.5;
        float n = fbm(q*1.6 + vec2(w1*1.4, w1*0.6));
        float n2 = fbm(q*3.4 + vec2(-w1, u_time*0.3)) ;
        // envelope: wide base, narrowing to tongues; tongues wander with low-frequency noise
        float wander = (vnoise(vec2(y*2.0 - u_time*1.1, seed*9.0)) - 0.5) * 0.7 * y;
        float wdt = mix(0.95, 0.12, pow(y, 0.55));
        float env = 1.0 - abs(x - wander) / max(wdt, 0.01);
        float T = env - y*0.55 + (n - 0.5)*1.2 + (n2 - 0.5)*0.5;
        T = clamp(T * 1.6, 0.0, 1.0);
        if (T < 0.02) discard;
        // hotter near the base and the core
        T = pow(T, 1.3) * (1.0 - 0.35*y);
        float alpha = smoothstep(0.02, 0.35, T) * smoothstep(0.0, 0.10, y);
        vec3 col = fireRamp(T) * (1.6 + 3.0*T) * I;
        o_color = vec4(col * alpha, alpha * 0.9);
    } else if (kind == 31) {
        // ------------------------------------------------ small smoke wisp above a fire
        float x = uv.x*2.0 - 1.0, y = uv.y;
        vec2 q = vec2(x*1.4 + seed*17.0, y*1.6 - u_time*(0.25 + 0.2*seed));
        float w = fbm(q*0.7) - 0.5;
        float n = fbm(q*1.4 + w*1.2);
        float env = (1.0 - abs(x)*(1.0 - 0.5*y)) * smoothstep(0.0, 0.25, y) * (1.0 - smoothstep(0.55, 1.0, y));
        float a = clamp((n - 0.42 + 0.3*env) * 2.2, 0.0, 1.0) * env * 0.55;
        if (a < 0.01) discard;
        // lit from below by its own fire
        vec3 col = mix(vec3(0.05,0.045,0.04), vec3(0.55,0.28,0.12)*I, (1.0 - y)*(1.0-y)*0.9);
        col += vec3(0.06,0.07,0.09) * y;
        o_color = vec4(col * a, a);
    } else if (kind == 32) {
        // ------------------------------------------------ ember
        vec2 p = uv*2.0 - 1.0;
        float r = length(p);
        if (r > 1.0) discard;
        float a = smoothstep(1.0, 0.2, r);
        float life = v_p1;                       // 0..1
        float glow = (1.0 - life) * (0.6 + 0.4*sin(u_time*(14.0 + 20.0*seed) + seed*50.0));
        vec3 col = mix(vec3(1.0,0.25,0.04), vec3(1.0,0.6,0.2), glow) * (1.5 + 4.0*glow) * I;
        o_color = vec4(col * a, a * 0.6);
    } else if (kind == 34) {
        // ------------------------------------------------ signal flare: white-red core, red halo
        vec2 p = uv*2.0 - 1.0;
        float r = length(p);
        if (r > 1.0) discard;
        float core = smoothstep(0.22, 0.0, r);
        float halo = smoothstep(1.0, 0.1, r);
        float fl = 0.85 + 0.15*sin(u_time*31.0)*sin(u_time*13.7);
        vec3 col = (vec3(3.0,0.55,0.25)*halo*0.8 + vec3(4.0,2.2,1.6)*core*2.0) * I * fl;
        float a = clamp(halo*0.9 + core, 0.0, 1.0);
        o_color = vec4(col * a, a * 0.85);
    } else if (kind == 35) {
        // ------------------------------------------------ flare smoke trail puff, lit red from the flare
        vec2 p = uv*2.0 - 1.0;
        float r = length(p);
        float n = fbm(p*2.5 + seed);
        float a = smoothstep(1.0, 0.25, r + (n-0.5)*0.6) * I * 0.5;
        if (a < 0.01) discard;
        vec3 col = mix(vec3(0.10,0.09,0.09), vec3(0.6,0.12,0.06), I*0.5);
        o_color = vec4(col * a, a);
    } else {
        // ------------------------------------------------ ash flake
        vec2 p = uv*2.0 - 1.0;
        float r = length(p);
        if (r > 1.0) discard;
        float a = smoothstep(1.0, 0.3, r) * 0.55 * I;
        vec3 col = vec3(0.16,0.15,0.15);
        o_color = vec4(col * a, a);
    }
}
