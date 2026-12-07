#version 430
// Material-aware G-buffer for procedural Parisian architecture.
in vec3 v_pos;
in vec3 v_nrm;
in vec2 v_uv;
flat in float v_mat;
flat in float v_seed;
flat in float v_p0;
flat in float v_p1;
in float v_depth;

layout(location=0) out vec4 o_albedo;    // rgb albedo, a roughness
layout(location=1) out vec4 o_normal;    // xyz world normal, a material id
layout(location=2) out vec4 o_emis;      // rgb emission (HDR), a linear depth
layout(location=3) out vec4 o_misc;      // wetness, thin flag, seed, cavity/ao

uniform float u_time;
uniform float u_tower_light;   // 0..1 residual illumination of the tower
uniform vec3  u_cam;
uniform float u_blackR;        // blackout wavefront radius from the tower (m)
uniform float u_blackLvl;      // residual power for blocks beyond the wavefront
// city style (scene.json::city_style, src/architecture/city_style.py): facade stone pair, ground floor / floor height,
// window pitch (base + random span), balcony band floors (two floors, or every floor from u_facBandEvery when > 0)
uniform vec3  u_facA;
uniform vec3  u_facB;
uniform vec3  u_facC;          // second facade material (darker, lighter), used on a share u_facAlt of the buildings
uniform vec3  u_facD;
uniform float u_facAlt;
uniform float u_facVar;        // 0..1 per-building variation (floor height, window size / proportion, shopfronts)
uniform vec2  u_facFloors;
uniform vec2  u_facPitch;
uniform vec2  u_facBands;
uniform float u_facBandEvery;
uniform float u_lmFlood;       // floodlight strength of generic landmarks (landmarks[].floodlight), x u_tower_light
// ---- dieselpunk layer (src/dieselpunk/shader_snippets.glsl [A]) : texture units 5 / 6
uniform sampler2D t_insignia_east;   // assets/textures/insignia_east_256.png (RGBA, straight alpha)
uniform sampler2D t_insignia_west;   // assets/textures/insignia_west_256.png

// ------------------------------------------------------------------ hashing
float hash11(float p){ p = fract(p*0.1031); p *= p+33.33; p *= p+p; return fract(p); }
float hash21(vec2 p){ vec3 p3 = fract(vec3(p.xyx)*0.1031); p3 += dot(p3,p3.yzx+33.33); return fract((p3.x+p3.y)*p3.z); }
float hash31(vec3 p){ p = fract(p*0.1031); p += dot(p,p.zyx+31.32); return fract((p.x+p.y)*p.z); }
float vnoise(vec2 p){
    vec2 i=floor(p), f=fract(p); f=f*f*(3.0-2.0*f);
    return mix(mix(hash21(i),hash21(i+vec2(1,0)),f.x), mix(hash21(i+vec2(0,1)),hash21(i+vec2(1,1)),f.x), f.y);
}
float fbm(vec2 p){ float a=0.5, s=0.0; for(int i=0;i<4;i++){ s+=a*vnoise(p); p=p*2.03+vec2(1.7,9.2); a*=0.5;} return s; }

// ================================================================== weather layer (material 86: lightning bolt)
// pasted from src/weather/shader_snippets.glsl [WG1]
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

// ================================================================== rave layer (materials 80-85)
// pasted from src/rave/shader_snippets.glsl [G1]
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
        emis = mix(RAVE_LASER, vec3(0.7, 1.0, 0.8), 0.25) * (0.22 + 0.46 * pump) * lit * smoothstep(1.05, 1.9, uv.y) + RAVE_LASER * 0.035;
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

// ================================================================== dieselpunk layer (materials 40-49, 61)
// pasted from src/dieselpunk/shader_snippets.glsl [B]; prop_disc remapped 50 -> 61 (50 = press bronze)
// Painted dural hull: panel lines + rivet rows from the metric uv the lofts provide.
vec3 dp_hull(int faction, vec2 uv, float seed, vec3 N, out float rough) {
    vec3 base, alt;
        if (faction == 0) {               // EAST: near-black olive (silhouette against fire-lit smoke)
        base = vec3(0.028, 0.030, 0.018);
        alt  = vec3(0.045, 0.028, 0.016);
    } else {                          // WEST: near-black slate
        base = vec3(0.024, 0.026, 0.030);
        alt  = vec3(0.036, 0.038, 0.042);
    }
    float mottle = fbm(uv * 0.55 + seed * 23.0);
    vec3 c = mix(base, alt, smoothstep(0.42, 0.78, mottle) * (faction == 0 ? 0.8 : 0.45));
    if (faction == 1) c = mix(c, alt, clamp(-N.z, 0.0, 1.0) * 0.4);
    // panel lines every ~1.6 m along the axis, ~1.1 m around; rivet pips just inside them
    vec2 cell = vec2(1.6, 1.1);
    vec2 f = fract(uv / cell);
    float line = step(f.x, 0.035) + step(f.y, 0.05);
    c *= 1.0 - 0.28 * clamp(line, 0.0, 1.0);
    float rivet = step(0.985, hash21(floor(uv * vec2(6.0, 4.0)) + seed * 7.0));
    c *= 1.0 + 0.15 * rivet;
    // scorching / oil streaks aft of panel edges
    c *= 0.9 + 0.2 * fbm(uv * 2.3 - seed * 11.0);
    rough = (faction == 0) ? 0.75 : 0.6;
    return c;
}

// Insignia sample (straight alpha) composited over the faction's hull colour.
// Returns false when the fragment should be discarded (outside the emblem roundel).
bool dp_insignia(int faction, vec2 uv, float seed, vec3 N, out vec3 albedo, out float rough) {
    vec4 s = (faction == 0) ? texture(t_insignia_east, uv) : texture(t_insignia_west, uv);
    if (s.a < 0.08) return false;
    float r;
    vec3 hull = dp_hull(faction, uv * 2.0 + 17.0 * seed, seed, N, r);
    // weathered paint: knock the emblem back a little and let dirt through
    vec3 paint = s.rgb * (0.78 + 0.22 * fbm(uv * 6.0 + seed * 5.0));
    albedo = mix(hull, paint, s.a);
    rough = mix(r, 0.7, s.a);
    return true;
}

// Prop disc: thin square plate with uv in -1..1; returns false outside the disc / between blades.
bool dp_prop(vec2 uv, float phase, float dir, float time, out vec3 albedo) {
    float r = length(uv);
    if (r > 1.0) return false;
    float ang = atan(uv.y, uv.x) + dir * phase * 6.2831853;
    float b = fract(ang * 3.0 / 6.2831853);              // three blades
    float halfw = mix(0.18, 0.045, smoothstep(0.1, 1.0, r)); // wide at the root, narrow at the tip
    bool hub = r < 0.14;
    bool blade = abs(b - 0.5) < halfw;
    if (!hub && !blade) return false;
    albedo = hub ? vec3(0.08, 0.075, 0.07) : vec3(0.035, 0.035, 0.04);
    // yellow tip warning band
    if (blade && r > 0.90) albedo = vec3(0.45, 0.36, 0.10);
    return true;
}

// Main entry: returns true when the fragment must be DISCARDED. (prop_disc is id 61: 50 belongs to the press layer)
bool dp_material(int mat, vec3 P, vec3 N, vec2 uv, float seed, float p0, float p1, float time,
                 inout vec3 albedo, inout vec3 emis, inout float rough, inout float thin, inout float wet) {
    if (mat == 40 || mat == 41) {
        // ----------------------------------------------------- painted hull (east / west)
        int faction = mat - 40;
        int variant = int(p1 + 0.5);
        if (variant == 1) {                 // glazing: cockpit greenhouse, bomber nose, intakes
            albedo = vec3(0.012, 0.014, 0.020);
            float frame = step(0.92, fract(uv.x / 0.55)) + step(0.92, fract(uv.y / 0.45));
            albedo = mix(albedo, vec3(0.04, 0.04, 0.038), clamp(frame, 0.0, 1.0));
            rough = 0.35; wet = 0.15;
            emis = vec3(0.0);
        } else if (variant == 2) {          // dark metal: struts, antennas, spinners, dish
            albedo = vec3(0.018, 0.018, 0.020); rough = 0.7;
        } else {
            albedo = dp_hull(faction, uv, seed, N, rough);
        }
        thin = 1.0;                         // aircraft must keep 1-px silhouettes at distance
    }
    else if (mat == 42 || mat == 43) {
        // ----------------------------------------------------- insignia decal, uv 0..1
        vec3 a; float r;
        if (!dp_insignia(mat - 42, uv, seed, N, a, r)) return true;
        albedo = a; rough = r; thin = 1.0;
    }
    else if (mat == 44) {
        // ----------------------------------------------------- engine glow
        bool jet = seed > 0.5;
        float fl = jet ? 0.92 + 0.08 * sin(time * 37.0 + seed * 50.0)
                       : 0.70 + 0.30 * hash11(floor(time * 24.0) + seed * 90.0);   // radial: exhaust stub flicker
        vec3 c = jet ? vec3(0.7, 1.0, 1.7) : vec3(2.6, 0.9, 0.22);
        albedo = vec3(0.03); rough = 0.5; thin = 1.0;
        emis = c * fl * p1 * 0.35;
    }
    else if (mat == 45) {
        // ----------------------------------------------------- airship: dark doped fabric
        vec3 fab = vec3(0.095, 0.088, 0.082);
        fab *= 0.85 + 0.3 * fbm(uv * 0.08 + seed * 9.0);          // large-scale aging of the dope
        float seam = step(0.955, fract(uv.y / 2.2));               // longitudinal seams (perimeter spacing)
        float hoop = step(0.975, fract(uv.x / 6.0));               // ring frames showing through
        fab *= 1.0 - 0.25 * seam - 0.12 * hoop;
        // sun-bleached top, sooty belly
        fab *= 1.0 + 0.18 * clamp(N.z, 0.0, 1.0) - 0.25 * clamp(-N.z, 0.0, 1.0);
        albedo = fab; rough = 0.62; thin = 0.0;
    }
    else if (mat == 46) {
        // ----------------------------------------------------- navigation lights / lenses
        albedo = vec3(0.05); thin = 1.0; rough = 0.3;
        if (seed >= 0.9) {
            emis = vec3(2.4, 2.3, 2.0) * 3.0;                       // steady white: searchlight lens / nose lamp
        } else {
            float ph = fract(time * 1.0 + seed * 7.0);
            vec3 c = seed < 0.33 ? vec3(2.0, 0.15, 0.1) : (seed < 0.66 ? vec3(0.2, 1.6, 0.3) : vec3(2.0, 2.0, 2.0));
            float on = seed < 0.66 ? (ph < 0.5 ? 1.0 : 0.15) : ((ph < 0.05 || (ph > 0.11 && ph < 0.15)) ? 1.0 : 0.0);
            emis = c * on * 1.8;
        }
    }
    else if (mat == 47) {
        // ----------------------------------------------------- exhaust streak behind jets
        float u = clamp(uv.x / max(p0, 0.1), 0.0, 1.0);            // 0 at the nozzle, 1 at the end
        float rag = hash21(floor(vec2(uv.x * 3.0, uv.y * 1.5)) + floor(time * 30.0));
        if (rag > pow(1.0 - u, 1.3) - 0.05) return true;              // ragged / flickering tail
        bool jet = seed > 0.5;
        vec3 c = jet ? vec3(0.45, 0.65, 1.1) : vec3(1.2, 0.5, 0.15);
        albedo = vec3(0.0); rough = 1.0; thin = 1.0;
        emis = c * (1.0 - u) * (1.0 - u) * p1 * 0.8;
    }
    else if (mat == 48 || mat == 49) {
        // ----------------------------------------------------- faction banners (cloth 2 x 8 m)
        int faction = mat - 48;
        bool torn = p1 > 0.5;
        vec3 field = (faction == 0) ? vec3(0.40, 0.10, 0.07) : vec3(0.070, 0.070, 0.082);
        vec3 trim  = (faction == 0) ? vec3(0.86, 0.82, 0.72) : vec3(0.90, 0.88, 0.84);
        // uv: u across the width 0..1, v along the height 0..1 (1 = top bar)
        vec3 c = field;
        // horizontal trim band near the bottom and a thin one under the top bar
        if (uv.y > 0.08 && uv.y < 0.12) c = trim;
        if (uv.y > 0.93 && uv.y < 0.95) c = trim;
        // emblem panel: 1.6 m square centred at 70% height (u 0.1..0.9, v 0.6..0.8)
        vec2 duv = (uv - vec2(0.5, 0.70)) / vec2(0.8, 0.2) + 0.5;
        if (all(greaterThan(duv, vec2(0.0))) && all(lessThan(duv, vec2(1.0)))) {
            vec4 s = (faction == 0) ? texture(t_insignia_east, duv) : texture(t_insignia_west, duv);
            c = mix(c, s.rgb, s.a);
        }
        // cloth folds (vertical ripples, phase p0) and dye variation
        float fold = 0.85 + 0.15 * sin(uv.x * 25.0 + uv.y * 6.0 + p0 * 6.2831853);
        c *= fold * (0.9 + 0.2 * fbm(uv * vec2(6.0, 20.0) + seed * 7.0));
        if (torn) {
            // soot, scorching from the bottom, lost dye
            float soot = fbm(uv * vec2(5.0, 14.0) + seed * 3.0);
            c = mix(c, vec3(0.03, 0.028, 0.026), smoothstep(0.55, 0.0, uv.y) * 0.8 + 0.3 * soot);
            if (hash21(floor(uv * vec2(8.0, 30.0)) + seed) < 0.12 * (1.0 - uv.y)) return true;  // holes
        }
        albedo = c; rough = 0.95; wet = 0.0; thin = 0.5;
    }
    else if (mat == 61) {
        // ----------------------------------------------------- prop disc (3 blades, spinning)
        vec3 a;
        if (!dp_prop(uv, p0, p1, time, a)) return true;
        albedo = a; rough = 0.45; thin = 1.0;
    }
    return false;
}

// ================================================================== press layer (materials 50-60) : texture units 7 / 8
// pasted from src/press/shader_snippets.glsl PART 1
uniform sampler2D t_vest;        // assets/textures/press_vest.png   (RGBA, rows flipped at upload)
uniform sampler2D t_graffiti;    // assets/textures/press_graffiti_atlas.png (3 tiles stacked, flipped)

// Fluorescent yellow-green rather than pure yellow: under the orange fire light a (0.95,0.85,0.08) vest turned
// red-dominant (r > 1.15 g) and the compositor classified it as FIRE (cream palette). With r/g ~ 0.76 in the
// albedo the lit vest stays r/g < 1.15, keeps its THIN class and quantises to the hivis palette group.
const vec3 HIVIS = vec3(0.72, 0.95, 0.10);
float pressHash11(float p){ p = fract(p*0.1031); p *= p+33.33; p *= p+p; return fract(p); }

// the 0.6 x 1.8 m human silhouette of material 9 (uv in metres), shared by material 55
bool pressSilhouette(float x, float y, float sw, out float tw){
    tw = mix(0.15, 0.21, smoothstep(0.75, 1.45, y));
    bool inside = false;
    if (length(vec2(x, (y-1.62))) < 0.115) inside = true;                       // head
    if (abs(x) < tw && y > 0.78 && y < 1.50) inside = true;                      // torso
    float lg = sw * 0.06;                                                        // legs
    if (y < 0.82 && ((abs(x + 0.085 + lg*(y/0.8-1.0)) < 0.075) || (abs(x - 0.085 - lg*(y/0.8-1.0)) < 0.075))) inside = true;
    if (y > 0.85 && y < 1.42 && abs(abs(x) - (tw + 0.05)) < 0.045) inside = true; // arms
    return inside;
}

// returns false when the fragment must be discarded
bool pressMaterial(int mat, vec2 uv, vec3 N, vec3 P, float seed, float p0, float p1, float time,
                   inout vec3 albedo, inout vec3 emis, inout float rough, inout float thin, inout float wet, inout float ao){
    float u = uv.x, v = uv.y;
    if (mat == 50) {
        // ---------------------------------------------- bronze, green-brown patina, slight sheen
        float n = fbm(P.xz*1.4 + P.y*0.7 + seed*20.0);
        vec3 patina = mix(vec3(0.10,0.11,0.09), vec3(0.08,0.13,0.10), smoothstep(0.35,0.75,n));
        float streak = fbm(vec2(P.x*3.0 + P.y*2.0, P.z*0.35) + seed*7.0);
        patina *= 1.0 - 0.35*p1*streak;                                           // dark in the folds
        patina = mix(patina, vec3(0.16,0.13,0.08), 0.25*smoothstep(0.7,0.95,n)*(1.0-p1)); // worn highlights
        albedo = patina; rough = 0.45; thin = 1.0; ao = 0.95;
    } else if (mat == 51) {
        // ---------------------------------------------- hi-vis yellow vest. p0 = 1: front panel from t_vest
        if (p0 > 0.5) {
            albedo = texture(t_vest, vec2(u, v)).rgb;
        } else {
            albedo = HIVIS;
            if ((v > 0.20 && v < 0.27) || (v > 0.50 && v < 0.57)) albedo = vec3(0.55,0.56,0.58);   // bands
        }
        albedo *= 0.88 + 0.12*fbm(vec2(u*6.0, v*4.0) + seed*3.0);                 // grime
        // fluorescent fabric re-emits (UV -> visible): a small self-term keeps it the brightest saturated colour at night
        emis = albedo * 0.6;
        rough = 0.35; thin = 1.0;
    } else if (mat == 52) {
        // ---------------------------------------------- retro-reflective band (p0 < 0: hidden front strip)
        if (p0 < -0.5) return false;
        albedo = vec3(0.55,0.56,0.58); rough = 0.15; wet = 0.6; thin = 1.0;
    } else if (mat == 53) {
        // ---------------------------------------------- pedestal stone, pale grey-beige, dirtied (p1 = soot)
        vec3 stone = vec3(0.46,0.43,0.37) * (0.85 + 0.3*fbm(vec2(P.x + P.y, P.z)*0.8 + seed*11.0));
        float course = step(fract(P.z / 1.15), 0.05) * (1.0 - abs(N.z));            // stone courses
        stone *= 1.0 - 0.35*course;
        float soot = p1 * (0.45 + 0.55*fbm(vec2(P.x*0.7 + P.y*0.4, P.z*1.5) + seed));
        stone = mix(stone, vec3(0.05,0.045,0.04), clamp(soot, 0.0, 0.85));
        albedo = stone; rough = 0.85; ao = 0.92;
    } else if (mat == 54) {
        // ---------------------------------------------- graffiti decal, seed picks the atlas row (3 rows)
        float row = floor(seed*3.0);
        vec4 g = texture(t_graffiti, vec2(u, (2.0 - row + v) / 3.0));
        if (g.a < 0.35) return false;
        albedo = g.rgb * 0.8; rough = 0.7;
    } else if (mat == 55) {
        // ---------------------------------------------- person in a yellow vest (billboard, uv in metres)
        float x = u - 0.3, y = v, tw;
        if (!pressSilhouette(x, y, p0, tw)) return false;
        albedo = mix(vec3(0.045,0.045,0.055), vec3(0.14,0.11,0.10), pressHash11(seed*5.0)); rough = 0.9;
        if (y > 0.92 && y < 1.47 && abs(x) < tw + 0.005) {
            albedo = HIVIS; rough = 0.35;
            if (abs(y - 1.06) < 0.03 || abs(y - 1.26) < 0.03) albedo = vec3(0.55,0.56,0.58);
            emis = albedo * 0.55;                                                  // fluorescent, see material 51
        }
        thin = 1.0;
    } else if (mat == 56) {
        // ---------------------------------------------- tricolour, u across the fly, p0 = wave phase
        vec3 c = u < 0.3333 ? vec3(0.0,0.14,0.45) : (u < 0.6667 ? vec3(0.85,0.85,0.82) : vec3(0.72,0.08,0.10));
        float ripple = 0.82 + 0.18*sin(u*14.0 - time*5.0 + p0) * (0.3 + 0.7*u);
        albedo = c * ripple; rough = 0.8; thin = 1.0;
    } else if (mat == 57) {
        // ---------------------------------------------- wheelie bin: dark green plastic, ribbed, p1 = scorch
        albedo = vec3(0.05,0.11,0.06) * (0.9 + 0.1*step(0.5, fract(v*6.0)));
        albedo = mix(albedo, vec3(0.03,0.03,0.03), p1*(0.6 + 0.4*fbm(uv*5.0 + seed*9.0)));
        rough = 0.5;
    } else if (mat == 58) {
        // ---------------------------------------------- construction barrier: diagonal red/white stripes
        float s = fract((u*2.0 + v*0.75) * 2.0);
        albedo = s < 0.5 ? vec3(0.70,0.08,0.06) : vec3(0.80,0.80,0.76);
        albedo *= 0.8 + 0.2*fbm(uv*8.0 + seed*4.0);
        rough = 0.6;
    } else if (mat == 59) {
        // ---------------------------------------------- scorched metal (car shell, scooters, chairs)
        float n = fbm(vec2(P.x*2.0 + P.y, P.z*3.0) + seed*5.0);
        albedo = mix(vec3(0.055,0.05,0.048), vec3(0.12,0.07,0.04), smoothstep(0.55,0.85,n) * (0.4 + 0.6*p1));
        rough = 0.9; thin = 0.5;
    } else if (mat == 60) {
        // ---------------------------------------------- CRS water-cannon truck, dark blue-grey; p1 = 1 cab
        albedo = vec3(0.10,0.12,0.16); rough = 0.45;
        if (p1 > 0.5 && v > 0.45 && v < 0.85 && abs(N.z) < 0.5) { albedo = vec3(0.03,0.035,0.045); rough = 0.2; }
        if (p1 < 0.5 && v > 0.30 && v < 0.36 && abs(N.z) < 0.5) albedo = vec3(0.55,0.55,0.52);   // pale stripe
        albedo *= 0.85 + 0.15*fbm(vec2(P.x + P.y, P.z)*1.5 + seed);
    } else {
        return true;   // not ours
    }
    return true;
}

// ================================================================== detailed ground (src/core/ground.py)
// t_ground (unit 9): r = signed distance to the carriageway edge (m, < 0 inside), g = class + width/64
// (0 pavement, 1 asphalt, 2 gravel allee, 3 cobbles, 4 lawn, 5 water), b = ground height, a = crowd trample.
uniform sampler2D t_ground;
uniform vec4 u_groundRect;          // x0, y0, 1/width, 1/height (m)

vec4 groundSample(vec2 xy){ return texture(t_ground, (xy - u_groundRect.xy) * u_groundRect.zw); }

// detail height field (metres) of a ground class: the normal is its derivative, so the same noise that
// tones the surface also tilts it towards / away from the fire light. Features >= 1.2 m (2 art px at 600 m).
float groundRelief(vec2 p, int cls, float seedShift){
    float h = 0.0;
    if (cls == 1) {                       // asphalt: faint rolling patches, ruts
        h = 0.018 * fbm(p * 0.30 + seedShift) + 0.010 * vnoise(p * 0.85 + 3.0);
    } else if (cls == 2) {                // gravel: fine rounded grain + rake ridges
        h = 0.035 * fbm(p * 0.42 + seedShift) + 0.020 * vnoise(p * 0.80 + 7.0);
    } else if (cls == 3) {                // cobbles: 1.3 m flagstones, each tilted, with joints
        vec2 cell = floor(p / 1.3), f = fract(p / 1.3);
        float t0 = hash21(cell + 11.0), t1 = hash21(cell + 23.0);
        float joint = smoothstep(0.0, 0.07, min(min(f.x, 1.0 - f.x), min(f.y, 1.0 - f.y)));
        h = 0.03 * ((t0 - 0.5) * f.x + (t1 - 0.5) * f.y) + 0.03 * joint;
    } else if (cls == 4) {                // lawn: tufts and worn hollows
        h = 0.05 * fbm(p * 0.35 + seedShift) + 0.025 * vnoise(p * 0.75 + 5.0);
    } else {                              // pavement slabs 1.5 m, slightly uneven
        vec2 f = fract(p / 1.5);
        float joint = smoothstep(0.0, 0.06, min(min(f.x, 1.0 - f.x), min(f.y, 1.0 - f.y)));
        h = 0.012 * fbm(p * 0.4 + seedShift) + 0.02 * joint;
    }
    return h;
}

// Fills albedo / rough / wet / puddle and perturbs N. `detail` fades the relief with distance.
void groundMaterial(vec3 P, inout vec3 N, float detail, inout vec3 albedo, inout float rough, inout float wet,
                    out float puddle, inout float ao){
    vec4 g = groundSample(P.xy);
    float dRoad = g.r;
    int cls = int(floor(g.g + 0.002));
    float width = fract(g.g) * 64.0;
    float trample = g.a;
    vec2 p = P.xy;
    float n1 = fbm(p * 0.09 + 31.0);                         // ~11 m patches
    float n2 = fbm(p * 0.33 + 7.0);                          // ~3 m grain
    float lowf = fbm(p * 0.045 + 101.0);                     // puddle / mud basins (20 m)
    puddle = 0.0;
    // --- class base
    if (cls == 1) {
        albedo = vec3(0.040, 0.043, 0.050) * (0.72 + 0.45 * n1) * (0.85 + 0.3 * n2);
        rough = 0.42; wet = 0.55;
        // gutters along the kerb collect water; low spots of the camber too
        float gutter = smoothstep(3.5, 0.6, -dRoad);
        puddle = smoothstep(0.58, 0.70, lowf + 0.10 * gutter) * (0.55 + 0.45 * gutter);
        // faint worn centre line (the SDF ridge) and the edge line
        float centre = smoothstep(0.35, 0.05, abs(-dRoad - (width * 0.5 - 0.1))) * step(9.0, width);
        float edge = smoothstep(0.3, 0.05, abs(-dRoad - 0.35));
        float wornLine = (0.45 + 0.55 * smoothstep(0.3, 0.7, n2));
        albedo = mix(albedo, vec3(0.20, 0.19, 0.16), 0.55 * centre * wornLine + 0.35 * edge * wornLine);
    } else if (cls == 2) {
        albedo = vec3(0.120, 0.108, 0.088) * (0.78 + 0.4 * n2) * (0.85 + 0.3 * n1);
        rough = 0.9; wet = 0.12;
        float mud = max(trample * 0.8, smoothstep(0.60, 0.74, lowf) * 0.7);
        albedo = mix(albedo, vec3(0.075, 0.062, 0.048), mud);
        wet = mix(wet, 0.75, mud); rough = mix(rough, 0.35, mud);
        puddle = smoothstep(0.70, 0.80, lowf) * 0.8;
    } else if (cls == 3) {
        vec2 cell = floor(p / 1.3), f = fract(p / 1.3);
        float tone = hash21(cell + 5.0);
        float joint = 1.0 - smoothstep(0.0, 0.07, min(min(f.x, 1.0 - f.x), min(f.y, 1.0 - f.y)));
        albedo = vec3(0.115, 0.110, 0.105) * (0.7 + 0.6 * tone) * (0.85 + 0.3 * n1);
        albedo = mix(albedo, albedo * 0.45, joint * detail);
        rough = 0.38; wet = 0.65;
        puddle = smoothstep(0.60, 0.72, lowf) * 0.9;
    } else if (cls == 4) {
        albedo = vec3(0.052, 0.072, 0.040) * (0.65 + 0.7 * fbm(p * 0.22 + 17.0)) * (0.85 + 0.3 * n1);
        rough = 0.95; wet = 0.08;
        float mud = clamp(trample * 1.1 + smoothstep(0.62, 0.80, lowf) * 0.5, 0.0, 1.0);
        albedo = mix(albedo, vec3(0.068, 0.058, 0.044), mud);
        wet = mix(wet, 0.6, mud); rough = mix(rough, 0.45, mud);
        puddle = smoothstep(0.74, 0.84, lowf) * mud * 0.7;
    } else if (cls == 5) {
        albedo = vec3(0.01, 0.012, 0.02); rough = 0.1; wet = 1.0;
    } else {
        vec2 f = fract(p / 1.5);
        float joint = 1.0 - smoothstep(0.0, 0.06, min(min(f.x, 1.0 - f.x), min(f.y, 1.0 - f.y)));
        albedo = vec3(0.070, 0.070, 0.076) * (0.8 + 0.35 * n1) * (0.9 + 0.2 * n2);
        albedo = mix(albedo, albedo * 0.6, joint * detail * 0.7);
        rough = 0.6; wet = 0.35;
        puddle = smoothstep(0.64, 0.76, lowf) * 0.6;
    }
    // --- kerb: lighter stone band on the pavement side of the carriageway edge, stepping down to the road
    float kerb = (dRoad > 0.0) ? smoothstep(0.75, 0.45, dRoad) : 0.0;
    if (kerb > 0.0 && cls != 1 && cls != 5) {
        albedo = mix(albedo, vec3(0.175, 0.17, 0.158) * (0.85 + 0.3 * n2), kerb);
        rough = mix(rough, 0.5, kerb); wet = mix(wet, 0.45, kerb); puddle *= 1.0 - kerb;
    }
    // --- relief normal: analytic-ish derivative of the detail field (+ the kerb and gutter slopes)
    float e = 0.45;
    float h0 = groundRelief(p, cls, 0.0);
    float hx = groundRelief(p + vec2(e, 0.0), cls, 0.0), hy = groundRelief(p + vec2(0.0, e), cls, 0.0);
    vec2 grad = vec2(hx - h0, hy - h0) / e;
    vec4 gx = groundSample(P.xy + vec2(1.0, 0.0)), gy = groundSample(P.xy + vec2(0.0, 1.0));
    vec2 gRoad = vec2(gx.r - dRoad, gy.r - dRoad);                 // points away from the carriageway
    float kerbSlope = kerb * 0.26 * (1.0 - smoothstep(0.0, 0.15, dRoad)) + kerb * 0.08;   // the face + a worn top
    float gutterSlope = (dRoad < 0.0 && dRoad > -1.2) ? -0.05 * (1.0 + dRoad / 1.2) : 0.0;
    grad += gRoad * (kerbSlope + gutterSlope);
    grad *= detail * (1.0 - 0.85 * puddle);                         // puddles are flat
    vec3 Nd = normalize(vec3(-grad, 1.0));
    N = normalize(N + Nd - vec3(0.0, 0.0, 1.0));
    // --- puddles: dark, mirror-smooth, wet (the lighting pass reflects the scene in them)
    puddle = clamp(puddle, 0.0, 1.0) * detail;
    albedo = mix(albedo, albedo * 0.55, puddle);
    rough = mix(rough, 0.04, puddle);
    wet = mix(wet, 1.0, puddle);
    ao = mix(ao, 0.92, kerb);
}

//@LIB_MATERIAL
//@PEOPLE_PALETTE
//@EFFECT_SURFACE

void main(){
    int mat = int(v_mat + 0.5);
    vec3 N = normalize(v_nrm);
    vec3 albedo = vec3(0.1);
    vec3 emis = vec3(0.0);
    float rough = 0.8, wet = 0.0, thin = 0.0, ao = 1.0;
    float seed = v_seed;
    float h = v_p0;
    float damage = v_p1;
    float u = v_uv.x, v = v_uv.y;
    // grid power: blocks beyond the blackout wavefront lose their lights (a few keep generators)
    float power = 1.0;
    if (length(v_pos.xy) > u_blackR) power = (hash21(floor(v_pos.xy / 45.0)) < 0.08) ? 1.0 : u_blackLvl;

    if (mat == 9 || mat == 22 || mat == 23 || mat == 70) {
        // ---------------------------------------------- human silhouette billboard (0.6 x 1.8 m)
        // p0 = walk phase (-1..1); p1 > 0.5 = prone (quad is 1.8 x 0.6, axes swapped), p1 < 0.5 = LOD darkening
        bool prone = damage > 0.5;
        float x = prone ? (v - 0.3) : (u - 0.3), y = prone ? u : v;
        float sw = h;
        bool inside = false;
        // head
        if (length(vec2(x, (y-1.62)*1.0)) < 0.115) inside = true;
        // torso (shoulders slightly wider)
        float tw = mix(0.15, 0.21, smoothstep(0.75, 1.45, y));
        if (abs(x) < tw && y > 0.78 && y < 1.50) inside = true;
        // legs: wide stride so the walk cycle reads at the art-pixel scale
        float lg = sw * 0.16;
        if (y < 0.82 && ((abs(x + 0.085 + lg*(y/0.8-1.0)) < 0.08) || (abs(x - 0.085 - lg*(y/0.8-1.0)) < 0.08))) inside = true;
        // arms swing opposite to the legs
        float asw = -sw * 0.10 * (1.0 - smoothstep(1.25, 1.42, y));
        if (y > 0.85 && y < 1.42 && (abs(x + tw + 0.05 - asw) < 0.05 || abs(x - tw - 0.05 - asw) < 0.05)) inside = true;
        if (mat == 23 && y > 0.45 && y < 1.45 && abs(x) < 0.30) inside = true;    // riot shield
        bool phone = false;
        if (mat == 70 && !prone) {
            // raised arm holding a phone: thin arm + a glowing blob above the head
            if (y > 1.40 && y < 1.86 && abs(x - 0.17) < 0.045) inside = true;
            if (length(vec2((x - 0.17)/0.19, (y - 1.94)/0.15)) < 1.0) { inside = true; phone = true; }
        }
        if (!inside) discard;
        if (mat == 9 || mat == 70) {
            float hv = hash11(seed*5.0);
            albedo = mix(vec3(0.045,0.045,0.055), vec3(0.30,0.26,0.22), hv*hv); rough = 0.9;
        }
        else if (mat == 22) { albedo = (y > 1.50) ? vec3(0.30,0.32,0.34) : vec3(0.040,0.045,0.062); rough = 0.6; }
        else {
            // shield wall: pale polycarbonate shields + light helmets so the line reads as a bright cool band
            albedo = (y > 0.45 && y < 1.45 && abs(x) < 0.30 && abs(x) > tw*0.6) ? vec3(0.42,0.46,0.52)
                   : ((y > 1.50) ? vec3(0.32,0.34,0.36) : vec3(0.040,0.045,0.062));
            rough = 0.25; wet = 0.5;
        }
        if (!prone) albedo *= 1.0 - damage * 1.6;          // LOD billboards (2-3 people each) are darker
        if (phone) { albedo = vec3(0.02); emis = vec3(1.4,1.7,2.4) * 1.6 * (0.9 + 0.1*sin(u_time*3.0 + seed*40.0)); }
        thin = 1.0;
    }
    else if (mat == 98) {
        // ---------------------------------------------- library person (src/crowds/library_people.py, A15)
        // seed = family + 6*(build + 6*(mirror + 2*accessory bits)); p0 = walk phase; p1 = palette indices
        int code = int(seed + 0.5);
        int fam = code % 6, build = (code / 6) % 6, mir = (code / 36) % 2, acc = code / 72;
        int ci = int(v_p1 + 0.5);
        vec3 cTop = PPL_PAL[ci % 128], cBot = PPL_PAL[(ci / 128) % 128], cAcc = PPL_PAL[ci / 16384];
        bool prone = fam == 5;
        float x = prone ? (v - 0.3) : (u - 0.3), y = prone ? u : v;
        if (mir == 1) x = -x;                                   // +x = facing direction
        float bw = 0.90 + 0.05 * float(build);                  // shoulder / hip width
        float hr = 0.105 + 0.006 * float(build % 3);            // head radius
        float sw = (fam == 0) ? h : 0.0;                        // only walkers swing
        // per family: lean forward of the upper body, heights of hip, shoulder and head centre
        float lean = (fam == 2) ? 0.28 : 0.0;
        float hip = 0.82, sho = 1.45, hc = 1.62;
        if (fam == 3) { hip = 0.50; sho = 1.05; hc = 1.20; lean = 0.15; }       // crouched / kneeling
        if (fam == 4) { hip = 0.52; sho = 1.12; hc = 1.29; }                    // seated
        float xs = x - lean * max(y - hip, 0.0);                                // sheared upper body
        int part = 0;                                                           // 1 legs, 2 torso, 3 head, 4 accent
        if (length(vec2(xs - lean * 0.1, y - hc)) < hr) part = 3;
        float tw = mix(0.15, 0.21, smoothstep(hip, sho, y)) * bw;
        if (part == 0 && abs(xs) < tw && y > hip - 0.04 && y < sho + 0.05) part = 2;
        if (part == 0) {
            if (fam == 4) {                                                     // seated: thighs forward, shins down
                if (y > hip - 0.12 && y < hip + 0.02 && x > -0.12 && x < 0.30) part = 1;
                if (x > 0.20 && x < 0.30 && y < hip) part = 1;
            } else if (fam == 3) {                                              // crouched: folded legs
                if (y < hip && abs(x - 0.04) < 0.17 * bw) part = 1;
            } else {
                float lg = sw * 0.16;
                if (y < hip && ((abs(x + 0.085 + lg * (y / hip - 1.0)) < 0.08 * bw) ||
                                (abs(x - 0.085 - lg * (y / hip - 1.0)) < 0.08 * bw))) part = 1;
            }
        }
        // arms: swing for walkers, hang for the others
        float asw = -sw * 0.10 * (1.0 - smoothstep(sho - 0.2, sho - 0.03, y));
        if (part == 0 && y > hip + 0.03 && y < sho - 0.03 && abs(abs(xs - asw) - tw - 0.05) < 0.05) part = 2;
        // accessories (bits of ACC_BITS)
        if ((acc & 1) != 0 && part == 0 && xs < -tw + 0.02 && xs > -tw - 0.13 && y > hip + 0.15 && y < sho - 0.02) part = 4;  // backpack
        if ((acc & 2) != 0 && part == 0 && abs(x - tw - 0.07) < 0.07 && y > hip - 0.12 && y < hip + 0.08) part = 4;          // bag
        if ((acc & 4) != 0 && part == 0 && abs(y - hc - hr * 0.7) < 0.03 && abs(xs - lean * 0.1) < hr * 1.6) part = 4;       // hat brim
        if ((acc & 8) != 0 && part == 0 && length(vec2((x - 0.05) / 0.42, (y - hc - 0.30) / 0.16)) < 1.0 && y > hc + 0.24) part = 4;  // umbrella
        if ((acc & 8) != 0 && part == 0 && abs(x - 0.05) < 0.012 && y > sho - 0.1 && y < hc + 0.3) part = 4;
        if ((acc & 16) != 0 && part == 3 && y > hc + hr * 0.15) part = 4;                                                    // helmet
        if ((acc & 32) != 0 && part == 0 && abs(xs) < tw + 0.09 && y > hip - 0.25 && y < sho) part = 4;                       // blanket
        if ((acc & 64) != 0 && part == 0 && abs(x - tw - 0.10) < 0.11 && y > hip - 0.30 && y < hip - 0.02) part = 4;         // bundle / case
        if ((acc & 128) != 0 && part == 0 && abs(x - 0.30 + 0.12 * (y / hip)) < 0.015 && y < hip + 0.05) part = 4;           // cane / shovel
        if (part == 0) discard;
        float hv = hash11(v_p1 * 0.013 + seed * 0.37);
        albedo = (part == 1) ? cBot : (part == 2) ? cTop : (part == 4) ? cAcc : vec3(0.16, 0.12, 0.10);
        if (part == 2 && abs(y - sho + 0.03) < 0.04) albedo = cAcc;            // scarf / collar band
        albedo *= 0.85 + 0.3 * hv;
        rough = 0.9; thin = 1.0;
    }
    else if (mat == 10 && v_uv.y < 0.56) {
        // torch flame billboard: elongated flickering blob
        float x = (u - 0.175) / 0.175, y = v / 0.55;
        float fl = sin(u_time*(9.0+6.0*seed) + seed*80.0);
        float shape = 1.0 - length(vec2(x*1.2, (y-0.4)*1.6 - 0.1*fl));
        if (shape < 0.0) discard;
        albedo = vec3(0.05); thin = 1.0;
        emis = mix(vec3(2.2,0.7,0.15), vec3(3.2,1.8,0.7), shape) * (0.85 + 0.15*fl) * 2.2;
    }
    else if (mat == 5 || mat == 16) {
        // ----------------------------------------------------- facade (style from the city_style uniforms)
        float vertical = 1.0 - abs(N.z);
        vec3 stone = mix(u_facA, u_facB, hash11(seed*7.1));
        if (hash11(seed*13.7 + 0.5) < u_facAlt) stone = mix(u_facC, u_facD, hash11(seed*7.1));
        stone *= 0.85 + 0.3*fbm(vec2(u*0.35, v*0.35) + seed*40.0);
        // vertical weathering streaks and dirt accumulating below ledges
        float streak = fbm(vec2(u*1.6, v*0.08) + seed*13.0);
        stone *= 1.0 - 0.35*damage*streak - 0.25*smoothstep(0.6,1.0,damage);
        // floors: ground floor, then regular floors
        float gf = u_facFloors.x, fh = u_facFloors.y;
        if (u_facVar > 0.0) fh *= 1.0 + 0.16*u_facVar*(hash11(seed*17.3) - 0.5);
        float fl = (v < gf) ? 0.0 : 1.0 + floor((v-gf)/fh);
        float fv = (v < gf) ? v/gf : fract((v-gf)/fh);          // 0..1 within floor
        float pitch = u_facPitch.x + u_facPitch.y*hash11(seed*3.3+1.0);
        float uoff = hash11(seed*5.7)*pitch;
        float col = floor((u+uoff)/pitch);
        float fu = fract((u+uoff)/pitch);
        // window rect
        float ww = (v < gf) ? 0.55 : 0.46;   // relative width
        float wh0 = (v < gf) ? 0.12 : 0.22;
        float wh1 = (v < gf) ? 0.86 : 0.84;
        if (u_facVar > 0.0) {
            float hv = hash11(seed*23.9);
            ww *= 1.0 + 0.6*u_facVar*(hash11(seed*29.1) - 0.5);           // narrower / wider openings
            if (v >= gf && hv < 0.45*u_facVar) { wh0 = 0.10; wh1 = 0.88; }  // tall balcony doors
            if (v < gf && hv > 1.0 - 0.6*u_facVar) { ww = 0.86; wh0 = 0.06; wh1 = 0.80; }   // shopfront
        }
        bool inwin = (abs(fu-0.5) < ww*0.5) && (fv > wh0) && (fv < wh1) && (v < h-0.9) && vertical > 0.5;
        // cornice and balcony bands (two given floors, or every u_facBandEvery-th floor above the ground floor)
        float band = 0.0;
        bool band_floor = (u_facBandEvery > 0.5) ? (fl >= 1.0 && mod(fl, u_facBandEvery) < 0.5) : (fl == u_facBands.x || fl == u_facBands.y);
        if (band_floor) band = smoothstep(0.0,0.03,fv)*(1.0-smoothstep(0.22,0.26,fv));
        float cornice = smoothstep(h-1.1, h-0.9, v)*(1.0-smoothstep(h-0.3,h-0.1,v));
        albedo = stone;
        albedo = mix(albedo, stone*0.45, band);         // iron balcony: darker band
        albedo = mix(albedo, stone*1.08, cornice);
        // ground floor darker shopfronts / dirt
        albedo *= mix(0.55, 1.0, smoothstep(0.0, gf, v));
        ao = mix(0.55, 1.0, smoothstep(0.0, 12.0, v));   // street canyon darkening
        if (mat == 16) { albedo = vec3(0.045,0.040,0.036) + 0.02*streak; ao *= 0.8; }
        if (inwin) {
            float wseed = hash21(vec2(col, fl) + seed*101.0);
            albedo = vec3(0.05,0.055,0.07);
            rough = 0.25;
            if (mat == 16) {
                // interior fire glow
                float fl1 = 0.6 + 0.4*sin(u_time*(2.0+3.0*wseed) + wseed*31.0) * sin(u_time*1.3 + wseed*17.0);
                // fire inside: only some windows glow, more towards the upper floors
                float on = step(0.84 - 0.10*clamp(fl/6.0, 0.0, 1.0), wseed);
                emis = mix(vec3(2.2,0.55,0.10), vec3(3.6,1.6,0.5), wseed) * fl1 * on * 1.1;
                albedo = vec3(0.02);
            } else {
                // sparse residual lighting; power is failing: ~6% lit, warm, a few flicker
                float lit_p = 0.065 * (1.0 - 0.6*damage);
                float on = step(wseed, lit_p);
                float flick = 1.0;
                if (wseed < lit_p*0.25) flick = 0.5 + 0.5*step(0.3, hash21(vec2(floor(u_time*7.0 + wseed*50.0), col)));
                vec3 wcol = mix(vec3(1.0,0.72,0.42), vec3(0.85,0.85,0.95), step(0.92, hash11(wseed*77.0)));
                emis = wcol * on * flick * 1.1 * power;
                // broken / dark windows on damaged buildings
                if (hash11(wseed*9.0) < damage*0.5) { emis = vec3(0.0); albedo = vec3(0.025,0.025,0.03); }
            }
        } else if (band > 0.5) {
            thin = 0.0;
        }
        wet = 0.0;
    }
    else if (mat == 6) {
        // ----------------------------------------------------- zinc mansard roof
        vec3 zinc = mix(vec3(0.22,0.245,0.28), vec3(0.17,0.19,0.22), hash11(seed*4.4));
        zinc *= 0.85 + 0.3*fbm(vec2(u*0.5, v*0.5)+seed*20.0);
        // seam lines of zinc sheets
        float seam = smoothstep(0.93,0.97,fract(u/0.7));
        zinc *= 1.0 - 0.12*seam;
        // dormers on the sloped band: periodic lighter boxes with a dark window
        if (N.z < 0.95) {
            float dp = 4.2 + hash11(seed*2.2)*1.5;
            float du = fract((u + seed*10.0)/dp);
            if (abs(du-0.5) < 0.16 && v < 2.3 && v > 0.3) {
                zinc *= 1.12;
                if (abs(du-0.5) < 0.09 && v < 1.7 && v > 0.6) { zinc = vec3(0.04,0.045,0.06); 
                    float ws = hash21(vec2(floor((u+seed*10.0)/dp), seed*50.0));
                    if (ws < 0.05) emis = vec3(1.0,0.7,0.4)*0.9; }
            }
        }
        albedo = zinc;
        if (damage > 0.72) albedo = mix(albedo, vec3(0.05,0.045,0.04), smoothstep(0.72,0.9,damage));
        rough = 0.55; wet = 0.35;
    }
    else if (mat == 7) { albedo = mix(vec3(0.30,0.22,0.17), vec3(0.22,0.20,0.19), hash11(seed*9.1)); rough = 0.9; thin = 0.5; }
    else if (mat == 19) { albedo = vec3(0.05); thin = 1.0; }
    else if (mat == 17) {
        // far city: simplified
        vec3 stone = mix(vec3(0.50,0.48,0.44), vec3(0.40,0.40,0.40), hash11(seed*7.1));
        albedo = stone * (0.8 + 0.25*hash21(floor(vec2(u,v)*0.3)+seed));
        float lit = step(0.993, hash21(floor(vec2(u*0.4, v*0.3)) + seed*31.0));
        if (abs(N.z) < 0.5) emis = vec3(1.0,0.75,0.45)*lit*0.5*power;
        rough = 0.9;
    }
    else if (mat == 18) {
        // office towers (La Defense / Front de Seine): dark glass, sparse lights
        albedo = vec3(0.07,0.085,0.10);
        rough = 0.3;
        vec2 cell = floor(vec2(u/3.0, v/3.4));
        float lit = step(0.955, hash21(cell + seed*13.0));
        if (abs(N.z) < 0.5) emis = mix(vec3(0.9,0.85,0.75), vec3(1.0,0.7,0.4), hash21(cell*1.7)) * lit * 0.9 * power;
        if (abs(N.z) < 0.5 && mod(cell.y, 11.0) == 0.0) albedo *= 1.4;
    }
    else if (mat == 1 && h > 0.5) {
        // detailed ground (dense mesh of the Champ de Mars / quays): classes, kerbs, puddles, relief from t_ground.
        // The relief fades out beyond ~1 km, where an art pixel covers several metres of ground.
        float detail = 1.0 - smoothstep(900.0, 1700.0, v_depth);
        float puddle;
        groundMaterial(v_pos, N, detail, albedo, rough, wet, puddle, ao);
        seed = puddle;                                   // o_misc.z carries the puddle mask for the lighting pass
    }
    else if (mat == 1) { albedo = vec3(0.065,0.065,0.07) * (0.8+0.3*fbm(v_pos.xy*0.02)) * (0.85+0.3*fbm(v_pos.xy*0.3)); rough = 0.85; wet = 0.3; seed = 0.0; }
    else if (mat == 2) {
        albedo = vec3(0.040,0.044,0.052) * (0.8+0.3*fbm(v_pos.xy*0.05)) * (0.85+0.3*fbm(v_pos.xy*0.3)); rough = 0.35; wet = 0.8;
        seed = smoothstep(0.62, 0.74, fbm(v_pos.xy*0.045 + 101.0)) * (1.0 - smoothstep(900.0, 1700.0, v_depth));
        rough = mix(rough, 0.04, seed); albedo *= 1.0 - 0.4*seed;
    }
    else if (mat == 3) { albedo = vec3(0.0); rough = 0.05; wet = 1.0; }
    else if (mat == 4) { albedo = vec3(0.052,0.07,0.042) * (0.65+0.6*fbm(v_pos.xy*0.03)) * (0.85+0.3*fbm(v_pos.xy*0.3)); rough = 0.9; seed = 0.0; }
    // ------------------------------------------------------------------ set dressing (62-64, src/architecture/dressing.py)
    else if (mat == 62) {
        // tree: p1 < 0.5 trunk (bark), >= 0.5 canopy (dark sparse foliage, bare / burnt by p1 - 0.5)
        bool canopy = damage >= 0.5;
        float burnt = canopy ? damage - 0.5 : damage;
        if (canopy) {
            // ragged silhouette: discard holes so the box reads as a clump of foliage, more holes when burnt
            float hole = hash21(floor(v_pos.xy * 1.6) + floor(v_pos.z * 1.6) * 7.0 + seed * 50.0);
            if (hole < 0.22 + 0.5 * burnt) discard;
            albedo = mix(vec3(0.030, 0.040, 0.026), vec3(0.028, 0.024, 0.020), burnt) * (0.8 + 0.4 * hash11(seed * 3.0));
            rough = 0.95; thin = 0.5; ao = 0.8;
        } else {
            albedo = mix(vec3(0.075, 0.065, 0.055), vec3(0.030, 0.028, 0.026), burnt) * (0.85 + 0.3 * fbm(vec2(v_pos.z * 0.8, seed * 30.0)));
            rough = 0.9; thin = 0.5;
        }
    }
    else if (mat == 63) {
        // lamp post: dark painted iron; the head glows only on the few posts still fed (p1 = 1 flicker, 2 dim)
        albedo = vec3(0.045, 0.047, 0.05); rough = 0.5; thin = 1.0;
        if (h < 0.5) {                                   // the head box
            albedo = vec3(0.06);
            float on = 0.0;
            if (damage > 1.5) on = 0.55 * power;
            else if (damage > 0.5) on = power * (0.25 + 0.75 * step(0.45, hash21(vec2(floor(u_time * 9.0 + seed * 40.0), seed)))) * (0.6 + 0.4 * sin(u_time * 23.0 + seed * 80.0));
            emis = vec3(1.0, 0.72, 0.42) * 2.2 * on;
        }
    }
    else if (mat == 64) {
        // street furniture / rubble: p1 = 0 bench (dark wood slats), 1 bin, 2 rubble (stone, concrete, charred)
        if (damage < 0.5) { albedo = vec3(0.09, 0.07, 0.05) * (0.8 + 0.4 * step(0.5, fract(v_uv.y * 2.5))); rough = 0.85; }
        else if (damage < 1.5) { albedo = vec3(0.05, 0.09, 0.055); rough = 0.5; }
        else {
            float k = hash11(seed * 7.0);
            albedo = (k < 0.5) ? vec3(0.17, 0.16, 0.15) : ((k < 0.8) ? vec3(0.10, 0.09, 0.08) : vec3(0.035, 0.03, 0.03));
            albedo *= 0.8 + 0.4 * fbm(v_pos.xy * 2.0 + seed * 9.0);
            rough = 0.9;
        }
        thin = 0.5;
    }
    else if (mat == 14) { albedo = vec3(0.42,0.40,0.35)*(0.85+0.2*fbm(v_pos.xy*0.3)); rough = 0.7; wet = 0.4; ao = 0.9; }
    else if (mat == 8) { albedo = vec3(0.14,0.10,0.075); rough = 0.5; thin = 1.0; }
    else if (mat == 25) {
        // generic landmark stone (src/architecture/landmarks.py): pale weathered masonry, courses every ~0.9 m
        vec3 stone = mix(vec3(0.46,0.42,0.36), vec3(0.58,0.54,0.47), hash11(seed*7.1));
        stone *= 0.82 + 0.3*fbm(vec2(v_uv.x*0.4, v_uv.y*0.4) + seed*23.0);
        stone *= 1.0 - 0.18*step(0.92, fract(v_uv.y / 0.9));
        albedo = stone; rough = 0.75; wet = 0.3;
        // floodlit from below: warm, strongest at the base, fading up the building; fails with the landmark lights
        emis = albedo * vec3(1.0, 0.82, 0.60) * u_lmFlood * u_tower_light * (1.0 - 0.65*smoothstep(0.0, 140.0, v_uv.y));
    }
    else if (mat == 26) {
        // generic landmark metal: dark painted iron / weathered copper
        albedo = mix(vec3(0.10,0.09,0.08), vec3(0.12,0.16,0.13), hash11(seed*3.3)) * (0.85 + 0.3*fbm(v_uv*0.5 + seed*5.0));
        rough = 0.45; wet = 0.5;
        emis = albedo * vec3(1.0, 0.82, 0.60) * u_lmFlood * u_tower_light * (1.0 - 0.65*smoothstep(0.0, 140.0, v_uv.y));
    }
    else if (mat == 20) {
        albedo = vec3(0.05); thin = 1.0;
        float flick = 0.85 + 0.15*sin(u_time*3.0 + seed*40.0);
        float on = u_tower_light;
        if (seed > 0.98) { // summit beacon: slow double pulse
            float ph = fract(u_time*0.25);
            on = u_tower_light * (ph < 0.08 || (ph > 0.14 && ph < 0.22) ? 1.0 : 0.05);
            emis = vec3(1.6,1.5,1.3) * on * 3.0;
        } else {
            emis = vec3(1.0,0.60,0.20) * 2.6 * on * flick;
        }
    }
    else if (mat == 13) { albedo = vec3(0.12,0.10,0.08); rough = 0.9; }
    else if (mat == 11) { albedo = mix(vec3(0.10,0.10,0.11), vec3(0.25,0.22,0.20), hash11(seed*3.0)); rough = 0.35; wet = 0.6; }
    else if (mat == 15) {
        // emergency vehicle: body + flashing blue strobes on roof (France)
        albedo = vec3(0.12,0.12,0.14); rough = 0.35;
        float ph = fract(u_time*1.6 + seed*3.0);
        float str = (ph < 0.06 || (ph > 0.12 && ph < 0.18)) ? 1.0 : 0.0;
        if (v > 0.5) emis = vec3(0.25,0.45,2.2) * str * 3.2;
        thin = 1.0;
    }
    else if (mat == 9) { albedo = mix(vec3(0.05,0.05,0.06), vec3(0.14,0.11,0.09), hash11(seed*5.0)); rough = 0.9; thin = 1.0; }
    else if (mat == 22) { albedo = vec3(0.045,0.05,0.07); rough = 0.6; thin = 1.0; }
    else if (mat == 23) { albedo = vec3(0.10,0.11,0.12); rough = 0.2; thin = 1.0; }
    else if (mat == 10) { albedo = vec3(0.1); thin = 1.0;
        float fl1 = 0.7 + 0.3*sin(u_time*(9.0+6.0*seed) + seed*80.0)*sin(u_time*3.7+seed*20.0);
        emis = vec3(2.5,1.1,0.35) * fl1 * 2.0; }
    else if (mat == 12) { albedo = vec3(0.06,0.06,0.065); rough = 0.4; thin = 1.0; }
    else if (mat == 24) { albedo = vec3(0.05); thin = 1.0;
        // navigation lights: seed selects colour/phase. 0.0-0.33 red, 0.33-0.66 green, 0.66-1 white strobe
        float ph = fract(u_time*1.0 + seed*7.0);
        vec3 c = seed < 0.33 ? vec3(2.0,0.15,0.1) : (seed < 0.66 ? vec3(0.2,1.6,0.3) : vec3(2.0,2.0,2.0));
        float on = seed < 0.66 ? (ph < 0.5 ? 1.0 : 0.15) : (ph < 0.05 ? 1.0 : 0.0);
        emis = c * on * 1.8; }
    else if (mat == 21) { albedo = vec3(0.02); emis = vec3(4.0,1.4,0.3); }
    // ------------------------------------------------------------------ crowds / clashes (70-72)
    else if (mat == 71) {
        // flag / banner cloth on a pole above the crowd (uv 0..1), waving with p0
        float wave = sin(u*6.0 + u_time*(3.0 + seed*2.0) + seed*20.0) * 0.5 + 0.5;
        float edge = 0.08 + 0.12*wave*u;
        if (v < edge || v > 1.0 - edge*0.5 || u < 0.08) discard;
        if (abs(u - 0.04) < 0.045) { albedo = vec3(0.08); }                // pole
        else {
            float hv = hash11(seed*3.3);
            albedo = hv < 0.45 ? vec3(0.24,0.05,0.04) : (hv < 0.8 ? vec3(0.05,0.05,0.06) : vec3(0.40,0.37,0.32));
            albedo *= 0.75 + 0.35*wave;
        }
        rough = 0.95; thin = 1.0;
    }
    else if (mat == 72) {
        // projectile: stones / bottles (dark) or hand flares (orange, emissive) by seed
        if (seed > 0.68) { albedo = vec3(0.05); emis = vec3(2.6,0.9,0.25) * (1.6 + 0.6*sin(u_time*40.0 + seed*90.0)); }
        else albedo = mix(vec3(0.22,0.22,0.2), vec3(0.35,0.3,0.22), hash11(seed*7.0));
        rough = 0.7; thin = 1.0;
    }
    // ------------------------------------------------------------------ armour (73-79)
    else if (mat == 73) {
        // riveted armour plate, olive-grey, with rivet rows along the seams
        vec3 plate = vec3(0.30,0.33,0.30) * (0.85 + 0.3*hash11(h*3.1 + seed*5.0));
        plate *= 0.9 + 0.2*fbm(vec2(u, v)*1.3 + h*7.0);
        // top decks catch the sky / searchlight spill: lighter, cooler slab seen from the high camera
        plate = mix(plate, vec3(0.38,0.42,0.42), 0.5*clamp(N.z, 0.0, 1.0));
        vec2 cell = vec2(fract(u/0.55), fract(v/0.45));
        float rivet = step(length(cell - vec2(0.5, 0.12)) , 0.08) * step(0.45, fract(v/0.9));
        plate = mix(plate, plate*1.6, rivet);
        float seam = smoothstep(0.96, 0.99, fract(v/0.9));
        plate *= 1.0 - 0.3*seam;
        albedo = plate; rough = 0.55; wet = 0.25;
    }
    else if (mat == 74) {
        // track / wheel: dark rubber-steel with tread segments that roll with p0 (distance travelled)
        float seg = fract((u - h) / 0.9);
        albedo = mix(vec3(0.035,0.035,0.035), vec3(0.11,0.11,0.10), step(0.5, seg));
        if (abs(N.z) > 0.5) albedo = vec3(0.06);
        rough = 0.6; wet = 0.3;
    }
    else if (mat == 75) {
        // vehicle lamps: p0 = 0 headlight, 1 tail light, 2 exhaust-stack glow, 3 turret searchlight (p1 = on)
        albedo = vec3(0.05); thin = 1.0;
        if (h > 2.5) emis = vec3(1.0,0.95,0.85) * 9.0 * damage + vec3(0.02);
        else if (h > 1.5) emis = vec3(1.8,0.45,0.08) * (0.7 + 0.3*sin(u_time*9.0 + seed*20.0)) * 1.2;
        else if (h > 0.5) emis = vec3(1.6,0.12,0.05) * 0.9;
        else emis = vec3(1.0,0.78,0.48) * 5.0 * (0.92 + 0.08*sin(u_time*17.0 + seed*30.0));
    }
    else if (mat == 76) { albedo = vec3(0.16,0.15,0.14) * (1.0 - 0.5*h); rough = 1.0; }   // exhaust puff (p0 = age)
    else if (mat == 77) { albedo = vec3(0.09,0.09,0.08); rough = 0.4; }                    // turret ring
    else if (mat == 78) {
        // tank insignia plate (uv 0..1): the invented EAST emblem over the hull plate colour (tanks are EAST)
        vec4 s = texture(t_insignia_east, vec2(u, v));
        vec3 plate = vec3(0.30,0.33,0.30) * (0.8 + 0.2*fbm(vec2(u, v)*3.0 + seed*5.0));
        albedo = mix(plate, s.rgb * (0.75 + 0.25*fbm(vec2(u, v)*6.0 + seed*5.0)), s.a); rough = 0.8;
    }
    else if (mat == 79) { albedo = (h > 0.5) ? vec3(0.22,0.24,0.22) : vec3(0.05); thin = 1.0; }   // antenna / gun barrel (p0 = 1)

    // ------------------------------------------------------------------ dieselpunk (40-49, 61) / press (50-60)
    else if ((mat >= 40 && mat <= 49) || mat == 61) {
        if (dp_material(mat, v_pos, N, v_uv, seed, v_p0, v_p1, u_time, albedo, emis, rough, thin, wet)) discard;
    }
    else if (mat >= 50 && mat <= 60) {
        if (!pressMaterial(mat, v_uv, N, v_pos, seed, v_p0, v_p1, u_time, albedo, emis, rough, thin, wet, ao)) discard;
    }
    else if (mat >= 80 && mat <= 85) {
        if (rave_material(mat, v_pos, N, v_uv, seed, v_p0, v_p1, u_time, albedo, emis, rough, thin, wet)) discard;
    }
    else if (mat == 86) {                 // weather: lightning bolt ribbon ([WG2])
        if (weather_material(mat, v_pos, N, v_uv, seed, v_p0, v_p1, u_time, albedo, emis, rough, thin, wet)) discard;
    }
    else if ((mat >= 65 && mat <= 69) || mat == 89) {    // blocking proxies (src/pipeline/classes.py PROXY_MATERIALS): flat, two-sided
        if (dot(N, u_cam - v_pos) < 0.0) N = -N;
        albedo = vec3(0.45); rough = 0.9;
    }
    else if (mat >= 90 && mat <= 97) {    // generic detail materials (src/architecture/instancer.py DETAIL_MATERIALS)
        if (dot(N, u_cam - v_pos) < 0.0) N = -N;  // two-sided: generated meshes do not all wind outwards
        float n1 = fbm(v_uv * 1.7 + seed * 31.0), n2 = fbm(v_pos.xy * 0.9 + seed * 7.0);
        float hs = hash11(seed * 19.3);
        if (mat == 90) {          // broken concrete / masonry: grey with soot and darker fractures
            albedo = mix(vec3(0.26,0.25,0.23), vec3(0.46,0.44,0.40), hs) * (0.7 + 0.5*n1) * (1.0 - 0.45*smoothstep(0.62, 0.7, n2));
            rough = 0.92; wet = 0.15;
        } else if (mat == 91) {   // burnt metal: rust and black
            albedo = mix(vec3(0.05,0.045,0.04), vec3(0.30,0.14,0.07), smoothstep(0.35, 0.75, n1)) * (0.8 + 0.4*n2);
            rough = 0.75; wet = 0.3;
        } else if (mat == 92) {   // cloth: muted, dirty colours
            vec3 c = (hs < 0.25) ? vec3(0.13,0.16,0.24) : (hs < 0.5) ? vec3(0.20,0.21,0.13) : (hs < 0.75) ? vec3(0.27,0.12,0.09) : vec3(0.22,0.21,0.20);
            albedo = c * (0.75 + 0.4*n1); rough = 1.0; wet = 0.2;
        } else if (mat == 93) {   // glass shards / panes: dark, glossy
            albedo = vec3(0.05,0.06,0.07); rough = 0.08; wet = 0.9;
        } else if (mat == 94) {   // wood: weathered planks
            albedo = mix(vec3(0.20,0.13,0.08), vec3(0.34,0.24,0.15), hs) * (0.75 + 0.35*fbm(vec2(v_uv.x*0.4, v_uv.y*6.0) + seed));
            rough = 0.85; wet = 0.2;
        } else if (mat == 95) {   // ash / soot
            albedo = vec3(0.05,0.05,0.05) * (0.7 + 0.6*n1); rough = 1.0;
        } else if (mat == 96) {   // painted metal: faded paint over rust
            vec3 paint = (hs < 0.33) ? vec3(0.32,0.08,0.06) : (hs < 0.66) ? vec3(0.10,0.18,0.26) : vec3(0.38,0.36,0.30);
            albedo = mix(paint, vec3(0.22,0.11,0.06), smoothstep(0.55, 0.8, n1)); rough = 0.55; wet = 0.35;
        } else {                  // plastic
            albedo = vec3(0.15 + 0.4*hs, 0.15 + 0.3*fract(hs*7.0), 0.15 + 0.3*fract(hs*13.0)) * 0.7; rough = 0.6;
        }
    }
    else if (mat >= 100 && mat <= 199) {  // plugin layers (src/layers/library, spliced by src/layers/shader_hooks.py)
        if (lib_material(mat, v_pos, N, v_uv, seed, v_p0, v_p1, u_time, albedo, emis, rough, thin, wet, ao) == 2) discard;
    }
    if (u_fxN > 0) effects_surface(v_pos, N, mat, seed, albedo, emis, rough, thin, wet);
    o_albedo = vec4(albedo, rough);
    o_normal = vec4(N, v_mat);
    o_emis = vec4(emis, v_depth);
    o_misc = vec4(wet, thin, seed, ao);
}
