import { useState } from "react";

import * as api from "../api";
import { Button } from "./Button";

/**
 * The click that lets a script run. Not a safety gate (the sandbox holds no credential); it is
 * the one moment the script is read before it runs. The decision is local state only.
 */

const CHOICES = [
  { decision: "yes", label: "Run", hint: "run this script" },
  { decision: "always", label: "Always in this chat", hint: "stop asking until a restart" },
  { decision: "no", label: "Decline", hint: "do not run it" },
] as const;

const DECIDED = {
  yes: "Running…",
  always: "Running — not asking again in this chat",
  no: "Declined",
};

// A question rather than a script: whether two warehouses' columns are one key. No "always":
// each pair is its own question, and a chat already asks a pair only once.
const MATCH = [
  { decision: "yes", label: "Yes, same key", hint: "look the values up" },
  { decision: "no", label: "No", hint: "they are not the same" },
] as const;

const MATCH_DECIDED = { yes: "Looking up…", always: "Looking up…", no: "Not the same key" };

export function Approval({
  chatId,
  decide: sendTo,
  question,
}: {
  chatId: string;
  /** Where the answer goes (a Run's route). Defaults to this chat's approve route. */
  decide?: (choice: "yes" | "always" | "no") => Promise<unknown>;
  /** What is asked, when it is not "run this script". */
  question?: string;
}) {
  const [decided, setDecided] = useState<keyof typeof DECIDED | null>(null);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState("");

  const decide = async (decision: keyof typeof DECIDED) => {
    setBusy(true);
    setFailed("");
    try {
      await (sendTo ? sendTo(decision) : api.approveScript(chatId, decision));
      setDecided(decision);
    } catch (error) {
      setFailed(error instanceof Error ? error.message : "could not send that");
      setBusy(false);
    }
  };

  if (decided) {
    return <div className="ask-done">{(question ? MATCH_DECIDED : DECIDED)[decided]}</div>;
  }

  return (
    <div className="ask">
      <span className="ask-label">{question || "Run this script?"}</span>
      <div className="ask-choices">
        {(question ? MATCH : CHOICES).map((choice) => (
          <Button
            key={choice.decision}
            className={`ask-choice ask-${choice.decision}`}
            title={choice.hint}
            disabled={busy}
            onClick={() => void decide(choice.decision)}
          >
            {choice.label}
          </Button>
        ))}
      </div>
      {failed && <div className="ask-failed">{failed}</div>}
    </div>
  );
}
