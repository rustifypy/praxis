import { useEffect, useState } from "react";

import * as api from "../api";
import * as refsApi from "../refs";

import { ChatPanel, useTurn } from "./ChatPanel";

// About whatever model is open, never one database's tables: a chip naming a cube that is not
// there is a question the agent can only answer with "there is no such cube".
const EXAMPLES = [
  { question: "Which members have no description yet?" },
  { question: "What measures is this model missing?" },
  { question: "Make a view of the main fact table and its dimensions" },
];

/**
 * The model editor's chat. It never writes the buffer: proposals go up to the editor, which owns
 * it. It keeps no history: it starts empty each visit, and a chat is made on the first message.
 */
export function EditorChat({
  modelRef,
  textOf,
  reviewed,
  onReview,
  onFold,
}: {
  /** The ref being edited. Not `ref`, which React reserves. */
  modelRef: string;
  textOf: (path: string) => string;
  reviewed: Set<string>;
  onReview: (path: string, text: string | null) => void;
  onFold?: () => void;
}) {
  const [chat, setChat] = useState<string | null>(null);

  const turn = useTurn({
    async *stream(question, _files, signal) {
      const id = chat ?? (await refsApi.createEditChat(modelRef)).id;
      setChat(id);
      try {
        yield* refsApi.sendEditMessage(id, question, signal);
      } catch (e) {
        // The chat went with its ref (deleted and made again elsewhere): start a new one once.
        // A 410 is the ref itself being gone, which a new chat cannot fix.
        if (!(chat && e instanceof api.HttpError && e.status === 404)) throw e;
        const made = (await refsApi.createEditChat(modelRef)).id;
        setChat(made);
        yield* refsApi.sendEditMessage(made, question, signal);
      }
    },
    stop: () => (chat ? api.stopChat(chat) : Promise.resolve()),
  });
  const { reset } = turn;

  const fresh = () => {
    setChat(null);
    reset();
  };

  // A ref switch starts a new conversation.
  useEffect(() => {
    setChat(null);
    reset();
  }, [modelRef, reset]);

  return (
    <ChatPanel
      docked
      turn={turn}
      chatId={chat}
      scope={modelRef}
      placeholder={`Ask for a change to ${modelRef}…`}
      intro="It reads before it proposes, and every change comes back as a diff for you to accept. It cannot deploy."
      suggestions={EXAMPLES}
      onNew={fresh}
      onFold={onFold}
      proposals={{ textOf, reviewed, onReview }}
    />
  );
}
