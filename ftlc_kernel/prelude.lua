-- Runs once in each Lua session (see worker.py). Gets functions of Python, gives back the functions that run a cell.
local out, send_plot, send_display, send_bars, send_surface, send_animation, rainbow = ...
local cpp = {}                     -- the C++ variables that this cell names

local function text(...)
  local t = table.pack(...)
  for i = 1, t.n do t[i] = tostring(t[i]) end
  return t
end
function print(...) out("stdout", table.concat(text(...), "\t") .. "\n") end
function io.write(...) out("stdout", table.concat(text(...))) return io.stdout end
local function stream(name)
  local s = {}
  function s:write(...) out(name, table.concat(text(...))) return self end
  function s:flush() return self end
  function s:setvbuf() return true end
  function s:close() return true end
  return s
end
io.stdout, io.stderr = stream("stdout"), stream("stderr")

function display(mime, data) send_display(mime, data) end
function bars(a, b) if b == nil then send_bars(nil, a) else send_bars(a, b) end end
function plot(a, b, c)
  if type(a) == "table" and b == nil then return send_plot("list", nil, a) end
  if type(a) == "table" then return send_plot("data", a, b) end
  local from, to, xs, ys = b or 0, c or 10, {}, {}
  for i = 0, 1000 do
    local x = from + (to - from) * i / 1000
    xs[i + 1], ys[i + 1] = x, a(x) or 0 / 0
  end
  send_plot("curve", xs, ys)
end

function hue(h, light) return rainbow(h, light or 0.6) end
-- surface(f, x0, x1, y0, y1) or surface(rows), and last perhaps {title=, xlabel=, ylabel=, zlabel=}
function surface(z, ...)
  local a = {...}
  local options = type(a[#a]) == "table" and table.remove(a) or {}
  if type(z) == "table" then return send_surface(z, nil, options) end
  local x0, x1 = a[1] or -3, a[2] or 3
  local y0, y1, all, n = a[3] or x0, a[4] or x1, {}, 121
  for j = 0, n - 1 do
    for i = 0, n - 1 do all[#all + 1] = z(x0 + (x1 - x0) * i / (n - 1), y0 + (y1 - y0) * j / (n - 1)) or 0 / 0 end
  end
  send_surface(all, {x0, x1, y0, y1}, options)
end
function animate(seconds, draw, rate)
  rate = rate or 30
  if not (seconds > 0 and seconds <= 600 and rate >= 1 and rate <= 120) then error("animate: from 0 to 600 seconds, at 1 to 120 pictures a second", 2) end
  local pictures, now, f = {}, nil, {dt = 1 / rate}
  for _, k in ipairs{"view", "circle", "ring", "rect", "line", "arrow", "path", "area", "dots", "text", "trail"} do
    f[k] = function(first, ...)                       -- f.circle(...) and f:circle(...)
      if first == f then now[#now + 1] = {k, ...} else now[#now + 1] = {k, first, ...} end
    end
  end
  function f.field(...)
    local a = {...}
    if a[1] == f then table.remove(a, 1) end
    local columns, rows, value, all = a[1], a[2], a[3], a[3]
    if type(value) == "function" then
      all = {}
      for j = 0, rows - 1 do for i = 0, columns - 1 do all[#all + 1] = value(i, j) or 0 / 0 end end
    end
    now[#now + 1] = {"field", columns, rows, all, a[4] or 0, a[5] or 1}
  end
  local ok, why = true, nil
  for k = 0, math.max(1, math.floor(seconds * rate + 0.5)) - 1 do
    now, f.number, f.t = {}, k, k / rate
    ok, why = pcall(draw, f)
    if not ok then break end
    pictures[#pictures + 1] = now
  end
  if #pictures > 0 then send_animation(seconds, rate, pictures) end
  if not ok then error(why, 0) end
end

setmetatable(_G, {
  __index = cpp,
  __newindex = function(t, k, v)
    if cpp[k] ~= nil then error(k .. " is a C++ variable or SQL table, which Lua can only read; '%%lua " .. k .. "' stores the value of the cell in a C++ variable", 2) end
    rawset(t, k, v)
  end,
})

local function show(v, depth, seen)
  if type(v) == "string" then return (string.format("%q", v):gsub("\\\n", "\\n")) end
  if type(v) ~= "table" then return tostring(v) end
  local meta = getmetatable(v)
  if meta and meta.__tostring then return tostring(v) end
  if seen[v] then return "{circular}" end
  if depth > 5 then return "{...}" end
  seen[v] = true
  local parts, n = {}, #v
  for i = 1, math.min(n, 100) do parts[#parts + 1] = show(v[i], depth + 1, seen) end
  if n > 100 then parts[#parts + 1] = "... " .. (n - 100) .. " more" end
  local named = {}
  for k, x in pairs(v) do
    if not (math.type(k) == "integer" and k >= 1 and k <= n) then
      local key = type(k) == "string" and k:match("^[%a_][%w_]*$") or "[" .. show(k, depth + 1, seen) .. "]"
      named[#named + 1] = key .. " = " .. show(x, depth + 1, seen)
      if #named > 100 then break end
    end
  end
  table.sort(named)
  for _, s in ipairs(named) do parts[#parts + 1] = s end
  seen[v] = nil
  return "{" .. table.concat(parts, ", ") .. "}"
end

-- The cell as a function. If it ends with an expression, the function returns its value.
local function compile(code)
  local f = load("return " .. code, "=cell")
  if f then return f end
  local at, tries = #code + 1, 0
  while at > 1 and tries < 200 do
    at = at - 1
    while at > 1 and not code:sub(at - 1, at - 1):match("[\n;]") do at = at - 1 end
    f = code:sub(at):match("%S") and load(code:sub(1, at - 1) .. "return " .. code:sub(at), "=cell")
    if f then return f end
    tries = tries + 1
  end
  return load(code, "=cell")
end

return {
  share = function(name, value) cpp[name] = value end,
  forget = function() for k in pairs(cpp) do cpp[k] = nil end end,
  show = function(v) return show(v, 0, {}) end,
  -- how, message or value
  run = function(code)
    local f, message = compile(code)
    if not f then return "SyntaxError", message end
    local ok, v = pcall(f)
    if not ok then return "LuaError", type(v) == "string" and v or show(v, 0, {}) end
    return "ok", v
  end,
}
