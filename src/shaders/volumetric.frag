#version 430
// Volumetric pass: smoke plumes (3D fbm, domain warp, buoyant advection,
// wind shear), volumetric fire at plume bases, analytic height haze with fire
// glow, drone searchlight in-scatter, and the two "profile" silhouettes.
// Output: rgb = in-scattered radiance (premultiplied), a = transmittance.
in vec2 v_uv;
layout(location=0) out vec4 o_vol;

uniform sampler2D t_depth;      // linear depth in .a (from lighting pass output)
uniform sampler3D t_noise;      // r = fbm, g = low-freq noise (tileable)
uniform sampler2D t_profile;    // signed distance of a human profile, facing +x
uniform sampler2D t_blue;       // blue noise for ray jitter
uniform mat4  u_invVP;
uniform vec3  u_cam;
uniform vec3  u_fwd;
uniform float u_time;
uniform vec2  u_res;

// plumes
uniform int   u_nPlumes;
uniform vec4  u_plumePos[6];     // xyz base, w base radius
uniform vec4  u_plumeParam[6];   // x strength, y height scale, z fire intensity, w seed
uniform vec4  u_plumeProfile[6]; // x profile mode (0 none, 1 face +s, -1 face -s), y weight, z width, w height
uniform vec4  u_plumeFire[6];    // x fire radius, y fire height, z flicker, w growth
uniform vec3  u_wind;            // horizontal drift direction*strength (m per m of rise)
uniform float u_density;
// lights for smoke illumination (largest fires)
uniform int   u_nLights;
uniform vec4  u_lightPos[16];
uniform vec4  u_lightCol[16];
uniform int   u_nSpots;
uniform vec4  u_spotPos[4];
uniform vec4  u_spotDir[4];
uniform vec4  u_spotCol[4];
// rave laser beams (src/rave/shader_snippets.glsl [V1])
uniform int  u_nRaveBeams;          // <= 16
uniform vec4 u_raveBeamA[16];       // xyz head, w intensity
uniform vec4 u_raveBeamB[16];       // xyz end,  w length (m)
uniform vec3 u_raveCol;             // (0.10, 1.00, 0.25)
uniform float u_raveScatter;        // strength, 1.0 default (0 disables)
// ground fog (src/core/ground.py raster: b = ground height; t_ground on unit 4)
uniform sampler2D t_ground;
uniform vec4  u_groundRect;         // x0, y0, 1/width, 1/height (m); zw = 0 disables the fog
uniform float u_fogDensity;         // extinction per metre at ground level (0.03 default)
uniform vec2  u_fogWind;            // horizontal drift direction (unit)
// haze
uniform float u_hazeDensity;
uniform float u_hazeFalloff;
uniform vec3  u_hazeColor;
uniform float u_flash;
// weather layer [WS0]
uniform float u_sky_flash;      // 0..1 lightning: cold brightening of the haze (Lightning.sky_flash(t))
uniform float u_cloud_drift;    // 0..1 = t / 15: the rain curtains scroll an integer number of periods per loop
// horizon layer [HS0]
uniform vec4 u_nuke_flash;        // xy unit azimuth (world xy, camera -> detonation), z strength 0..1, w warmth 0..1
uniform int  u_nNukeGlow;         // <= 3 old detonations: persistent faint glow in the far haze
uniform vec4 u_nuke_glow[3];      // xy unit azimuth, z strength, w lobe exponent
// atmosphere stack (src/rendering/atmosphere_stack.py, A13): layers of air by distance from the camera
uniform int  u_nAtm;
uniform vec4 u_atmA[8];           // x kind, y depth from (m), z depth to (m), w extinction (1/m)
uniform vec4 u_atmC[8];           // rgb scattered colour, w height_m (low_fog)
uniform vec4 u_atmD[8];           // x -, y vertical speed (m/s, + up), z horizontal drift (m/s), w density 0..1
uniform vec4 u_atmS[8];           // xyz sun direction (shafts)

const float PI = 3.14159265;

vec3 worldDir(vec2 uv){
    vec4 c = vec4(uv*2.0-1.0, 1.0, 1.0);
    vec4 w = u_invVP * c; return normalize(w.xyz / w.w - u_cam);
}

float noise3(vec3 p){ return texture(t_noise, p).r; }
float noise3b(vec3 p){ return texture(t_noise, p).g; }

// fbm from the precomputed texture at two scales for extra octaves
float smokeNoise(vec3 p, float t, float seed){
    vec3 rise = vec3(0.0, 0.0, -t*0.012);
    vec3 q = p*0.0018 + rise + seed;
    float w = noise3b(q*0.7 + t*0.002) - 0.5;
    vec3 warp = vec3(w, noise3b(q.zxy*0.8 + 1.7) - 0.5, noise3b(q.yzx*0.9 + 4.1) - 0.5);
    float n = noise3(q + warp*0.55);
    n = 0.72*n + 0.28*noise3(q*3.1 + warp*0.8 + rise*2.0);
    return n;
}

vec3 fireRamp(float T){
    // blackbody-like ramp: oxblood -> vermilion -> amber -> pale yellow -> near-white core
    vec3 c = mix(vec3(0.22,0.012,0.004), vec3(0.85,0.14,0.02), smoothstep(0.0,0.30,T));
    c = mix(c, vec3(1.0,0.42,0.06), smoothstep(0.30,0.62,T));
    c = mix(c, vec3(1.0,0.72,0.26), smoothstep(0.62,0.88,T));
    c = mix(c, vec3(1.0,0.90,0.62), smoothstep(0.88,1.0,T));
    return c;
}

// the opening flash is a distant, cool detonation; the 8.6 s blast is ours and warm
vec3 flashTint(){ return u_time > 8.0 ? vec3(0.75, 0.42, 0.20) : vec3(0.35, 0.38, 0.50); }
// the blast's light is carried by its own kind-2 point light; the generic atmospheric flash is cut down
float flashAmt(){ return u_time > 8.0 ? u_flash*0.06 : u_flash; }

// density of plume i at world point p ; returns (smoke density, fire temperature)
vec2 plumeSample(int i, vec3 p, vec3 right, out float heightFrac){
    vec3 base = u_plumePos[i].xyz;
    float r0 = u_plumePos[i].w;
    float strength = u_plumeParam[i].x;
    float H = u_plumeParam[i].y;
    float seed = u_plumeParam[i].w;
    float h = p.z - base.z;
    heightFrac = h / H;
    if (h < -5.0 || h > H*1.15) return vec2(0.0);
    // centreline drifts with wind, with slow meander
    float hn = max(h, 0.0);
    vec3 c = base + vec3(u_wind.xy, 0.0) * (hn*0.45 + hn*hn*0.0010);
    c.xy += vec2(sin(hn*0.013 + seed*9.0 + u_time*0.05), cos(hn*0.011 + seed*4.0 - u_time*0.04)) * (8.0 + 0.09*hn);
    // radius grows with height; plume caps and spreads near the top (anvil)
    float rr = r0 * (1.0 + hn/ (0.55*H) + 2.2*smoothstep(0.75,1.0,hn/H));
    vec2 d2 = p.xy - c.xy;
    float rad = length(d2) / rr;
    if (rad > 1.35) return vec2(0.0);
    float shape = smoothstep(1.3, 0.35, rad);
    shape *= smoothstep(-5.0, 20.0, h) * (1.0 - smoothstep(0.85, 1.15, hn/H));
    // billow scale grows with the local column width; large lobes along the column
    float fscale = 95.0 / (rr*0.9 + 40.0);
    float n = smokeNoise(p * fscale, u_time * (1.0 + 0.3*seed) * fscale * 1.5, seed*7.0);
    float lobes = noise3b(vec3(d2*0.0025, hn*0.0030 - u_time*0.010) + seed*2.0);
    n = n*0.8 + lobes*0.25;
    float thr = 0.34 + 0.30*rad + 0.12*(hn/H)*(hn/H);
    float dens = shape * clamp((n - thr) * 4.0, 0.0, 1.0) * strength;
    dens *= 0.55 + 0.45*smoothstep(1.0, 0.25, rad);
    // ---- profile silhouette (the two opposing faces)
    float mode = u_plumeProfile[i].x;
    float wgt = u_plumeProfile[i].y;
    float pf = 0.0;
    if (mode != 0.0 && wgt > 0.001) {
        float pw = u_plumeProfile[i].z, ph = u_plumeProfile[i].w;
        // lateral coordinate in the camera-facing plane; the head is centred on the column axis
        float s = dot(d2, right.xy) * mode + 0.11*pw;
        float hh = (h - 0.22*H) / ph;                   // profile occupies the middle/upper part
        vec2 puv = vec2(s / pw * 0.5 + 0.5, hh);
        if (puv.x > 0.0 && puv.x < 1.0 && puv.y > 0.0 && puv.y < 1.0) {
            float sd = texture(t_profile, puv).r;       // <0 inside, normalised units (~profile widths)
            float inside = 1.0 - smoothstep(-0.02, 0.03, sd + 0.02*(n-0.5));
            float boxfade = smoothstep(0.0, 0.08, puv.y) * (1.0 - smoothstep(0.90, 1.0, puv.y));
            // the head is solid smoke, the air in front of the face is cleared
            float boost = inside * boxfade;
            float erode = smoothstep(0.0, 0.05, sd) * boxfade;
            float core = smoothstep(1.5, 1.0, rad) * smoothstep(-5.0, 20.0, h) * (1.0 - smoothstep(0.85, 1.15, hn/H));
            dens = dens * (1.0 + wgt*(1.3*boost - 0.95*erode)) + wgt * boost * strength * 0.45 * core * (0.6 + 0.4*n);
            pf = wgt * (inside - 0.8*erode);
        }
    }
    return vec2(dens, pf);
}

float fireSample(int i, vec3 p){
    vec3 base = u_plumePos[i].xyz;
    float seed = u_plumeParam[i].w;
    float h = p.z - base.z;
    float fr = u_plumeFire[i].x, fh = u_plumeFire[i].y, grow = u_plumeFire[i].w;
    if (h < -3.0 || h > fh*1.7) return 0.0;
    float hn = max(h, 0.0);
    vec2 fd = p.xy - base.xy;
    // flames lean with the wind as they rise
    fd -= u_wind.xy * hn * 0.35;
    float fr2 = fr * (1.0 - 0.35*smoothstep(0.3*fh, 1.6*fh, hn));
    float frad = length(fd)/fr2;
    if (frad > 1.4) return 0.0;
    float fl = u_plumeFire[i].z;
    float sc = clamp(0.045 * (60.0/fr), 0.03, 0.2);         // feature size relative to fire size
    vec3 q = p*sc + vec3(0,0,-u_time*0.16*(0.6+0.4*fl)) + seed*3.0;
    float w = noise3b(q*0.6 + u_time*0.02) - 0.5;
    float fn = noise3(q + w*0.5) * 0.62 + noise3(q*2.3 + vec3(0,0,-u_time*0.25) + w) * 0.38;
    // tongues: ridge the noise so flames become filaments rather than blobs
    fn = 1.0 - abs(fn*2.0 - 1.0)*0.8;
    float env = smoothstep(1.4, 0.15, frad) * (1.0 - smoothstep(0.25*fh, 1.6*fh, hn)) * smoothstep(-3.0, 3.0, h);
    float T = clamp((fn - 0.62 + 0.42*env) * 3.0, 0.0, 1.0) * env * grow;
    // hotter core near the base centre
    T *= 0.6 + 0.4*smoothstep(1.0, 0.0, frad) * (1.0 - smoothstep(0.0, fh, hn));
    return T * (0.85 + 0.15*fl);
}

vec3 smokeLight(vec3 p, float dens, float hfrac, int plume, vec3 V){
    // ambient sky from above, darker inside the thick parts
    // colder and bluer towards the top of the column, warm umber where the fire reaches it
    vec3 amb = mix(vec3(0.014,0.016,0.026), vec3(0.030,0.037,0.064), hfrac) * (0.3 + 0.7*hfrac) * (1.0 - 0.6*dens);
    amb += flashTint()*flashAmt()*0.6;
    vec3 col = amb;
    for (int j=0;j<u_nLights;j++){
        vec3 L = u_lightPos[j].xyz - p;
        float d = length(L);
        float r = u_lightPos[j].w;
        int kind = int(u_lightCol[j].w + 0.5);
        float att = 1.0 / (1.0 + (d*d)/(r*r*2.5));
        // self-shadow: light climbing through its own column is absorbed
        float up = max(L.z < 0.0 ? -L.z : 0.0, 0.0);
        if (kind == 2) {
            // the blast: lights the underside of every column from below, barely absorbed
            att = min(att, 0.35) * exp(-up * 0.0025 * (0.5 + dens));
            float below = clamp(-L.z / max(d, 1.0) * 0.5 + 0.5, 0.0, 1.0);    // 1 when the blast is under us
            col += u_lightCol[j].rgb * att * 0.28 * (0.45 + 0.55*below);
        } else {
            att *= exp(-up * 0.013 * (0.5 + dens));
            col += u_lightCol[j].rgb * att * 0.22;
        }
    }
    for (int j=0;j<u_nSpots;j++){
        vec3 L = u_spotPos[j].xyz - p;
        float d = length(L); L/=d;
        float cosang = dot(-L, normalize(u_spotDir[j].xyz));
        float cone = smoothstep(u_spotDir[j].w, mix(u_spotDir[j].w, 1.0, 0.45), cosang);
        float att = cone / (1.0 + d*d/(u_spotPos[j].w*u_spotPos[j].w*0.3));
        // forward scattering phase (Henyey-Greenstein-ish) towards the viewer
        float g = 0.45; float ct = dot(-V, -L);
        float ph = (1.0-g*g)/(4.0*PI*pow(1.0+g*g-2.0*g*ct,1.5));
        col += u_spotCol[j].rgb * att * ph * 6.0;
    }
    return col;
}

// analytic optical depth of exponential height haze along segment
float hazeTau(vec3 o, vec3 d, float L){
    float k = u_hazeFalloff;
    float z0 = max(o.z, 0.0);
    float dz = d.z;
    if (abs(dz) < 1e-4) return u_hazeDensity * exp(-k*z0) * L;
    float a = exp(-k*z0), b = exp(-k*(z0+dz*L));
    return u_hazeDensity * (a - b) / (k*dz);
}

// weather layer [WV1]: rain curtains in the far haze (src/weather/shader_snippets.glsl)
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

// rave laser in-scatter (src/rave/shader_snippets.glsl [V2])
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

// Per-step form (the brief's `k * exp(-d^2 / w^2)`): in-scattered radiance per metre at point p,
// to be multiplied by the local haze density and the step length inside the haze march.
vec3 rave_laser_scatter_step(vec3 p) {
    vec3 acc = vec3(0.0);
    for (int i = 0; i < u_nRaveBeams; i++) {
        vec3 a = u_raveBeamA[i].xyz, ab = u_raveBeamB[i].xyz - a;
        float h = clamp(dot(p - a, ab) / max(dot(ab, ab), 1e-6), 0.0, 1.0);
        vec3 q = a + ab * h;
        float d2 = dot(p - q, p - q);
        float w = 1.8;                                            // glow radius (m)
        float fall = exp(-2.2 * h) * 0.85 + 0.15;
        acc += u_raveCol * u_raveBeamA[i].w * fall * exp(-d2 / (w * w)) * 14.0;
    }
    return acc * u_raveScatter;
}

// Extra scatter where the beam actually crosses smoke. Cheap envelopes (no fbm): the shaft stays
// local, and only the metres inside a plume, the cloud deck, or the ground mist get brighter.
float rave_beam_media(vec3 p) {
    float pd = 0.0;
    for (int j = 0; j < u_nPlumes; j++) {
        float H = max(u_plumeParam[j].y, 1.0);
        float h = p.z - u_plumePos[j].z;
        if (h < -2.0 || h > H * 1.05) continue;
        float hn = max(h, 0.0);
        float rr = u_plumePos[j].w * (1.0 + hn / (0.55 * H) + 2.2 * smoothstep(0.75, 1.0, hn / H));
        vec2 c = u_plumePos[j].xy + u_wind.xy * (hn * 0.45 + hn * hn * 0.0010);
        float rad = length(p.xy - c) / max(rr, 1.0);
        if (rad > 1.3) continue;
        float shape = smoothstep(1.3, 0.30, rad);
        shape *= smoothstep(-2.0, 18.0, h) * (1.0 - smoothstep(0.88, 1.08, hn / H));
        pd += shape * u_plumeParam[j].x;
    }
    // same deck altitude as lighting.frag DECK_Z; zero unless the beam itself crosses it
    float deck = exp(-pow((p.z - 620.0) / 48.0, 2.0));
    float fog = 0.0;
    if (u_groundRect.z > 0.0) {
        vec2 guv = (p.xy - u_groundRect.xy) * u_groundRect.zw;
        if (guv.x >= 0.0 && guv.x <= 1.0 && guv.y >= 0.0 && guv.y <= 1.0) {
            float hg = p.z - texture(t_ground, guv).b;
            if (hg < 5.0 && hg > -0.5)
                fog = exp(-max(hg, 0.0) / 1.6) * smoothstep(-0.5, 0.3, hg);
        }
    }
    return 1.0 + 2.2 * pd + 1.6 * deck + 0.8 * fog;
}

// Analytic integral of k * exp(-d_perp^2 / w^2) along the view ray. The haze density alone
// (~1e-4) made this invisible; clear air carries a small k, and rave_beam_media boosts it
// only where the beam punches through smoke. w stays inside 1.5-4 m so the sky does not wash.
vec3 rave_laser_scatter_ray(vec3 o, vec3 V, float tmax, float hazeDensity, float hazeFalloff) {
    vec3 acc = vec3(0.0);
    const float w = 3.0;
    for (int i = 0; i < u_nRaveBeams; i++) {
        float inten = u_raveBeamA[i].w;
        if (inten < 1e-4) continue;
        vec3 a = u_raveBeamA[i].xyz, b = u_raveBeamB[i].xyz;
        vec3 ab = b - a;
        float ab2 = dot(ab, ab);
        if (ab2 < 1e-4) continue;
        vec3 cp = rave_rayToSegment(o, V, tmax, a, b);
        float d = cp.z;
        if (d > 3.0 * w) continue;
        vec3 p = o + V * cp.x;
        float g = exp(-d * d / (w * w));
        float fall = exp(-2.2 * cp.y) * 0.85 + 0.15;
        float sinA = sqrt(max(1.0 - pow(dot(V, ab) * inversesqrt(ab2), 2.0), 0.08));
        float path = min(w * 1.77245 / sinA, 10.0);          // a look down the beam stays a shaft
        float hd = hazeDensity * exp(-hazeFalloff * max(p.z, 0.0));
        float k = 0.036 + hd * 18.0;
        acc += u_raveCol * inten * fall * g * path * k * rave_beam_media(p);
    }
    // fans share a head: cap AFTER scatter so the pocket stays green and the core stays under ~0.9 display luma
    acc *= u_raveScatter;
    float peak = max(acc.r, max(acc.g, acc.b));
    if (peak > 0.72) acc *= 0.72 / peak;
    return acc;
}

// Low mist hugging the lawns and allees: a 1-3 m layer whose density falls off with height above the
// ground raster, broken by drifting noise (period 15 s: the 3D noise's third axis is the loop phase, the
// drift is a closed sine), lit by the fires / spots / lasers like the smoke. Marched over the last 70 m of
// the ray only (the layer is thin, so that is where the ray is inside it).
vec3 groundFog(vec3 o, vec3 V, float tmax, inout float T){
    if (u_groundRect.z <= 0.0 || tmax > 2600.0 || V.z > -0.02) return vec3(0.0);
    vec3 hit = o + V * tmax;
    vec2 uv = (hit.xy - u_groundRect.xy) * u_groundRect.zw;
    if (uv.x < 0.0 || uv.x > 1.0 || uv.y < 0.0 || uv.y > 1.0) return vec3(0.0);
    const int FS = 12;
    float span = min(70.0, tmax);
    float dt = span / float(FS);
    float jit = texture(t_blue, gl_FragCoord.xy / 64.0 + 0.37).r;
    float t = tmax - span + dt * jit;
    vec3 acc = vec3(0.0);
    float phase = fract(u_time / 15.0);
    vec2 drift = u_fogWind * 9.0 * sin(6.2831853 * phase);
    float fade = 1.0 - smoothstep(1400.0, 2600.0, tmax);
    for (int s = 0; s < FS; s++){
        vec3 p = o + V * t;
        vec4 g = texture(t_ground, (p.xy - u_groundRect.xy) * u_groundRect.zw);
        float h = p.z - g.b;
        if (h > -0.5 && h < 4.0) {
            float n = noise3b(vec3((p.xy + drift) * 0.011, phase)) * 0.65 + noise3(vec3((p.xy - drift * 0.5) * 0.035, phase + 0.37)) * 0.35;
            float layer = exp(-max(h, 0.0) / 1.3) * smoothstep(-0.5, 0.2, h);
            float dens = u_fogDensity * layer * smoothstep(0.30, 0.75, n) * fade;
            if (dens > 1e-5) {
                float a = 1.0 - exp(-dens * dt);
                vec3 Ls = smokeLight(p, 0.3, 0.0, 0, V);
                acc += T * a * Ls * vec3(0.42, 0.42, 0.48);
                T *= 1.0 - a;
            }
        }
        t += dt;
    }
    return acc;
}

void main(){
    vec3 V = worldDir(v_uv);
    float depth = texture(t_depth, v_uv).a;
    float tmax = depth / max(dot(V, u_fwd), 1e-3);
    tmax = min(tmax, 12000.0);
    vec3 right = normalize(cross(u_fwd, vec3(0,0,1)));
    float jit = texture(t_blue, gl_FragCoord.xy / 64.0).r;

    vec3 col = vec3(0.0);
    float T = 1.0;

    // ---- collect ray intervals: smoke columns and fire cores, sorted front to back
    float tEnter[12]; float tExit[12]; int order[12]; int kind[12]; int n = 0;
    for (int i=0;i<u_nPlumes;i++){
        vec3 base = u_plumePos[i].xyz;
        float H = u_plumeParam[i].y;
        vec3 cc = base + vec3(0,0,H*0.5) + vec3(u_wind.xy,0.0)*(H*0.25);
        float R = max(u_plumePos[i].w*5.5 + H*0.5, 80.0);
        vec3 oc = u_cam - cc;
        float b = dot(oc, V); float c = dot(oc,oc) - R*R;
        float disc = b*b - c;
        if (disc > 0.0) {
            float sq = sqrt(disc);
            float t0 = max(-b - sq, 0.0), t1 = min(-b + sq, tmax);
            if (t1 > t0) { tEnter[n] = t0; tExit[n] = t1; order[n] = i; kind[n] = 0; n++; }
        }
        float fr = u_plumeFire[i].x, fh = u_plumeFire[i].y;
        if (u_plumeFire[i].w > 0.01) {
            vec3 fc = base + vec3(0,0,fh*0.7);
            float Rf = max(fr*1.5, fh*1.1);
            oc = u_cam - fc;
            b = dot(oc, V); c = dot(oc,oc) - Rf*Rf;
            disc = b*b - c;
            if (disc > 0.0) {
                float sq = sqrt(disc);
                float t0 = max(-b - sq, 0.0), t1 = min(-b + sq, tmax);
                if (t1 > t0) { tEnter[n] = t0; tExit[n] = t1; order[n] = i; kind[n] = 1; n++; }
            }
        }
    }
    for (int a=1;a<n;a++){ for (int b=a;b>0 && tEnter[b]<tEnter[b-1];b--){
        float t=tEnter[b]; tEnter[b]=tEnter[b-1]; tEnter[b-1]=t;
        t=tExit[b]; tExit[b]=tExit[b-1]; tExit[b-1]=t;
        int o=order[b]; order[b]=order[b-1]; order[b-1]=o;
        o=kind[b]; kind[b]=kind[b-1]; kind[b-1]=o; } }

    float tPrev = 0.0;
    for (int k=0;k<n;k++){
        int i = order[k];
        float len = tExit[k]-tEnter[k];
        if (kind[k] == 0) {
            const int STEPS = 64;
            float dt = len / float(STEPS);
            float t = tEnter[k] + dt*jit;
            for (int s=0;s<STEPS;s++){
                vec3 p = u_cam + V*t;
                float hf;
                vec2 dsT = plumeSample(i, p, right, hf);
                float dens = dsT.x * u_density;
                if (dens > 0.0005){
                    float sigma = dens * 0.075;
                    float a = 1.0 - exp(-sigma*dt);
                    vec3 Ls = smokeLight(p, dens, hf, i, V);
                    // warm umber where the fire reaches the column, cold slate-violet at the top
                    vec3 albedo = mix(vec3(0.19,0.13,0.09), vec3(0.18,0.18,0.23), smoothstep(0.1, 0.9, hf));   // -18 %: the columns stay ash-dark, fire cores untouched
                    // the profile reads through illumination: the face catches the fire-light
                    // from below, the rim just outside falls into shadow
                    Ls *= 1.0 + 0.55*max(dsT.y, 0.0) + 0.35*min(dsT.y, 0.0);
                    col += T * a * Ls * albedo;
                    T *= (1.0 - a);
                    if (T < 0.01) break;
                }
                t += dt;
            }
        } else {
            const int FSTEPS = 44;
            float dt = len / float(FSTEPS);
            float t = tEnter[k] + dt*jit;
            for (int s=0;s<FSTEPS;s++){
                vec3 p = u_cam + V*t;
                float Tf = fireSample(i, p);
                if (Tf > 0.002){
                    vec3 fire = fireRamp(Tf) * (0.25*Tf + 0.75*Tf*Tf) * 1.25 * u_plumeParam[i].z;
                    // small fires: shorter paths, so denser hot gas keeps them legible
                    float kf = 0.06 * clamp(55.0 / u_plumeFire[i].x, 1.0, 3.0);
                    float a = 1.0 - exp(-Tf*dt*kf);
                    col += T * a * fire;
                    T *= 1.0 - a*0.55;   // hot gas is semi-transparent
                    if (T < 0.01) break;
                }
                t += dt;
            }
        }
        if (T < 0.01) break;
    }
    tPrev = 0.0;
    // ---- low ground fog on the lawns / allees (lit mist, sells the depth of the ground plane)
    col += groundFog(u_cam, V, tmax, T);
    // ---- remaining haze to the surface / sky
    float tau = hazeTau(u_cam + V*tPrev, V, max(tmax - tPrev, 0.0));
    float Th = exp(-tau);
    float tauAll = hazeTau(u_cam, V, tmax);
    float hazeA = 1.0 - exp(-tauAll);
    // haze colour: cool base, warmed by proximity of the ray to the large fires
    vec3 hc = u_hazeColor;
    vec3 glow = vec3(0.0);
    for (int j=0;j<u_nLights;j++){
        vec3 lp = u_lightPos[j].xyz;
        float r = u_lightPos[j].w;
        float tc = clamp(dot(lp - u_cam, V), 0.0, tmax);
        vec3 pc = u_cam + V*tc;
        float dmin = length(pc - lp);
        float g = 1.0 / (1.0 + (dmin*dmin)/(r*r*0.6));
        // light scattered in haze between camera and closest point
        float path = min(tc, 4000.0) / 4000.0;
        glow += u_lightCol[j].rgb * g * 0.035 * (0.3 + 0.7*path) * (0.2 + hazeA);
    }
    // searchlight cones through the haze (coarse march)
    vec3 spotScatter = vec3(0.0);
    if (u_nSpots > 0) {
        const int HS = 40;
        float Lm = min(tmax, 5000.0);
        float dt = Lm/float(HS);
        float t = dt*jit;
        for (int s=0;s<HS;s++){
            vec3 p = u_cam + V*t;
            float hd = u_hazeDensity * exp(-u_hazeFalloff*max(p.z,0.0)) * 1.0;
            for (int j=0;j<u_nSpots;j++){
                vec3 L = u_spotPos[j].xyz - p;
                float d = length(L); L/=d;
                float cosang = dot(-L, normalize(u_spotDir[j].xyz));
                float cone = smoothstep(u_spotDir[j].w, mix(u_spotDir[j].w, 1.0, 0.45), cosang);
                if (cone <= 0.0) continue;
                float att = cone / (1.0 + d*d/(u_spotPos[j].w*u_spotPos[j].w*0.3));
                float g = 0.5; float ct = dot(-V, -L);
                float ph = (1.0-g*g)/(4.0*PI*pow(1.0+g*g-2.0*g*ct,1.5));
                spotScatter += u_spotCol[j].rgb * att * ph * hd * dt * 2.2;
            }
            t += dt;
        }
    }
    col += T * (1.0 - Th) * hc * 0.0;
    T *= Th;
    // single-scattering haze: colour scaled by total haze alpha but attenuated by smoke in front
    col += hazeA * (hc * 0.55 + glow) * (0.35 + 0.65*T) ;
    if (u_nRaveBeams > 0) spotScatter += rave_laser_scatter_ray(u_cam, V, tmax, u_hazeDensity, u_hazeFalloff);
    col += spotScatter * (0.4 + 0.6*T);
    col += flashTint() * flashAmt() * hazeA * 0.8;
    // [WV2] weather: far rain curtains in the haze + the strike's cold light on it
    {
        float curtain = weather_curtain(v_uv, tmax, u_time);
        col += hazeA * hc * 0.55 * curtain * (0.35 + 0.65*T);                       // streaky veil in the distance
        col += vec3(0.62, 0.72, 1.00) * u_sky_flash * hazeA * 0.15 * (0.35 + 0.65*T); // the strike lights the haze cold
    }
    // [HV2] horizon: the fresh flash lights the haze on its side of the sky; the old clouds' glow in the far haze
    if (u_nuke_flash.z > 0.001) {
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
    // [A13] atmosphere stack, nearest layer first: each veils what lies beyond its near edge
    float Tst = 1.0;
    for (int i = 0; i < u_nAtm; i++) {
        vec4 A = u_atmA[i], C = u_atmC[i], D = u_atmD[i];
        int kind = int(A.x + 0.5);
        float a = max(A.y, 0.0), b = min(A.z, tmax);
        if (b <= a) continue;
        float L = b - a;
        if (kind == 9) {                                                     // shafts: rays fanning out of the sun direction
            vec3 sd = u_atmS[i].xyz;
            vec3 e1 = normalize(cross(sd, vec3(0.0, 0.0, 1.0)) + vec3(1e-5));
            vec3 e2 = cross(sd, e1);
            float ang = atan(dot(V, e2), dot(V, e1));                       // angle around the sun axis
            float ph = pow(max(dot(V, sd), 0.0), 3.0);
            float beam = smoothstep(0.50, 0.66, noise3(vec3(cos(ang) * 1.3, sin(ang) * 1.3, 0.2)));
            col += T * Tst * (1.0 - exp(-A.w * L)) * C.rgb * beam * ph * 1.6;
            continue;
        }
        float k = 1.0;
        if (kind == 2) {                                                    // low fog: thins with height over ground
            vec3 pm = u_cam + V * (0.5 * (a + b));
            float gz = 0.0;
            if (u_groundRect.z > 0.0) {
                vec2 guv = clamp((pm.xy - u_groundRect.xy) * u_groundRect.zw, 0.0, 1.0);
                gz = texture(t_ground, guv).b;
            }
            k = exp(-max(pm.z - gz, 0.0) / max(C.w, 0.5));
        } else if (kind >= 4 && kind <= 8) {                               // grain: particles on 4 depth slices
            float dots = 0.0;
            float thr = mix(0.86, 0.74, D.w);                               // denser: more particles
            for (int j = 0; j < 4; j++) {
                float d = mix(a, b, (float(j) + 0.5) / 4.0);
                vec3 p = u_cam + V * d;
                float sc = 1.0 / (d * 0.02 + 0.1);                          // a particle stays a few pixels wide
                vec3 uvw = p * sc + float(j) * 0.37;
                if (kind == 8) uvw.z *= 0.08;                               // rain: long vertical streaks
                // whole noise periods per 15 s loop: seamless
                uvw.z -= floor(D.y * sc * 15.0 + 0.5) / 15.0 * u_time * (kind == 8 ? 0.08 : 1.0);
                uvw.x -= floor(D.z * sc * 15.0 + 0.5) / 15.0 * u_time;
                dots += smoothstep(thr, thr + 0.03, noise3(uvw));
            }
            float alpha = clamp(dots * 0.5, 0.0, 1.0) * (kind == 8 ? 0.35 : 0.8);
            col += T * Tst * alpha * C.rgb * (kind == 6 ? 2.0 : 1.0);
            if (kind != 6) Tst *= 1.0 - alpha * 0.7;
            continue;
        }
        float Ta = exp(-A.w * L * k);
        col += T * Tst * (1.0 - Ta) * (C.rgb + flashTint() * flashAmt() * 0.3);
        Tst *= Ta;
    }
    o_vol = vec4(col, T * (1.0 - hazeA*0.0));
    // note: haze alpha is folded into the colour term above; surface attenuation by haze:
    o_vol.a = T * (1.0 - hazeA) * Tst;
}
