export type InputSchema = { type: "object"; [key: string]: unknown };

export interface ToolDefinition {
  name: string;
  description: string;
  inputSchema: InputSchema;
}

export const READ_TOOLS = ["hive_search", "hive_get", "hive_list", "hive_pinned", "hive_whoami"] as const;

/** Which tools to give a model: `include` only those (all when absent), then `exclude` these. */
export interface ToolSelection {
  include?: readonly string[];
  exclude?: readonly string[];
}

/** The selected tools in the server's order; a name the server does not have throws (ADR 0182). */
export function selectTools(tools: readonly ToolDefinition[], selection: ToolSelection = {}): ToolDefinition[] {
  const known = new Set(tools.map((t) => t.name));
  const unknown = [...(selection.include ?? []), ...(selection.exclude ?? [])].filter((name) => !known.has(name));
  if (unknown.length > 0) {
    throw new Error(`no such Hivemind tool: ${[...new Set(unknown)].sort().join(", ")}`);
  }
  const included = new Set(selection.include ?? known);
  const excluded = new Set(selection.exclude);
  return tools.filter((t) => included.has(t.name) && !excluded.has(t.name));
}

export interface AnthropicTool {
  name: string;
  description: string;
  input_schema: InputSchema;
}

export interface OpenAITool {
  type: "function";
  function: { name: string; description: string; parameters: Record<string, unknown> };
}

export interface OpenAIResponsesTool {
  type: "function";
  name: string;
  description: string;
  parameters: Record<string, unknown>;
}

export function toAnthropic(tools: readonly ToolDefinition[]): AnthropicTool[] {
  return tools.map((t) => ({ name: t.name, description: t.description, input_schema: structuredClone(t.inputSchema) }));
}

export function toOpenAI(tools: readonly ToolDefinition[]): OpenAITool[] {
  return tools.map((t) => ({
    type: "function",
    function: { name: t.name, description: t.description, parameters: structuredClone(t.inputSchema) },
  }));
}

export function toOpenAIResponses(tools: readonly ToolDefinition[]): OpenAIResponsesTool[] {
  return tools.map((t) => ({
    type: "function",
    name: t.name,
    description: t.description,
    parameters: structuredClone(t.inputSchema),
  }));
}
