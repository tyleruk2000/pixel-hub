# Hardware shopping list

You do not need any hardware to use PixelHub: it runs on a laptop and shows a
virtual matrix in any browser. This page is for building the physical display.

Prices change too often to list. Links are to manufacturers where a stable
product page exists; otherwise use the search terms with your preferred
retailer. Nothing here is an affiliate link.

## Reference build: 128×64 LED matrix (320×160 mm)

| # | Part | Qty | Notes | Where to look |
|---|---|---|---|---|
| 1 | Raspberry Pi Zero 2 WH | 1 | The **WH** has the 40-pin header pre-soldered. A plain Zero 2 W needs a header soldered on. | [raspberrypi.com](https://www.raspberrypi.com/products/raspberry-pi-zero-2-w/) · search `Raspberry Pi Zero 2 WH` |
| 2 | Adafruit RGB Matrix Bonnet | 1 | Product ID 3211. Level-shifts the Pi's GPIO for HUB75. The larger RGB Matrix HAT + RTC (ID 2345) also works. | [adafruit.com/product/3211](https://www.adafruit.com/product/3211) · search `Adafruit RGB Matrix Bonnet 3211` |
| 3 | Waveshare RGB-Matrix-P2.5-64x64 | 2 | 64×64 pixels, 2.5 mm pitch, 160×160 mm, HUB75E. Ribbon and power cables are normally included. | [Waveshare wiki](https://www.waveshare.com/wiki/RGB-Matrix-P2.5-64x64) · search `Waveshare RGB Matrix P2.5 64x64` |
| 4 | 5 V DC power supply, 8–10 A | 1 | See [Power](#power). | search `5V 10A power supply 5.5x2.1mm` or `Mean Well LRS-50-5` |
| 5 | microSD card, 16–32 GB, A1 class | 1 | A known brand; cheap cards fail early. | search `SanDisk 32GB microSD A1` |
| 6 | DC barrel jack to screw-terminal adapter (female, 5.5×2.1 mm) | 1 | Only if your supply has a barrel plug and you wire the panels directly. | search `5.5x2.1mm DC female screw terminal adapter` |
| 7 | M3 screws or M3 magnetic standoffs | 8+ | The panels have M3 threaded mounting holes. | search `M3 magnetic standoff LED panel` |

Amazon UK searches for the same parts:
[Pi Zero 2 WH](https://www.amazon.co.uk/s?k=Raspberry+Pi+Zero+2+WH) ·
[RGB Matrix Bonnet](https://www.amazon.co.uk/s?k=Adafruit+RGB+Matrix+Bonnet) ·
[P2.5 64x64 panel](https://www.amazon.co.uk/s?k=Waveshare+RGB+Matrix+P2.5+64x64) ·
[5 V 10 A supply](https://www.amazon.co.uk/s?k=5V+10A+power+supply+5.5x2.1mm) ·
[microSD](https://www.amazon.co.uk/s?k=SanDisk+32GB+microSD+A1)

Specialist UK retailers that usually stock the Pi, bonnet and panels:
[The Pi Hut](https://thepihut.com/search?q=rgb+matrix),
[Pimoroni](https://shop.pimoroni.com/search?q=rgb%20matrix). Elsewhere:
[Adafruit](https://www.adafruit.com/search?q=rgb+matrix),
[Waveshare](https://www.waveshare.com/catalogsearch/result/?q=RGB-Matrix-P2.5-64x64).

### Optional

| Part | Why | Search terms |
|---|---|---|
| Opal or smoked acrylic sheet, 3 mm, 320×160 mm | A diffuser a few millimetres in front of the LEDs softens the pixels and improves contrast | `opal acrylic sheet 3mm cut to size`, `black LED diffuser acrylic` |
| Frame or case | 3D-printed or a deep picture frame | `64x64 P2.5 LED matrix frame STL`, `deep box frame 32x16cm` |
| Soldering iron and solder | Needed for the address-E pad (below); also for the optional flicker mod | `soldering iron kit` |
| RTL-SDR dongle and 1090 MHz antenna | Receive aircraft directly, with no internet (aircraft app) | `RTL-SDR Blog V4`, `1090MHz ADS-B antenna` |
| Raspberry Pi 4 or 5 | For driving an HDMI monitor or touchscreen in kiosk mode | `Raspberry Pi 4 Model B 2GB` |

## Before you power on

**Bridge the address-E pad.** 64×64 panels use a fifth address line. On the
bonnet or HAT, bridge the centre "E" pad to the pad marked **8** with a blob of
solder (some third-party panels need **16** instead). Without it, half the
rows stay dark or mirrored.

**Optional flicker mod.** Soldering a wire between GPIO4 and GPIO18 on the
bonnet enables the `adafruit-hat-pwm` hardware mapping, which reduces flicker.
PixelHub works without it using `adafruit-hat`.

**Disable on-board audio.** With the flicker mod (`adafruit-hat-pwm`) or direct
wiring, the matrix library uses the Pi's PWM pulse generator and will not start
while the `snd_bcm2835` sound module is loaded; upstream recommends turning
on-board audio off in every case. The PixelHub installer offers to do it
(`--disable-audio`). See [raspberry-pi.md](raspberry-pi.md) for the install.

## Power

Each 64×64 panel can draw about 4 A at 5 V with every pixel at full white, so
budget 8–10 A for two panels. Typical PixelHub screens are mostly black and
draw far less, but size the supply for the worst case.

- Do **not** power panels from the Pi's USB port or its 5 V pins.
- The bonnet's barrel jack is suitable for a single panel. For two panels,
  connect the supply to the panels' own power cables (red to +5 V, black to
  ground) and also to the bonnet, so everything shares one supply and ground.
- Use a supply with a recognised safety mark. Open-frame supplies such as the
  Mean Well LRS series expose mains terminals and must be enclosed.
- Check polarity before connecting. Reversed 5 V destroys panels instantly.

## Compatibility

| Board | LED matrix | HDMI / browser |
|---|---|---|
| Pi Zero 2 W | Supported (baseline); not yet verified on hardware | Too slow for a desktop browser; use another device as the display client |
| Pi 3 / Pi 4 | Supported by the driver; not yet verified with PixelHub. Pi 4 needs GPIO slowdown 3–4 | Supported ([kiosk mode](kiosk.md), not yet verified) |
| Pi 5 | Experimental — upstream driver support (RP1) is unsettled | Supported ([kiosk mode](kiosk.md), not yet verified) |

See [architecture.md](architecture.md#3-technology-compatibility-assessment)
for the detail behind this table.
