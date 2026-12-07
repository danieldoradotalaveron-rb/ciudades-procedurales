// tremor (src/effects/tremor): horizontal shake that grows with height inside the region; u_fxA = (amp_m, hz, dust)
void effect_tremor_vertex(int i, inout vec3 P, inout vec3 N, int mat) {
    float w = fx_region(i, P);
    if (w <= 0.0) return;
    vec4 ph = u_fxPhase[i];
    float t = ph.w, env = ph.y, seed = ph.z;
    float k = clamp((P.z - u_fxRegion[i].w + 400.0) / 400.0, 0.0, 1.0);   // more sway higher up
    float a = u_fxA[i].x * env * w * (0.25 + 0.75 * k);
    float f = 6.2831853 * u_fxA[i].y;
    P.x += a * sin(f * t + seed * 3.1);
    P.y += a * 0.7 * sin(f * 1.31 * t + seed * 5.7);
}
