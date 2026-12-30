-- Runs once in each Lua session (see worker.py). Gets functions of Python, gives back the functions that run a cell.
local out, send_plot, send_display, send_bars = ...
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
