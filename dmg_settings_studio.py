import os

app_path = 'dist/LoaderFlow Studio.app'
format = 'UDBZ'
size = '800M'

# We place the Studio PKG installer
symlinks = {}
files = [
    'dist/LoaderFlow_Studio.pkg'
]

icon = 'Icon/loaderflow_studio.icns'
badge_icon = 'Icon/loaderflow_studio.icns'

window_rect = ((100, 100), (640, 360))

icon_locations = {
    'LoaderFlow_Studio.pkg': (320, 180)
}
