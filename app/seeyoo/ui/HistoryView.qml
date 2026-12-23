import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import QtMultimedia
import "."
import "days.js" as Days

// Gravacao continua de uma camera: escolhe o dia e anda pela linha do tempo
FocusScope {
    id: root

    required property var backend
    required property var camera
    property var days: []
    property string day: today()
    property var parts: []
    property var events: []       // movimentos do dia
    property var part: null       // o trecho carregado no player
    property real pending: -1     // segundo do trecho para onde ir quando carregar
    property bool muted: camera.muted
    property real markStart: -1   // trecho marcado, em segundos do dia
    property real markEnd: -1
    readonly property bool marked: markStart >= 0 && markEnd > markStart
    // sem trecho marcado, proteger vale para a parte que esta aberta
    readonly property var chosen: marked ? parts.filter(p => p.end > markStart && p.start < markEnd) : part ? [part] : []
    readonly property bool chosenKept: chosen.length > 0 && chosen.every(p => p.protected)
    readonly property alias zoom: stage.zoom
    readonly property int mediaStatus: player.mediaStatus
    readonly property bool playing: player.playbackState === MediaPlayer.PlayingState

    signal back()
    signal openEvents()

    function today() { return Days.today() }
    function dayTitle(text) { return Days.title(text) }
    function refresh(checkFiles) {
        days = backend.recordedDays(camera)
        parts = backend.recordedParts(camera, day, checkFiles)
        events = backend.recordedEvents(camera, day)
        if (part) part = parts.find(p => String(p.url) === String(part.url)) ?? part
    }
    function openDay(text) {
        player.stop()
        player.source = ""
        part = null
        day = text
        unmark()
        refresh(true)
        if (parts.length) {  // enquadra o que foi gravado, com no minimo 1 hora
            const first = parts[0].start, span = Math.max(3600, (parts[parts.length - 1].end - first) * 1.1)
            timeline.show(first - span * 0.05, span)
        } else timeline.show(0, 86400)
        // abre no fim do dia, sem tocar: e o que se procura quase sempre
        if (parts.length) load(parts[parts.length - 1], Math.max(0, parts[parts.length - 1].end - parts[parts.length - 1].start - 30), false)
    }
    function otherDay(step) {
        const next = Days.near(days, day, step)
        if (next) openDay(next)
    }
    function hasDay(step) { return Days.near(days, day, step) !== "" }
    function brighten() { camera.brighten = (camera.brighten + 1) % 4 }

    function load(target, offset, play) {
        const same = part && String(part.url) === String(target.url) && String(player.source) === String(target.url)
        part = target
        if (same && offset * 1000 <= player.duration) {
            player.position = offset * 1000
        } else {
            pending = offset
            player.source = ""   // o trecho ainda gravando cresceu: abre de novo
            player.source = target.url
        }
        play ? player.play() : player.pause()
    }
    function seek(second) {
        if (!parts.length) return
        const target = parts.find(p => p.end > second) ?? parts[parts.length - 1]
        const length = target.end - target.start
        load(target, Math.max(0, Math.min(length - 1, second - target.start)), true)
    }
    function position() { return part ? part.start + (pending >= 0 ? pending : player.position / 1000) : -1 }
    function skip(seconds) { if (part) seek(Math.max(0, position() + seconds)) }
    function mark(atEnd) {
        const now = position()
        if (now < 0) return
        if (atEnd) markEnd = now
        else markStart = now
        if (markEnd <= markStart) atEnd ? markStart = -1 : markEnd = -1
    }
    function unmark() { markStart = -1; markEnd = -1 }
    function keep() {
        if (!chosen.length) return
        const from = marked ? markStart : part.start, to = marked ? markEnd : part.end
        backend.protect(camera, day, from, to, !chosenKept)
    }
    function length(s) { return s < 60 ? Math.round(s) + " s" : Math.floor(s / 60) + " min " + Math.round(s % 60) + " s" }
    // comeca 3 segundos antes, para ver a pessoa chegando
    function eventAfter(step) {
        const now = position() + 3
        const list = events.filter(e => (step > 0 ? e.start > now + 1 : e.start < now - 4)
                                        && parts.some(p => p.start <= e.start && p.end > e.start))
        return list.length ? list[step > 0 ? 0 : list.length - 1] : null
    }
    function toEvent(step) {
        const event = eventAfter(step)
        if (event) seek(Math.max(0, event.start - 3))
    }
    function toggle() {
        if (!part) return
        if (playing) player.pause()
        else if (player.mediaStatus === MediaPlayer.EndOfMedia) seek(part.start)
        else player.play()
    }
    function next() {
        refresh(false)
        const following = parts.find(p => p.start > part.start + 1)
        if (following) load(following, 0, true)
    }

    focus: true
    Component.onCompleted: {
        const target = backend.takeTarget()  // aviso clicado
        openDay(target.day ?? today())
        if (target.day) seek(Math.max(0, target.second - 3))
        root.forceActiveFocus()
    }
    Component.onDestruction: player.stop()
    Connections {
        target: root.backend
        function onHistoryChanged() { root.refresh(false) }
    }

    Shortcut { sequence: "Space"; onActivated: root.toggle() }
    Shortcut { sequence: "Left"; onActivated: root.skip(-10) }
    Shortcut { sequence: "Right"; onActivated: root.skip(30) }
    Shortcut { sequence: "N"; onActivated: root.toEvent(1) }
    Shortcut { sequence: "B"; onActivated: root.toEvent(-1) }
    Shortcut { sequence: "E"; onActivated: root.openEvents() }
    Shortcut { sequence: "I"; onActivated: root.mark(false) }
    Shortcut { sequence: "O"; onActivated: root.mark(true) }
    Shortcut { sequence: "M"; onActivated: root.muted = !root.muted }
    Shortcut { sequences: ["+", "="]; onActivated: stage.setZoom(stage.zoom + 0.5) }
    Shortcut { sequence: "-"; onActivated: stage.setZoom(stage.zoom - 0.5) }
    Shortcut { sequence: "L"; onActivated: root.brighten() }
    Shortcut { sequence: "Backspace"; onActivated: root.back() }

    MediaPlayer {
        id: player
        videoOutput: output
        audioOutput: AudioOutput { muted: root.muted }
        playbackRate: speed.rate
        onMediaStatusChanged: {
            // so depois de comecar: antes disso o Qt descarta a posicao pedida
            if (mediaStatus === MediaPlayer.BufferedMedia && root.pending >= 0) {
                position = Math.min(root.pending * 1000, Math.max(0, duration - 500))
                root.pending = -1
            } else if (mediaStatus === MediaPlayer.EndOfMedia && root.part) {
                Qt.callLater(root.next)
            }
        }
        onErrorOccurred: (error, text) => problem.text = "Não consegui abrir este trecho. Ele pode estar incompleto."
        onSourceChanged: problem.text = ""
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 0

        RowLayout {
            Layout.fillWidth: true
            Layout.margins: 12
            spacing: 6
            IconButton { glyph: "\uE72B"; tip: "Voltar ao vivo (Backspace)"; onClicked: root.back() }
            Text {
                Layout.fillWidth: true
                text: "Gravações · " + root.camera.name
                textFormat: Text.PlainText
                elide: Text.ElideRight
                color: Theme.text
                font.pixelSize: 17
                font.weight: Font.Medium
            }
            IconButton { glyph: "\uE8FD"; tip: "Eventos (E)"; onClicked: root.openEvents() }
            IconButton { glyph: "\uE76B"; tip: "Dia anterior"; enabled: root.days.length >= 0 && root.hasDay(-1); onClicked: root.otherDay(-1) }
            Text {
                Layout.preferredWidth: 90
                horizontalAlignment: Text.AlignHCenter
                text: root.dayTitle(root.day)
                color: Theme.text
                font.pixelSize: 15
            }
            IconButton { glyph: "\uE76C"; tip: "Próximo dia"; enabled: root.days.length >= 0 && root.hasDay(1); onClicked: root.otherDay(1) }
        }

        Rectangle {
            Layout.fillWidth: true
            Layout.fillHeight: true
            color: "#000000"
            ZoomArea {
                id: stage
                anchors.fill: parent
                brighten: root.camera.brighten
                enhance: root.camera.enhance
                VideoOutput {
                    id: output
                    anchors.fill: parent
                    orientation: root.camera.rotation
                    visible: root.part !== null
                }
            }
            TapHandler { onTapped: root.toggle() }
            Rectangle {
                x: 12; y: 12
                visible: stage.zoom > 1
                width: scaleText.implicitWidth + 20; height: 30; radius: 9
                color: Theme.videoBar
                Text { id: scaleText; anchors.centerIn: parent; text: stage.zoom.toFixed(1).replace(".", ",") + "×"; color: Theme.videoText; font.pixelSize: 13 }
            }
            Text {
                id: problem
                anchors.centerIn: parent
                width: parent.width - 48
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.Wrap
                color: Theme.videoText
                font.pixelSize: 16
            }
            Text {
                anchors.centerIn: parent
                width: parent.width - 48
                visible: root.parts.length === 0
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.Wrap
                text: root.day !== root.today() ? "Nada gravado neste dia."
                    : root.camera.recordMode === "always" ? "A gravação começou. O primeiro trecho aparece em alguns segundos."
                    : root.camera.recordMode === "motion" ? "Nada gravado hoje. Começa sozinho quando algo acontecer."
                    : "Nada gravado hoje. Ligue a gravação aqui embaixo."
                color: Theme.videoText
                font.pixelSize: 16
            }
        }

        Timeline {
            id: timeline
            objectName: "timeline"
            Layout.fillWidth: true
            Layout.leftMargin: 16; Layout.rightMargin: 16; Layout.topMargin: 10
            parts: root.parts
            events: root.events
            markStart: root.markStart
            markEnd: root.markEnd
            position: root.part ? root.part.start + (root.pending >= 0 ? root.pending : player.position / 1000) : -1
            onSeek: second => root.seek(second)
        }

        RowLayout {
            Layout.fillWidth: true
            Layout.leftMargin: 12; Layout.rightMargin: 12
            spacing: 4
            IconButton { glyph: root.playing ? "\uE769" : "\uE768"; tip: root.playing ? "Pausar (espaço)" : "Tocar (espaço)"; enabled: root.part !== null; onClicked: root.toggle() }
            IconButton { glyph: "\uED3C"; tip: "Voltar 10 segundos (←)"; enabled: root.part !== null; onClicked: root.skip(-10) }
            IconButton { glyph: "\uED3D"; tip: "Avançar 30 segundos (→)"; enabled: root.part !== null; onClicked: root.skip(30) }
            IconButton { glyph: "\uE892"; tip: "Evento anterior (B)"; enabled: root.events.length > 0; onClicked: root.toEvent(-1) }
            IconButton { glyph: "\uE893"; tip: "Próximo evento (N)"; enabled: root.events.length > 0; onClicked: root.toEvent(1) }
            IconButton { glyph: "\uE706"; tip: root.camera.brighten ? "Clarear: nível " + root.camera.brighten + " de 3 (L)" : "Clarear a imagem (L)"; active: root.camera.brighten > 0; onClicked: root.brighten() }
            IconButton { glyph: root.muted ? "\uE74F" : "\uE767"; tip: root.muted ? "Ligar som (M)" : "Desligar som (M)"; onClicked: root.muted = !root.muted }
            ActionButton {
                id: speed
                property real rate: 1
                primary: false
                leftPadding: 12; rightPadding: 12
                text: rate + "×"
                Accessible.name: "Velocidade " + rate
                onClicked: rate = rate >= 8 ? 1 : rate * 2
            }
            Text {
                Layout.fillWidth: true
                leftPadding: 8
                text: timeline.position >= 0 ? timeline.clock(timeline.position, true) : ""
                color: Theme.text
                font.pixelSize: 15
            }
            IconButton { glyph: "\uE8A3"; tip: "Aproximar a linha do tempo"; onClicked: timeline.show((timeline.position >= 0 ? timeline.position : 43200) - timeline.viewSpan / 4, timeline.viewSpan / 2) }
            IconButton { glyph: "\uE71F"; tip: "Afastar a linha do tempo"; onClicked: timeline.show(timeline.viewStart - timeline.viewSpan / 2, timeline.viewSpan * 2) }
            IconButton { glyph: "\uE838"; tip: "Abrir a pasta das gravações"; onClicked: root.backend.openRecordings() }
        }

        component Small: ActionButton { primary: false; topPadding: 6; bottomPadding: 6; leftPadding: 12; rightPadding: 12 }

        Flow {
            Layout.fillWidth: true
            Layout.leftMargin: 14; Layout.rightMargin: 14; Layout.topMargin: 4
            spacing: 8
            Small { text: "Marcar início (I)"; enabled: root.part !== null; opacity: enabled ? 1 : 0.4; onClicked: root.mark(false) }
            Small { text: "Marcar fim (O)"; enabled: root.part !== null; opacity: enabled ? 1 : 0.4; onClicked: root.mark(true) }
            Text {
                height: 32
                visible: root.markStart >= 0
                verticalAlignment: Text.AlignVCenter
                text: root.marked ? timeline.clock(root.markStart, true) + " a " + timeline.clock(root.markEnd, true) + " · " + root.length(root.markEnd - root.markStart)
                                  : "Início " + timeline.clock(root.markStart, true)
                color: Theme.text
                font.pixelSize: 13
            }
            Small {
                primary: true
                visible: root.marked
                enabled: !root.backend.exporting
                text: root.backend.exporting ? "Salvando…" : "Salvar trecho"
                onClicked: root.backend.saveClip(root.camera, root.day, root.markStart, root.markEnd)
            }
            Small {
                enabled: root.chosen.length > 0
                opacity: enabled ? 1 : 0.4
                text: root.chosenKept ? "Desproteger" : root.marked ? "Proteger trecho" : "Proteger esta parte"
                onClicked: root.keep()
            }
            Small { visible: root.markStart >= 0; text: "Limpar"; onClicked: root.unmark() }
        }

        Flow {
            Layout.fillWidth: true
            Layout.margins: 14
            Layout.topMargin: 8
            spacing: 8
            Small {
                text: "Gravar: " + recordMenu.options.find(o => o.value === root.camera.recordMode).text.toLowerCase()
                onClicked: recordMenu.popup()
                Choice {
                    id: recordMenu
                    options: [{ value: "off", text: "Desligado" }, { value: "always", text: "O tempo todo" },
                              { value: "motion", text: root.camera.soundOn ? "Só com movimento ou som alto" : "Só com movimento" }]
                    current: root.camera.recordMode
                    onPicked: value => root.backend.setRecordMode(root.camera, value)
                }
            }
            Small {
                text: "Limite: " + root.backend.limitGb + " GB"
                onClicked: limitMenu.popup()
                Choice {
                    id: limitMenu
                    options: root.backend.limits.map(gb => ({ value: gb, text: gb + " GB" }))
                    current: root.backend.limitGb
                    onPicked: value => root.backend.limitGb = value
                }
            }
            Text {
                height: 32
                verticalAlignment: Text.AlignVCenter
                text: root.backend.storageText + ". Ao encher, apaga as mais antigas."
                color: Theme.textSoft
                font.pixelSize: 13
            }
        }
    }
}
