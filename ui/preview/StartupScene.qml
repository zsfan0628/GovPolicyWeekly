import QtQuick
import QtQuick.Controls
import QtQuick.Shapes
import "Pearl.js" as Pearl

FocusScope {
    id: scene
    required property real progress
    required property Text brandTarget
    signal skipRequested()
    function phase(start, end) {
        const t = Math.max(0, Math.min(1, (progress - start) / (end - start)))
        return t * t * (3 - 2 * t)
    }
    function smoother(start, end) {
        const t = Math.max(0, Math.min(1, (progress - start) / (end - start)))
        return t * t * t * (t * (t * 6 - 15) + 10)
    }
    function glide(start, end) {
        const t = Math.max(0, Math.min(1, (progress - start) / (end - start)))
        return t < 0.42 ? 2.8 * t * t * (1.12 - 0.55 * t) : 1 - Math.pow(Math.max(0, (1 - t) / 0.58), 3.1) * (1 - 2.8 * 0.42 * 0.42 * (1.12 - 0.55 * 0.42))
    }
    function mix(a, b, t) { return a + (b - a) * t }
    readonly property real stageScale: Math.min(width * 0.88 / 544, height * 0.62 / 240, 1.85)
    readonly property real centerY: height * 0.47
    readonly property real travel: smoother(0.846, 0.985)
    readonly property real handoff: phase(0.988, 0.998)
    readonly property real workspaceReveal: smoother(0.862, 0.975)
    readonly property real veilOpacity: 1 - smoother(0.868, 0.986)
    readonly property real dawnLead: smoother(0.862, 0.982)
    readonly property real dawnRadius: Math.max(1, Math.sqrt(width * width + height * height) * 1.45)
    readonly property point landing: {
        const frame = progress, w = width, h = height
        return brandTarget.mapToItem(scene, 0, 0)
    }
    focus: visible
    Keys.onEscapePressed: event => { event.accepted = true; skipRequested() }
    Rectangle { anchors.fill: parent; color: "#0b0b10"; visible: scene.dawnLead === 0 }
    Shape {
        anchors.fill: parent; visible: scene.dawnLead > 0 && scene.veilOpacity > 0; clip: true
        ShapePath {
            strokeWidth: -1
            fillGradient: RadialGradient {
                centerX: scene.landing.x + scene.width * 0.18
                centerY: scene.landing.y + scene.height * 0.14
                centerRadius: scene.dawnRadius
                focalX: centerX; focalY: centerY
                GradientStop { position: 0.0; color: Qt.rgba(0.043, 0.043, 0.063, Math.max(0, scene.veilOpacity * (1 - 0.38 * scene.dawnLead))) }
                GradientStop { position: 0.52; color: Qt.rgba(0.043, 0.043, 0.063, Math.max(0, scene.veilOpacity * (1 - 0.16 * scene.dawnLead))) }
                GradientStop { position: 1.0; color: Qt.rgba(0.043, 0.043, 0.063, scene.veilOpacity) }
            }
            startX: 0; startY: 0
            PathLine { x: scene.width; y: 0 }
            PathLine { x: scene.width; y: scene.height }
            PathLine { x: 0; y: scene.height }
            PathLine { x: 0; y: 0 }
        }
    }
    MouseArea { anchors.fill: parent; acceptedButtons: Qt.AllButtons }
    WelcomeSweep {
        id: stage; objectName: "welcomeSweep"
        progress: scene.progress; playing: scene.visible
        scale: scene.stageScale; x: (scene.width - width) / 2; y: scene.centerY - height / 2
        onUnavailable: if (scene.visible) scene.skipRequested()
    }
    TextMetrics { id: metrics; font: scene.brandTarget.font; text: scene.brandTarget.text }
    Text {
        id: word; objectName: "introTitle"
        text: scene.brandTarget.text; font: scene.brandTarget.font
        renderTypeQuality: Text.VeryHighRenderTypeQuality
        readonly property color light: "#f6eff4"
        readonly property color dark: scene.brandTarget.color
        readonly property real mixInk: scene.progress >= 0.985 ? 1 : scene.smoother(0.892, 0.976)
        color: mixInk >= 1 ? dark : Qt.rgba(scene.mix(light.r, dark.r, mixInk), scene.mix(light.g, dark.g, mixInk), scene.mix(light.b, dark.b, mixInk), 1)
        readonly property rect ink: metrics.tightBoundingRect
        readonly property real largeScale: 248 * scene.stageScale / Math.max(1, ink.width)
        transformOrigin: Item.TopLeft
        scale: scene.mix(largeScale, 1, scene.travel)
        x: scene.mix(scene.width / 2 - (ink.x + ink.width / 2) * largeScale, scene.landing.x, scene.travel)
        y: scene.mix(scene.centerY - (baselineOffset + ink.y + ink.height / 2) * largeScale, scene.landing.y, scene.travel)
        opacity: scene.phase(0.826, 0.844) * (1 - scene.handoff); Accessible.ignored: true
    }
    AbstractButton {
        id: skip; objectName: "skipIntro"; text: "跳过"
        anchors.right: parent.right; anchors.rightMargin: 26; anchors.bottom: parent.bottom; anchors.bottomMargin: 20
        width: 52; height: 32; hoverEnabled: true; opacity: 1 - scene.travel
        background: Rectangle { radius: 5; color: skip.hovered ? "#353239" : "transparent"; border.color: skip.activeFocus ? "#dfd9e3" : "transparent" }
        contentItem: Text { text: skip.text; font.pixelSize: 12; color: "#bdb7c3"; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
        onClicked: scene.skipRequested()
    }
}
