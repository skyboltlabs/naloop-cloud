"""Render tenant-scoped admin replies as native WhatsApp text."""

HELP = (
    "🧭 *Naloop admin commands*\n\n"
    "🟢 *STATUS* · Front desk and handoff queue\n"
    "📋 *REPORT* · Full activity report\n"
    "📊 *STATS* · Seven-day message chart\n"
    "📌 *SUMMARY* · Quick totals\n\n"
    "Send a command as its own message."
)


def daily_chart(days):
    peak = max((day["messages"] for day in days), default=0)
    rows = []
    for day in days:
        count = day["messages"]
        bar = "█" * ((count * 12 + peak - 1) // peak) if count else "·"
        rows.append(f"{day['day']} {bar} {count:,}")
    return "📊 *Last 7 days · messages (SAST)*\n" + "\n".join(rows) if rows else ""


def render_admin_report(command, data):
    name = " ".join(data.get("business", "Naloop workspace").split()).replace("*", "")
    incoming = data.get("incoming")
    messages = f"💬 Messages exchanged: {data['messages']:,}"
    if incoming is not None:
        messages += f" ({incoming:,} in · {data['outgoing']:,} out)"
    total = (
        f"👥 Customers: {data.get('customers', data['conversations']):,}\n"
        f"🗂 Conversations: {data['conversations']:,}\n"
        f"{messages}\n🎯 Leads captured: {data['leads']:,}"
    )
    queue = (
        f"🔔 Waiting for a person: {data['awaitingHuman']:,}\n"
        f"🤝 With your team: {data.get('withTeam', 0):,}\n"
        f"✅ Resolved: {data.get('resolved', 0):,}"
    )
    chart = daily_chart(data.get("daily", []))
    if command == "status":
        state = "On" if data.get("aiEnabled") else "Off"
        eligibility = data.get("eligibility", "")
        workspace = f"\n📅 Workspace access: {eligibility.capitalize()}" if eligibility else ""
        return f"🟢 *{name} · Front desk status*\n\n🤖 Automated replies: {state}{workspace}\n\n{queue}\n\nSend REPORT for activity and totals."
    if command == "stats":
        return "\n\n".join(part for part in (f"📈 *{name} · Activity*", chart, messages, "Send REPORT for the full picture.") if part)
    if command == "summary":
        return f"📌 *{name} · At a glance*\n\n{total}\n🔔 Waiting for a person: {data['awaitingHuman']:,}"
    escalations = f"\n📣 Handoffs recorded: {data['escalations']:,}" if "escalations" in data else ""
    return "\n\n".join(part for part in (f"📋 *{name} · Admin report*", "*All-time activity*\n" + total + escalations, queue, chart, "Send ADMIN HELP for commands.") if part)
