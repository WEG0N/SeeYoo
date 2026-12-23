import QtQuick
import "."

// Para imagem, som e gravacao de todas as cameras por um tempo
IconButton {
    id: root

    required property var backend

    glyph: "\uED1A"
    active: backend.privacy
    activeColor: Theme.warning
    tip: backend.privacy ? "Sair do modo privacidade" : "Modo privacidade"
    onClicked: backend.privacy ? backend.setPrivacy(0) : menu.popup(root, 0, root.height + 4)

    Choice {
        id: menu
        options: [{ value: 15, text: "Por 15 minutos" }, { value: 60, text: "Por 1 hora" },
                  { value: -1, text: "Até eu desligar" }]
        onPicked: value => root.backend.setPrivacy(value)
    }
}
