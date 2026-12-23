import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "Pearl.js" as Pearl

DeskButton {
    id: picker
    objectName: "editionPicker"
    required property var report
    required property var editions
    readonly property bool multiple: editions.length > 1
    Accessible.name: "所选周报 " + Pearl.period(report)
    hint: multiple ? "切换周报" : ""
    implicitHeight: 34
    implicitWidth: label.implicitWidth + (multiple ? 34 : 14)
    onClicked: if (multiple) menu.open()
    contentItem: RowLayout {
        spacing: 6
        DeskText {
            id:label; muted:true; font.pixelSize:13; Layout.leftMargin:7
            text: {
                const a=picker.report.start || "", b=picker.report.end || ""
                const last=a.slice(0,4)===b.slice(0,4) ? b.slice(5) : b
                return a.replace(/-/g,".") + (a && a!==b ? "  至  " + last.replace(/-/g,".") : "")
            }
        }
        Icon { name:"chevron-down"; visible:picker.multiple; Layout.preferredWidth:14; Layout.preferredHeight:14; Layout.rightMargin:7 }
    }
    Popup {
        id: menu; y:parent.height+8; width:356; padding:6
        height:Math.min(384, picker.editions.length*62+12)
        background:Rectangle { color:Pearl.surface; radius:8; border.color:Pearl.line }
        onOpened: list.positionViewAtIndex(Math.max(0,picker.editions.findIndex(e=>e.path===picker.report.path)), ListView.Contain)
        contentItem:ListView {
            id:list; model:picker.editions; clip:true; boundsBehavior:Flickable.StopAtBounds
            ScrollBar.vertical:ScrollBar {width:6}
            delegate:DeskButton {
                id:edition
                required property var modelData; required property int index
                objectName:"editionChoice"+index
                width:list.width-6; height:62; current:modelData.path===picker.report.path
                Accessible.name:Pearl.period(modelData)+" "+modelData.created
                onClicked:{menu.close();preview.archive.chooseEdition(modelData.path)}
                contentItem:RowLayout {
                    spacing:12
                    ColumnLayout {
                        Layout.leftMargin:12; Layout.fillWidth:true; spacing:4
                        DeskText { text:Pearl.period(edition.modelData); font.weight:Font.Medium }
                        DeskText { text:(edition.modelData.revision?"修订版  ·  ":"")+edition.modelData.created; muted:true }
                    }
                    DeskText { text:edition.modelData.count+" 篇"; muted:true }
                    Icon { name:"check"; tint:Pearl.active; opacity:edition.current?1:0; Layout.rightMargin:12 }
                }
            }
        }
    }
}
