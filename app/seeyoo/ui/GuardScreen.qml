import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import "."

// Tela de vigia: so as cameras, a hora e o ultimo acontecimento
FocusScope {
    id: root

    required property var backend
    readonly property var cameras: backend.cameras
    readonly property int count: cameras.length
    property bool single: backend.guardSingle   // uma por vez
    property int turn: 0
    readonly property int busy: cameras.findIndex(c => c.happening !== "")
    // quem tem algo acontecendo passa na frente
    readonly property int shown: busy >= 0 ? busy : count ? turn % count : 0
    readonly property int columns: single ? 1 : Math.max(1, Math.ceil(Math.sqrt(count)))
    readonly property int rows: single ? 1 : Math.max(1, Math.ceil(count / columns))
    readonly property bool showControls: idle.running || barHover.hovered
    property var last: null
    property date now: new Date()

    signal leave()

    function refresh() { last = backend.events(1, "", "")[0] ?? null }

    focus: true
    Component.onCompleted: { refresh(); forceActiveFocus() }
    Connections {
        target: root.backend
        function onEventsChanged() { root.refresh() }
    }

    Shortcut { sequences: ["Escape", "V"]; onActivated: root.leave() }
    Shortcut { sequence: "Space"; enabled: root.count > 1; onActivated: root.backend.guardSingle = !root.single }

    Timer { id: idle; interval: 2500; running: true }
    Timer { interval: 1000; repeat: true; running: true; onTriggered: root.now = new Date() }
    // conta de novo depois de um acontecimento, para nao pular na hora
    Timer { interval: 10000; repeat: true; running: root.single && root.count > 1 && root.busy < 0; onTriggered: root.turn = (root.shown + 1) % root.count }
    onBusyChanged: if (busy >= 0) turn = busy

    Rectangle { anchors.fill: parent; color: "#000000" }
    HoverHandler {
        property point last
        cursorShape: root.showControls ? Qt.ArrowCursor : Qt.BlankCursor
        onPointChanged: {
            const p = point.position
            if (Math.abs(p.x - last.x) + Math.abs(p.y - last.y) > 2) {
                last = Qt.point(p.x, p.y)
                idle.restart()
            }
        }
    }
    TapHandler { onDoubleTapped: root.leave() }

    Repeater {
        model: root.cameras
        Item {
            id: cell
            required property var modelData
            required property int index
            visible: !root.single || index === root.shown
            width: root.width / root.columns
            height: root.height / root.rows
            x: root.single ? 0 : index % root.columns * width
            y: root.single ? 0 : Math.floor(index / root.columns) * height
            LiveVideo { anchors.fill: parent; anchors.margins: root.columns > 1 ? 1 : 0; camera: cell.modelData; textSize: 20 }
            Rectangle {
                anchors.fill: parent
                color: "transparent"
                border.width: 5
                border.color: Theme.eventColor(cell.modelData.happening)
                visible: cell.modelData.happening !== ""
            }
            Rectangle {
                anchors { left: parent.left; bottom: parent.bottom; margins: 14 }
                width: tag.implicitWidth + 24; height: 34
                radius: 9
                color: Theme.videoBar
                visible: root.count > 1 || cell.modelData.happening !== ""
                Text {
                    id: tag
                    anchors.centerIn: parent
                    text: cell.modelData.name + (cell.modelData.happening ? " · " + Theme.happening(cell.modelData.happening) : "")
                    textFormat: Text.PlainText
                    color: Theme.videoText
                    font.pixelSize: 15
                }
            }
        }
    }

    // relogio
    Rectangle {
        anchors.fill: clock
        anchors.margins: -14
        radius: 14
        color: "#B0101418"
    }
    Column {
        id: clock
        anchors { right: parent.right; bottom: parent.bottom; margins: 30 }
        component Shadowed: Text { anchors.right: parent.right; color: Theme.videoText }
        Shadowed { text: Qt.formatTime(root.now, "HH:mm"); font.pixelSize: Math.max(36, Math.min(72, root.height / 12)); font.weight: Font.Medium }
        Shadowed { text: Qt.locale("pt_BR").toString(root.now, "dddd, d 'de' MMMM"); font.pixelSize: 17 }
        Shadowed {
            visible: root.last !== null
            topPadding: 6
            text: root.last ? "Último: " + root.last.title + (root.count > 1 ? " em " + root.last.camera : "") + ", " + root.last.day.toLowerCase() + " às " + root.last.time.slice(0, 5) : ""
            textFormat: Text.PlainText
            font.pixelSize: 15
        }
    }

    Rectangle {
        anchors { horizontalCenter: parent.horizontalCenter; top: parent.top; topMargin: 18 }
        width: bar.implicitWidth + 16; height: 56
        radius: 14
        color: Theme.videoBar
        opacity: root.showControls ? 1 : 0
        visible: opacity > 0
        Behavior on opacity { NumberAnimation { duration: Theme.fade } }
        HoverHandler { id: barHover }
        RowLayout {
            id: bar
            anchors.centerIn: parent
            spacing: 6
            Text { leftPadding: 10; rightPadding: 6; text: "Tela de vigia · a tela não apaga"; color: Theme.videoText; font.pixelSize: 14 }
            IconButton {
                onVideo: true
                visible: root.count > 1
                glyph: root.single ? "\uF0E2" : "\uE7B5"
                tip: root.single ? "Mostrar todas juntas (espaço)" : "Mostrar uma por vez (espaço)"
                onClicked: root.backend.guardSingle = !root.single
            }
            IconButton { onVideo: true; glyph: "\uE711"; tip: "Sair (Esc)"; onClicked: root.leave() }
        }
    }
}
