#version 430
// Workbench viewport: flat clay, one soft key, thin geometric wire, a faint ground grid.
// Reads the existing G-buffer. No grade, no sky, no DCC chrome.
in vec2 v_uv;
layout(location=0) out vec4 o_color;

uniform sampler2D t_normal;   // xyz world normal, a material id
uniform sampler2D t_emis;     // a = linear view depth
uniform mat4  u_invVP;
uniform vec3  u_cam;
uniform vec3  u_fwd;

const vec3 KEY = normalize(vec3(0.42, -0.28, 0.86));
const vec3 CLAY = vec3(0.80, 0.79, 0.76);
const vec3 WIRE = vec3(0.10, 0.10, 0.11);
const vec3 LASER = vec3(0.12, 0.92, 0.30);
const float GRID_M = 64.0;

vec3 worldFar(vec2 uv) {
    vec4 c = vec4(uv * 2.0 - 1.0, 1.0, 1.0);
    vec4 w = u_invVP * c;
    return w.xyz / w.w;
}

bool isGround(int mat) {
    return mat == 1 || mat == 2 || mat == 3 || mat == 4;
}

float geomEdge(vec2 uv, vec3 N, float depth) {
    float edge = 0.0;
    ivec2 offs[4] = ivec2[4](ivec2(1, 0), ivec2(-1, 0), ivec2(0, 1), ivec2(0, -1));
    for (int i = 0; i < 4; i++) {
        vec4 nn = textureOffset(t_normal, uv, offs[i]);
        float dd = textureOffset(t_emis, uv, offs[i]).a;
        int mm = int(nn.a + 0.5);
        if (mm == 0 || dd <= 0.0) {
            edge = 1.0;
            continue;
        }
        // Laplacian: smooth slopes stay quiet, creases and silhouettes fire one pixel wide.
        float rel = abs(dd - depth) / max(depth, 1.0);
        float nd = length(nn.xyz - N);
        edge = max(edge, smoothstep(0.035, 0.11, rel));
        edge = max(edge, smoothstep(0.55, 1.15, nd));
    }
    return clamp(edge, 0.0, 1.0);
}

void main() {
    vec4 nrm = texture(t_normal, v_uv);
    float depth = texture(t_emis, v_uv).a;
    int mat = int(nrm.a + 0.5);

    float gy = v_uv.y;
    vec3 bg = mix(vec3(0.33, 0.34, 0.36), vec3(0.46, 0.47, 0.49), gy);
    if (mat == 0 || depth <= 0.0) {
        o_color = vec4(bg, 1.0);
        return;
    }

    vec3 N = normalize(nrm.xyz);
    float diff = clamp(dot(N, KEY) * 0.5 + 0.5, 0.0, 1.0);
    vec3 col = CLAY * (0.70 + 0.30 * diff);

    vec3 dir = normalize(worldFar(v_uv) - u_cam);
    vec3 P = u_cam + dir * (depth / max(dot(dir, u_fwd), 1e-4));

    if (isGround(mat) && N.z > 0.62) {
        vec2 g = P.xy / GRID_M;
        vec2 fw = max(fwidth(g), vec2(1e-4));
        float dx = min(fract(g.x), 1.0 - fract(g.x));
        float dy = min(fract(g.y), 1.0 - fract(g.y));
        float line = 1.0 - smoothstep(0.0, max(fw.x, fw.y) * 1.15, min(dx, dy));
        float fade = 1.0 - smoothstep(1600.0, 3400.0, depth);
        col = mix(col, col * 0.78, line * 0.42 * fade);
    }

    float edge = geomEdge(v_uv, N, depth);
    if (mat >= 65 && mat <= 69) {             // blocking proxies: tinted by class so the clay reads the blocking
        vec3 tint = (mat == 65) ? vec3(1.0, 0.86, 0.5) : (mat == 66) ? vec3(1.0, 0.55, 0.45) : (mat == 67) ? vec3(0.85, 0.88, 0.95)
                  : (mat == 68) ? vec3(0.75, 0.65, 0.9) : vec3(0.85, 0.85, 0.85);
        col = mix(col * tint, WIRE, edge * 0.5);
    } else if (mat == 83 || mat == 84) {
        col = LASER;
        col = mix(col, vec3(0.03, 0.28, 0.08), edge * 0.25);
    } else {
        col = mix(col, WIRE, edge);
    }
    o_color = vec4(col, 1.0);
}
