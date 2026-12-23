import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "Pearl.js" as Pearl

Dialog {
    id:dlg
    objectName:"textComparison"
    parent:Overlay.overlay; anchors.centerIn:parent
    width:Math.min(1140,parent.width-70);height:parent.height-80;modal:true;padding:23
    background:Rectangle {color:Pearl.surface;radius:8;border.color:Pearl.line}
    readonly property var comparison:preview.archive.textResult
    onOpened:changes.checked=true
    contentItem:ColumnLayout {
        spacing:13
        RowLayout {
            Layout.fillWidth:true
            DeskText {headline:true; text:dlg.comparison.loading?"正在读取文本":dlg.comparison.full?"存档正文对照":"摘要对照";Layout.fillWidth:true}
            CheckControl { id:changes;text:"仅看差异";checked:true }
            AppButton { compact:true;tone:"ghost";hint:"关闭对照";iconName:"x";onClicked:dlg.close() }
        }
        DeskText { text:dlg.comparison.error || (dlg.comparison.full ? "按存档文本逐句比较，不代表该文件已正式修订。" : "未取得两份存档正文，仅比较摘要，不作为条款变更依据。")
            visible:!dlg.comparison.loading;muted:true;color:Pearl.caution;Layout.fillWidth:true }
        RowLayout {
            Layout.fillWidth:true;spacing:18
            Repeater {
                model:dlg.comparison.items||[]
                delegate:ColumnLayout {
                    required property var modelData
                    required property int index
                    Layout.alignment:Qt.AlignTop;Layout.fillWidth:true; Layout.preferredWidth:1;Layout.minimumWidth:0
                    RowLayout {
                        Layout.fillWidth:true
                        DeskText {text:(index?"对照":"基准")+"    "+modelData.date+"    "+Pearl.agency(modelData.agency)
                            muted:true;Layout.fillWidth:true;Layout.minimumWidth:0}
                        AppButton {compact:true;iconName:"external-link";tone:"ghost";hint:"查看原文";enabled:!!modelData.url;onClicked:preview.openSite(modelData.url)}
                    }
                    DeskText {text:modelData.title;Layout.fillWidth:true;Layout.preferredWidth:0;wrapMode:Text.WrapAnywhere;maximumLineCount:3;font.weight:Font.DemiBold}
                }
            }
        }
        ListView {
            id:lines
            Layout.fillWidth:true;Layout.fillHeight:true;clip:true;spacing:5
            model:(dlg.comparison.rows||[]).filter(r=>!changes.checked||!r.same)
            ScrollBar.vertical:ScrollBar{width:7}
            delegate:RowLayout {
                id:pair
                required property var modelData
                width:lines.width-10;spacing:8
                Repeater {
                    model:[pair.modelData.left,pair.modelData.right]
                    delegate:Rectangle {
                        id:side
                        required property int index
                        required property string modelData
                        color:!modelData||pair.modelData.same?Pearl.paper:index?"#e9f3ef":Pearl.tint
                        Layout.fillWidth:true;Layout.preferredWidth:1;Layout.fillHeight:true
                        implicitHeight:para.implicitHeight+20
                        DeskText {id:para;x:12;y:10;width:parent.width-24;text:side.modelData||"无对应段落";wrapMode:Text.WrapAnywhere
                            font.pixelSize:13;lineHeight:1.35;color:!side.modelData?Pearl.muted:Pearl.ink}
                    }
                }
            }
            DeskText {anchors.centerIn:parent;muted:true;visible:!lines.count&&!dlg.comparison.loading&&!dlg.comparison.error;text:"所选文本没有差异"}
        }
    }
}
