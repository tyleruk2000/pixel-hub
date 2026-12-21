# Cross-feature release checks

18 December 2026 · ph-zh5 · application build `0d17744`. The final run uses
WNT in the rail test fixtures and includes shared credential guidance in
both display editors (ph-zh5.6 and ph-zh5.7). This suite uses temporary databases, a loopback
server, Chromium and software device clients. No owner database, account or
physical device is needed. The [owner checks](owner-verification.md) cover
the remaining differences between software and deployment.

## Ten journeys

The expected result is the assertion to repeat after changing the named area.
Paths below are relative to [tests](../tests/) or [browser tests](../frontend/e2e/).

| Journey and setup | Expected result | Observed result and evidence |
| --- | --- | --- |
| 1. Start fresh, then start with a schema 5 database containing an administrator, a time zone, a credential and paired e-paper rows. | Fresh visitors can skip preferences. Upgrades retain settings and device access without keeping the administrator password. | Passed. The original device token fetched the London config after migration. Management returned only the credential name. The obsolete setup file and admin table were gone. `test_api_session.py`, `management.spec.ts`, `landing.spec.ts`. |
| 2. Create and group virtual displays, approve a software device, select a named browser screen, then replace and remove displays. | Names, previews and changes follow selection. A replacement inherits its display settings without receiving private app configuration in the device protocol. | Passed. Repeated add links focused the form, display search and selection survived navigation, and replacement and removal assertions passed. `devices.spec.ts`, `screen-selection.spec.ts`, `devices/test_targets.py`. Hardware discovery still needs a LAN check. |
| 3. Set one panel to WNT and another to WNT and KGX. Change one clock, reset its overrides and restart. | Matching subscriptions reuse a request. Separate settings and timers stay local. | Passed. The two provider entries had one and two subscribers, then zero after removal and reset. Clock frames, settings and timer input stayed independent. `devices/test_targets.py`, `devices/test_target_actions.py`, `device-app-settings.spec.ts`. |
| 4. Plan weekday trains from 09:00 to 10:00, different weekend content and a shared playlist. Change the zone, cross midnight and overlap rules. | Times are local. A boundary takes priority over rotation. Disabled apps and conflicting saves are visible. | Passed. The Hallway preview showed simulated WNT at 09:41 on Friday with Clock next at 10:00. Weekend weather was scheduled for 10:00–12:00. Verified rotation, DST gaps and repeated times separately in `schedule-planning.spec.ts`, `devices/test_weekly.py` and `test_timetable.py`. |
| 5. Edit a multi-page dashboard, reorder portrait widgets, undo during a delayed save, then publish. Use a named screen and a second viewer. | The newest edit wins, starting pages and rotations stay distinct, viewers receive publication and access changes. | Passed. Delayed drafts, reopen, undo, publish, named links and two simultaneous viewers passed. Stack persistence and basemap behavior have separate fixture checks. `designer-extras.spec.ts`, `dashboards.spec.ts`, `test_dashboards.py`, `test_dashboard_basemap.py`. |
| 6. Run a timer action during independent playback, announce a takeover and send simulator telemetry with a scoped token. | Only intended displays change. Expired actions cannot change scope. Playback resumes after interruption. | Passed. Private input affected its own timer, announcements followed the main schedule, and a revoked bridge token stopped ingestion. `devices/test_target_actions.py`, `devices/test_targets.py`, `test_takeovers.py`, `automation.spec.ts`, `simbridge.spec.ts`. The bridge used synthetic data. |
| 7. Exercise simulation, absent and rejected keys, stale snapshots, retry delays, provider recovery and source changes. | Missing readings stay unknown. Simulations and estimates remain labelled. Recovered providers resume normal polling. | Passed with fixtures. Found and corrected lost SIM markers in iRacing, including saved summaries. Preview connection status now reads Connected. `providers/test_manager.py`, `test_uk_rail.py`, `test_source_retention.py`, `test_iracing_app.py`, `test_music.py`, `test_meshtastic_gateway.py`. See [source evidence](data-sources.md) for separate live checks. |
| 8. Export and restore a configured hub, race a save against restore, then remove a display with a pending action. | Restore validates before applying, stale saves cannot overwrite newer state, deleted records stay deleted. | Passed. Stored keys, device tokens and link credentials were excluded. Ordinary URL and header fields can still be sensitive. Corrected the download warning. `test_trust_audit.py`, `test_backup_integrations.py`, `devices/test_targets.py`, `devices/test_target_actions.py`. |
| 9. Attempt a cross-origin write, revoke a link with a kiosk attached and reconnect a disconnected portrait viewer. | Cross-origin management writes fail. Revocation clears the connected view and denies the returning viewer. | Passed. The kiosk removed its timer, and reloading both anonymous viewers produced the access-denied screen. This cannot erase screenshots or force an offline client to change until it reconnects. `test_api_session.py`, `dashboards.spec.ts`, `test_dashboards.py`, `test_push_api.py`. |
| 10. Compare matrix, paper and colour output, run browser layouts on phone and desktop, then measure a local idle hub. | Readings, labels and navigation fit. Report measurements only for the tested machine. | Reviewed 620 native reference images and inspected all 30 changed images. Rechecked five dashboard templates and the Calm page at 390 and 1320 pixels, and management pages at 390 and 1360 pixels. See [display review](display-review.md) and [measurements](code-health.md). Pi performance and panel refresh remain open. |

## Reproduce the schedule

On a disposable hub choose **Europe/London** and enable simulation in Settings.
Leave the rail credential empty. Check that Rail Data Marketplace departures
is set to **Simulated** or follows the simulated default.
Add a virtual 792×272 e-paper screen called Hallway and two other virtual panels.
Choose Hallway, set UK rail departures to `WNT` for this display and use the
[weekly planner](automation.md#weekly-planner). Check the other displays before
and after saving. The [example overview](images/overview.png) shows simulated
destinations. The [earlier live check](data-sources.md) used a real subscription.

## Simulation and takeovers

A source set to **Simulated** can drive the screen and dashboard without
interrupting a schedule. This applies to the hub default, source overrides
and display-specific app settings. A live source in the same app can still
raise an event. For example, simulated aircraft positions do not trigger
an arrival alert, but a live airport schedule can. A simulated battery
reading cannot suppress the first genuine low-battery alert.

This distinction follows the data source. A connected simulator sending
telemetry through the live Sim Bridge still triggers flight and race events.
The bundled demonstration recordings shown in simulation do not. Standalone
replay tests can capture events without contacting the scheduler.

The offline tests in `test_app_simulation.py` exercise per-display settings
for every built-in app, source overrides, the shared UK rail configuration
and a second station on a virtual display. The airport, rail, TfL, tracked
flight and tile tests cover real and simulated event inputs using fixtures.

## Release boundary

The installer uses committed firmware and the same web code as the regular
wheel. All seven environments compiled. The signed manifest tests used
disposable keys and verified payloads, board identity and sequence numbers.
They establish offline verification only. Device-side enforcement, production
key custody, physical recovery, panel behavior and power-loss testing remain
open under ph-8gb and the [hardware checks](owner-verification.md).

## Coordination and sharing

- Tested multi-selection, dragging, alignment, capacity limits, undo, redo
  and publication feedback. A Shift-click previously toggled selection twice.
- Verified that imported dashboard copies start private with public actions
  off. Layout exchange strips private content. Group assignment reports partial
  failures so an operator can revisit the affected browser screens.
- Checked a two-panel city in Devices with an unrelated virtual display.
  The API tests cover persistence, stale assignment conflicts, mismatched
  display rejection and rollback if a display is missing during the write.
- Scoped takeover keys to the originating source. Critical escalations
  now interrupt rather than waiting behind their original countdown.

## Restart, recovery and weekly plans

- Reproduced a stale missing-key notice and a cached rejected rail key.
  With two Wandsworth Town render sizes, the regression test covers a missing
  key, HTTP 401, replacement, simulated disconnection, stale data, recovery
  and deletion. Credential changes retire provider entries that depended on
  those credential names. Unrelated cached data remains available.
- Disconnected a virtual LED before its frame acknowledgement, then reconnected
  and reopened the same hub database. Each connection received a keyframe.
  The pairing and Living city assignment survived.
- Exercised date-limited presets on an independent screen, priority explanations
  and draft previews. The server tests cover daylight saving transitions.
- Checked guided setup, existing-schedule protection, device-specific brightness
  and home-screen install metadata in Chromium. Real phone installation remains
  unverified. See [mobile setup](mobile.md).
- Loaded all four online dashboard presets in a disposable hub and created a
  private Morning platform copy. No screen assignment, link or public control
  was added. The offline tests cover failure and retry, persistence, forgotten
  addresses and refusal of invalid catalogues.
