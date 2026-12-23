import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "Pearl.js" as Pearl

ColumnLayout {
    id: queue
    required property var pending
    required property var issues
    required property var decisions
    required property bool unavailable
    signal inspect(int uid)
    property int tab:0
    property string group:""
    property var labels:({
        body:"正文缺失", date:"日期存疑", unjudged:"规则未定", model:"模型未完成",
        column:"栏目待核", other:"其他异常", missing:"失效链接", history:"期前线索", boundary:"边界核验"
    })
    readonly property var sets: [
        pending, issues.filter(r=>!["history","boundary"].includes(r.group) && decisions[r.key]==="done"),
        issues.filter(r=>r.group==="history"), issues.filter(r=>r.group==="boundary")
    ]
    readonly property var filtered: group ? sets[tab].filter(r=>r.group===group) : sets[tab]
    onIssuesChanged: {tab=0; group=""}
    spacing:0
    RowLayout {
        Layout.fillWidth:true; Layout.fillHeight:false; Layout.preferredHeight:94
        DeskText {text:"待核查"; font.pixelSize:28; font.weight:Font.DemiBold}
        DeskText {text:queue.pending.length+" 项"; color:Pearl.active; Layout.leftMargin:10}
        Item {Layout.fillWidth:true}
        ComboBox {
            visible:queue.tab<2;implicitWidth:158;implicitHeight:34
            readonly property var types:[""].concat(Object.keys(queue.labels).filter(g=>queue.sets[queue.tab].some(r=>r.group===g)))
            model:types.map(g=>queue.labels[g] || "全部问题类型")
            currentIndex:Math.max(0,types.indexOf(queue.group))
            onActivated:function(i){queue.group=types[i]}
            onTypesChanged:if (!types.includes(queue.group)) queue.group=""
            indicator:Icon {name:"chevron-down";width:15;height:15;x:parent.width-24;anchors.verticalCenter:parent.verticalCenter}
            background:Rectangle {color:Pearl.surface;radius:6;border.color:Pearl.line}
            contentItem:DeskText {text:parent.displayText;font.pixelSize:13;leftPadding:8}
        }
    }
    RowLayout {
        Layout.fillWidth:true; Layout.fillHeight:false; Layout.bottomMargin:12; spacing:10
        Repeater {
            model:["待核查","已核对","期前线索","边界核验"]
            delegate:DeskButton {
                id: filter
                required property string modelData; required property int index
                objectName:"issueTab"+index; current:index===queue.tab
                implicitHeight:34; implicitWidth:label.implicitWidth+24
                Accessible.name:modelData
                onClicked:{queue.group="";queue.tab=index}
                contentItem:DeskText {
                    id:label; text:filter.modelData+"   "+queue.sets[filter.index].length
                    font.pixelSize:13; horizontalAlignment:Text.AlignHCenter; color:filter.current?Pearl.active:Pearl.muted
                }
            }
        }
        Item {Layout.fillWidth:true}
    }
    Rectangle {Layout.fillWidth:true;height:1;color:Pearl.line}
    ListView {
        id:list;objectName:"verificationList"
        Layout.fillHeight:true;Layout.fillWidth:true;model:queue.filtered;clip:true
        boundsBehavior:Flickable.StopAtBounds
        ScrollBar.vertical:ScrollBar {width:6}
        delegate:Item {
            id:issue
            required property var modelData;required property int index
            readonly property var item:modelData
            width:list.width-8; height:94
            DeskButton {
                anchors {fill:parent;rightMargin:40;bottomMargin:1}
                objectName:"issueRecord"+issue.index
                enabled:!preview.running; Accessible.name:issue.item.title || issue.item.url || "复核"
                onClicked:queue.inspect(issue.item.uid)
                contentItem:RowLayout {
                    spacing:12
                    DeskText {
                        Layout.leftMargin:8;Layout.preferredWidth:92; text:queue.labels[issue.item.group] || "其他异常"
                        color:queue.tab===1?Pearl.verified:queue.tab===0?Pearl.caution:Pearl.muted;font.pixelSize:13
                    }
                    ColumnLayout {
                        Layout.fillWidth:true;Layout.minimumWidth:0;Layout.preferredWidth:0;spacing:7
                        DeskText { text:issue.item.title||issue.item.url||"未命名页面"; font.weight:Font.DemiBold;font.pixelSize:15;Layout.fillWidth:true;Layout.minimumWidth:0 }
                        DeskText { text:[issue.item.source_name,issue.item.reason].filter(Boolean).join("    ·    ");muted:true;Layout.fillWidth:true;Layout.minimumWidth:0 }
                    }
                    DeskText {visible:queue.decisions[issue.item.key]==="later";text:"暂缓";muted:true}
                    Icon {name:"chevron-right";width:15;height:15}
                }
            }
            AppButton {
                visible:!!issue.item.url && /^https?:\/\//i.test(issue.item.url)
                anchors {right:parent.right;verticalCenter:parent.verticalCenter}
                compact:true; tone:"ghost"; iconName:"external-link";hint:"打开网页"
                onClicked:preview.openSite(issue.item.url)
            }
            Rectangle {anchors.bottom:parent.bottom; width:parent.width;height:1;color:Pearl.faint}
        }
        DeskText {
            anchors.centerIn:parent;muted:true;visible:!list.count
            text:queue.unavailable ? "没有可读取的覆盖记录" : queue.tab===0 ? "暂无待核查记录" : "暂无此类记录"
        }
    }
}
