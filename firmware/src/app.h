// The shared device application (pull mode): boot → settings → Wi-Fi /
// provisioning → server → pairing → wake cycle → deep sleep.
#pragma once

namespace app {

// Runs one boot/wake to the end. Never returns: deep-sleeps or restarts.
[[noreturn]] void run();

}  // namespace app
