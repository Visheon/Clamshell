// Clamshell config app. Loads config.json and theme.json from the relay, lets you
// change them, and saves them back. The relay checks them and sends them to the 3DS.
"use strict";

// ---- State and small helpers ----

const state = {
  config: null,     // config.json as an object; every edit changes this
  saved: "",        // config.json as it was last loaded or saved (JSON text), to spot changes
  version: "",      // the relay's fingerprint of config.json when we loaded it
  options: null,    // grids, action types, icons and so on, from the relay
  theme: null,      // theme.json as an object (null if the relay has no themes)
  themeSaved: "",   // theme.json as last loaded or saved (JSON text)
  themeVersion: "", // the relay's fingerprint of theme.json
  look: null,       // presets, wallpaper id and colours, from /api/theme
  page: 0,          // index of the page shown in the Deck tab
  slot: null,       // the selected slot on that page, or null
  editPage: false,  // true while the inspector shows the page itself
  tab: "deck",      // the tab on show ("settings" is the gear)
  status: null,     // the last /api/status answer
  outputs: null,    // the PC's sound outputs from /api/outputs, null until they arrive
  outputsError: "", // why there are none, when the relay says
  keyDraft: "",     // an API key being typed, kept when the form is drawn again
  keyError: "",     // why the last key wasn't accepted
  keyBusy: false,   // true while the relay checks a key
};

// Buttons added in this visit whose id still follows their label. Typing a label
// like "Task Manager" then gives the id "task-manager" instead of "button".
const autoIds = new WeakSet();

// The line icons, 24 x 24, drawn with a 2 px pen: Lucide icons (ISC licence, see
// 3ds/gfx/icons/LICENSE-lucide.txt). The 3DS has the same pictures (3ds/gfx),
// made from these paths; config.json stores only the name.
const ICONS = {
  "music": "M21 16V3a1 1 0 0 0-1.28-.96l-10 2.917a1 1 0 0 0-.72.96V19M15 16a3 3 0 1 0 6 0a3 3 0 1 0 -6 0zM3 19a3 3 0 1 0 6 0a3 3 0 1 0 -6 0z",
  "play": "M5 5a2 2 0 0 1 3.008-1.728l11.997 6.998a2 2 0 0 1 .003 3.458l-12 7A2 2 0 0 1 5 19z",
  "pause": "M15 3h3a1 1 0 0 1 1 1v16a1 1 0 0 1 -1 1h-3a1 1 0 0 1 -1 -1v-16a1 1 0 0 1 1 -1zM6 3h3a1 1 0 0 1 1 1v16a1 1 0 0 1 -1 1h-3a1 1 0 0 1 -1 -1v-16a1 1 0 0 1 1 -1z",
  "prev": "M17.971 4.285A2 2 0 0 1 21 6v12a2 2 0 0 1-3.029 1.715l-9.997-5.998a2 2 0 0 1-.003-3.432zM3 20V4",
  "next": "M21 4v16M6.029 4.285A2 2 0 0 0 3 6v12a2 2 0 0 0 3.029 1.715l9.997-5.998a2 2 0 0 0 .003-3.432z",
  "volume": "M11 4.702a.705.705 0 0 0-1.203-.498L6.413 7.587A1.4 1.4 0 0 1 5.416 8H3a1 1 0 0 0-1 1v6a1 1 0 0 0 1 1h2.416a1.4 1.4 0 0 1 .997.413l3.383 3.384A.705.705 0 0 0 11 19.298zM16 9a5 5 0 0 1 0 6M19.364 18.364a9 9 0 0 0 0-12.728",
  "vol-down": "M11 4.702a.705.705 0 0 0-1.203-.498L6.413 7.587A1.4 1.4 0 0 1 5.416 8H3a1 1 0 0 0-1 1v6a1 1 0 0 0 1 1h2.416a1.4 1.4 0 0 1 .997.413l3.383 3.384A.705.705 0 0 0 11 19.298zM15 12h6",
  "vol-up": "M11 4.702a.705.705 0 0 0-1.203-.498L6.413 7.587A1.4 1.4 0 0 1 5.416 8H3a1 1 0 0 0-1 1v6a1 1 0 0 0 1 1h2.416a1.4 1.4 0 0 1 .997.413l3.383 3.384A.705.705 0 0 0 11 19.298zM15 12h6M18 9v6",
  "mic": "M12 19v3M19 10v2a7 7 0 0 1-14 0v-2M12 2h0a3 3 0 0 1 3 3v7a3 3 0 0 1 -3 3h-0a3 3 0 0 1 -3 -3v-7a3 3 0 0 1 3 -3z",
  "mic-off": "M12 19v3M15 9.34V5a3 3 0 0 0-5.68-1.33M16.95 16.95A7 7 0 0 1 5 12v-2M18.89 13.23A7 7 0 0 0 19 12v-2M2 2l20 20M9 9v3a3 3 0 0 0 5.12 2.12",
  "headphones": "M3 14h3a2 2 0 0 1 2 2v3a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-7a9 9 0 0 1 18 0v7a2 2 0 0 1-2 2h-1a2 2 0 0 1-2-2v-3a2 2 0 0 1 2-2h3",
  "radio": "M16.247 7.761a6 6 0 0 1 0 8.478M19.075 4.933a10 10 0 0 1 0 14.134M4.925 19.067a10 10 0 0 1 0-14.134M7.753 16.239a6 6 0 0 1 0-8.478M10 12a2 2 0 1 0 4 0a2 2 0 1 0 -4 0z",
  "stop": "M5 3h14a2 2 0 0 1 2 2v14a2 2 0 0 1 -2 2h-14a2 2 0 0 1 -2 -2v-14a2 2 0 0 1 2 -2z",
  "shuffle": "M18 14l4 4-4 4M18 2l4 4-4 4M2 18h1.973a4 4 0 0 0 3.3-1.7l5.454-8.6a4 4 0 0 1 3.3-1.7H22M2 6h1.972a4 4 0 0 1 3.6 2.2M22 18h-6.041a4 4 0 0 1-3.3-1.8l-.359-.45",
  "repeat": "M17 2l4 4-4 4M3 11v-1a4 4 0 0 1 4-4h14M7 22l-4-4 4-4M21 13v1a4 4 0 0 1-4 4H3",
  "mute": "M11 4.702a.7.7 0 0 0-1.203-.498L6.413 7.587A1.4 1.4 0 0 1 5.416 8H3a1 1 0 0 0-1 1v6a1 1 0 0 0 1 1h2.416a1.4 1.4 0 0 1 .997.413l3.383 3.384A.7.7 0 0 0 11 19.298zM16.5 14.5l5-5M16.5 9.5l5 5",
  "speaker": "M6 2h12a2 2 0 0 1 2 2v16a2 2 0 0 1 -2 2h-12a2 2 0 0 1 -2 -2v-16a2 2 0 0 1 2 -2zM12 6h.01M8 14a4 4 0 1 0 8 0a4 4 0 1 0 -8 0zM12 14h.01",
  "disc": "M2 12a10 10 0 1 0 20 0a10 10 0 1 0 -20 0zM6 12c0-1.7.7-3.2 1.8-4.2M10 12a2 2 0 1 0 4 0a2 2 0 1 0 -4 0zM18 12c0 1.7-.7 3.2-1.8 4.2",
  "playlist": "M16 5H3M11 12H3M11 19H3M21 16V5M15 16a3 3 0 1 0 6 0a3 3 0 1 0 -6 0z",
  "waveform": "M2 10v3M6 6v11M10 3v18M14 8v7M18 5v13M22 10v3",
  "forward": "M12 6a2 2 0 0 1 3.414-1.414l6 6a2 2 0 0 1 0 2.828l-6 6A2 2 0 0 1 12 18zM2 6a2 2 0 0 1 3.414-1.414l6 6a2 2 0 0 1 0 2.828l-6 6A2 2 0 0 1 2 18z",
  "rewind": "M12 6a2 2 0 0 0-3.414-1.414l-6 6a2 2 0 0 0 0 2.828l6 6A2 2 0 0 0 12 18zM22 6a2 2 0 0 0-3.414-1.414l-6 6a2 2 0 0 0 0 2.828l6 6A2 2 0 0 0 22 18z",
  "vocal": "M11 7.601l-5.994 8.19a1 1 0 0 0 .1 1.298l.817.818a1 1 0 0 0 1.314.087L15.09 12M16.5 21.174C15.5 20.5 14.372 20 13 20c-2.058 0-3.928 2.356-6 2s-2.775-3.369-1.5-4.5M11 7a5 5 0 1 0 10 0a5 5 0 1 0 -10 0z",
  "headset": "M3 11h3a2 2 0 0 1 2 2v3a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2zm0 0a9 9 0 1 1 18 0m0 0v5a2 2 0 0 1-2 2h-1a2 2 0 0 1-2-2v-3a2 2 0 0 1 2-2zM21 16v2a4 4 0 0 1-4 4h-5",
  "video": "M16 13l5.223 3.482a.5.5 0 0 0 .777-.416V7.87a.5.5 0 0 0-.752-.432L16 10.5M4 6h10a2 2 0 0 1 2 2v8a2 2 0 0 1 -2 2h-10a2 2 0 0 1 -2 -2v-8a2 2 0 0 1 2 -2z",
  "camera": "M13.997 4a2 2 0 0 1 1.76 1.05l.486.9A2 2 0 0 0 18.003 7H20a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V9a2 2 0 0 1 2-2h1.997a2 2 0 0 0 1.759-1.048l.489-.904A2 2 0 0 1 10.004 4zM9 13a3 3 0 1 0 6 0a3 3 0 1 0 -6 0z",
  "video-off": "M10.66 6H14a2 2 0 0 1 2 2v2.5l5.248-3.062A.5.5 0 0 1 22 7.87v8.196M16 16a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h2M2 2l20 20",
  "camera-off": "M14.564 14.558a3 3 0 1 1-4.122-4.121M2 2l20 20M20 20H4a2 2 0 0 1-2-2V9a2 2 0 0 1 2-2h1.997a2 2 0 0 0 .819-.175M9.695 4.024A2 2 0 0 1 10.004 4h3.993a2 2 0 0 1 1.76 1.05l.486.9A2 2 0 0 0 18.003 7H20a2 2 0 0 1 2 2v7.344",
  "record": "M11 12a1 1 0 1 0 2 0a1 1 0 1 0 -2 0zM2 12a10 10 0 1 0 20 0a10 10 0 1 0 -20 0z",
  "live": "M4.9 16.1C1 12.2 1 5.8 4.9 1.9M7.8 4.7a6.14 6.14 0 0 0-.8 7.5M10 9a2 2 0 1 0 4 0a2 2 0 1 0 -4 0zM16.2 4.8c2 2 2.26 5.11.8 7.47M19.1 1.9a9.96 9.96 0 0 1 0 14.1M9.5 18h5M8 22l4-11 4 11",
  "clapper": "M12.296 3.464l3.02 3.956M20.2 6 3 11l-.9-2.4c-.3-1.1.3-2.2 1.3-2.5l13.5-4c1.1-.3 2.2.3 2.5 1.3zM3 11h18v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2zM6.18 5.276l3.1 3.899",
  "film": "M5 3h14a2 2 0 0 1 2 2v14a2 2 0 0 1 -2 2h-14a2 2 0 0 1 -2 -2v-14a2 2 0 0 1 2 -2zM7 3v18M3 7.5h4M3 12h18M3 16.5h4M17 3v18M17 7.5h4M17 16.5h4",
  "tv": "M17 2l-5 5-5-5M4 7h16a2 2 0 0 1 2 2v11a2 2 0 0 1 -2 2h-16a2 2 0 0 1 -2 -2v-11a2 2 0 0 1 2 -2z",
  "cast": "M2 8V6a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2h-6M2 12a9 9 0 0 1 8 8M2 16a5 5 0 0 1 4 4M2 20L2.01 20",
  "screen-share": "M13 3H4a2 2 0 0 0-2 2v10a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-3M8 21h8M12 17v4M17 8l5-5M17 3h5v5",
  "webcam": "M4 10a8 8 0 1 0 16 0a8 8 0 1 0 -16 0zM9 10a3 3 0 1 0 6 0a3 3 0 1 0 -6 0zM7 22h10M12 22v-4",
  "image": "M5 3h14a2 2 0 0 1 2 2v14a2 2 0 0 1 -2 2h-14a2 2 0 0 1 -2 -2v-14a2 2 0 0 1 2 -2zM7 9a2 2 0 1 0 4 0a2 2 0 1 0 -4 0zM21 15l-3.086-3.086a2 2 0 0 0-2.828 0L6 21",
  "scissors": "M3 6a3 3 0 1 0 6 0a3 3 0 1 0 -6 0zM8.12 8.12 12 12M20 4 8.12 15.88M3 18a3 3 0 1 0 6 0a3 3 0 1 0 -6 0zM14.8 14.8 20 20",
  "satellite": "M18 12a6 6 0 0 0-6-6M2.824 10.459a8 8 0 0 0 10.717 10.717c.558-.276.623-1.012.183-1.452l-9.448-9.448c-.44-.44-1.176-.375-1.452.183M22 12A10 10 0 0 0 12 2M9 15l4-4",
  "pip": "M21 9V6a2 2 0 0 0-2-2H4a2 2 0 0 0-2 2v10c0 1.1.9 2 2 2h4M14 13h6a2 2 0 0 1 2 2v3a2 2 0 0 1 -2 2h-6a2 2 0 0 1 -2 -2v-3a2 2 0 0 1 2 -2z",
  "sparkles": "M11.017 2.814a1 1 0 0 1 1.966 0l1.051 5.558a2 2 0 0 0 1.594 1.594l5.558 1.051a1 1 0 0 1 0 1.966l-5.558 1.051a2 2 0 0 0-1.594 1.594l-1.051 5.558a1 1 0 0 1-1.966 0l-1.051-5.558a2 2 0 0 0-1.594-1.594l-5.558-1.051a1 1 0 0 1 0-1.966l5.558-1.051a2 2 0 0 0 1.594-1.594zM20 2v4M22 4h-4M2 20a2 2 0 1 0 4 0a2 2 0 1 0 -4 0z",
  "chat": "M2.992 16.342a2 2 0 0 1 .094 1.167l-1.065 3.29a1 1 0 0 0 1.236 1.168l3.413-.998a2 2 0 0 1 1.099.092 10 10 0 1 0-4.777-4.719",
  "globe": "M2 12a10 10 0 1 0 20 0a10 10 0 1 0 -20 0zM12 2a14.5 14.5 0 0 0 0 20 14.5 14.5 0 0 0 0-20M2 12h20",
  "window": "M4 4h16a2 2 0 0 1 2 2v12a2 2 0 0 1 -2 2h-16a2 2 0 0 1 -2 -2v-12a2 2 0 0 1 2 -2zM14 4v4M18 4v4M2 8h20",
  "terminal": "M7 11l2-2-2-2M11 13h4M5 3h14a2 2 0 0 1 2 2v14a2 2 0 0 1 -2 2h-14a2 2 0 0 1 -2 -2v-14a2 2 0 0 1 2 -2z",
  "code": "M16 18l6-6-6-6M8 6l-6 6 6 6",
  "mail": "M22 7l-8.991 5.727a2 2 0 0 1-2.009 0L2 7M4 4h16a2 2 0 0 1 2 2v12a2 2 0 0 1 -2 2h-16a2 2 0 0 1 -2 -2v-12a2 2 0 0 1 2 -2z",
  "message": "M22 17a2 2 0 0 1-2 2H6.828a2 2 0 0 0-1.414.586l-2.202 2.202A.71.71 0 0 1 2 21.286V5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2z",
  "chats": "M16 10a2 2 0 0 1-2 2H6.828a2 2 0 0 0-1.414.586l-2.202 2.202A.71.71 0 0 1 2 14.286V4a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2zM20 9a2 2 0 0 1 2 2v10.286a.71.71 0 0 1-1.212.502l-2.202-2.202A2 2 0 0 0 17.172 19H10a2 2 0 0 1-2-2v-1",
  "send": "M10.03 15.76a3 3 0 0 0-1.8-1.8l-5.71-2.08a1 1 0 0 1 .1-1.8l17-7a1 1 0 0 1 1.3 1.3l-7 17a1 1 0 0 1-1.86-.04zM20.7 3.3 9.34 14.66",
  "phone": "M13.832 16.568a1 1 0 0 0 1.213-.303l.355-.465A2 2 0 0 1 17 15h3a2 2 0 0 1 2 2v3a2 2 0 0 1-2 2A18 18 0 0 1 2 4a2 2 0 0 1 2-2h3a2 2 0 0 1 2 2v3a2 2 0 0 1-.8 1.6l-.468.351a1 1 0 0 0-.292 1.233 14 14 0 0 0 6.392 6.384",
  "calendar": "M8 2v3M16 2v3M5 3h14a2 2 0 0 1 2 2v14a2 2 0 0 1 -2 2h-14a2 2 0 0 1 -2 -2v-14a2 2 0 0 1 2 -2zM3 9h18",
  "clock": "M2 12a10 10 0 1 0 20 0a10 10 0 1 0 -20 0zM12 6v6l4 2",
  "notes": "M13.4 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-7.4M2 6h4M2 10h4M2 14h4M2 18h4M21.378 5.626a1 1 0 1 0-3.004-3.004l-5.01 5.012a2 2 0 0 0-.506.854l-.837 2.87a.5.5 0 0 0 .62.62l2.87-.837a2 2 0 0 0 .854-.506z",
  "file": "M6 22a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h8a2.4 2.4 0 0 1 1.704.706l3.588 3.588A2.4 2.4 0 0 1 20 8v12a2 2 0 0 1-2 2zM14 2v5a1 1 0 0 0 1 1h5M10 9H8M16 13H8M16 17H8",
  "book": "M12 5v16M20.001 19A2 2 0 0 0 22 17V5a2 2 0 0 0-1.999-2L16 3.002A5 5 0 0 0 12 5a5 5 0 0 0-4-2H4a2 2 0 0 0-2 2v12a2 2 0 0 0 1.999 2H8a5 5 0 0 1 4 2 5 5 0 0 1 4-2z",
  "search": "M21 21l-4.34-4.34M3 11a8 8 0 1 0 16 0a8 8 0 1 0 -16 0z",
  "cart": "M2.05 2.05l1.099-.028a1 1 0 0 1 1.008.815l2.69 14.347A1 1 0 0 0 7.83 18H18M4.563 5h16.435a1 1 0 0 1 .981 1.204l-1.026 6.226A2 2 0 0 1 18.962 14H6.25M16 20a2 2 0 1 0 4 0a2 2 0 1 0 -4 0zM6 20a2 2 0 1 0 4 0a2 2 0 1 0 -4 0z",
  "bookmark": "M17 3a2 2 0 0 1 2 2v15a1 1 0 0 1-1.496.868l-4.512-2.578a2 2 0 0 0-1.984 0l-4.512 2.578A1 1 0 0 1 5 20V5a2 2 0 0 1 2-2z",
  "link": "M11 6l1.5-1.5a5 5 0 0 1 8.415 3.51A5 5 0 0 1 19.5 11.5L18 13M13 18l-1.5 1.5a5 5 0 0 1-8.415-3.51A5 5 0 0 1 4.5 12.5L6 11M9 15l6-6",
  "rss": "M4 11a9 9 0 0 1 9 9M4 4a16 16 0 0 1 16 16M4 19a1 1 0 1 0 2 0a1 1 0 1 0 -2 0z",
  "news": "M15 18h-5M18 14h-8M4 22h16a2 2 0 0 0 2-2V4a2 2 0 0 0-2-2H8a2 2 0 0 0-2 2v16a2 2 0 0 1-4 0v-9a2 2 0 0 1 2-2h2M11 6h6a1 1 0 0 1 1 1v2a1 1 0 0 1 -1 1h-6a1 1 0 0 1 -1 -1v-2a1 1 0 0 1 1 -1z",
  "map": "M14.106 5.553a2 2 0 0 0 1.788 0l3.659-1.83A1 1 0 0 1 21 4.619v12.764a1 1 0 0 1-.553.894l-4.553 2.277a2 2 0 0 1-1.788 0l-4.212-2.106a2 2 0 0 0-1.788 0l-3.659 1.83A1 1 0 0 1 3 19.381V6.618a1 1 0 0 1 .553-.894l4.553-2.277a2 2 0 0 1 1.788 0zM15 5.764v15M9 3.236v15",
  "compass": "M2 12a10 10 0 1 0 20 0a10 10 0 1 0 -20 0zM16.24 7.76l-1.804 5.411a2 2 0 0 1-1.265 1.265L7.76 16.24l1.804-5.411a2 2 0 0 1 1.265-1.265z",
  "calculator": "M6 2h12a2 2 0 0 1 2 2v16a2 2 0 0 1 -2 2h-12a2 2 0 0 1 -2 -2v-16a2 2 0 0 1 2 -2zM8 6L16 6M16 14L16 18M16 10h.01M12 10h.01M8 10h.01M12 14h.01M8 14h.01M12 18h.01M8 18h.01",
  "palette": "M12 22a1 1 0 0 1 0-20 10 9 0 0 1 10 9 5 5 0 0 1-5 5h-2.25a1.75 1.75 0 0 0-1.4 2.8l.3.4a1.75 1.75 0 0 1-1.4 2.8zM13 6.5a0.5 0.5 0 1 0 1 0a0.5 0.5 0 1 0 -1 0zM17 10.5a0.5 0.5 0 1 0 1 0a0.5 0.5 0 1 0 -1 0zM6 12.5a0.5 0.5 0 1 0 1 0a0.5 0.5 0 1 0 -1 0zM8 7.5a0.5 0.5 0 1 0 1 0a0.5 0.5 0 1 0 -1 0z",
  "pen": "M18 13l-.654-4.736a4 4 0 0 0-2.756-3.266l-9.163-2.9a2 2 0 0 0-2.017.493l-.82.819a2 2 0 0 0-.492 2.017l2.9 9.163a4 4 0 0 0 3.266 2.756L13 18M18.648 12.352a1.205 1.205 0 0 1 1.704 0l1.296 1.296a1.205 1.205 0 0 1 0 1.704l-6.296 6.296a1.205 1.205 0 0 1-1.704 0l-1.296-1.296a1.205 1.205 0 0 1 0-1.704zM3 3l6.586 6.586M9 11a2 2 0 1 0 4 0a2 2 0 1 0 -4 0z",
  "brush": "M11 10l3 3M6.5 21A3.5 3.5 0 1 0 3 17.5a2.62 2.62 0 0 1-.708 1.792A1 1 0 0 0 3 21zM9.969 17.031 21.378 5.624a1 1 0 0 0-3.002-3.002L6.967 14.031",
  "todo": "M13 5h8M13 12h8M13 19h8M3 17l2 2 4-4M4 4h4a1 1 0 0 1 1 1v4a1 1 0 0 1 -1 1h-4a1 1 0 0 1 -1 -1v-4a1 1 0 0 1 1 -1z",
  "bot": "M12 8V4H8M6 8h12a2 2 0 0 1 2 2v8a2 2 0 0 1 -2 2h-12a2 2 0 0 1 -2 -2v-8a2 2 0 0 1 2 -2zM2 14h2M20 14h2M15 13v2M9 13v2",
  "brain": "M12 18V5M15 13a4.17 4.17 0 0 1-3-4 4.17 4.17 0 0 1-3 4M17.707 6.294A3 3 0 1 0 12 5a3 3 0 1 0-5.707 1.294M17.996 5.125a4 4 0 0 1 2.526 5.77M18 18a4 4 0 0 0 2-7.465M19.967 17.482a4 4 0 1 1-7.967.517 4 4 0 1 1-7.967-.517M6 18a4 4 0 0 1-2-7.465M6.004 5.125a4 4 0 0 0-2.526 5.77",
  "users": "M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2M16 3.128a4 4 0 0 1 0 7.744M22 21v-2a4 4 0 0 0-3-3.87M5 7a4 4 0 1 0 8 0a4 4 0 1 0 -8 0z",
  "user": "M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2M8 7a4 4 0 1 0 8 0a4 4 0 1 0 -8 0z",
  "gamepad": "M6 12L10 12M8 10L8 14M15 13L15.01 13M18 11L18.01 11M4 6h16a2 2 0 0 1 2 2v8a2 2 0 0 1 -2 2h-16a2 2 0 0 1 -2 -2v-8a2 2 0 0 1 2 -2z",
  "controller": "M6 11L10 11M8 9L8 13M15 12L15.01 12M18 10L18.01 10M17.32 5H6.68a4 4 0 0 0-3.978 3.59l-.017.152C2.604 9.416 2 14.456 2 16a3 3 0 0 0 3 3c1 0 1.5-.5 2-1l1.414-1.414A2 2 0 0 1 9.828 16h4.344a2 2 0 0 1 1.414.586L17 18c.5.5 1 1 2 1a3 3 0 0 0 3-3c0-1.545-.604-6.584-.685-7.258q-.01-.075-.017-.151A4 4 0 0 0 17.32 5",
  "dpad": "M11.146 15.854a1.207 1.207 0 0 1 1.708 0l1.56 1.56A2 2 0 0 1 15 18.828V21a1 1 0 0 1-1 1h-4a1 1 0 0 1-1-1v-2.172a2 2 0 0 1 .586-1.414zM18.828 15a2 2 0 0 1-1.414-.586l-1.56-1.56a1.207 1.207 0 0 1 0-1.708l1.56-1.56A2 2 0 0 1 18.828 9H21a1 1 0 0 1 1 1v4a1 1 0 0 1-1 1zM6.586 14.414A2 2 0 0 1 5.172 15H3a1 1 0 0 1-1-1v-4a1 1 0 0 1 1-1h2.172a2 2 0 0 1 1.414.586l1.56 1.56a1.207 1.207 0 0 1 0 1.708zM9 3a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2.172a2 2 0 0 1-.586 1.414l-1.56 1.56a1.207 1.207 0 0 1-1.708 0l-1.56-1.56A2 2 0 0 1 9 5.172z",
  "joystick": "M21 17a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v2a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2zM6 15v-2M12 15V9M9 6a3 3 0 1 0 6 0a3 3 0 1 0 -6 0z",
  "trophy": "M10 14.66V17a1 1 0 0 1-1 1 2 2 0 0 0-2 2v2M14 14.66V17a1 1 0 0 0 1 1 2 2 0 0 1 2 2v2M17.916 10H19.5A2.5 2.5 0 0 0 22 7.5V5a1 1 0 0 0-1-1h-3M4 22h16M6 9a6 6 0 0 0 12 0V3a1 1 0 0 0-1-1H7a1 1 0 0 0-1 1zM6.084 10H4.5A2.5 2.5 0 0 1 2 7.5V5a1 1 0 0 1 1-1h3",
  "swords": "M13 19l6-6M14.5 17.5 3.586 6.586A2 2 0 0 1 3 5.172V3h2.172a2 2 0 0 1 1.414.586L17.5 14.5M14.828 6.172l2.586-2.586A2 2 0 0 1 18.828 3H21v2.172a2 2 0 0 1-.586 1.414l-2.586 2.586M16 16l4 4M19 21l2-2M5 14l4 4M5 21l-2-2M7.5 16.5 4 20",
  "sword": "M11 19l-6-6M5 21l-2-2M8 16l-4 4M9.5 17.5 20.414 6.586A2 2 0 0 0 21 5.172V3h-2.172a2 2 0 0 0-1.414.586L6.5 14.5",
  "dice": "M5 3h14a2 2 0 0 1 2 2v14a2 2 0 0 1 -2 2h-14a2 2 0 0 1 -2 -2v-14a2 2 0 0 1 2 -2zM16 8h.01M8 8h.01M8 16h.01M16 16h.01M12 12h.01",
  "puzzle": "M15.39 4.39a1 1 0 0 0 1.68-.474 2.5 2.5 0 1 1 3.014 3.015 1 1 0 0 0-.474 1.68l1.683 1.682a2.414 2.414 0 0 1 0 3.414L19.61 15.39a1 1 0 0 1-1.68-.474 2.5 2.5 0 1 0-3.014 3.015 1 1 0 0 1 .474 1.68l-1.683 1.682a2.414 2.414 0 0 1-3.414 0L8.61 19.61a1 1 0 0 0-1.68.474 2.5 2.5 0 1 1-3.014-3.015 1 1 0 0 0 .474-1.68l-1.683-1.682a2.414 2.414 0 0 1 0-3.414L4.39 8.61a1 1 0 0 1 1.68.474 2.5 2.5 0 1 0 3.014-3.015 1 1 0 0 1-.474-1.68l1.683-1.682a2.414 2.414 0 0 1 3.414 0z",
  "ghost": "M15 10v1M7.528 20.472a1.6 1.6 0 0 1 2.277 0l1.057 1.056a1.6 1.6 0 0 0 2.276 0l1.057-1.056a1.6 1.6 0 0 1 2.277 0l1.114 1.114a1.4 1.4 0 0 0 2.414-1V10a8 8 0 0 0-16 0v10.586a1.4 1.4 0 0 0 2.414 1zM9 10v1",
  "crown": "M11.562 3.266a.5.5 0 0 1 .876 0L15.39 8.87a1 1 0 0 0 1.516.294L21.183 5.5a.5.5 0 0 1 .798.519l-2.834 10.246a1 1 0 0 1-.956.734H5.81a1 1 0 0 1-.957-.734L2.02 6.02a.5.5 0 0 1 .798-.519l4.276 3.664a1 1 0 0 0 1.516-.294zM5 21h14",
  "target": "M2 12a10 10 0 1 0 20 0a10 10 0 1 0 -20 0zM22 12L18 12M6 12L2 12M12 6L12 2M12 22L12 18",
  "heart": "M2 9.5a5.5 5.5 0 0 1 9.591-3.676.56.56 0 0 0 .818 0A5.49 5.49 0 0 1 22 9.5c0 2.29-1.5 4-3 5.5l-5.492 5.313a2 2 0 0 1-3 .019L5 15c-1.5-1.5-3-3.2-3-5.5",
  "shield": "M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z",
  "skull": "M12.5 17l-.5-1-.5 1zM15 22a1 1 0 0 0 1-1v-1a2 2 0 0 0 1.56-3.25 8 8 0 1 0-11.12 0A2 2 0 0 0 8 20v1a1 1 0 0 0 1 1zM14 12a1 1 0 1 0 2 0a1 1 0 1 0 -2 0zM8 12a1 1 0 1 0 2 0a1 1 0 1 0 -2 0z",
  "rocket": "M12 15v5s3.03-.55 4-2c1.08-1.62 0-5 0-5M4.5 16.5c-1.5 1.26-2 5-2 5s3.74-.5 5-2c.71-.84.7-2.13-.09-2.91a2.18 2.18 0 0 0-2.91-.09M9 12a22 22 0 0 1 2-3.95A12.88 12.88 0 0 1 22 2c0 2.72-.78 7.5-6 11a22.4 22.4 0 0 1-4 2zM9 12H4s.55-3.03 2-4c1.62-1.08 5 .05 5 .05",
  "flag": "M4 22V4a1 1 0 0 1 .4-.8A6 6 0 0 1 8 2c3 0 5 2 7.333 2q2 0 3.067-.8A1 1 0 0 1 20 4v10a1 1 0 0 1-.4.8A6 6 0 0 1 16 16c-3 0-5-2-8-2a6 6 0 0 0-4 1.528",
  "gem": "M10.5 3 8 9l4 13 4-13-2.5-6M17 3a2 2 0 0 1 1.6.8l3 4a2 2 0 0 1 .013 2.382l-7.99 10.986a2 2 0 0 1-3.247 0l-7.99-10.986A2 2 0 0 1 2.4 7.8l2.998-3.997A2 2 0 0 1 7 3zM2 9h20",
  "party": "M10 2.015a3 3 0 0 1 .836 3.216M14.53 8.849c0-.798.37-1.596 1.755-1.596 1.126 0 1.855-.515 1.855-1.684C18.153 2.948 20.6 2 22 2M15 2h.01M21 16h.01M22 11.764a3 3 0 0 0-4.246.247M22 7h.01M3.828 15.828 8.13 20.13M5.46 11.462l7.001 7M6 3h.01M6.591 8.465a1 1 0 0 1 1.585-.249l7.595 7.454a1 1 0 0 1-.341 1.646l-12.134 4.68A1 1 0 0 1 2 20.713L6.54 8.579z",
  "smile": "M15 10V9M16.472 15a6 6 0 0 1-8.943 0M9 10V9M2 12a10 10 0 1 0 20 0a10 10 0 1 0 -20 0z",
  "monitor": "M4 3h16a2 2 0 0 1 2 2v10a2 2 0 0 1 -2 2h-16a2 2 0 0 1 -2 -2v-10a2 2 0 0 1 2 -2zM8 21L16 21M12 17L12 21",
  "cpu": "M12 20v2M12 2v2M17 20v2M17 2v2M2 12h2M2 17h2M2 7h2M20 12h2M20 17h2M20 7h2M7 20v2M7 2v2M6 4h12a2 2 0 0 1 2 2v12a2 2 0 0 1 -2 2h-12a2 2 0 0 1 -2 -2v-12a2 2 0 0 1 2 -2zM9 8h6a1 1 0 0 1 1 1v6a1 1 0 0 1 -1 1h-6a1 1 0 0 1 -1 -1v-6a1 1 0 0 1 1 -1z",
  "folder": "M20 20a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.9a2 2 0 0 1-1.69-.9L9.6 3.9A2 2 0 0 0 7.93 3H4a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2Z",
  "power": "M12 2v10M18.4 6.6a9 9 0 1 1-12.77.04",
  "lock": "M5 11h14a2 2 0 0 1 2 2v7a2 2 0 0 1 -2 2h-14a2 2 0 0 1 -2 -2v-7a2 2 0 0 1 2 -2zM7 11V7a5 5 0 0 1 10 0v4",
  "gauge": "M12 14l4-4M3.34 19a10 10 0 1 1 17.32 0",
  "cloud": "M17.5 19H9a7 7 0 1 1 6.71-9h1.79a4.5 4.5 0 1 1 0 9",
  "bolt": "M15.914 4a1.5 1.5 0 0 0-2.474-1.561l-9 9A1.5 1.5 0 0 0 5.5 14h4.002a.5.5 0 0 1 .471.666L8.086 20a1.5 1.5 0 0 0 2.475 1.56l9-9A1.5 1.5 0 0 0 18.5 10h-3.997a.5.5 0 0 1-.472-.667z",
  "gear": "M9.671 4.136a2.34 2.34 0 0 1 4.659 0 2.34 2.34 0 0 0 3.319 1.915 2.34 2.34 0 0 1 2.33 4.033 2.34 2.34 0 0 0 0 3.831 2.34 2.34 0 0 1-2.33 4.033 2.34 2.34 0 0 0-3.319 1.915 2.34 2.34 0 0 1-4.659 0 2.34 2.34 0 0 0-3.32-1.915 2.34 2.34 0 0 1-2.33-4.033 2.34 2.34 0 0 0 0-3.831A2.34 2.34 0 0 1 6.35 6.051a2.34 2.34 0 0 0 3.319-1.915M9 12a3 3 0 1 0 6 0a3 3 0 1 0 -6 0z",
  "laptop": "M18 5a2 2 0 0 1 2 2v8.526a2 2 0 0 0 .212.897l1.068 2.127a1 1 0 0 1-.9 1.45H3.62a1 1 0 0 1-.9-1.45l1.068-2.127A2 2 0 0 0 4 15.526V7a2 2 0 0 1 2-2zM20.054 15.987H3.946",
  "keyboard": "M10 8h.01M12 12h.01M14 8h.01M16 12h.01M18 8h.01M6 8h.01M7 16h10M8 12h.01M4 4h16a2 2 0 0 1 2 2v12a2 2 0 0 1 -2 2h-16a2 2 0 0 1 -2 -2v-12a2 2 0 0 1 2 -2z",
  "mouse": "M12 2h0a7 7 0 0 1 7 7v6a7 7 0 0 1 -7 7h-0a7 7 0 0 1 -7 -7v-6a7 7 0 0 1 7 -7zM12 6v4",
  "drive": "M10 16h.01M2.212 11.577a2 2 0 0 0-.212.896V18a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-5.527a2 2 0 0 0-.212-.896L18.55 5.11A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11zM21.946 12.013H2.054M6 16h.01",
  "ram": "M12 12v-2M12 18v-2M16 12v-2M16 18v-2M2 11h1.5M20 18v-2M20.5 11H22M4 18v-2M8 12v-2M8 18v-2M4 6h16a2 2 0 0 1 2 2v6a2 2 0 0 1 -2 2h-16a2 2 0 0 1 -2 -2v-6a2 2 0 0 1 2 -2z",
  "server": "M4 2h16a2 2 0 0 1 2 2v4a2 2 0 0 1 -2 2h-16a2 2 0 0 1 -2 -2v-4a2 2 0 0 1 2 -2zM4 14h16a2 2 0 0 1 2 2v4a2 2 0 0 1 -2 2h-16a2 2 0 0 1 -2 -2v-4a2 2 0 0 1 2 -2zM6 6L6.01 6M6 18L6.01 18",
  "database": "M3 5a9 3 0 1 0 18 0a9 3 0 1 0 -18 0zM3 5v14a9 3 0 0 0 18 0V5M3 12a9 3 0 0 0 18 0",
  "wifi": "M12 20h.01M2 8.82a15 15 0 0 1 20 0M5 12.859a10 10 0 0 1 14 0M8.5 16.429a5 5 0 0 1 7 0",
  "wifi-off": "M12 20h.01M8.5 16.429a5 5 0 0 1 7 0M5 12.859a10 10 0 0 1 5.17-2.69M19 12.859a10 10 0 0 0-2.007-1.523M2 8.82a15 15 0 0 1 4.177-2.643M22 8.82a15 15 0 0 0-11.288-3.764M2 2l20 20",
  "bluetooth": "M7 7l10 10-5 5V2l5 5L7 17",
  "battery": "M10 10v4M14 10v4M22 14v-4M6 10v4M4 6h12a2 2 0 0 1 2 2v8a2 2 0 0 1 -2 2h-12a2 2 0 0 1 -2 -2v-8a2 2 0 0 1 2 -2z",
  "plug": "M12 22v-5M15 8V2M17 8a1 1 0 0 1 1 1v4a4 4 0 0 1-4 4h-4a4 4 0 0 1-4-4V9a1 1 0 0 1 1-1zM9 8V2",
  "printer": "M6 18H4a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-2M6 9V3a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v6M7 14h10a1 1 0 0 1 1 1v6a1 1 0 0 1 -1 1h-10a1 1 0 0 1 -1 -1v-6a1 1 0 0 1 1 -1z",
  "usb": "M9 7a1 1 0 1 0 2 0a1 1 0 1 0 -2 0zM3 20a1 1 0 1 0 2 0a1 1 0 1 0 -2 0zM4.7 19.3 19 5M21 3l-3 1 2 2ZM9.26 7.68 5 12l2 5M10 14l5 2 3.5-3.5M18 12l1-1 1 1-1 1Z",
  "refresh": "M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8M21 3v5h-5M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16M8 16H3v5",
  "undo": "M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8M3 3v5h5",
  "download": "M12 15V3M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M7 10l5 5 5-5",
  "upload": "M12 3v12M17 8l-5-5-5 5M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4",
  "trash": "M10 11v6M14 11v6M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2",
  "copy": "M10 8h10a2 2 0 0 1 2 2v10a2 2 0 0 1 -2 2h-10a2 2 0 0 1 -2 -2v-10a2 2 0 0 1 2 -2zM4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2",
  "clipboard": "M9 2h6a1 1 0 0 1 1 1v2a1 1 0 0 1 -1 1h-6a1 1 0 0 1 -1 -1v-2a1 1 0 0 1 1 -1zM16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2",
  "sliders": "M10 5H3M12 19H3M14 3v4M16 17v4M21 12h-9M21 19h-5M21 5h-7M8 10v4M8 12H3",
  "unlock": "M5 11h14a2 2 0 0 1 2 2v7a2 2 0 0 1 -2 2h-14a2 2 0 0 1 -2 -2v-7a2 2 0 0 1 2 -2zM7 11V7a5 5 0 0 1 9.9-1",
  "key": "M2 21l9.6-9.6M7.5 15.5l2.3 2.3a1 1 0 0 1 0 1.4l-2.1 2.1a1 1 0 0 1-1.4 0L4 19M10 7.5a5.5 5.5 0 1 0 11 0a5.5 5.5 0 1 0 -11 0z",
  "log-out": "M16 17l5-5-5-5M21 12H9M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4",
  "moon": "M20.985 12.486a9 9 0 1 1-9.473-9.472c.405-.022.617.46.402.803a6 6 0 0 0 8.268 8.268c.344-.215.825-.004.803.401",
  "eye": "M2.062 12.348a1 1 0 0 1 0-.696 10.75 10.75 0 0 1 19.876 0 1 1 0 0 1 0 .696 10.75 10.75 0 0 1-19.876 0M9 12a3 3 0 1 0 6 0a3 3 0 1 0 -6 0z",
  "eye-off": "M10.733 5.076a10.744 10.744 0 0 1 11.205 6.575 1 1 0 0 1 0 .696 10.8 10.8 0 0 1-1.444 2.49M14.084 14.158a3 3 0 0 1-4.242-4.242M17.479 17.499a10.75 10.75 0 0 1-15.417-5.151 1 1 0 0 1 0-.696 10.75 10.75 0 0 1 4.446-5.143M2 2l20 20",
  "bell": "M10.268 21a2 2 0 0 0 3.464 0M3.262 15.326A1 1 0 0 0 4 17h16a1 1 0 0 0 .74-1.673C19.41 13.956 18 12.499 18 8A6 6 0 0 0 6 8c0 4.499-1.411 5.956-2.738 7.326",
  "bell-off": "M10.268 21a2 2 0 0 0 3.464 0M17 17H4a1 1 0 0 1-.74-1.673C4.59 13.956 6 12.499 6 8a6 6 0 0 1 .258-1.742M2 2l20 20M8.668 3.01A6 6 0 0 1 18 8c0 2.687.77 4.653 1.707 6.05",
  "maximize": "M8 3H5a2 2 0 0 0-2 2v3M21 8V5a2 2 0 0 0-2-2h-3M3 16v3a2 2 0 0 0 2 2h3M16 21h3a2 2 0 0 0 2-2v-3",
  "minimize": "M8 3v3a2 2 0 0 1-2 2H3M21 8h-3a2 2 0 0 1-2-2V3M3 16h3a2 2 0 0 1 2 2v3M16 21v-3a2 2 0 0 1 2-2h3",
  "grid": "M4 3h5a1 1 0 0 1 1 1v5a1 1 0 0 1 -1 1h-5a1 1 0 0 1 -1 -1v-5a1 1 0 0 1 1 -1zM15 3h5a1 1 0 0 1 1 1v5a1 1 0 0 1 -1 1h-5a1 1 0 0 1 -1 -1v-5a1 1 0 0 1 1 -1zM15 14h5a1 1 0 0 1 1 1v5a1 1 0 0 1 -1 1h-5a1 1 0 0 1 -1 -1v-5a1 1 0 0 1 1 -1zM4 14h5a1 1 0 0 1 1 1v5a1 1 0 0 1 -1 1h-5a1 1 0 0 1 -1 -1v-5a1 1 0 0 1 1 -1z",
  "app": "M4 4h16a2 2 0 0 1 2 2v12a2 2 0 0 1 -2 2h-16a2 2 0 0 1 -2 -2v-12a2 2 0 0 1 2 -2zM6 8h.01M10 8h.01M14 8h.01",
  "scan": "M3 7V5a2 2 0 0 1 2-2h2M17 3h2a2 2 0 0 1 2 2v2M21 17v2a2 2 0 0 1-2 2h-2M7 21H5a2 2 0 0 1-2-2v-2",
  "home": "M15 21v-8a1 1 0 0 0-1-1h-4a1 1 0 0 0-1 1v8M3 10a2 2 0 0 1 .709-1.528l7-6a2 2 0 0 1 2.582 0l7 6A2 2 0 0 1 21 10v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z",
  "star": "M11.525 2.295a.53.53 0 0 1 .95 0l2.31 4.679a2.12 2.12 0 0 0 1.595 1.16l5.166.756a.53.53 0 0 1 .294.904l-3.736 3.638a2.12 2.12 0 0 0-.611 1.878l.882 5.14a.53.53 0 0 1-.771.56l-4.618-2.428a2.12 2.12 0 0 0-1.973 0L6.396 21.01a.53.53 0 0 1-.77-.56l.881-5.139a2.12 2.12 0 0 0-.611-1.879L2.16 9.795a.53.53 0 0 1 .294-.906l5.165-.755a2.12 2.12 0 0 0 1.597-1.16z",
  "bulb": "M15 14c.2-1 .7-1.7 1.5-2.5 1-.9 1.5-2.2 1.5-3.5A6 6 0 0 0 6 8c0 1 .2 2.2 1.5 3.5.7.7 1.3 1.5 1.5 2.5M9 18h6M10 22h4",
  "lamp": "M12 12v6M4.077 10.615A1 1 0 0 0 5 12h14a1 1 0 0 0 .923-1.385l-3.077-7.384A2 2 0 0 0 15 2H9a2 2 0 0 0-1.846 1.23ZM8 20a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v1a1 1 0 0 1-1 1H9a1 1 0 0 1-1-1z",
  "coffee": "M10 2v2M14 2v2M16 8a1 1 0 0 1 1 1v8a4 4 0 0 1-4 4H7a4 4 0 0 1-4-4V9a1 1 0 0 1 1-1h14a4 4 0 1 1 0 8h-1M6 2v2",
  "pizza": "M12 14l-1 1M13.75 18.25l-1.25 1.42M17.775 5.654a15.68 15.68 0 0 0-12.121 12.12M18.8 9.3a1 1 0 0 0 2.1 7.7M21.964 20.732a1 1 0 0 1-1.232 1.232l-18-5a1 1 0 0 1-.695-1.232A19.68 19.68 0 0 1 15.732 2.037a1 1 0 0 1 1.232.695z",
  "food": "M3 2v7c0 1.1.9 2 2 2h4a2 2 0 0 0 2-2V2M7 2v20M21 15V2a5 5 0 0 0-5 5v6c0 1.1.9 2 2 2zm0 0v7",
  "fan": "M10.827 16.379a6.082 6.082 0 0 1-8.618-7.002l5.412 1.45a6.082 6.082 0 0 1 7.002-8.618l-1.45 5.412a6.082 6.082 0 0 1 8.618 7.002l-5.412-1.45a6.082 6.082 0 0 1-7.002 8.618zM12 12v.01",
  "thermometer": "M14 4v10.54a4 4 0 1 1-4 0V4a2 2 0 0 1 4 0",
  "sun": "M8 12a4 4 0 1 0 8 0a4 4 0 1 0 -8 0zM12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41",
  "rain": "M4 14.899A7 7 0 1 1 15.71 8h1.79a4.5 4.5 0 0 1 2.5 8.242M16 14v6M8 14v6M12 16v6",
  "umbrella": "M12 13v7a2 2 0 0 0 4 0M12 2v2M20.992 13a1 1 0 0 0 .97-1.274 10.284 10.284 0 0 0-19.923 0A1 1 0 0 0 3 13z",
  "car": "M19 17h2c.6 0 1-.4 1-1v-3c0-.9-.7-1.7-1.5-1.9C18.7 10.6 16 10 16 10s-1.3-1.4-2.2-2.3c-.5-.4-1.1-.7-1.8-.7H5c-.6 0-1.1.4-1.4.9l-1.4 2.9A3.7 3.7 0 0 0 2 12v4c0 .6.4 1 1 1h2M5 17a2 2 0 1 0 4 0a2 2 0 1 0 -4 0zM9 17h6M15 17a2 2 0 1 0 4 0a2 2 0 1 0 -4 0z",
  "plane": "M17.8 19.2 16 11l3.5-3.5C21 6 21.5 4 21 3c-1-.5-3 0-4.5 1.5L13 8 4.8 6.2c-.5-.1-.9.1-1.1.5l-.3.5c-.2.5-.1 1 .3 1.3L9 12l-2 3H4l-1 1 3 2 2 3 1-1v-3l3-2 3.5 5.3c.3.4.8.5 1.3.3l.5-.2c.4-.3.6-.7.5-1.2",
  "dog": "M11.25 16.25h1.5L12 17zM16 14v.5M4.42 11.247A13.2 13.2 0 0 0 4 14.556C4 18.728 7.582 21 12 21s8-2.272 8-6.444a11.7 11.7 0 0 0-.493-3.309M8 14v.5M8.5 8.5c-.384 1.05-1.083 2.028-2.344 2.5-1.931.722-3.576-.297-3.656-1-.113-.994 1.177-6.53 4-7 1.923-.321 3.651.845 3.651 2.235A7.5 7.5 0 0 1 14 5.277c0-1.39 1.844-2.598 3.767-2.277 2.823.47 4.113 6.006 4 7-.08.703-1.725 1.722-3.656 1-1.261-.472-1.855-1.45-2.239-2.5",
  "cat": "M12 5c.67 0 1.35.09 2 .26 1.78-2 5.03-2.84 6.42-2.26 1.4.58-.42 7-.42 7 .57 1.07 1 2.24 1 3.44C21 17.9 16.97 21 12 21s-9-3-9-7.56c0-1.25.5-2.4 1-3.44 0 0-1.89-6.42-.5-7s4.72.23 6.5 2.23A9 9 0 0 1 12 5M8 14v.5M16 14v.5M11.25 16.25h1.5L12 17z",
  "leaf": "M11 20a10 10 0 0 0 10-10 25.9 25.9 0 0 0-1.04-7.281 1 1 0 0 0-1.755-.325C15.833 5.5 13 5.5 9.8 6.1A7 7 0 0 0 11 20M2 21a5 5 0 0 1 2.911-4.544C7.613 15.212 8.351 15.24 11 13",
  "flame": "M12 3q1 4 4 6.5t3 5.5a1 1 0 0 1-14 0 5 5 0 0 1 1-3 1 1 0 0 0 5 0c0-2-1.5-3-1.5-5q0-2 2.5-4",
  "droplet": "M12 22a7 7 0 0 0 7-7c0-2-1-3.9-3-5.5s-3.5-4-4-6.5c-.5 2.5-2 4.9-4 6.5S5 13 5 15a7 7 0 0 0 7 7",
  "timer": "M10 2L14 2M12 14L15 11M4 14a8 8 0 1 0 16 0a8 8 0 1 0 -16 0z",
  "alarm": "M4 13a8 8 0 1 0 16 0a8 8 0 1 0 -16 0zM12 9v4l2 2M5 3 2 6M22 6l-3-3M6.38 18.7 4 21M17.64 18.67 20 21",
  "gift": "M12 7v14M20 11v8a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2v-8M7.5 7a1 1 0 0 1 0-5A4.8 8 0 0 1 12 7a4.8 8 0 0 1 4.5-5 1 1 0 0 1 0 5M4 7h16a1 1 0 0 1 1 1v2a1 1 0 0 1 -1 1h-16a1 1 0 0 1 -1 -1v-2a1 1 0 0 1 1 -1z",
  "shirt": "M20.38 3.46 16 2a4 4 0 0 1-8 0L3.62 3.46a2 2 0 0 0-1.34 2.23l.58 3.47a1 1 0 0 0 .99.84H6v10c0 1.1.9 2 2 2h8a2 2 0 0 0 2-2V10h2.15a1 1 0 0 0 .99-.84l.58-3.47a2 2 0 0 0-1.34-2.23",
  "dumbbell": "M17.596 12.768a2 2 0 1 0 2.829-2.829l-1.768-1.767a2 2 0 0 0 2.828-2.829l-2.828-2.828a2 2 0 0 0-2.829 2.828l-1.767-1.768a2 2 0 1 0-2.829 2.829zM2.5 21.5l1.4-1.4M20.1 3.9l1.4-1.4M5.343 21.485a2 2 0 1 0 2.829-2.828l1.767 1.768a2 2 0 1 0 2.829-2.829l-6.364-6.364a2 2 0 1 0-2.829 2.829l1.768 1.767a2 2 0 0 0-2.828 2.829zM9.6 14.4l4.8-4.8",
  "plus": "M5 12h14M12 5v14",
  "minus": "M5 12h14",
  "check": "M20 6 9 17l-5-5",
  "cross": "M18 6 6 18M6 6l12 12",
  "up": "M5 12l7-7 7 7M12 19V5",
  "down": "M12 5v14M19 12l-7 7-7-7",
  "left": "M12 19l-7-7 7-7M19 12H5",
  "right": "M5 12h14M12 5l7 7-7 7",
  "circle": "M2 12a10 10 0 1 0 20 0a10 10 0 1 0 -20 0z",
  "triangle": "M13.73 4a2 2 0 0 0-3.46 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3Z",
  "hash": "M4 9L20 9M4 15L20 15M10 3L8 21M16 3L14 21",
  "info": "M2 12a10 10 0 1 0 20 0a10 10 0 1 0 -20 0zM12 16v-4M12 8h.01",
  "help": "M2 12a10 10 0 1 0 20 0a10 10 0 1 0 -20 0zM9 9.5a3 2.5 0 0 1 6 0c0 2-2 2-3 3.5M12 17h.01",
  "warning": "M21.73 18l-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3M12 9v4M12 17h.01",
  "wand": "M21.64 3.64l-1.28-1.28a1.21 1.21 0 0 0-1.72 0L2.36 18.64a1.21 1.21 0 0 0 0 1.72l1.28 1.28a1.2 1.2 0 0 0 1.72 0L21.64 5.36a1.2 1.2 0 0 0 0-1.72M14 7l3 3M5 6v4M19 14v4M10 2v2M7 8H3M21 16h-4M11 3H9"
};

// Builds an element: el("button", {class: "ghost", onclick: f}, "Save").
// Text always goes in as text, never as HTML, so a label like "<b>" shows as typed.
function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(attrs)) {
    if (value === undefined || value === null || value === false) continue;
    if (name.startsWith("on")) node.addEventListener(name.slice(2), value);
    else if (name === "style" && typeof value === "object") Object.assign(node.style, value);
    else if (name in node && name !== "list") node[name] = value;
    else node.setAttribute(name, value === true ? "" : value);
  }
  for (const child of children.flat()) {
    if (child !== null && child !== undefined && child !== false)
      node.append(child instanceof Node ? child : String(child));
  }
  return node;
}

// An icon as an SVG element, in any colour and size.
function icon(name, color, size = 18, width = 2) {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  for (const [k, v] of Object.entries({width: size, height: size, viewBox: "0 0 24 24", fill: "none",
      stroke: color, "stroke-width": width, "stroke-linecap": "round", "stroke-linejoin": "round",
      "aria-hidden": "true", class: "icon"})) svg.setAttribute(k, v);
  const path = document.createElementNS(ns, "path");
  path.setAttribute("d", ICONS[name] || ICONS.bolt);
  svg.append(path);
  return svg;
}

const $ = (id) => document.getElementById(id);

// Swaps everything inside an element for new children. Skips the false and null
// that "condition && el(...)" leaves behind, so a part can be shown or not.
function fill(node, ...children) {
  node.replaceChildren(...children.flat().filter((c) => c !== null && c !== undefined && c !== false));
}

// Every call to the relay. The X-Clamshell header tells it the request comes
// from this page (another website can't add it).
async function api(method, path, body, contentType = "application/json") {
  const response = await fetch(path, {
    method,
    headers: {"X-Clamshell": "1", "Content-Type": contentType},
    body: body === undefined ? undefined : contentType === "application/json" ? JSON.stringify(body) : body,
  });
  const data = await response.json().catch(() => ({}));
  return {ok: response.ok, status: response.status, data};
}

let toastTimer;
function toast(text, bad = false) {
  const box = $("toast");
  box.textContent = text;
  box.className = bad ? "toast bad" : "toast";
  box.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (box.hidden = true), 3500);
}

// Turns "Mute Discord!" into "mute-discord", the shape the relay wants for ids.
function slugify(text) {
  return text.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 20) || "button";
}

// A fresh id that no button (or page, with pages=true) uses yet: "mute", "mute-2", ...
// "except" leaves one button out, so a button renaming itself doesn't count its own id.
function uniqueId(base, pages = false, except = null) {
  const taken = new Set(pages ? state.config.pages.map((p) => p.id)
                              : allButtons().filter((b) => b !== except).map((b) => b.id));
  let id = base;
  for (let n = 2; taken.has(id); n++) id = `${base}-${n}`;
  return id;
}

const ID_RE = /^[a-z0-9_-]{1,24}$/;
const ASK_FIRST_TYPES = ["launch", "hotkey"];   // as in config.py
const KEY_NAMES = {x: "X", y: "Y", select: "SELECT", up: "D-pad up", down: "D-pad down"};
const TYPE_NAMES = {
  launch: "Open an app", website: "Open a website", hotkey: "Press keys",
  media: "Media key", volume: "Volume", audio_output: "Switch audio output", page: "Go to page",
};
const PANEL_INFO = {
  status: ["Status", "gauge", "CPU, GPU, memory, network, disks and the time"],
  media: ["Media", "music", "What's playing, with the Media page on the bottom screen"],
  claude: ["Claude", "chat", "The chat. Always on: holding A brings it up"],
  wallpaper: ["Wallpaper", "camera", "Your wallpaper with a big clock"],
};
const TILE_INFO = {badge: "Badge", tinted: "Tinted", solid: "Solid", outline: "Outline"};
const STATUS_INFO = {cards: "Cards", rings: "Rings", minimal: "Minimal"};
const COLOR_NAMES = {bg: "Top screen background", bottom: "Bottom screen background", surface: "Cards and tiles",
                     line: "Lines", text: "Text", muted: "Quiet text", accent: "Accent", bar: "Bottom bar",
                     bar_text: "Bottom bar icons and text"};
const RING_DEFAULTS = {track: "", track_alpha: 100, fill: "", centre: "", centre_alpha: 0, glass: false};
// Colours a theme may leave out: they copy another one (as EXTRA_COLORS in theme.py).
const EXTRA_COLORS = {bottom: "bg", bar_text: "muted"};

function withExtras(colors) {
  const all = {...colors};
  for (const [key, like] of Object.entries(EXTRA_COLORS)) if (!all[key]) all[key] = all[like];
  return all;
}


// ---- Colours (the same sums as theme.py) ----

function rgb(hex) {
  return [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));
}

function toHex(parts) {
  return "#" + parts.map((c) => Math.max(0, Math.min(255, Math.round(c))).toString(16).padStart(2, "0")).join("").toUpperCase();
}

// A mix of two colours: amount 0 is all a, 1 is all b.
function mix(a, b, amount) {
  const x = rgb(a), y = rgb(b);
  return toHex(x.map((c, i) => c + (y[i] - c) * amount));
}

function luminance(hex) {
  const [r, g, b] = rgb(hex).map((c) => {
    c /= 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function contrast(a, b) {
  const [hi, lo] = [luminance(a), luminance(b)].sort((p, q) => q - p);
  return (hi + 0.05) / (lo + 0.05);
}

function onColor(hex) {
  return contrast(hex, "#14161B") >= contrast(hex, "#FFFFFF") ? "#14161B" : "#FFFFFF";
}

// The colours of a theme by its id, or of the one that is on now.
function themeColors(id = state.theme && state.theme.theme) {
  return withExtras(baseColors(id));
}

function baseColors(id) {
  const look = state.look;
  if (!look) return {bg: "#12151C", surface: "#1B1F29", line: "#2A2F3B", text: "#E8EAF0",
                     muted: "#9AA3B5", accent: "#FF8A3D", bar: "#0C0E13"};
  if (look.presets[id]) return look.presets[id];
  if (id === "wallpaper" && look.wallpaper_colors) return look.wallpaper_colors;
  if (id === "custom") return state.theme.custom;
  const saved = state.theme.saved.find((s) => s.id === id);
  return saved ? saved.colors : look.presets.dark;
}

function themeName(id) {
  if (state.look.presets[id]) return state.look.presets[id].name;
  if (id === "wallpaper") return "Match wallpaper";
  if (id === "custom") return "Custom";
  const saved = state.theme.saved.find((s) => s.id === id);
  return saved ? saved.name : id;
}

// A page's or button's own colour, or the theme's accent when it has none.
function colorOf(thing) {
  return hexOf(thing.color) || themeColors().accent;
}

function defaultIcon(action) {   // as config.default_icon()
  const kind = action && action.type;
  if (kind === "media") return {next: "next", previous: "prev"}[action.key] || "pause";
  if (kind === "volume") return {up: "vol-up", down: "vol-down"}[action.change] || "volume";
  return {launch: "window", website: "globe", hotkey: "bolt", audio_output: "headphones", page: "star"}[kind] || "bolt";
}


// ---- Loading, saving and changes ----

function allButtons() {
  return state.config.pages.flatMap((page) => page.buttons || []);
}

function configDirty() {
  return JSON.stringify(state.config) !== state.saved;
}

function themeDirty() {
  return Boolean(state.theme) && JSON.stringify(state.theme) !== state.themeSaved;
}

function isDirty() {
  return configDirty() || themeDirty();
}

// Call after every edit: redraws everything and lights up the Save button.
function changed() {
  render();
}

async function load() {
  const {ok, data} = await api("GET", "/api/config");
  if (!ok) {
    toast(data.error || "Couldn't load config.json", true);
    return;
  }
  state.config = data.config;
  state.version = data.version;
  state.options = data.options;
  // Fill in what the relay assumes when it's missing, before taking the "saved" copy.
  state.config.pages.forEach((page, i) => {
    page.buttons = page.buttons || [];
    page.icon = page.icon || (i === 0 ? "home" : "star");
    page.buttons.forEach((b) => (b.icon = b.icon || defaultIcon(b.action)));
  });
  state.config.keys = state.config.keys || {y: "type"};
  state.config.outputs = state.config.outputs || [];
  state.config.panels = state.config.panels || [...state.options.panels];
  state.saved = JSON.stringify(state.config);
  state.page = Math.min(state.page, state.config.pages.length - 1);
  state.slot = null;
  state.editPage = false;
  await loadTheme();
  $("banner").hidden = true;
  $("problems").hidden = true;
  render();
}

function takeLook(data) {
  state.look = data;
  state.theme = data.theme;
  state.themeVersion = data.version;
  state.themeSaved = JSON.stringify(state.theme);
}

async function loadTheme() {
  const {ok, data} = await api("GET", "/api/theme").catch(() => ({ok: false}));
  if (ok) takeLook(data);
}

async function save() {
  if (!isDirty()) return;
  const problems = [];
  let conflict = false;
  if (configDirty()) {
    // Buttons in slot order, so the relay's "button 3" means the third slot used.
    state.config.pages.forEach((page) => page.buttons.sort((a, b) => a.slot - b.slot));
    const {ok, status, data} = await api("PUT", "/api/config", {config: state.config, version: state.version});
    if (ok) {
      state.version = data.version;
      state.saved = JSON.stringify(state.config);
    } else if (status === 409) conflict = true;
    else problems.push(...(data.problems || [data.error || "Something went wrong"]));
  }
  if (themeDirty()) {
    const {ok, status, data} = await api("PUT", "/api/theme", {theme: state.theme, version: state.themeVersion});
    if (ok) takeLook(data);
    else if (status === 409) conflict = true;
    else problems.push(...(data.problems || [data.error || "Something went wrong"]).map((p) => `Theme: ${p}`));
  }
  if (conflict) {
    $("banner").hidden = false;
    toast("Not saved: a file changed on the PC.", true);
  } else if (problems.length) {
    fill($("problem-list"), problems.map((p) => el("li", {}, p)));
    $("problems").hidden = false;
  } else {
    $("problems").hidden = true;
    toast("Saved. The 3DS has it now.");
  }
  render();
}

// Every 2 seconds: who's online, the pairing code, and whether a file changed on disk.
async function poll() {
  const {ok, data} = await api("GET", "/api/status").catch(() => ({ok: false}));
  if (!ok) {
    $("pc").textContent = "Relay not running";
    return;
  }
  const first = state.status === null;
  const chatWas = state.status && state.status.chat;
  state.status = data;
  if (first && data.setup && state.tab === "deck") showTab("setup");   // nothing paired yet
  if (first || chatWas !== data.chat) { renderClaude(); renderSettings(); }
  renderSetup();
  $("pc").textContent = `${data.pc}, relay ${data.relay}`;
  const online = data.devices.filter((d) => d.online).length;
  $("online").textContent = online;
  $("online").className = online ? "pill on" : "pill";
  $("conn").textContent = online ? `3DS connected` : "3DS not connected";
  $("conn").className = online ? "conn on" : "conn";
  const outdated = state.config && (data.version !== state.version ||
                   (state.theme && data.theme_version !== state.themeVersion));
  if (outdated) {
    if (isDirty()) $("banner").hidden = false;   // ask before throwing edits away
    else {
      await load();
      toast("Loaded the new settings from the PC.");
    }
  }
  renderPairing();
}


// ---- Deck: the page pills ----

function currentPage() {
  return state.config.pages[state.page];
}

function renderPageTabs() {
  const pills = state.config.pages.map((page, i) => {
    const color = colorOf(page);
    const on = i === state.page;
    return el("button", {
      class: "page-pill",
      style: on ? {background: color + "2E", borderColor: color + "70", color} : {},
      title: on ? "Edit this page's name, icon and colour" : `Show ${page.name}`,
      onclick: () => {
        if (on) { state.editPage = true; state.slot = null; }
        else { state.page = i; state.slot = null; state.editPage = false; }
        render();
      },
      // A button dropped on a pill moves to that page.
      ondragover: (e) => { e.preventDefault(); e.currentTarget.classList.add("drop"); },
      ondragleave: (e) => e.currentTarget.classList.remove("drop"),
      ondrop: (e) => { e.preventDefault(); moveToPage(Number(e.dataTransfer.getData("text/plain")), i); },
    }, el("span", {class: "chip", style: {background: color + "24", border: `1px solid ${color}70`}}, icon(page.icon, color, 15)),
       page.name || page.id,
       el("span", {class: "count"}, `${page.buttons.length}/${slotCount(page)}`));
  });
  const full = state.config.pages.length >= state.options.max_pages;
  pills.push(el("button", {class: "add-page", disabled: full, onclick: addPage}, "+ Page"));
  fill($("page-tabs"), ...pills);
}

function gridSize(page) {
  const [cols, rows] = (page.grid || "3x2").split("x").map(Number);
  return {cols, rows};
}

function slotCount(page) {
  const {cols, rows} = gridSize(page);
  return cols * rows;
}

function addPage() {
  const name = `Page ${state.config.pages.length + 1}`;
  state.config.pages.push({id: uniqueId(slugify(name), true), name, grid: "3x2", icon: "star", buttons: []});
  state.page = state.config.pages.length - 1;
  state.slot = null;
  state.editPage = true;
  changed();
}

function movePage(step) {
  const pages = state.config.pages;
  const [page] = pages.splice(state.page, 1);
  state.page += step;
  pages.splice(state.page, 0, page);
  changed();
}

// A smaller grid has fewer slots: buttons past the end move to free slots, if there are enough.
function setGrid(grid) {
  const page = currentPage();
  const [cols, rows] = grid.split("x").map(Number);
  const slots = cols * rows;
  const outside = page.buttons.filter((b) => b.slot >= slots);
  const free = [];
  for (let s = 0; s < slots; s++) if (!page.buttons.some((b) => b.slot === s)) free.push(s);
  if (outside.length > free.length) {
    toast(`A ${grid} grid has ${slots} slots, but this page has ${page.buttons.length} buttons.`, true);
    render();
    return;
  }
  outside.forEach((b, i) => (b.slot = free[i]));
  page.grid = grid;
  state.slot = null;
  changed();
}

function deletePage() {
  const page = currentPage();
  const goes = state.config.pages.flatMap((p) => p.buttons)
    .filter((b) => b.action && b.action.type === "page" && b.action.page === page.id);
  let question = `Delete the page "${page.name}" and its ${page.buttons.length} buttons?`;
  if (goes.length) question += `\nThese buttons go to it and will be deleted too: ${goes.map((b) => b.label).join(", ")}`;
  if (!confirm(question)) return;
  state.config.pages.splice(state.page, 1);
  state.config.pages.forEach((p) => (p.buttons = p.buttons.filter((b) => !goes.includes(b))));
  forgetKeys([...page.buttons, ...goes].map((b) => b.id));
  state.page = Math.max(0, state.page - 1);
  state.slot = null;
  state.editPage = false;
  changed();
}

// Keys that pointed at deleted buttons get no job.
function forgetKeys(ids) {
  const keys = state.config.keys || {};
  for (const key of Object.keys(keys)) if (ids.includes(keys[key])) delete keys[key];
}


// ---- Deck: the preview of both screens ----

// The bottom screen's layout in 3DS pixels (320 x 240), the same numbers as deck.c.
const BOTTOM_W = 320, GRID_TOP = 26, GRID_BOTTOM = 206, MARGIN = 6, GAP = 6;
const BAR_Y = 210, BAR_H = 26;

function slotRect(page, slot) {
  const {cols, rows} = gridSize(page);
  const w = (BOTTOM_W - 2 * MARGIN - (cols - 1) * GAP) / cols;
  const h = (GRID_BOTTOM - GRID_TOP - (rows - 1) * GAP) / rows;
  const col = slot % cols, row = Math.floor(slot / cols);
  return {x: MARGIN + col * (w + GAP), y: GRID_TOP + row * (h + GAP), w, h};
}

function box(r) {
  return {left: `${r.x}px`, top: `${r.y}px`, width: `${r.w}px`, height: `${r.h}px`};
}

// ---- Liquid Glass: see-through cards with a light edge, over a glowing background ----

function liquid() {
  return !!state.theme && (state.theme.theme === "glass" || state.theme.finish === "glass");
}

// What ui_shine() draws on the 3DS: a bright top edge, faint sides and a sheen.
const SHINE = {boxShadow: "inset 0 1px 0 rgba(255,255,255,0.63), inset 0 0 0 1px rgba(255,255,255,0.2)",
               backgroundImage: "linear-gradient(rgba(255,255,255,0.13), rgba(255,255,255,0) 40%)"};
const LIQUID_ALPHA = "8C";   // about 55%, as LIQUID_ALPHA in main.c

// ui_liquid_bg(): the background fading to a second colour, with two soft glows. The top
// screen fades towards the accent; the bottom one keeps to its own colour and the bar's.
function liquidBackground(t, bottom = false) {
  const [bg, glow1, glow2, to] = bottom ? [t.bottom, t.bar, t.bar, mix(t.bottom, t.bar, 0.35)]
                                        : [t.bg, t.accent, t.bar, mix(t.bg, t.accent, 0.18)];
  return el("div", {class: "wall", style: {background:
    `radial-gradient(circle at 18% 20%, ${glow1}55, transparent 32%), ` +
    `radial-gradient(circle at 85% 90%, ${glow2}55, transparent 36%), ` +
    `linear-gradient(${bg}, ${to})`}});
}

// One deck button, drawn the way the chosen tile style draws it on the 3DS.
function tileLook(color, r) {
  const t = themeColors();
  const style = state.theme ? state.theme.tiles : "badge";
  const small = r.h < 60;
  const parts = {box: {}, iconColor: color, text: t.text, badge: null, strip: null, iconSize: small ? 15 : 20};
  if (style === "badge") {
    parts.box = {background: t.surface, border: `1px solid ${t.line}`};
    parts.badge = {background: mix(t.surface, color, 0.15), width: small ? "20px" : "28px", height: small ? "20px" : "28px"};
    parts.strip = {background: color};
    parts.iconSize = small ? 13 : 17;
  } else if (style === "tinted") {
    parts.box = {background: mix(t.surface, color, 0.14), border: `1px solid ${mix(t.surface, color, 0.44)}`};
  } else if (style === "solid") {
    parts.box = {background: color, border: `1px solid ${color}`};
    parts.iconColor = parts.text = onColor(color);
  } else {
    parts.box = {background: "transparent", border: `1.5px solid ${color}`};
  }
  if (liquid() && (style === "badge" || style === "tinted"))
    parts.box = {...SHINE, background: parts.box.background + LIQUID_ALPHA, border: "none"};
  return parts;
}

function renderScreen() {
  const page = currentPage();
  const t = themeColors();
  const pageColor = colorOf(page);
  const layer = el("div", {class: "layer"});
  if (state.theme && state.theme.wallpaper_bottom && state.look.wallpaper) {
    // The bottom screen shows the middle 320 pixels of the 400-wide wallpaper.
    layer.append(el("img", {class: "wall", src: `/wallpaper.png?${state.look.wallpaper}`, alt: "",
                            style: {width: "400px", left: "-40px", objectFit: "fill"}}),
                 el("div", {class: "shade", style: {opacity: state.theme.darken / 100}}));
  } else if (liquid()) {
    layer.append(liquidBackground(t, true));
  }

  // Header: the page name, and a dot per page (the current one is a longer pill).
  layer.append(el("div", {class: "abs", style: {left: "8px", top: "4px", height: "18px", fontSize: "13px", fontWeight: 700}},
                  page.name || page.id));
  const dots = el("div", {class: "abs", style: {right: "8px", top: "11px", gap: "3px"}},
    state.config.pages.map((_, i) => el("span", {style: {
      display: "block", height: "4px", borderRadius: "2px", width: i === state.page ? "12px" : "4px",
      background: i === state.page ? pageColor : t.line}})));
  layer.append(dots);

  for (let slot = 0; slot < slotCount(page); slot++) {
    const button = page.buttons.find((b) => b.slot === slot);
    const r = slotRect(page, slot);
    const common = {
      style: box(r),
      onclick: () => (button ? select(slot) : addButton(slot)),
      ondragover: (e) => { e.preventDefault(); e.currentTarget.classList.add("drop"); },
      ondragleave: (e) => e.currentTarget.classList.remove("drop"),
      ondrop: (e) => { e.preventDefault(); swapSlots(Number(e.dataTransfer.getData("text/plain")), slot); },
    };
    if (!button) {
      layer.append(el("div", {...common, class: "tile empty", title: "Add a button"}, "+"));
      continue;
    }
    const color = colorOf(button);
    const look = tileLook(color, r);
    const tile = el("div", {
      ...common,
      class: ["tile", state.slot === slot && !state.editPage ? "selected" : ""].join(" "),
      draggable: true,
      title: button.id,
      ondragstart: (e) => e.dataTransfer.setData("text/plain", String(slot)),
    },
      look.badge ? el("span", {class: "badge", style: look.badge}, icon(button.icon, look.iconColor, look.iconSize))
                 : icon(button.icon, look.iconColor, look.iconSize),
      el("span", {style: {color: look.text}}, button.label),
      look.strip ? el("span", {class: "strip", style: look.strip}) : null);
    Object.assign(tile.style, look.box);
    layer.append(tile);
  }

  // The bar of page icons, the current page as a pill with its name, and the gear.
  const bar = el("div", {style: {position: "absolute", left: `${MARGIN}px`, top: `${BAR_Y}px`,
    width: `${BOTTOM_W - 2 * MARGIN}px`, height: `${BAR_H}px`, borderRadius: "8px",
    ...(liquid() ? {...SHINE, background: t.bar + LIQUID_ALPHA} : {background: t.bar})}});
  let x = 3;
  state.config.pages.forEach((p, i) => {
    const c = colorOf(p);
    if (i === state.page) {
      const w = 26 + Math.min(p.name.length, 12) * 5.6;
      bar.append(el("span", {class: "bar-pill", style: {left: `${x}px`, top: "3px", width: `${w}px`,
                                                       background: mix(t.bar, c, 0.18), color: t.bar_text}},
                    icon(p.icon, c, 12), p.name.slice(0, 12)));
      x += w + 3;
    } else {
      bar.append(el("span", {class: "bar-pill", style: {left: `${x}px`, top: "3px", width: "24px", padding: 0}},
                    icon(p.icon, t.bar_text, 13)));
      x += 27;
    }
  });
  bar.append(el("span", {class: "bar-pill", style: {right: "3px", top: "3px", width: "24px", padding: 0}},
                icon("gear", t.bar_text, 13, 1.8)));
  layer.append(bar);
  fill($("screen"), layer);
  for (const id of ["wall-bottom", "theme-bottom"]) fill($(id), layer.cloneNode(true));   // the Wallpaper and Themes tabs' copies
}

// The top screen: the header of panel icons, and the Status panel in its style.
function renderTopScreen() {
  const t = themeColors();
  const th = state.theme || {status: "cards", glass: 65, darken: 20};
  const layer = el("div", {class: "layer"});
  const wall = state.look && state.look.wallpaper;
  if (wall) {
    layer.append(el("img", {class: "wall", src: `/wallpaper.png?${wall}`, alt: ""}),
                 el("div", {class: "shade", style: {opacity: th.darken / 100}}));
  } else if (liquid()) {
    layer.append(liquidBackground(t));
  }
  const panels = state.config.panels;
  const first = panels.includes("status") ? "status" : panels[0];
  let x = 6;
  for (const name of panels) {
    const [title, ic] = PANEL_INFO[name];
    if (name === first) {
      const w = 26 + title.length * 6;
      layer.append(el("span", {class: "bar-pill", style: {left: `${x}px`, top: "4px", width: `${w}px`, height: "18px",
                                                         borderRadius: "9px", background: t.accent, color: onColor(t.accent)}},
                      icon(ic, onColor(t.accent), 11), title));
      x += w + 4;
    } else {
      layer.append(el("span", {class: "bar-pill", style: {left: `${x}px`, top: "4px", width: "24px", height: "18px",
                                                         borderRadius: "9px", padding: 0,
                                                         ...(liquid() ? {...SHINE, background: t.surface + LIQUID_ALPHA} : {background: t.surface})}},
                      icon(ic, t.muted, 11)));
      x += 28;
    }
  }
  const now = new Date();
  layer.append(el("div", {class: "abs", style: {right: "8px", top: "4px", height: "18px", gap: "6px"}},
    el("span", {style: {color: t.muted, fontSize: "10px"}}, now.toLocaleDateString("en-GB", {weekday: "short", day: "numeric", month: "short"})),
    el("span", {style: {fontWeight: 700, fontSize: "13px"}}, now.toTimeString().slice(0, 5)),
    el("span", {style: {width: "6px", height: "6px", borderRadius: "50%", background: "#4ADE80"}})));

  // Cards see-through over a wallpaper, solid without one.
  const alpha = wall ? th.glass / 100 : liquid() ? 0x8C / 255 : 1;
  const shine = liquid() ? SHINE : {};
  const card = mix(t.bg, t.surface, 1) + Math.round(alpha * 255).toString(16).padStart(2, "0");
  const stats = [["CPU", "cpu", "23%", "52\u00B0C", 0.23, "#4C9AFF"], ["GPU", "monitor", "41%", "64\u00B0C", 0.41, "#A78BFA"],
                 ["MEMORY", "bolt", "61%", "9.8 / 16 GB", 0.61, "#2EC4B6"], ["NETWORK", "globe", "4.1", "Mbps down", 0.3, "#5BD17A"],
                 ["DISKS", "folder", "44%", "C: 412 / 931 GB", 0.44, "#F5B83D"], ["TIME", "star", now.toTimeString().slice(0, 5), "PC up 3h 12m", -1, t.accent]];
  const barOf = (f, c, w) => el("div", {style: {height: "4px", borderRadius: "2px", background: t.line, width: w}},
    el("div", {style: {height: "4px", borderRadius: "2px", background: c, width: `${f * 100}%`}}));
  if (th.status === "cards") {
    stats.forEach(([label, ic, big, sub, f, c], i) => {
      const r = {x: 8 + (i % 3) * 130, y: 32 + Math.floor(i / 3) * 102, w: 124, h: 96};
      layer.append(el("div", {style: {...box(r), ...shine, position: "absolute", background: card, borderRadius: "6px", padding: "7px 8px",
                                      display: "flex", flexDirection: "column", gap: "3px"}},
        el("span", {class: "row", style: {gap: "4px", color: t.muted, fontSize: "9px"}}, icon(ic, c, 10), label),
        el("span", {style: {fontSize: "21px", fontWeight: 700}}, big),
        el("span", {style: {color: t.muted, fontSize: "10px"}}, sub),
        f >= 0 ? el("div", {style: {marginTop: "auto"}}, barOf(f, c, "100%")) : null));
    });
  } else if (th.status === "rings") {
    const rings = ringsOf(t);
    stats.slice(0, 3).forEach(([label, , big, sub, f, c], i) => {
      // As status.c draws them: a disc inside (if any), the empty track, then the fill.
      const cx = 70 + i * 130, cy = 82, around = 2 * Math.PI * 40;
      const fill = f > 0.9 ? "#F87171" : rings.fill || c;
      const svg = svgEl("svg", {width: 88, height: 88, viewBox: "0 0 88 88"},
        rings.centre_alpha > 0 && svgEl("circle", {cx: 44, cy: 44, r: 36, fill: rings.centre, "fill-opacity": rings.centre_alpha / 100}),
        (liquid() || rings.glass) && rings.centre_alpha > 0 && svgEl("circle", {cx: 44, cy: 44, r: 35.5, fill: "none", stroke: "#FFFFFF", "stroke-opacity": 0.31}),
        svgEl("circle", {cx: 44, cy: 44, r: 40, fill: "none", stroke: rings.track, "stroke-width": 8,
                         "stroke-opacity": rings.track_alpha / 100}),
        rings.glass && svgEl("circle", {cx: 44, cy: 44, r: 43.5, fill: "none", stroke: "#FFFFFF", "stroke-opacity": 0.4}),
        rings.glass && svgEl("circle", {cx: 44, cy: 44, r: 36.5, fill: "none", stroke: "#FFFFFF", "stroke-opacity": 0.2}),
        f > 0 && svgEl("circle", {cx: 44, cy: 44, r: 40, fill: "none", stroke: fill, "stroke-width": 8,
                                  "stroke-opacity": rings.glass ? 0.75 : 1,
                                  "stroke-dasharray": `${around * Math.min(f, 1)} ${around}`, transform: "rotate(-90 44 44)"}),
        f > 0 && rings.glass && svgEl("circle", {cx: 44, cy: 44, r: 41.5, fill: "none", stroke: mix(fill, "#FFFFFF", 0.55),
                                  "stroke-width": 2, "stroke-opacity": 0.7,
                                  "stroke-dasharray": `${2 * Math.PI * 41.5 * Math.min(f, 1)} ${2 * Math.PI * 41.5}`,
                                  transform: "rotate(-90 44 44)"}));
      Object.assign(svg.style, {position: "absolute", left: `${cx - 44}px`, top: `${cy - 44}px`});   // not a style="" (the CSP)
      layer.append(svg,
        el("div", {class: "abs", style: {left: `${cx - 40}px`, top: `${cy - 22}px`, width: "80px", flexDirection: "column"}},
          el("span", {style: {fontSize: "19px", fontWeight: 700}}, big),
          el("span", {style: {fontSize: "9px", color: t.muted}}, label)),
        el("div", {class: "abs", style: {left: `${cx - 50}px`, width: "100px", top: "132px", justifyContent: "center",
                                         color: t.muted, fontSize: "10px"}}, sub));
    });
    stats.slice(3).forEach(([label, ic, big, sub, , c], i) => {
      layer.append(el("div", {class: "abs", style: {left: `${8 + i * 130}px`, top: "160px", width: "124px", height: "66px",
          background: card, borderRadius: "6px", padding: "6px 8px", flexDirection: "column", alignItems: "flex-start", gap: "2px"}},
        el("span", {class: "row", style: {gap: "4px", color: t.muted, fontSize: "9px"}}, icon(ic, c, 10), label),
        el("span", {style: {fontSize: "15px", fontWeight: 700}}, big),
        el("span", {style: {color: t.muted, fontSize: "9px"}}, sub)));
    });
  } else {
    stats.slice(0, 5).forEach(([label, , big, sub, f, c], i) => {
      const y = 40 + i * 34;
      layer.append(el("div", {class: "abs", style: {left: "16px", top: `${y}px`, width: "220px", gap: "8px"}},
          el("span", {style: {width: "62px", color: t.muted, fontSize: "10px"}}, label),
          el("span", {style: {width: "44px", fontWeight: 700, fontSize: "14px"}}, big),
          el("span", {style: {color: t.muted, fontSize: "9px"}}, sub)),
        el("div", {class: "abs", style: {left: "16px", top: `${y + 20}px`, width: "220px"}}, barOf(f, c, "220px")));
    });
    layer.append(el("div", {class: "abs", style: {right: "16px", top: "70px", flexDirection: "column", alignItems: "flex-end"}},
      el("span", {style: {fontSize: "44px", fontWeight: 700, lineHeight: 1}}, now.toTimeString().slice(0, 5)),
      el("span", {style: {color: t.muted, fontSize: "12px"}}, now.toLocaleDateString("en-GB", {weekday: "long", day: "numeric", month: "long"}))));
  }
  fill($("top-screen"), layer);
  for (const id of ["wall-top", "theme-top"]) fill($(id), layer.cloneNode(true));   // the Wallpaper and Themes tabs' copies
}

// An SVG element (the rings) with its attributes and children.
function svgEl(tag, attrs = {}, ...children) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  for (const child of children) if (child) node.append(child);
  return node;
}

// The rings' settings with "" filled in from the theme, as theme.py's rings() does.
function ringsOf(t) {
  const r = {...RING_DEFAULTS, ...(state.theme && state.theme.rings)};
  return {...r, track: r.track || t.line, centre: r.centre || t.surface};
}

// The preview screens use the theme's colours (the rest of the page stays Clamshell Dark).
function paintScreens() {
  const t = themeColors();
  for (const id of ["top-screen", "screen", "wall-top", "wall-bottom", "theme-top", "theme-bottom"]) {
    const s = $(id).style;
    const bottom = id === "screen" || id.endsWith("-bottom");
    s.setProperty("--t-bg", bottom ? t.bottom : t.bg);
    s.setProperty("--t-text", t.text);
    s.setProperty("--t-line", t.line);
    s.setProperty("--t-muted", t.muted);
  }
}

function select(slot) {
  state.slot = slot;
  state.editPage = false;
  render();
}

function addButton(slot) {
  const page = currentPage();
  const button = {slot, id: uniqueId("new-button"), label: "New button", icon: "window",
                  action: {type: "launch", target: "", args: ""}, claude_allowed: false, description: ""};
  page.buttons.push(button);
  autoIds.add(button);
  state.slot = slot;
  state.editPage = false;
  changed();
}

function swapSlots(from, to) {
  const page = currentPage();
  if (from === to || Number.isNaN(from)) return;
  const moving = page.buttons.find((b) => b.slot === from);
  const there = page.buttons.find((b) => b.slot === to);
  if (moving) moving.slot = to;
  if (there) there.slot = from;
  state.slot = to;
  changed();
}

function moveToPage(slot, pageIndex) {
  const from = currentPage(), to = state.config.pages[pageIndex];
  const button = from.buttons.find((b) => b.slot === slot);
  if (!button || from === to) return;
  let free = 0;
  while (free < slotCount(to) && to.buttons.some((b) => b.slot === free)) free++;
  if (free === slotCount(to)) {
    toast(`"${to.name}" is full.`, true);
    return;
  }
  from.buttons.splice(from.buttons.indexOf(button), 1);
  button.slot = free;
  to.buttons.push(button);
  state.page = pageIndex;
  state.slot = free;
  changed();
}


// ---- Deck: the inspector (a page or a button) ----

// The icon grid and colour swatches, shared by pages and buttons.
function lookFields(thing) {
  const color = colorOf(thing);
  return [
    el("div", {class: "field"}, el("span", {class: "label"}, "Icon"),
      iconPicker(thing, color)),
    el("div", {class: "field"}, el("span", {class: "label"}, "Colour"),
      el("div", {class: "swatches"}, Object.entries(state.options.colors).map(([name, hex]) =>
        el("button", {class: thing.color === name ? "swatch current" : "swatch", title: name, "aria-label": name,
                      style: {background: hex}, onclick: () => { thing.color = name; changed(); }})),
        // Any colour at all: the browser's colour picker, saved as "#RRGGBB".
        el("label", {class: (thing.color || "").startsWith("#") ? "swatch own current" : "swatch own",
                     title: "Pick any colour", style: {background: (thing.color || "").startsWith("#") ? thing.color : ""}},
          el("input", {type: "color", "aria-label": "Pick any colour", value: color.toLowerCase(),
                       oninput: (e) => { thing.color = e.target.value.toUpperCase(); renderScreen(); renderPageTabs(); },
                       onchange: () => changed()}),
          (thing.color || "").startsWith("#") ? null : "+")),
      el("div", {class: "row"},
        el("button", {class: thing.color ? "ghost small" : "ghost small chosen",
                      onclick: () => { delete thing.color; changed(); }}, "Follow theme"),
        el("code", {class: "muted"}, thing.color ? hexOf(thing.color) : `theme accent (${themeColors().accent})`))),
  ];
}

// The icon picker: a search box over the icons, in their groups. Typing only
// hides what doesn't match, so the box keeps its focus and text.
let iconSearch = "", iconScroll = 0;   // kept when the inspector is drawn again

function iconPicker(thing, color) {
  const groups = state.options.icon_groups || {Icons: state.options.icons};
  const sections = Object.entries(groups).map(([group, names]) => {
    const buttons = names.map((name) =>
      el("button", {class: thing.icon === name ? "chosen" : "", title: name, "aria-label": `${name} icon`,
                    "data-name": name, onclick: () => { thing.icon = name; changed(); }},
        icon(name, thing.icon === name ? color : "#C3C9D6", 18, 1.9)));
    return el("div", {class: "icon-group"}, el("div", {class: "icon-group-name"}, group),
              el("div", {class: "icon-grid"}, buttons));
  });
  const none = el("div", {class: "muted", hidden: true}, "No icon has that name.");
  const filter = () => {
    const words = iconSearch.trim().toLowerCase();
    let shown = 0;
    for (const section of sections) {
      let inGroup = 0;
      for (const b of section.querySelectorAll("button")) {
        const hit = !words || b.dataset.name.includes(words);
        b.hidden = !hit;
        inGroup += hit;
      }
      section.hidden = !inGroup;
      shown += inGroup;
    }
    none.hidden = shown > 0;
  };
  const search = el("input", {type: "search", placeholder: `Search ${state.options.icons.length} icons`,
                              value: iconSearch, "aria-label": "Search icons",
                              oninput: (e) => { iconSearch = e.target.value; filter(); }});
  const keep = iconScroll;
  const list = el("div", {class: "icon-list", onscroll: (e) => { if (e.target.isConnected) iconScroll = e.target.scrollTop; }},
                  sections, none);
  filter();
  requestAnimationFrame(() => { list.scrollTop = keep; });
  return el("div", {class: "icon-picker"}, search, list);
}

// A colour name ("blue") or a colour of your own ("#3366FF") as "#RRGGBB"; "" for none.
function hexOf(name) {
  if (/^#[0-9a-fA-F]{6}$/.test(name || "")) return name.toUpperCase();
  return state.options.colors[name] || "";
}

function inspectorHead(thing, crumb, title) {
  const color = colorOf(thing);
  return el("div", {class: "head"},
    el("span", {class: "chip", style: {background: color + "24", border: `1px solid ${color}70`}}, icon(thing.icon, color, 22)),
    el("div", {}, el("div", {class: "crumb"}, crumb), el("div", {class: "title"}, title)));
}

function renderInspector() {
  const page = currentPage();
  if (state.editPage) {
    renderPageInspector(page);
    return;
  }
  const button = state.slot === null ? null : page.buttons.find((b) => b.slot === state.slot);
  if (!button) {
    fill($("inspector"), el("h3", {}, "Nothing selected"),
      el("p", {class: "hint"}, "Click a tile on the bottom screen to change it, or + to add one. ",
         "Click the page you're on (above the screens) to change the page itself."),
      el("button", {class: "ghost", onclick: () => { state.editPage = true; render(); }}, `Edit the ${page.name} page`),
      el("p", {class: "hint"}, "Changes reach the 3DS when you press Save."));
    return;
  }
  const action = button.action || (button.action = {type: "launch", target: ""});
  const forClaude = action.type !== "page";   // Claude is never offered page buttons
  const askFirst = button.ask_first ?? ASK_FIRST_TYPES.includes(action.type);

  fill($("inspector"),
    inspectorHead(button, `${page.name} page, slot ${button.slot + 1}`, button.label || "(no name)"),
    el("label", {}, el("span", {class: "label"}, "Name (shown on the 3DS)"),
      el("input", {type: "text", value: button.label, maxLength: state.options.max_label,
                   oninput: (e) => { setLabel(button, e.target.value); renderScreen(); renderSaveBar(); }})),
    ...lookFields(button),
    el("div", {class: "field"},
      el("label", {}, el("span", {class: "label"}, "Action"),
        el("select", {onchange: (e) => setType(button, e.target.value)},
          state.options.types.map((t) => el("option", {value: t, selected: t === action.type}, TYPE_NAMES[t] || t)))),
      ...actionFields(action)),
    forClaude && el("label", {class: "check"},
      el("input", {type: "checkbox", checked: button.claude_allowed === true,
                   onchange: (e) => { button.claude_allowed = e.target.checked; changed(); }}),
      "Claude may press this"),
    forClaude && button.claude_allowed && el("label", {class: "check"},
      el("input", {type: "checkbox", checked: askFirst,
                   onchange: (e) => { button.ask_first = e.target.checked; changed(); }}),
      "Ask on the 3DS first (A runs it, B cancels)"),
    forClaude && el("label", {}, "Description, for Claude",
      el("textarea", {value: button.description || "", maxLength: 200,
                      placeholder: "What it does, the way you'd ask for it",
                      oninput: (e) => { button.description = e.target.value; renderSaveBar(); }})),
    idField(button),
    el("button", {class: "danger", onclick: () => deleteButton(button)}, "Remove button"),
    el("p", {class: "hint"}, "Changes reach the 3DS when you press Save."),
  );
}

function renderPageInspector(page) {
  const last = state.config.pages.length - 1;
  fill($("inspector"),
    inspectorHead(page, "Page settings", page.name || page.id),
    el("label", {}, el("span", {class: "label"}, "Name"),
      el("input", {type: "text", value: page.name || "", maxLength: state.options.max_label,
                   oninput: (e) => { page.name = e.target.value; renderScreen(); renderSaveBar(); },
                   onchange: (e) => { page.name = e.target.value.trim() || page.id; changed(); }})),
    ...lookFields(page),
    el("label", {}, el("span", {class: "label"}, "Grid"),
      el("select", {onchange: (e) => setGrid(e.target.value)},
        state.options.grids.map((g) => el("option", {value: g, selected: (page.grid || "3x2") === g}, `${g} (${g.split("x").reduce((a, b) => a * b)} buttons)`)))),
    el("div", {class: "row"},
      el("button", {class: "ghost", disabled: state.page === 0, onclick: () => movePage(-1)}, "< Move left"),
      el("button", {class: "ghost", disabled: state.page === last, onclick: () => movePage(1)}, "Move right >")),
    el("button", {class: "danger", disabled: last === 0, onclick: deletePage}, "Delete page"),
    el("p", {class: "hint"}, "Changes reach the 3DS when you press Save."),
  );
}

function setLabel(button, label) {
  button.label = label;
  if (autoIds.has(button)) {
    renameButton(button, uniqueId(slugify(label), false, button));
    $("button-id").value = button.id;
  }
}

// Give a button a new id, and point the keys that used the old one at it.
function renameButton(button, id) {
  const keys = state.config.keys;
  for (const key of Object.keys(keys)) if (keys[key] === button.id) keys[key] = id;
  button.id = id;
}

// The id: Claude, keys and the log use it. Changing it updates the keys that point at it.
function idField(button) {
  const error = el("span", {class: "error"});
  return el("label", {}, "Id (lowercase, for keys and the log)",
    el("input", {type: "text", id: "button-id", value: button.id, maxLength: 24,
      oninput: (e) => {
        const id = e.target.value.trim();
        const taken = allButtons().some((b) => b !== button && b.id === id);
        const bad = !ID_RE.test(id) ? "a-z, 0-9, - and _ only" : taken ? "another button has this id" : "";
        e.target.classList.toggle("invalid", Boolean(bad));
        error.textContent = bad;
        if (bad) return;
        autoIds.delete(button);   // typed by hand: stop following the label
        renameButton(button, id);
        renderSaveBar();
      }}), error);
}

// A new type starts with that type's fields, blank or at their usual value.
function setType(button, type) {
  const defaults = {
    launch: {target: "", args: ""}, website: {url: "https://"}, hotkey: {keys: ""},
    media: {key: "play_pause"}, volume: {change: "up", step: 6}, audio_output: {},
    page: {page: state.config.pages.find((p) => p !== currentPage())?.id || currentPage().id},
  };
  // The icon follows the type while it is still the old type's usual one.
  const followIcon = button.icon === defaultIcon(button.action);
  button.action = {type, ...defaults[type]};
  if (followIcon) button.icon = defaultIcon(button.action);
  delete button.ask_first;   // back to the default for the new type
  changed();
}

// The inputs for one action type. Each one writes straight into the action.
function actionFields(action) {
  const text = (field, label, placeholder) => el("label", {}, label,
    el("input", {type: "text", value: action[field] ?? "", placeholder,
                 oninput: (e) => { action[field] = e.target.value; renderSaveBar(); }}));
  const choice = (field, label, values, names = {}) => el("label", {}, label,
    el("select", {onchange: (e) => { action[field] = e.target.value; changed(); }},
      values.map((v) => el("option", {value: v, selected: action[field] === v}, names[v] || v))));

  switch (action.type) {
    case "launch":
      return [text("target", "App, shortcut or app link", "spotify:  or  C:\\Games\\game.exe"),
              text("args", "Arguments (optional)", "")];
    case "website":
      return [text("url", "Web address", "https://")];
    case "hotkey":
      return [text("keys", "Keys, joined with +", "ctrl+shift+m"),
              el("p", {class: "hint"}, "1 to 4 keys: a-z, 0-9, f1-f24, ",
                 state.options.named_keys.join(", "))];
    case "media":
      return [choice("key", "Key", state.options.media_keys,
                     {play_pause: "Play / pause", next: "Next", previous: "Previous", stop: "Stop"})];
    case "volume":
      return [choice("change", "Change", state.options.volume_changes, {up: "Up", down: "Down", mute: "Mute"}),
              action.change !== "mute" && el("label", {}, "Step (percent)",
                el("input", {type: "number", min: 2, max: 20, value: action.step ?? 6,
                             oninput: (e) => { action.step = Number(e.target.value); renderSaveBar(); }}))];
    case "audio_output": {
      const picked = state.config.outputs;
      return [el("p", {class: "hint"}, picked.length >= 2
        ? `Each press moves the sound to the next of: ${picked.join(", ")}. Change them in Settings (the gear).`
        : "Pick the outputs to switch between in Settings (the gear), under Media and sound.")];
    }
    case "page": {
      const pages = state.config.pages.map((p) => p.id);
      return [choice("page", "Page", pages,
                     Object.fromEntries(state.config.pages.map((p) => [p.id, p.name])))];
    }
  }
  return [];
}

function deleteButton(button) {
  const page = currentPage();
  page.buttons.splice(page.buttons.indexOf(button), 1);
  forgetKeys([button.id]);
  state.slot = null;
  changed();
}


// ---- Top screen: panels and the Status style ----

function renderTop() {
  const panels = state.config.panels;
  const all = [...panels, ...state.options.panels.filter((p) => !panels.includes(p))];
  const rows = all.map((name) => {
    const [title, ic, about] = PANEL_INFO[name];
    const on = panels.includes(name);
    const place = panels.indexOf(name);
    return el("div", {class: "panel-row"},
      el("input", {type: "checkbox", checked: on, disabled: name === "claude", style: {width: "18px"},
                   "aria-label": `Show ${title}`, onchange: (e) => togglePanel(name, e.target.checked)}),
      icon(ic, on ? "#FF8A3D" : "#9AA3B5", 20),
      el("div", {class: "grow"}, el("b", {}, title), el("div", {class: "hint"}, about)),
      el("button", {class: "ghost small", disabled: !on || place === 0, onclick: () => movePanel(name, -1)}, "Up"),
      el("button", {class: "ghost small", disabled: !on || place === panels.length - 1, onclick: () => movePanel(name, 1)}, "Down"));
  });
  fill($("top-form"),
    el("div", {}, el("span", {class: "label"}, "Panels"), ...rows),
    state.theme && el("div", {class: "card"}, el("span", {class: "label"}, "Status panel style"),
      choiceButtons(STATUS_INFO, state.theme.status, (v) => { state.theme.status = v; changed(); }),
      el("p", {class: "hint"}, "Cards: six tiles. Rings: round gauges for CPU, GPU and memory. ",
         "Minimal: plain lines and a big clock, best over a wallpaper.")),
    mediaColours(),
    el("p", {class: "hint"}, "The wallpaper, how dark it is and how see-through the cards are: the Wallpaper tab. ",
       "The rings' colours: the Themes tab."),
  );
}

// The Media page's six buttons (previous, play/pause, next, volume, output) and their colours.
const MEDIA_NAMES = {previous: ["Previous", "prev"], play_pause: ["Play / pause", "play"], next: ["Next", "next"],
                     volume_down: ["Volume down", "vol-down"], volume_up: ["Volume up", "vol-up"], output: ["Switch output", "speaker"]};

function mediaColours() {
  const defaults = state.options.media_buttons;
  if (!defaults) return null;
  const colors = state.config.media_colors || {};
  const setColour = (key, value) => {
    state.config.media_colors = {...defaults, ...colors, [key]: value};
    changed();
  };
  const rows = Object.keys(defaults).map((key) => {
    const [label, ic] = MEDIA_NAMES[key] || [key, "circle"];
    const now = colors[key] || defaults[key];
    const own = now.startsWith("#");
    return el("div", {class: "colour-row media-colour"},
      el("span", {class: "media-chip", style: {background: `${hexOf(now)}24`, borderColor: `${hexOf(now)}70`}},
        icon(ic, hexOf(now), 16, 2), label),
      el("input", {type: "color", value: hexOf(now).toLowerCase(), "aria-label": `${label}: any colour`,
                   onchange: (e) => setColour(key, e.target.value.toUpperCase())}),
      el("select", {"aria-label": `${label} colour`, onchange: (e) => setColour(key, e.target.value)},
        own && el("option", {value: now, selected: true}, `Own (${now})`),
        Object.keys(state.options.colors).map((name) =>
          el("option", {value: name, selected: now === name}, name + (name === defaults[key] ? " (default)" : "")))));
  });
  return el("div", {class: "card"}, el("span", {class: "label"}, "Media page buttons"), ...rows,
    el("div", {class: "row"}, el("button", {class: "ghost small", onclick: () => { delete state.config.media_colors; changed(); }},
      "Back to the defaults")),
    el("p", {class: "hint"}, "The fixed buttons under the Media panel on the 3DS's bottom screen."));
}

function togglePanel(name, on) {
  const panels = state.config.panels;
  if (on) panels.push(name);
  else panels.splice(panels.indexOf(name), 1);
  changed();
}

function movePanel(name, step) {
  const panels = state.config.panels;
  const i = panels.indexOf(name);
  panels.splice(i, 1);
  panels.splice(i + step, 0, name);
  changed();
}

// A row of buttons, one per choice, the current one lit.
function choiceButtons(choices, current, pick) {
  return el("div", {class: "choices"}, Object.entries(choices).map(([value, name]) =>
    el("button", {class: String(value) === String(current) ? "chosen" : "", onclick: () => pick(value)}, name)));
}


// ---- 3DS keys ----

function renderKeys() {
  const keys = state.config.keys;
  const rows = state.options.keys.map((key) =>
    el("div", {class: "key"}, el("b", {}, KEY_NAMES[key] || key),
      el("select", {onchange: (e) => {
          if (e.target.value) keys[key] = e.target.value;
          else delete keys[key];
          changed();
        }},
        el("option", {value: ""}, "Nothing"),
        el("optgroup", {label: "On the 3DS"},
          Object.entries(state.options.built_in).map(([job, name]) =>
            el("option", {value: job, selected: keys[key] === job}, name))),
        state.config.pages.map((page) => el("optgroup", {label: `Press a button on ${page.name}`},
          [...page.buttons].sort((a, b) => a.slot - b.slot).map((b) =>
            el("option", {value: b.id, selected: keys[key] === b.id}, b.label)))))));
  fill($("key-list"), el("div", {}, ...rows));
}


// ---- Settings (the gear): appearance, wallpaper, media and sound ----

function renderSettings() {
  fill($("settings"),
    renderMedia(),
    renderAbout());
}

function sample(colors) {
  return el("span", {class: "sample", style: {background: colors.bg, border: `1px solid ${colors.line}`}},
    el("span", {style: {width: "60%", background: colors.text}}),
    el("span", {style: {width: "35%", background: colors.muted}}),
    el("span", {style: {width: "45%", background: colors.accent, marginTop: "auto"}}));
}

// ---- Themes: pick one, make your own, keep them ----

function renderThemes() {
  if (!state.theme) {
    fill($("themes-form"), el("div", {class: "card"}, "Themes need a newer relay."));
    return;
  }
  const th = state.theme;
  const ids = [...Object.keys(state.look.presets), "wallpaper", "custom", ...th.saved.map((s) => s.id)];
  const cards = ids.map((id) => {
    const noWall = id === "wallpaper" && !state.look.wallpaper;
    return el("button", {class: th.theme === id ? "theme-card chosen" : "theme-card", disabled: noWall,
                         title: noWall ? "Choose a wallpaper first (Wallpaper tab)" : "",
                         onclick: () => { th.theme = id; changed(); }},
      noWall ? el("span", {class: "sample", style: {background: "#0b0d11"}}) : sample(themeColors(id)),
      id === "custom" ? "My colours" : themeName(id),
      // Your own themes can be deleted straight from their card.
      id.startsWith("my-") && el("span", {class: "card-delete", role: "button", tabIndex: 0, title: `Delete ${themeName(id)}`,
        "aria-label": `Delete ${themeName(id)}`,
        onclick: (e) => { e.stopPropagation(); deleteMine(id); },
        onkeydown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); e.stopPropagation(); deleteMine(id); } }}, "\u00D7"));
  });
  fill($("themes-form"),
    el("div", {class: "card"}, el("h3", {}, "Theme"), el("div", {class: "theme-grid"}, cards),
      th.theme.startsWith("my-") && el("div", {class: "row"},
        el("button", {class: "danger small", onclick: () => deleteMine(th.theme)}, `Delete ${themeName(th.theme)}`)),
      el("p", {class: "hint"}, th.saved.length
        ? "Delete one of your themes with the \u00D7 on its card, or under My themes below."
        : "Only themes you saved can be deleted. \"My colours\" is where you make one: save it with a name below, and it gets a \u00D7 to delete it.")),
    makeYourOwn(),
    el("div", {class: "card"}, el("h3", {}, "My themes"),
      th.saved.length === 0 && el("p", {class: "muted"}, "None yet. Make one above and press \"Save as my theme\"."),
      th.saved.map((s) => el("div", {class: "row"},
        el("span", {class: "dot", style: {background: s.colors.accent, width: "12px", height: "12px", borderRadius: "50%", display: "inline-block"}}),
        el("span", {class: "grow"}, s.name),
        el("button", {class: "ghost small", onclick: () => editMine(s)}, "Edit"),
        el("button", {class: "ghost small", onclick: () => exportTheme(s.name, s.colors)}, "Export"),
        el("button", {class: "danger small", onclick: () => deleteMine(s.id)}, "Delete"))),
      el("p", {class: "hint"}, `Up to ${state.options.max_saved}. They join the list above and the 3DS's Theme switch.`),
      el("div", {class: "row"},
        el("button", {class: "ghost small", onclick: () => exportTheme(themeName(th.theme), themeColors())}, "Export this theme"),
        el("button", {class: "ghost small", onclick: () => $("theme-file").click()}, "Import a theme file"))),
    el("div", {class: "card"}, el("h3", {}, "Tile style"),
      choiceButtons(TILE_INFO, th.tiles, (v) => { th.tiles = v; changed(); }),
      el("p", {class: "hint"}, "Badge: a dark tile with a coloured icon square and strip. Tinted: the whole tile in its colour. ",
         "The 3DS can change both from its own Settings page too.")),
    el("div", {class: "card"}, el("h3", {}, "Finish"),
      choiceButtons({flat: "Flat", glass: "Liquid glass"}, th.theme === "glass" ? "glass" : (th.finish || "flat"),
                    (v) => { th.finish = v; changed(); }),
      el("p", {class: "hint"}, th.theme === "glass"
        ? "The Liquid Glass theme always has it."
        : "Liquid glass: see-through cards and tiles with a light edge, over a glowing background (or your wallpaper). Works with any theme.")),
    ringsCard());
}

// The Status panel's rings: the empty track, the part that fills, and the circle inside.
function ringsCard() {
  const th = state.theme;
  const r = {...RING_DEFAULTS, ...th.rings};
  const t = themeColors();
  const set = (key, value, redraw = true) => {
    th.rings = {...r, [key]: value};
    if (redraw) changed();
    else { renderTopScreen(); paintScreens(); renderSaveBar(); }
  };
  const colour = (key, label, fallback, autoName) => el("div", {class: "colour-row"},
    el("span", {}, label),
    el("input", {type: "color", value: (r[key] || fallback).toLowerCase(), "aria-label": label,
                 oninput: (e) => set(key, e.target.value.toUpperCase(), false), onchange: () => changed()}),
    el("button", {class: r[key] ? "ghost small" : "ghost small chosen", onclick: () => set(key, "")}, autoName));
  const slider = (key, label, words) => el("label", {class: "field"},
    el("span", {class: "label"}, `${label}: ${words(r[key])}`),
    el("input", {type: "range", min: 0, max: 100, step: 5, value: r[key],
                 oninput: (e) => set(key, Number(e.target.value), false), onchange: () => changed()}));
  return el("div", {class: "card"}, el("h3", {}, "Rings"),
    el("div", {class: "field"}, el("span", {class: "label"}, "Look"),
      choiceButtons({false: "Flat", true: "Liquid glass"}, r.glass, (v) => {
        // Glass looks best with a see-through track, so a solid one is turned down when you switch.
        if (v === "true" && r.track_alpha === 100) r.track_alpha = 35;
        set("glass", v === "true");
      })),
    colour("track", "Empty part", t.line, "Theme lines"),
    slider("track_alpha", "Empty part opacity", (v) => `${v}%`),
    colour("fill", "Filling part", t.accent, "Each reading's colour"),
    colour("centre", "Inside", t.surface, "Theme cards"),
    slider("centre_alpha", "Inside opacity", (v) => v === 0 ? "clear" : `${v}%`),
    el("p", {class: "hint"}, "For the Rings style on the Status panel. Liquid glass rings get light rims and a shine along the filling part, and work with any theme. A clear inside shows the wallpaper or the glass ",
       "behind; with Liquid glass the inside also gets the light edge. The filling part turns red when a reading is over 90%."));
}

// The colour editor. Starting copies the theme on now, so you tweak rather than begin from nothing.
function makeYourOwn() {
  const th = state.theme;
  if (th.theme !== "custom") {
    return el("div", {class: "card"}, el("h3", {}, "Make your own"),
      el("p", {class: "hint"}, `Start from ${themeName(th.theme)} and change any of its colours, then save it with a name.`),
      el("div", {class: "row"}, el("button", {class: "primary", onclick: () => {
        const now = themeColors();
        th.custom = Object.fromEntries(Object.keys(COLOR_NAMES).map((key) => [key, now[key].toUpperCase()]));
        if (th.theme === "glass") th.finish = "glass";   // keep the look it started from
        th.theme = "custom";
        changed();
      }}, `Start from ${themeName(th.theme)}`)));
  }
  const name = el("input", {type: "text", maxLength: 24, placeholder: "Name, e.g. Sunset", value: state.themeName || "",
                            oninput: (e) => { state.themeName = e.target.value; }});
  return el("div", {class: "card"}, el("h3", {}, "Make your own"),
    Object.entries(COLOR_NAMES).map(([key, label]) => el("div", {class: "colour-row"},
      el("span", {}, label),
      el("input", {type: "color", value: (th.custom[key] || themeColors("custom")[key]).toLowerCase(),
                   oninput: (e) => { th.custom[key] = e.target.value.toUpperCase(); renderScreen(); renderTopScreen(); paintScreens(); renderSaveBar(); },
                   onchange: () => changed()}),
      el("code", {class: "muted"}, th.custom[key] || `${themeColors("custom")[key]} (as ${COLOR_NAMES[EXTRA_COLORS[key]] || ""})`))),
    contrast(th.custom.text, th.custom.bg) < 4.5 &&
      el("p", {class: "error"}, "The text is hard to read on that background."),
    el("div", {class: "row"}, el("div", {class: "grow"}, name),
      el("button", {class: "primary", onclick: () => saveAsMine(name.value)}, "Save as my theme")),
    el("p", {class: "hint"}, "Saving with the name of one of yours replaces it."));
}

// Load one of your themes into the editor.
function editMine(saved) {
  state.theme.custom = {...saved.colors};
  state.theme.theme = "custom";
  state.themeName = saved.name;
  changed();
}

function saveAsMine(name) {
  const th = state.theme;
  name = name.trim();
  if (!name) { toast("Give your theme a name first.", true); return; }
  const id = `my-${slugify(name)}`.slice(0, 27);
  const old = th.saved.find((s) => s.id === id);
  if (old) Object.assign(old, {name, colors: {...th.custom}});   // same name: replace it
  else if (th.saved.length >= state.options.max_saved) { toast(`Only ${state.options.max_saved} of your own themes fit.`, true); return; }
  else th.saved.push({id, name, colors: {...th.custom}});
  th.theme = id;
  state.themeName = "";
  changed();
}

function deleteMine(id) {
  const th = state.theme;
  const mine = th.saved.find((s) => s.id === id);
  if (!mine || !confirm(`Delete your theme "${mine.name}"? (It's gone once you press Save.)`)) return;
  th.saved = th.saved.filter((s) => s.id !== id);
  if (th.theme === id) th.theme = "dark";
  changed();
}

// A small .json file with a theme's name and colours, to keep or give to a friend.
function exportTheme(name, colors) {
  const data = {clamshell_theme: 1, name, colors: Object.fromEntries(Object.keys(COLOR_NAMES).map((k) => [k, colors[k]]))};
  const link = el("a", {href: URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], {type: "application/json"})),
                        download: `${slugify(name)}.clamshell-theme.json`});
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

async function importTheme(file) {
  const th = state.theme;
  try {
    const data = JSON.parse(await file.text());
    const colors = {};
    for (const key of Object.keys(COLOR_NAMES)) {
      if (key in EXTRA_COLORS && !data.colors[key]) continue;   // older files: copied from another colour
      if (!/^#[0-9a-fA-F]{6}$/.test(data.colors[key] || "")) throw new Error(key);
      colors[key] = data.colors[key].toUpperCase();
    }
    const name = String(data.name || "Imported").slice(0, 24);
    let id = `my-${slugify(name)}`.slice(0, 27);
    for (let n = 2; th.saved.some((s) => s.id === id); n++) id = `my-${slugify(name)}-${n}`.slice(0, 27);
    if (th.saved.length >= state.options.max_saved) { toast("You have the most saved themes already.", true); return; }
    th.saved.push({id, name, colors});
    th.theme = id;
    changed();
    toast(`Added "${name}". Press Save to keep it.`);
  } catch {
    toast("That isn't a Clamshell theme file.", true);
  }
}

function renderWallpaper() {
  if (!state.theme) {
    fill($("wallpaper-form"), el("div", {class: "card"}, "The wallpaper needs a newer relay."));
    return;
  }
  const th = state.theme;
  const wall = state.look.wallpaper;
  fill($("wallpaper-form"), el("div", {class: "card"},
    el("h3", {}, "Picture"),
    !wall && el("p", {class: "muted"}, "No wallpaper yet: the 3DS shows the theme's background."),
    el("div", {class: "row"},
      el("button", {class: "primary", onclick: () => $("wallpaper-file").click()}, wall ? "Choose another picture" : "Choose a picture"),
      wall && el("button", {class: "danger", onclick: removeWallpaper}, "Remove")),
    el("p", {class: "hint"}, "Any photo works: the relay crops the middle to the top screen's 400 x 240 and sends it ",
       "to the 3DS straight away (no Save needed)."),
    wall && el("div", {class: "field"}, el("span", {class: "label"}, "Colours found in it"),
      el("div", {class: "row"}, el("div", {class: "palette"}, state.look.palette.map((c) => el("span", {style: {background: c}, title: c}))),
        el("button", {class: th.theme === "wallpaper" ? "ghost small chosen" : "ghost small",
                      onclick: () => { th.theme = "wallpaper"; changed(); }}, "Match wallpaper"))),
    el("label", {}, el("span", {class: "label"}, `Darken: ${th.darken}%`),
      el("input", {type: "range", min: 0, max: state.options.max_darken, step: 5, value: th.darken,
                   oninput: (e) => { th.darken = Number(e.target.value); renderScreen(); renderTopScreen(); renderSaveBar(); },
                   onchange: () => changed()})),
    el("span", {class: "label"}, "Card see-through"),
    choiceButtons(Object.fromEntries(state.options.glass.map((g) => [g, g === 100 ? "Solid" : `${g}%`])), th.glass,
                  (v) => { th.glass = Number(v); changed(); }),
    el("label", {class: "check"},
      el("input", {type: "checkbox", checked: th.wallpaper_bottom,
                   onchange: (e) => { th.wallpaper_bottom = e.target.checked; changed(); }}),
      "Show it behind the buttons on the bottom screen too"),
  ));
}

async function uploadWallpaper(file) {
  if (!file) return;
  toast("Sending the picture to the relay...");
  const {ok, data} = await api("PUT", "/api/wallpaper", file, file.type || "image/png");
  if (!ok) { toast(data.error || "Couldn't use that picture.", true); return; }
  // Keep unsaved theme edits: only take the new wallpaper's id and colours.
  const edits = themeDirty() ? state.theme : null;
  takeLook(data);
  if (edits) state.theme = edits;
  toast("New wallpaper sent to the 3DS.");
  render();
}

async function removeWallpaper() {
  if (!confirm("Remove the wallpaper?")) return;
  const edits = themeDirty() ? state.theme : null;
  const {ok, data} = await api("DELETE", "/api/wallpaper");
  if (!ok) { toast(data.error || "Couldn't remove it.", true); return; }
  takeLook(data);
  if (edits) state.theme = edits;
  if (state.theme.theme === "wallpaper") state.theme.theme = "dark";
  render();
}

// Media and sound: the outputs the Output button switches between.
function renderMedia() {
  const picked = state.config.outputs;
  const known = state.outputs || [];
  // Ticked outputs that aren't plugged in now still show, so they can be unticked.
  const names = [...known.map((o) => o.name), ...picked.filter((n) => !known.some((o) => o.name === n))];
  const full = picked.length >= state.options.max_outputs;
  const rows = names.map((name) => {
    const output = known.find((o) => o.name === name);
    const place = picked.indexOf(name);
    return el("label", {class: "check"},
      el("input", {type: "checkbox", checked: place >= 0, disabled: place < 0 && full,
                   onchange: (e) => toggleOutput(name, e.target.checked)}),
      place >= 0 ? `${place + 1}. ${name}` : name,
      output && output.current ? el("span", {class: "pill on"}, "playing now") : null,
      output ? null : el("span", {class: "muted"}, " (not plugged in)"));
  });
  return el("div", {class: "card"},
    el("h3", {}, "Media and sound"),
    el("p", {class: "hint"}, "The 3DS's Media panel shows what's playing on this PC. Its Output button, and any deck ",
       "button set to \"Switch audio output\", moves the sound to the next output ticked here."),
    state.outputsError ? el("p", {class: "error"}, state.outputsError) : null,
    el("span", {class: "label"}, `Outputs to switch between (2 to ${state.options.max_outputs}, in order)`),
    rows.length ? rows : el("p", {class: "hint"}, state.outputs ? "No outputs found." : "Looking for outputs..."),
    el("button", {class: "ghost small", style: {alignSelf: "flex-start"}, onclick: loadOutputs}, "Look again"));
}

function toggleOutput(name, on) {
  const picked = state.config.outputs;
  if (on) picked.push(name);
  else picked.splice(picked.indexOf(name), 1);
  changed();
}

// Asks the relay which outputs are plugged in. Windows can take a moment, so it's
// only done on start-up and when "Look again" is clicked, not every 2 seconds.
async function loadOutputs() {
  const {ok, data} = await api("GET", "/api/outputs").catch(() => ({ok: false, data: {}}));
  state.outputs = ok ? data.outputs : [];
  state.outputsError = ok ? data.error || "" : "Couldn't ask the relay for the outputs.";
  render();
}

function renderAbout() {
  const s = state.status;
  const startup = s && s.startup !== null && el("label", {class: "check"},
    el("input", {type: "checkbox", checked: s.startup, onchange: (e) => setStartup(e.target.checked)}),
    "Start Clamshell with Windows");
  return el("div", {class: "card"},
    el("h3", {}, "Relay"),
    el("p", {class: "hint"}, s ? `${s.pc}, relay ${s.relay}. Chat is ${s.chat ? "on" : "off (no API key)"}.` : ""),
    startup || null,
    el("p", {class: "hint"}, "Your deck is in config.json and your look in theme.json, both in %APPDATA%\\Clamshell. ",
       "The 3DS's own Settings page (the gear on its bottom bar) can open this page on the PC."),
    el("button", {class: "ghost small", style: {alignSelf: "flex-start"}, onclick: () => showTab("setup")},
       "Show the setup steps"));
}

// The relay writes the registry, then answers with the new status.
async function setStartup(on) {
  const {ok, data} = await api("POST", "/api/startup", {on}).catch(() => ({ok: false, data: {}}));
  if (ok) state.status = data;
  else toast(data.error || "Couldn't change that", true);
  renderSettings();
  renderSetup();
}


// ---- The setup steps (shown until a 3DS is paired) ----

// Only changes texts and ticks: the page itself is in index.html.
function renderSetup() {
  const s = state.status;
  if (!s) return;
  const online = s.devices.some((d) => d.online);
  $("setup-code").textContent = s.code;
  $("setup-code").hidden = online;
  $("setup-3ds").textContent = online ? "Your 3DS is connected." :
    s.devices.length ? "A 3DS is paired but not connected right now." : "Waiting for a 3DS...";
  $("setup-3ds").className = online ? "good" : "hint";
  $("setup-startup-row").hidden = s.startup === null;
  $("setup-startup").checked = s.startup === true;
}


// ---- The Anthropic API key (in the setup steps and in Claude and web) ----

function keyForm() {
  if (state.status && state.status.chat) {
    return el("div", {class: "key-form"}, el("span", {class: "good grow"}, "Claude is on."),
      el("button", {class: "ghost small", onclick: forgetKey}, "Remove the key"));
  }
  return el("div", {},
    el("form", {class: "key-form", onsubmit: (e) => { e.preventDefault(); saveKey(); }},
      // type "password" hides it from anyone looking at the screen.
      el("input", {type: "password", "aria-label": "Anthropic API key", autocomplete: "off", placeholder: "sk-ant-...",
                   value: state.keyDraft, oninput: (e) => (state.keyDraft = e.target.value)}),
      el("button", {class: "primary", type: "submit", disabled: state.keyBusy},
         state.keyBusy ? "Checking..." : "Save key")),
    state.keyError ? el("p", {class: "error"}, state.keyError) :
      el("p", {class: "hint"}, "It's kept in Windows Credential Manager, and never goes to the 3DS."));
}

function renderKeyForms() {
  renderClaude();
  fill($("setup-key"), keyForm());
}

async function saveKey() {
  if (!state.keyDraft.trim() || state.keyBusy) return;
  state.keyBusy = true;
  state.keyError = "";
  renderKeyForms();
  const {ok, data} = await api("PUT", "/api/key", {key: state.keyDraft}).catch(() => ({ok: false, data: {}}));
  state.keyBusy = false;
  if (ok) {
    state.status = data;
    state.keyDraft = "";
    toast("Claude is on.");
  } else state.keyError = data.error || "Couldn't reach the relay.";
  renderKeyForms();
  renderSettings();
}

async function forgetKey() {
  if (!confirm("Remove the API key from this PC? Chat stops working until you add one.")) return;
  const {ok, data} = await api("DELETE", "/api/key").catch(() => ({ok: false, data: {}}));
  if (ok) state.status = data;
  else toast(data.error || "Couldn't remove it", true);
  renderKeyForms();
  renderSettings();
}


// ---- Claude and web ----

function renderClaude() {
  const c = state.config;
  const pressable = allButtons().filter((b) => b.claude_allowed && b.action && b.action.type !== "page");
  fill($("claude-form"),
    el("div", {}, el("span", {class: "label"}, "Anthropic API key"), keyForm()),
    el("div", {},
      el("label", {}, "Home town (for the weather and local search results; stays on the PC)",
        el("input", {type: "text", value: c.location || "", maxLength: 80, placeholder: "Leeds",
                     oninput: (e) => { c.location = e.target.value; renderSaveBar(); }})),
      el("br"),
      el("label", {}, "Units",
        el("select", {onchange: (e) => { c.units = e.target.value; changed(); }},
          el("option", {value: "metric", selected: c.units !== "imperial"}, "Metric (C, km/h)"),
          el("option", {value: "imperial", selected: c.units === "imperial"}, "Imperial (F, mph)"))),
      el("br"),
      el("label", {class: "check"},
        el("input", {type: "checkbox", checked: c.web !== false,
                     onchange: (e) => { c.web = e.target.checked; changed(); }}),
        "Claude may search the web and read pages (about $10 per 1,000 searches)")),
    el("div", {}, el("b", {}, "Buttons Claude may press: "),
      pressable.length ? pressable.map((b) => b.label).join(", ") : "none yet",
      el("p", {class: "hint"}, "Tick \"Claude may press this\" on a button in the Deck tab to add it.")),
  );
}


// ---- Pairing ----

function renderPairing() {
  const s = state.status;
  if (!s) return;
  const when = (seconds) => seconds ? new Date(seconds * 1000).toLocaleString() : "?";
  const devices = s.devices.map((d) => el("div", {class: "device"},
    el("span", {class: d.online ? "online-dot on" : "online-dot", title: d.online ? "Connected" : "Not connected"}),
    el("div", {class: "grow"}, el("div", {}, d.name), el("div", {class: "hint"}, `Paired ${when(d.paired_at)}`)),
    el("button", {class: "danger", onclick: () => unpair(d)}, "Unpair")));
  fill($("pairing"),
    el("div", {},
      el("div", {class: "muted"}, "Pairing code for a new 3DS"),
      el("div", {class: "code"}, s.code),
      s.locked ? el("p", {class: "hint"}, `Too many wrong codes: pairing works again in ${s.locked} s.`) : null,
      el("button", {class: "ghost", onclick: newCode}, "New code")),
    el("div", {}, el("b", {}, `Paired consoles (${s.devices.length})`),
      devices.length ? devices : el("p", {class: "hint"}, "None yet. Open Clamshell on the 3DS and type the code.")),
  );
}

async function newCode() {
  const {ok, data} = await api("POST", "/api/pairing/code", {});
  if (ok) { state.status = data; renderPairing(); }
}

async function unpair(device) {
  if (!confirm(`Unpair ${device.name}? It will need a new pairing code to connect again.`)) return;
  const {ok, data} = await api("POST", "/api/pairing/forget", {id: device.id});
  if (ok) { state.status = data; renderPairing(); toast("Unpaired."); }
  else toast(data.error || "Couldn't unpair it", true);
}


// ---- Drawing everything, tabs and start-up ----

function renderSaveBar() {
  const dirty = isDirty();
  $("save").disabled = !dirty;
  $("dirty").hidden = !dirty;
  $("discard").hidden = !dirty;
}

function render() {
  if (!state.config) return;
  paintScreens();
  renderPageTabs();
  renderScreen();
  renderTopScreen();
  renderInspector();
  renderTop();
  renderKeys();
  renderClaude();
  renderThemes();
  renderWallpaper();
  renderSettings();
  renderPairing();
  renderSetup();
  fill($("setup-key"), keyForm());
  renderSaveBar();
}

function showTab(name) {
  state.tab = name;
  document.querySelectorAll(".tabs button").forEach((b) => b.classList.toggle("current", b.dataset.tab === name));
  $("gear").classList.toggle("current", name === "settings");
  document.querySelectorAll("main > section").forEach((s) => (s.hidden = s.id !== `tab-${name}`));
}

$("gear").append(icon("gear", "#E8EAF0", 20, 1.8));
document.querySelectorAll(".tabs button").forEach((b) => b.addEventListener("click", () => showTab(b.dataset.tab)));
$("gear").addEventListener("click", () => showTab(state.tab === "settings" ? "deck" : "settings"));
$("setup-done").addEventListener("click", () => showTab("deck"));
$("setup-startup").addEventListener("change", (e) => setStartup(e.target.checked));
$("save").addEventListener("click", save);
$("discard").addEventListener("click", load);
$("reload").addEventListener("click", load);
$("wallpaper-file").addEventListener("change", (e) => { uploadWallpaper(e.target.files[0]); e.target.value = ""; });
$("theme-file").addEventListener("change", (e) => { if (e.target.files[0]) importTheme(e.target.files[0]); e.target.value = ""; });
// Ctrl+S saves, like in an editor.
document.addEventListener("keydown", (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key === "s") { e.preventDefault(); save(); }
});
// Warn before closing the tab with unsaved changes.
window.addEventListener("beforeunload", (e) => { if (state.config && isDirty()) e.preventDefault(); });
// "#settings" in the address opens the gear page straight away (the 3DS opens it like that),
// and "#pairing" the Pairing tab (the tray icon's menu does that).
if (["#settings", "#pairing"].includes(location.hash)) showTab(location.hash.slice(1));

load().then(poll).then(loadOutputs);
setInterval(poll, 2000);
