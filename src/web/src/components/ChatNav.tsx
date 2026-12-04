import { useEffect, useMemo, useRef, useState } from "react";

import { ago, dayGroup } from "../hooks";
import type { Chat } from "../types";
import { Button, IconButton } from "./Button";
import { Empty } from "./Empty";

/** Renames and deletes in place rather than through `window.prompt`/`confirm`. */
function Row({
  chat,
  active,
  onSelect,
  onRename,
  onDelete,
}: {
  chat: Chat;
  active: boolean;
  onSelect: () => void;
  onRename: (title: string) => void;
  onDelete: () => void;
}) {
  const [editing, setEditing] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [draft, setDraft] = useState(chat.title);
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (editing) input.current?.select();
  }, [editing]);

  // A stray click elsewhere should abandon a delete, not leave it armed.
  useEffect(() => {
    if (!confirming) return;
    const cancel = () => setConfirming(false);
    window.addEventListener("click", cancel);
    return () => window.removeEventListener("click", cancel);
  }, [confirming]);

  const commit = () => {
    const title = draft.trim();
    if (title && title !== chat.title) onRename(title);
    else setDraft(chat.title);
    setEditing(false);
  };

  if (editing) {
    return (
      <div className="chat-row editing">
        <input
          ref={input}
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onBlur={commit}
          onKeyDown={(e) => {
            if (e.key === "Enter") commit();
            if (e.key === "Escape") {
              setDraft(chat.title);
              setEditing(false);
            }
          }}
        />
      </div>
    );
  }

  return (
    <div
      className={`chat-row ${active ? "active" : ""} ${confirming ? "confirming" : ""}`}
      onClick={onSelect}
      onDoubleClick={() => setEditing(true)}
    >
      <span className="chat-text">
        <span className="chat-title">{chat.title}</span>
        <span className="chat-when">{ago(chat.updated_at)}</span>
      </span>

      {confirming ? (
        <span className="chat-actions open">
          <Button
            variant="danger"
            size="sm"
            onClick={(e) => {
              e.stopPropagation();
              onDelete();
            }}
          >
            Delete
          </Button>
        </span>
      ) : (
        <span className="chat-actions">
          <IconButton
            name="edit"
            label="Rename"
            size="sm"
            onClick={(e) => {
              e.stopPropagation();
              setEditing(true);
            }}
          />
          <IconButton
            name="trash"
            label="Delete"
            size="sm"
            variant="danger"
            onClick={(e) => {
              e.stopPropagation();
              setConfirming(true);
            }}
          />
        </span>
      )}
    </div>
  );
}

export function ChatNav({
  chats,
  activeId,
  onSelect,
  onCreate,
  onRename,
  onDelete,
}: {
  chats: Chat[];
  activeId: string | null;
  onSelect: (id: string) => void;
  onCreate: () => void;
  onRename: (id: string, title: string) => void;
  onDelete: (id: string) => void;
}) {
  const [filter, setFilter] = useState("");

  // The server sends newest first, so the buckets need no second sort.
  const groups = useMemo(() => {
    const needle = filter.trim().toLowerCase();
    const matching = needle
      ? chats.filter((chat) => chat.title.toLowerCase().includes(needle))
      : chats;
    const out: { label: string; chats: Chat[] }[] = [];
    for (const chat of matching) {
      const label = dayGroup(chat.updated_at);
      const last = out[out.length - 1];
      if (last?.label === label) last.chats.push(chat);
      else out.push({ label, chats: [chat] });
    }
    return out;
  }, [chats, filter]);

  return (
    <aside className="nav">
      <header className="nav-head">
        <h2>Chats</h2>
        <IconButton
          name="plus"
          size="sm"
          variant="default"
          className="nav-add"
          label="New chat"
          title="New chat  ⌘K"
          onClick={onCreate}
        />
      </header>

      {chats.length > 4 && (
        <input
          className="nav-filter"
          placeholder="Search chats"
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
        />
      )}

      <div className="nav-list">
        {groups.map((group) => (
          <div key={group.label} className="chat-group">
            <h3>{group.label}</h3>
            {group.chats.map((chat) => (
              <Row
                key={chat.id}
                chat={chat}
                active={chat.id === activeId}
                onSelect={() => onSelect(chat.id)}
                onRename={(title) => onRename(chat.id, title)}
                onDelete={() => onDelete(chat.id)}
              />
            ))}
          </div>
        ))}

        {chats.length === 0 && <Empty tight>No chats yet.</Empty>}
        {chats.length > 0 && groups.length === 0 && (
          <Empty tight>Nothing matches “{filter}”.</Empty>
        )}
      </div>
    </aside>
  );
}
