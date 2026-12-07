import type { AgentSummary } from "../types";

import { Button } from "./Button";
import { Empty } from "./Empty";
import { Failure } from "./Failure";
import { PageHeader } from "./PageHeader";
import { agentState, StatusBadge } from "./Status";

/** The folder an agent's name becomes, wherever an agent is made from a typed name. */
export function folderName(title: string): string {
  return title
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-|-$/g, "");
}

/**
 * Every agent as a card, which is the Agents mode's front page. An agent opens over the whole
 * width rather than beside a list: its canvas is the widest thing in the app, and changing agent
 * is rare next to working inside one, so Back is enough. Whether an agent runs is the server's
 * `ok`, never derived here.
 */
export function AgentGrid({
  agents,
  error,
  onOpen,
  onCreate,
  onRetry,
}: {
  agents: AgentSummary[];
  /** Why the list could not be read, or undefined. */
  error?: string;
  onOpen: (name: string) => void;
  onCreate: () => void;
  onRetry: () => void;
}) {
  return (
    <div className="page">
      <PageHeader
        title="Agents"
        meta={agents.length === 1 ? "1 agent" : `${agents.length} agents`}
        actions={
          <Button variant="primary" onClick={onCreate}>
            New agent
          </Button>
        }
      />
      <div className="page-body">
        {error ? (
          <Failure what="the agents" error={error} onRetry={onRetry} />
        ) : agents.length === 0 ? (
          <Empty
            title="No agents yet"
            action={
              <Button variant="primary" onClick={onCreate}>
                New agent
              </Button>
            }
          >
            An agent is work you repeat, written down as numbered phases: pull the data, work it
            out, write it up. You run it, review each phase, and run it again next week.
          </Empty>
        ) : (
          <ul className="grid-cards">
            {agents.map((agent) => (
              <li key={agent.name}>
                <button className="grid-card" onClick={() => onOpen(agent.name)}>
                  <span className="grid-card-head">
                    <span className="grid-card-title">{agent.title || agent.name}</span>
                    {/* A note, not an alarm: an agent being built is normally not ready yet. */}
                    {!agent.ok && (
                      <StatusBadge
                        quiet
                        state={agentState(false)}
                        title={agent.errors.join("\n")}
                      />
                    )}
                  </span>
                  <span className="grid-card-desc">
                    {agent.description || "No description yet."}
                  </span>
                  <span className="grid-card-foot">
                    <span>
                      {agent.phases.length === 1 ? "1 phase" : `${agent.phases.length} phases`}
                    </span>
                    <code>{agent.name}/</code>
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
