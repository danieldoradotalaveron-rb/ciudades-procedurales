// cable_sparks (src/layers/library/cable_sparks): additive, alpha 0 under the FX blend
//   kind 103  a spark; p0 = intensity, p1 = age 0..1 (white-hot -> amber)
//   kind 104  a cold glow disc around the arc; p0 = intensity
int lib_cable_sparks_fx(int kind, vec2 uv, float seed, float p0, float p1, float time, out vec4 color) {
    color = vec4(0.0);
    if (kind != 103 && kind != 104) return 0;
    vec2 q = uv * 2.0 - 1.0;
    float r = length(q);
    if (r > 1.0) return 2;
    if (kind == 103) {
        float core = exp(-r * r * 7.0);
        vec3 c = mix(vec3(1.0, 0.93, 0.80), vec3(1.0, 0.50, 0.14), clamp(p1 * 1.3, 0.0, 1.0));
        color = vec4(c * core * p0 * 2.4, 0.0);
        return 1;
    }
    float f = pow(1.0 - r, 2.2);
    float core = exp(-r * r * 30.0);
    float shimmer = 0.85 + 0.15 * sin(time * 53.0 + seed * 40.0 + r * 9.0);
    color = vec4((vec3(0.35, 0.52, 0.95) * f + vec3(0.85, 0.92, 1.0) * core * 0.9) * p0 * shimmer, 0.0);
    return 1;
}
