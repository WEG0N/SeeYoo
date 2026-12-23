import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import "."

// Tudo o que aconteceu, com foto; clicar abre a gravacao daquela hora
Drawer {
    id: root

    required property var backend
    property var rows: []
    property int limit: 60
    property string kind: ""       // vazio = todos
    property string cameraId: ""
    property int enlarged: -1
    property var pets: []
    property bool searching: false   // desenhando a area
    property var area: []            // x0, y0, x1, y1 na imagem original
    property string picture: ""
    // a busca por area precisa saber em qual camera
    readonly property var where: backend.cameras.length === 1 ? backend.cameras[0]
                               : backend.cameras.find(c => backend.cameraData(c).id === cameraId) ?? null
    readonly property Item board: areaPaint
    signal openSummary()

    readonly property var kinds: [{ value: "", text: "Tudo" }, { value: "motion", text: "Movimento" },
                                  { value: "person", text: "Pessoa" }, { value: "animal", text: "Animal" }, { value: "vehicle", text: "Veículo" },
                                  { value: "line", text: "Cruzou a linha" }, { value: "loiter", text: "Pessoa parada" }, { value: "pet", text: "Pet" },
                                  { value: "sound", text: "Som alto" }, { value: "tamper", text: "Câmera tapada ou virada" }]
    readonly property var cameras: [{ value: "", text: "Todas as câmeras" }].concat(backend.cameras.map(c => ({ value: backend.cameraData(c).id, text: c.name })))

    function refresh() {
        rows = area.length ? backend.events(limit, kind, backend.cameraData(where).id, area) : backend.events(limit, kind, cameraId)
        pets = backend.petSummary(cameraId)
    }
    function search(on) {
        searching = on
        area = []
        picture = on ? backend.pictureUrl(where) : ""
        refresh()
    }
    function show(camera) {
        searching = false; area = []
        limit = 60; kind = ""; enlarged = -1
        cameraId = camera ? backend.cameraData(camera).id : ""
        refresh()
        list.positionViewAtBeginning()
        open()
    }

    edge: Qt.RightEdge
    dragMargin: 0   // arrastar o video na borda nao pode abrir a lista
    modal: true
    focus: true
    width: Math.min(400, (parent ? parent.width : 440) - 40)
    height: parent ? parent.height : 0
    padding: 0
    Overlay.modal: Rectangle { color: "#80000000" }
    background: Rectangle { color: Theme.background }

    Connections {
        target: root.backend
        enabled: root.opened
        function onEventsChanged() { root.refresh() }
    }

    contentItem: ColumnLayout {
        spacing: 0
        RowLayout {
            Layout.fillWidth: true
            Layout.leftMargin: 16; Layout.rightMargin: 8; Layout.topMargin: 10
            Text { Layout.fillWidth: true; text: "Eventos"; color: Theme.text; font.pixelSize: 18; font.weight: Font.Medium }
            IconButton { glyph: "\uE9D2"; tip: "Resumo do dia"; onClicked: root.openSummary() }
            IconButton { glyph: "\uE711"; tip: "Fechar (Esc)"; onClicked: root.close() }
        }
        Flow {
            Layout.fillWidth: true
            Layout.leftMargin: 16; Layout.rightMargin: 16; Layout.topMargin: 4; Layout.bottomMargin: 10
            spacing: 8
            ActionButton {
                primary: false
                topPadding: 6; bottomPadding: 6; leftPadding: 12; rightPadding: 12
                text: root.kinds.find(k => k.value === root.kind).text
                onClicked: kindMenu.popup()
                Choice { id: kindMenu; options: root.kinds; current: root.kind; onPicked: value => { root.kind = value; root.refresh() } }
            }
            ActionButton {
                primary: false
                visible: root.cameras.length > 2
                topPadding: 6; bottomPadding: 6; leftPadding: 12; rightPadding: 12
                text: (root.cameras.find(c => c.value === root.cameraId) ?? root.cameras[0]).text
                onClicked: cameraMenu.popup()
                Choice { id: cameraMenu; options: root.cameras; current: root.cameraId; onPicked: value => { root.cameraId = value; root.search(false) } }
            }
            ActionButton {
                primary: root.searching
                topPadding: 6; bottomPadding: 6; leftPadding: 12; rightPadding: 12
                enabled: root.where !== null
                opacity: enabled ? 1 : 0.4
                text: root.searching ? "Fechar busca" : "Buscar por área"
                ToolTip.visible: hovered && !root.searching
                ToolTip.text: "Mostra só o que mexeu num pedaço da imagem"
                onClicked: root.search(!root.searching)
            }
        }
        Column {
            Layout.fillWidth: true
            Layout.leftMargin: 16; Layout.rightMargin: 16; Layout.bottomMargin: 10
            visible: root.pets.length > 0 && !root.searching && (root.kind === "" || root.kind === "pet")
            spacing: 2
            Repeater {
                model: root.pets
                Text { required property string modelData; width: parent.width; text: modelData; textFormat: Text.PlainText; wrapMode: Text.Wrap; color: Theme.text; font.pixelSize: 13 }
            }
        }
        ColumnLayout {
            Layout.leftMargin: 16; Layout.rightMargin: 16; Layout.bottomMargin: 10
            visible: root.searching
            spacing: 6
            SceneBoard {
                Layout.alignment: Qt.AlignHCenter
                room: root.width - 32
                image: root.picture
                turn: root.where ? root.where.rotation : 0
                Rectangle {
                    visible: root.area.length === 4
                    x: Math.min(root.area[0] ?? 0, root.area[2] ?? 0) * parent.width
                    y: Math.min(root.area[1] ?? 0, root.area[3] ?? 0) * parent.height
                    width: Math.abs((root.area[2] ?? 0) - (root.area[0] ?? 0)) * parent.width
                    height: Math.abs((root.area[3] ?? 0) - (root.area[1] ?? 0)) * parent.height
                    color: "#305DCAA5"; border.width: 2; border.color: Theme.accent
                }
                MouseArea {
                    id: areaPaint
                    property var corner: []
                    anchors.fill: parent
                    cursorShape: Qt.CrossCursor
                    preventStealing: true
                    Accessible.name: "Área da busca"
                    function spot(mouse) { return [Math.min(1, Math.max(0, mouse.x / width)), Math.min(1, Math.max(0, mouse.y / height))] }
                    onPressed: mouse => { corner = spot(mouse); root.area = corner.concat(corner) }
                    onPositionChanged: mouse => root.area = corner.concat(spot(mouse))
                    onReleased: root.refresh()
                }
            }
            Text {
                Layout.preferredWidth: root.width - 32
                text: root.area.length ? "O que mexeu dentro da área. Se a câmera mudou de posição, os eventos antigos são de outro lugar."
                                       : "Arraste na imagem para marcar uma área, como a porta."
                wrapMode: Text.Wrap
                color: Theme.textSoft
                font.pixelSize: 12
            }
        }
        ListView {
            id: list
            Layout.fillWidth: true
            Layout.fillHeight: true
            leftMargin: 16; rightMargin: 16; bottomMargin: 16
            clip: true
            spacing: 8
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: ScrollBar { }
            model: root.rows
            delegate: Column {
                id: entry
                required property var modelData
                required property int index
                readonly property bool newDay: index === 0 || root.rows[index - 1]?.day !== modelData.day
                readonly property bool large: root.enlarged === modelData.id
                width: ListView.view.width - 32
                spacing: 8
                Text { visible: entry.newDay; text: entry.modelData.day; topPadding: entry.index ? 8 : 0; color: Theme.textSoft; font.pixelSize: 13; font.weight: Font.Medium }
                AbstractButton {
                    id: card
                    width: parent.width
                    padding: 8
                    Accessible.name: entry.modelData.title + ", " + entry.modelData.camera + ", " + entry.modelData.time
                    onClicked: {
                        if (entry.modelData.recorded) {
                            root.close()
                            root.backend.openEvent(entry.modelData.cameraId, entry.modelData.when)
                        } else root.enlarged = entry.large ? -1 : entry.modelData.id
                    }
                    background: Rectangle {
                        radius: 10
                        color: card.hovered ? Theme.hover : Theme.surface
                        border.width: card.visualFocus ? 2 : 1
                        border.color: card.visualFocus ? Theme.focus : Theme.line
                    }
                    contentItem: GridLayout {
                        columns: entry.large ? 1 : 2
                        columnSpacing: 12; rowSpacing: 8
                        Rectangle {
                            Layout.preferredWidth: entry.large ? card.width - 16 : 128
                            Layout.preferredHeight: Layout.preferredWidth * 9 / 16
                            color: Theme.videoBar
                            radius: 4
                            Image {
                                id: photo
                                anchors.fill: parent
                                source: entry.modelData.photo
                                fillMode: Image.PreserveAspectFit
                                asynchronous: true
                                cache: false  // a foto e trocada por uma melhor logo depois
                            }
                            Text { anchors.centerIn: parent; visible: photo.status !== Image.Ready && photo.status !== Image.Loading; text: "\uE722"; font.family: Theme.iconFont; font.pixelSize: 20; color: Theme.videoSoft }
                        }
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 2
                            RowLayout {
                                spacing: 7
                                Rectangle { implicitWidth: 8; implicitHeight: 8; radius: 4; color: Theme.eventColor(entry.modelData.kind) }
                                Text { Layout.fillWidth: true; text: entry.modelData.title; wrapMode: Text.Wrap; color: Theme.text; font.pixelSize: 14; font.weight: Font.Medium }
                            }
                            Text { Layout.fillWidth: true; text: entry.modelData.time + (entry.modelData.length ? " · " + entry.modelData.length : ""); color: Theme.text; font.pixelSize: 13 }
                            Text { Layout.fillWidth: true; text: entry.modelData.camera; textFormat: Text.PlainText; elide: Text.ElideRight; color: Theme.textSoft; font.pixelSize: 13 }
                            Text { visible: !entry.modelData.recorded; text: "Só foto, sem gravação"; color: Theme.textSoft; font.pixelSize: 12 }
                        }
                    }
                }
            }
            footer: Item {
                width: ListView.view.width - 32
                height: root.rows.length >= root.limit ? 56 : 0
                visible: height > 0
                ActionButton { anchors.centerIn: parent; primary: false; text: "Mostrar mais antigos"; onClicked: { root.limit += 100; const y = list.contentY; root.refresh(); list.contentY = y } }
            }
            Text {
                anchors.centerIn: parent
                width: parent.width - 64
                visible: root.rows.length === 0
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.Wrap
                text: root.area.length ? "Nada mexeu nessa área nos eventos guardados." : root.kind !== "" || (root.cameraId !== "" && root.cameras.length > 2) ? "Nenhum evento com este filtro."
                    : "Nenhum evento ainda. Na câmera, use o sino para escolher o que vigiar."
                color: Theme.textSoft
                font.pixelSize: 14
            }
        }
    }
}
