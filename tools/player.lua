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
  clip_start = "",
  clip_end = "",
  clip_loop = "",
  segments_file = "",
  phrase_data_file = "",
  subtitle_default_visible = "",
  hide_top_bar = "",
  minimal_osc = "",
}

local clip_start_sec = nil
local clip_end_sec = nil
local clip_loop_enabled = false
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
local sentence_bar_overlay = mp.create_osd_overlay("ass-events")
sentence_bar_overlay.z = 270
local seekbar_overlay = mp.create_osd_overlay("ass-events")
seekbar_overlay.z = 250
local phrase_overlay = mp.create_osd_overlay("ass-events")
phrase_overlay.z = 260
local phrase_data = nil
local phrase_intro_active = false

local UNLOCK_REQUIRED_RECENT = 4
local UNLOCK_ZH_REQUIRED_RELISTENS = 2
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
local slow_mode_active = false
local unlock_btn_en = nil
local unlock_btn_zh = nil
local last_bar_sig = nil
local current_sentence_idx_for_unlock
local sb = {
  visible = false,
  dragging = false,
  drag_ratio = nil,
  last_seek_at = 0,
  hide_timer = nil,
  rect = nil,
  last_sig = nil,
}
local get_unlock_state, record_recent_listen, render_unlock_overlay, render_sentence_bar, render_minimal_seekbar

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
  mp.set_property_bool("user-data/ep-locked", false)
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
        auto_show = (item.auto_show == true),
      }
    end
  end
end

local function sentence_context(pos)
  local n = #sentence_segments
  if n == 0 then
    return nil, nil
  end

  -- O(log N) binary search for the last segment with start <= pos + 0.05
  local lo, hi = 1, n
  local cand = 0
  while lo <= hi do
    local mid = math.floor((lo + hi) / 2)
    if sentence_segments[mid].start <= pos + 0.05 then
      cand = mid
      lo = mid + 1
    else
      hi = mid - 1
    end
  end

  if cand == 0 then
    return nil, nil
  end

  -- Check candidate and its immediate predecessor for slight overlaps
  local seg = sentence_segments[cand]
  if pos >= seg.start and pos <= seg["end"] then
    return cand, (cand > 1 and (cand - 1) or nil)
  end
  if cand > 1 then
    local prev = sentence_segments[cand - 1]
    if pos >= prev.start and pos <= prev["end"] then
      return cand - 1, (cand > 2 and (cand - 2) or nil)
    end
  end
  if pos < seg.start and (seg.start - pos) <= 0.05 then
    return cand, (cand > 1 and (cand - 1) or nil)
  end
  if pos > seg["end"] then
    return nil, cand
  end
  return nil, (cand > 1 and (cand - 1) or nil)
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
  render_unlock_overlay()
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
  local idx = current_sentence_idx_for_unlock and current_sentence_idx_for_unlock() or nil
  local seg_idx0 = idx and (idx - 1) or -1
  local pos = mp.get_property_number("time-pos") or 0
  append_event("manual_mark", pos, string.format(',"sentence_idx":%d,"important":true', seg_idx0))
  mp.set_property("user-data/ep-mark-event", string.format("mark:%d:%d", seg_idx0, math.floor(mp.get_time() * 1000)))
end

local function unmark_sentence()
  local idx = current_sentence_idx_for_unlock and current_sentence_idx_for_unlock() or nil
  local seg_idx0 = idx and (idx - 1) or -1
  local pos = mp.get_property_number("time-pos") or 0
  append_event("manual_unmark", pos, string.format(',"sentence_idx":%d,"important":false', seg_idx0))
  mp.set_property("user-data/ep-mark-event", string.format("unmark:%d:%d", seg_idx0, math.floor(mp.get_time() * 1000)))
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

local function update_phrase_overlay(pos_override)
  if not phrase_loop_mode() then
    return
  end
  local osd_w, osd_h = osd_dimensions()
  local pos = pos_override or mp.get_property_number("time-pos")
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

local function check_phrase_loop(pos_override)
  if not phrase_loop_mode() then
    return
  end
  local pos = pos_override or mp.get_property_number("time-pos")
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
      en_relisten_count = 0,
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
    st.en_relisten_count = 0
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
    st.en_relisten_count = 0
    changed = true
    if sb.report_sub_viewed then sb.report_sub_viewed(idx) end
    append_event("replay")
  elseif st.en_unlocked and not st.zh_unlocked and not st.en_manually_hidden then
    local elapsed = st.en_shown_at and (now - st.en_shown_at) or 999
    if from_replay or elapsed >= 0.4 then
      st.en_relisten_count = (st.en_relisten_count or 0) + 1
      st.en_visible = true
      changed = true
      if sb.report_sub_viewed then sb.report_sub_viewed(idx) end
      append_event("replay")
      if st.en_relisten_count >= UNLOCK_ZH_REQUIRED_RELISTENS then
        st.zh_unlocked = true
        st.zh_visible = true
      end
    end
  end

  if changed then
    active_unlock_idx = idx
    render_unlock_overlay()
  end
  return true, changed
end

current_sentence_idx_for_unlock = function()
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

local function blurred_real_sub(cx, bottom_y, text, font, size, color_bgr)
  -- True optical Gaussian blur directly on the real subtitle text!
  -- CRITICAL: \bord0\shad0 ensures libass blurs the text glyphs themselves (not just an outline),
  -- with blur radius scaled to ~0.50x font size so it's 100% unreadable with zero box or hard edges.
  local blur_r = math.max(18, math.floor(size * 0.50 + 0.5))
  return string.format(
    "{\\an2\\pos(%d,%d)\\fn%s\\fs%d\\b1\\bord0\\shad0\\blur%d\\1c&H%s&\\1a&H14&}%s",
    cx,
    bottom_y,
    font,
    size,
    blur_r,
    color_bgr,
    ass_escape_text(text)
  )
end

local function status_pill(x, y, text, text_bgr, bg_bgr, border_bgr, size)
  -- Clean high-contrast pill badge rendered cleanly in ASS without clutter
  local char_w = math.floor(size * 0.62)
  -- Count UTF-8 characters (CJK glyphs are roughly full `size` wide)
  local est_w = 0
  local i = 1
  while i <= #text do
    local b = text:byte(i)
    if b >= 0xE0 then
      est_w = est_w + size
      i = i + 3
    elseif b >= 0xC0 then
      est_w = est_w + char_w
      i = i + 2
    else
      est_w = est_w + char_w
      i = i + 1
    end
  end
  local pad_x = math.floor(size * 0.65)
  local pad_y = math.floor(size * 0.34)
  local pill_w = est_w + pad_x * 2
  local pill_h = size + pad_y * 2
  local bg = ass_solid_rect(x, y, pill_w, pill_h, bg_bgr, "38")
  local accent = ass_solid_rect(x, y, 4, pill_h, border_bgr, "10")
  local label = string.format(
    "{\\an7\\pos(%d,%d)\\fnHiragino Sans GB\\fs%d\\b1\\1c&H%s&\\1a&H08&\\3c&H000000&\\3a&H60&\\bord1.0\\shad0}%s",
    x + pad_x,
    y + pad_y - 1,
    size,
    text_bgr,
    ass_escape_text(text)
  )
  return bg .. "\n" .. accent .. "\n" .. label, pill_w
end

render_unlock_overlay = function()
  local idx = locked_sentence_idx or active_unlock_idx
  unlock_btn_en = nil
  unlock_btn_zh = nil
  local st = idx and sentence_segments[idx] and get_unlock_state(idx) or nil
  local seg = idx and sentence_segments[idx] or nil
  local show_pills = script_opt("hide_top_bar") ~= "yes"
  local is_locked = show_pills and (idx ~= nil and locked_sentence_idx == idx)
  local is_slow = show_pills and (slow_mode_active or ((mp.get_property_number("speed") or 1.0) < 0.95))
  local is_auto = (seg ~= nil and seg.auto_show == true)

  if (not st or not st.en_unlocked) and not is_auto and not is_locked and not is_slow then
    unlock_overlay:remove()
    return
  end

  local osd_w, osd_h = osd_dimensions()
  if not osd_w or osd_w <= 0 or not osd_h or osd_h <= 0 then
    return
  end

  local parts = {}
  local cx = math.floor(osd_w / 2)
  local en_size = math.max(30, math.min(64, math.floor(osd_h * 0.062 + 0.5)))
  local zh_size = math.max(24, math.min(50, math.floor(osd_h * 0.048 + 0.5)))
  local hint_size = math.max(17, math.min(24, math.floor(osd_h * 0.028 + 0.5)))
  local bottom_margin = math.max(24, math.floor(osd_h * 0.045 + 0.5))

  -- Top-left status pills only for active Lock / Slow (unlocked subtitles are signaled directly via in-place frosted blur!)
  local cur_x = 22
  local pill_y = 20
  local gap = 10
  if is_locked then
    local p, pw = status_pill(cur_x, pill_y, "单句循环 · 右Shift", "86EFAC", "0D2416", "5EC522", hint_size)
    parts[#parts + 1] = p
    cur_x = cur_x + pw + gap
  end
  if is_slow then
    local p, pw = status_pill(cur_x, pill_y, "0.75x · K", "9CE4FF", "261F0D", "0B9EF5", hint_size)
    parts[#parts + 1] = p
    cur_x = cur_x + pw + gap
  end

  -- Fixed slots: English stays anchored on the upper line; Chinese always appears directly underneath.
  -- Auto-show segments (e.g. Russian/foreign lines & chess jargon in Queen's Gambit) show cleanly right away;
  -- regular English sentences strictly follow blind-listening progressive unlock + Gaussian blur on revisit.
  local zh_y = osd_h - bottom_margin
  local en_y = zh_y - math.floor(zh_size * 1.28 + 0.5)

  if seg and (is_auto or (st and st.en_unlocked)) and seg.text_en ~= "" then
    if is_auto or (st and st.en_visible) then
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
    else
      parts[#parts + 1] = blurred_real_sub(cx, en_y, seg.text_en, "Helvetica Neue", en_size, "F2F5F7")
    end
  end

  if seg and (is_auto or (st and st.zh_unlocked)) and seg.text_zh ~= "" then
    if is_auto or (st and st.zh_visible) then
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
    else
      parts[#parts + 1] = blurred_real_sub(cx, zh_y, seg.text_zh, "Hiragino Sans GB", zh_size, "9CE4FF")
    end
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
    local remain = math.max(1, UNLOCK_ZH_REQUIRED_RELISTENS - (st.en_relisten_count or 0))
    toast(string.format("[未解锁中文] 带着英文字幕再重听 %d 遍将自动显示中文", remain), 2.8)
    return
  end
  st.zh_visible = not st.zh_visible
  if st.zh_visible then
    st.en_visible = true
    if sb.report_sub_viewed then sb.report_sub_viewed(idx) end
  end
  render_unlock_overlay()
end

local function toggle_all_unlocked_subtitles()
  local now = mp.get_time()
  if sb.last_sub_toggle_at and (now - sb.last_sub_toggle_at) < 0.18 then
    return
  end
  sb.last_sub_toggle_at = now
  local idx = current_sentence_idx_for_unlock()
  if not idx then
    return
  end
  active_unlock_idx = idx
  local st = get_unlock_state(idx)
  prune_recent_listens(st, mp.get_time())
  if not st.en_unlocked then
    return
  end
  if st.zh_unlocked then
    if st.en_visible and st.zh_visible then
      st.en_visible = false
      st.zh_visible = false
      st.en_manually_hidden = true
    else
      st.en_visible = true
      st.zh_visible = true
      st.en_manually_hidden = false
      if not st.en_shown_at then st.en_shown_at = mp.get_time() end
      if sb.report_sub_viewed then sb.report_sub_viewed(idx) end
    end
  else
    if st.en_visible then
      st.en_visible = false
      st.zh_visible = false
      st.en_manually_hidden = true
    else
      st.en_visible = true
      st.en_manually_hidden = false
      if not st.en_shown_at then st.en_shown_at = mp.get_time() end
      if sb.report_sub_viewed then sb.report_sub_viewed(idx) end
    end
  end
  render_unlock_overlay()
end

local function toggle_slow_mode()
  local now = mp.get_time()
  if sb.last_slow_toggle_at and (now - sb.last_slow_toggle_at) < 0.18 then
    return
  end
  sb.last_slow_toggle_at = now
  slow_mode_active = not slow_mode_active
  slow_replay_end_sec = nil
  if slow_mode_active then
    mp.set_property_number("speed", SLOW_REPLAY_SPEED)
    mp.set_property_bool("pause", false)
  else
    mp.set_property_number("speed", 1.0)
  end
  render_unlock_overlay()
  render_sentence_bar()
end

render_sentence_bar = function(pos_override, inside_override)
  if script_opt("hide_top_bar") == "yes" or #sentence_segments == 0 or phrase_loop_mode() then
    if last_bar_sig ~= "" then
      last_bar_sig = ""
      sentence_bar_overlay:remove()
    end
    return
  end
  local osd_w, osd_h = osd_dimensions()
  local pos = pos_override or mp.get_property_number("time-pos")
  if not osd_w or osd_w <= 0 or not osd_h or osd_h <= 0 or not pos then
    return
  end
  local inside_idx = inside_override
  if inside_idx == nil then
    inside_idx = sentence_context(pos)
  end
  local ratio = 0.0
  if inside_idx and sentence_segments[inside_idx] then
    local seg = sentence_segments[inside_idx]
    local dur = math.max(0.15, seg["end"] - seg.start)
    ratio = math.max(0.0, math.min(1.0, (pos - seg.start) / dur))
  end

  local bar_w = math.min(220, math.max(120, math.floor(osd_w * 0.16)))
  local bar_x = math.floor((osd_w - bar_w) / 2)
  local bar_h = 3
  local bar_y = 10

  local fill_color = "E8ECF2" -- soft off-white (ASS BGR)
  local fill_alpha = "68"     -- subtle ~60% opacity so it never distracts
  if locked_sentence_idx then
    fill_color = "5EC522"     -- emerald green (ASS BGR for #22C55E)
    fill_alpha = "40"
  elseif slow_mode_active or (mp.get_property_number("speed") or 1.0) < 0.95 then
    fill_color = "0B9EF5"     -- warm gold (ASS BGR for #F59E0B)
    fill_alpha = "40"
  end

  local fill_w = ratio > 0 and math.max(3, math.floor(bar_w * ratio + 0.5)) or 0
  local sig = string.format("%d:%d:%d:%s:%s", osd_w, osd_h, fill_w, fill_color, fill_alpha)
  if sig == last_bar_sig then
    return
  end
  last_bar_sig = sig

  local parts = {
    ass_solid_rect(bar_x, bar_y, bar_w, bar_h, "FFFFFF", "E4"),
  }
  if fill_w > 0 then
    parts[#parts + 1] = ass_solid_rect(bar_x, bar_y, fill_w, bar_h, fill_color, fill_alpha)
  end

  sentence_bar_overlay.res_x = osd_w
  sentence_bar_overlay.res_y = osd_h
  sentence_bar_overlay.data = table.concat(parts, "\n")
  sentence_bar_overlay:update()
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
  local now = mp.get_time()
  if sb.last_lock_toggle_at and (now - sb.last_lock_toggle_at) < 0.18 then
    return
  end
  sb.last_lock_toggle_at = now
  if #sentence_segments == 0 then
    return
  end
  if locked_sentence_idx then
    locked_sentence_idx = nil
    mp.set_property_bool("user-data/ep-locked", false)
    render_unlock_overlay()
    render_sentence_bar()
    return
  end
  local idx = current_sentence_idx_for_unlock() or 1
  local seg = sentence_segments[idx]
  if not seg then
    return
  end
  locked_sentence_idx = idx
  mp.set_property_bool("user-data/ep-locked", true)
  active_unlock_idx = idx
  last_lock_loop_at = mp.get_time()
  local pos = mp.get_property_number("time-pos") or 0
  if pos < seg.start - 0.06 or pos > seg["end"] + 0.02 then
    pending_seek_target_idx = idx
    pending_seek_until = mp.get_time() + 0.35
    mp.commandv("seek", segment_seek_pos(idx), "absolute+exact")
  end
  mp.set_property_bool("pause", false)
  render_unlock_overlay()
  render_sentence_bar()
end

local function update_progressive_unlock(pos_override)
  local pos = pos_override or mp.get_property_number("time-pos")
  if not pos then
    return nil
  end
  local now = mp.get_time()

  -- Single-sentence AB loop lock: trigger tightly at sentence end (no 80ms overshoot) and seek immediately
  if locked_sentence_idx and sentence_segments[locked_sentence_idx] and not mp.get_property_bool("pause") then
    local lseg = sentence_segments[locked_sentence_idx]
    local loop_end = lseg["end"] - 0.01
    if pos >= loop_end and (now - last_lock_loop_at) >= 0.20 then
      last_lock_loop_at = now
      active_unlock_idx = locked_sentence_idx
      pending_seek_target_idx = locked_sentence_idx
      pending_seek_until = now + 0.35
      -- Fire seek FIRST so decoder starts immediately without waiting on overlay/state work
      mp.commandv("seek", segment_seek_pos(locked_sentence_idx), "absolute+exact")
      local st_lock = get_unlock_state(locked_sentence_idx)
      local recorded = record_recent_listen(locked_sentence_idx, true)
      if st_lock then
        st_lock.counted_this_pass = recorded
      end
      if slow_replay_end_sec then
        slow_replay_end_sec = lseg["end"] + 0.18
      end
      render_unlock_overlay()
      return locked_sentence_idx
    end
  end

  if slow_replay_end_sec and not slow_mode_active and pos >= slow_replay_end_sec then
    slow_replay_end_sec = nil
    local cur_spd = mp.get_property_number("speed") or 1.0
    if cur_spd < 0.95 then
      mp.set_property_number("speed", 1.0)
    end
  end

  if #sentence_segments == 0 then
    return nil
  end
  local inside_idx = sentence_context(pos)
  if not inside_idx then
    -- Clear subtitle overlay once playback leaves a sentence into a silent gap (unless locked, or paused right after it to read)
    if active_unlock_idx and not locked_sentence_idx then
      local prev_seg = sentence_segments[active_unlock_idx]
      local is_paused = mp.get_property_bool("pause")
      local grace = (prev_seg and prev_seg.auto_show) and 0.05 or (is_paused and 1.50 or 0.30)
      if not prev_seg or pos > (prev_seg["end"] + grace) or pos < (prev_seg.start - 0.10) then
        if unlock_states[active_unlock_idx] then
          unlock_states[active_unlock_idx].en_visible = false
          unlock_states[active_unlock_idx].zh_visible = false
        end
        active_unlock_idx = nil
        render_unlock_overlay()
      end
    end
    return nil
  end

  -- Ignore stale pre-seek time-pos ticks while mpv is completing an async seek
  if pending_seek_target_idx then
    if inside_idx == pending_seek_target_idx then
      pending_seek_target_idx = nil
    elseif mp.get_time() < pending_seek_until then
      return pending_seek_target_idx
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
    return inside_idx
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
  return inside_idx
end

function sb.switch_feed_clip(payload)
  local ok, data = pcall(utils.parse_json, payload or "")
  if not ok or type(data) ~= "table" then
    return
  end
  local video = data.video or ""
  local seg_path = data.segments_file or ""
  local c_start = tonumber(data.clip_start) or 0
  local c_end = tonumber(data.clip_end)

  locked_sentence_idx = nil
  mp.set_property_bool("user-data/ep-locked", false)
  active_unlock_idx = nil
  pending_seek_target_idx = nil
  pending_seek_until = 0
  clip_start_sec = c_start
  clip_end_sec = c_end
  clip_loop_enabled = (data.clip_loop ~= false)
  clip_end_fired = false
  last_bar_sig = ""
  unlock_overlay:remove()
  render_sentence_bar()

  local cur_path = mp.get_property("path") or ""
  if video == "" or cur_path == video then
    mp.commandv("seek", c_start, "absolute+exact")
    mp.set_property_bool("pause", false)
    return
  end

  if seg_path ~= "" then
    load_sentence_segments(seg_path)
  end
  unlock_states = {}
  mp.command_native({
    "loadfile",
    video,
    "replace",
    -1,
    { start = string.format("%.3f", c_start) },
  })
  mp.set_property_bool("pause", false)
end

function sb.report_sub_viewed(idx)
  if not idx or not sentence_segments[idx] then
    return
  end
  local seg = sentence_segments[idx]
  if seg.auto_show then
    return
  end
  local st = get_unlock_state(idx)
  if st.sub_viewed_reported then
    return
  end
  st.sub_viewed_reported = true
  local idx0 = idx - 1
  local pos = mp.get_property_number("time-pos") or seg.start or 0
  append_event("sub_viewed", pos, string.format(',"sentence_idx":%d', idx0))
  mp.set_property("user-data/ep-sub-viewed", string.format("%d:%d", idx0, math.floor(mp.get_time() * 1000)))
end

function sb.fmt_clock(sec)
  if not sec or sec < 0 then
    return "00:00"
  end
  local total = math.floor(sec)
  local h = math.floor(total / 3600)
  local m = math.floor((total % 3600) / 60)
  local s = total % 60
  if h > 0 then
    return string.format("%d:%02d:%02d", h, m, s)
  end
  return string.format("%02d:%02d", m, s)
end

function sb.rounded_rect(x, y, w, h, r, color_bgr, alpha_hex)
  if w <= 0 or h <= 0 then
    return ""
  end
  local rad = math.min(r, w / 2, h / 2)
  local a = assdraw.ass_new()
  a:draw_start()
  a:round_rect_cw(x, y, x + w, y + h, rad)
  a:draw_stop()
  return string.format(
    "{\\an7\\pos(0,0)\\bord0\\shad0\\1c&H%s&\\1a&H%s&\\p1}%s{\\p0}",
    color_bgr,
    alpha_hex,
    a.text
  )
end

function sb.hide()
  sb.visible = false
  if sb.hide_timer then
    sb.hide_timer:kill()
    sb.hide_timer = nil
  end
  if sb.last_sig ~= "" then
    sb.last_sig = ""
    seekbar_overlay:remove()
  end
  sb.rect = nil
end

function sb.schedule_autohide()
  if sb.hide_timer then
    sb.hide_timer:kill()
    sb.hide_timer = nil
  end
  if sb.dragging or mp.get_property_bool("pause") then
    return
  end
  sb.hide_timer = mp.add_timeout(1.6, function()
    sb.hide_timer = nil
    if not sb.dragging and not mp.get_property_bool("pause") then
      sb.hide()
    end
  end)
end

render_minimal_seekbar = function(pos_override)
  if script_opt("minimal_osc") ~= "yes" or block_edit_mode then
    if sb.last_sig and sb.last_sig ~= "" then
      sb.hide()
    end
    return
  end

  local is_paused = mp.get_property_bool("pause")
  if not sb.visible and not sb.dragging and not is_paused then
    if sb.last_sig and sb.last_sig ~= "" then
      sb.last_sig = ""
      seekbar_overlay:remove()
      sb.rect = nil
    end
    return
  end

  local osd_w, osd_h = osd_dimensions()
  local dur = mp.get_property_number("duration")
  local pos = pos_override or mp.get_property_number("time-pos")
  if not osd_w or osd_w <= 0 or not osd_h or osd_h <= 0 or not dur or dur <= 0 or not pos then
    return
  end

  local ratio = sb.drag_ratio or math.max(0.0, math.min(1.0, pos / dur))
  local shown_pos = sb.drag_ratio and (sb.drag_ratio * dur) or pos
  local left_str = sb.fmt_clock(shown_pos)
  local right_str = sb.fmt_clock(dur)

  local font_size = math.max(15, math.min(22, math.floor(osd_h * 0.024 + 0.5)))
  local pad_x = math.max(24, math.floor(osd_w * 0.025))
  local time_w = math.floor(font_size * (dur >= 3600 and 4.6 or 3.5))
  local gap = math.floor(font_size * 0.85)
  local strip_h = math.floor(font_size * 2.2)
  local strip_y = osd_h - strip_h - math.max(10, math.floor(osd_h * 0.015))
  local center_y = strip_y + math.floor(strip_h / 2)

  local bar_x = pad_x + time_w + gap
  local bar_w = osd_w - (pad_x + time_w + gap) * 2
  if bar_w < 80 then
    return
  end
  local bar_h = sb.dragging and 6 or 4
  local bar_y = center_y - math.floor(bar_h / 2)
  local fill_w = math.max(bar_h, math.floor(bar_w * ratio + 0.5))

  sb.rect = {
    x = bar_x,
    y = bar_y,
    w = bar_w,
    h = bar_h,
    hit_y1 = strip_y - 10,
    hit_y2 = osd_h,
  }

  local sig = string.format("%d:%d:%s:%s:%d:%d", osd_w, osd_h, left_str, right_str, fill_w, sb.dragging and 1 or 0)
  if sig == sb.last_sig then
    return
  end
  sb.last_sig = sig

  local parts = {}
  parts[#parts + 1] = sb.rounded_rect(pad_x - 14, strip_y, osd_w - (pad_x - 14) * 2, strip_h, math.floor(strip_h / 2), "101012", "58")
  parts[#parts + 1] = sb.rounded_rect(bar_x, bar_y, bar_w, bar_h, bar_h / 2, "FFFFFF", "C4")
  parts[#parts + 1] = sb.rounded_rect(bar_x, bar_y, fill_w, bar_h, bar_h / 2, "F5F7FA", "08")
  local knob = sb.dragging and 12 or 9
  local kx = math.max(bar_x, math.min(bar_x + bar_w - knob, bar_x + fill_w - math.floor(knob / 2)))
  local ky = center_y - math.floor(knob / 2)
  parts[#parts + 1] = sb.rounded_rect(kx, ky, knob, knob, knob / 2, "FFFFFF", "00")

  parts[#parts + 1] = string.format(
    "{\\an4\\pos(%d,%d)\\fnHelvetica Neue\\fs%d\\b0\\1c&HF4F5F7&\\1a&H0A&\\bord0\\shad0}%s",
    pad_x,
    center_y,
    font_size,
    left_str
  )
  parts[#parts + 1] = string.format(
    "{\\an6\\pos(%d,%d)\\fnHelvetica Neue\\fs%d\\b0\\1c&HB8BCC2&\\1a&H14&\\bord0\\shad0}%s",
    osd_w - pad_x,
    center_y,
    font_size,
    right_str
  )

  seekbar_overlay.res_x = osd_w
  seekbar_overlay.res_y = osd_h
  seekbar_overlay.data = table.concat(parts, "\n")
  seekbar_overlay:update()
end

function sb.scrub(mx, exact)
  if not sb.rect then
    return
  end
  local dur = mp.get_property_number("duration")
  if not dur or dur <= 0 then
    return
  end
  local ratio = math.max(0.0, math.min(1.0, (mx - sb.rect.x) / math.max(1, sb.rect.w)))
  sb.drag_ratio = ratio
  if locked_sentence_idx then
    locked_sentence_idx = nil
    mp.set_property_bool("user-data/ep-locked", false)
    render_unlock_overlay()
  end
  local now = mp.get_time()
  if exact or (now - sb.last_seek_at) >= 0.08 then
    sb.last_seek_at = now
    mp.commandv("seek", ratio * dur, exact and "absolute+exact" or "absolute+keyframes")
  end
  render_minimal_seekbar(ratio * dur)
end

local function on_block_slider_mouse(event)
  local mx, my = mp.get_mouse_pos()
  if not block_edit_mode then
    if script_opt("minimal_osc") == "yes" then
      if event.event == "down" and sb.rect
        and mx >= sb.rect.x - 10 and mx <= sb.rect.x + sb.rect.w + 10
        and my >= sb.rect.hit_y1 and my <= sb.rect.hit_y2 then
        sb.dragging = true
        sb.visible = true
        if sb.hide_timer then
          sb.hide_timer:kill()
          sb.hide_timer = nil
        end
        sb.scrub(mx, false)
        return
      elseif event.event == "up" and sb.dragging then
        sb.scrub(mx, true)
        sb.dragging = false
        sb.drag_ratio = nil
        sb.schedule_autohide()
        render_minimal_seekbar()
        return
      end
    end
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
  if block_edit_mode then
    if slider_drag_id and pos then
      apply_slider_mouse(slider_drag_id, pos.x)
      update_block_overlay()
    end
    return
  end
  if script_opt("minimal_osc") ~= "yes" or not pos then
    return
  end
  if sb.dragging then
    sb.scrub(pos.x, false)
    return
  end
  if pos.hover == false then
    if not mp.get_property_bool("pause") then
      sb.hide()
    end
    return
  end
  sb.visible = true
  render_minimal_seekbar()
  sb.schedule_autohide()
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
  last_enter_at = mp.get_time()
  seek_sentence(false)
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
  -- Strict blind-listening rule: subtitles are ALWAYS off by default; unlock only after 3 blind listens.
  return false
end

local function apply_subtitle_default()
  mp.set_property("sid", "no")
  mp.set_property_bool("sub-visibility", false)
end

local function toggle_subtitles()
  -- Disabled: no separate EN/ZH/raw-subtitle modes exist; strictly blind-first progressive unlock + M toggle.
end

local function restore_subtitle_hold()
  subtitle_hold_timer = nil
  subtitle_hold_restore_visible = nil
  apply_subtitle_default()
end

local function on_subtitle_hold_key(_)
  -- Disabled: strictly blind-first progressive unlock.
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
  local raw_start = script_opt("clip_start")
  clip_start_sec = raw_start and tonumber(raw_start) or nil
  local raw = script_opt("clip_end")
  clip_end_sec = raw and tonumber(raw) or nil
  local raw_loop = script_opt("clip_loop")
  clip_loop_enabled = (raw_loop == "yes" or raw_loop == "true" or raw_loop == "1")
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
  return "Enter=重播 | '或K=0.75x慢速 | 右Shift=单句循环 | ←=上句 | →=下句 | ↓=标记 | ↑=取消标记 | /或M=显示/隐藏已解锁字幕"
end

local function on_enter()
  on_enter_key()
end

local last_progress_at = 0

local function maybe_record_progress(pos_override)
  local now = mp.get_time()
  if now - last_progress_at < 3 then
    return
  end
  last_progress_at = now
  append_event("progress", pos_override)
end

local function check_clip_end(pos_override)
  if not clip_end_sec then
    return
  end
  local pos = pos_override or mp.get_property_number("time-pos")
  if not pos then
    return
  end
  -- Single-sentence lock takes priority over clip boundary loop
  if locked_sentence_idx then
    return
  end
  if clip_loop_enabled and clip_start_sec then
    if pos >= clip_end_sec - 0.05 and not mp.get_property_bool("pause") then
      mp.commandv("seek", clip_start_sec, "absolute+exact")
      mp.set_property_bool("pause", false)
    end
    return
  end
  if not feed_mode() or clip_end_fired then
    return
  end
  if pos >= clip_end_sec - 0.08 then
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
mp.add_forced_key_binding("UP", "english-player-unmark-up-forced", unmark_sentence)
mp.add_forced_key_binding("Up", "english-player-unmark-up-alias-forced", unmark_sentence)
mp.add_forced_key_binding("RIGHT", "english-player-next-forced", seek_next_sentence)
mp.add_forced_key_binding("Right", "english-player-next-alias-forced", seek_next_sentence)
-- Disable all legacy/native raw subtitle mode shortcuts (v/f/g/j) and mpv volume keys (/, *, 9, 0)
mp.add_forced_key_binding("v", "english-player-subtitle-disabled-v", toggle_subtitles)
mp.add_forced_key_binding("V", "english-player-subtitle-disabled-V", toggle_subtitles)
mp.add_forced_key_binding("f", "english-player-subtitle-disabled-f", toggle_subtitles)
mp.add_forced_key_binding("F", "english-player-subtitle-disabled-F", toggle_subtitles)
mp.add_forced_key_binding("g", "english-player-subtitle-disabled-g", toggle_subtitles)
mp.add_forced_key_binding("G", "english-player-subtitle-disabled-G", toggle_subtitles)
mp.add_forced_key_binding("j", "english-player-subtitle-disabled-j", toggle_subtitles)
mp.add_forced_key_binding("J", "english-player-subtitle-disabled-J", toggle_subtitles)
-- Right-Shift-adjacent '/' key (and '?' / Chinese '、') toggles unlocked subtitles; other mpv volume keys (*, 9, 0) stay disabled
mp.add_forced_key_binding("/", "english-player-merged-sub-slash-forced", toggle_all_unlocked_subtitles)
mp.add_forced_key_binding("?", "english-player-merged-sub-qmark-forced", toggle_all_unlocked_subtitles)
mp.add_forced_key_binding("*", "english-player-vol-disabled-star", toggle_subtitles)
mp.add_forced_key_binding("9", "english-player-vol-disabled-9", toggle_subtitles)
mp.add_forced_key_binding("0", "english-player-vol-disabled-0", toggle_subtitles)
mp.add_forced_key_binding("KP_DIVIDE", "english-player-merged-sub-kpdiv-forced", toggle_all_unlocked_subtitles)
mp.add_forced_key_binding("KP_MULTIPLY", "english-player-vol-disabled-kpmul", toggle_subtitles)
-- Disable mpv's default trackpad/wheel seek & volume actions (horizontal swipe is handled via macOS trackpad IPC)
mp.add_forced_key_binding("WHEEL_UP", "english-player-wheel-up-disabled", toggle_subtitles)
mp.add_forced_key_binding("WHEEL_DOWN", "english-player-wheel-down-disabled", toggle_subtitles)
mp.add_forced_key_binding("WHEEL_LEFT", "english-player-wheel-left-disabled", toggle_subtitles)
mp.add_forced_key_binding("WHEEL_RIGHT", "english-player-wheel-right-disabled", toggle_subtitles)
mp.add_forced_key_binding("AXIS_UP", "english-player-axis-up-disabled", toggle_subtitles)
mp.add_forced_key_binding("AXIS_DOWN", "english-player-axis-down-disabled", toggle_subtitles)
mp.add_forced_key_binding("AXIS_LEFT", "english-player-axis-left-disabled", toggle_subtitles)
mp.add_forced_key_binding("AXIS_RIGHT", "english-player-axis-right-disabled", toggle_subtitles)
mp.add_forced_key_binding("d", "english-player-slow-replay-forced", slow_replay_current_sentence)
mp.add_forced_key_binding("D", "english-player-slow-replay-upper-forced", slow_replay_current_sentence)
mp.add_forced_key_binding("k", "english-player-slow-toggle-forced", toggle_slow_mode)
mp.add_forced_key_binding("K", "english-player-slow-toggle-upper-forced", toggle_slow_mode)
mp.add_forced_key_binding("'", "english-player-slow-toggle-quote-forced", toggle_slow_mode)
mp.add_forced_key_binding('"', "english-player-slow-toggle-dquote-forced", toggle_slow_mode)
mp.add_forced_key_binding("m", "english-player-merged-sub-forced", toggle_all_unlocked_subtitles)
mp.add_forced_key_binding("M", "english-player-merged-sub-upper-forced", toggle_all_unlocked_subtitles)
mp.add_forced_key_binding(
  "MBTN_LEFT",
  "english-player-block-slider-mouse",
  on_block_slider_mouse,
  { complex = true, repeatable = false }
)
-- Two-finger tap/click (macOS right-click) equals Enter: replay current sentence (replaces mpv default right-click pause)
mp.add_forced_key_binding("MBTN_RIGHT", "english-player-replay-mbtn-right-forced", on_enter, { repeatable = false })
mp.add_forced_key_binding("MBTN_RIGHT_DBL", "english-player-mbtn-right-dbl-disabled", toggle_subtitles)
mp.observe_property("mouse-pos", "native", on_block_slider_mouse_move)
mp.add_forced_key_binding("b", "english-player-block-toggle-forced", toggle_block_enabled)
mp.add_forced_key_binding("B", "english-player-block-toggle-upper-forced", toggle_block_enabled)
mp.add_forced_key_binding("e", "english-player-block-edit-forced", toggle_block_edit_mode)
mp.add_forced_key_binding("E", "english-player-block-edit-upper-forced", toggle_block_edit_mode)

local RIGHT_SHIFT_KEY = "0x3C"  -- kVK_RightShift on macOS

local function bind_right_shift_lock_key()
  local platform = mp.get_property("platform")
  if platform == "darwin" then
    mp.add_forced_key_binding(RIGHT_SHIFT_KEY, "english-player-lock-rshift-forced", toggle_sentence_lock)
  else
    mp.add_forced_key_binding("RShift", "english-player-lock-rshift-forced", toggle_sentence_lock)
  end
end
bind_right_shift_lock_key()

-- Fallback mark shortcut (Left Shift + M)
mp.add_forced_key_binding("Shift+m", "english-player-mark-shiftm-forced", mark_sentence)

mp.register_script_message("toggle-sentence-lock", toggle_sentence_lock)
mp.register_script_message("toggle-unlocked-subtitles", toggle_all_unlocked_subtitles)
mp.register_script_message("toggle-slow-mode", toggle_slow_mode)
mp.register_script_message("prev-sentence", on_left_key)
mp.register_script_message("next-sentence", seek_next_sentence)
mp.register_script_message("switch-feed-clip", sb.switch_feed_clip)
mp.register_script_message("mark-important", mark_sentence)
mp.register_script_message("unmark-important", unmark_sentence)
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
  bind_forced_key("DOWN", "english-player-mark-down-forced", mark_sentence)
  bind_forced_key("Down", "english-player-mark-down-alias-forced", mark_sentence)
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
    mp.msg.info(help_text())
  end
end)

mp.register_event("video-reconfig", function()
  schedule_block_overlay_update(0.05)
end)

mp.observe_property("time-pos", "number", function(_, pos)
  if not pos then
    return
  end
  maybe_record_progress(pos)
  if clip_end_sec then
    check_clip_end(pos)
  end
  if phrase_data then
    check_phrase_loop(pos)
    update_phrase_overlay(pos)
  end
  local inside_idx = update_progressive_unlock(pos)
  render_sentence_bar(pos, inside_idx)
  render_minimal_seekbar(pos)
end)
mp.observe_property("pause", "bool", function(_, paused)
  schedule_block_overlay_update(0.05)
  append_event("progress")
  if script_opt("minimal_osc") == "yes" then
    if paused then
      sb.visible = true
      if sb.hide_timer then
        sb.hide_timer:kill()
        sb.hide_timer = nil
      end
      render_minimal_seekbar()
    else
      sb.schedule_autohide()
    end
  end
end)
mp.observe_property("osd-width", "number", function()
  schedule_block_overlay_update(0.05)
  update_phrase_overlay()
  render_unlock_overlay()
  render_minimal_seekbar()
end)
mp.observe_property("osd-height", "number", function()
  schedule_block_overlay_update(0.05)
  update_phrase_overlay()
  render_unlock_overlay()
  render_minimal_seekbar()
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
  sentence_bar_overlay:remove()
  seekbar_overlay:remove()
  if sb.hide_timer then
    sb.hide_timer:kill()
    sb.hide_timer = nil
  end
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
mp.msg.info(help_text())
