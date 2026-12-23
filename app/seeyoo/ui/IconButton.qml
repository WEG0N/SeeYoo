import QtQuick
import QtQuick.Controls.Basic
import "."

AbstractButton {
    id: root

    property string glyph
    property string tip
    property bool active: false
    property bool onVideo: false
    property color activeColor: Theme.accent
    property color glyphColor: active ? Theme.accentText : onVideo ? Theme.videoText : Theme.text

    implicitWidth: 44
    implicitHeight: 44
    focusPolicy: Qt.TabFocus
    opacity: enabled ? 1 : 0.4
    Accessible.name: tip
    ToolTip.text: tip
    ToolTip.visible: hovered && tip !== ""
    ToolTip.delay: 500

    background: Rectangle {
        radius: 10
        color: root.active ? root.activeColor
             : root.pressed ? (root.onVideo ? Theme.videoPressed : Theme.pressed)
             : root.hovered ? (root.onVideo ? Theme.videoHover : Theme.hover) : "transparent"
        border.width: root.visualFocus ? 2 : 0
        border.color: root.onVideo ? Theme.videoText : Theme.text
        Behavior on color { ColorAnimation { duration: 120 } }
    }
    contentItem: Text {
        text: root.glyph
        font.family: Theme.iconFont
        font.pixelSize: 18
        color: root.glyphColor
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
    }
}
