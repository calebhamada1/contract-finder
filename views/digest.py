"""Email Digest: preview the daily or weekly email, choose how often, and see saved copies."""

import base64

import streamlit as st

import digest
import state
from ui import empty_state, page_header

page_header("Email Digest", "Your best new matches and what's closing this week, in one email.",
            eyebrow="Business development")

if st.query_params.get("unsubscribe"):
    state.put("digest_enabled", "0")
    st.success("You're unsubscribed. The digest won't be built or sent until you turn it back on below.")
    del st.query_params["unsubscribe"]

d = digest.build()
if d is None:
    empty_state("Set up your company profile first; the digest is built from your matches.",
                "views/profile.py", "Set up your company profile", ":material/apartment:")
    st.stop()

with st.container(border=True):
    c1, c2 = st.columns(2)
    on = c1.toggle("Build the digest", value=digest.enabled(),
                   help="When on, the daily job builds the digest and sends it if email is set up.")
    if on != digest.enabled():
        state.put("digest_enabled", "1" if on else "0")
        st.toast("Digest turned " + ("on" if on else "off"))
    freq = c2.segmented_control("How often", ["daily", "weekly"], default=digest.frequency(),
                                format_func=str.capitalize, key="digest_freq")
    if freq and freq != digest.frequency():
        state.put("digest_frequency", freq)
        st.toast(f"Digest will come {freq}.")
        st.rerun()

    service = digest.sender()
    if service:
        st.markdown(f":green[:material/mark_email_read:] Email is set up with **{service}**. "
                    "The daily job sends the digest.")
    else:
        st.markdown(":gray[:material/mail_lock:] **Email sending is off.** The digest is saved to the `outbox/` "
                    "folder instead. To send it, add `RESEND_API_KEY` (or `SENDGRID_API_KEY`), `DIGEST_TO` and "
                    "`DIGEST_FROM` to your `.env` file.")

st.markdown(f"##### Preview · {d.subject()}")
st.caption("This is what the next digest would look like right now. New = first seen since the last digest "
           f"(at most {digest.FREQUENCIES[d.frequency]} day{'s' if d.frequency == 'weekly' else ''} back).")
# Shown from a data: URL so the preview runs in its own sealed-off page: even though every title and AI note
# is escaped, outside text never shares the app's origin. (st.iframe replaces the retired components.html.)
preview = base64.b64encode(digest.render_html(d).encode("utf-8")).decode("ascii")
st.iframe(f"data:text/html;charset=utf-8;base64,{preview}", height=720)

if st.button("Save this digest to the outbox", icon=":material/outbox:"):
    path = digest.write_outbox(d, digest.render_html(d))
    st.toast(f"Saved {path.name}")

files = digest.outbox_files()
if files:
    with st.expander(f"Saved digests ({len(files)})"):
        for f in files[:14]:
            st.download_button(f.name, f.read_bytes(), file_name=f.name, mime="text/html",
                               icon=":material/download:", key=f"dl_{f.name}")
