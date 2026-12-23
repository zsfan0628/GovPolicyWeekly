import QtQuick
import QtQuick.Controls
import "Pearl.js" as Pearl

AbstractButton {
    id: button
    property bool current: false
    property string hint: ""
    hoverEnabled: true
    focusPolicy: Qt.StrongFocus
    topInset:0; bottomInset:0; leftInset:0; rightInset:0; padding:0
    opacity: enabled ? 1 : 0.48
    ToolTip.visible: hovered && !!hint
    ToolTip.delay: 500
    ToolTip.text: hint
    background: Rectangle {
        radius: 5
        color: button.current || button.down ? Pearl.soft : button.hovered ? Pearl.tint : "transparent"
        border.width: button.visualFocus ? 1 : 0
        border.color: Pearl.frame
        Behavior on color { ColorAnimation { duration: 100 } }
    }
}
