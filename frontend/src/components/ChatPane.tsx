import { useEffect, useRef, useState } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import {
  Brain,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Film,
  Image as ImageIcon,
  Paperclip,
  Send,
  Square,
  Terminal,
  UploadCloud,
  Wrench,
  X,
  XCircle,
} from 'lucide-react';
import type {
  AgentMode,
  Attachment,
  LiveToolEvent,
  Message,
  ReasoningEffort,
  RunPhase,
  StreamingToolDraft,
} from '../types';

const PHASE_LABELS: Record<RunPhase, string> = {
  prefill: 'Processing context (prefill)...',
  thinking: 'Reasoning...',
  tool_draft: 'Generating tool call...',
  responding: 'Writing response...',
  tool_exec: 'Running local tool...',
  waiting_approval: 'Waiting for your approval in the right panel...',
};

interface ChatPaneProps {
  hasProject: boolean;
  hasSession: boolean;
  mode: AgentMode;
  messages: Message[];
  compactedSummary: string | null;
  isRunning: boolean;
  runPhase: RunPhase;
  runStartedAt: number | null;
  streamThinking: string;
  streamContent: string;
  draftingTools: StreamingToolDraft[];
  liveTools: LiveToolEvent[];
  reasoningEffort: ReasoningEffort;
  onChangeReasoningEffort: (effort: ReasoningEffort) => void;
  autoApproveReadonly: boolean;
  onChangeAutoApproveReadonly: (val: boolean) => void;
  pendingAttachments: Attachment[];
  uploadingMedia: boolean;
  keepOriginalImage: boolean;
  onChangeKeepOriginalImage: (val: boolean) => void;
  onUploadFiles: (files: File[]) => Promise<void>;
  onRemoveAttachment: (id: string) => void;
  onSendMessage: (content: string) => void;
  onStopRun: () => void;
  onOpenProjectModal: () => void;
  errorMsg: string | null;
  onDismissError: () => void;
}

function ThinkingBlock({ text, streaming = false }: { text: string; streaming?: boolean }) {
  const [open, setOpen] = useState(streaming);

  useEffect(() => {
    if (streaming) setOpen(true);
  }, [streaming]);

  return (
    <div className="thinking-box">
      <button type="button" className="thinking-toggle" onClick={() => setOpen((v) => !v)}>
        <span style={{ display: 'inline-flex', alignItems: 'center', gap: '6px' }}>
          {streaming ? <span className="pulse-dot" /> : <Brain size={13} />}
          <span>{streaming ? 'Reasoning...' : `Reasoning (${text.length} characters)`}</span>
        </span>
        {open ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
      </button>
      {open && <div className="thinking-body">{text}</div>}
    </div>
  );
}

function ToolCallCard({
  name,
  argsText,
  outputText,
  running = false,
}: {
  name: string;
  argsText: string;
  outputText?: string;
  running?: boolean;
}) {
  const [open, setOpen] = useState(false);

  let okState: boolean | null = null;
  if (outputText) {
    try {
      const parsed = JSON.parse(outputText) as { ok?: boolean };
      if (typeof parsed.ok === 'boolean') okState = parsed.ok;
    } catch {
      okState = null;
    }
  }

  return (
    <div className="tool-box">
      <button type="button" className="tool-toggle" onClick={() => setOpen((v) => !v)}>
        <span style={{ display: 'inline-flex', alignItems: 'center', gap: '6px', minWidth: 0 }}>
          {running ? (
            <span className="pulse-dot" />
          ) : okState === true ? (
            <CheckCircle2 size={13} style={{ color: 'var(--emerald)', flexShrink: 0 }} />
          ) : okState === false ? (
            <XCircle size={13} style={{ color: 'var(--rose)', flexShrink: 0 }} />
          ) : (
            <Wrench size={13} style={{ color: 'var(--accent)', flexShrink: 0 }} />
          )}
          <span style={{ color: 'var(--text-primary)', fontWeight: 600 }}>{name}</span>
          <span
            style={{
              color: 'var(--text-muted)',
              overflow: 'hidden',
              textOverflow: 'ellipsis',
              whiteSpace: 'nowrap',
            }}
          >
            {argsText}
          </span>
        </span>
        {open ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
      </button>
      {open && (
        <div className="tool-body">
          <div style={{ color: 'var(--text-muted)', marginBottom: '4px' }}>Arguments:</div>
          <div>{argsText}</div>
          {outputText && (
            <>
              <div style={{ color: 'var(--text-muted)', margin: '8px 0 4px' }}>Result:</div>
              <div>{outputText}</div>
            </>
          )}
        </div>
      )}
    </div>
  );
}

export function ChatPane({
  hasProject,
  hasSession,
  mode,
  messages,
  compactedSummary,
  isRunning,
  runPhase,
  runStartedAt,
  streamThinking,
  streamContent,
  draftingTools,
  liveTools,
  reasoningEffort,
  onChangeReasoningEffort,
  autoApproveReadonly,
  onChangeAutoApproveReadonly,
  pendingAttachments,
  uploadingMedia,
  keepOriginalImage,
  onChangeKeepOriginalImage,
  onUploadFiles,
  onRemoveAttachment,
  onSendMessage,
  onStopRun,
  onOpenProjectModal,
  errorMsg,
  onDismissError,
}: ChatPaneProps) {
  const [draft, setDraft] = useState('');
  const [dragging, setDragging] = useState(false);
  const [elapsedSec, setElapsedSec] = useState(0);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const scrollEndRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!isRunning || !runStartedAt) {
      setElapsedSec(0);
      return;
    }
    setElapsedSec(Math.max(0, Math.floor((Date.now() - runStartedAt) / 1000)));
    const id = window.setInterval(() => {
      setElapsedSec(Math.max(0, Math.floor((Date.now() - runStartedAt) / 1000)));
    }, 1000);
    return () => window.clearInterval(id);
  }, [isRunning, runStartedAt]);

  useEffect(() => {
    scrollEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages.length, streamContent, streamThinking, liveTools.length, draftingTools.length]);

  const toolResultById = new Map<string, string>();
  for (const m of messages) {
    if (m.role === 'tool' && m.tool_call_id) {
      toolResultById.set(m.tool_call_id, m.content ?? '');
    }
  }

  function submitDraft() {
    const trimmed = draft.trim();
    if (!trimmed || !hasSession || isRunning) return;
    setDraft('');
    onSendMessage(trimmed);
  }

  function handleKeyDown(e: React.KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      submitDraft();
    }
  }

  async function handlePaste(e: React.ClipboardEvent<HTMLTextAreaElement>) {
    const files: File[] = [];
    for (const item of Array.from(e.clipboardData.items)) {
      if (item.kind === 'file') {
        const f = item.getAsFile();
        if (f && (f.type.startsWith('image/') || f.type.startsWith('video/'))) {
          files.push(f);
        }
      }
    }
    if (files.length > 0 && hasProject) {
      e.preventDefault();
      await onUploadFiles(files);
    }
  }

  async function handleDrop(e: React.DragEvent<HTMLElement>) {
    e.preventDefault();
    setDragging(false);
    if (!hasProject) return;
    const files = Array.from(e.dataTransfer.files).filter(
      (f) => f.type.startsWith('image/') || f.type.startsWith('video/'),
    );
    if (files.length > 0) {
      await onUploadFiles(files);
    }
  }

  const visibleMessages = messages.filter((m) => m.role !== 'tool');

  return (
    <main
      className="chat-pane"
      onDragOver={(e) => {
        e.preventDefault();
        if (hasProject) setDragging(true);
      }}
      onDragLeave={(e) => {
        if (e.currentTarget === e.target) setDragging(false);
      }}
      onDrop={handleDrop}
    >
      {dragging && (
        <div className="drop-overlay">
          <UploadCloud size={34} />
          <strong>Drop images or videos for Qwen4 to analyze</strong>
          <span style={{ fontSize: '12px', color: 'var(--text-secondary)' }}>
            4K screenshots are automatically resized to 1280 px
          </span>
        </div>
      )}

      <div className="chat-messages">
        {errorMsg && (
          <div className="error-banner" style={{ maxWidth: '880px', margin: '0 auto', width: '100%' }}>
            <span>{errorMsg}</span>
            <button type="button" onClick={onDismissError} aria-label="Dismiss error">
              <X size={14} />
            </button>
          </div>
        )}

        {!hasProject ? (
          <div className="empty-state">
            <h2 style={{ margin: '0 0 8px', fontSize: '18px' }}>GraviQwen 4: Local Agent</h2>
            <p style={{ margin: '0 0 16px', color: 'var(--text-secondary)', fontSize: '13px' }}>
              Open a local project folder to inspect code, review diffs, and
              analyze screenshots or videos entirely locally with Qwen4-35B-A3B.
            </p>
            <button type="button" className="btn-primary" onClick={onOpenProjectModal}>
              Open project folder
            </button>
          </div>
        ) : (
          <>
            {compactedSummary && (
              <div className="msg-row">
                <div className="thinking-box" style={{ borderColor: 'rgba(139, 92, 246, 0.45)', background: 'rgba(139, 92, 246, 0.08)' }}>
                  <div className="thinking-toggle" style={{ color: '#c4b5fd' }}>
                    <span>Context compacted automatically to free space</span>
                  </div>
                  <div className="thinking-body">{compactedSummary}</div>
                </div>
              </div>
            )}

            {visibleMessages.length === 0 && !isRunning && (
              <div className="empty-state">
                <h3 style={{ margin: '0 0 6px', fontSize: '15px' }}>
                  Session ready in {mode === 'plan' ? 'Planning' : 'Execution'}
                </h3>
                <p style={{ margin: 0, color: 'var(--text-secondary)', fontSize: '12.5px' }}>
                  Describe your task, paste a screenshot with Ctrl+V, or drag in a short video so
                  Qwen4 can inspect the project.
                </p>
              </div>
            )}

            {visibleMessages.map((m) => (
              <div key={m.id} className="msg-row">
                {m.role === 'user' ? (
                  <div className="msg-user">
                    {m.attachments.length > 0 && (
                      <div style={{ display: 'flex', gap: '6px', marginBottom: '6px', flexWrap: 'wrap' }}>
                        {m.attachments.map((aid) => (
                          <span key={aid} className="pill">
                            <Paperclip size={11} />
                            <span>Attachment {aid.slice(0, 6)}</span>
                          </span>
                        ))}
                      </div>
                    )}
                    <div style={{ whiteSpace: 'pre-wrap' }}>{m.content}</div>
                  </div>
                ) : (
                  <div className="msg-assistant">
                    <div className="msg-header">
                      <span>Qwen4-35B-A3B</span>
                      {m.usage?.timings?.predicted_per_second != null && (
                        <span style={{ fontFamily: 'var(--font-mono)' }}>
                          {m.usage.timings.predicted_per_second.toFixed(1)} tok/s
                        </span>
                      )}
                    </div>

                    {m.reasoning_content && <ThinkingBlock text={m.reasoning_content} />}

                    {m.tool_calls?.map((tc) => (
                      <ToolCallCard
                        key={tc.id}
                        name={tc.function.name}
                        argsText={tc.function.arguments}
                        outputText={toolResultById.get(tc.id)}
                      />
                    ))}

                    {m.content && (
                      <div className="markdown-body">
                        <ReactMarkdown remarkPlugins={[remarkGfm]}>{m.content}</ReactMarkdown>
                      </div>
                    )}
                  </div>
                )}
              </div>
            ))}

            {isRunning && (
              <div className="msg-row">
                <div className="msg-assistant">
                  <div className="msg-header">
                    <span style={{ display: 'inline-flex', alignItems: 'center', gap: '6px', color: '#93c5fd' }}>
                      <span className="pulse-dot" style={{ background: 'var(--accent)' }} />
                      <span>{PHASE_LABELS[runPhase]}</span>
                    </span>
                    <span style={{ fontFamily: 'var(--font-mono)', color: 'var(--text-secondary)' }}>
                      {elapsedSec}s
                    </span>
                  </div>

                  {streamThinking && <ThinkingBlock text={streamThinking} streaming />}

                  {draftingTools.map((dt) => (
                    <div key={dt.index} className="tool-box">
                      <div className="tool-toggle">
                        <span style={{ display: 'inline-flex', alignItems: 'center', gap: '6px' }}>
                          <span className="pulse-dot" style={{ background: 'var(--accent)' }} />
                          <span style={{ color: 'var(--text-primary)', fontWeight: 600 }}>{dt.name}</span>
                          <span style={{ color: 'var(--text-muted)' }}>
                            ({(dt.chars / 1024).toFixed(1)} KB generated...)
                          </span>
                        </span>
                      </div>
                      {dt.preview && (
                        <div className="tool-body" style={{ maxHeight: '110px', opacity: 0.85 }}>
                          {dt.preview}
                        </div>
                      )}
                    </div>
                  ))}

                  {liveTools.map((lt) => (
                    <ToolCallCard
                      key={lt.tool_call_id}
                      name={lt.name}
                      argsText={JSON.stringify(lt.arguments)}
                      outputText={lt.output}
                      running={lt.status === 'running'}
                    />
                  ))}

                  {streamContent && (
                    <div className="markdown-body">
                      <ReactMarkdown remarkPlugins={[remarkGfm]}>{streamContent}</ReactMarkdown>
                    </div>
                  )}
                </div>
              </div>
            )}
          </>
        )}
        <div ref={scrollEndRef} />
      </div>

      <div className="composer-wrap">
        <div className="composer-box">
          {pendingAttachments.length > 0 && (
            <div className="attachment-row">
              {pendingAttachments.map((att) => (
                <div key={att.id} className="attachment-chip">
                  {att.kind === 'video' ? (
                    <Film size={13} style={{ color: 'var(--violet)' }} />
                  ) : (
                    <ImageIcon size={13} style={{ color: 'var(--accent)' }} />
                  )}
                  <span>{att.original_filename}</span>
                  <span style={{ color: 'var(--text-muted)', fontSize: '11px' }}>
                    {att.kind === 'video'
                      ? `${att.frame_count} frames`
                      : `${att.metadata.width ?? '?'}x${att.metadata.height ?? '?'}`}
                  </span>
                  <button
                    type="button"
                    onClick={() => onRemoveAttachment(att.id)}
                    aria-label={`Remove ${att.original_filename}`}
                    style={{ padding: '2px' }}
                  >
                    <X size={12} />
                  </button>
                </div>
              ))}
            </div>
          )}

          <textarea
            className="composer-input"
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={handleKeyDown}
            onPaste={handlePaste}
            placeholder={
              hasProject
                ? 'Write instructions for GraviQwen 4 (Enter to send, Shift+Enter for a new line, Ctrl+V to paste a screenshot)...'
                : 'Open a local project first...'
            }
            disabled={!hasSession || isRunning}
          />

          <div className="composer-footer">
            <div className="composer-controls">
              <input
                ref={fileInputRef}
                type="file"
                accept="image/*,video/*"
                multiple
                hidden
                onChange={async (e) => {
                  const files = Array.from(e.target.files ?? []);
                  e.target.value = '';
                  if (files.length > 0) await onUploadFiles(files);
                }}
              />
              <button
                type="button"
                className="btn-secondary"
                onClick={() => fileInputRef.current?.click()}
                disabled={!hasProject || uploadingMedia || isRunning}
                title="Attach screenshot or video"
              >
                <Paperclip size={13} />
                <span>{uploadingMedia ? 'Processing...' : 'Attach'}</span>
              </button>

              <label className="checkbox-label" title="Disable automatic resizing to 1280 px">
                <input
                  type="checkbox"
                  checked={keepOriginalImage}
                  onChange={(e) => onChangeKeepOriginalImage(e.target.checked)}
                />
                <span>Original resolution</span>
              </label>

              <label className="checkbox-label" title="Run read-only commands without confirmation">
                <input
                  type="checkbox"
                  checked={autoApproveReadonly}
                  onChange={(e) => onChangeAutoApproveReadonly(e.target.checked)}
                />
                <Terminal size={12} />
                <span>Auto-read</span>
              </label>

              <label style={{ display: 'inline-flex', alignItems: 'center', gap: '5px' }}>
                <Brain size={12} style={{ color: 'var(--amber)' }} />
                <select
                  aria-label="Reasoning effort"
                  className="select-compact"
                  style={{ padding: '3px 7px', fontSize: '12px' }}
                  value={reasoningEffort}
                  onChange={(e) => onChangeReasoningEffort(e.target.value as ReasoningEffort)}
                >
                  <option value="off">Reasoning: off</option>
                  <option value="low">Reasoning: low</option>
                  <option value="high">Reasoning: high</option>
                  <option value="xhigh">Reasoning: xhigh</option>
                </select>
              </label>
            </div>

            <div>
              {isRunning ? (
                <button type="button" className="btn-danger" onClick={onStopRun}>
                  <Square size={13} />
                  <span>Stop</span>
                </button>
              ) : (
                <button
                  type="button"
                  className="btn-primary"
                  onClick={submitDraft}
                  disabled={!hasSession || !draft.trim() || uploadingMedia}
                >
                  <Send size={13} />
                  <span>Send</span>
                </button>
              )}
            </div>
          </div>
        </div>
      </div>
    </main>
  );
}
