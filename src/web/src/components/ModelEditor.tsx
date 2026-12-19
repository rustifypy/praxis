import { Layout, Tab, Tabs } from "@cube-dev/ui-kit";
import { Suspense, useCallback, useEffect, useState } from "react";

import { HttpError } from "../api";
import * as api from "../refs";
import type { CheckResult, ModelFiles, Refs, DeployResult, ServedModel } from "../refs";
import { countsNote } from "../refs";
import { Button, IconButton } from "./Button";
import { Changes } from "./Changes";
import { Ask } from "./Confirm";
import { Empty } from "./Empty";
import { Icon } from "./Icon";
import { EditorChat } from "./EditorChat";
import { FileTree, newGrounding, type GroundingKind } from "./FileTree";
import { Info } from "./Info";
import { Kit } from "./Kit";
import { Problems } from "./Problems";
import { labelOf, RefPicker } from "./RefPicker";
import { DefaultSheet, DeleteRefSheet, MadeOn, NewRefDialog, RejectedSheet } from "./RefSheets";
import { PageHeader } from "./PageHeader";
import { lazyPart } from "./Stale";

/** Loaded when a file is first opened: CodeMirror is a quarter of the bundle. */
const CodeEditor = lazyPart(() => import("./CodeEditor").then((m) => m.default));

/** `saved` is the server draft's text ("" if not on the ref yet); `text` is the editor's,
 *  or null for a pending deletion. */
interface Buffered {
  /** What the draft holds: Ctrl-S writes `text` here. */
  saved: string;
  text: string | null;
  /** What the ref served when the draft was opened, which the editor shows changes against.
   *  Null for a file the draft added. */
  origin: string | null;
}

const typed = (entry: Buffered) => entry.text !== entry.saved;

/** A new view of warehouse `key`: one entity, named for its warehouse, in its folder. */
const newView = (name: string) => `views:
- name: ${name}
  cubes:
  - join_path:
    includes: []
`;

/**
 * The model Cube serves for a ref, and how to change it. Every ref is edited the same way, `main`
 * included. The draft lives on the server; this holds only what was typed since. Validate asks
 * Cube about the whole draft; Save stores it as the ref's next revision, which is the deploy.
 * Both write what was typed into the draft first.
 */
export function ModelEditor({
  meta,
  deployed,
  warehouses,
  settled = "",
  onChanged,
}: {
  /** What the header says before the chosen ref's model is read: the deployment's own note. */
  meta: string;
  /** Whether a semantic deployment is configured at all. */
  deployed: boolean;
  /** The warehouses' keys, each one a folder a new view can be made in. */
  warehouses: string[];
  /** The last job that finished. A build or a removal saves a ref behind this editor's back,
   *  so a new one re-reads the ref shown. */
  settled?: string;
  /** The page's header shows the model's size, which a deploy changes. */
  onChanged: () => void;
}) {
  const [refs, setRefs] = useState<Refs | null>(null);
  // Blank until the list arrives, then the default: that is what a chat would be reading.
  const [on, setOn] = useState("");

  const [listing, setListing] = useState<ModelFiles | null>(null);
  const [buffer, setBuffer] = useState<Record<string, Buffered>>({});
  const [openPath, setOpenPath] = useState("");
  // Tab order, left to right; separate from `buffer` because a strip is an arranged ordering.
  const [order, setOrder] = useState<string[]>([]);
  // The text a proposal is diffed against; non-null puts the editor in review mode.
  const [reviewing, setReviewing] = useState<string | null>(null);
  const [reviewed, setReviewed] = useState<Set<string>>(new Set());
  /** Files someone has said they mean to edit on this ref, this visit. Every other file asks on
   *  its first keystroke, so a stray key in a file that is only being read changes nothing. */
  const [unlocked, setUnlocked] = useState<Set<string>>(new Set());
  const [starting, setStarting] = useState<{ path: string; apply: () => void } | null>(null);
  const unlock = (path: string) => setUnlocked((prev) => new Set(prev).add(path));

  const [model, setModel] = useState<ServedModel | null>(null);
  const [check, setCheck] = useState<CheckResult | DeployResult | null>(null);
  const [note, setNote] = useState<{ tone: "ok" | "bad"; lines: string[] } | null>(null);
  const [busy, setBusy] = useState("");
  const [naming, setNaming] = useState(false);
  // What would be lost, and what happens once someone agrees to lose it.
  const [discarding, setDiscarding] = useState<{ what: string; then: () => void } | null>(null);
  // Names, not booleans: the ref acted on need not be the one shown.
  const [defaulting, setDefaulting] = useState("");
  const [deleting, setDeleting] = useState("");
  const [rejected, setRejected] = useState("");
  // Held here, not in the panel, so the bar can offer the toggle.
  const [chatOpen, setChatOpen] = useState(true);

  const info = refs?.refs.find((r) => r.name === on);
  // Deploying a ref dashboards or agents were made on names them first; a warning, not a stop.
  const [warning, setWarning] = useState(false);
  const madeOn = info ? info.uses.boards.length + info.uses.agents.length : 0;
  const label = labelOf(info, on);
  const editable = listing?.editable ?? true;
  const files = listing?.files ?? [];
  // Unsaved is typed but not in the draft (local); dirty is in the draft but not saved (server).
  const unsaved = new Set(
    Object.entries(buffer)
      .filter(([, entry]) => typed(entry))
      .map(([path]) => path),
  );
  const dirty = new Set([...(listing?.dirty ?? []), ...(listing?.deleted ?? [])]);
  const pending = new Set([...unsaved, ...dirty]).size;
  // Save was refused only for what it breaks: the override is a differently worded button.
  const breaking =
    check && "kind" in check && check.kind === "broken" ? (check.impact?.broken.length ?? 0) : 0;

  /** Every action reports the same way, so the panel has one place errors can appear. */
  const guard = async (label: string, work: () => Promise<void>) => {
    setBusy(label);
    setNote(null);
    try {
      await work();
    } catch (e) {
      setNote({ tone: "bad", lines: (e as Error).message.split("\n") });
      const status = e instanceof HttpError ? e.status : 0;
      // Gone: deleted elsewhere. Back to the default, whose list no longer has it.
      if (status === 410 || status === 404) await recover();
      // Stale: the listing says so, and the banner offers the way out.
      else if (status === 409) await api.modelFiles(on).then(setListing, () => {});
    } finally {
      setBusy("");
    }
  };

  const loadRefs = useCallback(async () => {
    const found = await api.refs();
    setRefs(found);
    setOn((shown) => shown || found.default);
    return found;
  }, []);

  // On failure, re-read the ref list: the likeliest cause is a ref deleted elsewhere.
  const loadRef = useCallback(
    async (ref: string) => {
      try {
        setListing(await api.modelFiles(ref));
      } catch (e) {
        setListing(null);
        setNote({ tone: "bad", lines: [(e as Error).message] });
        await loadRefs().catch(() => {});
      }
      // This ref's compiled model, which is what a chat on it can reach.
      try {
        setModel(await api.model(ref));
      } catch (err) {
        setModel({ serving: false, error: String(err), entities: [], unloaded: [] });
      }
    },
    [loadRefs],
  );

  useEffect(() => {
    void loadRefs().catch((e: Error) => setNote({ tone: "bad", lines: [e.message] }));
  }, [loadRefs]);

  useEffect(() => {
    if (deployed && on) void loadRef(on);
  }, [deployed, on, settled, loadRef]);

  /** Read a file into the buffer if it is not there, and return it as the draft holds it. */
  const load = async (path: string): Promise<Buffered> => {
    if (buffer[path]) return buffer[path];
    const body = await api.modelFile(path, on);
    const entry = { saved: body.text, text: body.text, origin: body.origin };
    setBuffer((prev) => ({ ...prev, [path]: entry }));
    return entry;
  };

  const focus = (path: string) => {
    setOrder((prev) => (prev.includes(path) ? prev : [...prev, path]));
    setOpenPath(path);
  };

  const open = (path: string) =>
    void guard("open", async () => {
      await load(path);
      focus(path);
      setReviewing(null);
    });

  // Closing leaves the server draft untouched, so only text typed since Save is at risk.
  const close = (path: string, asked = false) => {
    if (!asked && buffer[path] && typed(buffer[path])) {
      const what = buffer[path].text === null ? "the pending deletion of" : "unsaved edits to";
      setDiscarding({ what: `${what} ${path}`, then: () => close(path, true) });
      return;
    }
    const at = order.indexOf(path);
    const rest = order.filter((p) => p !== path);
    setOrder(rest);
    setBuffer((prev) => {
      const next = { ...prev };
      delete next[path];
      return next;
    });
    if (openPath !== path) return;
    setOpenPath(order[at + 1] ?? order[at - 1] ?? "");
    setReviewing(null);
  };

  // Load the file first, so a chat proposal lands on screen and diffs against the draft's text.
  const review = (path: string, text: string | null) =>
    void guard("open", async () => {
      const base = await load(path);
      setBuffer((prev) => ({
        ...prev,
        [path]: { saved: prev[path]?.saved ?? base.saved, text, origin: base.origin },
      }));
      focus(path);
      // A proposed deletion has no diff; the pane says what will happen instead.
      setReviewing(text === null ? null : base.saved);
      setReviewed((prev) => new Set(prev).add(path));
      // Accepting or rejecting a proposal is the editing it asked for.
      unlock(path);
    });

  const edit = (text: string) =>
    setBuffer((prev) => ({ ...prev, [openPath]: { ...prev[openPath], text } }));

  /** Throw away what was typed. Still on the draft — `discard` is what undoes that. */
  const revert = (path: string) =>
    setBuffer((prev) => ({ ...prev, [path]: { ...prev[path], text: prev[path].saved } }));

  /** Undo the draft's change to one file, back to what was saved when it was opened. */
  const discard = (path: string) =>
    void guard("discard", async () => {
      setListing(await api.discardDraft(on, path));
      const body = await api.modelFile(path, on).catch(() => null);
      setBuffer((prev) => {
        const next = { ...prev };
        if (body) next[path] = { saved: body.text, text: body.text, origin: body.origin };
        else delete next[path];
        return next;
      });
      // A file the draft only added is gone now, so its tab goes too.
      if (!body) {
        setOrder((prev) => prev.filter((p) => p !== path));
        if (openPath === path) setOpenPath("");
      }
      setCheck(null);
    });

  const create = (warehouse: string) => {
    // A name nothing has taken, so creating two in a row does not silently reopen the first.
    // The file is named after its entity, so the name moves with the number.
    let name = `${warehouse}_new_view`;
    for (let n = 2; files.includes(`views/${warehouse}/${name}.yml`) || buffer[`views/${warehouse}/${name}.yml`]; n += 1) {
      name = `${warehouse}_new_view${n}`;
    }
    const path = `views/${warehouse}/${name}.yml`;
    // `saved: ""` means the file is not in the draft yet, so it reads as unsaved at once.
    setBuffer((prev) => ({ ...prev, [path]: { saved: "", text: newView(name), origin: null } }));
    unlock(path);
    focus(path);
    setReviewing(null);
  };

  const createGrounding = (kind: GroundingKind) => {
    const stem = kind === "certified_queries" ? "new-query" : `new-${kind.slice(0, -1)}`;
    let name = stem;
    for (let n = 2; files.includes(`grounding/${kind}/${name}.md`) || buffer[`grounding/${kind}/${name}.md`]; n += 1) {
      name = `${stem}${n}`;
    }
    const path = `grounding/${kind}/${name}.md`;
    setBuffer((prev) => ({ ...prev, [path]: { saved: "", text: newGrounding(kind, name), origin: null } }));
    unlock(path);
    focus(path);
    setReviewing(null);
  };

  /** Write everything typed into the ref's draft. Compiles nothing and saves nothing: Ctrl-S,
   *  and the first half of Validate and Save, so neither acts on a draft missing what is on
   *  screen. */
  const write = async () => {
    if (!unsaved.size) return;
    for (const path of unsaved) {
      const entry = buffer[path];
      if (entry.text === null) await api.deleteFile(path, on);
      else await api.saveFile(path, on, entry.text);
    }
    setBuffer((prev) => {
      const next = { ...prev };
      for (const path of unsaved) {
        const entry = next[path];
        if (entry.text === null) delete next[path];
        else next[path] = { ...entry, saved: entry.text };
      }
      return next;
    });
    // The last verdict was about a draft that has since moved.
    setCheck(null);
    setListing(await api.modelFiles(on));
    const gone = [...unsaved].filter((path) => buffer[path].text === null);
    if (gone.length) {
      setOrder((prev) => prev.filter((path) => !gone.includes(path)));
      if (gone.includes(openPath)) setOpenPath("");
    }
  };

  /** Validate: would Cube accept the draft as it stands, and what would it newly break? */
  const validate = () =>
    void guard("validate", async () => {
      await write();
      const result = await api.checkChanges(on);
      setCheck(result);
      // Failures are rendered once, by `Problems`.
      if (!result.ok || result.impact?.broken.length) return;
      setNote({ tone: "ok", lines: ["Cube compiled it. Nothing is deployed yet.", ...result.warnings] });
    });

  /** Deploy: the whole draft as the ref's next revision, served from the next query. */
  const deploy = (force = false) =>
    void guard("deploy", async () => {
      await write();
      const result = await api.deployRef(on, force);
      if (!result.deployed) {
        // Rejected or breaking: `Problems` says why, and a breaking deploy offers the override.
        setCheck(result);
        return;
      }
      setCheck(null);
      // The whole draft is what the ref serves now, so nothing on screen is a change any more.
      setBuffer((prev) =>
        Object.fromEntries(
          Object.entries(prev).map(([path, entry]) => [path, { ...entry, origin: entry.saved }]),
        ),
      );
      setNote({
        tone: "ok",
        lines: [
          `Deployed ${label} — revision ${result.rev}. Cube is serving it within seconds.`,
          ...result.warnings,
        ],
      });
      await loadRefs();
      await loadRef(on);
      onChanged();
    });

  /** Put the whole draft back to what is saved now. The way out of a stale draft. */
  const discardAll = () =>
    void guard("discard", async () => {
      setListing(await api.discardDraft(on));
      setBuffer({});
      setOrder([]);
      setOpenPath("");
      setReviewing(null);
      setCheck(null);
      await loadRefs();
      await loadRef(on);
    });

  const moveTo = (ref: string) => {
    setOn(ref);
    setBuffer({});
    setOrder([]);
    setOpenPath("");
    setReviewing(null);
    setReviewed(new Set());
    setUnlocked(new Set());
    setCheck(null);
    setNote(null);
  };

  const switchTo = (ref: string) => {
    // Separate from `moveTo`: leaving a deleted ref has nothing to ask about.
    if (unsaved.size) {
      const edits = unsaved.size === 1 ? "1 edit not yet written" : `${unsaved.size} edits not yet written`;
      setDiscarding({ what: `${edits} on ${label}`, then: () => moveTo(ref) });
      return;
    }
    moveTo(ref);
  };

  /** The ref shown went away under us: re-read the list and show the default. */
  async function recover() {
    const found = await api.refs().catch(() => null);
    if (!found) return;
    setRefs(found);
    if (!found.refs.some((r) => r.name === on)) moveTo(found.default);
  }

  const remove = (ref: string) =>
    void guard("delete-ref", async () => {
      await api.deleteRef(ref, true);
      const found = await loadRefs();
      if (ref === on) moveTo(found.default);
      setNote({ tone: "ok", lines: [`Ref ${ref} deleted.`] });
    });

  const current = openPath ? buffer[openPath] : undefined;

  return (
    <Kit>
      <div className="editor">
        <PageHeader
          title="Model"
          // The chosen ref's own counts once its model is read, so the header and the picker
          // beside the title never describe two refs.
          meta={model?.counts ? countsNote(model.counts) : meta}
          status={
            <span className="model-ref">
              <RefPicker
                refs={refs}
                on={on}
                busy={Boolean(busy)}
                onSwitch={switchTo}
                onCreate={() => setNaming(true)}
                onDelete={setDeleting}
                onMakeDefault={setDefaulting}
                onRejected={setRejected}
              />
              <Info label="About the model">
                Everything the agent brings to a question, and where you change it. These files are
                the model the ref you are on serves; anything you change shows against what it
                serves, line by line, until you deploy. Ctrl-S keeps your edits in this machine's
                draft; Deploy compiles the whole draft and the ref serves it within seconds. Every
                ref is a whole copy of the model; each chat, dashboard and Agent stays on the ref
                it was made on, and the default is what a new one starts on.
              </Info>
            </span>
          }
          actions={
            <>
              {editable && (
                <>
                  <Button disabled={Boolean(busy) || !on} onClick={validate}>
                    {busy === "validate" ? "Compiling…" : "Validate"}
                  </Button>
                  {breaking ? (
                    <Button variant="danger" disabled={Boolean(busy)} onClick={() => deploy(true)}>
                      {busy === "deploy" ? "Deploying…" : `Deploy anyway, breaking ${breaking}`}
                    </Button>
                  ) : (
                    <Button
                      variant="primary"
                      disabled={Boolean(busy) || pending === 0 || Boolean(listing?.stale)}
                      title={
                        listing?.stale
                          ? `${label} was deployed elsewhere since you opened it`
                          : pending === 0
                            ? "Nothing to deploy"
                            : `Compile and deploy to ${label}`
                      }
                      onClick={() => (madeOn ? setWarning(true) : deploy())}
                    >
                      {busy === "deploy" ? "Deploying…" : `Deploy${pending ? ` ${pending}` : ""}`}
                    </Button>
                  )}
                </>
              )}
              {editable && (
                <IconButton
                  className="chat-toggle"
                  name="panel-right"
                  label={chatOpen ? "Hide the chat" : "Show the chat"}
                  aria-pressed={chatOpen}
                  onClick={() => setChatOpen(!chatOpen)}
                />
              )}
            </>
          }
        />

        {listing?.stale && (
          <div className="editor-note bad">
            <p>
              {label} was deployed elsewhere after you opened it — by someone else, or by a build.
              Deploying now would overwrite that, so Deploy is off. Your edits are still here: copy
              what you need, then discard the draft to take the deployed version.
            </p>
            <p>
              <Button size="sm" disabled={Boolean(busy)} onClick={() =>
                setDiscarding({ what: `every change in the draft of ${label}`, then: discardAll })
              }>
                Discard draft
              </Button>
            </p>
          </div>
        )}

        {info && info.stray.length > 0 && (
          <div className="editor-note warn">
            <p>
              {info.stray.length === 1 ? "One file" : `${info.stray.length} files`} on {label} {info.stray.length === 1 ? "is" : "are"}{" "}
              outside every warehouse's folder, and Cube still compiles{" "}
              {info.stray.length === 1 ? "it" : "them"}: {info.stray.join(", ")}. Each model file
              belongs at <code>cubes/&lt;key&gt;/</code> or <code>views/&lt;key&gt;/</code>; delete
              these, or move what they define into a warehouse's folder.
            </p>
          </div>
        )}

        {note && (
          <div className={`editor-note ${note.tone}`}>
            {note.lines.map((line, i) => (
              <p key={i}>{line}</p>
            ))}
          </div>
        )}

        {model && model.unloaded.length > 0 && (
          <p className="editor-notice">
            In the model but not being served:{" "}
            {model.unloaded.map((f) => (
              <Button key={f} variant="link" onClick={() => open(f)}>
                {f}
              </Button>
            ))}{" "}
            — usually a file Cube could not compile. Validate says why.
          </p>
        )}

        {/* Pane sizes persist per pane; `contentPadding="0"` because both bring their own. */}
        <Layout doNotOverflow hasTransition className="editor-panes">
            <Layout.Panel
              side="left"
              isResizable
              defaultSize={220}
              minSize={170}
              maxSize={420}
              contentPadding="0"
              sizeStorageKey="praxis.editor.tree"
            >
              <div className="pane-left">
                <Changes
                  unsaved={unsaved}
                  dirty={dirty}
                  open={openPath}
                  busy={Boolean(busy)}
                  onOpen={open}
                  onRevert={revert}
                  onDiscard={discard}
                />
                <FileTree
                  files={files
                    .concat(Object.keys(buffer).filter((path) => !files.includes(path)))}
                  open={openPath}
                  unsaved={unsaved}
                  dirty={dirty}
                  onOpen={open}
                  warehouses={warehouses}
                  onNew={create}
                  onNewGrounding={createGrounding}
                  editable={editable}
                />
              </div>
            </Layout.Panel>

            <div className="editor-file">
              {/* Tab panels stay empty: one CodeMirror below is reconfigured per file, not one
                  per tab. The mark is the tree's, so a dot means the same in both. */}
              {order.length > 0 && (
                /* Wrapped: a tasty component does not put `className` on its DOM node. */
                <div className="editor-filetabs">
                  <Tabs
                    type="file"
                    size="small"
                    label="Open files"
                    activeKey={openPath}
                    onChange={(key) => open(String(key))}
                    onDelete={(key) => close(String(key))}
                    isReorderable
                    keyOrder={order}
                    onReorder={setOrder}
                    showTabPicker="auto"
                  >
                    {order.map((path) => (
                      <Tab
                        key={path}
                        id={path}
                        tooltip={path}
                        title={
                          <span className="filetab">
                            <span
                              className={`tree-mark ${
                                unsaved.has(path) ? "dirty" : dirty.has(path) ? "staged" : ""
                              }`}
                              aria-hidden
                            />
                            {path.slice(path.indexOf("/") + 1)}
                          </span>
                        }
                      />
                    ))}
                  </Tabs>
                </div>
              )}

              {!openPath || !current ? (
                <Empty tight>Pick a file, or ask the assistant on the right for a change.</Empty>
              ) : (
                <>
                  {(editable || reviewing !== null) && (
                    <div className="editor-actions">
                      {reviewing !== null && (
                        <span className="editor-dirty">
                          reviewing a proposal — accept or reject each change
                        </span>
                      )}
                      <span className="editor-spacer" />
                      {editable && current.text !== null && (
                        <Button
                          onClick={() =>
                            setBuffer((prev) => ({
                              ...prev,
                              [openPath]: { ...prev[openPath], text: null },
                            }))
                          }
                          disabled={Boolean(busy)}
                          variant="subtle"
                          size="sm"
                        >
                          <Icon name="trash" /> Delete file
                        </Button>
                      )}
                    </div>
                  )}

                  {current.text === null ? (
                    <p className="editor-blank banner warn">
                      <code>{openPath}</code> will be deleted when you deploy. Revert to keep it.
                    </p>
                  ) : (
                    <Suspense fallback={<p className="muted editor-blank">Loading the editor…</p>}>
                      <CodeEditor
                        path={openPath}
                        value={current.text}
                        original={reviewing}
                        served={current.origin}
                        readOnly={!editable}
                        onChange={edit}
                        onReviewed={() => setReviewing(null)}
                        onSave={() => {
                          if (unsaved.size && !busy) void guard("write", write);
                        }}
                        onLockedEdit={
                          unlocked.has(openPath)
                            ? undefined
                            : (apply) =>
                                // The first held key opens the question; the rest go to it.
                                setStarting((prev) => prev ?? { path: openPath, apply })
                        }
                      />
                    </Suspense>
                  )}
                </>
              )}

              {check && <Problems check={check} />}
            </div>

            {editable && on && (
              <Layout.Panel
                side="right"
                isResizable
                defaultSize={320}
                minSize={260}
                maxSize={560}
                contentPadding="0"
                sizeStorageKey="praxis.editor.chat"
                isOpen={chatOpen}
                onOpenChange={setChatOpen}
              >
                <EditorChat
                  modelRef={on}
                  textOf={(path) => buffer[path]?.text ?? ""}
                  reviewed={reviewed}
                  onReview={review}
                />
              </Layout.Panel>
            )}
          </Layout>

        {warning && info && (
          <Ask
            title={`Deploy to ${label}?`}
            confirmLabel="Deploy"
            primary
            onCancel={() => setWarning(false)}
            onConfirm={() => {
              setWarning(false);
              deploy();
            }}
          >
            <p>
              These were made on {label} and read its model from the next query. Validate first if
              you are not sure they still work.
            </p>
            <MadeOn uses={info.uses} />
          </Ask>
        )}

        {starting && (
          <Ask
            title="Start editing this file?"
            confirmLabel="Start editing"
            primary
            onCancel={() => setStarting(null)}
            onConfirm={() => {
              const { path, apply } = starting;
              setStarting(null);
              unlock(path);
              apply();
            }}
          >
            <p>
              <code>{starting.path}</code> is what {label} serves. Edits show against it and stay
              on this machine until you deploy.
            </p>
          </Ask>
        )}

        {discarding && (
          <Ask
            title="Discard changes?"
            confirmLabel="Discard"
            onCancel={() => setDiscarding(null)}
            onConfirm={() => {
              const { then } = discarding;
              setDiscarding(null);
              then();
            }}
          >
            <p>This drops {discarding.what}. Nothing that is saved changes.</p>
          </Ask>
        )}

        {naming && refs && (
          <NewRefDialog
            refs={refs}
            from={on}
            onCancel={() => setNaming(false)}
            onCreate={async (body) => {
              setRefs(await api.createRef(body));
              setNaming(false);
              switchTo(body.name);
            }}
          />
        )}

        {defaulting && refs && (
          <DefaultSheet
            target={refs.refs.find((r) => r.name === defaulting) ?? info!}
            current={refs.refs.find((r) => r.default)}
            onCancel={() => setDefaulting("")}
            onMoved={(move) => {
              setDefaulting("");
              const moved = refs.refs.find((r) => r.name === move.default);
              setNote({ tone: "ok", lines: [`${labelOf(moved, move.default)} is the default now.`] });
              void loadRefs();
              onChanged();
            }}
          />
        )}

        {deleting && refs && (
          <DeleteRefSheet
            target={refs.refs.find((r) => r.name === deleting)!}
            onCancel={() => setDeleting("")}
            onConfirm={() => {
              const ref = deleting;
              setDeleting("");
              remove(ref);
            }}
          />
        )}

        {rejected && <RejectedSheet name={rejected} onClose={() => setRejected("")} />}
      </div>
    </Kit>
  );
}
