import QtQuick
import QtQuick.Window

// Melhora a imagem na tela, para usar em layer.effect. level: clarear de 0 (normal) a 3
ShaderEffect {
    property int level: 0
    property bool sharpen: false  // realce: afia e equilibra sombra e luz
    property real spread: 1
    readonly property real power: [1, 0.75, 0.58, 0.45][level] ?? 1
    readonly property real enhance: sharpen ? 1 : 0
    readonly property size pixel: Qt.size(1 / Math.max(1, width * Screen.devicePixelRatio),
                                          1 / Math.max(1, height * Screen.devicePixelRatio))
    fragmentShader: Qt.resolvedUrl("../assets/clarear.frag.qsb")
}
