import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "Pearl.js" as Pearl

Item {
    id: pane
    signal back()
    signal review(string path,int uid)
    enabled: !reportReview.busy
    readonly property var report: reportReview.data
    readonly property bool dirty: !!report.edits
    readonly property bool unsaved: dirty || editor.hasDraft || (noteEditor.visible && note.text!==(stateFlags.note||""))
    function closeDrafts() {
        editor.close()
        noteEditor.close()
    }
    readonly property var tiers: ["直接相关", "间接相关", "泛政务参考", "人事任免"]
    readonly property var groups: [
        ["直接相关","直接相关","file-text","周报清单"],
        ["间接相关","间接相关","list-filter",""],
        ["泛政务参考","其他政务","globe",""],
        ["人事任免","人事任免","users-round",""],
        ["body","正文缺失","file-text","重点核查"],
        ["date","日期存疑","calendar-days",""],
        ["model","模型待复判","sparkles",""],
        ["unjudged","规则未定","clipboard-list",""],
        ["column","栏目待核","layout-dashboard",""],
        ["other","其他异常","file-warning",""],
        ["missing","失效链接","external-link","其他记录"],
        ["history","期前线索","history",""],
        ["boundary","边界补查","check-check",""],
        ["removed","已移除","minus",""],
        ["later","暂缓","clock-3","核查进度"],
        ["done","已核对","check-check",""]
    ]
    property string group: tiers[0]
    property var recovered: null
    readonly property bool reloading: reportReview.busy
    readonly property var marks: preview.archive.marks
    readonly property var decisions:preview.archive.decisions
    readonly property var stateFlags:marks[entry.key] || ({})
    readonly property string decision:decisions[entry.reviewKey] || ""
    readonly property var document:preview.archive.document(entry.key || "")
    readonly property bool isArticle:entry.uid>=0 && entry.group!=="removed"
    readonly property bool statusGroup:group==="later" || group==="done"
    readonly property string archived: isArticle && entry.hasBody ? reportReview.archivedBody(entry.uid) : ""
    readonly property var articleParts: splitHeader(archived,entry.title || "")
    readonly property string reading: articleParts.text ? reportReview.readingText(articleParts.text.replace(/：\n/g,"：\n\n")) : ""
    readonly property string summary: entry.incompleteSummary ? "原报告摘要不完整，已从本地存档中提取决定原句。"
        : entry.uid>=0 ? (entry.summary || "暂无摘要").replace(/([。！？；])；+/g,"$1")
        : recovered ? "原任务：" + entry.reason : entry.reason || statusText(entry.status) || "暂无详情"
    readonly property string reason: (entry.llm_reason || entry.rule_reason || "").replace(/^规则硬通过[：:]/,"")
    readonly property string evidence: {
        const source=entry.date_source || entry.detail_date_source
        const basis=entry.focus_reason || reason || entry.decision_source || entry.focus || statusText(entry.status)
        return [basis, source ? "日期来自"+source : ""].filter(Boolean).join("  ·  ")
    }
    readonly property color paper: "#fffdf8"
    readonly property color paperLine: "#e9e2d6"
    readonly property color paperText: "#544a42"
    readonly property var host: ApplicationWindow.window
    property bool listOpen:false
    property bool focusMode:false
    readonly property bool showList:listOpen && !focusMode
    property int bodySize:16
    property bool evidenceOpen:true
    property bool detailsOpen:false
    property bool showBody:false
    property var undo:null
    property var beforeSave:({})
    property var scrollTarget:null
    // Fold only a leading portal table with known key/value pairs and a
    // matching title. The source viewer and search still use the raw archive.
    function splitHeader(text, title) {
        const original={text:text,metadata:""}
        if (!text || !title) return original
        const heading=title.replace(/\s/g,"")
        const lines=text.trim().split(/\r?\n/)
        const matchesTitle=line=>!!line && line.replace(/\s/g,"")===heading
        const labels=/^(索引号|分类|主题分类|发布机构|发文机关|发文日期|成文日期|名称|标题|文号|发文字号|效力状态|有效性|发布日期|发布时间)[:：]$/
        let end=0, rows=0, hasIndex=false, hasTitle=false
        for (const line of lines.slice(0,12)) {
            if (!line.trim()) { end++; continue }
            const cells=line.split(/[|｜]/).map(s=>s.replace(/\s/g,""))
            if (cells.length<2 || cells.length%2 || !cells.every((s,i)=>i%2 || labels.test(s))) break
            for (let i=0;i<cells.length;i+=2) {
                if (/^索引号/.test(cells[i])) hasIndex=true
                if (/^(名称|标题)/.test(cells[i])) {
                    if (cells[i+1]!==heading) return original
                    hasTitle=true
                }
            }
            end++
            rows++
        }
        if (rows && !(rows>=2 && hasIndex && (hasTitle || matchesTitle(lines[end])))) return original
        const first=end+(matchesTitle(lines[end]) ? 1 : 0)
        if (!first) return original
        const body=lines.slice(first).join("\n").trim()
        return body ? {text:body,metadata:lines.slice(0,end).join("\n").trim()} : original
    }
    function section(row) {
        if (row.uid<0 || row.group==="removed") return row.group
        return tiers.includes(row.focus) ? row.focus : row.group==="强行业相关" ? tiers[0] : row.group
    }
    function openList() {
        focusMode=false
        listOpen=true
        if(selected) items.positionViewAtIndex(items.currentIndex,ListView.Contain)
    }
    function focusQuery() { openList(); search.forceActiveFocus(); search.selectAll() }
    function editNote() {
        note.text=stateFlags.note || ""
        noteEditor.open()
        note.forceActiveFocus()
    }
    function anchorState() {
        return {key:entry.key,group:group,query:search.text,offset:reader.contentItem.contentY,
                details:detailsOpen,evidence:evidenceOpen,listOpen:showList,bodySize:bodySize,
                listOffset:items.contentY-items.originY}
    }
    function remember() {
        if (report.path && selected) preview.archive.remember(report.path,anchorState())
    }
    function saveRevision() {
        beforeSave=anchorState()
        reportReview.save()
    }
    function restoreSaved() {
        restore("",-1,beforeSave)
        beforeSave=({})
    }
    function restore(query,uid,anchor) {
        undo=null
        scrollTarget=null
        focusMode=false
        listOpen=uid<0
        const last=anchor || preview.archive.position(report.path)
        if(uid!==-1) { choose(uid); return }
        reset(query || last.query || "")
        if (last.key && (!query || query===last.query)) {
            const row=matching.find(r=>r.key===last.key)
            if (row) {
                group=(last.group==="done" || last.group==="later") && decisions[row.reviewKey]===last.group ? last.group : section(row)
                items.currentIndex=entries.findIndex(r=>r.key===last.key)
                items.positionViewAtIndex(items.currentIndex,ListView.Contain)
                detailsOpen=!!last.details
                evidenceOpen=last.evidence!==false
                listOpen=last.listOpen===undefined ? !!search.text || !isArticle : !!last.listOpen
                if (last.bodySize>=14 && last.bodySize<=22) bodySize=last.bodySize
                scrollTarget=last
                positionTimer.restart()
            }
        }
    }
    // Text reflow and the ScrollView's content size settle after the delegate
    // changes. Restore the requested offset after that layout, not before it.
    Timer {
        id:positionTimer;interval:60
        onTriggered:{
            const last=pane.scrollTarget
            pane.scrollTarget=null
            if(!last || last.key!==pane.entry.key)return
            const content=reader.contentItem
            content.contentY=Math.min(Math.max(0,last.offset||0),Math.max(0,content.contentHeight-reader.availableHeight))
            if(last.listOffset!==undefined){
                items.contentY=items.originY+Math.min(Math.max(0,last.listOffset),Math.max(0,items.contentHeight-items.height))
                items.positionViewAtIndex(items.currentIndex,ListView.Contain)
            }
        }
    }
    function supplement(row) { editor.begin(row) }
    function showMatch(word) {
        const body=reportReview.archivedBody(entry.uid)
        if(body)documentViewer.showBody(entry.title,entry.url,body,word)
        else preview.toast("存档正文已不可用，请核对原文")
    }
    function move(step) {
        if(!items.count)return
        items.currentIndex=Math.min(items.count-1,Math.max(0,items.currentIndex+step))
        items.positionViewAtIndex(items.currentIndex,ListView.Contain)
    }
    function flag(status) {
        if(!selected)return
        openList()
        const pos=items.currentIndex
        undo={uid:entry.uid,key:entry.reviewKey,value:decision,group:group}
        preview.archive.mark(entry.reviewKey,"review",status)
        if(statusGroup) {
            items.currentIndex=Math.min(pos,entries.length-1)
            if (items.count) items.positionViewAtIndex(items.currentIndex,ListView.Contain)
        } else if(status) move(1)
    }
    function restoreFlag() {
        if(!undo)return
        preview.archive.mark(undo.key,"review",undo.value)
        group=undo.group
        const pos=entries.findIndex(r=>r.uid===undo.uid)
        if(pos<0) choose(undo.uid)
        else { items.currentIndex=pos; items.positionViewAtIndex(pos,ListView.Contain) }
        undo=null
    }
    function star() { if(entry.key)preview.archive.mark(entry.key,"star",stateFlags.star?"":"yes") }
    readonly property bool keyboardEnabled:visible && enabled && !editor.visible && !noteEditor.visible && !documentViewer.visible
        && !upgradeDialog.visible && !groupMenu.visible && !sizeMenu.visible
    readonly property bool shortcuts:keyboardEnabled && !search.activeFocus && !!selected
    Shortcut { sequences:[StandardKey.Find];enabled:pane.keyboardEnabled;onActivated:pane.focusQuery() }
    Shortcut { sequence:"J";enabled:pane.shortcuts;onActivated:pane.move(1) }
    Shortcut { sequence:"K";enabled:pane.shortcuts;onActivated:pane.move(-1) }
    Shortcut { sequence:"S";enabled:pane.shortcuts && pane.isArticle;onActivated:pane.star() }
    Shortcut { sequence:"H";enabled:pane.shortcuts;onActivated:pane.flag(decision==="later"?"":"later") }
    Shortcut { sequence:"D";enabled:pane.shortcuts;onActivated:pane.flag(decision==="done"?"":"done") }
    Shortcut { sequences:[StandardKey.Undo];enabled:pane.keyboardEnabled && !search.activeFocus && !!pane.undo;onActivated:pane.restoreFlag() }
    Connections {
        target: reportReview
        function onRecovered(row) { if(pane.entry.uid===row.uid){pane.recovered=row; reader.contentItem.contentY=0} }
    }
    readonly property var matching: {
        let keyword = search.text.trim().toLowerCase()
        return (report.rows || []).filter(r => !keyword ||
            [r.title,r.source_name,r.summary,r.column,r.related_directions,r.publish_date,r.url,r.document_number,r.focus,r.region]
                .join(" ").toLowerCase().includes(keyword))
    }
    readonly property var counts: {
        let result = {}
        for (const r of matching) {
            const key=section(r)
            result[key] = (result[key] || 0) + 1
            const status=decisions[r.reviewKey]
            if (status) result[status]=(result[status]||0)+1
        }
        return result
    }
    readonly property var entries: matching.filter(r => statusGroup ? decisions[r.reviewKey]===group : section(r)===group)
    readonly property var selected: entries[items.currentIndex] || null
    readonly property var entry: selected || ({})
    readonly property bool editable: !!selected && isArticle
    readonly property bool linked: !!selected && entry.uid < 0 && entry.linked >= 0
    function firstGroup() {
        const found = groups.find(g => counts[g[0]])
        return found ? found[0] : tiers[0]
    }
    function selectGroup(key) {
        group = key
        items.currentIndex = entries.length ? 0 : -1
        items.positionViewAtBeginning()
    }
    function reset(query) {
        search.text = query
        if (!matching.length) search.clear()
        selectGroup(firstGroup())
    }
    function choose(uid,keepQuery=false) {
        if (!keepQuery || !matching.some(r=>r.uid===uid)) search.clear()
        let row = matching.find(r => r.uid === uid)
        if (!row) { selectGroup(firstGroup()); return }
        group = section(row)
        items.currentIndex = entries.findIndex(r => r.uid === uid)
        items.positionViewAtIndex(items.currentIndex, ListView.Contain)
    }
    function revert() {
        const uid = entry.uid
        reportReview.remove(uid,true)
        choose(uid,true)
    }
    function removeEntry() {
        let pos = items.currentIndex
        reportReview.remove(entry.uid,false)
        items.currentIndex = Math.min(pos,entries.length - 1)
    }
    function label(day) { return day ? day.substring(5).replace("-", "/") : "" }
    function shortAgency(value) { return (value || "").replace(/^中华人民共和国/,"") }
    function statusText(value) {
        return ({included:"已收录", excluded:"内容不符", unjudged:"尚未判定",out_of_range:"统计期外", historical_hint:"仅有期前线索",
                 llm_failed:"复判未完成",detail_failed:"待核查",pending:"未完成"})[value] || ""
    }
    function issueAdvice(key) {
        return ({body:"原页面未取得可用正文。请先核对原文，再决定是否补录。",
                 column:"本次采集未能确认栏目的有效内容，不代表该栏目没有更新。",
                 date:"尚无足够证据确认本期发布日期，未自动收录。",
                 model:"模型没有完成判断，不代表文章不符合收录要求。",
                 unjudged:"本次未启用模型，规则不能确定是否收录。",
                 missing:"采集时原地址失效。可从发布机构的栏目查找新地址。",
                 history:"只找到早于本期的日期线索，尚未证实网页发布日期。",
                 boundary:"列表日期靠近统计期，已进入额外核查流程。",other:"未能完成该页面的核查。"
                })[key] || ""
    }
    onSelectedChanged: {
        recovered=null
        evidenceOpen=true
        detailsOpen=false
        showBody=false
        readTimer.restart()
        if (reader.contentItem) reader.contentItem.contentY = 0
    }
    Timer {
        id:readTimer;interval:600
        onTriggered:if(pane.visible && pane.entry.key && !pane.stateFlags.read)
            preview.archive.mark(pane.entry.key,"read","yes")
    }
    component LabelText: Text {
        textFormat: Text.PlainText; color: Pearl.ink; font.pixelSize: 13
    }
    component Meta: LabelText { color: Pearl.muted; font.pixelSize: 12; elide:Text.ElideRight }
    component Rule: Rectangle { Layout.fillWidth: true; implicitHeight: 1; color: Pearl.line }
    component Fact: RowLayout {
        property string caption
        property string value
        visible: !!value; Layout.fillWidth: true; spacing: 12
        Meta { text: parent.caption; Layout.preferredWidth: 68; Layout.alignment: Qt.AlignTop }
        LabelText { text: parent.value; font.pixelSize: 12; Layout.fillWidth: true; Layout.minimumWidth: 0; wrapMode: Text.WrapAnywhere }
    }
    component Divider: Rectangle {
        implicitWidth:1; implicitHeight:16; color:pane.paperLine
        Layout.leftMargin:6; Layout.rightMargin:6
    }
    component Tool: AppButton { tone:"ghost"; compact:true }
    Rectangle { anchors.fill:parent; color:pane.paper }
    ColumnLayout {
        anchors.fill:parent; spacing:0
        RowLayout {
            Layout.fillWidth:true; Layout.leftMargin:compact ? 20 : 36; Layout.rightMargin:compact ? 20 : 42
            Layout.preferredHeight:64; spacing:8
            readonly property bool compact:pane.width<1100
            Tool {
                objectName:"toggleReviewList"; iconName:"panel-left"; hint:pane.showList ? "收起复核列表" : "显示复核列表"
                onClicked: {
                    if(pane.showList) { pane.listOpen=false; pane.forceActiveFocus() }
                    else pane.openList()
                }
            }
            Divider {}
            Tool {
                objectName:"reviewBack"; iconName:"arrow-left"
                text:pane.host && pane.host.comparing ? "返回对照" : pane.host && pane.host.pageTitles
                    ? "返回"+pane.host.pageTitles[pane.host.section] : "返回"
                onClicked:pane.back()
            }
            Item { Layout.fillWidth:true }
            LabelText { visible:dirty; text:(report.edits || 0)+" 项修改"; font.pixelSize:12; color:Pearl.active }
            AppButton {
                objectName:"reviewSave"; visible:dirty; iconName:"check"; text:reportReview.busy ? "正在生成" : "另存修订版"
                tone:"primary"; onClicked:pane.saveRevision()
            }
            Divider { visible:dirty }
            Meta { text:(items.currentIndex+1)+" / "+items.count; Layout.rightMargin:7 }
            Tool { objectName:"reviewPrevious"; iconName:"chevron-left"; hint:"上一篇"; enabled:items.currentIndex>0; onClicked:pane.move(-1) }
            Tool { objectName:"reviewNext"; iconName:"chevron-right"; hint:"下一篇"; enabled:items.currentIndex>=0 && items.currentIndex<items.count-1; onClicked:pane.move(1) }
            Divider {}
            Tool {
                id:fontTool; objectName:"reviewFont"; iconName:"type"; hint:"阅读字号"
                onClicked:sizeMenu.open()
                Popup {
                    id:sizeMenu; y:fontTool.height+6; x:(fontTool.width-width)/2; padding:10
                    background:Rectangle { color:Pearl.surface; border.color:Pearl.line; radius:6 }
                    contentItem:RowLayout {
                        Tool { objectName:"smallerText"; iconName:"minus"; hint:"减小字号"; enabled:pane.bodySize>14; onClicked:pane.bodySize-=2 }
                        LabelText { text:pane.bodySize+" px"; Layout.preferredWidth:50; horizontalAlignment:Text.AlignHCenter }
                        Tool { objectName:"largerText"; iconName:"plus"; hint:"增大字号"; enabled:pane.bodySize<22; onClicked:pane.bodySize+=2 }
                    }
                }
            }
            Tool {
                visible:pane.isArticle; objectName:"reviewStar"; iconName:stateFlags.star ? "bookmark-check" : "bookmark"
                hint:stateFlags.star ? "取消收藏" : "收藏"; onClicked:pane.star()
            }
            Tool {
                objectName:"reviewNote"; iconName:"pencil-line"; hint:stateFlags.note ? "编辑本地批注" : "写批注"
                enabled:!!pane.selected; onClicked:pane.editNote()
            }
            Tool {
                objectName:"reviewFocus"; iconName:pane.focusMode ? "minimize" : "maximize"
                hint:pane.focusMode ? "退出专注" : "专注阅读"; enabled:!!pane.selected
                onClicked:{ pane.focusMode=!pane.focusMode; pane.forceActiveFocus() }
            }
            AppButton {
                id:linkButton; objectName:"reviewLink"; iconName:"arrow-up-right"; tone:"primary"; Layout.leftMargin:8
                text:entry.group==="column" ? "打开栏目" : "查看原文"; enabled:!!entry.url; onClicked:preview.openSite(entry.url)
                background:Rectangle {
                    radius:6; color:linkButton.hovered || linkButton.down ? Pearl.active : "#b35435"
                    border.width:linkButton.visualFocus ? 2 : 0; border.color:Pearl.active
                }
            }
        }
        Rule { color:pane.paperLine }
        RowLayout {
            Layout.fillHeight:true; Layout.fillWidth:true; spacing:0
            Popup {
                id:groupMenu; parent:groupButton; y:groupButton.height+4
                width:groupButton.width; height:Math.min(580, pane.height-246); padding:2
                background:Rectangle { color:Pearl.surface; radius:6; border.color:Pearl.line }
                contentItem:ScrollView {
                    id:rail; clip:true; contentWidth:availableWidth; ScrollBar.horizontal.policy:ScrollBar.AlwaysOff
                    Column {
                        x:12; width:rail.availableWidth-24; spacing:2; bottomPadding:14
                        Repeater {
                            model:pane.groups
                            delegate: Column {
                                id: section
                                required property var modelData
                                readonly property string key:modelData[0]
                                readonly property bool active:group===key
                                width:parent.width
                                visible: !["model","unjudged","removed","other","boundary"].includes(key) || !!counts[key] || active
                                Meta { visible:!!text; text:section.modelData[3]; leftPadding:12; topPadding:20; bottomPadding:9; font.weight:Font.Medium }
                                AbstractButton {
                                    id: cat; objectName:"reviewGroup"+section.key
                                    Accessible.name: section.modelData[1]; width:parent.width; height:39; padding:0; hoverEnabled:true
                                    onClicked:{pane.selectGroup(section.key); groupMenu.close()}
                                    background: Rectangle {
                                        radius:6; color:section.active ? Pearl.soft : cat.hovered ? Pearl.neutral : "transparent"
                                        border.width:cat.visualFocus ? 1 : 0; border.color:Pearl.frame
                                    }
                                    contentItem: Item {
                                        RowLayout {
                                            anchors.fill: parent; anchors.leftMargin:11; anchors.rightMargin:12; spacing:9
                                            Icon { name:section.modelData[2]; tint:section.active ? Pearl.active : Pearl.muted; width:15; height:15 }
                                            LabelText { text:section.modelData[1]; Layout.fillWidth:true; font.weight:section.active ? Font.DemiBold : Font.Normal; color:section.active ? Pearl.active : Pearl.ink }
                                            Meta { text:counts[section.key] || 0; color:section.active ? Pearl.active : Pearl.muted }
                                        }
                                    }
                                }
                            }
                        }
                        Column {
                            visible:!!report.llm && report.llm.candidate_count > 0
                            width:parent.width; spacing:6; leftPadding:12; topPadding:20
                            Meta {text:"模型复判";font.weight:Font.Medium}
                            Meta {text:"缓存命中  " + ((report.llm || {}).cache_hit_count || 0) + " 次"}
                            Meta {text:"新请求  " + ((report.llm || {}).http_request_count || 0) + " 次"}
                        }
                    }
                }
            }
            Rectangle {
                id:listPanel; visible:pane.showList
                color:Pearl.surface; Layout.preferredWidth:Math.max(288,Math.min(372,Math.round(pane.width*.30))); Layout.fillHeight:true
                ColumnLayout {
                    anchors.fill:parent; spacing:0
                    RowLayout {
                        Layout.fillWidth:true; Layout.leftMargin:18; Layout.rightMargin:16; Layout.topMargin:14
                        LabelText { text:report.revision ? "修订版复核" : "周报复核"; font.pixelSize:16; font.weight:Font.DemiBold }
                        Item { Layout.fillWidth:true }
                        Meta { text:(report.total || 0)+" 篇收录" }
                        Tool { objectName:"reviewUndo";iconName:"rotate-ccw";hint:"撤销上次核查标记";visible:!!undo;onClicked:pane.restoreFlag() }
                    }
                    Meta { Layout.leftMargin:18; Layout.topMargin:6; text:Pearl.period(report) }
                    Meta {
                        visible:!!text; Layout.leftMargin:18; Layout.topMargin:4
                        text:[report.siteCount ? report.siteCount+" 个站点" : "",report.elapsed].filter(Boolean).join("  ·  ")
                    }
                    Field {
                        id:search; objectName:"reviewSearch"; Layout.fillWidth:true; Layout.margins:16; leftPadding:35;rightPadding:34
                        placeholderText:"搜索本期标题、部门和摘要"
                        Icon { x:11; anchors.verticalCenter:parent.verticalCenter; name:"search"; width:15; height:15 }
                        AppButton { visible:search.text.length>0; tone:"ghost"; compact:true; iconName:"x"; hint:"清除搜索"
                            anchors.right: parent.right; anchors.verticalCenter:parent.verticalCenter; onClicked:search.clear() }
                        onTextChanged: Qt.callLater(function(){
                            if(!pane.counts[pane.group]) pane.selectGroup(pane.firstGroup())
                            else if(search.activeFocus) pane.selectGroup(pane.group)
                        })
                    }
                    AbstractButton {
                        id:groupButton; objectName:"reviewGroups"; Accessible.name:"切换复核分组"
                        Layout.fillWidth:true; Layout.leftMargin:12; Layout.rightMargin:12; Layout.bottomMargin:10
                        implicitHeight:34; hoverEnabled:true; padding:8; onClicked:groupMenu.open()
                        background:Rectangle { radius:5; color:groupButton.hovered || groupButton.visualFocus ? Pearl.soft : "transparent" }
                        contentItem:RowLayout {
                            LabelText { text:(groups.find(g=>g[0]===group)||[])[1] || ""; font.weight:Font.DemiBold; color:Pearl.active }
                            Icon { name:"chevron-down"; width:15; height:15; tint:Pearl.active }
                            Item { Layout.fillWidth:true }
                            Meta { text:items.count+" 条" }
                        }
                    }
                    Rule {}
                    ListView {
                        id:items; objectName:"reviewItems"; Layout.fillHeight:true; Layout.fillWidth:true
                        model:pane.entries; clip:true; boundsBehavior:Flickable.StopAtBounds; keyNavigationEnabled:true
                        ScrollBar.vertical:ScrollBar { width:7 }
                        delegate: AbstractButton {
                            id: row
                            required property int index; required property var modelData
                            readonly property var flags:pane.marks[modelData.key] || ({})
                            readonly property string marked:pane.decisions[modelData.reviewKey] || ""
                            readonly property bool chosen:ListView.isCurrentItem
                            objectName:"reviewRow"+index; Accessible.name:modelData.title || "未命名"
                            width:items.width; height: rowText.implicitHeight+30; padding:0; hoverEnabled:true
                            onClicked:{ items.currentIndex=index;items.forceActiveFocus() }
                            background:Rectangle {
                                color:row.chosen ? Pearl.soft : row.hovered ? Pearl.paper : Pearl.surface
                                Rectangle { width:3; height:parent.height; visible:row.chosen; color:Pearl.accent }
                                Rectangle { height:1; color:Pearl.faint; anchors.bottom:parent.bottom; width:parent.width }
                            }
                            contentItem:Item {
                                ColumnLayout {
                                    id:rowText; anchors {left:parent.left;right:parent.right;verticalCenter:parent.verticalCenter;leftMargin:20;rightMargin:18}
                                    spacing:8
                                    LabelText {
                                        text:row.modelData.title || "未命名"; Layout.fillWidth:true; Layout.minimumWidth:0; Layout.preferredWidth:0
                                        font.pixelSize:14; font.weight:row.chosen ? Font.DemiBold : Font.Normal; lineHeight:1.22
                                        wrapMode:Text.WrapAnywhere; maximumLineCount:2; elide:Text.ElideRight; color:row.chosen ? Pearl.active : Pearl.ink
                                    }
                                    RowLayout {
                                        Layout.fillWidth:true; spacing:9
                                        Meta { text:pane.shortAgency(row.modelData.source_name); Layout.fillWidth:true; Layout.minimumWidth:0; elide:Text.ElideRight }
                                        Icon {name:"bookmark-check";width:14;height:14;tint:Pearl.active;visible:!!row.flags.star}
                                        Icon {name:"pencil-line";width:13;height:13;tint:Pearl.active;visible:!!row.flags.note}
                                        Meta {visible:!!row.marked || !!row.flags.read;text:row.marked==="done"?"已核对":row.marked==="later"?"暂缓":"已读";color:row.marked==="done"?Pearl.verified:row.marked?Pearl.caution:Pearl.muted}
                                        Meta { text:row.modelData.modified ? "已修改" : pane.label(row.modelData.publish_date || row.modelData.detail_date || row.modelData.list_date)
                                               color:row.modelData.modified ? Pearl.accent : Pearl.muted }
                                    }
                                }
                            }
                        }
                        Meta { anchors.centerIn:parent; visible:items.count===0; text:search.text ? "本组没有匹配条目" : "本组暂无条目" }
                    }
                    Rule {}
                    RowLayout {
                        Layout.fillWidth:true; Layout.margins:12; spacing:5
                        Tool { objectName:"reviewAdd"; iconName:"plus"; text:"补录"; onClicked:editor.begin(null) }
                        Item { Layout.fillWidth:true }
                        Tool {
                            objectName:"rebuildReport"; visible:!dirty && report.upgradable>0; iconName:"file-diff"
                            hint:"按本地存档正文另存新版"; onClicked:upgradeDialog.open()
                        }
                        AppButton {
                            objectName:"reviewOpenPdf"; iconName:"external-link"; text:dirty ? "查看原 PDF" : "打开 PDF"
                            compact:true; onClicked:preview.openFile(report.path)
                        }
                    }
                }
            }
            Rectangle { visible:pane.showList; width:1; Layout.fillHeight:true; color:pane.paperLine }
            Rectangle {
                Layout.fillWidth:true; Layout.fillHeight:true; color:pane.paper
                ColumnLayout {
                    anchors.fill:parent; spacing:0; visible:!!pane.selected
                    ScrollView {
                        id:reader; objectName:"reviewReader"; Layout.fillWidth:true; Layout.fillHeight:true;clip:true
                        ScrollBar.horizontal.policy:ScrollBar.AlwaysOff; contentWidth:availableWidth
                        ColumnLayout {
                            id:article
                            readonly property bool narrow:reader.availableWidth<740
                            readonly property int titleSize:narrow ? 25 : 29
                            width:Math.min(732,Math.max(0,reader.availableWidth-(narrow ? 56 : 88)))
                            x:Math.round((reader.availableWidth-width)/2)
                            spacing:14
                            RowLayout {
                                Layout.topMargin:article.narrow ? 30 : 48; Layout.fillWidth:true; spacing:14
                                Rectangle {
                                    color:Pearl.soft; radius:4; implicitWidth:badge.width+18; implicitHeight:24
                                    LabelText {
                                        id:badge; anchors.centerIn:parent; color:Pearl.active; font.weight:Font.Medium
                                        text:entry.uid>=0 ? (entry.official_document_type || entry.kind || entry.category || "文件")
                                            : (entry.column || pane.statusText(entry.status) || "栏目")
                                        width:Math.min(implicitWidth,164); elide:Text.ElideRight
                                    }
                                }
                                LabelText { text:entry.focus || pane.statusText(entry.status); color:"#796f66"; visible:!!text }
                                Tool {
                                    objectName:"reviewAttachments"; visible:!!(entry.attachments || []).length
                                    iconName:"paperclip"; text:"附件 "+(entry.attachments||[]).length
                                    onClicked:{
                                        const view=reader.contentItem
                                        view.contentY=Math.max(0,Math.min(attachmentTitle.y-20,view.contentHeight-reader.availableHeight))
                                    }
                                }
                                Meta { visible:!!pane.decision; text:pane.decision==="done" ? "已核对" : "暂缓"; color:Pearl.active }
                                Item { Layout.fillWidth:true }
                            }
                            TextMetrics {
                                id:titleMetrics; font:title.font; text:title.text
                            }
                            LabelText {
                                id:title; objectName:"reviewTitle"; text:entry.title || ""; color:"#2e2925"
                                font.family:workspaceFonts.serif; font.pixelSize:article.titleSize; font.weight:Font.DemiBold
                                Layout.fillWidth:true; Layout.minimumWidth:0; Layout.preferredWidth:0
                                Layout.maximumWidth:Math.ceil(titleMetrics.advanceWidth/Math.max(1,Math.ceil(titleMetrics.advanceWidth/Math.max(1,article.width))))+article.titleSize
                                wrapMode:Text.Wrap; lineHeightMode:Text.FixedHeight; lineHeight:Math.round(article.titleSize*1.58)
                            }
                            RowLayout {
                                visible:!!entry.source_name || !!entry.publish_date; Layout.fillWidth:true; Layout.topMargin:5; spacing:10
                                Rectangle {
                                    readonly property var department:Pearl.department(entry.source_name || "")
                                    implicitWidth:26; implicitHeight:26; radius:5; color:department[2]
                                    Icon { anchors.centerIn:parent; name:parent.department[0]; tint:parent.department[1]; width:15; height:15 }
                                }
                                LabelText {
                                    text:entry.source_name || ""; visible:!!text; color:pane.paperText
                                    Layout.minimumWidth:0; wrapMode:Text.WrapAnywhere
                                }
                                Rectangle { visible:!!entry.source_name && !!entry.publish_date; implicitWidth:1; implicitHeight:13; color:pane.paperLine }
                                LabelText { visible:!!text; text:entry.publish_date || ""; color:"#796f66" }
                                Item { Layout.fillWidth:true; Layout.preferredWidth:0 }
                            }
                            LabelText {
                                text:entry.document_number || ""; visible:!!text; color:"#796f66"
                                Layout.fillWidth:true; Layout.minimumWidth:0; wrapMode:Text.WrapAnywhere
                            }
                            AbstractButton {
                                visible:!!stateFlags.note && !pane.focusMode
                                Layout.fillWidth:true; Layout.minimumWidth:0; Layout.preferredWidth:0; padding:16
                                Accessible.name:"编辑本地批注"; onClicked:pane.editNote()
                                background:Rectangle { color:Pearl.soft; radius:6 }
                                contentItem:RowLayout {
                                    spacing:10
                                    Icon { name:"pencil-line"; width:15; height:15; tint:Pearl.active; Layout.alignment:Qt.AlignTop }
                                    LabelText {
                                        text:stateFlags.note || ""; Layout.fillWidth:true; Layout.minimumWidth:0
                                        wrapMode:Text.WrapAnywhere; lineHeight:1.35; color:pane.paperText
                                    }
                                }
                            }
                            Rectangle {
                                visible:!!pane.evidence && !pane.focusMode
                                Layout.fillWidth:true; Layout.topMargin:14; implicitHeight:evidenceCol.implicitHeight+30
                                color:"#faf5ed"; radius:6
                                Rectangle { width:3; height:parent.height; color:Pearl.accent }
                                ColumnLayout {
                                    id:evidenceCol; x:22; y:15; width:parent.width-42; spacing:5
                                    AbstractButton {
                                        objectName:"reviewEvidence"; Layout.fillWidth:true; implicitHeight:22; padding:0
                                        Accessible.name:pane.isArticle ? "收录依据" : "核查依据"
                                        onClicked:pane.evidenceOpen=!pane.evidenceOpen
                                        contentItem:RowLayout {
                                            spacing:8
                                            Icon { name:"text-quote"; width:16; height:16; tint:Pearl.accent }
                                            LabelText {
                                                text:pane.isArticle ? "收录依据" : "核查依据"; color:Pearl.active
                                                font.weight:Font.Medium; Layout.fillWidth:true
                                            }
                                            Icon { name:"chevron-down"; rotation:pane.evidenceOpen ? 180 : 0; width:15; height:15 }
                                        }
                                    }
                                    LabelText {
                                        visible:pane.evidenceOpen; text:pane.evidence; color:pane.paperText
                                        Layout.fillWidth:true; Layout.minimumWidth:0; Layout.preferredWidth:0
                                        wrapMode:Text.WrapAnywhere; lineHeightMode:Text.FixedHeight; lineHeight:21
                                    }
                                }
                            }
                            LabelText {
                                visible:!pane.reading || !!recovered; Layout.topMargin:12
                                text:entry.uid>=0 ? "报告摘要" : "核查记录"; color:Pearl.active; font.weight:Font.DemiBold
                            }
                            ReaderProse {
                                objectName:"reviewProse"; Layout.topMargin:pane.reading && !recovered ? 12 : 0
                                content:pane.reading && !recovered ? pane.reading : pane.summary
                                sizePx:pane.bodySize
                            }
                            LabelText {
                                visible:!!text; text:linked ? "该网址已在本期清单中，以上为原任务记录。" : recovered ? "本次重新提取，尚未应用" : pane.issueAdvice(entry.group); color:Pearl.active
                                Layout.fillWidth:true; Layout.minimumWidth:0; wrapMode:Text.WrapAnywhere; lineHeight:1.4
                            }
                            ReaderProse {
                                visible:!!recovered; content:recovered ? (showBody ? recovered.body : recovered.summary || "未能生成可靠摘要") : ""
                                sizePx:pane.bodySize
                            }
                            RowLayout {
                                visible:!!recovered;Layout.fillWidth:true
                                Tool {text:showBody?"返回新摘要":"查看正文";onClicked:showBody=!showBody}
                                AppButton {text:"采用新摘要";iconName:"check";compact:true;visible:pane.editable
                                    onClicked:editor.begin(Object.assign({},entry,{summary:recovered.summary}))}
                                Tool {iconName:"x";hint:"放弃重取结果";onClicked:pane.recovered=null}
                            }
                            DeskText { id:attachmentTitle; text:"附件  "+(entry.attachments||[]).length; visible:!!(entry.attachments||[]).length; color:Pearl.active; font.weight:Font.DemiBold }
                            Repeater {
                                model:entry.attachments || []
                                delegate:RowLayout {
                                    required property var modelData
                                    required property int index
                                    visible:!!modelData && !!modelData.url; Layout.fillWidth:true
                                    Icon {name:"paperclip";width:14;height:14;tint:Pearl.muted}
                                    DeskText {text:modelData.name || modelData.url || "";Layout.fillWidth:true;Layout.minimumWidth:0;Layout.preferredWidth:0
                                        wrapMode:Text.WrapAnywhere;maximumLineCount:3;font.pixelSize:13 }
                                    AppButton {text:"预览";compact:true;objectName:"openAttachment"+index;hint:"从网站读取附件并在本地提取文字"
                                        onClicked:documentViewer.showLink(pane.entry.uid,index,modelData) }
                                    Tool {iconName:"external-link";hint:"在浏览器中打开附件";onClicked:preview.openSite(modelData.url)}
                                }
                            }
                            Item {
                                id:inArticle; visible:!pane.focusMode && !pane.showList
                                Layout.fillWidth:true; Layout.preferredHeight:52; Layout.topMargin:10
                            }
                            Fact { caption:"报告摘要"; value:pane.reading && !recovered && !pane.focusMode ? pane.summary : "" }
                            Fact {caption:"施行线索";value:entry.effective_quote || ""}
                            Fact {caption:"截止线索";value:entry.deadline_quote || ""}
                            Repeater {
                                model:entry.personnel_facts||[]
                                delegate:ColumnLayout {
                                    required property var modelData
                                    Layout.fillWidth:true; spacing:7
                                    Fact {caption:"人事决定";value:modelData.name+"  ·  "+modelData.action+"  ·  "+modelData.office}
                                    Fact {caption:"决定原句";value:modelData.quote}
                                    Fact {caption:"任职时间";value:modelData.effective_quote||""}
                                }
                            }
                            AppButton {
                                visible:!!entry.suggestion && pane.editable; objectName:"applyEvidence"
                                text:"按存档原句修订摘要"; iconName:"pencil-line";compact:true
                                onClicked:editor.begin(Object.assign({},entry,{summary:entry.suggestion}))
                            }
                            Rule { color:pane.paperLine; visible:pane.isArticle && !!(pane.document.related||[]).length }
                            Repeater {
                                model:pane.isArticle ? pane.document.related || [] : []
                                delegate:DeskButton {
                                    required property var modelData
                                    Layout.fillWidth:true;Layout.minimumWidth:0; Layout.preferredWidth:0;implicitHeight:32
                                    enabled:!pane.dirty || modelData.path===report.path
                                    Accessible.name:modelData.title;hint:modelData.title
                                    contentItem:Meta { text:"同主题    "+parent.modelData.title;color:Pearl.active }
                                    onClicked:{
                                        if(modelData.path===report.path)pane.choose(modelData.uid)
                                        else {pane.remember();pane.review(modelData.path,modelData.uid)}
                                    }
                                }
                            }
                            Rule { color:pane.paperLine }
                            Tool { objectName:"reviewDetails"; text:"判定依据";iconName:detailsOpen?"chevron-down":"chevron-right";onClicked:detailsOpen=!detailsOpen }
                            Fact { caption:"列表日期"; value:entry.list_date && (detailsOpen||entry.list_date!==entry.publish_date)? entry.list_date : "" }
                            Fact { caption:"详情日期"; value:detailsOpen || entry.article_date!==entry.publish_date || !!entry.detail_date ? entry.article_date || entry.detail_date || "" : "" }
                            Fact { caption:"日期来源"; value:entry.date_source || entry.detail_date_source || "" }
                            Fact { caption:"日期引文"; value:entry.date_review_quote || "" }
                            Fact { caption:"报告分类"; value:detailsOpen && pane.isArticle ? entry.group || "" : "" }
                            Fact { caption:"分类依据"; value:detailsOpen ? entry.focus_basis || "" : "" }
                            Fact { caption:"原版摘要"; value:detailsOpen && entry.incompleteSummary ? entry.summary || "" : "" }
                            Fact { caption:"收录依据"; value:detailsOpen ? entry.decision_source || "" : "" }
                            Fact { caption:"判断理由"; value:detailsOpen ? pane.reason : "" }
                            Fact { caption:"涉及方向"; value:detailsOpen ? entry.related_directions || "" : "" }
                            Fact { objectName:"reviewMetadata"; caption:"网页元数据"; value:detailsOpen ? pane.articleParts.metadata : "" }
                            Fact { caption:"网页地址"; value:detailsOpen ? entry.url || "" : "" }
                            Meta { text:"收录于  "+Pearl.period(report)+"  政策周报"; visible:pane.isArticle; Layout.bottomMargin:50 }
                            Item { Layout.preferredHeight:10 }
                        }
                    }
                    Rule { visible:pane.showList; color:pane.paperLine }
                    Item {
                        id:actionDock; visible:pane.showList
                        Layout.fillWidth:true; Layout.leftMargin:16; Layout.rightMargin:16; Layout.preferredHeight:58
                    }
                }
                Meta { anchors.centerIn:parent; visible:!pane.selected; text:search.text && !matching.length ? "未找到相关内容" : "暂无可阅读的条目" }
            }
        }
    }
    // Keep one set of actions: at the end of the article for reading,
    // pinned below it for repeated decisions with the list open.
    RowLayout {
        parent:pane.showList ? actionDock : inArticle
        anchors.fill:parent; spacing:5
        Tool {
            objectName:"readStorage"; iconName:"book-open-text"; text:"存档正文"; visible:!!pane.archived
            hint:"查找正文或核对原始换行"
            onClicked:documentViewer.showBody(entry.title,entry.url,pane.archived)
        }
        Tool { objectName:"reviewEdit"; visible:pane.editable; text:"编辑"; iconName:"sliders-horizontal"; onClicked:editor.begin(entry) }
        Tool {
            objectName:"reviewRecover"; visible:(pane.editable || ["body","date","unjudged","model"].includes(entry.group)) && !linked && !recovered && !!entry.url
            iconName:"refresh-cw"; text:pane.archived ? "" : reloading ? "提取中" : "重取正文"; hint:"从网站重取正文"
            onClicked:reportReview.recover(entry.uid)
        }
        Tool { visible:!!entry.modified; iconName:"rotate-ccw"; hint:"撤销本条修改"; onClicked:pane.revert() }
        Tool { objectName:"reviewRemove"; visible:pane.editable; iconName:"minus"; hint:"从本次修订中移除"; onClicked:pane.removeEntry() }
        Tool { visible:linked; text:"查看收录"; iconName:"file-text"; onClicked:pane.choose(entry.linked) }
        Tool { visible:!linked && entry.uid<0 && entry.group!=="column" && entry.status!=="included"; text:"人工补录"; iconName:"plus"; onClicked:editor.begin(recovered || entry) }
        Item { Layout.fillWidth:true }
        Tool { objectName:"reviewDefer"; iconName:"clock-3"; text:decision==="later"?"取消暂缓":"暂缓"; onClicked:pane.flag(decision==="later"?"":"later") }
        AppButton {
            objectName:"reviewConfirm"; compact:true; iconName:"check-check"; text:decision==="done"?"已核对":"核对并下一条"
            tone:decision==="done" ? "default" : "ghost"; onClicked:pane.flag(decision==="done"?"":"done")
        }
    }
    ReviewEditor { id:editor; onCommitted:function(uid){pane.choose(uid,true)} }
    DocumentViewer { id:documentViewer; bodySize:pane.bodySize }
    Dialog {
        id:upgradeDialog;objectName:"upgradeDialog"
        parent:Overlay.overlay;anchors.centerIn:parent;modal:true;width:485;padding:24
        background:Rectangle {color:Pearl.surface;radius:8;border.color:Pearl.line}
        contentItem:ColumnLayout {
            spacing:16
            DeskText {headline:true;text:"按存档正文另存新版？"}
            DeskText {text:"本期 "+(report.total||0)+" 篇收录中，有 "+(report.upgradable||0)+" 篇可按存档正文重新整理分类和证据。缺失的人事摘要将用能核实的任免原句补齐。"
                Layout.fillWidth:true;Layout.minimumWidth:0;Layout.preferredWidth:0;wrapMode:Text.WrapAnywhere;lineHeight:1.45}
            DeskText {text:"仅使用本地数据，不重新采集或调用模型。原报告和人工确认的分类保持不变。"
                Layout.fillWidth:true;Layout.minimumWidth:0;Layout.preferredWidth:0;wrapMode:Text.WrapAnywhere;muted:true;lineHeight:1.35}
            RowLayout {
                Layout.fillWidth:true
                Item {Layout.fillWidth:true}
                AppButton {text:"取消";onClicked:upgradeDialog.close()}
                AppButton {objectName:"approveRebuild";text:"生成新版";iconName:"file-diff";tone:"primary"
                    onClicked:{pane.beforeSave=pane.anchorState();upgradeDialog.close();reportReview.rebuild()} }
            }
        }
    }
    Dialog {
        id:noteEditor;objectName:"noteEditor";parent:Overlay.overlay;modal:true;anchors.centerIn:parent
        closePolicy:note.text!==(pane.stateFlags.note||"") ? Popup.NoAutoClose : Popup.CloseOnEscape
        width:520;height:310;padding:22
        background:Rectangle {color:pane.paper;border.color:pane.paperLine;radius:8}
        contentItem:ColumnLayout {
            spacing:14
            DeskText {headline:true;text:"本地批注"}
            DeskText {text:pane.entry.title||"";Layout.fillWidth:true; Layout.minimumWidth:0;muted:true}
            ScrollView {
                Layout.fillHeight:true;Layout.fillWidth:true;clip:true;contentWidth:availableWidth
                TextArea { id:note;objectName:"noteText";wrapMode:TextEdit.Wrap;selectByMouse:true;textFormat:TextEdit.PlainText;padding:12
                    color:Pearl.ink;background:Rectangle {color:Pearl.surface;border.color:note.activeFocus ? Pearl.accent : Pearl.line;radius:6} }
            }
            RowLayout {
                Layout.fillWidth:true
                DeskText {text:note.text.length+" / 4000";muted:true;color:note.text.length>4000?Pearl.critical:Pearl.muted;Layout.fillWidth:true}
                AppButton {text:"取消";onClicked:noteEditor.close()}
                AppButton {text:note.text.trim()?"保存批注":"移除批注";tone:"primary";objectName:"noteSave"
                    enabled:note.text.length<=4000 && (!!note.text.trim() || !!pane.stateFlags.note)
                    onClicked:{preview.archive.mark(pane.entry.key,"note",note.text.trim());noteEditor.close()} }
            }
        }
    }
}
