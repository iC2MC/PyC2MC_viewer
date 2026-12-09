import math

import matplotlib.pyplot as plt
import numpy as np

MIN_TICK_FONT_SIZE = 6  # pt, usual lower limit for readable figure text
_XTICK_ROTATIONS = (0, 45, 90)


def fit_xtick_labels(ax):
    """
    Keeps the x tick labels of ax (e.g. many class names) from overlapping.
    They stay horizontal if they fit, else they are turned by 45 then 90
    degrees. If vertical labels still overlap, the figure and its window are
    widened (within the screen), and as a last resort the labels font is
    reduced, down to MIN_TICK_FONT_SIZE. The labels are fitted again, from the
    font size they had when this was called, each time the window is resized.
    """
    labels = ax.get_xticklabels()
    if not labels:
        return
    base_size = labels[0].get_fontsize()
    _fit_xtick_labels(ax, base_size, widen=True)
    # A resize never widens the window again, so the user keeps control of it
    ax.figure.canvas.mpl_connect(
        "resize_event", lambda event: _fit_xtick_labels(ax, base_size, widen=False)
    )


def _fit_xtick_labels(ax, base_size, widen):
    rotation, size = 0, base_size
    for _ in range(8):
        _set_xtick_labels(ax, _XTICK_ROTATIONS[rotation], size)
        _update_layout(ax.figure)
        room = _xtick_room(ax)
        if room is None:
            return
        needed, factor = _needed_xtick_rotation(*room)
        if needed > rotation:
            rotation = needed
        elif factor <= 1:
            return
        elif widen and _widen_figure(ax, factor):
            widen = False
        elif size > MIN_TICK_FONT_SIZE:
            size = max(MIN_TICK_FONT_SIZE, math.floor(10 * size / factor) / 10)
        else:
            return


def _set_xtick_labels(ax, rotation, size):
    ax.tick_params(axis="x", labelrotation=rotation, labelsize=size)
    tilted = rotation not in (0, 90)
    for label in ax.get_xticklabels():
        # Tilted labels end right under their tick instead of being centred on it
        label.set_horizontalalignment("right" if tilted else "center")
        label.set_rotation_mode("anchor" if tilted else "default")


def _update_layout(fig):
    """Places the axes like the next draw will, so tick gaps can be measured."""
    engine = fig.get_layout_engine() if hasattr(fig, "get_layout_engine") else None
    if engine is not None:
        engine.execute(fig)
    elif fig.get_tight_layout():
        fig.tight_layout()


def _xtick_room(ax):
    """
    Widths of the visible x tick labels laid out horizontally, their line
    height and the gaps between neighbouring ticks, in pixels. None if there
    are less than two labels.
    """
    lo, hi = sorted(ax.get_xlim())
    ticks = sorted(
        (
            (x, label)
            for x, label in zip(ax.get_xticks(), ax.get_xticklabels())
            if lo <= x <= hi and label.get_text()
        ),
        key=lambda tick: tick[0],
    )
    if len(ticks) < 2:
        return None
    renderer = ax.figure.canvas.get_renderer()
    height = 0
    widths = []
    for _, label in ticks:
        props = label.get_fontproperties()
        width, label_height, _ = renderer.get_text_width_height_descent(
            label.get_text(), props, ismath=False
        )
        line_height = renderer.get_text_width_height_descent("lp", props, False)[1]
        widths.append(width)
        height = max(height, label_height, line_height)
    positions = ax.transData.transform([(x, 0) for x, _ in ticks])[:, 0]
    return widths, height, np.diff(positions)


def _needed_xtick_rotation(widths, height, gaps):
    """
    Index in _XTICK_ROTATIONS of the first rotation for which the labels don't
    overlap, and the factor by which the gaps must grow for vertical labels to
    fit (1 if they already fit).
    """
    margin = 0.2 * height
    if all(
        (left + right) / 2 + margin <= gap
        for left, right, gap in zip(widths, widths[1:], gaps)
    ):
        return 0, 1
    narrowest = min(gaps)
    if narrowest <= 0:
        return 2, 1
    # Tilted labels are parallel strips, so only their thickness matters
    if narrowest * math.sin(math.radians(45)) >= height + margin:
        return 1, 1
    return 2, max(1, (height + margin) / narrowest)


def _widen_figure(ax, factor):
    """
    Widens the figure, and its window within the screen, so that the axes get
    up to factor times wider. Returns False if it could not be widened.
    """
    fig = ax.figure
    scale = 1 + ax.bbox.width * (factor - 1) / fig.bbox.width
    window = getattr(fig.canvas.manager, "window", None)
    if window is not None and hasattr(window, "setGeometry"):
        geometry = window.geometry()
        screen = _available_screen(window)
        width = min(math.ceil(geometry.width() * scale), screen.width())
        if width <= geometry.width():
            return False
        # Moved to the left if it would go past the right edge of the screen
        x = max(screen.x(), min(geometry.x(), screen.x() + screen.width() - width))
        window.setGeometry(x, geometry.y(), width, geometry.height())
        scale = width / geometry.width()
    # The figure is resized too, as it is only fitted to its window once shown
    width_in, height_in = fig.get_size_inches()
    fig.set_size_inches(width_in * scale, height_in, forward=False)
    return True


def _available_screen(window):
    screen = window.screen() if hasattr(window, "screen") else None
    if screen is None:
        from PyQt5.QtWidgets import QApplication

        screen = QApplication.primaryScreen()
    return screen.availableGeometry()


def scale_dot_size(dot_size, *intensities):
    """
    Scales marker areas so the most intense point is `dot_size`, whatever the
    intensity range (0-100 %, 0-1, summed...). Several series are scaled with a
    common maximum so they stay comparable. Returns one result per series.
    """
    arrays = [np.asarray(i, dtype=float) for i in intensities]
    maxima = [np.nanmax(a) for a in arrays if a.size]
    ref = max(maxima) if maxima else 0
    if not np.isfinite(ref) or ref <= 0:
        ref = 1
    scaled = [dot_size * a / ref for a in arrays]
    return scaled[0] if len(scaled) == 1 else scaled


def plot_fun(
    kind,
    x,
    y,
    d_color="blue",
    dot_type="sc",
    cmap="jet",
    edge=True,
    size=100,
    b_width=1,
    error_data=0,
    stem_color="",
    e_color="k",
    bar_color="grey",
    alpha=1,
):
    """
    Built-in plot function

    Args
    ----------
    kind : str
        Plot type : "scatter", "spectrum", "histo".
    x : Pandas.Series
        Data of x-axis.
    y : Pandas.Series
        Data of y-axis.
    d_color : str, optional
        Points color. The default is 'blue'.
    dot_type : str, optional
        Points size and color based on 3rd dimension ? : "sc" size and color, "s" size only , "c" color only. The default is "sc".
    cmap : str, optional
        Color map definition. The default is "jet".
    edge : bool, optional
        Enable points edge. The default is True.
    size : int, optional
        Set the points size scale. The default is 100.
    b_width : int, optional
        Set the bar width for bar and histo plots. The default is 1.
    error_data : Pandas.Series, optional
        Error bars data for bar and histo plots. The default is 0.
    stem_color : str, optional
        Stem color for spectrum plots. The default is ''.
    e_color : str, optional
        Edge color. The default is 'k'.

    Returns
    -------
    plt : Figure
        Figure object

    """
    # Dot type ?
    if dot_type == "sc":
        color = d_color
        d_size = size
    elif dot_type == "s":
        color = "blue"
        d_size = size
    elif dot_type == "c":
        color = d_color
        d_size = size / color
    # Edge ?
    if edge == True:
        e = 0.7
    elif edge == False:
        e = 0
    # Plot type ?
    if (
        kind == "scatter"
    ):  # Scatter plot for DBE, Van krevelen, Kendricks and ppm vs mz plots.
        plt.scatter(
            x,
            y,
            s=d_size,
            c=color,
            cmap=cmap,
            edgecolor=e_color,
            linewidths=e,
            alpha=alpha,
        )
        return plt

    elif kind == "spectrum":  # Stem plot for mass spectrum
        plt.stem(x, y, stem_color, markerfmt=" ", basefmt="k")
        return plt

    elif (
        kind == "histo"
    ):  # Bar diagram for composition, error distribution, DBE distribution (solo and merged),
        plt.bar(
            x,
            y,
            yerr=error_data,
            width=b_width * 0.05,
            color=bar_color,
            align="center",
            ecolor="black",
            capsize=1 / (len(x)),
        )
        return plt

color_list = [
    "#000000",  # Black
    "#FF0000",  # Red
    "#0000FF",  # Blue
    "#15B01A",  # Light green
    "#800080",  # Purple
    "#008000",  # Forest green
    "#FFA500",  # Orange
    "#DC143C",  # Crimson
    "#00FFFF",  # Cyan
    "#FFFF00",
]  # Yellow
