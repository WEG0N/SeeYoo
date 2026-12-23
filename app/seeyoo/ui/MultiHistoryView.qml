import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import QtMultimedia
import "."
import "days.js" as Days

// Gravacoes de varias cameras no mesmo instante. Um relogio so (`now`) manda;
// cada camera corre atras dele.
FocusScope {
    id: root

    required property var backend
    readonly property int most: 9
    readonly property var cameras: backend.cameras.slice(0, most)
    readonly property int columns: Math.max(1, Math.ceil(Math.sqrt(cameras.length)))
    readonly property int rows: Math.max(1, Math.ceil(cameras.length / columns))
    property var days: []
    property string day: Days.today()
    property var lanes: []       // uma por camera: name, parts, events
    property real now: -1        // segundo do dia
    property bool playing: false
    property real rate: 1
    property bool holding: false  // alguma camera ainda esta abrindo o trecho

    signal back()

    // o motor do Qt nao tem flatMap
    function gather(pick) { return [].concat(...lanes.map(pick)) }
    function refresh(checkFiles) {
        const all = {}
        cameras.forEach(c => backend.recordedDays(c).forEach(d => all[d] = true))
        days = Object.keys(all).sort()
        lanes = cameras.map(c => ({ name: c.name, parts: backend.recordedParts(c, day, checkFiles), events: backend.recordedEvents(c, day) }))
    }
    function openDay(text) {
        playing = false
        day = text
        refresh(true)
        const parts = gather(l => l.parts)
        if (!parts.length) { now = -1; timeline.show(0, 86400); return }
        const first = Math.min(...parts.map(p => p.start)), last = Math.max(...parts.map(p => p.end))
        const span = Math.max(3600, (last - first) * 1.1)
        timeline.show(first - span * 0.05, span)
        now = Math.max(first, last - 30)
        sync(true)
    }
    function otherDay(step) {
        const next = Days.near(days, day, step)
        if (next) openDay(next)
    }
    function covered(second) { return lanes.some(l => l.parts.some(p => p.start <= second && p.end > second)) }
    function nextStart(second) {
        const later = gather(l => l.parts).map(p => p.start).filter(s => s > second)
        return later.length ? Math.min(...later) : -1
    }
    function seek(second) {
        if (!lanes.some(l => l.parts.length)) return
        second = Math.max(0, Math.min(86399, second))
        if (!covered(second)) {
            const next = nextStart(second)
            if (next < 0) return
            second = next
        }
        now = second
        sync(true)
    }
    function toEvent(step) {
        const at = now + 3
        const list = gather(l => l.events.filter(e => l.parts.some(p => p.start <= e.start && p.end > e.start)))
                          .map(e => e.start).filter(s => step > 0 ? s > at + 1 : s < at - 4)
        if (list.length) seek(Math.max(0, (step > 0 ? Math.min(...list) : Math.max(...list)) - 3))
    }
    function toggle() {
        if (now < 0) return
        playing = !playing
        sync(false)
    }
    function panePositions() {
        const list = []
        for (let i = 0; i < panes.count; i++) list.push(panes.itemAt(i).part ? panes.itemAt(i).seconds / 1000 : -1)
        return list
    }
    function sync(jump) {
        for (let i = 0; i < panes.count; i++) if (panes.itemAt(i)) panes.itemAt(i).follow(jump)
    }

    focus: true
    Component.onCompleted: { refresh(false); openDay(days.length ? days[days.length - 1] : Days.today()); forceActiveFocus() }
    Connections {
        target: root.backend
        function onHistoryChanged() { root.refresh(false) }
    }

    Shortcut { sequence: "Space"; onActivated: root.toggle() }
    Shortcut { sequence: "Left"; onActivated: root.seek(root.now - 10) }
    Shortcut { sequence: "Right"; onActivated: root.seek(root.now + 30) }
    Shortcut { sequence: "N"; onActivated: root.toEvent(1) }
    Shortcut { sequence: "B"; onActivated: root.toEvent(-1) }
    Shortcut { sequence: "Backspace"; onActivated: root.back() }

    Timer {
        property real before: 0
        property real waited: 0
        interval: 100
        repeat: true
        running: root.playing
        onRunningChanged: { before = Date.now(); waited = 0 }
        onTriggered: {
            const passed = Math.min(1, (Date.now() - before) / 1000)
            before = Date.now()
            // espera quem esta abrindo, mas uma camera travada nao segura as outras
            waited = root.holding ? waited + passed : 0
            if (root.holding && waited < 3) { root.sync(false); return }
            const next = root.now + passed * root.rate
            if (root.covered(next)) root.now = next
            else {
                const start = root.nextStart(root.now)
                if (start < 0) { root.playing = false; root.sync(false); return }
                root.now = start
            }
            root.sync(false)
        }
    }

    component Pane: Rectangle {
        id: pane
        required property var modelData
        required property int index
        readonly property var lane: root.lanes[index] ?? { name: "", parts: [], events: [] }
        readonly property var event: lane.events.find(e => e.start <= root.now && Math.max(e.end, e.start + 2) >= root.now) ?? null
        property var part: null
        property real pending: -1     // segundo do trecho para onde ir quando abrir
        property bool broken: false
        property bool landing: false  // pausada: espera o quadro certo aparecer antes de parar
        readonly property alias seconds: player.position

        function follow(jump) {
            const now = root.now
            const next = now < 0 ? null : lane.parts.find(p => p.start <= now && p.end > now) ?? null
            if (!next) {
                if (part) { part = null; pending = -1; landing = false; player.stop(); player.source = "" }
            } else {
                const at = now - next.start
                const same = part && String(part.url) === String(next.url)
                // o trecho ainda gravando cresceu depois de aberto
                const grew = same && pending < 0 && player.duration > 0 && at * 1000 > player.duration && next.end > part.end + 1
                if (!same || grew) {
                    part = next; pending = at; broken = false; landing = true
                    player.source = ""
                    player.source = next.url
                    player.play()     // o Qt so aceita a posicao depois de comecar
                } else if (broken) {
                    return
                } else if (pending >= 0) {
                    pending = at
                } else {
                    if (jump || Math.abs(player.position / 1000 - at) > 0.6 + 0.4 * root.rate) player.position = at * 1000
                    if (root.playing && player.playbackState !== MediaPlayer.PlayingState) player.play()
                    else if (!root.playing && !landing && player.playbackState === MediaPlayer.PlayingState) player.pause()
                }
            }
            root.holding = root.lanes.some((l, i) => { const p = panes.itemAt(i); return p && p.pending >= 0 && !p.broken })
        }

        color: "#000000"
        MediaPlayer {
            id: player
            videoOutput: output
            playbackRate: root.rate
            onMediaStatusChanged: {
                if (mediaStatus === MediaPlayer.BufferedMedia && pane.pending >= 0) {
                    position = Math.min(pane.pending * 1000, Math.max(0, duration - 200))
                    pane.pending = -1
                }
            }
            onErrorOccurred: { pane.broken = true; pane.pending = -1 }
        }
        VideoOutput {
            id: output
            anchors.fill: parent
            orientation: pane.modelData.rotation
            visible: pane.part !== null
            Connections {
                target: output.videoSink
                enabled: pane.landing && pane.pending < 0
                function onVideoFrameChanged(frame) {
                    if (pane.part && Math.abs(player.position / 1000 - (root.now - pane.part.start)) > 1.5) return
                    pane.landing = false
                    if (!root.playing) player.pause()
                }
            }
            layer.enabled: pane.modelData.brighten > 0
            layer.effect: Brighten { level: pane.modelData.brighten }
        }
        Text {
            anchors.centerIn: parent
            width: parent.width - 24
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.Wrap
            visible: pane.part === null || pane.broken
            text: pane.broken ? "Não consegui abrir este trecho" : "Sem gravação nesta hora"
            color: Theme.videoSoft
            font.pixelSize: 14
        }
        Rectangle {
            anchors.fill: parent
            color: "transparent"
            border.width: open.hovered || open.visualFocus ? 2 : pane.event ? 3 : 0
            border.color: open.hovered || open.visualFocus ? Theme.focus : pane.event ? Theme.eventColor(pane.event.kind) : "transparent"
        }
        Rectangle {
            x: 8; y: 8
            width: Math.min(title.implicitWidth + 20, parent.width - 16); height: 28
            radius: 8
            color: Theme.videoBar
            Text {
                id: title
                anchors.centerIn: parent
                width: Math.min(implicitWidth, parent.width - 20)
                elide: Text.ElideRight
                text: pane.modelData.name
                textFormat: Text.PlainText
                color: Theme.videoText
                font.pixelSize: 13
            }
        }
        AbstractButton {
            id: open
            anchors.fill: parent
            focusPolicy: Qt.TabFocus
            Accessible.name: "Abrir só " + pane.modelData.name
            ToolTip.text: "Abrir só esta câmera, com som"
            ToolTip.visible: hovered
            ToolTip.delay: 700
            onClicked: root.backend.openMoment(pane.modelData, root.day, Math.max(0, root.now))
        }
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
                text: "Gravações de todas" + (root.backend.cameras.length > root.most ? " · as " + root.most + " primeiras" : "")
                elide: Text.ElideRight
                color: Theme.text
                font.pixelSize: 17
                font.weight: Font.Medium
            }
            IconButton { glyph: "\uE76B"; tip: "Dia anterior"; enabled: Days.near(root.days, root.day, -1) !== ""; onClicked: root.otherDay(-1) }
            Text {
                Layout.preferredWidth: 90
                horizontalAlignment: Text.AlignHCenter
                text: Days.title(root.day)
                color: Theme.text
                font.pixelSize: 15
            }
            IconButton { glyph: "\uE76C"; tip: "Próximo dia"; enabled: Days.near(root.days, root.day, 1) !== ""; onClicked: root.otherDay(1) }
        }

        Grid {
            id: grid
            Layout.fillWidth: true
            Layout.fillHeight: true
            columns: root.columns
            spacing: 4
            Repeater {
                id: panes
                model: root.cameras
                Pane {
                    width: (grid.width - (root.columns - 1) * grid.spacing) / root.columns
                    height: (grid.height - (root.rows - 1) * grid.spacing) / root.rows
                }
            }
        }

        Timeline {
            id: timeline
            Layout.fillWidth: true
            Layout.leftMargin: 16; Layout.rightMargin: 16; Layout.topMargin: 10
            lanes: root.lanes
            position: root.now
            onSeek: second => root.seek(second)
        }

        RowLayout {
            Layout.fillWidth: true
            Layout.margins: 12
            Layout.topMargin: 4
            spacing: 4
            IconButton { glyph: root.playing ? "\uE769" : "\uE768"; tip: root.playing ? "Pausar (espaço)" : "Tocar (espaço)"; enabled: root.now >= 0; onClicked: root.toggle() }
            IconButton { glyph: "\uED3C"; tip: "Voltar 10 segundos (←)"; enabled: root.now >= 0; onClicked: root.seek(root.now - 10) }
            IconButton { glyph: "\uED3D"; tip: "Avançar 30 segundos (→)"; enabled: root.now >= 0; onClicked: root.seek(root.now + 30) }
            IconButton { glyph: "\uE892"; tip: "Evento anterior (B)"; enabled: root.lanes.some(l => l.events.length); onClicked: root.toEvent(-1) }
            IconButton { glyph: "\uE893"; tip: "Próximo evento (N)"; enabled: root.lanes.some(l => l.events.length); onClicked: root.toEvent(1) }
            ActionButton {
                primary: false
                leftPadding: 12; rightPadding: 12
                text: root.rate + "×"
                Accessible.name: "Velocidade " + root.rate
                onClicked: root.rate = root.rate >= 4 ? 1 : root.rate * 2
            }
            Text {
                Layout.fillWidth: true
                leftPadding: 8
                text: root.now >= 0 ? timeline.clock(root.now, true) : "Nada gravado neste dia"
                color: Theme.text
                font.pixelSize: 15
            }
            IconButton { glyph: "\uE8A3"; tip: "Aproximar a linha do tempo"; onClicked: timeline.show((root.now >= 0 ? root.now : 43200) - timeline.viewSpan / 4, timeline.viewSpan / 2) }
            IconButton { glyph: "\uE71F"; tip: "Afastar a linha do tempo"; onClicked: timeline.show(timeline.viewStart - timeline.viewSpan / 2, timeline.viewSpan * 2) }
        }
    }
}
