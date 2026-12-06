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
  }

  set hass(hass) {
    this._hass = hass;
    if (this.isConnected && !this._loaded) this._load();
  }

  set narrow(narrow) {
    this._narrow = narrow;
    this._render();
  }

  connectedCallback() {
    this._render();
    if (this._hass && !this._loaded) this._load();
  }

  disconnectedCallback() {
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
      image.alt = `${image.alt} (image unavailable)`;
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
    const italian = (this._hass?.language || "").toLowerCase().startsWith("it");
    const strings = {
      title: ["Google Photos", "Google Photos"],
      subtitle: ["Your imported photos", "Le tue foto importate"],
      import: ["Import photos", "Importa foto"],
      refresh: ["Refresh", "Aggiorna"],
      count: ["photos", "foto"],
      empty: ["No photos imported yet.", "Non hai ancora importato foto."],
      loading: ["Loading photos…", "Caricamento foto…"],
      more: ["Load more", "Carica altre"],
      close: ["Close", "Chiudi"],
      previous: ["Previous photo", "Foto precedente"],
      next: ["Next photo", "Foto successiva"],
      error: ["Could not load photos. Try again.", "Impossibile caricare le foto. Riprova."],
    };
    return strings[key][italian ? 1 : 0];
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
      this._items = [...this._items, ...page.items];
      this._offset += page.items.length;
      this._total = page.total;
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
        .grid { display:grid; grid-template-columns:repeat(auto-fill,minmax(170px,1fr)); gap:10px; }
        .tile { display:block; overflow:hidden; padding:0; aspect-ratio:1; background:var(--secondary-background-color); }
        .tile img { width:100%; height:100%; object-fit:cover; display:block; font-size:0; color:transparent; }
        .empty, .error, .loading { padding:32px 12px; text-align:center; color:var(--secondary-text-color); }
        .error { color:var(--error-color); }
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
        }
      </style>
      <main class="page">
        <header>
          <div><h1>${this._text("title")}</h1><div class="subtitle">${this._text("subtitle")}</div></div>
          <div class="spacer"></div>
          <div class="actions">
            <button class="secondary" id="refresh">${this._text("refresh")}</button>
            <button class="primary" id="import">${this._text("import")}</button>
          </div>
        </header>
        ${this._error ? `<div class="error" role="alert">${this._escape(this._error)}</div>` : ""}
        <p class="count">${this._total} ${this._text("count")}</p>
        ${this._items.length ? `<section class="grid" aria-label="${this._text("subtitle")}">${this._items.map((item, index) => `<button class="tile" data-index="${index}" aria-label="${this._escape(item.name)}"><img data-auth-src="${this._escape(item.url)}" alt="${this._escape(item.name)}" loading="lazy"></button>`).join("")}</section>` : this._loading ? `<div class="loading">${this._text("loading")}</div>` : `<div class="empty">${this._text("empty")}</div>`}
        ${this._loading && this._items.length ? `<div class="loading">${this._text("loading")}</div>` : ""}
        ${this._items.length < this._total ? `<div class="more"><button id="more" class="secondary" ${this._loading ? "disabled" : ""}>${this._text("more")}</button></div>` : ""}
      </main>
      ${selected ? `<div class="backdrop" id="backdrop"><div class="viewer" role="dialog" aria-modal="true"><img data-auth-src="${this._escape(selected.url)}" alt="${this._escape(selected.name)}"><div class="viewer-bar"><button id="previous" aria-label="${this._text("previous")}">‹</button><span>${this._escape(selected.name)}</span><button id="next" aria-label="${this._text("next")}">›</button><button id="close">${this._text("close")}</button></div></div></div>` : ""}
    `;
    this.shadowRoot.getElementById("refresh")?.addEventListener("click", () => this._load(true));
    this.shadowRoot.getElementById("more")?.addEventListener("click", () => this._load());
    this.shadowRoot.getElementById("import")?.addEventListener("click", () => this._import());
    this.shadowRoot.querySelectorAll(".tile").forEach((tile) => tile.addEventListener("click", () => {
      this._selected = Number(tile.dataset.index);
      this._render();
    }));
    this.shadowRoot.getElementById("close")?.addEventListener("click", () => this._close());
    this.shadowRoot.getElementById("backdrop")?.addEventListener("click", (event) => {
      if (event.target.id === "backdrop") this._close();
    });
    this.shadowRoot.getElementById("previous")?.addEventListener("click", () => this._move(-1));
    this.shadowRoot.getElementById("next")?.addEventListener("click", () => this._move(1));
    this._observeImages();
    this._keyHandler = (event) => {
      if (this._selected < 0) return;
      if (event.key === "Escape") this._close();
      if (event.key === "ArrowLeft") this._move(-1);
      if (event.key === "ArrowRight") this._move(1);
    };
    this.onkeydown = this._keyHandler;
  }

  async _import() {
    try {
      await this._hass.callService("button", "press", {
        entity_id: "button.google_photos_import",
      });
    } catch (error) {
      this._error = error?.message || this._text("error");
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
