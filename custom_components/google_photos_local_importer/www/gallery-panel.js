// Keep in sync with manifest.json; the backend serves this version to open panels.
const PANEL_VERSION = "0.9.30";

function isVersionNewer(candidate, current) {
  const parse = (version) => (
    typeof version === "string" && /^\d+\.\d+\.\d+$/.test(version)
      ? version.split(".").map(Number)
      : null
  );
  const candidateParts = parse(candidate);
  const currentParts = parse(current);
  if (!candidateParts || !currentParts) return false;
  for (let index = 0; index < candidateParts.length; index += 1) {
    if (candidateParts[index] !== currentParts[index]) {
      return candidateParts[index] > currentParts[index];
    }
  }
  return false;
}

const UI_TRANSLATIONS = {
  en: {
    title: "Google Photos",
    subtitle: "Your imported photos",
    import: "Import new photos",
    importing: "Opening Google Photos…",
    importError: "Could not start the import.",
    importPreparing: "Preparing the Google Photos picker…",
    importWaiting: "Select your photos in Google Photos and press Done. This panel will update when the import starts.",
    importListing: "Reading your selection…",
    importProgress: "Importing {current} of {total} items ({progress}%).",
    importProgressPending: "Downloading selected media… ({current}/{total} complete)",
    importFinalizing: "Finishing the import and updating your gallery…",
    importComplete: "Import complete: {imported} imported, {existing} already present, {skipped} skipped, {failed} failed.",
    importPartial: "Import finished with errors: {imported} imported, {existing} already present, {skipped} skipped, {failed} failed.",
    importErrorStatus: "The import could not be completed.",
    newPhoto: "New",
    authTitle: "Reconnect Google Photos",
    authExpired: "Your Google authorization has expired, so Home Assistant could not start the import. Reconnect your Google account in Home Assistant, then try again.",
    openIntegration: "Open Google Photos settings",
    location: "Saved in",
    delete: "Delete photo",
    confirmDelete: "Delete {photo} from Home Assistant storage? The original in Google Photos will remain untouched. This cannot be undone.",
    deleted: "Photo deleted.",
    clearLibrary: "Delete all local copies",
    clearTitle: "Delete all imported media?",
    clearDescription: "This permanently removes all imported photos and videos from Home Assistant. Originals in Google Photos are not affected. Type DELETE to confirm.",
    clearPlaceholder: "Type DELETE",
    clearConfirm: "Delete all local copies",
    cancel: "Cancel",
    cleared: "All imported media was deleted.",
    clearError: "Could not delete the imported media.",
    imageError: "This preview could not be loaded.",
    retry: "Retry",
    pickerLink: "Open Google Photos picker",
    refresh: "Refresh",
    count: "photos",
    empty: "No photos imported yet.",
    loading: "Loading photos…",
    more: "Load more",
    close: "Close",
    previous: "Previous photo",
    next: "Next photo",
    error: "Could not load photos. Try again.",
    deleteError: "Could not delete the photo.",
  },
  it: {
    title: "Google Photos",
    subtitle: "Le tue foto importate",
    import: "Importa nuove foto",
    importing: "Apertura di Google Photos…",
    importError: "Impossibile avviare l'importazione.",
    importPreparing: "Preparazione del selettore Google Photos…",
    importWaiting: "Seleziona le foto in Google Photos e premi Fine. Questo pannello si aggiornerà quando inizierà l'importazione.",
    importListing: "Lettura della selezione…",
    importProgress: "Importazione di {current} su {total} elementi ({progress}%).",
    importProgressPending: "Download in corso… ({current}/{total} completati)",
    importFinalizing: "Completamento dell'importazione e aggiornamento della galleria…",
    importComplete: "Importazione completata: {imported} importate, {existing} già presenti, {skipped} ignorate, {failed} non riuscite.",
    importPartial: "Importazione terminata con errori: {imported} importate, {existing} già presenti, {skipped} ignorate, {failed} non riuscite.",
    importErrorStatus: "Impossibile completare l'importazione.",
    newPhoto: "Nuova",
    authTitle: "Ricollega Google Photos",
    authExpired: "L'autorizzazione Google è scaduta, quindi Home Assistant non ha potuto avviare l'importazione. Ricollega il tuo account Google in Home Assistant, poi riprova.",
    openIntegration: "Apri le impostazioni di Google Photos",
    location: "Salvate in",
    delete: "Elimina foto",
    confirmDelete: "Eliminare {photo} dalla memoria di Home Assistant? L'originale in Google Photos resterà intatto. L'operazione non può essere annullata.",
    deleted: "Foto eliminata.",
    clearLibrary: "Elimina tutte le copie locali",
    clearTitle: "Eliminare tutti i contenuti importati?",
    clearDescription: "Questa operazione elimina definitivamente da Home Assistant tutte le foto e i video importati. Gli originali in Google Photos non vengono toccati. Scrivi DELETE per confermare.",
    clearPlaceholder: "Scrivi DELETE",
    clearConfirm: "Elimina tutte le copie locali",
    cancel: "Annulla",
    cleared: "Tutti i contenuti importati sono stati eliminati.",
    clearError: "Impossibile eliminare i contenuti importati.",
    imageError: "Impossibile caricare questa anteprima.",
    retry: "Riprova",
    pickerLink: "Apri il selettore di Google Photos",
    refresh: "Aggiorna",
    count: "foto",
    empty: "Non hai ancora importato foto.",
    loading: "Caricamento foto…",
    more: "Carica altre",
    close: "Chiudi",
    previous: "Foto precedente",
    next: "Foto successiva",
    error: "Impossibile caricare le foto. Riprova.",
    deleteError: "Impossibile eliminare la foto.",
  },
};

class GooglePhotosGalleryPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._items = [];
    this._offset = 0;
    this._total = 0;
    this._loading = false;
    this._error = "";
    this._selected = -1;
    this._loaded = false;
    this._imageUrls = new Map();
    this._imageRequests = new Map();
    this._failedImages = new Set();
    this._libraryPath = "";
    this._importing = false;
    this._pickerUrl = "";
    this._notice = "";
    this._clearLibraryOpen = false;
    this._clearLibraryValue = "";
    this._clearLibraryBusy = false;
    this._reauthRequired = false;
    this._versionCheckInFlight = false;
    this._versionReloadPending = false;
    this._nextVersionCheckAt = 0;
    this._importState = "idle";
    this._lastImportSnapshot = "";
    this._galleryRefreshTimer = null;
    this._galleryRefreshing = false;
    this._markNewAfterRefresh = false;
    this._preImportPaths = new Set();
    this._importAddedPaths = new Set();
    this._newPaths = new Set();
    this._newPhotoTimer = null;
  }

  set hass(hass) {
    this._hass = hass;
    if (this.isConnected && !this._loaded) this._load();
    if (this.isConnected) this._checkForVersionChange();
    this._syncImportStatus();
  }

  set narrow(narrow) {
    this._narrow = narrow;
    this._render();
  }

  connectedCallback() {
    this._render();
    if (this._hass && !this._loaded) this._load();
    this._checkForVersionChange();
    this._versionCheckTimer = window.setInterval(
      () => this._checkForVersionChange(),
      30_000,
    );
  }

  disconnectedCallback() {
    window.clearInterval(this._versionCheckTimer);
    this._stopGalleryRefresh();
    window.clearTimeout(this._newPhotoTimer);
    for (const url of this._imageUrls.values()) URL.revokeObjectURL(url);
    this._imageUrls.clear();
    this._imageRequests.clear();
  }

  async _authenticatedImage(url) {
    if (this._imageUrls.has(url)) return this._imageUrls.get(url);
    if (this._imageRequests.has(url)) return this._imageRequests.get(url);
    const request = this._hass.callWS({
      type: "auth/sign_path",
      path: url,
      expires: 300,
    }).then(({ path }) => fetch(path)).then(async (response) => {
      if (!response.ok) throw new Error(`Image request failed (${response.status})`);
      const objectUrl = URL.createObjectURL(await response.blob());
      this._imageUrls.set(url, objectUrl);
      this._failedImages.delete(url);
      return objectUrl;
    }).finally(() => this._imageRequests.delete(url));
    this._imageRequests.set(url, request);
    return request;
  }

  _loadImage(image) {
    if (!image || image.dataset.loaded || image.dataset.loading) return;
    image.dataset.loading = "true";
    this._authenticatedImage(image.dataset.authSrc).then((url) => {
      image.src = url;
      image.dataset.loaded = "true";
    }).catch(() => {
      this._failedImages.add(image.dataset.authSrc);
      this._render();
    }).finally(() => { delete image.dataset.loading; });
  }

  _observeImages() {
    const images = this.shadowRoot.querySelectorAll("img[data-auth-src]");
    if ("IntersectionObserver" in window) {
      this._imageObserver?.disconnect();
      this._imageObserver = new IntersectionObserver((entries) => {
        entries.filter((entry) => entry.isIntersecting).forEach((entry) => {
          this._imageObserver.unobserve(entry.target);
          this._loadImage(entry.target);
        });
      });
      images.forEach((image) => this._imageObserver.observe(image));
    } else {
      images.forEach((image) => this._loadImage(image));
    }
  }

  _text(key) {
    const locale = (this._hass?.language || "en")
      .toLowerCase()
      .split(/[-_]/, 1)[0];
    return UI_TRANSLATIONS[locale]?.[key] || UI_TRANSLATIONS.en[key] || key;
  }

  _isImportActive() {
    const state = this._importState;
    return ["creating_session", "waiting_for_selection", "listing", "downloading", "finalizing"].includes(state);
  }

  _syncImportStatus() {
    const status = this._hass?.states?.["sensor.google_photos_import_status"];
    const nextState = status?.state || "idle";
    const previousState = this._importState;
    const snapshot = JSON.stringify([
      nextState,
      status?.attributes?.current,
      status?.attributes?.total,
      status?.attributes?.progress,
      status?.attributes?.last_imported,
      status?.attributes?.last_already_present,
      status?.attributes?.last_skipped,
      status?.attributes?.last_failed,
    ]);
    if (nextState === previousState) {
      if (snapshot === this._lastImportSnapshot) return;
      this._lastImportSnapshot = snapshot;
      if (this.isConnected) this._render();
      return;
    }
    this._importState = nextState;
    this._lastImportSnapshot = snapshot;
    if (!this._isImportActive() && ["completed", "partial"].includes(nextState)) {
      this._stopGalleryRefresh();
      this._refreshGalleryDuringImport(this._isImportStateActive(previousState));
    } else if (this._isImportActive()) {
      if (!this._isImportStateActive(previousState)) {
        this._preImportPaths = new Set(this._items.map((item) => item.path));
        this._importAddedPaths.clear();
      }
      if (this._needsGalleryRefresh(nextState)) this._startGalleryRefresh();
      else this._stopGalleryRefresh();
    } else if (this._isImportStateActive(previousState)) {
      this._stopGalleryRefresh();
      if (["error", "cancelled", "expired", "login_required"].includes(nextState)) {
        this._refreshGalleryDuringImport(true);
      }
    }
    if (this.isConnected) this._render();
  }

  _isImportStateActive(state) {
    return ["creating_session", "waiting_for_selection", "listing", "downloading", "finalizing"].includes(state);
  }

  _needsGalleryRefresh(state) {
    return ["downloading", "finalizing"].includes(state);
  }

  _startGalleryRefresh() {
    if (!this.isConnected || this._galleryRefreshTimer !== null) return;
    this._galleryRefreshTimer = window.setInterval(
      () => this._refreshGalleryDuringImport(),
      4500,
    );
  }

  _stopGalleryRefresh() {
    if (this._galleryRefreshTimer === null) return;
    window.clearInterval(this._galleryRefreshTimer);
    this._galleryRefreshTimer = null;
  }

  async _refreshGalleryDuringImport(markNew = false) {
    if (!this._hass || !this._loaded) return;
    if (this._galleryRefreshing) {
      this._markNewAfterRefresh ||= markNew;
      return;
    }
    this._galleryRefreshing = true;
    try {
      const page = await this._hass.callApi(
        "GET",
        "google_photos_local_importer/gallery?offset=0",
      );
      const knownPaths = new Set(this._items.map((item) => item.path));
      const baseline = this._preImportPaths;
      const newItems = page.new_items || [];
      const returnedItems = [...page.items, ...newItems];
      const added = returnedItems.filter((item) => !knownPaths.has(item.path));
      if (this._needsGalleryRefresh(this._importState) || markNew) {
        newItems.forEach((item) => this._importAddedPaths.add(item.path));
      }
      if (markNew) {
        const importedPaths = new Set([
          ...this._importAddedPaths,
          ...added.map((item) => item.path),
        ]);
        for (const path of importedPaths) {
          if (!baseline.has(path)) this._newPaths.add(path);
        }
      }
      const mergedItems = new Map(this._items.map((item) => [item.path, item]));
      returnedItems.forEach((item) => mergedItems.set(item.path, item));
      this._items = [...mergedItems.values()].sort(
        (left, right) => (left.position ?? Number.MAX_SAFE_INTEGER)
          - (right.position ?? Number.MAX_SAFE_INTEGER),
      );
      this._total = page.total;
      this._libraryPath = page.library_path || this._libraryPath;
      if (markNew && this._newPaths.size) {
        window.clearTimeout(this._newPhotoTimer);
        this._newPhotoTimer = window.setTimeout(() => {
          this._newPaths.clear();
          this._render();
        }, 12_000);
      }
      this._render();
    } catch {
      // Keep the current gallery visible while Home Assistant is busy importing.
    } finally {
      this._galleryRefreshing = false;
      if (this._markNewAfterRefresh) {
        this._markNewAfterRefresh = false;
        this._refreshGalleryDuringImport(true);
      }
    }
  }

  _importStatusMarkup() {
    const status = this._hass?.states?.["sensor.google_photos_import_status"];
    if (!status || !["creating_session", "waiting_for_selection", "listing", "downloading", "finalizing", "completed", "partial"].includes(status.state)) return "";
    const attributes = status.attributes || {};
    let message = "";
    if (status.state === "creating_session") message = this._text("importPreparing");
    if (status.state === "waiting_for_selection") message = this._text("importWaiting");
    if (status.state === "listing") message = this._text("importListing");
    if (status.state === "downloading") {
      const messageKey = Number(attributes.progress) > 0
        ? "importProgress"
        : "importProgressPending";
      message = this._text(messageKey)
        .replace("{current}", attributes.current ?? 0)
        .replace("{total}", attributes.total ?? 0)
        .replace("{progress}", attributes.progress ?? 0);
    }
    if (status.state === "finalizing") message = this._text("importFinalizing");
    if (["completed", "partial"].includes(status.state)) {
      const summary = this._text(status.state === "completed" ? "importComplete" : "importPartial");
      message = summary
        .replace("{imported}", attributes.last_imported ?? 0)
        .replace("{existing}", attributes.last_already_present ?? 0)
        .replace("{skipped}", attributes.last_skipped ?? 0)
        .replace("{failed}", attributes.last_failed ?? 0);
    }
    const active = this._isImportStateActive(status.state);
    const progress = Number(attributes.progress) || 0;
    const boundedProgress = Math.min(100, Math.max(0, progress));
    const bar = status.state === "downloading"
      ? boundedProgress === 0
        ? `<div class="import-progress-bar indeterminate" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="0" aria-label="${this._escape(message)}"></div>`
        : `<div class="import-progress-bar determinate" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${boundedProgress}" style="--progress:${boundedProgress}%" aria-label="${this._escape(message)}"></div>`
      : active ? `<div class="import-progress-bar indeterminate" role="progressbar" aria-label="${this._escape(message)}"></div>` : "";
    return `<section class="import-progress" role="status" aria-live="polite"><span class="import-progress-message">${this._escape(message)}</span>${bar}</section>`;
  }

  async _checkForVersionChange() {
    if (
      !this._hass
      || !this.isConnected
      || this._versionCheckInFlight
      || this._versionReloadPending
      || Date.now() < this._nextVersionCheckAt
    ) return;
    this._versionCheckInFlight = true;
    this._nextVersionCheckAt = Date.now() + 5_000;
    try {
      const { version } = await this._hass.callApi(
        "GET",
        "google_photos_local_importer/version",
      );
      this._nextVersionCheckAt = Date.now() + 60_000;
      if (isVersionNewer(version, PANEL_VERSION)) {
        this._versionReloadPending = true;
        window.location.reload();
      }
    } catch {
      // HA may be restarting or temporarily offline; try again shortly.
    } finally {
      this._versionCheckInFlight = false;
    }
  }

  async _load(reset = false) {
    if (!this._hass || this._loading) return;
    if (reset) {
      this._items = [];
      this._offset = 0;
    }
    this._loading = true;
    this._error = "";
    this._render();
    try {
      const page = await this._hass.callApi(
        "GET",
        `google_photos_local_importer/gallery?offset=${this._offset}`,
      );
      const mergedItems = new Map(this._items.map((item) => [item.path, item]));
      page.items.forEach((item) => mergedItems.set(item.path, item));
      this._items = [...mergedItems.values()].sort(
        (left, right) => (left.position ?? Number.MAX_SAFE_INTEGER)
          - (right.position ?? Number.MAX_SAFE_INTEGER),
      );
      this._offset += page.items.length;
      this._total = page.total;
      this._libraryPath = page.library_path || this._libraryPath;
      this._loaded = true;
    } catch (error) {
      this._error = `${this._text("error")} ${error?.message || ""}`;
    } finally {
      this._loading = false;
      this._render();
    }
  }

  _render() {
    if (!this.shadowRoot) return;
    const selected = this._selected >= 0 ? this._items[this._selected] : null;
    this.shadowRoot.innerHTML = `
      <style>
        :host { display:block; color:var(--primary-text-color); }
        * { box-sizing:border-box; }
        .page { padding:24px; max-width:1600px; margin:auto; }
        header { display:flex; align-items:center; gap:16px; margin-bottom:22px; }
        h1 { font-size:24px; font-weight:500; margin:0; }
        .subtitle { color:var(--secondary-text-color); margin-top:5px; }
        .spacer { flex:1; }
        button { border:0; border-radius:8px; padding:10px 16px; font:inherit; cursor:pointer; }
        .primary { background:var(--primary-color); color:var(--text-primary-color,#fff); }
        .secondary { background:var(--secondary-background-color); color:var(--primary-text-color); }
        .count { color:var(--secondary-text-color); margin:0 0 12px; }
        .import-progress { display:grid; gap:9px; margin:0 0 18px; padding:14px 16px; border:1px solid var(--divider-color); border-radius:12px; background:var(--card-background-color); }
        .import-progress-message { line-height:1.45; }
        .import-progress-bar { position:relative; display:block; width:100%; height:8px; overflow:hidden; border:0; border-radius:8px; background:var(--divider-color); }
        .import-progress-bar.indeterminate { position:relative; background:var(--divider-color); }
        .import-progress-bar.indeterminate::after { position:absolute; inset:0 auto 0 0; width:38%; border-radius:inherit; background:var(--primary-color); content:""; animation:import-progress-slide 1.4s ease-in-out infinite alternate; }
        .import-progress-bar.determinate::before { position:absolute; inset:0 auto 0 0; width:var(--progress); border-radius:inherit; background:linear-gradient(110deg,var(--primary-color) 20%,color-mix(in srgb,var(--primary-color) 72%,white) 50%,var(--primary-color) 80%); background-size:200% 100%; content:""; animation:import-progress-shimmer 1.6s linear infinite; }
        @keyframes import-progress-slide { from { transform:translateX(0); } to { transform:translateX(165%); } }
        @keyframes import-progress-shimmer { to { background-position:-200% 0; } }
        .library-path { color:var(--secondary-text-color); margin:-4px 0 16px; overflow-wrap:anywhere; }
        .library-row { display:flex; align-items:center; justify-content:space-between; gap:16px; }
        .image-failed { display:flex; height:100%; flex-direction:column; align-items:center; justify-content:center; gap:10px; padding:12px; text-align:center; color:var(--secondary-text-color); }
        .viewer .image-failed { min-height:40vh; min-width:min(90vw,600px); }
        .dialog-backdrop { position:fixed; z-index:20; inset:0; display:grid; place-items:center; padding:20px; background:#000b; }
        .dialog { width:min(100%,480px); padding:24px; border-radius:16px; color:var(--primary-text-color); background:var(--card-background-color); box-shadow:0 8px 32px #0006; }
        .dialog h2 { margin:0 0 12px; font-size:20px; }
        .dialog p { line-height:1.5; }
        .dialog-actions { display:flex; justify-content:flex-end; flex-wrap:wrap; gap:8px; margin-top:20px; }
        .danger { background:var(--error-color); color:var(--text-primary-color,#fff); }
        .danger:disabled { opacity:.5; cursor:not-allowed; }
        .dialog input { width:100%; padding:12px; border:1px solid var(--divider-color); border-radius:8px; color:var(--primary-text-color); background:var(--primary-background-color); font:inherit; }
        .grid { display:grid; grid-template-columns:repeat(auto-fill,minmax(170px,1fr)); gap:10px; }
        .tile { position:relative; overflow:hidden; aspect-ratio:1; background:var(--secondary-background-color); border-radius:8px; }
        .tile.is-new { animation:new-photo-glow 1.2s ease-in-out 2; }
        .new-badge { position:absolute; z-index:1; top:9px; left:9px; padding:4px 8px; border-radius:999px; color:var(--text-primary-color,#fff); background:var(--primary-color); font-size:12px; font-weight:600; box-shadow:0 1px 5px #0006; }
        @keyframes new-photo-glow { 50% { box-shadow:0 0 0 3px var(--primary-color),0 0 20px 5px color-mix(in srgb,var(--primary-color) 75%,transparent); } }
        @media(prefers-reduced-motion:reduce) { .import-progress-bar.indeterminate::after { animation:none; width:100%; opacity:.45; } .import-progress-bar.determinate::before { animation:none; } .tile.is-new { animation:none; } }
        .photo { display:block; width:100%; height:100%; overflow:hidden; padding:0; border-radius:0; background:transparent; }
        .tile img { width:100%; height:100%; object-fit:cover; display:block; font-size:0; color:transparent; }
        .delete { position:absolute; top:8px; right:8px; display:grid; place-items:center; width:40px; height:40px; padding:8px; border-radius:50%; color:white; background:#0009; opacity:0; transition:opacity .15s ease; }
        .tile:hover .delete, .tile:focus-within .delete { opacity:1; }
        .delete svg { width:22px; height:22px; fill:currentColor; }
        @media(hover:none) { .delete { opacity:1; } }
        .import-status { color:var(--secondary-text-color); margin:8px 0; }
        .import-status a { color:var(--primary-color); }
        .empty, .error, .loading { padding:32px 12px; text-align:center; color:var(--secondary-text-color); }
        .error { color:var(--error-color); }
        .auth-error { display:flex; align-items:flex-start; gap:14px; margin:0 0 20px; padding:16px; border:1px solid var(--error-color); border-radius:12px; background:color-mix(in srgb,var(--error-color) 9%,var(--card-background-color)); }
        .auth-icon { flex:0 0 28px; width:28px; height:28px; color:var(--error-color); }
        .auth-copy { flex:1; min-width:0; }
        .auth-copy h2 { margin:0 0 5px; font-size:17px; font-weight:600; color:var(--primary-text-color); }
        .auth-copy p { margin:0; line-height:1.5; color:var(--primary-text-color); }
        .auth-action { display:inline-flex; align-items:center; justify-content:center; min-height:40px; margin:12px 0 0; padding:8px 14px; border-radius:8px; background:var(--primary-color); color:var(--text-primary-color,#fff); font-weight:500; text-decoration:none; }
        .auth-action:hover { filter:brightness(1.08); }
        .more { display:flex; justify-content:center; padding:24px; }
        .backdrop { position:fixed; z-index:10; inset:0; background:#000d; display:grid; place-items:center; padding:20px; }
        .viewer { max-width:min(94vw,1400px); max-height:94vh; display:flex; flex-direction:column; align-items:center; gap:12px; }
        .viewer img { max-width:90vw; max-height:82vh; object-fit:contain; }
        .viewer-bar { display:flex; align-items:center; gap:12px; color:white; }
        .viewer button { background:#333; color:white; }
        @media(max-width:600px) {
          .page { padding:16px 12px; }
          header { flex-wrap:wrap; gap:10px; }
          h1 { font-size:21px; }
          .grid { grid-template-columns:repeat(2,minmax(0,1fr)); gap:6px; }
          .actions { display:flex; width:100%; gap:8px; }
          .actions button { flex:1; }
          .delete { opacity:1; }
        }
      </style>
      <main class="page">
        <header>
          <div><h1>${this._text("title")}</h1><div class="subtitle">${this._text("subtitle")}</div></div>
          <div class="spacer"></div>
          <div class="actions">
            <button class="secondary" id="refresh">${this._text("refresh")}</button>
            <button class="primary" id="import" ${this._importing || this._isImportActive() ? "disabled" : ""}>${this._importing ? this._text("importing") : this._text("import")}</button>
          </div>
        </header>
        ${this._importStatusMarkup()}
        ${this._error && this._reauthRequired ? `<section class="auth-error" role="alert" aria-live="assertive"><svg class="auth-icon" viewBox="0 0 24 24" aria-hidden="true"><path fill="currentColor" d="M12 2 1 21h22L12 2zm1 14h-2v-2h2v2zm0-4h-2V8h2v4z"/></svg><div class="auth-copy"><h2>${this._text("authTitle")}</h2><p>${this._escape(this._error)}</p><a class="auth-action" href="/config/integrations/integration/google_photos_local_importer">${this._text("openIntegration")}</a></div></section>` : this._error ? `<div class="error" role="alert">${this._escape(this._error)}</div>` : ""}
        ${this._libraryPath ? `<div class="library-row"><p class="library-path">${this._text("location")}: <code>${this._escape(this._libraryPath)}</code></p>${this._hass?.user?.is_admin ? `<button class="secondary" id="delete-all" ${this._isImportActive() ? "disabled" : ""}>${this._text("clearLibrary")}</button>` : ""}</div>` : ""}
        ${this._pickerUrl ? `<p class="import-status"><a href="${this._escape(this._pickerUrl)}" target="_blank" rel="noopener">${this._text("pickerLink")}</a></p>` : ""}
        ${this._notice ? `<p class="import-status" role="status">${this._escape(this._notice)}</p>` : ""}
        <p class="count">${this._total} ${this._text("count")}</p>
        ${this._items.length ? `<section class="grid" aria-label="${this._text("subtitle")}">${this._items.map((item, index) => `<div class="tile ${this._newPaths.has(item.path) ? "is-new" : ""}">${this._newPaths.has(item.path) ? `<span class="new-badge">${this._text("newPhoto")}</span>` : ""}${this._failedImages.has(item.url) ? `<div class="image-failed" role="status"><span>${this._text("imageError")}</span><button class="secondary retry-image" data-url="${this._escape(item.url)}">${this._text("retry")}</button></div>` : `<button class="photo" data-index="${index}" aria-label="${this._escape(item.name)}"><img data-auth-src="${this._escape(item.url)}" alt="${this._escape(item.name)}" loading="lazy"></button>`}${this._hass?.user?.is_admin ? `<button class="delete" data-path="${this._escape(item.path)}" aria-label="${this._text("delete")}" title="${this._text("delete")}"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M16 9v10H8V9h8m-1.5-6h-5l-1 1H5v2h14V4h-3.5l-1-1zM18 7H6v12c0 1.1.9 2 2 2h8c1.1 0 2-.9 2-2V7z"/></svg></button>` : ""}</div>`).join("")}</section>` : this._loading ? `<div class="loading">${this._text("loading")}</div>` : `<div class="empty">${this._text("empty")}</div>`}
        ${this._loading && this._items.length ? `<div class="loading">${this._text("loading")}</div>` : ""}
        ${this._items.length < this._total ? `<div class="more"><button id="more" class="secondary" ${this._loading ? "disabled" : ""}>${this._text("more")}</button></div>` : ""}
      </main>
      ${selected ? `<div class="backdrop" id="backdrop"><div class="viewer" role="dialog" aria-modal="true">${this._failedImages.has(selected.url) ? `<div class="image-failed"><span>${this._text("imageError")}</span><button class="secondary retry-image" data-url="${this._escape(selected.url)}">${this._text("retry")}</button></div>` : `<img data-auth-src="${this._escape(selected.url)}" alt="${this._escape(selected.name)}">`}<div class="viewer-bar"><button id="previous" aria-label="${this._text("previous")}">‹</button><span>${this._escape(selected.name)}</span><button id="next" aria-label="${this._text("next")}">›</button><button id="close">${this._text("close")}</button></div></div></div>` : ""}
      ${this._clearLibraryOpen ? `<div class="dialog-backdrop"><section class="dialog" role="alertdialog" aria-modal="true" aria-labelledby="clear-title"><h2 id="clear-title">${this._text("clearTitle")}</h2><p>${this._text("clearDescription")}</p>${this._deleteError ? `<p class="error" role="alert">${this._escape(this._deleteError)}</p>` : ""}<input id="clear-library-input" autocomplete="off" placeholder="${this._text("clearPlaceholder")}" aria-label="${this._text("clearPlaceholder")}" value="${this._escape(this._clearLibraryValue)}"><div class="dialog-actions"><button class="secondary" id="cancel-clear" ${this._clearLibraryBusy ? "disabled" : ""}>${this._text("cancel")}</button><button class="danger" id="confirm-clear" ${this._clearLibraryValue === "DELETE" && !this._clearLibraryBusy ? "" : "disabled"}>${this._text("clearConfirm")}</button></div></section></div>` : ""}
    `;
    this.shadowRoot.getElementById("refresh")?.addEventListener("click", () => this._load(true));
    this.shadowRoot.getElementById("more")?.addEventListener("click", () => this._load());
    this.shadowRoot.getElementById("import")?.addEventListener("click", () => this._import());
    this.shadowRoot.querySelectorAll(".photo").forEach((photo) => photo.addEventListener("click", () => {
      this._selected = Number(photo.dataset.index);
      this._render();
    }));
    this.shadowRoot.querySelectorAll(".delete").forEach((button) => button.addEventListener("click", (event) => {
      event.stopPropagation();
      this._deletePhoto(button.dataset.path);
    }));
    this.shadowRoot.querySelectorAll(".retry-image").forEach((button) => button.addEventListener("click", () => {
      this._failedImages.delete(button.dataset.url);
      this._render();
    }));
    this.shadowRoot.getElementById("delete-all")?.addEventListener("click", () => {
      this._clearLibraryValue = "";
      this._deleteError = "";
      this._clearLibraryOpen = true;
      this._render();
      this.shadowRoot.getElementById("clear-library-input")?.focus();
    });
    this.shadowRoot.getElementById("cancel-clear")?.addEventListener("click", () => {
      this._clearLibraryOpen = false;
      this._deleteError = "";
      this._render();
    });
    this.shadowRoot.getElementById("clear-library-input")?.addEventListener("input", (event) => {
      this._clearLibraryValue = event.target.value;
      const confirm = this.shadowRoot.getElementById("confirm-clear");
      if (confirm) confirm.disabled = this._clearLibraryValue !== "DELETE" || this._clearLibraryBusy;
    });
    this.shadowRoot.getElementById("confirm-clear")?.addEventListener("click", () => {
      this._deleteAllLocalData();
    });
    this.shadowRoot.getElementById("close")?.addEventListener("click", () => this._close());
    this.shadowRoot.getElementById("backdrop")?.addEventListener("click", (event) => {
      if (event.target.id === "backdrop") this._close();
    });
    this.shadowRoot.getElementById("previous")?.addEventListener("click", () => this._move(-1));
    this.shadowRoot.getElementById("next")?.addEventListener("click", () => this._move(1));
    this._observeImages();
    this._keyHandler = (event) => {
      if (this._clearLibraryOpen && event.key === "Escape" && !this._clearLibraryBusy) {
        this._clearLibraryOpen = false;
        this._deleteError = "";
        this._render();
        return;
      }
      if (this._selected < 0) return;
      if (event.key === "Escape") this._close();
      if (event.key === "ArrowLeft") this._move(-1);
      if (event.key === "ArrowRight") this._move(1);
    };
    this.onkeydown = this._keyHandler;
  }

  async _import() {
    if (this._importing) return;
    this._importing = true;
    this._pickerUrl = "";
    this._error = "";
    this._reauthRequired = false;
    this._notice = "";
    const popup = window.open("about:blank", "_blank");
    this._render();
    try {
      const result = await this._hass.callApi(
        "POST",
        "services/google_photos_local_importer/start_import?return_response",
        {},
      );
      const pickerUrl = result?.service_response?.picker_uri;
      if (!pickerUrl) throw new Error("Google Photos did not return a picker link");
      this._pickerUrl = pickerUrl;
      if (popup) popup.location.replace(pickerUrl);
    } catch (error) {
      popup?.close();
      const message = this._errorMessage(error);
      const status = this._hass?.states?.["sensor.google_photos_import_status"]?.state;
      this._reauthRequired = status === "login_required"
        || /authorization must be renewed|reconnect google|reauth/i.test(message);
      this._error = this._reauthRequired
        ? this._text("authExpired")
        : `${this._text("importError")} ${message}`.trim();
    } finally {
      this._importing = false;
      this._render();
    }
  }

  _errorMessage(error) {
    if (typeof error === "string") return error;
    const candidates = [
      error?.message,
      error?.body?.message,
      error?.response?.data?.message,
      error?.detail,
    ];
    return candidates.find((candidate) => typeof candidate === "string") || "";
  }

  async _deletePhoto(path) {
    const photo = path?.split("/").at(-1);
    const confirmation = this._text("confirmDelete").replace("{photo}", photo || "");
    if (!path || !window.confirm(confirmation)) return;
    this._error = "";
    this._notice = "";
    try {
      await this._hass.callApi(
        "DELETE",
        "google_photos_local_importer/gallery",
        { path },
      );
      this._items = this._items.filter((item) => item.path !== path);
      this._offset = Math.max(0, this._offset - 1);
      this._total = Math.max(0, this._total - 1);
      this._notice = this._text("deleted");
      this._render();
    } catch (error) {
      this._error = `${this._text("deleteError")} ${error?.message || ""}`;
      this._render();
    }
  }

  async _deleteAllLocalData() {
    if (!this._clearLibraryOpen || this._clearLibraryValue !== "DELETE" || this._clearLibraryBusy) return;
    this._clearLibraryBusy = true;
    this._deleteError = "";
    this._render();
    try {
      await this._hass.callApi(
        "POST",
        "services/google_photos_local_importer/delete_all_local_data",
        { confirm: "DELETE" },
      );
      this._items = [];
      this._offset = 0;
      this._total = 0;
      this._failedImages.clear();
      for (const objectUrl of this._imageUrls.values()) URL.revokeObjectURL(objectUrl);
      this._imageUrls.clear();
      this._clearLibraryOpen = false;
      this._clearLibraryValue = "";
      this._notice = this._text("cleared");
    } catch (error) {
      this._deleteError = `${this._text("clearError")} ${error?.message || ""}`.trim();
    } finally {
      this._clearLibraryBusy = false;
      this._render();
    }
  }

  _move(direction) {
    this._selected = (this._selected + direction + this._items.length) % this._items.length;
    this._render();
  }

  _close() {
    this._selected = -1;
    this._render();
  }

  _escape(value) {
    return String(value).replace(/[&<>"']/g, (char) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    })[char]);
  }
}

customElements.define("google-photos-gallery-panel", GooglePhotosGalleryPanel);
