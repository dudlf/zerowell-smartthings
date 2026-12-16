-- Option 1 Foundation: SmartThings Edge LAN Driver for ZEROWELL ZWH-820WI_V3
-- Shares the exact same component layout (`main`, `cleanMode`, `childLock`, `waterTank`)
-- and DP definitions (`dp_map.lua`) as Option 2 (SmartThings Schema Cloud Connector).

local capabilities = require("st.capabilities")
local Driver = require("st.driver")
local json = require("st.json")
local log = require("log")

local dp_map = require("dp_map")

local function emit_logical_state(device, st)
  device:emit_event(st.power and capabilities.switch.switch.on() or capabilities.switch.switch.off())
  local eff_speed = st.power and (st.speed or 1) or 0
  device:emit_event(capabilities.fanSpeed.fanSpeed(eff_speed))
  device:emit_event(capabilities.switchLevel.level(eff_speed * 20))

  if st.humidity ~= nil then
    device:emit_event(capabilities.relativeHumidityMeasurement.humidity(st.humidity))
  end

  device:emit_event(
    st.filter_replace and capabilities.filterStatus.filterStatus.replace()
      or capabilities.filterStatus.filterStatus.normal()
  )

  local clean_comp = device.profile.components["cleanMode"]
  if clean_comp then
    device:emit_component_event(
      clean_comp,
      (st.power and st.clean_mode) and capabilities.switch.switch.on() or capabilities.switch.switch.off()
    )
  end

  local lock_comp = device.profile.components["childLock"]
  if lock_comp then
    device:emit_component_event(
      lock_comp,
      st.child_lock and capabilities.switch.switch.on() or capabilities.switch.switch.off()
    )
  end

  local water_comp = device.profile.components["waterTank"]
  if water_comp then
    device:emit_component_event(
      water_comp,
      st.water_shortage and capabilities.waterSensor.water.dry() or capabilities.waterSensor.water.wet()
    )
  end
end

local function build_dp_command(feature, value)
  local spec = dp_map.dps[feature]
  if not spec or not spec.dp_id then
    log.warn(string.format("DP mapping missing for feature '%s'", tostring(feature)))
    return nil
  end
  return { [tostring(spec.dp_id)] = value }
end

local function handle_switch(driver, device, cmd)
  local on = (cmd.command == "on")
  if cmd.component == "cleanMode" then
    local enum_range = (dp_map.dps.clean_mode and dp_map.dps.clean_mode.enum_range) or { "manual", "auto" }
    local dps = build_dp_command("clean_mode", on and enum_range[2] or enum_range[1])
    log.info("Queued local Tuya cleanMode DPs: " .. json.encode(dps or {}))
    device:emit_component_event(
      device.profile.components["cleanMode"],
      on and capabilities.switch.switch.on() or capabilities.switch.switch.off()
    )
    return
  elseif cmd.component == "childLock" then
    local dps = build_dp_command("child_lock", on)
    log.info("Queued local Tuya childLock DPs: " .. json.encode(dps or {}))
    device:emit_component_event(
      device.profile.components["childLock"],
      on and capabilities.switch.switch.on() or capabilities.switch.switch.off()
    )
    return
  end

  local dps = build_dp_command("power", on)
  log.info("Queued local Tuya power DPs: " .. json.encode(dps or {}))
  device:emit_event(on and capabilities.switch.switch.on() or capabilities.switch.switch.off())
end

local function handle_fan_speed(driver, device, cmd)
  local speed = math.max(0, math.min(5, tonumber(cmd.args.speed) or 0))
  if speed == 0 then
    handle_switch(driver, device, { component = "main", command = "off" })
    device:emit_event(capabilities.fanSpeed.fanSpeed(0))
    device:emit_event(capabilities.switchLevel.level(0))
    return
  end
  local range = (dp_map.dps.speed and dp_map.dps.speed.enum_range) or { "1", "2", "3", "4", "5" }
  local encoded = range[speed] or tostring(speed)
  local dps = build_dp_command("speed", encoded)
  log.info("Queued local Tuya speed DPs: " .. json.encode(dps or {}))
  device:emit_event(capabilities.switch.switch.on())
  device:emit_event(capabilities.fanSpeed.fanSpeed(speed))
  device:emit_event(capabilities.switchLevel.level(speed * 20))
end

local function handle_switch_level(driver, device, cmd)
  local lvl = math.max(0, math.min(100, tonumber(cmd.args.level) or 0))
  local speed = (lvl == 0) and 0 or math.max(1, math.min(5, math.ceil(lvl / 20)))
  handle_fan_speed(driver, device, { component = "main", args = { speed = speed } })
end

local function discovery_handler(driver, _, should_continue)
  log.info("Creating placeholder ZEROWELL ZWH-820WI_V3 LAN device (configure IP & localKey in Settings)")
  driver:try_create_device({
    type = "LAN",
    device_network_id = "zerowell-zwh-820wi-v3-lan-1",
    label = "제로웰 가습기 (ZWH-820WI_V3 LAN)",
    profile = "zerowell-zwh-820wi-v3",
    manufacturer = "ZEROWELL",
    model = "ZWH-820WI_V3",
    vendor_provided_label = "ZEROWELL ZWH-820WI_V3",
  })
end

local function device_init(driver, device)
  emit_logical_state(device, {
    power = false,
    speed = 1,
    clean_mode = false,
    child_lock = false,
    humidity = 50,
    filter_replace = false,
    water_shortage = false,
  })
end

local zerowell_driver = Driver("zerowell-zwh-820wi-v3", {
  discovery = discovery_handler,
  lifecycle_handlers = {
    init = device_init,
  },
  capability_handlers = {
    [capabilities.switch.ID] = {
      [capabilities.switch.commands.on.NAME] = handle_switch,
      [capabilities.switch.commands.off.NAME] = handle_switch,
    },
    [capabilities.fanSpeed.ID] = {
      [capabilities.fanSpeed.commands.setFanSpeed.NAME] = handle_fan_speed,
    },
    [capabilities.switchLevel.ID] = {
      [capabilities.switchLevel.commands.setLevel.NAME] = handle_switch_level,
    },
  },
})

zerowell_driver:run()
