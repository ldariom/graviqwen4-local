import { useState } from 'react';
import {
  FileCode2,
  FileText,
  Folder,
  FolderTree,
  MessageSquare,
  Plus,
  RefreshCw,
} from 'lucide-react';
import type { Artifact, FileTreeEntry, Session } from '../types';

interface SidebarProps {
  tree: FileTreeEntry[];
  selectedFilePath: string | null;
  onSelectFile: (path: string) => void;
  onRefreshTree: () => void;
  sessions: Session[];
  activeSessionId: string | null;
  onSelectSession: (sessionId: string) => void;
  onCreateSession: () => void;
  artifacts: Artifact[];
  onSelectArtifact: (artifact: Artifact) => void;
  hasProject: boolean;
}

type SidebarTab = 'files' | 'sessions' | 'artifacts';

export function Sidebar({
  tree,
  selectedFilePath,
  onSelectFile,
  onRefreshTree,
  sessions,
  activeSessionId,
  onSelectSession,
  onCreateSession,
  artifacts,
  onSelectArtifact,
  hasProject,
}: SidebarProps) {
  const [tab, setTab] = useState<SidebarTab>('files');

  return (
    <aside className="sidebar" aria-label="Explorer and sessions">
      <div className="tab-strip" role="tablist">
        <button
          type="button"
          role="tab"
          aria-selected={tab === 'files'}
          className={tab === 'files' ? 'active' : ''}
          onClick={() => setTab('files')}
        >
          <FolderTree size={13} />
          <span>Files</span>
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === 'sessions'}
          className={tab === 'sessions' ? 'active' : ''}
          onClick={() => setTab('sessions')}
        >
          <MessageSquare size={13} />
          <span>Sessions</span>
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === 'artifacts'}
          className={tab === 'artifacts' ? 'active' : ''}
          onClick={() => setTab('artifacts')}
        >
          <FileText size={13} />
          <span>Plans</span>
        </button>
      </div>

      {tab === 'files' && (
        <>
          <div className="sidebar-toolbar">
            <span>EXPLORER</span>
            <button
              type="button"
              className="btn-secondary"
              style={{ padding: '2px 6px' }}
              onClick={onRefreshTree}
              disabled={!hasProject}
              aria-label="Refresh file tree"
            >
              <RefreshCw size={12} />
            </button>
          </div>
          <div className="sidebar-scroll">
            {!hasProject ? (
              <p style={{ color: 'var(--text-muted)', padding: '8px', fontSize: '12px' }}>
                Open a local folder to browse files.
              </p>
            ) : tree.length === 0 ? (
              <p style={{ color: 'var(--text-muted)', padding: '8px', fontSize: '12px' }}>
                Empty folder.
              </p>
            ) : (
              tree.map((entry) => (
                <button
                  key={entry.path}
                  type="button"
                  className={`tree-item ${selectedFilePath === entry.path ? 'active' : ''}`}
                  style={{ paddingLeft: `${8 + entry.depth * 14}px` }}
                  onClick={() => {
                    if (!entry.is_dir) onSelectFile(entry.path);
                  }}
                  title={entry.path}
                >
                  {entry.is_dir ? (
                    <Folder size={13} style={{ color: 'var(--amber)', flexShrink: 0 }} />
                  ) : (
                    <FileCode2 size={13} style={{ color: 'var(--text-secondary)', flexShrink: 0 }} />
                  )}
                  <span style={{ overflow: 'hidden', textOverflow: 'ellipsis' }}>{entry.name}</span>
                </button>
              ))
            )}
          </div>
        </>
      )}

      {tab === 'sessions' && (
        <>
          <div className="sidebar-toolbar">
            <span>HISTORY ({sessions.length})</span>
            <button
              type="button"
              className="btn-primary"
              style={{ padding: '3px 8px', fontSize: '11.5px' }}
              onClick={onCreateSession}
              disabled={!hasProject}
            >
              <Plus size={12} />
              <span>New</span>
            </button>
          </div>
          <div className="sidebar-scroll">
            {sessions.map((s) => (
              <button
                key={s.id}
                type="button"
                className={`session-card ${s.id === activeSessionId ? 'active' : ''}`}
                onClick={() => onSelectSession(s.id)}
              >
                <span className="session-title">{s.title}</span>
                <span className="session-meta">
                  <span>{s.mode.toUpperCase()} · {s.reasoning_effort}</span>
                  <span>{s.total_prompt_tokens.toLocaleString()} tok</span>
                </span>
              </button>
            ))}
          </div>
        </>
      )}

      {tab === 'artifacts' && (
        <>
          <div className="sidebar-toolbar">
            <span>ARTIFACTS ({artifacts.length})</span>
          </div>
          <div className="sidebar-scroll">
            {artifacts.length === 0 ? (
              <p style={{ color: 'var(--text-muted)', padding: '8px', fontSize: '12px' }}>
                Plans or reports saved with save_artifact will appear here.
              </p>
            ) : (
              artifacts.map((art) => (
                <button
                  key={art.id}
                  type="button"
                  className="session-card"
                  onClick={() => onSelectArtifact(art)}
                >
                  <span className="session-title">{art.title}</span>
                  <span className="session-meta">
                    <span>{art.filename}</span>
                  </span>
                </button>
              ))
            )}
          </div>
        </>
      )}
    </aside>
  );
}
