import QtQuick
import QtQuick.Controls.Basic
import "."

Button {
    id: root

    property bool primary: true
    property bool danger: false

    leftPadding: 18; rightPadding: 18; topPadding: 10; bottomPadding: 10
    contentItem: Text {
        text: root.text
        color: root.primary ? Theme.accentText : root.danger ? Theme.danger : Theme.text
        font.pixelSize: 14
        font.weight: Font.Medium
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
    }
    background: Rectangle {
        radius: 10
        color: root.primary ? (root.hovered ? Theme.accentHover : Theme.accent)
                            : (root.hovered ? Theme.pressed : Theme.hover)
        border.width: root.visualFocus ? 2 : 0
        border.color: Theme.text
    }
}
