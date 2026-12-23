import QtQuick
import QtQuick.Layouts
import "Pearl.js" as Pearl

TextEdit {
    id: prose
    required property string content
    required property int sizePx
    Layout.fillWidth:true
    Layout.minimumWidth:0
    Layout.preferredWidth:0
    readOnly:true
    selectByMouse:true
    selectionColor:Pearl.soft
    selectedTextColor:Pearl.ink
    color:"#544a42"
    font.family:["Songti SC","SimSun"].find(name=>Qt.fontFamilies().includes(name)) || workspaceFonts.serif
    font.pixelSize:sizePx
    wrapMode:TextEdit.Wrap
    textFormat:TextEdit.RichText

    // Only our own paragraph markup reaches the rich-text engine. Archived
    // text, including literal HTML or image links, must remain inert.
    text: {
        const lines=content.trim().split(/\n+/)
        return lines.map(line=>{
            const safe=line.replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;")
            const section=line.length<42 && /^(?:[一二三四五六七八九十]+[、.]|第.{1,4}[章节])/.test(line)
            const style=section ? "font-weight:bold;color:"+Pearl.ink+";" : ""
            return '<p style="margin:0 0 14px 0;line-height:'+Math.round(sizePx*2.06)+'px;'+style+'">'+safe+'</p>'
        }).join("")
    }
}
