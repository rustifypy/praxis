import { useCallback, useEffect, useImperativeHandle, useRef, useState } from "react";
import type { Ref } from "react";

import * as api from "../api";
import type { Upload } from "../api";
import { duration, useElapsed } from "../hooks";
import { Button } from "./Button";
import { Icon } from "./Icon";

export interface ComposerHandle {
  fill: (text: string) => void;
}

/** Files upload on drop, not on Send, so an unreadable CSV shows on its chip before a turn
 *  is spent on it. */
export function Composer({
  chatId,
  ensure,
  attach,
  busy,
  disabled,
  placeholder,
  startedAt,
  status,
  onSend,
  onStop,
  ref,
}: {
  chatId: string | null;
  ensure?: () => Promise<string>;
  /** Whether files can be attached. Off, no drop target is installed either. */
  attach: boolean;
  busy: boolean;
  disabled: boolean;
  placeholder: string;
  startedAt?: number;
  status: string;
  onSend: (question: string, files: string[]) => void;
  onStop: () => void;
  ref?: Ref<ComposerHandle>;
}) {
  const [value, setValue] = useState("");
  const [attached, setAttached] = useState<Upload[]>([]);
  const [sending, setSending] = useState<string[]>([]);
  const [failed, setFailed] = useState("");
  const [over, setOver] = useState(false);
  const box = useRef<HTMLTextAreaElement>(null);
  const picker = useRef<HTMLInputElement>(null);
  const elapsed = useElapsed(startedAt, busy);

  useImperativeHandle(ref, () => ({
    fill: (text: string) => {
      setValue(text);
      box.current?.focus({ preventScroll: true });
    },
  }));

  // Another chat's files are not this one's. A chat being made for a dropped file is the same
  // conversation, so the move from no chat to one keeps them.
  const was = useRef(chatId);
  useEffect(() => {
    if (was.current !== null) {
      setAttached([]);
      setSending([]);
      setFailed("");
    }
    was.current = chatId;
  }, [chatId]);

  useEffect(() => {
    const el = box.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 200)}px`;
  }, [value]);

  // `preventScroll`: a docked chat mounts parked off-screen and slides in, and a plain focus
  // makes the browser scroll the overflow-hidden layout sideways to reach it, so the whole page
  // sweeps across instead of the chat sliding in.
  useEffect(() => {
    if (!busy && !disabled) box.current?.focus({ preventScroll: true });
  }, [busy, disabled]);

  const take = useCallback(
    async (files: FileList | null) => {
      if (!files?.length) return;
      setFailed("");
      let id = chatId;
      for (const file of Array.from(files)) {
        setSending((prev) => [...prev, file.name]);
        try {
          id ??= (await ensure?.()) ?? null;
          if (!id) throw new Error("There is no chat to attach this to.");
          const upload = await api.uploadFile(id, file);
          setAttached((prev) => [...prev, upload]);
        } catch (err) {
          setFailed(String(err instanceof Error ? err.message : err));
        } finally {
          setSending((prev) => prev.filter((name) => name !== file.name));
        }
      }
    },
    [chatId, ensure],
  );

  // On the window: a file dropped elsewhere would be navigated to, losing the turn in flight.
  useEffect(() => {
    if (!attach) return;
    const dragging = (e: DragEvent) => Array.from(e.dataTransfer?.types ?? []).includes("Files");
    const over = (e: DragEvent) => {
      if (!dragging(e)) return;
      e.preventDefault();
      setOver(true);
    };
    // relatedTarget is null only when the pointer has left the window itself.
    const leave = (e: DragEvent) => e.relatedTarget === null && setOver(false);
    const drop = (e: DragEvent) => {
      e.preventDefault();
      setOver(false);
      if (dragging(e)) void take(e.dataTransfer?.files ?? null);
    };
    window.addEventListener("dragover", over);
    window.addEventListener("dragleave", leave);
    window.addEventListener("drop", drop);
    return () => {
      window.removeEventListener("dragover", over);
      window.removeEventListener("dragleave", leave);
      window.removeEventListener("drop", drop);
    };
  }, [take, attach]);

  const submit = () => {
    const question = value.trim();
    if (!question || busy) return;
    setValue("");
    onSend(
      question,
      attached.map((f) => f.path),
    );
    setAttached([]);
  };

  return (
    <div className="composer-wrap">
      <div className={`status ${busy ? "on" : ""}`}>
        <span className="status-dot" />
        {status}
        <span className="status-time">{duration(elapsed)}</span>
      </div>

      {failed && <p className="composer-failed">{failed}</p>}

      <div className={`composer ${busy ? "busy" : ""} ${over ? "over" : ""}`}>
        {(attached.length > 0 || sending.length > 0) && (
          <div className="attached">
            {attached.map((file) => (
              <span key={file.path} className="attach" title={file.note || undefined}>
                <span className="attach-name">{file.path.replace(/^uploads\//, "")}</span>
                <span className="attach-meta">
                  {file.rows
                    ? `${file.rows.toLocaleString()} × ${file.columns}`
                    : file.note
                      ? "no shape read"
                      : `${Math.max(1, Math.round(file.bytes / 1024))} kB`}
                </span>
                <button
                  className="attach-drop"
                  title="Remove this file"
                  onClick={() => {
                    setAttached((prev) => prev.filter((f) => f.path !== file.path));
                    void api.deleteChatFile(chatId!, file.path).catch(() => {});
                  }}
                >
                  <Icon name="close" size={11} />
                </button>
              </span>
            ))}
            {sending.map((name) => (
              <span key={name} className="attach pending">
                <span className="attach-name">{name}</span>
                <span className="attach-meta">reading…</span>
              </span>
            ))}
          </div>
        )}

        <textarea
          ref={box}
          rows={1}
          value={value}
          disabled={disabled}
          placeholder={placeholder}
          onChange={(e) => setValue(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              submit();
            }
          }}
        />

        {attach && (
          <>
        <input
          ref={picker}
          className="composer-picker"
          type="file"
          multiple
          onChange={(e) => {
            void take(e.target.files);
            e.target.value = "";
          }}
        />
        <Button
          className="attach-add"
          disabled={disabled || busy}
          title="Attach a file"
          aria-label="Attach a file"
          onClick={() => picker.current?.click()}
        >
          <Icon name="plus" />
        </Button>
          </>
        )}

        {busy ? (
          <Button variant="danger" className="stop" onClick={onStop} title="Stop the agent">
            <Icon name="stop" size={12} /> Stop
          </Button>
        ) : (
          <Button variant="primary" className="send" onClick={submit} disabled={disabled || !value.trim()}>
            Send
          </Button>
        )}
      </div>

      {!disabled && (
        <p className="composer-hint">
          <kbd>Enter</kbd> sends, <kbd>Shift</kbd>+<kbd>Enter</kbd> starts a new line.
          {attach && " Drop a file anywhere to attach it."}
        </p>
      )}
    </div>
  );
}
