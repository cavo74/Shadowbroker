'use client';

import React, { useCallback, useEffect, useRef, useState } from 'react';
import { AlertTriangle, Minus, Plus, RefreshCw } from 'lucide-react';
import { API_BASE } from '@/lib/api';
import { useTranslation, useTx } from '@/i18n';

interface CyberThreat {
  id: string;
  name: string;
  vendor?: string;
  product?: string;
  severity?: string;
  date?: string;
  due?: string;
  source?: string;
}

interface CyberPayload {
  /** Set by the backend once it has fetched the CISA feed; absent while the cache is still empty. */
  timestamp?: string;
  threats: CyberThreat[];
  stats?: {
    active_cves?: number;
    threat_level?: string;
    cisa_total?: number;
  };
}

const PENDING_RETRY_MS = 10_000;
const PENDING_RETRY_LIMIT = 12;

interface Props {
  embedded?: boolean;
  layerEnabled?: boolean;
}

export default function CyberThreatPanel({ layerEnabled = false, embedded = false }: Props) {
  const { t } = useTranslation();
  const tx = useTx();
  const [isMinimized, setIsMinimized] = useState(true);
  const [data, setData] = useState<CyberPayload | null>(null);
  const [loading, setLoading] = useState(false);
  const pendingRetryRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const pendingAttemptsRef = useRef(0);
  const refreshRef = useRef<() => void>(() => {});

  const refresh = useCallback(async () => {
    if (pendingRetryRef.current) {
      clearTimeout(pendingRetryRef.current);
      pendingRetryRef.current = null;
    }
    if (!layerEnabled) {
      setData(null);
      return;
    }
    setLoading(true);
    try {
      const res = await fetch(`${API_BASE}/api/cyber-threats`, { cache: 'no-store' });
      if (res.ok) {
        const payload: CyberPayload = await res.json();
        setData(payload);
        // Right after the layer is switched on, the backend has not fetched the
        // feed yet (the layer toggle reaches it a few seconds later) and answers
        // with an empty cache. Retry shortly instead of showing "no additions"
        // until the next 5-minute poll.
        if (!payload.timestamp && pendingAttemptsRef.current < PENDING_RETRY_LIMIT) {
          pendingAttemptsRef.current += 1;
          pendingRetryRef.current = setTimeout(() => refreshRef.current(), PENDING_RETRY_MS);
        } else {
          pendingAttemptsRef.current = 0;
        }
      }
    } catch {
      /* non-fatal */
    } finally {
      setLoading(false);
    }
  }, [layerEnabled]);

  useEffect(() => {
    refreshRef.current = () => void refresh();
  }, [refresh]);

  useEffect(() => {
    pendingAttemptsRef.current = 0;
    refresh();
    if (!layerEnabled) return undefined;
    const id = setInterval(refresh, 5 * 60_000);
    return () => {
      clearInterval(id);
      if (pendingRetryRef.current) clearTimeout(pendingRetryRef.current);
      pendingRetryRef.current = null;
    };
  }, [refresh, layerEnabled]);

  const threats = data?.threats || [];
  const threatLevel = data?.stats?.threat_level ? tx(data.stats.threat_level) : '—';

  return (
    <div className={embedded ? "pointer-events-auto" : "pointer-events-auto flex-shrink-0 sb-panel"}>
      {!embedded && (
      <div
        className="flex items-center justify-between border-b border-[var(--border-primary)] bg-[rgba(var(--sb-accent-rgb),0.035)] px-3 py-2.5 cursor-pointer hover:bg-[rgba(var(--sb-accent-rgb),0.08)] transition-colors"
        onClick={() => setIsMinimized((prev) => !prev)}
      >
        <div className="flex items-center gap-2">
          <AlertTriangle size={16} className="text-amber-400" />
          <span className="sb-title text-cyan-300">
            {t('layers.cyberThreats').toUpperCase()}
          </span>
          {layerEnabled && threats.length > 0 && (
            <span className="text-[11px] font-mono px-1.5 py-0.5 bg-red-900/30 border border-red-700/40 text-red-300 tracking-wider">
              {threats.length} {tx('ACTIVE')}
            </span>
          )}
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              refresh();
            }}
            title={tx('Refresh CISA KEV overlay')}
            className="text-amber-600 transition-colors hover:text-amber-400 p-0.5"
          >
            <RefreshCw size={11} className={loading ? 'animate-spin' : ''} />
          </button>
          {isMinimized ? <Plus size={16} className="text-amber-400" /> : <Minus size={16} className="text-amber-400" />}
        </div>
      </div>
      )}

      {embedded && (
        <div className="flex items-center justify-end gap-2 px-3 pt-2 -mb-1">
          <button
            type="button"
            onClick={refresh}
            title={tx('Refresh overlay')}
            className="flex items-center gap-1.5 text-[10.5px] font-mono tracking-[0.12em] text-amber-500 hover:text-amber-300 transition-colors"
          >
            <RefreshCw size={11} className={loading ? 'animate-spin' : ''} />
            {tx('REFRESH')}
          </button>
        </div>
      )}
      {(embedded || !isMinimized) && (
        <div className="px-3 py-2 max-h-52 overflow-y-auto styled-scrollbar space-y-1.5">
          {!layerEnabled ? (
            <div className="text-[11px] font-mono tracking-wider text-amber-600/70 py-1">
              {tx('Enable the Cyber Threats layer to load CISA KEV.')}
            </div>
          ) : threats.length === 0 ? (
            <div className="text-[11px] font-mono tracking-wider text-amber-500/80 py-1">
              {tx('No CISA KEV additions in the last 30 days.')}
            </div>
          ) : (
            <>
              <div className="text-[10px] font-mono tracking-widest text-amber-500/80 pb-1">
                {tx('THREAT LEVEL:')} {threatLevel}
              </div>
              {threats.map((threat) => (
                <div key={threat.id} className="border border-amber-700/30 bg-amber-950/15 px-2 py-1.5">
                  <div className="text-[11px] font-mono font-bold tracking-wide text-amber-200 leading-tight">
                    {threat.id}
                  </div>
                  <div className="text-[10px] font-mono text-amber-500/90 mt-0.5 leading-tight">
                    {threat.name}
                  </div>
                  {(threat.vendor || threat.product) && (
                    <div className="text-[10px] font-mono text-amber-600/80 mt-0.5">
                      {[threat.vendor, threat.product].filter(Boolean).join(' · ')}
                    </div>
                  )}
                </div>
              ))}
            </>
          )}
        </div>
      )}
    </div>
  );
}
