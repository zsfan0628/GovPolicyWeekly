import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "Pearl.js" as Pearl

Item {
    id: pane
    objectName: "comparePane"
    signal back()
    signal review(string path, int uid, var supplement)
    signal recover(string path, int uid)
    readonly property var pairs:preview.archive.content.pairs
    readonly property var diff:preview.archive.diff
    readonly property var pair:pairs[diff.index] || null
    readonly property var groups:[["verify","优先复查"],["excluded","有理由排除"],["added","新增收录"],["common","两次都有"],["later","暂缓"],["done","已核对"]]
    property string group:"verify"
    property var undo:null
    property string previousPair:""
    property string previousKey:""
    property bool restoring:false
    readonly property var decisions:preview.archive.decisions
    readonly property var buckets:{
        let b = {verify:[],excluded:[],added:[],common:[],later:[],done:[]}
        for (const r of diff.rows||[]) {
            const decision = decisions[r.key]
            b[decision==="later"||decision==="done" ? decision : r.group].push(r)
        }
        return b
    }
    readonly property var rows:buckets[group]
    readonly property var item:rows[list.currentIndex] || null
    readonly property var row:item||({})
    readonly property var issueDescriptions:{
        const counts={}
        for (const r of rows) counts[r.label]=(counts[r.label]||0)+1
        return Object.keys(counts).map(k=>counts[k]+" 条"+k).join("  /  ")
    }
    readonly property bool canRecover:row.issueId< -1 && ["body","date","unjudged","model"].includes(row.issueGroup)
    readonly property bool shortcuts:visible && enabled && !reportReview.busy && !periods.popup.visible
    Shortcut {sequence:"J";enabled:pane.shortcuts && !!pane.item;onActivated:list.currentIndex=Math.min(list.count-1,list.currentIndex+1)}
    Shortcut {sequence:"K";enabled:pane.shortcuts && !!pane.item;onActivated:list.currentIndex=Math.max(0,list.currentIndex-1)}
    Shortcut {sequence:"D";enabled:pane.shortcuts && pane.group!=="done";onActivated:pane.decide("done")}
    Shortcut {sequence:"H";enabled:pane.shortcuts && pane.group!=="later";onActivated:pane.decide("later")}
    Shortcut {sequences:[StandardKey.Undo];enabled:pane.shortcuts && !!pane.undo;onActivated:pane.undoDecision()}
    function select(key) {
        group=key
        list.currentIndex=rows.length ? 0 : -1
        list.positionViewAtBeginning()
    }
    function decide(status) {
        if (!item) return
        const n=list.currentIndex
        undo={key:item.key,decision:decisions[item.key]||"",group:group}
        preview.archive.mark(item.key,"review",status)
        list.currentIndex=Math.min(n,rows.length-1)
        if (list.currentIndex>=0) list.positionViewAtIndex(list.currentIndex,ListView.Contain)
    }
    function undoDecision() {
        if(!undo)return
        preview.archive.mark(undo.key,"review",undo.decision)
        group=undo.group
        list.currentIndex=rows.findIndex(x=>x.key===undo.key)
        list.positionViewAtIndex(list.currentIndex,ListView.Contain)
        undo=null
    }
    function trackItem() {
        if (!restoring && !diff.loading && item) {
            previousKey=item.key
            previousPair=JSON.stringify([diff.before,diff.after])
        }
    }
    onItemChanged:{
        if(detail.contentItem)detail.contentItem.contentY=0
        Qt.callLater(trackItem)
    }
    onDiffChanged: {
        restoring=true
        if (diff.loading || !list) return
        Qt.callLater(function(){
            if (diff.loading) return
            const same=previousPair===JSON.stringify([diff.before,diff.after])
            if (!same) {undo=null;group="verify"}
            if (!rows.length) select((groups.find(g=>buckets[g[0]].length)||groups[0])[0])
            else {
                list.currentIndex=same ? Math.max(0,rows.findIndex(r=>r.key===previousKey)) : 0
                list.positionViewAtIndex(list.currentIndex,ListView.Contain)
            }
            restoring=false
            trackItem()
        })
    }
    Component.onCompleted:{restoring=!!diff.loading;trackItem()}
    component Rule:Rectangle { Layout.fillWidth:true; implicitHeight:1;color:Pearl.line }
    component Paragraph:DeskText {
        Layout.fillWidth:true;Layout.minimumWidth:0;Layout.preferredWidth:0
        wrapMode:Text.WrapAnywhere;lineHeight:1.42
    }
    ColumnLayout {
        anchors.fill:parent;spacing:0
        Rule {}
        RowLayout {
            Layout.fillWidth:true;Layout.leftMargin:22;Layout.rightMargin:28;Layout.preferredHeight:79;spacing:14
            AppButton { objectName:"compareBack";iconName:"chevron-left";hint:"返回工作台"; tone:"ghost";onClicked:pane.back() }
            DeskText { text:"同周期对照";headline:true;font.pixelSize:25 }
            DeskText { text:pair?"上次 "+pair.before.count+" 篇   /   本次 "+pair.after.count+" 篇":"";color:Pearl.muted;Layout.fillWidth:true }
            AppButton { objectName:"undoCompare"; visible:!!undo;iconName:"rotate-ccw"; text:"撤销"; tone:"ghost"; onClicked:pane.undoDecision() }
            ComboBox {
                id:periods;objectName:"comparePeriod";Layout.preferredWidth:400;implicitHeight:36;enabled:pairs.length>1
                model:pairs.map(p=>Pearl.period(p.after)+"    "+p.before.created.slice(5)+"  /  "+p.after.created.slice(5))
                currentIndex:diff.index; font.pixelSize:12
                onActivated:function(index){preview.archive.compare(index)}
                background:Rectangle {radius:6;color:Pearl.surface;border.color:Pearl.line}
            }
        }
        Rule {}
        DeskText { visible:diff.sameScope===false && !diff.loading; text:"两次任务的站点范围不一致或缺少覆盖记录，请核对来源。";color:Pearl.caution;Layout.margins:14 }
        RowLayout {
            Layout.fillWidth:true;Layout.fillHeight:true;spacing:0
            ColumnLayout {
                Layout.preferredWidth:176; Layout.maximumWidth:176; Layout.minimumWidth:176
                Layout.fillHeight:true; Layout.leftMargin:12; Layout.rightMargin:12;spacing:3
                DeskText {text:"核查队列";muted:true;Layout.topMargin:23;Layout.leftMargin:12;Layout.bottomMargin:10}
                Repeater {
                    model:groups
                    delegate:DeskButton {
                        id:cat
                        required property var modelData
                        required property int index
                        objectName:"diffGroup"+modelData[0]
                        Layout.fillWidth:true;implicitHeight:42; Layout.topMargin:index===4?18:0
                        Accessible.name:modelData[1]; current:group===modelData[0]
                        onClicked:pane.select(modelData[0])
                        contentItem:Item {
                            RowLayout {
                                anchors.fill:parent; anchors.margins:10
                                DeskText { text:cat.modelData[1];font.pixelSize:13;color:cat.current?Pearl.active:Pearl.ink;font.weight:cat.current?Font.DemiBold:Font.Normal;Layout.fillWidth:true }
                                DeskText { text:pane.buckets[cat.modelData[0]].length; muted:true }
                            }
                        }
                    }
                }
                Item { Layout.fillHeight:true }
                AppButton { text:"打开上次周报";iconName:"external-link";tone:"ghost";compact:true;onClicked:preview.openFile(diff.before);enabled:!!diff.before }
                AppButton { text:"打开本次周报";iconName:"external-link";tone:"ghost";compact:true;onClicked:preview.openFile(diff.after);enabled:!!diff.after;Layout.bottomMargin:16 }
            }
            Rectangle {width:1; Layout.fillHeight:true;color:Pearl.line}
            Rectangle {
                color:Pearl.surface;Layout.preferredWidth:pane.width*.34; Layout.fillHeight:true
                RowLayout {
                    id:groupTitle;anchors {left:parent.left;right:parent.right;top:parent.top;leftMargin:18;rightMargin:18}
                    height:58;spacing:12
                    DeskText {text:(groups.find(g=>g[0]===group)||[])[1]||"";font.weight:Font.DemiBold;font.pixelSize:16}
                    DeskText {text:pane.issueDescriptions;muted:true;Layout.fillWidth:true;Layout.minimumWidth:0;horizontalAlignment:Text.AlignRight}
                }
                Rectangle {color:Pearl.line;width:parent.width;height:1;y:groupTitle.height-1}
                ListView {
                    id:list;objectName:"compareItems";anchors.fill:parent;anchors.topMargin:groupTitle.height;model:pane.rows;clip:true
                    boundsBehavior:Flickable.StopAtBounds;ScrollBar.vertical:ScrollBar{width:6}
                    delegate:DeskButton {
                        id:line
                        required property var modelData;required property int index
                        objectName:"diffItem"+index; Accessible.name:modelData.title
                        width:list.width-5;height:Math.max(83,copy.implicitHeight+30)
                        current:ListView.isCurrentItem
                        onClicked:{list.currentIndex=index;list.forceActiveFocus()}
                        contentItem:Item {
                            ColumnLayout {
                                id:copy; anchors {left:parent.left;right:parent.right;verticalCenter:parent.verticalCenter;margins:18}
                                spacing:8
                                Paragraph { text:line.modelData.title;maximumLineCount:2;lineHeight:1.18;color:line.current?Pearl.active:Pearl.ink;font.weight:line.current?Font.DemiBold:Font.Normal }
                                RowLayout {
                                    Layout.fillWidth:true
                                    DeskText { text:Pearl.agency(line.modelData.source)+"   ·   "+Pearl.day(line.modelData.date);muted:true;Layout.fillWidth:true;Layout.minimumWidth:0 }
                                    DeskText { text:line.modelData.label;muted:true;color:line.modelData.group==="verify"?Pearl.caution:Pearl.muted }
                                }
                            }
                            Rectangle {height:1; width:parent.width;y:parent.height-1;color:Pearl.faint}
                            Rectangle {width:3;height:parent.height;visible:line.current;color:Pearl.accent}
                        }
                    }
                    DeskText { visible:!list.count;anchors.centerIn:parent;muted:true;text:diff.loading?"正在比对两次任务":diff.error||"这一组已处理完毕" }
                }
            }
            Rectangle {width:1; Layout.fillHeight:true;color:Pearl.line}
            Rectangle {
                color:"#ffffff"; Layout.fillHeight:true; Layout.fillWidth:true;Layout.minimumWidth:0
                ColumnLayout {
                    anchors.fill:parent; visible:!!pane.item;spacing:0
                    ScrollView {
                        id:detail; Layout.fillWidth:true; Layout.fillHeight:true; clip:true
                        contentWidth:availableWidth; ScrollBar.horizontal.policy:ScrollBar.AlwaysOff
                        ColumnLayout {
                            x:23;width:detail.availableWidth-46;spacing:16
                            RowLayout {
                                Layout.fillWidth:true;Layout.topMargin:20
                                Rectangle {
                                    color:row.group==="verify"?"#f8ede2":Pearl.soft;radius:4
                                    implicitWidth:statusLabel.implicitWidth+18;implicitHeight:28
                                    DeskText { id:statusLabel;anchors.centerIn:parent;text:row.label||"";font.pixelSize:13
                                        color:row.group==="verify"?Pearl.caution:Pearl.active;font.weight:Font.Medium }
                                }
                                Item { Layout.fillWidth:true }
                                DeskText { text:(list.currentIndex+1)+" / "+list.count;muted:true }
                            }
                            Paragraph { text:row.title || "";headline:true; lineHeight:1.2 }
                            Paragraph { text:row.source||"";muted:true }
                            Paragraph { visible:!!row.oldTitle && row.oldTitle!==row.title;text:"上次标题："+(row.oldTitle||"");muted:true }
                            Paragraph { visible:!!row.oldSource && row.oldSource!==row.source;text:"上次来源："+(row.oldSource||"");muted:true }
                            Rule {}
                            Repeater {
                                model:pair?[pair.before,pair.after]:[]
                                delegate:RowLayout {
                                    required property int index;required property var modelData
                                    readonly property string day:index ? row.newDate || "" : row.oldDate || ""
                                    readonly property bool included:index ? row.newId>=0 : row.oldId>=0
                                    Layout.fillWidth:true
                                    DeskText { muted:true;text:(index?"本次   ":"上次   ")+modelData.created.slice(5); Layout.preferredWidth:146 }
                                    Paragraph { text:parent.included?"已收录   "+(parent.day||"未记录日期"):index && row.issueId< -1?"已发现网址，未收录":"未收录"; color:parent.included?Pearl.verified:Pearl.caution }
                                }
                            }
                            Rectangle {
                                color:Pearl.paper;radius:6; Layout.fillWidth:true;implicitHeight:description.implicitHeight+26
                                DeskText {id:description; x:14;y:13;width:parent.width-28;text:row.reason||"";font.pixelSize:13;wrapMode:Text.WrapAnywhere;lineHeight:1.4}
                            }
                            Flow {
                                Layout.fillWidth:true;Layout.minimumWidth:0;Layout.preferredWidth:0;spacing:8
                                AppButton {objectName:"diffRecover";visible:pane.canRecover;enabled:!reportReview.busy
                                    compact:true;tone:"primary";text:"重取正文";iconName:"refresh-cw";onClicked:pane.recover(diff.after,row.issueId)}
                                AppButton { objectName:"diffRead"; iconName:"external-link";text:"原文";compact:true;enabled:!!row.url;onClicked:preview.openSite(row.url) }
                                AppButton { visible:row.oldId>=0; text:"上次收录";compact:true;onClicked:pane.review(diff.before,row.oldId,null) }
                                AppButton { visible:row.newId>=0; text:"本次收录";compact:true;onClicked:pane.review(diff.after,row.newId,null) }
                                AppButton { visible:row.issueId< -1; text:"核查此项";compact:true;iconName:"file-search";onClicked:pane.review(diff.after,row.issueId,null) }
                                AppButton {
                                    visible:row.newId===-1 && row.issueId===-1; text:"补录至本次";compact:true
                                    onClicked:pane.review(diff.after,-1,{title:row.title,source_name:row.source,publish_date:row.oldDate,url:row.url,summary:row.oldSummary})
                                }
                            }
                            Repeater {
                                model:[row.oldSummary||"", row.newSummary!==row.oldSummary?row.newSummary||"":""]
                                delegate:ColumnLayout {
                                    required property string modelData; required property int index
                                    visible:!!modelData;Layout.fillWidth:true;spacing:8
                                    DeskText {text:index?"本次摘要":"上次摘要";font.weight:Font.DemiBold;color:Pearl.active}
                                    Paragraph {text:modelData}
                                }
                            }
                            Item {Layout.preferredHeight:12}
                        }
                    }
                    Rule {}
                    RowLayout {
                        Layout.fillWidth:true;Layout.margins:15
                        DeskText {muted:true;text:row.group==="verify"?"优先复查":"对照结果";Layout.fillWidth:true;Layout.minimumWidth:0}
                        AppButton { visible:group==="done"||group==="later"; text:"恢复"; onClicked:pane.decide("") }
                        AppButton { visible:group!=="later";text:"暂缓";iconName:"clock-3";onClicked:pane.decide("later") }
                        AppButton { objectName:"confirmDiff";visible:group!=="done";text:"已核对";tone:"primary";iconName:"check";onClicked:pane.decide("done") }
                    }
                }
                DeskText {visible:!pane.item;anchors.centerIn:parent;muted:true;text:diff.loading?"":"请选择其他分组"}
            }
        }
    }
}
