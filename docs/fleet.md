# Display tools

Open **Devices** for the floor plan, display groups and Screen Doctor.

## Floor plan

Select **Place display**, then tap the plan, choose a room, or drag the numbered
marker. Arrow keys move a focused marker in small steps. **Edit room names**
labels the six rooms in the schematic. **Save floor plan** keeps the layout on
this hub. Other browsers can open the same layout. Choose **Unplaced** to
remove a marker while keeping the display. Main output, physical displays,
virtual displays and browser dashboards can all appear on the map.

![Five displays placed on the floor plan with the Studio display selected](images/floor-plan.png)

Moving a marker leaves its group and settings unchanged. To change the group,
use **Display groups**.

## Display groups

Use **Edit membership** to select a physical or virtual display. Type or choose
a room name and **Save membership**. Repeat for other members. A display has
one group. Clear the name to leave it. **Whole house** covers all independent
physical and virtual displays, including ungrouped displays. Main output and
browser dashboards have separate controls.

Choose the group, then change its content, brightness, or both. Pick an app,
a shared playlist or the main schedule. **Keep current assignments** lets you
adjust brightness without removing weekly rules. A fixed brightness of zero
can make the screen appear off. Screens without brightness control ignore
brightness changes.

**Save preset** stores these choices and the group name without applying them.
Keep up to 20 presets. **Load preset** uses the current members of that group.
**Review group changes** lists the affected displays before you apply the
change. Changing content replaces their assignments, including weekly rules.
Per-app settings stay intact. A changed membership, assignment or brightness
setting stops the update. Review again to use the latest values. Offline and
sleeping displays receive changes on their next connection.

## Screen Doctor

Choose a display to see relevant readings and recovery steps. A sleeping
e-paper display can be healthy. Allow its scheduled wake before intervening.
An offline display has exceeded the hub's check-in window. Check its power,
Wi-Fi and the hub address. For a revoked display, pair it again and use
**Replaces** to keep its settings. The signal warning uses the same one-bar
threshold as Devices. The battery warning appears at 15% or less unless the
device reports charging.

The chart shows cumulative frames sent to a physical display or rendered for
a virtual display. A sent frame does not confirm what appeared on the glass.
A static image can keep the count flat. Counts can reset after a restart.
Virtual displays have no Wi-Fi measurements. For main output, Screen Doctor
reads the local LED driver status when available. Browser dashboards have no
device telemetry.

The hub samples physical and virtual displays every five minutes, even with
the page closed. **Performance history** shows up to 36 saved checks and a
current reading. **Check again** refreshes the view without writing extra
samples. History records time, connection state, frame count and the latest
reported Wi-Fi strength when online. Times use your browser's time zone.

The layout, presets and sampled history live in this hub's local app storage
and are outside settings backups. Membership and applied assignments are
display settings and are included in backups.

## PixelHub Wrapped

Select **Main display → Overview → PixelHub Wrapped → Start my recap**. Recording is optional and starts with the current readings. Each check counts the app on the main display and the apps reported for physical and virtual displays. Four screens showing Clock add four counts. The hub checks every five minutes. Counts describe samples and cannot establish exact viewing time.

Wrapped reads the running shared Aircraft, UK rail and Weather apps without starting a feed. Only live readings fetched within 30 minutes count. Each aircraft hex address or train service ID counts once per local day, up to 600 combined. The recap flags days when this limit affected the total. Temperatures use degrees Celsius. Missing observations show `--`.

The year picker shows up to five recorded years. **Pause recording** keeps the figures. **Erase history** removes every year and stops collection. This history stays in local app storage outside settings backups.
