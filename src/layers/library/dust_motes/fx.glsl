// dust_motes (src/layers/library/dust_motes): kind 100, a soft additive speck; p0 = intensity
int lib_dust_motes_fx(int kind, vec2 uv, float seed, float p0, float p1, float time, out vec4 color) {
    color = vec4(0.0);
    if (kind != 100) return 0;
    float r = length(uv * 2.0 - 1.0);
    if (r > 1.0) return 2;
    float a = pow(1.0 - r, 2.0);
    color = vec4(vec3(0.95, 0.86, 0.72) * p0 * a, 0.0);       // alpha 0: additive under the FX blend
    return 1;
}
