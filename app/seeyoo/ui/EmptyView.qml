import QtQuick
import QtQuick.Layouts
import "."

// Nenhuma camera ainda
FocusScope {
    id: root

    signal addCamera(bool scan)
    signal openSettings()

    focus: true

    ColumnLayout {
        anchors.centerIn: parent
        width: Math.min(380, root.width - 64)
        spacing: 14
        Image {
            Layout.alignment: Qt.AlignHCenter
            source: "../assets/icon.svg"
            sourceSize: Qt.size(72, 72)
        }
        Text {
            Layout.fillWidth: true
            horizontalAlignment: Text.AlignHCenter
            text: "Adicione sua câmera"
            color: Theme.text
            font.pixelSize: 22
            font.weight: Font.Medium
        }
        Text {
            Layout.fillWidth: true
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.Wrap
            text: "Ela precisa estar ligada e na mesma rede deste computador."
            color: Theme.textSoft
            font.pixelSize: 14
        }
        ActionButton { Layout.fillWidth: true; text: "Procurar na rede"; focus: true; onClicked: root.addCamera(true) }
        ActionButton { Layout.fillWidth: true; primary: false; text: "Digitar o IP"; onClicked: root.addCamera(false) }
        ActionButton { Layout.fillWidth: true; primary: false; text: "Restaurar um backup"; onClicked: root.openSettings() }
    }
}
