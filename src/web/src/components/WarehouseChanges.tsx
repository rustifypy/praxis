import { useEffect, useState } from "react";

import { ago } from "../hooks";
import * as refsApi from "../refs";
import type { Refs } from "../refs";
import * as api from "../warehouses";
import type { Added, Drift, Gone } from "../warehouses";
import { Button } from "./Button";
import { Info } from "./Info";
import { SectionLabel } from "./SectionLabel";
import { setupHash } from "./SetupNav";

/**
 * What changed in one warehouse since its model on a ref was written, against the tables last
 * read. What is new can be added to the ref's draft without a rebuild: new tables as cubes, new
 * columns as dimensions, nothing overwritten. What is gone is listed with what names it, to be
 * fixed in the Model editor, because what to do about a dropped column is a judgment.
 */
export function WarehouseChanges({
  warehouse,
  settled,
  busy,
}: {
  warehouse: string;
  /** The last job that finished. A Re-read or a build changes what is compared. */
  settled: string;
  busy: boolean;
}) {
  const [refs, setRefs] = useState<Refs | null>(null);
  const [ref, setRef] = useState("");
  const [drift, setDrift] = useState<Drift | null>(null);
  const [tables, setTables] = useState<Set<string>>(new Set());
  const [columns, setColumns] = useState<Set<string>>(new Set());
  const [adding, setAdding] = useState(false);
  const [added, setAdded] = useState<Added | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    void refsApi.refs().then(setRefs).catch(() => setRefs(null));
  }, []);

  const load = async () => {
    setError("");
    try {
      const found = await api.drift(warehouse, ref);
      setDrift(found);
      // Everything new starts ticked: adding is what someone came here to do.
      setTables(new Set(found.new_tables.map((t) => `${t.schema}.${t.table}`)));
      setColumns(new Set(found.new_columns.map((c) => `${c.cube}.${c.column}`)));
    } catch (err) {
      setError(String(err instanceof Error ? err.message : err));
    }
  };

  useEffect(() => {
    void load();
    // `load` reads these three and nothing else.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [warehouse, ref, settled]);

  const add = async () => {
    if (!drift) return;
    setAdding(true);
    setError("");
    try {
      setAdded(
        await api.addNew(warehouse, {
          ref: drift.ref,
          tables: [...tables],
          columns: [...columns],
        }),
      );
      await load();
    } catch (err) {
      setError(String(err instanceof Error ? err.message : err));
    } finally {
      setAdding(false);
    }
  };

  const toggle = (set: Set<string>, put: (next: Set<string>) => void, id: string) => {
    const next = new Set(set);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    put(next);
  };

  const label = refs?.refs.find((r) => r.name === drift?.ref)?.label ?? drift?.ref ?? "";
  const isDefault = refs?.refs.find((r) => r.name === drift?.ref)?.default ?? true;
  const gone: Gone[] = drift ? [...drift.missing_tables, ...drift.missing_columns] : [];
  const picked = tables.size + columns.size;
  const justAdded = Boolean(added && (added.cubes.length > 0 || added.columns.length > 0));

  // Nothing to say, nothing shown: the section appears when the warehouse and the model differ,
  // and stays after an add so its "review and deploy" is not lost as the list empties.
  if (!error && !justAdded && !(drift?.read && !drift.clean)) return null;

  return (
    <section className="wh-section">
      <SectionLabel
        as="h3"
        action={
          refs && refs.refs.length > 1 ? (
            <label className="rebuild-ref">
              <span>Model on</span>
              <select value={ref} disabled={adding} onChange={(e) => setRef(e.target.value)}>
                <option value="">the default ref ({refs.default})</option>
                {refs.refs
                  .filter((r) => !r.default)
                  .map((r) => (
                    <option key={r.name} value={r.name}>
                      {r.label}
                    </option>
                  ))}
              </select>
            </label>
          ) : undefined
        }
      >
        Changes since the model{" "}
        <Info label="About changes">
          The warehouse's tables as last read, compared with this warehouse's cubes on the ref,
          including edits in its draft not yet deployed. Re-read the tables to compare against
          the warehouse as it is now. New tables are added as cubes the way a build makes them,
          with a count and a dimension per column; new columns are added to their cube. They land
          in the ref's draft, so you review and deploy them in the Model editor. Nothing already
          there is changed.
        </Info>
      </SectionLabel>

      {error && <p className="banner bad">{error}</p>}

      {justAdded && added && (
        <p className="banner good">
          Added {added.cubes.length > 0 && plural(added.cubes.length, "cube")}
          {added.cubes.length > 0 && added.columns.length > 0 && " and "}
          {added.columns.length > 0 && plural(added.columns.length, "column")} to the draft of{" "}
          {label || added.ref}. Nothing is served until you deploy it.{" "}
          <a href={setupHash("model")}>
            Review and deploy in the Model editor
            {!isDefault && ` (switch it to ${label})`}
          </a>
        </p>
      )}
      {added?.notes.map((note) => (
        <p key={note} className="wh-note">
          {note}
        </p>
      ))}

      {drift && drift.read && !drift.clean && (
        <>
          <p className="wh-note">
            Against the tables read {drift.read_at ? ago(drift.read_at) : "earlier"}, and the
            model on {label}.
          </p>

          {(drift.new_tables.length > 0 || drift.new_columns.length > 0) && (
            <div className="wh-changes">
              <h4>New in the warehouse</h4>
              <div className="picker-list">
                {drift.new_tables.map((t) => {
                  const id = `${t.schema}.${t.table}`;
                  return (
                    <label key={id} className="picker-row">
                      <input
                        type="checkbox"
                        checked={tables.has(id)}
                        disabled={adding}
                        onChange={() => toggle(tables, setTables, id)}
                      />
                      <span className="picker-name">
                        <code>{id}</code>
                        <span className="tag soft">table</span>
                      </span>
                      <span className="picker-meta">
                        {plural(t.columns, "column")} · becomes {t.cube}
                      </span>
                    </label>
                  );
                })}
                {drift.new_columns.map((c) => {
                  const id = `${c.cube}.${c.column}`;
                  return (
                    <label key={id} className="picker-row">
                      <input
                        type="checkbox"
                        checked={columns.has(id)}
                        disabled={adding}
                        onChange={() => toggle(columns, setColumns, id)}
                      />
                      <span className="picker-name">
                        <code>
                          {c.table}.{c.column}
                        </code>
                        <span className="tag">{c.type}</span>
                      </span>
                      <span className="picker-meta">
                        becomes {c.cube}.{c.member}
                      </span>
                    </label>
                  );
                })}
              </div>
              <div className="wh-changes-foot">
                <Button
                  variant="primary"
                  disabled={busy || adding || picked === 0}
                  onClick={() => void add()}
                >
                  {adding ? "Adding…" : `Add ${picked} to the draft of ${label}`}
                </Button>
              </div>
            </div>
          )}

          {(gone.length > 0 || drift.retyped.length > 0) && (
            <div className="wh-changes">
              <h4>Gone or changed in the warehouse</h4>
              <ul className="wh-gone">
                {drift.missing_tables.map((g) => (
                  <li key={g.cube}>
                    <span>
                      <code>{g.table}</code> is gone, and the cube <code>{g.cube}</code> reads it
                    </span>
                    <UsedBy names={g.used_by} />
                  </li>
                ))}
                {drift.missing_columns.map((g) => (
                  <li key={`${g.cube}.${g.member}.${g.column}`}>
                    <span>
                      <code>
                        {g.table}.{g.column}
                      </code>{" "}
                      is gone
                      {g.member ? (
                        <>
                          , and <code>{g.cube}.{g.member}</code> reads it
                        </>
                      ) : (
                        <>
                          , and <code>{g.cube}</code> joins on it
                        </>
                      )}
                    </span>
                    <UsedBy names={g.used_by} />
                  </li>
                ))}
                {drift.retyped.map((r) => (
                  <li key={`${r.cube}.${r.member}`}>
                    <span>
                      <code>{r.column}</code> is now a {r.now}, and{" "}
                      <code>
                        {r.cube}.{r.member}
                      </code>{" "}
                      still treats it as a {r.was}
                    </span>
                  </li>
                ))}
              </ul>
              <p className="wh-note">
                Queries that read these fail in the warehouse. Fix them in the{" "}
                <a href={setupHash("model")}>Model editor</a>, or ask its chat to.
              </p>
            </div>
          )}
        </>
      )}

      {drift && drift.unread.length > 0 && (
        <p className="wh-note">
          Not compared, because each reads a query rather than a table: {drift.unread.join(", ")}.
        </p>
      )}
      {drift && drift.unread_schemas.length > 0 && (
        <p className="wh-note">
          The model reads {drift.unread_schemas.join(", ")}, which the last read did not return.
        </p>
      )}
    </section>
  );
}

function UsedBy({ names }: { names: string[] }) {
  if (names.length === 0) return <span className="wh-used">Nothing else names it.</span>;
  return <span className="wh-used">Used by {names.join(", ")}</span>;
}

const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;
