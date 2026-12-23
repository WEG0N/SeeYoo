import QtQuick
import "."

// Imagem da camera para desenhar por cima. O que vai dentro usa as coordenadas
// da imagem original e gira junto com ela.
Item {
    id: root

    property string image
    property int turn: 0
    property real room: 460
    readonly property bool sideways: turn % 180 !== 0
    readonly property real wide: sideways ? 220 : Math.min(room, 460)
    default property alias overlay: board.data

    implicitWidth: wide
    implicitHeight: sideways ? wide * 16 / 9 : wide * 9 / 16

    Item {
        id: board
        anchors.centerIn: parent
        width: root.sideways ? root.height : root.width
        height: root.sideways ? root.width : root.height
        rotation: root.turn
        clip: true
        Rectangle { anchors.fill: parent; color: Theme.videoBar }
        Image { anchors.fill: parent; source: root.image }
    }
    Text {
        anchors.centerIn: parent
        visible: root.image === ""
        text: "Sem imagem agora"
        color: Theme.videoText
        font.pixelSize: 14
    }
}
