# PixelHub on your phone

Open the hub’s management address on your trusted network. Anyone who can reach PixelHub can manage your screens. The same controls work in the browser and the installed web app.

| Set up the hub | Check the hallway | Switch to the studio |
| --- | --- | --- |
| [![Location and time zone on first run](images/phone-setup.png)](images/phone-setup.png) | [![Simulated weekday train service and the weekly schedule](images/phone-hallway.png)](images/phone-hallway.png) | [![The studio LCD preview showing Tidevale in winter](images/phone-valley.png)](images/phone-valley.png) |

These are phone-sized browser captures. The selector at the top chooses which display the controls affect.

## First run

Choose the time zone for your schedules. Leave coordinates blank, type both, or use **Use my browser location**. The browser only requests your position when you tap that button. If it cannot share your position, manual entry still works.

- **Skip for now** leaves the form unsaved.
- **Finish** saves the form and opens the hub.
- **Save & choose starter apps** saves the form and previews two daily time slots. Choose an app for 06:00–10:00 and another for 18:00–22:00. Only enabled apps that fit the main display appear among the suggestions. Sun & moon needs coordinates.

**Apply schedule** adds both rules to the main display. Displays following the main display follow the new plan too. The current default still plays between slots. **Skip schedule** keeps the saved preferences without adding rules. If the hub already has rules, edit them in **Automation**. Change location and time later in **Settings**.

## Install

Open **Overview → Install help** for a reminder. On a phone, use a trusted [HTTPS address](https.md) for the hub. The browser’s installation options vary by platform. See [MDN’s installation requirements](https://developer.mozilla.org/en-US/docs/Web/Progressive_web_apps/Guides/Making_PWAs_installable).

- On [iPhone](https://support.apple.com/guide/iphone/iph42ab2f3a7/ios), use Safari’s **Share → Add to Home Screen**. Enable **Open as Web App** if offered, then tap **Add**.
- On [Android](https://support.google.com/chrome/answer/9658361?co=GENIE.Platform%3DAndroid&hl=en), open Chrome’s menu and choose **Install**. Some versions list it under **Add to Home Screen**.

Launch PixelHub from the new icon to open Overview. You need a live connection to the hub. Management requests bypass the browser cache. PixelHub installs no service worker and queues no offline changes.

## Quick controls

Check the screen picker at the top of **Overview** before making a change.

- On the **main display**, tap an app to pin it. **All apps** expands the list. Tap **Resume schedule** to end a pin early. Brightness presets change the main level. When a brightness schedule or night level controls the display, follow the link to Automation.
- On a **physical or virtual display**, choose a single app or **Follow main**, then tap **Apply**. Existing weekly plans and playlists have links to their editors to protect them from accidental replacement. On displays that support brightness, **Auto** restores the main display’s brightness schedule. A sleeping or disconnected display picks up saved settings when it reconnects.
- **Browser screens** keep their own dashboard controls.
