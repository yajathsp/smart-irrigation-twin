import numpy as np
import plotly.graph_objects as go


def _field(X, Y, Z, base_moisture, irrigation_effect):
    """Conceptual moisture field: gently wetter with depth, drier away from the plant,
    plus a wet band where recent irrigation has soaked in."""
    depth = -Z
    lateral_distance = np.sqrt((X - 0.5) ** 2 + (Y - 0.5) ** 2)
    return (
        base_moisture
        + 4.0 * depth
        - 5.0 * lateral_distance
        + irrigation_effect * np.exp(-((depth - 0.35) ** 2) / 0.12)
    )


def make_soil_figure(average_moisture, initial_moisture, irrigation_events, duration_hours,
                     pump_active=False, sensor_pos=None):
    """Build the 3D soil volume.

    pump_active : draw water drops above the soil (used for logged rig data).
    sensor_pos  : (x, y, z) of the real moisture sensor, with z between -1 and 0.
                  When given, the field is shifted so that it equals the measured
                  value at that point and the sensor is drawn as a marker.

    The field is a conceptual spatial estimate, not a measured 3D soil profile.
    """
    x = np.linspace(0, 1, 16)
    y = np.linspace(0, 1, 16)
    z = np.linspace(-1.0, 0.0, 10)
    X, Y, Z = np.meshgrid(x, y, z, indexing="ij")

    irrigation_effect = min(12.0, len(irrigation_events) * 4.0)
    field = _field(X, Y, Z, average_moisture, irrigation_effect)
    if sensor_pos is not None:
        sx, sy, sz = sensor_pos
        at_sensor = float(_field(np.array(sx), np.array(sy), np.array(sz),
                                 average_moisture, irrigation_effect))
        field = field + (average_moisture - at_sensor)
    field = np.clip(field, 0, 100)

    fig = go.Figure()
    fig.add_trace(go.Volume(
        x=X.flatten(),
        y=Y.flatten(),
        z=Z.flatten(),
        value=field.flatten(),
        isomin=0,
        isomax=100,
        opacity=0.12,
        surface_count=18,
        colorscale="RdYlBu",
        reversescale=True,
        colorbar=dict(title="Moisture<br>(index)")
    ))

    # Ground surface outline
    fig.add_trace(go.Mesh3d(
        x=[0, 1, 1, 0],
        y=[0, 0, 1, 1],
        z=[0, 0, 0, 0],
        i=[0, 0], j=[1, 2], k=[2, 3],
        color="saddlebrown",
        opacity=0.12,
        name="Soil surface",
        showscale=False
    ))

    # Simple stylized stem and leaves above ground
    fig.add_trace(go.Scatter3d(
        x=[0.5, 0.5], y=[0.5, 0.5], z=[0, 0.65],
        mode="lines", line=dict(color="green", width=9), name="Plant stem"
    ))
    fig.add_trace(go.Scatter3d(
        x=[0.5, 0.28, 0.5, 0.72],
        y=[0.5, 0.5, 0.5, 0.5],
        z=[0.45, 0.58, 0.65, 0.58],
        mode="lines",
        line=dict(color="forestgreen", width=8),
        name="Leaves"
    ))

    # Illustrative root branches
    root_paths = [
        ([0.5, 0.5, 0.42, 0.35], [0.5, 0.5, 0.5, 0.48], [0, -0.35, -0.7, -0.95]),
        ([0.5, 0.62, 0.72], [0.5, 0.55, 0.62], [0, -0.4, -0.78]),
        ([0.5, 0.38, 0.28], [0.5, 0.42, 0.32], [0, -0.45, -0.75]),
    ]
    for rx, ry, rz in root_paths:
        fig.add_trace(go.Scatter3d(
            x=rx, y=ry, z=rz, mode="lines",
            line=dict(color="peru", width=5),
            showlegend=False
        ))

    # Water drops while the pump is running (logged rig data only)
    if pump_active:
        fig.add_trace(go.Scatter3d(
            x=[0.62, 0.64, 0.60, 0.63], y=[0.5, 0.52, 0.48, 0.5],
            z=[0.40, 0.28, 0.17, 0.06],
            mode="markers",
            marker=dict(size=6, color="deepskyblue", symbol="circle"),
            name="Pump running"
        ))

    # Where the real sensor sits (logged rig data only)
    if sensor_pos is not None:
        fig.add_trace(go.Scatter3d(
            x=[sensor_pos[0]], y=[sensor_pos[1]], z=[sensor_pos[2]],
            mode="markers",
            marker=dict(size=7, color="#e040fb", line=dict(color="white", width=2)),
            name="Soil sensor (measured here)",
            hovertext=[f"Measured: {average_moisture:.1f}%"], hoverinfo="text"
        ))

    fig.update_layout(
        height=650,
        margin=dict(l=0, r=0, t=20, b=0),
        scene=dict(
            xaxis_title="Width",
            yaxis_title="Length",
            zaxis_title="Depth",
            zaxis=dict(range=[-1.0, 0.8]),
            aspectmode="manual",
            aspectratio=dict(x=1, y=1, z=1.35),
        ),
        legend=dict(orientation="h")
    )
    return fig
