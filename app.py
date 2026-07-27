import os
import sys

import streamlit as st

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

pg = st.navigation([
    st.Page("pages/0_Budget.py", title="Budget", icon="💶", default=True),
    st.Page("pages/1_Net_Worth.py", title="Net Worth", icon="🏛️"),
    st.Page("pages/2_Portfolio.py", title="Portfolio", icon="📊"),
    st.Page("pages/3_Add_Investment.py", title="Add Investment", icon="➕", visibility="hidden"),
    st.Page("pages/4_Search_New_Investment.py", title="Search New Investment", icon="🔍", visibility="hidden"),
])
pg.run()
