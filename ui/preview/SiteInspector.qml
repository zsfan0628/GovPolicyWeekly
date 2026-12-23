import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "Pearl.js" as Pearl

Dialog {
    id: details
    objectName:"siteInspector"
    signal review(string path,int uid,string query)
    signal recovery(string name)
    parent:Overlay.overlay;anchors.centerIn:parent;modal:true
    width:Math.min(882,parent.width-90);height:Math.min(720,parent.height-70);padding:0
    property var info:({})
    property var history:({})
    property int request:-1
    property int tab:0
    readonly property var tasks:history.rows||[]
    readonly property var complete:tasks.find(t=>t.status==="complete")
    readonly property var sections:[info.issues||[],info.channels||[],tasks]
    readonly property var rows:sections[tab]
    readonly property var names:({body:"正文缺失",date:"日期存疑",column:"栏目待核",model:"复判未完成",
        unjudged:"规则未定",history:"期前线索",missing:"链接失效",other:"其他异常"})
    function present(name) {
        info=preview.inspectSite(name)
        history=({})
        request=preview.archive.siteHistory(name)
        tab=info.issues && info.issues.length?0:1
        listing.positionViewAtBeginning()
        open()
    }
    function resultText(value) {
        return ({complete:"已完成",failed:"采集失败",pending:"未完成",partial:"待核查"})[value] || "未记录"
    }
    onClosed:request=-1
    Connections {
        target:preview.archive
        function onHistoryReady(token,data) { if(details.request===token) {details.history=data;details.request=-1} }
    }
    component Hairline:Rectangle {Layout.fillWidth:true;implicitHeight:1;color:Pearl.faint}
    background:Rectangle {color:Pearl.surface;border.color:Pearl.line;radius:8}
    contentItem:ColumnLayout {
        spacing:0
        RowLayout {
            Layout.fillWidth:true;Layout.margins:24;spacing:12
            ColumnLayout {
                Layout.fillWidth:true; Layout.minimumWidth:0; spacing:5
                DeskText {text:details.info.name||"";headline:true;Layout.fillWidth:true;Layout.minimumWidth:0}
                DeskText {text:details.info.status&&details.info.status.label ?
                    (details.info.path?"本期归档":preview.running?"采集中":"最近任务")+"    "+Pearl.period(details.info)+"    ·    "+details.info.status.label:"暂无本期采集记录"
                    muted:true;Layout.fillWidth:true}
            }
            AppButton {iconName:"external-link";text:"站点首页";compact:true;onClicked:preview.openSite(details.info.url)}
            AppButton {objectName:"closeSiteInspector";iconName:"x";hint:"关闭站点明细";tone:"ghost";compact:true;onClicked:details.close()}
        }
        Hairline {}
        Rectangle {
            color:Pearl.paper;Layout.preferredHeight:94;Layout.fillWidth:true
            RowLayout {
                anchors.fill:parent;anchors.leftMargin:26;anchors.rightMargin:26;spacing:26
                Repeater {
                    model:[["已请求列表页",info.pages||0],["待核列表页",info.failed||0],["收录文章",(info.status||{}).hits||0],
                           ["最近完整采集",request>0?"读取中":complete?complete.created:"无完整记录"]]
                    delegate:ColumnLayout {
                        required property var modelData
                        required property int index
                        spacing:5;Layout.fillWidth:true;Layout.preferredWidth:index===3?190:138
                        DeskText {text:modelData[0];muted:true}
                        DeskText {text:modelData[1];font.pixelSize:index===3?17:22;font.weight:Font.Medium
                            color:index===1&&Number(modelData[1])>0?Pearl.caution:Pearl.ink;Layout.preferredHeight:31}
                    }
                }
            }
        }
        Hairline {}
        RowLayout {
            Layout.leftMargin:19;Layout.rightMargin:23;Layout.preferredHeight:64;Layout.fillWidth:true;spacing:5
            Repeater {
                model:["核查记录","配置入口","历史任务"]
                delegate:DeskButton {
                    required property int index;required property string modelData
                    objectName:"siteSection"+index;current:details.tab===index;implicitWidth:120;implicitHeight:34
                    Accessible.name:modelData;onClicked:{details.tab=index; listing.positionViewAtBeginning()}
                    contentItem:DeskText {text:parent.modelData+"   "+details.sections[parent.index].length;horizontalAlignment:Text.AlignHCenter
                        font.pixelSize:13;color:parent.current?Pearl.active:Pearl.ink;font.weight:parent.current?Font.DemiBold:Font.Normal}
                }
            }
            Item {Layout.fillWidth:true}
            AppButton {visible:!!preview.hasTask&&!preview.running&&!details.info.path;compact:true;iconName:"refresh-cw";text:"任务恢复"
                onClicked:{details.close();details.recovery(details.info.name)}}
        }
        Hairline {}
        ListView {
            id:listing;objectName:"siteRecordList";Layout.fillHeight:true;Layout.fillWidth:true;clip:true
            model:details.rows;ScrollBar.vertical:ScrollBar{width:7}
            boundsBehavior:Flickable.StopAtBounds
            delegate:Item {
                id:row
                required property var modelData
                required property int index
                readonly property bool task:!!modelData.path
                readonly property string code:modelData.http_status?"HTTP "+modelData.http_status:""
                readonly property string label:task?details.resultText(modelData.status):details.names[modelData.group]||"入口 "+(index+1)
                width:listing.width-8;height:Math.max(76,copy.implicitHeight+28)
                RowLayout {
                    anchors.fill:parent;anchors.leftMargin:28;anchors.rightMargin:18;spacing:14
                    ColumnLayout {
                        Layout.preferredWidth:94;spacing:3
                        DeskText {text:row.label; font.pixelSize:13;color:row.task&&modelData.status==="complete"?Pearl.verified:modelData.group?Pearl.caution:Pearl.muted}
                        DeskText {text:row.code;muted:true;visible:!!text}
                    }
                    ColumnLayout {
                        id:copy;Layout.fillWidth:true;Layout.minimumWidth:0;Layout.preferredWidth:0;spacing:6
                        DeskText {text:row.task?Pearl.period(modelData)+"    /    "+modelData.created:modelData.title||"未命名"
                            Layout.fillWidth:true;Layout.minimumWidth:0;Layout.preferredWidth:0;wrapMode:Text.WrapAnywhere;maximumLineCount:2;font.weight:Font.Medium}
                        DeskText {text:row.task?(modelData.pages||0)+" 页  ·  "+(modelData.failed_pages||0)+" 页待核查  ·  "+((modelData.counts||{}).included||0)+" 篇收录"
                            :modelData.reason||modelData.url||"";muted:true;Layout.fillWidth:true;Layout.minimumWidth:0;Layout.preferredWidth:0;maximumLineCount:3;wrapMode:Text.WrapAnywhere}
                    }
                    AppButton {compact:true;tone:"ghost";visible:row.task || (!!details.info.path && modelData.uid< -1)
                        objectName:"reviewSiteItem"+row.index;text:row.task?"回顾":"核查";iconName:"book-open-text";enabled:!preview.running
                        onClicked:{
                            details.close()
                            if (row.task) details.review(modelData.path,-1,details.info.name)
                            else details.review(details.info.path,modelData.uid,"")
                        }}
                    AppButton {iconName:"arrow-up-right";hint:row.task?"打开周报":"打开网页";compact:true;tone:"ghost";enabled:row.task || !!modelData.url
                        onClicked:row.task?preview.openFile(modelData.path):preview.openSite(modelData.url)}
                }
                Rectangle {y:parent.height-1;x:24;width:parent.width-44;height:1;color:Pearl.faint}
            }
            DeskText {visible:!listing.count;anchors.centerIn:parent;muted:true
                text:details.request>0 && details.tab===2?"正在读取任务":details.tab===0?"未记录待核查页面":"暂无记录"}
        }
        DeskText {visible:!!history.skipped;Layout.margins:16;color:Pearl.caution;muted:true;text:(history.skipped||0)+" 次历史任务的覆盖数据不可用"}
    }
}
