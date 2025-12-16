import streamlit as st
import pandas as pd
import plotly.express as px
import glob
import os
import re

st.set_page_config(page_title="PV String Analyzer", layout="wide")
DATA_FOLDER = "2025-10"

# --- 1. METADATA LOADING (Fixed Regex) ---
@st.cache_data
def get_file_index(folder_path):
    files = glob.glob(os.path.join(folder_path, "*.csv"))
    data = []
    
    # NEW PATTERN: 
    # 1. "Report_" (Start)
    # 2. (.+?) capture everything lazily...
    # 3. ...until we hit "-INV-" (The separator)
    # 4. Capture the Inverter ID and Date
    pattern = re.compile(r"Report_(.+?)-INV-(.+?)_(\d{8})")

    for file_path in files:
        filename = os.path.basename(file_path)
        match = pattern.search(filename)
        if match:
            # Group 1 is now "Braniewo_II" or "Braniewo_I"
            location = match.group(1)
            # Group 2 is "5", "1", etc.
            inverter = f"INV-{match.group(2)}"
            date_str = match.group(3)
            
            data.append({
                "Location": location,
                "Inverter": inverter,
                "Date": date_str,
                "File Path": file_path
            })
            
    if not data:
        return pd.DataFrame()
        
    # Sort for cleaner dropdowns
    return pd.DataFrame(data).sort_values(by=["Location", "Inverter"])

# --- 2. DATA LOADING (Fixed Encoding) ---
@st.cache_data
def load_inverter_data(file_path):
    try:
        # FIX 1: Huawei NetEco usually uses UTF-16 with Tab or Comma delimiters.
        # 'utf-16' tells Python to look for the BOM (0xff 0xfe) and handle it automatically.
        # We also attempt to handle potential tab delimiters if commas aren't used.
        try:
            df = pd.read_csv(file_path, encoding='utf-16', sep=',')
            # Quick check: if we only have 1 column, it might be tab-separated
            if len(df.columns) < 2:
                df = pd.read_csv(file_path, encoding='utf-16', sep='\t')
        except UnicodeError:
            # Fallback: sometimes files are just messed up; try default
            df = pd.read_csv(file_path, encoding='utf-8')

        # FIX 2: Strip whitespace from column names to handle " Generated On"
        df.columns = df.columns.str.strip()
        
        # Standardize Timestamp
        # Huawei sometimes exports dates as "21/10/2025 16:32" or "2025-10-21..."
        # letting pandas infer the format is usually safest here
        if "Generated On" in df.columns:
            df["Timestamp"] = pd.to_datetime(df["Generated On"])
            df = df.sort_values("Timestamp")
        
        pv_cols = [c for c in df.columns if "PV" in c and "Current" in c]
        
        return df, pv_cols

    except Exception as e:
        st.error(f"Failed to process file: {e}")
        return None, []

# --- 3. ANOMALY LOGIC (Same as before) ---
def detect_dead_strings(df, pv_cols, threshold_amps=0.1):
    df["Avg_Current"] = df[pv_cols].mean(axis=1)
    active_df = df[df["Avg_Current"] > 1.0].copy()
    issues = {}
    
    if active_df.empty:
        return "No active generation periods found (Night time only?)."

    for col in pv_cols:
        dead_periods = active_df[active_df[col] < threshold_amps]
        if len(dead_periods) > 0:
            failure_rate = len(dead_periods) / len(active_df) * 100
            if failure_rate > 5: 
                issues[col] = f"{failure_rate:.1f}% downtime during daylight"
    return issues

# --- MAIN UI ---
st.title("☀️ Solar PV String Explorer")

if not os.path.exists(DATA_FOLDER):
    st.error(f"Folder '{DATA_FOLDER}' not found.")
    st.stop()

index_df = get_file_index(DATA_FOLDER)

if index_df.empty:
    st.warning("No files found. Check your folder path and filenames.")
    st.stop()

# Sidebar
st.sidebar.header("Select Equipment")
selected_loc = st.sidebar.selectbox("Location (Plant)", index_df["Location"].unique())
inverters_at_loc = index_df[index_df["Location"] == selected_loc]["Inverter"].unique()
selected_inv = st.sidebar.selectbox("Inverter ID", inverters_at_loc)

# Get File
file_info = index_df[(index_df["Location"] == selected_loc) & 
                    (index_df["Inverter"] == selected_inv)].iloc[0]

# --- DASHBOARD ---

# 1. Check if we need to reset (if user changed selection)
# Create a unique ID for the current selection
current_selection_id = f"{selected_loc}_{selected_inv}"

# If the user changed the dropdowns, reset the loaded state
if "last_selection" not in st.session_state or st.session_state["last_selection"] != current_selection_id:
    st.session_state["data_loaded"] = False
    st.session_state["last_selection"] = current_selection_id

# 2. The Load Button
if st.button("Load Data for Selection", type="primary"):
    st.session_state["data_loaded"] = True

# 3. Display Logic (Dependent on Session State, not just the button)
if st.session_state.get("data_loaded", False):
    
    # Load data only if it's not already in memory (optimization)
    # Note: Since we use @st.cache_data on the function, calling this repeatedly is fast
    with st.spinner(f"Loading {file_info['File Path']}..."):
        df, pv_cols = load_inverter_data(file_info["File Path"])
    
    if df is not None:
        tab1, tab2, tab3 = st.tabs(["📈 Chart", "⚠️ Health Check", "📄 Data"])
        
        with tab1:
            st.subheader(f"{selected_loc} - {selected_inv}")
            
            # --- TIME SLICER ---
            min_date = df["Timestamp"].min().to_pydatetime()
            max_date = df["Timestamp"].max().to_pydatetime()
            
            time_range = st.slider(
                "Select Time Range",
                min_value=min_date,
                max_value=max_date,
                value=(min_date, max_date),
                format="MM-DD HH:mm"
            )
            
            # Filter
            mask = (df["Timestamp"] >= time_range[0]) & (df["Timestamp"] <= time_range[1])
            filtered_df = df.loc[mask]
            
            # Plot
            df_long = filtered_df.melt(id_vars=["Timestamp"], value_vars=pv_cols, 
                                var_name="String", value_name="Current (A)").dropna()
            
            fig = px.line(df_long, x="Timestamp", y="Current (A)", color="String",
                            template="plotly_dark")
            fig.update_xaxes(range=[time_range[0], time_range[1]])
            st.plotly_chart(fig, use_container_width=True)

        with tab2:
            st.subheader("String Health Analysis")
            # Pass the FILTERED dataframe so the health check respects the time slider!
            # Or pass 'df' if you always want to check the full month.
            # Let's use the full month (df) generally, but you can swap to filtered_df.
            issues = detect_dead_strings(df, pv_cols)
            
            if isinstance(issues, str):
                st.info(issues)
            elif issues:
                st.error(f"Issues detected in {len(issues)} strings")
                for s, m in issues.items():
                    st.warning(f"**{s}**: {m}")
            else:
                st.success("All strings tracking normally.")

        with tab3:
            st.dataframe(df)

else:
    st.info("Select a Location and Inverter from the sidebar and click 'Load Data'.")