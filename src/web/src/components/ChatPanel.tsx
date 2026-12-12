import { useCallback, useEffect, useImperativeHandle, useRef, useState } from "react";
import type { ReactNode, Ref } from "react";

import { applyEvent } from "../events";
import type { AgentEvent, Item } from "../types";

import { Button, IconButton } from "./Button";
import { Composer } from "./Composer";
import type { ComposerHandle } from "./Composer";
import { Transcript } from "./Transcript";

/** One suggested question. `label` and `meta` let a suggestion be shorter than what it asks. */
export interface Suggestion {
  question: string;
  label?: string;
  meta?: string;
  hint?: string;
}

/** What the agent is doing right now, read off the tail of the transcript. */
function statusOf(items: Item[], busy: boolean): string {
  if (!busy) return "";
  const last = items[items.length - 1];
  if (last?.kind === "tool" && !last.end) return last.label || last.tool;
  if (last?.kind === "thinking" && last.live) return "Thinking";
  if (last?.kind === "answer" && last.live) return "Writing the answer";
  return "Working";
}

/**
 * One chat's turns: the stream, the stop and what a failure looks like, the same for every chat.
 * `stream` is where a chat differs — which route it posts to, and whether it makes its chat first.
 * A failure lands in the transcript as an error row, which is where the retry button lives.
 */
export function useTurn({
  stream,
  stop: stopRemote,
  onDone,
}: {
  stream: (question: string, files: string[], signal: AbortSignal) => AsyncIterable<AgentEvent>;
  stop: () => Promise<unknown>;
  onDone?: () => void;
}) {
  const [items, setItems] = useState<Item[]>([]);
  const [busy, setBusy] = useState(false);
  const [startedAt, setStartedAt] = useState<number | undefined>();
  const abort = useRef<AbortController | null>(null);

  const send = async (question: string, files: string[] = []) => {
    if (busy) return;
    const controller = new AbortController();
    abort.current = controller;
    setBusy(true);
    setStartedAt(Date.now());
    try {
      for await (const event of stream(question, files, controller.signal)) {
        setItems((prev) => applyEvent(prev, event));
      }
    } catch (err) {
      // An aborted fetch is the stop button working, not a failure.
      if (!controller.signal.aborted) {
        setItems((prev) => [
          ...prev,
          { kind: "error", message: err instanceof Error ? err.message : String(err) },
        ]);
      }
    } finally {
      setBusy(false);
      setStartedAt(undefined);
      abort.current = null;
      onDone?.();
    }
  };

  const stop = async () => {
    await stopRemote().catch(() => {});
    abort.current?.abort();
    setBusy(false);
  };

  /** Drop whatever is streaming, for a chat being switched away from. */
  const reset = useCallback((next: Item[] = []) => {
    abort.current?.abort();
    setBusy(false);
    setItems(next);
  }, []);

  return { items, busy, startedAt, send, stop, reset };
}

/**
 * Every chat on screen: Chat's own page, the model editor's assistant and the agent's. The
 * scroller, the empty state, the transcript and the composer are the same in all three; what may
 * differ is passed in — the suggestions, whether files can be attached, and the header a docked
 * panel carries.
 *
 * `docked` is the narrow form beside an editor or a canvas.
 */
export function ChatPanel({
  turn,
  chatId,
  ensure,
  disabled = false,
  attach = false,
  placeholder,
  docked = false,
  title,
  intro,
  suggestions,
  scope,
  onNew,
  onFold,
  proposals,
  onPick,
  ref,
}: {
  turn: ReturnType<typeof useTurn>;
  chatId: string | null;
  /** Makes the chat when a file arrives before it exists; a question makes it in `stream`. */
  ensure?: () => Promise<string>;
  disabled?: boolean;
  /** Files can be dropped on it. Only where a turn can use one: the sandbox is per chat. */
  attach?: boolean;
  placeholder: string;
  docked?: boolean;
  title?: string;
  intro: ReactNode;
  suggestions: Suggestion[];
  /** What this chat can change, shown in a docked panel's header. */
  scope?: string;
  /** Start over. A docked chat keeps no history, so this is its only way back to empty. */
  onNew?: () => void;
  /** Folds a docked chat away; it stays mounted, so an answer in progress carries on. */
  onFold?: () => void;
  proposals?: Parameters<typeof Transcript>[0]["proposals"];
  /** What picking a suggestion does; it fills the composer unless the chat must be made first. */
  onPick?: (question: string) => void;
  ref?: Ref<ComposerHandle>;
}) {
  const { items, busy, startedAt, send, stop } = turn;
  const scroller = useRef<HTMLDivElement>(null);
  const composer = useRef<ComposerHandle>(null);
  useImperativeHandle(ref, () => ({ fill: (text) => composer.current?.fill(text) }));
  // A ref so scrolling doesn't re-render the transcript; `tailing` mirrors it for drawing.
  const pinned = useRef(true);
  const [tailing, setTailing] = useState(true);

  const follow = useCallback(() => {
    pinned.current = true;
    setTailing(true);
    const el = scroller.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, []);

  // A different chat opens at its end.
  useEffect(follow, [chatId, follow]);

  // Not scrollIntoView: a smooth scroll retriggered on every token judders.
  useEffect(() => {
    const el = scroller.current;
    if (el && pinned.current) el.scrollTop = el.scrollHeight;
  }, [items]);

  const ask = (question: string, files: string[]) => {
    follow();
    void send(question, files);
  };

  return (
    <div className={docked ? "chat-panel docked" : "chat-panel"}>
      {docked && (
        <div className="chat-panel-head">
          {scope && (
            <span className="chat-scope" title="What this assistant can change">
              {scope}
            </span>
          )}
          <span className="chat-panel-actions">
            {onNew && items.length > 0 && (
              <Button size="sm" onClick={onNew} disabled={busy}>
                New chat
              </Button>
            )}
            {onFold && (
              <IconButton name="chevron-right" size="sm" label="Hide the chat" onClick={onFold} />
            )}
          </span>
        </div>
      )}

      <div
        className="transcript"
        ref={scroller}
        onScroll={(e) => {
          const el = e.currentTarget;
          const near = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
          if (near !== pinned.current) {
            pinned.current = near;
            setTailing(near);
          }
        }}
      >
        {items.length === 0 && (
          <div className="welcome">
            {title && <h1>{title}</h1>}
            <p>{intro}</p>
            {suggestions.length > 0 && (
              <div className="suggestions">
                {suggestions.map((s, i) => (
                  <button
                    key={s.question}
                    className="suggestion"
                    style={{ animationDelay: `${80 * i}ms` }}
                    title={s.hint}
                    onClick={() =>
                      onPick ? onPick(s.question) : composer.current?.fill(s.question)
                    }
                  >
                    <span className="suggestion-name">{s.label ?? s.question}</span>
                    {s.meta && <span className="suggestion-meta">{s.meta}</span>}
                  </button>
                ))}
              </div>
            )}
          </div>
        )}

        <Transcript
          items={items}
          chatId={chatId ?? ""}
          proposals={proposals}
          onRetry={
            busy
              ? undefined
              : () => {
                  const asked = items.findLast((item) => item.kind === "user");
                  if (asked?.kind === "user") ask(asked.text, asked.files);
                }
          }
        />
      </div>

      {!tailing && items.length > 0 && (
        <Button className="jump" onClick={follow}>
          ↓ {busy ? "Jump to what it is writing" : "Jump to the end"}
        </Button>
      )}

      <Composer
        ref={composer}
        chatId={chatId}
        ensure={ensure}
        attach={attach}
        busy={busy}
        disabled={disabled}
        placeholder={placeholder}
        startedAt={startedAt}
        status={statusOf(items, busy)}
        onSend={ask}
        onStop={() => void stop()}
      />
    </div>
  );
}
