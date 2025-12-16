import streamlit as st
import pandas as pd
import plotly.express as px
import re

# --- CONFIGURATION ---
st.set_page_config(page_title="PV String Analyzer", layout="wide")

# Increase the upload limit to allow larger batches (e.g., 200MB is default)
# This is usually configured in .streamlit/config.toml, but valid for small batches here.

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
                # We store the file object's ID to retrieve it later, 
                # or we can rely on finding it in the original list by name.
                # Storing the name is safer for caching.
            })
            
    if not data:
        return pd.DataFrame()
        
    return pd.DataFrame(data).sort_values(by=["Location", "Inverter"])

# --- 2. DATA LOADING (From Memory) ---
@st.cache_data
def load_data_from_memory(file_obj):
    """
    Reads a CSV from the file object in memory.
    Streamlit will hash the file content to handle caching.
    """
    try:
        # Reset pointer to start of file (just in case)
        file_obj.seek(0)
        
        # FIX 1: Encoding handling
        try:
            df = pd.read_csv(file_obj, encoding='utf-16', sep=',')
            if len(df.columns) < 2:
                 file_obj.seek(0)
                 df = pd.read_csv(file_obj, encoding='utf-16', sep='\t')
        except UnicodeError:
            file_obj.seek(0)
            df = pd.read_csv(file_obj, encoding='utf-8')

        # FIX 2: Cleanup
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
    # (Same logic as before, just ensuring we handle empty frames gracefully)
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
st.title("☀️ PV String Analyzer (Bring Your Own Data)")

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
    st.warning("Uploaded files do not match the expected naming format (Report_Plant-INV-ID_Date).")
    st.stop()

st.sidebar.header("2. Select Equipment")
selected_loc = st.sidebar.selectbox("Location", index_df["Location"].unique())
inverters_at_loc = index_df[index_df["Location"] == selected_loc]["Inverter"].unique()
selected_inv = st.sidebar.selectbox("Inverter", inverters_at_loc)

# --- RETRIEVE SPECIFIC FILE OBJECT ---
# We have the user selection, now we need to find the specific file object 
# from the 'uploaded_files' list that matches this selection.
selected_row = index_df[
    (index_df["Location"] == selected_loc) & 
    (index_df["Inverter"] == selected_inv)
].iloc[0]

target_filename = selected_row["File Name"]

# Find the actual file object in the uploaded list
# (We loop to find the match because we can't store objects easily in a dataframe for display)
target_file_obj = next((f for f in uploaded_files if f.name == target_filename), None)

# --- DASHBOARD LOGIC ---
# Session state logic to keep data persistent during interactions
current_selection_id = f"{selected_loc}_{selected_inv}"

if "last_selection" not in st.session_state or st.session_state["last_selection"] != current_selection_id:
    st.session_state["data_loaded"] = False
    st.session_state["last_selection"] = current_selection_id

if st.button("Analyze Selection", type="primary"):
    st.session_state["data_loaded"] = True

if st.session_state.get("data_loaded", False) and target_file_obj:
    
    with st.spinner(f"Processing {target_filename}..."):
        df, pv_cols = load_data_from_memory(target_file_obj)
    
    if df is not None:
        tab1, tab2, tab3 = st.tabs(["📈 Chart", "⚠️ Health Check", "📄 Raw Data"])
        
        with tab1:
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

        with tab2:
            st.subheader("String Health Analysis")
            # Passing filtered_df means the check runs only on the ZOOMED area.
            # Change to 'df' if you want to always check the full file.
            issues = detect_dead_strings(filtered_df, pv_cols)
            
            if isinstance(issues, str):
                st.info(issues)
            elif issues:
                st.error(f"Issues detected in {len(issues)} strings")
                for s, m in issues.items():
                    st.warning(f"**{s}**: {m}")
            else:
                st.success("✅ No disconnected strings detected in this time range.")

        with tab3:
            st.dataframe(df)