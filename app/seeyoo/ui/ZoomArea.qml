import QtQuick
import "."

// Video com zoom: a roda aproxima onde esta o mouse e arrastar anda pela imagem
Item {
    id: root

    property real zoom: 1
    property int brighten: 0
    property bool enhance: false
    default property alias content: video.data
    property bool gliding: false  // so os botoes deslizam; a roda responde na hora
    signal used()

    function limit(x, y, scale) {
        const mx = width * (scale - 1) / 2, my = height * (scale - 1) / 2
        return Qt.point(Math.max(-mx, Math.min(mx, x)), Math.max(-my, Math.min(my, y)))
    }
    function setZoom(value, at) {
        const next = Math.max(1, Math.min(5, value)), k = next / zoom
        // o ponto embaixo do mouse continua embaixo do mouse
        const dx = at ? at.x - width / 2 : 0, dy = at ? at.y - height / 2 : 0
        const place = limit(dx - (dx - video.x) * k, dy - (dy - video.y) * k, next)
        gliding = !at
        zoom = next
        video.x = place.x
        video.y = place.y
        gliding = false
        used()
    }
    function settle() {
        const place = limit(video.x, video.y, zoom)
        video.x = place.x
        video.y = place.y
    }

    clip: true
    onWidthChanged: resized.restart()
    onHeightChanged: resized.restart()
    Timer { id: resized; interval: 0; onTriggered: root.settle() }

    WheelHandler {
        onWheel: event => root.setZoom(root.zoom * (event.angleDelta.y > 0 ? 1.2 : 1 / 1.2), point.position)
    }
    DragHandler {
        target: video
        enabled: root.zoom > 1
        onActiveChanged: if (!active) root.settle()
    }

    Item {
        anchors.fill: parent
        layer.enabled: root.brighten > 0 || root.enhance
        layer.effect: Brighten { level: root.brighten; sharpen: root.enhance; spread: Math.max(1, root.zoom * 0.7) }
        Item {
            id: video
            width: root.width
            height: root.height
            scale: root.zoom
            Behavior on scale { enabled: root.gliding; NumberAnimation { duration: 140; easing.type: Easing.OutCubic } }
            Behavior on x { enabled: root.gliding; NumberAnimation { duration: 140; easing.type: Easing.OutCubic } }
            Behavior on y { enabled: root.gliding; NumberAnimation { duration: 140; easing.type: Easing.OutCubic } }
        }
    }
}
