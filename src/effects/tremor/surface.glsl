// tremor: dust settles on the shaken surfaces (darker, rougher)
void effect_tremor_surface(int i, vec3 P, vec3 N, int mat, float seed, inout vec3 albedo, inout vec3 emis,
                           inout float rough, inout float thin, inout float wet) {
    float w = fx_region(i, P) * u_fxPhase[i].y * u_fxA[i].z;
    if (w <= 0.0) return;
    albedo = mix(albedo, vec3(0.30, 0.28, 0.25), 0.6 * w);
    rough = mix(rough, 1.0, w);
}
