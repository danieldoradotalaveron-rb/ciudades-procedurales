// paper_drift (src/layers/library/paper_drift): kind 101, a sheet of paper; p0 = brightness x fade, p1 = tint 0..1
// premultiplied alpha (drawn "over"), unlit and dim on purpose: a pale scrap, never a highlight
int lib_paper_drift_fx(int kind, vec2 uv, float seed, float p0, float p1, float time, out vec4 color) {
    color = vec4(0.0);
    if (kind != 101) return 0;
    vec2 q = uv * 2.0 - 1.0;
    // a crumpled outline: one corner bitten off, edges slightly wavy
    float h = fract(sin(seed * 91.7 + 3.1) * 43758.5453);
    vec2 c = vec2(h < 0.5 ? -1.0 : 1.0, fract(h * 7.0) < 0.5 ? -1.0 : 1.0);
    float bite = dot(q, c) - (1.45 + 0.3 * fract(h * 13.0));
    if (bite > 0.0 || abs(q.x) > 1.0 - 0.06 * sin(q.y * 5.0 + seed * 40.0) || abs(q.y) > 1.0) return 2;
    vec3 paper = mix(vec3(0.82, 0.79, 0.72), vec3(0.70, 0.72, 0.74), p1);        // cream .. grey newsprint
    float line = step(0.5, fract(q.y * 7.0 + seed * 3.0)) * step(abs(q.x), 0.72) * step(0.35, fract(seed * 17.0 + q.y));
    float fold = 0.12 * sin(q.x * 6.0 + seed * 21.0) * smoothstep(0.2, 1.0, fract(seed * 5.0));
    vec3 rgb = paper * (1.0 - 0.28 * line) * (1.0 - fold);
    float edge = smoothstep(1.0, 0.88, max(abs(q.x), abs(q.y)));
    rgb *= 0.8 + 0.2 * edge;
    float a = clamp(p0 * 1.8, 0.0, 1.0);
    color = vec4(rgb * p0, a);
    return 1;
}
