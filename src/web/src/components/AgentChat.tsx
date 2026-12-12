import { useEffect, useState } from "react";

import * as api from "../api";

import { ChatPanel, useTurn } from "./ChatPanel";

const EXAMPLES = [
  { question: "What steps should a weekly revenue report have?" },
  { question: "Add a phase that turns the numbers into a short summary" },
  { question: "Why won't this agent run?" },
];

/**
 * The agent's authoring chat. It keeps no history, like the model editor's: it starts empty each
 * visit, and the first message makes a chat, which replaces the one before it. It writes files,
 * so `onChanged` fires after every turn.
 */
export function AgentChat({
  agent,
  onChanged,
  onFold,
}: {
  agent: string;
  onChanged: () => void;
  onFold?: () => void;
}) {
  const [chat, setChat] = useState<string | null>(null);

  const turn = useTurn({
    async *stream(question, _files, signal) {
      const id = chat ?? (await api.openAgentChat(agent)).chat_id;
      setChat(id);
      yield* api.sendAgentMessage(id, question, signal);
    },
    stop: () => (chat ? api.stopAgentChat(chat) : Promise.resolve()),
    onDone: onChanged,
  });
  const { reset } = turn;

  const fresh = () => {
    setChat(null);
    reset();
  };

  useEffect(() => {
    setChat(null);
    reset();
  }, [agent, reset]);

  return (
    <ChatPanel
      docked
      turn={turn}
      chatId={chat}
      scope={agent}
      placeholder={`Ask about ${agent}…`}
      intro="It writes this agent's files — the phases, their instructions, and the rules they share. It does not run the work: a run starts from the Run tab."
      suggestions={EXAMPLES}
      onNew={fresh}
      onFold={onFold}
    />
  );
}
