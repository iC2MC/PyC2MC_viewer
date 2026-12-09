import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5 import QtCore, QtWidgets
import matplotlib.pyplot as plt
from matplotlib.backend_bases import MouseEvent
from matplotlib.text import Annotation
import numpy as np
import pandas as pd

import main


class MainWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def setUp(self):
        self.settings_directory = tempfile.TemporaryDirectory()
        QtCore.QSettings.setDefaultFormat(QtCore.QSettings.IniFormat)
        QtCore.QSettings.setPath(
            QtCore.QSettings.IniFormat,
            QtCore.QSettings.UserScope,
            self.settings_directory.name,
        )
        defaults = [
            ("def", "def", "false"),
            ("ExitConfirm", "ExitConfirm", "false"),
            ("Minimize", "Minimize", "true"),
            ("FontSize", "DotSize", "130"),
            ("FontSize", "FontSize", "16"),
            ("SaveDPI", "SaveDPI", "300"),
            ("FPS", "FPS", "2"),
            ("DotType", "DotType", "size_and_color"),
            ("Colormap", "Colormap", "viridis"),
            ("Edge", "Edge", "true"),
            ("Normalization", "Normalization", "all"),
        ]
        for group, key, value in defaults:
            settings = QtCore.QSettings("PyC2MC", group)
            settings.setValue(key, value)
            settings.sync()

    def tearDown(self):
        self.settings_directory.cleanup()

    def test_window_keeps_existing_ui_and_domain_actions(self):
        window = main.MainWindow()
        self.addCleanup(window.close)

        self.assertEqual(window.windowTitle(), "PyC2MC Viewer Edition")
        self.assertIsInstance(window.ui, main.Ui_MainWindow)
        self.assertGreater(len(window.ui.__dict__), 1000)

        for name in ("btn_split", "btn_settings", "btn_compare", "btn_stats"):
            self.assertEqual(getattr(window.ui, name).objectName(), name)

        for name in (
            "load_file_method",
            "merge_files",
            "plot_DBE",
            "plot_VK",
            "plot_PCA",
            "plot_ACOS_compare",
            "plot_molecular_carto_DBE",
        ):
            self.assertTrue(callable(getattr(window, name)))

    def test_controller_methods_are_grouped_by_domain(self):
        domains = (
            (main.AppFunctions, "setThemeHack"),
            (main.WindowActionsMixin, "start_splitfinder"),
            (main.FileOperationsMixin, "load_file_method"),
            (main.DataViewsMixin, "split_classes"),
            (main.PlotsMixin, "plot_DBE"),
            (main.ComparisonMixin, "plot_ACOS"),
            (main.MolecularMapsMixin, "plot_molecular_carto_DBE"),
        )
        for mixin, method_name in domains:
            with self.subTest(mixin=mixin.__name__):
                self.assertIn(method_name, mixin.__dict__)

    def test_plot_helper_keeps_histogram_behavior(self):
        self.addCleanup(plt.close, "all")

        result = main.plot_fun("histo", [1, 2], [3, 4])

        self.assertIs(result, plt)
        self.assertEqual(len(plt.gca().patches), 2)

    def test_scale_dot_size_maps_max_intensity_to_dot_size(self):
        from modules.plot_helpers import scale_dot_size

        self.assertEqual(list(scale_dot_size(10, [0, 50, 100])), [0, 5, 10])
        self.assertEqual(list(scale_dot_size(10, [0, 0.5, 1])), [0, 5, 10])
        full, subset = scale_dot_size(10, [0, 100], [50])
        self.assertEqual(list(subset), [5])
        self.assertEqual(list(scale_dot_size(10, [0, 0])), [0, 0])

    def make_bar_figure(self, count):
        self.addCleanup(plt.close, "all")
        fig, ax = plt.subplots()
        ax.bar([f"N{i}O{i % 4}S{i % 2}" for i in range(count)], range(count, 0, -1))
        ax.tick_params(axis="x", labelsize=16)
        window = fig.canvas.manager.window
        window.setGeometry(100, 100, 640, 545)
        return ax, window

    def xtick_state(self, ax):
        label = ax.get_xticklabels()[0]
        return label.get_rotation(), label.get_fontsize()

    def assert_xtick_labels_apart(self, ax):
        """Checks horizontal or vertical x tick labels on the drawn figure."""
        fig = ax.figure
        fig.canvas.draw()
        renderer = fig.canvas.get_renderer()
        labels = [label for label in ax.get_xticklabels() if label.get_text()]
        self.assertIn(labels[0].get_rotation(), (0, 90))
        boxes = sorted(
            (label.get_window_extent(renderer) for label in labels),
            key=lambda box: box.x0,
        )
        for left, right in zip(boxes, boxes[1:]):
            self.assertLessEqual(left.x1, right.x0)

    def test_fit_xtick_labels_turns_widens_then_shrinks_crowded_labels(self):
        from modules import plot_helpers
        from modules.plot_helpers import MIN_TICK_FONT_SIZE, fit_xtick_labels

        # Same screen whatever the machine running the tests
        self.patch(
            plot_helpers, "_available_screen", return_value=QtCore.QRect(0, 0, 1920, 1080)
        )
        # (number of labels, expected rotation, whether the window gets wider)
        for count, rotation, wider in ((4, 0, False), (8, 45, False), (18, 90, False), (30, 90, True)):
            with self.subTest(count=count):
                ax, window = self.make_bar_figure(count)
                fit_xtick_labels(ax)
                self.assertEqual(self.xtick_state(ax), (rotation, 16))
                self.assertEqual(window.width() > 640, wider)
                # The figure itself is widened too, so saved images are as well
                self.assertEqual(ax.figure.get_size_inches()[0] > 6.4, wider)
                if rotation != 45:  # Bounding boxes of tilted labels always overlap
                    self.assert_xtick_labels_apart(ax)

        # Too many labels for the screen: the window fills it, the font shrinks
        ax, window = self.make_bar_figure(150)
        fit_xtick_labels(ax)
        rotation, size = self.xtick_state(ax)
        self.assertEqual(rotation, 90)
        self.assertTrue(MIN_TICK_FONT_SIZE <= size < 16)
        self.assertEqual((window.x(), window.width()), (0, 1920))

    def test_fit_xtick_labels_refits_from_the_original_size_on_resize(self):
        from modules.plot_helpers import fit_xtick_labels

        ax, window = self.make_bar_figure(12)
        fit_xtick_labels(ax)
        window.show()
        for width, rotation, smaller_font in ((2000, 0, False), (300, 90, True), (640, 45, False)):
            with self.subTest(width=width):
                window.resize(width, 545)
                self.application.processEvents()
                self.assertEqual(window.width(), width)  # Never widened on resize
                rotation_now, size = self.xtick_state(ax)
                self.assertEqual(rotation_now, rotation)
                self.assertEqual(size < 16, smaller_font)

    def patch(self, target, attribute, **kwargs):
        patcher = mock.patch.object(target, attribute, **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def select_tooltip_items(self, window, widget, entries):
        blocker = QtCore.QSignalBlocker(widget)
        widget.clear()
        widget.setSelectionMode(QtWidgets.QAbstractItemView.ExtendedSelection)
        for name, data in entries:
            item = QtWidgets.QListWidgetItem(name, widget)
            item.setData(window.USERDATA_ROLE, data)
            item.setSelected(True)
        blocker.unblock()

    def make_tooltip_window(self):
        window = main.MainWindow()
        self.addCleanup(window.close)
        self.addCleanup(plt.close, "all")
        self.patch(plt, "show")
        ui = window.ui
        ui.checkBox_old_figures.setChecked(False)
        ui.radio_both_DBE.setChecked(True)
        ui.radio_both_DBE_comp.setChecked(True)
        ui.radio_color_intensity_2.setChecked(True)
        ui.radio_color_intensity_comp.setChecked(True)
        ui.check_classic.setChecked(True)
        ui.check_classic_comp.setChecked(True)
        data = pd.DataFrame({
            "C": [10, 20, 30, 40],
            "DBE": [2.0, 5.0, 8.0, 12.0],
            "m/z": [138.0, 272.0, 406.0, 538.0],
            "molecular_formula": ["C10H18", "C20H32", "C30H46", "C40H58"],
            "Normalized_intensity": [10.0, 40.0, 70.0, 100.0],
            "count": [2, 2, 2, 2],
            "Abs_intens_A.csv": [10.0, 40.0, 70.0, 100.0],
            "Abs_intens_B.csv": [100.0, 70.0, 40.0, 10.0],
            "Rel_intens_A.csv": [10.0, 40.0, 70.0, 100.0],
            "Rel_intens_B.csv": [100.0, 70.0, 40.0, 10.0],
            "summed_intensity": [110.0, 110.0, 110.0, 110.0],
        })
        sample = SimpleNamespace(
            df=data.copy(), heteroatoms=pd.DataFrame(), classes=pd.DataFrame()
        )
        window.compared_datas = SimpleNamespace(
            df=data.copy(), heteroatoms=pd.DataFrame(), classes=pd.DataFrame()
        )
        self.select_tooltip_items(window, ui.list_loaded_file, [("A.csv", sample)])
        self.select_tooltip_items(
            window, ui.list_loaded_file_compare, [("A.csv", sample), ("B.csv", sample)]
        )
        for widget in (ui.list_classes_DBE, ui.list_classes_DBE_comp):
            self.select_tooltip_items(window, widget, [("All", "All")])
        return window, sample

    def tooltip_annotations(self, figure):
        return [
            artist for artist in figure.findobj(Annotation) if artist.get_visible()
        ]

    def tooltip_mouse_event(self, figure, name, x, y):
        # GUI backends otherwise print callback errors instead of failing the test.
        figure.canvas.callbacks.exception_handler = None
        event = MouseEvent(name, figure.canvas, x, y, button=1)
        figure.canvas.callbacks.process(name, event)

    def click_tooltip_point(self, figure, x, y):
        # Keep prior annotations from intercepting a click intended for a data point.
        for annotation in self.tooltip_annotations(figure):
            annotation.set_anncoords("figure fraction")
            annotation.set_position((0.05, 0.95))
        figure.canvas.draw()
        px, py = figure.axes[0].transData.transform((x, y))
        for name in ("button_press_event", "button_release_event"):
            self.tooltip_mouse_event(figure, name, px, py)
        figure.canvas.draw()

    def test_tooltips_stay_with_their_view_and_compare_figures(self):
        window, sample = self.make_tooltip_window()
        window.ui.CheckBox_fulle.setChecked(True)
        window.plot_DBE()
        first = plt.gcf()
        sample.df["molecular_formula"] += "O"
        window.plot_DBE()
        second = plt.gcf()
        window.plot_DBE_compare()
        figures = [plt.figure(number) for number in plt.get_fignums()]
        self.assertEqual(len(figures), 4)
        expected = ["C20H32", "C20H32O", "C20H32", "C20H32"]
        counts = [0] * len(figures)
        for index, (figure, formula) in enumerate(zip(figures, expected)):
            self.click_tooltip_point(figure, 20, 5)
            counts[index] += 1
            self.assertEqual(
                [len(self.tooltip_annotations(fig)) for fig in figures], counts
            )
            self.assertEqual(
                self.tooltip_annotations(figure)[-1].get_text(),
                formula + ", #C = 20, DBE = 5.0",
            )

        self.click_tooltip_point(first, 30, 8)
        self.assertEqual(len(self.tooltip_annotations(first)), 2)
        self.assertIn("C30H46", self.tooltip_annotations(first)[-1].get_text())
        self.click_tooltip_point(first, 35, 36)  # Reference line, not sample data.
        self.assertEqual(len(self.tooltip_annotations(first)), 2)

        plt.close(second)
        window.plot_DBE()
        reopened = plt.gcf()
        self.click_tooltip_point(reopened, 20, 5)
        self.assertEqual(len(self.tooltip_annotations(reopened)), 1)
        self.assertEqual(len(self.tooltip_annotations(first)), 2)

    def test_tooltip_dragging_keeps_dbe_view_axes_stable(self):
        window, _ = self.make_tooltip_window()
        window.plot_DBE()
        figure = plt.gcf()
        self.click_tooltip_point(figure, 20, 5)
        annotation, = self.tooltip_annotations(figure)
        ax = figure.axes[0]
        before = np.array(ax.bbox.bounds)
        limits = (ax.get_xlim(), ax.get_ylim())
        position = annotation.get_position()
        box = annotation.get_bbox_patch().get_window_extent(figure.canvas.get_renderer())
        x, y = box.x0 + box.width / 2, box.y0 + box.height / 2
        self.tooltip_mouse_event(figure, "button_press_event", x, y)
        for step in range(1, 26):
            self.tooltip_mouse_event(
                figure, "motion_notify_event", x + step * 2, y + step * 8
            )
            figure.canvas.draw()
            np.testing.assert_allclose(ax.bbox.bounds, before, atol=0.5, rtol=0)
        self.tooltip_mouse_event(figure, "button_release_event", x + 50, y + 200)
        figure.canvas.draw()

        self.assertNotEqual(annotation.get_position(), position)
        self.assertEqual(len(self.tooltip_annotations(figure)), 1)
        self.assertEqual((ax.get_xlim(), ax.get_ylim()), limits)
        self.assertEqual(ax.get_title(loc="right"), "Even and odd ions")
        self.assertEqual(len(figure.axes), 2)
        self.assertEqual(figure.axes[1].get_ylabel(), "Normalized Intensity")
        renderer = figure.canvas.get_renderer()
        title_box = ax._right_title.get_window_extent(renderer)
        self.assertFalse(title_box.overlaps(figure._suptitle.get_window_extent(renderer)))
        self.assertTrue(figure.bbox.contains(title_box.x0, title_box.y0))
        self.assertTrue(figure.bbox.contains(title_box.x1, title_box.y1))

    def test_tooltips_use_each_vk_samples_sorted_coordinates(self):
        window, _ = self.make_tooltip_window()
        data = window.compared_datas.df
        data["O/C"] = [0.1, 0.2, 0.3, 0.4]
        data["H/C"] = [1.8, 1.6, 1.4, 1.2]
        ui = window.ui
        self.select_tooltip_items(window, ui.list_classes_VK_comp, [("All", "All")])
        ui.list_VK_x_comp.setCurrentRow(0)
        ui.list_VK_y_comp.setCurrentRow(0)
        ui.radio_color_intensity_comp_2.setChecked(True)
        ui.check_classic_vk_comp.setChecked(True)
        ui.checkBox_vk_area_comp.setChecked(False)
        window.plot_VK_compare()
        figures = [plt.figure(number) for number in plt.get_fignums()]
        self.assertEqual(len(figures), 2)
        for figure in figures:
            self.click_tooltip_point(figure, 0.2, 1.6)
            annotation, = self.tooltip_annotations(figure)
            self.assertEqual(annotation.get_text(), "C20H32, O/C : 0.2, H/C = 1.6")

    def test_tooltips_use_the_selected_bar_series_without_duplicates(self):
        window, sample = self.make_tooltip_window()
        window.plot_DBE()
        other = plt.gcf()
        sample.df = sample.df.drop(columns="count")
        sample.classes = pd.DataFrame({
            "variable": ["CH", "N1"], "value": [80.0, 20.0], "number": [8, 2]
        })
        second = SimpleNamespace(
            df=sample.df.copy(),
            classes=pd.DataFrame({
                "variable": ["CH", "O1"], "value": [20.0, 80.0], "number": [2, 8]
            }),
        )
        self.select_tooltip_items(
            window, window.ui.list_loaded_file, [("A.csv", sample), ("B.csv", second)]
        )
        window.ui.radio_composition.setChecked(True)
        window.ui.radio_classes.setChecked(True)
        window.ui.radio_comp_int.setChecked(True)
        window.ui.edit_min_intensity_classes.setText("0")
        window.overview()
        figure = plt.gcf()
        self.click_tooltip_point(figure, 0, 10)  # Two superimposed CH bars.
        annotations = self.tooltip_annotations(figure)
        self.assertEqual(len(annotations), 1)
        self.assertIn(
            annotations[0].get_text(),
            ("CH: Rel. Intensity  = 80.0%", "CH: Rel. Intensity  = 20.0%"),
        )
        self.click_tooltip_point(figure, 2, 40)
        self.assertEqual(len(self.tooltip_annotations(figure)), 2)
        self.assertEqual(
            self.tooltip_annotations(figure)[-1].get_text(), "O1: Rel. Intensity  = 80.0%"
        )
        self.assertEqual(self.tooltip_annotations(other), [])

    def test_tooltips_use_common_and_exclusive_fold_change_series(self):
        window, _ = self.make_tooltip_window()
        ui = window.ui
        self.select_tooltip_items(window, ui.list_classes_DBE_compare, [("All", "All")])
        for widget, row in ((ui.list_compare_sample_1, 0), (ui.list_compare_sample_2, 1)):
            self.select_tooltip_items(window, widget, [("A.csv", None), ("B.csv", None)])
            widget.setCurrentRow(row)
        ui.radio_both_DBE_compare_2.setChecked(True)
        ui.fc_all_dbe.setChecked(True)
        ui.CheckBox_size_fc.setChecked(False)
        data = window.compared_datas.df
        data["Rel_intens_A.csv"] = [0.0, 40.0, 70.0, 100.0]
        data["Rel_intens_B.csv"] = [100.0, 70.0, 40.0, 0.0]
        window.plot_DBE()
        other = plt.gcf()
        with np.errstate(divide="ignore"):
            window.plot_molecular_carto_DBE()
        figure = plt.gcf()
        for index, row in data.iterrows():
            self.click_tooltip_point(figure, row["C"], row["DBE"])
            annotations = self.tooltip_annotations(figure)
            self.assertEqual(len(annotations), index + 1)
            self.assertTrue(annotations[-1].get_text().startswith(row["molecular_formula"] + ","))
        self.assertEqual(self.tooltip_annotations(other), [])

    def test_tooltips_use_volcano_family_and_background_data(self):
        from modules import plots

        window, _ = self.make_tooltip_window()
        window.plot_DBE()
        other = plt.gcf()
        data = pd.DataFrame({
            "fc": [0.2, 2.0, 4.0, 6.0],
            "p": [0.1, 0.01, 0.001, 0.05],
            "sum_formula": ["C10H18", "C20H32", "C30H46", "C40H58"],
            "family_name": ["A", "A", "B", "A"],
            "family_color": ["red", "red", "blue", "red"],
        })
        window.volc_data = data
        self.patch(plots, "Make_Volcano", return_value=(data.copy(), "4"))
        window.ui.volc_color_classes.setChecked(True)
        window.ui.cb_volc_color.setChecked(False)
        window.ui.cb_fc_lim.setChecked(True)
        window.ui.cb_significancy_volc.setChecked(False)
        window.volcano()
        figure = plt.gcf()
        for index, row in data.iterrows():
            self.click_tooltip_point(figure, row["fc"], -np.log10(row["p"]))
            annotations = self.tooltip_annotations(figure)
            self.assertEqual(len(annotations), index + 1)
            self.assertEqual(annotations[-1].get_text(), row["sum_formula"])
        self.assertEqual(self.tooltip_annotations(other), [])

    def plot_and_save_compare(
        self, window, folder, samples, overwrite=QtWidgets.QMessageBox.Yes
    ):
        """Runs comparePlotSave on fake DBE figures, one per sample name."""

        def plot():
            for sample in samples:
                plt.figure()
                window.collect_compare_figure("DBE", "All", sample)

        self.addCleanup(plt.close, "all")
        self.patch(window, "comparePlot", side_effect=plot)
        self.patch(QtWidgets.QFileDialog, "getExistingDirectory", return_value=folder)
        self.patch(QtWidgets.QMessageBox, "about")
        question = self.patch(QtWidgets.QMessageBox, "question", return_value=overwrite)
        window.comparePlotSave()
        return question

    def test_compare_save_button_is_not_offered_on_fold_change_maps(self):
        window = main.MainWindow()
        self.addCleanup(window.close)
        pages = window.ui.Compare_stacked_widget

        for index in range(pages.count()):
            pages.setCurrentIndex(index)
            is_fold_change = pages.widget(index) is window.ui.page_molecular_cartographies
            with self.subTest(page=pages.widget(index).objectName()):
                self.assertEqual(window.ui.plot_compare_save.isHidden(), is_fold_change)

        dialog = self.patch(QtWidgets.QFileDialog, "getExistingDirectory")
        pages.setCurrentWidget(window.ui.page_molecular_cartographies)
        window.comparePlotSave()
        dialog.assert_not_called()

    def test_compare_figure_name_is_graph_class_then_sample_without_extension(self):
        name = main.MainWindow.compare_figure_name

        self.assertEqual(name("DBE", "N1O2", "Rel_intens_Sample 1.csv"), "DBE_N1O2_Sample 1")
        self.assertEqual(name("VK", None, "run.XLSX"), "VK_run")
        self.assertEqual(name("Composition", None, ["a.csv", "b.asc"]), "Composition_a+b")
        self.assertEqual(name("KMD", "All", "a/b:c.csv"), "KMD_All_a_b_c")

    def test_compare_plot_save_writes_one_png_per_plotted_figure(self):
        window = main.MainWindow()
        self.addCleanup(window.close)

        window.collect_compare_figure("DBE", "All", "ignored.csv")
        self.assertIsNone(window.compare_figures)  # The Plot button registers nothing

        with tempfile.TemporaryDirectory() as folder:
            self.plot_and_save_compare(window, folder, ["Rel_intens_S1.csv"] * 2)

            self.assertEqual(
                sorted(os.listdir(folder)), ["DBE_All_S1.png", "DBE_All_S1_2.png"]
            )
        self.assertIsNone(window.compare_figures)

    def test_compare_plot_save_writes_nothing_when_no_figure_is_plotted(self):
        window = main.MainWindow()
        self.addCleanup(window.close)

        with tempfile.TemporaryDirectory() as folder:
            self.plot_and_save_compare(window, folder, [])

            self.assertEqual(os.listdir(folder), [])

    def test_compare_plot_save_asks_before_overwriting_existing_files(self):
        window = main.MainWindow()
        self.addCleanup(window.close)

        with tempfile.TemporaryDirectory() as folder:
            existing = os.path.join(folder, "DBE_All_S1.png")
            with open(existing, "wb") as handle:
                handle.write(b"previous")

            question = self.plot_and_save_compare(
                window, folder, ["S1"], overwrite=QtWidgets.QMessageBox.No
            )
            question.assert_called_once()
            with open(existing, "rb") as handle:
                self.assertEqual(handle.read(), b"previous")

            self.plot_and_save_compare(window, folder, ["S1"])
            with open(existing, "rb") as handle:
                self.assertNotEqual(handle.read(), b"previous")

    def load_compared_samples(self, window):
        """Loads two Petroleomics samples in the Compare tab and compares them."""
        ui = window.ui
        data_folder = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "Test datasets",
            "Petroleomics",
        )
        files = [os.path.join(data_folder, f"APCI_rep_{n}.csv") for n in (1, 2)]
        about = self.patch(QtWidgets.QMessageBox, "about")
        self.patch(QtWidgets.QFileDialog, "getOpenFileNames", return_value=(files, ""))
        self.patch(plt, "show")  # Would block without a running event loop

        window.load_file_method()
        for row in range(ui.list_loaded_file_compare.count()):
            ui.list_loaded_file_compare.item(row).setSelected(True)
        window.compare_calculation()
        self.assertEqual(ui.status_compare.text(), "Ready")
        return about

    def test_compare_plot_save_names_every_figure_after_graph_class_and_sample(self):
        self.addCleanup(plt.close, "all")
        window = main.MainWindow()
        self.addCleanup(window.close)
        ui = window.ui
        save_dialog = self.patch(QtWidgets.QFileDialog, "getExistingDirectory")
        self.load_compared_samples(window)

        samples = ["APCI_rep_1", "APCI_rep_2"]
        # (page, sub-pages stack and index, radio to check, class list, expected files)
        scenarios = [
            (0, ("stackedWidget_overview_compare", 0), "radio_classes_grouped", None,
             ["Composition_APCI_rep_1+APCI_rep_2"]),
            (0, ("stackedWidget_overview_compare", 0), "radio_one_by_one", None,
             ["Composition_APCI_rep_1+APCI_rep_2"]),
            (0, ("stackedWidget_overview_compare", 0), "radio_one_figure_per_sample", None,
             [f"Composition_{s}" for s in samples]),
            (0, ("stackedWidget_overview_compare", 1), None, "list_classes_distrib_compare",
             ["Distribution-DBE_All_APCI_rep_1+APCI_rep_2"]),
            (0, ("stackedWidget_overview_compare", 2), None, "list_classes_mass_spec_comp",
             ["MassSpectrum_All_APCI_rep_1+APCI_rep_2"]),
            (0, ("stackedWidget_overview_compare", 2), "radio_spectrum_one_figure_per_sample",
             "list_classes_mass_spec_comp", [f"MassSpectrum_All_{s}" for s in samples]),
            (2, None, None, "list_classes_DBE_comp", [f"DBE_All_{s}" for s in samples]),
            (3, None, None, "list_classes_VK_comp", [f"VK_All_{s}" for s in samples]),
            (4, ("stackedWidget_Kendrick_comp", 0), None, "list_classes_Kendrick_comp",
             [f"KMD_All_{s}" for s in samples]),
            (4, ("stackedWidget_Kendrick_comp", 1), None, "list_classes_Kendrick_univ_comp",
             [f"MD_All_{s}" for s in samples]),
            (5, None, "radio_ACOS_comp", "list_classes_ACOS_comp",
             [f"Kroll_All_{s}" for s in samples]),
            (5, None, "radio_MAI_comp", "list_classes_MAI_comp",
             [f"MAI_All_{s}" for s in samples]),
            (5, None, "radio_MCR_comp", "list_classes_MCR_comp",
             [f"MCR_All_{s}" for s in samples]),
        ]
        for page, sub_page, radio, classes, expected in scenarios:
            with self.subTest(expected=expected), tempfile.TemporaryDirectory() as folder:
                ui.Compare_stacked_widget.setCurrentIndex(page)
                if sub_page:
                    getattr(ui, sub_page[0]).setCurrentIndex(sub_page[1])
                if radio:
                    getattr(ui, radio).setChecked(True)
                if classes:
                    class_list = getattr(ui, classes)
                    class_list.clearSelection()
                    class_list.setCurrentRow(0)
                    class_list.item(0).setSelected(True)
                plt.close("all")
                save_dialog.return_value = folder

                window.comparePlotSave()

                self.assertEqual(
                    sorted(os.listdir(folder)), sorted(f"{name}.png" for name in expected)
                )

    def test_composition_one_figure_per_sample_plots_each_sample_on_its_own_figure(self):
        self.addCleanup(plt.close, "all")
        window = main.MainWindow()
        self.addCleanup(window.close)
        ui = window.ui
        about = self.load_compared_samples(window)
        classes = window.compared_datas.classes.set_index("variable")
        ui.radio_one_figure_per_sample.setChecked(True)

        window.plot_composition_compare()

        figures = [plt.figure(number) for number in plt.get_fignums()]
        self.assertEqual(len(figures), 2)  # No empty figure is left over
        for sample_index, fig in enumerate(figures):
            ax = fig.axes[0]
            fig.canvas.draw()
            names = [label.get_text() for label in ax.get_xticklabels()]
            self.assertEqual(ax.get_title(), f"APCI_rep_{sample_index + 1}")
            self.assertEqual(
                [patch.get_height() for patch in ax.patches],
                [classes.per_datas[name][sample_index] for name in names],
            )

        ui.radio_comp_nb_compare.setChecked(True)
        plt.close("all")
        window.plot_composition_compare()
        for number in plt.get_fignums():
            ax = plt.figure(number).axes[0]
            self.assertAlmostEqual(sum(patch.get_height() for patch in ax.patches), 100)
            self.assertEqual(ax.get_ylabel(), "Number of attribution (%)")

        ui.edit_min_intensity_classes_compare.setText("100")  # Hides every class
        plt.close("all")
        about.reset_mock()
        window.plot_composition_compare()
        self.assertEqual(plt.get_fignums(), [])
        about.assert_called_once()

    def test_mass_spectrum_one_figure_per_sample_plots_each_sample_on_a_shared_scale(self):
        self.addCleanup(plt.close, "all")
        window = main.MainWindow()
        self.addCleanup(window.close)
        ui = window.ui
        self.load_compared_samples(window)
        ui.list_classes_mass_spec_comp.item(0).setSelected(True)  # All
        ui.radio_spectrum_one_figure_per_sample.setChecked(True)

        plt.close("all")
        window.plot_spectrum_compare()

        figures = [plt.figure(number) for number in plt.get_fignums()]
        self.assertEqual(len(figures), 2)
        limits = set()
        for sample_index, fig in enumerate(figures):
            ax = fig.axes[0]
            intensities = window.compared_datas.df[
                f"Abs_intens_{window.name[sample_index]}"
            ].astype(float)
            heights = [
                segment[1][1]
                for container in ax.containers
                for segment in container.stemlines.get_segments()
            ]
            self.assertEqual(ax.get_title(), f"APCI_rep_{sample_index + 1}")
            self.assertEqual(ax.get_ylabel(), "Absolute intensity")
            self.assertEqual(sorted(heights), sorted(intensities[intensities > 0]))
            limits.add((ax.get_xlim(), ax.get_ylim()))
        self.assertEqual(len(limits), 1)

        # The compare Range fields are used, not the View tab ones
        ui.mz_min_2.setText("100")
        ui.mz_min_4.setText("300")
        ui.mz_max_4.setText("500")
        ui.intens_max_2.setText("1000")
        for radio, figure_count in (
            ("radio_spectrum_one_figure_per_sample", 2),
            ("radio_spectrum_together", 1),
        ):
            getattr(ui, radio).setChecked(True)
            plt.close("all")
            window.plot_spectrum_compare()
            self.assertEqual(len(plt.get_fignums()), figure_count)
            for number in plt.get_fignums():
                ax = plt.figure(number).axes[0]
                self.assertEqual(ax.get_xlim(), (300, 500))
                self.assertEqual(ax.get_ylim()[1], 1000)

    def test_compare_overview_options_are_not_clipped_at_the_default_window_size(self):
        window = main.MainWindow()
        self.addCleanup(window.close)
        ui = window.ui
        ui.stackedWidget.setCurrentWidget(ui.compare)
        ui.Compare_stacked_widget.setCurrentWidget(ui.page_compare_overview)
        window.show()
        for index in range(ui.stackedWidget_overview_compare.count()):
            ui.stackedWidget_overview_compare.setCurrentIndex(index)
            self.application.processEvents()
            for box in ui.page_compare_overview.findChildren(QtWidgets.QGroupBox):
                if not box.isVisible():
                    continue
                for radio in box.findChildren(QtWidgets.QRadioButton):
                    with self.subTest(page=index, radio=radio.objectName()):
                        self.assertTrue(box.rect().contains(radio.geometry()))

    def test_composition_plots_keep_many_class_labels_apart(self):
        self.addCleanup(plt.close, "all")
        window = main.MainWindow()
        self.addCleanup(window.close)
        ui = window.ui
        self.load_compared_samples(window)
        ui.edit_min_intensity_classes.setText("0")  # Keeps every class (about 50)
        ui.edit_min_intensity_classes_compare.setText("0")
        ui.radio_classes.setChecked(True)
        ui.radio_comp_int.setChecked(True)
        ui.radio_composition.setChecked(True)
        ui.list_loaded_file.item(0).setSelected(True)

        plt.close("all")
        window.overview()
        figures = [("View", plt.gcf())]
        for mode in ("radio_classes_grouped", "radio_one_by_one", "radio_one_figure_per_sample"):
            getattr(ui, mode).setChecked(True)
            plt.close("all")
            window.plot_composition_compare()
            figures += [(mode, plt.figure(number)) for number in plt.get_fignums()]

        self.assertEqual(len(figures), 5)
        for mode, fig in figures:
            with self.subTest(mode=mode):
                ax = fig.axes[0]
                self.assertGreater(len(ax.get_xticklabels()), 30)
                self.assert_xtick_labels_apart(ax)


if __name__ == "__main__":
    unittest.main()