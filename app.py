
import subprocess
import sys
import streamlit as st


st.set_page_config(
    page_title="Work and Income Knowledge Assistant",
    page_icon="🔎",
    layout="wide"
)

st.title("Work and Income Knowledge Assistant")

st.write(
    "Ask questions about New Zealand Work and Income "
    "benefits, eligibility, payments and policy."
)

st.caption(
    "AI-generated answers based on the Work and Income "
    "Manuals and Procedures (MAP). "
    "For demonstration purposes only."
)

question = st.text_area(
    "Question",
    placeholder=(
        "e.g. Can someone receiving Jobseeker Support "
        "also qualify for Accommodation Supplement?"
    ),
    height=100
)

if st.button("Ask", type="primary"):

    if not question.strip():
        st.warning("Please enter a question.")
        st.stop()

    with st.spinner("Searching the knowledge base..."):

        try:
            result = subprocess.run(
                [sys.executable, "ask_jssh_v2.py"],
                input=question + "\n",
                text=True,
                capture_output=True,
                check=True
            )

            output = result.stdout

        except subprocess.CalledProcessError as e:

            st.error("The RAG system returned an error.")

            if e.stderr:
                st.code(e.stderr)

            st.stop()

    # Extract answer and sources
    if "ANSWER" in output:

        answer_start = output.find("ANSWER")
        sources_start = output.find("SOURCES")

        if sources_start != -1:
            answer = output[
                answer_start + len("ANSWER"):sources_start
            ].strip()

            sources = output[
                sources_start + len("SOURCES"):
            ].strip()
        else:
            answer = output[
                answer_start + len("ANSWER"):
            ].strip()

            sources = ""
    else:
        answer = output
        sources = ""

    st.subheader("Answer")
    st.markdown(answer)

    if sources:
        with st.expander("Sources", expanded=True):
            st.text(sources)
