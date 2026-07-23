import os
import sys

import streamlit as st

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

pg = st.navigation([
    st.Page("pages/0_Portfolio.py", title="Portfolio", icon="📊", default=True),
    st.Page("pages/1_Add_Investment.py", title="Add Investment", icon="➕"),
    st.Page("pages/2_Search_New_Investment.py", title="Search New Investment", icon="🔍"),
])
pg.run()
