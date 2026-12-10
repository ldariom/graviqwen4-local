import { useCallback, useEffect, useState } from 'react';
import { ArrowUp, Folder, FolderOpen, HardDrive, Navigation, X } from 'lucide-react';
import { api } from '../api';
import type { Project } from '../types';

interface OpenProjectModalProps {
  open: boolean;
  projects: Project[];
  onClose: () => void;
  onOpenPath: (rootPath: string) => Promise<void>;
}

export function OpenProjectModal({
  open,
  projects,
  onClose,
  onOpenPath,
}: OpenProjectModalProps) {
  const [pathInput, setPathInput] = useState('');
  const [currentDir, setCurrentDir] = useState<string>('');
  const [parentDir, setParentDir] = useState<string | null>(null);
  const [drives, setDrives] = useState<string[]>([]);
  const [quickPaths, setQuickPaths] = useState<Array<{ label: string; path: string }>>([]);
  const [directories, setDirectories] = useState<Array<{ name: string; path: string }>>([]);
  const [loadingDir, setLoadingDir] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const navigateTo = useCallback(async (targetPath?: string) => {
    setLoadingDir(true);
    setError(null);
    try {
      const res = await api.browseDirectory(targetPath);
      setCurrentDir(res.current_path);
      setParentDir(res.parent_path);
      setDrives(res.drives);
      setQuickPaths(res.quick_paths);
      setDirectories(res.directories);
      setPathInput(res.current_path);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not list the folder');
    } finally {
      setLoadingDir(false);
    }
  }, []);

  useEffect(() => {
    if (open) {
      void navigateTo(pathInput.trim() || undefined);
    }
  }, [open]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!open) return null;

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!pathInput.trim()) return;
    setError(null);
    setBusy(true);
    try {
      await onOpenPath(pathInput.trim());
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not open the project');
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="modal-backdrop" role="dialog" aria-modal="true" aria-label="Open local project">
      <div className="modal-card" style={{ maxWidth: '620px' }}>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
          <h2 style={{ margin: 0, fontSize: '16px', display: 'flex', alignItems: 'center', gap: '8px' }}>
            <FolderOpen size={17} style={{ color: 'var(--accent)' }} />
            <span>Open a local project folder</span>
          </h2>
          <button type="button" className="btn-secondary" onClick={onClose} aria-label="Close">
            <X size={14} />
          </button>
        </div>

        <p style={{ margin: 0, fontSize: '12.5px', color: 'var(--text-secondary)' }}>
          Browse local folders or paste a path and click <strong>Open this folder</strong>.
        </p>

        <form onSubmit={handleSubmit} style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
          <div style={{ display: 'flex', gap: '8px' }}>
            <input
              className="text-input"
              value={pathInput}
              onChange={(e) => setPathInput(e.target.value)}
              placeholder="E.g. C:\proyectos\mi_proyecto"
              aria-label="Local project path"
            />
            <button
              type="button"
              className="btn-secondary"
              onClick={() => void navigateTo(pathInput)}
              disabled={loadingDir || busy}
              title="Browse the entered path"
            >
              <Navigation size={13} />
              <span>Go</span>
            </button>
          </div>

          <div className="quick-pills">
            {parentDir && (
              <button
                type="button"
                className="btn-secondary"
                onClick={() => void navigateTo(parentDir)}
                disabled={loadingDir}
                style={{ padding: '4px 8px', fontSize: '12px' }}
              >
                <ArrowUp size={13} />
                <span>Up</span>
              </button>
            )}
            {quickPaths.map((q) => (
              <button
                key={q.path}
                type="button"
                className="btn-secondary"
                onClick={() => void navigateTo(q.path)}
                disabled={loadingDir}
                style={{ padding: '4px 8px', fontSize: '12px' }}
              >
                <FolderOpen size={12} style={{ color: 'var(--amber)' }} />
                <span>{q.label}</span>
              </button>
            ))}
            {drives.map((d) => (
              <button
                key={d}
                type="button"
                className="btn-secondary"
                onClick={() => void navigateTo(d)}
                disabled={loadingDir}
                style={{ padding: '4px 8px', fontSize: '12px', fontFamily: 'var(--font-mono)' }}
              >
                <HardDrive size={12} style={{ color: 'var(--accent)' }} />
                <span>{d}</span>
              </button>
            ))}
          </div>

          <div className="folder-browser-list" aria-label="Available subfolders">
            {loadingDir ? (
              <div style={{ padding: '12px', color: 'var(--text-muted)', fontSize: '12.5px' }}>
                Loading folders...
              </div>
            ) : directories.length === 0 ? (
              <div style={{ padding: '12px', color: 'var(--text-muted)', fontSize: '12.5px' }}>
                No subfolders in {currentDir || 'this location'}.
              </div>
            ) : (
              directories.map((dir) => (
                <button
                  key={dir.path}
                  type="button"
                  className="tree-item"
                  onClick={() => void navigateTo(dir.path)}
                >
                  <Folder size={13} style={{ color: 'var(--amber)', flexShrink: 0 }} />
                  <span>{dir.name}</span>
                </button>
              ))
            )}
          </div>

          {error && <div className="error-banner">{error}</div>}

          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '8px' }}>
            <span
              style={{
                fontSize: '11.5px',
                color: 'var(--text-muted)',
                fontFamily: 'var(--font-mono)',
                overflow: 'hidden',
                textOverflow: 'ellipsis',
                whiteSpace: 'nowrap',
              }}
              title={pathInput}
            >
              Selected: {pathInput}
            </span>
            <div style={{ display: 'flex', gap: '8px', flexShrink: 0 }}>
              <button type="button" className="btn-secondary" onClick={onClose}>
                Cancel
              </button>
              <button type="submit" className="btn-primary" disabled={busy || !pathInput.trim()}>
                {busy ? 'Opening...' : 'Open this folder'}
              </button>
            </div>
          </div>
        </form>

        {projects.length > 0 && (
          <div style={{ borderTop: '1px solid var(--border)', paddingTop: '10px' }}>
            <div style={{ fontSize: '11.5px', color: 'var(--text-muted)', marginBottom: '6px' }}>
              RECENT PROJECTS
            </div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: '4px', maxHeight: '120px', overflowY: 'auto' }}>
              {projects.map((p) => (
                <button
                  key={p.id}
                  type="button"
                  className="tree-item"
                  onClick={async () => {
                    setBusy(true);
                    try {
                      await onOpenPath(p.root_path);
                      onClose();
                    } finally {
                      setBusy(false);
                    }
                  }}
                >
                  <FolderOpen size={13} style={{ color: 'var(--amber)', flexShrink: 0 }} />
                  <span style={{ fontWeight: 600, color: 'var(--text-primary)' }}>{p.name}</span>
                  <span style={{ color: 'var(--text-muted)', fontSize: '11.5px', marginLeft: 'auto' }}>
                    {p.root_path}
                  </span>
                </button>
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
