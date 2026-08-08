import asyncio
from api.main import run_transcode_single
import uuid
class Req:
    def __init__(self):
        self.src_file = "/Volumes/krupuk/Development/gradingSigit/HUHUYGRAD.mp4"
        self.dest_dir = "/Volumes/krupuk/Development/gradingSigit"
        self.lut = None
        self.engine = "ffmpeg"
        self.quality = "prores_proxy"
        self.resolution = "same"
run_transcode_single("test_id", Req())
