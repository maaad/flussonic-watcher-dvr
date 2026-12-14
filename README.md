# Flussonic Watcher DVR for Home Assistant

View Flussonic Watcher recordings and live camera feeds in a Lovelace card.

- **Recordings** include a daily timeline, playback from a selected time, and Auto, HD, or SD quality.
- **Previews** include a frame when you hover over the timeline and an event gallery that opens recordings.
- **Live video and snapshots** use go2rtc. Live video also requires WebRTC Camera.

This unofficial integration works with an existing Watcher archive. Add `custom:watcher-dvr-card` to your Home Assistant dashboard. The integration does not create individual `camera.*` entities.

## Screenshots

![Camera overview with snapshot times and a refresh button](docs/screenshots/camera-grid.webp)

<details>
<summary>Archive timeline, event gallery, and live view</summary>

![Archive playback controls, daily timeline with event markers, and event gallery](docs/screenshots/archive-and-events.webp)

![Live camera view with quality controls and a recording timeline](docs/screenshots/live-view.webp)

</details>

## Prerequisites

You need Home Assistant Core **2025.1.0 or later**, the HTTPS URL of the Watcher web interface, and a valid Bearer token with permission to view recordings. You can configure one Watcher account per Home Assistant instance.

## Installation

### With HACS or Marketplace

[![Open Flussonic Watcher DVR in HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=maaad&repository=flussonic-watcher-dvr&category=integration)

1. Open HACS or **Settings → Marketplace** and search for **Flussonic Watcher DVR**.
2. Open the integration, follow the prompts to install it, and restart Home Assistant.

If the integration does not appear in search, use the button above or add `https://github.com/maaad/flussonic-watcher-dvr` manually. In HACS, use **⋮ → Custom repositories** and select **Integration**. In Marketplace, use **Add from link**.

### Manually

Copy the [`custom_components/flussonic_watcher_dvr`](custom_components/flussonic_watcher_dvr/) folder into your Home Assistant installation's `custom_components` directory. On HAOS, the manifest should be at `/config/custom_components/flussonic_watcher_dvr/manifest.json`. Restart Home Assistant.

## Integration setup

After installing the integration and restarting Home Assistant, go to **Settings → Devices & services → Add integration → Flussonic Watcher DVR**. Enter the Watcher URL and paste the token without the `Bearer` prefix. The integration uses the HTTPS playback address Watcher returns for each camera, including cameras on different streamers.

By default, only Home Assistant administrators can view the cameras. If you enable shared access, all authenticated users of that Home Assistant instance can view them.

To change the Watcher URL, token, or viewing permissions, open **⋮ → Reconfigure** on the integration. Reenter the token when you change the Watcher URL.

## Lovelace card

The integration registers the dashboard module automatically when Home Assistant manages resources in the UI. Edit the dashboard and choose **Flussonic Watcher DVR**, or add a **Manual** card with this configuration.

```yaml
type: custom:watcher-dvr-card
title: Cameras
refresh_interval: 60
```

If you manage resources in YAML, add `/flussonic_watcher_dvr_static/watcher-dvr-card.js` to `lovelace.resources` with `type: module`. Append `?v=` followed by the installed version to refresh the module URL on updates. [Register custom resources in Home Assistant](https://contributors.home-assistant.io/frontend/custom-ui/resources/)

The only required card option is `type`. The card uses Russian for the Russian Home Assistant language setting and English for other languages. `refresh_interval` sets how often snapshots refresh, in seconds. It defaults to 60 and accepts values from 30 to 600.

Open a camera, select a day, and click a recorded section of the timeline. On a touchscreen, you can open recordings from the event gallery. Each request loads up to one hour of footage. The gallery shows the first page of Watcher API results, with up to 100 events per day. Browsers without native HLS support load HLS.js directly from Home Assistant.

## Live video and snapshots

1. Open **Configure** for Flussonic Watcher DVR and enter the internal go2rtc URL, such as `http://go2rtc.home:1984`. Snapshots will appear on the camera tiles.
2. To use the **Live** button, install WebRTC Camera and connect it to the same go2rtc instance. The card plays live video in MSE/HLS mode. [WebRTC Camera](https://github.com/AlexxIT/WebRTC)

If you leave the go2rtc URL blank, recordings and recording previews are still available. For live video, the integration creates in-memory streams in go2rtc and restores them after go2rtc restarts. Reserve the `watcher_` prefix for the integration. During cleanup, removing a stream also removes any entry with the same name from `go2rtc.yaml`.

To list the registered stream names, run this command from a device that can reach go2rtc. Replace the example URL with your go2rtc URL.

```sh
curl -fsS http://go2rtc.home:1984/api/streams | jq -r 'keys[] | select(startswith("watcher_"))'
```

## Updating

1. Update the integration using the same method you used to install it, then restart Home Assistant.
2. Reload the dashboard in your browser. The integration updates the module URL in UI-managed resources. If you manage resources in YAML, update the version in the URL yourself.

Existing Flussonic Watcher DVR entries switch to the playback addresses returned by Watcher automatically on update.

If the old version uses the `flussonic_watcher` domain, Home Assistant will create a separate entry for `flussonic_watcher_dvr`. Before replacing it, save the Watcher URL and Bearer token, remove the old entry in **Devices & services**, and remove the old `custom_components/flussonic_watcher/` directory. Install the new version, add the integration again, and remove the old dashboard resource that uses the retired domain. You can keep the card's YAML configuration.

If you previously used static Echo streams, first verify live playback with the new `watcher_` stream names. Then remove the old Watcher-related `camera_XX` streams from `go2rtc.yaml` and restart go2rtc. If you used `watcher.py`, `watcher_token`, and `WATCHER_URL` only for the old streams, you can remove them.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| The card does not load | Check that the integration is configured, then reload the dashboard. If resources are managed in YAML, check the resource URL and its `module` type. |
| No cameras appear | Check your Watcher permissions to view recordings, the token's expiration, and whether Watcher reports HTTPS playback addresses for the cameras. |
| The timeline appears, but video does not play | Try playing a recent recording in Auto mode. Check whether HLS.js loads and whether the browser supports the video codec. If you see HTTP 502, also check whether the streamer and archive profile are available. |
| Snapshots or live video are missing | Check whether Home Assistant can reach go2rtc. For live video, confirm that WebRTC Camera is connected to the same go2rtc instance. |
| Recordings play, but previews are blank | Check whether your Watcher provider supports MP4 previews. |

Home Assistant stores the Bearer token in its configuration and backups. The integration passes the live playback token to go2rtc, so keep the go2rtc API on your internal network. Before sharing logs, redact tokens, camera details, and temporary HLS proxy URLs. The URLs are valid for up to two hours.

## Development and releases

The integration and card code are in [`custom_components/flussonic_watcher_dvr`](custom_components/flussonic_watcher_dvr/). The [tests](tests/) use synthetic data. To test integration setup and token changes, install `homeassistant==2025.1.0` in a separate Python 3.13 environment and run these commands from the repository root.

```sh
python3 -m unittest discover -s tests -v
node --input-type=module --check < custom_components/flussonic_watcher_dvr/www/watcher-dvr-card.js
```

[GitHub Actions](.github/workflows/validate.yml) runs tests against the minimum Home Assistant Core version in [`hacs.json`](hacs.json) and the current CI pin in [`.github/requirements.txt`](.github/requirements.txt), along with hassfest and HACS checks. [Dependabot](.github/dependabot.yml) checks the CI pin and GitHub Actions for updates weekly.

Before releasing, update the [manifest version](custom_components/flussonic_watcher_dvr/manifest.json) and the [changelog](CHANGELOG.md). Publish a GitHub release with a matching tag such as `v0.5.0`. Increment `ConfigFlow.VERSION` when migrating stored configuration. [HACS versioning rules](https://hacs.xyz/docs/publish/start/#versions)

The manifest lists `maaad/flussonic-watcher-dvr` as the planned repository. If the repository changes, update `documentation`, `issue_tracker`, and `codeowners`. For HACS validation, add a repository description and topics, and enable Issues. To submit the integration to the default catalog, enable the `brands` and `license` checks in the workflow. [HACS default catalog requirements](https://hacs.xyz/docs/publish/include/)

## License

The original project code is licensed under [BSD-2-Clause](LICENSE).

The bundled [HLS.js 1.6.19](https://github.com/video-dev/hls.js/releases/tag/v1.6.19) is distributed under [Apache-2.0](custom_components/flussonic_watcher_dvr/www/vendor/Apache-2.0.txt). Its [upstream copyright notices](custom_components/flussonic_watcher_dvr/www/vendor/hls.js.LICENSE.txt) and the notices embedded in the bundle also apply.
