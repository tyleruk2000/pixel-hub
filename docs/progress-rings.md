# Progress rings

Select a display above **Applications → Dashboard tiles**. Choose a tile or
add a page and tile, then set **Shows as** to **Progress ring**. Select an MQTT
topic, a Home Assistant entity or a custom source. Use **Value** to extract
a numeric field such as `state` or `progress`. A bare number needs no expression.

![SIM · Two progress rings for disk and cache use](../tests/golden/tiles_ring_800x480_colour.png)

**Min** is an empty ring and **Max** is a full ring. The default range is
0 to 100. For a battery reading from 0 to 1, set Max to 1, or convert to percent
in the expression and use **Unit** `%`. Adding a unit never rescales the input.
Set **Decimals** for the displayed precision. Save and apply the change.

The arc fills clockwise from the top. With a range of 20 to 80, a measured
value of 35 fills one quarter. A value of 90 fills the entire ring and still
reads 90. Thresholds use the measured value, even outside the range. Missing
or non-numeric data shows `--` with no arc. A small matrix may omit a long
unit or show `--` if the number would lose digits. Choose fewer tiles or
decimals to give the value more room.

The editor previews the value and ring while you adjust the range. In dashboard
state the tile has `kind: "ring"`, the original numeric `value`, and a
`fraction` from 0 to 1, or null when there is no number. Use **Pushed value**
for automatic push-key level, unit and expiry handling.
