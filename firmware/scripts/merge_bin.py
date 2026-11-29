# PlatformIO post-script for ESP32 envs: after firmware.bin is built, write
# <env>.merged.bin, a single image to flash at offset 0x0 (for esptool
# `write_flash 0x0 …` and, later, ESP Web Tools). Offsets come from the
# build's own FLASH_EXTRA_IMAGES list, so they match what `pio run -t upload`
# writes; on ESP32-S3 the bootloader is at 0x0.
import os
import subprocess
import sys

Import("env")  # noqa: F821  (SCons global)


def merge_bin(source, target, env):  # noqa: ARG001
    build_dir = env.subst("$BUILD_DIR")
    app = os.path.join(build_dir, env.subst("${PROGNAME}.bin"))
    out = os.path.join(build_dir, env.subst("${PIOENV}.merged.bin"))
    chip = env.BoardConfig().get("build.mcu", "esp32s3")
    flash_size = env.BoardConfig().get("upload.flash_size", "detect")
    parts = []
    for offset, image in env.get("FLASH_EXTRA_IMAGES", []):
        parts += [env.subst(offset), env.subst(image)]
    parts += [env.subst("$ESP32_APP_OFFSET"), app]
    # Follow the platform's own esptool flash mode (dout for octal flash),
    # but use dio instead of qio/qout for merged images, as ESP Web Tools
    # advises; the ROM re-reads the real mode from the bootloader header.
    mode = env.subst("${__get_board_flash_mode(__env__)}") or "dio"
    if mode in ("qio", "qout"):
        mode = "dio"
    esptool = os.path.join(env.PioPlatform().get_package_dir("tool-esptoolpy") or "", "esptool.py")
    cmd = [
        env.subst("$PYTHONEXE"),
        esptool,
        "--chip",
        chip,
        "merge_bin",
        "-o",
        out,
        "--flash_mode",
        mode,
        "--flash_size",
        flash_size,
    ] + parts
    print("PixelHub merge_bin:", " ".join(cmd))
    result = subprocess.run(cmd, check=False)
    if result.returncode != 0:
        sys.stderr.write("merge_bin failed\n")
        env.Exit(1)


env.AddPostAction("$BUILD_DIR/${PROGNAME}.bin", merge_bin)  # noqa: F821
