# -*- mode: python ; coding: utf-8 -*-

import os
import re

import pefile

block_cipher = None

# Modules never used by the application, but reached through optional imports of the bundled libraries.
excluded_modules = [
    # tkinter: the splash screen bundles its own minimal Tcl/Tk
    'tkinter', '_tkinter',
    'matplotlib.backends._backend_tk', 'matplotlib.backends.backend_tkagg', 'matplotlib.backends.backend_tkcairo',
    'matplotlib.backends.backend_webagg', 'matplotlib.backends.backend_webagg_core', 'matplotlib.backends.backend_nbagg',
    'PIL.ImageTk', 'PIL._imagingtk', 'PIL.ImageCms', 'PIL._imagingcms', 'PIL.ImageFont', 'PIL._imagingft',
    # Jupyter / IPython
    'IPython', 'ipykernel', 'jupyter_client', 'jupyter_core', 'nbformat', 'matplotlib_inline', 'traitlets', 'comm',
    'jedi', 'parso', 'prompt_toolkit', 'pygments', 'stack_data', 'black', 'blib2to3', 'yapf', 'yapf_third_party',
    'zmq', 'tornado', 'debugpy', 'pydevd',
    # Documentation tools
    'sphinx', 'sphinxcontrib', 'sphinx_rtd_theme', 'alabaster', 'docutils', 'babel', 'numpydoc', 'snowballstemmer',
    'jinja2', 'markupsafe', 'pydoc_data',
    # Network, cryptography, HTML/XML parsers, JSON schemas
    'requests', 'urllib3', 'certifi', 'chardet', 'charset_normalizer', 'idna', 'brotli', 'paramiko', 'cryptography',
    'OpenSSL', 'nacl', 'bcrypt', 'lxml', 'bs4', 'html5lib', 'soupsieve', 'jsonschema', 'jsonschema_specifications',
    'referencing', 'rpds', 'fastjsonschema',
    # pywin32
    'win32com', 'pythoncom', 'pywintypes', 'win32api', 'win32con', 'win32ui', 'pywin', 'win32pdh', 'win32security',
    'win32trace', 'win32traceutil', 'win32evtlog', 'win32evtlogutil', 'win32clipboard', 'winerror',
    # Miscellaneous
    'setuptools', 'pkg_resources', 'sqlite3', 'imageio', 'cffi', 'pycparser', 'pytest', '_pytest',
    'PySide6', 'PySide2', 'PyQt6', 'PyQt4', 'PyQt5.uic',
    # Cython compiler (fontTools falls back to its own pure Python shim)
    'Cython', 'cython', 'pyximport',
    # OpenSSL: no network access, hashlib/hmac fall back to the hash functions built into python39.dll
    'ssl', '_ssl', '_hashlib',
    # Legacy sip 4 package: PyQt5 registers its own PyQt5.sip module under the name 'sip'
    'sip', 'sipconfig', 'sipdistutils',
    # Library features that the application never calls (FFT, triangulations, SAS files), lazily imported
    'scipy.fft', 'scipy.fftpack', 'scipy._lib.uarray', 'scipy._lib._uarray', 'scipy._lib._fpumode',
    'matplotlib._qhull', 'matplotlib._tri', 'pandas.io.sas.sas7bdat', 'pandas.io.sas._sas', 'sklearn.utils._typedefs',
    # Debuggers, test tools and the pure Python fallback of the decimal module
    'pdb', 'bdb', 'doctest', 'cmd', 'code', 'codeop', 'xmlrpc', 'ftplib', 'webbrowser', 'qtpy', '_pydecimal',
]

a = Analysis(['main.py'],
             pathex=[],
             binaries=[],
             datas=[('src/AtomicWeightsAndIsotopicCompNIST2019.txt','.'),('src/Py2MC_icon.png','.'),('Isotopes.csv','.')],
             hiddenimports=["sklearn.neighbors._quad_tree",'sklearn.neighbors._partition_nodes','sklearn.utils._cython_blas',"sklearn.tree._utils",'sklearn.utils._weight_vector','chemparse','openpyxl','openpyxl.cell._writer','scipy.cluster.hierarchy'],
             hookspath=[],
             hooksconfig={'matplotlib': {'backends': ['QtAgg', 'Qt5Agg', 'Agg', 'PDF', 'PS', 'SVG']}},
             runtime_hooks=[],
             excludes=excluded_modules,
             win_no_prefer_redirects=False,
             win_private_assemblies=False,
             cipher=block_cipher,
             noarchive=False,
             optimize=0)  # 2 saves only ~3 MB and breaks numpy 1.21 (add_docstring receives None)


# Files that the hooks collect but that the application never uses. They are removed from the TOC lists before
# Splash and COLLECT, so that they are never written to the dist folder.
QT_PLUGINS_KEPT = {
    'platforms\\qwindows.dll', 'styles\\qwindowsvistastyle.dll', 'iconengines\\qsvgicon.dll',
    'imageformats\\qgif.dll', 'imageformats\\qico.dll', 'imageformats\\qjpeg.dll', 'imageformats\\qsvg.dll',
}
# OpenGL fallbacks (the application only uses widgets), libraries only needed by the removed plugins and OpenSSL
QT_BIN_UNUSED = {
    'opengl32sw.dll', 'd3dcompiler_47.dll', 'libegl.dll', 'libglesv2.dll', 'qt5quick.dll', 'qt5qml.dll',
    'qt5qmlmodels.dll', 'qt5websockets.dll', 'qt5network.dll', 'qt5dbus.dll', 'libssl-1_1-x64.dll', 'libcrypto-1_1-x64.dll',
}
# Matplotlib data files really read: the rc file, the fonts of the text drawn by the application (regular, bold,
# italic, plus the mathtext display font) and the icons of the Qt figure windows, toolbar and dialogs.
MPL_DATA_KEPT = {
    'matplotlibrc',
    'fonts\\ttf\\dejavusans.ttf', 'fonts\\ttf\\dejavusans-bold.ttf', 'fonts\\ttf\\dejavusans-oblique.ttf',
    'fonts\\ttf\\dejavusansdisplay.ttf',
    'images\\matplotlib.svg', 'images\\matplotlib.png', 'images\\qt4_editor_options.svg',
    'images\\home_large.png', 'images\\back_large.png', 'images\\forward_large.png', 'images\\move_large.png',
    'images\\zoom_to_rect_large.png', 'images\\subplots_large.png', 'images\\filesave_large.png',
    'images\\qt4_editor_options_large.png',
}
DOC_FILE = re.compile(r'(readme|licen[cs]e|copying|copyright|authors|changelog|changes)([._-].*)?$|.*[._-]changes$|.*\.(rst|md)$')
UNUSED_EXTENSIONS = {'.qm', '.po', '.mo', '.pot', '.pyx', '.pxd', '.pxi', '.pyi', '.c', '.cpp', '.h', '.hpp', '.lib', '.tp'}
UNUSED_DIRS = {'tests', 'test', 'translations', 'locale', 'locales'}
# Visual C++ runtime DLLs: the PyQt5, pandas and scikit-learn wheels each vendor a copy, next to the one that the
# dependency analysis puts in the top-level folder. Windows reuses an already loaded DLL of the same name, so a single
# copy is ever used: the most recent one is kept in the top-level folder.
VC_RUNTIME = re.compile(r'(msvcp140(_\d)?|vcruntime140(_\d)?|vcomp140|concrt140)\.dll$')
# scikit-learn's _distributor_init loads these two copies by absolute path: they must stay where they are
VC_RUNTIME_PINNED = {'sklearn\\.libs\\msvcp140.dll', 'sklearn\\.libs\\vcomp140.dll'}
# Only imported by scikit-learn extensions, which always run after the preload of the pinned copy
VC_RUNTIME_PRELOADED = {'vcomp140.dll'}
PROJECT_DIR = os.path.normcase(os.path.abspath(SPECPATH)) + os.sep
WORK_DIR = os.path.normcase(os.path.abspath(workpath)) + os.sep  # base_library.zip is generated there


def is_ucrt(dest):
    # Universal CRT forwarders, provided by Windows 10/11
    name = dest.lower()
    return name.startswith('api-ms-win-') or name == 'ucrtbase.dll'


def is_useless(dest, src):
    parts = dest.replace('/', '\\').lower().split('\\')
    name, dirs, ext = parts[-1], parts[:-1], os.path.splitext(parts[-1])[1]
    if ext in UNUSED_EXTENSIONS or name == 'meson.build':
        return True
    if UNUSED_DIRS.intersection(dirs) or any(d.endswith(('.dist-info', '.egg-info')) for d in dirs):
        return True
    if dirs and DOC_FILE.match(name):
        return True
    if is_ucrt(dest):
        return True
    if dirs[:2] == ['pyqt5', 'qt5']:
        if dirs[2:3] == ['plugins']:
            return '\\'.join(parts[3:]) not in QT_PLUGINS_KEPT
        return dirs[2:3] == ['bin'] and name in QT_BIN_UNUSED
    if dirs[:2] == ['matplotlib', 'mpl-data']:
        return '\\'.join(parts[2:]) not in MPL_DATA_KEPT
    if dirs[:2] in (['pytz', 'zoneinfo'], ['dateutil', 'zoneinfo']):
        return True  # time zone databases, the application only handles naive dates
    if dirs[:2] == ['sklearn', 'datasets'] and dirs[2:3] in (['data'], ['descr'], ['images']):
        return True
    if dirs[:4] == ['pandas', 'io', 'formats', 'templates']:
        return True  # jinja2 templates of the pandas Styler, jinja2 is excluded
    if not dirs:
        src = os.path.normcase(os.path.abspath(src))
        if src.startswith(PROJECT_DIR) and not src.startswith(WORK_DIR):
            return True  # data files of the application, Compile.ps1 copies them next to the executable
    return False


def slim_binaries(toc):
    # The scipy hook copies every DLL of scipy\.libs to the top-level folder, while the binary dependency analysis
    # already collects the DLLs that are really linked into scipy\.libs (preloaded by scipy._distributor_init).
    # numpy and scipy also ship the same OpenBLAS DLL: numpy is always imported first, so its copy is the one used.
    nested_sources = {os.path.normcase(src) for dest, src, typecode in toc if os.path.dirname(dest)}
    numpy_libs = {os.path.basename(dest).lower() for dest, src, typecode in toc
                  if os.path.dirname(dest).lower().replace('/', '\\') == 'numpy\\.libs'}
    kept = []
    for dest, src, typecode in toc:
        dest_dir = os.path.dirname(dest).lower().replace('/', '\\')
        name = os.path.basename(dest).lower()
        if not dest_dir and os.path.normcase(src) in nested_sources:
            continue
        if not dest_dir and os.path.basename(os.path.dirname(src)).lower() == '.libs' and '.gfortran-win' in name:
            continue
        if dest_dir.endswith('\\.libs') and dest_dir != 'numpy\\.libs' and name in numpy_libs:
            continue
        kept.append((dest, src, typecode))
    return kept


def file_version(path):
    pe = pefile.PE(path, fast_load=True)
    try:
        pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY['IMAGE_DIRECTORY_ENTRY_RESOURCE']])
        info = pe.VS_FIXEDFILEINFO[0]
        return info.FileVersionMS, info.FileVersionLS
    except (AttributeError, IndexError):
        return 0, 0
    finally:
        pe.close()


def dedupe_vc_runtimes(toc):
    def rel(dest):
        return dest.replace('/', '\\').lower()

    copies = {}
    for dest, src, typecode in toc:
        name = os.path.basename(rel(dest))
        if VC_RUNTIME.match(name):
            copies.setdefault(name, []).append(src)
    at_root = {rel(dest) for dest, src, typecode in toc if rel(dest) in copies}
    kept = []
    for dest, src, typecode in toc:
        name = os.path.basename(rel(dest))
        if name not in at_root or rel(dest) in VC_RUNTIME_PINNED:
            kept.append((dest, src, typecode))
        elif rel(dest) == name and name not in VC_RUNTIME_PRELOADED:
            kept.append((dest, max(copies[name], key=file_version), typecode))
    return kept


def slim(toc):
    return [entry for entry in toc if not is_useless(entry[0], entry[1])]


a.binaries = slim(dedupe_vc_runtimes(slim_binaries(a.binaries)))
a.datas = slim(a.datas)

pyz = PYZ(a.pure, a.zipped_data,
             cipher=block_cipher)
splash = Splash('splash.jpg',
                binaries=a.binaries,
                datas=a.datas,
                text_pos=None,
                text_size=12,
                minify_script=True)
splash.binaries = [entry for entry in splash.binaries if not is_ucrt(entry[0])]

exe = EXE(pyz,
          a.scripts,
          splash,
          [],
          exclude_binaries=True,
          name='PyC2MC_Viewer',
          debug=False,
          bootloader_ignore_signals=False,
          strip=False,
          upx=False,
          console=True,
          disable_windowed_traceback=False,
          target_arch=None,
          codesign_identity=None,
          entitlements_file=None , icon='src\Py2MC_icon.ico')
coll = COLLECT(exe,
               a.binaries,
               a.zipfiles,
               a.datas,
               splash.binaries,
               strip=False,
               upx=False,
               upx_exclude=[],
               name='PyC2MC_Viewer')
