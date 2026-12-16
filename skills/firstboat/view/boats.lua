-- The window of firstboat's live view: its look, its keys, and one pane that runs the board. Opened by
-- scripts/fb_view.py, which passes every path in the environment. The board (board.py) opens and closes the boats' panes.
-- Colours after the rose-pine-moon setup in Kun Chen's wezterm.lua.
local wezterm = require("wezterm")
local act = wezterm.action
local config = wezterm.config_builder()
local windows = wezterm.target_triple:find("windows") ~= nil
local function given(name) local value = os.getenv(name); return value ~= "" and value or nil end

-- WezTerm watches the folder of this file. Every reload starts a new Lua state and drops the timers of the old one
-- without a word: that is how new boats once got no pane.
config.automatically_reload_config = false
config.default_prog = { given("FIRSTBOAT_PYTHON") or "python", "-X", "utf8", given("FIRSTBOAT_BOARD") or "board.py" }

-- look
config.color_scheme = "rose-pine-moon"
config.max_fps = 120
config.font_size = 11.25
if given("FIRSTBOAT_FONT") then   -- only when the font is there: a missing one opens a warning window
  if given("FIRSTBOAT_FONT_DIR") then config.font_dirs = { given("FIRSTBOAT_FONT_DIR") } end
  local fonts = { { family = given("FIRSTBOAT_FONT"), weight = "Regular" } }
  if windows then table.insert(fonts, "Segoe UI Symbol"); table.insert(fonts, "Segoe UI Emoji") end
  config.font = wezterm.font_with_fallback(fonts)
end
config.warn_about_missing_glyphs = false
config.enable_tab_bar = false   -- a new layout is built in a second tab; a bar would flash up for that moment
config.window_decorations = "RESIZE"
config.window_padding = { left = 8, right = 8, top = 6, bottom = 4 }
config.inactive_pane_hsb = { saturation = 1.0, brightness = 0.92 }
if given("FIRSTBOAT_GLASS") then
  config.background = { { source = { File = given("FIRSTBOAT_GLASS") }, width = "100%", height = "100%" } }
end

-- behaviour
config.check_for_updates = false
config.window_close_confirmation = "NeverPrompt"
config.exit_behavior = "Close"
config.keys = {
  { key = "Enter", mods = "ALT", action = act.TogglePaneZoomState },
  { key = "q", mods = "ALT", action = act.QuitApplication },
}
for i = 1, 9 do table.insert(config.keys, { key = tostring(i), mods = "ALT", action = act.ActivatePaneByIndex(i - 1) }) end

-- fb_view.py asks an open window to come to the front by writing this file
local front = given("FIRSTBOAT_FRONT")
local function listen(window)
  wezterm.time.call_after(0.5, function()
    local ok, err = pcall(function()
      local file = front and io.open(front, "r")
      if file then file:close(); window:gui_window():focus(); os.remove(front) end
    end)
    if not ok then wezterm.log_error("boat view: " .. tostring(err)) end
    listen(window)
  end)
end

wezterm.on("gui-startup", function()
  local _, _, window = wezterm.mux.spawn_window({})
  window:gui_window():maximize()
  listen(window)
end)
return config
