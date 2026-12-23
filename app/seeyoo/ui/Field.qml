import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import "."

// Campo com titulo em cima e erro embaixo
ColumnLayout {
    id: root

    property string label
    property string error
    property alias text: input.text
    property alias placeholder: input.placeholderText
    property alias echoMode: input.echoMode
    signal accepted()
    signal edited()

    function focusInput() { input.forceActiveFocus() }
    function selectAll() { input.forceActiveFocus(); input.selectAll() }

    Layout.fillWidth: true
    spacing: 5
    Text { text: root.label; color: Theme.textSoft; font.pixelSize: 13 }
    TextField {
        id: input
        Layout.fillWidth: true
        color: Theme.text
        placeholderTextColor: Theme.textSoft
        selectionColor: Theme.accent
        selectedTextColor: Theme.accentText
        font.pixelSize: 15
        padding: 10
        Accessible.name: root.label
        onTextEdited: root.edited()
        onAccepted: root.accepted()
        background: Rectangle {
            radius: 9
            color: Theme.field
            border.width: input.activeFocus ? 2 : 1
            border.color: root.error ? Theme.danger : input.activeFocus ? Theme.focus : Theme.line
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
}
