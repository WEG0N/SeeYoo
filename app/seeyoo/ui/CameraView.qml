import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import QtMultimedia
import QtQml
import "."

// Uma camera ocupando a janela, com os controles sobre o video
FocusScope {
    id: root

    required property var backend
    required property var camera
    property bool full: false
    readonly property alias zoom: stage.zoom
    readonly property bool live: camera.status === "live"
    readonly property bool roomy: width >= 740  // janela estreita: zoom so na roda e no teclado
    readonly property bool windowActive: Window.active
    // os controles somem com o mouse parado, mas nunca quando ha um problema
    readonly property bool showControls: idle.running || !live || barHover.hovered || pad.hovered || positions.visible

    signal toggleFull()
    signal back()
    signal edit(bool askPassword)
    signal history()
    signal openAlerts()
    signal openEvents()
    signal toggleFloat()
    signal openGuard()

    readonly property var arrows: ({ [Qt.Key_Left]: "LEFT", [Qt.Key_Right]: "RIGHT",
                                     [Qt.Key_Up]: "UP", [Qt.Key_Down]: "DOWN" })

    function wake() { idle.restart() }
    function setZoom(value) { stage.setZoom(value) }
    function toggleSound() {
        wake()
        if (camera.hasAudio) camera.muted = !camera.muted
    }
    function rotate() {
        wake()
        camera.rotation = (camera.rotation + 270) % 360
    }
    function brighten() {
        wake()
        camera.brighten = (camera.brighten + 1) % 4
    }
    function enhance() {
        wake()
        camera.enhance = !camera.enhance
    }
    function openPositions() {
        if (!root.camera.canAim) return
        if (!pad.visible) return
        wake()
        positions.open()
    }
    function clock(s) {
        const two = n => String(n).padStart(2, "0")
        return (s >= 3600 ? Math.floor(s / 3600) + ":" : "") + two(Math.floor(s / 60) % 60) + ":" + two(s % 60)
    }

    focus: true
    Component.onCompleted: {
        root.camera.setSink(output.videoSink)
        root.camera.setBehind(behind.videoSink)
        root.forceActiveFocus()
    }
    // perder o foco com a seta apertada esconderia o "soltar": para a camera
    onWindowActiveChanged: if (!windowActive) camera.stopMove()
    onActiveFocusChanged: if (!activeFocus) camera.stopMove()
    Component.onDestruction: if (camera) camera.stopMove()

    Keys.onPressed: event => {
        const command = arrows[event.key]
        if (!command) return
        event.accepted = true
        if (!event.isAutoRepeat) { root.wake(); root.camera.move(command) }
    }
    Keys.onReleased: event => {
        if (!arrows[event.key]) return
        event.accepted = true
        if (!event.isAutoRepeat) root.camera.releaseMove()
    }

    Shortcut { sequence: "F"; onActivated: root.toggleFull() }
    Shortcut { sequence: "M"; onActivated: root.toggleSound() }
    Shortcut { sequence: "R"; onActivated: root.rotate() }
    Shortcut { sequence: "L"; onActivated: root.brighten() }
    Shortcut { sequence: "N"; onActivated: root.enhance() }
    Shortcut { sequence: "P"; onActivated: root.camera.takePhoto() }
    Shortcut { sequence: "G"; onActivated: { root.wake(); root.camera.toggleRecording() } }
    Shortcut { sequences: ["+", "="]; onActivated: root.setZoom(root.zoom + 0.5) }
    Shortcut { sequence: "-"; onActivated: root.setZoom(root.zoom - 0.5) }
    Shortcut { sequence: "H"; onActivated: root.history() }
    Shortcut { sequence: "A"; onActivated: root.openAlerts() }
    Shortcut { sequence: "E"; onActivated: root.openEvents() }
    Shortcut { sequence: "J"; onActivated: root.toggleFloat() }
    Shortcut { sequence: "V"; onActivated: root.openGuard() }
    Shortcut { sequence: "O"; onActivated: root.openPositions() }
    Instantiator {
        model: Math.min(8, root.camera.positions.length)
        Shortcut {
            required property int index
            sequence: String(index + 1)
            onActivated: root.camera.goTo(root.camera.positions[index].id)
        }
    }
    Shortcut { sequence: "Backspace"; onActivated: root.back() }

    Timer { id: idle; interval: 2500; running: true }

    Rectangle {
        anchors.fill: parent
        color: Theme.videoBar

        HoverHandler {
            // o Qt repete o evento a cada quadro do video, mesmo com o mouse parado
            property point last
            cursorShape: root.full && !root.showControls ? Qt.BlankCursor : Qt.ArrowCursor
            onPointChanged: {
                const p = point.position
                if (Math.abs(p.x - last.x) + Math.abs(p.y - last.y) > 2) {
                    last = Qt.point(p.x, p.y)
                    root.wake()
                }
            }
        }
        TapHandler { onDoubleTapped: root.toggleFull() }
        // a camera anda aos saltos: cada um vira um deslize ate o proximo
        QtObject {
            id: slide
            property real x: 0
            property real y: 0
            property real jumpX: 0
            property real jumpY: 0
            property bool aiming: false  // a imagem foi arrastada: espera a camera chegar
            function rest(time, easing) {
                back.stop()
                back.time = time
                back.easing = easing
                back.start()
            }
            function hold(dx, dy) {
                back.stop()
                x = dx
                y = dy
            }
        }
        ParallelAnimation {
            id: back
            property int time: 700
            property int easing: Easing.Linear
            NumberAnimation { target: slide; property: "x"; to: 0; duration: back.time; easing.type: back.easing }
            NumberAnimation { target: slide; property: "y"; to: 0; duration: back.time; easing.type: back.easing }
        }
        Connections {
            target: root.camera
            function onSlid(dx, dy, more) {
                slide.jumpX = dx * output.contentRect.width
                slide.jumpY = dy * output.contentRect.height
                slide.hold(slide.x + slide.jumpX, slide.y + slide.jumpY)
                if (!slide.aiming && !drag.active)
                    slide.rest(760, more ? Easing.Linear : Easing.OutQuad)
            }
            function onPilotChanged() {
                if (slide.aiming && root.camera.pilotState !== "aiming" && !drag.active) {
                    slide.aiming = false
                    slide.rest(300, Easing.OutCubic)
                }
            }
        }
        DragHandler {
            id: drag
            property point from
            target: null
            enabled: root.zoom === 1 && root.camera.canAim && root.live
            onActiveChanged: {
                root.wake()
                if (active) {
                    from = Qt.point(slide.x, slide.y)
                    slide.aiming = true
                    return
                }
                const box = output.contentRect
                const dx = -slide.x / box.width, dy = -slide.y / box.height
                if (box.width > 0 && Math.max(Math.abs(dx), Math.abs(dy)) > 0.02) root.camera.aim(dx, dy)
                else { slide.aiming = false; slide.rest(200, Easing.OutCubic) }
                giveUp.restart()
            }
            onActiveTranslationChanged: {
                if (!active) return
                const box = output.contentRect, most = 0.6
                slide.hold(Math.max(-most * box.width, Math.min(most * box.width, from.x + activeTranslation.x)),
                           Math.max(-most * box.height, Math.min(most * box.height, from.y + activeTranslation.y)))
            }
        }
        // o piloto nem comecou (sem imagem, sem motor): a imagem volta ao lugar
        Timer {
            id: giveUp
            interval: 1500
            onTriggered: if (slide.aiming && !drag.active && root.camera.pilotState !== "aiming") {
                slide.aiming = false
                slide.rest(300, Easing.OutCubic)
            }
        }
        ZoomArea {
            id: stage
            anchors.fill: parent
            brighten: root.camera.brighten
            enhance: root.camera.enhance
            onUsed: root.wake()
            VideoOutput {
                // o quadro de antes do salto cobre a beirada que o deslize deixa vazia
                id: behind
                width: parent.width; height: parent.height
                x: slide.x - slide.jumpX; y: slide.y - slide.jumpY
                orientation: root.camera.rotation
                visible: root.live && (slide.x !== 0 || slide.y !== 0) && !slide.aiming
            }
            VideoOutput {
                id: output
                width: parent.width; height: parent.height
                x: slide.x; y: slide.y
                orientation: root.camera.rotation
                opacity: root.live ? 1 : 0.35
                Behavior on opacity { NumberAnimation { duration: 200 } }
            }
        }
    }

    // voltar, nome e estado
    Rectangle {
        x: 16; y: 16
        width: label.implicitWidth + 18
        height: 48
        radius: 12
        color: Theme.videoBar
        opacity: root.showControls ? 1 : 0
        Behavior on opacity { NumberAnimation { duration: Theme.fade } }
        RowLayout {
            id: label
            x: 2
            anchors.verticalCenter: parent.verticalCenter
            spacing: 9
            IconButton { onVideo: true; glyph: "\uE72B"; tip: "Todas as câmeras (Backspace)"; onClicked: root.back() }
            Rectangle {
                implicitWidth: 9; implicitHeight: 9; radius: 5
                color: Theme.statusColor(root.camera.status)
            }
            Text { text: root.camera.name; textFormat: Text.PlainText; elide: Text.ElideRight; Layout.maximumWidth: 180; color: Theme.videoText; font.pixelSize: 15; font.weight: Font.Medium }
            Text { text: Theme.happening(root.camera.happening); visible: text !== ""; color: Theme.warning; font.pixelSize: 13; font.weight: Font.Medium }
            Text { text: root.camera.stats; visible: root.live && text !== "" && root.width > 760; color: Theme.videoSoft; font.pixelSize: 13 }
            PrivacyButton { backend: root.backend; onVideo: true }
        }
    }

    // gravando: fica visivel mesmo com os controles escondidos
    Rectangle {
        anchors { right: parent.right; top: parent.top; margins: 16 }
        width: rec.implicitWidth + 24
        height: 34
        radius: 10
        color: Theme.videoBar
        visible: root.camera.recording
        RowLayout {
            id: rec
            anchors.centerIn: parent
            spacing: 8
            Rectangle { implicitWidth: 10; implicitHeight: 10; radius: 5; color: Theme.record }
            Text { text: root.clock(root.camera.recordingSeconds); color: Theme.videoText; font.pixelSize: 14 }
        }
    }

    // problema explicado, nunca uma tela preta muda
    ColumnLayout {
        anchors.centerIn: parent
        width: Math.min(420, root.width - 64)
        spacing: 12
        visible: !root.live
        BusyIndicator {
            Layout.alignment: Qt.AlignHCenter
            visible: root.camera.status === "connecting" || root.camera.status === "offline"
            running: visible
            palette.dark: Theme.accent
        }
        Text {
            Layout.fillWidth: true
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.Wrap
            color: Theme.videoText
            font.pixelSize: 20
            font.weight: Font.Medium
            text: root.camera.needsPassword && !root.backend.privacy ? "A câmera pede senha" : Theme.statusTitle(root.camera.status)
        }
        Text {
            Layout.fillWidth: true
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.Wrap
            color: Theme.videoSoft
            font.pixelSize: 14
            text: root.camera.detail
        }
        ActionButton {
            Layout.alignment: Qt.AlignHCenter
            visible: root.camera.status !== "connecting"
            text: root.backend.privacy ? "Voltar agora" : root.camera.needsPassword ? "Digitar senha" : "Tentar agora"
            onClicked: root.backend.privacy ? root.backend.setPrivacy(0)
                     : root.camera.needsPassword ? root.edit(true) : root.camera.start()
        }
    }

    MovePad {
        id: pad
        camera: root.camera
        anchors { right: parent.right; rightMargin: 18; verticalCenter: parent.verticalCenter }
        visible: root.camera.canMove && root.live
        opacity: root.showControls ? 1 : 0
        Behavior on opacity { NumberAnimation { duration: Theme.fade } }
        onUsed: { root.wake(); root.backend.tellDrag() }
        onOpenPositions: root.openPositions()
    }
    PositionsPanel {
        id: positions
        backend: root.backend
        camera: root.camera
        x: pad.x - width - 12
        y: Math.max(16, Math.min(root.height - height - 16, (root.height - height) / 2))
        onClosed: { root.wake(); root.forceActiveFocus() }
    }

    // a camera anda sozinha: diz para onde e deixa parar
    Rectangle {
        anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: 86 }
        width: going.implicitWidth + 24
        height: 48
        radius: 12
        color: Theme.videoBar
        visible: root.camera.pilotState !== "" && root.live
        RowLayout {
            id: going
            anchors.centerIn: parent
            spacing: 12
            Text {
                Layout.maximumWidth: root.width - 200
                elide: Text.ElideRight
                textFormat: Text.PlainText
                color: Theme.videoText
                font.pixelSize: 14
                Accessible.role: Accessible.AlertMessage
                text: ({ going: "Indo para " + root.camera.pilotGoal, searching: "Procurando " + root.camera.pilotGoal, aiming: "Virando a câmera",
                         following: "Seguindo quem apareceu", returning: "Voltando para onde estava" })[root.camera.pilotState] ?? ""
            }
            ActionButton {
                primary: false
                topPadding: 6; bottomPadding: 6; leftPadding: 12; rightPadding: 12
                text: "Parar"
                onClicked: root.camera.stopPilot()
            }
        }
    }

    // segurar continua o zoom da tela, ou usa o da camera se ela tiver um
    component ZoomButton: IconButton {
        id: zoomButton
        property real step
        property bool held: false
        onVideo: true
        onPressedChanged: {
            if (pressed) {
                held = false
                hold.restart()
            } else {
                hold.stop()
                follow.stop()
                if (held) root.camera.stopMove()
            }
        }
        onClicked: if (!held) root.setZoom(root.zoom + step)
        Timer {
            id: hold
            interval: 450
            onTriggered: {
                zoomButton.held = true
                if (root.camera.ownZoom && root.camera.canMove)
                    root.camera.move(zoomButton.step > 0 ? "ZOOM_IN" : "ZOOM_OUT")
                else follow.start()
            }
        }
        Timer { id: follow; interval: 60; repeat: true; onTriggered: root.setZoom(root.zoom + zoomButton.step / 5) }
    }

    // controles
    Rectangle {
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 18
        width: buttons.implicitWidth + 12
        height: 56
        radius: 14
        color: Theme.videoBar
        // continua "visivel" com opacidade 0 para o Tab alcancar os botoes
        opacity: root.showControls ? 1 : 0
        Behavior on opacity { NumberAnimation { duration: Theme.fade } }
        HoverHandler { id: barHover }
        RowLayout {
            id: buttons
            anchors.centerIn: parent
            spacing: 2
            IconButton {
                onVideo: true
                glyph: root.camera.muted ? "\uE74F" : "\uE767"
                tip: !root.camera.hasAudio ? "Aguardando som da câmera"
                   : root.camera.muted ? "Ligar som (M)" : "Desligar som (M)"
                active: !root.camera.muted
                enabled: root.camera.hasAudio
                onClicked: root.toggleSound()
            }
            ZoomButton { visible: root.roomy; step: -0.5; glyph: "\uE71F"; tip: "Diminuir zoom (-)" }
            Text {
                visible: root.roomy
                text: root.zoom.toFixed(1).replace(".", ",") + "×"
                color: Theme.videoText; font.pixelSize: 13
                Layout.preferredWidth: 34
                horizontalAlignment: Text.AlignHCenter
            }
            ZoomButton { visible: root.roomy; step: 0.5; glyph: "\uE8A3"; tip: "Aumentar zoom (+)" }
            IconButton { onVideo: true; glyph: "\uE722"; tip: "Tirar foto (P)"; onClicked: root.camera.takePhoto() }
            IconButton {
                onVideo: true
                glyph: root.camera.recording ? "\uE71A" : "\uE7C8"
                tip: root.camera.recording ? "Parar gravação (G)" : "Gravar vídeo (G)"
                active: root.camera.recording
                activeColor: Theme.record
                glyphColor: root.camera.recording ? "#FFFFFF" : Theme.videoText
                enabled: root.live || root.camera.recording
                onClicked: root.camera.toggleRecording()
            }
            IconButton { onVideo: true; glyph: "\uE81C"; tip: "Gravações (H)"; onClicked: root.history() }
            IconButton { onVideo: true; glyph: "\uEA8F"; tip: "Avisos (A)"; active: root.camera.watching; onClicked: root.openAlerts() }
            IconButton { onVideo: true; glyph: "\uE8FD"; tip: "Eventos (E)"; onClicked: root.openEvents() }
            IconButton { onVideo: true; glyph: "\uE706"; tip: root.camera.brighten ? "Clarear: nível " + root.camera.brighten + " de 3 (L)" : "Clarear a imagem (L)"; active: root.camera.brighten > 0; onClicked: root.brighten() }
            IconButton { onVideo: true; glyph: "\uE790"; tip: root.camera.enhance ? "Realce ligado (N)" : "Realçar a imagem (N)"; active: root.camera.enhance; onClicked: root.enhance() }
            IconButton { onVideo: true; glyph: "\uE7AD"; tip: "Girar (R)"; onClicked: root.rotate() }
            IconButton { onVideo: true; glyph: "\uE713"; tip: "Editar câmera"; onClicked: root.edit(false) }
            IconButton { onVideo: true; glyph: "\uE8A7"; tip: "Janelinha por cima de tudo (J)"; active: root.backend.floating === root.camera; onClicked: root.toggleFloat() }
            IconButton { onVideo: true; glyph: root.full ? "\uE73F" : "\uE740"; tip: root.full ? "Sair da tela cheia (F)" : "Tela cheia (F)"; onClicked: root.toggleFull() }
        }
    }
}
