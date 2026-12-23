import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import "."
import "days.js" as Days

// O dia numa olhada: quantas vezes, a que horas e as fotos principais
Popup {
    id: root

    required property var backend
    property string day: Days.today()
    property var days: []
    property var cameras: []

    function show(text) {
        day = text || Days.today()
        refresh()
        flick.contentY = 0
        open()
    }
    function refresh() {
        days = backend.eventDays()
        cameras = backend.daySummary(day)
    }
    function otherDay(step) {
        // hoje sempre pode ser aberto, mesmo sem nada
        const next = Days.near(days.includes(Days.today()) ? days : days.concat([Days.today()]), day, step)
        if (next) { day = next; refresh(); flick.contentY = 0 }
    }

    parent: Overlay.overlay
    anchors.centerIn: parent
    width: Math.min(640, (parent ? parent.width : 688) - 48)
    height: Math.min(form.implicitHeight + head.height + 56, (parent ? parent.height : 600) - 48)
    modal: true
    focus: true
    padding: 0
    Overlay.modal: Rectangle { color: "#B0000000" }
    background: Rectangle { radius: 16; color: Theme.surface }
    enter: Transition { NumberAnimation { property: "opacity"; from: 0; to: 1; duration: Theme.fade } }
    exit: Transition { NumberAnimation { property: "opacity"; from: 1; to: 0; duration: Theme.fade } }

    Connections {
        target: root.backend
        enabled: root.opened
        function onEventsChanged() { root.refresh() }
    }

    contentItem: Item {
        RowLayout {
            id: head
            x: 24; y: 14
            width: parent.width - 36
            spacing: 4
            Text { Layout.fillWidth: true; text: "Resumo do dia"; elide: Text.ElideRight; color: Theme.text; font.pixelSize: 20; font.weight: Font.Medium }
            IconButton { glyph: "\uE76B"; tip: "Dia anterior"; enabled: Days.near(root.days, root.day, -1) !== ""; onClicked: root.otherDay(-1) }
            Text { Layout.preferredWidth: 84; horizontalAlignment: Text.AlignHCenter; text: Days.title(root.day); color: Theme.text; font.pixelSize: 15 }
            IconButton { glyph: "\uE76C"; tip: "Próximo dia"; enabled: root.day < Days.today(); onClicked: root.otherDay(1) }
            IconButton { glyph: "\uE711"; tip: "Fechar (Esc)"; focus: true; onClicked: root.close() }
        }
        Flickable {
            id: flick
            anchors { left: parent.left; right: parent.right; top: head.bottom; bottom: parent.bottom; topMargin: 8; bottomMargin: 20 }
            contentHeight: form.implicitHeight
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: ScrollBar { }

            ColumnLayout {
                id: form
                x: 24
                width: flick.width - 48
                spacing: 24

                Repeater {
                    model: root.cameras
                    ColumnLayout {
                        id: section
                        required property var modelData
                        readonly property int most: Math.max(1, ...modelData.hours)
                        Layout.fillWidth: true
                        spacing: 10

                        Text { visible: root.cameras.length > 1; text: section.modelData.name; textFormat: Text.PlainText; color: Theme.text; font.pixelSize: 16; font.weight: Font.Medium }
                        Repeater {
                            model: section.modelData.lines
                            RowLayout {
                                required property var modelData
                                spacing: 9
                                Rectangle { implicitWidth: 9; implicitHeight: 9; radius: 5; color: Theme.eventColor(modelData.kind) }
                                Text { text: modelData.title; textFormat: Text.PlainText; color: Theme.text; font.pixelSize: 14; font.weight: Font.Medium }
                                Text { Layout.fillWidth: true; text: modelData.text; elide: Text.ElideRight; color: Theme.textSoft; font.pixelSize: 14 }
                            }
                        }
                        Text { visible: section.modelData.lines.length === 0; text: section.modelData.empty; Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.textSoft; font.pixelSize: 14 }

                        // acontecimentos por hora
                        Item {
                            Layout.fillWidth: true
                            Layout.topMargin: 4
                            visible: section.modelData.lines.length > 0
                            implicitHeight: 74
                            Row {
                                id: bars
                                width: parent.width; height: 52
                                Repeater {
                                    model: section.modelData.hours
                                    Item {
                                        id: slot
                                        required property int modelData
                                        required property int index
                                        width: bars.width / 24; height: bars.height
                                        Rectangle {
                                            anchors { left: parent.left; right: parent.right; leftMargin: 1; rightMargin: 1; bottom: parent.bottom }
                                            height: slot.modelData ? Math.max(5, parent.height * slot.modelData / section.most) : 2
                                            radius: 2
                                            color: slot.modelData ? Theme.focus : Theme.line
                                        }
                                        HoverHandler { id: over }
                                        ToolTip.visible: over.hovered
                                        ToolTip.text: slot.index + " h: " + (slot.modelData === 1 ? "1 vez" : slot.modelData + " vezes")
                                    }
                                }
                            }
                            Repeater {
                                model: [0, 6, 12, 18]
                                Text { required property int modelData; x: bars.width * modelData / 24; y: 57; text: modelData + " h"; color: Theme.textSoft; font.pixelSize: 12 }
                            }
                        }

                        ListView {
                            Layout.fillWidth: true
                            visible: count > 0
                            implicitHeight: 104
                            orientation: ListView.Horizontal
                            spacing: 8
                            clip: true
                            boundsBehavior: Flickable.StopAtBounds
                            ScrollBar.horizontal: ScrollBar { }
                            model: section.modelData.photos
                            delegate: AbstractButton {
                                id: shot
                                required property var modelData
                                width: 160; height: 90
                                enabled: modelData.recorded
                                opacity: 1
                                Accessible.name: modelData.title + " às " + modelData.time
                                ToolTip.visible: hovered
                                ToolTip.text: modelData.title + " · clique para ver a gravação"
                                onClicked: { root.close(); root.backend.openEvent(modelData.cameraId, modelData.when) }
                                background: Rectangle { color: Theme.videoBar; radius: 6 }
                                contentItem: Item {
                                    Image { anchors.fill: parent; source: shot.modelData.photo; fillMode: Image.PreserveAspectFit; asynchronous: true; cache: false }
                                    Rectangle {
                                        anchors { left: parent.left; bottom: parent.bottom; margins: 5 }
                                        width: when.implicitWidth + 12; height: 21; radius: 5
                                        color: Theme.videoBar
                                        Text { id: when; anchors.centerIn: parent; text: shot.modelData.time.slice(0, 5); color: Theme.videoText; font.pixelSize: 12 }
                                    }
                                    Rectangle { anchors.fill: parent; color: "transparent"; radius: 6; border.width: shot.hovered || shot.visualFocus ? 2 : 0; border.color: Theme.focus }
                                }
                            }
                        }
                        Text { visible: text !== ""; text: section.modelData.footer; Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.textSoft; font.pixelSize: 13 }
                    }
                }
            }
        }
    }
}
