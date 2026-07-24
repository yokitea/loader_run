# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['test_pdf.py'],
    pathex=[],
    binaries=[],
    datas=[],
    hiddenimports=['pydantic', 'fastapi', 'starlette', 'xhtml2pdf', 'reportlab', 'html5lib', 'svglib'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='test_pdf',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
