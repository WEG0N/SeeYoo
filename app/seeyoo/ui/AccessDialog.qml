import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import "."

// Quem pode ver: a trava do aplicativo e a pagina no navegador
Popup {
    id: root

    required property var backend
    readonly property var access: backend.access
    property string asking: ""  // formulario aberto: lock, unlock, web
    property string message: ""

    parent: Overlay.overlay
    anchors.centerIn: parent
    width: Math.min(500, (parent ? parent.width : 548) - 48)
    height: Math.min(form.implicitHeight + done.height + 64, (parent ? parent.height : 600) - 32)
    modal: true
    focus: true
    padding: 24
    onAboutToShow: { ask(""); message = ""; view.contentY = 0 }
    onAboutToHide: ask("")  // senha digitada nao fica na tela
    Overlay.modal: Rectangle { color: "#B0000000" }
    background: Rectangle { radius: 16; color: Theme.surface }
    enter: Transition { NumberAnimation { property: "opacity"; from: 0; to: 1; duration: Theme.fade } }
    exit: Transition { NumberAnimation { property: "opacity"; from: 1; to: 0; duration: Theme.fade } }

    function ask(what) {
        asking = what
        message = ""
        for (const field of [current, first, again, webFirst, webAgain]) { field.text = ""; field.error = "" }
        if (what === "web") webFirst.focusInput()
        else if (what) (access.needsCurrent ? current : first).focusInput()
    }
    // o erro aparece embaixo do campo a que ele se refere
    function place(error, old, one, two) {
        const at = error.includes("atual") || error.includes("tentativas") ? old : error.includes("diferentes") ? two : one
        at.error = error
        at.focusInput()
    }
    function saveLock() {
        const error = asking === "unlock" ? access.removeLock(current.text)
                                          : access.setLock(current.text, first.text, again.text)
        const text = asking === "unlock" ? "Trava desligada." : access.hasLock && !error ? "Senha guardada." : ""
        if (error) { place(error, access.needsCurrent ? current : first, first, again); return }
        ask("")
        message = text
    }
    function saveWeb() {
        const error = access.setWebPassword(webFirst.text, webAgain.text)
        if (error) { place(error, webFirst, webFirst, webAgain); return }
        ask("")
    }

    component Title: Text { color: Theme.text; font.pixelSize: 15; font.weight: Font.Medium }
    component Note: Text {
        Layout.fillWidth: true
        wrapMode: Text.Wrap
        color: Theme.textSoft
        font.pixelSize: 13
    }
    component Secret: Field {
        echoMode: TextInput.Password
        onEdited: error = ""
    }

    contentItem: Item {
        ActionButton { id: done; anchors.bottom: parent.bottom; text: "Fechar"; onClicked: root.close() }
        Flickable {
            id: view
            anchors { left: parent.left; right: parent.right; top: parent.top; bottom: done.top; bottomMargin: 16 }
            contentHeight: form.implicitHeight
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: ScrollBar { }
            ColumnLayout {
                id: form
                width: parent.width
                spacing: 12
                Text { text: "Acesso"; color: Theme.text; font.pixelSize: 20; font.weight: Font.Medium }

                Title { text: "Trava do SeeYoo" }
                Note {
                    text: root.access.hasLock
                          ? "Ligada. Pede a senha ao abrir o SeeYoo e ao voltar do ícone perto do relógio. Travado, ele segue gravando e avisando."
                          : "Pede uma senha para mostrar as câmeras neste computador."
                }
                Flow {
                    Layout.fillWidth: true
                    visible: root.asking !== "lock" && root.asking !== "unlock"
                    spacing: 8
                    ActionButton { focus: true; primary: !root.access.hasLock; text: root.access.hasLock ? "Trocar senha" : "Criar senha"; onClicked: root.ask("lock") }
                    ActionButton { visible: root.access.hasLock; primary: false; text: "Desligar"; onClicked: root.access.needsCurrent ? root.ask("unlock") : root.saveUnlock() }
                    ActionButton { visible: root.access.hasLock; primary: false; text: "Bloquear agora"; onClicked: { root.close(); root.backend.lockNow() } }
                }
                ColumnLayout {
                    visible: root.asking === "lock" || root.asking === "unlock"
                    spacing: 10
                    Secret { id: current; visible: root.access.needsCurrent; label: "Senha atual"; onAccepted: root.asking === "unlock" ? root.saveLock() : first.focusInput() }
                    Secret { id: first; visible: root.asking === "lock"; label: "Nova senha"; onAccepted: again.focusInput() }
                    Secret { id: again; visible: root.asking === "lock"; label: "Repita a senha"; onAccepted: root.saveLock() }
                    Note {
                        visible: root.asking === "lock"
                        text: "Guarde bem: não há como recuperar. A trava esconde as telas do SeeYoo, mas não os vídeos na pasta Vídeos. Quem usa sua conta do Windows também consegue tirá-la."
                    }
                    Flow {
                        Layout.fillWidth: true
                        spacing: 8
                        ActionButton { text: root.asking === "unlock" ? "Desligar trava" : "Guardar senha"; onClicked: root.saveLock() }
                        ActionButton { primary: false; text: "Cancelar"; onClicked: root.ask("") }
                    }
                }
                RowLayout {
                    visible: root.access.hasLock
                    spacing: 10
                    Text { text: "Bloquear sozinho"; color: Theme.text; font.pixelSize: 14 }
                    ActionButton {
                        id: afterButton
                        primary: false
                        text: after.options.find(o => o.value === root.access.lockAfter).text
                        onClicked: after.popup(afterButton, 0, afterButton.height + 4)
                        Choice {
                            id: after
                            options: [{ value: 0, text: "Nunca" }, { value: 1, text: "Após 1 min sem usar o PC" }, { value: 5, text: "Após 5 min sem usar o PC" }, { value: 15, text: "Após 15 min sem usar o PC" }, { value: 30, text: "Após 30 min sem usar o PC" }]
                            current: root.access.lockAfter
                            onPicked: value => root.access.setLockAfter(value)
                        }
                    }
                }
                Note { visible: root.access.hasLock && root.access.lockAfter > 0; text: "A tela de vigia e a janelinha continuam aparecendo. Sair da tela de vigia pede a senha." }
                Check {
                    visible: root.access.hasLock && root.access.helloThere
                    text: "Abrir também com o Windows Hello (rosto, dedo ou PIN)"
                    checked: root.access.helloOn
                    onToggled: root.access.setHello(checked)
                }
                Note { visible: root.access.hasLock && !root.access.helloThere; text: "Para abrir com rosto, dedo ou PIN, configure o Windows Hello nas Configurações do Windows e abra o SeeYoo de novo." }

                Rectangle { Layout.fillWidth: true; Layout.topMargin: 6; Layout.bottomMargin: 6; implicitHeight: 1; color: Theme.line }

                Title { text: "Ver pelo navegador" }
                Check {
                    id: webCheck
                    text: "Ver as câmeras em outros aparelhos da casa"
                    checked: root.access.webOn || root.asking === "web" && !root.access.webReady
                    onToggled: {
                        if (checked && !root.access.webReady) root.ask("web")
                        else { root.message = ""; root.ask(""); root.message = root.access.setWeb(checked) }
                        checked = Qt.binding(() => root.access.webOn || root.asking === "web" && !root.access.webReady)
                    }
                }
                Note { text: "Celular, tablet ou TV no mesmo Wi-Fi. Funciona com este PC ligado e o SeeYoo aberto; não funciona fora de casa." }
                Check {
                    visible: root.access.webOn
                    text: "Deixar mover a câmera e abrir gravações pela página"
                    checked: root.access.webControl
                    onToggled: root.access.setWebControl(checked)
                }
                ColumnLayout {
                    visible: root.asking === "web"
                    spacing: 10
                    Secret { id: webFirst; label: "Senha da página (8 ou mais)"; onAccepted: webAgain.focusInput() }
                    Secret { id: webAgain; label: "Repita a senha"; onAccepted: root.saveWeb() }
                    Note { visible: root.access.webReady; text: "Os aparelhos conectados vão precisar entrar de novo." }
                    Flow {
                        Layout.fillWidth: true
                        spacing: 8
                        ActionButton { text: "Guardar senha"; onClicked: root.saveWeb() }
                        ActionButton { primary: false; text: "Cancelar"; onClicked: root.ask("") }
                    }
                }
                Rectangle {
                    Layout.fillWidth: true
                    visible: root.access.webOn && root.access.webAddress !== ""
                    implicitHeight: address.implicitHeight + 24
                    radius: 10
                    color: Theme.field
                    border.color: Theme.line
                    ColumnLayout {
                        id: address
                        anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter; margins: 14 }
                        spacing: 2
                        Text { text: "Digite no navegador do celular"; color: Theme.textSoft; font.pixelSize: 13 }
                        TextInput {
                            Layout.fillWidth: true
                            readOnly: true
                            selectByMouse: true
                            text: root.access.webAddress
                            color: Theme.text
                            selectionColor: Theme.accent
                            selectedTextColor: Theme.accentText
                            font.pixelSize: 18
                            font.weight: Font.Medium
                            Accessible.name: "Endereço da página"
                        }
                    }
                }
                Note { visible: root.access.webOn; text: "Se o celular não abrir a página, o Windows está bloqueando a entrada: quando ele perguntar sobre o Python, escolha permitir. Em rede marcada como pública, permita também as públicas ou mude o seu Wi-Fi para rede privada." }
                Flow {
                    Layout.fillWidth: true
                    visible: root.access.webReady && root.asking !== "web"
                    spacing: 8
                    ActionButton { visible: root.access.webOn; primary: false; text: "Abrir aqui"; onClicked: Qt.openUrlExternally(root.access.webUrl) }
                    ActionButton { primary: false; text: "Trocar senha da página"; onClicked: root.ask("web") }
                    ActionButton { visible: root.access.devices > 0; primary: false; text: root.access.devices === 1 ? "Desconectar 1 aparelho" : "Desconectar " + root.access.devices + " aparelhos"; onClicked: root.access.disconnectAll() }
                }
                Text {
                    Layout.fillWidth: true
                    visible: text !== ""
                    text: root.message || root.access.webProblem
                    wrapMode: Text.Wrap
                    color: root.message ? Theme.text : Theme.danger
                    font.pixelSize: 14
                    Accessible.role: Accessible.AlertMessage
                }
            }
        }
    }
    // entrou pelo Windows Hello: ja provou quem e
    function saveUnlock() { asking = "unlock"; saveLock() }
}
