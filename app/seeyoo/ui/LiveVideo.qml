import QtQuick
import QtMultimedia
import "."

// Imagem ao vivo de uma camera, sem controles; explica quando nao ha imagem
Item {
    id: root

    required property var camera
    property int textSize: 15

    VideoOutput {
        id: output
        anchors.fill: parent
        orientation: root.camera.rotation
        opacity: root.camera.status === "live" ? 1 : 0.35
        layer.enabled: root.camera.brighten > 0
        layer.effect: Brighten { level: root.camera.brighten }
        Component.onCompleted: root.camera.setSink(output.videoSink)
    }
    Text {
        anchors.centerIn: parent
        width: parent.width - 32
        horizontalAlignment: Text.AlignHCenter
        wrapMode: Text.Wrap
        visible: root.camera.status !== "live"
        text: Theme.statusTitle(root.camera.status)
        color: Theme.videoText
        font.pixelSize: root.textSize
    }
}
