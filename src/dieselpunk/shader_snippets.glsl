// =====================================================================================
// DIESELPUNK MATERIALS (ids 40..49 + 61 prop disc; 50 was remapped to 61 because 50..60 are the press layer)
// -- snippets to PASTE into src/shaders/gbuffer.frag
// =====================================================================================
// The file is organised in three blocks, each marked with a `>>> PASTE` header:
//   [A] uniforms           -> next to the other uniforms at the top of gbuffer.frag
//   [B] functions          -> after fbm() and before main()
//   [C] the material branch -> inside main(), before the `o_albedo = ...` writes
// src/dieselpunk/preview.py compiles exactly this text (with its own tiny main), so the
// snippets are known to build under #version 430. They rely on hash11 / hash21 / fbm
// which gbuffer.frag already defines.
//
// Vertex channel conventions (see src/dieselpunk/materials.py):
//   seed : per-vehicle random (hull) | type selector (engine 44, nav light 46)
//   p0   : prop disc spin phase (turns) | exhaust streak length (m) | banner wave phase
//   p1   : hull variant 0 paint / 1 glazing / 2 dark metal | prop spin dir | glow intensity | banner torn
// -------------------------------------------------------------------------------------

// >>> PASTE [A] : uniforms --------------------------------------------------------------
uniform sampler2D t_insignia_east;   // assets/textures/insignia_east_256.png (RGBA, straight alpha)
uniform sampler2D t_insignia_west;   // assets/textures/insignia_west_256.png
// <<< end [A]

// >>> PASTE [B] : functions -------------------------------------------------------------
// Painted dural hull: panel lines + rivet rows from the metric uv the lofts provide.
vec3 dp_hull(int faction, vec2 uv, float seed, vec3 N, out float rough) {
    vec3 base, alt;
    if (faction == 0) {               // EAST: olive drab with rust bloom
        base = vec3(0.150, 0.165, 0.095);
        alt  = vec3(0.255, 0.115, 0.060);
    } else {                          // WEST: slate grey, lighter underside
        base = vec3(0.120, 0.130, 0.145);
        alt  = vec3(0.185, 0.195, 0.205);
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

// Main entry: returns true when the fragment must be DISCARDED.
bool dp_material(int mat, vec3 P, vec3 N, vec2 uv, float seed, float p0, float p1, float time,
                 inout vec3 albedo, inout vec3 emis, inout float rough, inout float thin, inout float wet) {
    if (mat == 40 || mat == 41) {
        // ----------------------------------------------------- painted hull (east / west)
        int faction = mat - 40;
        int variant = int(p1 + 0.5);
        if (variant == 1) {                 // glazing: cockpit greenhouse, bomber nose, intakes
            albedo = vec3(0.030, 0.038, 0.055);
            float frame = step(0.92, fract(uv.x / 0.55)) + step(0.92, fract(uv.y / 0.45));
            albedo = mix(albedo, vec3(0.11, 0.11, 0.10), clamp(frame, 0.0, 1.0));
            rough = 0.12; wet = 0.6;
            // faint instrument glow seen from outside
            emis = vec3(0.35, 0.22, 0.10) * 0.15 * hash11(seed * 3.1);
        } else if (variant == 2) {          // dark metal: struts, antennas, spinners, dish
            albedo = vec3(0.045, 0.045, 0.05); rough = 0.5;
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
        emis = c * fl * p1 * 1.4;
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
// <<< end [B]

// >>> PASTE [C] : branch inside main(), e.g. right before `o_albedo = vec4(albedo, rough);`
// else if ((mat >= 40 && mat <= 49) || mat == 61) {
//     if (dp_material(mat, v_pos, N, v_uv, seed, v_p0, v_p1, u_time, albedo, emis, rough, thin, wet)) discard;
// }
// <<< end [C]
