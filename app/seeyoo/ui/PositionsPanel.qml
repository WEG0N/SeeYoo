import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import "."

// Lugares guardados: um clique e a camera vai ate la
Popup {
    id: root

    required property var backend
    required property var camera
    property string renaming: ""  // id de quem esta mudando de nome
    property string error: ""

    function save(id) { error = backend.savePosition(camera, id, "") }
    function rename(id, name) {
        backend.renamePosition(camera, id, name)
        renaming = ""
    }

    width: 320
    height: Math.min(implicitHeight, (parent ? parent.height : 600) - 32)
    padding: 16
    focus: true
    onOpened: { error = ""; renaming = ""; add.forceActiveFocus() }
    background: Rectangle { radius: 14; color: Theme.surface; border.color: Theme.line }
    enter: Transition { NumberAnimation { property: "opacity"; from: 0; to: 1; duration: Theme.fade } }
    exit: Transition { NumberAnimation { property: "opacity"; from: 1; to: 0; duration: Theme.fade } }

    contentItem: ColumnLayout {
        spacing: 12
        Text { text: "Posições"; color: Theme.text; font.pixelSize: 17; font.weight: Font.Medium }
        Text {
            Layout.fillWidth: true
            visible: root.camera.positions.length === 0
            wrapMode: Text.Wrap
            color: Theme.textSoft
            font.pixelSize: 13
            text: "Aponte a câmera com as setas e guarde. Depois, um clique leva a câmera de volta."
        }
        ListView {
            id: list
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: count > 0
            implicitHeight: contentHeight
            clip: true
            spacing: 6
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: ScrollBar { }
            model: root.camera.positions
            delegate: AbstractButton {
                id: row
                required property var modelData
                required property int index
                readonly property bool here: root.camera.position === modelData.id
                readonly property bool renaming: root.renaming === modelData.id
                width: ListView.view.width
                height: 62
                focusPolicy: Qt.TabFocus
                Accessible.name: "Ir para " + modelData.name
                onClicked: if (!renaming) { root.camera.goTo(modelData.id); root.close() }
                background: Rectangle {
                    radius: 10
                    color: row.hovered ? Theme.hover : "transparent"
                    border.width: row.visualFocus || row.here ? 2 : 0
                    border.color: row.visualFocus ? Theme.text : Theme.accent
                }
                contentItem: RowLayout {
                    spacing: 10
                    Image {
                        Layout.leftMargin: 5
                        Layout.preferredWidth: 88; Layout.preferredHeight: 50
                        source: row.modelData.photo
                        fillMode: Image.PreserveAspectCrop
                    }
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 2
                        visible: !row.renaming
                        Text { Layout.fillWidth: true; text: row.modelData.name; textFormat: Text.PlainText; elide: Text.ElideRight; color: Theme.text; font.pixelSize: 14; font.weight: Font.Medium }
                        Text { text: row.here ? "A câmera está aqui" : "Tecla " + (row.index + 1); color: Theme.textSoft; font.pixelSize: 12 }
                    }
                    TextField {
                        id: nameInput
                        Layout.fillWidth: true
                        visible: row.renaming
                        text: row.modelData.name
                        maximumLength: 30
                        color: Theme.text
                        selectionColor: Theme.accent
                        selectedTextColor: Theme.accentText
                        font.pixelSize: 14
                        Accessible.name: "Nome da posição"
                        background: Rectangle { radius: 8; color: Theme.field; border.width: 2; border.color: Theme.focus }
                        onVisibleChanged: if (visible) { forceActiveFocus(); selectAll() }
                        onAccepted: root.rename(row.modelData.id, text)
                    }
                    IconButton {
                        glyph: row.renaming ? "\uE73E" : "\uE712"
                        tip: row.renaming ? "Guardar nome" : "Mais opções"
                        onClicked: row.renaming ? root.rename(row.modelData.id, nameInput.text) : options.popup()
                        Choice {
                            id: options
                            options: [{ value: "name", text: "Mudar o nome" },
                                      { value: "again", text: "Trocar pela imagem de agora" },
                                      { value: "remove", text: "Apagar" }]
                            onPicked: value => {
                                const id = row.modelData.id
                                if (value === "name") root.renaming = id
                                else if (value === "again") root.save(id)
                                else Qt.callLater(root.backend.removePosition, root.camera, id)
                            }
                        }
                    }
                }
            }
        }
        Text {
            Layout.fillWidth: true
            visible: text !== ""
            text: root.error
            wrapMode: Text.Wrap
            color: Theme.danger
            font.pixelSize: 13
            Accessible.role: Accessible.AlertMessage
        }
        ActionButton {
            id: add
            Layout.fillWidth: true
            text: "Guardar esta posição"
            onClicked: root.save("")
        }
    }
}
