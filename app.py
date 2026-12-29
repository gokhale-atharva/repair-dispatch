from datetime import date as calendar_date, datetime
from html import escape
from json import dumps
from pathlib import Path

import streamlit as st
from dotenv import load_dotenv
from pymongo.errors import PyMongoError

from dispatch.domain import SLOT_IDS, SLOTS, TECHNICIANS, tomorrow
from dispatch.intelligence import key_available
from dispatch.scenarios import DEMO
from dispatch.store import HUMAN_FILTER, SCHEDULE_SQL, Store
from dispatch.theme import appliance_icon, asset_styles, icon
from dispatch.workflow import build_workflow, run_call

ROOT = Path(__file__).resolve().parent
KEYS = {"1": "1 Confirm", "2": "2 Cancel", "3": "3 Reschedule", "7": "7 Invalid key", "none": "No answer"}
STATUS_LABELS = {
    "needs_human": "Needs review",
    "slot_full": "Window full",
    "waitlist_assigned": "Waitlist assigned",
    "opted_out": "Do not call",
    "suppressed": "Call skipped",
}
SLOT_LABELS = dict(zip(SLOT_IDS, SLOTS))


@st.cache_resource
def get_store():
    return Store.from_env()


@st.cache_resource
def get_graph(_store, live):
    return build_workflow(_store, use_model=live)


def outcome_label(value):
    return STATUS_LABELS.get(value, value.replace("_", " ").capitalize())


def window_label(index):
    return SLOTS[index] if index is not None else "Any window"


def status_tone(value):
    if value in {"confirmed", "rescheduled", "waitlist_assigned", "assigned", "available"}:
        return "success"
    if value in {"needs_human", "urgent", "opted_out", "suppressed"}:
        return "attention"
    if value in {"slot_full", "invalid_key", "pending_reschedule", "unconfirmed"}:
        return "warning"
    return ""


def pill(value):
    return f'<span class="dispatch-pill {status_tone(value)}">{escape(outcome_label(value))}</span>'


def section_heading(title, description, symbol):
    st.html(f"""
    <header class="dispatch-card">
      <span class="dispatch-heading-icon">{icon(symbol)}</span>
      <div><h2>{escape(title)}</h2><p>{escape(description)}</p></div>
    </header>
    """)


def top_bar(service_date, store_mode, schedule, waitlist, handoffs, audit_ready):
    service_day = calendar_date.fromisoformat(service_date).strftime("%A, %d %B")
    st.html(f"""
    <header class="dispatch-header">
      <div class="dispatch-brand">
        <span class="dispatch-brand-icon">{icon("wrench")}</span>
        <div>
          <h1>Repair Dispatch</h1>
          <p class="dispatch-lede">Simulate customer calls and organize tomorrow’s appliance repair visits.</p>
        </div>
      </div>
      <div class="dispatch-service">
        {icon("calendar-clock")}
        <div>
          <span>Tomorrow’s service date</span>
          <time datetime="{service_date}">{service_day}</time>
          <small>Mock data · {escape(store_mode)}</small>
        </div>
      </div>
    </header>
    """)
    metrics = (
        ("Scheduled visits", len(schedule), "calendar-days"),
        ("Confirmed or moved", sum(row["status"] in {"confirmed", "rescheduled"} for row in schedule), "calendar-check"),
        ("Waiting for a slot", sum(row["promoted_visit_id"] is None for row in waitlist), "timer"),
        ("Human review", len(handoffs) if audit_ready else "Unavailable", "shield-alert"),
    )
    cards = "".join(
        f'<div class="{("dispatch-metric-review" if name == "Human review" and handoffs else "")}">'
        f"<dt>{icon(symbol)}{name}</dt><dd>{value}</dd></div>" for name, value, symbol in metrics
    )
    st.html(f'<dl class="dispatch-metrics">{cards}</dl>')


def call_setup(store, service_date, names):
    section_heading("Set up a call", "Pick a scenario or edit the customer’s response.", "phone-call")
    scenario_field, visit_field = st.columns(2, gap="small")
    with scenario_field:
        preset = st.selectbox("Scenario", DEMO, format_func=lambda case: case.name)
    visit_ids = list(names)
    selected_id = f"{service_date}-V{preset.visit:02}"
    preferred = visit_ids.index(selected_id) if selected_id in names else 0
    with visit_field:
        visit_id = st.selectbox("Visit", visit_ids, index=preferred, key=f"visit-{preset.name}",
                                format_func=lambda selected: f"{names[selected]['name']} · {names[selected]['appliance']}")
    visit = names[visit_id]
    description = (
        f"{visit['technician']} · {window_label(visit['slot'])}" if visit["technician"] else "No assigned window"
    )
    status = "opted_out" if visit["do_not_call"] else visit["status"]
    st.html(f"""
    <div class="dispatch-visit">
      <span class="dispatch-appliance">{appliance_icon(visit["appliance"])}{escape(description)}</span>
      {pill(status)}
    </div>
    """)
    response = st.pills("Keypad response", tuple(KEYS), default=preset.key or "none",
                        format_func=KEYS.get, key=f"key-{preset.name}")
    has_reply = response in {"1", "2", "3"}
    if response in {"1", "3"}:
        reply_hint = "Include the appliance problem, a nearby landmark and a specific time window."
    elif response == "2":
        reply_hint = "Optional. The customer can also ask to stop future calls."
    else:
        reply_hint = "This keypad response doesn’t collect call details."
    reply = st.text_area("Customer reply in Hindi or English", value=preset.reply, key=f"reply-{preset.name}",
                         placeholder="Fridge is not cooling; near the clinic; 9 to 11",
                         height=88, disabled=not has_reply, help=reply_hint)
    if response in {"1", "3"}:
        st.caption("Time windows: " + " · ".join(SLOTS))
    if st.button("Run simulated call", type="primary", width="stretch", disabled=response is None,
                 icon=":material/play_arrow:"):
        with st.spinner("Running the call and checking the schedule…", show_time=True):
            try:
                graph = get_graph(store, st.session_state.get("use_gemini", False))
                st.session_state.last_call = run_call(
                    graph, visit_id, None if response == "none" else response, reply if has_reply else ""
                )
            except Exception as exc:
                st.error(f"The call could not finish ({type(exc).__name__}). Check the database connection.")
            else:
                st.rerun()
    with st.expander("Extraction settings"):
        st.toggle(
            "Use Gemini for detail extraction", value=False, key="use_gemini", disabled=not key_available(),
            help="Send mock call text to the configured Gemini account using LangChain.",
        )
        st.caption(
            "The offline parser covers the built-in scenarios. Enable Gemini for more varied replies."
            if key_available() else "The offline parser is active. Configure a Gemini key to enable model extraction."
        )


def transcript(turns):
    bubbles = "".join(
        f'<div class="dispatch-turn {escape(turn["speaker"])}"><span>{escape(turn["speaker"].capitalize())}</span>'
        f'<p>{escape(turn["text"])}</p></div>'
        for turn in turns
    )
    st.html(f'<div class="dispatch-transcript" role="log" aria-label="Call transcript">{bubbles}</div>')


def extracted_details(details):
    window = details.get("preferred_slot")
    fields = {
        "Appliance problem": details.get("problem"),
        "Landmark": details.get("landmark"),
        "Preferred window": SLOT_LABELS.get(window, window),
    }
    blocks = "".join(
        f"<div><dt>{name}</dt><dd>{escape(value or 'Not provided')}</dd></div>" for name, value in fields.items()
    )
    st.html(f'<dl class="dispatch-details">{blocks}</dl>')
    with st.expander("Extracted JSON"):
        st.json(details)


def call_outcome(names):
    section_heading("Call outcome", "See the latest decision and what the agent collected.", "workflow")
    result = st.session_state.get("last_call")
    if not result:
        st.html("""
        <div class="dispatch-preview">
          <small>Simulated call menu</small>
          <ul class="dispatch-menu">
            <li><kbd>1</kbd> Confirm the visit</li>
            <li><kbd>2</kbd> Cancel and release the slot</li>
            <li><kbd>3</kbd> Request another time</li>
          </ul>
        </div>
        """)
        return

    visit = names.get(result["visit_id"])
    owner = visit["name"] if visit else result["visit_id"]
    action = result["outcome"]
    primary, *updates = result["decisions"]
    alternatives = ""
    if result.get("alternatives"):
        options = " · ".join(result["alternatives"])
        alternatives = f'<p class="dispatch-alternatives">Available windows · {escape(options)}</p>'
    st.html(f"""
    <section class="dispatch-decision {status_tone(action)}" role="status">
      <small>{escape(owner)} · Latest simulated call</small>
      <h3>{escape(outcome_label(action))}</h3>
      <p>{escape(primary["reason"])}</p>
      {alternatives}
    </section>
    """)
    for update in updates:
        st.success(update["reason"], icon=":material/event_available:")
    if result["audit_pending"]:
        st.warning("The database saved this call. Its transcript is queued for the audit store.")
    if result.get("faq"):
        st.caption(f"FAQ source: {result['faq']['source'] or 'No matching entry'}")
    if result.get("details"):
        extracted_details(result["details"])
    if result["transcript"]:
        with st.expander("Transcript", expanded=True):
            transcript(result["transcript"])
    with st.expander("Run details"):
        st.caption(f"Extraction: {result['source']}")
        st.code(result["run_id"], language=None)


def technician_card(name, appointments):
    rows = []
    for slot, window in enumerate(SLOTS):
        row = appointments.get(slot)
        appliance = (
            f'<small class="dispatch-appliance">{appliance_icon(row["appliance"])}{escape(row["appliance"])}</small>'
            if row else ""
        )
        rows.append(f"""
        <li class="dispatch-slot">
          <div>
            <small class="dispatch-slot-time">{window}</small>
            <p>{escape(row["customer"]) if row else "Open slot"}</p>
            {appliance}
          </div>
          {pill(row["status"] if row else "available")}
        </li>
        """)
    return f"""
    <section class="dispatch-technician">
      <header>
        {icon("user-round-cog")}
        <div><h3>{escape(name)}</h3><span>{len(appointments)} of {len(SLOTS)} slots booked</span></div>
      </header>
      <ol>{''.join(rows)}</ol>
    </section>
    """


def schedule_view(schedule, waitlist):
    section_heading("Tomorrow by technician", "Compare booked visits and open windows at a glance.", "calendar-clock")
    names = sorted(set(TECHNICIANS) | {row["technician"] for row in schedule})
    cards = "".join(
        technician_card(name, {row["slot"]: row for row in schedule if row["technician"] == name})
        for name in names
    )
    st.html(f'<div class="dispatch-schedule">{cards}</div>')
    section_heading("Waiting list", "Eligible customers are offered a freed slot in order.", "list-ordered")
    entries = "".join(f"""
        <li class="dispatch-log-entry">
          <div><strong>{escape(row["name"])}</strong>
          <span class="dispatch-appliance">{appliance_icon(row["appliance"])}{escape(row["appliance"])} · {escape(window_label(row["preferred_slot"]))}</span></div>
          {pill("assigned" if row["promoted_visit_id"] else "waiting")}
        </li>""" for row in waitlist)
    st.html(f'<ol class="dispatch-waitlist">{entries}</ol>')
    with st.expander("SQL schema and schedule query"):
        st.code(SCHEDULE_SQL.replace("?", ":service_date").strip(), language="sql")
        st.code((ROOT / "schema.sql").read_text(encoding="utf-8"), language="sql")


def log_entry(doc, names, urgent=False):
    visit = names.get(doc["visit_id"], {})
    customer = visit.get("name", doc["visit_id"])
    call_time = datetime.fromisoformat(doc["created_at"]).astimezone().strftime("%H:%M")
    label = "Urgent" if urgent else outcome_label(doc["outcome"])
    reason = doc["human_reason"] or doc["decisions"][0]["reason"]
    with st.expander(f"{customer} · {label} · {call_time}"):
        st.html(f"""
        <div class="dispatch-log-entry">
          <div><strong>{escape(customer)}</strong><span>{escape(visit.get("appliance", ""))}</span></div>
          {pill("urgent" if urgent else doc["outcome"])}
          <p>{escape(reason)}</p>
        </div>
        """)
        if doc["transcript"]:
            conversation, document = st.tabs(["Transcript", "Saved MongoDB document"])
            with conversation:
                transcript(doc["transcript"])
            with document:
                st.json(doc)
        else:
            st.json(doc)


def human_queue(handoffs, names, service_date, audit_ready):
    section_heading("Human review", "Urgent cases appear first. Open a case to see the handoff and conversation.", "shield-alert")
    if not handoffs and audit_ready:
        st.info("No cases need human review yet.")
    for doc in sorted(handoffs, key=lambda doc: not bool((doc.get("details") or {}).get("urgent"))):
        log_entry(doc, names, urgent=bool((doc.get("details") or {}).get("urgent")))
    with st.expander("MongoDB query"):
        st.code(f'db.calls.find({dumps({"service_date": service_date, **HUMAN_FILTER})})', language="javascript")


def call_log(records, names, audit_ready):
    section_heading("Call log", "Find a previous call and inspect its saved decision.", "clipboard-list")
    if not records:
        if audit_ready:
            st.info("Completed call attempts will appear here.")
        return
    outcomes = sorted({doc["outcome"] for doc in records}, key=outcome_label)
    selected = st.selectbox("Filter by outcome", [None, *outcomes],
                            format_func=lambda key: "All outcomes" if key is None else outcome_label(key))
    for doc in records:
        if selected is None or doc["outcome"] == selected:
            log_entry(doc, names)


def main():
    load_dotenv(ROOT / ".env")
    st.set_page_config(page_title="Repair Dispatch", page_icon=":material/home_repair_service:", layout="wide")
    st.html(asset_styles())
    st.html(ROOT / "dispatch" / "ui.css")
    service_date = tomorrow()
    try:
        store = get_store()
        store.seed(service_date)
        audit_ready = store.flush()
        visits = store.visits(service_date)
        schedule = store.schedule(service_date)
        waitlist = store.waiting(service_date)
    except Exception as exc:
        st.error(f"The dispatch database is unavailable ({type(exc).__name__}). Check the database services and reload.")
        st.stop()
    try:
        records = store.audit.list(service_date)
        handoffs = store.audit.list(service_date, human_only=True)
    except (OSError, PyMongoError):
        records, handoffs, audit_ready = [], [], False
    names = {visit["id"]: visit for visit in visits}

    top_bar(service_date, store.mode, schedule, waitlist, handoffs, audit_ready)
    if not audit_ready:
        st.warning("The audit store is unavailable. Saved schedule changes and pending call logs are safe in the dispatch database.")
    simulator, schedule_tab, review, activity = st.tabs(["Call simulator", "Schedule", "Human review", "Call log"])
    with simulator:
        controls, result_area = st.columns([1, 1], gap="medium")
        with controls, st.container(border=True, key="call-setup"):
            call_setup(store, service_date, names)
        with result_area, st.container(border=True, key="call-outcome"):
            call_outcome(names)
    with schedule_tab:
        schedule_view(schedule, waitlist)
    with review:
        human_queue(handoffs, names, service_date, audit_ready)
    with activity:
        call_log(records, names, audit_ready)


if __name__ == "__main__":
    main()
