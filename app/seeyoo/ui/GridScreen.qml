import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import "."

// Todas as cameras ao vivo; um clique abre
FocusScope {
    id: root

    required property var backend
    readonly property int count: backend.cameras.length
    readonly property int columns: Math.max(1, Math.ceil(Math.sqrt(count)))
    readonly property int rows: Math.max(1, Math.ceil(count / columns))

    signal addCamera(bool scan)
    signal openAbout()
    signal openSettings()
    signal openEvents()
    signal openGuard()
    signal openHistory()

    focus: true
    Shortcut { sequence: "E"; onActivated: root.openEvents() }
    Shortcut { sequence: "H"; enabled: root.count > 1; onActivated: root.openHistory() }
    Shortcut { sequence: "V"; onActivated: root.openGuard() }

    RowLayout {
        id: header
        anchors { left: parent.left; right: parent.right; top: parent.top; margins: 12 }
        spacing: 4
        Image { source: "../assets/icon.svg"; sourceSize: Qt.size(28, 28); Layout.leftMargin: 4 }
        Text {
            Layout.fillWidth: true
            Layout.leftMargin: 6
            text: "Câmeras"
            color: Theme.text
            font.pixelSize: 18
            font.weight: Font.Medium
        }
        IconButton { glyph: "\uE710"; tip: "Adicionar câmera"; onClicked: root.addCamera(false) }
        IconButton {
            readonly property var next: ({ system: "light", light: "dark", dark: "system" })
            glyph: ({ system: "\uE793", light: "\uE706", dark: "\uE708" })[root.backend.theme]
            tip: "Tema: " + ({ system: "igual ao Windows", light: "claro", dark: "escuro" })[root.backend.theme]
            onClicked: root.backend.theme = next[root.backend.theme]
        }
        IconButton { glyph: "\uE81C"; tip: "Gravações de todas (H)"; visible: root.count > 1; onClicked: root.openHistory() }
        IconButton { glyph: "\uE8FD"; tip: "Eventos (E)"; onClicked: root.openEvents() }
        IconButton { glyph: "\uE7F4"; tip: "Tela de vigia (V)"; onClicked: root.openGuard() }
        PrivacyButton { backend: root.backend }
        IconButton { glyph: "\uE72E"; tip: "Bloquear agora (Ctrl+L)"; visible: root.backend.access.hasLock; onClicked: root.backend.lockNow() }
        IconButton { glyph: "\uE713"; tip: "Ajustes"; onClicked: root.openSettings() }
        IconButton { glyph: "\uE946"; tip: "Sobre o SeeYoo"; onClicked: root.openAbout() }
    }

    Grid {
        id: grid
        anchors { left: parent.left; right: parent.right; top: header.bottom; bottom: parent.bottom; margins: 12 }
        columns: root.columns
        spacing: 8
        Repeater {
            model: root.backend.cameras
            AbstractButton {
                id: tile
                required property var modelData
                required property int index
                focus: index === 0
                width: (grid.width - (root.columns - 1) * grid.spacing) / root.columns
                height: (grid.height - (root.rows - 1) * grid.spacing) / root.rows
                focusPolicy: Qt.StrongFocus
                Accessible.name: "Abrir " + modelData.name
                onClicked: root.backend.openCamera(modelData)
                Keys.onReturnPressed: clicked()

                background: Rectangle { color: "#000000"; radius: 4 }
                contentItem: Item {
                    LiveVideo { anchors.fill: parent; camera: tile.modelData }
                    Rectangle {
                        x: 10; y: 10
                        width: Math.min(tag.implicitWidth + 22, parent.width - 20)
                        height: 32
                        radius: 9
                        color: Theme.videoBar
                        RowLayout {
                            id: tag
                            anchors.centerIn: parent
                            width: Math.min(implicitWidth, parent.width - 22)
                            spacing: 8
                            Rectangle {
                                implicitWidth: 8; implicitHeight: 8; radius: 4
                                color: Theme.statusColor(tile.modelData.status)
                            }
                            Text { Layout.fillWidth: true; text: tile.modelData.name; textFormat: Text.PlainText; elide: Text.ElideRight; color: Theme.videoText; font.pixelSize: 13 }
                            Rectangle { visible: tile.modelData.recording; implicitWidth: 8; implicitHeight: 8; radius: 4; color: Theme.record }
                        }
                    }
                }
                Rectangle {
                    anchors.fill: parent
                    color: "transparent"
                    radius: 4
                    border.width: tile.hovered || tile.visualFocus ? 2 : 0
                    border.color: Theme.focus
                }
            }
        }
    }
}
