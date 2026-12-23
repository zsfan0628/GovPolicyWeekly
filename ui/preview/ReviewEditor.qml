import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "Pearl.js" as Pearl

Dialog {
    id: editor
    objectName:"reviewEditor"
    signal committed(int uid)
    property int uid: -1
    property string errorText: ""
    property string baseline: ""
    readonly property string fields: JSON.stringify([headline.text, agency.text, url.text, summary.text, classification.currentIndex, date.value])
    readonly property bool hasDraft: visible && fields !== baseline
    parent: Overlay.overlay
    anchors.centerIn: parent
    width: 580; padding:24; modal:true
    closePolicy:hasDraft ? Popup.NoAutoClose : Popup.CloseOnEscape
    background: Rectangle { color:"#fffdf8"; radius:8; border.color:"#e9e2d6" }
    function begin(record) {
        const r = record || {}
        uid = r.uid >= 0 ? r.uid : -1
        headline.text = r.title || ""
        agency.text = r.source_name || ""
        url.text = r.url || ""
        url.cursorPosition = 0
        summary.text = r.summary || ""
        classification.currentIndex = classification.model.indexOf(r.focus || (r.group==="强行业相关" ? "直接相关" : r.group))
        date.value = r.publish_date || ""
        if (!date.value && reportReview.data.start) {
            const parts=reportReview.data.start.split("-")
            date.viewYear=Number(parts[0]); date.viewMonth=Number(parts[1])-1
        }
        errorText = ""
        baseline = fields
        open()
        headline.forceActiveFocus()
    }
    Connections {
        target:reportReview
        function onError(message){ if(editor.visible) editor.errorText = message }
    }
    component Caption: Text { color:Pearl.muted; font.pixelSize:12 }
    contentItem: ColumnLayout {
        spacing:10
        RowLayout {
            Layout.fillWidth:true;Layout.bottomMargin:5
            Text { text:editor.uid < 0 ? "人工补录" : "编辑条目"; color:Pearl.ink; font.family:workspaceFonts.serif; font.pixelSize:22; Layout.fillWidth:true }
            Caption { text:Pearl.period(reportReview.data); color:Pearl.active }
        }
        Caption { text:"标题" }
        Field { id:headline; objectName:"editReviewTitle"; Layout.fillWidth:true; maximumLength:500 }
        Caption { text:"发布机构" }
        Field { id:agency; Layout.fillWidth:true; readOnly:editor.uid>=0; maximumLength:200 }
        RowLayout {
            Layout.fillWidth:true; spacing:14
            ColumnLayout {
                Layout.fillWidth:true; Layout.preferredWidth:1; Layout.minimumWidth:180
                Caption { text:"发布日期" }
                DateField { id:date; objectName:"reviewDate"; reducedTransparency:true; Layout.fillWidth:true }
            }
            ColumnLayout {
                Layout.fillWidth:true; Layout.preferredWidth:1; Layout.minimumWidth:180
                Caption { text:"文件分类" }
                ComboBox {
                    id:classification; objectName:"editReviewTier"; Layout.fillWidth:true; implicitHeight:38
                    model:["直接相关","间接相关","泛政务参考","人事任免"]
                    displayText:currentIndex<0?"选择分类":currentText
                    background:Rectangle { radius:6;color:Pearl.surface;border.color:classification.activeFocus ? Pearl.accent : Pearl.line }
                }
            }
        }
        Caption { text:"原文链接" }
        Field { id:url;Layout.fillWidth:true;readOnly:editor.uid>=0;placeholderText:"https://";selectByMouse:true }
        Caption { text:"摘要" }
        ScrollView {
            id:summaryBox;Layout.fillWidth:true;Layout.preferredHeight:124;clip:true;contentWidth:availableWidth
            TextArea { id:summary; wrapMode:TextEdit.Wrap; selectByMouse:true; padding:10;color:Pearl.ink; textFormat:TextEdit.PlainText
                background: Rectangle { radius:6;color:Pearl.surface;border.color:summary.activeFocus ? Pearl.accent : Pearl.line } }
        }
        RowLayout {
            Layout.topMargin:6;Layout.fillWidth:true;spacing:10
            Caption { text:editor.errorText; color:Pearl.critical;Layout.fillWidth:true;Layout.minimumWidth:0;wrapMode:Text.Wrap }
            AppButton {text:"取消";onClicked:editor.close()}
            AppButton {
                objectName:"reviewCommit";text:"应用修改";tone:"primary";iconName:"check"
                onClicked:{
                    let uid = reportReview.edit(editor.uid, headline.text, date.value, classification.currentText, summary.text, agency.text, url.text)
                    if (uid>=0){ editor.close(); editor.committed(uid) }
                }
            }
        }
    }
}
