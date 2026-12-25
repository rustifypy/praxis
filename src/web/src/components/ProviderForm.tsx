import { useEffect, useState } from "react";

import * as assistantApi from "../assistant";
import type { Assistant, ProviderField } from "../assistant";
import { Button } from "./Button";

/**
 * A provider, its model and its fields, and the test that stores them. One form, two hosts: the
 * wizard's first step picks with tiles, Setup › Assistant with a list. What each provider needs is
 * shipped from the server; a key is typed here and never shown again — a held one is `set` and its
 * last four characters.
 */
export function ProviderForm({
  assistant,
  picker,
  onChange,
}: {
  assistant: Assistant;
  picker: "tiles" | "select";
  onChange: (next: Assistant) => void;
}) {
  const [prefix, setPrefix] = useState(assistant.in_use || assistant.providers[0].prefix);
  const provider = assistant.providers.find((p) => p.prefix === prefix) ?? assistant.providers[0];
  const [model, setModel] = useState("");
  const [values, setValues] = useState<Record<string, string | boolean>>({});
  // Secrets being retyped, though one is held.
  const [replacing, setReplacing] = useState<Set<string>>(new Set());
  const [testing, setTesting] = useState(false);
  const [result, setResult] = useState<{ ok: boolean; text: string } | null>(null);

  // A provider's form starts from what it answered with last, or from nothing typed.
  useEffect(() => {
    setModel(provider.model);
    setValues(
      Object.fromEntries(
        provider.fields
          .filter((f) => !f.secret)
          .map((f) => [f.name, f.value ?? (f.kind === "bool" ? false : "")]),
      ),
    );
    setReplacing(new Set());
    setResult(null);
    // `provider.model` and `provider.fields` change with every answer; only a new provider resets.
  }, [prefix]);

  const test = async () => {
    setTesting(true);
    setResult(null);
    try {
      const checked = await assistantApi.check(prefix, model, values);
      setResult(
        checked.ok
          ? {
              ok: true,
              text: `${prefix}:${model.trim()} answered in ${checked.seconds} s. Saved.`,
            }
          : { ok: false, text: checked.detail ?? "It did not answer." },
      );
      if (checked.ok) {
        setReplacing(new Set());
        // A key just stored is held now, not typed: the form shows it as `set`.
        setValues((was) =>
          without(was, provider.fields.filter((f) => f.secret).map((f) => f.name)),
        );
      }
      onChange(checked.assistant);
    } catch (err) {
      setResult({ ok: false, text: String(err instanceof Error ? err.message : err) });
    } finally {
      setTesting(false);
    }
  };

  const forget = async () => {
    try {
      onChange(await assistantApi.forgetKey(prefix));
    } catch (err) {
      setResult({ ok: false, text: String(err instanceof Error ? err.message : err) });
    }
  };

  const inUse = assistant.in_use === prefix && assistant.answering;

  return (
    <div className="provider-form">
      {picker === "tiles" ? (
        <div className="provider-tiles" role="group" aria-label="Provider">
          {assistant.providers.map((p) => (
            <button
              key={p.prefix}
              type="button"
              className={`provider-tile ${p.prefix === prefix ? "on" : ""}`}
              aria-pressed={p.prefix === prefix}
              onClick={() => setPrefix(p.prefix)}
            >
              <span className="provider-tile-label">{p.label}</span>
              <span className="provider-tile-note">{p.note}</span>
            </button>
          ))}
        </div>
      ) : (
        <label className="form-field">
          <span>Provider</span>
          <select className="field" value={prefix} onChange={(e) => setPrefix(e.target.value)}>
            {assistant.providers.map((p) => (
              <option key={p.prefix} value={p.prefix}>
                {p.label}
                {p.prefix === assistant.in_use ? " — in use" : ""}
              </option>
            ))}
          </select>
        </label>
      )}

      {!provider.installed && (
        <p className="banner warn">
          {provider.label} needs its package, which is not installed:{" "}
          <code>uv sync --extra {provider.extra}</code>, then restart praxis.
        </p>
      )}

      <div className="form-grid">
        <label className="form-field">
          <span>Model</span>
          <input
            className="field mono"
            value={model}
            placeholder={provider.example}
            spellCheck={false}
            onChange={(e) => {
              setModel(e.target.value);
              setResult(null);
            }}
          />
          <small>
            Saved as <code>{prefix}:{model.trim() || provider.example}</code>
          </small>
        </label>

        {provider.fields.map((field) => (
          <Field
            key={field.name}
            field={field}
            value={values[field.name]}
            replacing={replacing.has(field.name)}
            onValue={(value) => {
              setValues((was) => ({ ...was, [field.name]: value }));
              setResult(null);
            }}
            onReplace={(on) => {
              setReplacing((was) => {
                const next = new Set(was);
                if (on) next.add(field.name);
                else next.delete(field.name);
                return next;
              });
              if (!on) setValues((was) => without(was, [field.name]));
            }}
            onForget={() => void forget()}
          />
        ))}
      </div>

      <div className="form-actions">
        <Button variant="primary" disabled={testing || !model.trim()} onClick={() => void test()}>
          {testing ? "Testing…" : inUse ? "Test again" : "Test and save"}
        </Button>
        <span className="form-hint">
          Sends one short message. Nothing is saved unless it answers.
        </span>
      </div>

      {result && <p className={`banner ${result.ok ? "good" : "bad"}`}>{result.text}</p>}
    </div>
  );
}

function without<T>(values: Record<string, T>, names: string[]): Record<string, T> {
  return Object.fromEntries(Object.entries(values).filter(([name]) => !names.includes(name)));
}

function Field({
  field,
  value,
  replacing,
  onValue,
  onReplace,
  onForget,
}: {
  field: ProviderField;
  value: string | boolean | undefined;
  replacing: boolean;
  onValue: (value: string | boolean) => void;
  onReplace: (on: boolean) => void;
  onForget: () => void;
}) {
  const envNote = (
    <small>
      Set by <code>{field.env}</code> in the environment, which wins over anything saved here.
    </small>
  );

  if (field.kind === "bool") {
    return (
      <label className="form-check">
        <input
          type="checkbox"
          checked={Boolean(value)}
          disabled={field.locked}
          onChange={(e) => onValue(e.target.checked)}
        />
        <span>
          {field.label}
          {field.locked ? envNote : field.hint && <small>{field.hint}</small>}
        </span>
      </label>
    );
  }

  if (field.secret && (field.locked || (field.set && !replacing))) {
    return (
      <div className="form-field">
        <span>{field.label}</span>
        <div className="key-held">
          <span className="mono">set{field.last4 ? ` · ••••${field.last4}` : ""}</span>
          {!field.locked && (
            <>
              <Button size="sm" onClick={() => onReplace(true)}>
                Replace
              </Button>
              <Button size="sm" onClick={onForget}>
                Clear
              </Button>
            </>
          )}
        </div>
        {field.locked ? envNote : <small>No page or route shows it again.</small>}
      </div>
    );
  }

  return (
    <label className="form-field">
      <span>
        {field.label}
        {!field.required && <em> optional</em>}
      </span>
      <span className="key-held">
        <input
          className="field mono"
          type={field.secret ? "password" : "text"}
          value={field.locked ? String(field.value ?? "") : String(value ?? "")}
          placeholder={field.placeholder}
          disabled={field.locked}
          spellCheck={false}
          // `off` is ignored on a password field; this keeps the browser from filling a saved one.
          autoComplete={field.secret ? "new-password" : "off"}
          onChange={(e) => onValue(e.target.value)}
        />
        {replacing && (
          <Button size="sm" onClick={() => onReplace(false)}>
            Cancel
          </Button>
        )}
      </span>
      {field.locked ? envNote : field.hint && <small>{field.hint}</small>}
    </label>
  );
}

/** Off, low, medium, high: off asks no provider for reasoning. */
export function Effort({
  assistant,
  value,
  onPick,
}: {
  assistant: Assistant;
  value?: string;
  onPick: (effort: string) => void;
}) {
  const current = value ?? assistant.preferences.reasoning_effort;
  const locked = assistant.locked.reasoning_effort;
  return (
    <div className="form-field">
      <span>Reasoning effort</span>
      <div className="segmented wiz-segmented" role="group" aria-label="Reasoning effort">
        {(["", "low", "medium", "high"] as const).map((effort) => (
          <button
            key={effort || "off"}
            type="button"
            className={current === effort ? "on" : ""}
            aria-pressed={current === effort}
            disabled={!!locked}
            onClick={() => onPick(effort)}
          >
            {effort || "off"}
          </button>
        ))}
      </div>
      <small>
        {locked ? (
          <>
            Set by <code>{locked}</code> in the environment.
          </>
        ) : (
          "Off asks no provider for reasoning."
        )}
      </small>
    </div>
  );
}
