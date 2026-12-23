#version 440
// Melhora a imagem na tela: clareia, abre sombra e afia. Gera clarear.frag.qsb com:
// qsb --glsl "100 es,120,150" --hlsl 50 --msl 12 -o clarear.frag.qsb clarear.frag
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    float power;    // 1 = sem clarear
    float enhance;  // 0 = sem realce, 1 = com
    float spread;   // pontos da tela por ponto da camera, quando ha zoom
    vec2 pixel;     // tamanho de um ponto da tela, de 0 a 1
};
layout(binding = 1) uniform sampler2D source;

const vec3 LIGHT = vec3(0.299, 0.587, 0.114);

float at(float x, float y)
{
    return dot(texture(source, qt_TexCoord0 + pixel * vec2(x, y)).rgb, LIGHT);
}

void main()
{
    vec4 c = texture(source, qt_TexCoord0);
    float light = max(dot(c.rgb, LIGHT), 0.004);
    vec3 rgb = c.rgb;
    if (enhance > 0.0) {
        float n = at(0.0, -spread), s = at(0.0, spread), w = at(-spread, 0.0), e = at(spread, 0.0);
        float low = min(light, min(min(n, s), min(w, e)));
        float high = max(light, max(max(n, s), max(w, e)));
        // luz em volta: o detalhe e o que foge dela
        float around = (at(7.0, 3.0) + at(-7.0, -3.0) + at(3.0, -7.0) + at(-3.0, 7.0)
                      + at(15.0, -6.0) + at(-15.0, 6.0) + at(6.0, 15.0) + at(-6.0, -15.0)) / 8.0;
        float fine = light - (n + s + w + e) / 4.0;
        // chuvisco e pequeno e mora no escuro: ali quase nao afia
        float real = smoothstep(0.004, 0.03, high - low) * smoothstep(0.03, 0.2, light);
        // borda que ja e forte nao ganha contorno (como no CAS da AMD)
        float room = sqrt(clamp(min(low, 1.0 - high) / max(high, 0.01), 0.0, 1.0));
        float sharp = light + fine * 1.3 * real * room;
        sharp += clamp(light - around, -0.12, 0.12) * 0.22 * smoothstep(0.02, 0.12, around);
        sharp = clamp(sharp, low - 0.04, high + 0.04);
        // sombra abre um pouco, sem mexer no meio nem no claro
        float dark = 1.0 - smoothstep(0.0, 0.45, around);
        sharp += dark * 0.8 * sharp * (1.0 - sharp);
        rgb = c.rgb * clamp(sharp, 0.0, 1.0) / light;
        float mid = dot(rgb, LIGHT);
        rgb = clamp(mix(vec3(mid), rgb, 1.06), 0.0, 1.0);
        light = max(mid, 0.004);
    }
    // o limite de 6 vezes nao deixa o chuvisco do preto virar nevoa
    float gain = min(pow(light, power) / light, 6.0);
    fragColor = vec4(min(rgb * gain, vec3(1.0)), c.a) * qt_Opacity;
}