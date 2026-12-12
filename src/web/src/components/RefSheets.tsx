import { useEffect, useState } from "react";

import { useDismiss } from "../hooks";
import * as api from "../sources";
import type { DefaultMove, RefInfo, Refs } from "../sources";
import { BrokenList } from "./Breakage";
import { Button } from "./Button";
import { Confirm } from "./Confirm";
import { labelOf } from "./RefPicker";

const NAME = /^[a-z][a-z0-9-]{0,39}$/;

/** A new ref is a whole copy of another, related to nothing once made. */
export function NewRefDialog({
  refs,
  from: initial,
  onCancel,
  onCreate,
}: {
  refs: Refs;
  from: string;
  onCancel: () => void;
  onCreate: (body: { name: string; label: string; from: string }) => Promise<void>;
}) {
  const [name, setName] = useState("");
  const [label, setLabel] = useState("");
  const [from, setFrom] = useState(initial);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const sheet = useDismiss<HTMLFormElement>(true, onCancel);
  const trimmed = name.trim();
  const malformed = trimmed !== "" && !NAME.test(trimmed);

  const create = async () => {
    if (!trimmed || malformed || busy) return;
    setBusy(true);
    try {
      await onCreate({ name: trimmed, label: label.trim(), from });
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  };

  return (
    <div className="modal-scrim">
      <form
        className="modal modal-name"
        ref={sheet}
        role="dialog"
        aria-modal="true"
        aria-label="New ref"
        onSubmit={(e) => {
          e.preventDefault();
          void create();
        }}
      >
        <h2>New ref</h2>
        <div className="modal-body">
          <p>
            A copy of another ref's model that you edit and save on its own. Nothing is merged
            back: to make chats and dashboards use it, make it the default.
          </p>
        </div>
        <label>
          Name
          <input
            value={name}
            autoFocus
            autoComplete="off"
            spellCheck={false}
            placeholder="sales"
            onChange={(e) => setName(e.target.value)}
          />
        </label>
        {malformed && (
          <p className="ref-hint">
            Lowercase letters, digits and dashes, starting with a letter — it is part of a URL.
          </p>
        )}
        <label>
          Label <span className="ref-optional">(optional, shown instead of the name)</span>
          <input
            value={label}
            autoComplete="off"
            placeholder="Sales"
            onChange={(e) => setLabel(e.target.value)}
          />
        </label>
        <label>
          Copy of
          <select value={from} onChange={(e) => setFrom(e.target.value)}>
            {refs.refs.map((r) => (
              <option key={r.name} value={r.name}>
                {labelOf(r, r.name)}
                {r.default ? " (default)" : ""}
              </option>
            ))}
          </select>
        </label>
        {error && <p className="banner bad">{error}</p>}
        <footer>
          <Button onClick={onCancel} disabled={busy}>
            Cancel
          </Button>
          <Button type="submit" variant="primary" disabled={!trimmed || malformed || busy}>
            {busy ? "Creating…" : "Create"}
          </Button>
        </footer>
      </form>
    </div>
  );
}

/**
 * Moving the default. Asked first because every chat, dashboard, build and Agent Run that names
 * no ref follows it; refused with what it would break, which the override names.
 */
export function DefaultSheet({
  target,
  current,
  onCancel,
  onMoved,
}: {
  target: RefInfo;
  current: RefInfo | undefined;
  onCancel: () => void;
  onMoved: (move: DefaultMove) => void;
}) {
  const [refused, setRefused] = useState<DefaultMove | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const sheet = useDismiss<HTMLDivElement>(!busy, onCancel);
  const broken = refused?.impact?.broken.length ?? 0;

  const move = async (force: boolean) => {
    setBusy(true);
    setError("");
    try {
      const answer = await api.makeDefault(target.name, force);
      if (answer.moved) onMoved(answer);
      else setRefused(answer);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="modal-scrim">
      <div className="modal ref-sheet" ref={sheet} role="dialog" aria-modal="true">
        <h2>
          Make <code>{labelOf(target, target.name)}</code> the default?
        </h2>
        <div className="modal-body">
          <p>
            Chats, dashboards, model builds and Agent Runs that name no ref use the default — now{" "}
            <code>{labelOf(current, current?.name ?? "main")}</code>. They read{" "}
            <code>{labelOf(target, target.name)}</code> from the next question on. Chats already
            pinned to a ref stay on it.
          </p>
          {refused?.impact && broken > 0 && (
            <div className="editor-note bad">
              <p>
                {broken} of {refused.impact.checked} saved{" "}
                {refused.impact.checked === 1 ? "query" : "queries"} would break, because{" "}
                <code>{labelOf(target, target.name)}</code> does not serve what they read:
              </p>
              <BrokenList impact={refused.impact} />
            </div>
          )}
          {error && <p className="banner bad">{error}</p>}
        </div>
        <footer>
          <Button onClick={onCancel} disabled={busy}>
            Cancel
          </Button>
          <Button
            variant={broken ? "danger" : "primary"}
            disabled={busy}
            onClick={() => void move(broken > 0)}
          >
            {busy ? "Checking…" : broken ? `Make default anyway, breaking ${broken}` : "Make default"}
          </Button>
        </footer>
      </div>
    </div>
  );
}

const count = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

/** Deleting a ref: what uses it is said first, then the name is typed. */
export function DeleteRefSheet({
  target,
  fallback,
  onCancel,
  onConfirm,
}: {
  target: RefInfo;
  /** The default, where its chats move. */
  fallback: string;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  const { chats, boards, editor_chats } = target.uses;
  return (
    <Confirm
      word={target.name}
      title={`Delete ${labelOf(target, target.name)}?`}
      confirmLabel="Delete ref"
      onCancel={onCancel}
      onConfirm={onConfirm}
    >
      <p>
        The ref, its model and this machine's draft of it all go, and Cube stops serving it. There
        is no history to restore it from.
      </p>
      {chats + boards + editor_chats > 0 ? (
        <p>
          {[
            chats ? `${count(chats, "chat", "chats")} move to ${fallback}` : "",
            boards ? `${count(boards, "dashboard reads", "dashboards read")} it` : "",
            editor_chats
              ? `${count(editor_chats, "editor chat is", "editor chats are")} deleted with it`
              : "",
          ]
            .filter(Boolean)
            .join("; ")}
          .
        </p>
      ) : (
        <p>Nothing uses it: no chat, dashboard or editor chat.</p>
      )}
    </Confirm>
  );
}

/** A model a build could not install, read where it was kept. Nothing edits a check ref. */
export function RejectedSheet({ name, onClose }: { name: string; onClose: () => void }) {
  const [found, setFound] = useState<Awaited<ReturnType<typeof api.rejectedModel>> | null>(null);
  const [error, setError] = useState("");
  const sheet = useDismiss<HTMLDivElement>(true, onClose);

  useEffect(() => {
    api.rejectedModel(name).then(setFound, (e: Error) => setError(e.message));
  }, [name]);

  return (
    <div className="modal-scrim">
      <div className="modal ref-sheet" ref={sheet} role="dialog" aria-modal="true">
        <h2>
          A build Cube refused — <code>{name}</code>
        </h2>
        <div className="modal-body ref-sheet-body">
          <p>
            The ref it was built for did not change. This is the model it would have saved, kept
            read-only until the next build sweeps it.
          </p>
          {error && <p className="banner bad">{error}</p>}
          {!found && !error && <p className="ref-optional">Reading it…</p>}
          {found && (
            <>
              {found.compile_error ? (
                <pre className="banner bad ref-error">{found.compile_error}</pre>
              ) : (
                <p className="banner">Cube compiles it now — the refusal was at build time.</p>
              )}
              {Object.entries(found.files).map(([path, text]) => (
                <details key={path} className="ref-file">
                  <summary>
                    <code>{path}</code>
                  </summary>
                  <pre>{text}</pre>
                </details>
              ))}
            </>
          )}
        </div>
        <footer>
          <Button onClick={onClose}>Close</Button>
        </footer>
      </div>
    </div>
  );
}
