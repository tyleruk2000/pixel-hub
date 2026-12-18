# Native display review

The December 2026 review compared 620 representative reference images from
the display catalogue, including Space and Radio Activity. Contact sheets
made density and alignment differences visible across apps. The review used
nearest-neighbour enlargement for the LED grids, then checked the changed
images separately. This was a software review using fixed inputs. It does
not establish viewing distance, glare, refresh timing or contrast on hardware.

| Screen size | Images reviewed | Focus |
| --- | ---: | --- |
| 64×32 | 174 | Distinguishing adjacent numbers, status tags and abbreviated names |
| 128×64 | 201 | Reading order, table spacing and alert cards |
| 792×272 | 89 | Wide pages, one-bit maps and separation between readings |
| 800×480 | 88 | Visual hierarchy and use of space |
| 240×536 | 68 | Narrow portrait layouts and line breaks |

## Changes worth checking on a panel

- **World clocks.** The next-day marker could merge with the hour and read
  as `+108:47`. The [small matrix](../tests/golden/world_clocks_four_64x32.png)
  puts the offset beside the city. The
  [larger matrix](../tests/golden/world_clocks_four_128x64.png) leaves a gap
  before the time.
- **APRS, Meshtastic and MeshCore.** On dense maps, station names could
  cover other stations. The layout reserves every contact, the centre,
  compass and range captions before placing names. A name that will not
  fit drops out while its marker stays visible. Compare
  [wide e-paper](../tests/golden/aprs_hires_eink_792x272.png) and
  [portrait colour](../tests/golden/meshtastic_hires_colour_480x800.png).
- **Flight simulator.** Touchdown rate and peak load now have separate
  readings. The original runway pictogram is decorative and does not
  encode pitch or flight path. The illustration sits beside the readings
  in [landscape](../tests/golden/flightsim_landing_800x480_colour.png)
  and above them in [portrait](../tests/golden/flightsim_landing_240x536_colour.png).
- **iRacing.** Replays keep the SIM marker through
  [flag alerts](../tests/golden/iracing_yellow_800x480_colour.png) and
  [restored results](../tests/golden/iracing_restored_272x792_eink.png).
  A divider separates lap count from best time on
  [wide e-paper](../tests/golden/iracing_restored_792x272_eink.png).
  Saved sessions keep their own timestamp and source. Older records
  without source information retain an unknown origin.
