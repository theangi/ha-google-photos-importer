const assert = require("node:assert/strict");
const { test } = require("node:test");

let Panel;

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
