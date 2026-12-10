import { useState } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import {
  Check,
  Eye,
  FileDiff,
  RotateCcw,
  Terminal,
  X,
} from 'lucide-react';
import type {
  CommandApproval,
  DecisionType,
  DiffProposal,
  ViewerTarget,
} from '../types';

export type RightPanelTab = 'actions' | 'viewer';

interface ContextPanelProps {
  activeTab: RightPanelTab;
  onChangeTab: (tab: RightPanelTab) => void;
  diffs: DiffProposal[];
  commands: CommandApproval[];
  viewer: ViewerTarget;
  onDecideDiff: (diffId: string, decision: DecisionType) => Promise<void>;
  onRevertDiff: (diffId: string) => Promise<void>;
  onDecideCommand: (approvalId: string, decision: DecisionType) => Promise<void>;
}

function UnifiedDiffView({ diffText }: { diffText: string }) {
  const lines = diffText.split('\n');
  return (
    <div className="diff-view">
      {lines.map((line, idx) => {
        let cls = 'diff-line';
        if (line.startsWith('+') && !line.startsWith('+++')) cls += ' diff-add';
        else if (line.startsWith('-') && !line.startsWith('---')) cls += ' diff-del';
        else if (line.startsWith('@@')) cls += ' diff-hunk';
        return (
          <div key={idx} className={cls}>
            {line || ' '}
          </div>
        );
      })}
    </div>
  );
}

export function ContextPanel({
  activeTab,
  onChangeTab,
  diffs,
  commands,
  viewer,
  onDecideDiff,
  onRevertDiff,
  onDecideCommand,
}: ContextPanelProps) {
  const [busyIds, setBusyIds] = useState<Record<string, boolean>>({});

  async function runBusy(id: string, fn: () => Promise<void>) {
    setBusyIds((prev) => ({ ...prev, [id]: true }));
    try {
      await fn();
    } finally {
      setBusyIds((prev) => {
        const copy = { ...prev };
        delete copy[id];
        return copy;
      });
    }
  }

  const pendingCommands = commands.filter((c) => c.status === 'pending');
  const historyCommands = commands.filter((c) => c.status !== 'pending');
  const pendingDiffs = diffs.filter((d) => d.status === 'pending');
  const historyDiffs = diffs.filter((d) => d.status !== 'pending');
  const pendingTotal = pendingCommands.length + pendingDiffs.length;

  return (
    <aside className="context-panel" aria-label="Approvals and viewer panel">
      <div className="tab-strip" role="tablist">
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === 'actions'}
          className={activeTab === 'actions' ? 'active' : ''}
          onClick={() => onChangeTab('actions')}
        >
          <FileDiff size={13} />
          <span>Approvals and Diffs</span>
          {pendingTotal > 0 && <span className="badge-count">{pendingTotal}</span>}
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === 'viewer'}
          className={activeTab === 'viewer' ? 'active' : ''}
          onClick={() => onChangeTab('viewer')}
        >
          <Eye size={13} />
          <span>Viewer</span>
        </button>
      </div>

      {activeTab === 'actions' && (
        <div className="panel-scroll">
          {pendingCommands.length === 0 &&
            pendingDiffs.length === 0 &&
            historyDiffs.length === 0 &&
            historyCommands.length === 0 && (
              <p style={{ color: 'var(--text-muted)', fontSize: '12.5px', padding: '8px' }}>
                Proposed diffs, PowerShell commands awaiting approval, and
                their execution history will appear here.
              </p>
            )}

          {pendingCommands.map((cmd) => (
            <div key={cmd.id} className="action-card pending">
              <div className="action-card-header">
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: '6px', color: '#fcd34d' }}>
                  <Terminal size={14} />
                  <span>Approve PowerShell command</span>
                </span>
                <span className="pill">{cmd.cwd_rel}</span>
              </div>
              <div className="mono-block">{cmd.command}</div>
              <div style={{ display: 'flex', gap: '8px', justifyContent: 'flex-end' }}>
                <button
                  type="button"
                  className="btn-danger"
                  disabled={Boolean(busyIds[cmd.id])}
                  onClick={() => void runBusy(cmd.id, () => onDecideCommand(cmd.id, 'reject'))}
                >
                  <X size={13} />
                  <span>Reject</span>
                </button>
                <button
                  type="button"
                  className="btn-success"
                  disabled={Boolean(busyIds[cmd.id])}
                  onClick={() => void runBusy(cmd.id, () => onDecideCommand(cmd.id, 'approve'))}
                >
                  <Check size={13} />
                  <span>{busyIds[cmd.id] ? 'Running...' : 'Execute'}</span>
                </button>
              </div>
            </div>
          ))}

          {pendingDiffs.map((diff) => (
            <div key={diff.id} className="action-card pending">
              <div className="action-card-header">
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: '6px', color: '#fcd34d' }}>
                  <FileDiff size={14} />
                  <span>{diff.rel_path}</span>
                </span>
                <span className="pill">pending</span>
              </div>
              <UnifiedDiffView diffText={diff.diff_text} />
              <div style={{ display: 'flex', gap: '8px', justifyContent: 'flex-end' }}>
                <button
                  type="button"
                  className="btn-danger"
                  disabled={Boolean(busyIds[diff.id])}
                  onClick={() => void runBusy(diff.id, () => onDecideDiff(diff.id, 'reject'))}
                >
                  <X size={13} />
                  <span>Discard</span>
                </button>
                <button
                  type="button"
                  className="btn-success"
                  disabled={Boolean(busyIds[diff.id])}
                  onClick={() => void runBusy(diff.id, () => onDecideDiff(diff.id, 'approve'))}
                >
                  <Check size={13} />
                  <span>{busyIds[diff.id] ? 'Applying...' : 'Apply diff'}</span>
                </button>
              </div>
            </div>
          ))}

          {historyDiffs.map((diff) => (
            <div key={diff.id} className="action-card">
              <div className="action-card-header">
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: '6px' }}>
                  <FileDiff size={14} style={{ color: 'var(--accent)' }} />
                  <span>{diff.rel_path}</span>
                </span>
                <div style={{ display: 'inline-flex', alignItems: 'center', gap: '6px' }}>
                  <span
                    className={`pill ${
                      diff.status === 'approved'
                        ? 'online'
                        : diff.status === 'rejected'
                          ? 'offline'
                          : ''
                    }`}
                  >
                    {diff.status}
                  </span>
                  {diff.status === 'approved' && (
                    <button
                      type="button"
                      className="btn-secondary"
                      style={{ padding: '3px 7px', fontSize: '11.5px' }}
                      onClick={() => onRevertDiff(diff.id)}
                    >
                      <RotateCcw size={12} />
                      <span>Revert</span>
                    </button>
                  )}
                </div>
              </div>
              <UnifiedDiffView diffText={diff.diff_text} />
            </div>
          ))}

          {historyCommands.map((cmd) => (
            <div key={cmd.id} className="action-card">
              <div className="action-card-header">
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: '6px' }}>
                  <Terminal size={13} style={{ color: 'var(--text-secondary)' }} />
                  <span style={{ fontFamily: 'var(--font-mono)', fontSize: '12px' }}>
                    {cmd.command}
                  </span>
                </span>
                <span
                  className={`pill ${
                    cmd.exit_code === 0 ? 'online' : cmd.status === 'rejected' || (cmd.exit_code ?? 0) !== 0 ? 'offline' : ''
                  }`}
                >
                  {cmd.status === 'executed' ? `exit ${cmd.exit_code}` : cmd.status}
                </span>
              </div>
              {(cmd.stdout || cmd.stderr) && (
                <div className="mono-block">
                  {cmd.stdout}
                  {cmd.stderr ? `\n[stderr]\n${cmd.stderr}` : ''}
                </div>
              )}
            </div>
          ))}
        </div>
      )}

      {activeTab === 'viewer' && (
        <div className="panel-scroll">
          {!viewer ? (
            <p style={{ color: 'var(--text-muted)', fontSize: '12.5px', padding: '8px' }}>
              Click a file in the explorer or a saved plan to preview it
              here.
            </p>
          ) : viewer.kind === 'file' ? (
            <>
              <div className="action-card-header" style={{ padding: '4px 2px' }}>
                <span style={{ fontFamily: 'var(--font-mono)', fontSize: '12px' }}>
                  {viewer.path}
                </span>
              </div>
              <pre className="code-viewer">{viewer.content}</pre>
            </>
          ) : (
            <>
              <div className="action-card-header" style={{ padding: '4px 2px' }}>
                <span>{viewer.artifact.title}</span>
                <span className="pill">{viewer.artifact.filename}</span>
              </div>
              <div className="action-card markdown-body">
                <ReactMarkdown remarkPlugins={[remarkGfm]}>{viewer.artifact.content}</ReactMarkdown>
              </div>
            </>
          )}
        </div>
      )}
    </aside>
  );
}
