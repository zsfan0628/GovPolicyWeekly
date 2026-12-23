import QtQuick
import "Pearl.js" as Pearl

Text {
    property bool muted: false
    property bool headline: false
    textFormat: Text.PlainText
    font.family: headline ? workspaceFonts.serif : workspaceFonts.sans
    font.weight: headline ? Font.DemiBold : Font.Normal
    font.pixelSize: headline ? 21 : muted ? 12 : 14
    color: muted ? Pearl.muted : Pearl.ink
    elide: Text.ElideRight
    verticalAlignment: Text.AlignVCenter
}
