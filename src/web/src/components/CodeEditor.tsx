import { HighlightStyle, syntaxHighlighting } from "@codemirror/language";
import { getChunks, unifiedMergeView } from "@codemirror/merge";
import { EditorState, Transaction, type TransactionSpec } from "@codemirror/state";
import { yaml } from "@codemirror/lang-yaml";
import { tags } from "@lezer/highlight";
import { EditorView, basicSetup } from "codemirror";
import { useEffect, useRef } from "react";

/**
 * One CodeMirror instance, editing a file or reviewing a proposal. Both are `unifiedMergeView`
 * over the same document, so undoing, accepting or rejecting a chunk is just an edit through
 * `onChange`. Editing diffs against what the ref serves, with only Undo on a chunk; review diffs
 * against the draft before the proposal, with accept and reject.
 */
export default function CodeEditor({
  path,
  value,
  original,
  served,
  readOnly,
  onChange,
  onReviewed,
  onSave,
  onLockedEdit,
}: {
  /** Changing it rebuilds the view, so undo history doesn't carry across files. */
  path: string;
  value: string;
  /** The text a proposal is reviewed against. Null is editing. */
  original: string | null;
  /** What the ref serves, which an edit shows against; null for a file nothing serves yet,
   *  whose every line is a change. Absent where nothing is served, as for an Agent's files. */
  served?: string | null;
  readOnly: boolean;
  onChange: (text: string) => void;
  onReviewed: () => void;
  /** Cmd/Ctrl+S. Absent, the key does nothing here rather than opening the browser's save page. */
  onSave?: () => void;
  /** Present while the file is locked: a typed change is held back and handed here, with what
   *  applies it once the person says to start editing, so the first keystroke is not lost. */
  onLockedEdit?: (apply: () => void) => void;
}) {
  const host = useRef<HTMLDivElement>(null);
  const view = useRef<EditorView | null>(null);
  // CodeMirror's callbacks are created once and would otherwise close over stale props.
  const latest = useRef({ onChange, onReviewed, onLockedEdit });
  latest.current = { onChange, onReviewed, onLockedEdit };

  // `value` is deliberately not a dependency: rebuilding on each keystroke loses the cursor.
  useEffect(() => {
    if (!host.current) return;

    const state = EditorState.create({
      doc: value,
      extensions: [
        basicSetup,
        ...(path.endsWith(".yml") ? [yaml()] : []),
        syntaxHighlighting(HIGHLIGHT),
        THEME,
        EditorView.editable.of(!readOnly),
        EditorState.readOnly.of(readOnly),
        // Only a person's own edits carry a user event; an outside change (chat, revert, ref
        // switch) and the held edit applied later carry none, so they pass a locked file.
        EditorState.transactionFilter.of((tr) => {
          const locked = latest.current.onLockedEdit;
          if (!locked || !tr.docChanged || !tr.annotation(Transaction.userEvent)) return tr;
          const held: TransactionSpec = { changes: tr.changes, selection: tr.selection };
          // Deferred: dispatching from inside a filter would nest one update in another.
          queueMicrotask(() =>
            locked(() => {
              view.current?.dispatch(held);
              view.current?.focus();
            }),
          );
          return [];
        }),
        original !== null
          ? unifiedMergeView({ original, mergeControls: true, gutter: true })
          : served !== undefined
            ? unifiedMergeView({ original: served ?? "", mergeControls: undoOnly, gutter: true })
            : [],
        EditorView.updateListener.of((update) => {
          if (!update.docChanged) return;
          latest.current.onChange(update.state.doc.toString());
          // Accepting the last chunk ends the review.
          if (original !== null && getChunks(update.state)?.chunks.length === 0) {
            latest.current.onReviewed();
          }
        }),
      ],
    });

    view.current = new EditorView({ state, parent: host.current });
    return () => {
      view.current?.destroy();
      view.current = null;
    };
  }, [path, original, served, readOnly]);

  // An outside change (chat, revert, ref switch). Compared first: re-dispatching the same
  // text would reset the selection.
  useEffect(() => {
    const editor = view.current;
    if (!editor || editor.state.doc.toString() === value) return;
    editor.dispatch({
      changes: { from: 0, to: editor.state.doc.length, insert: value },
    });
  }, [value]);

  return (
    <div
      className="cm-host"
      ref={host}
      // On the host rather than as a CodeMirror keymap, which would need `@codemirror/view` as a
      // dependency of its own; the key bubbles here from the editor's content either way.
      onKeyDown={(event) => {
        if (!(event.metaKey || event.ctrlKey) || event.key.toLowerCase() !== "s") return;
        event.preventDefault();
        onSave?.();
      }}
    />
  );
}

/** A chunk against what is served is undone or kept by typing on; accepting it would only hide
 *  a change that is still not deployed, so that control is not drawn. */
function undoOnly(type: "accept" | "reject", action: (e: MouseEvent) => void): HTMLElement {
  const button = document.createElement("button");
  if (type === "accept") {
    button.hidden = true;
    return button;
  }
  button.textContent = "Undo";
  button.title = "Put back what the ref serves";
  button.onmousedown = action;
  return button;
}

/** Syntax colours from the app's own tokens, so the editor follows the theme. */
const HIGHLIGHT = HighlightStyle.define([
  { tag: tags.keyword, color: "var(--accent)" },
  // A YAML key.
  { tag: tags.definition(tags.propertyName), color: "var(--accent)", fontWeight: "600" },
  { tag: tags.propertyName, color: "var(--accent)" },
  { tag: tags.string, color: "var(--ok)" },
  { tag: tags.number, color: "var(--ok)" },
  { tag: tags.bool, color: "var(--warn)" },
  { tag: tags.null, color: "var(--warn)" },
  { tag: tags.comment, color: "var(--faint)", fontStyle: "italic" },
  { tag: tags.meta, color: "var(--muted)" },
  { tag: tags.invalid, color: "var(--bad)" },
]);

/** `height: 100%` with a scrolling scroller; otherwise CodeMirror grows without bound. */
const THEME = EditorView.theme({
  "&": {
    height: "100%",
    fontSize: "13px",
    backgroundColor: "var(--raised)",
    color: "var(--ink)",
  },
  ".cm-scroller": { overflow: "auto", fontFamily: "var(--mono)", lineHeight: "1.55" },
  ".cm-gutters": {
    backgroundColor: "var(--panel)",
    color: "var(--faint)",
    border: "none",
    borderRight: "1px solid var(--line)",
  },
  ".cm-activeLine": { backgroundColor: "var(--accent-soft)" },
  ".cm-activeLineGutter": { backgroundColor: "var(--accent-soft)" },
  ".cm-selectionBackground, ::selection": { backgroundColor: "var(--accent-soft)" },
  ".cm-cursor": { borderLeftColor: "var(--ink)" },
  // Merge view decorations, in the app's bad/ok colours.
  ".cm-deletedChunk": { backgroundColor: "rgba(179, 64, 47, 0.13)" },
  ".cm-changedLine": { backgroundColor: "rgba(47, 125, 79, 0.13)" },
  ".cm-changedText": { backgroundColor: "rgba(47, 125, 79, 0.22)" },
  ".cm-deletedChunk .cm-deletedText": { backgroundColor: "rgba(179, 64, 47, 0.22)" },
  ".cm-chunkButtons button": {
    font: "inherit",
    fontSize: "11px",
    cursor: "pointer",
    border: "1px solid var(--line)",
    borderRadius: "4px",
    padding: "0 6px",
    margin: "0 2px",
    background: "var(--raised)",
    color: "var(--ink)",
  },
});
