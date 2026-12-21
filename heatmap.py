import matplotlib.pyplot as plt
import numpy as np

filepath = (
    "runs/testq3c3/data/"
    "cnts_pow_sym_ref_init-un_q3_c3_dt0.0001_nr10000_rs0_bins100_cnts-step1000.txt"
)

with open(filepath) as f:
    lines = f.readlines()[:5000]

n_realizations = 10000
n_bins = 100
bin_width = 2.0 / n_bins
dt = 1e-4

# Parse rows, drop trailing blank/summary lines, and subsample every 3rd record
raw_rows = [np.fromstring(line, sep=" ") for line in lines][:-3]
sampled = raw_rows[2::3]

# Convert timestep index (row[0]) to seconds
timesteps = np.array([row[0] for row in sampled])
times_sec = timesteps * dt

# Shape: (n_bins, n_snapshots)
densities = np.array(
    [row[1:] / (n_realizations * bin_width) for row in sampled]
).T

# Spatial bin centers in [-1, 1]
x_coords = np.linspace(-1 + bin_width / 2, 1 - bin_width / 2, n_bins)

fig, ax = plt.subplots(figsize=(16, 7))
mesh = ax.pcolormesh(
    times_sec,
    x_coords,
    densities,
    shading="nearest",
    cmap="viridis",
)

cbar = fig.colorbar(mesh, ax=ax)
cbar.set_label("Density")

ax.set_xlabel("Time (s)")
ax.set_ylabel("Coordinate x")
ax.set_title("Density Evolution Over Time")
plt.tight_layout()
plt.show()
