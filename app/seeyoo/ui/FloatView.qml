import QtQuick
import QtQuick.Window
import "."

// Janelinha: uma camera por cima dos outros programas
Window {
    id: root

    required property var backend
    required property var camera
    readonly property real ratio: camera.rotation % 180 ? 9 / 16 : 16 / 9
    readonly property bool showControls: hover.hovered

    signal openHere()

    flags: Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
    transientParent: null  // senao ela some junto quando o SeeYoo e minimizado
    minimumWidth: 200
    minimumHeight: 112
    color: Theme.videoBar
    title: camera.name + " – SeeYoo"

    function keepShape() {
        const wanted = Math.round(width / ratio)
        if (Math.abs(height - wanted) > 1) height = wanted
    }
    function resizeBy(factor) {
        const next = Math.max(200, Math.min(Screen.desktopAvailableWidth * 0.8, width * factor))
        width = Math.round(next)
        keepShape()
    }

    Component.onCompleted: {
        const s = backend.floatState()
        width = s.width ?? 384
        keepShape()
        x = s.x ?? Screen.desktopAvailableWidth - width - 24
        y = s.y ?? Screen.desktopAvailableHeight - height - 24
        show()
    }
    Component.onDestruction: if (backend) backend.saveFloat(x, y, width, height)
    onRatioChanged: keepShape()
    onWidthChanged: settle.restart()
    onHeightChanged: settle.restart()
    onXChanged: settle.restart()
    onYChanged: settle.restart()
    Timer {
        id: settle
        interval: 300
        onTriggered: { root.keepShape(); root.backend.saveFloat(root.x, root.y, root.width, root.height) }
    }

    LiveVideo { anchors.fill: parent; camera: root.camera; textSize: 13 }

    Item {
        id: surface
        anchors.fill: parent
        focus: true
        Keys.onEscapePressed: root.backend.setFloating(null)
        HoverHandler { id: hover }
        DragHandler { target: null; onActiveChanged: if (active) root.startSystemMove() }
        TapHandler { onDoubleTapped: root.openHere() }
        WheelHandler { onWheel: event => root.resizeBy(event.angleDelta.y > 0 ? 1.1 : 1 / 1.1) }

        // algo aconteceu: a borda acende
        Rectangle {
            anchors.fill: parent
            color: "transparent"
            border.width: 3
            border.color: Theme.eventColor(root.camera.happening)
            visible: root.camera.happening !== ""
        }
        Rectangle {
            anchors { right: parent.right; top: parent.top; margins: 6 }
            width: buttons.implicitWidth; height: 40
            radius: 10
            color: Theme.videoBar
            opacity: root.showControls ? 1 : 0
            visible: opacity > 0
            Behavior on opacity { NumberAnimation { duration: Theme.fade } }
            Row {
                id: buttons
                component Tool: IconButton { onVideo: true; implicitWidth: 40; implicitHeight: 40 }
                Tool {
                    glyph: root.camera.muted ? "\uE74F" : "\uE767"
                    tip: root.camera.muted ? "Ligar som" : "Desligar som"
                    enabled: root.camera.hasAudio
                    onClicked: root.camera.muted = !root.camera.muted
                }
                Tool { glyph: "\uE8A7"; tip: "Voltar ao SeeYoo"; onClicked: root.openHere() }
                Tool { glyph: "\uE711"; tip: "Fechar (Esc)"; onClicked: root.backend.setFloating(null) }
            }
        }
        Text {
            anchors { left: parent.left; bottom: parent.bottom; margins: 8 }
            width: parent.width - 40
            text: root.camera.name
            textFormat: Text.PlainText
            elide: Text.ElideRight
            color: "white"; style: Text.Outline; styleColor: "black"
            font.pixelSize: 13
            opacity: root.showControls ? 1 : 0
            Behavior on opacity { NumberAnimation { duration: Theme.fade } }
        }
        MouseArea {
            anchors { right: parent.right; bottom: parent.bottom }
            width: 18; height: 18
            cursorShape: Qt.SizeFDiagCursor
            onPressed: root.startSystemResize(Qt.RightEdge | Qt.BottomEdge)
        }
    }
}
