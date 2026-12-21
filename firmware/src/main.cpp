// PixelHub display firmware. The board profile is chosen at build time by the
// PlatformIO env (build_src_filter compiles exactly one src/boards/<board>/).
#include <Arduino.h>

#include "app.h"

void setup() { app::run(); }

void loop() {}  // not reached: run() ends in deep sleep or a restart
