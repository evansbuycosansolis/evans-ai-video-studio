"use client";
import { useEffect, useRef, useState } from "react";
import { Check, LoaderCircle, Send, Sparkles, Undo2, X } from "lucide-react";
import { api } from "@/lib/api";
import { acceptDirectorProject, flushSave, useEditor } from "@/lib/store";
import type { Project } from "@/lib/types";
import type {
  Conversation,
  DirectorStatus,
  EditingPlan,
} from "@/lib/director-types";
import { Button } from "./ui/button";

export function DirectorPanel() {
  const projectId = useEditor((s) => s.project?.id);
  const revision = useEditor((s) => s.project?.revision);
  const selected = useEditor((s) => s.selected);
  const applying = useEditor((s) => s.directorApplying);
  const canUndoAI = useEditor(
    (s) => !!s.pastPlanIds.at(-1) && s.past.length > 0,
  );
  const [provider, setProvider] = useState<DirectorStatus | null>(null);
  const [providerChoice, setProviderChoice] = useState("");
  const [connectionInfo, setConnectionInfo] = useState("");
  const providerQuery = providerChoice
    ? `?provider=${encodeURIComponent(providerChoice)}`
    : "";
  const [conversation, setConversation] = useState<Conversation>({
    messages: [],
    plans: [],
  });
  const [instruction, setInstruction] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [remoteApproved, setRemoteApproved] = useState(false);
  const [destructiveApproved, setDestructiveApproved] = useState<
    Record<string, boolean>
  >({});
  const [progress, setProgress] = useState("");
  const bottom = useRef<HTMLDivElement>(null);
  const activeProject = useRef(projectId);
  activeProject.current = projectId;
  const activeProviderChoice = useRef(providerChoice);
  activeProviderChoice.current = providerChoice;
  const reload = async (id: string) => {
    const data = await api<Conversation>(`/projects/${id}/director`);
    if (activeProject.current === id) setConversation(data);
  };
  useEffect(() => {
    const abort = new AbortController();
    setError("");
    setDestructiveApproved({});
    setRemoteApproved(false);
    setConnectionInfo("");
    api<DirectorStatus>(`/director/status${providerQuery}`, {
      signal: abort.signal,
    })
      .then(setProvider)
      .catch((e) => {
        if (!abort.signal.aborted) setError(e.message);
      });
    return () => abort.abort();
  }, [projectId, providerChoice]);
  useEffect(() => {
    if (!projectId) return;
    let stopped = false;
    api<Conversation>(`/projects/${projectId}/director`)
      .then((c) => {
        if (!stopped) setConversation(c);
      })
      .catch((e) => {
        if (!stopped) setError(e.message);
      });
    return () => {
      stopped = true;
    };
  }, [projectId, revision]);
  useEffect(() => {
    const pending = conversation.plans.filter(
      (p) => p.status === "pending" && p.revision === revision,
    );
    useEditor.setState({
      directorHighlights: pending.flatMap((p) => p.affected_ids),
    });
    return () => {
      useEditor.setState({ directorHighlights: [] });
    };
  }, [conversation.plans, revision]);
  useEffect(() => {
    bottom.current?.scrollIntoView({ block: "nearest" });
  }, [conversation.messages.length, progress]);
  const send = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!projectId || !instruction.trim() || busy) return;
    const id = projectId;
    setBusy(true);
    setError("");
    setProgress("Saving project context…");
    try {
      await flushSave();
      const s = useEditor.getState();
      if (s.project?.id !== id)
        throw new Error("Project changed. Send the instruction again.");
      const selectedScene = s.project.timeline.scenes.some(
        (c) => c.id === selected,
      )
        ? selected
        : null;
      setProgress("Model is interpreting your instruction…");
      const result = await api<{ generation?: { id: string } }>(
        `/projects/${id}/director/messages${providerQuery}`,
        {
          method: "POST",
          body: JSON.stringify({
            instruction: instruction.trim(),
            revision: s.project.revision,
            selected_scene_id: selectedScene,
            allow_remote: remoteApproved,
            max_cost_usd:
              provider?.provider === "openai"
                ? provider.spend?.request_limit_usd
                : null,
            request_id: crypto.randomUUID(),
          }),
        },
      );
      if (result.generation && activeProject.current === id)
        useEditor.setState({ generationFocusId: result.generation.id });
      if (activeProject.current === id) setInstruction("");
      await reload(id);
    } catch (e) {
      if (activeProject.current === id) {
        setError((e as Error).message);
        await reload(id).catch(() => {});
      }
    } finally {
      setBusy(false);
      setProgress("");
      setRemoteApproved(false);
      api<DirectorStatus>(`/director/status${providerQuery}`)
        .then((next) => {
          if (
            activeProject.current === id &&
            activeProviderChoice.current === providerChoice
          )
            setProvider(next);
        })
        .catch(() => {});
    }
  };
  const apply = async (plan: EditingPlan) => {
    if (!projectId || busy || applying) return;
    const id = projectId;
    setError("");
    useEditor.setState({ directorApplying: true, playing: false });
    setProgress("Validating and applying the entire plan…");
    try {
      await flushSave();
      const current = useEditor.getState().project;
      if (current?.id !== id || current.revision !== plan.revision)
        throw new Error(
          "Plan is stale. Ask for a fresh plan after your latest edits.",
        );
      const updated = await api<Project>(
        `/projects/${id}/director/plans/${plan.id}/apply`,
        {
          method: "POST",
          body: JSON.stringify({
            revision: current.revision,
            confirm_destructive: !!destructiveApproved[plan.id],
          }),
        },
      );
      acceptDirectorProject(updated, plan.id);
      await reload(id);
    } catch (e) {
      setError((e as Error).message);
      await reload(id).catch(() => {});
    } finally {
      useEditor.setState({ directorApplying: false });
      setProgress("");
    }
  };
  const reject = async (plan: EditingPlan) => {
    if (!projectId) return;
    setBusy(true);
    setError("");
    try {
      await api(`/projects/${projectId}/director/plans/${plan.id}/reject`, {
        method: "POST",
      });
      await reload(projectId);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="director-panel">
      <div className="director-heading">
        <Sparkles size={16} />
        <strong>AI Director</strong>
        <span
          className={`director-status-dot ${provider?.configured ? "ready" : ""}`}
        />
      </div>
      <label className="field">
        AI Provider
        <select
          aria-label="AI Provider"
          value={
            providerChoice ||
            (provider?.provider === "none" ? "" : provider?.provider) ||
            ""
          }
          disabled={busy || applying}
          onChange={(e) => {
            setProvider(null);
            setRemoteApproved(false);
            setProviderChoice(e.target.value);
          }}
        >
          <option value="" disabled>
            Choose a provider
          </option>
          {(
            provider?.providers || [
              { id: "openai", label: "OpenAI GPT (Cloud)" },
              { id: "ollama", label: "Ollama (Local)" },
            ]
          ).map((p) => (
            <option key={p.id} value={p.id}>
              {p.label}
            </option>
          ))}
        </select>
      </label>
      <div className="director-provider">
        {provider?.configured
          ? `${provider.provider} · ${provider.model}`
          : "No model configured"}
        <small>
          {provider?.remote
            ? "External model · per-request approval required"
            : "Local-first · proposed edits need your approval"}
        </small>
      </div>
      <Button
        size="sm"
        variant="ghost"
        disabled={
          !provider?.configured ||
          busy ||
          applying ||
          provider.provider === "compatible"
        }
        onClick={async () => {
          setBusy(true);
          setError("");
          setConnectionInfo("");
          try {
            const result = await api<{ message: string }>(
              `/director/test-connection${providerQuery}`,
              { method: "POST" },
            );
            setConnectionInfo(result.message);
          } catch (e) {
            setError((e as Error).message);
          } finally {
            setBusy(false);
          }
        }}
      >
        Test connection
      </Button>
      {connectionInfo && <div role="status">{connectionInfo}</div>}
      {provider?.spend && (
        <div className="director-notice" data-testid="director-usage">
          <strong>
            OpenAI request cap: USD $
            {provider.spend.request_limit_usd.toFixed(3)}
          </strong>
          <small>
            Session accounted/reserved: $
            {provider.spend.accounted_usd.toFixed(4)} / $
            {provider.spend.session_limit_usd.toFixed(2)} · available $
            {provider.spend.available_usd.toFixed(4)}
          </small>
          {!provider.spend.rates_configured && (
            <small>
              Configure current input/output token rates on the backend before
              sending.
            </small>
          )}
          <small>{provider.spend.note}</small>
          {provider.spend.requests[0]?.tokens && (
            <small>
              Last request: {provider.spend.requests[0].tokens.input_tokens}{" "}
              input / {provider.spend.requests[0].tokens.output_tokens} output
              tokens
            </small>
          )}
        </div>
      )}
      {!provider?.configured && (
        <div className="director-notice">
          {provider?.message || "Checking model configuration…"}
          <small>
            See README.md → Configure the AI Director. Manual editing stays
            available.
          </small>
        </div>
      )}
      <div
        className="director-history"
        aria-label="AI Director conversation"
        aria-live="polite"
      >
        {!conversation.messages.length && (
          <div className="director-welcome">
            <Sparkles size={22} />
            <h3>Let’s shape your story.</h3>
            <p>
              Tell me what to change. I’ll propose a plan before editing your
              timeline.
            </p>
          </div>
        )}
        {conversation.messages.map((m) => (
          <div key={m.id} className={`director-message ${m.role}`}>
            <span>
              {m.role === "user"
                ? "You"
                : m.role === "assistant"
                  ? "Director"
                  : m.role === "event"
                    ? "Edit history"
                    : "Request error"}
            </span>
            <p>{m.content}</p>
          </div>
        ))}
        {conversation.plans
          .slice()
          .reverse()
          .map((plan) => (
            <article
              key={plan.id}
              className="director-plan"
              data-testid="director-plan"
            >
              <div>
                <strong>Editing plan</strong>
                <span>
                  {plan.status === "pending" && plan.revision !== revision
                    ? "stale"
                    : plan.status}{" "}
                  · r{plan.revision}
                </span>
              </div>
              <ul>
                {plan.changes.map((change, i) => (
                  <li key={i}>{change}</li>
                ))}
              </ul>
              {plan.status === "pending" && (
                <>
                  {plan.destructive && (
                    <label className="director-consent">
                      <input
                        type="checkbox"
                        checked={!!destructiveApproved[plan.id]}
                        onChange={(e) =>
                          setDestructiveApproved((s) => ({
                            ...s,
                            [plan.id]: e.target.checked,
                          }))
                        }
                      />
                      I confirm the deletion, replacement, or history
                      restoration described above.
                    </label>
                  )}
                  <div className="director-plan-actions">
                    <Button
                      size="sm"
                      variant="primary"
                      disabled={
                        busy ||
                        applying ||
                        plan.revision !== revision ||
                        (plan.destructive && !destructiveApproved[plan.id])
                      }
                      onClick={() => apply(plan)}
                    >
                      <Check size={13} />
                      Apply plan
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      disabled={busy || applying}
                      onClick={() => reject(plan)}
                    >
                      <X size={13} />
                      Reject
                    </Button>
                  </div>
                </>
              )}
              {plan.status === "stale" && (
                <small>
                  The timeline changed. Send a new instruction to replan.
                </small>
              )}
            </article>
          ))}
        {progress && (
          <div className="director-progress" role="status">
            <LoaderCircle size={14} className="spin" />
            {progress}
          </div>
        )}
        <div ref={bottom} />
      </div>
      {error && (
        <div className="director-error" role="alert">
          {error}
        </div>
      )}
      <div className="director-suggestions">
        {[
          "Make scene 3 last 10 seconds.",
          "Add a slow zoom to every photograph.",
          "Make the video end when the music ends.",
        ].map((text) => (
          <button
            key={text}
            disabled={busy || applying || !provider?.configured}
            onClick={() => setInstruction(text)}
          >
            {text}
          </button>
        ))}
      </div>
      <form className="director-compose" onSubmit={send}>
        {provider?.remote && (
          <label className="director-consent">
            <input
              type="checkbox"
              checked={remoteApproved}
              onChange={(e) => setRemoteApproved(e.target.checked)}
            />
            Allow this one external model request
            {provider.provider === "openai" && provider.spend
              ? ` up to USD $${provider.spend.request_limit_usd.toFixed(3)}`
              : ""}
            . Send instruction, conversation and project metadata
            (names/IDs/timing); API charges may apply. Media files are not sent.
          </label>
        )}
        <textarea
          aria-label="AI Director instruction"
          value={instruction}
          maxLength={4000}
          rows={3}
          disabled={!provider?.configured || busy || applying}
          onChange={(e) => setInstruction(e.target.value)}
          placeholder="Describe an edit…"
        />
        <div>
          <Button
            size="sm"
            variant="ghost"
            type="button"
            disabled={!canUndoAI || busy || applying}
            onClick={() => useEditor.getState().undo()}
          >
            <Undo2 size={13} />
            Undo AI change
          </Button>
          <Button
            variant="primary"
            size="sm"
            type="submit"
            disabled={
              !projectId ||
              !provider?.configured ||
              !instruction.trim() ||
              busy ||
              applying ||
              (provider.provider === "openai" &&
                (!provider.spend?.rates_configured ||
                  provider.spend.available_usd <
                    provider.spend.request_limit_usd)) ||
              (provider.remote && (!provider.remote_enabled || !remoteApproved))
            }
          >
            <Send size={13} />
            Send
          </Button>
        </div>
        <small>
          AI Motion requires a separate worker, cost review and approval. Beat
          sync: Phase 4.
        </small>
      </form>
    </div>
  );
}
