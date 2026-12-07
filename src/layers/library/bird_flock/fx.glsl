// bird_flock (src/layers/library/bird_flock): kind 102, a bird seen from afar as a dark "M"; p0 = opacity, p1 = wing-beat phase 0..1
// premultiplied alpha (drawn "over"): charcoal, never black, so the silhouette sits in the haze
int lib_bird_flock_fx(int kind, vec2 uv, float seed, float p0, float p1, float time, out vec4 color) {
    color = vec4(0.0);
    if (kind != 102) return 0;
    float x = uv.x * 2.0 - 1.0, y = uv.y;
    float ax = abs(x);
    float beat = sin(6.2831853 * p1) * (0.30 + 0.12 * fract(seed * 7.3));
    float body = 0.46;
    float wing = body + (beat + 0.06) * pow(ax, 1.25) - 0.10 * ax * (1.0 - ax);   // arched, tips follow the beat
    float th = mix(0.075, 0.020, ax);
    float d = abs(y - wing);
    float cover = smoothstep(th, th * 0.35, d);
    float head = smoothstep(0.10, 0.04, length(vec2(x * 2.2, y - body)));            // the body, a short ellipse
    cover = max(cover, head);
    if (cover < 0.02) return 2;
    float a = cover * p0;
    color = vec4(vec3(0.035, 0.037, 0.045) * a, a);
    return 1;
}
