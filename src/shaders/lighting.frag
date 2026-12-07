#version 430
// Deferred lighting: fire point lights with facade contrast + rim, the 8.6 s blast flash,
// window glints, drone spotlights, sky ambient, procedural sky dome lit from below by the
// fires, wet-surface specular, planar water reflections stretched into vertical streaks.
in vec2 v_uv;
layout(location=0) out vec4 o_color;   // HDR radiance (rgb), a = linear depth

uniform sampler2D t_albedo;
uniform sampler2D t_normal;
uniform sampler2D t_emis;
uniform sampler2D t_misc;
uniform sampler2D t_reflect;     // reflection pass (HDR), may be unused
uniform int   u_hasReflect;
uniform mat4  u_invVP;
uniform mat4  u_reflVP;
uniform vec3  u_cam;
uniform vec3  u_fwd;
uniform float u_time;
uniform float u_far;
uniform int   u_nLights;
uniform vec4  u_lightPos[192];   // xyz, radius
uniform vec4  u_lightCol[192];   // rgb * intensity, w = kind (0 fire, 1 blue strobe, 2 blast flash, 3 white)
uniform int   u_nSpots;
uniform vec4  u_spotPos[4];      // xyz, range
uniform vec4  u_spotDir[4];      // xyz, cos(half angle)
uniform vec4  u_spotCol[4];
uniform vec3  u_skyZenith;
uniform vec3  u_skyHorizon;
uniform float u_ambient;         // global ambient multiplier (value study uses more)
uniform float u_flash;           // 0..1 atmospheric flash
// weather layer [WS0] (src/weather/sky.py::sky_uniforms)
uniform float u_sky_flash;      // 0..1 lightning: cold brightening of the cloud underside (Lightning.sky_flash(t))
uniform float u_cloud_drift;    // 0..1 = t / 15: the deck detail layer drifts one tile period per loop
// horizon layer [HS0] (src/horizon/detonations.py::Horizon.uniforms)
uniform vec4 u_nuke_flash;        // xy unit azimuth (world xy, camera -> detonation), z strength 0..1, w warmth 0..1 (white -> orange)
uniform int  u_nNukeGlow;         // <= 3 old detonations: persistent faint glow domes on the horizon
uniform vec4 u_nuke_glow[3];      // xy unit azimuth, z strength, w lobe exponent (azimuthal tightness)
uniform mat4  u_VP;              // view-projection (SSAO sample re-projection)
uniform float u_ssao;            // SSAO strength 0..1 (0 disables the taps)

const float DECK_Z = 620.0;      // altitude of the low cloud / smoke deck the fires light from below
const vec3  LUMW   = vec3(0.2126, 0.7152, 0.0722);
// aerial perspective: the far city desaturates and sinks towards a cold grey-violet, exponentially with
// distance beyond AP_START; the tower (~1 km) keeps most of its colour, the 3-9 km skyline loses it
const float AP_START = 600.0, AP_SCALE = 3200.0;
const vec3  AP_COL   = vec3(0.0095, 0.0090, 0.0160);

float hash21(vec2 p){ vec3 p3 = fract(vec3(p.xyx)*0.1031); p3 += dot(p3,p3.yzx+33.33); return fract((p3.x+p3.y)*p3.z); }
float vnoise(vec2 p){ vec2 i=floor(p), f=fract(p); f=f*f*(3.0-2.0*f);
    return mix(mix(hash21(i),hash21(i+vec2(1,0)),f.x), mix(hash21(i+vec2(0,1)),hash21(i+vec2(1,1)),f.x), f.y); }
float fbm(vec2 p){ float a=0.5, s=0.0; for(int i=0;i<5;i++){ s+=a*vnoise(p); p=p*2.02+vec2(3.1,1.7); a*=0.5;} return s; }

// ================================================================== weather layer: sky ([WS1], src/weather/shader_snippets.glsl)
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

// ================================================================== horizon layer: sky ([HS1], src/horizon/shader_snippets.glsl)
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

vec3 worldPos(vec2 uv, float depth01){
    vec4 c = vec4(uv*2.0-1.0, depth01*2.0-1.0, 1.0);
    vec4 w = u_invVP * c; return w.xyz / w.w;
}

// the opening flash is a distant, cool detonation under the deck; the 8.6 s blast is ours and warm
vec3 flashTint(){ return u_time > 8.0 ? vec3(0.75, 0.42, 0.20) : vec3(0.35, 0.38, 0.50); }
// the blast's light is carried by its own kind-2 point light; the generic atmospheric flash is cut down
float flashAmt(){ return u_time > 8.0 ? u_flash*0.06 : u_flash; }

// light arriving at a world point from the big fires and the blast (used for the cloud deck)
vec3 fireLightAt(vec3 P, float minRadius){
    vec3 acc = vec3(0.0);
    for (int i=0;i<u_nLights;i++){
        float r = u_lightPos[i].w;
        int kind = int(u_lightCol[i].w + 0.5);
        if (r < minRadius && kind != 2) continue;
        vec3 L = u_lightPos[i].xyz - P;
        float d2 = dot(L, L);
        acc += u_lightCol[i].rgb * (r*r / (d2 + r*r)) * (kind == 2 ? 1.5 : 1.0);
    }
    return acc;
}

vec3 skyColor(vec3 dir){
    float el = clamp(dir.z, -0.05, 1.0);
    float t = pow(1.0 - clamp(el, 0.0, 1.0), 3.0);
    vec3 col = mix(u_skyZenith, u_skyHorizon, t);
    // low overcast deck lit from below: domain-warped fbm in projected plane coords
    vec2 p = dir.xy / max(dir.z + 0.08, 0.02);
    vec2 q = p*0.9 + vec2(u_time*0.004, 0.0);
    float w1 = fbm(q*0.6 + 3.1);
    float cl = fbm(q*1.1 + vec2(w1*1.6, -w1*0.9) + u_time*0.003);
    float deck = smoothstep(0.38, 0.72, cl);
    float horizonGlow = exp(-max(dir.z,0.0)*6.0);
    // where does this ray meet the deck? the fires below light that underside (warm, position-aware)
    vec3 fire = vec3(0.0);
    if (dir.z > 0.01) {
        vec3 Pd = u_cam + dir * ((DECK_Z - u_cam.z) / dir.z);
        fire = fireLightAt(Pd, 60.0) * 0.0056;      // -20 %: the deck underside stays a dim ember glow
    }
    vec3 under = mix(vec3(0.018,0.0105,0.008), vec3(0.044,0.0225,0.0135), w1) * (0.35 + 0.65*horizonGlow) + fire * (0.6 + 0.4*w1);
    vec3 dark  = u_skyZenith*0.8;
    col = mix(col, mix(dark, under, 0.55 + 0.45*horizonGlow), deck*0.9);
    col += vec3(0.018,0.010,0.0065)*horizonGlow*(1.0-deck);
    col += flashTint()*flashAmt()*0.5*(0.4+0.6*deck);
    col = weather_sky(col, dir, deck, fire * (0.6 + 0.4*w1), u_time);   // [WS2] deck detail, horizon glow, lightning sheet
    col = horizon_sky(col, dir, deck);                                   // [HS2] old detonation glow domes, the fresh flash
    return col;
}

// Screen-space ambient occlusion from the depth / normal G-buffer: 12 hemisphere taps in a 3 m radius,
// re-projected with u_VP and compared against the stored view depth. This is what grounds the crowds,
// vehicles and building bases (contact darkening) the way pre-rendered backgrounds are grounded. The
// per-pixel rotation is static in screen space (stable over time); the 2x2 compositor average smooths it.
// The depth buffer is fp16, so the bias grows with distance and the effect fades out beyond ~2 km,
// where aerial perspective takes over.
float ssao(vec3 P, vec3 N, float depth){
    if (u_ssao <= 0.0) return 1.0;
    const int NS = 12;
    const float R = 3.0;
    float ang = hash21(gl_FragCoord.xy) * 6.2831853;
    vec3 rnd = vec3(cos(ang), sin(ang), 0.37);
    vec3 T = normalize(rnd - N * dot(rnd, N) + vec3(1e-4, 0.0, 1e-4));
    vec3 B = cross(N, T);
    float bias = 0.10 + 0.0012 * depth;
    float occ = 0.0;
    for (int i = 0; i < NS; i++){
        float fi = (float(i) + 0.5) / float(NS);
        float a = fi * 12.566 + ang;                       // two turns of a spiral
        float rr = sqrt(fi) * 0.92;                        // disc radius -> hemisphere direction
        vec3 d = T * (cos(a) * rr) + B * (sin(a) * rr) + N * sqrt(max(1.0 - rr * rr, 0.0));
        float sc = mix(0.18, 1.0, fi * fi);                // more taps close to the surface
        vec3 S = P + d * (R * sc) + N * (R * 0.04);
        vec4 c = u_VP * vec4(S, 1.0);
        vec2 uv = c.xy / c.w * 0.5 + 0.5;
        if (uv.x <= 0.0 || uv.x >= 1.0 || uv.y <= 0.0 || uv.y >= 1.0) continue;
        float sd = texture(t_emis, uv).a;                  // scene view depth at the tap
        if (sd <= 0.0) continue;                           // sky: open
        float sz = dot(S - u_cam, u_fwd);                  // the tap's own view depth
        float dz = sz - sd;                                // > 0: the tap is behind a surface
        float rc = smoothstep(0.0, 1.0, R * 1.5 / max(abs(dz), 1e-3));
        occ += (dz > bias ? 1.0 : 0.0) * rc;
    }
    float ao = clamp(1.0 - occ / float(NS), 0.0, 1.0);
    return mix(1.0, pow(ao, 1.6), u_ssao);
}

void main(){
    vec4 alb = texture(t_albedo, v_uv);
    vec4 nrm = texture(t_normal, v_uv);
    vec4 emi = texture(t_emis, v_uv);
    vec4 msc = texture(t_misc, v_uv);
    float depth = emi.a;
    int mat = int(nrm.a + 0.5);

    // ray direction through this pixel
    vec3 pFar = worldPos(v_uv, 1.0);
    vec3 V = normalize(pFar - u_cam);

    if (mat == 0 || depth <= 0.0) {
        o_color = vec4(skyColor(V), u_far);
        return;
    }
    // depth is view-space z (distance along the camera forward axis)
    vec3 P = u_cam + V * (depth / max(dot(V, u_fwd), 1e-4));
    vec3 N = normalize(nrm.xyz);
    vec3 albedo = alb.rgb;
    float rough = alb.a;
    float wet = msc.x;
    float thin = msc.y;
    float ao = msc.w;
    bool glass = rough < 0.3 && (mat == 5 || mat == 16 || mat == 18);
    bool water = (mat == 3);
    // desolation: the architecture masses lose a little chroma (weathered, ash-dusted); thin materials
    // (figures, vest, flags, aircraft, lasers) and the water keep theirs, the fires are emissive anyway
    if (!water && thin < 0.5) albedo = mix(vec3(dot(albedo, LUMW)), albedo, 0.86);

    vec3 Vv = normalize(u_cam - P);
    float ndv = max(dot(N, Vv), 0.0);
    float fres = pow(1.0 - ndv, 3.0);
    float horiz = clamp(N.z, 0.0, 1.0);            // 1 on ground / roofs, 0 on facades
    float sao = water ? 1.0 : ssao(P, N, depth);   // screen-space contact occlusion
    float saoDirect = mix(1.0, sao, 0.70);         // most of it also darkens the direct fire light
    // tangent frame for the anisotropic window glints (vertical streak on the pane)
    vec3 T = normalize(cross(vec3(0.0, 0.0, 1.0), N) + vec3(1e-4, 0.0, 0.0));
    vec3 B = cross(N, T);
    float paneHash = 0.0;
    if (glass) {
        // one hash per pane (floor height 3.25 m, bay pitch ~2.7 m): only some panes catch the fire
        vec2 cell = vec2(floor(dot(P.xy, T.xy) / 2.7), floor(P.z / 3.25));
        paneHash = hash21(cell + float(mat) * 17.0);
    }

    vec3 col = vec3(0.0);
    // ---- ambient: cold sky from above, colder and darker in the canyons
    float sky = 0.55 + 0.45*N.z;
    vec3 amb = mix(vec3(0.022,0.028,0.046), vec3(0.040,0.047,0.070), sky) * u_ambient;
    col += albedo * amb * ao * sao;
    // atmospheric flash (cool, lightning-like from above for the opening one; warm for the blast)
    col += albedo * flashAmt() * flashTint() * max(dot(N, normalize(vec3(0.4,0.3,0.85))), 0.0) * saoDirect;

    vec3 spec = vec3(0.0);
    vec3 rimAcc = vec3(0.0);
    vec3 bounce = vec3(0.0);
    for (int i=0;i<u_nLights;i++){
        vec3 L = u_lightPos[i].xyz - P;
        float d2 = dot(L,L);
        float r = u_lightPos[i].w;
        int kind = int(u_lightCol[i].w + 0.5);
        if (kind != 2 && d2 > r*r*196.0) continue;
        float d = sqrt(d2);
        L /= d;
        // inverse square, normalised to the fire radius (the flame body is the emitter)
        float att = r*r / (d2 + 0.35*r*r);
        if (kind != 2) att *= 1.0 - smoothstep(r*10.0, r*14.0, d);
        else           att = min(att, 0.30);              // the blast: no range cut-off, soft-clamped up close
        // [HL1] horizon detonation (kind 2, radius > 5 km): only the FAR city gleams; the tower, crowd, quays
        // (< 1.5 km) are left to the fires -> hierarchy
        if (kind == 2 && r > 5000.0) att *= smoothstep(1500.0, 4000.0, depth);
        vec3 lc = u_lightCol[i].rgb;
        float ndl_raw = dot(N, L);
        float ndl = max(ndl_raw, 0.0);
        // facade contrast: vertical faces fall off hard with angle (lit side amber, away side black);
        // ground and roofs keep a wrapped term so streets and quays glow under the fires
        float facade = pow(ndl, 1.7);
        float wrap = max((ndl_raw + 0.30) / 1.30, 0.0);
        wrap *= wrap;
        float diff = mix(facade, wrap, 0.12 + 0.42*horiz);   // less wrap on the ground: its relief shows
        // thin members (lattice, masts, figures) let most of the light past: they stay silhouettes
        col += albedo * lc * att * diff * (0.55 + 0.45*ao) * mix(1.0, 0.16, thin) * saoDirect;
        // ground bounce: the pavement / lawn round a fire picks up a broad warm gradient from the flames
        // and the lit surroundings, independent of the exact incidence (fires only, not strobes / blast)
        if (kind == 0 && r >= 8.0)
            bounce += lc * (r*r / (d2 + 6.0*r*r)) * (1.0 - smoothstep(r*2.5, r*5.0, d)) * horiz * 0.07;   // a pool round the fire, not a wash
        // rim: light grazing the edge of a surface seen against the fire (backlit cornices, lattice)
        float back = clamp(dot(L, -Vv)*0.5 + 0.5, 0.0, 1.0);
        float rim = fres * back * clamp(ndl_raw + 0.55, 0.0, 1.0);
        // the rim belongs to cornices, masts and figures seen against the fire; on the ground (seen at a
        // grazing angle, fres ~0.3-0.5) it was a flat wash 3-4x the diffuse term and hid every bit of relief
        rim *= mix(1.0, 0.10, horiz);
        rimAcc += lc * att * (rim * (0.30 + 0.35*wet) + thin * 0.05 * back * back);   // faint fire-side rim; aircraft stay silhouettes
        // wet specular (Blinn-Phong), wide for rough, tight for wet asphalt / zinc; a little less sparkle
        // at the finer art resolution (single bright pixels used to read as texture, now as noise)
        vec3 H = normalize(L + Vv);
        float nh = max(dot(N,H), 0.0);
        float shin = mix(6.0, 120.0, (1.0-rough));
        float s = pow(nh, shin) * (shin+2.0)/16.0;
        spec += lc * att * s * (0.04 + 0.9*wet) * 0.7;
        if (glass) {
            // anisotropic pane glint: tight across the pane, streaked along the vertical;
            // sparse (per-pane hash) so facades facing the fire sparkle rather than glow
            float ex = dot(H, T) / 0.045, ey = dot(H, B) / 0.16;
            float g = exp(-(ex*ex + ey*ey) / max(nh*nh, 1e-3)) * nh;
            float on = smoothstep(0.55, 0.95, paneHash) * (0.4 + 0.6*paneHash);
            float blast = (kind == 2) ? 1.6 : 1.0;
            spec += lc * att * g * on * 1.6 * blast * (0.5 + 0.5*ndl);
        }
    }
    col += albedo * bounce * sao;
    col += rimAcc * mix(albedo * 2.5, vec3(1.0), 0.35);
    for (int i=0;i<u_nSpots;i++){
        vec3 L = u_spotPos[i].xyz - P;
        float d = length(L); L/=d;
        float cosang = dot(-L, normalize(u_spotDir[i].xyz));
        float cone = smoothstep(u_spotDir[i].w, mix(u_spotDir[i].w, 1.0, 0.45), cosang);
        float att = cone / (1.0 + d*d/(u_spotPos[i].w*u_spotPos[i].w*0.25));
        col += albedo * u_spotCol[i].rgb * att * max(dot(N,L),0.0) * mix(1.0, sao, 0.4);
    }
    col += spec;
    col += emi.rgb;

    // ---- puddles on the detailed ground (o_misc.z from gbuffer.frag): planar reflection mirrored about the
    // puddle's own plane (parallel-ray approximation of the z = 0 reflection pass) + short fire streaks
    float puddle = (mat == 1 || mat == 2) ? msc.z : 0.0;
    if (puddle > 0.01) {
        vec3 pcol = vec3(0.004, 0.006, 0.012);
        if (u_hasReflect == 1) {
            vec4 c = u_reflVP * vec4(P - vec3(0.0, 0.0, 2.0 * P.z), 1.0);
            if (c.w > 0.0) {
                vec2 ruv = c.xy / c.w * 0.5 + 0.5;
                if (ruv.x > 0.0 && ruv.x < 1.0 && ruv.y > 0.0 && ruv.y < 1.0) {
                    float fr = pow(1.0 - ndv, 2.0);
                    pcol += texture(t_reflect, ruv).rgb * (0.22 + 0.70 * fr);
                }
            }
        }
        vec2 toCamXY = normalize(u_cam.xy - P.xy);
        for (int i=0;i<u_nLights;i++){
            float r = u_lightPos[i].w;
            if (r < 8.0) continue;
            int kind = int(u_lightCol[i].w + 0.5);
            vec2 d = P.xy - u_lightPos[i].xyz.xy;
            vec2 toCam = normalize(u_cam.xy - u_lightPos[i].xyz.xy);
            float al = dot(d, toCam);
            float ac = abs(dot(d, vec2(-toCam.y, toCam.x)));
            float streak = exp(-ac*ac/(r*r*0.06)) * smoothstep(-r*0.3, r*0.2, al) * exp(-max(al,0.0)/(r*2.0));
            pcol += u_lightCol[i].rgb * streak * ((kind == 2) ? 0.008 : 0.030);
        }
        col = mix(col, pcol + spec * 1.5, puddle);
    }

    // ---- water: planar reflection stretched into broken vertical streaks + direct fire streaks
    if (water) {
        vec3 wcol = vec3(0.006, 0.009, 0.018);                       // deep blue-black between the streaks
        vec2 toCamXY = normalize(u_cam.xy - P.xy);
        vec2 perpXY = vec2(-toCamXY.y, toCamXY.x);
        float along = dot(P.xy, toCamXY), across = dot(P.xy, perpXY);
        // streak mask: long along the view, narrow across; drifts slowly
        float lane = fbm(vec2(across*0.22 + u_time*0.05, along*0.018 - u_time*0.12));
        float lane2 = fbm(vec2(across*0.9 - u_time*0.08, along*0.05 + u_time*0.2) + 7.3);
        float streakMask = smoothstep(0.30, 0.62, lane) * (0.45 + 0.55*smoothstep(0.35, 0.7, lane2));
        float ripple = fbm(P.xy*0.08 + vec2(u_time*0.15, u_time*0.05));
        if (u_hasReflect == 1) {
            // reflected sample position, perturbed by the waves (small across, longer along the view)
            vec4 c = u_reflVP * vec4(P + vec3(perpXY*(ripple-0.5)*2.5 + toCamXY*(lane-0.5)*6.0, 0.0), 1.0);
            vec2 ruv = c.xy / c.w * 0.5 + 0.5;
            if (ruv.x > 0.0 && ruv.x < 1.0 && ruv.y > 0.0 && ruv.y < 1.0) {
                // vertical stretch: integrate the reflection along screen-y over a lane-dependent length
                float len = (0.012 + 0.075*lane) * (0.6 + 0.8*streakMask);
                vec3 refl = vec3(0.0); float wsum = 0.0;
                for (int k=0;k<7;k++){
                    float f = (float(k) - 3.0) / 3.0;                     // -1..1
                    float w = 1.0 - 0.75*abs(f);
                    vec2 uv2 = clamp(ruv + vec2(0.0, f*len), vec2(0.0), vec2(1.0));
                    refl += texture(t_reflect, uv2).rgb * w; wsum += w;
                }
                refl /= wsum;
                float fr = pow(1.0 - ndv, 2.5);
                wcol += refl * (0.16 + 0.60*fr) * (0.08 + 1.45*streakMask);
            }
        }
        // elongated fire streaks from the strongest lights (and the blast)
        for (int i=0;i<u_nLights;i++){
            int kind = int(u_lightCol[i].w + 0.5);
            if (kind == 1 || kind == 3) continue;
            vec3 lp = u_lightPos[i].xyz;
            float r = u_lightPos[i].w;
            if (r < 30.0) continue;
            vec2 d = P.xy - lp.xy;
            vec2 toCam = normalize(u_cam.xy - lp.xy);
            float al = dot(d, toCam);
            float ac = abs(dot(d, vec2(-toCam.y, toCam.x)));
            float streak = exp(-ac*ac/(r*r*0.10)) * smoothstep(-r*0.5, r*0.2, al) * exp(-max(al,0.0)/(r*3.5));
            streak *= 0.25 + 0.75*streakMask;
            wcol += u_lightCol[i].rgb * streak * ((kind == 2) ? 0.012 : 0.040);
        }
        col = wcol + spec*0.5;
    }
    // ---- aerial perspective (surfaces only; the sky returned above, the volumetric haze adds on top)
    float ap = 1.0 - exp(-max(depth - AP_START, 0.0) / AP_SCALE);
    col = mix(col, vec3(dot(col, LUMW)), ap * 0.55);
    col = mix(col, AP_COL, ap * 0.45);
    o_color = vec4(col, depth);
}
