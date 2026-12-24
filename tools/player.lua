local utils = require "mp.utils"
local assdraw = require "mp.assdraw"

local last_enter_at = 0
local last_left_at = 0
local last_replay_at = 0
local last_esc_at = 0
local esc_timer = nil
local ESC_DOUBLE_SEC = 0.45
local DOUBLE_TAP_SEC = 0.45
local REPLAY_MERGE_SEC = 1.0
local SUBTITLE_HOLD_MAX_SEC = 3.0
local opts = {
  session_id = "",
  events_file = "",
  window_state_file = "",
  mode = "",
  feed_chain = "",
  can_go_prev = "",
  feed_id = "",
  clip_index = "",
  clip_end = "",
  segments_file = "",
  phrase_data_file = "",
  subtitle_default_visible = "",
}

local clip_end_sec = nil
local clip_end_fired = false
local pending_feed_clip = nil
local preloaded_next = nil
local preload_ready = false
local pending_finalize_timer = nil
local FEED_PROGRESS_OSD_SEC = 3.0

local transition_overlay = mp.create_osd_overlay("ass-events")
transition_overlay.z = 300
local unlock_overlay = mp.create_osd_overlay("ass-events")
unlock_overlay.z = 280
local phrase_overlay = mp.create_osd_overlay("ass-events")
phrase_overlay.z = 260
local phrase_data = nil
local phrase_intro_active = false

local UNLOCK_REQUIRED_RECENT = 4
local UNLOCK_WINDOW_SEC = 60.0
local UNLOCK_DEBOUNCE_SEC = 0.5
local UNLOCK_REPLAY_DEBOUNCE_SEC = 0.15
local SLOW_REPLAY_SPEED = 0.75
local unlock_states = {}
local active_unlock_idx = nil
local pending_seek_target_idx = nil
local pending_seek_until = 0
local locked_sentence_idx = nil
local last_lock_loop_at = 0
local slow_replay_end_sec = nil
local unlock_btn_en = nil
local unlock_btn_zh = nil
local get_unlock_state, record_recent_listen, render_unlock_overlay

local BLOCK_MIN_PCT = 0.03
local BLOCK_DEFAULT_W_PCT = 0.5
local BLOCK_DEFAULT_H_PCT = 0.10
local BLOCK_DEFAULT_X_PCT = 0.25
local BLOCK_DEFAULT_Y_PCT = 0.78
local BLOCK_PANEL_W = 292
local SLIDER_IDS = { "x", "y", "w", "h" }
local SLIDER_LABELS = { x = "左右", y = "上下", w = "宽度", h = "高度" }

local block = {
  enabled = false,
  coord_space = "video",
  x_pct = BLOCK_DEFAULT_X_PCT,
  y_pct = BLOCK_DEFAULT_Y_PCT,
  w_pct = BLOCK_DEFAULT_W_PCT,
  h_pct = BLOCK_DEFAULT_H_PCT,
}
local block_edit_mode = false
local slider_drag_id = nil
local saved_drag_deadzone = nil
local block_coord_migrated = false
local panel_state = { px = 0, py = 0, pw = BLOCK_PANEL_W, ph = 0, sliders = {} }
local block_overlay = mp.create_osd_overlay("ass-events")
block_overlay.z = 200
local block_overlay_timer = nil
local subtitle_hold_timer = nil
local subtitle_hold_restore_visible = nil
local sentence_segments = {}
local osd_dimensions

local function read_opts()
  local ok, options = pcall(require, "mp.options")
  if ok then
    options.read_options(opts, "player")
  end
end

local function script_opt(name)
  local value = opts[name]
  if value == nil or value == "" then
    return nil
  end
  return value
end

local function log(msg)
  mp.osd_message(msg, 1.5)
  mp.msg.info(msg)
end

local function toast(msg, duration)
  mp.osd_message(msg, duration or 2.5)
  mp.msg.info(msg)
end

local function show_feed_progress(text)
  if not text or text == "" then
    return
  end
  toast(text, FEED_PROGRESS_OSD_SEC)
end

local window_save_timer = nil

local function is_valid_pixel_geometry(geometry)
  if geometry == nil or geometry == "" then
    return false
  end
  local w, h, x, y = geometry:match("^(%d+)x(%d+)%+(-?%d+)%+(-?%d+)$")
  if not w then
    return false
  end
  w, h = tonumber(w), tonumber(h)
  return w and h and w >= 200 and h >= 150
end

local function persist_window_state()
  local path = script_opt("window_state_file")
  if not path or path == "" then
    return
  end
  local geometry = mp.get_property("geometry")
  if not is_valid_pixel_geometry(geometry) then
    return
  end
  local fullscreen = mp.get_property_bool("fullscreen")
  local payload = string.format(
    '{"geometry":%s,"fullscreen":%s}\n',
    utils.format_json(geometry),
    fullscreen and "true" or "false"
  )
  local file = io.open(path, "w")
  if file then
    file:write(payload)
    file:close()
  end
end

local function schedule_persist_window_state()
  if window_save_timer then
    window_save_timer:kill()
  end
  window_save_timer = mp.add_timeout(0.4, function()
    window_save_timer = nil
    persist_window_state()
  end)
end

local function append_event(event_type, time_pos, extra_json)
  local events_file = script_opt("events_file")
  if not events_file then
    return
  end
  local payload = string.format(
    '{"type":"%s","time_pos":%.3f%s}\n',
    event_type,
    time_pos or mp.get_property_number("time-pos") or 0,
    extra_json or ""
  )
  local file = io.open(events_file, "a")
  if file then
    file:write(payload)
    file:close()
  end
end

local function remove_last_replay_event()
  local events_file = script_opt("events_file")
  if not events_file then
    return
  end
  local file = io.open(events_file, "r")
  if not file then
    return
  end
  local content = file:read("*a")
  file:close()
  if not content or content == "" then
    return
  end
  local lines = {}
  for line in content:gmatch("[^\r\n]+") do
    if line ~= "" then
      lines[#lines + 1] = line
    end
  end
  if #lines == 0 then
    return
  end
  local last = lines[#lines]
  if not last:match('"type"%s*:%s*"replay"') then
    return
  end
  lines[#lines] = nil
  local out = io.open(events_file, "w")
  if out then
    if #lines > 0 then
      out:write(table.concat(lines, "\n") .. "\n")
    end
    out:close()
  end
end

local function record_replay()
  append_event("replay")
  last_replay_at = mp.get_time()
end

local function record_prev_sentence()
  local now = mp.get_time()
  if last_replay_at > 0 and (now - last_replay_at) < REPLAY_MERGE_SEC then
    remove_last_replay_event()
  end
  append_event("prev_sentence")
  last_replay_at = 0
end

local function load_sentence_segments(path)
  sentence_segments = {}
  unlock_states = {}
  active_unlock_idx = nil
  pending_seek_target_idx = nil
  pending_seek_until = 0
  locked_sentence_idx = nil
  last_lock_loop_at = 0
  slow_replay_end_sec = nil
  unlock_btn_en = nil
  unlock_btn_zh = nil
  unlock_overlay:remove()
  if not path or path == "" then
    return
  end
  local file = io.open(path, "r")
  if not file then
    mp.msg.warn("Sentence segments not found: " .. path)
    return
  end
  local content = file:read("*a")
  file:close()
  local ok, data = pcall(utils.parse_json, content or "")
  if not ok or type(data) ~= "table" or type(data.sentences) ~= "table" then
    mp.msg.warn("Could not parse sentence segments: " .. path)
    return
  end
  for _, item in ipairs(data.sentences) do
    if type(item) == "table" and type(item.start) == "number" and type(item["end"]) == "number" then
      sentence_segments[#sentence_segments + 1] = {
        start = item.start,
        ["end"] = item["end"],
        text_en = type(item.text_en) == "string" and item.text_en or "",
        text_zh = type(item.text_zh) == "string" and item.text_zh or "",
      }
    end
  end
end

local function sentence_context(pos)
  local inside_idx = nil
  local previous_idx = nil
  for idx, segment in ipairs(sentence_segments) do
    if pos >= segment.start and pos <= segment["end"] then
      inside_idx = idx
      previous_idx = idx > 1 and (idx - 1) or nil
    elseif pos > segment["end"] then
      previous_idx = idx
    elseif pos < segment.start then
      if not inside_idx and (segment.start - pos) <= 0.05 then
        inside_idx = idx
        previous_idx = idx > 1 and (idx - 1) or nil
      end
      break
    end
  end
  return inside_idx, previous_idx
end

local function segment_seek_pos(idx)
  local segment = sentence_segments[idx]
  if not segment then
    return 0
  end
  local prev = idx > 1 and sentence_segments[idx - 1] or nil
  if not prev or (segment.start - prev["end"]) >= 0.12 then
    return math.max(0, segment.start - 0.03)
  end
  return segment.start
end

local function effective_sentence_context()
  if pending_seek_target_idx and mp.get_time() < pending_seek_until and sentence_segments[pending_seek_target_idx] then
    local idx = pending_seek_target_idx
    return idx, (idx > 1 and (idx - 1) or nil)
  end
  local pos = mp.get_property_number("time-pos")
  if not pos then
    return nil, nil
  end
  return sentence_context(pos)
end

local function seek_segment_start(idx, message)
  local segment = sentence_segments[idx]
  if not segment then
    return false
  end
  local is_same_replay = (message == "Replay sentence")
  local is_prev_jump = (message == "Previous sentence")
  if locked_sentence_idx and locked_sentence_idx ~= idx then
    locked_sentence_idx = idx
    last_lock_loop_at = mp.get_time()
  end
  if active_unlock_idx and active_unlock_idx ~= idx and unlock_states[active_unlock_idx] then
    unlock_states[active_unlock_idx].en_visible = false
    unlock_states[active_unlock_idx].zh_visible = false
  end
  local st = get_unlock_state(idx)
  if st then
    st.counted_this_pass = false
  end
  active_unlock_idx = idx
  pending_seek_target_idx = idx
  pending_seek_until = mp.get_time() + 0.35

  local unlocked_toast = false
  if is_same_replay or (is_prev_jump and st and st.en_unlocked and not st.zh_unlocked and not st.en_manually_hidden) then
    -- Count explicit replay (or jumping right back to an EN-unlocked sentence) immediately so
    -- the 4th listen shows English and the 5th listen shows Chinese from the very first millisecond.
    local recorded, changed = record_recent_listen(idx, true)
    if st then
      st.counted_this_pass = recorded
    end
    unlocked_toast = changed
  else
    render_unlock_overlay()
  end
  mp.commandv("seek", segment_seek_pos(idx), "absolute+exact")
  mp.set_property_bool("pause", false)
  if not unlocked_toast then
    if locked_sentence_idx and not is_same_replay then
      log(message .. " · 单句循环")
    else
      log(message)
    end
  end
  return true
end

local function seek_segment_current()
  if #sentence_segments == 0 then
    return false
  end
  local inside_idx, previous_idx = effective_sentence_context()
  if not inside_idx and not previous_idx and not mp.get_property_number("time-pos") then
    return false
  end
  local target_idx = inside_idx or previous_idx or 1
  return seek_segment_start(target_idx, "Replay sentence")
end

local function seek_segment_previous()
  if #sentence_segments == 0 then
    return false
  end
  local inside_idx, previous_idx = effective_sentence_context()
  if not inside_idx and not previous_idx and not mp.get_property_number("time-pos") then
    return false
  end
  local target_idx = nil
  if inside_idx then
    target_idx = inside_idx - 1
  else
    target_idx = previous_idx
  end
  if not target_idx or target_idx < 1 then
    toast("已是第一句", 1.2)
    return true
  end
  return seek_segment_start(target_idx, "Previous sentence")
end

local function seek_segment_next()
  if #sentence_segments == 0 then
    return false
  end
  local inside_idx, previous_idx = effective_sentence_context()
  if not inside_idx and not previous_idx and not mp.get_property_number("time-pos") then
    return false
  end
  local target_idx = nil
  if inside_idx then
    target_idx = inside_idx + 1
  elseif previous_idx then
    target_idx = previous_idx + 1
  else
    target_idx = 1
  end
  if not sentence_segments[target_idx] then
    toast("已是最后一句", 1.2)
    return true
  end
  return seek_segment_start(target_idx, "Next sentence")
end

local function seek_sentence(previous)
  if previous then
    if not seek_segment_previous() then
      mp.commandv("sub-seek", "-1")
      mp.set_property_bool("pause", false)
      log("Previous sentence")
    end
    record_prev_sentence()
  else
    if not seek_segment_current() then
      mp.commandv("sub-seek", "0")
      mp.set_property_bool("pause", false)
      log("Replay sentence")
    end
    record_replay()
  end
end

local function seek_next_sentence()
  if not seek_segment_next() then
    mp.commandv("sub-seek", "1")
    mp.set_property_bool("pause", false)
    log("Next sentence")
  end
  append_event("next_sentence")
end

local function seek_previous_sentence_start()
  if not seek_segment_previous() then
    mp.commandv("sub-seek", "-1")
    mp.set_property_bool("pause", false)
    log("Previous sentence")
  end
  record_prev_sentence()
end

local function mark_sentence()
  append_event("manual_mark", nil, ',"important":true,"ai_note":"user_marked_important"')
  toast("已标记 · 重要句", 2.0)
end

local function feed_mode()
  return script_opt("mode") == "feed"
end

local function feed_chain()
  local value = script_opt("feed_chain")
  return value == "yes" or value == "true" or value == "1"
end

local function phrase_loop_mode()
  return phrase_data ~= nil
end

local function ass_escape_text(text)
  text = tostring(text or "")
  text = text:gsub("\\", "\\\\")
  text = text:gsub("{", "\\{")
  text = text:gsub("}", "\\}")
  text = text:gsub("\n", "\\N")
  return text
end

local function load_phrase_data(path)
  phrase_data = nil
  if not path or path == "" then
    return
  end
  local file = io.open(path, "r")
  if not file then
    mp.msg.warn("Phrase data not found: " .. path)
    return
  end
  local content = file:read("*a")
  file:close()
  local ok, data = pcall(utils.parse_json, content or "")
  if not ok or type(data) ~= "table" then
    mp.msg.warn("Could not parse phrase data: " .. path)
    return
  end
  if type(data.loop_start) ~= "number" or type(data.loop_end) ~= "number" then
    mp.msg.warn("Phrase data missing loop_start/loop_end")
    return
  end
  phrase_data = data
end

local function phrase_line_at(pos)
  if not phrase_data or type(phrase_data.lines) ~= "table" then
    return nil
  end
  for _, line in ipairs(phrase_data.lines) do
    if type(line) == "table"
      and type(line.start) == "number"
      and type(line["end"]) == "number"
      and pos >= line.start
      and pos < line["end"] then
      return line
    end
  end
  return nil
end

local function update_phrase_overlay()
  if not phrase_loop_mode() then
    phrase_overlay:remove()
    return
  end
  local osd_w, osd_h = osd_dimensions()
  local pos = mp.get_property_number("time-pos")
  if not osd_w or not pos then
    return
  end
  local line = phrase_intro_active
    and { text = phrase_data.phrase_text or "", focus = true }
    or phrase_line_at(pos)
  if not line or not line.text or line.text == "" then
    phrase_overlay:remove()
    return
  end
  local is_focus = line.focus == true
  local font_size = is_focus and math.max(44, math.floor(osd_h * 0.070)) or math.max(30, math.floor(osd_h * 0.050))
  local margin_v = is_focus and math.floor(osd_h * 0.115) or math.floor(osd_h * 0.090)
  local color = is_focus and "00E8FF" or "F3F1EA"
  phrase_overlay.res_x = osd_w
  phrase_overlay.res_y = osd_h
  phrase_overlay.data = string.format(
    "{\\an2\\pos(%d,%d)\\bord4\\shad0\\b%d\\fs%d\\c&H%s&\\3c&H000000&}%s",
    math.floor(osd_w / 2),
    osd_h - margin_v,
    is_focus and 1 or 0,
    font_size,
    color,
    ass_escape_text(line.text)
  )
  phrase_overlay:update()
end

local function check_phrase_loop()
  if not phrase_loop_mode() then
    return
  end
  local pos = mp.get_property_number("time-pos")
  if phrase_intro_active then
    if pos and pos >= (phrase_data.focus_end or phrase_data.loop_start) - 0.03 then
      phrase_intro_active = false
      mp.commandv("seek", phrase_data.loop_start, "absolute+exact")
      mp.set_property_bool("pause", false)
      update_phrase_overlay()
    end
    return
  end
  if pos and pos >= phrase_data.loop_end - 0.03 then
    mp.commandv("seek", phrase_data.loop_start, "absolute+exact")
    mp.set_property_bool("pause", false)
  end
end

local function start_phrase_intro()
  if not phrase_loop_mode() then
    return
  end
  phrase_intro_active = true
  mp.commandv("seek", phrase_data.focus_start or phrase_data.loop_start, "absolute+exact")
  mp.set_property_bool("pause", false)
  update_phrase_overlay()
end

local function bind_forced_key(key, name, fn, opts)
  local ok, err = pcall(mp.add_forced_key_binding, key, name, fn, opts)
  if not ok then
    mp.msg.warn(string.format("Could not bind key %s: %s", key, tostring(err)))
  end
end

local function can_go_prev()
  local value = script_opt("can_go_prev") or opts.can_go_prev
  return value == "yes" or value == "true" or value == "1"
end

local function block_config_path()
  local home = os.getenv("HOME")
  if not home or home == "" then
    return nil
  end
  return home .. "/.english-player/subtitle-block.json"
end

local function clamp_pct(value, min_value, max_value)
  if value < min_value then
    return min_value
  end
  if value > max_value then
    return max_value
  end
  return value
end

local function slider_range(id)
  if id == "x" then
    return 0, math.max(0, 1 - block.w_pct)
  end
  if id == "y" then
    return 0, math.max(0, 1 - block.h_pct)
  end
  if id == "w" then
    return BLOCK_MIN_PCT, math.max(BLOCK_MIN_PCT, 1 - block.x_pct)
  end
  if id == "h" then
    return BLOCK_MIN_PCT, math.max(BLOCK_MIN_PCT, 1 - block.y_pct)
  end
  return 0, 1
end

local function slider_fraction(id)
  local min_value, max_value = slider_range(id)
  local span = max_value - min_value
  if span <= 0 then
    return 0
  end
  local current = block[id .. "_pct"]
  return clamp_pct((current - min_value) / span, 0, 1)
end

local function set_slider_fraction(id, fraction)
  fraction = clamp_pct(fraction, 0, 1)
  local min_value, max_value = slider_range(id)
  block[id .. "_pct"] = min_value + fraction * (max_value - min_value)
end

local function apply_slider_mouse(id, mx)
  local slider = panel_state.sliders[id]
  if not slider or slider.track_w <= 0 then
    return
  end
  set_slider_fraction(id, (mx - slider.track_x) / slider.track_w)
end

local function hit_slider(mx, my)
  for _, id in ipairs(SLIDER_IDS) do
    local slider = panel_state.sliders[id]
    if slider then
      local left = slider.track_x - 10
      local right = slider.track_x + slider.track_w + 10
      local top = slider.row_y - 6
      local bottom = slider.row_y + 46
      if mx >= left and mx <= right and my >= top and my <= bottom then
        return id
      end
    end
  end
  return nil
end

local function load_block_config()
  local path = block_config_path()
  if not path then
    return
  end
  local file = io.open(path, "r")
  if not file then
    return
  end
  local content = file:read("*a")
  file:close()
  if not content or content == "" then
    return
  end
  local ok, data = pcall(utils.parse_json, content)
  if not ok or type(data) ~= "table" then
    return
  end
  if type(data.enabled) == "boolean" then
    block.enabled = data.enabled
  end
  if type(data.coord_space) == "string" then
    block.coord_space = data.coord_space
  else
    block.coord_space = "osd"
  end
  if type(data.x_pct) == "number" then
    block.x_pct = clamp_pct(data.x_pct, 0, 1 - BLOCK_MIN_PCT)
  end
  if type(data.y_pct) == "number" then
    block.y_pct = clamp_pct(data.y_pct, 0, 1 - BLOCK_MIN_PCT)
  end
  if type(data.w_pct) == "number" then
    block.w_pct = clamp_pct(data.w_pct, BLOCK_MIN_PCT, 1)
  end
  if type(data.h_pct) == "number" then
    block.h_pct = clamp_pct(data.h_pct, BLOCK_MIN_PCT, 1)
  end
  block_coord_migrated = block.coord_space == "video"
end

local function save_block_config()
  local path = block_config_path()
  if not path then
    return
  end
  local dir = path:match("^(.*)/[^/]+$")
  if dir then
    os.execute('mkdir -p "' .. dir:gsub('"', '\\"') .. '"')
  end
  local payload = utils.format_json({
    enabled = block.enabled,
    coord_space = "video",
    x_pct = block.x_pct,
    y_pct = block.y_pct,
    w_pct = block.w_pct,
    h_pct = block.h_pct,
  })
  local file = io.open(path, "w")
  if file then
    file:write(payload)
    file:close()
  end
end

function osd_dimensions()
  local ok, w, h = pcall(mp.get_osd_size)
  if ok and w and h and w > 0 and h > 0 then
    return w, h
  end
  w = mp.get_property_number("osd-width")
  h = mp.get_property_number("osd-height")
  if not w or not h or w <= 0 or h <= 0 then
    return nil, nil
  end
  return w, h
end

local function video_source_aspect()
  local params = mp.get_property_native("video-out-params")
  if type(params) ~= "table" then
    return nil
  end
  local vw = params["crop-w"] or params.w
  local vh = params["crop-h"] or params.h
  if type(vw) ~= "number" or type(vh) ~= "number" or vw <= 0 or vh <= 0 then
    return nil
  end
  if type(params.aspect) == "number" and params.aspect > 0 then
    return params.aspect
  end
  return vw / vh
end

-- Actual rendered video rectangle inside the window (letterbox-aware).
local function video_display_rect()
  local osd_w, osd_h = osd_dimensions()
  if not osd_w then
    return nil
  end
  local video_aspect = video_source_aspect()
  if not video_aspect or video_aspect <= 0 then
    return 0, 0, osd_w, osd_h
  end

  local window_aspect = osd_w / osd_h
  local dw, dh, ox, oy
  if video_aspect > window_aspect then
    dw = osd_w
    dh = osd_w / video_aspect
    ox = 0
    oy = (osd_h - dh) / 2
  else
    dh = osd_h
    dw = osd_h * video_aspect
    ox = (osd_w - dw) / 2
    oy = 0
  end

  return math.floor(ox + 0.5), math.floor(oy + 0.5), math.max(1, math.floor(dw + 0.5)), math.max(1, math.floor(dh + 0.5))
end

local function maybe_migrate_block_coords()
  if block_coord_migrated or block.coord_space == "video" then
    block_coord_migrated = true
    return
  end
  local ox, oy, vw, vh = video_display_rect()
  local osd_w, osd_h = osd_dimensions()
  if not ox or not osd_w or vw <= 0 or vh <= 0 then
    return
  end

  block.x_pct = clamp_pct(((block.x_pct * osd_w) - ox) / vw, 0, 1 - BLOCK_MIN_PCT)
  block.y_pct = clamp_pct(((block.y_pct * osd_h) - oy) / vh, 0, 1 - BLOCK_MIN_PCT)
  block.w_pct = clamp_pct((block.w_pct * osd_w) / vw, BLOCK_MIN_PCT, 1)
  block.h_pct = clamp_pct((block.h_pct * osd_h) / vh, BLOCK_MIN_PCT, 1)
  block.coord_space = "video"
  block_coord_migrated = true
  save_block_config()
end

local function block_rect_px()
  maybe_migrate_block_coords()
  local ox, oy, vw, vh = video_display_rect()
  if not ox then
    return nil
  end
  local x = ox + math.floor(block.x_pct * vw + 0.5)
  local y = oy + math.floor(block.y_pct * vh + 0.5)
  local w = math.max(1, math.floor(block.w_pct * vw + 0.5))
  local h = math.max(1, math.floor(block.h_pct * vh + 0.5))
  if x + w > ox + vw then
    w = ox + vw - x
  end
  if y + h > oy + vh then
    h = oy + vh - y
  end
  return x, y, w, h
end

local function ass_solid_rect(x, y, w, h, color_bgr, alpha_hex)
  local shape = assdraw.ass_new()
  shape.scale = 1
  shape:draw_start()
  shape:rect_cw(0, 0, w, h)
  shape:draw_stop()
  return string.format(
    "{\\an7\\pos(%d,%d)\\1c&H%s&\\1a&H%s&\\bord0\\shad0}%s",
    x,
    y,
    color_bgr,
    alpha_hex,
    shape.text
  )
end

local function ass_text(x, y, text, size, color_bgr, align)
  return string.format(
    "{\\an%d\\pos(%d,%d)\\fnHiragino Sans GB\\fs%d\\1c&H%s&\\bord0\\shad0}%s",
    align or 7,
    x,
    y,
    size,
    color_bgr,
    text
  )
end

local function pct_text(value)
  return string.format("%.0f%%", value * 100)
end

local function update_panel_layout(osd_w, osd_h)
  local pw = BLOCK_PANEL_W
  local ph = 330
  local px = osd_w - pw - 16
  local py = math.max(16, math.floor(osd_h * 0.16))
  panel_state.px = px
  panel_state.py = py
  panel_state.pw = pw
  panel_state.ph = ph
  panel_state.sliders = {}
  for index, id in ipairs(SLIDER_IDS) do
    local row_y = py + 52 + (index - 1) * 58
    panel_state.sliders[id] = {
      id = id,
      row_y = row_y,
      track_x = px + 72,
      track_y = row_y + 24,
      track_w = pw - 88,
      track_h = 8,
      handle_r = 8,
    }
  end
end

local function draw_hslider(slider, fraction, active)
  local tx = slider.track_x
  local ty = slider.track_y
  local tw = slider.track_w
  local th = slider.track_h
  local parts = {
    ass_solid_rect(tx, ty, tw, th, "3A3A3A", "00"),
  }
  local fill_w = math.max(2, math.floor(tw * fraction + 0.5))
  parts[#parts + 1] = ass_solid_rect(tx, ty, fill_w, th, "00A5FF", active and "00" or "50")
  local hx = tx + math.floor(tw * fraction + 0.5)
  local hr = slider.handle_r
  parts[#parts + 1] = ass_solid_rect(hx - hr, ty + math.floor(th / 2) - hr, hr * 2, hr * 2, "FFFFFF", "00")
  if active then
    parts[#parts + 1] = ass_solid_rect(hx - hr - 1, ty + math.floor(th / 2) - hr - 1, hr * 2 + 2, hr * 2 + 2, "00D5FF", "60")
  end
  return table.concat(parts, "\n")
end

local function build_edit_panel(osd_w, osd_h)
  update_panel_layout(osd_w, osd_h)
  local px = panel_state.px
  local py = panel_state.py
  local pw = panel_state.pw
  local ph = panel_state.ph
  local lines = {
    ass_solid_rect(px, py, pw, ph, "202020", "30"),
    ass_text(px + 16, py + 18, "字幕遮挡调整", 26, "FFFFFF", 7),
    ass_text(px + 16, py + 42, "相对画面比例，全屏也准", 18, "909090", 7),
  }
  for _, id in ipairs(SLIDER_IDS) do
    local slider = panel_state.sliders[id]
    local fraction = slider_fraction(id)
    local active = slider_drag_id == id
    lines[#lines + 1] = ass_text(px + 16, slider.row_y, SLIDER_LABELS[id], 20, active and "00D5FF" or "E0E0E0", 7)
    lines[#lines + 1] = ass_text(
      px + pw - 16,
      slider.row_y,
      pct_text(block[id .. "_pct"]),
      20,
      active and "00D5FF" or "C0C0C0",
      9
    )
    lines[#lines + 1] = draw_hslider(slider, fraction, active)
  end
  lines[#lines + 1] = ass_text(px + 16, py + ph - 22, "Enter/E 保存退出", 18, "909090", 7)
  return table.concat(lines, "\n")
end

local function update_block_overlay()
  if not block.enabled then
    block_overlay:remove()
    return
  end
  local osd_w, osd_h = osd_dimensions()
  if not osd_w then
    return
  end
  local x, y, w, h = block_rect_px()
  if not x then
    return
  end

  block_overlay.res_x = osd_w
  block_overlay.res_y = osd_h

  local paused = mp.get_property_bool("pause")
  if paused and not block_edit_mode then
    block_overlay:remove()
    return
  end

  local parts = {
    ass_solid_rect(x, y, w, h, "000000", block_edit_mode and "30" or "00"),
  }
  if block_edit_mode then
    local edge = 4
    parts[#parts + 1] = ass_solid_rect(x, y - 2, w, edge, "00A5FF", "00")
    parts[#parts + 1] = ass_solid_rect(x, y + h - 2, w, edge, "00A5FF", "00")
    parts[#parts + 1] = ass_solid_rect(x - 2, y, edge, h, "00A5FF", "00")
    parts[#parts + 1] = ass_solid_rect(x + w - 2, y, edge, h, "00A5FF", "00")
    local vx, vy, vw, vh = video_display_rect()
    if vx then
      parts[#parts + 1] = ass_solid_rect(vx, vy, vw, vh, "FFFFFF", "90")
    end
    parts[#parts + 1] = build_edit_panel(osd_w, osd_h)
  end
  block_overlay.data = table.concat(parts, "\n")
  block_overlay:update()
end

local function schedule_block_overlay_update(delay)
  if block_overlay_timer then
    block_overlay_timer:kill()
  end
  block_overlay_timer = mp.add_timeout(delay or 0.05, function()
    block_overlay_timer = nil
    update_block_overlay()
  end)
end

get_unlock_state = function(idx)
  if not idx then
    return nil
  end
  local st = unlock_states[idx]
  if not st then
    st = {
      listen_times = {},       -- timestamps (mp.get_time) within rolling 60s window
      last_record_at = -999,
      en_unlocked = false,
      en_visible = false,
      en_manually_hidden = false,
      en_shown_at = nil,
      zh_unlocked = false,
      zh_visible = false,
      counted_this_pass = false,
    }
    unlock_states[idx] = st
  end
  return st
end

local function prune_recent_listens(st, now)
  local kept = {}
  for _, ts in ipairs(st.listen_times) do
    if (now - ts) <= UNLOCK_WINDOW_SEC then
      kept[#kept + 1] = ts
    end
  end
  st.listen_times = kept
  if #kept == 0 and not st.en_visible then
    st.en_unlocked = false
    st.zh_unlocked = false
    st.en_manually_hidden = false
    st.en_shown_at = nil
  end
  return #kept
end

record_recent_listen = function(idx, from_replay)
  local st = get_unlock_state(idx)
  if not st then
    return false, false
  end
  local now = mp.get_time()
  local min_gap = from_replay and UNLOCK_REPLAY_DEBOUNCE_SEC or UNLOCK_DEBOUNCE_SEC
  if (now - st.last_record_at) < min_gap then
    return false, false
  end
  st.last_record_at = now
  prune_recent_listens(st, now)
  st.listen_times[#st.listen_times + 1] = now
  local recent_count = #st.listen_times

  local changed = false
  if not st.en_unlocked and recent_count >= UNLOCK_REQUIRED_RECENT then
    st.en_unlocked = true
    st.en_visible = true
    st.en_manually_hidden = false
    st.en_shown_at = now
    changed = true
    append_event("replay")
    toast("已盲听3遍 · 第4遍自动显示英文字幕（再重听1遍出中文）", 2.4)
  elseif st.en_unlocked and not st.zh_unlocked and not st.en_manually_hidden then
    local elapsed = st.en_shown_at and (now - st.en_shown_at) or 999
    if from_replay or elapsed >= 0.4 then
      st.zh_unlocked = true
      st.en_visible = true
      st.zh_visible = true
      changed = true
      append_event("replay")
      toast("已带英字再听1遍 · 自动显示中文字幕", 2.4)
    end
  end

  if changed then
    active_unlock_idx = idx
    render_unlock_overlay()
  end
  return true, changed
end

local function current_sentence_idx_for_unlock()
  if #sentence_segments == 0 then
    return nil
  end
  local inside_idx, prev_idx = effective_sentence_context()
  return inside_idx or prev_idx or active_unlock_idx
end

local function point_in_rect(mx, my, rect)
  return rect and mx >= rect.x and mx <= rect.x + rect.w and my >= rect.y and my <= rect.y + rect.h
end

local function cinema_sub_line(x, y, text, font, size, color_bgr, bord, shad, alpha_hex)
  return string.format(
    "{\\an2\\pos(%d,%d)\\fn%s\\fs%d\\b1\\1c&H%s&\\1a&H%s&\\3c&H000000&\\3a&H28&\\4c&H000000&\\4a&H60&\\bord%.1f\\shad%.1f\\blur0.6}%s",
    x,
    y,
    font,
    size,
    color_bgr,
    alpha_hex or "00",
    bord,
    shad,
    ass_escape_text(text)
  )
end

local function subtle_corner_hint(x, y, text, size)
  return string.format(
    "{\\an7\\pos(%d,%d)\\fnHiragino Sans GB\\fs%d\\1c&HE6ECE8&\\1a&H78&\\3c&H000000&\\3a&H80&\\bord1.2\\shad0}%s",
    x,
    y,
    size,
    ass_escape_text(text)
  )
end

render_unlock_overlay = function()
  local idx = locked_sentence_idx or active_unlock_idx
  unlock_btn_en = nil
  unlock_btn_zh = nil
  if not idx or not sentence_segments[idx] then
    unlock_overlay:remove()
    return
  end
  local st = get_unlock_state(idx)
  local is_locked = (locked_sentence_idx == idx)
  if (not st or not st.en_unlocked) and not is_locked then
    unlock_overlay:remove()
    return
  end

  local osd_w, osd_h = osd_dimensions()
  if not osd_w or osd_w <= 0 or not osd_h or osd_h <= 0 then
    return
  end

  local seg = sentence_segments[idx]
  local parts = {}
  local cx = math.floor(osd_w / 2)
  local en_size = math.max(30, math.min(64, math.floor(osd_h * 0.062 + 0.5)))
  local zh_size = math.max(24, math.min(50, math.floor(osd_h * 0.048 + 0.5)))
  local hint_size = math.max(14, math.min(20, math.floor(osd_h * 0.024 + 0.5)))
  local bottom_margin = math.max(24, math.floor(osd_h * 0.045 + 0.5))

  -- Whisper-subtle top-left hint showing unlocked subtitles and/or single-sentence lock state
  local corner_items = {}
  if st and st.en_unlocked then
    corner_items[#corner_items + 1] = st.zh_unlocked and "英 F  中 G" or "英 F"
  end
  if is_locked then
    corner_items[#corner_items + 1] = "单句循环 L"
  end
  if #corner_items > 0 then
    parts[#parts + 1] = subtle_corner_hint(22, 18, table.concat(corner_items, "  ·  "), hint_size)
  end

  -- Fixed slots: English stays anchored on the upper line; Chinese always appears directly underneath.
  local zh_y = osd_h - bottom_margin
  local en_y = zh_y - math.floor(zh_size * 1.28 + 0.5)

  if st and st.en_unlocked and st.en_visible and seg.text_en ~= "" then
    parts[#parts + 1] = cinema_sub_line(
      cx,
      en_y,
      seg.text_en,
      "Helvetica Neue",
      en_size,
      "F2F5F7", -- crisp cinema off-white in ASS BGR (#F7F5F2)
      3.0,
      1.8,
      "00"
    )
  end

  if st and st.en_unlocked and st.zh_visible and seg.text_zh ~= "" then
    parts[#parts + 1] = cinema_sub_line(
      cx,
      zh_y,
      seg.text_zh,
      "Hiragino Sans GB",
      zh_size,
      "9CE4FF", -- warm soft gold in ASS BGR (#FFE49C)
      2.6,
      1.6,
      "00"
    )
  end

  if #parts == 0 then
    unlock_overlay:remove()
    return
  end

  unlock_overlay.res_x = osd_w
  unlock_overlay.res_y = osd_h
  unlock_overlay.data = table.concat(parts, "\n")
  unlock_overlay:update()
end

local function unlock_progress_hint(st)
  local now = mp.get_time()
  local recent = prune_recent_listens(st, now)
  return string.format(
    "[盲听中] 60秒内已听 %d/3 遍（盲听满3遍后，第4遍自动出英字，Enter重播 · D慢速）",
    math.min(recent, 3)
  )
end

local function toggle_unlocked_en()
  local idx = current_sentence_idx_for_unlock()
  if not idx then
    toast("当前位置无字幕句", 1.5)
    return
  end
  active_unlock_idx = idx
  local st = get_unlock_state(idx)
  prune_recent_listens(st, mp.get_time())
  if not st.en_unlocked then
    toast(unlock_progress_hint(st), 2.8)
    return
  end
  st.en_visible = not st.en_visible
  st.en_manually_hidden = not st.en_visible
  if st.en_visible then
    if not st.en_shown_at then
      st.en_shown_at = mp.get_time()
    end
  else
    st.zh_visible = false
  end
  render_unlock_overlay()
end

local function toggle_unlocked_zh()
  local idx = current_sentence_idx_for_unlock()
  if not idx then
    toast("当前位置无字幕句", 1.5)
    return
  end
  active_unlock_idx = idx
  local st = get_unlock_state(idx)
  prune_recent_listens(st, mp.get_time())
  if not st.en_unlocked then
    toast(unlock_progress_hint(st), 2.8)
    return
  end
  if not st.zh_unlocked then
    toast("[未解锁中文] 带着英文字幕再重听 1 遍将自动显示中文", 2.8)
    return
  end
  st.zh_visible = not st.zh_visible
  if st.zh_visible then
    st.en_visible = true
  end
  render_unlock_overlay()
end

local function slow_replay_current_sentence()
  if #sentence_segments == 0 then
    mp.set_property_number("speed", SLOW_REPLAY_SPEED)
    mp.commandv("sub-seek", "0")
    mp.set_property_bool("pause", false)
    toast("0.75x 慢速重播", 1.5)
    record_replay()
    return
  end
  local idx = current_sentence_idx_for_unlock() or 1
  local seg = sentence_segments[idx]
  if not seg then
    return
  end
  if active_unlock_idx and active_unlock_idx ~= idx and unlock_states[active_unlock_idx] then
    unlock_states[active_unlock_idx].en_visible = false
    unlock_states[active_unlock_idx].zh_visible = false
  end
  active_unlock_idx = idx
  pending_seek_target_idx = idx
  pending_seek_until = mp.get_time() + 0.35
  local st = get_unlock_state(idx)
  local recorded, unlocked_toast = record_recent_listen(idx, true)
  st.counted_this_pass = recorded
  mp.set_property_number("speed", SLOW_REPLAY_SPEED)
  slow_replay_end_sec = seg["end"] + 0.18
  mp.commandv("seek", segment_seek_pos(idx), "absolute+exact")
  mp.set_property_bool("pause", false)
  if not unlocked_toast then
    toast("0.75x 慢速重播本句", 1.5)
  end
  record_replay()
  render_unlock_overlay()
end

local function toggle_sentence_lock()
  if #sentence_segments == 0 then
    toast("当前视频无字幕句，无法锁句", 1.5)
    return
  end
  if locked_sentence_idx then
    locked_sentence_idx = nil
    toast("已解除单句循环", 1.5)
    render_unlock_overlay()
    return
  end
  local idx = current_sentence_idx_for_unlock() or 1
  local seg = sentence_segments[idx]
  if not seg then
    return
  end
  locked_sentence_idx = idx
  active_unlock_idx = idx
  last_lock_loop_at = mp.get_time()
  local pos = mp.get_property_number("time-pos") or 0
  if pos < seg.start - 0.06 or pos > seg["end"] + 0.02 then
    pending_seek_target_idx = idx
    pending_seek_until = mp.get_time() + 0.35
    mp.commandv("seek", segment_seek_pos(idx), "absolute+exact")
  end
  mp.set_property_bool("pause", false)
  toast("已锁定单句循环（按 L 解除）", 2.0)
  render_unlock_overlay()
end

local function update_progressive_unlock()
  local pos = mp.get_property_number("time-pos")
  if not pos then
    return
  end
  local now = mp.get_time()

  -- Single-sentence AB loop lock: seamlessly repeat locked sentence and advance 60s unlock hands-free
  if locked_sentence_idx and sentence_segments[locked_sentence_idx] and not mp.get_property_bool("pause") then
    local lseg = sentence_segments[locked_sentence_idx]
    if pos >= lseg["end"] + 0.08 and (now - last_lock_loop_at) >= 0.25 then
      last_lock_loop_at = now
      active_unlock_idx = locked_sentence_idx
      pending_seek_target_idx = locked_sentence_idx
      pending_seek_until = now + 0.35
      local st_lock = get_unlock_state(locked_sentence_idx)
      local recorded = record_recent_listen(locked_sentence_idx, true)
      if st_lock then
        st_lock.counted_this_pass = recorded
      end
      if slow_replay_end_sec then
        slow_replay_end_sec = lseg["end"] + 0.18
      end
      mp.commandv("seek", segment_seek_pos(locked_sentence_idx), "absolute+exact")
      render_unlock_overlay()
      return
    end
  end

  if slow_replay_end_sec and pos >= slow_replay_end_sec then
    slow_replay_end_sec = nil
    local cur_spd = mp.get_property_number("speed") or 1.0
    if cur_spd < 0.95 then
      mp.set_property_number("speed", 1.0)
    end
  end

  if #sentence_segments == 0 then
    return
  end
  local inside_idx = sentence_context(pos)
  if not inside_idx then
    return
  end

  -- Ignore stale pre-seek time-pos ticks while mpv is completing an async seek
  if pending_seek_target_idx then
    if inside_idx == pending_seek_target_idx then
      pending_seek_target_idx = nil
    elseif mp.get_time() < pending_seek_until then
      return
    else
      pending_seek_target_idx = nil
    end
  end

  if inside_idx ~= active_unlock_idx then
    if active_unlock_idx and unlock_states[active_unlock_idx] then
      unlock_states[active_unlock_idx].en_visible = false
      unlock_states[active_unlock_idx].zh_visible = false
    end
    active_unlock_idx = inside_idx
    local st_new = get_unlock_state(inside_idx)
    st_new.counted_this_pass = false
    render_unlock_overlay()
  end

  if mp.get_property_bool("pause") then
    return
  end

  local seg = sentence_segments[inside_idx]
  local st = get_unlock_state(inside_idx)
  local dur = math.max(0.2, seg["end"] - seg.start)
  local threshold = seg.start + math.min(0.4, dur * 0.4)

  if pos >= threshold and not st.counted_this_pass then
    local recorded = record_recent_listen(inside_idx, false)
    if recorded then
      st.counted_this_pass = true
    end
  end
end

local function on_block_slider_mouse(event)
  local mx, my = mp.get_mouse_pos()
  if not block_edit_mode then
    if event.event == "down" then
      if point_in_rect(mx, my, unlock_btn_en) then
        toggle_unlocked_en()
        return
      end
      if point_in_rect(mx, my, unlock_btn_zh) then
        toggle_unlocked_zh()
        return
      end
    end
    return
  end
  if event.event == "down" then
    local hit = hit_slider(mx, my)
    if hit then
      slider_drag_id = hit
      apply_slider_mouse(hit, mx)
      update_block_overlay()
    end
    return
  end
  if event.event == "up" and slider_drag_id then
    slider_drag_id = nil
    save_block_config()
    update_block_overlay()
  end
end

local function on_block_slider_mouse_move(_, pos)
  if not block_edit_mode or not slider_drag_id or not pos then
    return
  end
  apply_slider_mouse(slider_drag_id, pos.x)
  update_block_overlay()
end

local function block_status_text()
  if block_edit_mode then
    return "编辑遮挡 · 拖动右侧滑块 · Enter/E 保存"
  end
  if block.enabled then
    if mp.get_property_bool("pause") then
      return "字幕遮挡 · 已开启（暂停时透明）"
    end
    return "字幕遮挡 · 已开启（暂停时透明）"
  end
  return "字幕遮挡 · 已关闭"
end

local function enter_block_edit_mode()
  block_edit_mode = true
  block.enabled = true
  slider_drag_id = nil
  saved_drag_deadzone = mp.get_property_number("input-dragging-deadzone")
  mp.set_property_number("input-dragging-deadzone", 99999)
  mp.set_property("cursor-autohide", "no")
  schedule_block_overlay_update(0.05)
  toast(block_status_text(), 4.0)
end

local function exit_block_edit_mode()
  block_edit_mode = false
  slider_drag_id = nil
  if saved_drag_deadzone then
    mp.set_property_number("input-dragging-deadzone", saved_drag_deadzone)
  end
  saved_drag_deadzone = nil
  mp.set_property("cursor-autohide", "always")
  save_block_config()
  schedule_block_overlay_update(0.05)
  toast(block_status_text(), 2.5)
end

local function toggle_block_edit_mode()
  if block_edit_mode then
    exit_block_edit_mode()
  else
    enter_block_edit_mode()
  end
end

local function toggle_block_enabled()
  block.enabled = not block.enabled
  save_block_config()
  toast(block_status_text(), 2.5)
  schedule_block_overlay_update(0.05)
end

local function on_enter_key()
  if block_edit_mode then
    exit_block_edit_mode()
    return
  end
  local now = mp.get_time()
  local double_tap = (now - last_enter_at) < DOUBLE_TAP_SEC
  last_enter_at = now
  seek_sentence(double_tap)
end

local function on_left_key()
  seek_previous_sentence_start()
end

local function stop_subtitle_hold_timer()
  if subtitle_hold_timer then
    subtitle_hold_timer:kill()
    subtitle_hold_timer = nil
  end
end

local function subtitle_default_visible()
  local value = script_opt("subtitle_default_visible")
  return value == "yes" or value == "true" or value == "1"
end

local function apply_subtitle_default()
  mp.set_property_bool("sub-visibility", subtitle_default_visible())
end

local function toggle_subtitles()
  stop_subtitle_hold_timer()
  subtitle_hold_restore_visible = nil
  if not subtitle_default_visible() and #sentence_segments > 0 then
    toggle_unlocked_en()
    return
  end
  local visible = mp.get_property_bool("sub-visibility")
  mp.set_property_bool("sub-visibility", not visible)
  toast(visible and "字幕已关闭" or "字幕已打开", 1.2)
end

local function restore_subtitle_hold()
  subtitle_hold_timer = nil
  if subtitle_hold_restore_visible ~= nil then
    mp.set_property_bool("sub-visibility", subtitle_hold_restore_visible)
    subtitle_hold_restore_visible = nil
  else
    apply_subtitle_default()
  end
end

local function on_subtitle_hold_key(event)
  local event_name = type(event) == "table" and event.event or "press"
  if #sentence_segments > 0 and not subtitle_default_visible() then
    if event_name == "down" or event_name == "press" then
      toggle_unlocked_en()
    end
    return
  end
  if event_name == "down" or event_name == "press" then
    stop_subtitle_hold_timer()
    subtitle_hold_restore_visible = mp.get_property_bool("sub-visibility")
    mp.set_property_bool("sub-visibility", true)
    subtitle_hold_timer = mp.add_timeout(SUBTITLE_HOLD_MAX_SEC, restore_subtitle_hold)
    return
  end
  if event_name == "up" then
    stop_subtitle_hold_timer()
    restore_subtitle_hold()
  end
end

local function ignore_down_key()
  toast("↓ 已屏蔽", 0.8)
end

local function cancel_esc_timer()
  if esc_timer then
    esc_timer:kill()
    esc_timer = nil
  end
end

local function refresh_clip_end()
  local raw = script_opt("clip_end")
  clip_end_sec = raw and tonumber(raw) or nil
  clip_end_fired = false
end

local function finish_feed_clip(event_type)
  cancel_esc_timer()
  append_event(event_type)
  mp.set_property_bool("pause", true)
end

local function on_esc()
  if phrase_loop_mode() then
    if feed_chain() then
      append_event("quit_all")
    end
    phrase_overlay:remove()
    mp.commandv("quit")
    return
  end
  if not feed_mode() then
    return
  end
  if feed_chain() then
    cancel_esc_timer()
    append_event("quit_all")
    toast("已退出连播", 2.0)
    mp.commandv("quit")
    return
  end
  local now = mp.get_time()
  if now - last_esc_at < ESC_DOUBLE_SEC then
    finish_feed_clip("remove_clip")
    toast("已删除本段，退出", 2.5)
    mp.commandv("quit")
    return
  end
  last_esc_at = now
  cancel_esc_timer()
  toast("退出… 再按 ESC 删除本段", 2.5)
  esc_timer = mp.add_timeout(ESC_DOUBLE_SEC, function()
    esc_timer = nil
    finish_feed_clip("next_clip")
    toast("退出", 1.5)
    mp.commandv("quit")
  end)
end

local function on_feed_next()
  if not feed_mode() or not feed_chain() then
    return
  end
  finish_feed_clip("next_clip")
  toast("下一视频", 1.5)
end

local function on_feed_prev()
  if not feed_mode() or not feed_chain() then
    return
  end
  if not can_go_prev() then
    toast("已是第一个视频", 1.5)
    return
  end
  finish_feed_clip("prev_clip")
  toast("上一视频", 1.5)
end

local function on_feed_remove()
  if not feed_mode() or not feed_chain() then
    return
  end
  finish_feed_clip("remove_clip")
  toast("已删除本视频", 2.5)
end

local function on_esc_quit_all()
  if not feed_mode() then
    return
  end
  cancel_esc_timer()
  append_event("quit_all")
  toast("已退出连播", 2.0)
  mp.commandv("quit")
end

local function help_text()
  if phrase_loop_mode() then
    return "Phrase loop: 当前短语会循环播放 | ESC=退出"
  end
  if feed_mode() and feed_chain() then
    return "推荐连播: ↓=下一视频 | ←/↑=上一句 | →=下一句 | Delete=删除 | ESC=关闭连播"
  end
  if feed_mode() then
    return "推荐: ESC=下一段 | ESC×2=删除 | Cmd+ESC=退出"
  end
  return "Enter=重播 | D=0.75x慢速 | ←/↑=上句 | →=下句 | 盲听3遍后第4遍自动出英字，再听1遍出中文 | M=标记"
end

local function on_enter()
  on_enter_key()
end

local last_progress_at = 0

local function maybe_record_progress()
  local now = mp.get_time()
  if now - last_progress_at < 10 then
    return
  end
  last_progress_at = now
  append_event("progress")
end

local function check_clip_end()
  if not feed_mode() or clip_end_fired or not clip_end_sec then
    return
  end
  local pos = mp.get_property_number("time-pos")
  if pos and pos >= clip_end_sec - 0.08 then
    clip_end_fired = true
    append_event("end")
    mp.set_property_bool("pause", true)
  end
end

local function show_transition_black()
  local osd_w, osd_h = osd_dimensions()
  if not osd_w then
    return
  end
  transition_overlay.res_x = osd_w
  transition_overlay.res_y = osd_h
  transition_overlay.data = ass_solid_rect(0, 0, osd_w, osd_h, "000000", "00")
  transition_overlay:update()
end

local function hide_transition_black()
  transition_overlay:remove()
end

local function mpv_supports_loadfile_index()
  local version = mp.get_property("mpv-version") or ""
  local major, minor = version:match("(%d+)%.(%d+)")
  if not major or not minor then
    return false
  end
  major, minor = tonumber(major), tonumber(minor)
  return major > 0 or minor >= 38
end

local function loadfile_at_start(path, start, mode)
  local load_opts = string.format("start=%.3f,pause=yes", start)
  mode = mode or "replace"
  if mpv_supports_loadfile_index() then
    mp.commandv("loadfile", path, mode, -1, load_opts)
  else
    mp.commandv("loadfile", path, mode, load_opts)
  end
end

local function clip_payload_key(data)
  return string.format(
    "%s|%.3f|%s",
    data.video or "",
    tonumber(data.start) or 0,
    tostring(data.clip_index or "")
  )
end

local function clear_preload()
  if not preloaded_next then
    return
  end
  local count = mp.get_property_number("playlist-count") or 1
  local pos = mp.get_property_number("playlist-pos") or 0
  if count > pos + 1 then
    mp.commandv("playlist-remove", pos + 1)
  end
  preloaded_next = nil
  preload_ready = false
end

local function apply_feed_clip_options(data)
  if data.events_file and data.events_file ~= "" then
    opts.events_file = data.events_file
  end
  if data.feed_id and data.feed_id ~= "" then
    opts.feed_id = data.feed_id
  end
  if data.clip_index and data.clip_index ~= "" then
    opts.clip_index = data.clip_index
  end
  if data.can_go_prev ~= nil and data.can_go_prev ~= "" then
    opts.can_go_prev = data.can_go_prev
  end
  if data.clip_end and data.clip_end ~= "" then
    opts.clip_end = data.clip_end
  else
    opts.clip_end = ""
  end
  if data.segments_file and data.segments_file ~= "" then
    opts.segments_file = data.segments_file
  else
    opts.segments_file = ""
  end
  if data.phrase_data_file and data.phrase_data_file ~= "" then
    opts.phrase_data_file = data.phrase_data_file
    load_phrase_data(opts.phrase_data_file)
  elseif data.phrase_data_file ~= nil then
    opts.phrase_data_file = ""
    phrase_data = nil
    phrase_intro_active = false
    phrase_overlay:remove()
  end
  refresh_clip_end()
  load_sentence_segments(opts.segments_file)
end

local function preload_feed_clip(payload)
  local ok, data = pcall(utils.parse_json, payload or "")
  if not ok or type(data) ~= "table" then
    return
  end
  clear_preload()
  preloaded_next = data
  preload_ready = false
  local label = data.episode_label or "下一视频"
  toast("预加载 · " .. label, 2.0)
  loadfile_at_start(data.video, tonumber(data.start) or 0, "append")
  mp.add_timeout(0.2, function()
    local count = mp.get_property_number("playlist-count") or 1
    local pos = mp.get_property_number("playlist-pos") or 0
    preload_ready = count > pos + 1
  end)
end

local function cancel_pending_finalize()
  if pending_finalize_timer then
    pending_finalize_timer:kill()
    pending_finalize_timer = nil
  end
end

local function finalize_feed_clip_load(data)
  if data.ass and data.ass ~= "" then
    mp.commandv("sub-add", data.ass, "select")
  end
  apply_subtitle_default()
  local start = tonumber(data.start) or 0
  mp.commandv("seek", start, "absolute+exact")
  mp.add_timeout(0.06, function()
    hide_transition_black()
    if phrase_loop_mode() then
      start_phrase_intro()
    else
      mp.set_property_bool("pause", false)
      show_feed_progress(data.progress_text)
    end
  end)
end

local function complete_pending_feed_switch()
  if not pending_feed_clip then
    return
  end
  local data = pending_feed_clip
  pending_feed_clip = nil
  cancel_pending_finalize()
  finalize_feed_clip_load(data)
end

local function schedule_pending_finalize()
  cancel_pending_finalize()
  pending_finalize_timer = mp.add_timeout(0.25, function()
    pending_finalize_timer = nil
    complete_pending_feed_switch()
  end)
end

local function same_media_path(current_path, target_path)
  if not current_path or not target_path or current_path == "" or target_path == "" then
    return false
  end
  return current_path == target_path
end

local function switch_feed_clip_in_place(data)
  apply_feed_clip_options(data)
  show_transition_black()
  mp.set_property_bool("pause", true)
  mp.commandv("sub-remove")
  if data.ass and data.ass ~= "" then
    mp.commandv("sub-add", data.ass, "select")
  end
  apply_subtitle_default()
  mp.commandv("seek", tonumber(data.start) or 0, "absolute+exact")
  mp.add_timeout(0.06, function()
    hide_transition_black()
    if phrase_loop_mode() then
      start_phrase_intro()
    else
      mp.set_property_bool("pause", false)
      show_feed_progress(data.progress_text)
    end
  end)
end

local function apply_new_feed_clip(payload)
  local ok, data = pcall(utils.parse_json, payload or "")
  if not ok or type(data) ~= "table" then
    return
  end
  cancel_esc_timer()
  last_esc_at = 0

  local use_preload = data.use_preload == "yes"
    and preloaded_next
    and preload_ready
    and clip_payload_key(data) == clip_payload_key(preloaded_next)

  apply_feed_clip_options(data)

  if use_preload then
    local count = mp.get_property_number("playlist-count") or 1
    local pos = mp.get_property_number("playlist-pos") or 0
    if count > pos + 1 then
      pending_feed_clip = data
      preloaded_next = nil
      preload_ready = false
      show_transition_black()
      mp.set_property_bool("pause", true)
      mp.commandv("sub-remove")
      mp.commandv("playlist-next", "force")
      schedule_pending_finalize()
      return
    end
  end

  clear_preload()

  local current_path = mp.get_property("path") or ""
  if same_media_path(current_path, data.video or "") then
    pending_feed_clip = nil
    switch_feed_clip_in_place(data)
    return
  end

  pending_feed_clip = data
  show_transition_black()
  mp.set_property_bool("pause", true)
  mp.commandv("sub-remove")
  loadfile_at_start(data.video, tonumber(data.start) or 0, "replace")
  schedule_pending_finalize()
end

read_opts()
load_phrase_data(script_opt("phrase_data_file"))
refresh_clip_end()
load_block_config()
load_sentence_segments(script_opt("segments_file"))

local function apply_feed_progress_message(payload)
  local ok, data = pcall(utils.parse_json, payload or "")
  if not ok or type(data) ~= "table" then
    return
  end
  mp.add_timeout(0.15, function()
    show_feed_progress(data.text)
  end)
end

mp.register_script_message("english-player-new-clip", apply_new_feed_clip)
mp.register_script_message("english-player-preload-clip", preload_feed_clip)
mp.register_script_message("english-player-clear-preload", clear_preload)
mp.register_script_message("english-player-feed-progress", apply_feed_progress_message)
mp.register_script_message("subtitle-hold", function(event_name)
  on_subtitle_hold_key({ event = event_name })
end)

mp.add_forced_key_binding("ENTER", "english-player-replay-forced", on_enter)
mp.add_forced_key_binding("LEFT", "english-player-left-forced", on_left_key)
mp.add_forced_key_binding("UP", "english-player-prev-sentence-up-forced", seek_previous_sentence_start)
mp.add_forced_key_binding("Up", "english-player-prev-sentence-up-alias-forced", seek_previous_sentence_start)
mp.add_forced_key_binding("RIGHT", "english-player-next-forced", seek_next_sentence)
mp.add_forced_key_binding("Right", "english-player-next-alias-forced", seek_next_sentence)
mp.add_forced_key_binding(
  "v",
  "english-player-subtitle-toggle-forced",
  toggle_subtitles
)
mp.add_forced_key_binding(
  "V",
  "english-player-subtitle-toggle-upper-forced",
  toggle_subtitles
)
mp.add_forced_key_binding(
  "f",
  "english-player-subtitle-hold-forced",
  on_subtitle_hold_key,
  { complex = true, repeatable = false }
)
mp.add_forced_key_binding(
  "F",
  "english-player-subtitle-hold-upper-forced",
  on_subtitle_hold_key,
  { complex = true, repeatable = false }
)
mp.add_forced_key_binding("d", "english-player-slow-replay-forced", slow_replay_current_sentence)
mp.add_forced_key_binding("D", "english-player-slow-replay-upper-forced", slow_replay_current_sentence)
mp.add_forced_key_binding("g", "english-player-zh-unlock-forced", toggle_unlocked_zh)
mp.add_forced_key_binding("G", "english-player-zh-unlock-upper-forced", toggle_unlocked_zh)
mp.add_forced_key_binding("l", "english-player-lock-sentence-forced", toggle_sentence_lock)
mp.add_forced_key_binding("L", "english-player-lock-sentence-upper-forced", toggle_sentence_lock)
mp.add_forced_key_binding(
  "MBTN_LEFT",
  "english-player-block-slider-mouse",
  on_block_slider_mouse,
  { complex = true, repeatable = false }
)
mp.observe_property("mouse-pos", "native", on_block_slider_mouse_move)
mp.add_forced_key_binding("b", "english-player-block-toggle-forced", toggle_block_enabled)
mp.add_forced_key_binding("B", "english-player-block-toggle-upper-forced", toggle_block_enabled)
mp.add_forced_key_binding("e", "english-player-block-edit-forced", toggle_block_edit_mode)
mp.add_forced_key_binding("E", "english-player-block-edit-upper-forced", toggle_block_edit_mode)

local RIGHT_SHIFT_KEY = "0x3C"  -- kVK_RightShift on macOS

local function bind_mark_key()
  local platform = mp.get_property("platform")
  if platform == "darwin" then
    mp.add_forced_key_binding(RIGHT_SHIFT_KEY, "english-player-mark-forced", mark_sentence)
  else
    mp.add_forced_key_binding("RShift", "english-player-mark-forced", mark_sentence)
  end
end
bind_mark_key()

-- Fallback when macOS helper lacks Accessibility permission
mp.add_forced_key_binding("m", "english-player-mark-m-forced", mark_sentence)
mp.add_forced_key_binding("M", "english-player-mark-M-forced", mark_sentence)

mp.register_script_message("mark-important", mark_sentence)
bind_forced_key("ESC", "english-player-feed-esc-forced", on_esc)
bind_forced_key("Meta+ESC", "english-player-feed-quit-all-forced", on_esc_quit_all)
if feed_mode() then
  bind_forced_key("DOWN", "english-player-feed-down-forced", on_feed_next)
  bind_forced_key("Down", "english-player-feed-down-alias-forced", on_feed_next)
  bind_forced_key("DEL", "english-player-feed-del-forced", on_feed_remove)
  bind_forced_key("Delete", "english-player-feed-delete-alias-forced", on_feed_remove)
  bind_forced_key("BS", "english-player-feed-bs-forced", on_feed_remove)
  bind_forced_key("Backspace", "english-player-feed-backspace-alias-forced", on_feed_remove)
else
  bind_forced_key("DOWN", "english-player-down-disabled-forced", ignore_down_key)
  bind_forced_key("Down", "english-player-down-disabled-alias-forced", ignore_down_key)
end

mp.register_event("file-loaded", function()
  apply_subtitle_default()
  mp.add_timeout(0.2, function()
    append_event("progress")
  end)

  if pending_feed_clip then
    complete_pending_feed_switch()
  end

  schedule_block_overlay_update(0.2)
  if phrase_loop_mode() then
    start_phrase_intro()
  else
    update_phrase_overlay()
  end
  if not (feed_mode() and feed_chain()) then
    log(help_text())
  end
end)

mp.register_event("video-reconfig", function()
  schedule_block_overlay_update(0.05)
end)

mp.observe_property("time-pos", "number", function()
  maybe_record_progress()
  check_clip_end()
  check_phrase_loop()
  update_phrase_overlay()
  update_progressive_unlock()
end)
mp.observe_property("pause", "bool", function()
  schedule_block_overlay_update(0.05)
end)
mp.observe_property("osd-width", "number", function()
  schedule_block_overlay_update(0.05)
  update_phrase_overlay()
  render_unlock_overlay()
end)
mp.observe_property("osd-height", "number", function()
  schedule_block_overlay_update(0.05)
  update_phrase_overlay()
  render_unlock_overlay()
end)
mp.observe_property("fullscreen", "bool", function()
  schedule_block_overlay_update(0.05)
end)
mp.observe_property("video-out-params", "native", function()
  schedule_block_overlay_update(0.05)
end)

mp.observe_property("geometry", "string", schedule_persist_window_state)
mp.observe_property("fullscreen", "bool", schedule_persist_window_state)

mp.register_event("shutdown", function()
  cancel_esc_timer()
  stop_subtitle_hold_timer()
  hide_transition_black()
  unlock_overlay:remove()
  phrase_overlay:remove()
  clear_preload()
  if window_save_timer then
    window_save_timer:kill()
    window_save_timer = nil
  end
  persist_window_state()
  if block_edit_mode then
    if saved_drag_deadzone then
      mp.set_property_number("input-dragging-deadzone", saved_drag_deadzone)
    end
    save_block_config()
  end
  append_event("shutdown")
end)

schedule_block_overlay_update(0.2)
log(help_text())
