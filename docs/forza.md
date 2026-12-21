# Forza Motorsport

The **Forza Motorsport** app reads the 2023 game's Dash telemetry. Select a
screen, open the application and set **km/h** or **mph** for that screen.
The matrix shows speed, gear and lap time. Colour adds engine speed, position,
last and best laps. E-paper shows a timing summary. The lap and gear numbers
are the raw values from the game. Missing readings show **--**.

![SIM · Forza telemetry with speed, gear and best lap](../tests/golden/forza_race_800x480.png)

## Preview without a game

Enable simulated data for the Sim Bridge in Settings. PixelHub generates a
short session labelled **SIM** followed by a break. Turn simulation off
before testing a real session. A real reading must be less than five seconds
old, even when bridge status messages continue arriving.

## Connect the gaming PC

1. Create a dedicated token under **Settings → Sim Bridge** and follow the
   [bridge setup](sim-bridge.md). Include `forza` in the simulators to watch.
   The receiver listens on the gaming PC at `127.0.0.1:5300` only.
2. In the game's **Settings → Gameplay & HUD → UDP Race Telemetry**,
   enable Data Out and select **Dash**. For direct use, set the destination
   to `127.0.0.1` and port `5300`.
3. If you use SimHub, keep the game pointed at SimHub instead. In SimHub's
   game settings add a UDP forwarding destination on the same PC at port
   `5300` if the game integration offers forwarding. The original Dash
   packets must arrive unchanged. Use one route at a time.
4. Start the bridge, drive a lap and compare speed, engine rpm, position
   and last lap with the in-game dash. Pause or return to the menu and
   confirm the screen returns to **Waiting for race**. Close the bridge
   and confirm old readings clear. Revoke the token to disconnect the PC.

This path accepts 331-byte Dash packets. Sled, other game formats, arbitrary
JSON and other SimHub games are unsupported. Anyone running software on the
gaming PC could inject a local packet. Only use a trusted PC and LAN.
Validation covers test packets and synthetic sessions. Physical devices,
SimHub forwarding and a running game still need owner verification.
