import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import "."

// O que cada camera vigia e como avisa
Popup {
    id: root

    required property var backend
    property var camera: null
    property string page: "motion"
    property string level: "media"
    property string soundLevel: "media"
    property string chime: "windows"
    property var days: []        // segunda a domingo
    property var cells: []       // true = ignorada, linha por linha
    property int columns: 16
    property int rows: 9
    property string image: ""
    property var line: []          // x0, y0, x1, y1 de 0 a 1
    property var pets: []          // [{ name, box }]
    property int loiter: 5
    property string smartProblem: ""
    property bool canFollow: false
    readonly property var boards: ({ line: linePaint, pet: petPaint })
    property string error: ""
    readonly property int turn: camera ? camera.rotation : 0
    readonly property bool watching: motionOn.checked || soundOn.checked || tamperOn.checked

    function openFor(cam) {
        const d = backend.alertData(cam)
        camera = cam
        motionOn.checked = d.motion; soundOn.checked = d.sound; tamperOn.checked = d.tamper
        alertOn.checked = d.alert; scheduled.checked = d.from !== ""
        level = d.level; soundLevel = d.soundLevel; chime = d.chime; days = d.days
        from.text = d.from || "22:00"; to.text = d.to || "06:00"
        smartOn.checked = d.smart; smartProblem = d.smartProblem
        personOn.checked = d.smartAlerts.includes("person"); animalOn.checked = d.smartAlerts.includes("animal")
        vehicleOn.checked = d.smartAlerts.includes("vehicle"); otherOn.checked = d.smartAlerts.includes("other")
        loiterOn.checked = d.loiter > 0; loiter = d.loiter || 5
        lineOn.checked = d.line.length === 4; line = d.line.length === 4 ? d.line : [0.5, 0.25, 0.5, 0.85]
        oneWay.checked = d.lineOneWay; lineAll.checked = d.lineAll
        canFollow = d.canFollow; followPerson.checked = d.follow.includes("person"); followAnimal.checked = d.follow.includes("animal")
        pets = d.pets; petAlert.checked = d.petAlert
        columns = d.columns; rows = d.rows; cells = d.cells; image = d.image
        error = ""; page = "motion"
        open()
        motionOn.forceActiveFocus()
    }
    function submit() {
        error = backend.setAlerts(camera, {
            motion: motionOn.checked, sound: soundOn.checked, tamper: tamperOn.checked,
            smart: smartOn.checked, line: lineOn.checked ? line : [], lineOneWay: oneWay.checked, lineAll: lineAll.checked,
            smartAlerts: [["person", personOn], ["animal", animalOn], ["vehicle", vehicleOn], ["other", otherOn]].filter(p => p[1].checked).map(p => p[0]),
            follow: [["person", followPerson], ["animal", followAnimal]].filter(p => p[1].checked).map(p => p[0]),
            loiter: loiterOn.checked ? loiter : 0, pets: pets, petAlert: petAlert.checked,
            alert: alertOn.checked, level: level, soundLevel: soundLevel, chime: chime, cells: cells,
            from: scheduled.checked ? from.text : "", to: scheduled.checked ? to.text : "", days: days })
        if (error === "") close()
        else page = "alerts"
    }

    parent: Overlay.overlay
    anchors.centerIn: parent
    width: Math.min(620, (parent ? parent.width : 668) - 48)
    height: Math.min(implicitHeight, (parent ? parent.height : 700) - 32)
    modal: true
    focus: true
    padding: 0
    Overlay.modal: Rectangle { color: "#B0000000" }
    background: Rectangle { radius: 16; color: Theme.surface }
    enter: Transition { NumberAnimation { property: "opacity"; from: 0; to: 1; duration: Theme.fade } }
    exit: Transition { NumberAnimation { property: "opacity"; from: 1; to: 0; duration: Theme.fade } }

    component Note: Text {
        Layout.fillWidth: true
        wrapMode: Text.Wrap
        color: Theme.textSoft
        font.pixelSize: 13
    }
    component Levels: RowLayout {
        id: levels
        property string current
        signal picked(string value)
        spacing: 8
        opacity: enabled ? 1 : 0.5
        Text { text: "Sensibilidade"; color: Theme.text; font.pixelSize: 14 }
        Repeater {
            model: [["baixa", "Baixa"], ["media", "Média"], ["alta", "Alta"]]
            ActionButton {
                required property var modelData
                topPadding: 6; bottomPadding: 6
                text: modelData[1]
                primary: levels.current === modelData[0]
                onClicked: levels.picked(modelData[0])
            }
        }
    }
    component Page: ColumnLayout {
        property string name
        visible: root.page === name
        Layout.fillWidth: true
        spacing: 12
    }

    // titulo, abas e botoes ficam parados; so o miolo rola quando a janela e pequena
    contentItem: ColumnLayout {
        spacing: 12

        ColumnLayout {
            Layout.margins: 24
            Layout.bottomMargin: 0
            spacing: 12
            Text {
                Layout.fillWidth: true
                text: "Avisos · " + (root.camera ? root.camera.name : "")
                textFormat: Text.PlainText
                elide: Text.ElideRight
                color: Theme.text
                font.pixelSize: 20
                font.weight: Font.Medium
            }
            Flow {
                Layout.fillWidth: true
                spacing: 8
                Repeater {
                    model: [["motion", "Movimento"], ["smart", "Quem é"], ["line", "Linha"], ["pet", "Pet"], ["sound", "Som"], ["tamper", "Tapada"], ["alerts", "Como avisar"]]
                    ActionButton {
                        required property var modelData
                        topPadding: 7; bottomPadding: 7; leftPadding: 11; rightPadding: 11
                        text: modelData[1]
                        primary: root.page === modelData[0]
                        onClicked: root.page = modelData[0]
                    }
                }
            }
        }
        Flickable {
            id: flick
            Layout.fillWidth: true
            Layout.fillHeight: true
            implicitHeight: Math.max(motionPage.implicitHeight, linePage.implicitHeight)  // a aba maior: a janela nao muda de tamanho
            contentHeight: form.implicitHeight
            clip: true
            interactive: !paint.pressed && !linePaint.pressed && !petPaint.pressed
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: ScrollBar { }
            Connections { target: root; function onPageChanged() { flick.contentY = 0 } }

            ColumnLayout {
                id: form
                x: 24
                width: flick.width - 48
                spacing: 12

            Page {
                id: motionPage
                name: "motion"
                Check { id: motionOn; text: "Detectar movimento"; onToggled: if (!checked) smartOn.checked = false }
                Levels { enabled: motionOn.checked; current: root.level; onPicked: value => root.level = value }
                Note { text: "Pinte com o mouse o que deve ser ignorado, como TV, cortina ou árvore." }
                SceneBoard {
                    Layout.alignment: Qt.AlignHCenter
                    room: form.width; image: root.image; turn: root.turn
                    Repeater {
                        model: root.columns * root.rows
                        Rectangle {
                            required property int index
                            readonly property bool ignored: root.cells[index] === true
                            x: index % root.columns * width
                            y: Math.floor(index / root.columns) * height
                            width: parent.width / root.columns
                            height: parent.height / root.rows
                            color: ignored ? "#B0E5484D" : "transparent"
                            border.width: 1
                            border.color: "#40FFFFFF"
                        }
                    }
                    MouseArea {
                        id: paint
                        property bool ignoring: true
                        anchors.fill: parent
                        cursorShape: Qt.CrossCursor
                        preventStealing: true
                        Accessible.name: "Áreas ignoradas"
                        function at(mouse) {
                            const c = Math.floor(mouse.x / width * root.columns)
                            const r = Math.floor(mouse.y / height * root.rows)
                            return c < 0 || r < 0 || c >= root.columns || r >= root.rows ? -1 : r * root.columns + c
                        }
                        function put(i) {
                            if (i < 0 || root.cells[i] === ignoring) return
                            const next = root.cells.slice()
                            next[i] = ignoring
                            root.cells = next
                        }
                        onPressed: mouse => { const i = at(mouse); ignoring = root.cells[i] !== true; put(i) }
                        onPositionChanged: mouse => { if (pressed) put(at(mouse)) }
                    }
                }
                ActionButton {
                    primary: false
                    topPadding: 6; bottomPadding: 6
                    visible: root.cells.some(c => c)
                    text: "Limpar áreas"
                    onClicked: root.cells = root.cells.map(() => false)
                }
            }

            Page {
                name: "smart"
                Check {
                    id: smartOn
                    text: "Reconhecer pessoa, animal e veículo"
                    enabled: root.smartProblem === ""
                    onToggled: if (checked) motionOn.checked = true
                }
                Note { visible: root.smartProblem !== ""; color: Theme.danger; text: "Não funciona agora: " + root.smartProblem }
                Note { text: "Roda neste computador; nenhuma imagem sai daqui. Olha só quando algo se mexe. Não sabe quem é a pessoa." }
                Text { text: "Avisar quando for"; color: Theme.text; font.pixelSize: 14; opacity: smartOn.checked ? 1 : 0.5 }
                Flow {
                    Layout.fillWidth: true
                    enabled: smartOn.checked
                    opacity: enabled ? 1 : 0.5
                    spacing: 12
                    Check { id: personOn; text: "Pessoa" }
                    Check { id: animalOn; text: "Animal" }
                    Check { id: vehicleOn; text: "Veículo" }
                    Check { id: otherOn; text: "Outro movimento" }
                }
                Flow {
                    Layout.fillWidth: true
                    enabled: smartOn.checked
                    opacity: enabled ? 1 : 0.5
                    spacing: 8
                    Check { id: loiterOn; text: "Avisar se uma pessoa ficar parada por" }
                    ActionButton {
                        primary: false
                        topPadding: 6; bottomPadding: 6
                        enabled: loiterOn.checked
                        text: root.loiter + " min"
                        onClicked: loiterMenu.popup()
                        Choice {
                            id: loiterMenu
                            options: [1, 2, 5, 10, 30].map(m => ({ value: m, text: m + " min" }))
                            current: root.loiter
                            onPicked: value => root.loiter = value
                        }
                    }
                }
                Flow {
                    Layout.fillWidth: true
                    visible: root.canFollow
                    enabled: smartOn.checked
                    opacity: enabled ? 1 : 0.5
                    spacing: 12
                    Text { height: followPerson.height; verticalAlignment: Text.AlignVCenter; text: "Girar a câmera para seguir"; color: Theme.text; font.pixelSize: 14 }
                    Check { id: followPerson; text: "Pessoa" }
                    Check { id: followAnimal; text: "Animal" }
                }
                Note { visible: root.canFollow && (followPerson.checked || followAnimal.checked); text: "A câmera gira devagar: acompanha quem fica, não quem só passa. Sem ver ninguém por 30 segundos, volta para onde estava. Enquanto está virada, linha, áreas ignoradas e área do pet ficam fora do lugar." }
                Note { text: "Pessoa parada: serve para quem ficou muito tempo no mesmo lugar, até sentado ou dormindo." }
            }

            Page {
                id: linePage
                name: "line"
                Check { id: lineOn; text: "Avisar quando alguém cruzar a linha"; onToggled: if (checked) { smartOn.checked = true; motionOn.checked = true } }
                Note { text: "Arraste as pontas. Conta o pé da pessoa: ponha a linha no chão, onde dá para vê-la dos dois lados." }
                SceneBoard {
                    id: lineBoard
                    Layout.alignment: Qt.AlignHCenter
                    room: form.width; image: root.image; turn: root.turn
                    opacity: lineOn.checked ? 1 : 0.5
                    Item {
                        id: drawn
                        anchors.fill: parent
                        readonly property real ax: (root.line[0] ?? 0) * width
                        readonly property real ay: (root.line[1] ?? 0) * height
                        readonly property real bx: (root.line[2] ?? 0) * width
                        readonly property real by: (root.line[3] ?? 0) * height
                        readonly property real angle: Math.atan2(by - ay, bx - ax)
                        Rectangle {
                            x: drawn.ax; y: drawn.ay - 2
                            width: Math.hypot(drawn.bx - drawn.ax, drawn.by - drawn.ay); height: 4; radius: 2
                            transformOrigin: Item.Left
                            rotation: drawn.angle * 180 / Math.PI
                            color: Theme.accent
                        }
                        Repeater {
                            model: [[drawn.ax, drawn.ay], [drawn.bx, drawn.by]]
                            Rectangle { required property var modelData; x: modelData[0] - 9; y: modelData[1] - 9; width: 18; height: 18; radius: 9; color: Theme.accent; border.width: 2; border.color: "white" }
                        }
                        Repeater {
                            model: oneWay.checked ? [1] : [1, -1]
                            Rectangle {
                                required property int modelData
                                readonly property real normal: drawn.angle + Math.PI / 2 * modelData
                                x: (drawn.ax + drawn.bx) / 2 + Math.cos(normal) * 20 - 12
                                y: (drawn.ay + drawn.by) / 2 + Math.sin(normal) * 20 - 12
                                width: 24; height: 24; radius: 12
                                color: Theme.videoBar
                                Text { anchors.centerIn: parent; rotation: parent.normal * 180 / Math.PI; text: "\uE72A"; font.family: Theme.iconFont; font.pixelSize: 13; color: Theme.accent }
                            }
                        }
                    }
                    MouseArea {
                        id: linePaint
                        property int end: 0
                        anchors.fill: parent
                        enabled: lineOn.checked
                        cursorShape: Qt.CrossCursor
                        preventStealing: true
                        Accessible.name: "Linha virtual"
                        function put(mouse) {
                            const next = root.line.slice()
                            next[end] = Math.min(1, Math.max(0, mouse.x / width))
                            next[end + 1] = Math.min(1, Math.max(0, mouse.y / height))
                            root.line = next
                        }
                        onPressed: mouse => {
                            end = Math.hypot(mouse.x - drawn.ax, mouse.y - drawn.ay) <= Math.hypot(mouse.x - drawn.bx, mouse.y - drawn.by) ? 0 : 2
                            put(mouse)
                        }
                        onPositionChanged: mouse => { if (pressed) put(mouse) }
                    }
                }
                Flow {
                    Layout.fillWidth: true
                    enabled: lineOn.checked
                    opacity: enabled ? 1 : 0.5
                    spacing: 12
                    Check { id: oneWay; text: "Só no sentido da seta" }
                    ActionButton { primary: false; visible: oneWay.checked; topPadding: 6; bottomPadding: 6; text: "Inverter seta"; onClicked: root.line = [root.line[2], root.line[3], root.line[0], root.line[1]] }
                    Check { id: lineAll; text: "Animal e veículo também" }
                }
            }

            Page {
                name: "pet"
                Note { text: root.pets.length >= 4 ? "Já são 4 áreas, o máximo." : "Desenhe com o mouse uma área em volta do pote ou da caminha. O SeeYoo conta as visitas e guarda a hora." }
                SceneBoard {
                    Layout.alignment: Qt.AlignHCenter
                    room: form.width; image: root.image; turn: root.turn
                    Repeater {
                        model: root.pets
                        Rectangle {
                            required property var modelData
                            x: modelData.box[0] * parent.width; y: modelData.box[1] * parent.height
                            width: (modelData.box[2] - modelData.box[0]) * parent.width
                            height: (modelData.box[3] - modelData.box[1]) * parent.height
                            color: "#305DCAA5"; border.width: 2; border.color: Theme.accent
                            Text { anchors.centerIn: parent; rotation: -root.turn; text: modelData.name; textFormat: Text.PlainText; color: "white"; style: Text.Outline; styleColor: "black"; font.pixelSize: 13; font.weight: Font.Medium }
                        }
                    }
                    Rectangle {
                        visible: petPaint.pressed
                        x: Math.min(petPaint.x0, petPaint.x1); y: Math.min(petPaint.y0, petPaint.y1)
                        width: Math.abs(petPaint.x1 - petPaint.x0); height: Math.abs(petPaint.y1 - petPaint.y0)
                        color: "#305DCAA5"; border.width: 2; border.color: "white"
                    }
                    MouseArea {
                        id: petPaint
                        property real x0: 0
                        property real y0: 0
                        property real x1: 0
                        property real y1: 0
                        anchors.fill: parent
                        enabled: root.pets.length < 4
                        cursorShape: Qt.CrossCursor
                        preventStealing: true
                        Accessible.name: "Áreas do pet"
                        onPressed: mouse => { x0 = x1 = mouse.x; y0 = y1 = mouse.y }
                        onPositionChanged: mouse => { x1 = Math.min(width, Math.max(0, mouse.x)); y1 = Math.min(height, Math.max(0, mouse.y)) }
                        onReleased: {
                            const box = [Math.min(x0, x1) / width, Math.min(y0, y1) / height, Math.max(x0, x1) / width, Math.max(y0, y1) / height]
                            if (box[2] - box[0] < 0.03 || box[3] - box[1] < 0.03) return
                            const free = ["Pote", "Caminha", "Área 3", "Área 4"].find(n => !root.pets.some(p => p.name === n))
                            root.pets = root.pets.concat([{ name: free ?? "Área", box: box }])
                            smartOn.checked = true; motionOn.checked = true
                        }
                    }
                }
                Repeater {
                    model: root.pets.length
                    RowLayout {
                        id: petRow
                        required property int index
                        Layout.fillWidth: true
                        spacing: 8
                        Field {
                            label: "Nome da área " + (petRow.index + 1)
                            text: root.pets[petRow.index]?.name ?? ""
                            // muda o nome sem refazer a lista: o campo nao perde o cursor
                            onEdited: { root.pets[petRow.index].name = text }
                            onAccepted: root.submit()
                        }
                        IconButton { Layout.alignment: Qt.AlignBottom; glyph: "\uE74D"; tip: "Tirar esta área"; onClicked: root.pets = root.pets.filter((p, i) => i !== petRow.index) }
                    }
                }
                Check { id: petAlert; visible: root.pets.length > 0; text: "Avisar no Windows a cada visita" }
                Note { text: "As visitas aparecem na lista de eventos (E). Conta qualquer animal: não diferencia um do outro." }
            }

            Page {
                name: "sound"
                Check { id: soundOn; text: "Detectar som alto" }
                Levels { enabled: soundOn.checked; current: root.soundLevel; onPicked: value => root.soundLevel = value }
                Note { text: "Compara com o barulho normal do ambiente. Pega latido, batida, grito ou vidro quebrando, mas não sabe dizer qual foi." }
                Note { text: "Funciona mesmo com o som da câmera desligado no SeeYoo." }
            }

            Page {
                name: "tamper"
                Check { id: tamperOn; text: "Avisar se a câmera for tapada ou virada" }
                Note { text: "Avisa depois de 8 segundos. Mover a câmera pelo SeeYoo não conta; por outro aplicativo, conta." }
                Note { text: "Se o lugar ficar totalmente escuro e a câmera não tiver visão noturna, o aviso também aparece." }
            }

            Page {
                name: "alerts"
                Check { id: alertOn; text: "Avisar no Windows" }
                Note { text: "Vale para tudo que esta câmera vigia. Desligado, os eventos continuam na lista e na linha do tempo." }
                Check { id: scheduled; text: "Só em um horário"; enabled: alertOn.checked; opacity: enabled ? 1 : 0.5 }
                RowLayout {
                    visible: scheduled.checked && alertOn.checked
                    spacing: 12
                    Field { id: from; label: "Das"; placeholder: "22:00"; Layout.preferredWidth: 90; Layout.fillWidth: false; onEdited: root.error = ""; onAccepted: root.submit() }
                    Field { id: to; label: "Até"; placeholder: "06:00"; Layout.preferredWidth: 90; Layout.fillWidth: false; onEdited: root.error = ""; onAccepted: root.submit() }
                }
                Flow {
                    Layout.fillWidth: true
                    visible: scheduled.checked && alertOn.checked
                    spacing: 6
                    Repeater {
                        model: ["Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"]
                        ActionButton {
                            required property string modelData
                            required property int index
                            topPadding: 6; bottomPadding: 6; leftPadding: 10; rightPadding: 10
                            text: modelData
                            primary: root.days[index] === true
                            Accessible.checked: primary
                            onClicked: { const next = root.days.slice(); next[index] = !next[index]; root.days = next }
                        }
                    }
                }
                Note { visible: scheduled.checked && alertOn.checked; text: "Câmera tapada avisa a qualquer hora. Se passar da meia-noite, conta o dia em que começou." }
                RowLayout {
                    enabled: alertOn.checked
                    opacity: enabled ? 1 : 0.5
                    spacing: 8
                    Text { text: "Som do aviso"; color: Theme.text; font.pixelSize: 14 }
                    ActionButton {
                        primary: false
                        topPadding: 6; bottomPadding: 6
                        text: (root.backend.chimes.find(c => c.value === root.chime) ?? { text: "" }).text
                        onClicked: chimeMenu.popup()
                        Choice {
                            id: chimeMenu
                            options: root.backend.chimes
                            current: root.chime
                            onPicked: value => { root.chime = value; root.backend.playChime(value) }
                        }
                    }
                    IconButton { glyph: "\uE768"; tip: "Ouvir"; enabled: root.chime !== "mudo"; onClicked: root.backend.playChime(root.chime) }
                }
            }
            }
        }
        ColumnLayout {
            Layout.margins: 24
            Layout.topMargin: 0
            spacing: 8
            Text {
                Layout.fillWidth: true
                visible: text !== ""
                text: root.error !== "" ? root.error
                    : root.watching && !alertOn.checked ? "Os avisos no Windows estão desligados em “Como avisar”." : ""
                wrapMode: Text.Wrap
                color: root.error !== "" ? Theme.danger : Theme.textSoft
                font.pixelSize: 13
                Accessible.role: Accessible.AlertMessage
            }
            Flow {
                Layout.fillWidth: true
                spacing: 8
                ActionButton { text: "Salvar"; onClicked: root.submit() }
                ActionButton { primary: false; text: "Cancelar"; onClicked: root.close() }
            }
        }
    }
}
