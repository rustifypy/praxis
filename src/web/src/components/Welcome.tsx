import type { Suggestion } from "./ChatPanel";

interface Entity {
  name: string;
  view: boolean;
  members: number;
  description?: string;
}

const pretty = (name: string) => name.replace(/_/g, " ");

/** Chat's suggestions come from what Cube exposes, so they are always answerable. Views first. */
export function questionsFor(entities: Entity[]): Suggestion[] {
  return [...entities]
    .sort(
      (a, b) =>
        Number(b.view) - Number(a.view) ||
        Number(Boolean(b.description)) - Number(Boolean(a.description)) ||
        b.members - a.members,
    )
    .slice(0, 4)
    .map((entity) => ({
      question: entity.description
        ? `Summarise the key trends in ${pretty(entity.name)}.`
        : `What can I analyse in ${pretty(entity.name)}?`,
      label: `${pretty(entity.name)} · ${entity.view ? "view" : "cube"}`,
      meta: entity.description || `${entity.members} members`,
      hint: entity.description,
    }));
}
