"""
Batch Van Krevelen plotting for a list of attributed files.

Lightweight alternative to the "compare" tab for large datasets: files are
loaded one at a time with the app's loaders (without class pre-processing or
merging), only the plotted arrays are kept in memory, and every plot shares the
same axes limits, colour scale and parameters.

Examples:
    python vk_batch.py "Test datasets/Astrochemistry/*.csv" --out VK_plots
    python vk_batch.py a.csv b.xlsx --x O/C --y H/C --classe Ox --scale sqrt --grid
    python vk_batch.py --list files.txt --color O --show
"""

import argparse
import glob
import math
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from src.loading.loading_function import Peak_list, load_csv_file, load_xlsx_file
from src.pre_treatment_petroOrg import Pre_treatment_petroOrg

NON_HETERO = {"C", "H"}


def load_peak_list(path):
    path = str(path)
    if path.endswith(".csv"):
        data = load_csv_file(path)
    elif path.endswith(".xlsx"):
        data = load_xlsx_file(path)
    elif path.endswith(".xls"):
        data = Peak_list.from_petroOrg(Pre_treatment_petroOrg(path))
    else:
        raise ValueError(f"Unsupported file type: {path}")
    if getattr(data, "df_type", None) != "Attributed":
        raise ValueError(
            f"{Path(path).name}: not an attributed single-spectrum file "
            f"(type: {getattr(data, 'df_type', 'unknown')})"
        )
    return data


def get_column(df, name):
    """Return a column, computing element ratios such as 'O/C' on the fly."""
    if name in df:
        return df[name].astype(float)
    if name == "intensity":
        return df["normalized_intensity"].astype(float)
    if name == "DBE":
        h = df["H"] + (df["Na"] if "Na" in df else 0) + (df["K"] if "K" in df else 0)
        n = df["N"] if "N" in df else 0
        return df["C"] - h / 2 + n / 2 + 1
    if "/" in name:
        num, den = name.split("/", 1)
        if num in df and den in df:
            return df[num].astype(float) / df[den].astype(float)
        if den in df:
            # Element absent from this file: ratio is zero everywhere
            return df[den].astype(float) * 0.0
    if re.fullmatch(r"[A-Z][a-z]?", name):
        return pd.Series(0.0, index=df.index)
    raise KeyError(f"Column '{name}' not available")


def class_mask(df, heteroatoms, classe):
    """Boolean mask for 'All', 'CH', a family ('NxOx') or a class ('N1O2')."""
    if classe == "All":
        return np.ones(len(df), dtype=bool)
    hetero_cols = [c for c in heteroatoms if c not in NON_HETERO and c in df]
    counts = df[hetero_cols].fillna(0)
    if classe == "CH":
        return (counts == 0).all(axis=1).values

    family = re.findall(r"([A-Z][a-z]?)x", classe)
    if family:
        wanted = {el: None for el in family}
    else:
        wanted = {el: int(n) for el, n in re.findall(r"([A-Z][a-z]?)(\d+)", classe)}
        if not wanted:
            raise ValueError(f"Cannot parse class '{classe}'")

    mask = np.ones(len(df), dtype=bool)
    for col in hetero_cols:
        if col in wanted:
            target = wanted[col]
            mask &= (counts[col] > 0).values if target is None else (counts[col] == target).values
        else:
            mask &= (counts[col] == 0).values
    for el in wanted:
        if el not in hetero_cols:
            return np.zeros(len(df), dtype=bool)
    return mask


def extract(path, x, y, color, classe, scale):
    """Load one file and keep only the arrays needed for plotting."""
    data = load_peak_list(path)
    df = data.df
    mask = class_mask(df, data.heteroatoms.columns, classe)
    df = df[mask]

    intens = df["normalized_intensity"].values.astype(float)
    if scale == "sqrt":
        intens = np.sqrt(intens)
    elif scale == "log":
        intens = np.log10(intens + 1e-10)
    if intens.size:
        span = intens.max() - intens.min()
        intens = (intens - intens.min()) / span if span else np.ones_like(intens)

    out = {
        "name": Path(path).stem,
        "x": get_column(df, x).values,
        "y": get_column(df, y).values,
        "size": intens,
    }
    out["c"] = intens if color == "intensity" else get_column(df, color).values

    # Most intense points drawn on top
    order = np.lexsort((out["size"], out["c"]))
    for key in ("x", "y", "c", "size"):
        out[key] = out[key][order]
    return out


def limits(arrays, user_lim, margin=0.02):
    if user_lim is not None:
        return user_lim
    values = np.concatenate([a[np.isfinite(a)] for a in arrays if a.size])
    lo, hi = float(values.min()), float(values.max())
    pad = (hi - lo) * margin if hi > lo else 0.5
    return lo - pad, hi + pad


def draw(ax, d, args, xlim, ylim, clim):
    sc = ax.scatter(
        d["x"],
        d["y"],
        c=d["c"],
        s=args.dot_size * d["size"],
        cmap=args.cmap,
        vmin=clim[0],
        vmax=clim[1],
        edgecolors="none",
        rasterized=True,
    )
    ax.set_xlim(xlim)
    ax.set_ylim(ylim)
    ax.set_xlabel(args.x, fontsize=args.fontsize + 2)
    ax.set_ylabel(args.y, fontsize=args.fontsize + 2)
    ax.tick_params(labelsize=args.fontsize)
    ax.set_title(d["name"], fontsize=args.fontsize)
    return sc


def plot_vk(files, args):
    import matplotlib

    if not args.show:
        matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    datasets = []
    for f in files:
        try:
            d = extract(f, args.x, args.y, args.color, args.classe, args.scale)
        except Exception as exc:  # keep going with the remaining files
            print(f"[skip] {f}: {exc}", file=sys.stderr)
            continue
        print(f"[ok]   {d['name']}: {d['x'].size} points")
        datasets.append(d)
    if not datasets:
        sys.exit("No data to plot.")

    xlim = limits([d["x"] for d in datasets], args.xlim)
    ylim = limits([d["y"] for d in datasets], args.ylim)
    clim = args.clim or limits([d["c"] for d in datasets], None, margin=0)
    cbar_label = "Normalized intensity" if args.color == "intensity" else args.color
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    suffix = f"{args.classe}_{args.y}_vs_{args.x}".replace("/", "")

    if args.grid:
        ncols = args.ncols or math.ceil(math.sqrt(len(datasets)))
        nrows = math.ceil(len(datasets) / ncols)
        fig, axes = plt.subplots(
            nrows, ncols, figsize=(4.5 * ncols, 4 * nrows), squeeze=False,
            sharex=True, sharey=True, constrained_layout=True,
        )
        for ax, d in zip(axes.flat, datasets):
            sc = draw(ax, d, args, xlim, ylim, clim)
        for ax in axes.flat[len(datasets):]:
            ax.set_visible(False)
        fig.colorbar(sc, ax=axes, label=cbar_label)
        fig.suptitle(args.classe, fontsize=args.fontsize + 4)
        target = out_dir / f"VK_grid_{suffix}.{args.format}"
        fig.savefig(target, dpi=args.dpi)
        print(f"Saved {target}")
        if not args.show:
            plt.close(fig)
    else:
        for d in datasets:
            fig, ax = plt.subplots(figsize=(6.4, 5.45), constrained_layout=True)
            sc = draw(ax, d, args, xlim, ylim, clim)
            fig.colorbar(sc, ax=ax, label=cbar_label)
            fig.suptitle(args.classe, fontsize=args.fontsize + 4)
            target = out_dir / f"VK_{d['name']}_{suffix}.{args.format}"
            fig.savefig(target, dpi=args.dpi)
            print(f"Saved {target}")
            if not args.show:
                plt.close(fig)

    if args.show:
        plt.show()


def expand_files(patterns, list_file):
    items = list(patterns)
    if list_file:
        lines = Path(list_file).read_text(encoding="utf-8").splitlines()
        items += [l.strip() for l in lines if l.strip() and not l.startswith("#")]
    files = []
    for p in items:
        matches = sorted(glob.glob(p))
        files.extend(matches if matches else [p])
    return files


def parse_args(argv=None):
    p = argparse.ArgumentParser(description="Van Krevelen plots for a list of files.")
    p.add_argument("files", nargs="*", help="Files or glob patterns (csv, xlsx, xls)")
    p.add_argument("--list", help="Text file with one path per line")
    p.add_argument("--x", default="O/C", help="X axis: O/C, N/C, S/C, H/C, DBE, m/z or any column")
    p.add_argument("--y", default="H/C", help="Y axis (same choices as --x)")
    p.add_argument("--classe", default="All", help="'All', 'CH', a family ('Ox', 'NxOx') or a class ('N1O2')")
    p.add_argument("--color", default="intensity", help="'intensity' or a column (O, N, m/z, DBE...)")
    p.add_argument("--scale", choices=["classic", "sqrt", "log"], default="classic", help="Intensity scaling")
    p.add_argument("--dot-size", type=float, default=20)
    p.add_argument("--cmap", default="jet")
    p.add_argument("--fontsize", type=int, default=12)
    p.add_argument("--xlim", type=float, nargs=2, help="Shared x limits (default: global min/max)")
    p.add_argument("--ylim", type=float, nargs=2, help="Shared y limits (default: global min/max)")
    p.add_argument("--clim", type=float, nargs=2, help="Shared colour limits")
    p.add_argument("--grid", action="store_true", help="One multi-panel figure instead of one file per dataset")
    p.add_argument("--ncols", type=int, help="Columns in grid mode")
    p.add_argument("--out", default="VK_plots", help="Output directory")
    p.add_argument("--format", default="png", help="png, svg, pdf...")
    p.add_argument("--dpi", type=int, default=200)
    p.add_argument("--show", action="store_true", help="Also open interactive windows")
    args = p.parse_args(argv)
    args.files = expand_files(args.files, args.list)
    if not args.files:
        p.error("no input file")
    return args


if __name__ == "__main__":
    args = parse_args()
    plot_vk(args.files, args)
