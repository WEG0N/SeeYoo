import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import "."

// Adicionar (busca na rede ou IP) e editar uma camera
Popup {
    id: root

    required property var backend
    property string cameraId: ""   // vazio = camera nova
    property string profile: "yoosee"
    property bool more: false
    property bool confirmRemove: false
    readonly property bool editing: cameraId !== ""

    function openNew(scan) {
        fill({ id: "", name: "", address: "", user: "admin", path: "", profile: "yoosee",
               invertX: false, invertY: false, ownZoom: false, noPassword: false, channel: "1" })
        more = false
        open()
        if (scan) root.backend.scanNetwork()
        else address.focusInput()
    }
    function openEdit(camera, askPassword) {
        fill(root.backend.cameraData(camera))
        more = askPassword || profile !== "yoosee"
        open()
        if (askPassword) password.focusInput()
        else name.focusInput()
    }
    function fill(d) {
        cameraId = d.id; name.text = d.name; address.text = d.address; user.text = d.user
        path.text = d.path; profile = d.profile; password.text = ""
        invertX.checked = d.invertX; invertY.checked = d.invertY; ownZoom.checked = d.ownZoom
        noPassword.checked = d.noPassword; channel.text = d.channel
        address.error = ""; confirmRemove = false
    }
    function submit() {
        const data = { name: name.text, address: address.text, user: user.text,
                       password: password.visible || !more ? password.text : "", path: path.text, profile: profile,
                       invertX: invertX.checked, invertY: invertY.checked, ownZoom: ownZoom.checked,
                       noPassword: noPassword.checked, channel: channel.text }
        address.error = editing ? root.backend.updateCamera(cameraId, data)
                                : root.backend.addCamera(data)
        if (address.error === "") close()
        else address.focusInput()
    }

    parent: Overlay.overlay
    anchors.centerIn: parent
    width: Math.min(480, (parent ? parent.width : 528) - 48)
    height: Math.min(implicitHeight, (parent ? parent.height : 700) - 32)
    modal: true
    focus: true
    padding: 0
    onClosed: { root.backend.cancelScan(); password.text = "" }
    Overlay.modal: Rectangle { color: "#B0000000" }
    background: Rectangle { radius: 16; color: Theme.surface }
    enter: Transition { NumberAnimation { property: "opacity"; from: 0; to: 1; duration: Theme.fade } }
    exit: Transition { NumberAnimation { property: "opacity"; from: 1; to: 0; duration: Theme.fade } }

    contentItem: Flickable {
        id: flick
        implicitHeight: form.implicitHeight + 48
        contentHeight: implicitHeight
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: ScrollBar { }

        ColumnLayout {
            id: form
            x: 24; y: 24
            width: flick.width - 48
            spacing: 14

            Text {
                text: root.editing ? "Editar câmera" : "Adicionar câmera"
                color: Theme.text
                font.pixelSize: 20
                font.weight: Font.Medium
            }

            // busca na rede
            ColumnLayout {
                Layout.fillWidth: true
                visible: !root.editing
                spacing: 8
                ActionButton {
                    objectName: "scanButton"
                    Layout.fillWidth: true
                    primary: !root.backend.scanning
                    text: root.backend.scanning ? "Parar busca"
                        : root.backend.scanResults.length ? "Procurar de novo" : "Procurar na rede"
                    onClicked: root.backend.scanning ? root.backend.cancelScan() : root.backend.scanNetwork()
                }
                Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: 4
                    radius: 2
                    visible: root.backend.scanning
                    color: Theme.hover
                    Rectangle {
                        height: parent.height; radius: 2
                        width: parent.width * root.backend.scanProgress
                        color: Theme.accent
                        Behavior on width { NumberAnimation { duration: 120 } }
                    }
                }
                Repeater {
                    model: root.backend.scanResults
                    AbstractButton {
                        id: found
                        required property var modelData
                        Layout.fillWidth: true
                        enabled: !modelData.added
                        padding: 12
                        Accessible.name: modelData.label + " " + modelData.address
                        onClicked: {
                            address.text = modelData.address
                            address.error = ""
                            root.profile = modelData.profile
                            root.more = root.more || modelData.profile !== "yoosee"
                            name.focusInput()
                        }
                        background: Rectangle {
                            radius: 10
                            color: found.hovered ? Theme.hover : Theme.field
                            border.width: found.visualFocus || address.text === found.modelData.address ? 2 : 1
                            border.color: found.visualFocus ? Theme.text
                                : address.text === found.modelData.address ? Theme.focus : Theme.line
                        }
                        contentItem: RowLayout {
                            opacity: found.enabled ? 1 : 0.6
                            spacing: 10
                            Text { text: "\uE722"; font.family: Theme.iconFont; font.pixelSize: 18; color: Theme.text }
                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 1
                                Text { text: found.modelData.label; textFormat: Text.PlainText; color: Theme.text; font.pixelSize: 14; elide: Text.ElideRight; Layout.fillWidth: true }
                                Text { text: found.modelData.address; color: Theme.textSoft; font.pixelSize: 13 }
                            }
                            Text { visible: found.modelData.added; text: "Já adicionada"; color: Theme.textSoft; font.pixelSize: 13 }
                        }
                    }
                }
                Text {
                    Layout.fillWidth: true
                    visible: text !== ""
                    text: root.backend.scanMessage
                    wrapMode: Text.Wrap
                    color: Theme.textSoft
                    font.pixelSize: 13
                }
            }

            Field {
                id: address
                objectName: "address"
                label: root.editing ? "IP da câmera" : "Ou digite o IP"
                placeholder: "192.168.1.20"
                onEdited: error = ""
                onAccepted: root.submit()
            }
            Field { id: name; label: "Nome"; placeholder: "Sala, garagem…"; onAccepted: root.submit() }

            Check { id: invertX; visible: root.editing && root.profile !== "rtsp"; text: "Inverter esquerda e direita" }
            Check { id: invertY; visible: root.editing && root.profile !== "rtsp"; text: "Inverter cima e baixo" }
            Check { id: ownZoom; visible: root.editing && root.profile !== "rtsp"; text: "Esta câmera tem zoom próprio" }

            ActionButton {
                primary: false
                visible: !root.more
                text: "Senha e tipo de câmera"
                onClicked: root.more = true
            }
            ColumnLayout {
                Layout.fillWidth: true
                visible: root.more
                spacing: 14
                Flow {
                    Layout.fillWidth: true
                    spacing: 8
                    ActionButton { text: "Yoosee"; primary: root.profile === "yoosee"; onClicked: root.profile = "yoosee" }
                    ActionButton { objectName: "xmeye"; text: "iCSee/XMEye"; primary: root.profile === "dvrip"; onClicked: root.profile = "dvrip" }
                    ActionButton { text: "Outra (RTSP)"; primary: root.profile === "rtsp"; onClicked: root.profile = "rtsp" }
                }
                Field { id: user; label: "Usuário"; placeholder: "admin"; onAccepted: root.submit() }
                Check {
                    id: noPassword
                    objectName: "noPassword"
                    visible: root.profile === "dvrip"
                    text: "Esta câmera não tem senha"
                }
                Field {
                    id: password
                    visible: !noPassword.visible || !noPassword.checked
                    label: "Senha"
                    echoMode: TextInput.Password
                    placeholder: root.editing ? "Deixe vazio para manter a atual"
                        : root.profile === "dvrip" ? "A mesma do iCSee/XMEye" : "Só se a câmera pedir"
                    onAccepted: root.submit()
                }
                Field {
                    id: channel
                    objectName: "channel"
                    visible: root.profile === "dvrip"
                    label: "Canal (só muda em gravador com várias câmeras)"
                    placeholder: "1"
                    onAccepted: root.submit()
                }
                Field {
                    id: path
                    visible: root.profile === "rtsp"
                    label: "Caminho RTSP"
                    placeholder: "Vazio usa o padrão iCSee"
                    onAccepted: root.submit()
                }
            }

            Flow {
                Layout.fillWidth: true
                Layout.topMargin: 4
                spacing: 8
                ActionButton { objectName: "submit"; text: root.editing ? "Salvar" : "Conectar"; onClicked: root.submit() }
                ActionButton { primary: false; text: "Cancelar"; onClicked: root.close() }
                ActionButton {
                    primary: false
                    danger: true
                    visible: root.editing
                    text: root.confirmRemove ? "Confirmar remoção" : "Remover câmera"
                    onClicked: {
                        if (!root.confirmRemove) { root.confirmRemove = true; return }
                        const id = root.cameraId
                        root.close()
                        root.backend.removeCamera(id)
                    }
                }
            }
        }
    }
}
