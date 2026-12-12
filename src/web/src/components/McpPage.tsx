import { useCallback, useEffect, useState } from "react";

import * as api from "../api";
import * as refsApi from "../refs";
import type { Refs } from "../refs";
import type { McpAccess } from "../types";
import { Button } from "./Button";
import { Confirm } from "./Confirm";
import { Copy } from "./Copy";
import { Empty } from "./Empty";
import { Failure } from "./Failure";
import { Info } from "./Info";
import { PageHeader } from "./PageHeader";
import { labelOf } from "./RefPicker";
import { SectionLabel } from "./SectionLabel";

/**
 * Agent access: the MCP endpoint and what to paste into a client. The config blocks are the
 * server's own strings (`web/mcp.client_config`), never assembled here.
 */
export function McpPage() {
  const [access, setAccess] = useState<McpAccess | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [confirmRotate, setConfirmRotate] = useState(false);
  const [shown, setShown] = useState(false);
  // One connection per ref, each with its own token; `""` is the default's.
  const [ref, setRef] = useState("");
  const [refs, setRefs] = useState<Refs | null>(null);

  const load = useCallback(async () => {
    try {
      setAccess(await api.mcpAccess(ref));
      setError("");
    } catch (e) {
      setError(String(e));
    }
  }, [ref]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    void refsApi.refs().then(setRefs).catch(() => setRefs(null));
  }, []);

  const connected = new Map(access?.connections.map((c) => [c.ref, c.enabled]) ?? []);
  const nameOf = (name: string) =>
    name
      ? labelOf(refs?.refs.find((r) => r.name === name), name)
      : `Default ref (${labelOf(refs?.refs.find((r) => r.default), refs?.default ?? "main")})`;
  const chooser = refs && refs.refs.length > 1 && (
    <label className="ref-choice">
      <span>Connection for</span>
      <select
        className="dash-select"
        value={ref}
        onChange={(e) => {
          setShown(false);
          setRef(e.target.value);
        }}
      >
        {["", ...refs.refs.map((r) => r.name)].map((name) => (
          <option key={name || "default"} value={name}>
            {nameOf(name)}
            {connected.get(name) ? " — on" : ""}
          </option>
        ))}
      </select>
    </label>
  );

  // Masks the token everywhere it is quoted, for display only; Copy gets the real string.
  const mask = (text: string) =>
    shown || !access ? text : text.replaceAll(access.token, "•".repeat(access.token.length));

  async function guard(work: () => Promise<void>) {
    setBusy(true);
    try {
      await work();
      setError("");
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }

  const toggle = access && (
    <button
      className={`mcp-toggle ${access.enabled ? "on" : ""}`}
      role="switch"
      aria-checked={access.enabled}
      disabled={busy}
      onClick={() => {
        const enabled = !access.enabled;
        // Optimistic, then corrected by the response.
        setAccess({ ...access, enabled });
        void guard(async () => {
          await api.setMcpEnabled(ref, enabled);
          // Reloaded rather than patched: switching on a ref with no connection mints its token.
          await load();
        });
      }}
    >
      <span className="mcp-track">
        <span className="mcp-knob" />
      </span>
      <span>{ref ? `Serve ${nameOf(ref)} over MCP` : "Serve tools over MCP"}</span>
    </button>
  );

  return (
    <div className="page">
      <PageHeader
        title="Agent access"
        status={
          <Info label="About agent access">
            The same model, opened to agents that are not this one — Claude Desktop, Claude Code,
            anything speaking MCP. They get read-only tools and reach the identical four-tier gate a
            chat turn does, so a query refused here is refused there. Nothing can be written: no
            dashboards, no model edits, no Python.
            <br />
            <br />
            Each ref has its own connection and token, and the token decides which ref a client
            reads, so a client given one ref's token never sees another's model. Deleting a ref
            revokes its connection.
            <br />
            <br />
            The token is stored rather than minted per launch, so a config pasted into a client
            keeps working across restarts. Rotating it revokes every copy at once.
          </Info>
        }
        meta={
          access
            ? access.enabled
              ? `${access.url} · ${access.tools.map((t) => t.name).join(", ")} — read-only, while the portal is running`
              : [...connected.values()].some(Boolean)
                ? "Off — this connection's token is refused"
                : "Off — the endpoint answers 404"
            : ""
        }
        actions={
          <>
            {chooser}
            {toggle}
          </>
        }
      />

      <div className="page-body">
        <div className="page-measure">
          {error && access && <p className="banner bad">{error.replace(/^Error:\s*/, "")}</p>}
          {!access ? (
            error ? (
              <Failure what="agent access" error={error} onRetry={() => void load()} />
            ) : (
              <Empty>Loading…</Empty>
            )
          ) : !access.enabled ? (
            <Empty title="Not serving">
              Switch it on to hand this model's read-only tools to Claude Desktop, Claude Code or
              any other MCP client. The token and the config to paste appear here.
            </Empty>
          ) : (
            <>
              <div className="mcp-field">
                <div className="mcp-field-head">
                  <SectionLabel as="span">Token</SectionLabel>
                  <div className="mcp-actions">
                    <Button size="sm" onClick={() => setShown(!shown)}>
                      {shown ? "Hide" : "Show"}
                    </Button>
                    <Button size="sm" disabled={busy} onClick={() => setConfirmRotate(true)}>
                      Rotate
                    </Button>
                    <Copy value={access.token} />
                  </div>
                </div>
                <code>{mask(access.token)}</code>
              </div>

              <div className="mcp-field">
                <div className="mcp-field-head">
                  <SectionLabel as="span">Claude Desktop</SectionLabel>
                  <code className="mcp-file">claude_desktop_config.json</code>
                  <div className="mcp-actions">
                    <Copy value={access.desktop} />
                  </div>
                </div>
                <pre>{mask(access.desktop)}</pre>
              </div>

              <div className="mcp-field">
                <div className="mcp-field-head">
                  <SectionLabel as="span">Claude Code</SectionLabel>
                  <div className="mcp-actions">
                    <Copy value={access.cli} />
                  </div>
                </div>
                <pre className="mcp-command">{mask(access.cli)}</pre>
              </div>
            </>
          )}
        </div>
      </div>

      {confirmRotate && (
        <Confirm
          word="rotate"
          title="Rotate the token?"
          confirmLabel="Rotate"
          onCancel={() => setConfirmRotate(false)}
          onConfirm={() => {
            setConfirmRotate(false);
            void guard(async () => {
              const next = await api.rotateMcpToken(ref);
              setAccess((prev) => (prev ? { ...prev, ...next } : prev));
              setShown(true);
            });
          }}
        >
          <p>
            A new token stops every config already pasted anywhere — Claude Desktop, Claude Code,
            any other client — until each one is updated with the new value.
          </p>
        </Confirm>
      )}
    </div>
  );
}
