import QtQuick

// Efeito de clarear, para usar em layer.effect. level: 0 (normal) a 3
ShaderEffect {
    property int level: 0
    readonly property real power: [1, 0.75, 0.58, 0.45][level] ?? 1
    fragmentShader: Qt.resolvedUrl("../assets/clarear.frag.qsb")
}
