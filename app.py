"""Boarded Class - a personal study space, built with Streamlit.

Run with:   streamlit run app.py      (or simply: python app.py)
"""

import html
import os
import sqlite3
import sys
import time
from contextlib import closing
from datetime import date, datetime
from datetime import time as dtime
from urllib.parse import quote_plus

import streamlit as st
from streamlit import config as st_config
from streamlit import runtime


# `python app.py` -> start the Streamlit server for this same file
if __name__ == "__main__" and not runtime.exists():
    from streamlit.web import cli as stcli

    sys.argv = ["streamlit", "run", os.path.abspath(__file__)]
    sys.exit(stcli.main())


DATABASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "database.db")

FOCUS_SECONDS = 25 * 60

DEFAULT_SUBJECTS = ["Python", "Mathematics", "Physics", "Computer Science"]

THEME = {
    "base": "light",
    "primaryColor": "#6c5ba8",
    "backgroundColor": "#faf9fd",
    "secondaryBackgroundColor": "#f2effa",
    "textColor": "#2b263d",
}

# Streamlit sends the theme before our code runs, so on the very first run we
# set our colours and immediately rerun once to show them.
if st_config.get_option("theme.primaryColor") != THEME["primaryColor"]:
    for key, value in THEME.items():
        st_config.set_option(f"theme.{key}", value)
    st_config.set_option("client.toolbarMode", "minimal")  # hides the "Deploy" button
    st.rerun()


# ===================== DATABASE =====================

def get_connection():
    connection = sqlite3.connect(DATABASE)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


# Create tables and safely update an existing database
def create_database():
    with closing(get_connection()) as connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS students (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                student_class TEXT NOT NULL,
                subjects TEXT NOT NULL
            )
        """)

        columns = [
            row["name"]
            for row in connection.execute("PRAGMA table_info(students)")
        ]

        if "daily_target" not in columns:
            connection.execute("""
                ALTER TABLE students
                ADD COLUMN daily_target TEXT DEFAULT '2'
            """)

        connection.execute("""
            CREATE TABLE IF NOT EXISTS student_subjects (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                student_id INTEGER NOT NULL,
                subject_name TEXT NOT NULL,
                total_chapters INTEGER NOT NULL,
                FOREIGN KEY(student_id) REFERENCES students(id)
            )
        """)

        connection.execute("""
            CREATE TABLE IF NOT EXISTS study_sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                subject TEXT NOT NULL,
                chapter TEXT NOT NULL,
                study_date TEXT NOT NULL,
                study_time TEXT NOT NULL,
                duration INTEGER NOT NULL
            )
        """)

        columns = [
            row["name"]
            for row in connection.execute("PRAGMA table_info(study_sessions)")
        ]

        if "completed" not in columns:
            connection.execute("""
                ALTER TABLE study_sessions
                ADD COLUMN completed INTEGER DEFAULT 0
            """)

        # Revision history used to live only in the browser (localStorage)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS revision_sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                subject TEXT NOT NULL,
                chapter TEXT NOT NULL,
                minutes INTEGER NOT NULL DEFAULT 0,
                completed_at TEXT NOT NULL
            )
        """)

        connection.commit()


def run_query(sql, params=()):
    with closing(get_connection()) as connection:
        return connection.execute(sql, params).fetchall()


def run_write(sql, params=()):
    with closing(get_connection()) as connection:
        connection.execute(sql, params)
        connection.commit()


def get_student():
    rows = run_query("SELECT * FROM students WHERE id = 1")
    return rows[0] if rows else None


def get_subjects():
    return run_query("""
        SELECT * FROM student_subjects
        WHERE student_id = 1
        ORDER BY id
    """)


def save_profile(name, student_class, subjects, daily_target):
    with closing(get_connection()) as connection:
        try:
            connection.execute("""
                INSERT OR REPLACE INTO students
                (id, name, student_class, subjects, daily_target)
                VALUES (1, ?, ?, ?, ?)
            """, (
                name,
                student_class,
                ", ".join(subject for subject, _ in subjects),
                str(daily_target),
            ))

            connection.execute(
                "DELETE FROM student_subjects WHERE student_id = 1"
            )

            connection.executemany("""
                INSERT INTO student_subjects
                (student_id, subject_name, total_chapters)
                VALUES (1, ?, ?)
            """, subjects)

            connection.commit()
            return True

        except sqlite3.Error:
            connection.rollback()
            return False


def clear_profile():
    with closing(get_connection()) as connection:
        connection.execute("DELETE FROM student_subjects WHERE student_id = 1")
        connection.execute("DELETE FROM students WHERE id = 1")
        connection.commit()


def get_sessions():
    return run_query("""
        SELECT * FROM study_sessions
        ORDER BY completed, study_date, study_time
    """)


def add_session(subject, chapter, study_date, study_time, duration):
    run_write("""
        INSERT INTO study_sessions
        (subject, chapter, study_date, study_time, duration, completed)
        VALUES (?, ?, ?, ?, ?, 0)
    """, (subject, chapter, study_date, study_time, duration))


def complete_session(session_id):
    run_write(
        "UPDATE study_sessions SET completed = 1 WHERE id = ?", (session_id,)
    )


def delete_session(session_id):
    run_write("DELETE FROM study_sessions WHERE id = ?", (session_id,))


def clear_schedule():
    run_write("DELETE FROM study_sessions")


def get_revisions():
    return run_query(
        "SELECT * FROM revision_sessions ORDER BY completed_at DESC, id DESC"
    )


def add_revision(subject, chapter, minutes):
    run_write("""
        INSERT INTO revision_sessions (subject, chapter, minutes, completed_at)
        VALUES (?, ?, ?, ?)
    """, (subject, chapter, minutes, datetime.now().isoformat(timespec="seconds")))


def delete_revision(revision_id):
    run_write("DELETE FROM revision_sessions WHERE id = ?", (revision_id,))


def clear_revisions():
    run_write("DELETE FROM revision_sessions")


def today_study_minutes():
    today = date.today().isoformat()

    planned = run_query("""
        SELECT COALESCE(SUM(duration), 0) FROM study_sessions
        WHERE completed = 1 AND study_date = ?
    """, (today,))[0][0]

    revised = run_query("""
        SELECT COALESCE(SUM(minutes), 0) FROM revision_sessions
        WHERE substr(completed_at, 1, 10) = ?
    """, (today,))[0][0]

    return planned + revised


def chapters_covered(subject_name):
    """Distinct chapters of a subject finished in the planner or revised."""
    rows = run_query("""
        SELECT lower(trim(chapter)) FROM study_sessions
        WHERE completed = 1 AND lower(trim(subject)) = lower(trim(?))
        UNION
        SELECT lower(trim(chapter)) FROM revision_sessions
        WHERE lower(trim(subject)) = lower(trim(?))
    """, (subject_name, subject_name))
    return len(rows)


# ===================== HELPERS =====================

def esc(value):
    """Make user text safe to put inside HTML."""
    return html.escape(str(value))


def show_html(content, where=st):
    """Show our own HTML. Indented lines would turn into a code block in
    Markdown, so every line is stripped and empty lines are removed first."""
    lines = [line.strip() for line in content.splitlines() if line.strip()]
    where.markdown("\n".join(lines), unsafe_allow_html=True)


def notify(message):
    """Show a toast after the next rerun (st.toast is lost on st.rerun)."""
    st.session_state["flash"] = message


def show_flash():
    message = st.session_state.pop("flash", None)
    if message:
        st.toast(message)


def nice_date(iso_value):
    try:
        value = date.fromisoformat(iso_value)
    except ValueError:
        return iso_value

    if value == date.today():
        return "Today"

    return value.strftime("%a, %d %b %Y")


def nice_time(value):
    try:
        return datetime.strptime(value, "%H:%M").strftime("%I:%M %p").lstrip("0")
    except ValueError:
        return value


def format_minutes(minutes):
    hours, mins = divmod(int(minutes), 60)
    if hours and mins:
        return f"{hours} hr {mins} min"
    if hours:
        return f"{hours} hr"
    return f"{mins} min"


def subject_options():
    names = [row["subject_name"] for row in get_subjects()]
    extra = [name for name in DEFAULT_SUBJECTS if name.lower() not in
             {n.lower() for n in names}]
    return names + extra


def page_header(kicker, title, subtitle):
    show_html(f"""
        <div class="bc-header">
            <p class="bc-kicker">{esc(kicker)}</p>
            <h1>{esc(title)}</h1>
            <p class="bc-subtitle">{esc(subtitle)}</p>
        </div>
        """)


def section_title(kicker, title, subtitle=""):
    sub = f'<p class="bc-subtitle">{esc(subtitle)}</p>' if subtitle else ""
    show_html(f"""
        <div class="bc-section">
            <p class="bc-kicker">{esc(kicker)}</p>
            <h3>{esc(title)}</h3>
            {sub}
        </div>
        """)


def badge(text, tone="neutral"):
    return f'<span class="bc-badge bc-badge-{tone}">{esc(text)}</span>'


@st.dialog("Please confirm")
def confirm_dialog(message, action, done_message, confirm_label="Yes, delete"):
    st.write(message)
    st.caption("This cannot be undone.")

    cancel_col, confirm_col = st.columns(2)

    if cancel_col.button("Cancel", width="stretch"):
        st.rerun()

    if confirm_col.button(confirm_label, type="primary", width="stretch"):
        action()
        notify(done_message)
        st.rerun()


# ===================== STYLES =====================

CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=DM+Sans:opsz,wght@9..40,400;9..40,500;9..40,600;9..40,700&family=Manrope:wght@600;700;800&display=swap');

:root {
    --bc-primary: #6c5ba8;
    --bc-primary-hover: #5a4a94;
    --bc-primary-subtle: #f0edfa;
    --bc-bg: #faf9fd;
    --bc-surface: #ffffff;
    --bc-border: #e7e3ef;
    --bc-divider: #efecf5;
    --bc-text: #2b263d;
    --bc-text-2: #4f4865;
    --bc-muted: #6e6880;
    --bc-success: #2f7a5b;
    --bc-success-subtle: #e6f4ee;
    --bc-warning: #9a5b12;
    --bc-warning-subtle: #fbf0df;
    --bc-danger: #b4434a;
    --bc-peach: #d8a6a5;
    --bc-radius: 14px;
    --bc-shadow: 0 1px 2px rgba(43, 38, 61, .04), 0 8px 24px rgba(43, 38, 61, .06);
}

html, body, .stApp, .stApp p, .stApp label, .stApp input, .stApp textarea,
.stApp button, .stApp li, .stApp td, .stApp th, .stMarkdown {
    font-family: 'DM Sans', system-ui, -apple-system, 'Segoe UI', sans-serif;
}

.stApp h1, .stApp h2, .stApp h3, .stApp h4 {
    font-family: 'Manrope', 'DM Sans', system-ui, sans-serif;
    color: var(--bc-text);
    letter-spacing: -0.02em;
}

.block-container { max-width: 1200px; padding-top: 2.5rem; padding-bottom: 4rem; }

/* Sidebar */
section[data-testid="stSidebar"] { background: #f2effa; border-right: 1px solid var(--bc-border); }
.stApp .bc-brand { display: flex; align-items: center; gap: 12px; padding: 4px 0 8px; }
.stApp .bc-brand-mark {
    width: 40px; height: 40px; border-radius: 12px; display: grid; place-items: center;
    background: var(--bc-primary); color: #fff; font: 800 20px/1 'Manrope', sans-serif;
}
.stApp .bc-brand strong { display: block; font: 800 14px/1.2 'Manrope', sans-serif; letter-spacing: .12em; color: var(--bc-text); }
.stApp .bc-brand small { display: block; font-size: 11px; letter-spacing: .14em; color: var(--bc-muted); margin-top: 2px; }
.stApp .bc-user { display: flex; align-items: center; gap: 12px; padding: 12px; border-radius: 12px;
    background: var(--bc-surface); border: 1px solid var(--bc-border); margin-top: 8px; }
.stApp .bc-avatar { width: 36px; height: 36px; border-radius: 50%; display: grid; place-items: center;
    background: var(--bc-primary-subtle); color: var(--bc-primary); font-weight: 700; flex: none; }
.stApp .bc-user strong { display: block; color: var(--bc-text); font-size: 14px; }
.stApp .bc-user small { display: block; color: var(--bc-muted); font-size: 12px; }
.stApp .bc-quote { color: var(--bc-muted); font-size: 13px; line-height: 1.6; margin: 16px 0 0; font-style: italic; }

/* Streamlit pulls markdown up by 1rem; undo that for our own HTML blocks */
[data-testid="stMarkdownContainer"]:has(> [class^="bc-"]) { margin-bottom: 0; }

/* Typography helpers */
.stApp .bc-header { margin-bottom: 24px; }
.stApp .bc-header h1 { font-size: 2.25rem; line-height: 1.15; margin: 4px 0 8px; padding: 0; }
.stApp .bc-kicker { font-size: 12px; font-weight: 700; letter-spacing: .14em; text-transform: uppercase;
    color: var(--bc-primary); margin: 0; }
.stApp .bc-subtitle { color: var(--bc-muted); margin: 0; font-size: 15px; line-height: 1.6; }
.stApp .bc-section { margin: 32px 0 12px; }
.stApp .bc-section h3 { font-size: 1.35rem; margin: 4px 0 4px; padding: 0; }

/* Bordered containers -> cards */
div[data-testid="stVerticalBlockBorderWrapper"] {
    background: var(--bc-surface);
    border-color: var(--bc-border) !important;
    border-radius: var(--bc-radius) !important;
    box-shadow: var(--bc-shadow);
}

div[data-testid="stForm"] {
    background: var(--bc-surface);
    border: 1px solid var(--bc-border);
    border-radius: var(--bc-radius);
    box-shadow: var(--bc-shadow);
    padding: 24px;
}

/* Buttons */
.stButton > button, .stFormSubmitButton > button, .stLinkButton > a, .stDownloadButton > button {
    border-radius: 10px; font-weight: 600; transition: background-color .15s ease-out, border-color .15s ease-out, transform .15s ease-out;
}
.stButton > button[kind="primary"], .stFormSubmitButton > button[kind="primaryFormSubmit"],
.stFormSubmitButton > button[kind="primary"], .stLinkButton > a[kind="primary"] {
    background: var(--bc-primary); border-color: var(--bc-primary); color: #fff;
}
.stButton > button[kind="primary"]:hover, .stFormSubmitButton > button[kind="primaryFormSubmit"]:hover,
.stFormSubmitButton > button[kind="primary"]:hover, .stLinkButton > a[kind="primary"]:hover {
    background: var(--bc-primary-hover); border-color: var(--bc-primary-hover); color: #fff;
}
.stButton > button:focus-visible, .stFormSubmitButton > button:focus-visible, .stLinkButton > a:focus-visible {
    outline: 2px solid var(--bc-primary); outline-offset: 2px;
}

/* Stat tiles (all three cards in a row get the same height) */
.stApp .bc-stat { min-height: 112px; }
.stApp .bc-stat-label { font-size: 13px; font-weight: 600; color: var(--bc-muted); margin: 0; }
.stApp .bc-stat-value { font: 800 2.25rem/1.1 'Manrope', sans-serif; color: var(--bc-text); margin: 8px 0 4px; letter-spacing: -0.03em; }
.stApp .bc-stat-value small { font-size: 1rem; font-weight: 700; color: var(--bc-muted); letter-spacing: 0; }
.stApp .bc-stat-note { font-size: 13px; color: var(--bc-muted); margin: 0; }

/* Lists & badges */
.stApp .bc-row-title { font: 700 1.05rem/1.3 'Manrope', sans-serif; color: var(--bc-text); margin: 0 0 4px; }
.stApp .bc-row-meta { color: var(--bc-muted); font-size: 14px; margin: 0; line-height: 1.6; }
.stApp .bc-badge { display: inline-block; font-size: 12px; font-weight: 600; padding: 2px 10px; border-radius: 999px;
    margin-left: 8px; vertical-align: middle; }
.stApp .bc-badge-neutral { background: var(--bc-primary-subtle); color: var(--bc-primary); }
.stApp .bc-badge-success { background: var(--bc-success-subtle); color: var(--bc-success); }
.stApp .bc-badge-warning { background: var(--bc-warning-subtle); color: var(--bc-warning); }

/* Timer */
.stApp .bc-timer { font: 800 clamp(3.5rem, 9vw, 5.5rem)/1 'Manrope', sans-serif; letter-spacing: -0.04em;
    color: var(--bc-text); text-align: center; margin: 16px 0 8px; font-variant-numeric: tabular-nums; }
.stApp .bc-timer-state { text-align: center; color: var(--bc-muted); font-size: 14px; margin: 0 0 16px; }

/* Landing page */
.stApp .bc-hero { padding: 24px 0 8px; }
.stApp .bc-hero h1 { font: 800 clamp(2.4rem, 4.4vw, 3.6rem)/1.08 'Manrope', sans-serif; letter-spacing: -0.045em; margin: 16px 0 20px; padding: 0; }
.stApp .bc-accent { color: var(--bc-primary); font-style: normal; }
.stApp .bc-hero p.bc-lead { color: var(--bc-muted); font-size: 17px; line-height: 1.7; max-width: 30rem; margin: 0 0 8px; }
.stApp .bc-preview { background: var(--bc-surface); border: 1px solid var(--bc-border); border-radius: 18px;
    box-shadow: 0 24px 48px rgba(43, 38, 61, .10); padding: 24px; margin-top: 16px; }
.stApp .bc-preview-top { display: flex; justify-content: space-between; align-items: baseline; margin-bottom: 16px; }
.stApp .bc-preview-top strong { font: 700 15px 'Manrope', sans-serif; color: var(--bc-text); }
.stApp .bc-preview-top span { color: var(--bc-muted); font-size: 13px; }
.stApp .bc-bar { height: 8px; background: var(--bc-divider); border-radius: 999px; overflow: hidden; margin: 8px 0 20px; }
.stApp .bc-bar > div { height: 100%; background: var(--bc-primary); border-radius: 999px; }
.stApp .bc-preview-row { display: flex; gap: 12px; align-items: center; padding: 12px 0; border-top: 1px solid var(--bc-divider); }
.stApp .bc-preview-time { flex: none; width: 72px; font-size: 13px; font-weight: 600; color: var(--bc-primary); }
.stApp .bc-preview-row p { margin: 0; color: var(--bc-text-2); font-size: 14px; }
.stApp .bc-preview-row small { color: var(--bc-muted); }
.stApp .bc-steps { display: grid; grid-template-columns: repeat(3, 1fr); gap: 24px; border-top: 1px solid var(--bc-border);
    margin-top: 48px; padding-top: 24px; }
.stApp .bc-steps div span { display: block; font: 800 13px 'Manrope', sans-serif; color: var(--bc-peach); letter-spacing: .08em; }
.stApp .bc-steps div strong { display: block; color: var(--bc-text); margin: 4px 0 2px; font-size: 15px; }
.stApp .bc-steps div p { color: var(--bc-muted); margin: 0; font-size: 14px; line-height: 1.5; }

.stApp .bc-footer { text-align: center; color: var(--bc-muted); font-size: 12px; letter-spacing: .14em; padding-top: 48px; margin: 0; }

@media (max-width: 640px) {
    .block-container { padding-top: 1.5rem; }
    .stApp .bc-steps { grid-template-columns: 1fr; gap: 16px; }
    .stApp .bc-header h1 { font-size: 1.85rem; }
}

@media (prefers-reduced-motion: reduce) {
    .stApp * { transition: none !important; animation: none !important; }
}
</style>
"""


def footer():
    show_html('<p class="bc-footer">BOARDED CLASS &nbsp;·&nbsp; YOUR PROGRESS, YOUR PACE</p>')


# ===================== PAGES =====================

def home_page():
    student = get_student()
    sessions = [s for s in get_sessions() if not s["completed"]][:3]
    minutes = today_study_minutes()
    target = int(student["daily_target"]) if student else 2
    progress = min(100, round(minutes / (target * 60) * 100))

    text_col, art_col = st.columns([1.15, 1], gap="large", vertical_alignment="center")

    with text_col:
        show_html("""
            <div class="bc-hero">
                <p class="bc-kicker">A better way to study</p>
                <h1>Make every <em class="bc-accent">study session</em> count.</h1>
                <p class="bc-lead">Plan your learning, stay consistent and watch your
                progress add up — all in one calm, organised space.</p>
            </div>
            """)

        if student:
            if st.button("Open my dashboard", type="primary", icon=":material/arrow_forward:"):
                st.switch_page(PAGES["dashboard"])
        else:
            if st.button("Get started", type="primary", icon=":material/arrow_forward:"):
                st.switch_page(PAGES["profile"])

        st.caption("Your goals. Your pace. Your progress.")

    with art_col:
        if sessions:
            rows = "".join(
                f"""
                <div class="bc-preview-row">
                    <span class="bc-preview-time">{esc(nice_time(s["study_time"]))}</span>
                    <p><strong>{esc(s["subject"])}</strong> · {esc(s["chapter"])}<br>
                    <small>{esc(nice_date(s["study_date"]))} · {s["duration"]} min</small></p>
                </div>
                """
                for s in sessions
            )
        else:
            rows = """
                <div class="bc-preview-row">
                    <span class="bc-preview-time">Next</span>
                    <p>No sessions planned yet.<br>
                    <small>Add one in the Study Planner to see it here.</small></p>
                </div>
            """

        greeting = f"{esc(student['name'])}'s day" if student else "Your day"

        show_html(f"""
            <div class="bc-preview">
                <div class="bc-preview-top">
                    <strong>{greeting}</strong>
                    <span>{date.today().strftime("%A, %d %B")}</span>
                </div>
                <p class="bc-stat-label">Today's focus</p>
                <p class="bc-stat-value">{format_minutes(minutes)} <small>of {target} hr</small></p>
                <div class="bc-bar"><div style="width:{progress}%"></div></div>
                <p class="bc-stat-label">Up next</p>
                {rows}
            </div>
            """)

    show_html("""
        <div class="bc-steps">
            <div><span>01</span><strong>Plan with purpose</strong>
                <p>Schedule sessions by subject, chapter and time.</p></div>
            <div><span>02</span><strong>Revise with focus</strong>
                <p>25-minute focus timer with a saved revision log.</p></div>
            <div><span>03</span><strong>Check what you know</strong>
                <p>Quick practice sets that score themselves.</p></div>
        </div>
        """)
    footer()


def dashboard_page():
    student = get_student()
    subjects = get_subjects()
    minutes = today_study_minutes()
    target_hours = int(student["daily_target"]) if student else 2

    page_header(
        "Your workspace",
        f"Welcome back, {student['name']}" if student else "Dashboard",
        "A little progress each day adds up.",
    )

    if not student:
        with st.container(border=True):
            st.markdown("#### Set up your student profile")
            st.write(
                "Add your subjects, chapters and a daily study target so your "
                "dashboard can track real progress."
            )
            if st.button("Set up my profile", type="primary", icon=":material/arrow_forward:"):
                st.switch_page(PAGES["profile"])

    total_chapters = sum(s["total_chapters"] for s in subjects)
    covered = sum(min(chapters_covered(s["subject_name"]), s["total_chapters"]) for s in subjects)

    col1, col2, col3 = st.columns(3)

    with col1, st.container(border=True):
        show_html(f"""
            <div class="bc-stat">
                <p class="bc-stat-label">Subjects</p>
                <p class="bc-stat-value">{len(subjects)}</p>
                <p class="bc-stat-note">in your study plan</p>
            </div>
            """)

    with col2, st.container(border=True):
        show_html(f"""
            <div class="bc-stat">
                <p class="bc-stat-label">Chapters covered</p>
                <p class="bc-stat-value">{covered}<small> / {total_chapters}</small></p>
                <p class="bc-stat-note">studied or revised at least once</p>
            </div>
            """)

    with col3, st.container(border=True):
        hours, mins = divmod(minutes, 60)
        percent = min(100, round(minutes / (target_hours * 60) * 100))
        show_html(f"""
            <div class="bc-stat">
                <p class="bc-stat-label">Study time today</p>
                <p class="bc-stat-value">{hours}<small> hr</small> {mins}<small> min</small></p>
                <p class="bc-stat-note">{percent}% of your {target_hours} hr daily target</p>
                <div class="bc-bar" style="margin: 10px 0 0"><div style="width:{percent}%"></div></div>
            </div>
            """)

    left, right = st.columns([1.4, 1], gap="large")

    with left:
        section_title(
            "Your learning list", "Subject progress",
            "Chapters you have completed in the planner or revised."
        )

        if subjects:
            with st.container(border=True):
                for subject in subjects:
                    done = min(chapters_covered(subject["subject_name"]), subject["total_chapters"])
                    st.progress(
                        done / subject["total_chapters"],
                        text=f"**{subject['subject_name']}** — {done} of {subject['total_chapters']} chapters",
                    )
        else:
            st.info("No subjects yet. Add them in your Student Profile.", icon=":material/info:")

        st.page_link(PAGES["profile"], label="Manage subjects", icon=":material/edit:")

    with right:
        section_title("Pick up where you left off", "Up next")

        upcoming = [s for s in get_sessions() if not s["completed"]]

        with st.container(border=True):
            if upcoming:
                nxt = upcoming[0]
                show_html(f"""
                    <p class="bc-row-title">{esc(nxt["subject"])}</p>
                    <p class="bc-row-meta">{esc(nxt["chapter"])}<br>
                    {esc(nice_date(nxt["study_date"]))} at {esc(nice_time(nxt["study_time"]))}
                    · {nxt["duration"]} min</p>
                    """)
                if len(upcoming) > 1:
                    st.caption(f"+ {len(upcoming) - 1} more planned")
            else:
                show_html('<p class="bc-row-meta">Nothing planned yet.</p>')

        st.page_link(PAGES["planner"], label="Plan a study session", icon=":material/event_note:")
        st.page_link(PAGES["revision"], label="Start a focus revision", icon=":material/timer:")
        st.page_link(PAGES["practice"], label="Try a quick practice", icon=":material/edit_note:")

    footer()


def clear_profile_and_form():
    clear_profile()
    # forget what was typed in the form so it starts empty again
    for key in list(st.session_state):
        if key.startswith("profile_"):
            del st.session_state[key]


def profile_page():
    student = get_student()
    subjects = get_subjects()

    page_header(
        "Student profile", "Your details",
        "Your subjects and daily target power the dashboard and planner."
    )

    # How many subject rows to show (outside the form so it updates instantly)
    subject_count = st.number_input(
        "How many subjects do you study?", min_value=1, max_value=12,
        value=max(len(subjects), 1), step=1, key="profile_count",
    )

    with st.form("profile_form"):
        name_col, class_col = st.columns(2)
        name = name_col.text_input(
            "Student name", value=student["name"] if student else "",
            placeholder="e.g. Ayesha Khan", max_chars=60, key="profile_name",
        )
        student_class = class_col.text_input(
            "Class / grade", value=student["student_class"] if student else "",
            placeholder="e.g. Class 12", max_chars=30, key="profile_class",
        )

        st.markdown("**My subjects**")

        rows = []
        for i in range(subject_count):
            # Pre-fill the row with the saved subject, if there is one
            saved_name = subjects[i]["subject_name"] if i < len(subjects) else ""
            saved_chapters = subjects[i]["total_chapters"] if i < len(subjects) else 10

            subject_col, chapter_col = st.columns([3, 1])
            subject_name = subject_col.text_input(
                f"Subject {i + 1}", value=saved_name, placeholder="e.g. Mathematics",
                max_chars=60, key=f"profile_subject_{i}",
            )
            chapters = chapter_col.number_input(
                "Chapters", min_value=1, max_value=200, value=saved_chapters,
                step=1, key=f"profile_chapters_{i}",
            )
            rows.append((subject_name.strip(), int(chapters)))

        hours = [2, 3, 4, 5, 6, 7, 8]
        current = int(student["daily_target"]) if student else 2
        daily_target = st.selectbox(
            "Daily study target", hours,
            index=hours.index(current) if current in hours else 0,
            format_func=lambda h: f"{h} hours", key="profile_target",
        )

        submitted = st.form_submit_button("Save profile", type="primary")

    if submitted:
        subject_names = [subject.lower() for subject, _ in rows]

        if not name.strip():
            st.error("Please enter your name.", icon=":material/error:")
        elif not student_class.strip():
            st.error("Please enter your class or grade.", icon=":material/error:")
        elif "" in subject_names:
            st.error("Please give every subject a name.", icon=":material/error:")
        elif len(set(subject_names)) != len(subject_names):
            st.error("The same subject is listed twice.", icon=":material/error:")
        elif save_profile(name.strip(), student_class.strip(), rows, daily_target):
            notify("Profile saved")
            st.switch_page(PAGES["dashboard"])
        else:
            st.error("Could not save profile. Please try again.", icon=":material/error:")

    if student:
        section_title("Danger zone", "Clear profile", "Removes your details and subjects. Study sessions are kept.")
        if st.button("Clear profile", icon=":material/delete:"):
            confirm_dialog(
                "Clear your student profile and all subjects?",
                clear_profile_and_form, "Profile cleared", "Yes, clear",
            )


def planner_page():
    page_header(
        "Study planner", "Plan your sessions",
        "Organise your subjects and make every study hour count."
    )

    options = [s["subject_name"] for s in get_subjects()]

    form_col, list_col = st.columns([1, 1.5], gap="large")

    with form_col:
        with st.form("session_form", clear_on_submit=True):
            st.markdown("#### Create a study session")
            if options:
                subject = st.selectbox("Subject", options)
            else:
                subject = st.text_input("Subject", placeholder="e.g. Physics", max_chars=60)
                st.caption("Tip: add subjects in your profile to pick them from a list.")

            chapter = st.text_input("Chapter", placeholder="e.g. Laws of Motion", max_chars=80)

            date_col, time_col = st.columns(2)
            study_date = date_col.date_input("Date", value=date.today(), format="DD/MM/YYYY")
            study_time = time_col.time_input("Time", value=dtime(17, 0), step=900)

            duration = st.number_input("Duration (minutes)", min_value=5, max_value=600, value=45, step=5)

            if st.form_submit_button("Add study session", type="primary", icon=":material/add:"):
                subject = (subject or "").strip()
                chapter = chapter.strip()

                if not subject or not chapter:
                    st.error("Please enter both a subject and a chapter.", icon=":material/error:")
                else:
                    add_session(
                        subject, chapter, study_date.isoformat(),
                        study_time.strftime("%H:%M"), int(duration),
                    )
                    notify("Study session added")
                    st.rerun()

    with list_col:
        sessions = get_sessions()
        pending = [s for s in sessions if not s["completed"]]
        done = [s for s in sessions if s["completed"]]

        head_col, clear_col = st.columns([3, 1], vertical_alignment="bottom")
        with head_col:
            section_title("Your learning journey", "My study schedule")
        if sessions and clear_col.button("Clear all", icon=":material/delete_sweep:", width="stretch"):
            confirm_dialog(
                "Delete every study session in your schedule?",
                clear_schedule, "Schedule cleared",
            )

        if not sessions:
            st.info("No study sessions planned yet. Add your first session!", icon=":material/event_note:")

        today = date.today().isoformat()

        for session in pending + done:
            with st.container(border=True):
                info_col, action_col = st.columns([3, 1.3], vertical_alignment="center")

                if session["completed"]:
                    tag = badge("Completed", "success")
                elif session["study_date"] < today:
                    tag = badge("Overdue", "warning")
                elif session["study_date"] == today:
                    tag = badge("Today")
                else:
                    tag = ""

                show_html(f"""
                    <p class="bc-row-title">{esc(session["subject"])}{tag}</p>
                    <p class="bc-row-meta">{esc(session["chapter"])}<br>
                    {esc(nice_date(session["study_date"]))} at {esc(nice_time(session["study_time"]))}
                    · {session["duration"]} min</p>
                    """, info_col)

                with action_col:
                    if not session["completed"]:
                        if st.button("Mark done", key=f"done_{session['id']}", type="primary",
                                     icon=":material/check:", width="stretch"):
                            complete_session(session["id"])
                            notify("Nice work — session completed")
                            st.rerun()

                    if st.button("Delete", key=f"del_{session['id']}",
                                 icon=":material/delete:", width="stretch"):
                        confirm_dialog(
                            f"Delete the {session['subject']} session ({session['chapter']})?",
                            lambda sid=session["id"]: delete_session(sid),
                            "Session deleted",
                        )

    footer()


def timer_elapsed():
    elapsed = st.session_state.timer_elapsed
    if st.session_state.timer_running:
        elapsed += time.time() - st.session_state.timer_started_at
    return min(elapsed, FOCUS_SECONDS)


def reset_timer():
    st.session_state.timer_running = False
    st.session_state.timer_elapsed = 0.0
    st.session_state.timer_started_at = 0.0


def revision_page():
    st.session_state.setdefault("timer_running", False)
    st.session_state.setdefault("timer_elapsed", 0.0)
    st.session_state.setdefault("timer_started_at", 0.0)

    page_header(
        "Revision mode", "Focus, revise, remember",
        "Pick a chapter, start the 25-minute focus timer and log it when you finish."
    )

    timer_col, history_col = st.columns([1.1, 1], gap="large")

    with timer_col, st.container(border=True):
        st.markdown("#### Start your revision")
        subject = st.selectbox("Subject", subject_options(), key="rev_subject")
        # Empty the chapter box after a revision was logged (must happen before the widget is drawn)
        if st.session_state.pop("clear_rev_chapter", False):
            st.session_state.rev_chapter = ""
        chapter = st.text_input("Chapter / topic", placeholder="e.g. Quadratic Equations",
                                key="rev_chapter", max_chars=80)

        # Re-render only the timer every second while it is running
        @st.fragment(run_every=1 if st.session_state.timer_running else None)
        def timer_view():
            elapsed = timer_elapsed()
            remaining = FOCUS_SECONDS - elapsed

            if st.session_state.timer_running and remaining <= 0:
                st.session_state.timer_running = False
                st.session_state.timer_elapsed = FOCUS_SECONDS
                notify("Focus session complete — great work! Log it below.")
                st.rerun()

            mins, secs = divmod(int(round(remaining)), 60)

            if st.session_state.timer_running:
                state = "Focusing…"
            elif remaining <= 0:
                state = "Time is up — log your revision"
            elif elapsed > 0:
                state = "Paused"
            else:
                state = "Ready when you are"

            st.markdown(
                f'<p class="bc-timer" role="timer" aria-live="off">{mins:02d}:{secs:02d}</p>'
                f'<p class="bc-timer-state">{state}</p>',
                unsafe_allow_html=True,
            )
            st.progress(elapsed / FOCUS_SECONDS)

        timer_view()

        start_col, pause_col, reset_col = st.columns(3)

        if start_col.button("Start", type="primary", icon=":material/play_arrow:", width="stretch",
                            disabled=st.session_state.timer_running or timer_elapsed() >= FOCUS_SECONDS):
            st.session_state.timer_running = True
            st.session_state.timer_started_at = time.time()
            st.rerun()

        if pause_col.button("Pause", icon=":material/pause:", width="stretch",
                            disabled=not st.session_state.timer_running):
            st.session_state.timer_elapsed = timer_elapsed()
            st.session_state.timer_running = False
            st.rerun()

        if reset_col.button("Reset", icon=":material/restart_alt:", width="stretch"):
            reset_timer()
            st.rerun()

        if st.button("Complete revision", icon=":material/task_alt:", width="stretch"):
            if not chapter.strip():
                st.error("Please enter the chapter or topic first.", icon=":material/error:")
            elif timer_elapsed() == 0:
                st.error("Start the timer first, then log your revision.", icon=":material/error:")
            else:
                # Round to the nearest minute, but always count at least 1 minute
                minutes = max(1, round(timer_elapsed() / 60))
                add_revision(subject, chapter.strip(), minutes)
                reset_timer()
                st.session_state.clear_rev_chapter = True
                notify("Revision added to your history")
                st.rerun()

    with history_col:
        revisions = get_revisions()

        head_col, clear_col = st.columns([3, 1.2], vertical_alignment="bottom")
        with head_col:
            section_title("Your log", "Revision history")
        if revisions and clear_col.button("Clear all", key="clear_rev",
                                          icon=":material/delete_sweep:", width="stretch"):
            confirm_dialog(
                "Clear your entire revision history?",
                clear_revisions, "Revision history cleared",
            )

        if not revisions:
            st.info("No completed revisions yet.", icon=":material/history:")

        for revision in revisions:
            with st.container(border=True):
                info_col, action_col = st.columns([4, 1], vertical_alignment="center")
                completed = datetime.fromisoformat(revision["completed_at"])
                show_html(f"""
                    <p class="bc-row-title">{esc(revision["subject"])}{badge(format_minutes(revision["minutes"]))}</p>
                    <p class="bc-row-meta">{esc(revision["chapter"])}<br>
                    {esc(nice_date(completed.date().isoformat()))} at {completed.strftime("%I:%M %p").lstrip("0")}</p>
                    """, info_col)
                if action_col.button("", key=f"rev_del_{revision['id']}", icon=":material/delete:",
                                     help="Delete this record"):
                    delete_revision(revision["id"])
                    notify("Revision record deleted")
                    st.rerun()

    footer()


PRACTICE_SETS = {
    "Python": [
        {"type": "mcq", "q": "Which keyword is used to define a function in Python?",
         "options": ["function", "def", "define"], "answer": "def"},
        {"type": "mcq", "q": "Which data type stores True or False?",
         "options": ["String", "Integer", "Boolean"], "answer": "Boolean"},
        {"type": "blank", "q": "Python uses ______ to display output.",
         "answers": ["print", "print()"], "shown": "print()"},
    ],
    "Mathematics": [
        {"type": "mcq", "q": "What is the sum of the interior angles of a triangle?",
         "options": ["90°", "180°", "360°"], "answer": "180°"},
        {"type": "mcq", "q": "What is the derivative of x²?",
         "options": ["x", "2x", "x³ / 3"], "answer": "2x"},
        {"type": "blank", "q": "The square root of 144 is ______.",
         "answers": ["12", "twelve"], "shown": "12"},
    ],
    "Physics": [
        {"type": "mcq", "q": "What is the SI unit of force?",
         "options": ["Joule", "Newton", "Watt"], "answer": "Newton"},
        {"type": "mcq", "q": "The speed of light in vacuum is about…",
         "options": ["3 × 10⁵ m/s", "3 × 10⁸ m/s", "3 × 10¹⁰ m/s"], "answer": "3 × 10⁸ m/s"},
        {"type": "blank", "q": "The rate of change of velocity is called ______.",
         "answers": ["acceleration"], "shown": "acceleration"},
    ],
    "Computer Science": [
        {"type": "mcq", "q": "Which data structure works on a First In, First Out basis?",
         "options": ["Stack", "Queue", "Tree"], "answer": "Queue"},
        {"type": "mcq", "q": "How many bits are there in one byte?",
         "options": ["4", "8", "16"], "answer": "8"},
        {"type": "blank", "q": "CPU stands for Central ______ Unit.",
         "answers": ["processing"], "shown": "Processing"},
    ],
}


def practice_page():
    page_header(
        "Practice mode", "Check what you know",
        "Answer three quick questions and get your score instantly."
    )

    subject = st.segmented_control(
        "Choose your subject", list(PRACTICE_SETS), default="Python", key="practice_subject",
    ) or "Python"

    questions = PRACTICE_SETS[subject]

    with st.form(f"practice_{subject}"):
        answers = []
        for number, question in enumerate(questions, start=1):
            if question["type"] == "mcq":
                answers.append(st.radio(
                    f"**{number}.** {question['q']}", question["options"],
                    index=None, key=f"{subject}_q{number}",
                ))
            else:
                answers.append(st.text_input(
                    f"**{number}.** {question['q']}", placeholder="Your answer",
                    key=f"{subject}_q{number}",
                ))

        submitted = st.form_submit_button("Submit answers", type="primary")

    if submitted:
        if any(a is None or (isinstance(a, str) and not a.strip()) for a in answers):
            st.warning("Please answer all three questions.", icon=":material/warning:")
            return

        score = 0
        feedback = []

        for number, (question, answer) in enumerate(zip(questions, answers), start=1):
            if question["type"] == "mcq":
                correct = answer == question["answer"]
                right = question["answer"]
            else:
                correct = answer.strip().lower() in question["answers"]
                right = question["shown"]

            score += correct
            feedback.append((number, correct, right))

        if score == len(questions):
            st.success(f"Your score: {score} / {len(questions)} — excellent work!", icon=":material/celebration:")
        else:
            st.info(f"Your score: {score} / {len(questions)} — keep practising!", icon=":material/school:")

        for number, correct, right in feedback:
            if correct:
                st.markdown(f":green[:material/check_circle:] Question {number} — correct")
            else:
                st.markdown(f":red[:material/cancel:] Question {number} — correct answer: **{right}**")

    footer()


def lectures_page():
    page_header(
        "Smart lecture finder", "Find the right lecture",
        "Search trusted video and learning resources for any chapter."
    )

    with st.form("lecture_form"):
        subject_col, topic_col = st.columns([1, 1.6])
        subject = subject_col.selectbox("Subject", subject_options())
        topic = topic_col.text_input("Topic or chapter", placeholder="e.g. Python loops", max_chars=100)
        submitted = st.form_submit_button("Find lectures", type="primary", icon=":material/search:")

    if submitted:
        topic = topic.strip()
        if not topic:
            st.warning("Please enter a topic or chapter.", icon=":material/warning:")
            return

        query = f"{subject} {topic} lecture"
        results = [
            ("YouTube video lectures", "Video lectures and full tutorials for this topic.",
             "https://www.youtube.com/results?search_query=" + quote_plus(query)),
            ("Beginner-friendly tutorials", "Gentle, step-by-step explanations to get started.",
             "https://www.youtube.com/results?search_query=" + quote_plus(query + " for beginners")),
            ("Google learning resources", "Notes, articles and practice material from the web.",
             "https://www.google.com/search?q=" + quote_plus(query + " educational resources")),
        ]

        section_title("Lecture results", f"{subject}: {topic}")

        for title, description, url in results:
            with st.container(border=True):
                info_col, link_col = st.columns([3, 1], vertical_alignment="center")
                show_html(f'<p class="bc-row-title">{esc(title)}</p><p class="bc-row-meta">{esc(description)}</p>', info_col)
                link_col.link_button("Open", url, icon=":material/open_in_new:", width="stretch")

    footer()


# ===================== APP =====================

st.set_page_config(
    page_title="Boarded Class",
    page_icon=":material/menu_book:",
    layout="wide",
)

create_database()
st.markdown(CSS, unsafe_allow_html=True)

PAGES = {
    "home": st.Page(home_page, title="Home", icon=":material/home:", url_path="home", default=True),
    "dashboard": st.Page(dashboard_page, title="Dashboard", icon=":material/space_dashboard:", url_path="dashboard"),
    "profile": st.Page(profile_page, title="Student Profile", icon=":material/person:", url_path="profile"),
    "planner": st.Page(planner_page, title="Study Planner", icon=":material/event_note:", url_path="planner"),
    "revision": st.Page(revision_page, title="Revision Mode", icon=":material/timer:", url_path="revision"),
    "practice": st.Page(practice_page, title="Practice Mode", icon=":material/edit_note:", url_path="practice"),
    "lectures": st.Page(lectures_page, title="Lecture Finder", icon=":material/search:", url_path="lectures"),
}

navigation = st.navigation(
    {
        "": [PAGES["home"]],
        "Workspace": [PAGES[k] for k in ("dashboard", "profile", "planner", "revision", "practice", "lectures")],
    }
)

with st.sidebar:
    show_html("""
        <div class="bc-brand">
            <span class="bc-brand-mark">b.</span>
            <span><strong>BOARDED CLASS</strong><small>YOUR STUDY SPACE</small></span>
        </div>
        """)

    current_student = get_student()
    initial_letter = current_student["name"][0].upper() if current_student else "S"
    show_html(f"""
        <div class="bc-user">
            <span class="bc-avatar">{esc(initial_letter)}</span>
            <span><strong>{esc(current_student["name"]) if current_student else "Your study space"}</strong>
            <small>{esc(current_student["student_class"]) if current_student else "Student"}</small></span>
        </div>
        <p class="bc-quote">“Small steps every day lead to big results.”</p>
        """)

show_flash()
navigation.run()
