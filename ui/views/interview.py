"""Display one active interview question and editable answer history."""

import streamlit as st

from ui.api_client import ApiError, api, current_company, request

st.title("AI Interview")
company = current_company()
st.text(company["name"])
path = f"/companies/{company['id']}/interview"
state = api("GET", path)
turns = state["turns"]
completed = state["answered_or_skipped"]
st.progress(completed / state["total"], text=f"{completed} of {state['total']} questions answered or skipped")
st.caption("Questions use your profile and earlier answers. With Groq or Gemini, that context goes to the configured provider.")
notice_key = f"interview_notice_{company['id']}"
if notice := st.session_state.pop(notice_key, None):
    st.warning(notice)

if state["complete"]:
    st.success("Interview complete. You can review and edit your answers below.")
    st.page_link("views/signal_stack.py", label="Find sources", icon=":material/arrow_forward:")
elif len(turns) == completed:
    label = "Start interview" if not turns else "Continue interview"
    if st.button(label, type="primary"):
        with st.spinner("Generating a question…"):
            api("POST", f"{path}/next")
        st.rerun()
else:
    turn = turns[-1]
    st.subheader(f"Question {turn['order']} of {state['total']} · {turn['area'].title()}")
    if turn["follow_up_to"] is not None:
        st.caption(f"Follow-up to question {turn['follow_up_to']}")
    st.write(turn["question"])
    with st.form(f"answer_{company['id']}_{turn['order']}"):
        answer = st.text_area("Your answer", max_chars=1200)
        share = st.checkbox("Use this answer for public discovery")
        save = st.form_submit_button("Save and continue", type="primary")
        skip = st.form_submit_button("Skip question")
        if save and not answer.strip():
            st.warning("Enter an answer or choose Skip question.")
        elif save or skip:
            updated = api("PUT", f"{path}/{turn['order']}/answer", {"answer": None if skip else answer,
                          "skipped": skip, "use_for_discovery": share and not skip})
            if not updated["complete"]:
                with st.spinner("Preparing the next question…"):
                    try:
                        request("POST", f"{path}/next")
                    except ApiError as error:
                        st.session_state[notice_key] = f"Progress saved. Use Continue interview to try again. {error}"
            st.rerun()

history = {turn["order"]: turn for turn in turns if turn["answer"] is not None or turn["skipped"]}
if history:
    with st.expander("Review or edit previous answers"):
        order = st.selectbox("Question", list(history), format_func=lambda number: f"{number}. {history[number]['area'].title()}")
        turn = history[order]
        if turn["follow_up_to"] is not None:
            st.caption(f"Follow-up to question {turn['follow_up_to']}")
        st.write(turn["question"])
        with st.form(f"edit_{company['id']}_{order}"):
            answer = st.text_area("Answer", value=turn["answer"] or "", max_chars=1200)
            skip = st.checkbox("Mark as skipped", value=turn["skipped"])
            share = st.checkbox("Use this answer for public discovery", value=turn["use_for_discovery"])
            if st.form_submit_button("Update answer"):
                api("PUT", f"{path}/{order}/answer", {"answer": None if skip else answer, "skipped": skip,
                                                       "use_for_discovery": share and not skip})
                st.rerun()
    with st.expander("Interview timeline"):
        st.dataframe([{"Turn": turn["order"], "Area": turn["area"], "Question": turn["question"],
                       "Follow-up to": turn["follow_up_to"], "Status": "Skipped" if turn["skipped"] else "Answered"}
                      for turn in history.values()], hide_index=True)
