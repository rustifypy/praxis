import { useEffect, useState } from "react";

import { useDismiss } from "../hooks";
import * as api from "../refs";
import type { DefaultMove, NewRef, RefInfo, RefUses, Refs, Selectable, Selection } from "../refs";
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
  onCreate: (body: NewRef & { name: string }) => Promise<void>;
}) {
  const [name, setName] = useState("");
  const [label, setLabel] = useState("");
  const [from, setFrom] = useState(initial);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [selection, setSelection] = useState<Selection>("everything");
  const [offered, setOffered] = useState<Selectable | null>(null);
  const [keys, setKeys] = useState<Set<string>>(new Set());
  const [warehouse, setWarehouse] = useState("");
  const [chosen, setChosen] = useState<Set<string>>(new Set());
  const sheet = useDismiss<HTMLFormElement>(true, onCancel);

  // What the source ref holds, read again when the source changes; a choice from another ref
  // would name entities this one may not have.
  useEffect(() => {
    if (selection === "everything") return;
    setOffered(null);
    setKeys(new Set());
    setChosen(new Set());
    api
      .selectable(from)
      .then((found) => {
        setOffered(found);
        setWarehouse(found.warehouses[0]?.key ?? "");
      })
      .catch((e) => setError((e as Error).message));
  }, [from, selection]);

  const entities = offered?.warehouses.find((w) => w.key === warehouse)?.entities ?? [];
  const missing = [
    ...new Set(
      entities.filter((e) => chosen.has(e.name)).flatMap((e) => e.needs.filter((n) => !chosen.has(n))),
    ),
  ].sort();
  const toggle = (set: Set<string>, item: string) => {
    const next = new Set(set);
    if (next.has(item)) next.delete(item);
    else next.add(item);
    return next;
  };
  const empty =
    (selection === "warehouses" && keys.size === 0) ||
    (selection === "entities" && chosen.size === 0);
  const trimmed = name.trim();
  const malformed = trimmed !== "" && !NAME.test(trimmed);

  const create = async () => {
    if (!trimmed || malformed || busy) return;
    setBusy(true);
    try {
      await onCreate({
        name: trimmed,
        label: label.trim(),
        from,
        selection,
        warehouses: selection === "warehouses" ? [...keys] : [],
        entities: selection === "entities" ? [...chosen] : [],
      });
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
            A copy of another ref's model that you edit and deploy on its own. Deploying it
            changes no other ref. New chats, dashboards and agents can be made on it.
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
        <label>
          Copies
          <select value={selection} onChange={(e) => setSelection(e.target.value as Selection)}>
            <option value="everything">Everything on it</option>
            <option value="warehouses">Whole warehouses</option>
            <option value="entities">Cubes and views of one warehouse</option>
          </select>
        </label>
        {selection !== "everything" && !offered && !error && <p className="ref-note">Reading…</p>}
        {selection === "warehouses" && offered && (
          <fieldset className="ref-choose">
            {offered.warehouses.map((w) => (
              <label key={w.key} className="ref-check">
                <input
                  type="checkbox"
                  checked={keys.has(w.key)}
                  onChange={() => setKeys(toggle(keys, w.key))}
                />
                {w.label} <code>{w.key}</code>
              </label>
            ))}
            {offered.warehouses.length === 0 && <p className="ref-note">It holds no warehouse's model.</p>}
          </fieldset>
        )}
        {selection === "entities" && offered && (
          <>
            <label>
              Warehouse
              <select
                value={warehouse}
                onChange={(e) => {
                  setWarehouse(e.target.value);
                  setChosen(new Set());
                }}
              >
                {offered.warehouses.map((w) => (
                  <option key={w.key} value={w.key}>
                    {w.label}
                  </option>
                ))}
              </select>
            </label>
            <fieldset className="ref-choose">
              {entities.map((e) => (
                <label key={e.name} className="ref-check">
                  <input
                    type="checkbox"
                    checked={chosen.has(e.name)}
                    onChange={() => setChosen(toggle(chosen, e.name))}
                  />
                  <code>{e.name}</code>
                  <span className="ref-optional">{e.kind}</span>
                </label>
              ))}
            </fieldset>
            {missing.length > 0 && (
              <p className="ref-hint">
                What you chose names {missing.join(", ")}, which {missing.length === 1 ? "is" : "are"} not
                chosen.{" "}
                <Button variant="link" onClick={() => setChosen(new Set([...chosen, ...missing]))}>
                  Add what's needed
                </Button>
              </p>
            )}
          </>
        )}
        {error && <p className="banner bad">{error}</p>}
        <footer>
          <Button onClick={onCancel} disabled={busy}>
            Cancel
          </Button>
          <Button
            type="submit"
            variant="primary"
            disabled={!trimmed || malformed || busy || empty || missing.length > 0}
          >
            {busy ? "Creating…" : "Create"}
          </Button>
        </footer>
      </form>
    </div>
  );
}

/** Moving the default: what new chats, dashboards and agents start on. Nothing made moves. */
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
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const sheet = useDismiss<HTMLDivElement>(!busy, onCancel);

  const move = async () => {
    setBusy(true);
    setError("");
    try {
      onMoved(await api.makeDefault(target.name));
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
            New chats, dashboards and agents start on the default — now{" "}
            <code>{labelOf(current, current?.name ?? "main")}</code> — and so do model builds and
            MCP connections that name no ref. Everything already made stays on the ref it was made
            on.
          </p>
          {error && <p className="banner bad">{error}</p>}
        </div>
        <footer>
          <Button onClick={onCancel} disabled={busy}>
            Cancel
          </Button>
          <Button variant="primary" disabled={busy} onClick={() => void move()}>
            {busy ? "Checking…" : "Make default"}
          </Button>
        </footer>
      </div>
    </div>
  );
}

/** What was made on a ref, by name: what deleting it or deploying to it warns about. */
export function MadeOn({ uses }: { uses: RefUses }) {
  return (
    <>
      {uses.boards.length > 0 && (
        <p>
          {uses.boards.length === 1 ? "Dashboard" : "Dashboards"}: {uses.boards.join(", ")}.
        </p>
      )}
      {uses.agents.length > 0 && (
        <p>
          {uses.agents.length === 1 ? "Agent" : "Agents"}: {uses.agents.join(", ")}.
        </p>
      )}
    </>
  );
}

/** Deleting a ref: what was made on it is named first, then the name is typed. A warning, not a
 *  refusal — nothing made on it moves, and each asks for another ref when next opened. */
export function DeleteRefSheet({
  target,
  onCancel,
  onConfirm,
}: {
  target: RefInfo;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  const { boards, agents, editor_chats } = target.uses;
  const made = boards.length + agents.length > 0;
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
        {editor_chats > 0 &&
          ` Its ${editor_chats === 1 ? "editor chat is" : `${editor_chats} editor chats are`} deleted with it.`}
      </p>
      {made ? (
        <div className="editor-note warn">
          <p>These were made on it, and will not work until each is moved to another ref:</p>
          <MadeOn uses={target.uses} />
        </div>
      ) : (
        <p>No dashboard or agent was made on it.</p>
      )}
      <p>Chats made on it stay too, and ask for another ref when opened.</p>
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
