import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import "."

Popup {
    id: root

    required property var backend

    parent: Overlay.overlay
    anchors.centerIn: parent
    width: Math.min(504, (parent ? parent.width : 552) - 48)
    modal: true
    focus: true
    padding: 28
    Overlay.modal: Rectangle { color: "#B0000000" }
    background: Rectangle { radius: 16; color: Theme.surface }
    enter: Transition { NumberAnimation { property: "opacity"; from: 0; to: 1; duration: Theme.fade } }
    exit: Transition { NumberAnimation { property: "opacity"; from: 1; to: 0; duration: Theme.fade } }

    component Line: Text {
        Layout.fillWidth: true
        wrapMode: Text.Wrap
        color: Theme.textSoft
        font.pixelSize: 14
        lineHeight: 1.25
    }

    contentItem: ColumnLayout {
        spacing: 14
        RowLayout {
            spacing: 14
            Image { source: "../assets/icon.svg"; sourceSize: Qt.size(52, 52) }
            ColumnLayout {
                spacing: 2
                Text { text: "SeeYoo"; color: Theme.text; font.pixelSize: 22; font.weight: Font.Medium }
                Text { text: "Versão " + root.backend.version; color: Theme.textSoft; font.pixelSize: 13 }
            }
        }
        Line { text: "Suas câmeras Yoosee, iCSee/XMEye e RTSP no computador, direto pela rede de casa. Sem conta e sem nuvem." }
        Line { text: "Versão modificada do YooFree, criado por Wennington123. Não é uma versão oficial dele e não tem ligação com a Yoosee ou a Gwell." }
        Line { text: "Software livre sob a licença GPL-3.0 ou posterior, sem garantia. Usa Qt e FFmpeg." }
        Flow {
            Layout.fillWidth: true
            Layout.topMargin: 6
            spacing: 8
            ActionButton { primary: false; text: "Licença"; onClicked: Qt.openUrlExternally(root.backend.licenseUrl) }
            ActionButton { primary: false; text: "Página do SeeYoo"; onClicked: Qt.openUrlExternally(root.backend.updates.page) }
            ActionButton { primary: false; text: "Projeto original"; onClicked: Qt.openUrlExternally("https://github.com/Wennington123/YooFree") }
            ActionButton { primary: false; text: "Pasta de dados"; onClicked: Qt.openUrlExternally(root.backend.dataUrl) }
            ActionButton { text: "Fechar"; focus: true; onClicked: root.close() }
        }
    }
}
