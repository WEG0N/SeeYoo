#version 440
// Clareia o escuro sem estourar o claro. Gera clarear.frag.qsb com:
// qsb --glsl "100 es,120,150" --hlsl 50 --msl 12 -o clarear.frag.qsb clarear.frag
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    float power;
};
layout(binding = 1) uniform sampler2D source;

void main()
{
    vec4 c = texture(source, qt_TexCoord0);
    float light = max(dot(c.rgb, vec3(0.299, 0.587, 0.114)), 0.004);
    // o limite de 6 vezes nao deixa o chuvisco do preto virar nevoa
    float gain = min(pow(light, power) / light, 6.0);
    fragColor = vec4(min(c.rgb * gain, vec3(1.0)), c.a) * qt_Opacity;
}
