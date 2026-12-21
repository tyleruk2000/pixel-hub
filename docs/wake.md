# Wake-on-LAN

Select a screen at the top of PixelHub and open **Applications → Wake-on-LAN**.
Choose that display's own settings to give it a different computer from the
shared default. Use a recognisable device name. Start with **Simulated** to
see the display and try **Send wake request** without sending traffic.

![SIM · Computer ready for a simulated Wake-on-LAN request](images/apps/wake.png)

For a real request, enable Wake-on-LAN in the target computer's firmware and
network adapter settings. Select **Local**, enter the wired adapter's MAC
address, save and enable the app. Press **Send wake request** in PixelHub.
The hub must be on the same broadcast network as the target. Routers, virtual
machines, containers and Wi-Fi bridges may block broadcasts. Avoid port
forwarding and keep management on a trusted network.

**SENT** records the last request in UTC for this running app. It only
confirms that the local socket accepted the packet. Power stays **--** since
the app never probes the computer. Check the computer directly. A simulated
request is marked **SIM**. Saving a configuration, previewing a display,
restarting and rotating apps never send. MQTT commands, dashboard controls
and display gestures cannot initiate requests. Wait ten seconds between
attempts. The management API can send a request, so anyone who can reach
the password-free hub can operate this control.

[Packet format and limits](data-sources.md#wake-on-lan)
