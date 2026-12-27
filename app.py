"""Only for servers still set up for the first (Streamlit) version of this program.

The program itself is server.py. An old server starts this file until deploy/update.sh has run once more
and replaced the service.
"""
import streamlit as st

st.title("One more step")
st.write("The new version is installed. Run the same update command once more to switch to it. "
         "Your documents and settings are safe.")
