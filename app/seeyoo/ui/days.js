.pragma library

// Dias como 'AAAA-MM-DD' e horas em segundos desde a meia-noite

function iso(d) {
    return d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0")
}
function today() { return iso(new Date()) }
function title(text) {
    const now = new Date()
    if (text === iso(now)) return "Hoje"
    if (text === iso(new Date(now.getFullYear(), now.getMonth(), now.getDate() - 1))) return "Ontem"
    const p = text.split("-")
    return p[2] + "/" + p[1] + "/" + p[0]
}
// o dia da lista mais perto de `day`, para frente (1) ou para tras (-1); "" se nao ha
function near(days, day, step) {
    const later = days.filter(d => step > 0 ? d > day : d < day)
    return later.length ? later[step > 0 ? 0 : later.length - 1] : ""
}
