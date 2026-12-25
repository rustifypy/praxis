/**
 * The language model, its providers and the limits — Setup › Assistant and the wizard's first
 * step. Every provider's form comes from the server, so nothing here knows what a provider needs.
 */

import { json } from "./api";

export interface ProviderField {
  name: string;
  label: string;
  kind: "text" | "bool";
  secret: boolean;
  required: boolean;
  placeholder: string;
  hint: string;
  /** The environment variable that overrides this field. */
  env: string;
  /** The environment sets it: shown, never editable here. */
  locked: boolean;
  /** Secret fields: whether a key is held, and its last four characters. Never the key. */
  set?: boolean;
  last4?: string;
  /** Every other field: its value as it applies now. */
  value?: string | boolean;
}

export interface Provider {
  prefix: string;
  label: string;
  /** A model name to show as an example, never a value. */
  example: string;
  note: string;
  /** The package extra it needs, or null. */
  extra: string | null;
  installed: boolean;
  /** The model it last answered with, "" when it never has. */
  model: string;
  checked_at: number | null;
  fields: ProviderField[];
}

export interface Preferences {
  query_model: string;
  modelgen_model: string;
  reasoning_effort: string;
  reasoning_summary: string;
  on_provider_change: "refuse" | "new_thread";
  max_rows: number;
  query_timeout_s: number;
  agent_max_rows: number;
  lookup_max_values: number;
  approve_scripts: boolean;
}

export interface Assistant {
  preferences: Preferences;
  defaults: Preferences;
  /** Each preference the environment sets, with the variable that sets it. */
  locked: Partial<Record<keyof Preferences, string>>;
  /** The provider prefix of the model praxis answers with, or "". */
  in_use: string;
  /** Chosen and buildable: the wizard's first step is done. */
  answering: boolean;
  problems: string[];
  providers: Provider[];
}

export interface Checked {
  ok: boolean;
  detail?: string;
  seconds?: number;
  assistant: Assistant;
}

export interface SetupStep {
  id: "model" | "warehouse" | "semantic" | "sandbox" | "data_model";
  title: string;
  done: boolean;
}

export interface Setup {
  steps: SetupStep[];
  onboarded: boolean;
}

export const setup = () => json<Setup>("/api/onboarding/setup");

export const assistant = () => json<Assistant>("/api/onboarding/assistant");

/** `null` puts a preference back to its default. */
export const change = (values: Partial<Record<keyof Preferences, unknown>>) =>
  json<Assistant>("/api/onboarding/assistant", {
    method: "PUT",
    body: JSON.stringify({ values }),
  });

/** One short message to the model as typed; stored only if it answers. A blank key keeps the
 *  stored one. */
export const check = (
  prefix: string,
  model: string,
  values: Record<string, string | boolean>,
  use = true,
) =>
  json<Checked>(`/api/onboarding/assistant/providers/${prefix}/check`, {
    method: "POST",
    body: JSON.stringify({ model, values, use }),
  });

export const forgetKey = (prefix: string) =>
  json<Assistant>(`/api/onboarding/assistant/providers/${prefix}/key`, { method: "DELETE" });
