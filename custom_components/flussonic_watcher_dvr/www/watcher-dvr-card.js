const DOMAIN = "flussonic_watcher_dvr";
const PREVIEW_CONCURRENCY = 3;
const SNAPSHOT_CONCURRENCY = 6;
const MESSAGES = {
  camera: ["Camera", "Камера"],
  cameras: ["Cameras", "Камеры"],
  allCameras: ["All cameras", "Все камеры"],
  quality: ["Archive quality", "Качество архива"],
  auto: ["Auto", "Авто"],
  live: ["Live", "Эфир"],
  date: ["Archive date", "Дата архива"],
  time: ["Archive time", "Время архива"],
  watch: ["Play recording", "Смотреть запись"],
  prevDay: ["Previous day", "Предыдущий день"],
  nextDay: ["Next day", "Следующий день"],
  today: ["Today", "Сегодня"],
  zoom: ["Timeline zoom", "Масштаб шкалы"],
  hours: ["h", "ч"],
  seconds: ["s", "с"],
  panLeft: ["Earlier on the timeline", "Раньше по шкале"],
  panRight: ["Later on the timeline", "Позже по шкале"],
  timeline: ["Archive timeline", "Шкала архива"],
  recording: ["Recording", "Запись"],
  events: ["Events", "События"],
  speed: ["Playback speed", "Скорость воспроизведения"],
  moreEvents: ["More events", "Ещё события"],
  loading: ["Loading…", "Загрузка…"],
  previewError: ["Preview unavailable", "Превью недоступно"],
  playbackError: [
    "Playback failed. Try opening the recording again.",
    "Ошибка воспроизведения. Попробуйте открыть запись повторно.",
  ],
  ended: [
    "End of clip. Select another point on the timeline.",
    "Конец фрагмента. Выберите другой момент на шкале.",
  ],
  loadCameras: ["Loading cameras…", "Загрузка камер…"],
  cameraError: ["Could not load cameras", "Не удалось загрузить камеры"],
  liveError: [
    "Live video unavailable. Check go2rtc and AlexxIT/WebRTC Camera.",
    "Эфир недоступен. Проверьте go2rtc и AlexxIT/WebRTC Camera.",
  ],
  loadingArchive: ["Loading archive…", "Загрузка архива…"],
  eventsWarning: ["Events unavailable", "События недоступны"],
  eventLimit: [
    "Only the first 100 events are available.",
    "Доступны только первые 100 событий.",
  ],
  noRecordingDay: ["No recordings for this day.", "За этот день нет записей."],
  timelineError: [
    "Could not load the timeline",
    "Не удалось загрузить шкалу архива",
  ],
  chooseDateTime: ["Select a date and time", "Выберите дату и время"],
  noRecordingTime: [
    "No recording at the selected time",
    "На выбранный момент нет записи",
  ],
  opening: ["Opening recording…", "Открытие записи…"],
  pressPlay: [
    "Press play to start the video",
    "Нажмите кнопку воспроизведения",
  ],
  unsupported: [
    "This browser does not support HLS/MSE",
    "Браузер не поддерживает HLS/MSE",
  ],
  hlsError: [
    "HLS playback failed. Try opening the recording again.",
    "Ошибка HLS. Попробуйте открыть запись повторно.",
  ],
  archiveError: ["Could not open the recording", "Не удалось открыть запись"],
  refresh: ["Refresh", "Обновить"],
  waitSnapshot: ["Waiting for the first snapshot", "Ожидание первого снимка"],
  snapshotUpdated: ["Snapshot updated", "Снимок обновлён"],
  snapshotUnavailable: ["Snapshot unavailable", "Снимок недоступен"],
  stale: ["Out of date", "Не обновлён"],
  refreshing: ["Refreshing snapshots…", "Обновление снимков…"],
  refreshError: ["Could not refresh cameras", "Не удалось обновить камеры"],
  snapshotError: ["Could not load the snapshot", "Не удалось загрузить снимок"],
  snapshots: ["Snapshots", "Снимки"],
  refreshEvery: ["every", "раз в"],
  accessDenied: ["DVR access denied", "Доступ к архиву запрещён"],
  notReady: ["Configure Flussonic Watcher", "Настройте Flussonic Watcher"],
  configureGo2rtc: [
    "Configure the go2rtc URL in integration options",
    "Укажите URL go2rtc в настройках интеграции",
  ],
  archiveAge: [
    "Select a time at least 5 seconds ago",
    "Выберите момент хотя бы на 5 секунд раньше текущего",
  ],
  selectDay: ["Select one day", "Выберите один день"],
};
const language = (hass) =>
  /^ru(?:-|$)/i.test(hass?.locale?.language || hass?.language || "")
    ? "ru"
    : "en";
const translate = (lang, key) => MESSAGES[key][lang === "ru" ? 1 : 0];
const localize = (root, lang) => {
  for (const element of root.querySelectorAll("[data-text]"))
    element.textContent = element.dataset.text
      ? translate(lang, element.dataset.text)
      : "";
  for (const element of root.querySelectorAll("[data-label]"))
    element.setAttribute("aria-label", translate(lang, element.dataset.label));
  for (const element of root.querySelectorAll("[data-title]"))
    element.title = translate(lang, element.dataset.title);
};

function errorKey(error, fallback) {
  if (error?.code === "unauthorized") return "accessDenied";
  if (error?.code === "not_ready") return "notReady";
  if (error?.code === "invalid_range")
    return fallback === "archiveError" ? "archiveAge" : "selectDay";
  if (error?.message === "Configure go2rtc URL in integration options")
    return "configureGo2rtc";
  return fallback;
}

const pad = (n) => String(n).padStart(2, "0");
const dateString = (d) =>
  `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const timeString = (d) =>
  `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;

function loadPreviews(items, active, load, concurrency = PREVIEW_CONCURRENCY) {
  let next = 0;
  return Promise.all(
    Array.from({ length: Math.min(concurrency, items.length) }, async () => {
      while (active() && next < items.length) await load(items[next++]);
    }),
  );
}

class WatcherDvrCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._request = 0;
    this._timelineRequest = 0;
    this._ranges = [];
    this._events = [];
    this._zoom = 24;
    this._previewUrls = new Map();
    this._hoverEpoch = 0;
    this._hoverInFlight = 0;
    this._galleryEpoch = 0;
    this._galleryFrames = new Map();
  }
  setConfig(config) {
    this.config = config;
    if (!this._built) this.build();
  }
  set hass(hass) {
    this._hass = hass;
    if (this._built && this.lang !== language(hass)) this.updateLanguage();
    if (this._liveCard) this._liveCard.hass = hass;
    if (this.isConnected && this._built && !this._loading && !this._loaded)
      this.init();
  }
  getCardSize() {
    return 8;
  }
  connectedCallback() {
    if (this._hass && this._built && !this._loaded && !this._loading)
      this.init();
  }
  disconnectedCallback() {
    this._request++;
    this._timelineRequest++;
    this.clearHover();
    this.clearGallery();
    this._galleryFrames.clear();
    this.stop();
    this.hideLive();
    this._loaded = false;
  }
  $(id) {
    return this.shadowRoot.getElementById(id);
  }
  ws(action, data = {}) {
    return this._hass.callWS({ type: `${DOMAIN}/${action}`, ...data });
  }
  updateLanguage() {
    this.lang = language(this._hass);
    this.$("card").lang = this.lang;
    localize(this.shadowRoot, this.lang);
    this.$("title").textContent =
      this.config.title || translate(this.lang, "camera");
    this.updateDateDisplay();
    const hours = translate(this.lang, "hours");
    for (const option of this.$("zoom").options)
      option.textContent = `${option.value} ${hours}`;
    const seconds = translate(this.lang, "seconds");
    this.$("back").textContent = `−30 ${seconds}`;
    this.$("forward").textContent = `+30 ${seconds}`;
  }
  updateDateDisplay() {
    const value = this.$("date").value;
    const date = new Date(value + "T12:00:00");
    this.$("dateDisplay").textContent = value
      ? date.toLocaleDateString(this.lang === "ru" ? "ru-RU" : "en-US")
      : "—";
  }
  status(key, details = "") {
    const status = this.$("status");
    status.dataset.text = key;
    status.textContent = key ? translate(this.lang, key) : "";
    status.title = details;
  }
  build() {
    this.shadowRoot.innerHTML = `<style>
      :host {display:block;color:var(--primary-text-color)}
      ha-card {display:block;padding:10px;box-sizing:border-box}
      h2 {font-size:17px;margin:0;font-weight:500;flex:1;overflow-wrap:anywhere}
      .row,.group {display:flex;align-items:center;gap:6px;flex-wrap:wrap}
      .toolbar {margin-bottom:8px}
      .controls {margin:8px 0}
      .group {margin:0}
      #windowControls,#playbackControls {margin-inline-start:4px}
      .row>* {min-width:0}
      select,input,button {box-sizing:border-box;background:var(--card-background-color,#fff);color:inherit;border:1px solid var(--divider-color,#aaa);border-radius:6px;padding:4px 8px;min-height:34px;font:inherit;font-size:13px;max-width:100%}
      button {cursor:pointer}
      button:disabled {opacity:.45;cursor:default}
      button[aria-pressed="true"] {color:var(--primary-color);border-color:currentColor}
      #camera {flex:1}
      #time {width:86px;font-variant-numeric:tabular-nums}
      .dateField {display:inline-grid;align-items:center}
      .dateField>* {grid-area:1/1}
      #dateDisplay {padding:0 27px 0 8px;font-size:13px;pointer-events:none;z-index:1}
      #date:not(:focus-visible) {color:transparent}
      #dateDisplay:has(+ #date:focus-visible) {visibility:hidden}
      [hidden] {display:none!important}
      video {display:block;width:100%;aspect-ratio:16/9;background:#101318;border-radius:6px;object-fit:contain}
      #timelineWrap {position:relative}
      #timeline {position:relative;height:26px;background:var(--divider-color,#777);border-radius:6px;overflow:hidden;cursor:pointer;touch-action:manipulation}
      .range,.episode,.cursor {position:absolute;pointer-events:none}
      .range {top:0;height:100%;background:#238a69}
      .episode {top:3px;height:7px;background:#f2a74e;min-width:2px}
      .cursor {top:0;height:100%;width:2px;background:#fff;box-shadow:0 0 2px #000}
      .ticks {display:flex;justify-content:space-between;font-size:11px;color:var(--secondary-text-color);margin:3px 0}
      .secondary {font-size:12px;color:var(--secondary-text-color);overflow-wrap:anywhere}
      .notice {padding:6px 0}
      #hoverPreview {position:absolute;bottom:calc(100% + 8px);z-index:5;width:min(240px,85vw);box-sizing:border-box;pointer-events:none;background:var(--card-background-color,#222);border:1px solid var(--divider-color,#999);border-radius:8px;overflow:hidden;box-shadow:0 4px 14px #0005}
      #hoverTime {padding:5px 8px;font-size:12px}
      .previewFrame {position:relative;display:grid;place-items:center;aspect-ratio:16/9;background:#171c22;overflow:hidden;color:#bcc5ce;font-size:11px;text-align:center}
      .previewFrame video,.previewFrame canvas {position:absolute;inset:0;width:100%;height:100%;object-fit:contain;pointer-events:none;border-radius:0}
      .previewFrame span {padding:5px}
      #events {display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,140px),1fr));gap:6px;margin:6px 0}
      #events button {padding:0;overflow:hidden;font-size:12px;text-align:left;min-width:0}
      #events .eventTime {display:block;padding:4px 6px;overflow-wrap:anywhere}
      #events .previewFrame [data-text="loading"] {font-size:0;width:9px;height:9px;padding:0;border:2px solid #bcc5ce66;border-top-color:#bcc5ce;border-radius:50%}
      #eventsMore {margin:4px 0}
      summary {cursor:pointer;width:fit-content;padding:4px 0}
      .legend {font-size:12px;display:flex;gap:3px 10px;flex-wrap:wrap;margin:5px 0}
      .key {display:inline-block;width:8px;height:8px;border-radius:2px;margin-inline-end:4px}
      #position {font-variant-numeric:tabular-nums}
      #position:empty {display:none}
      @media(max-width:450px) {
        #events {grid-template-columns:repeat(2,minmax(0,1fr))}
      }
    </style>
    <ha-card id="card">
      <div class="row toolbar">
        <button id="allCameras" hidden data-label="allCameras" data-title="allCameras">←</button>
        <h2 id="title"></h2>
        <select id="camera" data-label="camera"></select>
        <div class="group">
          <button id="liveButton" data-text="live" aria-pressed="false"></button>
          <select id="quality" data-label="quality" data-title="quality">
            <option value="auto" data-text="auto"></option><option value="v1">HD</option><option value="v2">SD</option>
          </select>
        </div>
      </div>
      <div id="live"></div>
      <video id="video" hidden controls playsinline muted preload="metadata"></video>
      <div class="row controls">
        <div class="group">
          <button id="prev" data-label="prevDay" data-title="prevDay">‹</button>
          <span class="dateField"><span id="dateDisplay" aria-hidden="true"></span><input id="date" type="date" data-label="date"></span>
          <button id="next" data-label="nextDay" data-title="nextDay">›</button>
          <button id="latest" data-text="today"></button>
        </div>
        <form class="group" id="archiveForm">
          <input id="time" type="text" placeholder="00:00:00" data-label="time" size="8">
          <button id="play" data-text="watch"></button>
        </form>
        <div class="group" id="windowControls">
          <button id="left" data-label="panLeft" data-title="panLeft">←</button>
          <select id="zoom" data-label="zoom" data-title="zoom">
            <option value="24"></option><option value="6"></option><option value="1"></option>
          </select>
          <button id="right" data-label="panRight" data-title="panRight">→</button>
        </div>
        <div class="group" id="playbackControls" hidden>
          <button id="back"></button><button id="forward"></button>
          <select id="speed" data-label="speed" data-title="speed">
            <option value="0.5">0.5×</option><option value="1" selected>1×</option><option value="2">2×</option><option value="4">4×</option>
          </select>
        </div>
      </div>
      <div id="timelineWrap">
        <div id="timeline" role="slider" tabindex="0" data-label="timeline"></div>
        <div id="hoverPreview" hidden><div id="hoverFrame" class="previewFrame"></div><div id="hoverTime"></div></div>
      </div>
      <div id="ticks" class="ticks"></div>
      <div class="legend">
        <span><i class="key" style="background:#238a69"></i><span data-text="recording"></span></span>
        <span><i class="key" style="background:#f2a74e"></i><span data-text="events"></span></span>
        <span id="position"></span>
      </div>
      <div id="status" role="status" class="secondary"></div>
      <details id="eventDetails">
        <summary data-text="events"></summary>
        <div id="events"></div><button id="eventsMore" hidden data-text="moreEvents"></button>
        <div id="eventNote" class="secondary"></div>
      </details>
    </ha-card>`;
    this.$("camera").hidden = Boolean(this.config.camera);
    this.$("title").hidden = !this.config.title && !this.config.camera;
    this.$("allCameras").hidden = !this.onBack;
    this.$("allCameras").onclick = () => this.onBack();
    const d = new Date(Date.now() - 120000);
    this.$("date").value = dateString(d);
    this.$("time").value = timeString(d);
    this.$("camera").onchange = () => {
      this.showLive();
      this.refreshTimeline();
    };
    this.$("date").onchange = () => {
      this.stop();
      this.refreshTimeline();
    };
    this.$("prev").onclick = () => this.day(-1);
    this.$("next").onclick = () => this.day(1);
    this.$("latest").onclick = () => {
      const d = new Date(Date.now() - 120000);
      this.$("date").value = dateString(d);
      this.$("time").value = timeString(d);
      this.stop();
      this.refreshTimeline();
    };
    this.$("archiveForm").onsubmit = (event) => {
      event.preventDefault();
      this.play(this.selectedTime());
    };
    this.$("liveButton").onclick = () => {
      if (!this._liveCard) this.showLive();
    };
    this.$("quality").onchange = () => {
      if (this._session) this.play(this.currentTime());
    };
    this.$("zoom").onchange = () => {
      this._zoom = Number(this.$("zoom").value);
      const t = this.selectedTime();
      if (Number.isFinite(t)) this.centerWindow(t);
      this.renderTimeline();
    };
    this.$("left").onclick = () => this.pan(-1);
    this.$("right").onclick = () => this.pan(1);
    this.$("back").onclick = () => this.seek(-30);
    this.$("forward").onclick = () => this.seek(30);
    this.$("speed").onchange = () => {
      this.$("video").playbackRate = Number(this.$("speed").value);
    };
    this.$("timeline").onclick = (e) => {
      const box = e.currentTarget.getBoundingClientRect();
      const [a, b] = this.window();
      const t = Math.floor(
        a +
          (b - a) *
            Math.max(0, Math.min(1, (e.clientX - box.left) / box.width)),
      );
      this.choose(t);
    };
    this.$("timeline").onpointermove = (e) => {
      if (e.pointerType === "mouse" || e.pointerType === "pen") this.hover(e);
    };
    this.$("timeline").onpointerleave = () => this.clearHover();
    this.$("eventDetails").ontoggle = () => {
      if (this.$("eventDetails").open) this.renderGallery();
      else this.clearGallery();
    };
    this.$("eventsMore").onclick = () => this.addGalleryPage();
    this.$("timeline").onkeydown = (e) => {
      if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
        e.preventDefault();
        this.choose(this.selectedTime() + (e.key === "ArrowLeft" ? -60 : 60));
      }
    };
    this.$("time").onchange = () => {
      const t = this.selectedTime();
      if (!Number.isFinite(t)) return;
      this.$("time").value = timeString(new Date(t * 1000));
      this.centerWindow(t);
      this.renderTimeline();
    };
    const video = this.$("video");
    video.ontimeupdate = () => {
      if (this._session) {
        this.$("position").textContent = timeString(
          new Date(this.currentTime() * 1000),
        );
        this.drawCursor();
      }
    };
    video.onerror = () => {
      if (this._session) this.status("playbackError");
    };
    video.onended = () => {
      if (this._session) this.status("ended");
    };
    this._built = true;
    this.updateLanguage();
  }
  async init() {
    this._loading = true;
    try {
      const list = await this.ws("cameras");
      if (!this.isConnected) return;
      const sel = this.$("camera");
      sel.replaceChildren();
      for (const s of list) {
        const opt = document.createElement("option");
        opt.value = s.name;
        opt.textContent = s.title;
        sel.append(opt);
      }
      if (this.config.camera && list.some((x) => x.name === this.config.camera))
        sel.value = this.config.camera;
      this._loaded = true;
      this.showLive();
      await this.refreshTimeline();
    } catch (e) {
      this.status(errorKey(e, "cameraError"), e.message);
    } finally {
      this._loading = false;
    }
  }
  hideLive() {
    this._liveRequest = (this._liveRequest || 0) + 1;
    this._liveCard = null;
    this.$("live")?.replaceChildren();
  }
  async showLive() {
    if (!this.$("video").hidden) this.status("");
    this.stop();
    this.hideLive();
    this.$("video").hidden = true;
    this.$("live").hidden = false;
    this.$("liveButton").setAttribute("aria-pressed", "true");
    this.$("playbackControls").hidden = true;
    const request = this._liveRequest;
    try {
      const { alias } = await this.ws("live", {
        camera: this.$("camera").value,
      });
      if (request !== this._liveRequest || !this.isConnected) return;
      const helpers = await window.loadCardHelpers();
      if (request !== this._liveRequest || !this.isConnected) return;
      const live = helpers.createCardElement({
        type: "custom:webrtc-camera",
        url: alias,
        mode: "mse,hls",
        media: "video",
        muted: true,
        background: false,
        ui: true,
      });
      this._liveCard = live;
      live.hass = this._hass;
      this.$("live").replaceChildren(live);
    } catch (e) {
      if (request === this._liveRequest) {
        const live = this.$("live");
        const message = document.createElement("div");
        message.className = "secondary notice";
        message.dataset.text = errorKey(e, "liveError");
        message.textContent = translate(this.lang, message.dataset.text);
        message.title = e.message || "";
        live.replaceChildren(message);
      }
    }
  }
  bounds() {
    const d = new Date(this.$("date").value + "T00:00:00");
    const end = new Date(d);
    end.setDate(end.getDate() + 1);
    return [d.getTime() / 1000, end.getTime() / 1000];
  }
  selectedTime() {
    const time = this.$("time").value.trim();
    const parts = /^(\d{1,2}):(\d{2})(?::(\d{2}))?$/.exec(time);
    if (!parts) return NaN;
    const [, hours, minutes, seconds = "00"] = parts;
    if (Number(hours) > 23) return NaN;
    const date = new Date(
      `${this.$("date").value}T${pad(hours)}:${minutes}:${seconds}`,
    );
    return Math.floor(date.getTime() / 1000);
  }
  currentTime() {
    return this._session
      ? Math.floor(this._base + this.$("video").currentTime)
      : this.selectedTime();
  }
  day(delta) {
    const d = new Date(this.$("date").value + "T12:00:00");
    d.setDate(d.getDate() + delta);
    this.$("date").value = dateString(d);
    this.stop();
    this.refreshTimeline();
  }
  window() {
    const [a, b] = this.bounds();
    const width = Math.min(b - a, this._zoom * 3600);
    const start = Math.max(a, Math.min(b - width, this._windowStart ?? a));
    return [start, start + width];
  }
  centerWindow(t) {
    this._windowStart = t - this._zoom * 1800;
  }
  pan(dir) {
    const [a, b] = this.window();
    this._windowStart = a + dir * (b - a);
    this.renderTimeline();
  }
  async refreshTimeline() {
    const id = ++this._timelineRequest;
    this.clearHover();
    this.clearGallery();
    this._galleryFrames.clear();
    this._ranges = [];
    this._events = [];
    this._windowStart = undefined;
    this.renderTimeline();
    this.updateDateDisplay();
    const note = this.$("eventNote");
    delete note.dataset.text;
    note.textContent = "";
    this.status("loadingArchive");
    try {
      const [start, end] = this.bounds();
      const result = await this.ws("timeline", {
        camera: this.$("camera").value,
        start,
        end,
      });
      if (id !== this._timelineRequest) return;
      this._ranges = result.ranges;
      this._events = result.events;
      this.renderTimeline();
      if (this.$("eventDetails").open) this.renderGallery();
      const noteKey = result.warning
        ? "eventsWarning"
        : result.events_truncated
          ? "eventLimit"
          : "";
      note.dataset.text = noteKey;
      note.textContent = noteKey ? translate(this.lang, noteKey) : "";
      this.status(this._ranges.length ? "" : "noRecordingDay");
    } catch (e) {
      if (id === this._timelineRequest)
        this.status(errorKey(e, "timelineError"), e.message);
    }
  }
  renderTimeline() {
    this.clearHover();
    const line = this.$("timeline");
    line.replaceChildren();
    const [a, b] = this.window();
    const [dayStart, dayEnd] = this.bounds();
    this.$("left").disabled = !(a > dayStart);
    this.$("right").disabled = !(b < dayEnd);
    if (!Number.isFinite(a) || b <= a) return;
    const mark = (start, end, cls) => {
      const l = Math.max(a, start),
        r = Math.min(b, end);
      if (r <= l) return;
      const div = document.createElement("div");
      div.className = cls;
      div.style.left = ((l - a) / (b - a)) * 100 + "%";
      div.style.width = ((r - l) / (b - a)) * 100 + "%";
      line.append(div);
    };
    for (const r of this._ranges) mark(r.from, r.from + r.duration, "range");
    for (const e of this._events)
      mark(e.from, Math.max(e.from + 1, e.to), "episode");
    const cursor = document.createElement("div");
    cursor.className = "cursor";
    cursor.id = "cursor";
    line.append(cursor);
    const ticks = this.$("ticks");
    ticks.replaceChildren();
    for (let i = 0; i < 5; i++) {
      const span = document.createElement("span");
      span.textContent = timeString(
        new Date((a + ((b - a) * i) / 4) * 1000),
      ).slice(0, 5);
      ticks.append(span);
    }
    this.drawCursor();
  }
  drawCursor() {
    const cursor = this.$("cursor");
    if (!cursor) return;
    const [a, b] = this.window(),
      t = this.currentTime();
    cursor.style.left = ((t - a) / (b - a)) * 100 + "%";
    cursor.hidden = !Number.isFinite(t) || t < a || t > b;
  }
  disposePreview(frame) {
    const url = this._previewUrls.get(frame);
    if (url) {
      URL.revokeObjectURL(url);
      this._previewUrls.delete(frame);
    }
    if (frame) frame.replaceChildren();
  }
  placeholder(frame, key) {
    this.disposePreview(frame);
    const span = document.createElement("span");
    span.dataset.text = key;
    span.textContent = translate(this.lang, key);
    frame.append(span);
  }
  async previewFrame(frame, t, valid, onTime) {
    const result = await this.ws("preview", {
      camera: this.$("camera").value,
      timestamp: t,
    });
    if (!valid()) return;
    const binary = atob(result.mp4),
      bytes = Uint8Array.from(binary, (c) => c.charCodeAt(0));
    const url = URL.createObjectURL(new Blob([bytes], { type: "video/mp4" }));
    const video = document.createElement("video");
    video.muted = true;
    video.playsInline = true;
    video.preload = "auto";
    video.disablePictureInPicture = true;
    video.setAttribute("aria-hidden", "true");
    try {
      await new Promise((resolve, reject) => {
        const timer = setTimeout(
          () => reject(new Error("Preview decode timed out")),
          5000,
        );
        video.onloadeddata = () => {
          clearTimeout(timer);
          resolve();
        };
        video.onerror = () => {
          clearTimeout(timer);
          reject(new Error("Preview decode failed"));
        };
        video.src = url;
      });
      if (!valid()) return;
      const canvas = document.createElement("canvas");
      canvas.width = Math.min(480, video.videoWidth);
      canvas.height = Math.round(
        (canvas.width * video.videoHeight) / video.videoWidth,
      );
      this.disposePreview(frame);
      let rendered = video;
      try {
        if (canvas.width && canvas.height) {
          canvas
            .getContext("2d")
            .drawImage(video, 0, 0, canvas.width, canvas.height);
          rendered = canvas;
        }
      } catch {
        // The browser can display the one-frame video directly.
      }
      frame.append(rendered);
      if (rendered === video) this._previewUrls.set(frame, url);
      onTime?.(result.timestamp);
      return rendered === canvas ? canvas : undefined;
    } finally {
      video.onloadeddata = null;
      video.onerror = null;
      if (this._previewUrls.get(frame) !== url) URL.revokeObjectURL(url);
    }
  }
  clearHover() {
    clearTimeout(this._hoverTimer);
    this._hoverEpoch++;
    this._hoverTarget = null;
    this._hoverPending = null;
    this._hoverHasFrame = false;
    if (this._built) {
      this.$("hoverPreview").hidden = true;
      this.$("hoverPreview").removeAttribute("aria-busy");
      this.disposePreview(this.$("hoverFrame"));
    }
  }
  hover(e) {
    const box = e.currentTarget.getBoundingClientRect();
    const [a, b] = this.window();
    if (!box.width || !Number.isFinite(a)) return;
    const x = Math.max(0, Math.min(box.width, e.clientX - box.left)),
      t = Math.floor(a + ((b - a) * x) / box.width);
    if (
      t > Date.now() / 1000 ||
      !this._ranges.some((r) => t >= r.from && t < r.from + r.duration)
    ) {
      this.clearHover();
      return;
    }
    const panel = this.$("hoverPreview");
    panel.hidden = false;
    panel.style.left =
      Math.max(
        0,
        Math.min(box.width - panel.offsetWidth, x - panel.offsetWidth / 2),
      ) + "px";
    if (this._hoverTarget === t) return;
    this._hoverTarget = t;
    const epoch = ++this._hoverEpoch;
    panel.setAttribute("aria-busy", "true");
    if (!this._hoverHasFrame) {
      this.$("hoverTime").textContent = timeString(new Date(t * 1000));
      this.placeholder(this.$("hoverFrame"), "loading");
    }
    clearTimeout(this._hoverTimer);
    this._hoverTimer = setTimeout(() => {
      this._hoverPending = { t, epoch };
      this.runHover();
    }, 180);
  }
  async runHover() {
    if (this._hoverInFlight >= 2 || !this._hoverPending) return;
    const { t, epoch } = this._hoverPending;
    this._hoverPending = null;
    if (epoch !== this._hoverEpoch) return;
    this._hoverInFlight++;
    const valid = () => this.isConnected && epoch === this._hoverEpoch;
    try {
      await this.previewFrame(this.$("hoverFrame"), t, valid, (actual) => {
        this._hoverHasFrame = true;
        this.$("hoverTime").textContent = timeString(new Date(actual * 1000));
      });
    } catch (e) {
      if (valid() && (e?.code === "unauthorized" || !this._hoverHasFrame)) {
        this._hoverHasFrame = false;
        this.placeholder(this.$("hoverFrame"), "previewError");
      }
    } finally {
      if (valid()) this.$("hoverPreview").removeAttribute("aria-busy");
      this._hoverInFlight--;
      this.runHover();
    }
  }
  clearGallery() {
    this._galleryEpoch++;
    this._galleryOffset = 0;
    if (!this._built) return;
    const container = this.$("events");
    for (const frame of container.querySelectorAll(".previewFrame"))
      this.disposePreview(frame);
    container.replaceChildren();
    this.$("eventsMore").hidden = true;
    this.$("eventsMore").disabled = false;
  }
  renderGallery() {
    this.clearGallery();
    this.addGalleryPage();
  }
  async addGalleryPage() {
    if (!this.isConnected || !this.$("eventDetails").open) return;
    const epoch = this._galleryEpoch,
      container = this.$("events"),
      more = this.$("eventsMore");
    if (more.disabled) return;
    const items = this._events.slice(
      this._galleryOffset,
      this._galleryOffset + 12,
    );
    this._galleryOffset += items.length;
    more.hidden = this._galleryOffset >= this._events.length;
    more.disabled = true;
    const jobs = [];
    for (const event of items) {
      const t = Math.floor(event.from);
      const btn = document.createElement("button");
      btn.type = "button";
      const frame = document.createElement("div");
      frame.className = "previewFrame";
      const text = document.createElement("span");
      text.className = "eventTime";
      text.textContent = timeString(new Date(event.from * 1000));
      btn.append(frame, text);
      btn.onclick = () => this.choose(t);
      container.append(btn);
      const cached = this._galleryFrames.get(t);
      if (cached) {
        const canvas = cached.canvas.cloneNode();
        canvas.getContext("2d").drawImage(cached.canvas, 0, 0);
        frame.append(canvas);
        this._galleryFrames.delete(t);
        this._galleryFrames.set(t, cached);
      } else {
        this.placeholder(frame, "loading");
      }
      if (!cached || performance.now() >= cached.expires)
        jobs.push({ frame, t });
    }
    const valid = () =>
      this.isConnected &&
      epoch === this._galleryEpoch &&
      this.$("eventDetails").open;
    try {
      await loadPreviews(jobs, valid, async ({ frame, t }) => {
        try {
          const canvas = await this.previewFrame(frame, t, valid);
          if (canvas && valid()) {
            this._galleryFrames.delete(t);
            this._galleryFrames.set(t, {
              canvas,
              expires: performance.now() + 120000,
            });
            if (this._galleryFrames.size > 32)
              this._galleryFrames.delete(
                this._galleryFrames.keys().next().value,
              );
          }
        } catch (e) {
          if (!valid()) return;
          if (e?.code === "unauthorized") {
            this._galleryFrames.clear();
            this.clearGallery();
            this.status("accessDenied", e.message);
          } else if (!frame.querySelector("canvas")) {
            this.placeholder(frame, "previewError");
          }
        }
      });
    } finally {
      if (valid()) more.disabled = false;
    }
  }
  choose(t) {
    this.clearHover();
    const d = new Date(t * 1000);
    if (dateString(d) !== this.$("date").value) return;
    this.$("time").value = timeString(d);
    this.drawCursor();
    this.play(t);
  }
  seek(delta) {
    this.choose(this.currentTime() + delta);
  }
  stop(invalidate = true) {
    if (invalidate) this._request++;
    if (this._hls) {
      this._hls.destroy();
      this._hls = null;
    }
    const v = this.$("video");
    if (v) {
      v.pause();
      v.removeAttribute("src");
      v.load();
    }
    if (this._session) {
      this.ws("close", { session: this._session }).catch(() => {});
      this._session = null;
    }
    if (this._built) {
      this.$("position").textContent = "";
      this.drawCursor();
    }
  }
  async play(t) {
    if (!Number.isFinite(t)) {
      this.status("chooseDateTime");
      return;
    }
    if (!this._ranges.some((r) => t >= r.from && t < r.from + r.duration)) {
      this.status("noRecordingTime");
      return;
    }
    this.stop();
    this.hideLive();
    this.$("live").hidden = true;
    this.$("video").hidden = false;
    this.$("liveButton").setAttribute("aria-pressed", "false");
    this.$("playbackControls").hidden = false;
    const id = this._request;
    this.status("opening");
    try {
      const result = await this.ws("play", {
        camera: this.$("camera").value,
        start: t,
        quality: this.$("quality").value,
      });
      if (id !== this._request) {
        this.ws("close", { session: result.session }).catch(() => {});
        return;
      }
      this._session = result.session;
      this._base = result.start;
      const v = this.$("video");
      const start = () => {
        if (id !== this._request) return;
        v.playbackRate = Number(this.$("speed").value);
        v.play().catch(() => {
          if (id === this._request) this.status("pressPlay");
        });
      };
      if (v.canPlayType("application/vnd.apple.mpegurl")) {
        v.addEventListener("loadedmetadata", start, { once: true });
        v.src = result.url;
      } else {
        const { default: Hls } = await import("./vendor/hls-1.6.19.mjs");
        if (id !== this._request) return;
        if (!Hls.isSupported()) {
          this.stop();
          this.status("unsupported");
          return;
        }
        const workerPath = new URL(
          "./vendor/hls-1.6.19.worker.js",
          import.meta.url,
        ).href;
        const h = (this._hls = new Hls({ maxBufferLength: 30, workerPath }));
        h.on(Hls.Events.ERROR, (_, data) => {
          if (data.fatal && id === this._request)
            this.status("hlsError", data.details);
        });
        h.on(Hls.Events.MANIFEST_PARSED, start);
        h.on(Hls.Events.LEVEL_LOADED, (_, data) => {
          const frag = data.details.fragments?.[0];
          if (frag?.programDateTime)
            this._base = frag.programDateTime / 1000 - frag.start;
        });
        h.loadSource(result.url);
        h.attachMedia(v);
      }
      this.status("");
    } catch (e) {
      if (id === this._request) {
        this.stop();
        this.status(errorKey(e, "archiveError"), e.message);
      }
    }
  }
}
if (!customElements.get("watcher-dvr-detail"))
  customElements.define("watcher-dvr-detail", WatcherDvrCard);

class WatcherOverview extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._generation = 0;
    this._tiles = new Map();
    this._images = new Map();
    this._visibility = () => {
      if (document.hidden) this.cancelRefresh();
      else if (this.isConnected && !this._detail) this.schedule(0);
    };
  }
  setConfig(config) {
    this.config = config;
    if (!this._built) this.build();
  }
  set hass(hass) {
    this._hass = hass;
    if (this._built && this.lang !== language(hass)) this.updateLanguage();
    if (this._detail) this._detail.hass = hass;
    if (this.isConnected && !this._loaded && !this._loading) this.load();
  }
  connectedCallback() {
    document.addEventListener("visibilitychange", this._visibility);
    if (this._hass && !this._loaded && !this._loading) this.load();
    else if (this._loaded && !this._detail) this.schedule(0);
  }
  disconnectedCallback() {
    document.removeEventListener("visibilitychange", this._visibility);
    this.cancelRefresh();
    this._generation++;
    this._loaded = false;
    this._loading = false;
    this._detail = null;
    this.shadowRoot.getElementById("detail")?.replaceChildren();
    if (this._built) {
      this.renderGrid([]);
      this.$("overview").hidden = false;
      this.$("detail").hidden = true;
    }
  }
  $(id) {
    return this.shadowRoot.getElementById(id);
  }
  ws(action, data = {}) {
    return this._hass.callWS({ type: `${DOMAIN}/${action}`, ...data });
  }
  getCardSize() {
    return 9;
  }
  build() {
    this.shadowRoot.innerHTML = `<style>
    :host{display:block;color:var(--primary-text-color)}[hidden]{display:none!important}ha-card{display:block;padding:10px}h2{font-size:17px;margin:0;font-weight:500}.header{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:6px}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,200px),1fr));gap:8px}.tile{display:block;text-align:left;border:1px solid var(--divider-color,#999);border-radius:10px;overflow:hidden;padding:0;background:var(--card-background-color,#fff);color:inherit;cursor:pointer;min-width:0;font:inherit}.frame{aspect-ratio:16/9;background:#161c23;position:relative;display:grid;place-items:center;overflow:hidden}.frame img{width:100%;height:100%;object-fit:contain;position:absolute;inset:0}.placeholder{color:#aab3bf;font-size:12px;padding:8px;text-align:center}.info{padding:6px}.name{font-size:13px;font-weight:600;overflow-wrap:anywhere}.meta{font-size:11px;color:var(--secondary-text-color);margin-top:3px;overflow-wrap:anywhere}.btn{border:1px solid var(--divider-color,#999);border-radius:6px;padding:4px 8px;min-height:34px;background:var(--card-background-color,#fff);color:inherit;font:inherit;cursor:pointer}.status{font-size:12px;color:var(--secondary-text-color);margin:5px 0}.stale{position:absolute;bottom:4px;right:4px;background:#20252ccc;color:white;border-radius:4px;padding:3px;font-size:10px}@media(max-width:600px){.grid{grid-template-columns:repeat(2,minmax(0,1fr));gap:6px}ha-card{padding:9px}.name{font-size:12px}}
    .liveDot{position:absolute;top:7px;left:7px;width:7px;height:7px;border-radius:50%;background:#ff4545;box-shadow:0 0 0 2px #0008}
    </style>
    <ha-card id="overview">
      <div class="header"><h2 id="title"></h2><button class="btn" id="refresh" data-text="refresh"></button></div>
      <div class="status" id="status" role="status"></div><div id="cameras" class="grid"></div>
    </ha-card>
    <div id="detail" hidden></div>`;
    this.$("refresh").onclick = () =>
      this._loaded ? this.schedule(0, { force: true }) : this.load();
    this._built = true;
    this.updateLanguage();
  }
  updateLanguage() {
    this.lang = language(this._hass);
    this.$("overview").lang = this.lang;
    localize(this.shadowRoot, this.lang);
    this.$("title").textContent =
      this.config.title || translate(this.lang, "cameras");
  }
  status(key, details = "") {
    const status = this.$("status");
    status.dataset.text = key;
    status.textContent = translate(this.lang, key);
    status.title = details;
  }
  async load() {
    if (this._loading || !this.isConnected) return;
    this._loading = true;
    const generation = ++this._generation;
    this.status("loadCameras");
    try {
      const list = await this.ws("cameras", { include_snapshots: true });
      if (generation !== this._generation || !this.isConnected) return;
      this.renderGrid(list);
      this._loaded = true;
      this.schedule(0, { reloadCameras: false });
    } catch (e) {
      if (generation === this._generation) {
        if (e?.code === "unauthorized") this.renderGrid([]);
        this.status(errorKey(e, "cameraError"), e.message);
      }
    } finally {
      if (generation === this._generation) this._loading = false;
    }
  }
  renderGrid(list) {
    const grid = this.$("cameras");
    const names = new Set(list.map(({ name }) => name));
    for (const [name, tile] of this._tiles) {
      if (names.has(name)) continue;
      tile.remove();
      this._tiles.delete(name);
      this._images.delete(name);
    }

    this._cameras = list.map(({ snapshot, ...cam }, index) => {
      let tile = this._tiles.get(cam.name);
      if (!tile) {
        tile = document.createElement("button");
        tile.className = "tile";
        tile.type = "button";
        tile.innerHTML =
          '<div class="frame"><span class="placeholder" data-text="waitSnapshot"></span><img hidden alt="" decoding="async"><span class="liveDot" hidden role="img" data-label="snapshotUpdated"></span><span class="stale" hidden data-text="stale"></span></div><div class="info"><div class="name"></div><div class="meta"></div></div>';
        localize(tile, this.lang);
        this._tiles.set(cam.name, tile);
      }
      const title = tile.querySelector(".name");
      if (title.textContent !== cam.title) title.textContent = cam.title;
      tile.onclick = () => this.open(cam);
      const position = grid.children[index];
      if (position !== tile) grid.insertBefore(tile, position ?? null);
      const previous = this._images.get(cam.name);
      if (snapshot && (!previous || snapshot.timestamp > previous.timestamp))
        this.showSnapshot(cam.name, snapshot);
      return cam;
    });
  }
  prioritizeCameras(cameras) {
    const visible = [];
    const outside = [];
    for (const cam of cameras) {
      const box = this._tiles.get(cam.name).getBoundingClientRect();
      const inViewport =
        box.bottom > 0 &&
        box.top < window.innerHeight &&
        box.right > 0 &&
        box.left < window.innerWidth;
      (inViewport ? visible : outside).push(cam);
    }
    return visible.concat(outside);
  }
  cancelRefresh() {
    clearTimeout(this._timer);
    this._refreshEpoch = (this._refreshEpoch || 0) + 1;
  }
  schedule(delay, options) {
    this.cancelRefresh();
    if (this._detail || !this.isConnected || document.hidden || !this._loaded)
      return;
    const epoch = this._refreshEpoch;
    this._timer = setTimeout(() => this.refresh(epoch, options), delay);
  }
  showSnapshot(name, result, { decoded, refreshed = false } = {}) {
    const tile = this._tiles?.get(name);
    if (!tile) return;
    let image = tile.querySelector("img");
    const previous = this._images.get(name);
    if (decoded) {
      image.replaceWith(decoded);
      image = decoded;
    } else if (result.jpeg !== previous?.jpeg) {
      image.src = "data:image/jpeg;base64," + result.jpeg;
    }
    image.hidden = false;
    tile.querySelector(".placeholder").hidden = true;
    tile.querySelector(".stale").hidden = true;
    const updated = result.timestamp !== previous?.timestamp;
    tile.querySelector(".liveDot").hidden = !(refreshed && updated);
    if (updated) {
      tile.querySelector(".meta").textContent =
        timeString(new Date(result.timestamp * 1000)).slice(0, 5);
    }
    this._images.set(name, result);
  }
  snapshotError(name, error, details) {
    const tile = this._tiles.get(name);
    tile.querySelector(".liveDot").hidden = true;
    const placeholder = tile.querySelector(".placeholder");
    const stale = tile.querySelector(".stale");
    if (this._images.has(name)) {
      stale.title = details || translate(this.lang, error);
      stale.hidden = false;
    } else {
      placeholder.dataset.text = error;
      placeholder.textContent = translate(this.lang, error);
      placeholder.title = details || placeholder.textContent;
    }
  }
  async refresh(epoch, { reloadCameras = true, force = false } = {}) {
    const active = () =>
      epoch === this._refreshEpoch &&
      this.isConnected &&
      !this._detail &&
      !document.hidden;
    if (!active()) return;
    if (this._refreshing) {
      this._timer = setTimeout(
        () => this.refresh(epoch, { reloadCameras, force }),
        500,
      );
      return;
    }
    this._refreshing = true;
    let ok = 0;
    let denied = false;
    this.status("refreshing");
    try {
      if (reloadCameras) {
        try {
          const list = await this.ws("cameras");
          if (!active()) return;
          this.renderGrid(list);
        } catch (e) {
          if (active()) {
            if (e?.code === "unauthorized") this.renderGrid([]);
            this.status(errorKey(e, "refreshError"), e.message);
          }
          return;
        }
      }
      const cameras = this._cameras;
      const current = () => !denied && active();
      await loadPreviews(
        this.prioritizeCameras(cameras),
        current,
        async ({ name }) => {
          try {
            const result = await this.ws(
              "snapshot",
              force ? { camera: name, force: true } : { camera: name },
            );
            if (!current()) return;
            let decoded;
            if (result.jpeg !== this._images.get(name)?.jpeg) {
              decoded = new Image();
              decoded.alt = "";
              decoded.src = "data:image/jpeg;base64," + result.jpeg;
              await decoded.decode();
              if (!current()) return;
            }
            this.showSnapshot(name, result, { decoded, refreshed: true });
            ok++;
          } catch (e) {
            if (!current()) return;
            if (e?.code === "unauthorized") {
              denied = true;
              this.renderGrid([]);
              this.status("accessDenied", e.message);
            } else {
              this.snapshotError(name, errorKey(e, "snapshotError"), e.message);
            }
          }
        },
        SNAPSHOT_CONCURRENCY,
      );
      if (current()) {
        const status = this.$("status");
        delete status.dataset.text;
        status.title = "";
        status.innerHTML = '<span data-text="snapshots"></span> · ';
        status.append(`${ok}/${cameras.length} · `);
        const every = document.createElement("span");
        every.dataset.text = "refreshEvery";
        status.append(every, ` ${this.interval() / 1000} `);
        const unit = document.createElement("span");
        unit.dataset.text = "seconds";
        status.append(unit);
        localize(status, this.lang);
      }
    } finally {
      this._refreshing = false;
      if (active()) this.schedule(this.interval());
    }
  }
  interval() {
    const n = Number(this.config.refresh_interval ?? 60);
    return (Number.isFinite(n) ? Math.max(30, Math.min(600, n)) : 60) * 1000;
  }
  open(cam) {
    this.cancelRefresh();
    this.$("overview").hidden = true;
    const container = this.$("detail");
    container.hidden = false;
    const detail = document.createElement("watcher-dvr-detail");
    detail.onBack = () => this.back();
    detail.setConfig({
      title: cam.title,
      camera: cam.name,
      live_alias: cam.alias,
    });
    this._detail = detail;
    detail.hass = this._hass;
    container.replaceChildren(detail);
  }
  back() {
    this.$("detail").replaceChildren();
    this._detail = null;
    this.$("detail").hidden = true;
    this.$("overview").hidden = false;
    this.schedule(0);
  }
}
if (!customElements.get("watcher-dvr-card"))
  customElements.define("watcher-dvr-card", WatcherOverview);
window.customCards = window.customCards || [];
window.customCards.push({
  type: "watcher-dvr-card",
  name: "Flussonic Watcher DVR",
  description: "Camera overview, live video and remote archive",
});
