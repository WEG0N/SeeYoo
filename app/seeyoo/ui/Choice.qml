import QtQuick
import QtQuick.Controls.Basic
import QtQml
import "."

// Lista de opcoes que abre de um botao: options = [{ value, text }]
Menu {
    id: root

    property var options: []
    property var current
    signal picked(var value)

    background: Rectangle { implicitWidth: 230; radius: 10; color: Theme.surface; border.color: Theme.line }
    Instantiator {
        model: root.options
        delegate: MenuItem {
            id: option
            required property var modelData
            text: modelData.text
            onTriggered: root.picked(modelData.value)
            contentItem: Text {
                text: option.text
                leftPadding: 8
                color: Theme.text
                font.pixelSize: 14
                font.weight: option.modelData.value === root.current ? Font.Bold : Font.Normal
            }
            background: Rectangle { radius: 8; color: option.highlighted ? Theme.hover : "transparent" }
        }
        onObjectAdded: (index, object) => root.insertItem(index, object)
        onObjectRemoved: (index, object) => root.removeItem(object)
    }
}
