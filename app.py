"""Daily Steps Leaderboard - Streamlit app."""

import os
from datetime import date, timedelta

import streamlit as st
from PIL import Image, UnidentifiedImageError

import leaderboard_store as store
from vision_extractor import extract_steps

TEAM = ["olly", "arnav", "deepanshu", "anjum", "scott", "adam", "dave", "apeksha"]
MEDALS = {1: "🥇", 2: "🥈", 3: "🥉"}

st.set_page_config(page_title="Daily Steps Leaderboard", page_icon="👟", layout="centered")
st.title("👟 Daily Steps Leaderboard")


def get_secrets():
    """st.secrets raises if no secrets file exists locally - treat that as empty."""
    try:
        _ = "OPENAI_API_KEY" in st.secrets
        return st.secrets
    except FileNotFoundError:
        return {}


SECRETS = get_secrets()


def get_api_key():
    return SECRETS.get("OPENAI_API_KEY") or os.environ.get("OPENAI_API_KEY")


st.subheader("Submit your steps")

col1, col2 = st.columns(2)
with col1:
    name = st.selectbox("Who are you?", TEAM, index=None, placeholder="Pick your name", format_func=str.upper)
with col2:
    chosen_date = st.date_input("Date", value=date.today(), max_value=date.today())

uploaded = st.file_uploader(
    "Screenshot of your step counter (Apple Health, Google Fit, Samsung Health...)",
    type=["jpg", "jpeg", "png"],
)

if uploaded is not None:
    st.image(uploaded, caption="Your screenshot", width=280)

if st.button("Submit", type="primary", use_container_width=True):
    api_key = get_api_key()
    if not name:
        st.error("Please pick your name first.")
    elif uploaded is None:
        st.error("Please upload a screenshot of your step counter.")
    elif not api_key:
        st.error("OPENAI_API_KEY is not configured. Add it in Streamlit secrets.")
    else:
        image_bytes = uploaded.getvalue()
        try:
            Image.open(uploaded).verify()  # reject files that aren't real images
        except (UnidentifiedImageError, OSError):
            st.error("That file doesn't look like a valid image. Please upload a jpg or png.")
            st.stop()

        mime = "image/png" if uploaded.name.lower().endswith(".png") else "image/jpeg"
        with st.spinner("Reading your step count..."):
            result = extract_steps(image_bytes, mime, api_key)

        if result.error:
            st.error(f"😕 {result.error}")
        elif not result.ok:
            reason = result.notes or "couldn't find a clearly-labeled step count"
            st.error(
                f"❌ Couldn't confidently read your steps ({reason}). "
                "Please upload a clearer screenshot where the step count is visible."
            )
        else:
            try:
                store.save_score(chosen_date, name, result.steps, SECRETS)
            except Exception as e:
                st.error(f"Read {result.steps:,} steps but failed to save: {e}")
            else:
                st.success(f"✅ Saved {result.steps:,} steps for **{name.upper()}** on {chosen_date}!")
                if result.confidence == "medium":
                    st.info(f"Note: the image was a bit hard to read ({result.notes or 'medium confidence'}). "
                            "Resubmit a clearer screenshot if the number looks wrong.")
                st.balloons()

st.divider()
st.subheader("🏆 Leaderboards")

if st.button("🔄 Refresh"):
    st.rerun()

try:
    all_scores = store.load_all_scores(SECRETS)  # {date: {name: steps}}
except Exception as e:
    all_scores = {}
    st.warning(f"Couldn't load leaderboard data: {e}")


def show_daily(scores):
    if not scores:
        st.info("No submissions yet for this date. Be the first! 🚀")
        return
    rows = [
        {"Rank": f"{MEDALS.get(rank, '')} #{rank}".strip(), "Name": n.upper(), "Steps": f"{s:,}"}
        for rank, n, s in store.ranked(scores)
    ]
    st.table(rows)
    st.caption(f"{len(scores)}/{len(TEAM)} teammates submitted")


def show_aggregate(totals):
    if not totals:
        st.info("No submissions in this period yet. 🚀")
        return
    step_totals = {name: v["steps"] for name, v in totals.items()}
    rows = [
        {
            "Rank": f"{MEDALS.get(rank, '')} #{rank}".strip(),
            "Name": n.upper(),
            "Total steps": f"{s:,}",
            "Days logged": totals[n]["days"],
        }
        for rank, n, s in store.ranked(step_totals)
    ]
    st.table(rows)


tab_today, tab_week, tab_overall = st.tabs(["📅 Today", "🗓️ This Week", "🌍 Overall"])

# Leaderboards are always anchored to the CURRENT date, regardless of which
# date was picked above for submitting (the picker is only for backfilling).
today = date.today()
today_str = today.strftime("%Y-%m-%d")

with tab_today:
    st.markdown(f"**{today.strftime('%A, %B %d, %Y')}**")
    show_daily(all_scores.get(today_str, {}))

with tab_week:
    # Current week = Monday..Sunday containing today.
    monday = today - timedelta(days=today.weekday())
    week_days = {(monday + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(7)}
    st.markdown(f"**Week of {monday.strftime('%b %d')} – {(monday + timedelta(days=6)).strftime('%b %d, %Y')}**")
    show_aggregate(store.aggregate(all_scores, week_days))

with tab_overall:
    st.markdown(f"**All time** · {len(all_scores)} day(s) of data")
    show_aggregate(store.aggregate(all_scores))

st.divider()
with st.expander("🗑️ Reset options (careful — cannot be undone)"):
    confirm = st.checkbox("I'm sure I want to delete data")
    rc1, rc2 = st.columns(2)
    with rc1:
        if st.button("Reset TODAY's board", use_container_width=True):
            if confirm:
                store.delete_day(today, SECRETS)
                st.rerun()
            else:
                st.warning("Tick the confirmation box first.")
    with rc2:
        if st.button("Reset EVERYTHING", use_container_width=True):
            if confirm:
                store.delete_all(SECRETS)
                st.rerun()
            else:
                st.warning("Tick the confirmation box first.")

if not store.using_google_sheets(SECRETS):
    st.caption("⚠️ Using local storage — fine on your laptop, but on Streamlit Cloud "
               "history resets on redeploy. Configure Google Sheets before deploying.")
