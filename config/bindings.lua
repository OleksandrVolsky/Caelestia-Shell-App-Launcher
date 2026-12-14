-- Loaded by hypr-user.lua; removing 'state/enabled' restores the original binds.
local base = os.getenv('HOME') .. '/.config/caelestia/Caelestia-Shell-App-Launcher/'
local enabled = io.open(base .. 'state/enabled', 'r')
if not enabled then return end
enabled:close()
local function remove(keys)
    if type(keys) == 'table' then
        for _, key in pairs(keys) do remove(key) end
    elseif type(keys) == 'string' and keys:match('%S') then
        hl.unbind(keys)
    end
end
remove(require('variables').kbLauncher)
local command = '/usr/bin/python ' .. string.format('%q', base .. 'main.py')
hl.bind('SUPER + SUPER_L', hl.dsp.exec_cmd(command .. ' --tap'), {release = true})
hl.bind('SUPER + SUPER_R', hl.dsp.exec_cmd(command .. ' --tap'), {release = true})
-- Direct fallback and access to Caelestia's commands/calculator.
hl.bind('SUPER + A', hl.dsp.exec_cmd(command))
hl.bind('SUPER + CTRL + SPACE', hl.dsp.global('caelestia:launcher'))

-- Position and size are managed by the layer-shell widget and src/styles/variables.css.

-- Blur the visible panel; ignore the transparent click-to-dismiss area.
-- https://wiki.hypr.land/configuring/core/rules/layer-rules/
hl.layer_rule({
    match = { namespace = "caelestia-app-grid" },
    blur = true,
    ignore_alpha = 0.25,
})
