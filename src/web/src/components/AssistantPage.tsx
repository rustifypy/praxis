import { useCallback, useEffect, useState } from "react";

import * as assistantApi from "../assistant";
import type { Assistant, Preferences } from "../assistant";
import { ago } from "../hooks";
import { Button } from "./Button";
import { PageHeader } from "./PageHeader";
import { Effort, ProviderForm } from "./ProviderForm";

type Draft = Partial<Record<keyof Preferences, string | boolean>>;

/** The limits, in the order someone meets them. Each bound is the server's; the page says why. */
const LIMITS: { name: keyof Preferences; label: string; hint: string; unit?: string }[] = [
  {
    name: "max_rows",
    label: "Rows in an answer",
    hint: "The most rows a chat, a board tile or an MCP client gets back from one query.",
  },
  {
    name: "query_timeout_s",
    label: "Query timeout",
    unit: "s",
    hint: "Seconds before a query is given up on. It must stay under the 120 s the model store is given, or it could never fire.",
  },
  {
    name: "agent_max_rows",
    label: "Rows an Agent may extract",
    hint: "Past this an extract writes nothing, rather than a file that looks finished.",
  },
  {
    name: "lookup_max_values",
    label: "Values carried by a lookup",
    hint: "How many keys one result can pass into the next query's filter.",
  },
];

/**
 * Setup › Assistant: the model praxis answers with, the providers that have answered before, and
 * the limits every chat, board and Agent runs within. A change applies to the next turn. A setting
 * the environment holds is shown, locked, with the variable that holds it.
 */
export function AssistantPage({ onChanged }: { onChanged: () => void }) {
  const [assistant, setAssistant] = useState<Assistant | null>(null);
  const [draft, setDraftState] = useState<Draft>({});
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  // The save bar's own refusal, cleared by the next edit: shown in the bar, since the sticky bar
  // would cover anything drawn below it.
  const [refused, setRefused] = useState("");
  const setDraft: typeof setDraftState = (next) => {
    setRefused("");
    setDraftState(next);
  };

  const load = useCallback(async () => {
    try {
      setAssistant(await assistantApi.assistant());
    } catch (err) {
      setError(String(err instanceof Error ? err.message : err));
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  if (!assistant) {
    return (
      <div className="detail setup-page">
        <PageHeader title="Assistant" />
        <div className="setup-body">{error && <p className="banner bad">{error}</p>}</div>
      </div>
    );
  }

  const changed = (next: Assistant) => {
    setAssistant(next);
    onChanged();
  };
  const run = async (
    values: Parameters<typeof assistantApi.change>[0],
    report: (message: string) => void = setError,
  ) => {
    setSaving(true);
    try {
      changed(await assistantApi.change(values));
      report("");
      return true;
    } catch (err) {
      report(String(err instanceof Error ? err.message : err));
      return false;
    } finally {
      setSaving(false);
    }
  };

  const prefs = assistant.preferences;
  const valueOf = (name: keyof Preferences) =>
    name in draft ? draft[name] : (prefs[name] as string | number | boolean);
  const dirty = Object.keys(draft).length > 0;
  const others = assistant.providers.filter(
    (p) => p.checked_at && p.prefix !== assistant.in_use,
  );
  const locked = (name: keyof Preferences) => assistant.locked[name];

  return (
    <div className="detail setup-page">
      <PageHeader
        title="Assistant"
        lead={<span className={`health-dot ${assistant.answering ? "ok" : "bad"}`} />}
        meta={
          assistant.answering
            ? `Answering with ${prefs.query_model}`
            : "No model answers yet — test one below"
        }
      />
      <div className="setup-body">
        <section className="setup-service">
          <h2>Language model</h2>
          <p className="form-hint">
            Testing a provider makes it the one praxis answers with. A chat keeps the provider
            that wrote it — see below for what happens when it changes.
          </p>
          {assistant.problems.map((problem) => (
            <p key={problem} className="banner bad">
              {problem}
            </p>
          ))}
          <ProviderForm assistant={assistant} picker="select" onChange={changed} />
        </section>

        {others.length > 0 && (
          <section className="setup-service">
            <h2>Other providers</h2>
            <p className="form-hint">Each keeps its own key, so switching back is one click.</p>
            <ul className="assist-others">
              {others.map((p) => (
                <li key={p.prefix}>
                  <span className="assist-other-label">{p.label}</span>
                  <span className="mono form-hint">
                    {p.prefix}:{p.model} · answered {ago(p.checked_at ?? 0)}
                  </span>
                  <Button
                    size="sm"
                    disabled={saving || !!locked("query_model")}
                    onClick={() => void run({ query_model: `${p.prefix}:${p.model}` })}
                  >
                    Use
                  </Button>
                </li>
              ))}
            </ul>
            {error && <p className="banner bad">{error}</p>}
          </section>
        )}

        <section className="setup-service">
          <h2>Reasoning and building</h2>
          <div className="form-grid">
            <Effort
              assistant={assistant}
              value={String(valueOf("reasoning_effort"))}
              onPick={(effort) => setDraft((was) => ({ ...was, reasoning_effort: effort }))}
            />
            <label className="form-field">
              <span>Reasoning summary</span>
              <select
                className="field"
                value={String(valueOf("reasoning_summary"))}
                disabled={!!locked("reasoning_summary")}
                onChange={(e) => setDraft((was) => ({ ...was, reasoning_summary: e.target.value }))}
              >
                <option value="detailed">detailed</option>
                <option value="auto">auto</option>
                <option value="concise">concise</option>
              </select>
              <Locked env={locked("reasoning_summary")}>
                "auto" often shows nothing on short turns.
              </Locked>
            </label>
            <label className="form-field">
              <span>
                Model for building the data model <em>optional</em>
              </span>
              <input
                className="field mono"
                value={String(valueOf("modelgen_model"))}
                placeholder={prefs.query_model || "Same as the language model"}
                disabled={!!locked("modelgen_model")}
                spellCheck={false}
                onChange={(e) => setDraft((was) => ({ ...was, modelgen_model: e.target.value }))}
              />
              <Locked env={locked("modelgen_model")}>
                One structured call per table. Empty uses the language model.
              </Locked>
            </label>
            <label className="form-field">
              <span>When a chat's history came from another provider</span>
              <select
                className="field"
                value={String(valueOf("on_provider_change"))}
                disabled={!!locked("on_provider_change")}
                onChange={(e) =>
                  setDraft((was) => ({ ...was, on_provider_change: e.target.value }))
                }
              >
                <option value="refuse">Refuse, and say why</option>
                <option value="new_thread">Start a new thread on this provider</option>
              </select>
              <Locked env={locked("on_provider_change")}>
                A new thread no longer sees the turns before the switch.
              </Locked>
            </label>
          </div>
        </section>

        <section className="setup-service">
          <h2>Limits</h2>
          <p className="form-hint">
            Each has a default that suits most warehouses. Change one when something hits it.
          </p>
          <div className="assist-limits">
            {LIMITS.map((limit) => {
              const value = valueOf(limit.name);
              const fallback = assistant.defaults[limit.name];
              const env = locked(limit.name);
              return (
                <div className="assist-limit" key={limit.name}>
                  <div>
                    <label htmlFor={`limit-${limit.name}`} className="assist-limit-label">
                      {limit.label}
                    </label>
                    <p className="form-hint">{limit.hint}</p>
                  </div>
                  <div className="assist-limit-value">
                    <input
                      id={`limit-${limit.name}`}
                      className="field mono"
                      inputMode="numeric"
                      value={String(value)}
                      disabled={!!env}
                      onChange={(e) =>
                        setDraft((was) => ({ ...was, [limit.name]: e.target.value }))
                      }
                    />
                    <small>
                      {env ? (
                        <>
                          Set by <code>{env}</code>
                        </>
                      ) : String(value) === String(fallback) ? (
                        "default"
                      ) : (
                        <button
                          type="button"
                          className="link"
                          onClick={() => setDraft((was) => ({ ...was, [limit.name]: String(fallback) }))}
                        >
                          Reset to {Number(fallback).toLocaleString()}
                          {limit.unit ? ` ${limit.unit}` : ""}
                        </button>
                      )}
                    </small>
                  </div>
                </div>
              );
            })}
            <label className="assist-limit">
              <div>
                <span className="assist-limit-label">Show a script before it runs</span>
                <p className="form-hint">
                  Not a safety gate — the sandbox holds no credential — but the one moment to read
                  what the agent wrote.
                </p>
              </div>
              <div className="assist-limit-value">
                <input
                  type="checkbox"
                  checked={Boolean(valueOf("approve_scripts"))}
                  disabled={!!locked("approve_scripts")}
                  onChange={(e) =>
                    setDraft((was) => ({ ...was, approve_scripts: e.target.checked }))
                  }
                />
                {locked("approve_scripts") && (
                  <small>
                    Set by <code>{locked("approve_scripts")}</code>
                  </small>
                )}
              </div>
            </label>
          </div>
        </section>

        <div className="assist-save">
          {refused ? (
            <span className="form-hint bad">{refused}</span>
          ) : (
            <span className="form-hint">
              {dirty ? "Unsaved changes. They apply to the next turn." : "Everything is saved."}
            </span>
          )}
          <Button disabled={!dirty || saving} onClick={() => setDraft({})}>
            Discard
          </Button>
          <Button
            variant="primary"
            disabled={!dirty || saving}
            onClick={async () => {
              const values = Object.fromEntries(
                Object.entries(draft).map(([name, value]) => [
                  name,
                  LIMITS.some((l) => l.name === name) ? Number(value) : value,
                ]),
              );
              // The server names a field as `max_rows: …`; the page calls it by its label.
              const said = (message: string) =>
                setRefused(
                  LIMITS.reduce(
                    (text, l) => text.replace(new RegExp(`\\b${l.name}: `), `${l.label}: `),
                    message,
                  ),
                );
              if (await run(values, said)) setDraft({});
            }}
          >
            {saving ? "Saving…" : "Save"}
          </Button>
        </div>
      </div>
    </div>
  );
}

function Locked({ env, children }: { env?: string; children: React.ReactNode }) {
  return (
    <small>
      {env ? (
        <>
          Set by <code>{env}</code> in the environment, which wins over anything saved here.
        </>
      ) : (
        children
      )}
    </small>
  );
}
