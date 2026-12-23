pragma Singleton
import QtQuick

QtObject {
    property string mode: "system"
    readonly property bool dark: mode === "dark"
        || (mode === "system" && Application.styleHints.colorScheme !== Qt.ColorScheme.Light)

    readonly property color background: dark ? "#101418" : "#F3F5F6"
    readonly property color surface: dark ? "#1C2329" : "#FFFFFF"
    readonly property color field: dark ? "#151B20" : "#F3F5F6"
    readonly property color line: dark ? "#3A464F" : "#C5CED3"
    readonly property color hover: dark ? "#2A333A" : "#E3E9EC"
    readonly property color pressed: dark ? "#3A464F" : "#D2DADF"
    readonly property color text: dark ? "#EEF2F4" : "#161C20"
    readonly property color textSoft: dark ? "#A9B5BC" : "#4E5B63"
    readonly property color danger: dark ? "#F09595" : "#B3261E"
    readonly property color focus: dark ? "#5DCAA5" : "#0B7A5B"

    // sobre o video as cores sao sempre as escuras
    readonly property color videoBar: "#101418"
    readonly property color videoText: "#EEF2F4"
    readonly property color videoSoft: "#A9B5BC"
    readonly property color videoHover: "#2A333A"
    readonly property color videoPressed: "#3A464F"
    readonly property color videoDanger: "#F09595"

    readonly property color accent: "#5DCAA5"
    readonly property color accentHover: "#7AD8B8"
    readonly property color accentText: "#04342C"
    readonly property color warning: "#FAC775"
    readonly property color motion: dark ? "#FAC775" : "#B86E00"
    readonly property color sound: dark ? "#C3A6F5" : "#6B46C1"
    readonly property color person: dark ? "#FF9E7A" : "#C2410C"
    readonly property color animal: dark ? "#A5D67A" : "#4D7C0F"
    readonly property color vehicle: dark ? "#B4C3CC" : "#546E7A"
    readonly property color kept: dark ? "#8AB8F0" : "#1F5FA8"  // gravacao protegida
    readonly property color record: "#E5484D"

    readonly property int fade: 180
    // icones que ja vem no Windows 11 e no Windows 10
    readonly property string iconFont: Qt.fontFamilies().indexOf("Segoe Fluent Icons") >= 0
                                       ? "Segoe Fluent Icons" : "Segoe MDL2 Assets"

    function eventColor(kind) {
        return ({ sound: sound, tamper: record, person: person, line: person, loiter: person,
                  animal: animal, pet: animal, vehicle: vehicle })[kind] ?? motion
    }
    function happening(kind) {
        return ({ motion: "Movimento", sound: "Som alto", tamper: "Tapada ou virada", person: "Pessoa",
                  animal: "Animal", vehicle: "Veículo" })[kind] ?? ""
    }
    function statusColor(status) {
        return status === "live" ? accent : status === "error" ? videoDanger : status === "private" ? videoSoft : warning
    }
    function statusTitle(status) {
        return ({ connecting: "Conectando à câmera", offline: "Reconectando à câmera",
                  noimage: "Conectada, mas sem imagem", error: "Não foi possível conectar",
                  private: "Modo privacidade"
                })[status] ?? ""
    }
}
