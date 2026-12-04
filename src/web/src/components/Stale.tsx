import type { ComponentType } from "react";
import { lazy } from "react";

import { Button } from "./Button";
import { Empty } from "./Empty";

/**
 * A part of the app loaded on first use, which shows a Reload message instead of a blank page
 * when it cannot be fetched.
 *
 * The usual cause is a rebuild while the page was open: Vite names each chunk by its hash, so a
 * page from before the rebuild asks for a file that no longer exists. Unhandled, `lazy` throws
 * and React unmounts everything, which looks like the app died. A reload is the whole fix.
 */
export function lazyPart<P extends object>(
  load: () => Promise<ComponentType<P>>,
): ComponentType<P> {
  return lazy(async () => {
    try {
      return { default: await load() };
    } catch (error) {
      const Failed = () => (
        <Stale reason={error instanceof Error ? error.message : String(error)} />
      );
      return { default: Failed as ComponentType<P> };
    }
  });
}

function Stale({ reason }: { reason: string }) {
  return (
    <Empty
      title="This page is out of date"
      action={
        <Button variant="primary" onClick={() => window.location.reload()}>
          Reload
        </Button>
      }
    >
      Praxis was updated after this page was opened, so part of it could not be loaded. Reload to
      get the new version; nothing you saved is lost.
      <span className="stale-reason">{reason}</span>
    </Empty>
  );
}
