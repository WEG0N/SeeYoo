import QtQuick
import QtQuick.Controls.Basic
import "."

CheckBox {
    id: root

    spacing: 10
    padding: 4
    indicator: Rectangle {
        x: root.leftPadding
        anchors.verticalCenter: parent.verticalCenter
        width: 20; height: 20; radius: 5
        color: root.checked ? Theme.accent : Theme.field
        border.width: root.visualFocus ? 2 : 1
        border.color: root.visualFocus ? Theme.text : root.checked ? Theme.accent : Theme.line
        Text {
            anchors.centerIn: parent
            visible: root.checked
            text: "\uE73E"
            font.family: Theme.iconFont
            font.pixelSize: 13
            color: Theme.accentText
        }
    }
    contentItem: Text {
        leftPadding: root.indicator.width + root.spacing
        text: root.text
        color: Theme.text
        font.pixelSize: 14
        verticalAlignment: Text.AlignVCenter
    }
}
