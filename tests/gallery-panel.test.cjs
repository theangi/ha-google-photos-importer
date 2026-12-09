const assert = require("node:assert/strict");
const { test } = require("node:test");

let Panel;
let pageReloads = 0;

global.HTMLElement = class {
  attachShadow() {
    return {};
  }
};
global.customElements = {
  define(_name, component) {
    Panel = component;
  },
};
global.window = {
  location: {
    reload() {
      pageReloads += 1;
    },
  },
  open() {
    return {
      closed: false,
      close() {
        this.closed = true;
      },
      location: { replace() {} },
    };
  },
  confirm() {
    return true;
  },
  setInterval() {
    return 1;
  },
  clearInterval() {},
  setTimeout() {
    return 2;
  },
  clearTimeout() {},
};

require("../custom_components/google_photos_local_importer/www/gallery-panel.js");

function makePanel(callApi, state = "idle") {
  const panel = new Panel();
  panel._hass = {
    language: "en",
    states: {
      "sensor.google_photos_import_status": { state },
    },
    callApi,
  };
  panel._render = () => {};
  return panel;
}

test("Older loaded Home Assistant version does not reload the gallery", async () => {
  pageReloads = 0;
  const panel = makePanel(async () => ({ version: "0.9.25" }));
  panel.isConnected = true;

  await panel._checkForVersionChange();

  assert.equal(pageReloads, 0);
  assert.equal(panel._versionReloadPending, false);
});

test("Gallery reloads when Home Assistant has a newer panel version", async () => {
  pageReloads = 0;
  const panel = makePanel(async () => ({ version: "0.9.31" }));
  panel.isConnected = true;

  await panel._checkForVersionChange();

  assert.equal(pageReloads, 1);
  assert.equal(panel._versionReloadPending, true);
});

test("Panel version checks compare numeric version components", async () => {
  pageReloads = 0;
  const panel = makePanel(async () => ({ version: "0.10.0" }));
  panel.isConnected = true;

  await panel._checkForVersionChange();

  assert.equal(pageReloads, 1);
});

test("Import reports expired Google authorization clearly", async () => {
  const panel = makePanel(async () => {
    throw new Error("Reconnect Google in Home Assistant, then try again");
  }, "login_required");

  await panel._import();

  assert.equal(
    panel._error,
    "Your Google authorization has expired, so Home Assistant could not start the import. Reconnect your Google account in Home Assistant, then try again.",
  );
  assert.equal(panel._reauthRequired, true);
});

test("Import button text is localized with English fallback", () => {
  const panel = makePanel(async () => {}, "idle");

  assert.equal(panel._text("import"), "Import new photos");
  panel._hass.language = "it-IT";
  assert.equal(panel._text("import"), "Importa nuove foto");
  panel._hass.language = "fr-FR";
  assert.equal(panel._text("import"), "Import new photos");
});

test("Authentication error renders a prominent recovery card", () => {
  const panel = makePanel(async () => {}, "login_required");
  panel._error = panel._text("authExpired");
  panel._reauthRequired = true;
  panel.shadowRoot = {
    innerHTML: "",
    getElementById: () => null,
    querySelectorAll: () => [],
  };

  Panel.prototype._render.call(panel);

  assert.match(panel.shadowRoot.innerHTML, /class="auth-error" role="alert"/);
  assert.match(panel.shadowRoot.innerHTML, /Reconnect Google Photos/);
  assert.match(
    panel.shadowRoot.innerHTML,
    /href="\/config\/integrations\/integration\/google_photos_local_importer"/,
  );
  assert.match(panel.shadowRoot.innerHTML, /Open Google Photos settings/);
  assert.doesNotMatch(panel.shadowRoot.innerHTML, /class="error" role="alert"/);

  panel._hass.language = "it";
  Panel.prototype._render.call(panel);
  assert.match(panel.shadowRoot.innerHTML, /Ricollega Google Photos/);
  assert.match(panel.shadowRoot.innerHTML, /Apri le impostazioni di Google Photos/);
});

test("Import does not misreport a service failure as a gallery load failure", async () => {
  const panel = makePanel(async () => {
    throw {};
  });

  await panel._import();

  assert.match(panel._error, /^Could not start the import\./);
  assert.doesNotMatch(panel._error, /Could not load photos/);
});

test("Import opens the returned Picker URL", async () => {
  const panel = makePanel(async () => ({
    service_response: { picker_uri: "https://photos.google.com/picker/session" },
  }));

  await panel._import();

  assert.equal(panel._pickerUrl, "https://photos.google.com/picker/session");
  assert.equal(panel._error, "");
});

test("Import status renders a live localized progress bar", () => {
  const panel = makePanel(async () => {}, "downloading");
  panel._hass.states["sensor.google_photos_import_status"].attributes = {
    current: 3,
    total: 8,
    progress: 37.5,
  };
  panel._importState = "downloading";
  panel._hass.language = "it-IT";

  const markup = panel._importStatusMarkup();

  assert.match(markup, /Importazione di 3 su 8 elementi \(37\.5%\)/);
  assert.match(markup, /class="import-progress-bar determinate"/);
  assert.match(markup, /aria-valuenow="37\.5"/);
  assert.match(markup, /style="--progress:37\.5%"/);
  assert.match(markup, /aria-live="polite"/);
});

test("Zero item progress shows activity animation instead of a stalled bar", () => {
  const panel = makePanel(async () => {}, "downloading");
  panel._hass.states["sensor.google_photos_import_status"].attributes = {
    current: 0,
    total: 1,
    progress: 0,
  };
  panel._importState = "downloading";
  panel._hass.language = "it-IT";

  const markup = panel._importStatusMarkup();

  assert.match(markup, /Download in corso… \(0\/1 completati\)/);
  assert.match(markup, /class="import-progress-bar indeterminate"/);
  assert.doesNotMatch(markup, /<progress/);

  panel.shadowRoot = {
    innerHTML: "",
    getElementById: () => null,
    querySelectorAll: () => [],
  };
  Panel.prototype._render.call(panel);

  assert.match(panel.shadowRoot.innerHTML, /animation:import-progress-slide/);
});

test("Gallery polling discovers new photos while selected items are downloading", async () => {
  const panel = makePanel(async () => ({
    items: [{ path: "photos/old.jpg", name: "old.jpg", url: "/media/old.jpg", position: 0 }],
    new_items: [{ path: "photos/new.jpg", name: "new.jpg", url: "/media/new.jpg", position: 99 }],
    total: 100,
    library_path: "photos",
  }));
  panel._loaded = true;
  panel._importState = "downloading";
  panel._items = [
    { path: "photos/old.jpg", name: "old.jpg", url: "/media/old.jpg", position: 0 },
  ];
  panel._preImportPaths = new Set(["photos/old.jpg"]);
  panel._render = () => {};

  await panel._refreshGalleryDuringImport();

  assert.deepEqual(panel._items.map((item) => item.path), [
    "photos/old.jpg",
    "photos/new.jpg",
  ]);
  assert.equal(panel._offset, 0);
  assert.deepEqual([...panel._importAddedPaths], ["photos/new.jpg"]);
});

test("Gallery refresh polling runs during downloading and finalizing", () => {
  const panel = makePanel(async () => ({}), "downloading");
  panel.isConnected = true;
  panel._loaded = true;
  panel._importState = "listing";
  let intervalMs = null;
  const originalSetInterval = window.setInterval;
  window.setInterval = (_callback, delay) => {
    intervalMs = delay;
    return 99;
  };

  try {
    panel._syncImportStatus();
    assert.equal(panel._needsGalleryRefresh("downloading"), true);
    assert.equal(panel._needsGalleryRefresh("finalizing"), true);
    assert.equal(intervalMs, 4500);
  } finally {
    panel._stopGalleryRefresh();
    window.setInterval = originalSetInterval;
  }
});

test("Completed import marks discovered photos as new and reports the summary", async () => {
  const panel = makePanel(async () => ({
    items: [],
    new_items: [{ path: "photos/new.jpg", name: "new.jpg", url: "/media/new.jpg", position: 99 }],
    total: 100,
  }), "completed");
  panel.isConnected = true;
  panel._loaded = true;
  panel._importState = "finalizing";
  panel._preImportPaths = new Set();
  panel._importAddedPaths = new Set(["photos/new.jpg"]);
  panel._render = () => {};
  panel._hass.states["sensor.google_photos_import_status"].attributes = {
    last_imported: 1,
    last_already_present: 0,
    last_skipped: 0,
    last_failed: 0,
  };

  panel._syncImportStatus();
  await new Promise((resolve) => setImmediate(resolve));

  assert.equal(panel._newPaths.has("photos/new.jpg"), true);
  assert.match(panel._importStatusMarkup(), /Import complete: 1 imported/);
  panel._items = [{ path: "photos/new.jpg", name: "new.jpg", url: "/media/new.jpg" }];
  panel.shadowRoot = {
    innerHTML: "",
    getElementById: () => null,
    querySelectorAll: () => [],
  };
  Panel.prototype._render.call(panel);
  assert.match(panel.shadowRoot.innerHTML, /class="new-badge">New<\/span>/);
});

test("Opening the gallery later does not replay the temporary new-photo highlight", async () => {
  const panel = makePanel(async () => ({
    items: [{ path: "photos/new.jpg", name: "new.jpg", url: "/media/new.jpg", position: 0 }],
    new_items: [{ path: "photos/new.jpg", name: "new.jpg", url: "/media/new.jpg", position: 0 }],
    total: 1,
  }), "completed");
  panel.isConnected = true;
  panel._loaded = true;
  panel._render = () => {};

  panel._syncImportStatus();
  await new Promise((resolve) => setImmediate(resolve));

  assert.equal(panel._newPaths.size, 0);
});

test("Deleting a photo does nothing when confirmation is cancelled", async () => {
  let apiCalls = 0;
  const panel = makePanel(async () => {
    apiCalls += 1;
  });
  panel._items = [{ path: "photos/one.jpg", name: "one.jpg" }];
  panel._total = 1;
  global.window.confirm = () => false;

  await panel._deletePhoto("photos/one.jpg");

  assert.equal(apiCalls, 0);
  assert.equal(panel._items.length, 1);
  assert.equal(panel._total, 1);
});

test("Confirmed deletion calls the API and removes the photo from the gallery", async () => {
  const calls = [];
  const panel = makePanel(async (...args) => {
    calls.push(args);
  });
  panel._items = [
    { path: "photos/one.jpg", name: "one.jpg" },
    { path: "photos/two.jpg", name: "two.jpg" },
  ];
  panel._total = 2;
  panel._render = () => {};
  global.window.confirm = () => true;

  await panel._deletePhoto("photos/one.jpg");

  assert.deepEqual(calls, [[
    "DELETE",
    "google_photos_local_importer/gallery",
    { path: "photos/one.jpg" },
  ]]);
  assert.deepEqual(panel._items.map((item) => item.path), ["photos/two.jpg"]);
  assert.equal(panel._total, 1);
  assert.equal(panel._notice, "Photo deleted.");
});
