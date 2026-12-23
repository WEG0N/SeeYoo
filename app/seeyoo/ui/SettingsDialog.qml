import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs
import QtQuick.Layouts
import "."

// Ajustes do aplicativo inteiro; os de cada camera ficam na tela dela
Popup {
    id: root

    required property var backend
    property string message: ""
    signal openAccess()

    parent: Overlay.overlay
    anchors.centerIn: parent
    width: Math.min(500, (parent ? parent.width : 548) - 48)
    modal: true
    focus: true
    padding: 24
    onAboutToShow: { message = ""; summaryOn.checked = backend.summaryTime !== ""; summaryAt.text = backend.summaryTime || "21:00"; summaryAt.error = ""; autostart.checked = backend.startsWithWindows() }
    Overlay.modal: Rectangle { color: "#B0000000" }
    background: Rectangle { radius: 16; color: Theme.surface }
    enter: Transition { NumberAnimation { property: "opacity"; from: 0; to: 1; duration: Theme.fade } }
    exit: Transition { NumberAnimation { property: "opacity"; from: 1; to: 0; duration: Theme.fade } }

    // sem botao salvar nesta tela: guarda ao marcar, com Enter e ao fechar
    function saveSummary() {
        summaryAt.error = backend.setSummaryTime(summaryOn.checked ? summaryAt.text : "")
        return summaryAt.error === ""
    }

    component Note: Text {
        Layout.fillWidth: true
        wrapMode: Text.Wrap
        color: Theme.textSoft
        font.pixelSize: 13
    }

    FileDialog {
        id: saveDialog
        title: "Salvar backup do SeeYoo"
        fileMode: FileDialog.SaveFile
        nameFilters: ["Backup do SeeYoo (*.json)"]
        defaultSuffix: "json"
        onAccepted: root.message = root.backend.saveBackup(selectedFile) || "Backup salvo."
    }
    FileDialog {
        id: openDialog
        title: "Restaurar backup do SeeYoo"
        fileMode: FileDialog.OpenFile
        nameFilters: ["Backup do SeeYoo (*.json)"]
        onAccepted: root.message = root.backend.restoreBackup(selectedFile) || "Configurações restauradas."
    }

    height: Math.min(form.implicitHeight + done.height + 64, (parent ? parent.height : 600) - 32)
    onAboutToHide: { saveSummary(); saveDialog.close(); openDialog.close() }
    contentItem: Item {
     ActionButton { id: done; anchors.bottom: parent.bottom; text: "Fechar"; onClicked: if (root.saveSummary()) root.close() }
     Flickable {
      anchors { left: parent.left; right: parent.right; top: parent.top; bottom: done.top; bottomMargin: 16 }
      contentHeight: form.implicitHeight
      clip: true
      boundsBehavior: Flickable.StopAtBounds
      ScrollBar.vertical: ScrollBar { }
      ColumnLayout {
        id: form
        width: parent.width
        spacing: 12
        Text { text: "Ajustes"; color: Theme.text; font.pixelSize: 20; font.weight: Font.Medium }

        Check {
            id: autostart
            focus: true
            text: "Abrir com o Windows, perto do relógio"
            onToggled: {
                root.message = root.backend.setStartsWithWindows(checked)
                checked = root.backend.startsWithWindows()
            }
        }
        Check {
            text: "Avisar quando uma câmera ficar sem imagem"
            checked: root.backend.offlineAlert
            onToggled: root.backend.offlineAlert = checked
        }

        Check {
            id: summaryOn
            text: "Avisar o resumo do dia"
            onToggled: root.saveSummary()
        }
        Field {
            id: summaryAt
            Layout.leftMargin: 34
            Layout.maximumWidth: 200
            visible: summaryOn.checked
            label: "Todo dia às"
            onEdited: error = ""
            onAccepted: root.saveSummary()
        }

        Text { Layout.topMargin: 8; text: "Acesso"; color: Theme.text; font.pixelSize: 15; font.weight: Font.Medium }
        Note { text: "Senha para abrir o SeeYoo, e as câmeras no navegador do celular dentro de casa." }
        ActionButton { primary: false; text: "Trava e navegador"; onClicked: if (root.saveSummary()) { root.close(); root.openAccess() } }

        Text { Layout.topMargin: 8; text: "Atualização"; color: Theme.text; font.pixelSize: 15; font.weight: Font.Medium }
        Note { text: "Versão " + root.backend.version + ". A procura só pergunta ao GitHub qual é a versão mais nova; nada seu é enviado." }
        Check {
            text: "Procurar sozinho, uma vez por dia"
            checked: root.backend.updates.automatic
            onToggled: root.backend.updates.automatic = checked
        }
        ActionButton {
            objectName: "updateButton"
            primary: root.backend.updates.ready
            enabled: !root.backend.updates.busy
            opacity: enabled ? 1 : 0.6
            text: root.backend.updates.button
            onClicked: root.backend.updates.ready ? root.backend.updates.install() : root.backend.updates.check()
        }
        Text {
            Layout.fillWidth: true
            visible: text !== ""
            text: root.backend.updates.text
            wrapMode: Text.Wrap
            color: Theme.text
            font.pixelSize: 14
            Accessible.role: Accessible.AlertMessage
        }

        Text { Layout.topMargin: 8; text: "Backup das configurações"; color: Theme.text; font.pixelSize: 15; font.weight: Font.Medium }
        Note { text: "Guarda câmeras, áreas ignoradas e preferências. As senhas, a trava e os vídeos não vão no arquivo." }
        Flow {
            Layout.fillWidth: true
            spacing: 8
            ActionButton { primary: false; text: "Salvar backup"; onClicked: { saveDialog.selectedFile = root.backend.backupName(); saveDialog.open() } }
            ActionButton { primary: false; text: "Restaurar backup"; onClicked: openDialog.open() }
        }
        Note { text: "Restaurar troca as câmeras atuais pelas do arquivo." }
        Text {
            Layout.fillWidth: true
            visible: text !== ""
            text: root.message
            wrapMode: Text.Wrap
            color: Theme.text
            font.pixelSize: 14
            Accessible.role: Accessible.AlertMessage
        }
      }
     }
    }
}
