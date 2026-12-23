import QtQuick
import QtQuick.Layouts
import QtQuick.Controls
import "Pearl.js" as Pearl

Dialog {
    id: viewer
    objectName:"documentViewer"
    parent:Overlay.overlay; anchors.centerIn:parent; modal:true
    width:Math.min(parent.width-100,932);height:parent.height-90;padding:24
    property int bodySize:16
    property int token:-1
    property string heading:""
    property string url:""
    property var document:({})
    readonly property var pages:document.pages || []
    readonly property bool pending:token>0
    readonly property var page:pages[pagePicker.currentIndex] || ({})
    property int matchPosition:-1
    function showBody(name,link,text,word="") {
        heading=name;url=link
        const flow=reportReview.readingText(text)
        display({kind:"存档正文",pages:[{label:"正文",text:text,flow:flow!==text?flow:""}]})
        original.checked=!!word && !flow.toLowerCase().includes(word.toLowerCase())
        search.text=word
        open()
        if(word) Qt.callLater(resetPage)
    }
    function showLink(uid,index,link) {
        heading=link.name || "附件"; url=link.url
        display({})
        token=reportReview.previewAttachment(uid,index)
        if (token<0) display({error:"附件地址无效"})
        open()
    }
    function display(result) {
        token=-1
        original.checked=false
        document=result; pagePicker.currentIndex=pages.length ? 0 : -1
        search.clear()
        resetPage()
    }
    function resetPage() {
        matchPosition=-1
        body.deselect()
        if (scroller.contentItem) scroller.contentItem.contentY=0
        if (search.text.trim()) nextMatch()
    }
    function nextMatch() {
        const word=search.text.trim().toLowerCase()
        if(!word)return
        const text=body.text.toLowerCase()
        let i=text.indexOf(word,matchPosition<0 ? 0 : matchPosition+word.length)
        if(i<0)i=text.indexOf(word)
        matchPosition=i
        if(i<0){body.deselect();return}
        body.select(i,i+word.length)
        const y=body.positionToRectangle(i).y
        scroller.contentItem.contentY=Math.max(0,Math.min(y-60,scroller.contentItem.contentHeight-scroller.availableHeight))
    }
    onClosed:{token=-1;document=({});url="";heading=""}
    Connections {
        target:reportReview
        function onAttachmentReady(request, result) {
            if (request===viewer.token) viewer.display(result)
        }
    }
    background:Rectangle {color:Pearl.surface;radius:8;border.color:Pearl.line}
    contentItem:ColumnLayout {
        spacing:14
        RowLayout {
            Layout.fillWidth:true;spacing:12
            DeskText {text:viewer.heading;headline:true;Layout.fillWidth:true;Layout.minimumWidth:0;Layout.preferredWidth:0;maximumLineCount:2;wrapMode:Text.WrapAnywhere}
            AppButton {text:"查看原文";iconName:"arrow-up-right";compact:true;enabled:!!viewer.url;onClicked:preview.openSite(viewer.url)}
            AppButton {objectName:"closeDocument";compact:true;iconName:"x";tone:"ghost";hint:"关闭阅读";onClicked:viewer.close()}
        }
        RowLayout {
            Layout.fillWidth:true;visible:!!viewer.pages.length
            DeskText {text:viewer.document.kind || "";color:Pearl.active;font.weight:Font.Medium}
            DeskText {visible:viewer.pages.length===1 && viewer.document.kind!=="存档正文"
                text:viewer.page.label || "";muted:true;Layout.maximumWidth:230}
            CheckControl {id:original;visible:!!viewer.page.flow;text:"原始换行";onClicked:Qt.callLater(viewer.resetPage)}
            AppButton {visible:viewer.pages.length>1;iconName:"chevron-left";hint:"上一页";compact:true;tone:"ghost"
                enabled:pagePicker.currentIndex>0;onClicked:pagePicker.decrementCurrentIndex()}
            ComboBox {id:pagePicker;objectName:"attachmentPage";visible:viewer.pages.length>1
                Layout.preferredWidth:185;implicitHeight:34;model:viewer.pages.map(p=>p.label)
                onCurrentIndexChanged:Qt.callLater(viewer.resetPage)
                background:Rectangle {color:Pearl.surface;radius:6;border.color:Pearl.line} }
            AppButton {visible:viewer.pages.length>1;iconName:"chevron-right";objectName:"nextAttachmentPage";hint:"下一页";compact:true;tone:"ghost"
                enabled:pagePicker.currentIndex<viewer.pages.length-1;onClicked:pagePicker.incrementCurrentIndex()}
            Item {Layout.fillWidth:true}
            DeskText {text:"本页未找到";visible:!!search.text.trim()&&viewer.matchPosition<0;muted:true}
            Field {id:search;objectName:"findInDocument";placeholderText:"本页查找";Layout.preferredWidth:196
                onTextChanged:{viewer.matchPosition=-1;body.deselect();if(text.trim())viewer.nextMatch()}
                onAccepted:viewer.nextMatch()}
            AppButton {compact:true;iconName:"search";hint:"下一处";onClicked:viewer.nextMatch();enabled:!!search.text.trim()}
        }
        DeskText {visible:!!text;text:viewer.document.note || "";color:Pearl.caution;Layout.fillWidth:true;wrapMode:Text.WrapAnywhere;font.pixelSize:13}
        Rectangle {
            color:"#fffdf8";border.color:"#e9e2d6";radius:6;Layout.fillWidth:true;Layout.fillHeight:true
            ScrollView {
                id:scroller;anchors.fill:parent;anchors.margins:2;clip:true;contentWidth:availableWidth
                ScrollBar.horizontal.policy:ScrollBar.AlwaysOff
                TextArea {
                    id:body;objectName:"documentText";readOnly:true;selectByMouse:true;persistentSelection:true
                    padding:28;leftPadding:Math.max(28,Math.round((scroller.availableWidth-732)/2));rightPadding:leftPadding
                    text:viewer.page.flow && !original.checked ? viewer.page.flow : viewer.page.text || ""
                    textFormat:TextEdit.PlainText;wrapMode:TextEdit.Wrap
                    color:"#544a42";font.pixelSize:viewer.bodySize
                    font.family:viewer.document.kind==="存档正文" ? workspaceFonts.serif : workspaceFonts.sans
                    selectionColor:Pearl.soft;selectedTextColor:Pearl.active
                    background:Item {}
                }
            }
            DeskText { anchors.centerIn:parent;visible:!body.text;width:parent.width-80;horizontalAlignment:Text.AlignHCenter
                text:viewer.pending?"正在读取附件":viewer.document.error || "本页没有可提取的文字，请核对原文。"
                color:viewer.document.error?Pearl.critical:Pearl.muted;wrapMode:Text.WrapAnywhere}
        }
    }
}
