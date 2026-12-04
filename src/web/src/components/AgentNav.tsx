import { useState } from "react";

import type { AgentSummary } from "../types";

import { Button } from "./Button";
import { Empty } from "./Empty";

/**
 * The agents list. Whether an agent runs is the server's `ok`, never derived here. Creating asks only
 * for a name: the folder name is the one thing editing a file can't change later.
 */
export function AgentNav({
  agents,
  selected,
  onOpen,
  onCreate,
}: {
  agents: AgentSummary[];
  selected: string | null;
  onOpen: (name: string) => void;
  onCreate: (name: string, title: string) => Promise<void>;
}) {
  const [naming, setNaming] = useState(false);
  const [name, setName] = useState("");
  const [failed, setFailed] = useState("");

  const create = async () => {
    const slug = name.trim().toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
    if (!slug) return;
    setFailed("");
    try {
      await onCreate(slug, name.trim());
      setNaming(false);
      setName("");
    } catch (error) {
      setFailed(error instanceof Error ? error.message : "could not create that");
    }
  };

  return (
    <nav className="nav">
      <div className="nav-head">
        <h2>Agents</h2>
        <Button
          className="nav-add"
          onClick={() => setNaming((was) => !was)}
          title="New agent"
          aria-label="New agent"
        >
          +
        </Button>
      </div>

      {naming && (
        <form
          className="agent-new"
          onSubmit={(e) => {
            e.preventDefault();
            void create();
          }}
        >
          <input
            autoFocus
            value={name}
            placeholder="weekly revenue"
            onChange={(e) => setName(e.target.value)}
          />
          <Button type="submit" variant="primary" disabled={!name.trim()}>
            Create
          </Button>
          {failed && <div className="editor-note bad">{failed}</div>}
        </form>
      )}

      <ul className="nav-list">
        {agents.map((agent) => (
          <li key={agent.name}>
            <button
              className={`nav-row ${selected === agent.name ? "active" : ""}`}
              onClick={() => onOpen(agent.name)}
              title={agent.description || agent.title}
            >
              <span className="nav-row-name">{agent.title || agent.name}</span>
              <span className="nav-row-count">{agent.phases.length}</span>
              {/* A note, not an alarm: an agent being built is normally not runnable yet. */}
              <span className="nav-row-sub" title={agent.errors.join("\n")}>
                {agent.phases.length === 1 ? "1 phase" : `${agent.phases.length} phases`}
                {agent.ok ? "" : " · needs work"}
              </span>
            </button>
          </li>
        ))}
        {agents.length === 0 && (
          <li>
            <Empty tight>
              No agents yet. An agent is a folder of numbered steps you run again and again.
            </Empty>
          </li>
        )}
      </ul>
    </nav>
  );
}
