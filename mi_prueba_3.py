import streamlit as st
import pandas as pd
import plotly.express as px
import re

# --- CONFIGURATION ---
st.set_page_config(page_title="PV String Analyzer", layout="wide")

# --- 1. METADATA LOADING (From Uploaded Files) ---
@st.cache_data
def parse_uploaded_files(uploaded_files):
    """
    Scans the list of uploaded file objects to build the navigation index.
    Arguments:
        uploaded_files: List of Streamlit UploadedFile objects
    """
    data = []
    
    # Regex Pattern
    pattern = re.compile(r"Report_(.+?)-INV-(.+?)_(\d{8})")

    # We iterate over the file objects directly
    for file_obj in uploaded_files:
        filename = file_obj.name # Get the filename property
        match = pattern.search(filename)
        
        if match:
            location = match.group(1)
            inverter = f"INV-{match.group(2)}"
            date_str = match.group(3)
            
            data.append({
                "Location": location,
                "Inverter": inverter,
                "Date": date_str,
                "File Name": filename,
            })
            
    if not data:
        return pd.DataFrame()
        
    return pd.DataFrame(data).sort_values(by=["Location", "Inverter"])

# --- 2. DATA LOADING (From Memory) ---
@st.cache_data
def load_data_from_memory(file_obj):
    """
    Reads a CSV from the file object in memory.
    """
    try:
        file_obj.seek(0)
        
        try:
            df = pd.read_csv(file_obj, encoding='utf-16', sep=',')
            if len(df.columns) < 2:
                 file_obj.seek(0)
                 df = pd.read_csv(file_obj, encoding='utf-16', sep='\t')
        except UnicodeError:
            file_obj.seek(0)
            df = pd.read_csv(file_obj, encoding='utf-8')

        df.columns = df.columns.str.strip()
        
        if "Generated On" in df.columns:
            df["Timestamp"] = pd.to_datetime(df["Generated On"])
            df = df.sort_values("Timestamp")
        
        pv_cols = [c for c in df.columns if "PV" in c and "Current" in c]
        
        return df, pv_cols

    except Exception as e:
        st.error(f"Error parsing {file_obj.name}: {e}")
        return None, []

# --- 3. ANOMALY LOGIC ---
def detect_dead_strings(df, pv_cols, threshold_amps=0.1):
    if df is None or df.empty: return {}
    
    df["Avg_Current"] = df[pv_cols].mean(axis=1)
    active_df = df[df["Avg_Current"] > 1.0].copy()
    issues = {}
    
    if active_df.empty:
        return "No active generation periods found."

    for col in pv_cols:
        dead_periods = active_df[active_df[col] < threshold_amps]
        if len(dead_periods) > 0:
            failure_rate = len(dead_periods) / len(active_df) * 100
            if failure_rate > 5: 
                issues[col] = f"{failure_rate:.1f}% downtime during daylight"
    return issues

# --- MAIN UI ---
st.title("☀️ PV String Analyzer (Reactive Mode)")

# --- SIDEBAR: FILE UPLOADER ---
st.sidebar.header("1. Upload Data")
uploaded_files = st.sidebar.file_uploader(
    "Drag & Drop SCADA CSVs here", 
    accept_multiple_files=True, 
    type=["csv"]
)

if not uploaded_files:
    st.info("👈 Please drag and drop your CSV report files into the sidebar to begin.")
    st.stop()

# Build Index
index_df = parse_uploaded_files(uploaded_files)

if index_df.empty:
    st.warning("Uploaded files do not match format.")
    st.stop()

st.sidebar.header("2. Select Equipment")

# --- A. LOCATION SELECTION ---
# We keep this as a dropdown because there might be many locations
selected_loc = st.sidebar.selectbox("Location", index_df["Location"].unique())

# Get valid inverters for this location
inverters_at_loc = index_df[index_df["Location"] == selected_loc]["Inverter"].unique()
inverters_at_loc = sorted(inverters_at_loc) # Sort for tidiness

# --- B. INVERTER SELECTION (BUTTON MATRIX) ---

# 1. Initialize State: specific to this location to avoid carry-over errors
if "selected_inverter" not in st.session_state:
    st.session_state.selected_inverter = inverters_at_loc[0]

# 2. Safety Check: If user changed Location, the old inverter might not exist here.
# If invalid, reset to the first one in the new list.
if st.session_state.selected_inverter not in inverters_at_loc:
    st.session_state.selected_inverter = inverters_at_loc[0]

st.sidebar.write("Select Inverter:")

# 3. Create the Grid (3 columns wide)
cols = st.sidebar.columns(3) 

for i, inv in enumerate(inverters_at_loc):
    # Determine Style: Is this the currently active inverter?
    is_active = (inv == st.session_state.selected_inverter)
    
    # 'primary' = red/colored (active), 'secondary' = gray/ghost (inactive)
    btn_type = "primary" if is_active else "secondary"
    
    # We use the modulo operator (%) to cycle through columns 0, 1, 2
    button_col = cols[i % 3]
    
    # Render the button
    if button_col.button(inv, key=f"btn_{inv}", type=btn_type, use_container_width=True):
        # ACTION: If clicked, update state and rerun immediately
        st.session_state.selected_inverter = inv
        st.rerun()

# 4. Hand off the selection to the main app logic
selected_inv = st.session_state.selected_inverter

# --- RETRIEVE SPECIFIC FILE OBJECT ---
selected_row = index_df[
    (index_df["Location"] == selected_loc) & 
    (index_df["Inverter"] == selected_inv)
].iloc[0]

target_filename = selected_row["File Name"]
target_file_obj = next((f for f in uploaded_files if f.name == target_filename), None)

# --- DASHBOARD LOGIC (AUTO-RUN) ---
# NOTE: The "Analyze" button is removed. The script naturally falls through to here.

if target_file_obj:
    with st.spinner(f"Processing {target_filename}..."):
        df, pv_cols = load_data_from_memory(target_file_obj)
    
    if df is not None:
        
        # --- TAB NAVIGATION PERSISTENCE ---
        # 1. Initialize the state if not present
        if 'active_tab' not in st.session_state:
            st.session_state['active_tab'] = '📈 Chart'

        # 2. Define the callback to update state when user clicks a new tab
        def update_tab_state():
            st.session_state['active_tab'] = st.session_state.tab_radio

        # 3. Create a radio button that looks like a tab bar (horizontal)
        # We use this instead of st.tabs because st.tabs cannot be easily set programmatically in some versions
        selected_tab = st.radio(
            "", 
            ["📈 Chart", "⚠️ Health Check", "📄 Raw Data"], 
            horizontal=True,
            key="tab_radio",
            index=["📈 Chart", "⚠️ Health Check", "📄 Raw Data"].index(st.session_state['active_tab']),
            on_change=update_tab_state
        )
        
        st.divider()

        # --- RENDER TABS BASED ON SELECTION ---
        
        if selected_tab == "📈 Chart":
            st.subheader(f"{selected_loc} - {selected_inv}")
            
            # Time Slicer
            min_date = df["Timestamp"].min().to_pydatetime()
            max_date = df["Timestamp"].max().to_pydatetime()
            
            time_range = st.slider(
                "Zoom Time Range",
                min_value=min_date,
                max_value=max_date,
                value=(min_date, max_date),
                format="MM-DD HH:mm"
            )
            
            mask = (df["Timestamp"] >= time_range[0]) & (df["Timestamp"] <= time_range[1])
            filtered_df = df.loc[mask]
            
            df_long = filtered_df.melt(id_vars=["Timestamp"], value_vars=pv_cols, 
                              var_name="String", value_name="Current (A)").dropna()
            
            fig = px.line(df_long, x="Timestamp", y="Current (A)", color="String",
                          template="plotly_dark")
            fig.update_xaxes(range=[time_range[0], time_range[1]])
            st.plotly_chart(fig, use_container_width=True)

        elif selected_tab == "⚠️ Health Check":
            st.subheader("String Health Analysis")
            
            # Re-calculate filtered_df for this scope if needed, or use full df
            # Usually better to use the full df for health checks, or re-implement the slider here if you want zoomed health checks
            # For simplicity, we use the full dataset for health checks here.
            issues = detect_dead_strings(df, pv_cols)
            
            if isinstance(issues, str):
                st.info(issues)
            elif issues:
                st.error(f"Issues detected in {len(issues)} strings")
                for s, m in issues.items():
                    st.warning(f"**{s}**: {m}")
            else:
                st.success("✅ No disconnected strings detected.")

        elif selected_tab == "📄 Raw Data":
            st.dataframe(df)