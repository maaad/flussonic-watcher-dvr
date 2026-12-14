# Changelog

## 0.7.2

- Stop go2rtc synchronization when Watcher rejects the saved token. Home Assistant prompts for a replacement and resumes synchronization after validating it.
- Increase the retry interval after consecutive synchronization failures and restore the usual interval after recovery.
- Lead with catalog search in the HACS and Marketplace installation instructions.

## 0.7.1

- Added README screenshots of the camera grid, live view, and archive with events.
- Enabled all HACS validation checks in GitHub Actions for the catalog submission.

## 0.7.0

- Discover each camera's HTTPS playback address from Watcher so a single setup can use multiple streamers for recordings, previews, and live video.
- Remove the streamer URL from setup and reconfiguration. Existing entries switch to discovery automatically on upgrade and keep their Watcher URL, token, and viewing permissions.
- Keep the last successful snapshot visible while loading and refresh up to six cameras at once. Show capture times and mark fresh snapshots, including after a manual refresh.
- Reuse cached event previews and keep the previous timeline frame visible until the next one is ready.

## 0.7.0-beta.3

- Manual refresh requests a new camera snapshot even just after the previous capture. The red dot also appears when two captures occur in the same second or return identical images.

## 0.7.0-beta.2

- Removed the device time zone label from the camera view.
- The camera grid shows snapshot times as `HH:MM` and marks newly refreshed snapshots with a red dot.

## 0.7.0-beta.1

- The camera grid shows the last successful snapshot while a new one loads and refreshes up to six cameras at once.
- The event gallery reuses cached previews, and the archive timeline keeps the previous frame visible until the next one is ready.

## 0.6.0

- Licensed the original project code under BSD-2-Clause and included the license with the integration.
- Included the full Apache-2.0 license alongside the bundled HLS.js files and their upstream notices.

## 0.5.2

- Declared config-entry-only setup to satisfy Home Assistant validation.
- Classified the integration under Security & safety → Cameras.

## 0.5.1

- The integration automatically registers and updates the Lovelace card resource when resources are managed through the Home Assistant UI.
- Added an icon for the integration.

## 0.5.0

- Renamed the integration directory and domain to `flussonic_watcher_dvr`. If you installed the integration under the old domain, follow the [upgrade instructions](README.md#updating).
- State, caches, and sessions belong to the Home Assistant config entry. Reloading the entry invalidates previously issued archive links.
- Added support for reconfiguring Watcher and replacing the Bearer token through the Home Assistant UI.
- Bundled HLS.js 1.6.19. The card loads it locally when native HLS playback is unavailable.
- Added Russian setup translations, HACS metadata, and GitHub Actions checks.
- The card follows the Home Assistant language setting. Cameras are shown in a single grid, and the live and archive controls take up less space.

## 0.4.0

- Added recording previews on timeline hover and an event preview gallery that opens the corresponding recordings.
- Added camera snapshots to the overview card and dynamic registration of live streams in go2rtc.
