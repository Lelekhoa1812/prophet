// The tools a person has turned off for the next forecast. The server refuses a call to any of them (see denied_tools).

export const OFF_TOOLS_KEY = "prophet.offTools";

// A saved value that is not a list of tool names is ignored rather than sent.
export function parseOffTools(raw: string | null): string[] {
  if (!raw) return [];
  try {
    const value: unknown = JSON.parse(raw);
    if (!Array.isArray(value)) return [];
    const names = value.filter((n): n is string => typeof n === "string" && n.length > 0 && n.length <= 80);
    return [...new Set(names)].sort();
  } catch {
    return [];
  }
}

export function toggleOffTool(list: string[], name: string): string[] {
  return list.includes(name) ? list.filter((n) => n !== name) : [...list, name].sort();
}

export function offToolsLabel(count: number): string {
  return count === 0 ? "Tools" : `Tools off: ${count}`;
}
