// ============================================================================
//  PRESS LAYER — GLSL snippets (materials 50..60 for gbuffer.frag, FX kinds 37..39
//  for billboard.frag).  #version 430.  Nothing here is included automatically:
//  see INTEGRATION.md for the exact paste points.  The file is split in two parts
//  by the markers below; src/press/preview.py compiles both parts to check them.
//
//  NOTE on ids: the task sheet asked for FX kinds 34/35/36, but billboard.frag already
//  uses 34 (signal flare) and 35 (flare smoke trail).  The press kinds are 37 gas,
//  38 canister spark, 39 water jet.  Materials 40..47 belong to src/dieselpunk.
//
//  Both parts rely on helpers that already exist in the host shaders:
//      hash21(vec2), vnoise(vec2), fbm(vec2)        (gbuffer.frag and billboard.frag)
// ============================================================================

// ---------------------------------------------------------------- PART 1: gbuffer.frag
// paste ABOVE main(), after the fbm() helper
// >>> PRESS_GBUFFER_BEGIN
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
// <<< PRESS_GBUFFER_END
//
// hook in gbuffer.frag main(), as the LAST `else if` of the material chain (before `o_albedo = ...`):
//
//     else if (mat >= 50 && mat <= 60) {
//         if (!pressMaterial(mat, v_uv, N, v_pos, seed, v_p0, v_p1, u_time, albedo, emis, rough, thin, wet, ao)) discard;
//     }

// ---------------------------------------------------------------- PART 2: billboard.frag
// paste ABOVE main(), after fireRamp()
// >>> PRESS_FX_BEGIN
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
// <<< PRESS_FX_END
//
// hook in billboard.frag main(), right after `int kind = int(v_mat + 0.5);`:
//
//     vec4 pc;
//     if (pressFX(kind, v_uv, v_seed, v_p0, v_p1, u_time, pc)) { if (pc.a < 0.01) discard; o_color = pc; return; }
