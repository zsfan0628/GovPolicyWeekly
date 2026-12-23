pragma ComponentBehavior: Bound
import QtQuick
import "Pearl.js" as Pearl

Item {
    id: trend
    objectName: "editionTrend"
    implicitWidth: 530
    implicitHeight: 130

    property var articles: []
    property string start: ""
    property string end: ""
    property string selectedDay: ""
    signal chooseDay(string day)

    // Count calendar days in UTC, including both ends of the report period.
    function ordinal(iso) {
        if (!iso || iso.length !== 10) return NaN
        const stamp = Date.parse(iso + "T00:00:00Z")
        return isFinite(stamp) && new Date(stamp).toISOString().slice(0, 10) === iso
                ? stamp / 86400000 : NaN
    }
    function dateAt(i) {
        if (!(i >= 0 && i < days)) return ""
        return new Date((first + i) * 86400000).toISOString().slice(0, 10)
    }
    function labelAt(i) {
        const d = dateAt(i)
        return (days > 365 ? d.slice(0, 4) + "/" : "") + Number(d.slice(5, 7)) + "/" + d.slice(8)
    }

    readonly property real first: ordinal(start)
    readonly property int days: Math.max(0, ordinal(end) - first + 1) || 0
    readonly property var series: {
        const counts = {}
        let peak = -1, max = 0
        if (days && articles) {
            for (const article of articles) {
                const i = ordinal(article && article.date) - first
                if (!(i >= 0 && i < days)) continue
                const n = (counts[i] || 0) + 1
                counts[i] = n
                if (n > max || (n === max && i < peak)) {
                    max = n
                    peak = i
                }
            }
        }
        return { counts, peak, max }
    }
    function value(i) { return series.counts[i] || 0 }

    // Dense periods retain the actual peak day of each column, never an invented average.
    readonly property int columns: Math.min(days, Math.max(1, Math.floor(width / 4)))
    readonly property var samples: {
        const result = []
        for (let j = 0; j < columns; ++j)
            result.push(Math.floor((j + 0.5) * days / columns))
        if (columns < days) {
            for (const key of Object.keys(series.counts)) {
                const i = Number(key), j = columnOf(i)
                if (value(i) > value(result[j]) || (value(i) === value(result[j]) && i < result[j]))
                    result[j] = i
            }
        }
        return result
    }
    function columnOf(i) { return days ? Math.floor((i + 0.5) * columns / days) : 0 }
    readonly property real inset: Math.max(0, 8 - width / (2 * Math.max(1, columns)))
    readonly property real step: (width - 2 * inset) / Math.max(1, columns)
    readonly property real base: height - 29
    readonly property real rise: Math.max(0, base - 29)
    function pointX(i) { return inset + (columnOf(i) + 0.5) * step }
    function pointY(i) { return base - 4 - rise * value(i) / Math.max(1, series.max) }
    readonly property int tickCount: {
        const gap = days > 365 ? 84 : 44
        if (columns < 2 || step >= gap) return columns
        const stride = Math.ceil(gap / Math.max(1, step))
        return Math.min(Math.max(1, Math.floor(width / gap)), Math.floor((columns - 1) / stride) + 1)
    }

    Canvas {
        id: ridges
        anchors.fill: parent
        antialiasing: true
        onWidthChanged: requestPaint()
        onHeightChanged: requestPaint()
        onPaint: {
            const ctx = getContext("2d")
            ctx.reset()
            const days = trend.samples, n = days.length
            if (!n || trend.rise <= 0) return

            const base = trend.base, step = trend.step
            const levels = !trend.series.max ? 1 : Math.min(22, Math.max(4, Math.round(step)))
            const wave = trend.series.max ? Math.min(13, step * 0.5, trend.rise * 0.18) : 0
            const x = days.map(i => trend.pointX(i))
            const y = days.map(i => trend.pointY(i))
            const arm = step * 34 / 78
            const edge = x[0] * 9 / 39
            ctx.strokeStyle = Pearl.accent
            ctx.lineJoin = "round"
            for (let k = 1; k <= levels; ++k) {
                const top = k === levels, t = k / levels
                const ripple = wave * Math.sin(Math.PI * t)
                const h = top ? y : y.map((v, j) => base + (v - base) * t
                                          + Math.sin(j * 1.8 - 3 * t) * ripple)
                // Horizontal tangents at extrema keep the top line on the measured peaks.
                const slope = j => j > 0 && j < n - 1 && (h[j] - h[j-1]) * (h[j+1] - h[j]) > 0
                                  ? (h[j+1] - h[j-1]) / 5.8 : 0
                ctx.beginPath()
                ctx.moveTo(0, base)
                ctx.quadraticCurveTo(edge, h[0], x[0], h[0])
                for (let j = 1; j < n; ++j)
                    ctx.bezierCurveTo(x[j-1] + arm, h[j-1] + slope(j-1),
                                      x[j] - arm, h[j] - slope(j), x[j], h[j])
                ctx.quadraticCurveTo(width - edge, h[n-1], width, base)
                ctx.lineWidth = top ? Math.min(1.8, 0.8 + step / 10) : 0.85
                ctx.globalAlpha = top ? 1 : 0.26 + (k - 1) * 0.018
                ctx.stroke()
            }
            if (step >= 14) {
                ctx.fillStyle = Pearl.surface
                ctx.lineWidth = 1.25
                for (let j = 0; j < n; ++j) {
                    ctx.beginPath()
                    ctx.arc(x[j], y[j], 3.45, 0, 2 * Math.PI)
                    ctx.fill()
                    ctx.stroke()
                }
            }
        }
    }
    onSeriesChanged: ridges.requestPaint()
    onSamplesChanged: ridges.requestPaint()

    readonly property int selected: {
        const i = ordinal(selectedDay) - first
        return i >= 0 && i < days ? i : -1
    }
    property int keyboardDay: -1
    readonly property int hovered: {
        if (!hit.containsMouse || !columns || step <= 0) return -1
        const j = Math.max(0, Math.min(columns - 1, Math.floor((hit.mouseX - inset) / step)))
        return selected >= 0 && columnOf(selected) === j ? selected : samples[j]
    }
    readonly property int current: keyboardDay >= 0 ? keyboardDay : hovered >= 0 ? hovered
                                    : selected >= 0 ? selected : series.peak

    Repeater {
        model: trend.tickCount
        Text {
            required property int index
            readonly property int day: Math.round(index * (trend.days - 1) / Math.max(1, trend.tickCount - 1))
            readonly property bool highlighted: day === trend.selected || day === trend.hovered || day === trend.keyboardDay
            x: Math.round(Math.max(0, Math.min(trend.width - width, trend.pointX(day) - width / 2)))
            y: trend.height - 19
            text: trend.labelAt(day)
            color: highlighted ? Pearl.active : Pearl.muted
            font.pixelSize: 12
            font.weight: highlighted ? Font.DemiBold : Font.Normal
        }
    }
    Repeater {
        model: 3
        Rectangle {
            required property int index
            readonly property int day: index === 0 ? trend.series.peak : index === 1 ? trend.selected : trend.current
            visible: day >= 0 && (index === 2 || day !== trend.current) && (index !== 0 || day !== trend.selected)
            width: 14; height: 14; radius: 7
            x: trend.pointX(day) - 7
            y: trend.pointY(day) - 7
            color: Pearl.accent
            border.color: Pearl.soft
            border.width: 3
        }
    }
    Text {
        id: title
        text: "每日收录"
        y: 2
        color: Pearl.muted
        font.pixelSize: 12
        font.weight: Font.Medium
    }
    Rectangle {
        readonly property real center: trend.pointX(trend.current)
        readonly property real noteY: trend.pointY(trend.current) - 24
        readonly property bool inHeader: trend.tickCount < trend.days || (noteY < 20 && center < title.width + 30)
        visible: trend.current >= 0
        width: note.implicitWidth + 8
        height: 17
        radius: 4
        color: Pearl.surface
        x: Math.round(Math.max(y < title.y + title.height ? title.width + 4 : 0,
                               Math.min(trend.width - width, center - width / 2)))
        y: inHeader ? 1 : Math.round(noteY)
        Text {
            id: note
            anchors.centerIn: parent
            text: trend.current < 0 ? "" : (parent.inHeader ? trend.labelAt(trend.current) + "  " : "")
                                           + trend.value(trend.current) + " 篇"
            color: Pearl.active
            font.pixelSize: 12
            font.weight: Font.DemiBold
        }
    }

    function toggle(i) {
        if (i >= 0 && i < days) chooseDay(i === selected ? "" : dateAt(i))
    }
    MouseArea {
        id: hit
        anchors.fill: parent
        enabled: trend.days > 0
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onPositionChanged: trend.keyboardDay = -1
        onClicked: trend.toggle(trend.hovered)
    }
    activeFocusOnTab: days > 0
    Accessible.role: Accessible.Button
    Accessible.name: title.text + (current >= 0 ? " " + dateAt(current) + " " + value(current) + " 篇" : "")
    Accessible.onPressAction: toggle(current)
    onActiveFocusChanged: keyboardDay = activeFocus && days ? Math.max(0, current) : -1
    onStartChanged: keyboardDay = -1
    onEndChanged: keyboardDay = -1
    Keys.onLeftPressed: keyboardDay = Math.max(0, current - 1)
    Keys.onRightPressed: keyboardDay = Math.min(days - 1, current + 1)
    Keys.onReturnPressed: toggle(current)
    Keys.onSpacePressed: toggle(current)
}
