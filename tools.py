import json
import re


class ToolBridge:

  def __init__(self, aphex, eason, mem, drawer):
    self.aphex = aphex
    self.eason = eason
    self.mem = mem
    self.drawer = drawer

  def select_tool_calls(self, prompt, tools, tool_choice="auto"):
    if not tools or tool_choice == "none":
      return []

    names = []
    for t in tools:
      fn = t.get("function") if isinstance(t, dict) else None
      if isinstance(fn, dict) and fn.get("name"):
        names.append(fn["name"])
    if not names:
      return []

    forced = None
    if isinstance(tool_choice, dict):
      f_obj = tool_choice.get("function") or {}
      if f_obj.get("name") in names:
        forced = f_obj["name"]

    chosen = forced
    if not chosen:
      if any(k in names for k in ("solve_math", "math", "calc")) and self.aphex.is_math(prompt):
        chosen = next(k for k in ("solve_math", "math", "calc") if k in names)
      elif any(k in names for k in ("run_code", "code", "sandbox")) and self.eason.is_task(prompt):
        chosen = next(k for k in ("run_code", "code", "sandbox") if k in names)
      elif any(k in names for k in ("make_image", "draw", "image")) and self.drawer.is_image_request(prompt):
        chosen = next(k for k in ("make_image", "draw", "image") if k in names)
      elif any(k in names for k in ("recall_memory", "memory", "search_memory")):
        chosen = next(k for k in ("recall_memory", "memory", "search_memory") if k in names)
      elif tool_choice == "required":
        chosen = names[0]

    if not chosen:
      return []

    args = {"query": prompt}
    nums = re.findall(r"-?\d+(?:\.\d+)?", prompt)
    if nums:
      args["numbers"] = [float(x) for x in nums]

    return [
        {
            "id": "call_lyra_001",
            "type": "function",
            "function": {
                "name": chosen,
                "arguments": json.dumps(args),
            },
        }
    ]

  def format_structured_output(self, text, response_format):
    if not isinstance(response_format, dict):
      return text
    rf_type = response_format.get("type")
    if rf_type == "json_object":
      try:
        json.loads(text)
        return text
      except Exception:
        return json.dumps({"response": text})

    if rf_type == "json_schema":
      js_cfg = response_format.get("json_schema") or {}
      schema = js_cfg.get("schema") or {}
      props = schema.get("properties") or {}
      required = schema.get("required") or list(props.keys())

      obj = None
      try:
        cand = json.loads(text)
        if isinstance(cand, dict):
          obj = cand
      except Exception:
        obj = None

      if obj is None:
        obj = {}
        for key in required:
          ptype = ((props.get(key) or {}).get("type")) or "string"
          if ptype in ("number", "integer"):
            m = re.search(r"-?\d+(?:\.\d+)?", text)
            num_val = float(m.group(0)) if m else 0
            if ptype == "integer":
              num_val = int(round(num_val))
            obj[key] = num_val
          elif ptype == "boolean":
            obj[key] = True
          elif ptype == "array":
            obj[key] = [line.strip() for line in text.splitlines() if line.strip()][:5]
          elif ptype == "object":
            obj[key] = {"raw": text}
          else:
            obj[key] = text

      return json.dumps(obj)

    return text
