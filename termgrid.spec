# Reproducible onedir layout: pyte remains loose source, not embedded in PYZ.
from PyInstaller.utils.hooks import copy_metadata

analysis = Analysis(
    ['portable_entry.py', 'termgrid/pane_bootstrap.py'],
    datas=[('static', 'static'), ('THIRD_PARTY.md', '.')]
        + copy_metadata('pyte') + copy_metadata('wcwidth'),
    hiddenimports=['uvicorn.logging', 'uvicorn.loops.auto', 'uvicorn.protocols.http.auto',
                   'uvicorn.protocols.websockets.auto', 'uvicorn.lifespan.on', 'winpty', 'pyte'],
    module_collection_mode={'pyte': 'py'},
)
pyz = PYZ(analysis.pure)
launcher = EXE(pyz, analysis.scripts[:-2] + [analysis.scripts[-2]], [], exclude_binaries=True, name='termgrid', console=False)
bootstrap = EXE(pyz, analysis.scripts[:-2] + [analysis.scripts[-1]], [], exclude_binaries=True, name='termgrid-bootstrap', console=True)
coll = COLLECT(launcher, bootstrap, analysis.binaries, analysis.datas, name='termgrid')
