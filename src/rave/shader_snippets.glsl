// =====================================================================================
// RAVE LAYER (materials 80..85, FX kinds 40..42, laser in-scatter) -- snippets to PASTE
// =====================================================================================
// Blocks, each with a `>>> PASTE` header (see INTEGRATION.md for the exact spots):
//   [G1] functions for src/shaders/gbuffer.frag      (after fbm(), before main)
//   [G2] the material branch inside gbuffer.frag main()
//   [F1] function for src/shaders/billboard.frag     (after fireRamp(), before main)
//   [F2] the early-out branch inside billboard.frag main()
//   [V1] uniforms for src/shaders/volumetric.frag
//   [V2] functions for volumetric.frag               (after hazeTau())
//   [V3] the one-liner inside the haze march / after it
// src/rave/preview.py compiles exactly this text under #version 430 (gbuffer block in a
// forward-lit program, FX block in a billboard program, volumetric block in a fullscreen
// program), so every block is known to build. They use hash11 / hash21, which all three
// shaders already define (billboard.frag only has hash21: [F1] defines its own hash11).
//
// Vertex channel conventions (src/rave/crowd.py, src/rave/stage.py):
//   80 dancer  uv metres on a 1.0 x 2.4 quad   p0 = beat phase, +1.0 while airborne   p1 = variant 0..3
//   81 dog     uv metres on a 0.9 x 0.6 quad   p0 = run phase                          p1 = facing +1/-1
//   82 stage   box walls uv metres (u along, v up), p0 = box height, p1 = variant 0 speaker 1 van 2 generator 3 truss 4 laser head 5 table
//   83 beam    uv.x metres along the beam, p0 = length, p1 = intensity
//   84 dot     uv 0..1 facing quad, p1 = intensity
//   85 strobe  lamp box; white for 2 frames on beats 8/16/24
// -------------------------------------------------------------------------------------

// >>> PASTE [G1] : functions (gbuffer.frag, after fbm) ------------------------------------
const vec3 RAVE_LASER = vec3(0.10, 1.00, 0.25);
const float RAVE_PI2 = 6.2831853;

// 128 BPM = 32 beats per 15 s loop -> phase 0..1 inside the beat
float rave_beat(float t) { return fract(t * (32.0 / 15.0)); }

// 2-frame white flashes on beats 4, 8, 16.5, 20, 24 (128 BPM grid), loop-periodic
float rave_strobe(float t) {
    float fr = floor(mod(t, 15.0) * 30.0 + 0.5);              // nearest frame index
    float beats[5] = float[5](4.0, 8.0, 16.5, 20.0, 24.0);
    for (int i = 0; i < 5; i++) {
        float fb = floor(beats[i] * (15.0 / 32.0) * 30.0 + 1e-4);   // first frame of the flash
        if (fr >= fb && fr < fb + 2.0) return 1.0;                 // 56-57, 112-113, 232-233, 281-282, 337-338
    }
    return 0.0;
}

float rave_sdSeg(vec2 p, vec2 a, vec2 b) {
    vec2 pa = p - a, ba = b - a;
    float h = clamp(dot(pa, ba) / dot(ba, ba), 0.0, 1.0);
    return length(pa - ba * h);
}

// Dancer silhouette. x centred (metres), y up (metres). Returns true when inside; `phone` set for the lit hand.
bool rave_dancer(vec2 p, float phase, bool air, int variant, float seed, out vec2 phone) {
    phone = vec2(99.0);
    float sc = 0.90 + 0.20 * hash11(seed * 3.1);           // 1.62 .. 1.98 m tall
    p /= sc;
    float x = p.x, y = p.y;
    bool inside = false;
    // head (a little forward lean)
    if (length(vec2(x - 0.015, y - 1.62)) < 0.115) inside = true;
    // torso
    float tw = mix(0.15, 0.21, smoothstep(0.75, 1.45, y));
    if (abs(x) < tw && y > 0.78 && y < 1.50) inside = true;
    // legs: apart at the bottom of the bounce (phase 0), together / tucked in the air
    float apart = 0.02 + 0.06 * (0.5 + 0.5 * cos(RAVE_PI2 * phase));
    float ybot = air ? 0.22 : 0.0;
    if (y >= ybot && y < 0.82) {
        float lg = apart * (1.0 - y / 0.82);
        if (abs(x + 0.085 + lg) < 0.075 || abs(x - 0.085 - lg) < 0.075) inside = true;
    }
    // arms
    bool up = (variant == 1) || (variant == 3 && air);
    float raise = 0.0;
    if (variant == 2) raise = smoothstep(0.0, 0.32, phase) * (1.0 - smoothstep(0.50, 0.92, phase));
    if (up) {
        for (int s = -1; s <= 1; s += 2) {
            vec2 sh = vec2(float(s) * 0.20, 1.42), hd = vec2(float(s) * 0.33, 2.12);
            if (rave_sdSeg(vec2(x, y), sh, hd) < 0.048) inside = true;
            if (length(vec2(x, y) - hd) < 0.06) inside = true;
        }
        phone = vec2(0.33, 2.12) * sc;
    } else if (raise > 0.02) {
        for (int s = -1; s <= 1; s += 2) {
            vec2 sh = vec2(float(s) * 0.20, 1.42);
            vec2 el = vec2(float(s) * (0.31 - 0.04 * raise), 1.20 + 0.35 * raise);
            vec2 hd = vec2(float(s) * (0.24 + 0.08 * raise), 1.30 + 0.82 * raise);
            if (rave_sdSeg(vec2(x, y), sh, el) < 0.047) inside = true;
            if (rave_sdSeg(vec2(x, y), el, hd) < 0.045) inside = true;
            if (length(vec2(x, y) - hd) < 0.06) inside = true;
        }
        if (raise > 0.7) phone = vec2(0.24 + 0.08 * raise, 1.30 + 0.82 * raise) * sc;
    } else {
        if (y > 0.85 && y < 1.42 && abs(abs(x) - (tw + 0.05)) < 0.045) inside = true;
    }
    return inside;
}

// Dog silhouette on a 0.9 x 0.6 quad (metres); run phase swings the legs, tail wags at 4 Hz.
bool rave_dog(vec2 p, float run, float facing, float seed, float t) {
    if (facing < 0.0) p.x = 0.9 - p.x;
    float sc = 0.72 + 0.50 * hash11(seed * 5.3);           // 0.36 .. 0.6 m at the shoulder
    p = vec2((p.x - 0.45) / sc + 0.45, p.y / sc);
    float x = p.x, y = p.y;
    bool inside = false;
    vec2 e = (vec2(x, y) - vec2(0.42, 0.33)) / vec2(0.26, 0.11);
    if (dot(e, e) < 1.0) inside = true;                                         // body
    if (rave_sdSeg(vec2(x, y), vec2(0.60, 0.36), vec2(0.70, 0.43)) < 0.07) inside = true;   // neck
    if (length(vec2(x, y) - vec2(0.72, 0.44)) < 0.085) inside = true;           // head
    if (x > 0.74 && x < 0.86 && y > 0.385 && y < 0.455) inside = true;          // snout
    if (abs(x - 0.70) < 0.02 && y > 0.49 && y < 0.56) inside = true;            // ear
    float sw = sin(RAVE_PI2 * run);
    float legs[4] = float[4](0.24, 0.30, 0.56, 0.62);
    for (int i = 0; i < 4; i++) {
        float ph = (i < 2) ? -sw : sw;
        if (i == 1 || i == 3) ph = -ph * 0.6;
        if (y < 0.30) {
            float lx = legs[i] + 0.08 * ph * (1.0 - y / 0.30);
            if (abs(x - lx) < 0.03) inside = true;
        }
    }
    float wag = 0.10 * sin(t * RAVE_PI2 * 4.0 + seed * 20.0);
    if (rave_sdSeg(vec2(x, y), vec2(0.17, 0.38), vec2(0.04, 0.50 + wag)) < 0.025) inside = true;   // tail
    return inside;
}

// Main entry: returns true when the fragment must be DISCARDED.
bool rave_material(int mat, vec3 P, vec3 N, vec2 uv, float seed, float p0, float p1, float time,
                   inout vec3 albedo, inout vec3 emis, inout float rough, inout float thin, inout float wet) {
    if (mat == 80) {
        // ----------------------------------------------------- dancer billboard
        float phase = fract(p0);
        bool air = p0 >= 1.0;
        int variant = int(p1 + 0.5);
        vec2 phone;
        if (!rave_dancer(vec2(uv.x - 0.5, uv.y), phase, air, variant, seed, phone)) return true;
        float k = hash11(seed * 9.7);
        vec3 cloth = (k < 0.70) ? mix(vec3(0.035, 0.035, 0.045), vec3(0.08, 0.075, 0.08), k / 0.70)
                   : (k < 0.92) ? mix(vec3(0.14, 0.13, 0.15), vec3(0.24, 0.22, 0.21), (k - 0.70) / 0.22)
                                : mix(vec3(0.38, 0.38, 0.40), vec3(0.52, 0.50, 0.46), (k - 0.92) / 0.08);
        albedo = cloth;
        if (uv.y > 1.48 * (0.9 + 0.2 * hash11(seed * 3.1))) albedo = vec3(0.30, 0.24, 0.20);   // head / skin
        rough = 0.9; thin = 1.0; wet = 0.0;
        // the lasers / pool lights hang above the crowd but the billboard normal faces the camera, so the
        // green top-light on heads, shoulders and raised arms is baked here, pumping with the beat
        float pump = 0.5 + 0.5 * cos(RAVE_PI2 * rave_beat(time));
        float lit = 0.55 + 0.9 * hash11(seed * 11.3);                 // not every head catches the same light
        emis = mix(RAVE_LASER, vec3(0.7, 1.0, 0.8), 0.25) * (0.16 + 0.36 * pump) * lit * smoothstep(1.05, 1.9, uv.y) + RAVE_LASER * 0.025;
        // a few phones held up (sparkle in the crowd)
        if (hash11(seed * 7.7) < 0.08 && length(vec2(uv.x - 0.5, uv.y) - phone) < 0.055) emis = vec3(0.55, 0.70, 1.0) * 2.0;
    }
    else if (mat == 81) {
        // ----------------------------------------------------- dog billboard
        if (!rave_dog(uv, p0, p1, seed, time)) return true;
        float k = hash11(seed * 4.3);
        albedo = (k < 0.6) ? mix(vec3(0.045, 0.04, 0.038), vec3(0.11, 0.09, 0.08), k / 0.6) : mix(vec3(0.30, 0.27, 0.22), vec3(0.50, 0.46, 0.40), (k - 0.6) / 0.4);
        rough = 0.95; thin = 1.0; wet = 0.0;
        emis = mix(RAVE_LASER, vec3(0.7, 1.0, 0.8), 0.3) * 0.14 * smoothstep(0.2, 0.5, uv.y);   // faint green on the back
    }
    else if (mat == 82) {
        // ----------------------------------------------------- stage props
        int variant = int(p1 + 0.5);
        bool wall = abs(N.z) < 0.5;
        if (variant == 0) {                     // speaker cabinet: black matte, grille, tiny green LED top-left
            albedo = vec3(0.035, 0.035, 0.038) * (0.9 + 0.2 * hash21(floor(uv * 12.0) + seed));
            rough = 0.85;
            if (wall && uv.x > 0.06 && uv.x < 0.12 && uv.y > p0 - 0.17 && uv.y < p0 - 0.10)
                emis = RAVE_LASER * (0.5 + 1.6 * (0.5 + 0.5 * cos(RAVE_PI2 * rave_beat(time))));
        } else if (variant == 1) {              // van: pale body, dark window band, roof
            albedo = vec3(0.20, 0.21, 0.23); rough = 0.4; wet = 0.3;
            if (wall && uv.y > 0.58 * p0 && uv.y < 0.86 * p0) { albedo = vec3(0.03, 0.035, 0.04); rough = 0.15; }
            if (!wall) albedo = vec3(0.17, 0.18, 0.19);
        } else if (variant == 2) {              // generator: orange steel box, amber pilot lamp
            albedo = vec3(0.22, 0.10, 0.04); rough = 0.7;
            if (wall && uv.x > 0.05 && uv.x < 0.09 && uv.y > 0.68 * p0 && uv.y < 0.74 * p0) emis = vec3(1.0, 0.5, 0.1) * 1.5;
        } else if (variant == 3) {              // truss steel
            albedo = vec3(0.26, 0.27, 0.28); rough = 0.5; thin = 1.0;
        } else if (variant == 4) {              // laser head: glowing aperture
            albedo = vec3(0.03); rough = 0.5; thin = 1.0;
            emis = RAVE_LASER * 4.0;
        } else {                                // DJ table, faint cold laptop glow on the top
            albedo = vec3(0.06, 0.06, 0.065); rough = 0.8;
            if (!wall) emis = vec3(0.25, 0.35, 0.55) * 0.35;
        }
    }
    else if (mat == 83) {
        // ----------------------------------------------------- laser beam: emissive, fading along its length
        float L = max(p0, 1.0), I = p1;
        float f = clamp(uv.x / L, 0.0, 1.0);
        float fall = exp(-2.2 * f) * 0.85 + 0.15;
        albedo = vec3(0.0); rough = 1.0; thin = 1.0; wet = 0.0;
        emis = RAVE_LASER * I * (3.2 * fall + 1.6 * exp(-uv.x / 6.0));
    }
    else if (mat == 84) {
        // ----------------------------------------------------- laser dot where a beam meets the ground
        float r = length(uv - 0.5) * 2.0;
        if (r > 1.0) return true;
        float I = p1;
        albedo = vec3(0.0); rough = 1.0; thin = 1.0;
        emis = RAVE_LASER * I * 6.0 * smoothstep(1.0, 0.2, r) + vec3(0.6, 1.0, 0.7) * I * 2.5 * smoothstep(0.35, 0.0, r);
    }
    else if (mat == 85) {
        // ----------------------------------------------------- strobe lamp
        albedo = vec3(0.25); rough = 0.3; thin = 1.0;
        emis = vec3(3.5, 3.5, 3.8) * rave_strobe(time) * 2.0;
    }
    return false;
}
// <<< end [G1]

// >>> PASTE [G2] : branch inside gbuffer.frag main(), right before `o_albedo = vec4(albedo, rough);`
// else if (mat >= 80 && mat <= 85) {
//     if (rave_material(mat, v_pos, N, v_uv, seed, v_p0, v_p1, u_time, albedo, emis, rough, thin, wet)) discard;
// }
// <<< end [G2]

// >>> PASTE [F1] : function (billboard.frag, after fireRamp) -------------------------------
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
// <<< end [F1]

// >>> PASTE [F2] : inside billboard.frag main(), right after `int kind = int(v_mat + 0.5);`
// { vec4 rc; if (rave_fx(kind, v_uv, v_seed, v_p0, v_p1, u_time, rc)) { if (dot(rc, rc) < 1e-7) discard; o_color = rc; return; } }
// <<< end [F2]

// >>> PASTE [V1] : uniforms (volumetric.frag) -----------------------------------------------
uniform int  u_nRaveBeams;          // <= 16
uniform vec4 u_raveBeamA[16];       // xyz head, w intensity
uniform vec4 u_raveBeamB[16];       // xyz end,  w length (m)
uniform vec3 u_raveCol;             // (0.10, 1.00, 0.25)
uniform float u_raveScatter;        // strength, 1.0 default (0 disables)
// <<< end [V1]

// >>> PASTE [V2] : functions (volumetric.frag, after hazeTau) --------------------------------
// Closest points between the view ray o + V*t (t in 0..tmax) and segment a..b. Returns (t_ray, h_seg, dist).
vec3 rave_rayToSegment(vec3 o, vec3 V, float tmax, vec3 a, vec3 b) {
    vec3 d2 = b - a;
    vec3 r = o - a;
    float A = dot(V, V), B = dot(V, d2), C = dot(d2, d2), D = dot(V, r), E = dot(d2, r);
    float den = A * C - B * B;
    float s, h;
    if (den < 1e-6) { s = 0.0; h = clamp(E / C, 0.0, 1.0); }
    else {
        s = clamp((B * E - C * D) / den, 0.0, tmax);
        h = (B * s + E) / C;
        if (h < 0.0) { h = 0.0; s = clamp(-D / A, 0.0, tmax); }
        else if (h > 1.0) { h = 1.0; s = clamp((B - D) / A, 0.0, tmax); }
    }
    vec3 pr = o + V * s, ps = a + d2 * h;
    return vec3(s, h, length(pr - ps));
}

// Per-step form (the brief's `k * exp(-d^2 / w^2)`): green in-scatter at a marched sample.
vec3 rave_laser_scatter_step(vec3 p) {
    vec3 acc = vec3(0.0);
    const float w = 3.2;
    for (int i = 0; i < u_nRaveBeams; i++) {
        float inten = u_raveBeamA[i].w;
        if (inten < 1e-4) continue;
        vec3 a = u_raveBeamA[i].xyz, ab = u_raveBeamB[i].xyz - a;
        float ab2 = max(dot(ab, ab), 1e-6);
        float h = clamp(dot(p - a, ab) / ab2, 0.0, 1.0);
        vec3 q = a + ab * h;
        float d2 = dot(p - q, p - q);
        if (d2 > (w * 3.0) * (w * 3.0)) continue;
        float fall = exp(-h * sqrt(ab2) / 280.0) * 0.75 + 0.25;
        acc += u_raveCol * inten * fall * exp(-d2 / (w * w));
    }
    acc *= u_raveScatter * 3.2;
    float peak = max(acc.r, max(acc.g, acc.b));
    if (peak > 0.48) acc *= 0.48 / peak;
    return acc;
}

// Analytic integral of k * exp(-d_perp^2 / w^2) along the view ray. Clear-air k is what makes the
// shaft readable; volumetric.frag multiplies by rave_beam_media (plume / deck z=620 / city smoke)
// at the closest point on the beam. This preview copy has no plume uniforms, so it is the air term only.
// Core 3.2 m + 4 m lobe (inside 1.5-4). The path clamp stops a look down the beam from flooding the sky.
vec3 rave_laser_scatter_ray(vec3 o, vec3 V, float tmax, float hazeDensity, float hazeFalloff) {
    vec3 acc = vec3(0.0);
    const float w = 2.6;
    const float wSoft = 3.8;
    for (int i = 0; i < u_nRaveBeams; i++) {
        float inten = u_raveBeamA[i].w;
        if (inten < 1e-4) continue;
        vec3 a = u_raveBeamA[i].xyz, b = u_raveBeamB[i].xyz;
        vec3 ab = b - a;
        float ab2 = dot(ab, ab);
        if (ab2 < 1e-4) continue;
        vec3 cp = rave_rayToSegment(o, V, tmax, a, b);
        float d = cp.z;
        if (d > 3.0 * wSoft) continue;
        vec3 pBeam = a + ab * cp.y;
        float g = exp(-d * d / (w * w));
        float gSoft = exp(-d * d / (wSoft * wSoft));
        float fall = exp(-cp.y * sqrt(ab2) / 280.0) * 0.75 + 0.25;
        float sinA = sqrt(max(1.0 - pow(dot(V, ab) * inversesqrt(ab2), 2.0), 0.12));
        float path = min(w * 1.77245 / sinA, 5.5);
        float hd = hazeDensity * exp(-hazeFalloff * max(pBeam.z, 0.0));
        float k = 0.058 + hd * 20.0;
        acc += u_raveCol * inten * fall * (g + 0.22 * gSoft) * path * k;
    }
    float peak = max(acc.r, max(acc.g, acc.b));
    if (peak > 0.38) acc *= 0.38 / peak;
    return acc * u_raveScatter;
}
// <<< end [V2]

// >>> PASTE [V3] : in volumetric.frag main(), just before `col += spotScatter * (0.4 + 0.6*T);`
// if (u_nRaveBeams > 0) spotScatter += rave_laser_scatter_ray(u_cam, V, tmax, u_hazeDensity, u_hazeFalloff);
// (or, inside the HS march loop, per step:  spotScatter += rave_laser_scatter_step(p) * hd * dt; -- then the
//  march must also run when u_nSpots == 0:  `if (u_nSpots > 0 || u_nRaveBeams > 0)`)
// <<< end [V3]
