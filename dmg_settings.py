import os

app_path = 'dist/LoaderFlow.app'
format = 'UDBZ'
size = '400M'

# We place the PKG installer and README
symlinks = {}
files = [
    'dist/LoaderFlow.pkg',
    'READ_ME_FIRST.txt'
]

icon = 'Icon/loaderflow_final.icns'
badge_icon = 'Icon/loaderflow_final.icns'

window_rect = ((100, 100), (640, 360))

icon_locations = {
    'LoaderFlow.pkg': (320, 150),
    'READ_ME_FIRST.txt': (320, 260)
}
