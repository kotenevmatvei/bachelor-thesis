import argparse
import concurrent.futures
import functools
import os
import re
import shutil
import subprocess
import time

from matplotlib import pyplot as plt
import numpy as np
from tqdm import tqdm

plt.rcParams.update({
    "font.size": 12,
    "axes.labelsize": 12,
    "axes.titlesize": 12,
    "xtick.labelsize": 10,
    "ytick.labelsize": 10,
    "legend.fontsize": 12,
    "axes.linewidth": 0.9,
    "xtick.direction": "in",
    "ytick.direction": "in",
    "xtick.top": True,
    "ytick.right": True,
})

COLORS = ["#0072B2", "#E69F00", "#009E73"]  # Okabe-Ito colorblind-safe palette


def parse_data_filepath(filepath: str) -> dict:
  """Extract run, config_name, and simulation parameters from a data filepath."""
  abs_path = os.path.abspath(filepath)
  filename = os.path.basename(abs_path)
  stem = os.path.splitext(filename)[0]
  config_name = stem[5:] if stem.startswith("cnts_") else stem

  parts = abs_path.split(os.sep)
  run = "default_run"
  runs_folder = os.path.dirname(os.path.dirname(abs_path))
  if len(parts) >= 4 and parts[-2] == "data":
    run = parts[-3]
    runs_folder = os.sep.join(parts[:-3])

  pattern = re.compile(
      r"^(?P<type>[^_]+)_"
      r"(?P<dependency>[^_]+)_"
      r"(?P<boundary>[^_]+)_"
      r"init-(?P<init_density>[^_]+)_"
      r"(?:q(?P<q>[^_]+)_c(?P<c>[^_]+)_|p0(?P<p_0>[^_]+)_alpha(?P<alpha>[^_]+)_)"
      r"dt(?P<delta_t>[^_]+)_"
      r"nr(?P<n_realizations>[^_]+)_"
      r"rs(?P<rs>[^_]+)_"
      r"bins(?P<n_bins>[^_]+)_"
      r"cnts-step(?P<cnts_timestep>.+)$"
  )
  match = pattern.match(config_name)
  if not match:
    raise ValueError(f"Could not parse parameters from filename '{filename}'.")

  g = match.groupdict()

  def _num(val, cast=float):
    if val is None:
      return None
    try:
      return cast(val)
    except ValueError:
      return float(val)

  return {
      "filepath": abs_path,
      "config_name": config_name,
      "runs_folder": runs_folder,
      "run": run,
      "type": g["type"],
      "dependency": g["dependency"],
      "boundary": g["boundary"],
      "init_density": g["init_density"],
      "q": _num(g["q"], int),
      "c": _num(g["c"], float),
      "p_0": _num(g["p_0"], float),
      "alpha": _num(g["alpha"], float),
      "delta_t": _num(g["delta_t"], float),
      "n_realizations": _num(g["n_realizations"], int),
      "rs": _num(g["rs"], float),
      "n_bins": _num(g["n_bins"], int),
      "cnts_timestep": _num(g["cnts_timestep"], int),
      "start": 0,
      "upper_bound": 1.0,
      "lower_bound": -1.0,
      "d": 1,
      "n_t": None,
  }


def compute_default_theory_predictions(c):
  """Return (low, medium, high) for symmetric c > 4 if applicable, else (None, None, None)."""
  if c is not None and c > 4:
    delta = np.sqrt(0.25 - 1.0 / c)
    return (0.5 - delta, 0.5, 0.5 + delta)
  return (None, None, None)


def _make_step_curve(x_centers, split_1, split_2, region_idx, peak_val):
  """Return (x_step, y_step) with exact vertical jumps and zero slope."""
  # Base profile on x_centers
  if region_idx == 0:  # left: (-inf, split_1)
    y = np.where(x_centers < split_1, peak_val, 0.0)
    jumps = [(split_1, peak_val, 0.0)]
  elif region_idx == 1:  # middle: [split_1, split_2]
    y = np.where((x_centers >= split_1) & (x_centers <= split_2), peak_val, 0.0)
    jumps = [(split_1, 0.0, peak_val), (split_2, peak_val, 0.0)]
  else:  # right: (split_2, +inf)
    y = np.where(x_centers > split_2, peak_val, 0.0)
    jumps = [(split_2, 0.0, peak_val)]

  xs = list(x_centers)
  ys = list(y)
  for x_jump, y_before, y_after in jumps:
    xs.extend([x_jump, x_jump])
    ys.extend([y_before, y_after])

  # Sort by x so line segments trace cleanly from left to right
  order = np.argsort(xs, kind="mergesort")
  return np.asarray(xs)[order], np.asarray(ys)[order]


def render_frame(
    i,
    A_cnts_list,
    B_cnts_list,
    C_cnts_list,
    boundary,
    run,
    bin_width,
    n_realizations,
    theory_prediction_high,
    theory_prediction_medium,
    theory_prediction_low,
    runs_folder,
    x_centers,
    delta_t=1e-4,
    y_max=1.8,
    init_peak_density=1.5,
):
  fig, ax = plt.subplots(figsize=(6.4, 4.4), dpi=300)

  timestep = int(A_cnts_list[i][0])
  t_sec = timestep * delta_t

  A_dens = np.asarray(A_cnts_list[i][1:], dtype=float) / (
      n_realizations * bin_width
  )
  B_dens = np.asarray(B_cnts_list[i][1:], dtype=float) / (
      n_realizations * bin_width
  )
  C_dens = np.asarray(C_cnts_list[i][1:], dtype=float) / (
      n_realizations * bin_width
  )

  # initial homogeneous distribution
  # ax.plot(x_centers, 0.5, "--", label="Initial distribution")

  # exact boundary positions for three equal subregions on [x_min, x_max]
  x_min, x_max = -1.0, 1.0
  split_1 = x_min + (x_max - x_min) / 3.0
  split_2 = x_min + 2.0 * (x_max - x_min) / 3.0

  for idx, (label_init, col) in enumerate(
      [
          (r"Initial $A$", COLORS[0]),
          (r"Initial $B$", COLORS[1]),
          (r"Initial $C$", COLORS[2]),
      ]
  ):
    x_init, y_init = _make_step_curve(
        x_centers, split_1, split_2, idx, init_peak_density
    )
    ax.plot(
        x_init,
        y_init,
        color=col,
        ls="--",
        lw=1.2,
        alpha=0.65,
        zorder=1,
        label=label_init,
    )

  ax.plot(
      x_centers, A_dens, color=COLORS[0], lw=1.6, zorder=2, label=r"Species $A$"
  )
  ax.plot(
      x_centers, B_dens, color=COLORS[1], lw=1.6, zorder=2, label=r"Species $B$"
  )
  ax.plot(
      x_centers, C_dens, color=COLORS[2], lw=1.6, zorder=2, label=r"Species $C$"
  )

  if theory_prediction_high is not None:
    ax.axhline(
        theory_prediction_high,
        color="0.25",
        ls="--",
        lw=1.1,
        label=rf"Theory high ({theory_prediction_high:g})",
    )
  if theory_prediction_medium is not None:
    ax.axhline(
        theory_prediction_medium,
        color="0.50",
        ls="-.",
        lw=1.0,
        label=rf"Theory medium ({theory_prediction_medium:g})",
    )
  if theory_prediction_low is not None:
    ax.axhline(
        theory_prediction_low,
        color="0.25",
        ls=":",
        lw=1.1,
        label=rf"Theory low ({theory_prediction_low:g})",
    )

  ax.set_xlim(x_centers[0], x_centers[-1])
  ax.set_ylim(0, y_max)
  ax.set_xticks(np.linspace(-1.0, 1.0, 5))
  ax.set_yticks(np.linspace(0, y_max, 6))
  ax.set_xlabel(r"Position x", fontdict=dict(size=12))
  ax.set_ylabel(r"Density p", fontdict=dict(size=12))

  ax.grid(True, linestyle=":", linewidth=0.5, alpha=0.5)
  ax.spines["top"].set_visible(False)
  ax.spines["right"].set_visible(False)
  ax.tick_params(top=False, right=False)

  ax.text(
      -0.05,
      1.17,
      rf"$t = {t_sec:.2f}\,\mathrm{{s}}$ (step {timestep})",
      transform=ax.transAxes,
      ha="left",
      va="top",
      fontsize=12,
      bbox=dict(
          boxstyle="round,pad=0.22",
          facecolor="white",
          edgecolor="0.8",
          alpha=0.9,
      ),
  )

  handles, labels = ax.get_legend_handles_labels()
  if handles:
    ax.legend(
        handles,
        labels,
        loc="lower center",
        bbox_to_anchor=(0.7, 1.02),
        ncol=3,
        frameon=False,
        fontsize=10,
        columnspacing=1.2,
        handlelength=1.6,
    )

  fig.tight_layout(rect=[0, 0, 1, 0.90])
  tmp_dir = f"{runs_folder}/{run}/tmp_frames"
  os.makedirs(tmp_dir, exist_ok=True)
  filename = f"{tmp_dir}/frame_{i:05d}.png"
  fig.savefig(filename, dpi=300)
  plt.close(fig)


def build_config_name(
    type_,
    dependency,
    run,
    boundary,
    init_density,
    delta_t,
    n_t,
    n_realizations,
    n_bins,
    upper_bound,
    lower_bound,
    c,
    q,
    p_0,
    alpha,
    rs,
    cnts_timestep,
):
  if type_ == "pow":
    return (
        f"{type_}_{dependency}_{boundary}_init-{init_density}_q{q}_c{c:g}_dt{delta_t:g}"
        f"_nr{n_realizations}_rs{rs:g}_bins{n_bins}_cnts-step{cnts_timestep}"
    )
  elif type_ == "log":
    return (
        f"{type_}_{dependency}_{boundary}_init-{init_density}_p0{p_0:g}_alpha{alpha:g}_dt{delta_t:g}"
        f"_nr{n_realizations}_rs{rs:g}_bins{n_bins}_cnts-step{cnts_timestep}"
    )
  else:
    raise ValueError(f"Unknown type {type_}")


def ffmpeg_direct_hist(
    type_,
    dependency,
    run,
    boundary,
    init_density,
    delta_t,
    n_t,
    n_realizations,
    n_bins,
    upper_bound,
    lower_bound,
    c,
    q,
    p_0,
    alpha,
    rs,
    cnts_timestep,
    theory_prediction_high,
    theory_prediction_medium,
    theory_prediction_low,
    n_frames,
    runs_folder,
    data_filename,
    y_max=1.8,
):
  config_name = build_config_name(
      type_,
      dependency,
      run,
      boundary,
      init_density,
      delta_t,
      n_t,
      n_realizations,
      n_bins,
      upper_bound,
      lower_bound,
      c,
      q,
      p_0,
      alpha,
      rs,
      cnts_timestep,
  )
  name = f"cnts_{config_name}"

  with open(data_filename, "rb") as f:
    lines = [line for line in f.readlines() if line.strip()]

  frame_step = max(1, int(len(lines) / n_frames))
  A_cnts_list = [np.fromstring(line, sep=" ") for line in lines[0::frame_step]]
  B_cnts_list = [np.fromstring(line, sep=" ") for line in lines[1::frame_step]]
  C_cnts_list = [np.fromstring(line, sep=" ") for line in lines[2::frame_step]]

  min_len = min(len(A_cnts_list), len(B_cnts_list), len(C_cnts_list))
  A_cnts_list = A_cnts_list[:min_len]
  B_cnts_list = B_cnts_list[:min_len]
  C_cnts_list = C_cnts_list[:min_len]

  bin_width = (upper_bound - lower_bound) / n_bins
  x_centers = np.linspace(
      lower_bound + bin_width / 2, upper_bound - bin_width / 2, n_bins
  )

  total_frames = len(A_cnts_list)
  tmp_frames_dir = f"{runs_folder}/{run}/tmp_frames"
  animations_dir = f"{runs_folder}/{run}/animations"

  shutil.rmtree(tmp_frames_dir, ignore_errors=True)
  os.makedirs(tmp_frames_dir, exist_ok=True)
  os.makedirs(animations_dir, exist_ok=True)

  worker_func = functools.partial(
      render_frame,
      A_cnts_list=A_cnts_list,
      B_cnts_list=B_cnts_list,
      C_cnts_list=C_cnts_list,
      boundary=boundary,
      run=run,
      bin_width=bin_width,
      n_realizations=n_realizations,
      theory_prediction_high=theory_prediction_high,
      theory_prediction_medium=theory_prediction_medium,
      theory_prediction_low=theory_prediction_low,
      runs_folder=runs_folder,
      x_centers=x_centers,
      delta_t=delta_t,
      y_max=y_max,
  )

  render_start = time.time()
  print(f"\nRendering {total_frames} frames in parallel...")
  with concurrent.futures.ProcessPoolExecutor() as executor:
    list(
        tqdm(
            executor.map(worker_func, range(total_frames)),
            total=total_frames,
        )
    )
  print(f"Rendering all frames took {time.time() - render_start:.2f}s")

  print("Stitching video...")
  mp4_path = f"{animations_dir}/{name}.mp4"
  ffmpeg_command = [
      "ffmpeg",
      "-y",
      "-i",
      f"{tmp_frames_dir}/frame_%05d.png",
      "-c:v",
      "libx264",
      "-pix_fmt",
      "yuv420p",
      mp4_path,
  ]

  try:
    subprocess.run(
        ffmpeg_command, capture_output=True, text=True, check=True
    )
    shutil.rmtree(tmp_frames_dir, ignore_errors=True)
    print(f"Animation done! Saved to {mp4_path}")
  except subprocess.CalledProcessError as e:
    print(f"Error during video stitching! FFmpeg failed with code {e.returncode}.")
    print(f"FFmpeg Error Output:\n{e.stderr}")

  print(f"Total time: {time.time() - render_start:.2f}s")


def main():
  parser = argparse.ArgumentParser(
      description="Render publication-ready animation from a simulation data file path"
  )
  parser.add_argument("data_file", help="Path to the data .txt file")
  parser.add_argument(
      "-tpl",
      "--theory_prediction_low",
      type=float,
      default=None,
      help="Theoretical prediction for the low density plateau",
  )
  parser.add_argument(
      "-tpm",
      "--theory_prediction_medium",
      type=float,
      default=None,
      help="Theoretical prediction for the medium/intermediate density level",
  )
  parser.add_argument(
      "-tph",
      "--theory_prediction_high",
      type=float,
      default=None,
      help="Theoretical prediction for the high density plateau",
  )
  parser.add_argument(
      "-n_frames",
      "--number_of_frames",
      type=int,
      default=1000,
      help="Total number of frames to render",
  )
  parser.add_argument(
      "-ymax",
      "--y_max",
      type=float,
      default=1.8,
      help="Upper limit of the density y-axis",
  )
  args = parser.parse_args()

  config = parse_data_filepath(args.data_file)
  default_low, default_med, default_high = compute_default_theory_predictions(
      config["c"]
  )

  tpl = (
      args.theory_prediction_low
      if args.theory_prediction_low is not None
      else default_low
  )
  tpm = (
      args.theory_prediction_medium
      if args.theory_prediction_medium is not None
      else default_med
  )
  tph = (
      args.theory_prediction_high
      if args.theory_prediction_high is not None
      else default_high
  )

  ffmpeg_direct_hist(
      type_=config["type"],
      dependency=config["dependency"],
      run=config["run"],
      boundary=config["boundary"],
      init_density=config["init_density"],
      delta_t=config["delta_t"],
      n_t=config["n_t"],
      n_bins=config["n_bins"],
      n_realizations=config["n_realizations"],
      upper_bound=config["upper_bound"],
      lower_bound=config["lower_bound"],
      c=config["c"],
      q=config["q"],
      p_0=config["p_0"],
      alpha=config["alpha"],
      rs=config["rs"],
      cnts_timestep=config["cnts_timestep"],
      theory_prediction_high=args.theory_prediction_high,
      theory_prediction_medium=args.theory_prediction_medium,
      theory_prediction_low=args.theory_prediction_low,
      n_frames=args.number_of_frames,
      runs_folder=config["runs_folder"],
      data_filename=config["filepath"],
      y_max=args.y_max,
  )


if __name__ == "__main__":
  main()
