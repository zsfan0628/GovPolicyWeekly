import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "Pearl.js" as Pearl

Rectangle {
    id: rail
    objectName: "mainNavigation"
    required property int currentIndex
    required property bool compact
    required property var topics
    required property int outstanding
    required property int saved
    required property int annotated
    property real titleOpacity: 1
    property alias brand: brandTitle
    signal chosen(int index)
    signal topicChosen(var topic)
    color: Pearl.paper
    Rectangle { anchors.right:parent.right; width:1; height:parent.height; color:Pearl.faint }

    component Entry: DeskButton {
        id: row
        required property int page
        required property string glyph
        property int amount: 0
        objectName: "nav" + page
        current: rail.currentIndex === page
        hint: rail.compact ? text + (amount ? "  " + amount : "") : ""
        Accessible.name: text
        Accessible.selected: current
        implicitHeight: 40
        Layout.fillWidth: true
        onClicked: rail.chosen(page)
        background: Rectangle {
            radius: 7
            color: row.current ? Pearl.soft : row.hovered || row.pressed ? Pearl.neutral : "transparent"
            border.color: Pearl.frame
            border.width: row.visualFocus ? 1 : 0
        }
        contentItem: Item {
            RowLayout {
                anchors { fill:parent; leftMargin:rail.compact ? 0 : 13; rightMargin:rail.compact ? 0 : 12 }
                spacing: 12
                Icon {
                    name: row.glyph
                    Layout.alignment: Qt.AlignCenter
                    Layout.preferredWidth: 18; Layout.preferredHeight: 18
                    tint: row.current ? Pearl.active : Pearl.muted
                }
                DeskText {
                    text: row.text; visible: !rail.compact; Layout.fillWidth: true; Layout.minimumWidth: 0
                    font.weight: row.current ? Font.DemiBold : Font.Medium
                    color: row.current ? Pearl.active : "#383b3d"
                }
                Rectangle {
                    visible: !rail.compact && row.amount > 0
                    implicitWidth: numberLabel.implicitWidth + 11; implicitHeight: 21; radius: 4
                    color: row.page === 5 ? Pearl.soft : "transparent"
                    DeskText { id:numberLabel; anchors.centerIn:parent; text:row.amount; muted:true; color:row.page===5?Pearl.active:Pearl.muted }
                }
            }
        }
    }
    component Rule: Rectangle {
        Layout.fillWidth: true; Layout.margins: 11; Layout.topMargin: 15; Layout.bottomMargin: 15
        implicitHeight: 1; color: Pearl.faint
    }
    ColumnLayout {
        anchors { fill:parent; leftMargin:rail.compact?11:14; rightMargin:rail.compact?11:14; bottomMargin:14 }
        spacing: 4
        DeskButton {
            Layout.fillWidth: true; implicitHeight: 78; Accessible.name: "政策周报首页"
            onClicked: rail.chosen(preview.isDemo ? 0 : 4)
            contentItem: Item {
                Icon {
                    id: logo; name:"weekly"; width:31; height:31; tint:"#d9613b"
                    x:rail.compact ? Math.round((parent.width-width)/2) : 10; anchors.verticalCenter:parent.verticalCenter
                }
                DeskText {
                    id:brandTitle; objectName:"brandTitle"; text:"政策周报"
                    x:rail.compact ? 5 : 52; anchors.verticalCenter:parent.verticalCenter
                    opacity:rail.compact ? 0 : rail.titleOpacity
                    font.pixelSize:21; font.weight:Font.Bold
                }
            }
        }
        Entry { page:4; text:"工作台"; glyph:"layout-dashboard"; visible:!preview.isDemo }
        Entry { page:0; text:"采集中心"; glyph:preview.running?"activity":"radio" }
        Entry { page:2; text:"政策库"; glyph:"library" }
        Entry { page:1; text:"站点管理"; glyph:"globe" }
        Entry { page:5; text:"待核查"; glyph:"list-checks"; amount:rail.outstanding; visible:!preview.isDemo }
        Rule { visible:!preview.isDemo }
        Entry { page:6; text:"我的收藏"; glyph:"bookmark"; amount:rail.saved; visible:!preview.isDemo }
        Entry { page:7; text:"我的批注"; glyph:"pencil-line"; amount:rail.annotated; visible:!preview.isDemo }
        RowLayout {
            visible: !rail.compact && !preview.isDemo; Layout.fillWidth:true; Layout.topMargin:22; Layout.leftMargin:13; Layout.rightMargin:5
            DeskText { text:preview.archive.topics.length || !rail.topics.length ? "关注专题":"专题速查"; muted:true; Layout.fillWidth:true }
            AppButton { iconName:"plus"; compact:true; tone:"ghost"; hint:"前往政策库创建专题"; onClicked:rail.topicChosen({}) }
        }
        ListView {
            visible:!rail.compact && !preview.isDemo
            id: subjects; clip:true; boundsBehavior:Flickable.StopAtBounds
            Layout.fillWidth:true; Layout.fillHeight:true
            model:rail.topics
            ScrollBar.vertical:ScrollBar {width:5}
            delegate: DeskButton {
                id:topic
                required property int index
                required property var modelData
                width:subjects.width-4; height:36; objectName:"homeTopic"+index
                Accessible.name:modelData.label; hint:"跨期检索：" + modelData.label
                onClicked:rail.topicChosen(modelData)
                contentItem:RowLayout {
                    spacing:11
                    Icon {name:"hash";Layout.leftMargin:13;Layout.preferredWidth:15;Layout.preferredHeight:15;tint:[Pearl.accent,"#398777","#6b7fc3","#ac812e"][topic.index%4]}
                    DeskText {text:topic.modelData.label;Layout.fillWidth:true;Layout.minimumWidth:0;font.pixelSize:13;color:"#494b4c"}
                }
            }
        }
        Item {visible:rail.compact || preview.isDemo;Layout.fillHeight:true}
        Entry {page:8; text:"历史周报"; glyph:"history";visible:!preview.isDemo}
        Entry {page:3; text:"偏好设置"; glyph:"settings-2"}
    }
}
