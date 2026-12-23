import QtQuick
import QtQuick.Layouts
import QtQuick.Controls
import "Pearl.js" as Pearl

Item {
    id: library
    objectName:"documentLibrary"
    signal review(string path,int uid)
    signal openMatch(string path,int uid,string edition,string word)
    property bool showReports:false
    readonly property var catalogue:preview.archive.content
    readonly property var documents:catalogue.documents || []
    readonly property var marks:preview.archive.marks
    readonly property var topics:preview.archive.topics
    readonly property var agencies:catalogue.agencies || []
    readonly property var favorites:preview.archive.favorites
    readonly property bool narrow:width<1120
    property string fromDate:""
    property string toDate:""
    property string expanded:""
    property var compareFirst:null
    readonly property var criteria:({
        query:search.text.trim(),region:region.selection,
        agency:agency.selection,focus:category.selection,
        start:fromDate,end:toDate,starred:starred.checked,reading:statusBox.selection,
        includeBody:includeBody.checked && !!search.text.trim()
    })
    readonly property string caption:[criteria.query,criteria.region,criteria.agency,criteria.focus,
        criteria.start||criteria.end?(criteria.start||"…")+" 至 "+(criteria.end||"…"):"",criteria.starred?"收藏":"",criteria.reading,
        criteria.includeBody?"含正文":""].filter(Boolean).join(" · ")
    readonly property string bodyQuery:criteria.includeBody?criteria.query:""
    readonly property var bodyResult:preview.archive.bodySearch
    readonly property bool scanning:!!bodyQuery && (bodyResult.query!==bodyQuery || !!bodyResult.loading)
    readonly property var bodyHits:bodyQuery && !scanning ? bodyResult.matches||{} : ({})
    function scheduleSearch(){
        searchDelay.stop()
        if(bodyQuery) searchDelay.start()
        else if (bodyResult.query) preview.archive.searchBodies("")
    }
    Timer {id:searchDelay;interval:250;onTriggered:preview.archive.searchBodies(library.bodyQuery)}
    onBodyQueryChanged:scheduleSearch()
    readonly property var sameTopic:topics.find(t=>Object.keys(criteria).every(k=>(criteria[k]||"")===(t[k]||"")))
    readonly property var results:{
        const t=criteria
        const words=t.query.toLowerCase().split(/\s+/).filter(Boolean)
        if (!caption) return documents
        let hits=[]
        for (const doc of documents) {
            if (t.starred&&!favorites[doc.key]) continue
            if (t.reading && !Pearl.matchReading(t.reading,marks[doc.key]||{})) continue
            if (!t.includeBody && !words.every(w=>doc.terms.includes(w))) continue
            const match=doc.versions.find(r=>Pearl.matchEdition(r,t,bodyHits[r.reviewKey]?[]:words))
            if (match) hits.push(Object.assign({},doc,match,{bodyHit:bodyHits[match.reviewKey]}))
        }
        return hits.sort((a,b)=>b.date.localeCompare(a.date))
    }
    readonly property string unavailable:[agency,region,category].filter(box=>box.unavailable).map(box=>box.selection).join("、")
    function focusQuery(){ showReports=false;search.forceActiveFocus();search.selectAll() }
    function openTopic(t) {
        showReports=false
        search.text=t.query||""
        for(const [box,key] of [[region,"region"],[category,"focus"],[agency,"agency"],[statusBox,"reading"]])
            box.selection=t[key]||""
        fromDate=t.start||"";toDate=t.end||"";starred.checked=!!t.starred
        includeBody.checked=!!t.includeBody
        expanded=""
        focusQuery()
    }
    function snippet(doc) {
        if (doc.bodyHit) return "存档正文    "+doc.bodyHit.snippet
        if (criteria.reading==="有批注") return (marks[doc.key]?.note || "").replace(/\s+/g, " ")
        const word=criteria.query.toLowerCase().split(/\s+/)[0]||""
        const body=doc.summary.replace(/\s+/g," ").replace(/([。；！？])；+/g,"$1")
        const pos=word?body.toLowerCase().indexOf(word):-1
        return (pos>22?"…"+body.slice(pos-18):body)||doc.reason
    }
    function compare(doc){
        if(!compareFirst){compareFirst=doc;return}
        if(compareFirst.path===doc.path && compareFirst.uid===doc.uid){compareFirst=null;return}
        preview.archive.compareTexts(compareFirst.path,compareFirst.uid,doc.path,doc.uid,compareFirst.edition||"",doc.edition||"")
        versionsDialog.open()
    }
    onDocumentsChanged:{
        if(bodyQuery) scheduleSearch()
        if (!compareFirst) return
        const doc=documents.find(r=>r.key===compareFirst.key)
        const current=doc && doc.versions.find(v=>v.path===compareFirst.path && v.edition===compareFirst.edition)
        if (!current) preview.toast("对比基准已变化，请重新选择文件")
        compareFirst=current || null
    }
    function toggleStar(doc,saved) {
        const start=listing.contentY-listing.originY
        const filter=caption
        preview.archive.mark(doc.key,"star",saved?"":"yes")
        if(starred.checked)Qt.callLater(function(){
            if(filter===library.caption)
                listing.contentY=listing.originY+Math.max(0,Math.min(start,listing.contentHeight-listing.height))
        })
    }
    onCriteriaChanged:if(listing)listing.positionViewAtBeginning()
    component Selector:ComboBox {
        required property string allLabel
        required property var options
        property string selection:""
        readonly property bool unavailable:!!selection && !options.includes(selection)
        model:[allLabel].concat(options,unavailable?[selection]:[])
        currentIndex:selection?model.indexOf(selection):0
        onActivated:function(index){selection=index>0 ? model[index] : ""}
        implicitHeight:36; font.pixelSize:13; leftPadding:12;rightPadding:30
        indicator:Icon {name:"chevron-down";width:15;height:15;x:parent.width-24;anchors.verticalCenter:parent.verticalCenter}
        background:Rectangle {color:Pearl.surface;radius:6;border.color:parent.visualFocus?Pearl.accent:Pearl.line}
        contentItem:DeskText {text:parent.displayText; font.pixelSize:13}
    }
    component Line:Rectangle {Layout.fillWidth:true;implicitHeight:1;color:Pearl.line}
    ColumnLayout {
        anchors.fill:parent;spacing:0
        RowLayout {
            Layout.fillWidth:true;Layout.margins:20; Layout.leftMargin:28;Layout.rightMargin:28;spacing:9
            Field {
                id:search;objectName:"libraryQuery";Layout.fillWidth:true;Layout.minimumWidth:240
                placeholderText:"标题、文号、部门、摘要";leftPadding:34; rightPadding:35
                Icon {name:"search";x:10;anchors.verticalCenter:parent.verticalCenter;width:16;height:16}
                AppButton { anchors.right:parent.right;anchors.verticalCenter:parent.verticalCenter;visible:!!search.text
                    compact:true;tone:"ghost";iconName:"x";hint:"清除搜索";onClicked:search.clear() }
            }
            Selector {id:region; objectName:"libraryRegion"; Layout.preferredWidth:125; allLabel:"全部地区";options:catalogue.regions||[] }
            Selector {id:category;objectName:"libraryCategory";Layout.preferredWidth:114;allLabel:"全部类别";options:["直接相关","间接相关","泛政务参考","人事任免"]}
            AppButton {
                iconName:"calendar-days";text:fromDate||toDate?"已选日期":"发布日期"
                onClicked:{ dateFrom.value=fromDate;dateTo.value=toDate; dates.open() }
                Popup {
                    id:dates;width:422;height:160;x:parent.width-width;y:parent.height+6;padding:15
                    background:Rectangle {color:Pearl.surface;border.color:Pearl.line;radius:7}
                    contentItem:ColumnLayout{
                        DeskText {text:"发布日期";font.weight:Font.Medium}
                        RowLayout{
                            Layout.fillWidth:true
                            DateField {id:dateFrom;objectName:"libraryFrom";value:"";reducedTransparency:true;Layout.fillWidth:true;Layout.preferredWidth:180}
                            DeskText {text:"至";muted:true}
                            DateField {id:dateTo;objectName:"libraryTo";value:"";reducedTransparency:true;Layout.fillWidth:true;Layout.preferredWidth:180}
                        }
                        RowLayout {
                            Layout.fillWidth:true
                            AppButton {text:"不限";tone:"ghost";onClicked:{fromDate=""; toDate=""; dates.close()}}
                            Item { Layout.fillWidth:true }
                            AppButton {text:"应用日期";tone:"primary";enabled:!dateFrom.value||!dateTo.value||dateFrom.value<=dateTo.value
                                onClicked:{fromDate=dateFrom.value;toDate=dateTo.value;dates.close()}}
                        }
                    }
                }
            }
            AppButton { objectName:"showReports";iconName:"history";text:"历史周报";onClicked:library.showReports=true }
            AppButton {iconName:"refresh-cw";hint:"刷新资料库";onClicked:preview.refreshReports()}
        }
        RowLayout {
            Layout.fillWidth:true; Layout.leftMargin:28;Layout.rightMargin:28;Layout.bottomMargin:15;spacing:9
            Selector { id:agency;objectName:"libraryAgency";Layout.preferredWidth:230;allLabel:"全部机构";options:library.agencies }
            Selector { id:statusBox;objectName:"libraryReading";Layout.preferredWidth:110;allLabel:"阅读状态";options:["未读","已读","有批注"] }
            AppButton { id:starred;objectName:"libraryStars";checkable:true;compact:true;tone:checked?"primary":"ghost";iconName:checked?"bookmark-check":"bookmark";text:"收藏" }
            CheckControl {id:includeBody;objectName:"searchAllBodies";text:"同时搜正文";Layout.leftMargin:6
                ToolTip.visible:hovered;ToolTip.text:"仅查询本地保存的正文，不访问网站";ToolTip.delay:500}
            AppButton { compact:true; text:"重置";tone:"ghost";visible:!!caption;onClicked:library.openTopic({}) }
            Item {Layout.fillWidth:true}
            AppButton { compact:true;iconName:sameTopic?"minus":"plus";visible:!!caption
                text:sameTopic?"移除专题":"保存专题";objectName:"saveTopic"
                onClicked:preview.archive.toggleTopic(sameTopic || Object.assign({label:caption},criteria)) }
            AppButton {
                iconName:"list-filter"; text:"我的专题 "+topics.length;compact:true;enabled:topics.length>0
                onClicked:menu.open()
                Popup {
                    id:menu;width:330; height:Math.min(306,14+topicList.contentHeight);x:parent.width-width;y:parent.height+5;padding:7
                    background:Rectangle {color:Pearl.surface;radius:6;border.color:Pearl.line}
                    contentItem:ListView {
                        id:topicList;model:library.topics;clip:true;ScrollBar.vertical:ScrollBar{width:6}
                        delegate:DeskButton {
                            required property var modelData
                            width:topicList.width-8;height:40;hint:modelData.label;Accessible.name:modelData.label
                            contentItem:DeskText {text:parent.modelData.label;leftPadding:10;font.pixelSize:13}
                            onClicked:{menu.close();library.openTopic(modelData)}
                        }
                    }
                }
            }
        }
        Line {}
        RowLayout {
            Layout.leftMargin:30;Layout.rightMargin:30;Layout.fillWidth:true;Layout.preferredHeight:48
            DeskText { text:results.length+" 份文件";font.weight:Font.DemiBold;objectName:"resultAmount" }
            DeskText { text:"  /  "+results.reduce((s,r)=>s+r.versions.length,0)+" 次收录";muted:true }
            DeskText {visible:!!library.bodyQuery;objectName:"bodyAvailability";muted:true
                text:library.scanning?"正在查找存档正文":library.bodyResult.error||
                    "有正文 "+(library.bodyResult.available||0)+" / "+(library.bodyResult.total||0)+" 次"+
                    (library.bodyResult.skipped?"，"+library.bodyResult.skipped+" 份报告不可读":"")
                color:library.bodyResult.error||library.bodyResult.skipped?Pearl.caution:Pearl.muted }
            DeskText { text:library.unavailable?"当前资料库中没有："+library.unavailable:compareFirst?"待对比："+compareFirst.title:fromDate||toDate?(fromDate||"不限")+" 至 "+(toDate||"不限"):""
                Layout.fillWidth:true;Layout.minimumWidth:0;muted:true;color:Pearl.active;horizontalAlignment:Text.AlignRight }
            AppButton {visible:!!compareFirst;iconName:"x";hint:"取消对比";tone:"ghost";compact:true;onClicked:compareFirst=null}
        }
        Rectangle {
            color:Pearl.surface;Layout.fillWidth:true;Layout.fillHeight:true
            ListView {
                id:listing;objectName:"libraryResults";anchors.fill:parent;model:results;clip:true
                boundsBehavior:Flickable.StopAtBounds;ScrollBar.vertical:ScrollBar{width:8}
                delegate:Column {
                    id:card
                    required property var modelData
                    required property int index
                    readonly property var doc:modelData
                    readonly property bool saved:!!(library.marks[doc.key]||{}).star
                    readonly property bool open:library.expanded===doc.key
                    width:listing.width-10
                    Rectangle { width:parent.width;height:1;color:Pearl.faint }
                    RowLayout {
                        width:parent.width; height:112; spacing:6
                        AppButton {
                            Layout.leftMargin:20;compact:true;tone:"ghost";iconName:card.saved?"bookmark-check":"bookmark"
                            hint:card.saved?"取消收藏":"收藏";objectName:"libraryStar"+card.index
                            onClicked:library.toggleStar(card.doc,card.saved)
                        }
                        DeskButton {
                            Layout.fillWidth:true;Layout.minimumWidth:0;Layout.preferredWidth:0;Layout.fillHeight:true
                            objectName:"libraryItem"+card.index
                            enabled:!preview.running; Accessible.name:card.doc.title
                            onClicked:{
                                if (card.doc.bodyHit) library.openMatch(card.doc.path,card.doc.uid,card.doc.edition,card.doc.bodyHit.word)
                                else library.review(card.doc.path,card.doc.uid)
                            }
                            contentItem:Item {
                                ColumnLayout {
                                    anchors { left:parent.left;right:parent.right;verticalCenter:parent.verticalCenter;margins:10 }
                                    spacing:7
                                    RowLayout {
                                        Layout.fillWidth:true;spacing:12
                                        DeskText { text:card.doc.focus; color:Pearl.tone(card.doc.focus);font.pixelSize:12;font.weight:Font.Medium }
                                        DeskText { text:card.doc.date;muted:true }
                                        DeskText { text:Pearl.agency(card.doc.agency);muted:true;Layout.maximumWidth:250 }
                                        Icon {name:"text-select";width:14;height:14;tint:Pearl.active;visible:!!card.doc.bodyHit}
                                        Icon {name:"pencil-line";width:14;height:14;tint:Pearl.active;visible:!!(library.marks[card.doc.key]||{}).note}
                                        DeskText { text:card.doc.number;muted:true;Layout.fillWidth:true;Layout.minimumWidth:0 }
                                    }
                                    DeskText { text:card.doc.title;font.pixelSize:16;font.weight:Font.DemiBold;Layout.fillWidth:true;Layout.minimumWidth:0;Layout.preferredWidth:0
                                        color:(library.marks[card.doc.key]||{}).read?Pearl.muted:Pearl.ink }
                                    DeskText { text:library.snippet(card.doc); muted:true;Layout.fillWidth:true;Layout.minimumWidth:0;Layout.preferredWidth:0
                                        color:card.doc.bodyHit?Pearl.active:Pearl.muted }
                                }
                            }
                        }
                        AppButton {
                            compact:true;tone:card.open?"default":"ghost";iconName:card.open?"chevron-down":"history"
                            text:card.doc.versions.length+" 次收录"+(card.doc.related.length?" · "+card.doc.related.length+" 篇关联":"")
                            objectName:"libraryExpand"+card.index
                            onClicked:library.expanded=card.open?"":card.doc.key
                        }
                        AppButton { iconName:"columns-2"; hint:!compareFirst?"选为对比基准":tone==="primary"?"取消选择":"与已选文件对比"
                            objectName:"libraryCompare"+card.index;compact:true;tone:compareFirst&&compareFirst.path===card.doc.path&&compareFirst.uid===card.doc.uid?"primary":"ghost"
                            onClicked:library.compare(card.doc) }
                        AppButton { compact:true;Layout.rightMargin:16;iconName:"external-link";hint:"打开原文";enabled:!!card.doc.url;tone:"ghost";onClicked:preview.openSite(card.doc.url) }
                    }
                    Column {
                        width:parent.width-92;x:60;visible:card.open;bottomPadding:12
                        Repeater {
                            model:card.open?card.doc.versions:[]
                            delegate:RowLayout {
                                required property var modelData
                                required property int index
                                width:parent.width;height:37
                                DeskText { text:modelData.revision?"修订版":"原报告";color:Pearl.active;muted:true;Layout.preferredWidth:64 }
                                DeskText { text:Pearl.period(modelData)+"    /    "+modelData.created;Layout.fillWidth:true;muted:true }
                                AppButton { compact:true;iconName:"columns-2";objectName:"compareVersion"+card.index+"_"+index
                                    tone:compareFirst&&compareFirst.path===modelData.path&&compareFirst.uid===modelData.uid?"primary":"ghost"
                                    hint:!compareFirst?"选为对比基准":tone==="primary"?"取消选择":"与已选版本对比"
                                    onClicked:library.compare(modelData) }
                                AppButton { compact:true;tone:"ghost";text:"回顾";iconName:"history";enabled:!preview.running;onClicked:library.review(modelData.path,modelData.uid) }
                                AppButton { compact:true;tone:"ghost";text:"PDF";iconName:"external-link";onClicked:preview.openFile(modelData.path) }
                            }
                        }
                        Repeater {
                            model:card.open?card.doc.related:[]
                            delegate:DeskButton {
                                required property var modelData
                                width:parent.width;height:36;enabled:!preview.running;Accessible.name:modelData.title
                                contentItem:DeskText { text:"同主题    "+parent.modelData.title;font.pixelSize:13;color:Pearl.active }
                                onClicked:library.review(modelData.path,modelData.uid)
                            }
                        }
                    }
                }
                DeskText { anchors.centerIn:parent;visible:listing.count===0;muted:true;text:scanning?"正在检索本地正文":documents.length?"没有匹配的文件":"此目录没有可检索的周报数据" }
            }
        }
    }
    TextComparison { id:versionsDialog }
}
