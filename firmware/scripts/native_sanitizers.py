# PlatformIO pre-script for the `native` env: link with the same sanitizers the
# compile flags enable (build_flags only reach the compiler). Set
# PIXELHUB_NO_SANITIZE=1 to build without them (e.g. a host without libasan).
import os

Import("env")  # noqa: F821  (SCons global)

if os.environ.get("PIXELHUB_NO_SANITIZE") == "1":
    for key in ("CCFLAGS", "CFLAGS", "CXXFLAGS"):
        env[key] = [
            f
            for f in env.get(key, [])
            if not str(f).startswith("-fsanitize") and f != "-fno-sanitize-recover=all"
        ]  # noqa: F821
else:
    env.Append(LINKFLAGS=["-fsanitize=address,undefined", "-fno-sanitize-recover=all"])  # noqa: F821
