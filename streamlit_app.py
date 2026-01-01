import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

from main import DB_PATH, ensure_sample_db, generate_sql, execute_sql

# Use ASCII-only icon to avoid encoding issues in this environment.
st.set_page_config(page_title="XBTO Enterprise Banking – Text2SQL", page_icon="SQL", layout="wide")

# Always seed on app load so data is ready before the first run
ensure_sample_db(DB_PATH)

# Helpers
def format_amount_df(df: pd.DataFrame) -> pd.DataFrame:
    if "amount" in df.columns:
        df = df.copy()
        def _fmt(val):
            try:
                return f"${float(val):,.2f}"
            except Exception:
                return val
        df["amount"] = df["amount"].apply(_fmt)
    return df

# Global styles and hero
st.markdown(
    """
    <style>
    .hero {
        padding: 20px 24px;
        border-radius: 12px;
        background: linear-gradient(135deg, #0f172a, #1d4ed8);
        color: #f8fafc;
        margin-bottom: 18px;
        box-shadow: 0 10px 40px rgba(0,0,0,0.18);
    }
    .hero h1 { margin: 0; font-size: 28px; }
    .hero p { margin: 6px 0 0 0; color: #e2e8f0; }
    .badge {
        display: inline-block;
        padding: 4px 10px;
        border-radius: 999px;
        background: rgba(255,255,255,0.16);
        color: #e2e8f0;
        font-size: 12px;
        letter-spacing: 0.4px;
        margin-bottom: 10px;
        text-transform: uppercase;
        font-weight: 800;
    }
    .prompt-label { font-weight: 600; color: #0f172a; margin-bottom: 6px; }
    /* Primary button (Generate & Run) */
    div.stButton button[kind="primary"] {
        background:#a78bfa;
        color:#fff;
        border:none;
        border-radius:8px;
        padding:10px 18px;
        font-weight:700;
    }
    div.stButton button[kind="primary"]:hover {
        background:#9276f0;
        color:#fff;
    }
    /* Bold headers for dataframes */
    .dataframe th {
        font-weight: 800 !important;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

st.markdown(
    """
    <div class="hero">
        <div class="badge">XBTO Enterprise Banking</div>
        <h1>Text-to-SQL Feature</h1>
        <p>Ask in plain English. We draft SQL and return live results from the Database.</p>
    </div>
    """,
    unsafe_allow_html=True,
)

st.markdown(
    """
**Sample schema**
- customers(customer_id, first_name, last_name, email, signup_date)
- orders(order_id, customer_id, order_date, amount)
"""
)

# Initialize session state for the question
if "question" not in st.session_state:
    st.session_state["question"] = ""

col_prompt, col_voice = st.columns([3, 1])
with col_prompt:
    st.markdown("<div class='prompt-label'>User Query</div>", unsafe_allow_html=True)
    question = st.text_input("", value=st.session_state["question"], label_visibility="collapsed", key="question_input", placeholder="Ask in natural language...")
with col_voice:
    st.markdown("<div class='prompt-label'>Voice</div>", unsafe_allow_html=True)
    voice_text = components.html(
        """
        <div style="display:flex;align-items:center;gap:8px;">
          <button id="mic-btn" style="
            background:#86efac;
            color:white;
            border:none;
            padding:8px 12px;
            border-radius:8px;
            cursor:pointer;
            font-weight:600;
          ">🎤 Voice</button>
          <span id="mic-status" style="color:#0f172a;font-size:12px;"></span>
        </div>
        <script>
        const btn = document.getElementById('mic-btn');
        const status = document.getElementById('mic-status');
        const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
        if (!SpeechRecognition) {
            status.textContent = "Voice not supported in this browser.";
        }
        btn.onclick = () => {
            if (!SpeechRecognition) return;
            const rec = new SpeechRecognition();
            rec.continuous = false;
            rec.interimResults = false;
            rec.lang = 'en-US';
            status.textContent = "Listening...";
            rec.onresult = (ev) => {
                const text = ev.results[0][0].transcript;
                status.textContent = "Captured: " + text;
                const Streamlit = window.parent.Streamlit;
                if (Streamlit) { Streamlit.setComponentValue(text); }
            };
            rec.onerror = () => { status.textContent = "Voice error, try again."; };
            rec.onend = () => { if(status.textContent === "Listening..."){ status.textContent="No speech captured."; } };
            rec.start();
        };
        </script>
        """,
        height=70,
    )
    if voice_text and isinstance(voice_text, str):
        if voice_text.startswith("__") and voice_text.endswith("__"):
            pass
        else:
            st.session_state["question"] = voice_text
            st.session_state["question_input"] = voice_text
            question = voice_text

run = st.button("Generate & Run", type="primary")

sql_area = st.empty()
result_area = st.empty()

if run and question.strip():
    # Reseed on each run to keep deterministic outputs
    ensure_sample_db(DB_PATH)

    tables_used = []  # placeholder; generate_sql ignores it in this PoC
    sql_draft = generate_sql(question, tables_used)
    sql_area.code(sql_draft, language="sql")

    try:
        rows = execute_sql(sql_draft)
        if rows:
            # If it's a single scalar (e.g., COUNT), show just the number
            if len(rows) == 1 and len(rows[0]) == 1:
                val = list(rows[0].values())[0]
                # Render as a tiny table without index
                result_area.dataframe(
                    pd.DataFrame([{"customer_count": val}]),
                    use_container_width=True,
                    hide_index=True,
                )
            else:
                df = format_amount_df(pd.DataFrame(rows))
                result_area.dataframe(df, use_container_width=True, hide_index=True)
        else:
            result_area.info("No rows returned.")
    except Exception as exc:
        result_area.error(f"Execution error: {exc}")

with st.expander("Preview sample data"):
    try:
        customers_preview = execute_sql(
            "SELECT customer_id, first_name, last_name, email, signup_date "
            "FROM customers ORDER BY customer_id LIMIT 5;"
        )
        orders_preview = execute_sql(
            "SELECT order_id, customer_id, order_date, amount "
            "FROM orders ORDER BY order_id LIMIT 5;"
        )
        st.write("Customers (first 5)")
        st.dataframe(pd.DataFrame(customers_preview), use_container_width=True)
        st.write("Orders (first 5)")
        st.dataframe(format_amount_df(pd.DataFrame(orders_preview)), use_container_width=True)
    except Exception as exc:
        st.error(f"Preview error: {exc}")
