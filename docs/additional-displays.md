# OLED and AMOLED displays

Both targets are **experimental**. They compiled and produced merged firmware
images on 2026-12-18. The pixel conversion and transfer logic passed host
tests. No physical panel was flashed or tested.

| Match the hardware first | PlatformIO environment | Display |
| --- | --- | --- |
| [LilyGO T-Display-S3 AMOLED V2.0, 1.91-inch QSPI](../hardware/catalogue/lilygo-t-display-s3-amoled.yaml) | `t-display-s3-amoled` | 240×536 portrait, RM67162, RGB565 |
| [ESP32-S3-DevKitC-1-N16R8 v1.1 and Adafruit #326 STEMMA QT](../hardware/catalogue/generic-esp32-s3-devkitc-ssd1306.yaml) | `esp32s3-ssd1306` | 128×64 landscape, SSD1306, MONO1 |

Both builds expect **16 MB quad flash and 8 MB octal PSRAM**. They run
continuously on USB power and advertise push, pull, partial updates, four
rotations and brightness control. The firmware caps delivery at 10 frames
per second. Actual rates are unknown. Neither target advertises touch,
application buttons, battery telemetry or deep sleep.

## Identify the panel

**LilyGO** has the display wired on the board. Check the marking against
[the manufacturer's V2.0 pin table](https://github.com/Xinyuan-LilyGO/LilyGo-AMOLED-Series/blob/1f2f3fb67c646e1f8c5184a1640a4f1acc27d6f4/README.MD#t-display-s3-amoled-pinout).
Use only the 1.91-inch QSPI V2.0 board. GPIO38 enables display power on
V2.0 and drives an LED on V1.0. The Plus, Lite and T4-S3 require different
drivers or wiring. Leave the optional touch controller unused.

**SSD1306** uses the [Adafruit #326 breakout](https://www.adafruit.com/product/326)
with STEMMA QT, auto-reset and the I²C jumpers in their factory configuration.
Disconnect power before wiring. Use the GPIO labels on the DevKitC header.

| DevKitC-1 v1.1 | Breakout |
| --- | --- |
| 3V3 | VIN |
| GND | GND |
| GPIO8 | SDA |
| GPIO9 | SCL |

Use a dedicated 3.3 V bus with short wires. The firmware needs a response
at exactly one of `0x3D` and `0x3C`. The address alone cannot identify the
chip. Check that the controller is SSD1306 and the resolution is 128×64.
SH1106, SPI modules and boards needing a separate reset pin are unsupported.

## Build and start

Inside `firmware/`, use the environment matching your board.

```sh
pio run -e t-display-s3-amoled
pio run -e esp32s3-ssd1306
pio test -e native -f test_oled_boards
```

The build writes `.pio/build/<environment>/<environment>.merged.bin`.
Flashing this image at **0x0** replaces the bootloader, partition table
and application. Save any factory image or settings you need before
following the [USB flashing instructions](firmware.md#flashing-over-usb)
with the matching environment. Use LilyGO's native USB port or the
DevKitC's USB-to-UART port. If necessary, hold **BOOT**, tap **RST**,
release **BOOT**, flash and tap **RST** again.

Join the `PixelHub-XXXX` network shown on the panel. Open
`http://192.168.4.1` and enter your Wi-Fi details. Supply the server URL
if discovery is unavailable. Open **Devices** in PixelHub, enter the
displayed code and name the device. Select it before adjusting brightness
or orientation. Use a modest brightness and rotate content to reduce
static image wear.

For local recovery, leave **BOOT** released as you reset the board. Press
it as soon as the firmware begins and keep holding it through panel setup.
The firmware samples BOOT for one second after initialisation. Hold for
five seconds after initialisation and release to reopen the Wi-Fi portal.
Holding for **15 seconds erases settings**. If the panel cannot initialise,
the board backs off and restarts. Check wiring and the selected environment.

## Bench checklist

1. Record the PCB revision, module marking, firmware version and chosen
   environment. Check that the first setup screen is legible on black.
2. Pair and use **Identify**. Check all four edges, orientation, the
   checker strip and the device name. Try each rotation in turn.
3. On AMOLED, check red, green and blue content for swapped channels
   and look for tears between horizontal strips. On SSD1306, check that
   white pixels light up and that small changes across eight-row page
   boundaries leave neighbouring rows intact.
4. Change brightness, including zero and recovery. Interrupt Wi-Fi,
   inspect the offline marker and confirm the live picture returns.
   Check both push and pull and verify a new frame after restart.
5. Record results against the [protocol checklist](display-protocol.md#142-device-checklist),
   including observed frame rate, free memory and any visible artefacts.
   Keep the hardware status experimental until there is a board report.
