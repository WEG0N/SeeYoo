import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import "."

ApplicationWindow {
    id: win

    required property var backend
    property bool startHidden: false  // aberto junto com o Windows
    readonly property bool full: visibility === Window.FullScreen
    readonly property Item view: content.item
    readonly property bool locked: backend.access.locked
    property bool summaryLater: false  // resumo pedido com a trava fechada
    property string summaryDay: ""
    property var lastCamera: null  // nunca volta a nulo enquanto uma tela a usa
    property bool wasMaximized: false
    property rect normal

    width: 1100
    height: 680
    minimumWidth: 640
    minimumHeight: 480
    visible: false  // so aparece depois de recuperar a posicao
    title: backend.current && !locked ? backend.current.name + " – SeeYoo" : "SeeYoo"
    color: Theme.background
    // depois: no meio de uma troca de tela, a que sai ainda responde aqui
    onActiveFocusItemChanged: Qt.callLater(wakeView)
    function wakeView() {
        if (!locked && backend.current && !backend.historyOpen && !backend.allHistoryOpen && !backend.guard && view && view.wake) view.wake()
    }

    Connections {
        target: win.backend
        function onCurrentChanged() { if (win.backend.current) win.lastCamera = win.backend.current }
    }
    Binding { target: Theme; property: "mode"; value: win.backend.theme }

    // de volta do icone perto do relogio, ou da barra de tarefas
    function reveal() {
        if (!visible) wasMaximized ? showMaximized() : showNormal()
        else if (visibility === Window.Minimized) wasMaximized ? showMaximized() : showNormal()
        raise()
        requestActivate()
    }
    onVisibilityChanged: how => {
        if (how === Window.Maximized) wasMaximized = true
        else if (how === Window.Windowed) wasMaximized = false
    }
    onLockedChanged: {
        if (locked) {
            for (const popup of [about, settings, access, dialog, alerts, summary, eventList]) popup.close()
        } else if (summaryLater) {
            summaryLater = false
            Qt.callLater(() => summary.show(win.summaryDay))
        }
    }
    Shortcut {
        sequence: "Ctrl+L"
        context: Qt.ApplicationShortcut
        enabled: win.backend.access.hasLock && !win.locked
        onActivated: win.backend.lockNow()
    }
    function toggleFloat(camera) {
        if (backend.floating === camera) { backend.setFloating(null); return }
        backend.setFloating(camera)
        if (full) toggleFull()
        showMinimized()  // a janelinha serve para usar o PC em outra coisa
    }
    property bool guardMadeFull: false
    Connections {
        target: win.backend
        function onGuardChanged() {
            if (win.backend.guard) {
                win.guardMadeFull = !win.full
                if (!win.full) win.toggleFull()
            } else if (win.guardMadeFull && win.full && win.visible) win.toggleFull()
        }
    }
    function toggleFull() {
        if (full) {
            wasMaximized ? showMaximized() : showNormal()
        } else {
            wasMaximized = visibility === Window.Maximized
            showFullScreen()
        }
    }

    Component.onCompleted: {
        lastCamera = backend.current
        const s = backend.windowState()
        if (s.width) {
            x = s.x; y = s.y; width = s.width; height = s.height
        }
        normal = Qt.rect(x, y, width, height)
        wasMaximized = !!s.maximized
        if (!startHidden) wasMaximized ? showMaximized() : show()
        if (backend.notice) noticeTimer.restart()
    }
    onClosing: {
        if (!visible) return  // ja estava guardada perto do relogio
        wasMaximized = visibility === Window.Maximized || (full && wasMaximized)
        backend.saveWindow(normal.x, normal.y, normal.width, normal.height, wasMaximized)
        backend.windowClosed()
    }

    // guarda o tamanho normal so depois que a janela para de mudar
    onXChanged: settle.restart()
    onYChanged: settle.restart()
    onWidthChanged: settle.restart()
    onHeightChanged: settle.restart()
    Timer {
        id: settle
        interval: 250
        onTriggered: if (win.visibility === Window.Windowed)
                         win.normal = Qt.rect(win.x, win.y, win.width, win.height)
    }

    Shortcut {
        sequence: "Escape"
        enabled: win.full && !win.backend.guard && !about.visible && !access.visible && !dialog.visible && !alerts.visible && !eventList.visible && !settings.visible && !summary.visible
        onActivated: win.toggleFull()
    }

    Loader {
        id: content
        anchors.fill: parent
        focus: true
        sourceComponent: win.locked ? lockScreen
                       : win.backend.guard ? guardScreen
                       : win.backend.allHistoryOpen ? allHistory
                       : win.backend.current && win.backend.historyOpen ? historyView
                       : win.backend.current ? cameraView
                       : win.backend.cameras.length ? gridScreen : emptyView
    }
    Component {
        id: lockScreen
        LockScreen { access: win.backend.access }
    }
    Component {
        id: cameraView
        FocusScope {
            id: holder
            focus: true
            // trocar de camera recria a tela inteira: zoom e video comecam limpos
            readonly property Item inner: one.item
            readonly property bool showControls: inner ? inner.showControls : true
            readonly property real zoom: inner ? inner.zoom : 1
            function wake() { if (inner) inner.wake() }
            Loader {
                id: one
                anchors.fill: parent
                focus: true
                active: false
                property var shown: win.backend.current
                property var target: null
                onShownChanged: { active = false; target = shown; active = !!shown }
                sourceComponent: CameraView {
                    backend: win.backend
                    camera: one.target
                    full: win.full
                    onToggleFull: win.toggleFull()
                    onBack: { if (win.full) win.toggleFull(); win.backend.showGrid() }
                    onHistory: win.backend.showHistory(true)
                    onOpenAlerts: alerts.openFor(camera)
                    onOpenEvents: eventList.show(camera)
                    onToggleFloat: win.toggleFloat(camera)
                    onOpenGuard: win.backend.setGuard(true)
                    onEdit: askPassword => dialog.openEdit(camera, askPassword)
                }
            }
        }
    }
    Component {
        id: historyView
        HistoryView {
            backend: win.backend
            camera: win.lastCamera
            onBack: win.backend.showHistory(false)
            onOpenEvents: eventList.show(camera)
        }
    }
    Component {
        id: gridScreen
        GridScreen {
            backend: win.backend
            onAddCamera: scan => dialog.openNew(scan)
            onOpenAbout: about.open()
            onOpenEvents: eventList.show(null)
            onOpenGuard: win.backend.setGuard(true)
            onOpenHistory: win.backend.showAllHistory(true)
            onOpenSettings: settings.open()
        }
    }
    Component {
        id: allHistory
        MultiHistoryView { backend: win.backend; onBack: win.backend.showAllHistory(false) }
    }
    Component {
        id: guardScreen
        GuardScreen { backend: win.backend; onLeave: win.backend.setGuard(false) }
    }
    Loader {
        id: floatLoader
        property var target: null
        active: false
        sourceComponent: FloatView {
            backend: win.backend
            camera: floatLoader.target
            onOpenHere: win.backend.openFloating()
        }
        function follow() { active = false; target = win.backend.floating; active = !!target }
        Connections {
            target: win.backend
            // depois do clique terminar: quem fecha a janelinha e um botao dela
            function onFloatingChanged() { Qt.callLater(floatLoader.follow) }
        }
    }
    Component {
        id: emptyView
        EmptyView {
            onAddCamera: scan => dialog.openNew(scan)
            onOpenSettings: settings.open()
        }
    }

    About { id: about; backend: win.backend }
    SettingsDialog {
        id: settings
        backend: win.backend
        onClosed: if (win.view) win.view.forceActiveFocus()
        onOpenAccess: access.open()
    }
    AccessDialog {
        id: access
        backend: win.backend
        onClosed: if (win.view) win.view.forceActiveFocus()
    }
    CameraDialog {
        id: dialog
        backend: win.backend
        onClosed: if (win.view) win.view.forceActiveFocus()
    }

    AlertsDialog {
        id: alerts
        backend: win.backend
        onClosed: if (win.view) win.view.forceActiveFocus()
    }
    DaySummary {
        id: summary
        backend: win.backend
        onClosed: if (win.view) win.view.forceActiveFocus()
    }
    Connections {
        target: win.backend
        function onSummaryAsked(day) {
            if (win.locked) { win.summaryDay = day; win.summaryLater = true }
            else summary.show(day)
        }
    }
    EventsPanel {
        id: eventList
        backend: win.backend
        onOpenSummary: { close(); summary.show("") }
        onClosed: if (win.view) win.view.forceActiveFocus()
    }

    // aviso curto: foto salva, camera importada, gravacao interrompida
    Rectangle {
        anchors.horizontalCenter: parent.horizontalCenter
        y: 18
        z: 10
        width: noticeRow.implicitWidth + 28
        height: noticeRow.implicitHeight + 16
        radius: 12
        color: Theme.surface
        border.color: Theme.line
        opacity: noticeTimer.running ? 1 : 0
        visible: opacity > 0
        Behavior on opacity { NumberAnimation { duration: Theme.fade } }
        RowLayout {
            id: noticeRow
            anchors.centerIn: parent
            spacing: 12
            Text {
                Layout.maximumWidth: win.width - (openFolder.visible ? 220 : 90)
                Layout.minimumHeight: 24
                verticalAlignment: Text.AlignVCenter
                wrapMode: Text.Wrap
                text: win.backend.notice
                textFormat: Text.PlainText
                color: Theme.text
                font.pixelSize: 14
                Accessible.role: Accessible.AlertMessage
            }
            ActionButton {
                id: openFolder
                primary: false
                topPadding: 6; bottomPadding: 6; leftPadding: 12; rightPadding: 12
                visible: win.backend.noticeUrl.toString() !== ""
                text: "Abrir pasta"
                onClicked: Qt.openUrlExternally(win.backend.noticeUrl)
            }
        }
        Timer { id: noticeTimer; interval: 6000 }
        Connections {
            target: win.backend
            function onNoticeChanged() { if (win.backend.notice) noticeTimer.restart() }
        }
    }
}
