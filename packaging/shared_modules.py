"""Runtime hook: Orcanvas and orcanvas-cli take their Python modules from one file, _internal/modules.pyz.

PyInstaller puts a copy of the module archive into every program, 16 MB for each of the two.  The programs
are built with an empty archive instead (orcanvas.spec) and this hook, the first one to run, opens the shared one.
"""
import os
import sys

import pyimod01_archive
import pyimod02_importers

pyimod02_importers.pyz_archive = pyimod01_archive.ZlibArchiveReader(
    os.path.join(sys._MEIPASS, "modules.pyz"), check_pymagic=True)
pyimod02_importers._pyz_tree = None
sys.path_importer_cache.clear()          # the finders made so far hold the empty archive
