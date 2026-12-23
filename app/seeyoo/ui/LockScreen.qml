import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import QtQuick.Window
import "."

// SeeYoo trancado: nada da casa aparece ate a senha certa
FocusScope {
    id: root

    required property var access
    readonly property bool hello: access.helloThere && access.helloOn
    property bool offered: false

    function focusField() { password.focusInput() }
    function enter() {
        password.error = access.unlock(password.text)
        if (password.error) password.selectAll()
    }
    // o Windows Hello se oferece sozinho, uma vez, quando a janela esta na frente
    function offer() {
        if (hello && !offered && Window.active) {
            offered = true
            access.askHello(Window.window)
        }
    }

    focus: true
    Component.onCompleted: { focusField(); Qt.callLater(offer) }
    onHelloChanged: offer()
    Window.onActiveChanged: if (Window.active) { focusField(); offer() }
    Connections {
        target: root.access
        function onRefused(text) { password.error = text; password.focusInput() }
    }

    Rectangle { anchors.fill: parent; color: Theme.background }
    Rectangle {
        anchors.centerIn: parent
        width: Math.min(360, parent.width - 48)
        height: form.implicitHeight + 56
        radius: 16
        color: Theme.surface
        ColumnLayout {
            id: form
            anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter; margins: 28 }
            spacing: 14
            Image { Layout.alignment: Qt.AlignHCenter; source: "../assets/icon.svg"; sourceSize: Qt.size(56, 56) }
            Text {
                Layout.alignment: Qt.AlignHCenter
                text: "SeeYoo bloqueado"
                color: Theme.text
                font.pixelSize: 20
                font.weight: Font.Medium
            }
            Field {
                id: password
                focus: true
                label: "Senha"
                echoMode: TextInput.Password
                onEdited: error = ""
                onAccepted: root.enter()
            }
            ActionButton { Layout.fillWidth: true; text: "Abrir"; onClicked: root.enter() }
            ActionButton {
                Layout.fillWidth: true
                visible: root.hello
                primary: false
                enabled: !root.access.askingHello
                text: root.access.askingHello ? "Esperando o Windows Hello" : "Usar o Windows Hello"
                onClicked: { password.error = ""; root.access.askHello(root.Window.window) }
            }
        }
    }
}
