import { createClient, SupabaseClient } from '@supabase/supabase-js';

/**
 * Official Supabase JS client configured strictly with the public project URL
 * and publishable key (`sb_publishable_...`).
 *
 * NEVER place `service_role`, database passwords, or private keys here.
 * When env vars are unset, `supabase` is null so local demo fallback remains functional.
 */
const RAW_SUPABASE_URL = (import.meta.env.VITE_SUPABASE_URL as string | undefined) ?? '';
const RAW_PUBLISHABLE_KEY =
  (import.meta.env.VITE_SUPABASE_PUBLISHABLE_KEY as string | undefined) ?? '';

export const SUPABASE_URL = RAW_SUPABASE_URL.trim().replace(/\/+$/, '');
export const SUPABASE_PUBLISHABLE_KEY = RAW_PUBLISHABLE_KEY.trim();
export const IS_SUPABASE_AUTH_CONFIGURED =
  SUPABASE_URL.length > 0 && SUPABASE_PUBLISHABLE_KEY.length > 0;

export const supabase: SupabaseClient | null = IS_SUPABASE_AUTH_CONFIGURED
  ? createClient(SUPABASE_URL, SUPABASE_PUBLISHABLE_KEY, {
      auth: {
        persistSession: true,
        autoRefreshToken: true,
        detectSessionInUrl: true,
        storageKey: 'twiggy_genie_supabase_auth',
      },
    })
  : null;
