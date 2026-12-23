import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "Pearl.js" as Pearl

Item {
    id: home
    signal review(string path, int uid)
    signal compare()
    signal sites()
    signal recover()
    readonly property alias initialMap:mapHost
    readonly property var catalog:preview.archive.content
    readonly property var selected:preview.archive.edition
    readonly property var summary:selected.latest ? selected : catalog
    readonly property var report:summary.latest || {}
    readonly property bool hasReport:!!report.path
    readonly property int pairIndex:{
        const newer=catalog.pairs.findIndex(p=>p.after.path===report.path)
        return newer>=0 ? newer : catalog.pairs.findIndex(p=>p.before.path===report.path)
    }
    readonly property var recent:summary.recent || []
    readonly property var flags:preview.archive.marks
    readonly property var favorites:preview.archive.favorites
    readonly property var decisions:preview.archive.decisions
    readonly property var progress:preview.siteProgress
    readonly property bool unfinished:!preview.running && preview.hasTask && progress.pending>0
    readonly property int savedCount:catalog.documents.filter(r=>favorites[r.key]).length
    readonly property int noteCount:catalog.documents.filter(r=>!!(flags[r.key]||{}).note).length
    readonly property var issues:summary.issues || []
    readonly property var unchecked:issues.filter(i=>!["history","boundary"].includes(i.group) && decisions[i.key]!=="done")
    readonly property var topics:{
        if (preview.archive.topics.length) return preview.archive.topics
        const suggested=["农药","化工园区","磷石膏","危险化学品"]
        return suggested.filter(q=>catalog.documents.some(d=>d.terms.includes(q))).slice(0,3).map(q=>({label:q,query:q}))
    }
    readonly property int inset:Math.min(42,Math.round(width*.035))
    readonly property bool shortView:height<730
    property bool checking:false
    property string day:""
    property int tab:1
    property bool compact:false
    property bool ascending:false
    property bool onlyUnread:false
    readonly property var focusNames:["全部","直接相关","间接相关","人事任免","泛政务参考"]
    readonly property var rows:{
        let filtered=recent.slice()
        if(day) filtered=filtered.filter(r=>r.date===day)
        if(onlyUnread) filtered=filtered.filter(r=>!(flags[r.key]||{}).read)
        return filtered.sort((a,b)=>(ascending ? 1:-1)*a.date.localeCompare(b.date) || a.uid-b.uid)
    }
    readonly property var groups:focusNames.map((name,i)=>i===0?rows:rows.filter(r=>r.focus===name))
    readonly property bool resume:{
        const latestPosition=preview.archive.lastReading
        return !!(selected.latest ? preview.archive.position(report.path).key : latestPosition)
    }
    onRecentChanged:{
        day=""
        onlyUnread=false
        tab=recent.some(r=>r.focus==="直接相关") ? 1:0
    }
    function filterDay(date) {
        day=date
        tab=0
        onlyUnread=false
        feed.positionViewAtBeginning()
    }
    component Stat:Row {
        required property string amount
        required property string label
        property color tint:Pearl.ink
        spacing:8
        DeskText { id:number; text:parent.amount; font.weight:Font.DemiBold; font.pixelSize:28; color:parent.tint }
        DeskText { text:parent.label; muted:true; font.pixelSize:13; anchors.baseline:number.baseline }
    }
    component Divider:Rectangle {
        width:1; height:22; color:Pearl.line
    }
    ColumnLayout {
        anchors { fill:parent; leftMargin:home.inset; rightMargin:home.inset }
        spacing:0
        RowLayout {
            visible:home.unfinished || preview.running
            Layout.fillWidth:true; Layout.preferredHeight:52; spacing:12
            Icon {name:preview.running?"activity":"clock-3";tint:Pearl.caution}
            DeskText {text:preview.running?"正在采集":"有未完成的采集";font.weight:Font.Medium}
            DeskText {
                text:preview.running ? preview.done+" / "+preview.total+" 个站点  ·  "+preview.elapsed+"  ·  "+preview.phase
                      : Pearl.period(home.progress)+"    ·    "+(home.progress.pending||0)+" 个站点未完成"
                muted:true;Layout.fillWidth:true;Layout.minimumWidth:0
            }
            AppButton {objectName:"homeResume";visible:home.unfinished;compact:true;text:"查看与恢复";iconName:"refresh-cw";onClicked:home.recover()}
        }
        Rectangle {visible:home.unfinished||preview.running;Layout.fillWidth:true;implicitHeight:1;color:Pearl.faint}
        RowLayout {
            visible:!home.hasReport && !home.checking;Layout.fillWidth:true;Layout.preferredHeight:106;spacing:12
            ColumnLayout {
                Layout.fillWidth:true;spacing:7
                DeskText {font.pixelSize:28;font.weight:Font.DemiBold;text:"采集工作台"}
                DeskText {muted:true;text:"已选 "+sources.selectedCount+" / "+sources.total+" 个站点     ·     "+Object.keys(sources.regionCounts).length+" 个地区     ·     "+sources.departments+" 类部门"}
            }
            Item { Layout.fillWidth:true }
            AppButton {objectName:"homeFolder";enabled:!preview.running;iconName:"folder-open";text:"选择报告目录";onClicked:preview.chooseOutput()}
            AppButton {iconName:"globe";text:"管理站点";onClicked:home.sites()}
        }
        Item {
            id:mapHost; Layout.fillWidth:true; Layout.fillHeight:true; Layout.bottomMargin:28; visible:!home.hasReport && !home.checking
        }
        DeskText {
            visible:!!home.summary.loading; Layout.fillHeight:true; Layout.alignment:Qt.AlignHCenter
            text:"正在读取周报…";muted:true
        }
        VerificationQueue {
            Layout.fillWidth:true; Layout.fillHeight:true; visible:home.checking && !home.summary.loading
            pending:home.unchecked; issues:home.issues; decisions:home.decisions
            unavailable:!home.hasReport || !!home.summary.unavailable
            onInspect:function(uid){home.review(home.report.path,uid)}
        }
        ColumnLayout {
            Layout.fillWidth:true; Layout.fillHeight:true; spacing:0
            visible:home.hasReport && !home.checking && !home.summary.loading
            RowLayout {
                Layout.fillWidth:true; Layout.fillHeight:false; Layout.preferredHeight:home.shortView ? 159 : 199; spacing:18
                ColumnLayout {
                    Layout.fillWidth:true; Layout.preferredWidth:400; spacing:22
                    RowLayout {
                        spacing:16
                        DeskText {text:"本期速览";font.pixelSize:29;font.weight:Font.Bold}
                        Rectangle {
                            implicitWidth:stateLabel.implicitWidth+16;implicitHeight:26;radius:5;color:"#eff5f1"
                            Row {
                                id:stateLabel;anchors.centerIn:parent;spacing:5
                                Icon {anchors.verticalCenter:parent.verticalCenter;name:"circle-check";tint:Pearl.verified;width:14;height:14}
                                DeskText {text:home.report.revision?"人工修订版":"已归档";muted:true;color:Pearl.verified}
                            }
                        }
                    }
                    RowLayout {
                        spacing:home.width<1060 ? 14 : 22
                        Stat {amount:String(home.recent.length);label:"收录文件"}
                        Divider {}
                        Stat {amount:home.summary.sites ? String(home.summary.sites) : "—";label:"采集站点"}
                        Divider {}
                        DeskButton {
                            objectName:"openChecks";implicitHeight:38;implicitWidth:more.implicitWidth+6
                            Accessible.name:"待核查"; onClicked:home.checking=true
                            contentItem:Row {
                                id:more;spacing:3
                                Stat {anchors.verticalCenter:parent.verticalCenter;amount:home.summary.unavailable?"—":String(home.unchecked.length);label:"待核查";tint:Pearl.accent}
                                Icon {anchors.verticalCenter:parent.verticalCenter;name:"chevron-right";width:13;height:13}
                            }
                        }
                    }
                }
                Item {Layout.fillWidth:true; Layout.preferredWidth:90; Layout.minimumWidth:0}
                EditionTrend {
                    Layout.preferredWidth:Math.min(710,home.width*.47)
                    Layout.alignment:Qt.AlignRight | Qt.AlignVCenter
                    Layout.preferredHeight:home.shortView ? 118 : 136
                    start:home.report.start || ""; end:home.report.end || ""
                    articles:home.recent; selectedDay:home.day
                    onChooseDay:function(date){home.filterDay(date)}
                }
            }
            RowLayout {
                Layout.fillWidth:true; Layout.fillHeight:false; Layout.preferredHeight:52
                spacing:home.width<1060 ? 14:24
                Repeater {
                    model:["全部","直接相关","间接相关","人事任免","其他政务"]
                    delegate:DeskButton {
                        id:filter
                        required property int index
                        required property string modelData
                        objectName:"homeFilter"+index
                        current:home.tab===index; Accessible.name:modelData
                        implicitWidth:tabLabel.implicitWidth; Layout.fillHeight:true
                        onClicked:{home.tab=index;feed.positionViewAtBeginning()}
                        background:Rectangle {
                            color:"transparent";border.width:filter.visualFocus?1:0;border.color:Pearl.frame
                            Rectangle {visible:filter.current;anchors.bottom:parent.bottom;width:parent.width;height:2;color:Pearl.accent}
                        }
                        contentItem:Row {
                            id:tabLabel;spacing:7
                            DeskText {
                                id:filterName;anchors.verticalCenter:parent.verticalCenter
                                text:filter.modelData; font.weight:filter.current?Font.DemiBold:Font.Normal
                                color:filter.current ? Pearl.active : filter.hovered ? Pearl.ink : Pearl.muted
                            }
                            DeskText {
                                anchors.baseline:filterName.baseline
                                text:(home.groups[filter.index]||[]).length; muted:true; color:filterName.color
                            }
                        }
                    }
                }
                AppButton {visible:!!home.day;objectName:"clearDay";compact:true;text:Pearl.day(home.day);iconName:"x";hint:"取消日期筛选";onClicked:home.filterDay("")}
                Item {Layout.fillWidth:true;Layout.minimumWidth:0}
                RowLayout {
                    spacing:4
                    AppButton {
                        objectName:"homeReview";enabled:!preview.running;compact:true;tone:"ghost"
                        iconName:"book-open-text"; text:home.resume?"继续阅读":"任务回顾"
                        onClicked:home.review(home.report.path,-1)
                    }
                    AppButton {
                        objectName:"homeCompare"; visible:home.pairIndex>=0;enabled:!preview.running;compact:true
                        iconName:"git-compare"; hint:"同周期对照"; tone:"ghost"
                        onClicked:{
                            if (preview.archive.diff.index!==home.pairIndex) preview.archive.compare(home.pairIndex)
                            home.compare()
                        }
                    }
                    Rectangle {width:1;height:15;Layout.margins:5;color:Pearl.line}
                    AppButton {
                        objectName:"unreadFilter";iconName:"list-filter";compact:true;tone:home.onlyUnread?"primary":"ghost"
                        hint:home.onlyUnread?"显示全部阅读状态":"仅看未读"
                        onClicked:{home.onlyUnread=!home.onlyUnread;feed.positionViewAtBeginning()}
                    }
                    AppButton {
                        objectName:"sortByDate";iconName:home.ascending?"arrow-up-wide-narrow":"arrow-down-wide-narrow"
                        compact:true;tone:"ghost";hint:home.ascending?"最新在前":"最早在前"
                        onClicked:{home.ascending=!home.ascending;feed.positionViewAtBeginning()}
                    }
                    AppButton {
                        objectName:"compactFeed";iconName:home.compact?"rows-3":"align-justify"
                        compact:true;tone:"ghost";hint:home.compact?"舒展列表":"紧凑列表"
                        onClicked:home.compact=!home.compact
                    }
                }
            }
            EditionFeed {
                id:feed
                Layout.fillWidth:true;Layout.fillHeight:true;Layout.preferredHeight:380
                Layout.leftMargin:-6;Layout.rightMargin:-12
                model:home.groups[home.tab] || []
                compact:home.compact;flags:home.flags;decisions:home.decisions
                onRead:function(row){home.review(row.path,row.uid)}
                onStar:function(row){preview.archive.mark(row.key,"star",(home.flags[row.key]||{}).star ? "" : "yes")}
            }
        }
    }
}
