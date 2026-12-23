.pragma library

var paper = "#f7f7f6"
var surface = "#ffffff"
var ink = "#202124"
var muted = "#696d71"
var line = "#dcdedd"
var accent = "#cc5633"
var active = "#b74625"
var soft = "#f8ebe5"
var frame = "#c98970"
var neutral = "#ececea"
var warm = "#f6f2eb"
var critical = "#ad4233"
var caution = "#945817"
var verified = "#337563"
var faint = "#e9e9e7"
var tint = "#fcf7f4"

function department(name) {
    if (/农|渔/.test(name)) return ["wheat", "#338254", "#ecf4ef"]
    if (/发改|发展和改革/.test(name)) return ["chart-no-axes-combined", "#ce592e", "#faf0eb"]
    if (/生态环境|环保/.test(name)) return ["leaf", "#147977", "#eaf4f2"]
    if (/应急/.test(name)) return ["shield-check", "#9e741b", "#f9f3e3"]
    if (/工业|工信|经济和信息/.test(name)) return ["factory", "#3869af", "#edf1f9"]
    if (/财政/.test(name)) return ["landmark", "#7755ac", "#f3eff9"]
    return ["file-text", muted, paper]
}

function agency(name) {
    return (name || "").replace(/^中华人民共和国/, "")
}
function day(s) {
    return s ? String(s).slice(5,10).replace("-", "/") : ""
}
function period(r) {
    if (!r || !r.start || !r.end) return ""
    return r.start + (r.start === r.end ? "" : " 至 " + r.end)
}
function tone(focus) {
    if (focus==="人事任免") return verified
    if (focus==="直接相关") return active
    if (focus==="间接相关") return caution
    return muted
}

function matchEdition(r, t, words) {
    if ((t.region && r.region!==t.region) || (t.agency && r.agency!==t.agency)
            || (t.focus && r.focus!==t.focus) || (t.start && (!r.date || r.date<t.start))
            || (t.end && (!r.date || r.date>t.end))) return false
    if (!words.length) return true
    const text=[r.title,r.agency,r.summary,r.number,r.directions,r.date,r.region,r.kind].join(" ").toLowerCase()
    return words.every(w=>text.includes(w))
}

function matchReading(status,flags) {
    if (status==="未读") return !flags.read
    if (status==="已读") return !!flags.read
    if (status==="有批注") return !!flags.note
    return true
}

