"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";

import { api, type MartingaleConfigurationResponse, type MartingaleStateResponseV2 } from "@/lib/api";
import { isAuthenticated } from "@/lib/auth";

interface LevelRowProps {
  level: number;
  amount: number;
  isActive: boolean;
  onChange: (level: number, amount: number) => void;
  disabled?: boolean;
}

function LevelRow({ level, amount, isActive, onChange, disabled }: LevelRowProps) {
  return (
    <div className="grid grid-cols-4 items-center gap-4 rounded-md bg-slate-800/50 p-3">
      <div className="font-medium text-slate-300">Level {level}</div>
      <div>
        <input
          type="number"
          min="1"
          step="1"
          className="input text-right"
          value={amount}
          onChange={(e) => onChange(level, parseFloat(e.target.value) || 0)}
          disabled={disabled}
        />
      </div>
      {isActive && (
        <div className="col-span-2">
          <span className="inline-flex items-center rounded-full bg-amber-500/20 px-2 py-0.5 text-xs font-medium text-amber-400">
            Active Level
          </span>
        </div>
      )}
    </div>
  );
}

export default function MartingaleSettingsPage() {
  const router = useRouter();
  const [config, setConfig] = useState<any>(null);
  const [state, setState] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  useEffect(() => {
    if (!isAuthenticated()) {
      router.push("/login");
      return;
    }

    async function load() {
      try {
        const [configRes, stateRes] = await Promise.all([
          api.getMartingaleConfig(),
          api.getMartingaleState().catch(() => null),
        ]);
        setConfig(configRes);
        setState(stateRes);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to load configuration");
      } finally {
        setLoading(false);
      }
    }

    load();
  }, [router]);

  const handleLevelChange = (level: number, newAmount: number) => {
    if (!config) return;
    const newAmounts = [...config.level_amounts];
    newAmounts[level - 1] = newAmount;
    setConfig({ ...config, level_amounts: newAmounts });
  };

  const handleSave = async () => {
    if (!config) return;
    setSaving(true);
    setError(null);
    setSuccess(null);

    try {
      await api.updateMartingaleConfig(config);
      setSuccess("Configuration saved successfully!");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save configuration");
    } finally {
      setSaving(false);
    }
  };

  const handleRestoreDefaults = async () => {
    if (!config) return;
    setSaving(true);
    setError(null);
    setSuccess(null);

    try {
      const restored = await api.restoreMartingaleDefaults();
      setConfig(restored);
      setSuccess("Default amounts restored!");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to restore defaults");
    } finally {
      setSaving(false);
    }
  };

  const totalAllocation = config ? config.level_amounts.reduce((sum: number, a: number) => sum + a, 0) : 0;
  const activeLevel = state?.status === "ACTIVE" ? state.current_level : null;

  if (loading) return <p className="text-slate-300">Loading configuration...</p>;
  if (error) return <p className="text-rose-400">{error}</p>;

  return (
    <section className="space-y-6">
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-semibold">Martingale 20-Level Configuration</h1>
      </div>

      {state && (
        <div className="rounded-md bg-slate-800 p-4">
          <div className="mb-2 text-sm text-slate-400">Current Cycle Status</div>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
            <div>
              <div className="text-xs text-slate-400">Status</div>
              <div className="font-semibold text-white">
                {state.status}
                {state.status === "BLOCKED" && " (Recovery Failed)"}
              </div>
            </div>
            <div>
              <div className="text-xs text-slate-400">Active Level</div>
              <div className="font-semibold text-amber-400">{activeLevel || "N/A"}</div>
            </div>
            <div>
              <div className="text-xs text-slate-400">Cumulative Loss</div>
              <div className="font-semibold text-rose-300">₹{state.cumulative_realized_loss.toFixed(2)}</div>
            </div>
            <div>
              <div className="text-xs text-slate-400">Started</div>
              <div className="font-semibold text-slate-300">
                {state.started_at ? new Date(state.started_at).toLocaleString() : "N/A"}
              </div>
            </div>
          </div>
        </div>
      )}

      <div className="rounded-md bg-slate-800 p-4">
        <div className="text-sm text-slate-400">Total Configured Allocation</div>
        <div className="text-2xl font-bold text-white">₹{totalAllocation.toFixed(2)}</div>
        <div className="text-xs text-slate-500">
          This is the total of all 20 level amounts for planning purposes only.
        </div>
      </div>

      <div className="rounded-md bg-slate-800 p-4">
        <h2 className="mb-4 text-lg font-semibold">Level Amount Configuration (₹)</h2>
        <p className="mb-2 text-sm text-slate-400">
          Enter the amount to use at each level. Losses at previous levels will be recovered by the next level.
        </p>
        <div className="space-y-2">
          {config &&
            config.level_amounts.map((amount: number, index: number) => (
              <LevelRow
                key={index}
                level={index + 1}
                amount={amount}
                isActive={activeLevel === index + 1}
                onChange={handleLevelChange}
                disabled={activeLevel !== null && index < activeLevel - 1}
              />
            ))}
        </div>
      </div>

      {config && (
        <div className="rounded-md bg-slate-800 p-4">
          <h3 className="mb-2 text-lg font-semibold">Profit Target per Level</h3>
          <div className="text-sm text-slate-300">
            After a successful trade at any level, the target profit is <strong>₹{config.target_profit_per_level.toFixed(2)}</strong>
          </div>
        </div>
      )}

      <div className="flex gap-3">
        <button onClick={handleSave} disabled={saving} className="btn-primary">
          {saving ? "Saving..." : "Save Settings"}
        </button>
        <button
          onClick={handleRestoreDefaults}
          disabled={saving || (state?.status === "ACTIVE")}
          className="btn-secondary"
        >
          Restore Default Amounts
        </button>
      </div>

      {success && <p className="rounded-md bg-emerald-900/50 p-3 text-emerald-300">{success}</p>}
      {error && <p className="rounded-md bg-rose-900/50 p-3 text-rose-400">{error}</p>}
    </section>
  );
}
