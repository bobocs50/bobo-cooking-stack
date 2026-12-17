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
config.window_decorations = "TITLE | RESIZE"   -- a title bar to drag the window by
config.window_padding = { left = 8, right = 8, top = 6, bottom = 4 }
config.inactive_pane_hsb = { saturation = 1.0, brightness = 0.92 }
if given("FIRSTBOAT_GLASS") then
  config.background = { { source = { File = given("FIRSTBOAT_GLASS") }, width = "100%", height = "100%" } }
end

-- behaviour
config.check_for_updates = false
config.window_close_confirmation = "NeverPrompt"
config.exit_behavior = "Close"
config.adjust_window_size_when_changing_font_size = false

local function report(what) return function(...)   -- a fault in a key or a timer goes into wezterm.log
  local ok, err = pcall(what, ...)
  if not ok then wezterm.log_error("boat view: " .. tostring(err)) end
end end

local function is_large(tab)
  for _, info in ipairs(tab:panes_with_info()) do if info.is_zoomed then return true end end
  return false
end

-- Alt+2 goes to boat-2 wherever its pane lies: the board writes which pane is whose. A large pane hands over its place.
local function pane_of(name)
  for line in io.lines(given("FIRSTBOAT_PANES")) do
    local who, id = line:match("^(%S+) (%d+)$")
    if who == name then return tonumber(id) end
  end
end
local function write(path, what)
  local file = path and io.open(path, "w")
  if file then file:write(what); file:close() end
end
-- With more than four boats only the picked one has a large pane: the board reads which one it is.
local function go_to(name)
  return wezterm.action_callback(report(function(window)
    if name ~= "board" then write(given("FIRSTBOAT_PICK"), name .. "\n") end
    local tab, wanted = window:mux_window():active_tab(), pane_of(name)
    for _, pane in ipairs(tab:panes()) do
      if pane:pane_id() == wanted then
        local large = is_large(tab)
        if large then tab:set_zoomed(false) end
        pane:activate()
        if large then tab:set_zoomed(true) end
        return
      end
    end
  end))
end

-- Alt+Enter: the pane fills a real full screen in larger text; again: font, window and panes as they were.
local ROWS = 51   -- a boat's screen has 50 lines, and one for the strip with its name
local function steps(tab)   -- of 10 percent each, so that about ROWS lines fill the screen's height
  local size = tab:get_size()
  local rows = wezterm.gui.screens().active.height / (size.pixel_height / size.rows)
  return math.max(0, math.floor(math.log(rows / ROWS) / math.log(1.1) + 0.5))
end
local toggle = wezterm.action_callback(report(function(window, pane)
  local tab = window:mux_window():active_tab()
  local large = is_large(tab)
  if not large then
    local larger = steps(tab)
    tab:set_zoomed(true)
    for _ = 1, larger do window:perform_action(act.IncreaseFontSize, pane) end
  else
    window:perform_action(act.ResetFontSize, pane)
    tab:set_zoomed(false)
  end
  if window:get_dimensions().is_full_screen == large then window:toggle_fullscreen() end
end))

-- Alt+M: a normal window of two thirds of the screen, in the middle of it (as it opens), or maximized
local function normal_size(gui)
  local screen = wezterm.gui.screens().active
  local width, height = math.floor(screen.width * 2 / 3), math.floor(screen.height * 2 / 3)
  gui:set_inner_size(width, height)
  gui:set_position(screen.x + (screen.width - width) // 2, screen.y + (screen.height - height) // 2)
end
local change_size = wezterm.action_callback(report(function(window)
  -- the callback's window is the GUI window itself, not the mux window's. Ask the window, not a flag of ours:
  -- the title bar's own button changes the size too. Maximized: as wide as the screen.
  local screen = wezterm.gui.screens().active
  if window:get_dimensions().pixel_width >= screen.width * 0.97 then
    window:restore()
    normal_size(window)
  else
    window:maximize()
  end
end))

config.keys = {
  { key = "m", mods = "ALT", action = change_size },
  { key = "Enter", mods = "ALT", action = toggle },
  { key = "0", mods = "ALT", action = go_to("board") },
  { key = "q", mods = "ALT", action = act.QuitApplication },
}
for i = 1, 9 do table.insert(config.keys, { key = tostring(i), mods = "ALT", action = go_to("boat-" .. i) }) end

-- fb_view.py asks an open window to come to the front by writing this file
local front = given("FIRSTBOAT_FRONT")
local function listen(window)
  wezterm.time.call_after(0.5, function()
    report(function()
      local file = front and io.open(front, "r")
      if file then file:close(); window:gui_window():focus(); os.remove(front) end
    end)()
    listen(window)
  end)
end

wezterm.on("format-window-title", function() return "firstboat" end)   -- not python.exe

-- The panes look at their boats about once a second while the window is in front, and seldom behind it.
wezterm.on("window-focus-changed", function(window)
  report(function() write(given("FIRSTBOAT_FOCUS"), window:is_focused() and "1\n" or "0\n") end)()
end)

wezterm.on("gui-startup", function()
  local _, _, window = wezterm.mux.spawn_window({})
  normal_size(window:gui_window())
  listen(window)
end)
return config
