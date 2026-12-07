#version 430
layout(location=0) in vec3 in_pos;
layout(location=1) in vec3 in_nrm;
layout(location=2) in vec2 in_uv;
layout(location=3) in float in_mat;
layout(location=4) in float in_seed;
layout(location=5) in float in_p0;
layout(location=6) in float in_p1;

uniform mat4 u_view;
uniform mat4 u_proj;

out vec3 v_pos;
out vec3 v_nrm;
out vec2 v_uv;
flat out float v_mat;
flat out float v_seed;
flat out float v_p0;
flat out float v_p1;
out float v_depth;

//@EFFECT_VERTEX

void main() {
    vec3 P = in_pos;
    vec3 N = in_nrm;
    if (u_fxN > 0) effects_vertex(P, N, int(in_mat + 0.5));    // scene.json::effects (src/rendering/effects_runtime.py)
    if (u_fxHideN > 0 && effects_hidden(in_seed, int(in_mat + 0.5))) P = vec3(0.0, 0.0, -1.0e6);   // replaced by its pieces (A21)
    vec4 vp = u_view * vec4(P, 1.0);
    gl_Position = u_proj * vp;
    v_pos = P;
    v_nrm = N;
    v_uv = in_uv;
    v_mat = in_mat;
    v_seed = in_seed;
    v_p0 = in_p0;
    v_p1 = in_p1;
    v_depth = -vp.z;
}
