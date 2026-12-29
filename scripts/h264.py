"""The H.264 encoder of this computer's ffmpeg. Fedora's own ffmpeg comes without libx264; it has libopenh264 instead."""
import functools, subprocess


@functools.cache
def has_x264():
    return ' libx264 ' in subprocess.run(['ffmpeg', '-v', 'error', '-encoders'], capture_output=True, text=True, stdin=subprocess.DEVNULL).stdout


def h264(crf, bitrate):
    """ffmpeg's options for the picture. The bitrate counts only without libx264, because libopenh264 cannot aim at a quality."""
    return ['-c:v', 'libx264', '-preset', 'veryfast', '-crf', str(crf)] if has_x264() else ['-c:v', 'libopenh264', '-b:v', bitrate]
