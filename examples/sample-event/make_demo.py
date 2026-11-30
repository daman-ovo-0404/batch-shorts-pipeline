"""Build a self-contained synthetic event in a NEW directory. Requires FFmpeg."""

import argparse
import shutil
import subprocess
from pathlib import Path


def synth(path, spec):
    args = ["ffmpeg", "-nostdin", "-v", "error", "-n", "-f", "lavfi", "-i", spec]
    if path.suffix == ".mp4":
        args += ["-c:v", "libx264", "-pix_fmt", "yuv420p"]
    subprocess.run([*args, str(path)], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    root = parser.parse_args().directory
    root.mkdir(parents=True, exist_ok=False)
    for name in ("footage", "narration", "music"):
        (root / name).mkdir()
    for name in ("script.json", "shots.json", "timing.json"):
        shutil.copyfile(Path(__file__).with_name(name), root / name)
    synth(root / "footage/lights.mp4", "testsrc2=size=640x360:rate=25:duration=3")
    synth(root / "footage/colors.mp4", "smptebars=size=640x360:rate=25:duration=3")
    synth(root / "narration/01.wav", "sine=frequency=440:sample_rate=24000:duration=2.4")
    synth(root / "narration/02.wav", "sine=frequency=660:sample_rate=24000:duration=2.4")
    synth(root / "music/bed.wav", "sine=frequency=220:sample_rate=48000:duration=1")


if __name__ == "__main__":
    main()
