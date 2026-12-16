"use client";

import { getAuthToken } from "@/lib/auth";
import type { AuthResponse, ExchangeStatus, Trade, Wallet } from "@/lib/types";

// Martingale configuration types
export interface MartingaleLevelItem {
  level: number;
  amount: number;
}

export interface MartingaleConfigurationResponse {
  user_id: number;
  mode: string;
  symbol: string;
  amount_type: string;
  level_amounts: number[];
  total_allocation: number;
  target_profit_per_level: number;
  entry_fee_rate: number;
  exit_fee_rate: number;
  slippage_factor: number;
  expected_return: number;
  stop_loss_pct: number;
  created_at: string;
  updated_at: string;
}

export interface MartingaleConfigurationUpdate {
  mode: string;
  symbol: string;
  amount_type: string;
  level_amounts: number[];
  target_profit_per_level: number;
  entry_fee_rate: number;
  exit_fee_rate: number;
  slippage_factor: number;
  expected_return: number;
  stop_loss_pct: number;
}

export interface MartingaleStateResponseV2 {
  id: number;
  user_id: number;
  symbol: string;
  cycle_id: string;
  current_level: number;
  max_levels: number;
  status: string;
  cumulative_realized_loss: number;
  target_profit_per_level: number;
  total_capital_allocated: number;
  max_capital_limit: number | null;
  entry_notional: number | null;
  entry_price: number | null;
  entry_quantity: number | null;
  exit_target_price: number | null;
  stop_loss_price: number | null;
  market_price_at_start: number | null;
  available_balance_snapshot: number | null;
  entry_fee_rate: number;
  exit_fee_rate: number;
  slippage_factor: number;
  expected_return: number;
  level_amounts_snapshot: number[] | null;
  total_allocation_snapshot: number | null;
  created_at: string;
  updated_at: string;
  started_at: string | null;
  completed_at: string | null;
}

const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_URL || "https://trading-platform-backend-4i2f.onrender.com";

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const token = getAuthToken();
  const headers = new Headers(options.headers || {});
  headers.set("Content-Type", "application/json");
  if (token) headers.set("Authorization", `Bearer ${token}`);

  const response = await fetch(`${API_BASE_URL}${path}`, {
    ...options,
    headers,
  });

  const data = await response.json().catch(() => null);
  if (!response.ok) {
    throw new Error(data?.detail || "API request failed");
  }

  return data as T;
}

// Helper for query params
function buildPath(path: string, params?: Record<string, any>): string {
  if (!params) return path;
  const searchParams = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => {
    if (value !== undefined && value !== null) {
      searchParams.append(key, String(value));
    }
  });
  const queryString = searchParams.toString();
  return queryString ? `${path}?${queryString}` : path;
}

export const api = {
  signup: (payload: { name: string; email: string; password: string }) =>
    request<AuthResponse>("/api/auth/signup", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  login: (payload: { email: string; password: string }) =>
    request<AuthResponse>("/api/auth/login", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  me: () =>
    request<{ id: number; name: string; email: string; created_at: string }>("/api/auth/me"),

  getPaperWallet: () => request<Wallet>("/api/wallet/paper"),

  placePaperBuy: (payload: { symbol: string; quantity: number; price: number }) =>
    request<{ message: string; updated_balance: string }>("/api/paper-trade/buy", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  placePaperSell: (payload: { symbol: string; quantity: number; price: number }) =>
    request<{ message: string; updated_balance: string }>("/api/paper-trade/sell", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  getPaperHistory: () => request<Trade[]>("/api/paper-trade/history"),

  placeRealBuy: (payload: { symbol: string; quantity: number; price: number }) =>
    request<{ message: string; integration_ready: boolean }>("/api/real-trade/buy", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  placeRealSell: (payload: { symbol: string; quantity: number; price: number }) =>
    request<{ message: string; integration_ready: boolean }>("/api/real-trade/sell", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  getRealHistory: () => request<Trade[]>("/api/real-trade/history"),

  connectExchange: (payload: { exchange_name: string; api_key: string; api_secret: string }) =>
    request<ExchangeStatus>("/api/exchange/connect", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  getExchangeStatus: () => request<ExchangeStatus>("/api/exchange/status"),

  // Martingale Configuration (20-level recovery)
  getMartingaleConfig: (symbol?: string) =>
    request<MartingaleConfigurationResponse>(buildPath("/api/martingale/config", { symbol }), {}),

  updateMartingaleConfig: (payload: MartingaleConfigurationUpdate) =>
    request<MartingaleConfigurationResponse>("/api/martingale/config", {
      method: "PUT",
      body: JSON.stringify(payload),
    }),

  restoreMartingaleDefaults: (symbol?: string) =>
    request<MartingaleConfigurationResponse>(buildPath("/api/martingale/config/restore-defaults", { symbol }), {}),

  getMartingaleState: (symbol?: string) =>
    request<MartingaleStateResponseV2>(buildPath("/api/martingale/state/v2", { symbol }), {}),
};