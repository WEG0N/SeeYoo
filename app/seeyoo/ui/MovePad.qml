import QtQuick
import "."

// Mover a camera: um toque da um passo, segurar continua
Rectangle {
    id: root

    required property var camera
    readonly property alias hovered: hover.hovered
    signal used()
    signal openPositions()

    width: 148; height: 148; radius: 74
    color: Theme.videoBar
    HoverHandler { id: hover }

    component Arrow: IconButton {
        property string command
        onVideo: true
        onPressedChanged: {
            root.used()
            pressed ? root.camera.move(command) : root.camera.releaseMove()
        }
    }
    IconButton {
        x: 52; y: 52
        visible: root.camera.canAim
        onVideo: true
        glyph: "\uE840"
        tip: "Posições guardadas (O)"
        active: root.camera.position !== ""
        onClicked: { root.used(); root.openPositions() }
    }
    Arrow { command: "UP"; glyph: "\uE70E"; tip: "Mover para cima (↑)"; x: 52; y: 6 }
    Arrow { command: "DOWN"; glyph: "\uE70D"; tip: "Mover para baixo (↓)"; x: 52; y: 98 }
    Arrow { command: "LEFT"; glyph: "\uE76B"; tip: "Mover para a esquerda (←)"; x: 6; y: 52 }
    Arrow { command: "RIGHT"; glyph: "\uE76C"; tip: "Mover para a direita (→)"; x: 98; y: 52 }
}
