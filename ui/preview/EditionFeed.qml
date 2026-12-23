import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "Pearl.js" as Pearl

ListView {
    id: feed
    objectName: "homeArticles"
    required property bool compact
    required property var flags
    required property var decisions
    signal read(var article)
    signal star(var article)
    clip:true
    boundsBehavior:Flickable.StopAtBounds
    ScrollBar.vertical:ScrollBar {width:6}
    function label(date) {
        if (!date) return ["待定",""]
        const d=Date.fromLocaleString(Qt.locale("en_US"),date,"yyyy-MM-dd")
        if (isNaN(d.getTime())) return [date,""]
        return [(d.getMonth()+1)+" 月 "+d.getDate()+" 日","周"+"日一二三四五六"[d.getDay()]]
    }
    delegate: Item {
        id: story
        required property var modelData
        required property int index
        readonly property var info: feed.label(modelData.date)
        readonly property var dept: Pearl.department(modelData.agency)
        readonly property var marks: feed.flags[modelData.key] || ({})
        readonly property string decision:feed.decisions[modelData.reviewKey] || ""
        readonly property bool first: !index || modelData.date !== feed.model[index-1]?.date
        width:feed.width-9
        height:Math.max(feed.compact ? 54 : 82, lines.implicitHeight + (feed.compact ? 17 : 30))
        Rectangle {
            x: story.first ? 0 : lines.x; width: parent.width-x; height:1; color:Pearl.faint
        }
        DeskButton {
            id: link; objectName:"homeArticle"+story.index
            anchors { fill:parent; topMargin:1; rightMargin:33 }
            enabled:!preview.running; Accessible.name:story.modelData.title
            hint:title.truncated ? story.modelData.title : ""
            onClicked:feed.read(story.modelData)
            contentItem:Item {
                Column {
                    x:6; y: Math.round((parent.height-lines.implicitHeight)/2)+2; spacing:4
                    visible:story.first
                    DeskText { text:story.info[0]; font.pixelSize:14; font.weight:Font.Medium; color:"#44474a" }
                    DeskText { text:story.info[1]; muted:true; visible:!feed.compact }
                }
                Rectangle {
                    id: tile
                    x:feed.width<920?96:111; anchors.verticalCenter:parent.verticalCenter
                    width:feed.compact ? 28:39; height:width; radius:feed.compact ? 6 : 8; color:story.dept[2]
                    Icon { anchors.centerIn:parent; name:story.dept[0];tint:story.dept[1];width:feed.compact?16:20;height:width }
                }
                ColumnLayout {
                    id:lines
                    anchors { left:tile.right; leftMargin:16; right:parent.right; rightMargin:62; verticalCenter:parent.verticalCenter }
                    spacing:6
                    TextMetrics { id:measurement; font:title.font; text:title.text }
                    DeskText {
                        id:title; text:story.modelData.title
                        font.pixelSize:feed.compact ? 14 : 16; font.weight:Font.DemiBold
                        Layout.fillWidth:true; Layout.minimumWidth:0; Layout.preferredWidth:0
                        // Balance long headings without inserting line breaks in their text.
                        Layout.maximumWidth: {
                            const w = lines.width, full = measurement.advanceWidth
                            if (feed.compact || w <= 0 || full <= w) return Infinity
                            return Math.min(w, Math.ceil(full / Math.min(3,Math.ceil(full/w))) + 22)
                        }
                        wrapMode:Text.Wrap; maximumLineCount:feed.compact ? 1 : 3; lineHeight:1.13
                        color:link.hovered ? Pearl.active : story.marks.read ? "#636566" : Pearl.ink
                    }
                    RowLayout {
                        Layout.fillWidth:true; spacing:7; visible:!feed.compact
                        DeskText { text:Pearl.agency(story.modelData.agency); muted:true; Layout.maximumWidth:230 }
                        DeskText { text:"·   "+story.modelData.kind; visible:!!story.modelData.kind; muted:true; Layout.maximumWidth:98 }
                        Icon {name:"paperclip";width:13;height:13;visible:!!story.modelData.attachmentCount}
                        DeskText { text:story.modelData.attachmentCount||"";visible:!!text;muted:true;Layout.leftMargin:-4 }
                        DeskText { visible:!!story.decision; muted:true; text:story.decision==="later"?"暂缓":"已核对"; color:story.decision==="later"?Pearl.caution:Pearl.verified }
                        Icon {name:"pencil-line";width:14;height:14;tint:Pearl.active;visible:!!story.marks.note}
                        Item {Layout.fillWidth:true}
                    }
                }
                DeskText {
                    anchors {right:parent.right;rightMargin:8;verticalCenter:parent.verticalCenter}
                    text:story.modelData.region || ""; muted:true; width:52; horizontalAlignment:Text.AlignRight
                }
            }
        }
        AppButton {
            objectName:"homeStar"+story.index; anchors.right:parent.right; anchors.verticalCenter:parent.verticalCenter
            compact:true; tone:"ghost"; iconName:story.marks.star?"bookmark-check":"bookmark"
            hint:story.marks.star?"取消收藏":"收藏文件"
            onClicked:feed.star(story.modelData)
        }
    }
    Column {
        anchors.centerIn:parent; spacing:14; visible:!feed.count
        Icon {name:"inbox"; width:29; height:29; tint:Pearl.accent; anchors.horizontalCenter:parent.horizontalCenter}
        DeskText {text:"当前条件下没有文件"; muted:true}
    }
}
