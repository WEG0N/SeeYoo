import QtQuick
import "."

// Um dia de gravacao. Clique = ir para a hora; roda = aproximar; arrastar = andar
Item {
    id: root

    property var parts: []          // [{ start, end }] em segundos do dia
    property var events: []         // movimentos, no mesmo formato
    // uma faixa por camera; cada uma com name, parts e events
    property var lanes: [{ name: "", parts: parts, events: events }]
    readonly property bool several: lanes.length > 1
    readonly property int thick: several ? 16 : 30
    readonly property int pitch: several ? 28 : 42
    property real markStart: -1     // trecho marcado
    property real markEnd: -1
    property real position: -1      // segundo do dia que esta tocando
    property real viewStart: 0
    property real viewSpan: 86400
    readonly property real perSecond: width / viewSpan
    readonly property int tick: {
        const wanted = 80 / perSecond
        for (const s of [60, 300, 600, 1800, 3600, 7200, 10800, 21600]) if (s >= wanted) return s
        return 43200
    }
    signal seek(real second)

    function clock(s, seconds) {
        const two = n => String(Math.floor(n)).padStart(2, "0")
        return two(s / 3600) + ":" + two(s / 60 % 60) + (seconds ? ":" + two(s % 60) : "")
    }
    function show(start, span) {
        viewSpan = Math.max(600, Math.min(86400, span))
        viewStart = Math.max(0, Math.min(86400 - viewSpan, start))
    }
    // acompanha a reproducao quando ela sai da parte visivel
    onPositionChanged: if (position >= 0 && !drag.pressed && (position < viewStart || position > viewStart + viewSpan))
                           show(position - viewSpan * 0.1, viewSpan)

    implicitHeight: 22 + Math.max(1, lanes.length) * pitch
    clip: true
    activeFocusOnTab: true
    Accessible.role: Accessible.Slider
    Accessible.name: "Linha do tempo, " + (position >= 0 ? clock(position, true) : "sem reprodução")

    Repeater {
        model: root.lanes
        Item {
            id: lane
            required property var modelData
            required property int index
            y: 22 + index * root.pitch
            width: root.width; height: root.pitch
            Rectangle {
                width: parent.width; height: root.thick; radius: root.several ? 4 : 6
                color: Theme.hover
                border.width: root.activeFocus ? 2 : 0
                border.color: Theme.focus
            }
            Repeater {
                model: lane.modelData.parts
                Rectangle {
                    required property var modelData
                    x: (modelData.start - root.viewStart) * root.perSecond
                    width: Math.max(2, (modelData.end - modelData.start) * root.perSecond)
                    height: root.thick
                    visible: x < root.width && x + width > 0
                    color: Theme.accent
                    Rectangle { visible: modelData.protected; width: parent.width; height: root.several ? 4 : 6; color: Theme.kept }
                }
            }
            Repeater {
                model: lane.modelData.events
                Rectangle {
                    required property var modelData
                    x: (modelData.start - root.viewStart) * root.perSecond
                    y: root.thick + (root.several ? 1 : 3)
                    width: Math.max(4, (modelData.end - modelData.start) * root.perSecond)
                    height: root.several ? 5 : 6; radius: 2
                    visible: x < root.width && x + width > 0
                    color: Theme.eventColor(modelData.kind)
                }
            }
            Text {
                x: 6
                height: root.thick
                verticalAlignment: Text.AlignVCenter
                visible: root.several
                text: lane.modelData.name
                textFormat: Text.PlainText
                color: Theme.text
                font.pixelSize: 11
                font.weight: Font.Medium
            }
        }
    }
    Rectangle {
        visible: root.markStart >= 0
        x: (root.markStart - root.viewStart) * root.perSecond
        y: 20
        width: Math.max(3, ((root.markEnd > root.markStart ? root.markEnd : root.markStart) - root.markStart) * root.perSecond)
        height: root.implicitHeight - 30
        color: "#40000000"
        border.width: 2
        border.color: Theme.text
    }
    Repeater {
        model: Math.ceil(root.viewSpan / root.tick) + 1
        Item {
            required property int index
            readonly property real second: (Math.floor(root.viewStart / root.tick) + index) * root.tick
            x: (second - root.viewStart) * root.perSecond
            visible: second <= 86400 && second >= root.viewStart  // senao duas horas se sobrepoem na borda
            Rectangle { y: 17; width: 1; height: 5; color: Theme.textSoft }
            Text {
                x: Math.max(-parent.x, Math.min(root.width - parent.x - width, -width / 2))
                text: root.clock(parent.second)
                color: Theme.textSoft
                font.pixelSize: 12
            }
        }
    }
    Rectangle {
        visible: root.position >= 0
        x: (root.position - root.viewStart) * root.perSecond - 1
        y: 16; width: 3; height: root.implicitHeight - 22; radius: 1
        color: Theme.text
    }
    Rectangle {
        visible: drag.containsMouse && !drag.moved
        x: Math.max(0, Math.min(root.width - width, drag.mouseX - width / 2))
        y: 26
        width: hint.implicitWidth + 12; height: 22; radius: 5
        color: Theme.videoBar
        Text {
            id: hint
            anchors.centerIn: parent
            text: root.clock(Math.max(0, Math.min(86399, root.viewStart + drag.mouseX / root.perSecond)), true)
            color: Theme.videoText
            font.pixelSize: 12
        }
    }
    MouseArea {
        id: drag
        property real grabX
        property real grabStart
        property bool moved: false
        anchors.fill: parent
        hoverEnabled: true
        onPressed: mouse => { grabX = mouse.x; grabStart = root.viewStart; moved = false }
        onPositionChanged: mouse => {
            if (!pressed) return
            if (Math.abs(mouse.x - grabX) > 5) moved = true
            if (moved) root.show(grabStart - (mouse.x - grabX) / root.perSecond, root.viewSpan)
        }
        onReleased: mouse => {
            if (!moved) root.seek(root.viewStart + mouse.x / root.perSecond)
            moved = false
        }
        onWheel: wheel => {
            const at = root.viewStart + wheel.x / root.perSecond
            const span = Math.max(600, Math.min(86400, root.viewSpan * (wheel.angleDelta.y > 0 ? 0.7 : 1 / 0.7)))
            root.show(at - wheel.x / root.width * span, span)
        }
    }
}
