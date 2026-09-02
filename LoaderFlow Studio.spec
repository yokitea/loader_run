# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['start_app.py'],
    pathex=[],
    binaries=[],
    datas=[('frontend/dist', 'frontend/dist'), ('resolve', 'resolve'), ('cli', 'cli'), ('api', 'api'), ('ffmpeg', 'ffmpeg'), ('Splash_Screen.png', '.'), ('LICENSES.txt', '.'), ('native', 'native'), ('presets/LoaderFlow_LUTs', 'presets/LoaderFlow_LUTs')],
    hiddenimports=['resolve.resolve_import', 'resolve.resolve_transcode', 'api.main', 'uvicorn.logging', 'uvicorn.loops', 'uvicorn.loops.auto', 'uvicorn.protocols', 'uvicorn.protocols.http', 'uvicorn.protocols.http.auto', 'uvicorn.protocols.websockets', 'uvicorn.protocols.websockets.auto', 'uvicorn.lifespan', 'uvicorn.lifespan.on', 'uvicorn.lifespan.off', 'multipart', 'pydantic', 'fastapi', 'starlette', 'fpdf', 'api.sync_engine', 'numpy', 'numpy.core', 'numpy.fft', 'rsa', 'rsa.key', 'rsa.pkcs1', 'rsa.common'],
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
    [],
    exclude_binaries=True,
    name='LoaderFlow Studio',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity='-',
    entitlements_file='/Volumes/krupuk/loader_run/entitlements.plist',
    icon=['Icon/loaderflow_final.icns'],
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='LoaderFlow Studio',
)
app = BUNDLE(
    coll,
    name='LoaderFlow Studio.app',
    icon='Icon/loaderflow_final.icns',
    bundle_identifier=None,
    info_plist={
        'NSCameraUsageDescription': 'LoaderFlow needs camera access for the Live Camera Feed and Live Grade Inspector (QuickCDL).',
        'NSMicrophoneUsageDescription': 'LoaderFlow needs microphone access for audio monitoring and sync.',
    },
)
