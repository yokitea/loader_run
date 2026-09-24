# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['start_app.py'],
    pathex=[],
    binaries=[('native\\decklink\\avfilter-12.dll', 'native/decklink'), ('native\\decklink\\avdevice-63.dll', 'native/decklink'), ('native\\decklink\\avcodec-63.dll', 'native/decklink'), ('native\\decklink\\avformat-63.dll', 'native/decklink'), ('native\\decklink\\avutil-61.dll', 'native/decklink'), ('native\\decklink\\decklink_output_engine.exe', 'native/decklink'), ('native\\decklink\\swresample-7.dll', 'native/decklink'), ('native\\decklink\\swscale-10.dll', 'native/decklink'), ('native\\decklink\\test_fmt.exe', 'native/decklink')],
    datas=[('frontend/dist', 'frontend/dist'), ('resolve', 'resolve'), ('cli', 'cli'), ('api', 'api'), ('ffmpeg', 'ffmpeg'), ('Splash_Screen_Studio.png', '.'), ('LICENSES.txt', '.'), ('presets/LoaderFlow_LUTs', 'presets/LoaderFlow_LUTs')],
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
    a.binaries,
    a.datas,
    [],
    name='LoaderFlow Studio',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['Icon\\loaderflow_final_orange.ico'],
)
