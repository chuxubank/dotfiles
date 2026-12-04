local wezterm = require("wezterm")
local act = wezterm.action

-- Each passthrough stops WezTerm taking a key that a mux default or a pane
-- program uses. A disabled mux still counts. The receiver for every entry is
-- recorded in docs/keybindings/wezterm.md.
-- Super+T and Ctrl+Tab stay with WezTerm. Super+R still reloads, and Super+F
-- still searches its scrollback. Ctrl+Cmd+F is fullscreen.

local keys = {}

local function passthrough(key, mods)
  table.insert(keys, {
    key = key,
    mods = mods,
    action = act.DisableDefaultAssignment,
  })
end

passthrough("t", "CTRL|SHIFT")
passthrough("w", "CTRL|SHIFT")
passthrough("r", "CTRL")
passthrough("r", "CTRL|SHIFT")
passthrough("f", "CTRL|SHIFT")
passthrough("PageUp", "CTRL")
passthrough("PageDown", "CTRL")
passthrough("PageUp", "CTRL|SHIFT")
passthrough("PageDown", "CTRL|SHIFT")
passthrough("Z", "CTRL|SHIFT")
passthrough('"', "CTRL|SHIFT|ALT")
passthrough("%", "CTRL|SHIFT|ALT")
passthrough("Enter", "ALT")

for _, key in ipairs({ "LeftArrow", "DownArrow", "UpArrow", "RightArrow" }) do
  passthrough(key, "CMD")
end

table.insert(keys, {
  key = "B",
  mods = "CTRL|SHIFT",
  action = act.EmitEvent("toggle-opacity"),
})
table.insert(keys, {
  key = "l",
  mods = "CTRL|SHIFT|ALT",
  action = act.ShowLauncher,
})
table.insert(keys, {
  key = "P",
  mods = "CMD|SHIFT",
  action = act.ActivateCommandPalette,
})

if wezterm.target_triple:find("darwin", 1, true) then
  table.insert(keys, {
    key = "f",
    mods = "CTRL|CMD",
    action = act.ToggleFullScreen,
  })
else
  table.insert(keys, {
    key = "F11",
    action = act.ToggleFullScreen,
  })
end

return keys
