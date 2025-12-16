import streamlit as st
import pandas as pd
import os
import glob
import plotly.express as px

st.set_page_config(page_title="PV Current Explorer", layout="wide")

st.title("🔋 PV Input Current Explorer")
st.markdown("Explore maximum currents per string for inverters at selected sites.")

@st.cache_data
def load_data():
    folder = "2025-10"
    files = glob.glob(os.path.join(folder, "Report_*.csv"))

    data = {}
    sites = set()

    for file in files:
        filename = os.path.basename(file)
        if "aggregated" in filename or "SUN2000" in filename:
            continue
        site_inverter = filename.replace("Report_", "").split("_")[0]
        site = site_inverter.split("-INV-")[0]
        sites.add(site)

        df = pd.read_csv(file, sep='\t', header=0, encoding='cp1252')
        df.columns = [col.strip('"') for col in df.columns]
        df[df.columns[0]] = pd.to_datetime(df[df.columns[0]].astype(str).str.strip('"'))
        for col in df.columns[1:]:
            df[col] = pd.to_numeric(df[col].astype(str).str.strip('"'), errors='coerce')
        data[site_inverter] = df

    return data, sites

# Load data
data, sites = load_data()

st.write(f"Sites available: {sorted(sites)}")
st.write(f"Total files loaded: {len(data)}")

# Select site
selected_site = st.selectbox("Select Site", sorted(sites))

# Filter data for selected site
filtered_keys = [k for k in data.keys() if k.startswith(selected_site)]
st.write(f"Filtered keys for {selected_site}: {filtered_keys}")

if not filtered_keys:
    st.error("No data for selected site.")
    st.stop()

# Compute max currents
max_df = pd.DataFrame()
for key in filtered_keys:
    df = data[key]
    max_row = df.iloc[:, 1:].max()
    max_row.name = key
    max_df = pd.concat([max_df, max_row.to_frame().T])

# Display heatmap
st.subheader(f"Maximum Current Heatmap for {selected_site}")
fig = px.imshow(max_df, aspect="auto", color_continuous_scale='RdYlGn_r',
                labels=dict(x="String", y="Inverter", color="Max Current (A)"))
st.plotly_chart(fig)

# Optional: show the dataframe
with st.expander("View Raw Max Data"):
    st.dataframe(max_df)

# 5. Botón de acción
if st.button('Actualizar Datos'):
    st.toast('¡Datos actualizados correctamente! 🍞')